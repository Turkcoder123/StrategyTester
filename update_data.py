#!/usr/bin/env python3
"""Download XAUUSD M1 data and refresh dashboard timeframes after each update."""

import sys
from pathlib import Path

# Support direct execution from a fresh checkout without requiring installation.
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from strategytester.data.dukascopy import main


def refresh_dashboard_cache(data_dir: Path, added: int, side: str) -> None:
    """Refresh the derived BID cache in this CLI process, never in an HTTP request."""
    if not added or side != "B":
        return
    try:
        # Importing server exposes cache functions only; it does not start the web server.
        import server
        counts = server.rebuild_candle_cache(data_dir)
        print(f"[CACHE] Dashboard timeframes refreshed after {added:,} new M1 candles: "
              + ", ".join(f"{tf}m={count:,}" for tf, count in counts.items()),
              flush=True)
    except Exception as exc:
        # The dashboard retains its last good snapshot and schedules a background rebuild.
        print(f"[CACHE] Refresh failed; dashboard will rebuild asynchronously: {exc}",
              file=sys.stderr, flush=True)


if __name__ == "__main__":
    raise SystemExit(main(on_update=refresh_dashboard_cache))
