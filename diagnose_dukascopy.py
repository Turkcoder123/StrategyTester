#!/usr/bin/env python3
"""Diagnose Dukascopy XAUUSD hourly BI5 access without changing market data.

Examples:
  python diagnose_dukascopy.py
  python diagnose_dukascopy.py --date 2026-12-30 --hour 12
  python diagnose_dukascopy.py --date 2026-12-30 --hour 12 --self-test

The default probe downloads at most one hourly archive into memory. It does not
write, overwrite, or delete any project data files.
"""
from __future__ import annotations

import argparse
import datetime as dt
import lzma
import struct
import sys
import urllib.error
import urllib.request

BASE_URL = "https://datafeed.dukascopy.com/datafeed"
SYMBOL = "XAUUSD"
RECORD = struct.Struct(">IIIff")
PRICE_DIVISOR = 1000.0
UTC = dt.timezone.utc


def build_hourly_url(day: dt.date, hour: int, symbol: str = SYMBOL) -> str:
    if not 0 <= hour <= 23:
        raise ValueError("hour must be between 0 and 23")
    return (
        f"{BASE_URL}/{symbol.upper()}/{day.year}/"
        f"{day.month - 1:02d}/{day.day:02d}/{hour:02d}h_ticks.bi5"
    )


def decode_hourly(payload: bytes, day: dt.date, hour: int) -> dict:
    if not payload:
        return {"ticks": 0, "empty": True}
    try:
        raw = lzma.decompress(payload, format=lzma.FORMAT_ALONE)
    except lzma.LZMAError as exc:
        raise ValueError(f"not a valid LZMA-alone BI5 payload: {exc}") from exc
    if len(raw) % RECORD.size:
        raise ValueError(
            f"decompressed size {len(raw)} is not divisible by "
            f"{RECORD.size}-byte tick records"
        )

    base = dt.datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
    count = 0
    first_ms = last_ms = None
    min_bid = float("inf")
    max_ask = 0.0
    invalid = 0
    for offset, ask_i, bid_i, ask_vol, bid_vol in RECORD.iter_unpack(raw):
        bid = bid_i / PRICE_DIVISOR
        ask = ask_i / PRICE_DIVISOR
        if offset >= 3_600_000 or bid <= 0 or ask <= 0 or ask < bid:
            invalid += 1
        stamp = base + dt.timedelta(milliseconds=offset)
        stamp_ms = int(stamp.timestamp() * 1000)
        first_ms = stamp_ms if first_ms is None else first_ms
        last_ms = stamp_ms
        min_bid = min(min_bid, bid)
        max_ask = max(max_ask, ask)
        count += 1

    return {
        "ticks": count,
        "decompressed_bytes": len(raw),
        "first_utc": dt.datetime.fromtimestamp(first_ms / 1000, UTC).isoformat() if first_ms is not None else None,
        "last_utc": dt.datetime.fromtimestamp(last_ms / 1000, UTC).isoformat() if last_ms is not None else None,
        "min_bid": min_bid if count else None,
        "max_ask": max_ask if count else None,
        "invalid_records": invalid,
    }


def probe_hour(day: dt.date, hour: int, timeout: float) -> int:
    url = build_hourly_url(day, hour)
    print(f"URL: {url}")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 StrategyTester-Dukascopy-Diagnostic/1.0",
            "Accept": "*/*",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
            print(f"HTTP: {response.status} {response.reason}")
            print(f"Content-Type: {response.headers.get('Content-Type', 'unknown')}")
            print(f"Downloaded: {len(payload):,} bytes")
    except urllib.error.HTTPError as exc:
        print(f"HTTP: {exc.code} {exc.reason}")
        if exc.code == 404:
            print("Interpretation: this exact hourly archive is not published.")
            return 2
        if exc.code in (429, 500, 502, 503, 504):
            print("Interpretation: server/rate-limit error; this does not prove the URL is malformed.")
            retry_after = exc.headers.get("Retry-After")
            if retry_after:
                print(f"Retry-After: {retry_after}")
            return 3
        print("Interpretation: HTTP request rejected; inspect status and response headers.")
        return 4
    except (TimeoutError, OSError) as exc:
        print(f"Network error: {type(exc).__name__}: {exc}")
        return 5

    try:
        result = decode_hourly(payload, day, hour)
    except ValueError as exc:
        print(f"DECODE: FAILED — {exc}")
        print("Interpretation: HTTP succeeded, but the response is not the expected hourly BI5 format.")
        return 6

    print("DECODE: OK")
    for key, value in result.items():
        print(f"{key}: {value}")
    if result.get("ticks", 0) == 0:
        print("Interpretation: the URL responded, but this archive contains no ticks.")
        return 7
    if result["invalid_records"]:
        print("VALIDATION: WARNING — invalid offsets/prices found; do not ingest this archive.")
        return 8
    if not (200 <= result["min_bid"] <= 20000 and 200 <= result["max_ask"] <= 20000):
        print("PRICE SCALE: WARNING — XAUUSD prices are outside the broad plausibility range.")
        print("The /1000 divisor must be checked before trusting decoded prices.")
        return 9
    print("VALIDATION: hourly BI5 structure and broad XAUUSD price range look plausible.")
    return 0


def self_test() -> None:
    day = dt.date(2026, 12, 30)
    expected = (
        "https://datafeed.dukascopy.com/datafeed/"
        "XAUUSD/2026/11/30/12h_ticks.bi5"
    )
    assert build_hourly_url(day, 12) == expected
    sample = RECORD.pack(1234, 2_650_100, 2_650_000, 1.0, 1.0)
    payload = lzma.compress(sample, format=lzma.FORMAT_ALONE)
    decoded = decode_hourly(payload, day, 12)
    assert decoded["ticks"] == 1
    assert decoded["invalid_records"] == 0
    assert decoded["min_bid"] == 2650.0
    print("SELF-TEST: OK (URL month indexing, BI5 decode, timestamp and price scaling).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=dt.date.fromisoformat,
                        default=dt.date(2026, 12, 30),
                        help="UTC sample date, YYYY-MM-DD (default: 2026-12-30)")
    parser.add_argument("--hour", type=int, default=12,
                        help="UTC sample hour 0-23 (default: 12)")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--self-test", action="store_true",
                        help="run offline URL/decoder tests; no network access")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    try:
        return probe_hour(args.date, args.hour, args.timeout)
    except ValueError as exc:
        parser.error(str(exc))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
