#!/usr/bin/env python3
"""Local StrategyTester dashboard API and optional M1 polling service."""
from __future__ import annotations
import argparse, csv, datetime as dt, json, pickle, threading, time
from collections import defaultdict
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
UTC = dt.timezone.utc
UPDATE_PROGRESS = {"active": False, "stage": "idle", "percent": 0.0, "current": None, "target": None, "fetched": 0, "pages": 0, "message": "No update running"}
PROGRESS_LOCK = threading.Lock()

def progress_snapshot():
    with PROGRESS_LOCK:
        return dict(UPDATE_PROGRESS)

def set_progress(**values):
    with PROGRESS_LOCK:
        UPDATE_PROGRESS.update(values)

def read_rows(path: Path):
    if not path.exists(): return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

def _reverse_lines(path: Path, block_size=65536):
    """Yield text lines from a CSV file newest-first without loading the file."""
    with path.open("rb") as f:
        f.seek(0, 2)
        position = f.tell()
        remainder = b""
        while position:
            size = min(block_size, position)
            position -= size
            f.seek(position)
            parts = (f.read(size) + remainder).split(b"\n")
            remainder = parts.pop(0)
            for line in reversed(parts):
                if line:
                    yield line.decode("utf-8").rstrip("\r")
        if remainder:
            yield remainder.decode("utf-8").rstrip("\r")


def load_candles(data_dir: Path, limit=None):
    """Load candles chronologically; when limited, read only the newest CSV rows."""
    folder = data_dir / "xauusd"
    if not folder.exists():
        return []
    files = sorted(folder.glob("xauusd_1m_????-??.csv"), reverse=bool(limit))
    rows = []
    remaining = max(0, int(limit)) if limit is not None else None
    for path in files:
        if remaining == 0:
            break
        if remaining is None:
            source = read_rows(path)
            iterator = iter(source)
        else:
            iterator = _reverse_lines(path)
        for raw in iterator:
            try:
                if remaining is None:
                    r = raw
                else:
                    fields = next(csv.reader([raw]))
                    if len(fields) < 6 or fields[0] == "timestamp":
                        continue
                    r = dict(zip(("timestamp", "open", "high", "low", "close", "volume"), fields[:6]))
                t = dt.datetime.fromisoformat(r["timestamp"]).replace(tzinfo=UTC)
                rows.append({"time": int(t.timestamp()), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]), "volume": float(r["volume"])})
                if remaining is not None:
                    remaining -= 1
                    if remaining == 0:
                        break
            except (KeyError, ValueError, StopIteration):
                continue
    if remaining is not None:
        # Limited reads traverse newest files and rows first; reverse once instead of O(n log n) sorting.
        rows.reverse()
    else:
        rows.sort(key=lambda x: x["time"])
    return rows

def aggregate(rows, minutes):
    if minutes <= 1: return rows
    grouped={}
    for r in rows:
        key=(r["time"]//(minutes*60))*(minutes*60)
        if key not in grouped:
            grouped[key]={"time":key,"open":r["open"],"high":r["high"],"low":r["low"],"close":r["close"],"volume":r["volume"]}
        else:
            g=grouped[key];g["high"]=max(g["high"],r["high"]);g["low"]=min(g["low"],r["low"]);g["close"]=r["close"];g["volume"]+=r["volume"]
    return [grouped[k] for k in sorted(grouped)]

def load_ticks(data_dir: Path, limit=2000):
    folder = data_dir / "xauusd" / "ticks"
    if not folder.exists():
        return []
    rows = []
    remaining = max(0, int(limit))
    for path in sorted(folder.glob("xauusd_ticks_????-??.csv"), reverse=True):
        if remaining == 0:
            break
        lines = _reverse_lines(path)
        for line in lines:
            try:
                fields = next(csv.reader([line]))
                if len(fields) < 5 or fields[0] == "timestamp":
                    continue
                stamp = dt.datetime.fromisoformat(fields[0].replace("Z", "+00:00"))
                rows.append({"time": int(stamp.timestamp()), "bid": float(fields[1]), "ask": float(fields[2]), "bid_volume": float(fields[3]), "ask_volume": float(fields[4])})
                remaining -= 1
                if remaining == 0:
                    break
            except (ValueError, StopIteration):
                continue
    rows.sort(key=lambda item: item["time"])
    return rows

def _is_gap(previous, stamp):
    delta = stamp - previous
    if delta <= 60 or delta >= 6 * 3600:
        return False
    ta = dt.datetime.fromtimestamp(previous, UTC)
    tb = dt.datetime.fromtimestamp(stamp, UTC)
    return ta.date() == tb.date() and ta.weekday() < 5


# Per-file summaries mean a new/changed monthly file is the only file rescanned.
_FILE_SUMMARY_CACHE = {}
_FILE_SUMMARY_LOCK = threading.Lock()
_STATUS_CACHE = {}
_STATUS_CACHE_LOCK = threading.Lock()
_STATUS_JOBS = set()


def _file_signature(path: Path):
    try:
        stat = path.stat()
        return (str(path), stat.st_size, stat.st_mtime_ns)
    except FileNotFoundError:
        return None


def _summarize_candle_file(path: Path):
    signature = _file_signature(path)
    if signature is None:
        return None
    with _FILE_SUMMARY_LOCK:
        cached = _FILE_SUMMARY_CACHE.get(signature)
    if cached is not None:
        return cached
    count = gaps = 0
    first = last = previous = None
    examples = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                stamp = int(dt.datetime.strptime(
                    row["timestamp"], "%Y-%m-%d %H:%M:%S"
                ).replace(tzinfo=UTC).timestamp())
            except (KeyError, ValueError, TypeError):
                continue
            count += 1
            first = stamp if first is None else first
            if previous is not None and _is_gap(previous, stamp):
                gaps += 1
                if len(examples) < 100:
                    examples.append({"from": previous, "to": stamp,
                                     "missing_minutes": max(1, stamp // 60 - previous // 60 - 1)})
            previous = last = stamp
    result = {"signature": signature, "rows": count, "first": first,
              "last": last, "gaps": gaps, "gap_examples": examples}
    with _FILE_SUMMARY_LOCK:
        _FILE_SUMMARY_CACHE[signature] = result
        # Discard obsolete versions of this same file.
        for key in list(_FILE_SUMMARY_CACHE):
            if key[0] == signature[0] and key != signature:
                _FILE_SUMMARY_CACHE.pop(key, None)
    return result


def _summarize_tick_file(path: Path):
    signature = _file_signature(path)
    if signature is None:
        return None
    with _FILE_SUMMARY_LOCK:
        cached = _FILE_SUMMARY_CACHE.get(signature)
    if cached is not None:
        return cached
    count = 0
    first = last = None
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            stamp = row.get("timestamp")
            if stamp:
                count += 1
                first = first or stamp
                last = stamp
    result = {"signature": signature, "rows": count, "first": first, "last": last}
    with _FILE_SUMMARY_LOCK:
        _FILE_SUMMARY_CACHE[signature] = result
        for key in list(_FILE_SUMMARY_CACHE):
            if key[0] == signature[0] and key != signature:
                _FILE_SUMMARY_CACHE.pop(key, None)
    return result


def _candle_status(data_dir: Path):
    folder = data_dir / "xauusd"
    files = sorted(folder.glob("xauusd_1m_????-??.csv")) if folder.exists() else []
    summaries = [item for path in files if (item := _summarize_candle_file(path)) is not None]
    count = sum(item["rows"] for item in summaries)
    gaps = sum(item["gaps"] for item in summaries)
    examples = []
    previous_last = None
    first = next((item["first"] for item in summaries if item["first"] is not None), None)
    last = next((item["last"] for item in reversed(summaries) if item["last"] is not None), None)
    for item in summaries:
        if previous_last is not None and item["first"] is not None and _is_gap(previous_last, item["first"]):
            gaps += 1
            if len(examples) < 100:
                examples.append({"from": previous_last, "to": item["first"],
                                 "missing_minutes": max(1, item["first"] // 60 - previous_last // 60 - 1)})
        for example in item["gap_examples"]:
            if len(examples) < 100:
                examples.append(example)
        if item["last"] is not None:
            previous_last = item["last"]
    return {"rows": count, "first": first, "last": last,
            "files": len(files), "gaps": gaps, "gap_examples": examples}


def tick_summary(data_dir: Path):
    folder = data_dir / "xauusd" / "ticks"
    files = sorted(folder.glob("xauusd_ticks_????-??.csv")) if folder.exists() else []
    summaries = [item for path in files if (item := _summarize_tick_file(path)) is not None]
    return {"rows": sum(item["rows"] for item in summaries),
            "first": next((item["first"] for item in summaries if item["first"]), None),
            "last": next((item["last"] for item in reversed(summaries) if item["last"]), None),
            "files": len(files)}


def _empty_status():
    return {"m1": {"rows": 0, "first": None, "last": None, "files": 0,
                   "gaps": 0, "gap_examples": []},
            "ticks": {"rows": 0, "first": None, "last": None, "files": 0},
            "live_provider": "not_configured"}


def _build_status(data_dir: Path, cache_key: str):
    try:
        result = {"m1": _candle_status(data_dir), "ticks": tick_summary(data_dir),
                  "live_provider": "not_configured"}
        with _STATUS_CACHE_LOCK:
            _STATUS_CACHE[cache_key] = (_data_signature(data_dir), result)
    except Exception as exc:
        print(f"[STATUS] background scan failed: {exc}", flush=True)
    finally:
        with _STATUS_CACHE_LOCK:
            _STATUS_JOBS.discard(cache_key)


def _data_signature(data_dir: Path):
    folder = data_dir / "xauusd"
    paths = list(folder.glob("xauusd_1m_????-??.csv")) if folder.exists() else []
    tick_folder = folder / "ticks"
    if tick_folder.exists():
        paths.extend(tick_folder.glob("xauusd_ticks_????-??.csv"))
    signatures = []
    for path in sorted(paths):
        signature = _file_signature(path)
        if signature is not None:
            signatures.append(signature)
    return tuple(signatures)


# Precomputed candle cache. Rebuilds happen off the HTTP request path.
CACHE_TIMEFRAMES = (1, 5, 15, 30, 60, 240)
_CANDLE_CACHE = {}
_CANDLE_CACHE_SIGNATURE = None
_CANDLE_CACHE_DIR = None
_CANDLE_CACHE_LOCK = threading.RLock()
_CANDLE_CACHE_JOBS = set()


def _cache_file(data_dir: Path):
    return data_dir / ".cache" / "timeframes.pkl"


def rebuild_candle_cache(data_dir: Path):
    """Build all supported timeframes and atomically publish RAM/disk snapshots."""
    global _CANDLE_CACHE, _CANDLE_CACHE_SIGNATURE, _CANDLE_CACHE_DIR
    cache_dir = str(data_dir.resolve())
    signature = _data_signature(data_dir)
    started = time.perf_counter()
    source = load_candles(data_dir)
    timeframes = {tf: aggregate(source, tf) for tf in CACHE_TIMEFRAMES}
    # Publish a complete snapshot in one short critical section.
    with _CANDLE_CACHE_LOCK:
        _CANDLE_CACHE = timeframes
        _CANDLE_CACHE_DIR = cache_dir
        _CANDLE_CACHE_SIGNATURE = signature
    disk_cache = _cache_file(data_dir)
    disk_cache.parent.mkdir(parents=True, exist_ok=True)
    temporary = disk_cache.with_suffix(".tmp")
    try:
        with temporary.open("wb") as handle:
            pickle.dump({"signature": signature, "timeframes": timeframes},
                        handle, protocol=pickle.HIGHEST_PROTOCOL)
        temporary.replace(disk_cache)
    except OSError as exc:
        print(f"[CACHE] disk cache write skipped: {exc}", flush=True)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    elapsed = (time.perf_counter() - started) * 1000
    print(f"[CACHE] rebuilt {len(source):,} M1 candles across {len(timeframes)} timeframes in {elapsed:.1f} ms", flush=True)
    return {tf: len(rows) for tf, rows in timeframes.items()}


def _background_cache_refresh(data_dir: Path, cache_key: str):
    try:
        # Prefer a valid disk snapshot when available; otherwise build from source CSV.
        signature = _data_signature(data_dir)
        disk_cache = _cache_file(data_dir)
        try:
            with disk_cache.open("rb") as handle:
                candidate = pickle.load(handle)
            loaded = candidate.get("timeframes") if candidate.get("signature") == signature else None
        except (OSError, EOFError, pickle.PickleError, AttributeError, ValueError):
            loaded = None
        if loaded is not None:
            global _CANDLE_CACHE, _CANDLE_CACHE_SIGNATURE, _CANDLE_CACHE_DIR
            with _CANDLE_CACHE_LOCK:
                _CANDLE_CACHE = loaded
                _CANDLE_CACHE_DIR = cache_key
                _CANDLE_CACHE_SIGNATURE = signature
            print("[CACHE] loaded disk snapshot into RAM", flush=True)
        else:
            rebuild_candle_cache(data_dir)
    except Exception as exc:
        print(f"[CACHE] background refresh failed: {exc}", flush=True)
    finally:
        with _CANDLE_CACHE_LOCK:
            _CANDLE_CACHE_JOBS.discard(cache_key)


def get_cached_candles(data_dir: Path, minutes: int):
    """Return the last ready snapshot immediately; refresh stale/missing cache asynchronously."""
    global _CANDLE_CACHE, _CANDLE_CACHE_SIGNATURE, _CANDLE_CACHE_DIR
    cache_dir = str(data_dir.resolve())
    signature = _data_signature(data_dir)
    with _CANDLE_CACHE_LOCK:
        same_dir = _CANDLE_CACHE_DIR == cache_dir
        ready = same_dir and _CANDLE_CACHE_SIGNATURE == signature
        if ready and minutes in _CANDLE_CACHE:
            return _CANDLE_CACHE[minutes]
        # Preserve last good data while a changed archive is being indexed.
        stale = _CANDLE_CACHE.get(minutes, []) if same_dir else []
        if cache_dir not in _CANDLE_CACHE_JOBS:
            _CANDLE_CACHE_JOBS.add(cache_dir)
            threading.Thread(target=_background_cache_refresh,
                             args=(data_dir, cache_dir),
                             name="candle-cache-refresh", daemon=True).start()
        return stale


def warm_candle_cache(data_dir: Path):
    try:
        rows = get_cached_candles(data_dir, 1)
        if rows:
            print("[CACHE] candle cache ready", flush=True)
        else:
            print("[CACHE] warmup scheduled in background; HTTP requests remain non-blocking", flush=True)
    except Exception as exc:
        print(f"[CACHE] warmup failed: {exc}", flush=True)


def get_status(data_dir: Path):
    """Return cached status immediately; build changed archives once in background."""
    cache_key = str(data_dir.resolve())
    signature = _data_signature(data_dir)
    with _STATUS_CACHE_LOCK:
        cached = _STATUS_CACHE.get(cache_key)
        if cached and cached[0] == signature:
            result = dict(cached[1])
            result.update(server_time=int(time.time()), status_pending=False,
                          update_progress=progress_snapshot())
            return result
        if cache_key not in _STATUS_JOBS:
            _STATUS_JOBS.add(cache_key)
            threading.Thread(target=_build_status, args=(data_dir, cache_key),
                             name="status-indexer", daemon=True).start()
        # Keep the last good snapshot visible while changed files are indexed.
        previous = dict(cached[1]) if cached else _empty_status()
    previous.update(server_time=int(time.time()), status_pending=True,
                    update_progress=progress_snapshot())
    return previous

def repair_gaps(data_dir: Path, max_gaps=100):
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from strategytester.data import dukascopy
    rows=load_candles(data_dir); gaps=[]
    for a,b in zip(rows,rows[1:]):
        delta=b["time"]-a["time"]
        ta=dt.datetime.fromtimestamp(a["time"],UTC);tb=dt.datetime.fromtimestamp(b["time"],UTC)
        if 60 < delta < 6*3600 and ta.date()==tb.date() and ta.weekday()<5:
            gaps.append((a["time"]+60,b["time"]))
            if len(gaps)>=max_gaps: break
    fetched=[]
    for start,end in gaps:
        fetched.extend(dukascopy.fetch_range(dt.datetime.fromtimestamp(start,UTC),dt.datetime.fromtimestamp(end,UTC)))
    if not fetched: return {"gaps_checked":len(gaps),"candles_added":0}
    # Rewrite only affected monthly files, merging by timestamp so earlier holes are repaired too.
    grouped=defaultdict(dict)
    for r in rows:
        stamp=r["time"]*1000
        when=dt.datetime.fromtimestamp(r["time"],UTC)
        grouped[when.strftime("%Y-%m")][stamp]=[stamp,r["open"],r["high"],r["low"],r["close"],r["volume"]]
    for r in fetched:
        stamp=int(r[0]);when=dt.datetime.fromtimestamp(stamp/1000,UTC)
        grouped[when.strftime("%Y-%m")][stamp]=r
    for month,items in grouped.items():
        path=data_dir/"xauusd"/f"xauusd_1m_{month}.csv"
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f);w.writerow(("timestamp","open","high","low","close","volume"))
            for stamp,r in sorted(items.items()):
                when=dt.datetime.fromtimestamp(stamp/1000,UTC)
                w.writerow([when.strftime("%Y-%m-%d %H:%M:%S"),*r[1:6]])
    return {"gaps_checked":len(gaps),"candles_added":len(fetched)}

def append_tick(data_dir: Path, item):
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from strategytester.data.dukascopy_ticks import store_rows
    stamp=int(item["time"]*1000)
    row=[stamp,float(item["bid"]),float(item["ask"]),float(item.get("bid_volume",0)),float(item.get("ask_volume",0))]
    return store_rows(data_dir,[row])

def make_handler(data_dir: Path):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(ROOT),**kwargs)
        def log_message(self,fmt,*args): print("[HTTP] "+fmt%args,flush=True)
        def send_json(self,obj,status=200):
            body=json.dumps(obj).encode()
            self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)));self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        def do_GET(self):
            parsed=urlparse(self.path);q=parse_qs(parsed.query)
            if parsed.path=="/api/health":
                return self.send_json({"ok":True,"service":"StrategyTester API","version":"1.0","server_time":int(time.time())})
            if parsed.path=="/api/status": return self.send_json(get_status(data_dir))
            if parsed.path=="/api/smc":
                try:
                    tf = int(q.get("timeframe", ["1"])[0])
                    limit = max(50, min(5000, int(q.get("limit", ["5000"])[0])))
                except ValueError:
                    return self.send_json({"error": "invalid timeframe/limit"}, 400)
                if tf not in CACHE_TIMEFRAMES:
                    return self.send_json({"error": "unsupported timeframe"}, 400)
                started = time.perf_counter()
                from strategytester.smc import analyze
                rows = get_cached_candles(data_dir, tf)
                result = analyze(rows[-limit:])
                elapsed_ms = (time.perf_counter() - started) * 1000
                print(f"[PERF] smc tf={tf} candles={min(len(rows), limit)} elapsed_ms={elapsed_ms:.1f}", flush=True)
                return self.send_json({"timeframe": tf, **result})
            if parsed.path=="/api/candles":
                try: tf=max(1,min(240,int(q.get("timeframe",["1"])[0])));limit=max(1,min(5000,int(q.get("limit",["1200"])[0])))
                except ValueError: return self.send_json({"error":"invalid timeframe/limit"},400)
                started = time.perf_counter()
                rows = get_cached_candles(data_dir, tf)
                result = rows[-limit:]
                elapsed_ms = (time.perf_counter() - started) * 1000
                print(f"[PERF] candles tf={tf} requested={limit} returned={len(result)} cache=ready elapsed_ms={elapsed_ms:.1f}", flush=True)
                return self.send_json({"timeframe":tf,"candles":result})
            if parsed.path=="/api/ticks":
                try: limit=max(1,min(10000,int(q.get("limit",["2000"])[0])))
                except ValueError: return self.send_json({"error":"invalid limit"},400)
                return self.send_json({"ticks":load_ticks(data_dir,limit)})
            if parsed.path=="/": self.path="/dashboard.html"
            return super().do_GET()
        def do_POST(self):
            parsed=urlparse(self.path)
            if parsed.path=="/api/logs":
                try:
                    length=int(self.headers.get("Content-Length","0"))
                    if length<=0 or length>16_384:
                        return self.send_json({"error":"invalid log payload size"},413)
                    payload=json.loads(self.rfile.read(length))
                    if not isinstance(payload,dict):
                        return self.send_json({"error":"log payload must be an object"},400)
                    level=str(payload.get("level","info")).upper()[:12]
                    message=str(payload.get("message","")).replace("\\r"," ").replace("\\n"," ")[:4000]
                    timestamp=str(payload.get("timestamp",""))[:40]
                    if not message:
                        return self.send_json({"error":"log message is required"},400)
                    print(f"[UI][{level}] {timestamp} {message}",flush=True)
                    return self.send_json({"accepted":True},202)
                except Exception as exc:
                    print(f"[UI][LOG-ERROR] {exc}",flush=True)
                    return self.send_json({"error":str(exc)},400)
            if parsed.path=="/api/repair":
                try: return self.send_json(repair_gaps(data_dir))
                except Exception as exc: return self.send_json({"error":str(exc)},502)
            if parsed.path=="/api/ticks":
                try:
                    length=int(self.headers.get("Content-Length","0"))
                    if length>1_000_000: return self.send_json({"error":"payload too large"},413)
                    payload=json.loads(self.rfile.read(length))
                    batch=payload if isinstance(payload,list) else [payload]
                    added=sum(append_tick(data_dir,x) for x in batch)
                    return self.send_json({"accepted":len(batch),"stored":added},201)
                except Exception as exc: return self.send_json({"error":str(exc)},400)
            return self.send_json({"error":"not found"},404)
    return Handler

def poll_m1(data_dir: Path, minutes: float):
    import sys
    sys.path.insert(0,str(ROOT/"src"))
    from strategytester.data.dukascopy import run_once
    while True:
        try:
            if not load_candles(data_dir):
                print("[poller] No local M1 history yet; run python update_data.py --since YYYY-MM-DD first.")
                time.sleep(max(30, minutes*60))
                continue
            set_progress(active=True,stage="downloading",percent=0.0,current=None,target=None,fetched=0,pages=0,message="Downloading M1 candles")
            existing=load_candles(data_dir)
            progress_start=(dt.datetime.fromtimestamp(existing[-1]["time"],UTC)+dt.timedelta(minutes=1)) if existing else dt.datetime.now(UTC).replace(second=0,microsecond=0)
            def report(current,target,fetched,pages):
                total=max(1.0,(target-progress_start).total_seconds())
                percent=min(100.0,max(0.0,(current-progress_start).total_seconds()/total*100))
                set_progress(active=True,stage="downloading",percent=percent,current=current.isoformat(),target=target.isoformat(),fetched=fetched,pages=pages,message=f"{fetched:,} candles fetched · page {pages}")
            added=run_once(data_dir,progress=report)
            set_progress(active=False,stage="complete",percent=100.0,message=f"Completed: {added:,} new candles stored")
            print(f"[poller] M1 refresh: {added} new candles")
        except Exception as exc:
            set_progress(active=False,stage="error",message=str(exc))
            print(f"[poller] refresh failed: {exc}")
        time.sleep(max(30,minutes*60))

def main():
    p=argparse.ArgumentParser(description="Run StrategyTester local dashboard/API")
    p.add_argument("--host",default="127.0.0.1");p.add_argument("--port",type=int,default=8765)
    p.add_argument("--data-dir",type=Path,default=ROOT/"data")
    p.add_argument("--poll-minutes",type=float,default=0,help="poll Dukascopy M1 candles in background; 0 disables")
    a=p.parse_args()
    import sys
    sys.path.insert(0,str(ROOT/"src"))
    if a.poll_minutes<0: p.error("--poll-minutes cannot be negative")
    if a.poll_minutes: threading.Thread(target=poll_m1,args=(a.data_dir,a.poll_minutes),daemon=True).start()
    threading.Thread(target=warm_candle_cache, args=(a.data_dir,),
                     name="candle-cache-warmup", daemon=True).start()
    server=ThreadingHTTPServer((a.host,a.port),make_handler(a.data_dir))
    print(f"StrategyTester dashboard: http://{a.host}:{a.port}/")
    print(f"Data directory: {a.data_dir.resolve()}")
    try: server.serve_forever()
    except KeyboardInterrupt: print("Stopping dashboard...")
    finally: server.server_close()

if __name__=="__main__": main()
