import hashlib
import threading
import time
from typing import Any

from brain import brain_service
from brain.ict_smc_master_engine import analyze_ict_smc_setup
from brain.master_fusion_engine import apply_master_fusion
from brain.news_structure_engine import (
    analyze_real_chart_structure,
    evaluate_news_shield,
)
from brain.quant_math_engine import (
    analyze_quant_math,
    compute_barrier_probability,
    solve_optimal_limit,
    solve_structural_sl_tp,
)
from brain.session_clock_engine import (
    build_session_master_deck,
    classify_vetoes,
    get_session_profile,
)
from brain.shadow_audit_backtester import shadow_audit
from brain.sniper_confirmation_engine import (
    evaluate_two_stage_confirmation,
    get_intermarket_1h_lock,
)
from brain.super_ai_council import super_ai_council
from .cache import cache
from .config import extras_executor, safe_float
from .feeds import (
    check_cross_source_sanity,
    fetch_gold_data,
    fetch_live_quote,
    fetch_order_flow,
    fetch_usd_news,
)
from .indicators import (
    calculate_indicators,
    get_institutional_levels,
    get_mtf_confluence,
)
from .smt_scanner import get_mtf_scanner, get_smt_divergence

_basis_lock = threading.Lock()
_last_valid_basis = 0.0

# Server-Side Smart Plan Lock Store: ចាក់សោរ Limit/SL/TP ឱ្យថេរដូចគ្នាទាំង Web UI និង Mobile API
_plan_lock = threading.Lock()
_locked_plans: dict[str, dict[str, Any]] = {}

# Closed-Candle Memoization Cache: គណនា Structure & Quant Math តែ ១ ដងក្នុង ១ ទៀនបិទ (សន្សំ CPU លើ Render Free)
_bar_cache_lock = threading.Lock()
_closed_bar_cache: dict[str, tuple[int, dict[str, Any], dict[str, Any]]] = {}

# ពិដាន SL ស្តង់ដារតាម Timeframe (តម្រឹមពិសេសសម្រាប់ 1H & 4H Anti-Stop-Hunt)
_TF_SL_BOUNDS: dict[str, tuple[float, float]] = {
    "1m": (1.80, 4.50),
    "5m": (2.20, 7.20),
    "15m": (2.80, 10.50),
    "1h": (4.50, 13.50),
    "4h": (7.50, 21.00),
    "1d": (11.00, 32.00),
}

# ចម្ងាយអតិបរមានៃ Limit Entry (Balanced High-Fill — 1H <= $6.50, 4H <= $10.50)
_TF_MAX_LIMIT_DIST: dict[str, tuple[float, float]] = {
    "1m": (0.85, 2.20),
    "5m": (0.95, 3.40),
    "15m": (1.00, 4.80),
    "1h": (1.05, 6.50),
    "4h": (1.10, 10.50),
    "1d": (1.15, 16.00),
}

# រយៈពេលអតិបរមាចាក់សោរផែនការ Limit តាម Timeframe (វិនាទី)
_TF_PLAN_TTL_SEC: dict[str, int] = {
    "1m": 180,     # 3 នាទី
    "5m": 900,     # 15 នាទី
    "15m": 2400,   # 40 នាទី
    "1h": 5400,    # 1.5 ម៉ោង
    "4h": 21600,   # 6 ម៉ោង
    "1d": 86400,   # 24 ម៉ោង
}


def _sf(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if v == v else default
    except Exception:
        return default


def _get_closed_bar_analytics(
    interval: str,
    candles: list[dict],
    live_price: float,
) -> tuple[dict[str, Any], dict[str, Any], int, float]:
    """
    គណនា Real Chart Structure & Quant Math លើទៀនបិទរួច (Closed Candles Only) ដោយប្រើ Memoization Cache
    - លឿនខ្លាំងលើ Render Free (គណនាតែ ១ ដងក្នុង ១ ទៀនបិទ)
    - តម្លៃ Structure, Kalman, Hurst, Sigma ថេរស្ងៀម ១០០% មិនញ័រលោតដូរតាម Tick
    """
    closed = candles[:-1] if len(candles) >= 5 else candles
    bar_ts = int(_sf(closed[-1].get("time"), int(time.time()))) if closed else int(time.time())
    ref_close = _sf(closed[-1].get("close"), live_price) if closed else live_price

    with _bar_cache_lock:
        cached = _closed_bar_cache.get(interval)
        if cached and cached[0] == bar_ts:
            struct_c = dict(cached[1])
            qmath_c = dict(cached[2])
            if struct_c.get("ready") and live_price > 1000.0:
                hi = _sf(struct_c.get("swing_high"), live_price)
                lo = _sf(struct_c.get("swing_low"), live_price)
                span = max(hi - lo, 2.0)
                pos = round(max(0.0, min(100.0, ((live_price - lo) / span) * 100.0)), 1)
                struct_c["range_pos_pct"] = pos
                struct_c["zone"] = "PREMIUM" if pos >= 65.0 else ("DISCOUNT" if pos <= 35.0 else "EQUILIBRIUM")
            return struct_c, qmath_c, bar_ts, ref_close

    struct_new = analyze_real_chart_structure(candles, live_price)
    qmath_new = analyze_quant_math(closed, ref_close)

    with _bar_cache_lock:
        _closed_bar_cache[interval] = (bar_ts, dict(struct_new), dict(qmath_new))

    return struct_new, qmath_new, bar_ts, ref_close


def _df_tail_to_candles(df, basis: float = 0.0, raw_feed: str = "", limit: int = 16) -> list[dict]:
    if df is None or getattr(df, "empty", True):
        return []
    sub = df.tail(limit)
    adj = basis if (basis != 0.0 and raw_feed not in ("OANDA", "TWELVE")) else 0.0
    out: list[dict] = []
    for idx, row in sub.iterrows():
        try:
            ts = int(idx.timestamp()) if hasattr(idx, "timestamp") else int(_sf(row.get("time"), 0))
        except Exception:
            ts = 0
        o = _sf(row.get("open"), 0.0) + adj
        h = _sf(row.get("high"), 0.0) + adj
        l = _sf(row.get("low"), 0.0) + adj
        c = _sf(row.get("close"), 0.0) + adj
        if c > 1000.0 and h >= l:
            out.append({"time": ts, "open": o, "high": h, "low": l, "close": c})
    return out


def _extract_smc_zones(smc: dict) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    bull_obs = list(smc.get("bullish_obs") or [])
    bear_obs = list(smc.get("bearish_obs") or [])
    fvg_bull = list(smc.get("fvg_bull") or [])
    fvg_bear = list(smc.get("fvg_bear") or [])

    if not bull_obs:
        bull_obs = [
            b for b in (smc.get("demand_blocks") or [])
            if str(b.get("label", "OB")).upper() == "OB"
        ]
    if not bear_obs:
        bear_obs = [
            b for b in (smc.get("supply_blocks") or [])
            if str(b.get("label", "OB")).upper() == "OB"
        ]
    if not fvg_bull:
        fvg_bull = [
            b for b in (smc.get("demand_blocks") or [])
            if str(b.get("label", "")).upper() == "FVG"
        ]
    if not fvg_bear:
        fvg_bear = [
            b for b in (smc.get("supply_blocks") or [])
            if str(b.get("label", "")).upper() == "FVG"
        ]

    bull_obs.sort(
        key=lambda b: (
            int(not b.get("mitigated", False)),
            int(bool(b.get("has_fvg", False))),
            _sf(b.get("strength"), 50.0),
        ),
        reverse=True,
    )
    bear_obs.sort(
        key=lambda b: (
            int(not b.get("mitigated", False)),
            int(bool(b.get("has_fvg", False))),
            _sf(b.get("strength"), 50.0),
        ),
        reverse=True,
    )
    return bull_obs, bear_obs, fvg_bull, fvg_bear


def _evaluate_brain_v8(payload: dict, basis: float = 0.0, gold_df=None) -> dict:
    try:
        interval = str(payload.get("interval") or "1h").lower()
        if interval == "1h" and gold_df is not None and not getattr(gold_df, "empty", True):
            df_1h = gold_df
        else:
            df_1h, _, _, raw_1h = fetch_gold_data("1h")
            if df_1h is not None and not df_1h.empty:
                df_1h = df_1h.copy()
                if basis != 0.0 and raw_1h not in ("OANDA", "TWELVE"):
                    for col in ("open", "high", "low", "close"):
                        df_1h[col] = df_1h[col] + basis
        return brain_service.evaluate(df_1h, payload)
    except Exception as e:
        print(f"[BRAIN_EVAL] fallback after error: {e}")
        return {
            "version": "V15.0-FALLBACK",
            "status": "WAIT",
            "grade": "WATCH",
            "can_trade": False,
            "side": "NONE",
            "is_danger": False,
            "confidence_score": 35,
            "icon": "clock",
            "action_km": "កំពុងភ្ជាប់ខួរក្បាល AI ឡើងវិញ...",
            "hud_hint_km": "កំពុងសមកាលកម្មទិន្នន័យ...",
            "reasons": ["កំពុងសមកាលកម្មទិន្នន័យឡើងវិញ សូមរង់ចាំបន្តិច"],
        }


def _refresh_locked_plan_metrics(locked: dict[str, Any], price: float) -> dict[str, Any]:
    """អាប់ដេតតែតម្លៃ Market ផ្ទាល់ និងស្ថានភាព Limit ដោយរក្សាលេខ Limit/SL/BE/TP1-3 ឱ្យថេរ ១០០%"""
    out = dict(locked)
    side = out["side"]
    limit_entry = _sf(out["limit_entry"], price)
    sl = _sf(out["sl"], 0.0)
    tp1 = _sf(out["tp1"], 0.0)

    out["market_entry"] = round(price, 2)
    out["limit_distance_usd"] = round(abs(price - limit_entry), 2)

    if side == "BUY":
        risk_mkt = max(0.5, price - sl)
        out["rr_market"] = round((tp1 - price) / risk_mkt, 2) if (tp1 > price and price > sl) else 0.0
        if sl < price <= limit_entry:
            out["ever_filled"] = True
            out["limit_status"] = "FILLED_ACTIVE"
        elif out.get("ever_filled"):
            out["limit_status"] = "FILLED_ACTIVE"
        elif (price - limit_entry) <= max(1.2, out.get("sl_pips", 40) * 0.025):
            out["limit_status"] = "NEAR_LIMIT"
        else:
            out["limit_status"] = "WAITING_LIMIT"
    else:
        risk_mkt = max(0.5, sl - price)
        out["rr_market"] = round((price - tp1) / risk_mkt, 2) if (price > tp1 and sl > price) else 0.0
        if limit_entry <= price < sl:
            out["ever_filled"] = True
            out["limit_status"] = "FILLED_ACTIVE"
        elif out.get("ever_filled"):
            out["limit_status"] = "FILLED_ACTIVE"
        elif (limit_entry - price) <= max(1.2, out.get("sl_pips", 40) * 0.025):
            out["limit_status"] = "NEAR_LIMIT"
        else:
            out["limit_status"] = "WAITING_LIMIT"

    out["locked"] = bool(out.get("valid_poi", False) and out.get("path_clear", False))
    return out


def _get_valid_locked_plan(
    interval: str,
    side: str,
    price: float,
    max_limit_dist: float,
    now_ts: int,
    blocked_side: str = "NONE",
) -> dict[str, Any] | None:
    """
    Stable Plan Lock + Smart Impulse Auto-Release:
    - មិនលុបសោរពេល Tick ញ័រមួយភ្លែតទេ (បញ្ឈប់បញ្ហា Limit លោតដូរ ១០០%)
    - ដោះសោរស្វ័យប្រវត្តិពេល៖ ប៉ះ SL/TP1, ផុត TTL, តម្លៃបុកហួសឆ្ងាយ > 1.35x max_limit_dist,
      ឬផែនការមិនទាន់ប៉ះតែ R:R ធ្លាក់ក្រោម 1.35 / EV < -0.15R
    """
    with _plan_lock:
        locked = _locked_plans.get(interval)
        if not locked:
            return None
        if locked.get("side") != side:
            return None
        if blocked_side in ("BUY", "SELL") and side == blocked_side:
            _locked_plans.pop(interval, None)
            return None
        if not locked.get("valid_poi") or not locked.get("path_clear"):
            _locked_plans.pop(interval, None)
            return None
        if now_ts > int(locked.get("expires_ts", 0)):
            _locked_plans.pop(interval, None)
            return None

        sl = _sf(locked.get("sl"), 0.0)
        tp1 = _sf(locked.get("tp1"), 0.0)
        lim = _sf(locked.get("limit_entry"), 0.0)
        be = _sf(locked.get("be"), 0.0)
        if sl <= 1000.0 or tp1 <= 1000.0 or lim <= 1000.0:
            return None

        ever_filled = bool(locked.get("ever_filled", False))
        if not ever_filled and (_sf(locked.get("rr_limit"), 0.0) < 1.35 or _sf(locked.get("ev_r"), 0.0) < -0.15):
            _locked_plans.pop(interval, None)
            return None

        if side == "BUY":
            if price <= sl or price >= tp1:
                _locked_plans.pop(interval, None)
                return None
            if sl < price <= lim:
                locked["ever_filled"] = True
                ever_filled = True
            if not ever_filled:
                if (be > 1000.0 and price >= be) or ((price - lim) > max_limit_dist * 1.35):
                    _locked_plans.pop(interval, None)
                    return None
        else:
            if price >= sl or price <= tp1:
                _locked_plans.pop(interval, None)
                return None
            if lim <= price < sl:
                locked["ever_filled"] = True
                ever_filled = True
            if not ever_filled:
                if (be > 1000.0 and price <= be) or ((lim - price) > max_limit_dist * 1.35):
                    _locked_plans.pop(interval, None)
                    return None

        refreshed = _refresh_locked_plan_metrics(locked, price)
        _locked_plans[interval] = dict(refreshed)
        return refreshed


def _store_locked_plan(interval: str, plan: dict[str, Any]) -> None:
    with _plan_lock:
        _locked_plans[interval] = dict(plan)


def _clear_locked_plan(interval: str) -> None:
    with _plan_lock:
        _locked_plans.pop(interval, None)


def _build_precision_levels(
    out: dict,
    side: str,
    qmath_closed: dict[str, Any] | None = None,
    session_prof: dict[str, Any] | None = None,
    chart_struct: dict[str, Any] | None = None,
    closed_bar_ts: int | None = None,
    ref_close_override: float | None = None,
    basis: float = 0.0,
) -> dict | None:
    """
    V5 Stable Closed-Candle Limit + 15m Sniper SL Refinement + Weak High/Low DOL:
    1. ពិនិត្យ Smart Plan Lock មុនគេ — បើនៅមានសុពលភាព ប្រើលេខចាស់ថេរ ១០០%
    2. លើ 1H/4H ទាញទៀន 15m មកជួយបង្រួម SL បែប Sniper (ការពារ SL ធំជ្រុលពេលផ្សារបុកខ្លាំង)
    3. រក្សាទុក deep_fvg_px, deep_fvg_km និង dol_target_px សម្រាប់ Master Fusion V5 & Deep Study
    """
    price = _sf(out.get("bid") or out.get("price"), 0.0)
    if price <= 1000.0 or side not in ("BUY", "SELL"):
        return None

    interval = str(out.get("interval") or "1h").lower()
    is_1h = interval == "1h"
    is_4h_plus = interval in ("4h", "1d")
    is_htf = is_1h or is_4h_plus

    sprof = session_prof or get_session_profile()
    sl_sess_mult = _sf(sprof.get("sl_mult"), 1.0)
    cap_sess_mult = _sf(sprof.get("limit_cap_mult"), 1.0)
    tp1_sess_target = _sf(sprof.get("tp1_mult"), 1.90)

    candles = out.get("candles") or []
    closed_candles = candles[:-1] if len(candles) >= 5 else candles
    ref_close = ref_close_override if (ref_close_override and ref_close_override > 1000.0) else (
        _sf(closed_candles[-1].get("close"), price) if closed_candles else price
    )
    bar_ts = closed_bar_ts if closed_bar_ts else (
        int(_sf(closed_candles[-1].get("time"), int(time.time()))) if closed_candles else int(time.time())
    )

    atr = max(1.2 if is_htf else 0.8, _sf((chart_struct or {}).get("atr14_closed"), _sf(out.get("atr"), 4.5 if is_htf else 2.2)))
    spread = max(0.15, _sf(out.get("spread"), 0.25))

    qm = qmath_closed if (qmath_closed and qmath_closed.get("ready")) else analyze_quant_math(closed_candles, ref_close)
    sigma_bar = max(_sf(qm.get("sigma_bar"), atr * 0.70), 0.60)
    kf_slope = _sf(qm.get("kalman_slope"), 0.0)

    sig_mult, hard_cap = _TF_MAX_LIMIT_DIST.get(interval, (1.00, 5.50))
    max_limit_dist = min(hard_cap * cap_sess_mult, max(1.80, sigma_bar * sig_mult * cap_sess_mult))
    now_ts = int(time.time())
    blocked_side = str((chart_struct or {}).get("blocked_side") or "NONE") if is_htf else "NONE"

    existing = _get_valid_locked_plan(interval, side, price, max_limit_dist, now_ts, blocked_side=blocked_side)
    if existing is not None:
        return existing

    ema20_line = out.get("ema20_line") or []
    closed_ema20 = _sf(ema20_line[-2].get("value"), 0.0) if len(ema20_line) >= 2 else _sf((chart_struct or {}).get("ema20_closed"), ref_close)
    if closed_ema20 <= 1000.0:
        closed_ema20 = _sf(out.get("ema20"), ref_close)

    vwap_line = out.get("vwap_line") or []
    closed_vwap = _sf(vwap_line[-2].get("value"), 0.0) if len(vwap_line) >= 2 else _sf((out.get("quant") or {}).get("vwap"), 0.0)
    poc_val = _sf((out.get("quant") or {}).get("poc"), 0.0)

    smc = out.get("smc") or {}
    inst = out.get("inst_levels") or {}
    bull_obs, bear_obs, fvg_bull, fvg_bear = _extract_smc_zones(smc)

    tf_min_sl, tf_max_sl = _TF_SL_BOUNDS.get(interval, (2.80, 10.50))
    eff_sl_mult = max(0.90, sl_sess_mult) if is_4h_plus else sl_sess_mult
    min_sl_dist = max(tf_min_sl * eff_sl_mult, atr * (0.72 if is_htf else 0.80) * eff_sl_mult, spread * 3.5)
    max_sl_dist = min(tf_max_sl * eff_sl_mult, max(min_sl_dist * 1.75, atr * (1.40 if is_htf else 1.75) * eff_sl_mult))
    if max_sl_dist < min_sl_dist:
        max_sl_dist = min_sl_dist * 1.20

    if is_4h_plus:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr = 1.00, max(2.05, min(2.35, tp1_sess_target + 0.25)), 3.40, 4.80, 1.70
    elif is_1h:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr = 0.95, max(1.75, min(2.15, tp1_sess_target + 0.05)), 3.10, 4.40, 1.60
    else:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr = 0.85, max(1.55, min(1.90, tp1_sess_target)), 2.80, 3.90, 1.45

    opt = solve_optimal_limit(
        side=side,
        price=ref_close,
        interval=interval,
        candles=closed_candles,
        atr=atr,
        spread=spread,
        ema20=closed_ema20,
        vwap=closed_vwap,
        poc=poc_val,
        bull_obs=bull_obs,
        bear_obs=bear_obs,
        fvg_bull=fvg_bull,
        fvg_bear=fvg_bear,
        sl_min=min_sl_dist,
        sl_max=max_sl_dist,
        tp1_mult=tp1_mult,
        qmath=qm,
    )

    valid_poi = bool(opt.get("valid_poi", False))
    limit_entry = round(_sf(opt.get("limit_entry"), ref_close), 2)
    poi_type = str(opt.get("poi_type") or "NO_VALID_POI")
    zone_km = str(opt.get("zone_km") or f"Optimal Limit (${limit_entry:.2f})")
    matched_ob = opt.get("ob_ref")

    # ទាញទៀន 15m សម្រាប់បង្រួម SL បែប Sniper លើ 1H & 4H (Cached by fetch_gold_data -> លឿនខ្លាំង)
    ltf_candles_15m: list[dict] | None = None
    if is_htf:
        try:
            df_15m, _, _, raw_15m = fetch_gold_data("15m")
            ltf_candles_15m = _df_tail_to_candles(df_15m, basis=basis, raw_feed=raw_15m, limit=16)
        except Exception:
            ltf_candles_15m = None

    st_res = solve_structural_sl_tp(
        side=side,
        entry=limit_entry,
        candles=closed_candles,
        atr=atr,
        spread=spread,
        sl_min=min_sl_dist,
        sl_max=max_sl_dist,
        be_mult=be_mult,
        tp1_mult=tp1_mult,
        tp2_mult=tp2_mult,
        tp3_mult=tp3_mult,
        min_rr=min_rr,
        matched_ob=matched_ob,
        bull_obs=bull_obs,
        bear_obs=bear_obs,
        fvg_bull=fvg_bull,
        fvg_bear=fvg_bear,
        smc=smc,
        inst=inst,
        ltf_candles=ltf_candles_15m,
    )

    sl = float(st_res["sl"])
    be = float(st_res["be"])
    tp1 = float(st_res["tp1"])
    tp2 = float(st_res["tp2"])
    tp3 = float(st_res["tp3"])
    risk_lim = max(0.5, float(st_res["risk"]))
    rr_limit = float(st_res["rr"])
    sl_anchor_type = str(st_res["sl_anchor_type"])
    sl_oversized = bool(st_res["sl_oversized"])
    path_clear = bool(st_res["path_clear"])
    wall_note_km = str(st_res.get("wall_note_km") or "")
    dol_target_px = st_res.get("dol_target_px")

    exact_barrier = compute_barrier_probability(
        side=side,
        entry=limit_entry,
        sl=sl,
        tp1=tp1,
        drift_per_bar=kf_slope,
        sigma_per_bar=sigma_bar,
        spread=spread,
    )

    fill_pct = float(opt.get("fill_prob_pct", 0.0))
    ev_r = float(exact_barrier["ev_r"])
    win_pct = float(exact_barrier["win_prob_pct"])

    struct_block_km = ""
    if not valid_poi:
        struct_block_km = f"គ្មាន OB/FVG/VWAP ពិតប្រាកដនៅជិត — រង់ចាំតម្លៃថយរក ${limit_entry:.2f} (មិនដាក់ Limit កណ្តាលអាកាស)"
    elif not path_clear:
        struct_block_km = wall_note_km or f"ផ្លូវទៅ TP1 ជាប់ជញ្ជាំងទប់ (R:R {rr_limit:.1f}:1 < {min_rr:.1f}:1) — ហាមចូលបុកជញ្ជាំង"
    elif sl_oversized and is_htf:
        struct_block_km = f"SL តាម Swing ពិតធំហួសដែនសុវត្ថិភាព {interval.upper()} — រង់ចាំតម្លៃថយជ្រៅជាងនេះសិន"

    zone_parts = [zone_km]
    if valid_poi:
        zone_parts.append(f"Fill {fill_pct:.0f}%")
        zone_parts.append(f"EV {ev_r:+.2f}R")
    if wall_note_km and path_clear:
        zone_parts.append(wall_note_km)
    zone_enriched = " | ".join(zone_parts)

    ttl_sec = _TF_PLAN_TTL_SEC.get(interval, 2400)
    raw_pid = f"{interval}|{side}|{bar_ts}|{limit_entry:.2f}|{sl:.2f}|{tp1:.2f}"
    plan_id = hashlib.sha1(raw_pid.encode("utf-8")).hexdigest()[:8].upper()

    is_lockable = bool(
        valid_poi
        and path_clear
        and (not sl_oversized or not is_htf)
        and ev_r > 0.0
        and (blocked_side != side)
    )

    new_plan = {
        "plan_id": plan_id if is_lockable else None,
        "locked": is_lockable,
        "valid_poi": valid_poi,
        "path_clear": path_clear,
        "sl_oversized": sl_oversized,
        "struct_block_km": struct_block_km,
        "wall_note_km": wall_note_km,
        "dol_target_px": dol_target_px,
        "deep_fvg_px": opt.get("deep_fvg_px"),
        "deep_fvg_km": str(opt.get("deep_fvg_km") or ""),
        "ever_filled": False,
        "locked_at_ts": now_ts,
        "expires_ts": now_ts + ttl_sec,
        "lock_bar_time": bar_ts,
        "session_code": sprof.get("code", "NORMAL"),
        "side": side,
        "interval": interval,
        "entry": limit_entry,
        "market_entry": round(price, 2),
        "limit_entry": limit_entry,
        "sl": sl,
        "be": be,
        "be_trigger": be,
        "tp": tp1,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "rr_limit": rr_limit,
        "rr_market": 0.0,
        "sl_pips": int(round(risk_lim * 10)),
        "tp1_pips": int(round(abs(tp1 - limit_entry) * 10)),
        "tp2_pips": int(round(abs(tp2 - limit_entry) * 10)),
        "tp3_pips": int(round(abs(tp3 - limit_entry) * 10)),
        "poi_type": poi_type,
        "sl_anchor_type": sl_anchor_type,
        "zone_km": zone_enriched,
        "confluence_count": int(opt.get("confluence_count", 0)),
        "fill_prob_pct": fill_pct,
        "win_prob_pct": win_pct,
        "ev_r": ev_r,
        "kelly_risk_pct": float(exact_barrier["kelly_risk_pct"]),
        "edge_grade": str(exact_barrier["edge_grade"]),
        "hurst": float(qm.get("hurst", 0.50)),
        "kalman_price": float(qm.get("kalman_price", ref_close)),
        "kalman_zscore": float(qm.get("kalman_zscore", 0.0)),
    }

    if is_lockable:
        _store_locked_plan(interval, new_plan)

    return _refresh_locked_plan_metrics(new_plan, price)


def _check_htf_counter_trend(out: dict, interval: str, side: str) -> tuple[bool, str]:
    if side not in ("BUY", "SELL") or interval not in ("1h", "4h"):
        return False, ""

    tfs = {
        str(t.get("label") or "").upper(): str(t.get("bias") or "NEUTRAL").upper()
        for t in ((out.get("mtf") or {}).get("timeframes") or [])
    }
    b4h = tfs.get("4H", "NEUTRAL")
    b1d = tfs.get("1D", "NEUTRAL")
    opp = "SELL" if side == "BUY" else "BUY"

    if interval == "1h" and b4h == opp and b1d == opp:
        return True, f"ប្រយ័ត្នបញ្ច្រាសទិសធំ (4H & 1D កំពុង {opp}) — ត្រូវការ 100B >= 74 និង Confluence >= 2x"
    if interval == "4h" and b1d == opp:
        return True, f"ទិសប្រចាំថ្ងៃ 1D កំពុង {opp} — ត្រូវការ 100B >= 72 និង Confluence >= 2x"
    return False, ""


def _evaluate_two_stage_for_payload(out: dict, precision: dict | None, basis: float) -> dict[str, Any]:
    default_ts = {
        "stage": "WAITING_POI",
        "in_poi_zone": False,
        "confirmed": False,
        "falling_knife": False,
        "trigger_type": "NONE",
        "ltf_score": 0,
        "reason_km": "រង់ចាំតម្លៃចូលតំបន់ POI",
    }
    if not precision or not precision.get("valid_poi"):
        return default_ts

    interval = str(out.get("interval") or "1h").lower()
    price = _sf(out.get("bid") or out.get("price"), 0.0)
    limit_px = _sf(precision.get("limit_entry"), 0.0)
    sl_px = _sf(precision.get("sl"), 0.0)
    side = str(precision.get("side") or "NONE").upper()
    atr_htf = max(1.2, _sf(out.get("atr"), 4.0))

    if side not in ("BUY", "SELL") or price <= 1000.0 or limit_px <= 1000.0:
        return default_ts

    zone_radius = max(min(atr_htf * 0.45, 3.20), 1.60)
    in_zone = (sl_px < price <= limit_px + zone_radius) if side == "BUY" else (limit_px - zone_radius <= price < sl_px)
    if not in_zone:
        dist = abs(price - limit_px)
        default_ts["reason_km"] = f"សល់ ${dist:.2f} ទៀតដល់តំបន់ POI — អាចដាក់ Pending Limit ឬចាំទៀន 5m បញ្ជាក់"
        return default_ts

    try:
        if interval in ("1m", "5m"):
            ltf_candles = out.get("candles") or []
        else:
            df_5m, _, _, raw_5m = fetch_gold_data("5m")
            ltf_candles = _df_tail_to_candles(df_5m, basis=basis, raw_feed=raw_5m, limit=16)

        return evaluate_two_stage_confirmation(
            side=side,
            price=price,
            limit_entry=limit_px,
            sl=sl_px,
            atr_htf=atr_htf,
            ltf_candles=ltf_candles,
        )
    except Exception as e:
        print(f"[TWO_STAGE] fallback: {e}")
        return default_ts


def _attach_100_brains_fusion(
    out: dict,
    session_prof: dict[str, Any],
    intermarket_1h: dict[str, Any],
    circuit_breaker: dict[str, Any],
    chart_struct: dict[str, Any],
    qmath_closed: dict[str, Any],
    news_shield: dict[str, Any],
    closed_bar_ts: int,
    ref_close: float,
    basis: float = 0.0,
) -> tuple[dict, list[dict], list[dict], dict[str, Any]]:
    brain = dict(out.get("brain") or {})
    hard_vetoes: list[dict] = []
    market_only_vetoes: list[dict] = []
    two_stage: dict[str, Any] = {
        "stage": "WAITING_POI",
        "in_poi_zone": False,
        "confirmed": False,
        "falling_knife": False,
        "trigger_type": "NONE",
        "ltf_score": 0,
        "reason_km": "",
    }

    try:
        from .reaksmey_desk import _build_100_brains

        flow = out.get("order_flow") or {}
        bid_pct = int(round(_sf(flow.get("buy_pct"), 50.0)))
        ask_pct = int(round(_sf(flow.get("sell_pct"), 50.0)))
        tf1 = str(out.get("interval") or "1h").lower()
        is_htf = tf1 in ("1h", "4h", "1d")

        brain["quant_math"] = qmath_closed
        brain["intermarket_1h"] = intermarket_1h
        brain["daily_drawdown_lock"] = circuit_breaker
        brain["chart_structure"] = chart_struct
        brain["news_shield"] = news_shield

        c100 = _build_100_brains(out, None, bid_pct, ask_pct, tf1)
        m100 = c100.get("matrix100") or {}
        dec100 = c100.get("decision") or {}
        prep100 = c100.get("prepare") or {}
        raw_vetoes = c100.get("vetoes") or []

        hard_vetoes, market_only_vetoes = classify_vetoes(raw_vetoes)

        if news_shield.get("blocked"):
            _clear_locked_plan(tf1)
            hard_vetoes.insert(0, {
                "id": "USD_NEWS_SHIELD",
                "msg": news_shield.get("reason_km") or "ជិតម៉ោងព័ត៌មានធំ USD — ផ្អាកចូលការពារទៀនបោស SL",
            })

        if circuit_breaker.get("locked"):
            hard_vetoes.insert(0, {
                "id": "DAILY_DD_LOCK",
                "msg": circuit_breaker.get("reason_km") or "ចាក់សោរការពារគណនីប្រចាំថ្ងៃ (-4% / 2 Losses)",
            })

        pass_100 = int(_sf(m100.get("pass_count"), c100.get("confluence_pct") or 0))
        stage_100 = str(c100.get("stage") or "WATCH").upper()
        side_100 = str(c100.get("target_side") or "NONE").upper()

        v8_can = bool(brain.get("can_trade"))
        v8_side = str(brain.get("side") or "NONE").upper()
        v8_danger = bool(brain.get("is_danger")) or str(brain.get("status") or "").upper() == "BLOCKED"
        v8_conf = int(_sf(brain.get("confidence_score"), 45))

        struct_allowed = str(chart_struct.get("allowed_side") or "BOTH")
        struct_blocked = str(chart_struct.get("blocked_side") or "NONE")

        raw_plan_side = (
            v8_side if (v8_can and v8_side in ("BUY", "SELL"))
            else (side_100 if side_100 in ("BUY", "SELL") else v8_side)
        )
        plan_side = raw_plan_side
        if is_htf and struct_allowed in ("BUY", "SELL") and raw_plan_side not in ("BUY", "SELL"):
            plan_side = struct_allowed

        macro_hard_block = str(intermarket_1h.get("hard_block_side") or "NONE").upper()
        if is_htf and plan_side in ("BUY", "SELL") and macro_hard_block == plan_side:
            hard_vetoes.insert(0, {
                "id": "DXY_1H_LOCK",
                "msg": intermarket_1h.get("summary_km") or f"DXY/US10Y 1H បំបែកបញ្ច្រាសទិស {plan_side}",
            })

        macro_adj = (
            int(_sf(intermarket_1h.get("score_adj_buy"), 0)) if plan_side == "BUY"
            else (int(_sf(intermarket_1h.get("score_adj_sell"), 0)) if plan_side == "SELL" else 0)
        )
        pass_100_eff = max(0, min(100, pass_100 + macro_adj))

        precision = _build_precision_levels(
            out,
            plan_side,
            qmath_closed=qmath_closed,
            session_prof=session_prof,
            chart_struct=chart_struct,
            closed_bar_ts=closed_bar_ts,
            ref_close_override=ref_close,
            basis=basis,
        )

        two_stage = _evaluate_two_stage_for_payload(out, precision, basis=basis)
        brain["two_stage"] = two_stage

        zone_chase = (
            (plan_side == "BUY" and chart_struct.get("zone") == "PREMIUM")
            or (plan_side == "SELL" and chart_struct.get("zone") == "DISCOUNT")
        )
        limit_only_mode = bool(
            market_only_vetoes
            or session_prof.get("prefer_limit")
            or news_shield.get("caution")
            or zone_chase
        )
        if (
            two_stage.get("stage") == "TRIGGERED_CONFIRMED"
            and not market_only_vetoes
            and not session_prof.get("is_dead")
            and not news_shield.get("caution")
            and not zone_chase
        ):
            limit_only_mode = False

        if precision:
            precision["limit_only"] = limit_only_mode
            precision["two_stage_status"] = two_stage.get("stage", "WAITING_POI")
            precision["two_stage_trigger"] = two_stage.get("trigger_type", "NONE")
            brain["precision_plan"] = precision
            brain["preview_plan"] = dict(precision)

        brain["brains100"] = {
            "pass_count": pass_100_eff,
            "veto_count": len(hard_vetoes),
            "verdict": c100.get("verdict", "WAIT"),
            "stage": stage_100,
            "side": side_100,
            "grade": c100.get("grade", "WAIT"),
            "action_code": dec100.get("action_code", "WAIT"),
            "regime_label": dec100.get("regime_label", "NEUTRAL"),
            "chase_guard_km": (
                f"LIMIT ONLY ({market_only_vetoes[0].get('msg', 'ហាមដេញ Market')})"
                if market_only_vetoes else m100.get("chase_guard_km", "SAFE ZONE")
            ),
            "headline_km": dec100.get("headline_km", ""),
            "summary_km": dec100.get("summary_km", ""),
            "why_km": (prep100.get("why_km") or [])[:3],
            "vetoes": [{"id": v.get("id", "VETO"), "msg": v.get("msg", "")} for v in hard_vetoes[:3]],
            "chase_warnings": [{"id": v.get("id", "CHASE"), "msg": v.get("msg", "")} for v in market_only_vetoes[:2]],
            "quadrants": m100.get("quadrants") or {},
            "pillars": [
                {
                    "id": p.get("id", ""),
                    "state": p.get("state", "WAIT"),
                    "pass_10": int(_sf(p.get("pass_10"), 0)),
                    "short": p.get("short", ""),
                }
                for p in (m100.get("pillars") or [])
            ],
        }

        reasons = list(brain.get("reasons") or [])

        struct_block = str((precision or {}).get("struct_block_km") or "")
        if chart_struct.get("whip_spike_detected"):
            struct_block = chart_struct.get("whip_note_km") or "ទើបមានទៀនបោស SL/ព័ត៌មាន — រង់ចាំទៀនស្ងប់សិន"
        elif is_htf and struct_blocked in ("BUY", "SELL") and plan_side == struct_blocked:
            struct_block = f"ហាមចូល {plan_side} បញ្ច្រាសរចនាសម្ព័ន្ធក្រាហ្វ {tf1.upper()} ({chart_struct.get('summary_km', '')})"
        elif two_stage.get("falling_knife"):
            struct_block = two_stage.get("reason_km") or "ទៀន 5m កំពុងទម្លុះបញ្ច្រាសខ្លាំង — ផ្អាកចូលសិន"
        elif two_stage.get("stage") == "ARMED_HOLD":
            struct_block = two_stage.get("reason_km") or "ចូលតំបន់ POI ហើយ — រង់ចាំទៀន 5m បញ្ជាក់បកក្បាលសិន"

        htf_counter, htf_counter_msg = _check_htf_counter_trend(out, tf1, plan_side)
        if not struct_block and htf_counter and precision:
            req_100b = 74 if tf1 == "1h" else 72
            if pass_100_eff < req_100b or int(precision.get("confluence_count", 0)) < 2:
                struct_block = htf_counter_msg

        min_ev_req = 0.10 if tf1 == "4h" else (0.06 if tf1 == "1h" else 0.02)
        min_rr_req = 1.65 if tf1 == "4h" else (1.55 if tf1 == "1h" else 1.45)

        if session_prof.get("is_dead") or hard_vetoes:
            brain["can_trade"] = False
            brain["is_danger"] = True
            brain["status"] = "BLOCKED"
            brain["grade"] = "VETO"
            brain["icon"] = "shield-alert"
            if session_prof.get("is_dead"):
                v_msg = f"[SESSION] {session_prof['name_km']}: {session_prof['strategy_km']}"
            else:
                v_msg = f"[VETO] ({hard_vetoes[0].get('id')}): {hard_vetoes[0].get('msg')}"
            if not reasons or reasons[0] != v_msg:
                reasons.insert(0, v_msg)
            brain["reasons"] = reasons[:4]

        elif struct_block:
            brain["can_trade"] = False
            brain["is_danger"] = False
            brain["status"] = "WAIT"
            brain["grade"] = "ARMED" if two_stage.get("stage") == "ARMED_HOLD" else "WAIT"
            brain["icon"] = "clock"
            brain["action_km"] = (
                f"ចូលតំបន់ POI ({tf1.upper()}) — ចាំទៀន 5m បញ្ជាក់"
                if two_stage.get("stage") == "ARMED_HOLD"
                else f"រង់ចាំចំណុចស្អាត ({tf1.upper()})"
            )
            brain["reasons"] = [f"[STRUCTURE GUARD] {struct_block}", *reasons[:2]]

        elif (
            v8_can
            and not v8_danger
            and v8_side in ("BUY", "SELL")
            and side_100 == v8_side
            and pass_100_eff >= (62 if is_htf else 58)
            and precision is not None
            and precision.get("valid_poi")
            and precision.get("path_clear")
            and precision.get("rr_limit", 0.0) >= min_rr_req
            and precision.get("ev_r", 0.0) >= min_ev_req
        ):
            ts_bonus = 5 if two_stage.get("confirmed") else 0
            fused_conf = min(98, max(v8_conf, pass_100_eff) + (8 if pass_100_eff >= 68 else 4) + ts_bonus)
            brain["confidence_score"] = fused_conf
            brain["grade"] = "A++" if (pass_100_eff >= 70 and fused_conf >= 82 and (precision.get("confluence_count", 0) >= 2 or two_stage.get("confirmed"))) else "A+"
            brain["icon"] = "check-circle"
            brain["plan"] = dict(precision)
            tag_mode = "5M CONFIRMED" if two_stage.get("confirmed") else ("LIMIT ONLY" if limit_only_mode else "SYNC")
            sync_msg = (
                f"[{tag_mode}] 100B ({pass_100_eff}/100) + {chart_struct.get('structure', 'STRUCT')} (EV {precision['ev_r']:+.2f}R) "
                f"ស្របទិស {v8_side}"
            )
            reasons.insert(0, sync_msg)
            brain["reasons"] = reasons[:4]

        elif (
            not v8_danger
            and not v8_can
            and side_100 in ("BUY", "SELL")
            and pass_100_eff >= (64 if is_htf else 60)
            and precision is not None
            and precision.get("valid_poi")
            and precision.get("path_clear")
            and precision.get("rr_limit", 0.0) >= min_rr_req
            and precision.get("ev_r", 0.0) >= min_ev_req
        ):
            ts_bonus = 4 if two_stage.get("confirmed") else 0
            brain["can_trade"] = True
            brain["status"] = "READY"
            brain["side"] = side_100
            brain["grade"] = "A+" if (pass_100_eff + ts_bonus) >= 74 else ("A" if pass_100_eff >= 68 else "B+")
            brain["confidence_score"] = min(96, pass_100_eff + ts_bonus)
            brain["icon"] = "target" if limit_only_mode else "layers"
            brain["plan"] = dict(precision)
            if two_stage.get("confirmed"):
                brain["action_km"] = f"5m បញ្ជាក់ ({two_stage['trigger_type']}) — ចូល {side_100} @ ${precision['market_entry']:.2f}"
            elif limit_only_mode:
                brain["action_km"] = f"ដាក់ {side_100} LIMIT @ ${precision['limit_entry']:.2f} (ហាមដេញ Market)"
            else:
                brain["action_km"] = dec100.get("headline_km") or f"100 Brains អនុម័ត {side_100} ({pass_100_eff}/100)"
            why_100 = (prep100.get("why_km") or [])[:2]
            brain["reasons"] = [
                f"[{'5M OK' if two_stage.get('confirmed') else ('LIMIT' if limit_only_mode else '100B+MATH')}] {side_100} ({pass_100_eff}/100 | Fill {precision['fill_prob_pct']:.0f}% | EV {precision['ev_r']:+.2f}R)",
                *why_100,
            ][:4]

        elif v8_can and side_100 in ("BUY", "SELL") and side_100 != v8_side and pass_100_eff >= 62:
            brain["can_trade"] = False
            brain["status"] = "WAIT"
            brain["grade"] = "WAIT"
            brain["icon"] = "clock"
            brain["reasons"] = [
                f"[WAIT] V8 ({v8_side}) ផ្ទុយ 100 Brains ({side_100} {pass_100_eff}/100) — រង់ចាំស្របទិសគ្នាសិន",
                *reasons[:2],
            ]

        else:
            if is_htf and v8_can and precision and (precision.get("ev_r", 0.0) < min_ev_req or precision.get("rr_limit", 0.0) < min_rr_req):
                brain["can_trade"] = False
                brain["status"] = "WAIT"
                brain["grade"] = "WAIT"
                brain["icon"] = "clock"
                reasons.insert(0, f"[MATH GUARD] EV ({precision.get('ev_r', 0.0):+.2f}R) ឬ R:R ({precision.get('rr_limit', 0.0):.1f}:1) មិនទាន់ដល់ស្តង់ដា {tf1.upper()}")
                brain["reasons"] = reasons[:4]
            if precision and not brain.get("preview_plan"):
                brain["preview_plan"] = dict(precision)
            if pass_100_eff > 0:
                brain["confidence_score"] = int(round((v8_conf * 0.5) + (pass_100_eff * 0.5)))

    except Exception as e:
        print(f"[100_BRAINS_FUSION] fallback: {e}")

    out["brain"] = brain
    return out, hard_vetoes, market_only_vetoes, two_stage


def _build_deep_study(out: dict[str, Any]) -> dict[str, Any]:
    """
    ម៉ាស៊ីនសិក្សាលម្អិតពិតប្រាកដ (គ្មានការទាយស្មាន) សម្រាប់បង្ហាញនៅខាងក្រោមគេនៃ AI NEURAL RADAR៖
    - វាស់កម្លាំងទៀន 3 ដើម + ធុងសាំងប្រចាំថ្ងៃ ADR % + Power of 3 (NY Midnight Open)
    - បញ្ជាក់មូលហេតុដាក់ Limit + ការពារអន្ទាក់លេខមូល $00/$50
    - បង្ហាញ Deep Pullback FVG បម្រុង ពេលផ្សារហក់ខ្លាំង
    """
    interval = str(out.get("interval") or "1h").upper()
    price = _sf(out.get("bid") or out.get("price"), 0.0)
    candles = out.get("candles") or []
    brain = out.get("brain") or {}
    plan = brain.get("precision_plan") or brain.get("plan") or brain.get("preview_plan") or {}
    struct = out.get("chart_structure") or {}
    ict = out.get("ict_smc") or {}
    po3 = ict.get("po3") if isinstance(ict.get("po3"), dict) else {}
    inter = out.get("intermarket_1h") or {}
    news_sh = out.get("news_shield") or {}
    two_stage = out.get("two_stage") or {}
    mf = out.get("master_fusion") or {}

    atr = max(1.2, _sf(struct.get("atr14_closed"), _sf(out.get("atr"), 4.0)))
    move_3bar = 0.0
    if len(candles) >= 4 and price > 1000.0:
        ref_open = _sf(candles[-4].get("open"), price)
        move_3bar = round(price - ref_open, 2)
    impulse_x = round(abs(move_3bar) / atr, 1)

    adr_tag = f" | ADR {po3.get('adr_used_pct', 0):.0f}%" if po3.get("adr_used_pct") else ""
    if move_3bar >= atr * 2.1:
        market_state = "IMPULSE_SURGE_UP"
        state_km = f"ផ្សារបុកឡើងខ្លាំង (+${move_3bar:.1f} = {impulse_x}x ATR{adr_tag}) — ហាមដេញទិញកំពូល"
    elif move_3bar <= -atr * 2.1:
        market_state = "IMPULSE_SURGE_DOWN"
        state_km = f"ផ្សារទម្លាក់ចុះខ្លាំង (-${abs(move_3bar):.1f} = {impulse_x}x ATR{adr_tag}) — ហាមដេញលក់នៅបាត"
    elif struct.get("whip_spike_detected"):
        market_state = "WHIP_SPIKE"
        state_km = struct.get("whip_note_km") or "ទើបមានទៀនបោស SL ខ្លាំង — រង់ចាំទៀនស្ងប់សិន"
    else:
        st_code = str(struct.get("structure") or "RANGING_CHOP")
        pos_pct = _sf(struct.get("range_pos_pct"), 50.0)
        zone_lbl = str(struct.get("zone") or "EQUILIBRIUM")
        market_state = st_code
        state_km = f"{st_code.replace('_', ' ')} | {zone_lbl} {pos_pct:.0f}%{adr_tag} | 3 ទៀន {move_3bar:+.1f}$"

    if po3.get("po3_km"):
        state_km = f"{state_km} • {po3['po3_km']}"

    side = str(plan.get("side") or mf.get("verdict") or "NONE").upper()
    lim = _sf(plan.get("limit_entry"), 0.0)
    sl = _sf(plan.get("sl"), 0.0)
    tp1 = _sf(plan.get("tp1"), 0.0)
    rr = _sf(plan.get("rr_limit"), 0.0)
    ev_r = _sf(plan.get("ev_r"), 0.0)
    dist = round(abs(price - lim), 2) if (price > 1000.0 and lim > 1000.0) else 0.0
    exec_mode = str(mf.get("exec_mode") or "WAIT").upper()

    if lim > 1000.0 and side in ("BUY", "SELL"):
        poi_lbl = str(ict.get("setup_badge") if (ict.get("ready") and ict.get("bias") == side) else plan.get("poi_type") or "SMC POI")
        nudge_tag = " (SL គេចលេខមូល ✓)" if mf.get("sl_round_nudged") else ""
        psych_note = f" | {po3['psych_note_km']}" if po3.get("psych_note_km") else ""
        why_limit_km = (
            f"ដាក់ {side} LIMIT @ ${lim:.2f} (សល់ ${dist:.2f}) លើ {poi_lbl} "
            f"| SL ${sl:.2f}{nudge_tag}{psych_note}"
        )
    else:
        why_limit_km = "មិនទាន់មានតំបន់ Valid OB ឬ FVG ស្អាតនៅជិត — មិនដាក់ Limit ស្មានកណ្តាលអាកាស"

    if not plan.get("path_clear", True) or rr < 1.55 or ev_r <= 0.0:
        wall_txt = str(plan.get("wall_note_km") or plan.get("struct_block_km") or "")
        wall_km = (
            f"{wall_txt or 'ជាប់ជញ្ជាំងទប់នៅជិត'} (R:R {rr:.1f}:1 | EV {ev_r:+.2f}R) — "
            f"ចាំតម្លៃថយជ្រៅរក FVG ឬបំបែកជញ្ជាំងរួចថយ Retest"
        )
    else:
        dol = ict.get("dol_target") or plan.get("dol_target_px")
        dol_s = f" | គោលដៅ DOL ${float(dol):.2f}" if dol else ""
        wall_km = f"ផ្លូវទៅ TP1 (${tp1:.2f}) ស្រឡះល្អ | R:R {rr:.1f}:1 | EV {ev_r:+.2f}R{dol_s}"

    macro_parts = []
    if po3.get("adr_km"):
        macro_parts.append(po3["adr_km"])
    if news_sh.get("blocked"):
        macro_parts.append(f"News Block: {news_sh.get('event_title', 'USD')}")
    elif news_sh.get("caution"):
        macro_parts.append(f"ប្រយ័ត្ន News: {news_sh.get('event_title', 'USD')}")
    else:
        macro_parts.append("USD News ស្រឡះ")
    if inter.get("ready"):
        macro_parts.append(f"DXY {inter.get('dxy_dir')} / 10Y {inter.get('us10y_dir')}")
    if two_stage.get("confirmed"):
        macro_parts.append(f"5m OK ({two_stage.get('trigger_type')})")
    macro_km = " • ".join(macro_parts)

    deep_fvg_note = f" (ផែនការបម្រុង៖ {plan['deep_fvg_km']})" if plan.get("deep_fvg_km") else ""
    if exec_mode == "HARD_BLOCK":
        next_step_km = f"ផ្អាកចូលសិន៖ {mf.get('reason_km') or 'ជាប់ប្រព័ន្ធការពារដើមទុន'}"
    elif exec_mode == "MARKET_OR_LIMIT":
        next_step_km = f"ចូល {side} ឥឡូវ ឬដាក់ Limit ${lim:.2f} (បិទ 50% នៅ TP1 + រំកិល BE){deep_fvg_note}"
    elif exec_mode == "LIMIT_ONLY":
        tp_hint = "អស់សាំង ADR — បិទ 80% នៅ TP1" if po3.get("adr_state") == "EXHAUSTED" else "បិទ 50% នៅ TP1 + BE"
        next_step_km = f"ដាក់ Pending {side}_LIMIT @ ${lim:.2f} ({tp_hint}){deep_fvg_note}"
    elif market_state in ("IMPULSE_SURGE_UP", "IMPULSE_SURGE_DOWN"):
        next_step_km = f"ផ្សារទើបបុកខ្លាំង — ចាំទៀន {interval} បិទ ឬចុច «វិភាគថ្មី» ពេលថយរក FVG{deep_fvg_note}"
    else:
        next_step_km = f"រង់ចាំពិន្ទុ >= 67% — ចុច «វិភាគថ្មី» ក្រោយបិទជើងចំណេញ{deep_fvg_note}"

    return {
        "scanned_at": int(time.time()),
        "tf": interval,
        "market_state": market_state,
        "move_3bar_usd": move_3bar,
        "impulse_x_atr": impulse_x,
        "state_km": state_km,
        "why_limit_km": why_limit_km,
        "wall_km": wall_km,
        "macro_km": macro_km,
        "next_step_km": next_step_km,
    }


def attach_extras_sync(payload: dict, gold_df=None) -> dict:
    out = dict(payload)
    basis = float(out.get("basis_offset") or 0.0)
    price = float(out.get("price") or 0.0)
    interval = str(out.get("interval") or "1h").lower()

    # រត់ I/O Workers ទាំង ៨ ដំណាលគ្នា (Timeout 6.5s ការពារ Render Free កុំឱ្យគាំង)
    f_mtf = extras_executor.submit(get_mtf_confluence)
    f_news = extras_executor.submit(fetch_usd_news)
    f_inst = extras_executor.submit(get_institutional_levels, basis)
    f_flow = extras_executor.submit(fetch_order_flow)
    f_san = extras_executor.submit(check_cross_source_sanity, price, basis)
    f_smt = extras_executor.submit(get_smt_divergence, gold_df, interval)
    f_scan = extras_executor.submit(get_mtf_scanner)
    f_inter = extras_executor.submit(get_intermarket_1h_lock)

    # គណនា Closed-Candle Structure & Quant Math (Memoized) ពេលកំពុងរង់ចាំ Workers
    chart_struct, qmath_closed, closed_bar_ts, ref_close = _get_closed_bar_analytics(
        interval,
        out.get("candles") or [],
        price,
    )

    def _safe_res(fut, default, timeout_s: float = 6.5):
        try:
            return fut.result(timeout=timeout_s)
        except Exception:
            return default

    out["mtf"] = _safe_res(f_mtf, {
        "timeframes": [], "verdict": "SYNC", "aligned": "MIXED",
        "warning": None, "buy_count": 0, "sell_count": 0,
    })
    out["news"] = _safe_res(f_news, {"danger": False, "danger_event": None, "upcoming": []})
    out["inst_levels"] = _safe_res(f_inst, {"pdh": None, "pdl": None, "asian_high": None, "asian_low": None})
    out["order_flow"] = _safe_res(f_flow, {
        "buy_pct": 50.0, "sell_pct": 50.0,
        "buy_vol": 0.0, "sell_vol": 0.0, "trades_count": 0, "source": "CANDLES",
    })
    out["sanity"] = _safe_res(f_san, {
        "ok": True, "glitch_detected": False,
        "deviation": 0.0, "sources_checked": 0, "note": "OK",
    })
    out["smt"] = _safe_res(f_smt, {
        "signal": "NONE", "label_km": "XAU/XAG ស្របគ្នា",
        "detail_km": "", "silver_px": None, "strength": 0,
    })
    out["tf_scanner"] = _safe_res(f_scan, {"items": [], "best": None})
    intermarket_1h = _safe_res(f_inter, {
        "ready": False, "dxy_dir": "NEUTRAL", "us10y_dir": "NEUTRAL",
        "gold_bias": "NEUTRAL", "hard_block_side": "NONE",
        "score_adj_buy": 0, "score_adj_sell": 0,
        "summary_km": "ម៉ាក្រូ 1H (DXY/US10Y)៖ ស្មើ",
    })
    out["intermarket_1h"] = intermarket_1h

    news_shield = evaluate_news_shield(out.get("news"))
    out["chart_structure"] = chart_struct
    out["news_shield"] = news_shield
    if news_shield.get("blocked"):
        out["news"]["danger"] = True

    out["brain"] = _evaluate_brain_v8(out, basis=basis, gold_df=gold_df)

    # ១) គណនា Session Clock + Daily DD Lock + Real Structure + News Shield + 100 Brains + Two-Stage 5m
    session_prof = get_session_profile()
    circuit_breaker = shadow_audit.get_circuit_breaker_status()
    out, hard_vetoes, market_only_vetoes, two_stage = _attach_100_brains_fusion(
        out,
        session_prof,
        intermarket_1h,
        circuit_breaker,
        chart_struct,
        qmath_closed,
        news_shield,
        closed_bar_ts,
        ref_close,
        basis=basis,
    )
    out["two_stage"] = two_stage

    # ២) រត់ Super-AI Council (8 អង្គភាព: Market, Macro, News, Time, Expert, Fusion, Watchdog Doctor, Final Auditor)
    try:
        out = super_ai_council.evaluate_and_verify(out)
    except Exception as e:
        print(f"[SUPER_COUNCIL] fallback: {e}")

    # ៣) បង្កើត Master Session & Cent-Account Sniper Deck
    try:
        brain_now = out.get("brain") or {}
        precision = brain_now.get("precision_plan")
        deck = build_session_master_deck(
            out,
            session_prof,
            precision,
            hard_vetoes,
            market_only_vetoes,
        )
        deck["two_stage"] = two_stage
        deck["intermarket_1h"] = intermarket_1h
        deck["circuit_breaker"] = circuit_breaker
        deck["chart_structure"] = chart_struct
        deck["news_shield"] = news_shield
        out["session_deck"] = deck
    except Exception as e:
        print(f"[SESSION_DECK] fallback: {e}")

    # ៣.៨) Institutional ICT/SMC Master Engine V3 (Valid OB, BISI/SIBI, Breaker, IFVG, OTE, IDM, PO3, ADR, $00/$50)
    try:
        pref_side = str(((out.get("brain") or {}).get("precision_plan") or {}).get("side") or "NONE").upper()
        ict_smc = analyze_ict_smc_setup(
            out.get("candles") or [],
            price,
            spread=max(0.15, _sf(out.get("spread"), 0.25)),
            preferred_side=pref_side if pref_side in ("BUY", "SELL") else "NONE",
        )
        out["ict_smc"] = ict_smc
        if isinstance(out.get("brain"), dict):
            out["brain"]["ict_smc"] = ict_smc
        if isinstance(out.get("session_deck"), dict):
            out["session_deck"]["ict_smc"] = ict_smc
    except Exception as e:
        print(f"[ICT_SMC] fallback: {e}")

    # ៤) Unified Master Fusion Engine V5 (សភា AI ៨ អង្គភាព + 100B + ICT/SMC + PO3 + ADR + $00/$50 SL Shield)
    try:
        out = apply_master_fusion(out)
    except Exception as e:
        print(f"[MASTER_FUSION] fallback: {e}")

    # ៤.៥) សិក្សាលម្អិតពិតប្រាកដសម្រាប់បង្ហាញនៅខាងក្រោមគេនៃ AI NEURAL RADAR
    try:
        out["deep_study"] = _build_deep_study(out)
    except Exception as e:
        print(f"[DEEP_STUDY] fallback: {e}")

    # ៥) Shadow Auto-Audit Logger (កត់ត្រាតែ 1H & 4H ក្រោយឆ្លងកាត់ Master Fusion រួច)
    try:
        candles = out.get("candles") or []
        last_hi = _sf(candles[-1].get("high"), price) if candles else price
        last_lo = _sf(candles[-1].get("low"), price) if candles else price
        spread_v = max(0.15, _sf(out.get("spread"), 0.25))

        if interval in ("1h", "4h"):
            brain_now = out.get("brain") or {}
            precision = brain_now.get("precision_plan") or {}
            deck_now = out.get("session_deck") or {}

            cand_sig = None
            if (
                brain_now.get("can_trade")
                and deck_now.get("exec_mode") in ("LIMIT_ONLY", "MARKET_OR_LIMIT")
                and precision.get("plan_id")
                and not circuit_breaker.get("locked")
                and not news_shield.get("blocked")
            ):
                is_mkt = (deck_now.get("exec_mode") == "MARKET_OR_LIMIT" and two_stage.get("confirmed"))
                side_s = str(precision.get("side") or "").upper()
                cand_sig = {
                    "signal_id": f"XAU_{interval.upper()}_{side_s}_{precision['plan_id']}",
                    "side": side_s,
                    "order_type": "MARKET" if is_mkt else "LIMIT",
                    "entry": precision["market_entry"] if is_mkt else precision["limit_entry"],
                    "sl": precision["sl"],
                    "be": precision["be"],
                    "tp1": precision["tp1"],
                    "session_code": session_prof.get("code", "NORMAL"),
                }

            audit_full = shadow_audit.sync_and_audit(
                tf=interval,
                price=price,
                high=last_hi,
                low=last_lo,
                spread=spread_v,
                candidate_signal=cand_sig,
            )
        else:
            audit_full = shadow_audit.get_audit_report()

        out["shadow_audit"] = {
            "total_trades": audit_full["total_trades"],
            "wins": audit_full["wins"],
            "losses": audit_full["losses"],
            "win_rate_pct": audit_full["win_rate_pct"],
            "profit_factor": audit_full["profit_factor"],
            "net_r": audit_full["net_r"],
            "circuit_breaker": audit_full["circuit_breaker"],
        }
    except Exception as e:
        print(f"[SHADOW_AUDIT] sync fallback: {e}")

    return out


def _build_full_payload_uncached(interval: str, include_extras: bool = True) -> dict | None:
    global _last_valid_basis
    df, source, is_spot, raw_feed = fetch_gold_data(interval)
    if df.empty or len(df) < 5:
        return None
    quote = fetch_live_quote()
    df = df.copy()
    basis = 0.0

    if quote and quote["price"] > 0:
        live_p = quote["price"]
        raw_last = float(df.iloc[-1]["close"])
        if raw_feed not in ("OANDA", "TWELVE"):
            if quote.get("is_forex"):
                cand_basis = live_p - raw_last
                if abs(cand_basis) < 120:
                    basis = cand_basis
                    with _basis_lock:
                        _last_valid_basis = basis
                source = quote.get("feed", "Forex Spot Live | XAU/USD")
                is_spot = True
            else:
                with _basis_lock:
                    basis = _last_valid_basis
            if basis != 0.0:
                for col in ("open", "high", "low", "close"):
                    df[col] = df[col] + basis

        target_p = live_p if (quote.get("is_forex") or raw_feed in ("OANDA", "TWELVE")) else (live_p + basis)
        df.iloc[-1, df.columns.get_loc("close")] = target_p
        if target_p > df.iloc[-1]["high"]:
            df.iloc[-1, df.columns.get_loc("high")] = target_p
        if target_p < df.iloc[-1]["low"]:
            df.iloc[-1, df.columns.get_loc("low")] = target_p

    payload = calculate_indicators(df, interval=interval)
    payload["source"] = source
    payload["is_spot"] = is_spot
    payload["is_forex"] = bool(quote.get("is_forex")) if quote else False
    payload["raw_feed"] = raw_feed
    payload["basis_offset"] = safe_float(basis, 0.0, 4)
    payload["interval"] = interval
    payload["bid"] = quote["bid"] if quote else payload["price"]
    payload["ask"] = quote["ask"] if quote else safe_float(payload["price"] + 0.25)
    payload["spread"] = quote["spread"] if quote else 0.25
    payload["type"] = "full"

    if include_extras:
        payload = attach_extras_sync(payload, gold_df=df)
    return payload


def force_rescan_plan(interval: str = "1h") -> dict | None:
    """
    លាងសោរផែនការចាស់ + Closed-Bar Cache + Fusion Hysteresis ហើយសិក្សាទិន្នន័យផ្សារថ្មីទាំងស្រុងភ្លាមៗ
    (ប្រើពេលចុចប៊ូតុង វិភាគថ្មី ក្រោយបិទជើងចំណេញ ឬពេលផ្សារបុកឡើង/ធ្លាក់ចុះខ្លាំង)
    """
    tf = str(interval or "1h").strip().lower()
    _clear_locked_plan(tf)
    with _bar_cache_lock:
        _closed_bar_cache.pop(tf, None)
    try:
        from brain.master_fusion_engine import _fusion_lock, _last_fusion_state
        with _fusion_lock:
            _last_fusion_state.pop(tf, None)
    except Exception:
        pass

    fresh = _build_full_payload_uncached(tf, True)
    if fresh is not None:
        try:
            cache.set(f"full_payload_{tf}", fresh, 4.0)
        except Exception:
            pass
    return fresh


def build_full_payload_sync(interval: str, include_extras: bool = True) -> dict | None:
    """Shared short-TTL cache (4.0s): បើកច្រើន Tab + Mobile App ព្រមគ្នាក៏ Server គណនាតែ ១ ដង"""
    if include_extras:
        return cache.get_or_fetch(
            f"full_payload_{interval}",
            4.0,
            lambda: _build_full_payload_uncached(interval, True),
        )
    return _build_full_payload_uncached(interval, False)