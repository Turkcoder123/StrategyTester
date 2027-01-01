#!/usr/bin/env python3
"""Download XAUUSD M1 data and refresh the dashboard cache after successful updates."""

import argparse
import sys
from pathlib import Path

# Support direct execution from a fresh checkout without requiring installation.
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from strategytester.data.dukascopy import main


def _cache_refresh_args(argv):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--offer-side", choices=("BID", "ASK"), default="BID")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--loop", action="store_true")
    args, _ = parser.parse_known_args(argv)
    return args


if __name__ == "__main__":
    options = _cache_refresh_args(sys.argv[1:])
    # Import the dashboard cache helper without starting the HTTP server.
    import server

    before = server._data_signature(options.data_dir) if (
        not options.status and not options.loop and options.offer_side == "BID"
    ) else None

    exit_code = main()

    # Cache work runs in this CLI process, never in a dashboard HTTP request.
    # The dashboard continues serving its last ready snapshot while this runs.
    if exit_code == 0 and before is not None:
        after = server._data_signature(options.data_dir)
        if after != before:
            try:
                server.rebuild_candle_cache(options.data_dir)
                print("[CACHE] Dashboard timeframes are ready.", flush=True)
            except Exception as exc:
                print(f"[CACHE] Refresh failed; dashboard will rebuild asynchronously: {exc}",
                      file=sys.stderr, flush=True)

    raise SystemExit(exit_code)
