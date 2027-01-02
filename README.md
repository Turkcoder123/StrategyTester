# StrategyTester

A modular Python workspace for historical market data, strategy research and backtesting. The first module downloads XAU/USD one-minute candles from Dukascopy.

## Requirements

- Python 3.10+
- No third-party runtime dependencies
- Internet access for data downloads

## Quick start

```bash
python update_data.py --since 2025-01-01
```

This downloads available XAU/USD M1 BID candles from the requested UTC date through the latest completed minute. Data is stored in monthly CSV files under `data/xauusd/`.

Run a single incremental update:

```bash
python update_data.py
```

Keep the process running and check for new candles every 15 minutes:

```bash
python update_data.py --loop --interval 15
```

Or schedule a one-shot update with cron:

```cron
*/15 * * * * cd /path/to/StrategyTester && python update_data.py --quiet
```

Other useful commands:

```bash
python update_data.py --status
python update_data.py --since 2024-01-01 --data-dir ./market-data
python update_data.py --offer-side ASK
python update_data.py --help
python -m unittest discover -s tests -v
```

## Data format

One file per UTC calendar month:

```
data/xauusd/xauusd_1m_YYYY-MM.csv
```

Columns:

```csv
timestamp,open,high,low,close,volume
2026-12-31 23:59:00,....,....,....,....,....
```

- Timestamps are UTC.
- Default side is BID. ASK data is stored separately under `data/xauusd/ask/`.
- Existing rows are not duplicated when a refresh is repeated.
- Only completed minutes are requested.
- The downloaded volume is the volume field supplied by Dukascopy; it should not be interpreted as centralized exchange contract volume.
- This M1 feed is price-bar data; a separate tick downloader is documented below.

## Historical tick data

Download raw Dukascopy XAU/USD bid/ask ticks from hourly BI5 archives:

```bash
python download_ticks.py --since 2010-01-01
python download_ticks.py --since 2026-12-31T00:00:00Z --until 2027-01-01T00:00:00Z
python download_ticks.py --status
```

Tick files are stored by UTC month under `data/xauusd/ticks/` with columns `timestamp,bid,ask,bid_volume,ask_volume`. An explicit `--since` is required because multi-year tick history is very large. The legacy public hourly endpoint uses paths in the form:

```
https://datafeed.dukascopy.com/datafeed/XAUUSD/YYYY/MM0/DD/HHh_ticks.bi5
```

Here `MM0` is the zero-based month (January = `00`, December = `11`). A successful HTTP response is not sufficient: the payload must also decompress as BI5, contain complete 20-byte records, and decode to plausible XAUUSD prices. HTTP 503/429 indicates temporary service rejection or throttling; it does not by itself prove that the URL is malformed. A 404 means that the requested hourly object was not found, not that every date or endpoint is unavailable.

### Diagnose the tick endpoint before a large download

The repository includes a safe one-hour diagnostic. It does not touch existing CSV data:

```bash
python diagnose_dukascopy.py --self-test
python diagnose_dukascopy.py
```

The default network test checks the 2026-12-30 12:00 UTC hourly archive. To test another date/hour:

```bash
python diagnose_dukascopy.py --date 2026-12-30 --hour 12
```

It reports the exact URL, HTTP status, response size, BI5 decompression, record count, timestamp range, and broad price plausibility. Run this first if the downloader repeatedly returns 503 or fails to decode data. Do not start a multi-month tick download until a representative hour passes validation.

**Endpoint note:** Dukascopy's current developer wiki also documents a daily BI5 archive in an S3 bucket with Requester Pays access. That is a different layout and access method from the legacy public hourly URL above; it may require AWS credentials and the S3 requester-pays flag. Do not point the hourly decoder at a daily archive: daily timestamps are relative to midnight, while hourly timestamps are relative to the hour. The current diagnostic tests the legacy hourly endpoint only; it does not claim that the S3 route is anonymously accessible.

Dukascopy bid/ask volume fields represent quote-side liquidity, not centralized executed trade volume. Tick data helps model spread and quote changes, but it is not a historical exchange order book or full market-by-order depth.

## Source and limitations

The M1 module uses Dukascopy's public chart service (`freeserv.dukascopy.com/2.0/index.php`). Tick collection currently targets the legacy public hourly BI5 datafeed endpoint. Availability, historical depth, access policies, and service behavior are controlled by Dukascopy and can change. The project does not guarantee uninterrupted coverage or exchange-grade consolidated pricing.

## Project layout

```
update_data.py
diagnose_dukascopy.py
src/strategytester/data/dukascopy.py
tests/test_dukascopy.py
```

## Next modules

The project is intentionally separated so the data layer can later be reused by candle aggregation, indicators, strategy execution, backtesting, and performance analytics. Those modules are not implemented yet.

## Interactive dashboard and local API

Start the local dashboard (standard library only):

```bash
python server.py
```

Open http://127.0.0.1:8765/ in your browser. The dashboard reads the real local CSV files; it does not fabricate candles when the data directory is empty.

Download an initial M1 history first (choose the desired start date; a 2010 start can be a large download):

```bash
python update_data.py --since 2025-01-01
python server.py
```

Optional background M1 polling (requires existing M1 history; it does not initiate a full-history download on an empty directory):

```bash
python server.py --poll-minutes 1
```

The dashboard/API endpoints are:
- `GET /api/status` — M1/tick counts, newest timestamps and candidate intraday gaps.
- `GET /api/candles?timeframe=1&limit=1200` — real M1 candles aggregated to 1, 5, 15 minute etc.
- `GET /api/ticks?limit=2000` — recent stored bid/ask ticks.
- `POST /api/repair` — attempts to fill detected short intraday M1 gaps from Dukascopy and merges the results into monthly files.
- `POST /api/ticks` — accepts provider-pushed tick JSON and appends it to the monthly tick CSV.

Example tick-ingest request (send timestamps as Unix seconds):

```bash
curl -X POST http://127.0.0.1:8765/api/ticks \
  -H "Content-Type: application/json" \
  -d '{"time":1798797600,"bid":2650.10,"ask":2650.30,"bid_volume":1.2,"ask_volume":1.4}'
```

The tick ingest endpoint is a local adapter boundary, not a Dukascopy live connection. No live provider is configured by default; a separate authenticated/verified streaming provider adapter must POST ticks to this endpoint. The M1 background poller is polling, not a streaming feed, and actual update freshness depends on Dukascopy availability. Gap repair is best-effort and deliberately limits itself to short same-day weekday gaps; it does not infer missing weekend/session data. Run tests with `python -m unittest discover -s tests -v`.

## Unified free XAUUSD data collection

Use the collector to gather the main free historical Dukascopy datasets in one command:

```bash
python collect_data.py --since 2025-01-01
```

By default it incrementally downloads:
- BID M1 OHLCV candles.
- ASK M1 OHLCV candles, stored separately under `data/xauusd/ask/`.
- Raw historical BID/ASK quote ticks, including Dukascopy's bid-volume and ask-volume fields, stored under `data/xauusd/ticks/`.

The collector resumes each dataset from its latest locally stored timestamp, so rerunning the command does not intentionally redownload the full requested history. Tick history can be very large; use a shorter start range for the first download if storage or bandwidth is limited. To collect only the M1 BID/ASK candles:

```bash
python collect_data.py --since 2025-01-01 --no-ticks
```

Inspect the local inventory without making network requests:

```bash
python collect_data.py --status
```

The collector does not claim to provide historical sentiment, news, Level 2 depth, full time-and-sales, or centralized executed volume. Those datasets are not part of the available historical Dukascopy feed. Higher timeframes and derived scalping metrics (spread, mid-price, tick rate, relative activity and range/tick bars) should be calculated locally from the downloaded base data rather than stored as duplicate source data.

For separate history depths, use `--since` for M1 and `--tick-since` for tick data:

```bash
python collect_data.py --since 2025-01-01 --tick-since 2026-12-01
```

The command above requests M1 BID/ASK history from 2025 while limiting the initial raw tick download to December 2026 onward. Choose the tick start according to available disk space and the backtest period you actually need.

## Local data inventory report

After downloading data, generate a complete offline report of what is actually present on disk:

```bash
python data_report.py
```

The report shows BID/ASK M1 and historical quote-tick file counts, row counts, disk usage, UTC date coverage, monthly row counts, malformed rows, non-increasing timestamps, candidate intraday M1 gaps, price range, and tick spread statistics. It does not contact Dukascopy and does not modify source CSV files.

Save a machine-readable JSON report:

```bash
python data_report.py --json --output reports/xauusd_data_report.json
```

Use a custom data directory with `--data-dir ./market-data`. Gap detection is intentionally conservative because weekend/session closures are normal. Quote-side volume is never described as executed trade volume.

Collection progress is printed live for each stage. Historical tick collection shows checked hourly archives, percentage and newly stored ticks.

## Parallel tick downloads

Historical hourly tick archives are downloaded concurrently (default: 4 threads). CSV writes remain on the main thread to avoid file-write races. Control concurrency with `--workers` (1–16):

```bash
python collect_data.py --since 2025-01-01 --tick-since 2026-12-01 --workers 2
```

On a slow or unstable connection, start with one or two workers. Higher concurrency is not always faster and may increase timeouts or server throttling. Always validate the endpoint with `diagnose_dukascopy.py` before a large tick download.
