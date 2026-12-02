import hashlib
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from .cache import cache
from .payload import build_full_payload_sync

router = APIRouter(prefix="/api/mobile", tags=["Mobile Brain API"])

KH_TZ = timezone(timedelta(hours=7))
MOBILE_API_KEY = os.getenv("MOBILE_API_KEY", "").strip()

_VALID_TFS = ("1m", "5m", "15m", "1h", "4h", "1d")
_TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}

_exec_lock = threading.Lock()
_executed_signals: dict[str, dict[str, Any]] = {}
_MAX_EXEC_HISTORY = 80


def _sf(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if (v == v and math.isfinite(v)) else default
    except Exception:
        return default


def _now_kh_str() -> str:
    return datetime.now(KH_TZ).strftime("%Y-%m-%d %H:%M:%S ICT")


def _is_weekend_utc() -> bool:
    now = datetime.now(timezone.utc)
    wd, hr = now.weekday(), now.hour
    return wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22)


def _check_mobile_key(request: Request, key: str | None) -> None:
    """
    ប្រសិនបើបានកំណត់ Environment Variable 'MOBILE_API_KEY' លើ Render
    កម្មវិធីទូរស័ព្ទត្រូវផ្ញើ ?key=... ឬ Header 'X-API-Key'។
    បើមិនបានកំណត់ទេ អាចហៅប្រើបានដោយផ្ទាល់។
    """
    if not MOBILE_API_KEY:
        return
    supplied = (key or request.headers.get("x-api-key") or "").strip()
    if supplied != MOBILE_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid Mobile API Key")


def _verify_geometry(side: str, entry: float, sl: float, tp1: float, tp2: float, tp3: float) -> bool:
    if entry <= 1000.0 or sl <= 1000.0 or tp1 <= 1000.0:
        return False
    if side == "BUY":
        return sl < entry < tp1 and (tp2 <= 0 or tp2 > tp1) and (tp3 <= 0 or tp3 >= tp2)
    if side == "SELL":
        return sl > entry > tp1 > 1000.0 and (tp2 <= 0 or tp2 < tp1) and (tp3 <= 0 or tp3 <= tp2)
    return False


def _calc_lot_size(balance: float, risk_pct: float, sl_dist: float, spread: float) -> tuple[float, float]:
    bal = max(10.0, min(1_000_000.0, balance))
    rp = max(0.1, min(5.0, risk_pct))
    risk_usd = bal * (rp / 100.0)
    eff_dist = max(1.2, sl_dist + max(0.15, spread))
    raw_lot = risk_usd / (eff_dist * 100.0)
    lot = round(max(0.01, min(5.0, raw_lot)), 2)
    actual_risk = round(lot * eff_dist * 100.0, 2)
    return lot, actual_risk


def _make_stable_signal_id(tf: str, side: str, plan: dict[str, Any], entry: float, sl: float, tp1: float) -> str:
    """
    ប្រើ plan_id ដែលចាក់សោរពី Server ជាគោល ដើម្បីធានាថា signal_id មិនផ្លាស់ប្តូរតាម Tick
    ការពារដាច់ខាតកុំឱ្យកម្មវិធីទូរស័ព្ទចុចទិញជាន់ជើងដដែល ២ ដង។
    """
    plan_id = str(plan.get("plan_id") or "").strip().upper()
    if plan_id:
        return f"XAU_{tf.upper()}_{side}_{plan_id}"

    tf_sec = _TF_SECONDS.get(tf, 3600)
    bucket = int(time.time() // tf_sec)
    raw = f"XAUUSD|{tf}|{side}|{round(entry, 1)}|{round(sl, 1)}|{round(tp1, 1)}|{bucket}"
    short_hash = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8].upper()
    return f"XAU_{tf.upper()}_{side}_{short_hash}"


def _build_mobile_decision(
    payload: dict | None,
    tf: str,
    balance: float,
    risk_pct: float,
    mode: str,
) -> dict[str, Any]:
    now_ts = int(time.time())
    tf_sec = _TF_SECONDS.get(tf, 3600)
    weekend = _is_weekend_utc()

    if not payload or _sf(payload.get("price"), 0.0) <= 1000.0:
        return {
            "ok": False,
            "symbol": "XAUUSD",
            "tf": tf,
            "signal_id": None,
            "can_execute": False,
            "already_executed": False,
            "action": "WAIT",
            "side": "NONE",
            "order_type": "NONE",
            "message": "កំពុងភ្ជាប់ទិន្នន័យតម្លៃមាសផ្ទាល់ សូមព្យាយាមម្តងទៀត",
            "execution": None,
            "plan_lock": None,
            "safety": {
                "weekend_closed": weekend,
                "red_news_danger": False,
                "spread_ok": False,
                "geometry_ok": False,
                "limit_price_valid": False,
                "block_reason": "NO_LIVE_FEED",
            },
            "server_time_kh": _now_kh_str(),
            "ts": now_ts,
        }

    price = round(_sf(payload.get("bid") or payload.get("price"), 0.0), 2)
    bid = round(_sf(payload.get("bid"), price), 2)
    ask = round(_sf(payload.get("ask"), price + 0.25), 2)
    spread = round(max(0.05, _sf(payload.get("spread"), ask - bid)), 2)

    brain = payload.get("brain") or {}
    b100 = brain.get("brains100") or {}
    council = payload.get("ai_council") or {}
    news = payload.get("news") or {}
    smc = payload.get("smc") or {}
    mtf = payload.get("mtf") or {}
    auditor = council.get("auditor") or {}

    plan = brain.get("precision_plan") or brain.get("plan") or brain.get("preview_plan") or {}
    side = str(plan.get("side") or brain.get("side") or "NONE").upper()
    if side not in ("BUY", "SELL"):
        side = "NONE"

    market_entry = round(ask if side == "BUY" else (bid if side == "SELL" else price), 2)
    limit_entry = round(_sf(plan.get("limit_entry") or plan.get("entry"), price), 2)
    sl = round(_sf(plan.get("sl"), 0.0), 2)
    be = round(_sf(plan.get("be") or plan.get("be_trigger"), 0.0), 2)
    tp1 = round(_sf(plan.get("tp1") or plan.get("tp"), 0.0), 2)
    tp2 = round(_sf(plan.get("tp2"), 0.0), 2)
    tp3 = round(_sf(plan.get("tp3"), 0.0), 2)

    limit_dist = round(_sf(plan.get("limit_distance_usd"), abs(price - limit_entry)), 2)
    limit_status = str(plan.get("limit_status") or "WAITING_LIMIT").upper()
    risk_lim = abs(limit_entry - sl) if sl > 1000.0 else 0.0
    risk_mkt = abs(market_entry - sl) if sl > 1000.0 else 0.0

    rr_limit = round(abs(tp1 - limit_entry) / max(0.5, risk_lim), 2) if (sl > 1000.0 and tp1 > 1000.0) else 0.0
    rr_market = (
        round(((tp1 - market_entry) if side == "BUY" else (market_entry - tp1)) / max(0.5, risk_mkt), 2)
        if (side in ("BUY", "SELL") and sl > 1000.0 and tp1 > 1000.0)
        else 0.0
    )

    # ផ្ទៀងផ្ទាត់តម្លៃ Limit តាមក្បួន MT5 (BUY_LIMIT < ask, SELL_LIMIT > bid)
    min_broker_gap = max(spread * 1.1, 0.20)
    limit_price_valid = False
    if side == "BUY":
        limit_price_valid = (limit_entry <= ask - min_broker_gap)
    elif side == "SELL":
        limit_price_valid = (limit_entry >= bid + min_broker_gap)

    # កំណត់ប្រភេទ Order (MARKET ឬ LIMIT) ឱ្យត្រូវតាមក្បួន MT5 ១០០%
    near_thr = 2.8 if tf == "1h" else (4.2 if tf in ("4h", "1d") else 1.4)
    if mode == "market":
        chosen_order = "MARKET"
    elif mode == "limit":
        chosen_order = "LIMIT"
    else:
        if (not limit_price_valid or limit_status == "FILLED_ACTIVE" or limit_dist <= near_thr) and rr_market >= 1.35:
            chosen_order = "MARKET"
        else:
            chosen_order = "LIMIT"

    chosen_entry = market_entry if chosen_order == "MARKET" else limit_entry
    chosen_risk = abs(chosen_entry - sl) if sl > 1000.0 else 0.0
    chosen_rr = rr_market if chosen_order == "MARKET" else rr_limit

    # Safety & Execution Gate Verification
    red_danger = bool(news.get("danger"))
    spread_ok = spread <= 1.25
    geom_ok = _verify_geometry(side, chosen_entry, sl, tp1, tp2, tp3)
    veto_cnt = int(_sf(b100.get("veto_count"), 0))
    is_blocked = bool(brain.get("is_danger") or str(brain.get("status", "")).upper() == "BLOCKED" or veto_cnt > 0)
    brain_ready = bool(brain.get("can_trade")) and side in ("BUY", "SELL")
    min_rr_req = 1.35 if chosen_order == "MARKET" else 1.50

    block_reason = ""
    if weekend:
        block_reason = "MARKET_CLOSED_WEEKEND"
    elif red_danger:
        block_reason = "RED_NEWS_USD_DANGER"
    elif not spread_ok:
        block_reason = f"SPREAD_TOO_HIGH_{spread:.2f}"
    elif is_blocked:
        block_reason = "AI_VETO_BLOCKED"
    elif chosen_order == "LIMIT" and not limit_price_valid:
        block_reason = "LIMIT_PRICE_PASSED_USE_MARKET"
    elif not geom_ok:
        block_reason = "INVALID_SL_TP_GEOMETRY"
    elif chosen_rr < min_rr_req:
        block_reason = f"RR_BELOW_MIN_{chosen_rr:.2f}"
    elif not brain_ready:
        block_reason = "WAITING_CONFIRMATION"

    can_execute = (block_reason == "")
    if can_execute:
        action = f"{side}_{chosen_order}"
    elif block_reason in ("MARKET_CLOSED_WEEKEND", "RED_NEWS_USD_DANGER", "AI_VETO_BLOCKED") or block_reason.startswith("SPREAD_"):
        action = "BLOCKED"
    else:
        action = "WAIT"

    lot, risk_usd = _calc_lot_size(balance, risk_pct, chosen_risk, spread) if chosen_risk > 0 else (0.01, 0.0)
    reward_tp1_usd = round(lot * max(0.0, abs(tp1 - chosen_entry) - spread) * 100.0, 2) if tp1 > 1000.0 else 0.0

    sig_id = (
        _make_stable_signal_id(tf, side, plan, limit_entry, sl, tp1)
        if (side in ("BUY", "SELL") and sl > 1000.0 and tp1 > 1000.0)
        else None
    )

    with _exec_lock:
        already_exec = bool(sig_id and sig_id in _executed_signals)

    if already_exec:
        can_execute = False
        block_reason = "ALREADY_EXECUTED"

    last_choch = smc.get("last_choch") or {}
    choch_type = str(last_choch.get("type") or "")
    choch_side = "BUY" if choch_type.endswith("_UP") else ("SELL" if choch_type.endswith("_DOWN") else "NONE")

    expires_ts = int(_sf(plan.get("expires_ts"), now_ts + min(tf_sec, 1800)))
    rem_sec = max(0, expires_ts - now_ts)

    return {
        "ok": True,
        "symbol": "XAUUSD",
        "tf": tf,
        "signal_id": sig_id,
        "can_execute": can_execute,
        "already_executed": already_exec,
        "action": action,
        "side": side,
        "order_type": chosen_order if side in ("BUY", "SELL") else "NONE",
        "plan_lock": {
            "plan_id": plan.get("plan_id"),
            "locked": bool(plan.get("locked", False)),
            "limit_status": limit_status,
            "locked_at_ts": int(_sf(plan.get("locked_at_ts"), now_ts)),
            "expires_ts": expires_ts,
            "remaining_sec": rem_sec,
        },
        "execution": {
            "price_now": price,
            "bid": bid,
            "ask": ask,
            "spread": spread,
            "entry": chosen_entry,
            "market_entry": market_entry,
            "limit_entry": limit_entry,
            "limit_distance_usd": limit_dist,
            "sl": sl,
            "be": be,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "sl_pips": int(round(chosen_risk * 10)),
            "tp1_pips": int(round(abs(tp1 - chosen_entry) * 10)) if tp1 > 1000 else 0,
            "tp2_pips": int(round(abs(tp2 - chosen_entry) * 10)) if tp2 > 1000 else 0,
            "tp3_pips": int(round(abs(tp3 - chosen_entry) * 10)) if tp3 > 1000 else 0,
            "rr_active": chosen_rr,
            "rr_limit": rr_limit,
            "rr_market": rr_market,
            "recommended_lot": lot,
            "risk_usd": risk_usd,
            "reward_tp1_usd": reward_tp1_usd,
        },
        "smc_structure": {
            "poi_type": plan.get("poi_type", "SMC"),
            "sl_anchor_type": plan.get("sl_anchor_type", "SWING"),
            "zone_km": plan.get("zone_km", ""),
            "smc_bias": smc.get("bias", "NEUTRAL"),
            "choch_side": choch_side,
        },
        "quality": {
            "grade": brain.get("grade", "WATCH"),
            "confidence_score": int(_sf(brain.get("confidence_score"), 0)),
            "brains100_pass": int(_sf(b100.get("pass_count"), 0)),
            "veto_count": veto_cnt,
            "council_side": council.get("master_side", "WAIT"),
            "council_score": int(_sf(council.get("master_score"), 0)),
            "mtf_aligned": mtf.get("aligned", "MIXED"),
            "auditor_status": auditor.get("status", "UNKNOWN"),
        },
        "safety": {
            "weekend_closed": weekend,
            "red_news_danger": red_danger,
            "spread_ok": spread_ok,
            "geometry_ok": geom_ok,
            "limit_price_valid": limit_price_valid,
            "block_reason": block_reason,
        },
        "reasons": (brain.get("reasons") or [])[:3],
        "valid_until_ts": expires_ts,
        "server_time_kh": _now_kh_str(),
        "ts": now_ts,
    }


@router.get("/health")
async def mobile_health():
    """Endpoint ស្រាលបំផុតសម្រាប់ទូរស័ព្ទ Ping និងដាស់ Server លើ Render Free"""
    return {
        "ok": True,
        "service": "mobile_brain_api",
        "weekend_closed": _is_weekend_utc(),
        "server_time_kh": _now_kh_str(),
        "ts": int(time.time()),
    }


@router.get("/signal")
async def get_mobile_signal(
    request: Request,
    tf: str = Query(default="1h", description="Timeframe: 1m, 5m, 15m, 1h, 4h, 1d"),
    balance: float = Query(default=100.0, ge=10.0, le=1000000.0),
    risk_pct: float = Query(default=1.0, ge=0.1, le=5.0),
    mode: str = Query(default="auto", description="auto | limit | market"),
    key: str | None = Query(default=None),
):
    """
    Endpoint ស្នូលសម្រាប់កម្មវិធីទូរស័ព្ទហៅយក Server-Locked Limit / Market / SL / BE / TP1-TP3 និង Lot Size
    """
    _check_mobile_key(request, key)
    tf_clean = tf.strip().lower()
    if tf_clean not in _VALID_TFS:
        raise HTTPException(status_code=400, detail=f"Unsupported timeframe '{tf}'. Use one of: {', '.join(_VALID_TFS)}")

    mode_clean = mode.strip().lower()
    if mode_clean not in ("auto", "limit", "market"):
        mode_clean = "auto"

    payload = build_full_payload_sync(tf_clean, include_extras=True)
    return _build_mobile_decision(payload, tf_clean, balance, risk_pct, mode_clean)


@router.get("/multi-tf")
async def get_mobile_multi_tf(
    request: Request,
    balance: float = Query(default=100.0, ge=10.0, le=1000000.0),
    risk_pct: float = Query(default=1.0, ge=0.1, le=5.0),
    mode: str = Query(default="auto"),
    key: str | None = Query(default=None),
):
    """
    ទាញយកសញ្ញា 15m, 1H, 4H ក្នុង Request តែ ១ ដង (Cache 5s ដើម្បីរលូនលើ Render Free)
    និងជ្រើសរើស best_signal ដែលមានពិន្ទុខ្ពស់បំផុតឱ្យទូរស័ព្ទប្រើភ្លាមៗ
    """
    _check_mobile_key(request, key)
    mode_clean = mode.strip().lower() if mode.strip().lower() in ("auto", "limit", "market") else "auto"

    def _compute():
        results: dict[str, dict[str, Any]] = {}
        best = None
        for tf_code in ("15m", "1h", "4h"):
            pl = build_full_payload_sync(tf_code, include_extras=True)
            sig = _build_mobile_decision(pl, tf_code, balance, risk_pct, mode_clean)
            results[tf_code] = sig
            if sig.get("can_execute"):
                score = int((sig.get("quality") or {}).get("confidence_score", 0))
                best_score = int((best.get("quality") or {}).get("confidence_score", 0)) if best else -1
                if best is None or score > best_score:
                    best = sig
        return {
            "ok": True,
            "symbol": "XAUUSD",
            "best_signal": best,
            "timeframes": results,
            "server_time_kh": _now_kh_str(),
            "ts": int(time.time()),
        }

    cache_key = f"mobile_mtf_{round(balance, 1)}_{round(risk_pct, 2)}_{mode_clean}"
    return cache.get_or_fetch(cache_key, 5.0, _compute)


@router.post("/ack")
async def acknowledge_mobile_execution(
    request: Request,
    key: str | None = Query(default=None),
):
    """
    ឱ្យកម្មវិធីទូរស័ព្ទរាយការណ៍មកវិញពេលចុចទិញ/លក់រួច ដើម្បីការពារការចុច Order ជាន់គ្នា
    Body JSON: { "signal_id": "XAU_1H_BUY_XXXXXXXX", "ticket": "123456", "status": "PLACED" }
    """
    _check_mobile_key(request, key)
    try:
        body = await request.json()
    except Exception:
        body = {}

    sig_id = str((body or {}).get("signal_id") or "").strip()
    if not sig_id:
        raise HTTPException(status_code=400, detail="Missing signal_id")

    record = {
        "signal_id": sig_id,
        "ticket": str((body or {}).get("ticket") or ""),
        "status": str((body or {}).get("status") or "PLACED").upper(),
        "ack_at_kh": _now_kh_str(),
        "ts": int(time.time()),
    }

    with _exec_lock:
        _executed_signals[sig_id] = record
        if len(_executed_signals) > _MAX_EXEC_HISTORY:
            oldest_keys = sorted(_executed_signals.keys(), key=lambda k: _executed_signals[k]["ts"])[:-_MAX_EXEC_HISTORY]
            for ok_k in oldest_keys:
                _executed_signals.pop(ok_k, None)

    return {"ok": True, "acknowledged": record}