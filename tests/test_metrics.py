import math
from datetime import datetime, timedelta

import pytest

from grok_futures_brief.metrics import (
    Bar,
    DataError,
    atr,
    build_summary,
    infer_bar_minutes,
    load_ohlcv_csv,
    percentile_rank,
    realized_volatility,
    resample,
    sma_series,
    sma_slope_pct,
    swing_levels,
    true_ranges,
    validate_symbol,
)

HEADER = "datetime,open,high,low,close,volume\n"


def make_bars(rows, start=datetime(2026, 3, 2, 9, 0), step=15):
    return [
        Bar(start + timedelta(minutes=step * i), o, h, l, c, v)
        for i, (o, h, l, c, v) in enumerate(rows)
    ]


# ----- loading ------------------------------------------------------------ #

def test_load_sample(sample_csv):
    bars = load_ohlcv_csv(sample_csv)
    assert len(bars) == 192
    assert bars[0].time == datetime(2026, 3, 2, 9, 0)
    assert infer_bar_minutes(bars) == 15
    assert all(b.high >= max(b.open, b.close) and b.low <= min(b.open, b.close) for b in bars)


def test_sample_is_marked_synthetic(sample_csv):
    assert "SYNTHETIC" in sample_csv.read_text(encoding="utf-8").splitlines()[0]


def test_load_case_insensitive_and_sorted(write_csv):
    path = write_csv(
        "DateTime,Open,High,Low,Close,Volume\n"
        "2026-03-02 09:15,10,11,9,10.5,100\n"
        "2026-03-02 09:00,9,10,8,9.5,90\n"
    )
    bars = load_ohlcv_csv(path)
    assert [b.time.minute for b in bars] == [0, 15]


def test_load_missing_file(tmp_path):
    with pytest.raises(DataError, match="not found"):
        load_ohlcv_csv(tmp_path / "nope.csv")


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "empty"),
        ("datetime,open,high,low,close\n2026-03-02 09:00,1,2,1,2\n", "missing column"),
        (HEADER + "2026-03-02 09:00,1,2,1,abc,5\n", "not numeric"),
        (HEADER + "not-a-date,1,2,1,2,5\n", "cannot parse datetime"),
        (HEADER + "2026-03-02 09:00,5,4,1,3,5\n", "bracket"),
        (HEADER + "2026-03-02 09:00,-1,2,1,2,5\n", "positive"),
        (HEADER + "2026-03-02 09:00,1,2,1,2,-5\n", "volume"),
        (HEADER + "2026-03-02 09:00,1,2\n", "expected"),
        (HEADER, "no data rows"),
        (HEADER + "2026-03-02 09:00,1,2,1,2,5\n2026-03-02 09:00,1,2,1,2,5\n", "duplicate"),
    ],
)
def test_load_errors(write_csv, text, message):
    with pytest.raises(DataError, match=message):
        load_ohlcv_csv(write_csv(text))


def test_symbol_validation():
    assert validate_symbol("SIM2605") == "SIM2605"
    for bad in ["", "bad symbol", "x" * 33, "a/b"]:
        with pytest.raises(DataError):
            validate_symbol(bad)


# ----- resampling --------------------------------------------------------- #

def test_resample_to_1h():
    rows = [
        (10, 12, 9, 11, 100),
        (11, 15, 10, 14, 200),
        (14, 14, 8, 9, 300),
        (9, 10, 7, 8, 400),
        (8, 9, 6, 7, 500),
    ]
    bars = make_bars(rows)
    hourly = resample(bars, 60)
    assert len(hourly) == 2
    first = hourly[0]
    assert first.time == datetime(2026, 3, 2, 9, 0)
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 15, 7, 8, 1000)
    second = hourly[1]
    assert second.time == datetime(2026, 3, 2, 10, 0)
    assert (second.open, second.close, second.volume) == (8, 7, 500)


def test_resample_4h_alignment():
    bars = make_bars([(1, 2, 1, 2, 1)] * 20, start=datetime(2026, 3, 2, 9, 0))
    four = resample(bars, 240)
    assert [b.time.hour for b in four] == [8, 12]


def test_resample_does_not_merge_across_days():
    a = make_bars([(1, 2, 1, 2, 1)], start=datetime(2026, 3, 2, 22, 0))
    b = make_bars([(1, 2, 1, 2, 1)], start=datetime(2026, 3, 3, 9, 0))
    assert len(resample(a + b, 240)) == 2


def test_resample_invalid_minutes():
    with pytest.raises(ValueError):
        resample([], 0)


def test_summary_timeframe_counts(sample_csv):
    summary = build_summary(load_ohlcv_csv(sample_csv), "SIM2605")
    frames = summary["timeframes"]
    assert list(frames) == ["15m", "1H", "4H"]
    assert frames["15m"]["bars"] == 192
    assert frames["4H"]["bars"] < frames["1H"]["bars"] < frames["15m"]["bars"]
    for tf in frames.values():
        assert tf["total_volume"] == frames["15m"]["total_volume"]
        assert tf["high"] == frames["15m"]["high"]
        assert tf["low"] == frames["15m"]["low"]


# ----- indicators --------------------------------------------------------- #

def test_true_range_includes_gaps():
    bars = make_bars([(10, 11, 9, 10, 1), (12, 13, 12, 12.5, 1), (12, 12.5, 11, 11.5, 1)])
    assert true_ranges(bars) == [2, 3, 1.5]


def test_atr_wilder_manual():
    # Constant range of 2 for the first bars, then a wider bar.
    rows = [(10, 11, 9, 10, 1)] * 14 + [(10, 14, 8, 10, 1)]
    bars = make_bars(rows)
    assert atr(bars, 14) == pytest.approx((2 * 13 + 6) / 14)
    assert atr(bars[:13], 14) is None
    assert atr(bars[:14], 14) == pytest.approx(2)


def test_realized_volatility_manual():
    closes = [100, 110, 99, 105]
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    mean = sum(rets) / len(rets)
    expected = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1))
    assert realized_volatility(closes) == pytest.approx(expected)
    assert realized_volatility([100, 101]) is None


def test_sma_series_and_slope():
    values = list(range(1, 26))  # linear -> SMA increases by 1 per step
    smas = sma_series(values, 20)
    assert len(smas) == 6
    assert smas[0] == pytest.approx(10.5)
    assert smas[-1] == pytest.approx(15.5)
    assert sma_slope_pct(values, 20, 3) == pytest.approx((15.5 / 12.5 - 1) * 100)
    assert sma_slope_pct(values[:21], 20, 3) is None


def test_percentile_rank():
    assert percentile_rank([1, 2, 3, 4], 3) == 75
    assert percentile_rank([1, 2, 3, 4], 10) == 100
    with pytest.raises(ValueError):
        percentile_rank([], 1)


def test_swing_levels():
    highs = [1, 2, 5, 3, 2, 3, 6, 4, 1]
    rows = [(h - 0.5, h, h - 1, h - 0.5, 1) for h in highs]
    bars = make_bars(rows)
    sh, sl = swing_levels(bars, lookback=2, limit=5)
    assert [s["price"] for s in sh] == [5, 6]
    assert sl == [] or all("price" in s for s in sl)


def test_return_and_range_pct():
    bars = make_bars([(100, 105, 95, 102, 10), (102, 110, 100, 108, 20)])
    tf = build_summary(bars, "SIM2605")["timeframes"]["15m"]
    assert tf["return_pct"] == pytest.approx(8.0)
    assert tf["range_pct"] == pytest.approx(15.0)
    assert tf["change"] == pytest.approx(8.0)
