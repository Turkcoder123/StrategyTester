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

Tick files are stored by UTC month under `data/xauusd/ticks/` with columns `timestamp,bid,ask,bid_volume,ask_volume`. An explicit `--since` is required because multi-year tick history is very large and can take substantial time. The downloader checks hourly archives, skips missing (HTTP 404) hours, and appends only timestamps newer than the last row in each monthly file.

Dukascopy bid/ask volume fields represent quote-side liquidity, not centralized executed trade volume. Tick data helps model spread and quote changes, but it is not a historical exchange order book or full market-by-order depth.

## Source and limitations

The data source is Dukascopy's public chart service (`freeserv.dukascopy.com/2.0/index.php`). No API key is required. Availability, historical depth, and service behavior are controlled by Dukascopy and can change. This module does not guarantee uninterrupted coverage or exchange-grade consolidated pricing.

## Project layout

```
update_data.py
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

The collector uses only Python's standard library and public Dukascopy endpoints; no paid service, API key, or third-party package is required. It does not scrape widgets or claim to provide historical sentiment, news, Level 2 depth, full time-and-sales, or centralized executed volume. Those datasets are not part of the available historical Dukascopy feed. Higher timeframes and derived scalping metrics (spread, mid-price, tick rate, relative activity and range/tick bars) should be calculated locally from the downloaded base data rather than stored as duplicate source data.

For separate history depths, use `--since` for M1 and `--tick-since` for tick data. This is useful because raw tick archives are much larger than M1 candles:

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

Use a custom data directory with `--data-dir ./market-data`. Gap detection is intentionally conservative and candidate-only because weekend/session closures are normal. Quote-side volume is never described as executed trade volume.


Collection progress is printed live for each stage: BID M1 and ASK M1 show percentage, current UTC position, candles fetched and page number; historical tick collection shows checked hourly archives, percentage and newly stored ticks. The final JSON report still prints after collection completes.


### Parallel tick downloads

Historical hourly tick archives are downloaded concurrently (default: 4 threads). CSV writes remain on the main thread to avoid file-write races. Control concurrency with `--workers` (1–16):

```bash
python collect_data.py --since 2025-01-01 --tick-since 2026-12-01 --workers 4
```

Use `--workers 2` on a slow or unstable connection, or `--workers 6` if the connection and Dukascopy endpoint are responding reliably. Higher concurrency is not always faster and may increase timeouts or server throttling. Failed hourly requests are retried automatically; rerunning the collector resumes from the latest stored tick timestamp.


### Parallel tick downloading

The unified collector downloads historical hourly tick archives concurrently (default: 6 workers). Set the worker count explicitly with `--workers` (valid range: 1-32):

```bash
python collect_data.py --since 2025-01-01 --tick-since 2026-12-01 --workers 6
```

Each bounded batch is committed in chronological order only after all its hourly downloads succeed. This avoids advancing the resume timestamp beyond a failed earlier hour. If the connection is unstable, reduce workers to 2-3; if the connection is reliable, you can test 8-10. More workers do not guarantee faster downloads and may trigger provider throttling. BID/ASK M1 collection remains sequential; parallel workers apply to hourly tick archives.
