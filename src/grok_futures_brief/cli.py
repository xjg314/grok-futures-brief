"""Command-line interface for grok-futures-brief."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .grok_client import (
    DEFAULT_MODEL,
    GrokError,
    build_dry_run_document,
    call_grok,
    render_markdown_brief,
)
from .metrics import DataError, build_summary, load_ohlcv_csv, validate_symbol


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grok-futures-brief",
        description="Summarize futures OHLCV bars across 15m/1H/4H and produce a structured brief with Grok.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    analyze = sub.add_parser("analyze", help="analyze an OHLCV CSV and produce a brief")
    analyze.add_argument("--input", "-i", required=True, help="path to OHLCV CSV (datetime,open,high,low,close,volume)")
    analyze.add_argument("--symbol", "-s", required=True, help="symbol label, e.g. SIM2605")
    analyze.add_argument("--format", "-f", choices=("md", "json"), default="md", help="output format (default: md)")
    analyze.add_argument(
        "--dry-run",
        action="store_true",
        help="offline mode: render the brief locally and show the Grok request without any network call",
    )
    analyze.add_argument("--model", default=DEFAULT_MODEL, help=f"Grok model name (default: {DEFAULT_MODEL})")
    analyze.add_argument("--out", "-o", help="write output to this file instead of stdout")
    analyze.add_argument(
        "--show-prompt",
        action="store_true",
        help="with --dry-run and --format md, also append the exact request body that would be sent",
    )
    return parser


def run_analyze(args: argparse.Namespace) -> str:
    symbol = validate_symbol(args.symbol)
    bars = load_ohlcv_csv(args.input)
    summary = build_summary(bars, symbol)

    if args.dry_run:
        if args.format == "json":
            return json.dumps(build_dry_run_document(summary, model=args.model), indent=2, ensure_ascii=False) + "\n"
        text = render_markdown_brief(summary, model=args.model)
        if args.show_prompt:
            body = build_dry_run_document(summary, model=args.model)["request"]
            text += "\n## Request preview (not sent)\n\n~~~json\n" + json.dumps(body, indent=2, ensure_ascii=False) + "\n~~~\n"
        return text

    content = call_grok(summary, model=args.model)
    if args.format == "json":
        doc = {"mode": "live", "model": args.model, "summary": summary, "brief_markdown": content}
        return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    return content if content.endswith("\n") else content + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "analyze":
            output = run_analyze(args)
        else:  # pragma: no cover - argparse enforces choices
            parser.error(f"unknown command {args.command}")
            return 2
    except (DataError, GrokError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.out:
        try:
            Path(args.out).write_text(output, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {args.out}: {exc.strerror}", file=sys.stderr)
            return 1
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
