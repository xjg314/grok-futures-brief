# grok-futures-brief

Turn futures OHLCV bars into a **structured multi-timeframe summary** and a **readable brief written by Grok**.

The tool loads 15-minute bars from a CSV file, resamples them into 1-hour and 4-hour bars, computes a compact set of descriptive statistics for each timeframe, and asks Grok (via the OpenAI-compatible xAI API) to write a neutral Markdown brief from those numbers. A fully offline dry-run mode renders the same brief locally, so you can try everything without an API key or network access.

- Zero runtime dependencies: Python standard library only
- Python 3.10+
- Deterministic statistics that are easy to unit-test
- Offline dry-run mode that also shows the exact request body that would be sent to Grok
- Markdown or JSON output

> The bundled sample data is **synthetic** (randomly generated for the fictional symbol SIM2605). Output is informational and is **not trading advice**.

## Installation

~~~bash
git clone https://github.com/<your-account>/grok-futures-brief.git
cd grok-futures-brief
pip install .
~~~

Or run it straight from a checkout without installing:

~~~bash
PYTHONPATH=src python3 -m grok_futures_brief --help
~~~

## Quick start (offline)

~~~bash
grok-futures-brief analyze --input examples/sample_ohlcv_15m.csv --symbol SIM2605 --dry-run
~~~

Example excerpt of the output:

~~~text
# SIM2605 multi-timeframe brief (dry-run)

> Offline dry-run: this brief was rendered locally from computed statistics. No request was sent to Grok (configured model: grok-4).

## Multi-timeframe structure

| Timeframe | Bars | Return % | Range % | SMA20 | SMA20 slope % | Trend | Close vs SMA20 |
|---|---:|---:|---:|---:|---:|---|---|
| 15m | 192 | ... | ... | ... | ... | ... | ... |
| 1H  |  56 | ... | ... | ... | ... | ... | ... |
| 4H  |  24 | ... | ... | ... | ... | ... | ... |
~~~

JSON output, including the computed summary and the request that would be sent:

~~~bash
grok-futures-brief analyze --input examples/sample_ohlcv_15m.csv --symbol SIM2605 --dry-run --format json
~~~

Append the request preview to the Markdown output:

~~~bash
grok-futures-brief analyze --input examples/sample_ohlcv_15m.csv --symbol SIM2605 --dry-run --show-prompt
~~~

## Using Grok

Set your xAI API key in the environment, then drop the dry-run flag:

~~~bash
export XAI_API_KEY=...        # your key; never commit it
grok-futures-brief analyze --input examples/sample_ohlcv_15m.csv --symbol SIM2605 --model grok-4
~~~

The request is sent to https://api.x.ai/v1/chat/completions. The key is read from the XAI_API_KEY environment variable at call time and is never written to output or logs. If the key is missing, the command exits with a clear error and suggests dry-run.

The system prompt instructs the model to use only the supplied figures, to say when a metric is unavailable, and not to give trading advice.

## Command reference

~~~text
grok-futures-brief analyze --input PATH --symbol SYMBOL
                           [--format md|json] [--dry-run]
                           [--model MODEL] [--out PATH] [--show-prompt]
~~~

| Option | Description |
|---|---|
| --input, -i | OHLCV CSV file (required) |
| --symbol, -s | Symbol label used in the brief (required) |
| --format, -f | md (default) or json |
| --dry-run | Render offline; no network call and no API key needed |
| --model | Grok model name (default: grok-4) |
| --out, -o | Write output to a file instead of stdout |
| --show-prompt | With dry-run Markdown output, append the request body preview |

Exit codes: 0 success, 1 input/data/API error, 2 usage error.

## Input format

A CSV file with a header row and these columns (case-insensitive):

~~~csv
datetime,open,high,low,close,volume
2026-03-02 09:00:00,3500,3507,3497,3500,2330
~~~

- datetime accepts YYYY-MM-DD HH:MM:SS, YYYY-MM-DD HH:MM, or ISO format with T.
- Lines starting with # are ignored (the sample uses one to mark the data as synthetic).
- Rows are sorted by time. Duplicate timestamps, non-numeric values, non-positive prices, negative volume, and bars whose high/low do not bracket open/close are rejected with a line-numbered error.
- The tool is tuned for 15-minute input bars. Other spacings are detected and reported in the notes; timeframes finer than the input spacing are skipped.

## Metrics

For each of 15m, 1H and 4H:

| Metric | Definition |
|---|---|
| return_pct | (last close / first open - 1) x 100 |
| range_pct | (period high - period low) / first open x 100 |
| atr14 | Wilder ATR(14), seeded with the mean of the first 14 true ranges |
| realized_vol_pct | Sample standard deviation of close-to-close log returns, per bar, x 100 |
| sma20, sma20_slope_pct | SMA(20) of closes and its percent change over the last 3 SMA values |
| sma_trend | rising / falling when the slope is above +0.1% / below -0.1%, otherwise flat |
| last_volume_percentile | Share of bars whose volume is less than or equal to the latest bar's volume (0-100) |
| swing_highs / swing_lows | Fractal pivots with 2 bars on each side; the 3 most recent are reported |

Resampling uses clock-aligned buckets (aligned to midnight of each bar's date): open is the first open, high/low are the extremes, close is the last close, and volume is the sum.

## Project layout

~~~text
grok-futures-brief/
├── src/grok_futures_brief/
│   ├── __init__.py
│   ├── __main__.py        # python -m grok_futures_brief
│   ├── cli.py             # argument parsing and output
│   ├── metrics.py         # CSV loading, resampling, indicators, summary
│   └── grok_client.py     # prompt building, offline rendering, xAI API call
├── examples/
│   └── sample_ohlcv_15m.csv
├── tests/
├── pyproject.toml
├── LICENSE
└── README.md
~~~

## Development

~~~bash
pip install -e ".[dev]"
PYTHONPATH=src python3 -m pytest -v
~~~

All API tests use mocked transports; the test suite never contacts the network.

## Limitations

- Descriptive statistics only; there is no forecasting and no signal generation.
- Session gaps are treated like any other gap between bars; buckets follow clock time.
- Live brief quality depends on the selected Grok model.

## License

MIT. See [LICENSE](LICENSE).
