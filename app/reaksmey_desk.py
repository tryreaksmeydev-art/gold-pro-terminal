import asyncio
import inspect
import json
import math
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.params import Param
from fastapi.responses import FileResponse

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent.parent
KH_TZ = timezone(timedelta(hours=7))
VALID_TFS = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
TF_SEC_MAP = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}

BINANCE_IV = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1h", "4h": "4h", "1d": "1d"}
OKX_BAR = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "4h": "4H", "1d": "1D"}
BYBIT_IV = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60", "4h": "240", "1d": "D"}
KRAKEN_IV = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}

_mem_lock = threading.Lock()
_cached_market_endpoint = None

# Strict Render-Safe Pools (Never leaks threads on 0.1 CPU / 512MB RAM)
_fast_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gold-fast")
_internal_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gold-v8")

_tf_cache: dict[str, tuple[float, dict]] = {}
_in_flight_fast: set[str] = set()
_in_flight_internal: set[str] = set()
_internal_fail_until: float = 0.0

_telemetry: dict[str, Any] = {
    "veto_counts": {
        "ANTI-CHASE": 0,
        "TREND CORE": 0,
        "STRUCTURE": 0,
        "LIQUIDITY": 0,
        "MOMENTUM": 0,
        "PRICE ACTION": 0,
        "HTF LOCK": 0,
        "VOLATILITY": 0,
        "AI & MACRO": 0,
        "RISK SHIELD": 0,
    },
    "last_veto_bucket": {},
    "last_alert_key": "",
    "active_alert": None,
    "signal_logs": [
        {
            "id": uuid.uuid4().hex[:8],
            "time": datetime.now(KH_TZ).strftime("%H:%M:%S"),
            "agent": "TRI PISAL",
            "tone": "info",
            "text": "V22 Render-Safe 100-Brain Engine online",
        }
    ],
}


def _now_kh() -> datetime:
    return datetime.now(KH_TZ)


def _sf(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if v == v and math.isfinite(v) else default
    except Exception:
        return default


def _is_forex_weekend_utc() -> bool:
    now = datetime.now(timezone.utc)
    wd, hr = now.weekday(), now.hour
    return wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22)


def _append_log(agent: str, text: str, tone: str = "info") -> None:
    logs = _telemetry["signal_logs"]
    if logs and logs[0].get("agent") == agent and logs[0].get("text") == text:
        return
    logs.insert(
        0,
        {
            "id": uuid.uuid4().hex[:8],
            "time": _now_kh().strftime("%H:%M:%S"),
            "agent": agent,
            "tone": tone,
            "text": text[:138],
        },
    )
    del logs[40:]


def _ema_series(vals: list[float], period: int) -> list[float]:
    if not vals:
        return []
    k = 2.0 / (period + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _http_get_json(url: str, timeout: float = 3.2) -> Any:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; TriPisalDesk/22.0)",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _sanitize_candles(raw_candles: list[dict], tf: str) -> list[dict]:
    """លាងសម្អាតទៀន៖ តម្រៀបតាមពេល, លុបស្ទួន, កែ High/Low និងភ្ជាប់ចន្លោះដាច់ឱ្យស្អាតដូច MT5"""
    by_ts: dict[int, dict] = {}
    for c in raw_candles or []:
        t = int(_sf(c.get("time"), 0))
        o = _sf(c.get("open"), 0.0)
        h = _sf(c.get("high"), 0.0)
        l = _sf(c.get("low"), 0.0)
        cl = _sf(c.get("close"), 0.0)
        v = max(0.01, _sf(c.get("volume"), 1.0))
        if t <= 0 or cl <= 1000 or o <= 1000:
            continue
        hi = max(o, h, l, cl)
        lo = min(o, h if h > 0 else cl, l if l > 0 else cl, cl)
        by_ts[t] = {
            "time": t,
            "open": round(o, 2),
            "high": round(hi, 2),
            "low": round(lo, 2),
            "close": round(cl, 2),
            "volume": round(v, 3),
        }

    ordered = [by_ts[k] for k in sorted(by_ts.keys())][-100:]
    if len(ordered) < 2:
        return ordered

    # ភ្ជាប់តម្លៃ Open ទៅ Close ទៀនមុន បើជាទៀនស្ទើរតែសំប៉ែតឬលោតចន្លោះតូចៗ
    for i in range(1, len(ordered)):
        prev_c = ordered[i - 1]["close"]
        cur = ordered[i]
        gap = abs(cur["open"] - prev_c)
        if 0.0 < gap <= 12.0 and abs(cur["high"] - cur["low"]) < 0.05:
            cur["open"] = prev_c
            cur["high"] = round(max(cur["open"], cur["high"], cur["close"]), 2)
            cur["low"] = round(min(cur["open"], cur["low"], cur["close"]), 2)
    return ordered


def _is_candle_quality_good(candles: list[dict]) -> bool:
    """ពិនិត្យថាទៀនមានគុណភាពល្អ (មិនមែនសុទ្ធតែសញ្ញា '-' សំប៉ែតដូច Kraken)"""
    if not candles or len(candles) < 20:
        return False
    tail = candles[-25:]
    flat_cnt = sum(1 for c in tail if abs(_sf(c.get("high")) - _sf(c.get("low"))) < 0.06)
    return (flat_cnt / len(tail)) <= 0.35


def _build_payload_from_candles(raw_candles: list[dict], tf: str, source_name: str) -> dict | None:
    """គណនា EMA20/50, RSI, ATR, VWAP, POC, OB Zones ពេញលេញពីទៀន OHLCV ផ្ទាល់"""
    candles = _sanitize_candles(raw_candles, tf)
    if len(candles) < 25:
        return None

    closes = [c["close"] for c in candles]
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]

    e20 = _ema_series(closes, 20)
    e50 = _ema_series(closes, 50)
    ema20_line = [{"time": candles[i]["time"], "value": round(e20[i], 2)} for i in range(len(candles))]
    ema50_line = [{"time": candles[i]["time"], "value": round(e50[i], 2)} for i in range(len(candles))]

    # RSI (14)
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(0.0, d))
        losses.append(max(0.0, -d))
    ag = sum(gains[-14:]) / 14.0 if len(gains) >= 14 else 0.5
    al = sum(losses[-14:]) / 14.0 if len(losses) >= 14 else 0.5
    rsi = 100.0 - (100.0 / (1.0 + (ag / max(1e-6, al))))

    # ATR (14)
    trs = [
        max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        for i in range(1, len(candles))
    ]
    atr = max(0.8, sum(trs[-14:]) / max(1, len(trs[-14:])))

    # VWAP & Volume Profile POC (last 40 bars)
    pv_sum, v_sum = 0.0, 0.0
    buckets: dict[int, float] = {}
    for c in candles[-40:]:
        tp = (c["high"] + c["low"] + c["close"]) / 3.0
        v = max(0.01, c["volume"])
        pv_sum += tp * v
        v_sum += v
        bkey = int(round(tp * 2.0))
        buckets[bkey] = buckets.get(bkey, 0.0) + v
    vwap = pv_sum / max(0.01, v_sum)
    poc = (max(buckets.items(), key=lambda x: x[1])[0] / 2.0) if buckets else vwap

    # CVD proxy from candle body pressure
    buy_v, tot_v = 0.0, 0.0
    for c in candles[-10:]:
        rng = max(0.05, c["high"] - c["low"])
        wt = max(0.01, c["volume"])
        buy_v += max(0.0, min(1.0, (c["close"] - c["low"]) / rng)) * wt
        tot_v += wt
    cvd_pct = int(round((buy_v / max(0.01, tot_v)) * 100.0))

    # Detect Clean Bullish & Bearish Order Blocks
    demand_blocks, supply_blocks = [], []
    for i in range(len(candles) - 3, max(2, len(candles) - 32), -1):
        c_ob = candles[i]
        c_next = candles[i + 1]
        if not demand_blocks and c_ob["close"] < c_ob["open"] and (c_next["close"] - c_next["open"]) >= atr * 0.65:
            if c_ob["low"] < closes[-1]:
                demand_blocks.append({"label": "OB", "top": c_ob["open"], "bottom": c_ob["low"]})
        if not supply_blocks and c_ob["close"] > c_ob["open"] and (c_next["open"] - c_next["close"]) >= atr * 0.65:
            if c_ob["high"] > closes[-1]:
                supply_blocks.append({"label": "OB", "top": c_ob["high"], "bottom": c_ob["open"]})
        if demand_blocks and supply_blocks:
            break

    price = closes[-1]
    prev_c = closes[-2]
    chg = price - prev_c
    chg_pct = (chg / max(1.0, prev_c)) * 100.0
    spread = round(max(0.20, min(0.55, atr * 0.12)), 2)

    smc_bias = "BULLISH" if price > e20[-1] >= e50[-1] else ("BEARISH" if price < e20[-1] <= e50[-1] else "NEUTRAL")
    side = "BUY" if smc_bias == "BULLISH" else ("SELL" if smc_bias == "BEARISH" else "NONE")

    # Session label by UTC hour
    hr = datetime.now(timezone.utc).hour
    if 12 <= hr < 16:
        sess_name = "London + NY Overlap"
    elif 7 <= hr < 12:
        sess_name = "London Session"
    elif 16 <= hr < 21:
        sess_name = "New York Session"
    else:
        sess_name = "Asian Session"

    return {
        "source": source_name,
        "session": {"name": sess_name},
        "price": round(price, 2),
        "bid": round(price, 2),
        "ask": round(price + spread, 2),
        "spread": spread,
        "change": round(chg, 2),
        "change_pct": round(chg_pct, 2),
        "rsi": round(rsi, 1),
        "atr": round(atr, 2),
        "ema20": round(e20[-1], 2),
        "ema50": round(e50[-1], 2),
        "ema20_line": ema20_line,
        "ema50_line": ema50_line,
        "candles": candles,
        "inst_levels": {
            "pdh": round(max(highs[-48:]), 2),
            "pdl": round(min(lows[-48:]), 2),
            "asian_high": 0.0,
            "asian_low": 0.0,
        },
        "quant": {"vwap": round(vwap, 2), "poc": round(poc, 2), "cvd_pct": cvd_pct, "squeeze_state": "NONE"},
        "smc": {"bias": smc_bias, "demand_blocks": demand_blocks, "supply_blocks": supply_blocks},
        "mtf": {"aligned": side if side != "NONE" else "MIXED", "timeframes": []},
        "smt": {"signal": "NONE"},
        "brain": {
            "can_trade": False,
            "side": side,
            "grade": "B+" if side != "NONE" else "WATCH",
            "confidence_score": 60 if side != "NONE" else 42,
            "score_breakdown": {
                "candidate_side": side,
                "buy_pts": 58 if side == "BUY" else 22,
                "sell_pts": 58 if side == "SELL" else 22,
            },
        },
    }


def _fetch_fast_public_gold_sync(tf: str) -> dict | None:
    """
    ប្រភពទៀនមាសគុណភាពខ្ពស់ & មិនជាប់ Geo-Block លើ Render US/EU/SG៖
    1) Binance Vision CDN (PAXGUSDT) — ទៀនពេញរលូនលឿនបំផុត
    2) OKX (XAUT-USDT) — Liquidity ខ្ពស់ខ្លាំង
    3) Bybit (XAUTUSDT) — Backup ទី ៣
    4) Kraken (PAXGUSD) — Emergency ចុងក្រោយបង្អស់
    """
    # 1) Binance Vision Official Public Market Data CDN (Never Geo-Blocked on Render)
    b_iv = BINANCE_IV.get(tf, "5m")
    b_data = _http_get_json(
        f"https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval={b_iv}&limit=100",
        timeout=3.2,
    )
    if isinstance(b_data, list) and len(b_data) >= 25:
        candles = [
            {
                "time": int(_sf(row[0]) / 1000),
                "open": _sf(row[1]),
                "high": _sf(row[2]),
                "low": _sf(row[3]),
                "close": _sf(row[4]),
                "volume": _sf(row[5], 1.0),
            }
            for row in b_data[-100:]
        ]
        built = _build_payload_from_candles(candles, tf, "Binance Gold Spot (Live)")
        if built and _is_candle_quality_good(built["candles"]):
            return built

    # 2) OKX XAUT-USDT
    bar = OKX_BAR.get(tf, "5m")
    o_data = _http_get_json(
        f"https://www.okx.com/api/v5/market/candles?instId=XAUT-USDT&bar={bar}&limit=100",
        timeout=3.2,
    )
    if isinstance(o_data, dict) and isinstance(o_data.get("data"), list) and len(o_data["data"]) >= 25:
        rows = list(reversed(o_data["data"]))
        candles = [
            {
                "time": int(_sf(row[0]) / 1000),
                "open": _sf(row[1]),
                "high": _sf(row[2]),
                "low": _sf(row[3]),
                "close": _sf(row[4]),
                "volume": _sf(row[5], 1.0),
            }
            for row in rows[-100:]
        ]
        built = _build_payload_from_candles(candles, tf, "OKX Gold XAUT (Live)")
        if built and _is_candle_quality_good(built["candles"]):
            return built

    # 3) Bybit XAUTUSDT
    by_iv = BYBIT_IV.get(tf, "5")
    by_data = _http_get_json(
        f"https://api.bybit.com/v5/market/kline?category=spot&symbol=XAUTUSDT&interval={by_iv}&limit=100",
        timeout=3.2,
    )
    if isinstance(by_data, dict):
        blist = ((by_data.get("result") or {}).get("list")) or []
        if len(blist) >= 25:
            rows = list(reversed(blist))
            candles = [
                {
                    "time": int(_sf(row[0]) / 1000),
                    "open": _sf(row[1]),
                    "high": _sf(row[2]),
                    "low": _sf(row[3]),
                    "close": _sf(row[4]),
                    "volume": _sf(row[5], 1.0),
                }
                for row in rows[-100:]
            ]
            built = _build_payload_from_candles(candles, tf, "Bybit Gold XAUT (Live)")
            if built and _is_candle_quality_good(built["candles"]):
                return built

    # 4) Kraken PAXG/USD (Last resort only)
    k_iv = KRAKEN_IV.get(tf, 5)
    k_data = _http_get_json(f"https://api.kraken.com/0/public/OHLC?pair=PAXGUSD&interval={k_iv}", timeout=3.5)
    if isinstance(k_data, dict) and isinstance(k_data.get("result"), dict):
        for val in k_data["result"].values():
            if isinstance(val, list) and len(val) >= 25:
                candles = [
                    {
                        "time": int(_sf(row[0])),
                        "open": _sf(row[1]),
                        "high": _sf(row[2]),
                        "low": _sf(row[3]),
                        "close": _sf(row[4]),
                        "volume": _sf(row[6], 1.0),
                    }
                    for row in val[-100:]
                ]
                built = _build_payload_from_candles(candles, tf, "Kraken PAXG (Backup)")
                if built:
                    return built

    return None


def _find_market_endpoint(fastapi_app):
    global _cached_market_endpoint
    if _cached_market_endpoint is not None:
        return _cached_market_endpoint
    candidates = []
    for r in getattr(fastapi_app, "routes", []):
        path = getattr(r, "path", "") or ""
        methods = getattr(r, "methods", set()) or set()
        if "GET" not in methods or not path.startswith("/api/"):
            continue
        if any(s in path for s in ("reaksmey", "admin", "analytics", "health", "chat", "news", "expert", "backtest", "audit")):
            continue
        score = 100 if "market" in path else (80 if any(k in path for k in ("gold", "chart", "data", "signal")) else 20)
        candidates.append((score, path, r.endpoint))
    candidates.sort(key=lambda x: x[0], reverse=True)
    _cached_market_endpoint = candidates[0][2] if candidates else None
    return _cached_market_endpoint


def _merge_clean_candles_into_internal(internal_data: dict, fast_data: dict | None, tf: str) -> dict:
    """បើទៀនពីប្រភពដើមស្អាតប្រើដើម តែបើទៀនដើមដាច់ៗ/សំប៉ែត យកទៀនស្អាតពី Binance/OKX មកជំនួស"""
    clean_int = _sanitize_candles(internal_data.get("candles") or [], tf)
    if _is_candle_quality_good(clean_int):
        internal_data["candles"] = clean_int
        return internal_data
    if fast_data and _is_candle_quality_good(fast_data.get("candles") or []):
        # Calibrate fast candles to internal real spot price so chart matches MT5 price
        int_px = _sf(internal_data.get("bid") or internal_data.get("price"), 0.0)
        fast_px = _sf(fast_data.get("price"), 0.0)
        offset = (int_px - fast_px) if (int_px > 1000 and fast_px > 1000 and abs(int_px - fast_px) <= 35.0) else 0.0
        fixed_candles = [
            {
                "time": c["time"],
                "open": round(c["open"] + offset, 2),
                "high": round(c["high"] + offset, 2),
                "low": round(c["low"] + offset, 2),
                "close": round(c["close"] + offset, 2),
                "volume": c["volume"],
            }
            for c in fast_data["candles"]
        ]
        internal_data["candles"] = fixed_candles
        internal_data["ema20_line"] = [
            {"time": x["time"], "value": round(x["value"] + offset, 2)} for x in fast_data.get("ema20_line") or []
        ]
        internal_data["ema50_line"] = [
            {"time": x["time"], "value": round(x["value"] + offset, 2)} for x in fast_data.get("ema50_line") or []
        ]
    return internal_data


def _trigger_fast_bg_refresh(tf: str) -> None:
    """Single-Flight Fast Refresh: មិនបង្កើត Thread ជាន់គ្នាឡើយ"""
    with _mem_lock:
        if tf in _in_flight_fast:
            return
        _in_flight_fast.add(tf)

    def _job():
        try:
            res = _fetch_fast_public_gold_sync(tf)
            if res:
                with _mem_lock:
                    existing = _tf_cache.get(tf)
                    # បើមាន V8 brain ក្នុង Cache រួចហើយ រក្សា brain/mtf/macro ទុក ហើយអាប់ដេតតែទៀន+តម្លៃថ្មី
                    if existing and existing[1].get("brain") and existing[1].get("source") != res.get("source"):
                        merged = dict(existing[1])
                        merged["candles"] = res["candles"]
                        merged["ema20_line"] = res["ema20_line"]
                        merged["ema50_line"] = res["ema50_line"]
                        merged["ema20"] = res["ema20"]
                        merged["ema50"] = res["ema50"]
                        merged["rsi"] = res["rsi"]
                        merged["atr"] = res["atr"]
                        merged["price"] = res["price"]
                        merged["bid"] = res["bid"]
                        merged["ask"] = res["ask"]
                        merged["change"] = res["change"]
                        merged["change_pct"] = res["change_pct"]
                        _tf_cache[tf] = (time.monotonic(), merged)
                    else:
                        _tf_cache[tf] = (time.monotonic(), res)
        finally:
            with _mem_lock:
                _in_flight_fast.discard(tf)

    _fast_pool.submit(_job)


def _trigger_internal_bg_refresh(request: Request, tf: str) -> None:
    """Single-Flight Internal V8 Refresh: រត់តែ 1 Worker គត់ ការពារកុំឱ្យ Render គាំង CPU/RAM"""
    global _internal_fail_until
    now_m = time.monotonic()
    if now_m < _internal_fail_until:
        return
    endpoint = _find_market_endpoint(request.app)
    if endpoint is None:
        return

    with _mem_lock:
        if tf in _in_flight_internal:
            return
        _in_flight_internal.add(tf)

    sig = inspect.signature(endpoint)
    kwargs: dict[str, Any] = {}
    for name, param in sig.parameters.items():
        if name in ("interval", "tf", "timeframe"):
            kwargs[name] = tf
        elif name == "request":
            kwargs[name] = request
        elif param.default is not inspect.Parameter.empty:
            dv = param.default
            kwargs[name] = dv.default if isinstance(dv, Param) else dv

    if inspect.iscoroutinefunction(endpoint):
        async def _async_job():
            global _internal_fail_until
            try:
                res = await asyncio.wait_for(endpoint(**kwargs), timeout=8.0)
                parsed = json.loads(res.body.decode("utf-8")) if hasattr(res, "body") else (res if isinstance(res, dict) else None)
                if isinstance(parsed, dict) and _sf(parsed.get("bid") or parsed.get("price")) > 1000:
                    fast_ref = _tf_cache.get(tf)[1] if tf in _tf_cache else None
                    clean = _merge_clean_candles_into_internal(parsed, fast_ref, tf)
                    with _mem_lock:
                        _tf_cache[tf] = (time.monotonic(), clean)
            except Exception:
                _internal_fail_until = time.monotonic() + 20.0
            finally:
                with _mem_lock:
                    _in_flight_internal.discard(tf)

        asyncio.create_task(_async_job())
    else:
        def _sync_job():
            global _internal_fail_until
            try:
                res = endpoint(**kwargs)
                parsed = json.loads(res.body.decode("utf-8")) if hasattr(res, "body") else (res if isinstance(res, dict) else None)
                if isinstance(parsed, dict) and _sf(parsed.get("bid") or parsed.get("price")) > 1000:
                    with _mem_lock:
                        fast_ref = _tf_cache.get(tf)[1] if tf in _tf_cache else None
                    clean = _merge_clean_candles_into_internal(parsed, fast_ref, tf)
                    with _mem_lock:
                        _tf_cache[tf] = (time.monotonic(), clean)
            except Exception:
                _internal_fail_until = time.monotonic() + 20.0
            finally:
                with _mem_lock:
                    _in_flight_internal.discard(tf)

        _internal_pool.submit(_sync_job)


async def _fetch_market_render_safe(request: Request, interval: str, ttl: float) -> dict | None:
    """
    Non-blocking Stale-While-Revalidate៖
    - បើមាន Cache ត្រឡប់ភ្លាម (<5ms) ហើយ Refresh នៅផ្ទៃក្រោយ (Single-Flight មិនហៀរ Thread)
    - ពេល Cold Start លើ Render៖ ទាញទៀនលឿនពី Binance Vision/OKX ភ្លាម (<1s) ហើយឱ្យ V8 Brain Sync តាមក្រោយ
    """
    tf = interval if interval in VALID_TFS else "5m"
    now_m = time.monotonic()
    with _mem_lock:
        cached = _tf_cache.get(tf)

    if cached:
        age = now_m - cached[0]
        if age >= ttl:
            _trigger_fast_bg_refresh(tf)
            _trigger_internal_bg_refresh(request, tf)
        return cached[1]

    # Cold Start: Fetch crisp candles fast so Render NEVER hangs or times out!
    loop = asyncio.get_running_loop()
    fast_data = await loop.run_in_executor(_fast_pool, _fetch_fast_public_gold_sync, tf)
    if fast_data:
        with _mem_lock:
            _tf_cache[tf] = (time.monotonic(), fast_data)
        # Kick off V8 Brain enrichment in background without blocking the first chart paint
        _trigger_internal_bg_refresh(request, tf)
        return fast_data

    return None


def _compute_quant_metrics(payload: dict, atr: float, vwap: float) -> dict:
    candles = payload.get("candles") or []
    price = _sf(payload.get("bid") or payload.get("price"), 0.0)
    ema20 = _sf(payload.get("ema20"), price)
    ema50 = _sf(payload.get("ema50"), price)
    rsi = _sf(payload.get("rsi"), 50.0)

    m = {
        "price": price, "ema9": price, "ema20": ema20, "ema50": ema50, "rsi": rsi,
        "ema20_slope": 0.0, "ema50_slope": 0.0, "linreg_slope": 0.0,
        "macd_hist": 0.0, "macd_rising": False, "stoch_k": 50.0, "bb_pctb": 0.5,
        "bb_bw": 0.01, "eff_ratio": 0.35, "is_choppy": False, "range_pos": 0.5,
        "bos": "NONE", "sweep": "NONE", "fvg": "NONE", "roc": 0.0,
        "body_sum_3": 0.0, "body_sum_2": 0.0, "impulse_pct": 50,
        "last_body": 0.0, "last_range": atr,
        "upper_wick_r": 0.0, "lower_wick_r": 0.0, "body_ratio": 0.5,
        "bear_reversal": False, "bull_reversal": False,
        "bear_breakout": False, "bull_breakout": False,
        "hh_hl": False, "lh_ll": False, "vol_surge": False,
        "swing_high": price + max(atr * 1.4, 2.5), "swing_low": price - max(atr * 1.4, 2.5),
        "recent_peak": price + max(atr * 1.2, 2.0), "recent_trough": price - max(atr * 1.2, 2.0),
        "regime_label": "NEUTRAL", "regime_tone": "info",
    }
    if len(candles) < 20 or price <= 1000:
        return m

    closes = [_sf(c.get("close"), price) for c in candles[-40:]]
    opens = [_sf(c.get("open"), price) for c in candles[-40:]]
    highs = [_sf(c.get("high"), price) for c in candles[-40:]]
    lows = [_sf(c.get("low"), price) for c in candles[-40:]]
    vols = [_sf(c.get("volume"), 1.0) for c in candles[-40:]]

    e9 = _ema_series(closes, 9)
    e12 = _ema_series(closes, 12)
    e20 = _ema_series(closes, 20)
    e26 = _ema_series(closes, 26)
    e50 = _ema_series(closes, 50)
    macd_line = [a - b for a, b in zip(e12, e26)]
    macd_sig = _ema_series(macd_line, 9)
    hist = [a - b for a, b in zip(macd_line, macd_sig)]

    m["ema9"] = e9[-1]
    m["ema20_slope"] = e20[-1] - e20[-4]
    m["ema50_slope"] = e50[-1] - e50[-5]
    m["macd_hist"] = hist[-1]
    m["macd_rising"] = hist[-1] > hist[-2]

    n = 8
    ys = closes[-n:]
    xm = (n - 1) / 2.0
    ym = sum(ys) / n
    m["linreg_slope"] = sum((i - xm) * (ys[i] - ym) for i in range(n)) / (sum((i - xm) ** 2 for i in range(n)) or 1.0)

    w20 = closes[-20:]
    sma20 = sum(w20) / 20.0
    std20 = math.sqrt(sum((x - sma20) ** 2 for x in w20) / 20.0)
    if std20 > 0.05:
        bb_up, bb_lo = sma20 + 2.0 * std20, sma20 - 2.0 * std20
        m["bb_pctb"] = (price - bb_lo) / max(0.1, bb_up - bb_lo)
        m["bb_bw"] = (bb_up - bb_lo) / max(1.0, sma20)

    h14, l14 = max(highs[-14:]), min(lows[-14:])
    if h14 - l14 > 0.1:
        m["stoch_k"] = ((price - l14) / (h14 - l14)) * 100.0

    h24, l24 = max(highs[-24:]), min(lows[-24:])
    if h24 - l24 > 0.4:
        m["range_pos"] = max(0.0, min(1.0, (price - l24) / (h24 - l24)))

    m["swing_high"] = max(highs[-8:])
    m["swing_low"] = min(lows[-8:])
    m["recent_peak"] = max(highs[-5:])
    m["recent_trough"] = min(lows[-5:])
    prev_sh = max(highs[-14:-3])
    prev_sl = min(lows[-14:-3])
    m["hh_hl"] = m["swing_high"] > prev_sh and m["swing_low"] >= prev_sl - atr * 0.25
    m["lh_ll"] = m["swing_low"] < prev_sl and m["swing_high"] <= prev_sh + atr * 0.25

    if closes[-1] > prev_sh and closes[-2] <= prev_sh + atr * 0.35:
        m["bos"] = "BULL_BOS"
    elif closes[-1] < prev_sl and closes[-2] >= prev_sl - atr * 0.35:
        m["bos"] = "BEAR_BOS"

    for idx in (-1, -2):
        if lows[idx] < prev_sl and closes[idx] > prev_sl:
            m["sweep"] = "BULL_SWEEP"
            break
        if highs[idx] > prev_sh and closes[idx] < prev_sh:
            m["sweep"] = "BEAR_SWEEP"
            break

    for i in range(len(closes) - 1, len(closes) - 6, -1):
        if lows[i] > highs[i - 2] + max(0.25, atr * 0.12):
            m["fvg"] = "BULL_FVG"
            break
        if highs[i] < lows[i - 2] - max(0.25, atr * 0.12):
            m["fvg"] = "BEAR_FVG"
            break

    c12 = closes[-12:]
    path = sum(abs(c12[i] - c12[i - 1]) for i in range(1, len(c12)))
    er = (abs(c12[-1] - c12[0]) / path) if path > 0.05 else 0.0
    m["eff_ratio"] = round(er, 2)
    m["roc"] = closes[-1] - closes[-5]

    lr = max(0.05, highs[-1] - lows[-1])
    lb = closes[-1] - opens[-1]
    b2 = (closes[-1] - opens[-1]) + (closes[-2] - opens[-2])
    b3 = sum(closes[i] - opens[i] for i in (-1, -2, -3))
    r3 = sum(max(0.05, highs[i] - lows[i]) for i in (-1, -2, -3))
    m["last_range"] = lr
    m["last_body"] = lb
    m["body_sum_2"] = b2
    m["body_sum_3"] = b3
    m["impulse_pct"] = int(max(0, min(100, round(50 + (b3 / max(0.5, r3)) * 50))))
    m["upper_wick_r"] = (highs[-1] - max(opens[-1], closes[-1])) / lr
    m["lower_wick_r"] = (min(opens[-1], closes[-1]) - lows[-1]) / lr
    m["body_ratio"] = abs(lb) / lr

    near_24h_high = m["recent_peak"] >= h24 - atr * 0.45
    near_24h_low = m["recent_trough"] <= l24 + atr * 0.45
    red_shift = (lb < -atr * 0.28 and closes[-1] < e9[-1]) or (b2 < -atr * 0.65 and closes[-1] < lows[-2])
    green_shift = (lb > atr * 0.28 and closes[-1] > e9[-1]) or (b2 > atr * 0.65 and closes[-1] > highs[-2])
    bear_engulf = lb < 0 and closes[-1] < opens[-2] and abs(lb) > atr * 0.45
    bull_engulf = lb > 0 and closes[-1] > opens[-2] and abs(lb) > atr * 0.45

    m["bear_reversal"] = near_24h_high and (red_shift or bear_engulf) and closes[-1] < m["recent_peak"] - atr * 0.45
    m["bull_reversal"] = near_24h_low and (green_shift or bull_engulf) and closes[-1] > m["recent_trough"] + atr * 0.45
    m["bear_breakout"] = closes[-1] < ema20 and lb < -atr * 0.45 and m["body_ratio"] >= 0.45 and b2 < -atr * 0.60
    m["bull_breakout"] = closes[-1] > ema20 and lb > atr * 0.45 and m["body_ratio"] >= 0.45 and b2 > atr * 0.60

    avg_v = sum(vols[-12:-2]) / 10.0 if len(vols) >= 12 else 1.0
    m["vol_surge"] = vols[-1] > avg_v * 1.20 or vols[-2] > avg_v * 1.20

    ema_gap = abs(ema20 - ema50)
    if m["bear_reversal"]:
        m["regime_label"], m["regime_tone"] = "TOP REVERSAL SELL", "bear"
    elif m["bull_reversal"]:
        m["regime_label"], m["regime_tone"] = "BOTTOM REVERSAL BUY", "bull"
    elif er >= 0.38 and ema_gap >= atr * 0.25:
        m["regime_label"], m["regime_tone"] = ("STRONG UPTREND", "bull") if price > ema20 >= ema50 else (("STRONG DOWNTREND", "bear") if price < ema20 <= ema50 else ("MOMENTUM SHIFT", "info"))
    elif er <= 0.14 and ema_gap < atr * 0.22:
        m["is_choppy"] = True
        m["regime_label"], m["regime_tone"] = "CHOP / RANGE", "warn"
    else:
        m["regime_label"], m["regime_tone"] = ("BULLISH BIAS", "bull") if price > ema20 > ema50 else (("BEARISH BIAS", "bear") if price < ema20 < ema50 else ("ACTIVE SWING", "info"))
    return m


def _enrich_mt5_plan(side: str, price: float, raw_plan: dict, atr: float, m: dict, is_reversal: bool) -> dict:
    plan = dict(raw_plan or {})
    if price <= 1000 or side not in ("BUY", "SELL"):
        return plan
    if is_reversal or (side == "SELL" and m["bear_breakout"]) or (side == "BUY" and m["bull_breakout"]):
        entry = round(price, 2)
    else:
        raw_e = _sf(plan.get("entry"), price)
        entry = round(raw_e, 2) if (1000 < raw_e and abs(raw_e - price) <= atr * 1.25) else round(price, 2)

    min_sl, max_sl = max(2.2, atr * 0.90), max(6.0, atr * 1.85)
    if side == "BUY":
        struct_sl = min(m["recent_trough"], m["swing_low"]) - max(0.45, atr * 0.20)
        sl_dist = max(min_sl, min(max_sl, entry - struct_sl))
        sl, tp1, tp2, tp3 = round(entry - sl_dist, 2), round(entry + sl_dist * 1.75, 2), round(entry + sl_dist * 2.80, 2), round(entry + sl_dist * 4.00, 2)
    else:
        struct_sl = max(m["recent_peak"], m["swing_high"]) + max(0.45, atr * 0.20)
        sl_dist = max(min_sl, min(max_sl, struct_sl - entry))
        sl, tp1, tp2, tp3 = round(entry + sl_dist, 2), round(entry - sl_dist * 1.75, 2), round(entry - sl_dist * 2.80, 2), round(entry - sl_dist * 4.00, 2)

    plan.update({"entry": entry, "sl": sl, "tp": tp1, "tp1": tp1, "tp2": tp2, "tp3": tp3, "rr_num": round(abs(tp1 - entry) / max(0.5, sl_dist), 2)})
    return plan


def _node(name: str, ok: bool, veto: bool = False) -> dict:
    return {"name": name, "st": "VETO" if veto else ("PASS" if ok else "WAIT")}


def _pack_pillar(pid: str, nodes: list[dict], msg: str, short: str, hard_veto_msg: str = "") -> dict:
    p10 = sum(1 for n in nodes if n["st"] == "PASS")
    v_cnt = sum(1 for n in nodes if n["st"] == "VETO")
    st = "VETO" if (v_cnt > 0 or hard_veto_msg) else ("PASS" if p10 >= 6 else ("WARN" if p10 <= 3 else "WAIT"))
    return {"id": pid, "state": st, "pass_10": p10, "veto_10": v_cnt, "msg": hard_veto_msg or msg, "short": short, "nodes": nodes}


def _build_100_brains(payload: dict, payload_htf: dict | None, bid_pct: int, ask_pct: int, tf1: str) -> dict:
    brain = payload.get("brain") or {}
    brain_htf = (payload_htf or {}).get("brain") or {}
    mtf = payload.get("mtf") or {}
    smc = payload.get("smc") or {}
    quant = payload.get("quant") or brain.get("quant") or {}
    smt = payload.get("smt") or brain.get("smt") or {}
    cal_news = payload.get("news") or {}

    price = _sf(payload.get("bid") or payload.get("price"), 0.0)
    spread = _sf(payload.get("spread"), 0.25)
    atr = max(_sf(payload.get("atr"), 2.5), 0.5)
    vwap = _sf(quant.get("vwap"), 0.0)
    poc = _sf(quant.get("poc"), 0.0)
    cvd_pct = int(_sf(quant.get("cvd_pct"), 50))
    cvd_div = str(quant.get("cvd_divergence") or "NONE")
    sqz = str(quant.get("squeeze_state") or "NONE")

    can_trade = bool(brain.get("can_trade"))
    b_side = str(brain.get("side") or "NONE").upper()
    htf_side = str(brain_htf.get("side") or "NONE").upper()
    htf_can = bool(brain_htf.get("can_trade"))
    cand_side = str((brain.get("score_breakdown") or {}).get("candidate_side") or "NONE").upper()
    buy_pts = int(_sf((brain.get("score_breakdown") or {}).get("buy_pts"), 0))
    sell_pts = int(_sf((brain.get("score_breakdown") or {}).get("sell_pts"), 0))
    ai_rank = brain.get("ai_rank_pct")
    grade = str(brain.get("grade") or "WAIT")
    conf = int(_sf(brain.get("confidence_score"), 0))

    m = _compute_quant_metrics(payload, atr, vwap)

    is_reversal = False
    if m["bear_reversal"] or m["bear_breakout"]:
        side, is_reversal = "SELL", m["bear_reversal"]
    elif m["bull_reversal"] or m["bull_breakout"]:
        side, is_reversal = "BUY", m["bull_reversal"]
    elif b_side in ("BUY", "SELL"):
        side = b_side
    elif cand_side in ("BUY", "SELL"):
        side = cand_side
    elif buy_pts >= sell_pts + 6:
        side = "BUY"
    elif sell_pts >= buy_pts + 6:
        side = "SELL"
    else:
        side = "BUY" if m["price"] > m["ema20"] else ("SELL" if m["price"] < m["ema20"] else "NONE")

    is_b, is_s = side == "BUY", side == "SELL"
    double_tf = bool(htf_side == side and side in ("BUY", "SELL"))
    raw_plan = brain.get("plan") or brain.get("preview_plan") or payload.get("setup") or {}
    plan = _enrich_mt5_plan(side, price, raw_plan, atr, m, is_reversal)
    entry_p = _sf(plan.get("entry"), price)
    rr_num = _sf(plan.get("rr_num"), 0.0)
    dist_ema20 = (price - m["ema20"]) if is_b else ((m["ema20"] - price) if is_s else 0.0)
    pos_pct = int(round(m["range_pos"] * 100))

    # 1) ANTI-CHASE
    extreme_top_buy = is_b and m["range_pos"] >= 0.91 and dist_ema20 > atr * 1.55 and not m["bull_breakout"]
    extreme_bot_sell = is_s and m["range_pos"] <= 0.09 and dist_ema20 > atr * 1.55 and not m["bear_breakout"]
    wick_wall_buy = is_b and m["range_pos"] >= 0.85 and m["upper_wick_r"] >= 0.55
    wick_wall_sell = is_s and m["range_pos"] <= 0.15 and m["lower_wick_r"] >= 0.55
    chase_hard_veto = extreme_top_buy or extreme_bot_sell or wick_wall_buy or wick_wall_sell
    p_chase = _pack_pillar(
        "ANTI-CHASE",
        [
            _node("Not Top/Bot", not (extreme_top_buy or extreme_bot_sell), veto=(extreme_top_buy or extreme_bot_sell)),
            _node("No WickWall", not (wick_wall_buy or wick_wall_sell), veto=(wick_wall_buy or wick_wall_sell)),
            _node("EMA20 Dist", dist_ema20 <= max(2.8, atr * 1.85)),
            _node("Entry Close", abs(price - entry_p) <= max(2.2, atr * 0.90)),
            _node("Good Zone", (m["range_pos"] <= 0.78 if is_b else m["range_pos"] >= 0.22 if is_s else True)),
            _node("Rev/Pullbk", is_reversal or abs(price - m["ema20"]) <= max(2.4, atr * 1.2)),
            _node("BB Room", (m["bb_pctb"] < 1.05 if is_b else m["bb_pctb"] > -0.05 if is_s else True)),
            _node("RSI Room", (m["rsi"] < 75 if is_b else m["rsi"] > 25 if is_s else True)),
            _node("Stoch Room", (m["stoch_k"] < 88 if is_b else m["stoch_k"] > 12 if is_s else True)),
            _node("Clean Move", m["last_range"] <= atr * 3.2),
        ],
        f"Safe Entry Zone (Range {pos_pct}%)",
        f"Rng {pos_pct}%",
        f"ហាមទិញលើកំពូល (Range {pos_pct}%)" if (extreme_top_buy or wick_wall_buy) else (f"ហាមលក់នៅបាតផុត (Range {pos_pct}%)" if (extreme_bot_sell or wick_wall_sell) else ""),
    )

    # 2) TREND CORE
    p_trend = _pack_pillar(
        "TREND CORE",
        [
            _node("Px vs EMA9", (price > m["ema9"]) if is_b else (price < m["ema9"]) if is_s else False),
            _node("Px vs EMA20", (price > m["ema20"]) if is_b else (price < m["ema20"]) if is_s else False),
            _node("EMA20/50", (m["ema20"] >= m["ema50"] or m["bull_reversal"]) if is_b else (m["ema20"] <= m["ema50"] or m["bear_reversal"]) if is_s else False),
            _node("LinReg Dir", (m["linreg_slope"] > 0) if is_b else (m["linreg_slope"] < 0) if is_s else False),
            _node("EMA20 Slp", (m["ema20_slope"] >= 0 or m["bull_reversal"]) if is_b else (m["ema20_slope"] <= 0 or m["bear_reversal"]) if is_s else False),
            _node("Swing Seq", (m["hh_hl"] or m["bull_reversal"]) if is_b else (m["lh_ll"] or m["bear_reversal"]) if is_s else False),
            _node("Reversal", m["bull_reversal"] if is_b else m["bear_reversal"] if is_s else False),
            _node("Breakout", m["bull_breakout"] if is_b else m["bear_breakout"] if is_s else False),
            _node("Dual-TF", double_tf),
            _node("Regime OK", (m["regime_tone"] == "bull" if is_b else m["regime_tone"] == "bear" if is_s else False)),
        ],
        f"{m['regime_label']} | EMA9 {'<' if is_s else '>'} Px",
        m["regime_label"][:10],
    )

    # 3) STRUCTURE
    smc_bias = str(smc.get("bias") or "NEUTRAL").upper()
    p_struct = _pack_pillar(
        "STRUCTURE",
        [
            _node("SMC/Rev", (smc_bias == "BULLISH" or m["bull_reversal"]) if is_b else (smc_bias == "BEARISH" or m["bear_reversal"]) if is_s else False),
            _node("BOS/Break", (m["bos"] == "BULL_BOS" or m["bull_breakout"]) if is_b else (m["bos"] == "BEAR_BOS" or m["bear_breakout"]) if is_s else False),
            _node("FVG Zone", (m["fvg"] == "BULL_FVG") if is_b else (m["fvg"] == "BEAR_FVG") if is_s else False),
            _node("Sweep OK", (m["sweep"] == "BULL_SWEEP" or m["bull_reversal"]) if is_b else (m["sweep"] == "BEAR_SWEEP" or m["bear_reversal"]) if is_s else False),
            _node("Prem/Disc", (m["range_pos"] <= 0.68 if is_b else m["range_pos"] >= 0.32 if is_s else False)),
            _node("Bar Shift", (m["last_body"] > 0 if is_b else m["last_body"] < 0 if is_s else False)),
            _node("2-Bar Shft", (m["body_sum_2"] > 0 if is_b else m["body_sum_2"] < 0 if is_s else False)),
            _node("Swing Clr", (m["swing_high"] - m["swing_low"]) >= atr * 1.0),
            _node("Brain OK", (can_trade and b_side == side) or is_reversal),
            _node("HTF Side", htf_side == side),
        ],
        f"SMC {smc_bias} | Range {pos_pct}% | {'REVERSAL' if is_reversal else m['bos']}",
        f"Rng {pos_pct}%",
    )

    # 4) LIQUIDITY
    p_liq = _pack_pillar(
        "LIQUIDITY",
        [
            _node("No CVD Div", not ((is_b and cvd_div == "BEAR_DIV") or (is_s and cvd_div == "BULL_DIV"))),
            _node("No OB Wall", not ((is_b and ask_pct >= 72) or (is_s and bid_pct >= 72))),
            _node("CVD Favor", (cvd_pct >= 50 if is_b else cvd_pct <= 50 if is_s else False)),
            _node("Book Favor", (bid_pct >= 48 if is_b else ask_pct >= 48 if is_s else False)),
            _node("VWAP/Rev", (vwap > 0 and ((is_b and price >= vwap) or (is_s and price <= vwap))) or is_reversal),
            _node("POC Align", (poc > 0 and ((is_b and price >= poc) or (is_s and price <= poc))) or is_reversal),
            _node("Vol Surge", m["vol_surge"]),
            _node("Liq Sweep", bool(brain.get("liquidity_sweep") or m["sweep"] != "NONE" or is_reversal)),
            _node("Book Bal", abs(bid_pct - ask_pct) <= 45),
            _node("Active Liq", atr >= 1.0),
        ],
        f"CVD {cvd_pct}% | Book B{bid_pct}/S{ask_pct}",
        f"CVD {cvd_pct}%",
    )

    # 5) MOMENTUM
    p_mom = _pack_pillar(
        "MOMENTUM",
        [
            _node("Last Body", (m["last_body"] > 0 if is_b else m["last_body"] < 0 if is_s else False)),
            _node("2-Bar Mom", (m["body_sum_2"] > 0 if is_b else m["body_sum_2"] < 0 if is_s else False)),
            _node("3-Bar Mom", (m["body_sum_3"] > 0 if is_b else m["body_sum_3"] < 0 if is_s else False)),
            _node("MACD Hist", (m["macd_hist"] > 0 if is_b else m["macd_hist"] < 0 if is_s else False)),
            _node("MACD Turn", m["macd_rising"] if is_b else (not m["macd_rising"]) if is_s else False),
            _node("ROC Dir", (m["roc"] > 0 if is_b else m["roc"] < 0 if is_s else False)),
            _node("RSI Bias", (m["rsi"] >= 45 if is_b else m["rsi"] <= 60 if is_s else False)),
            _node("Stoch Turn", (m["stoch_k"] >= 35 if is_b else m["stoch_k"] <= 75 if is_s else False)),
            _node("Squeeze", sqz in ("FIRING", "ON") or m["vol_surge"]),
            _node("Impulse", (m["impulse_pct"] >= 52 if is_b else m["impulse_pct"] <= 48 if is_s else False)),
        ],
        f"Impulse {m['impulse_pct']}% | RSI {m['rsi']:.1f} | ROC {m['roc']:+.1f}",
        f"IMP {m['impulse_pct']}%",
    )

    # 6) PRICE ACTION
    p_pa = _pack_pillar(
        "PRICE ACTION",
        [
            _node("Clean Wick", (m["upper_wick_r"] < 0.50 if is_b else m["lower_wick_r"] < 0.50 if is_s else True)),
            _node("Body >30%", m["body_ratio"] >= 0.30),
            _node("Body >50%", m["body_ratio"] >= 0.50),
            _node("Engulf/Shft", (m["bull_reversal"] or m["bull_breakout"]) if is_b else (m["bear_reversal"] or m["bear_breakout"]) if is_s else False),
            _node("Close Str", (m["upper_wick_r"] < 0.30 if is_b else m["lower_wick_r"] < 0.30 if is_s else False)),
            _node("No Doji", m["body_ratio"] >= 0.20),
            _node("Dir Match", (m["last_body"] >= 0 if is_b else m["last_body"] <= 0 if is_s else False)),
            _node("EMA9 Side", (price >= m["ema9"] if is_b else price <= m["ema9"] if is_s else False)),
            _node("Active Bar", m["last_range"] >= atr * 0.45),
            _node("FollowThru", (m["body_sum_2"] > atr * 0.35 if is_b else m["body_sum_2"] < -atr * 0.35 if is_s else False)),
        ],
        f"Body {int(m['body_ratio']*100)}% | {'Reversal Shift' if is_reversal else 'Price Flow'}",
        f"Body {int(m['body_ratio']*100)}%",
    )

    # 7) HTF LOCK
    mtf_al = str(mtf.get("aligned") or "MIXED").upper()
    tfs = {str(t.get("label") or "").upper(): str(t.get("bias") or "NEUTRAL").upper() for t in (mtf.get("timeframes") or [])}
    htf_rsi = _sf((payload_htf or {}).get("rsi"), 50.0)
    p_htf = _pack_pillar(
        "HTF LOCK",
        [
            _node("5m/15m", tfs.get("15M") == side or is_reversal),
            _node("1H Align", tfs.get("1H") == side),
            _node("4H Align", tfs.get("4H") == side),
            _node("1D Align", tfs.get("1D") == side),
            _node("MTF Match", mtf_al == side or mtf_al == "MIXED"),
            _node("HTF Brain", htf_side == side),
            _node("HTF CanTrd", htf_can and htf_side == side),
            _node("HTF Room", (htf_rsi < 74 if is_b else htf_rsi > 26 if is_s else True)),
            _node("Dual-TF", double_tf),
            _node("Turn Allow", is_reversal or m["bear_breakout"] or m["bull_breakout"]),
        ],
        f"MTF {mtf_al} | 15m:{tfs.get('15M','-')} 1H:{tfs.get('1H','-')}",
        f"MTF {mtf_al[:4]}",
    )

    # 8) VOLATILITY
    dead_atr = atr < 0.50
    p_vol = _pack_pillar(
        "VOLATILITY",
        [
            _node("ATR Alive", not dead_atr, veto=dead_atr),
            _node("Not Choppy", not m["is_choppy"]),
            _node("ATR >= 1.2", atr >= 1.2),
            _node("ATR <= 15", atr <= 15.0),
            _node("ER >= 0.20", m["eff_ratio"] >= 0.20),
            _node("ER >= 0.32", m["eff_ratio"] >= 0.32),
            _node("Spd/ATR OK", (spread / max(0.5, atr)) <= 0.32),
            _node("Bar Active", m["last_range"] >= atr * 0.35),
            _node("Trend Qual", m["regime_tone"] in ("bull", "bear")),
            _node("Vol Surge", m["vol_surge"] or m["eff_ratio"] >= 0.28),
        ],
        f"ER {m['eff_ratio']} | ATR ${atr:.2f}",
        f"ER {m['eff_ratio']}",
        "ទីផ្សារងាប់ (ATR < $0.50)" if dead_atr else "",
    )

    # 9) AI & MACRO
    v8_p = (brain.get("pillars") or {}).get("v8_ai") or {}
    v8_b, v8_s = int(_sf(v8_p.get("buy"), 0)), int(_sf(v8_p.get("sell"), 0))
    smt_sig = str(smt.get("signal") or "NONE")
    g_bias = str((brain.get("global_news") or {}).get("bias") or "NEUTRAL").upper()
    sess = brain.get("session_edge") or {}
    p_ai = _pack_pillar(
        "AI & MACRO",
        [
            _node("No SMT Trp", not ((is_b and smt_sig == "BEAR_SMT") or (is_s and smt_sig == "BULL_SMT"))),
            _node("V8 Align", (is_b and v8_b >= 12) or (is_s and v8_s >= 12) or is_reversal),
            _node("AI Rank OK", ai_rank is None or ((is_b and _sf(ai_rank) >= 48) or (is_s and _sf(ai_rank) <= 52))),
            _node("Conf >= 55", conf >= 55 or is_reversal),
            _node("Grade OK", grade in ("A+", "A", "B+", "B") or is_reversal),
            _node("Killzone", int(_sf(sess.get("bonus"), 0)) >= 0),
            _node("News OK", (is_b and g_bias != "BEARISH") or (is_s and g_bias != "BULLISH")),
            _node("War Safe", str((brain.get("war_news") or {}).get("level") or "LOW").upper() != "EXTREME"),
            _node("Score Edge", abs(buy_pts - sell_pts) >= 10 or is_reversal),
            _node("Mkt Active", not _is_forex_weekend_utc()),
        ],
        f"V8 {f'{ai_rank:.0f}%' if ai_rank is not None else '--'} | {sess.get('name_km', 'Active')}",
        f"AI {conf}%",
    )

    # 10) RISK SHIELD
    cb = brain.get("circuit_breaker") or {}
    red_news = bool(cal_news.get("danger") or brain.get("is_danger") or str(brain.get("status")) == "BLOCKED")
    bad_spd = spread > 1.35
    wknd = _is_forex_weekend_utc()
    p_risk = _pack_pillar(
        "RISK SHIELD",
        [
            _node("No RedNews", not red_news, veto=red_news),
            _node("No AntiChp", not bool(cb.get("active")), veto=bool(cb.get("active"))),
            _node("Spread OK", not bad_spd, veto=bad_spd),
            _node("Mkt Open", not wknd, veto=wknd),
            _node("R:R >= 1.5", rr_num >= 1.50),
            _node("R:R >= 1.7", rr_num >= 1.70),
            _node("SL Protect", abs(entry_p - _sf(plan.get("sl"), entry_p)) >= 1.8),
            _node("SL <= Max", abs(entry_p - _sf(plan.get("sl"), entry_p)) <= max(9.0, atr * 2.2)),
            _node("TP1 Valid", _sf(plan.get("tp1"), 0.0) > 1000),
            _node("Expectancy", rr_num >= 1.65 and spread <= 1.0),
        ],
        f"R:R {rr_num:.1f}:1 | Spread ${spread:.2f}",
        f"R:R {rr_num:.1f}",
        "ព័ត៌មានក្រហម (Red News)" if red_news else ("Spread ខ្ពស់ពេក" if bad_spd else ("ផ្សារបិទចុងសប្ដាហ៍" if wknd else "")),
    )

    pillars = [p_chase, p_trend, p_struct, p_liq, p_mom, p_pa, p_htf, p_vol, p_ai, p_risk]
    pass_100 = sum(p["pass_10"] for p in pillars)
    veto_pillars = [p for p in pillars if p["state"] == "VETO"]
    veto_100 = sum(p["veto_10"] for p in pillars)

    strong_setup = (
        side in ("BUY", "SELL")
        and rr_num >= 1.50
        and (
            pass_100 >= 62
            or (is_reversal and pass_100 >= 56)
            or ((m["bear_breakout"] or m["bull_breakout"]) and pass_100 >= 58)
            or (can_trade and b_side == side and pass_100 >= 56)
        )
    )

    if veto_pillars:
        verdict, stage = "VETO", "VETO"
        verdict_label = f"{veto_pillars[0]['id']} VETO - NO TRADE"
    elif strong_setup:
        verdict = "LONG" if side == "BUY" else "SHORT"
        stage = side
        tag = "REVERSAL" if is_reversal else ("BREAKOUT" if (m["bear_breakout"] or m["bull_breakout"]) else "TREND")
        verdict_label = f"{verdict} {tag} • {pass_100}/100"
    elif side in ("BUY", "SELL") and pass_100 >= 48:
        verdict, stage = "WAIT", f"PREPARE_{side}"
        verdict_label = f"PREPARE {side} • {pass_100}/100"
    else:
        verdict, stage = "WAIT", "WATCH"
        verdict_label = f"MONITORING • {pass_100}/100"

    why_km = []
    if stage == "VETO":
        why_km = [f"{v['id']}: {v['msg']}" for v in veto_pillars[:3]]
    elif side in ("BUY", "SELL"):
        if is_reversal:
            why_km.append(f"ចាប់បានការបង្វិលទិសពី{'កំពូល' if is_s else 'បាត'} (Reversal • Range {pos_pct}%)")
        elif m["bear_breakout"] or m["bull_breakout"]:
            why_km.append(f"ទៀនទម្លុះ EMA20 មានសំទុះខ្លាំង (Breakout Impulse {m['impulse_pct']}%)")
        if (is_b and m["body_sum_2"] > 0) or (is_s and m["body_sum_2"] < 0):
            why_km.append(f"ទៀន ២ ដើមចុងក្រោយរុញស្របទិស {side} ច្បាស់ (Body {int(m['body_ratio']*100)}%)")
        if double_tf:
            why_km.append("Timeframe តូច និងធំ (Dual-TF) គាំទ្រទិសដូចគ្នា")
        if rr_num >= 1.5:
            why_km.append(f"100 Brains អនុម័ត {pass_100}/100 • R:R {rr_num:.1f}:1 • SL ${plan.get('sl', '--')}")
    if not why_km:
        why_km = [f"100 Brains កំពុងស្កេន ({pass_100}/100 PASS) • រង់ចាំសំទុះច្បាស់"]

    sl_p, tp1_p = _sf(plan.get("sl"), 0.0), _sf(plan.get("tp1"), 0.0)
    if stage == "BUY":
        act_code = "BUY REVERSAL" if is_reversal else "BUY NOW (MT5)"
        head_km = f"អាចចូល BUY XAU/USD ({pass_100}/100 Brains) — {'បង្វិលឡើងពីបាត' if is_reversal else 'សំទុះឡើងច្បាស់'}"
        sum_km = f"Entry ${entry_p:.2f} • SL ${sl_p:.2f} • TP1 ${tp1_p:.2f} (R:R {rr_num:.1f}:1) • {why_km[0]}"
        p_badge, p_title = "BUY READY", f"100 Brains អនុម័ត BUY ({pass_100}/100 PASS • 0 Veto)"
    elif stage == "SELL":
        act_code = "SELL REVERSAL" if is_reversal else "SELL NOW (MT5)"
        head_km = f"អាចចូល SELL XAU/USD ({pass_100}/100 Brains) — {'បង្វិលចុះពីកំពូល' if is_reversal else 'សំទុះចុះច្បាស់'}"
        sum_km = f"Entry ${entry_p:.2f} • SL ${sl_p:.2f} • TP1 ${tp1_p:.2f} (R:R {rr_num:.1f}:1) • {why_km[0]}"
        p_badge, p_title = "SELL READY", f"100 Brains អនុម័ត SELL ({pass_100}/100 PASS • 0 Veto)"
    elif stage in ("PREPARE_BUY", "PREPARE_SELL"):
        act_code = f"ត្រៀម {side}"
        head_km = f"ត្រៀម {side} XAU/USD ({pass_100}/100) — ជិតគ្រប់លក្ខខណ្ឌចូល"
        sum_km = f"{why_km[0]} • បើក MT5 ត្រៀមនៅតំបន់ ${entry_p:.2f}"
        p_badge, p_title = f"ត្រៀម {side}", f"ត្រៀម {side} នៅ ${entry_p:.2f} ({pass_100}/100 PASS)"
    elif stage == "VETO":
        act_code = "NO TRADE (VETO)"
        head_km = f"ហាមចូលផ្សារ — {veto_pillars[0]['id']} ការពារហានិភ័យ"
        sum_km = f"មូលហេតុ៖ {veto_pillars[0]['msg']}"
        p_badge, p_title = "VETO BLOCK", f"ការពារដើមទុន — មាន {len(veto_pillars)} Hard Veto"
    else:
        act_code = "WAIT CONFIRM"
        head_km = f"កំពុងតាមដាន 100 Brains ({pass_100}/100 PASS)"
        sum_km = f"ទីផ្សារ {m['regime_label']} (ER {m['eff_ratio']} • Range {pos_pct}%) • រង់ចាំទៀនបញ្ជាក់"
        p_badge, p_title = "MONITORING", "100 Micro-Brains កំពុងស្កេនរក Reversal ឬ Trend ច្បាស់"

    checklist = [
        {"label": "Anti-Chase Safe", "ok": p_chase["state"] != "VETO"},
        {"label": "Trend / Reversal", "ok": p_trend["pass_10"] >= 5 or is_reversal},
        {"label": "SMC Structure", "ok": p_struct["pass_10"] >= 5},
        {"label": "Price Action", "ok": p_pa["pass_10"] >= 5},
        {"label": "Liquidity & CVD", "ok": p_liq["pass_10"] >= 5},
        {"label": "Impulse Mom", "ok": p_mom["pass_10"] >= 5},
        {"label": "Clean Volatility", "ok": p_vol["state"] != "VETO"},
        {"label": "Risk & R:R >=1.5", "ok": p_risk["state"] != "VETO" and rr_num >= 1.5},
    ]

    chase_guard_km = "TOP/BOT VETO" if chase_hard_veto else ("REVERSAL READY" if is_reversal else "SAFE ZONE")
    alert_obj = _resolve_smart_alert(stage, tf1, p_badge, head_km, why_km, plan)

    return {
        "agents": pillars,
        "vetoes": veto_pillars,
        "passes_count": sum(1 for p in pillars if p["state"] == "PASS"),
        "confluence_pct": pass_100,
        "verdict": verdict,
        "stage": stage,
        "verdict_label": verdict_label,
        "target_side": side,
        "double_tf_aligned": double_tf,
        "buy_pts": buy_pts,
        "sell_pts": sell_pts,
        "conf": pass_100,
        "grade": "A+" if pass_100 >= 76 else ("A" if pass_100 >= 64 else ("B+" if pass_100 >= 56 else grade)),
        "plan": plan,
        "price": price,
        "spread": spread,
        "atr": atr,
        "vwap": round(vwap, 2) if vwap > 0 else None,
        "poc": round(poc, 2) if poc > 0 else None,
        "cvd_pct": cvd_pct,
        "cvd_div": cvd_div,
        "squeeze_state": sqz,
        "matrix100": {
            "total": 100,
            "pass_count": pass_100,
            "veto_count": veto_100,
            "buy_brains": pass_100 if is_b else max(0, 100 - pass_100 - veto_100),
            "sell_brains": pass_100 if is_s else max(0, 100 - pass_100 - veto_100),
            "chase_guard_km": chase_guard_km,
            "quadrants": {
                "scout": f"{p_trend['pass_10'] + p_struct['pass_10']}/20",
                "recall": f"{p_ai['pass_10'] + p_htf['pass_10']}/20",
                "execute": act_code.split(" ")[0],
                "risk": f"{veto_100} VETO" if veto_100 > 0 else f"{p_chase['pass_10'] + p_risk['pass_10']}/20",
            },
            "pillars": pillars,
        },
        "decision": {
            "action_code": act_code,
            "regime_label": m["regime_label"],
            "regime_tone": m["regime_tone"],
            "structure_tag": f"{'REVERSAL' if is_reversal else m['bos']} • Range {pos_pct}% • ER {m['eff_ratio']}",
            "quality_score": pass_100,
            "headline_km": head_km,
            "summary_km": sum_km,
            "checklist": checklist,
        },
        "prepare": {
            "readiness_pct": pass_100,
            "badge_km": p_badge,
            "title_km": p_title,
            "why_km": why_km,
        },
        "alert": alert_obj,
    }


def _resolve_smart_alert(stage: str, tf1: str, badge_km: str, title_km: str, why_km: list[str], plan: dict) -> dict | None:
    if stage not in ("PREPARE_BUY", "PREPARE_SELL", "BUY", "SELL"):
        return None
    bucket = int(time.time()) // 240
    key = f"{bucket}|{tf1}|{stage}"
    with _mem_lock:
        if _telemetry["last_alert_key"] != key:
            _telemetry["last_alert_key"] = key
            al = {
                "id": f"al_{bucket}_{tf1}_{stage}",
                "stage": stage,
                "badge_km": badge_km,
                "title_km": title_km,
                "why_km": why_km[:3],
                "tf": tf1,
                "time": _now_kh().strftime("%H:%M:%S"),
                "entry": _sf(plan.get("entry"), 0.0),
                "sl": _sf(plan.get("sl"), 0.0),
                "tp1": _sf(plan.get("tp1") or plan.get("tp"), 0.0),
            }
            _telemetry["active_alert"] = al
            _append_log("TRI PISAL", f"[{badge_km}] {title_km} | E ${al['entry']:.2f} / SL ${al['sl']:.2f}", "win" if stage in ("BUY", "SELL") else "prep")
            return al
        return _telemetry.get("active_alert")


def _update_veto_telemetry(consensus: dict) -> None:
    bucket = str(int(time.time()) // 300)
    with _mem_lock:
        vb = _telemetry["last_veto_bucket"]
        for v in consensus.get("vetoes") or []:
            aid = v["id"]
            if vb.get(aid) != bucket:
                vb[aid] = bucket
                _telemetry["veto_counts"][aid] = int(_telemetry["veto_counts"].get(aid, 0)) + 1
                _append_log(aid, f"VETO: {v['msg']}", "veto")


@router.get("/reaksmey")
@router.get("/desk")
async def serve_reaksmey_desk():
    for candidate in (BASE_DIR / "static" / "reaksmey.html", BASE_DIR / "reaksmey.html"):
        if candidate.is_file():
            return FileResponse(str(candidate))
    raise HTTPException(status_code=404, detail="static/reaksmey.html not found")


@router.get("/api/reaksmey/snapshot")
async def get_reaksmey_snapshot(
    request: Request,
    tf1: str = "5m",
    tf2: str = "15m",
    bid_pct: int = 50,
    ask_pct: int = 50,
):
    tf1 = tf1.lower() if tf1.lower() in VALID_TFS else "5m"
    tf2 = tf2.lower() if tf2.lower() in VALID_TFS else "15m"

    # TTL 5s for TF1 & 12s for TF2 (Render CPU-friendly; Frontend WebSocket updates 100ms ticks live)
    if tf2 == tf1:
        data1 = await _fetch_market_render_safe(request, tf1, ttl=5.0)
        data2 = data1
    else:
        data1, data2 = await asyncio.gather(
            _fetch_market_render_safe(request, tf1, ttl=5.0),
            _fetch_market_render_safe(request, tf2, ttl=12.0),
        )
        data2 = data2 or data1

    if not data1:
        raise HTTPException(status_code=503, detail="Connecting to XAU/USD feed...")

    consensus = _build_100_brains(data1, data2, max(0, min(100, bid_pct)), max(0, min(100, ask_pct)), tf1)
    _update_veto_telemetry(consensus)

    with _mem_lock:
        logs_copy = list(_telemetry["signal_logs"][:30])
        veto_copy = dict(_telemetry["veto_counts"])

    def _pack_chart(d: dict, tf_label: str) -> dict:
        candles = (d.get("candles") or [])[-85:]
        q = d.get("quant") or (d.get("brain") or {}).get("quant") or {}
        inst = d.get("inst_levels") or {}
        return {
            "tf": tf_label,
            "price": _sf(d.get("bid") or d.get("price"), 0.0),
            "bid": _sf(d.get("bid") or d.get("price"), 0.0),
            "ask": _sf(d.get("ask") or d.get("price"), 0.0),
            "spread": _sf(d.get("spread"), 0.25),
            "change": _sf(d.get("change"), 0.0),
            "change_pct": _sf(d.get("change_pct"), 0.0),
            "rsi": round(_sf(d.get("rsi"), 50.0), 1),
            "atr": round(_sf(d.get("atr"), 2.0), 2),
            "ema20": _sf(d.get("ema20"), 0.0),
            "ema50": _sf(d.get("ema50"), 0.0),
            "vwap": _sf(q.get("vwap"), 0.0),
            "poc": _sf(q.get("poc"), 0.0),
            "cvd_pct": int(_sf(q.get("cvd_pct"), 50)),
            "squeeze_state": str(q.get("squeeze_state") or "NONE"),
            "inst_levels": {
                "pdh": _sf(inst.get("pdh"), 0.0),
                "pdl": _sf(inst.get("pdl"), 0.0),
                "asian_high": _sf(inst.get("asian_high"), 0.0),
                "asian_low": _sf(inst.get("asian_low"), 0.0),
            },
            "ema20_line": (d.get("ema20_line") or [])[-85:],
            "ema50_line": (d.get("ema50_line") or [])[-85:],
            "candles": candles,
            "smc": d.get("smc") or {},
            "brain_side": (d.get("brain") or {}).get("side", "NONE"),
            "brain_can_trade": bool((d.get("brain") or {}).get("can_trade")),
            "brain_grade": (d.get("brain") or {}).get("grade", "WATCH"),
            "plan": (d.get("brain") or {}).get("plan") or (d.get("brain") or {}).get("preview_plan"),
        }

    return {
        "ok": True,
        "weekend_closed": _is_forex_weekend_utc(),
        "server_time_kh": _now_kh().strftime("%a %I:%M:%S %p ICT"),
        "source": data1.get("source", "XAU/USD Live"),
        "session": (data1.get("session") or {}).get("name", "Live Market"),
        "price": _sf(data1.get("bid") or data1.get("price"), 0.0),
        "bid": _sf(data1.get("bid") or data1.get("price"), 0.0),
        "ask": _sf(data1.get("ask") or data1.get("price"), 0.0),
        "spread": _sf(data1.get("spread"), 0.25),
        "mtf": data1.get("mtf") or {},
        "tf_scanner": data1.get("tf_scanner") or {},
        "macro": (data1.get("brain") or {}).get("macro") or {},
        "smt": data1.get("smt") or {},
        "consensus": consensus,
        "chart1": _pack_chart(data1, tf1),
        "chart2": _pack_chart(data2, tf2),
        "signal_logs": logs_copy,
        "veto_counts": veto_copy,
        "desk": {
            "feed_logs": logs_copy,
            "veto_counts": veto_copy,
            "banner": {
                "tag": consensus["decision"]["action_code"],
                "title": consensus["decision"]["headline_km"],
                "sub": consensus["decision"]["summary_km"],
            },
        },
    }