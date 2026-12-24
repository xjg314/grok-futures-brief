"""Load OHLCV bars and compute a structured multi-timeframe summary.

Only the Python standard library is used. All functions are deterministic so
that results can be reproduced and unit-tested exactly.
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

REQUIRED_COLUMNS = ("datetime", "open", "high", "low", "close", "volume")
BASE_MINUTES = 15
TIMEFRAMES: dict[str, int] = {"15m": 15, "1H": 60, "4H": 240}

ATR_PERIOD = 14
SMA_PERIOD = 20
SMA_SLOPE_LOOKBACK = 3
SWING_LOOKBACK = 2
MAX_SWING_LEVELS = 3


class DataError(ValueError):
    """Raised when the input CSV cannot be parsed or is inconsistent."""


@dataclass(frozen=True)
class Bar:
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #

def _parse_time(value: str, line_no: int) -> datetime:
    text = value.strip().replace("T", " ")
    if text.endswith("Z"):
        text = text[:-1]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise DataError(f"line {line_no}: cannot parse datetime {value!r}")


def _parse_float(value: str, column: str, line_no: int) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise DataError(f"line {line_no}: column {column!r} is not numeric: {value!r}") from None
    if not math.isfinite(number):
        raise DataError(f"line {line_no}: column {column!r} is not finite")
    return number


def load_ohlcv_csv(path: str | Path) -> list[Bar]:
    """Read an OHLCV CSV with columns datetime,open,high,low,close,volume.

    Column names are matched case-insensitively. Rows are returned sorted by
    time; duplicate timestamps, non-positive prices and inconsistent OHLC
    ranges raise :class:DataError.
    """
    path = Path(path)
    if not path.is_file():
        raise DataError(f"input file not found: {path}")
    with path.open(newline="", encoding="utf-8-sig") as fh:
        # Lines starting with '#' (e.g. a synthetic-data notice) are ignored.
        reader = csv.reader(line for line in fh if not line.lstrip().startswith("#"))
        try:
            header = next(reader)
        except StopIteration:
            raise DataError("input file is empty") from None
        columns = [h.strip().lower() for h in header]
        missing = [c for c in REQUIRED_COLUMNS if c not in columns]
        if missing:
            raise DataError(f"missing column(s): {', '.join(missing)}")
        idx = {c: columns.index(c) for c in REQUIRED_COLUMNS}

        bars: list[Bar] = []
        for line_no, row in enumerate(reader, start=2):
            if not row or all(not cell.strip() for cell in row):
                continue
            if len(row) < len(columns):
                raise DataError(f"line {line_no}: expected {len(columns)} fields, got {len(row)}")
            bar = Bar(
                time=_parse_time(row[idx["datetime"]], line_no),
                open=_parse_float(row[idx["open"]], "open", line_no),
                high=_parse_float(row[idx["high"]], "high", line_no),
                low=_parse_float(row[idx["low"]], "low", line_no),
                close=_parse_float(row[idx["close"]], "close", line_no),
                volume=_parse_float(row[idx["volume"]], "volume", line_no),
            )
            if min(bar.open, bar.high, bar.low, bar.close) <= 0:
                raise DataError(f"line {line_no}: prices must be positive")
            if bar.volume < 0:
                raise DataError(f"line {line_no}: volume must not be negative")
            if bar.high < max(bar.open, bar.close) or bar.low > min(bar.open, bar.close):
                raise DataError(f"line {line_no}: high/low do not bracket open/close")
            bars.append(bar)

    if not bars:
        raise DataError("input file contains no data rows")
    bars.sort(key=lambda b: b.time)
    for prev, cur in zip(bars, bars[1:]):
        if prev.time == cur.time:
            raise DataError(f"duplicate timestamp {cur.time:%Y-%m-%d %H:%M}")
    return bars


# --------------------------------------------------------------------------- #
# Resampling
# --------------------------------------------------------------------------- #

def infer_bar_minutes(bars: Sequence[Bar]) -> int | None:
    """Return the most common spacing (in minutes) between consecutive bars."""
    if len(bars) < 2:
        return None
    counts: dict[int, int] = {}
    for prev, cur in zip(bars, bars[1:]):
        minutes = int(round((cur.time - prev.time).total_seconds() / 60))
        if minutes > 0:
            counts[minutes] = counts.get(minutes, 0) + 1
    if not counts:
        return None
    return max(sorted(counts), key=lambda m: counts[m])


def _bucket_start(ts: datetime, minutes: int) -> datetime:
    day_start = ts.replace(hour=0, minute=0, second=0, microsecond=0)
    offset = ts.hour * 60 + ts.minute
    return day_start + timedelta(minutes=offset - offset % minutes)


def resample(bars: Sequence[Bar], minutes: int) -> list[Bar]:
    """Aggregate chronologically sorted bars into fixed clock buckets.

    Open is the first open, high/low the extremes, close the last close and
    volume the sum. Buckets are aligned to midnight of each bar's date.
    """
    if minutes <= 0:
        raise ValueError("minutes must be positive")
    out: list[Bar] = []
    current_key: datetime | None = None
    group: list[Bar] = []

    def flush() -> None:
        if group and current_key is not None:
            out.append(
                Bar(
                    time=current_key,
                    open=group[0].open,
                    high=max(b.high for b in group),
                    low=min(b.low for b in group),
                    close=group[-1].close,
                    volume=sum(b.volume for b in group),
                )
            )

    for bar in sorted(bars, key=lambda b: b.time):
        key = _bucket_start(bar.time, minutes)
        if current_key is None or key != current_key:
            flush()
            group = []
            current_key = key
        group.append(bar)
    flush()
    return out


# --------------------------------------------------------------------------- #
# Indicators
# --------------------------------------------------------------------------- #

def true_ranges(bars: Sequence[Bar]) -> list[float]:
    trs: list[float] = []
    for i, bar in enumerate(bars):
        if i == 0:
            trs.append(bar.high - bar.low)
        else:
            prev_close = bars[i - 1].close
            trs.append(max(bar.high - bar.low, abs(bar.high - prev_close), abs(bar.low - prev_close)))
    return trs


def atr(bars: Sequence[Bar], period: int = ATR_PERIOD) -> float | None:
    """Wilder ATR. Seeded with the simple mean of the first 'period' true ranges."""
    if period <= 0:
        raise ValueError("period must be positive")
    trs = true_ranges(bars)
    if len(trs) < period:
        return None
    value = sum(trs[:period]) / period
    for tr in trs[period:]:
        value = (value * (period - 1) + tr) / period
    return value


def log_returns(closes: Sequence[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(closes, closes[1:])]


def realized_volatility(closes: Sequence[float]) -> float | None:
    """Sample standard deviation of close-to-close log returns (per bar, fraction)."""
    rets = log_returns(closes)
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var)


def sma_series(values: Sequence[float], period: int) -> list[float]:
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        return []
    out: list[float] = []
    window = sum(values[:period])
    out.append(window / period)
    for i in range(period, len(values)):
        window += values[i] - values[i - period]
        out.append(window / period)
    return out


def sma_slope_pct(
    closes: Sequence[float], period: int = SMA_PERIOD, lookback: int = SMA_SLOPE_LOOKBACK
) -> float | None:
    """Percent change of SMA(period) between 'lookback' SMA values ago and the latest."""
    smas = sma_series(closes, period)
    if len(smas) < lookback + 1:
        return None
    past = smas[-1 - lookback]
    if past == 0:
        return None
    return (smas[-1] / past - 1.0) * 100.0


def percentile_rank(values: Sequence[float], value: float) -> float:
    """Percentage of 'values' that are less than or equal to 'value' (0-100)."""
    if not values:
        raise ValueError("values must not be empty")
    return sum(1 for v in values if v <= value) / len(values) * 100.0


def swing_levels(
    bars: Sequence[Bar], lookback: int = SWING_LOOKBACK, limit: int = MAX_SWING_LEVELS
) -> tuple[list[dict], list[dict]]:
    """Fractal swing highs/lows: a bar whose high (low) is the extreme of the
    'lookback' bars on each side. Returns the most recent 'limit' of each."""
    highs: list[dict] = []
    lows: list[dict] = []
    for i in range(lookback, len(bars) - lookback):
        left = bars[i - lookback : i]
        right = bars[i + 1 : i + lookback + 1]
        if all(bars[i].high > b.high for b in left) and all(bars[i].high >= b.high for b in right):
            highs.append({"time": _fmt_time(bars[i].time), "price": bars[i].high})
        if all(bars[i].low < b.low for b in left) and all(bars[i].low <= b.low for b in right):
            lows.append({"time": _fmt_time(bars[i].time), "price": bars[i].low})
    return highs[-limit:] if limit > 0 else [], lows[-limit:] if limit > 0 else []


# --------------------------------------------------------------------------- #
# Summary
# --------------------------------------------------------------------------- #

def _fmt_time(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%d %H:%M")


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def summarize_timeframe(bars: Sequence[Bar], label: str) -> dict:
    if not bars:
        raise DataError(f"no bars for timeframe {label}")
    closes = [b.close for b in bars]
    first_open = bars[0].open
    last_close = bars[-1].close
    period_high = max(b.high for b in bars)
    period_low = min(b.low for b in bars)
    atr_value = atr(bars)
    rv = realized_volatility(closes)
    smas = sma_series(closes, SMA_PERIOD)
    slope = sma_slope_pct(closes)
    swing_highs, swing_lows = swing_levels(bars)

    if slope is None:
        trend = "insufficient data"
    elif slope > 0.1:
        trend = "rising"
    elif slope < -0.1:
        trend = "falling"
    else:
        trend = "flat"

    return {
        "timeframe": label,
        "bars": len(bars),
        "start": _fmt_time(bars[0].time),
        "end": _fmt_time(bars[-1].time),
        "open": first_open,
        "high": period_high,
        "low": period_low,
        "close": last_close,
        "change": _round(last_close - first_open),
        "return_pct": _round((last_close / first_open - 1.0) * 100.0),
        "range_pct": _round((period_high - period_low) / first_open * 100.0),
        "atr14": _round(atr_value),
        "atr14_pct": _round(atr_value / last_close * 100.0) if atr_value is not None else None,
        "realized_vol_pct": _round(rv * 100.0) if rv is not None else None,
        "sma20": _round(smas[-1]) if smas else None,
        "sma20_slope_pct": _round(slope),
        "sma_trend": trend,
        "close_vs_sma20": (
            None if not smas else ("above" if last_close > smas[-1] else "below" if last_close < smas[-1] else "at")
        ),
        "total_volume": sum(b.volume for b in bars),
        "last_volume": bars[-1].volume,
        "last_volume_percentile": _round(percentile_rank([b.volume for b in bars], bars[-1].volume), 2),
        "swing_highs": swing_highs,
        "swing_lows": swing_lows,
    }


def build_summary(bars: Sequence[Bar], symbol: str) -> dict:
    """Build the full multi-timeframe summary used by the brief."""
    if not bars:
        raise DataError("no bars to summarize")
    spacing = infer_bar_minutes(bars)
    frames: dict[str, dict] = {}
    notes: list[str] = []
    for label, minutes in TIMEFRAMES.items():
        if spacing is not None and minutes < spacing:
            notes.append(f"{label} skipped: input bars are {spacing} minutes apart")
            continue
        native = spacing == minutes or (spacing is None and label == "15m")
        frame_bars = list(bars) if native else resample(bars, minutes)
        frames[label] = summarize_timeframe(frame_bars, label)
    if spacing is not None and spacing != BASE_MINUTES:
        notes.append(f"input bar spacing detected as {spacing} minutes (tool is tuned for 15m bars)")
    return {
        "symbol": symbol,
        "input_bars": len(bars),
        "input_bar_minutes": spacing,
        "first_bar": _fmt_time(bars[0].time),
        "last_bar": _fmt_time(bars[-1].time),
        "last_close": bars[-1].close,
        "timeframes": frames,
        "notes": notes,
        "definitions": {
            "return_pct": "(last close / first open - 1) * 100 over the timeframe",
            "range_pct": "(period high - period low) / first open * 100",
            "atr14": "Wilder ATR(14), seeded with the mean of the first 14 true ranges",
            "realized_vol_pct": "sample stdev of close-to-close log returns, per bar, * 100",
            "sma20_slope_pct": "percent change of SMA(20) over the last 3 SMA values",
            "last_volume_percentile": "share of bars whose volume is <= the latest bar volume, 0-100",
            "swing_highs/lows": "fractal pivots with 2 bars on each side; last 3 shown",
        },
    }


_SYMBOL_RE = re.compile(r"^[A-Za-z0-9._:@-]{1,32}$")


def validate_symbol(symbol: str) -> str:
    if not _SYMBOL_RE.match(symbol or ""):
        raise DataError("symbol must be 1-32 characters of letters, digits, '.', '_', ':', '@' or '-'")
    return symbol


def iter_timeframes(summary: dict) -> Iterable[tuple[str, dict]]:
    return summary["timeframes"].items()
