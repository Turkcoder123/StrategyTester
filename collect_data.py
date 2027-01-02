#!/usr/bin/env python3
"""Collect free Dukascopy XAUUSD BID/ASK candles and historical quote ticks."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from strategytester.data.collector import collect_xauusd
from strategytester.data import dukascopy, dukascopy_ticks


def parse_date(value: str) -> dt.datetime:
    return dukascopy.parse_date(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect free Dukascopy XAUUSD BID/ASK M1 candles and quote ticks."
    )
    parser.add_argument("--since", type=parse_date,
                        help="UTC start date/time (required unless --status)")
    parser.add_argument("--until", type=parse_date, default=dt.datetime.now(dt.timezone.utc),
                        help="UTC end (exclusive); defaults to now")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--tick-since", type=parse_date,
                        help="optional separate UTC start for tick archives; defaults to --since")
    parser.add_argument("--no-ticks", action="store_true",
                        help="download BID/ASK M1 only; tick history can be very large")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--tick-pause", type=float, default=15.0,
                        help="delay after each hourly tick archive (default: 15s)")
    parser.add_argument("--workers", type=int, default=1,
                        help="parallel tick downloads (1-16; default: 1; increase cautiously)")
    parser.add_argument("--status", action="store_true",
                        help="show current local XAUUSD data inventory without downloading")
    args = parser.parse_args(argv)

    if args.status:
        print(json.dumps({
            "m1_bid": dukascopy.status(args.data_dir, "B"),
            "m1_ask": dukascopy.status(args.data_dir, "A"),
            "ticks": dukascopy_ticks.status(args.data_dir),
        }, indent=2))
        return 0
    if args.since is None:
        parser.error("--since is required; historical tick data can be very large")
    if args.timeout <= 0 or args.tick_pause < 0 or not 1 <= args.workers <= 16:
        parser.error("--timeout must be positive, --tick-pause non-negative, and --workers between 1 and 16")
    try:
        report = collect_xauusd(
            args.data_dir, args.since, args.until,
            include_ticks=not args.no_ticks,
            tick_start=args.tick_since,
            timeout=args.timeout, tick_pause=args.tick_pause, workers=args.workers,
        )
        print("\n" + json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, dukascopy.FeedError,
            dukascopy_ticks.TickFeedError) as exc:
        print(f"Collection failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
