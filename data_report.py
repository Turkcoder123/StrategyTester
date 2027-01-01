#!/usr/bin/env python3
"""Offline inventory and quality report for locally collected XAUUSD data."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import statistics
from collections import Counter
from pathlib import Path

UTC = dt.timezone.utc


def _parse_stamp(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _files(folder: Path, pattern: str) -> list[Path]:
    return sorted(folder.glob(pattern)) if folder.exists() else []


def _base_summary(folder: Path, paths: list[Path], columns: tuple[str, ...]) -> dict:
    count = size = malformed = 0
    first = last = None
    months = Counter()
    duplicates = 0
    previous = None
    gaps = 0
    gap_minutes = 0
    price_min = price_max = None
    spreads: list[float] = []
    bid_volumes: list[float] = []
    ask_volumes: list[float] = []

    for path in paths:
        size += path.stat().st_size
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if not set(columns).issubset(reader.fieldnames or []):
                malformed += 1
                continue
            for row in reader:
                try:
                    stamp = _parse_stamp(row["timestamp"])
                    values = {key: float(row[key]) for key in columns if key != "timestamp"}
                    if any(not __import__("math").isfinite(v) for v in values.values()):
                        raise ValueError("non-finite value")
                except (KeyError, TypeError, ValueError, OverflowError):
                    malformed += 1
                    continue
                count += 1
                first = stamp if first is None else first
                last = stamp
                months[stamp.strftime("%Y-%m")] += 1
                if previous is not None:
                    delta = (stamp - previous).total_seconds()
                    if delta <= 0:
                        duplicates += 1
                    elif columns[1:] == ("open", "high", "low", "close", "volume") and 60 < delta < 6 * 3600:
                        if stamp.date() == previous.date() and stamp.weekday() < 5:
                            gaps += 1
                            gap_minutes += max(1, int(delta // 60) - 1)
                previous = stamp
                if "high" in values and "low" in values:
                    price_min = values["low"] if price_min is None else min(price_min, values["low"])
                    price_max = values["high"] if price_max is None else max(price_max, values["high"])
                if "bid" in values and "ask" in values:
                    spreads.append(values["ask"] - values["bid"])
                    bid_volumes.append(values.get("bid_volume", 0.0))
                    ask_volumes.append(values.get("ask_volume", 0.0))

    result = {
        "directory": str(folder),
        "files": len(paths),
        "rows": count,
        "size_bytes": size,
        "size_mb": round(size / (1024 * 1024), 3),
        "first_utc": first.isoformat() if first else None,
        "last_utc": last.isoformat() if last else None,
        "months": len(months),
        "monthly_rows": dict(sorted(months.items())),
        "malformed_rows_or_files": malformed,
        "duplicate_or_non_increasing_timestamps": duplicates,
    }
    if columns[1:] == ("open", "high", "low", "close", "volume"):
        result["intraday_gap_events"] = gaps
        result["estimated_missing_minutes_in_gaps"] = gap_minutes
        result["price_low"] = price_min
        result["price_high"] = price_max
    if spreads:
        result["spread"] = {
            "unit": "XAUUSD price units",
            "min": round(min(spreads), 6),
            "mean": round(statistics.fmean(spreads), 6),
            "median": round(statistics.median(spreads), 6),
            "max": round(max(spreads), 6),
        }
        result["quote_side_volume_fields"] = {
            "bid_volume_sum": round(sum(bid_volumes), 6),
            "ask_volume_sum": round(sum(ask_volumes), 6),
            "warning": "Dukascopy quote-side fields; not centralized executed volume or true buy/sell delta.",
        }
    return result


def build_report(data_dir: Path) -> dict:
    root = data_dir / "xauusd"
    bid = _base_summary(root, _files(root, "xauusd_1m_????-??.csv"),
                        ("timestamp", "open", "high", "low", "close", "volume"))
    ask_dir = root / "ask"
    ask = _base_summary(ask_dir, _files(ask_dir, "xauusd_1m_????-??.csv"),
                        ("timestamp", "open", "high", "low", "close", "volume"))
    ticks_dir = root / "ticks"
    ticks = _base_summary(ticks_dir, _files(ticks_dir, "xauusd_ticks_????-??.csv"),
                          ("timestamp", "bid", "ask", "bid_volume", "ask_volume"))
    return {
        "report": "XAUUSD local data inventory",
        "generated_utc": dt.datetime.now(UTC).isoformat(timespec="seconds"),
        "data_root": str(data_dir),
        "datasets": {"m1_bid": bid, "m1_ask": ask, "historical_quote_ticks": ticks},
        "totals": {
            "files": bid["files"] + ask["files"] + ticks["files"],
            "rows": bid["rows"] + ask["rows"] + ticks["rows"],
            "size_bytes": bid["size_bytes"] + ask["size_bytes"] + ticks["size_bytes"],
            "size_mb": round((bid["size_bytes"] + ask["size_bytes"] + ticks["size_bytes"]) / (1024 * 1024), 3),
        },
        "limitations": [
            "No historical Level 2 order book or full time-and-sales in these files.",
            "Dukascopy tick volume fields are quote-side fields, not centralized executed trade volume.",
            "Missing M1 minutes can include normal market closures; gap counts are candidates, not proof of missing data.",
        ],
    }


def _fmt(value):
    return "—" if value is None else str(value)


def print_report(report: dict) -> None:
    print("\nXAUUSD DATA INVENTORY")
    print("=" * 72)
    print(f"Data directory: {report['data_root']}")
    print(f"Generated UTC:  {report['generated_utc']}")
    print("\nDATASET SUMMARY")
    print(f"{'Dataset':<23} {'Files':>8} {'Rows':>15} {'Size MB':>10}  Date range (UTC)")
    print("-" * 100)
    for key, label in (("m1_bid", "M1 BID"), ("m1_ask", "M1 ASK"), ("historical_quote_ticks", "Quote ticks")):
        item = report["datasets"][key]
        date_range = f"{_fmt(item['first_utc'])} -> {_fmt(item['last_utc'])}"
        print(f"{label:<23} {item['files']:>8,} {item['rows']:>15,} {item['size_mb']:>10.3f}  {date_range}")
    total = report["totals"]
    print("-" * 100)
    print(f"{'TOTAL':<23} {total['files']:>8,} {total['rows']:>15,} {total['size_mb']:>10.3f}")
    print("\nQUALITY CHECKS")
    for key, label in (("m1_bid", "M1 BID"), ("m1_ask", "M1 ASK"), ("historical_quote_ticks", "Ticks")):
        item = report["datasets"][key]
        print(f"- {label}: malformed={item['malformed_rows_or_files']:,}, "
              f"duplicate/non-increasing timestamps={item['duplicate_or_non_increasing_timestamps']:,}")
        if "intraday_gap_events" in item:
            print(f"  Candidate intraday gaps={item['intraday_gap_events']:,}; "
                  f"estimated missing minutes={item['estimated_missing_minutes_in_gaps']:,}")
        if "spread" in item:
            s = item["spread"]
            print(f"  Spread min/mean/median/max={s['min']}/{s['mean']}/{s['median']}/{s['max']}")
    print("\nMONTHLY ROW COUNTS")
    for key, label in (("m1_bid", "BID"), ("m1_ask", "ASK"), ("historical_quote_ticks", "TICKS")):
        months = report["datasets"][key]["monthly_rows"]
        print(f"{label}: " + (", ".join(f"{month}: {count:,}" for month, count in months.items()) or "no data"))
    print("\nLIMITATIONS")
    for note in report["limitations"]:
        print(f"- {note}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize local XAUUSD data files; no network required.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--output", type=Path, help="also save the JSON report to this path")
    args = parser.parse_args(argv)
    report = build_report(args.data_dir)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_report(report)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nJSON report saved: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
