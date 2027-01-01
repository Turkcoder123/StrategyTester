"""Dukascopy XAU/USD one-minute candle downloader.

The module uses only the Python standard library. All timestamps are UTC.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import random
import string
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable

BASE_URL = "https://freeserv.dukascopy.com/2.0/index.php"
INSTRUMENT = "XAU/USD"
INTERVAL = "1MIN"
PAGE_LIMIT = 30_000
COLUMNS = ("timestamp", "open", "high", "low", "close", "volume")
UTC = dt.timezone.utc
DEFAULT_START = dt.datetime(2010, 1, 1, tzinfo=UTC)


class FeedError(RuntimeError):
    """Raised when Dukascopy returns unusable data or a request fails."""


def utc_now_minute() -> dt.datetime:
    """Return the current UTC time rounded down to a minute."""
    return dt.datetime.now(UTC).replace(second=0, microsecond=0)


def parse_date(value: str) -> dt.datetime:
    """Parse an ISO date or datetime and normalize it to UTC."""
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "date must use YYYY-MM-DD or ISO datetime format"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).replace(second=0, microsecond=0)


def unwrap_jsonp(body: str) -> str:
    """Remove the callback wrapper used by the Dukascopy chart endpoint."""
    body = body.strip()
    left, right = body.find("("), body.rfind(")")
    if left >= 0 and right > left:
        return body[left + 1:right].strip()
    return body


def parse_payload(body: str) -> list[list]:
    """Decode the JSON/JSONP response into a list of candle rows."""
    try:
        payload = json.loads(unwrap_jsonp(body))
    except (TypeError, ValueError) as exc:
        raise FeedError(f"invalid Dukascopy response: {exc}") from exc
    if isinstance(payload, dict):
        payload = payload.get("updated") or payload.get("data") or []
    if not isinstance(payload, list):
        raise FeedError("unexpected Dukascopy payload: expected a list")
    return payload


def request_url(start_ms: int, side: str, limit: int = PAGE_LIMIT) -> str:
    """Build a request URL beginning at the supplied Unix millisecond."""
    callback = "_callbacks_" + "".join(
        random.choices(string.ascii_letters + string.digits, k=10)
    )
    params = {
        "path": "chart/json3",
        "splits": "true",
        "stocks": "true",
        "time_direction": "N",
        "jsonp": callback,
        "last_update": str(int(start_ms)),
        "offer_side": side,
        "instrument": INSTRUMENT,
        "interval": INTERVAL,
        "limit": str(int(limit)),
    }
    return BASE_URL + "?" + urllib.parse.urlencode(params)


def fetch_page(start_ms: int, side: str = "B", timeout: float = 20.0,
               retries: int = 3) -> list[list]:
    """Fetch one page, retrying transient network and decoding errors."""
    last_error = None
    for attempt in range(max(1, retries)):
        try:
            request = urllib.request.Request(
                request_url(start_ms, side),
                headers={
                    "User-Agent": "Mozilla/5.0 StrategyTester/0.1",
                    "Referer": "https://freeserv.dukascopy.com/2.0/",
                },
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                rows = parse_payload(response.read().decode("utf-8", "replace"))
            usable = []
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) < 6:
                    continue
                try:
                    stamp = int(row[0])
                    values = [float(value) for value in row[1:6]]
                except (TypeError, ValueError, OverflowError):
                    continue
                usable.append([stamp, *values])
            if rows and not usable:
                raise FeedError("Dukascopy returned rows without usable prices")
            return usable
        except (OSError, FeedError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt + 1 < max(1, retries):
                time.sleep(min(2 ** attempt, 8))
    raise FeedError(f"Dukascopy request failed: {last_error}")


def fetch_range(start: dt.datetime, end: dt.datetime, side: str = "B",
                timeout: float = 20.0,
                progress: Callable[[dt.datetime, dt.datetime, int, int], None] | None = None) -> list[list]:
    """Fetch candles in [start, end), paging forward without duplicates."""
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    cursor = start_ms
    seen: set[int] = set()
    result: list[list] = []
    total_pages = 0

    while cursor < end_ms:
        rows = fetch_page(cursor, side=side, timeout=timeout)
        if not rows:
            break
        newest = cursor
        for row in rows:
            stamp = int(row[0])
            newest = max(newest, stamp)
            if start_ms <= stamp < end_ms and stamp not in seen:
                seen.add(stamp)
                result.append(row)
        total_pages += 1
        if progress:
            progress(dt.datetime.fromtimestamp(min(newest + 60_000, end_ms) / 1000, UTC), end, len(result), total_pages)
        if newest < cursor or newest == cursor:
            break
        cursor = newest + 60_000
        if len(rows) < 2 or cursor >= end_ms:
            break
        time.sleep(0.15)

    return sorted(result, key=lambda row: int(row[0]))


def _month_path(data_dir: Path, stamp_ms: int, side: str) -> Path:
    when = dt.datetime.fromtimestamp(stamp_ms / 1000, UTC)
    folder = data_dir / "xauusd"
    if side == "A":
        folder = folder / "ask"
    return folder / f"xauusd_1m_{when:%Y-%m}.csv"


def _read_last_timestamp(path: Path) -> int:
    """Read the last CSV row's timestamp; return zero for an empty file."""
    if not path.exists() or path.stat().st_size == 0:
        return 0
    with path.open("r", encoding="utf-8", newline="") as handle:
        last = None
        for row in csv.DictReader(handle):
            last = row.get("timestamp")
    if not last:
        return 0
    try:
        parsed = dt.datetime.strptime(last, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        return int(parsed.timestamp() * 1000)
    except ValueError:
        raise FeedError(f"invalid timestamp at end of {path}")


def store_rows(data_dir: Path, rows: Iterable[list], side: str = "B") -> int:
    """Append sorted unique candles to monthly CSVs; never duplicate a minute."""
    grouped: dict[Path, list[list]] = defaultdict(list)
    for row in rows:
        grouped[_month_path(data_dir, int(row[0]), side)].append(row)

    added = 0
    for path, month_rows in sorted(grouped.items(), key=lambda item: str(item[0])):
        path.parent.mkdir(parents=True, exist_ok=True)
        exists = path.exists() and path.stat().st_size > 0
        last_ms = _read_last_timestamp(path) if exists else 0
        unique = {}
        for row in month_rows:
            stamp = int(row[0])
            if stamp > last_ms:
                unique[stamp] = row
        if not unique:
            continue
        mode = "a" if exists else "w"
        with path.open(mode, encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            if not exists:
                writer.writerow(COLUMNS)
            for stamp in sorted(unique):
                when = dt.datetime.fromtimestamp(stamp / 1000, UTC)
                row = unique[stamp]
                writer.writerow([
                    when.strftime("%Y-%m-%d %H:%M:%S"),
                    *[format(float(value), ".10g") for value in row[1:6]],
                ])
                added += 1
    return added


def latest_timestamp(data_dir: Path, side: str = "B") -> int:
    """Find the newest timestamp among stored monthly CSV files."""
    folder = data_dir / "xauusd"
    if side == "A":
        folder = folder / "ask"
    if not folder.exists():
        return 0
    latest = 0
    for path in folder.glob("xauusd_1m_????-??.csv"):
        latest = max(latest, _read_last_timestamp(path))
    return latest


def run_once(data_dir: Path, since: dt.datetime | None = None,
             side: str = "B", timeout: float = 20.0,
             progress: Callable[[dt.datetime, dt.datetime, int, int], None] | None = None) -> int:
    """Download missing candles and return the number of rows stored."""
    last_ms = latest_timestamp(data_dir, side)
    if last_ms:
        start = dt.datetime.fromtimestamp(last_ms / 1000, UTC) + dt.timedelta(minutes=1)
    elif since is not None:
        start = since
    else:
        start = DEFAULT_START
    end = utc_now_minute()
    if start >= end:
        return 0
    def show_progress(current: dt.datetime, target: dt.datetime, fetched: int, pages: int) -> None:
        total_seconds = max(1.0, (target - start).total_seconds())
        done_seconds = max(0.0, min(total_seconds, (current - start).total_seconds()))
        percent = min(100.0, done_seconds / total_seconds * 100)
        print(f"\\rDownloading BID/ASK M1: {percent:6.2f}% | {current:%Y-%m-%d %H:%M} / {target:%Y-%m-%d %H:%M} UTC | {fetched:,} candles fetched | page {pages}", end="", flush=True)
    rows = fetch_range(start, end, side=side, timeout=timeout, progress=progress or show_progress)
    if rows:
        print(flush=True)
    return store_rows(data_dir, rows, side)


def status(data_dir: Path, side: str) -> dict:
    """Return an offline summary of stored data."""
    folder = data_dir / "xauusd"
    if side == "A":
        folder = folder / "ask"
    paths = sorted(folder.glob("xauusd_1m_????-??.csv")) if folder.exists() else []
    total = 0
    first = last = None
    for path in paths:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                total += 1
                first = first or row.get("timestamp")
                last = row.get("timestamp")
    return {"files": len(paths), "rows": total, "first": first, "last": last,
            "side": "ASK" if side == "A" else "BID", "directory": str(folder)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download XAU/USD 1-minute candles from Dukascopy."
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--since", type=parse_date, default=None,
                        help="initial UTC date; used only when no data exists")
    parser.add_argument("--offer-side", choices=("BID", "ASK"), default="BID")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--loop", action="store_true",
                        help="repeat incremental updates until interrupted")
    parser.add_argument("--interval", type=float, default=15.0,
                        help="minutes between loop updates (default: 15)")
    parser.add_argument("--status", action="store_true",
                        help="show stored data without accessing the network")
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv: list[str] | None = None,
         on_update: Callable[[Path, int, str], None] | None = None) -> int:
    """Run the updater; optional callback runs after each successful update."""
    args = build_parser().parse_args(argv)
    if args.interval <= 0 or args.timeout <= 0:
        print("interval and timeout must be positive", file=sys.stderr)
        return 2
    side = "A" if args.offer_side == "ASK" else "B"
    if args.status:
        print(json.dumps(status(args.data_dir, side), indent=2))
        return 0

    def update() -> None:
        added = run_once(args.data_dir, args.since, side, args.timeout)
        if on_update is not None and added:
            on_update(args.data_dir, added, side)
        if not args.quiet:
            print(f"Stored {added:,} new XAUUSD M1 candles." if added
                  else "XAUUSD data is already up to date.", flush=True)

    try:
        if not args.loop:
            update()
            return 0
        while True:
            started = time.monotonic()
            try:
                update()
            except (FeedError, OSError) as exc:
                print(f"Update failed: {exc}", file=sys.stderr, flush=True)
            elapsed = time.monotonic() - started
            time.sleep(max(1.0, args.interval * 60 - elapsed))
    except (FeedError, OSError) as exc:
        print(f"Update failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
