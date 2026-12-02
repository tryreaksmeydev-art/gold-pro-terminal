import hashlib
import threading
import time
from typing import Any

from brain import brain_service
from brain.quant_math_engine import (
    analyze_quant_math,
    compute_barrier_probability,
    solve_optimal_limit,
)
from brain.super_ai_council import super_ai_council
from .config import extras_executor, safe_float
from .cache import cache
from .feeds import (
    fetch_gold_data,
    fetch_live_quote,
    fetch_usd_news,
    fetch_order_flow,
    check_cross_source_sanity,
)
from .indicators import (
    calculate_indicators,
    get_mtf_confluence,
    get_institutional_levels,
)
from .smt_scanner import get_smt_divergence, get_mtf_scanner

_basis_lock = threading.Lock()
_last_valid_basis = 0.0

# Server-Side Smart Plan Lock Store: ចាក់សោរ Limit/SL/TP ឱ្យថេរដូចគ្នាទាំង Web UI និង Mobile API
_plan_lock = threading.Lock()
_locked_plans: dict[str, dict[str, Any]] = {}

# ពិដាន SL ស្តង់ដារតាម Timeframe (ស៊ីគ្នា ១០០% ជាមួយ brain/quant_analyzer.py)
_TF_SL_BOUNDS: dict[str, tuple[float, float]] = {
    "1m": (1.80, 4.50),
    "5m": (2.20, 7.20),
    "15m": (2.80, 10.50),
    "1h": (4.50, 13.50),
    "4h": (7.00, 20.00),
    "1d": (11.00, 32.00),
}

# ចម្ងាយអតិបរមានៃ Limit Entry (Balanced High-Fill — ស៊ីគ្នា ១០០% ជាមួយ quant_math_engine.py)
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


def _evaluate_brain_v8(payload: dict, basis: float = 0.0) -> dict:
    try:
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
            "version": "V11.0-FALLBACK",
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

    out["locked"] = True
    return out


def _get_valid_locked_plan(
    interval: str,
    side: str,
    price: float,
    max_limit_dist: float,
    now_ts: int,
) -> dict[str, Any] | None:
    """
    Smart Plan Lock Validation៖
    - បើ Limit ត្រូវបានប៉ះរួចហើយ (ever_filled=True) -> ចាក់សោររហូតដល់ប៉ះ SL ឬ TP1
    - បើ Limit មិនទាន់ប៉ះទេ -> ដោះសោរភ្លាមៗបើតម្លៃរត់ចោលហួស BE ឬហួស 1.25x max_limit_dist
      (បំបាត់បញ្ហាជាប់ Limit ចាស់ឆ្ងាយ $15 ចាំ 100-180 នាទី)
    """
    with _plan_lock:
        locked = _locked_plans.get(interval)
        if not locked:
            return None
        if locked.get("side") != side:
            return None
        if now_ts > int(locked.get("expires_ts", 0)):
            return None

        sl = _sf(locked.get("sl"), 0.0)
        tp1 = _sf(locked.get("tp1"), 0.0)
        lim = _sf(locked.get("limit_entry"), 0.0)
        be = _sf(locked.get("be"), 0.0)
        if sl <= 1000.0 or tp1 <= 1000.0 or lim <= 1000.0:
            return None

        ever_filled = bool(locked.get("ever_filled", False))

        if side == "BUY":
            if price <= sl or price >= tp1:
                return None
            if sl < price <= lim:
                locked["ever_filled"] = True
                ever_filled = True
            if not ever_filled:
                # បើតម្លៃរត់ហួស BE ឬរត់ឆ្ងាយហួស 1.25x max_limit_dist ដោយមិនបានចុះមកប៉ះ Limit -> ដោះសោរភ្លាម!
                if (be > 1000.0 and price >= be) or ((price - lim) > max_limit_dist * 1.25):
                    return None
        else:
            if price >= sl or price <= tp1:
                return None
            if lim <= price < sl:
                locked["ever_filled"] = True
                ever_filled = True
            if not ever_filled:
                if (be > 1000.0 and price <= be) or ((lim - price) > max_limit_dist * 1.25):
                    return None

        refreshed = _refresh_locked_plan_metrics(locked, price)
        _locked_plans[interval] = dict(refreshed)
        return refreshed


def _store_locked_plan(interval: str, plan: dict[str, Any]) -> None:
    with _plan_lock:
        _locked_plans[interval] = dict(plan)


def _build_precision_levels(
    out: dict,
    side: str,
    c100_plan: dict,
    v8_plan: dict,
    qmath: dict[str, Any] | None = None,
) -> dict | None:
    """
    EV-Max Optimal Limit Solver + Structural SL/TP + Server-Side Smart Plan Lock៖
    - ជ្រើសរើសចំណុច Limit ល្អបំផុតតាមគណិតវិទ្យា (P_fill * EV_net * Confluence)
    - 1H Limit <= $6.50, 4H Limit <= $10.50 (ចូលជើងបានពិត មិនបាច់ចាំ 100-180 នាទី)
    - គណនា Win Probability, EV (R), Quarter-Kelly Risk % លើលេខចុងក្រោយជាក់ស្តែង
    """
    price = _sf(out.get("bid") or out.get("price"), 0.0)
    if price <= 1000.0 or side not in ("BUY", "SELL"):
        return None

    interval = str(out.get("interval") or "15m").lower()
    is_1h = interval == "1h"
    is_4h_plus = interval in ("4h", "1d")
    is_htf = is_1h or is_4h_plus

    candles = out.get("candles") or []
    atr = max(1.2 if is_htf else 0.8, _sf(out.get("atr"), 4.5 if is_htf else 2.2))
    spread = max(0.15, _sf(out.get("spread"), 0.25))

    qm = qmath if (qmath and qmath.get("ready")) else analyze_quant_math(candles, price)
    sigma_bar = max(_sf(qm.get("sigma_bar"), atr * 0.70), 0.60)
    kf_slope = _sf(qm.get("kalman_slope"), 0.0)

    sig_mult, hard_cap = _TF_MAX_LIMIT_DIST.get(interval, (1.00, 5.50))
    max_limit_dist = min(hard_cap, max(2.00, sigma_bar * sig_mult))
    now_ts = int(time.time())

    # ១) ពិនិត្យ Smart Plan Lock មុនគេ — បើនៅមានសុពលភាព ប្រើលេខចាស់ថេរ ១០០%
    existing = _get_valid_locked_plan(interval, side, price, max_limit_dist, now_ts)
    if existing is not None:
        return existing

    # ២) ទាញយកតម្លៃទៀនបិទរួច + SMC Zones + Quant Levels
    closed_candles = candles[:-1] if len(candles) >= 3 else candles
    ref_close = _sf(closed_candles[-1].get("close"), price) if closed_candles else price
    closed_bar_ts = int(_sf(closed_candles[-1].get("time"), now_ts)) if closed_candles else now_ts

    ema20_line = out.get("ema20_line") or []
    closed_ema20 = _sf(ema20_line[-2].get("value"), 0.0) if len(ema20_line) >= 2 else _sf(out.get("ema20"), ref_close)
    if closed_ema20 <= 1000.0:
        closed_ema20 = _sf(out.get("ema20"), ref_close)

    vwap_line = out.get("vwap_line") or []
    closed_vwap = _sf(vwap_line[-2].get("value"), 0.0) if len(vwap_line) >= 2 else _sf((out.get("quant") or {}).get("vwap"), 0.0)
    poc_val = _sf((out.get("quant") or {}).get("poc"), 0.0)

    smc = out.get("smc") or {}
    inst = out.get("inst_levels") or {}
    bull_obs, bear_obs, fvg_bull, fvg_bear = _extract_smc_zones(smc)

    tf_min_sl, tf_max_sl = _TF_SL_BOUNDS.get(interval, (2.80, 10.50))
    min_sl_dist = max(tf_min_sl, atr * (0.70 if is_htf else 0.85), spread * 3.5)
    max_sl_dist = min(tf_max_sl, max(min_sl_dist * 1.75, atr * (1.35 if is_htf else 1.85)))
    if max_sl_dist < min_sl_dist:
        max_sl_dist = min_sl_dist * 1.20

    sl_buf = max(atr * (0.25 if is_1h else (0.28 if is_4h_plus else 0.22)), spread * 1.15)
    raw_sl = _sf(v8_plan.get("sl") or c100_plan.get("sl"), 0.0)

    if is_4h_plus:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr = 1.00, 2.10, 3.30, 4.60, 1.65
    elif is_1h:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr = 1.00, 2.00, 3.10, 4.30, 1.60
    else:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr = 0.90, 1.85, 2.90, 4.10, 1.45

    # ៣) ដោះស្រាយរកចំណុច Limit ល្អបំផុតតាមគណិតវិទ្យា (EV-Max Optimal Limit Solver)
    opt = solve_optimal_limit(
        side=side,
        price=price,
        interval=interval,
        candles=candles,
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

    limit_entry = round(_sf(opt.get("limit_entry"), price), 2)
    poi_type = str(opt.get("poi_type") or "KALMAN_SHALLOW_RETEST")
    zone_km = str(opt.get("zone_km") or f"Optimal Limit (${limit_entry:.2f})")
    matched_ob = opt.get("ob_ref")

    # ៤) គណនា Structural SL ផ្អែកលើ Active Swing / OB Invalidation + Sweep Buffer
    active_bars = closed_candles[-8:] if len(closed_candles) >= 8 else closed_candles
    struct_bars = closed_candles[-14:] if len(closed_candles) >= 14 else closed_candles

    active_low = min((_sf(c.get("low"), ref_close) for c in active_bars), default=ref_close - atr * 0.9)
    active_high = max((_sf(c.get("high"), ref_close) for c in active_bars), default=ref_close + atr * 0.9)
    struct_low = min((_sf(c.get("low"), ref_close) for c in struct_bars), default=active_low)
    struct_high = max((_sf(c.get("high"), ref_close) for c in struct_bars), default=active_high)

    sl_anchor_type = "ACTIVE_SWING"

    if side == "BUY":
        anchor_low = active_low
        if 1000.0 < struct_low < limit_entry and (limit_entry - struct_low) <= max_sl_dist:
            anchor_low = min(anchor_low, struct_low)
            sl_anchor_type = "STRUCTURAL_SWING"
        if matched_ob:
            ob_bot = _sf(matched_ob.get("bottom"), 0.0)
            if 1000.0 < ob_bot < limit_entry and (limit_entry - ob_bot) <= max_sl_dist:
                anchor_low = min(anchor_low, ob_bot)
                sl_anchor_type = "OB_INVALIDATION"

        sl_anchor = anchor_low - sl_buf
        if sl_anchor >= limit_entry - 0.5 and 1000.0 < raw_sl < limit_entry - 1.0 and (limit_entry - raw_sl) <= max_sl_dist:
            sl_anchor = raw_sl
            sl_anchor_type = "BRAIN_PLAN"

        sl_dist = max(min_sl_dist, min(max_sl_dist, limit_entry - sl_anchor))
        sl = round(limit_entry - sl_dist, 2)
        risk_lim = max(1.2, limit_entry - sl)

        be = round(limit_entry + risk_lim * be_mult, 2)
        tp1 = round(limit_entry + risk_lim * tp1_mult, 2)
        tp2 = round(limit_entry + risk_lim * tp2_mult, 2)
        tp3 = round(limit_entry + risk_lim * tp3_mult, 2)

        opp_targets: list[float] = []
        for b in bear_obs:
            v = _sf(b.get("bottom"), 0.0)
            if v > limit_entry + risk_lim * min_rr:
                opp_targets.append(v - 0.35)
        for f in fvg_bear:
            v = _sf(f.get("bottom"), 0.0)
            if v > limit_entry + risk_lim * min_rr:
                opp_targets.append(v - 0.30)
        for lv in (smc.get("levels") or []):
            if lv.get("kind") == "high":
                v = _sf(lv.get("price"), 0.0)
                if v > limit_entry + risk_lim * min_rr:
                    opp_targets.append(v - 0.35)
        for k in ("pdh", "asian_high"):
            v = _sf(inst.get(k), 0.0)
            if v > limit_entry + risk_lim * min_rr:
                opp_targets.append(v - 0.35)

        opp_targets = sorted(set(round(x, 2) for x in opp_targets))
        for tgt in opp_targets:
            if tgt < tp1:
                tp1 = tgt
                break
        for tgt in opp_targets:
            if tp1 + risk_lim * 0.65 < tgt < tp2:
                tp2 = tgt
                break

        if tp1 <= limit_entry + risk_lim * min_rr:
            tp1 = round(limit_entry + risk_lim * (min_rr + 0.15), 2)
        if tp2 <= tp1 + risk_lim * 0.65:
            tp2 = round(tp1 + risk_lim * 1.05, 2)
        if tp3 <= tp2 + risk_lim * 0.75:
            tp3 = round(tp2 + risk_lim * 1.20, 2)
        if be >= tp1 - 0.35:
            be = round((limit_entry + tp1) / 2.0, 2)
    else:
        anchor_high = active_high
        if struct_high > limit_entry and (struct_high - limit_entry) <= max_sl_dist:
            anchor_high = max(anchor_high, struct_high)
            sl_anchor_type = "STRUCTURAL_SWING"
        if matched_ob:
            ob_top = _sf(matched_ob.get("top"), 0.0)
            if ob_top > limit_entry and (ob_top - limit_entry) <= max_sl_dist:
                anchor_high = max(anchor_high, ob_top)
                sl_anchor_type = "OB_INVALIDATION"

        sl_anchor = anchor_high + sl_buf
        if sl_anchor <= limit_entry + 0.5 and raw_sl > limit_entry + 1.0 and (raw_sl - limit_entry) <= max_sl_dist:
            sl_anchor = raw_sl
            sl_anchor_type = "BRAIN_PLAN"

        sl_dist = max(min_sl_dist, min(max_sl_dist, sl_anchor - limit_entry))
        sl = round(limit_entry + sl_dist, 2)
        risk_lim = max(1.2, sl - limit_entry)

        be = round(limit_entry - risk_lim * be_mult, 2)
        tp1 = round(limit_entry - risk_lim * tp1_mult, 2)
        tp2 = round(limit_entry - risk_lim * tp2_mult, 2)
        tp3 = round(limit_entry - risk_lim * tp3_mult, 2)

        opp_targets = []
        for b in bull_obs:
            v = _sf(b.get("top"), 0.0)
            if 1000.0 < v < limit_entry - risk_lim * min_rr:
                opp_targets.append(v + 0.35)
        for f in fvg_bull:
            v = _sf(f.get("top"), 0.0)
            if 1000.0 < v < limit_entry - risk_lim * min_rr:
                opp_targets.append(v + 0.30)
        for lv in (smc.get("levels") or []):
            if lv.get("kind") == "low":
                v = _sf(lv.get("price"), 0.0)
                if 1000.0 < v < limit_entry - risk_lim * min_rr:
                    opp_targets.append(v + 0.35)
        for k in ("pdl", "asian_low"):
            v = _sf(inst.get(k), 0.0)
            if 1000.0 < v < limit_entry - risk_lim * min_rr:
                opp_targets.append(v + 0.35)

        opp_targets = sorted(set(round(x, 2) for x in opp_targets), reverse=True)
        for tgt in opp_targets:
            if tgt > tp1:
                tp1 = tgt
                break
        for tgt in opp_targets:
            if tp2 < tgt < tp1 - risk_lim * 0.65:
                tp2 = tgt
                break

        if tp1 >= limit_entry - risk_lim * min_rr:
            tp1 = round(limit_entry - risk_lim * (min_rr + 0.15), 2)
        if tp2 >= tp1 - risk_lim * 0.65:
            tp2 = round(tp1 - risk_lim * 1.05, 2)
        if tp3 >= tp2 - risk_lim * 0.75:
            tp3 = round(tp2 - risk_lim * 1.20, 2)
        if be <= tp1 + 0.35:
            be = round((limit_entry + tp1) / 2.0, 2)

    # ៥) គណនា Exact Barrier Win Probability, Expected Value (EV) & Quarter-Kelly លើលេខចុងក្រោយ
    exact_barrier = compute_barrier_probability(
        side=side,
        entry=limit_entry,
        sl=sl,
        tp1=tp1,
        drift_per_bar=kf_slope,
        sigma_per_bar=sigma_bar,
        spread=spread,
    )

    rr_limit = round(abs(tp1 - limit_entry) / max(0.5, risk_lim), 2)
    ttl_sec = _TF_PLAN_TTL_SEC.get(interval, 2400)
    raw_pid = f"{interval}|{side}|{closed_bar_ts}|{limit_entry:.2f}|{sl:.2f}|{tp1:.2f}"
    plan_id = hashlib.sha1(raw_pid.encode("utf-8")).hexdigest()[:8].upper()

    fill_pct = float(opt.get("fill_prob_pct", 60.0))
    ev_r = float(exact_barrier["ev_r"])
    win_pct = float(exact_barrier["win_prob_pct"])
    zone_enriched = f"{zone_km} | Fill {fill_pct:.0f}% | EV {ev_r:+.2f}R"

    new_plan = {
        "plan_id": plan_id,
        "locked": True,
        "ever_filled": False,
        "locked_at_ts": now_ts,
        "expires_ts": now_ts + ttl_sec,
        "lock_bar_time": closed_bar_ts,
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
        "confluence_count": int(opt.get("confluence_count", 1)),
        "fill_prob_pct": fill_pct,
        "win_prob_pct": win_pct,
        "ev_r": ev_r,
        "kelly_risk_pct": float(exact_barrier["kelly_risk_pct"]),
        "edge_grade": str(exact_barrier["edge_grade"]),
        "hurst": float(qm.get("hurst", 0.50)),
        "kalman_price": float(qm.get("kalman_price", price)),
        "kalman_zscore": float(qm.get("kalman_zscore", 0.0)),
    }
    _store_locked_plan(interval, new_plan)
    return _refresh_locked_plan_metrics(new_plan, price)


def _attach_100_brains_fusion(out: dict) -> dict:
    """
    បញ្ចូលខួរក្បាល 100 Micro-Brains + Quantitative Math Engine (Kalman/Hurst/EV-Max Limit)៖
    - ការពារកំពូល/បាត (Anti-Chase VETO) & Red News VETO
    - ផ្តល់លេខ Market + Optimal Limit + SL + BE + TP1/TP2/TP3 ដែលបានចាក់សោរថេរ ១០០%
    """
    brain = dict(out.get("brain") or {})
    try:
        from .reaksmey_desk import _build_100_brains

        flow = out.get("order_flow") or {}
        bid_pct = int(round(_sf(flow.get("buy_pct"), 50.0)))
        ask_pct = int(round(_sf(flow.get("sell_pct"), 50.0)))
        tf1 = str(out.get("interval") or "15m")
        price_now = _sf(out.get("bid") or out.get("price"), 0.0)
        qmath = analyze_quant_math(out.get("candles") or [], price_now)
        brain["quant_math"] = qmath

        c100 = _build_100_brains(out, None, bid_pct, ask_pct, tf1)
        m100 = c100.get("matrix100") or {}
        dec100 = c100.get("decision") or {}
        prep100 = c100.get("prepare") or {}
        vetoes = c100.get("vetoes") or []

        pass_100 = int(_sf(m100.get("pass_count"), c100.get("confluence_pct") or 0))
        veto_100 = int(_sf(m100.get("veto_count"), len(vetoes)))
        stage_100 = str(c100.get("stage") or "WATCH").upper()
        side_100 = str(c100.get("target_side") or "NONE").upper()

        v8_can = bool(brain.get("can_trade"))
        v8_side = str(brain.get("side") or "NONE").upper()
        v8_danger = bool(brain.get("is_danger")) or str(brain.get("status") or "").upper() == "BLOCKED"
        v8_conf = int(_sf(brain.get("confidence_score"), 45))

        plan_side = (
            v8_side if (v8_can and v8_side in ("BUY", "SELL"))
            else (side_100 if side_100 in ("BUY", "SELL") else v8_side)
        )
        precision = _build_precision_levels(
            out,
            plan_side,
            c100.get("plan") or {},
            brain.get("plan") or brain.get("preview_plan") or out.get("setup") or {},
            qmath=qmath,
        )

        brain["brains100"] = {
            "pass_count": pass_100,
            "veto_count": veto_100,
            "verdict": c100.get("verdict", "WAIT"),
            "stage": stage_100,
            "side": side_100,
            "grade": c100.get("grade", "WAIT"),
            "action_code": dec100.get("action_code", "WAIT"),
            "regime_label": dec100.get("regime_label", "NEUTRAL"),
            "chase_guard_km": m100.get("chase_guard_km", "SAFE ZONE"),
            "headline_km": dec100.get("headline_km", ""),
            "summary_km": dec100.get("summary_km", ""),
            "why_km": (prep100.get("why_km") or [])[:3],
            "vetoes": [{"id": v.get("id", "VETO"), "msg": v.get("msg", "")} for v in vetoes[:3]],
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

        if precision:
            brain["precision_plan"] = precision
            brain["preview_plan"] = dict(precision)

        reasons = list(brain.get("reasons") or [])

        if vetoes:
            brain["can_trade"] = False
            brain["is_danger"] = True
            brain["status"] = "BLOCKED"
            brain["grade"] = "VETO"
            brain["icon"] = "shield-alert"
            v_msg = f"[VETO] 100 Brains ({vetoes[0].get('id')}): {vetoes[0].get('msg')}"
            if not reasons or reasons[0] != v_msg:
                reasons.insert(0, v_msg)
            brain["reasons"] = reasons[:4]

        elif v8_can and not v8_danger and v8_side in ("BUY", "SELL") and side_100 == v8_side and pass_100 >= 58:
            fused_conf = min(98, max(v8_conf, pass_100) + (8 if pass_100 >= 66 else 4))
            brain["confidence_score"] = fused_conf
            brain["grade"] = "A++" if (pass_100 >= 68 and fused_conf >= 80) else "A+"
            brain["icon"] = "check-circle"
            if precision:
                brain["plan"] = dict(precision)
            sync_msg = f"[SYNC] 100 Brains ({pass_100}/100) + Quant Math (H={qmath.get('hurst', 0.5):.2f}) ស្របទិស {v8_side}"
            reasons.insert(0, sync_msg)
            brain["reasons"] = reasons[:4]

        elif (
            not v8_danger
            and not v8_can
            and stage_100 in ("BUY", "SELL")
            and pass_100 >= 64
            and precision is not None
            and precision["rr_limit"] >= 1.50
            and precision.get("ev_r", 0.0) > 0.0
        ):
            brain["can_trade"] = True
            brain["status"] = "READY"
            brain["side"] = stage_100
            brain["grade"] = "A+" if pass_100 >= 74 else "A"
            brain["confidence_score"] = pass_100
            brain["icon"] = "layers"
            brain["plan"] = dict(precision)
            brain["action_km"] = dec100.get("headline_km") or f"100 Brains អនុម័ត {stage_100} ({pass_100}/100)"
            why_100 = (prep100.get("why_km") or [])[:2]
            brain["reasons"] = [
                f"[100B+MATH] {stage_100} ({pass_100}/100 | Fill {precision['fill_prob_pct']:.0f}% | EV {precision['ev_r']:+.2f}R)",
                *why_100,
            ][:4]

        elif v8_can and side_100 in ("BUY", "SELL") and side_100 != v8_side and pass_100 >= 62:
            brain["can_trade"] = False
            brain["status"] = "WAIT"
            brain["grade"] = "WAIT"
            brain["icon"] = "clock"
            brain["reasons"] = [
                f"[WAIT] V8 ({v8_side}) ផ្ទុយ 100 Brains ({side_100} {pass_100}/100) — រង់ចាំស្របទិសគ្នាសិន",
                *reasons[:2],
            ]

        else:
            if precision and not brain.get("preview_plan"):
                brain["preview_plan"] = dict(precision)
            if pass_100 > 0:
                brain["confidence_score"] = int(round((v8_conf * 0.5) + (pass_100 * 0.5)))

    except Exception as e:
        print(f"[100_BRAINS_FUSION] fallback: {e}")

    out["brain"] = brain
    return out


def attach_extras_sync(payload: dict, gold_df=None) -> dict:
    out = dict(payload)
    basis = float(out.get("basis_offset") or 0.0)
    price = float(out.get("price") or 0.0)
    interval = str(out.get("interval") or "15m")

    f_mtf = extras_executor.submit(get_mtf_confluence)
    f_news = extras_executor.submit(fetch_usd_news)
    f_inst = extras_executor.submit(get_institutional_levels, basis)
    f_flow = extras_executor.submit(fetch_order_flow)
    f_san = extras_executor.submit(check_cross_source_sanity, price, basis)
    f_smt = extras_executor.submit(get_smt_divergence, gold_df, interval)
    f_scan = extras_executor.submit(get_mtf_scanner)

    def _safe_res(fut, default):
        try:
            return fut.result(timeout=8.5)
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
    out["brain"] = _evaluate_brain_v8(out, basis=basis)

    # ១) បញ្ចូលខួរក្បាល 100 Micro-Brains + EV-Max Optimal Limit + Smart Plan Lock
    out = _attach_100_brains_fusion(out)

    # ២) រត់ Super-AI Council (8 អង្គភាព: Macro + News + Timing + Expert + Watchdog + Final Auditor)
    try:
        out = super_ai_council.evaluate_and_verify(out)
    except Exception as e:
        print(f"[SUPER_COUNCIL] fallback: {e}")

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


def build_full_payload_sync(interval: str, include_extras: bool = True) -> dict | None:
    """Shared short-TTL cache: បើកច្រើន Tab ព្រមគ្នាក៏ Server គណនាតែ ១ ដង"""
    if include_extras:
        return cache.get_or_fetch(
            f"full_payload_{interval}",
            3.5,
            lambda: _build_full_payload_uncached(interval, True),
        )
    return _build_full_payload_uncached(interval, False)