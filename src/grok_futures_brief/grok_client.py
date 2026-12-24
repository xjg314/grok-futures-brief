"""Minimal OpenAI-compatible client for the xAI Grok chat completions API.

Uses only urllib from the standard library. The API key is read from the
XAI_API_KEY environment variable at call time and is never logged, stored or
included in error messages.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from . import __version__

DEFAULT_BASE_URL = "https://api.x.ai/v1"
CHAT_PATH = "/chat/completions"
DEFAULT_MODEL = "grok-4"
API_KEY_ENV = "XAI_API_KEY"
DEFAULT_TIMEOUT = 60.0

SYSTEM_PROMPT = (
    "You are a careful market-data analyst. You receive a structured, "
    "pre-computed multi-timeframe statistical summary of futures OHLCV bars. "
    "Write a concise, neutral brief that describes what the numbers show: "
    "trend and momentum across the 15m, 1H and 4H timeframes, volatility, "
    "volume participation, and nearby swing highs/lows that act as reference "
    "levels. Use only the supplied figures, quote them accurately, and say "
    "when a metric is unavailable. Do not invent data, do not give trading "
    "advice, price targets or buy/sell recommendations. Format the answer as "
    "Markdown with the sections: Overview, Multi-timeframe structure, "
    "Volatility and volume, Reference levels, Caveats."
)


class GrokError(RuntimeError):
    """Raised for configuration, network or response errors."""


def build_messages(summary: dict) -> list[dict]:
    """Build the system/user messages sent to Grok (also shown in dry-run)."""
    payload = json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False)
    user = (
        f"Symbol: {summary.get('symbol', 'UNKNOWN')}\n"
        "Below is the structured multi-timeframe summary computed locally from "
        "the input OHLCV file. Produce the brief as instructed.\n\n"
        + payload
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def build_request_body(summary: dict, model: str = DEFAULT_MODEL, temperature: float = 0.2) -> dict:
    return {
        "model": model,
        "messages": build_messages(summary),
        "temperature": temperature,
        "stream": False,
    }


# --------------------------------------------------------------------------- #
# Offline rendering
# --------------------------------------------------------------------------- #

def _fmt(value, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:,.{digits}f}{suffix}"
    return f"{value}{suffix}"


def _levels(levels: list[dict]) -> str:
    if not levels:
        return "none detected"
    return ", ".join(f"{lv['price']:g} ({lv['time']})" for lv in levels)


def render_markdown_brief(summary: dict, model: str = DEFAULT_MODEL) -> str:
    """Render a deterministic, fully offline Markdown brief from the summary."""
    sym = summary["symbol"]
    frames = summary["timeframes"]
    lines: list[str] = []
    lines.append(f"# {sym} multi-timeframe brief (dry-run)")
    lines.append("")
    lines.append(
        "> Offline dry-run: this brief was rendered locally from computed statistics. "
        f"No request was sent to Grok (configured model: {model})."
    )
    lines.append("")
    lines.append("## Overview")
    lines.append("")
    lines.append(
        f"- Input: {summary['input_bars']} bars"
        + (f" ({summary['input_bar_minutes']}m spacing)" if summary.get("input_bar_minutes") else "")
        + f", {summary['first_bar']} to {summary['last_bar']}"
    )
    lines.append(f"- Last close: {_fmt(summary['last_close'])}")
    for note in summary.get("notes", []):
        lines.append(f"- Note: {note}")
    lines.append("")
    lines.append("## Multi-timeframe structure")
    lines.append("")
    lines.append("| Timeframe | Bars | Return % | Range % | SMA20 | SMA20 slope % | Trend | Close vs SMA20 |")
    lines.append("|---|---:|---:|---:|---:|---:|---|---|")
    for label, tf in frames.items():
        lines.append(
            f"| {label} | {tf['bars']} | {_fmt(tf['return_pct'])} | {_fmt(tf['range_pct'])} | "
            f"{_fmt(tf['sma20'])} | {_fmt(tf['sma20_slope_pct'], 3)} | {tf['sma_trend']} | "
            f"{tf['close_vs_sma20'] or 'n/a'} |"
        )
    lines.append("")
    for label, tf in frames.items():
        ret = tf["return_pct"] or 0
        move = f"gained {abs(ret):.2f}%" if ret > 0 else f"lost {abs(ret):.2f}%" if ret < 0 else "was unchanged"
        if tf["sma20"] is None:
            sma_text = "SMA20 is unavailable (fewer than 20 bars)"
        else:
            sma_text = f"the SMA20 is {tf['sma_trend']} and the last close is {tf['close_vs_sma20']} the SMA20"
        lines.append(
            f"- **{label}**: from {tf['start']} to {tf['end']}, price {move} "
            f"(open {_fmt(tf['open'])} -> close {_fmt(tf['close'])}); {sma_text}."
        )
    lines.append("")
    lines.append("## Volatility and volume")
    lines.append("")
    lines.append("| Timeframe | ATR(14) | ATR(14) % | Realized vol % (per bar) | Last volume | Last volume percentile |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for label, tf in frames.items():
        lines.append(
            f"| {label} | {_fmt(tf['atr14'])} | {_fmt(tf['atr14_pct'])} | {_fmt(tf['realized_vol_pct'], 3)} | "
            f"{_fmt(tf['last_volume'], 0)} | {_fmt(tf['last_volume_percentile'], 1)} |"
        )
    lines.append("")
    lines.append("## Reference levels")
    lines.append("")
    for label, tf in frames.items():
        lines.append(
            f"- **{label}**: period high {_fmt(tf['high'])}, period low {_fmt(tf['low'])}; "
            f"recent swing highs: {_levels(tf['swing_highs'])}; recent swing lows: {_levels(tf['swing_lows'])}."
        )
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    lines.append("- Statistics are descriptive and computed only from the supplied bars.")
    lines.append("- Swing levels are fractal pivots and are reference points, not signals.")
    lines.append("- This brief is informational and is not trading advice.")
    lines.append("")
    lines.append("<details><summary>Metric definitions</summary>")
    lines.append("")
    for key, text in summary.get("definitions", {}).items():
        lines.append(f"- {key}: {text}")
    lines.append("")
    lines.append("</details>")
    lines.append("")
    return "\n".join(lines)


def build_dry_run_document(summary: dict, model: str = DEFAULT_MODEL) -> dict:
    """JSON document returned by --dry-run --format json."""
    return {
        "mode": "dry-run",
        "model": model,
        "endpoint": DEFAULT_BASE_URL + CHAT_PATH,
        "summary": summary,
        "request": build_request_body(summary, model=model),
        "brief_markdown": render_markdown_brief(summary, model=model),
    }


# --------------------------------------------------------------------------- #
# Live API call
# --------------------------------------------------------------------------- #

Transport = Callable[[urllib.request.Request, float], bytes]


def _default_transport(request: urllib.request.Request, timeout: float) -> bytes:
    with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - fixed https endpoint
        return resp.read()


def call_grok(
    summary: dict,
    model: str = DEFAULT_MODEL,
    *,
    api_key: str | None = None,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT,
    transport: Transport | None = None,
) -> str:
    """Send the summary to Grok and return the assistant message content."""
    key = api_key if api_key is not None else os.environ.get(API_KEY_ENV, "")
    if not key:
        raise GrokError(f"{API_KEY_ENV} is not set; export it or use --dry-run for an offline brief")
    body = json.dumps(build_request_body(summary, model=model)).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + CHAT_PATH,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {key}",
            "User-Agent": f"grok-futures-brief/{__version__}",
        },
    )
    send = transport or _default_transport
    try:
        raw = send(request, timeout)
    except urllib.error.HTTPError as exc:
        raise GrokError(f"Grok API returned HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise GrokError(f"could not reach Grok API: {exc.reason}") from None
    except TimeoutError:
        raise GrokError("Grok API request timed out") from None
    try:
        data = json.loads(raw.decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, UnicodeDecodeError):
        raise GrokError("unexpected response format from Grok API") from None
    if not isinstance(content, str):
        raise GrokError("unexpected response format from Grok API")
    return content
