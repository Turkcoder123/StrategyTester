"""Dukascopy historical XAU/USD tick downloader (BI5 archives)."""
from __future__ import annotations
import argparse, csv, datetime as dt, json, lzma, random, struct, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from pathlib import Path
from typing import Iterable

BASE_URL = "https://datafeed.dukascopy.com/datafeed"
INSTRUMENT = "XAUUSD"
UTC = dt.timezone.utc
RECORD = struct.Struct(">IIIff")
PRICE_DIVISOR = 1000.0
COLUMNS = ("timestamp", "bid", "ask", "bid_volume", "ask_volume")

class TickFeedError(RuntimeError):
    """Raised when a tick archive cannot be downloaded or decoded."""

def parse_date(value: str) -> dt.datetime:
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use YYYY-MM-DD or ISO datetime") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)

def archive_url(hour: dt.datetime) -> str:
    hour = hour.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    return f"{BASE_URL}/{INSTRUMENT}/{hour.year}/{hour.month - 1:02d}/{hour.day:02d}/{hour.hour:02d}h_ticks.bi5"

def decode_archive(payload: bytes, hour: dt.datetime) -> list[list]:
    if not payload:
        return []
    try:
        raw = lzma.decompress(payload, format=lzma.FORMAT_ALONE)
    except lzma.LZMAError as exc:
        raise TickFeedError(f"Invalid BI5/LZMA archive: {exc}") from exc
    if len(raw) % RECORD.size:
        raise TickFeedError(f"Tick archive size {len(raw)} is not divisible by {RECORD.size}")
    base = hour.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    rows = []
    for offset, ask_i, bid_i, ask_vol, bid_vol in RECORD.iter_unpack(raw):
        stamp = base + dt.timedelta(milliseconds=offset)
        rows.append([int(stamp.timestamp() * 1000), bid_i / PRICE_DIVISOR,
                     ask_i / PRICE_DIVISOR, bid_vol, ask_vol])
    return rows

def fetch_hour(hour: dt.datetime, timeout: float = 60.0, retries: int = 5) -> list[list]:
    """Fetch one hourly archive with conservative retry handling.

    A 404 means that this particular hour is unavailable. Rate limits and
    server errors are retried, honoring Retry-After when supplied.
    """
    url = archive_url(hour)
    last_error = None
    for attempt in range(max(1, retries)):
        retry_after = None
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 StrategyTester/0.2",
                              "Accept": "application/octet-stream"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return decode_archive(response.read(), hour)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return []
            retry_after = exc.headers.get("Retry-After")
            last_error = f"HTTP {exc.code}"
            # Do not hammer Dukascopy on throttling or temporary server errors.
            if exc.code not in (408, 425, 429, 500, 502, 503, 504):
                raise TickFeedError(f"Non-retryable {last_error} for {url}") from exc
        except (OSError, TickFeedError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt + 1 < retries:
            try:
                delay = min(float(retry_after), 180.0) if retry_after else min(15 * (2 ** attempt), 180)
            except (TypeError, ValueError):
                delay = min(15 * (2 ** attempt), 180)
            delay += random.uniform(0.5, 2.0)
            print(f"\\n[ TICKS ] {last_error}; retry {attempt + 2}/{retries} in {delay:.1f}s", flush=True)
            time.sleep(delay)
    raise TickFeedError(f"Failed to fetch {url}: {last_error}")

def month_path(data_dir: Path, stamp_ms: int) -> Path:
    when = dt.datetime.fromtimestamp(stamp_ms / 1000, UTC)
    return data_dir / "xauusd" / "ticks" / f"xauusd_ticks_{when:%Y-%m}.csv"

def last_timestamp(path: Path) -> int:
    if not path.exists() or path.stat().st_size == 0:
        return 0
    last = None
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            last = row.get("timestamp")
    if not last:
        return 0
    parsed = dt.datetime.fromisoformat(last.replace("Z", "+00:00"))
    return int(parsed.timestamp() * 1000)

def store_rows(data_dir: Path, rows: Iterable[list]) -> int:
    grouped: dict[Path, list[list]] = defaultdict(list)
    for row in rows:
        grouped[month_path(data_dir, int(row[0]))].append(row)
    added = 0
    for path, month_rows in sorted(grouped.items(), key=lambda item: str(item[0])):
        path.parent.mkdir(parents=True, exist_ok=True)
        exists = path.exists() and path.stat().st_size > 0
        last_ms = last_timestamp(path) if exists else -1
        unique = {int(row[0]): row for row in month_rows if int(row[0]) > last_ms}
        if not unique:
            continue
        with path.open("a" if exists else "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            if not exists:
                writer.writerow(COLUMNS)
            for stamp, row in sorted(unique.items()):
                when = dt.datetime.fromtimestamp(stamp / 1000, UTC)
                writer.writerow([when.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                                 *[format(float(value), ".10g") for value in row[1:5]]])
                added += 1
    return added

def download_range(data_dir: Path, start: dt.datetime, end: dt.datetime,
                   timeout: float = 60.0, pause: float = 15.0,
                   workers: int = 1) -> tuple[int, int]:
    """Download hourly archives concurrently, committing each batch in time order.

    A batch is written only after all its hours succeed, so a later hour cannot
    advance the resume timestamp past an earlier failed archive.
    """
    if start >= end:
        raise ValueError("start must be earlier than end")
    if not 1 <= workers <= 16:
        raise ValueError("workers must be between 1 and 16")
    cursor = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    end = end.astimezone(UTC)
    lower, upper = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    total_hours_expected = max(1, int((end - cursor).total_seconds() // 3600) + (1 if (end - cursor).total_seconds() % 3600 else 0))
    total_ticks = total_hours = 0
    batch_size = workers

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="dukascopy-tick") as pool:
        while cursor < end:
            batch = []
            for _ in range(batch_size):
                if cursor >= end:
                    break
                batch.append(cursor)
                cursor += dt.timedelta(hours=1)

            futures = {hour: pool.submit(fetch_hour, hour, timeout, 5) for hour in batch}
            batch_rows = {}
            # Do not write partial batches: a failure can be retried safely.
            for hour in batch:
                rows = futures[hour].result()
                batch_rows[hour] = [r for r in rows if lower <= r[0] < upper]

            for hour in batch:
                total_ticks += store_rows(data_dir, batch_rows[hour])
                total_hours += 1
                if pause:
                    time.sleep(pause)
                percent = min(100.0, total_hours / total_hours_expected * 100)
                print(f"\\rDownloading tick archives: {percent:6.2f}% | {total_hours:,}/{total_hours_expected:,} hours | {total_ticks:,} new ticks | workers {workers} | current {hour:%Y-%m-%d %H:%M} UTC", end="", flush=True)

    return total_hours, total_ticks

def status(data_dir: Path) -> dict:
    folder = data_dir / "xauusd" / "ticks"
    files = sorted(folder.glob("xauusd_ticks_????-??.csv")) if folder.exists() else []
    count, first, last = 0, None, None
    for path in files:
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                count += 1
                first = first or row["timestamp"]
                last = row["timestamp"]
    return {"files": len(files), "ticks": count, "first": first, "last": last, "directory": str(folder)}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download XAU/USD historical bid/ask ticks from Dukascopy.")
    parser.add_argument("--since", type=parse_date, help="UTC start date/time (required unless --status)")
    parser.add_argument("--until", type=parse_date, default=dt.datetime.now(UTC), help="UTC end; defaults to now")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--pause", type=float, default=15.0, help="delay after each hourly archive (default: 15s)")
    parser.add_argument("--workers", type=int, default=1, help="parallel hourly downloads (1-16; default: 1; increase cautiously)")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps(status(args.data_dir), indent=2))
        return 0
    if args.since is None:
        parser.error("--since is required; tick history can be very large")
    if args.timeout <= 0 or args.pause < 0 or not 1 <= args.workers <= 16:
        parser.error("--timeout must be positive, --pause non-negative, and --workers between 1 and 16")
    try:
        hours, ticks = download_range(args.data_dir, args.since, args.until, args.timeout, args.pause, args.workers)
        print(flush=True)
        print(f"Finished: {hours:,} hourly archives checked; {ticks:,} new ticks stored.")
        return 0
    except (OSError, TickFeedError, ValueError) as exc:
        print(f"Download failed: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
