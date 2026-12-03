import asyncio
import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from brain.shadow_audit_backtester import run_htf_backtest, shadow_audit
from brain.sniper_confirmation_engine import evaluate_active_trade_manager
from .config import safe_float
from .feeds import fetch_live_quote, get_mt5_offset, set_mt5_offset
from .payload import build_full_payload_sync, force_rescan_plan

mobile_brain_router = APIRouter(prefix="/api/mobile", tags=["Mobile Brain API"])

KH_TZ = timezone(timedelta(hours=7))
MOBILE_API_KEY = os.getenv("MOBILE_API_KEY", "").strip()
_VALID_TFS = {"1m", "5m", "15m", "1h", "4h", "1d"}

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXEC_STORE_PATH = os.path.join(BASE_DIR, "models", "mobile_executed_signals.json")

_exec_lock = threading.Lock()
_executed_signals: dict[str, dict[str, Any]] = {}
_recent_issued_signals: dict[str, dict[str, Any]] = {}
_global_cooldown_until: int = 0
_MAX_EXEC_HISTORY = 120
_SIGNAL_LOCK_TTL_SEC = 21600  # ចាក់សោរ signal_id ដដែលរហូត 6 ម៉ោង (ហាមដាក់ជាន់ដាច់ខាត)

# Rate-limit សម្រាប់ប៊ូតុង វិភាគថ្មី (ការពារ Render Free CPU មិនឱ្យជាប់គាំង)
_rescan_lock = threading.Lock()
_last_rescan_ts: dict[str, float] = {}
_RESCAN_COOLDOWN_SEC = 5.0


def _load_executed_signals() -> None:
    try:
        if os.path.exists(EXEC_STORE_PATH):
            with open(EXEC_STORE_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                _executed_signals.update(raw)
    except Exception as e:
        print(f"[MOBILE_ACK] load fallback: {e}")


def _save_executed_signals_locked() -> None:
    try:
        os.makedirs(os.path.dirname(EXEC_STORE_PATH), exist_ok=True)
        tmp = f"{EXEC_STORE_PATH}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_executed_signals, f, ensure_ascii=False, indent=2)
        os.replace(tmp, EXEC_STORE_PATH)
    except Exception as e:
        print(f"[MOBILE_ACK] save error: {e}")


_load_executed_signals()


def _now_kh_str() -> str:
    return datetime.now(KH_TZ).strftime("%Y-%m-%d %H:%M:%S ICT")


def _is_weekend_utc() -> bool:
    now = datetime.now(timezone.utc)
    wd, hr = now.weekday(), now.hour
    return wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22)


def _clean_tf(tf: str | None, default: str = "1h") -> str:
    t = str(tf or default).strip().lower()
    return t if t in _VALID_TFS else default


def _check_mobile_key(request: Request, key: str | None = None) -> None:
    if not MOBILE_API_KEY:
        return
    supplied = (key or request.headers.get("x-api-key") or "").strip()
    if supplied != MOBILE_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid Mobile API Key")


def _verify_geometry(side: str, entry: float, sl: float, tp1: float, tp2: float, tp3: float) -> bool:
    if entry <= 1000.0 or sl <= 1000.0 or tp1 <= 1000.0:
        return False
    if not all(math.isfinite(x) for x in (entry, sl, tp1)):
        return False
    if side == "BUY":
        return (
            sl < entry < tp1
            and (tp2 <= 0 or tp2 > tp1)
            and (tp3 <= 0 or tp2 <= 0 or tp3 >= tp2)
        )
    if side == "SELL":
        return (
            sl > entry > tp1 > 1000.0
            and (tp2 <= 0 or tp2 < tp1)
            and (tp3 <= 0 or tp2 <= 0 or tp3 <= tp2)
        )
    return False


def _compute_position_sizing(
    balance: float,
    risk_pct: float,
    sl_dist_usd: float,
    tp1_dist_usd: float,
    spread: float,
    account_type: str = "cent",
) -> dict[str, Any]:
    bal = max(5.0, safe_float(balance, 20.0))
    rpct = max(0.25, min(5.0, safe_float(risk_pct, 2.0)))
    spd = max(0.15, safe_float(spread, 0.30))
    eff_sl = max(1.50, safe_float(sl_dist_usd, 5.0) + spd)
    eff_tp1 = max(1.50, safe_float(tp1_dist_usd, 10.0) - spd)
    target_risk_usd = bal * (rpct / 100.0)

    acc = str(account_type or "cent").strip().lower()
    if acc == "standard":
        lot = round(max(0.01, min(10.0, target_risk_usd / (eff_sl * 100.0))), 2)
        actual_risk_usd = round(lot * 100.0 * eff_sl, 2)
        actual_tp1_usd = round(lot * 100.0 * eff_tp1, 2)
        symbol = "XAUUSD"
    else:
        acc = "cent"
        lot = round(max(0.01, min(5.0, target_risk_usd / eff_sl)), 2)
        actual_risk_usd = round(lot * eff_sl, 2)
        actual_tp1_usd = round(lot * eff_tp1, 2)
        symbol = "XAUUSDc"

    return {
        "account_type": acc,
        "symbol": symbol,
        "balance_usd": round(bal, 2),
        "balance_usc": int(round(bal * 100)),
        "risk_pct_target": round(rpct, 2),
        "risk_pct_actual": round((actual_risk_usd / bal) * 100.0, 2),
        "lot": lot,
        "risk_usd": actual_risk_usd,
        "risk_usc": int(round(actual_risk_usd * 100)),
        "tp1_usd": actual_tp1_usd,
        "tp1_usc": int(round(actual_tp1_usd * 100)),
    }


def _remember_issued_signal(
    sig_id: str | None,
    tf: str,
    side: str,
    order_type: str,
    entry: float,
    sl: float,
    tp1: float,
    now_ts: int,
) -> None:
    if not sig_id or side not in ("BUY", "SELL") or entry <= 1000.0:
        return
    with _exec_lock:
        _recent_issued_signals[sig_id] = {
            "tf": tf,
            "side": side,
            "order_type": order_type,
            "entry": round(entry, 2),
            "sl": round(sl, 2),
            "tp1": round(tp1, 2),
            "ts": now_ts,
        }
        if len(_recent_issued_signals) > 60:
            oldest = sorted(_recent_issued_signals.keys(), key=lambda k: _recent_issued_signals[k]["ts"])[:-60]
            for k in oldest:
                _recent_issued_signals.pop(k, None)


def _check_signal_lock_state(
    sig_id: str | None,
    tf: str,
    side: str,
    entry: float,
    bid: float,
    now_ts: int,
) -> tuple[bool, int, str, str]:
    """
    ប្រព័ន្ធការពារការដាក់ជើងជាន់គ្នា ៣ ជាន់ (Zero-Duplicate Order Guard):
    1) Single-Shot Lock: ហាមដាក់ signal_id ដដែលម្តងទី ២ ដាច់ខាត (ទោះ App ផ្ញើ CLOSED ហើយផុត 45s ក៏មិនលុប signal_id ដែរ!)
    2) Same-Zone Lock (±$2.50): បើធ្លាប់ដាក់ជើងទិសដូចគ្នានៅតម្លៃកៀកគ្នា ហើយមិនទាន់ប៉ះ SL/TP1 -> ហាមដាក់ជាន់គ្នា
    3) Cross-Signal Cooldown: រង់ចាំ cooldown_rem វិនាទី សម្រាប់តែសញ្ញា/តំបន់ថ្មីសុទ្ធប៉ុណ្ណោះ
    """
    with _exec_lock:
        # ១) ពិនិត្យ Exact signal_id Lock (មិនលុបចោលពេលផុត Cooldown ទេ!)
        if sig_id and sig_id in _executed_signals:
            rec = _executed_signals[sig_id]
            age = now_ts - int(safe_float(rec.get("ts"), 0))
            if age < _SIGNAL_LOCK_TTL_SEC:
                unlock_at = int(safe_float(rec.get("unlock_at"), 0))
                rem = max(0, unlock_at - now_ts) if unlock_at > now_ts else 0
                return (
                    True,
                    rem,
                    "ALREADY_EXECUTED",
                    "បានដាក់ផែនការនេះរួចហើយ — រង់ចាំសញ្ញាតំបន់ថ្មី (ការពារដាក់ជាន់គ្នា)",
                )

        # ២) ពិនិត្យ Same-Zone Duplicate Lock (±$2.50 លើ TF & Side ដូចគ្នា)
        if side in ("BUY", "SELL") and entry > 1000.0:
            zone_ttl = 1800 if tf in ("1m", "5m") else (3600 if tf == "15m" else 7200)
            for rec in _executed_signals.values():
                if str(rec.get("tf") or "").lower() != tf:
                    continue
                if str(rec.get("side") or "").upper() != side:
                    continue
                age = now_ts - int(safe_float(rec.get("ts"), 0))
                if age >= zone_ttl:
                    continue
                rec_entry = safe_float(rec.get("entry"), 0.0)
                if rec_entry <= 1000.0 or abs(entry - rec_entry) > 2.50:
                    continue

                rec_sl = safe_float(rec.get("sl"), 0.0)
                rec_tp1 = safe_float(rec.get("tp1"), 0.0)
                resolved = False
                if bid > 1000.0:
                    if side == "BUY":
                        resolved = (rec_sl > 1000.0 and bid <= rec_sl) or (rec_tp1 > 1000.0 and bid >= rec_tp1)
                    else:
                        resolved = (rec_sl > 1000.0 and bid >= rec_sl) or (rec_tp1 > 1000.0 and bid <= rec_tp1)

                if not resolved:
                    return (
                        True,
                        0,
                        "ALREADY_EXECUTED",
                        f"មានជើង {side} ក្បែរ ${rec_entry:.2f} រួចហើយ — ហាមដាក់ជាន់តំបន់ដដែល",
                    )

        # ៣) Global Re-entry Cooldown សម្រាប់សញ្ញាថ្មីសុទ្ធ
        if _global_cooldown_until > now_ts:
            rem = _global_cooldown_until - now_ts
            return True, rem, "REENTRY_COOLDOWN", f"រង់ចាំចូលជើងថ្មីក្នុង {rem} វិនាទី..."

    return False, 0, "", ""


@mobile_brain_router.get("/health")
async def mobile_health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "mobile_brain_api_v36_5_dedup",
        "mt5_offset": get_mt5_offset(),
        "weekend_closed": _is_weekend_utc(),
        "server_time_kh": _now_kh_str(),
        "ts": int(time.time()),
    }


@mobile_brain_router.get("/mt5-offset")
async def read_mt5_offset() -> dict[str, Any]:
    """មើលតម្លៃ MT5 Broker Offset បច្ចុប្បន្ន (ឧ. +0.25)"""
    return {
        "ok": True,
        "mt5_offset": get_mt5_offset(),
        "server_time_kh": _now_kh_str(),
        "ts": int(time.time()),
    }


@mobile_brain_router.post("/mt5-offset")
async def update_mt5_offset(
    request: Request,
    offset: float = Query(..., ge=-10.0, le=10.0, description="ឧទាហរណ៍ 0.25 ឬ -0.15"),
    tf: str = Query("5m", description="Timeframe ត្រូវ Rescan ភ្លាមៗក្រោយប្តូរ Offset"),
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    """កែតម្លៃ MT5 Offset ផ្ទាល់ដោយមិនបាច់ Restart Server និង Rescan ផែនការថ្មីភ្លាមៗ"""
    _check_mobile_key(request, key)
    new_off = set_mt5_offset(offset)
    tf_c = _clean_tf(tf, "5m")
    fresh = None
    try:
        fresh = await asyncio.wait_for(asyncio.to_thread(force_rescan_plan, tf_c), timeout=14.0)
    except Exception as e:
        print(f"[MT5_OFFSET] rescan fallback: {e}")

    return {
        "ok": True,
        "mt5_offset": new_off,
        "tf": tf_c,
        "bid": safe_float((fresh or {}).get("bid"), 0.0) if isinstance(fresh, dict) else None,
        "server_time_kh": _now_kh_str(),
        "ts": int(time.time()),
    }


async def _run_rescan_logic(
    request: Request,
    tf: str,
    clear_ack: bool,
    key: str | None,
) -> dict[str, Any]:
    global _global_cooldown_until
    tf_c = _clean_tf(tf, "1h")
    now_f = time.time()

    if clear_ack:
        _check_mobile_key(request, key)
        with _exec_lock:
            _executed_signals.clear()
            _global_cooldown_until = 0
            _save_executed_signals_locked()

    rate_limited = False
    wait_rem = 0.0
    with _rescan_lock:
        last_t = _last_rescan_ts.get(tf_c, 0.0)
        elapsed = now_f - last_t
        if elapsed < _RESCAN_COOLDOWN_SEC:
            rate_limited = True
            wait_rem = round(_RESCAN_COOLDOWN_SEC - elapsed, 1)
        else:
            _last_rescan_ts[tf_c] = now_f

    try:
        if rate_limited:
            fresh = await asyncio.wait_for(
                asyncio.to_thread(build_full_payload_sync, tf_c, True),
                timeout=14.0,
            )
        else:
            fresh = await asyncio.wait_for(
                asyncio.to_thread(force_rescan_plan, tf_c),
                timeout=18.0,
            )
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "rescanned": False,
            "rate_limited": rate_limited,
            "tf": tf_c,
            "message": "Server កំពុងដាស់ទិន្នន័យ — សូមចុចម្តងទៀតក្នុង ៣ វិនាទី",
            "ts": int(time.time()),
        }
    except Exception as e:
        print(f"[MOBILE_RESCAN] error: {e}")
        return {
            "ok": False,
            "rescanned": False,
            "rate_limited": rate_limited,
            "tf": tf_c,
            "message": "មិនអាចទាញទិន្នន័យថ្មីបានទេ — សូមព្យាយាមម្តងទៀត",
            "ts": int(time.time()),
        }

    if not isinstance(fresh, dict):
        return {
            "ok": False,
            "rescanned": False,
            "rate_limited": rate_limited,
            "tf": tf_c,
            "message": "មិនទាន់មានទិន្នន័យក្រាហ្វគ្រប់គ្រាន់",
            "ts": int(time.time()),
        }

    return {
        "ok": True,
        "rescanned": not rate_limited,
        "rate_limited": rate_limited,
        "cooldown_sec": wait_rem,
        "tf": tf_c,
        "mt5_offset": get_mt5_offset(),
        "server_time_kh": _now_kh_str(),
        "ts": int(time.time()),
        "deep_study": fresh.get("deep_study") or {},
        "master_fusion": fresh.get("master_fusion") or {},
        "payload": fresh,
    }


@mobile_brain_router.post("/rescan")
async def rescan_market_post(
    request: Request,
    tf: str = Query("1h", description="Timeframe: 1m, 5m, 15m, 1h, 4h, 1d"),
    clear_ack: bool = Query(False, description="True ដើម្បីលាង signal_id ចាស់ក្រោយបិទជើងចំណេញ"),
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    """លាងសោរផែនការចាស់ + Cache ហើយសិក្សាទិន្នន័យផ្សារថ្មីទាំងស្រុងភ្លាមៗ (សម្រាប់ប៊ូតុង វិភាគថ្មី)"""
    return await _run_rescan_logic(request, tf, clear_ack, key)


@mobile_brain_router.get("/rescan")
async def rescan_market_get(
    request: Request,
    tf: str = Query("1h", description="Timeframe: 1m, 5m, 15m, 1h, 4h, 1d"),
    clear_ack: bool = Query(False),
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    return await _run_rescan_logic(request, tf, clear_ack, key)


@mobile_brain_router.get("/signal")
async def get_mobile_signal(
    request: Request,
    tf: str = Query("1h", description="Timeframe: 1m, 5m, 15m, 1h, 4h, 1d"),
    balance: float = Query(20.0, ge=5.0, le=1000000.0),
    risk_pct: float = Query(2.0, ge=0.25, le=5.0),
    account_type: str = Query("cent", description="cent (XAUUSDc) or standard (XAUUSD)"),
    mode: str = Query("auto", description="auto | limit | market"),
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    _check_mobile_key(request, key)
    tf_c = _clean_tf(tf, "1h")
    mode_c = str(mode or "auto").strip().lower()
    if mode_c not in ("auto", "limit", "market"):
        mode_c = "auto"

    now_ts = int(time.time())
    weekend = _is_weekend_utc()

    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(build_full_payload_sync, tf_c, True),
            timeout=18.0,
        )
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "can_execute": False,
            "already_executed": False,
            "cooldown_remaining_sec": 0,
            "action": "WAIT",
            "side": "NONE",
            "order_type": "NONE",
            "reason_km": "Server កំពុងដាស់ទិន្នន័យ (Render Cold Start) — សូមព្យាយាមម្តងទៀតក្នុង ៣ វិនាទី",
            "message": "Server warming up, retry shortly",
            "ts": now_ts,
        }
    except Exception as e:
        print(f"[MOBILE_SIGNAL] error: {e}")
        payload = None

    if not isinstance(payload, dict) or safe_float(payload.get("bid") or payload.get("price"), 0.0) <= 1000.0:
        return {
            "ok": False,
            "can_execute": False,
            "already_executed": False,
            "cooldown_remaining_sec": 0,
            "action": "WAIT",
            "side": "NONE",
            "order_type": "NONE",
            "reason_km": "មិនទាន់អាចទាញទិន្នន័យមាសផ្ទាល់ពី Server បានទេ",
            "message": "កំពុងភ្ជាប់ទិន្នន័យតម្លៃមាសផ្ទាល់",
            "ts": now_ts,
        }

    brain = payload.get("brain") or {}
    b100 = brain.get("brains100") or {}
    deck = payload.get("session_deck") or {}
    plan = brain.get("precision_plan") or brain.get("plan") or brain.get("preview_plan") or {}
    two_stage = payload.get("two_stage") or brain.get("two_stage") or {}
    intermarket = payload.get("intermarket_1h") or brain.get("intermarket_1h") or {}
    audit = payload.get("shadow_audit") or {}
    news = payload.get("news") or {}
    smc = payload.get("smc") or {}
    mtf = payload.get("mtf") or {}
    council = payload.get("ai_council") or {}
    auditor = council.get("auditor") or {}
    cb = audit.get("circuit_breaker") or shadow_audit.get_circuit_breaker_status()
    session_info = deck.get("session") or {}
    deep_study = payload.get("deep_study") or {}
    ict_smc = payload.get("ict_smc") or {}
    master_fusion = payload.get("master_fusion") or {}

    bid = round(safe_float(payload.get("bid") or payload.get("price"), 0.0), 2)
    ask = round(safe_float(payload.get("ask"), bid + 0.25), 2)
    spread = round(max(0.15, safe_float(payload.get("spread"), max(0.15, ask - bid))), 2)
    mt5_off = get_mt5_offset()

    exec_mode = str(deck.get("exec_mode") or "WAIT").upper()
    side = str(plan.get("side") or deck.get("side") or brain.get("side") or "NONE").upper()
    if side not in ("BUY", "SELL"):
        side = "NONE"

    market_entry = round(ask if side == "BUY" else (bid if side == "SELL" else bid), 2)
    limit_entry = round(safe_float(plan.get("limit_entry") or plan.get("entry"), 0.0), 2)
    sl = round(safe_float(plan.get("sl"), 0.0), 2)
    be = round(safe_float(plan.get("be") or plan.get("be_trigger"), 0.0), 2)
    tp1 = round(safe_float(plan.get("tp1") or plan.get("tp"), 0.0), 2)
    tp2 = round(safe_float(plan.get("tp2"), 0.0), 2)
    tp3 = round(safe_float(plan.get("tp3"), 0.0), 2)
    plan_id = plan.get("plan_id")
    valid_poi = bool(plan.get("valid_poi", False))
    path_clear = bool(plan.get("path_clear", False))

    rr_limit = safe_float(
        plan.get("rr_limit"),
        round(abs(tp1 - limit_entry) / max(0.5, abs(limit_entry - sl)), 2) if (sl > 1000 and limit_entry > 1000) else 0.0,
    )
    rr_market = safe_float(
        plan.get("rr_market"),
        round(abs(tp1 - market_entry) / max(0.5, abs(market_entry - sl)), 2) if (sl > 1000 and market_entry > 1000) else 0.0,
    )

    min_broker_gap = max(spread * 1.1, 0.20)
    limit_price_valid = False
    if side == "BUY" and limit_entry > 1000.0:
        limit_price_valid = limit_entry <= (ask - min_broker_gap)
    elif side == "SELL" and limit_entry > 1000.0:
        limit_price_valid = limit_entry >= (bid + min_broker_gap)

    can_execute = False
    base_order_type = "NONE"
    entry_price = limit_entry if limit_entry > 1000.0 else market_entry
    block_reason = ""
    block_code = ""

    if weekend:
        exec_mode = "HARD_BLOCK"
        block_code = "MARKET_CLOSED_WEEKEND"
        block_reason = "ទីផ្សារ Forex បិទចុងសប្ដាហ៍"
    elif cb.get("locked"):
        exec_mode = "HARD_BLOCK"
        block_code = "AI_VETO_BLOCKED"
        block_reason = cb.get("reason_km") or "Daily Drawdown Lock កំពុងសកម្ម — ផ្អាកជួញដូរការពារគណនី"
    elif news.get("danger"):
        exec_mode = "HARD_BLOCK"
        block_code = "RED_NEWS_USD_DANGER"
        block_reason = "ព័ត៌មានក្រហម USD — ហាមចូល!"
    elif spread > 1.25:
        exec_mode = "HARD_BLOCK"
        block_code = f"SPREAD_TOO_HIGH_{spread:.2f}"
        block_reason = f"Spread ខ្ពស់ពេក (${spread:.2f})"
    elif exec_mode == "HARD_BLOCK" or brain.get("is_danger") or brain.get("status") == "BLOCKED":
        exec_mode = "HARD_BLOCK"
        block_code = "AI_VETO_BLOCKED"
        block_reason = deck.get("reason_km") or (brain.get("reasons") or ["ជាប់លក្ខខណ្ឌការពារគណនី"])[0]
    elif side not in ("BUY", "SELL") or limit_entry <= 1000.0 or sl <= 1000.0 or tp1 <= 1000.0:
        exec_mode = "WAIT"
        block_code = "WAITING_CONFIRMATION"
        block_reason = "មិនទាន់មានផែនការ Limit/SL/TP ពេញលេញ"
    elif not valid_poi or not path_clear:
        exec_mode = "WAIT"
        block_code = "WAITING_CONFIRMATION"
        block_reason = str(plan.get("struct_block_km") or "គ្មាន POI ពិត ឬជាប់ជញ្ជាំងទប់")
    elif two_stage.get("falling_knife"):
        exec_mode = "WAIT"
        block_code = "WAITING_CONFIRMATION"
        block_reason = str(two_stage.get("reason_km") or "ទៀន 5m កំពុងទម្លុះបញ្ច្រាសខ្លាំង — ផ្អាកចូលសិន")
    elif exec_mode == "MARKET_OR_LIMIT":
        if mode_c == "limit":
            base_order_type = "LIMIT"
            entry_price = limit_entry
            can_execute = True
        else:
            use_mkt = bool(two_stage.get("confirmed") or mode_c == "market" or not limit_price_valid)
            if use_mkt and rr_market < 1.25:
                if mode_c != "market" and limit_price_valid and rr_limit >= 1.45:
                    base_order_type = "LIMIT"
                    entry_price = limit_entry
                    can_execute = True
                else:
                    can_execute = False
                    block_code = "MARKET_RR_TOO_LOW"
                    block_reason = f"R:R Market ទាបពេក ({rr_market:.2f}:1 < 1.25:1) — ហាមដេញតម្លៃ"
            else:
                base_order_type = "MARKET" if use_mkt else "LIMIT"
                entry_price = market_entry if use_mkt else limit_entry
                can_execute = True
    elif exec_mode == "LIMIT_ONLY":
        if mode_c == "market":
            block_code = "WAITING_CONFIRMATION"
            block_reason = f"វគ្គ/ស្ថានភាពនេះអនុញ្ញាតតែ {side}_LIMIT ប៉ុណ្ណោះ (ហាមចូល Market)"
        else:
            base_order_type = "LIMIT"
            entry_price = limit_entry
            can_execute = True
    else:
        block_code = "WAITING_CONFIRMATION"
        block_reason = deck.get("reason_km") or (brain.get("reasons") or ["កំពុងរង់ចាំចំណុចបញ្ជាក់"])[0]

    geom_ok = _verify_geometry(side, entry_price, sl, tp1, tp2, tp3)
    if can_execute and base_order_type == "LIMIT" and not limit_price_valid:
        can_execute = False
        block_code = "LIMIT_PRICE_PASSED_USE_MARKET"
        block_reason = "តម្លៃទីផ្សារហួស Limit ហើយ — រង់ចាំតម្លៃថ្មី"
    elif can_execute and not geom_ok:
        can_execute = False
        block_code = "INVALID_SL_TP_GEOMETRY"
        block_reason = "លេខ Entry / SL / TP មិនត្រូវគណិតវិទ្យា MT5"

    signal_id = f"XAU_{tf_c.upper()}_{side}_{plan_id}" if (plan_id and side in ("BUY", "SELL")) else None

    # ពិនិត្យ Zero-Duplicate Guard ៣ ជាន់ (Exact ID + Same-Zone ±$2.50 + Cooldown)
    already_exec, cooldown_rem, lock_code, lock_reason = _check_signal_lock_state(
        signal_id, tf_c, side, entry_price, bid, now_ts
    )
    if already_exec:
        can_execute = False
        block_code = lock_code
        block_reason = lock_reason
    elif can_execute and signal_id:
        _remember_issued_signal(signal_id, tf_c, side, base_order_type, entry_price, sl, tp1, now_ts)

    sl_dist = abs(entry_price - sl) if (entry_price > 1000.0 and sl > 1000.0) else 5.0
    tp1_dist = abs(tp1 - entry_price) if (entry_price > 1000.0 and tp1 > 1000.0) else 10.0
    rr_active = rr_market if base_order_type == "MARKET" else rr_limit

    risk_mult = safe_float(deck.get("risk_multiplier"), 1.0)
    eff_risk_pct = risk_pct * risk_mult
    if (brain.get("quant_math") or {}).get("tail_shock"):
        eff_risk_pct = min(eff_risk_pct, risk_pct * 0.65)

    sizing = _compute_position_sizing(
        balance=balance,
        risk_pct=eff_risk_pct,
        sl_dist_usd=sl_dist,
        tp1_dist_usd=tp1_dist,
        spread=spread,
        account_type=account_type,
    )

    order_type_full = f"{side}_{base_order_type}" if (side in ("BUY", "SELL") and base_order_type in ("MARKET", "LIMIT")) else "NONE"
    action = order_type_full if can_execute else ("BLOCKED" if exec_mode == "HARD_BLOCK" else "WAIT")
    expires_ts = int(safe_float(plan.get("expires_ts"), now_ts + 3600))
    master_score = int(safe_float(deck.get("master_score"), brain.get("confidence_score") or 0))
    limit_dist = round(abs(bid - limit_entry), 2) if (bid > 1000.0 and limit_entry > 1000.0) else 0.0

    return {
        "ok": True,
        "ts": now_ts,
        "server_time_kh": _now_kh_str(),
        "tf": tf_c,
        "symbol": sizing["symbol"],
        "mt5_offset": mt5_off,
        "signal_id": signal_id,
        "plan_id": plan_id,
        "locked": bool(plan.get("locked", False)),
        "can_execute": can_execute,
        "already_executed": already_exec,
        "cooldown_remaining_sec": cooldown_rem,
        "action": action,
        "side": side,
        "exec_mode": exec_mode,
        "order_type": base_order_type,
        "order_type_full": order_type_full,
        "grade": str(brain.get("grade") or "WAIT"),
        "master_score": master_score,
        "plan_lock": {
            "plan_id": plan_id,
            "locked": bool(plan.get("locked", False)),
            "limit_status": str(plan.get("limit_status") or "WAITING_LIMIT"),
            "locked_at_ts": int(safe_float(plan.get("locked_at_ts"), now_ts)),
            "expires_ts": expires_ts,
            "remaining_sec": max(0, expires_ts - now_ts),
        },
        "execution": {
            "price_now": bid,
            "bid": bid,
            "ask": ask,
            "spread": spread,
            "entry": round(entry_price, 2) if entry_price > 1000.0 else 0.0,
            "market_entry": market_entry,
            "limit_entry": limit_entry,
            "limit_distance_usd": limit_dist,
            "sl": sl,
            "be": be,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "rr_active": rr_active,
            "rr_limit": rr_limit,
            "rr_market": rr_market,
            "recommended_lot": sizing["lot"],
            "risk_usd": sizing["risk_usd"],
            "reward_tp1_usd": sizing["tp1_usd"],
        },
        "quality": {
            "grade": str(brain.get("grade") or "WAIT"),
            "confidence_score": master_score,
            "brains100_pass": int(safe_float(b100.get("pass_count"), master_score)),
            "veto_count": int(safe_float(b100.get("veto_count"), 0)),
            "mtf_aligned": mtf.get("aligned", "MIXED"),
            "auditor_status": auditor.get("status", "OK"),
        },
        "safety": {
            "weekend_closed": weekend,
            "red_news_danger": bool(news.get("danger", False)),
            "spread_ok": spread <= 1.25,
            "geometry_ok": geom_ok,
            "limit_price_valid": limit_price_valid,
            "cooldown_remaining_sec": cooldown_rem,
            "block_reason": block_code,
        },
        "smc_structure": {
            "poi_type": str(plan.get("poi_type") or "NONE"),
            "zone_km": str(plan.get("zone_km") or ""),
            "smc_bias": smc.get("bias", "NEUTRAL"),
        },
        "reasons": ([block_reason] if block_reason else (brain.get("reasons") or []))[:3],
        "quote": {
            "bid": bid,
            "ask": ask,
            "spread": spread,
            "mt5_offset": mt5_off,
            "source": payload.get("source", ""),
        },
        "levels": {
            "entry": round(entry_price, 2) if entry_price > 1000.0 else None,
            "market_entry": market_entry if bid > 1000.0 else None,
            "limit_entry": limit_entry if limit_entry > 1000.0 else None,
            "sl": sl if sl > 1000.0 else None,
            "be": be if be > 1000.0 else None,
            "tp1": tp1 if tp1 > 1000.0 else None,
            "tp2": tp2 if tp2 > 1000.0 else None,
            "tp3": tp3 if tp3 > 1000.0 else None,
            "sl_pips": int(plan.get("sl_pips") or round(sl_dist * 10)),
            "tp1_pips": int(plan.get("tp1_pips") or round(tp1_dist * 10)),
            "rr_limit": rr_limit,
            "rr_market": rr_market,
            "limit_distance_usd": limit_dist if limit_entry > 1000.0 else None,
            "limit_status": str(plan.get("limit_status") or "WAITING_LIMIT"),
            "poi_type": str(plan.get("poi_type") or "NONE"),
            "sl_anchor_type": str(plan.get("sl_anchor_type") or ""),
            "zone_km": str(plan.get("zone_km") or ""),
        },
        "math": {
            "valid_poi": valid_poi,
            "path_clear": path_clear,
            "fill_prob_pct": safe_float(plan.get("fill_prob_pct"), 0.0),
            "win_prob_pct": safe_float(plan.get("win_prob_pct"), 50.0),
            "ev_r": safe_float(plan.get("ev_r"), 0.0),
            "hurst": safe_float(plan.get("hurst"), 0.50),
            "kelly_risk_pct": safe_float(plan.get("kelly_risk_pct"), 0.50),
            "edge_grade": str(plan.get("edge_grade") or "NEUTRAL"),
        },
        "sizing": sizing,
        "two_stage": two_stage,
        "intermarket_1h": intermarket,
        "ict_smc": ict_smc,
        "deep_study": deep_study,
        "master_fusion": {
            "version": master_fusion.get("version", ""),
            "verdict": master_fusion.get("verdict", "WAIT"),
            "agreement_pct": master_fusion.get("agreement_pct", 0),
            "regime": master_fusion.get("regime", "BALANCED"),
            "ict_badge": master_fusion.get("ict_badge", ""),
        },
        "session": {
            "code": session_info.get("code", "NORMAL"),
            "name_km": session_info.get("name_km", ""),
            "time_kh": session_info.get("time_kh", ""),
            "is_golden": bool(session_info.get("is_golden", False)),
            "is_dead": bool(session_info.get("is_dead", False)),
            "next_golden_km": session_info.get("next_golden_km", ""),
        },
        "circuit_breaker": cb,
        "shadow_audit": {
            "total_trades": audit.get("total_trades", 0),
            "win_rate_pct": audit.get("win_rate_pct"),
            "profit_factor": audit.get("profit_factor", 0.0),
            "net_r": audit.get("net_r", 0.0),
        },
        "headline_km": str(deck.get("headline_km") or brain.get("action_km") or ""),
        "reason_km": block_reason or str(deck.get("reason_km") or ""),
    }


@mobile_brain_router.post("/ack")
async def acknowledge_mobile_execution(
    request: Request,
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    """
    Zero-Duplicate ACK Engine:
    - status="PLACED": ចាក់សោរ signal_id + តំបន់តម្លៃ (entry/sl/tp1) ជាប់ ៦ ម៉ោង
    - status="CLOSED": មិនលុប signal_id ដដែលចេញទេ! គ្រាន់តែកត់ត្រា CLOSED_LOCKED និងកំណត់ cooldown សម្រាប់តែសញ្ញាថ្មីសុទ្ធ
    """
    global _global_cooldown_until
    _check_mobile_key(request, key)
    try:
        body = await request.json()
    except Exception:
        body = {}

    sig_id = str((body or {}).get("signal_id") or "").strip()
    if not sig_id:
        raise HTTPException(status_code=400, detail="Missing signal_id")

    now_ts = int(time.time())
    status = str((body or {}).get("status") or "PLACED").upper()
    cooldown_sec = int(max(15, min(600, safe_float((body or {}).get("cooldown_sec"), 45))))

    # ទាញតម្លៃ live bid ដើម្បីពិនិត្យថា Pending Limit មិនទាន់ប៉ះឬនៅ
    live_q = await asyncio.to_thread(fetch_live_quote)
    live_bid = safe_float((live_q or {}).get("bid") or (live_q or {}).get("price"), 0.0)

    with _exec_lock:
        existing = _executed_signals.get(sig_id) or {}
        issued = _recent_issued_signals.get(sig_id) or {}

        # បំពេញព័ត៌មាន tf / side / entry / sl / tp1 ពី body ឬពី cache ដែលទើបចេញសញ្ញា
        tf_val = str((body or {}).get("tf") or existing.get("tf") or issued.get("tf") or "").lower()
        side_val = str((body or {}).get("side") or existing.get("side") or issued.get("side") or "").upper()
        if not tf_val or side_val not in ("BUY", "SELL"):
            parts = sig_id.split("_")
            if len(parts) >= 3:
                tf_val = tf_val or parts[1].lower()
                if parts[2].upper() in ("BUY", "SELL"):
                    side_val = parts[2].upper()

        entry_val = safe_float((body or {}).get("entry"), safe_float(existing.get("entry"), safe_float(issued.get("entry"), 0.0)))
        sl_val = safe_float((body or {}).get("sl"), safe_float(existing.get("sl"), safe_float(issued.get("sl"), 0.0)))
        tp1_val = safe_float((body or {}).get("tp1"), safe_float(existing.get("tp1"), safe_float(issued.get("tp1"), 0.0)))
        order_type_val = str((body or {}).get("order_type") or existing.get("order_type") or issued.get("order_type") or "LIMIT").upper()

        # បើ App ផ្ញើ CLOSED តែជើងជា LIMIT ដែលតម្លៃទីផ្សារមិនទាន់ប៉ះ entry ផង -> រក្សាទុកជា PLACED (ការពារ false close ពី Pending Orders)
        final_status = status
        if status == "CLOSED" and order_type_val == "LIMIT" and entry_val > 1000.0 and live_bid > 1000.0:
            still_pending = (side_val == "BUY" and live_bid > entry_val + 0.30) or (side_val == "SELL" and live_bid < entry_val - 0.30)
            if still_pending:
                final_status = "PLACED"

        if final_status == "CLOSED":
            final_status = "CLOSED_LOCKED"
            _global_cooldown_until = max(_global_cooldown_until, now_ts + cooldown_sec)

        record = {
            "signal_id": sig_id,
            "ticket": str((body or {}).get("ticket") or existing.get("ticket") or ""),
            "status": final_status,
            "tf": tf_val,
            "side": side_val,
            "order_type": order_type_val,
            "entry": round(entry_val, 2) if entry_val > 1000.0 else 0.0,
            "sl": round(sl_val, 2) if sl_val > 1000.0 else 0.0,
            "tp1": round(tp1_val, 2) if tp1_val > 1000.0 else 0.0,
            "unlock_at": (now_ts + cooldown_sec) if final_status == "CLOSED_LOCKED" else 0,
            "ack_at_kh": _now_kh_str(),
            "ts": int(safe_float(existing.get("ts"), now_ts)) if existing else now_ts,
        }

        _executed_signals[sig_id] = record
        if len(_executed_signals) > _MAX_EXEC_HISTORY:
            oldest = sorted(_executed_signals.keys(), key=lambda k: _executed_signals[k]["ts"])[:-_MAX_EXEC_HISTORY]
            for k in oldest:
                _executed_signals.pop(k, None)
        _save_executed_signals_locked()

    return {"ok": True, "acknowledged": record}


@mobile_brain_router.post("/reset-ack")
async def reset_mobile_ack_store(
    request: Request,
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    """លុបប្រវត្តិ signal_id ចាស់ទាំងក្នុង RAM និង Disk ពេលចុច ដោះសោរ Guard"""
    global _global_cooldown_until
    _check_mobile_key(request, key)
    with _exec_lock:
        _executed_signals.clear()
        _global_cooldown_until = 0
        _save_executed_signals_locked()
    return {"ok": True, "message": "Cleared executed signals", "server_time_kh": _now_kh_str(), "ts": int(time.time())}


class ManageTradeRequest(BaseModel):
    side: str
    entry: float
    sl: float
    tp1: float = 0.0
    opened_ts: int = 0
    tf: str = "1h"


async def _run_manage_logic(
    side: str,
    entry: float,
    sl: float,
    tp1: float,
    opened_ts: int,
    tf: str,
) -> dict[str, Any]:
    tf_c = _clean_tf(tf, "1h")
    try:
        quote, base_payload = await asyncio.wait_for(
            asyncio.gather(
                asyncio.to_thread(fetch_live_quote),
                asyncio.to_thread(build_full_payload_sync, tf_c, False),
            ),
            timeout=14.0,
        )
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "command": "HOLD",
            "new_sl": None,
            "r_now": 0.0,
            "reason_km": "Server យឺតមួយភ្លែត — បន្តកាន់ជើងសិន",
            "tf": tf_c,
            "ts": int(time.time()),
        }

    candles = (base_payload or {}).get("candles") or []
    price_now = safe_float(
        (quote or {}).get("bid") or (quote or {}).get("price"),
        safe_float((base_payload or {}).get("price"), 0.0),
    )
    spread = max(0.15, safe_float((quote or {}).get("spread"), 0.25))

    res = evaluate_active_trade_manager(
        side=side,
        entry=entry,
        sl=sl,
        tp1=tp1,
        price_now=price_now,
        opened_ts=opened_ts or int(time.time()),
        interval=tf_c,
        candles_htf=candles,
        spread=spread,
    )
    res["price_now"] = round(price_now, 2)
    res["spread"] = round(spread, 2)
    res["tf"] = tf_c
    res["ts"] = int(time.time())
    return res


@mobile_brain_router.get("/manage")
async def manage_trade_get(
    request: Request,
    side: str = Query(..., description="BUY or SELL"),
    entry: float = Query(..., gt=1000.0),
    sl: float = Query(..., gt=1000.0),
    tp1: float = Query(0.0),
    opened_ts: int = Query(0),
    tf: str = Query("1h"),
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    _check_mobile_key(request, key)
    return await _run_manage_logic(side, entry, sl, tp1, opened_ts, tf)


@mobile_brain_router.post("/manage")
async def manage_trade_post(
    request: Request,
    req: ManageTradeRequest,
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    _check_mobile_key(request, key)
    return await _run_manage_logic(req.side, req.entry, req.sl, req.tp1, req.opened_ts, req.tf)


@mobile_brain_router.get("/backtest")
async def get_htf_backtest(
    request: Request,
    tf: str = Query("1h", description="1h or 4h"),
    days: int = Query(60, ge=30, le=90),
    force: bool = Query(False),
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    _check_mobile_key(request, key)
    tf_c = "4h" if str(tf).strip().lower() == "4h" else "1h"
    return await asyncio.to_thread(run_htf_backtest, tf_c, days, force)


@mobile_brain_router.get("/audit")
async def get_shadow_audit_report(
    request: Request,
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    _check_mobile_key(request, key)
    return await asyncio.to_thread(shadow_audit.get_audit_report)


@mobile_brain_router.post("/audit/reset-lock")
async def reset_daily_drawdown_lock(
    request: Request,
    key: str | None = Query(default=None),
) -> dict[str, Any]:
    _check_mobile_key(request, key)
    return await asyncio.to_thread(shadow_audit.reset_daily_lock)


router = mobile_brain_router