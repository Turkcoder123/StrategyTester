"""Collect the useful free Dukascopy XAUUSD historical datasets.

Downloads BID/ASK M1 candles and raw BID/ASK quote ticks with quote-side
volumes. All timestamps are UTC; no API key or third-party package is needed.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from . import dukascopy, dukascopy_ticks

UTC = dt.timezone.utc


def _next_candle_start(data_dir: Path, requested: dt.datetime, side: str) -> dt.datetime:
    latest = dukascopy.latest_timestamp(data_dir, side)
    if not latest:
        return requested
    existing_next = dt.datetime.fromtimestamp(latest / 1000, UTC) + dt.timedelta(minutes=1)
    return max(requested, existing_next)


def _next_tick_start(data_dir: Path, requested: dt.datetime) -> dt.datetime:
    last = dukascopy_ticks.status(data_dir).get("last")
    if not last:
        return requested
    parsed = dt.datetime.fromisoformat(last.replace("Z", "+00:00")).astimezone(UTC)
    return max(requested, parsed + dt.timedelta(milliseconds=1))


def collect_xauusd(
    data_dir: Path,
    start: dt.datetime,
    end: dt.datetime | None = None,
    include_ticks: bool = True,
    tick_start: dt.datetime | None = None,
    timeout: float = 60.0,
    tick_pause: float = 0.0,
    workers: int = 4,
) -> dict:
    """Incrementally collect BID/ASK M1 and optional historical quote ticks."""
    start = start.astimezone(UTC)
    end = (end or dt.datetime.now(UTC)).astimezone(UTC)
    tick_start = (tick_start or start).astimezone(UTC)
    if start >= end:
        raise ValueError("start must be earlier than end")
    if tick_start >= end:
        raise ValueError("tick_start must be earlier than end")
    if timeout <= 0 or tick_pause < 0 or not 1 <= tick_workers <= 32:
        raise ValueError("timeout must be positive, tick_pause non-negative, and tick_workers between 1 and 32")
    if not 1 <= workers <= 16:
        raise ValueError("workers must be between 1 and 16")

    report = {
        "instrument": "XAUUSD",
        "provider": "Dukascopy",
        "free": True,
        "api_key_required": False,
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "datasets": {},
        "limitations": [
            "Dukascopy quote-side volume is not centralized executed trade volume.",
            "Historical Level 2/order-book depth and full time-and-sales are not included.",
            "Missing hourly archives are skipped; availability varies by date.",
        ],
    }

    for label, side in (("m1_bid", "B"), ("m1_ask", "A")):
        cursor = _next_candle_start(data_dir, start, side)
        print(f"\\n[{label.upper()}] Preparing {cursor:%Y-%m-%d %H:%M} -> {end:%Y-%m-%d %H:%M} UTC", flush=True)
        if cursor >= end:
            added = 0
            print(f"[{label.upper()}] Already up to date (100%).", flush=True)
        else:
            target_seconds = max(1.0, (end - cursor).total_seconds())

            def show_progress(current, target, fetched, pages):
                elapsed_seconds = max(0.0, (current - cursor).total_seconds())
                percent = min(100.0, elapsed_seconds / target_seconds * 100.0)
                print(
                    f"\\r[{label.upper()}] {percent:6.2f}% | "
                    f"{current:%Y-%m-%d %H:%M} / {target:%Y-%m-%d %H:%M} UTC | "
                    f"{fetched:,} candles fetched | page {pages}",
                    end="", flush=True,
                )

            rows = dukascopy.fetch_range(
                cursor, end, side=side, timeout=timeout, progress=show_progress
            )
            if rows:
                print(flush=True)
            added = dukascopy.store_rows(data_dir, rows, side=side)
            print(f"[{label.upper()}] Saved {added:,} new candles.", flush=True)
        report["datasets"][label] = {
            "rows_added": added,
            "stored_status": dukascopy.status(data_dir, side),
        }

    if include_ticks:
        cursor = _next_tick_start(data_dir, tick_start)
        if cursor >= end:
            hours, added = 0, 0
        else:
            hours, added = dukascopy_ticks.download_range(
                data_dir, cursor, end, timeout=timeout, pause=tick_pause, workers=workers
            )
        report["datasets"]["ticks"] = {
            "requested_start_utc": tick_start.isoformat(),
            "hourly_archives_checked": hours,
            "rows_added": added,
            "stored_status": dukascopy_ticks.status(data_dir),
        }
    else:
        report["datasets"]["ticks"] = {"skipped": True}

    return report
