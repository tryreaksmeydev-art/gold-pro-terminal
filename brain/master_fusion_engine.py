"""
TRI PISAL — UNIFIED MASTER FUSION ENGINE (V6 — M5 SNIPER + TRENDLINE POI + NEWS CATALYST)
Upgrades in V6:
1. M5 Pro Sniper Mode (`interval == "5m"`):
   - Uses 1H/4H as macro bias + M5 Dynamic Trendline Touch / Bull-Bear FVG as precision entry trigger.
   - Prevents false "គ្មាន OB/FVG ជិត" when price is sitting right on a valid M5 FVG or Rising Trendline.
2. High-Impact News Catalyst Intelligence:
   - Blocks entries during Pre-News/Release danger windows (USD News Shield).
   - Boosts high-conviction setups aligned with major global gold news catalysts (Fed/War/Yields)
     and warns/penalizes entries fighting strong opposing news momentum.
3. Retains V5 PO3 Midnight Open, Fixed ADR Fuel Tank, $00/$50 SL Shield & MT5 Limit Guard.
"""

import threading
import time
from typing import Any

from .utils import safe_float

_fusion_lock = threading.Lock()
_last_fusion_state: dict[str, dict[str, Any]] = {}


def _norm_side(val: Any) -> str:
    s = str(val or "").strip().upper()
    if "BUY" in s or "BULL" in s or s == "UP":
        return "BUY"
    if "SELL" in s or "BEAR" in s or s == "DOWN":
        return "SELL"
    return "NONE"


def _extract_council_summary(council: dict[str, Any] | None) -> dict[str, Any]:
    c = council if isinstance(council, dict) else {}
    if not c:
        return {
            "ready": False,
            "side": "NONE",
            "score": 0,
            "auditor_ok": True,
            "auditor_text": "SYNC",
            "doctor_ok": True,
            "doctor_score": 100,
            "macro_score": 50,
            "macro_side": "NONE",
            "news_bias": "NONE",
            "news_score": 50,
            "news_war": "NORMAL",
            "units_pass": 0,
            "units_total": 8,
            "macro_line_km": "",
        }

    fusion = c.get("fusion") if isinstance(c.get("fusion"), dict) else {}
    raw_side = (
        c.get("locked_side")
        or c.get("side")
        or fusion.get("side")
        or c.get("verdict")
        or fusion.get("verdict")
        or "NONE"
    )
    c_side = _norm_side(raw_side)
    c_score = int(round(safe_float(
        c.get("confidence")
        or c.get("score")
        or fusion.get("score")
        or fusion.get("confidence")
        or 0,
        0.0,
    )))

    auditor = c.get("auditor") if isinstance(c.get("auditor"), dict) else {}
    aud_status = str(auditor.get("status") or "OK").upper()
    aud_passed = int(safe_float(auditor.get("passed"), 5))
    aud_total = int(safe_float(auditor.get("total"), 5))
    auditor_ok = (
        aud_status not in ("FAIL", "ERROR", "BLOCKED", "REJECTED")
        and (aud_total == 0 or aud_passed >= max(1, aud_total - 1))
    )

    doctor = c.get("doctor") if isinstance(c.get("doctor"), dict) else {}
    doc_status = str(doctor.get("status") or "OK").upper()
    doc_score = int(round(safe_float(doctor.get("score"), 100.0)))
    doctor_ok = doc_status not in ("ERROR", "CRITICAL", "FAIL") and doc_score >= 65

    news_obj = c.get("news") if isinstance(c.get("news"), dict) else {}
    news_bias = _norm_side(news_obj.get("bias"))
    news_score = int(round(safe_float(news_obj.get("score"), 50.0)))
    news_war = str(news_obj.get("war_risk") or "NORMAL").upper()

    units = c.get("units") or c.get("agents") or []
    units_pass = 0
    macro_score = 50
    if isinstance(units, list) and units:
        for u in units:
            if not isinstance(u, dict):
                continue
            sc = safe_float(u.get("score") or u.get("confidence"), 0.0)
            uid = str(u.get("id") or u.get("name") or "").upper()
            if "MACRO" in uid and sc > 0:
                macro_score = int(round(sc))
            if sc >= 60.0 or str(u.get("status") or "").upper() in ("OK", "PASS", "VERIFIED"):
                units_pass += 1
        units_total = max(len(units), 8)
    else:
        units_total = 8
        units_pass = 6 if c_score >= 70 else (4 if c_score >= 55 else 2)

    macro_obj = c.get("macro") if isinstance(c.get("macro"), dict) else {}
    macro_side = _norm_side(macro_obj.get("gold_bias") or macro_obj.get("bias") or macro_obj.get("signal"))
    dxy_raw = macro_obj.get("DXY") if isinstance(macro_obj.get("DXY"), dict) else {}
    us10y_raw = macro_obj.get("US10Y") if isinstance(macro_obj.get("US10Y"), dict) else {}
    dxy_v = safe_float(macro_obj.get("dxy") or dxy_raw.get("price"), 0.0)
    us10y_v = safe_float(macro_obj.get("us10y") or us10y_raw.get("price"), 0.0)

    macro_line = ""
    if dxy_v > 0 and us10y_v > 0:
        macro_line = f"DXY {dxy_v:.2f} | US10Y {us10y_v:.2f}%"
    elif macro_side in ("BUY", "SELL"):
        macro_line = f"Macro {macro_side}"

    return {
        "ready": c_score > 0 or c_side in ("BUY", "SELL"),
        "side": c_side,
        "score": max(0, min(100, c_score)),
        "auditor_ok": auditor_ok,
        "auditor_text": f"{aud_passed}/{aud_total} PASS" if auditor_ok else "AUDIT FAIL",
        "doctor_ok": doctor_ok,
        "doctor_score": doc_score,
        "macro_score": macro_score,
        "macro_side": macro_side,
        "news_bias": news_bias,
        "news_score": news_score,
        "news_war": news_war,
        "units_pass": units_pass,
        "units_total": units_total,
        "macro_line_km": macro_line,
    }


def _evaluate_mtf_smt_flow(
    out: dict[str, Any],
    plan_side: str,
    interval: str,
) -> dict[str, Any]:
    mtf = out.get("mtf") or {}
    tfs = {
        str(t.get("label") or "").upper(): _norm_side(t.get("bias"))
        for t in (mtf.get("timeframes") or [])
        if isinstance(t, dict)
    }
    b1h = tfs.get("1H", "NONE")
    b4h = tfs.get("4H", "NONE")
    b1d = tfs.get("1D", "NONE")

    # ពិនិត្យបន្ថែមពី tf_scanner.htf_bias ដើម្បីឱ្យ M5 ដឹងទិស 1H/4H ពិតប្រាកដ
    scan_htf = _norm_side((out.get("tf_scanner") or {}).get("htf_bias"))
    htf_aligned = bool(
        plan_side in ("BUY", "SELL")
        and (b1h == plan_side or b4h == plan_side or scan_htf == plan_side)
    )

    opp = "SELL" if plan_side == "BUY" else ("BUY" if plan_side == "SELL" else "NONE")
    mtf_score = 55
    mtf_hard_against = False

    if plan_side in ("BUY", "SELL"):
        if b4h == plan_side and (b1d == plan_side or b1h == plan_side):
            mtf_score = 92
        elif b1h == plan_side or b4h == plan_side or b1d == plan_side or scan_htf == plan_side:
            mtf_score = 78
        elif b4h == opp and b1d == opp:
            mtf_score = 15
            mtf_hard_against = interval in ("5m", "15m", "1h")
        elif (interval == "5m" and b1h == opp and b4h == opp):
            mtf_score = 18
            mtf_hard_against = True
        elif (interval == "4h" and b1d == opp) or (interval == "1h" and b4h == opp):
            mtf_score = 35

    smt = out.get("smt") or {}
    smt_side = _norm_side(smt.get("signal"))
    smt_strength = int(safe_float(smt.get("strength"), 0))
    smt_adj = 0
    smt_trap = False
    smt_note = ""
    if plan_side in ("BUY", "SELL") and smt_side in ("BUY", "SELL"):
        if smt_side == plan_side:
            smt_adj = 6 if smt_strength >= 2 else 4
            smt_note = f"SMT XAU/XAG គាំទ្រ {plan_side}"
        else:
            smt_adj = -10 if smt_strength >= 2 else -6
            smt_trap = smt_strength >= 2
            smt_note = f"ប្រយ័ត្ន SMT XAU/XAG បញ្ច្រាស ({smt_side})"

    flow = out.get("order_flow") or {}
    buy_pct = safe_float(flow.get("buy_pct"), 50.0)
    sell_pct = safe_float(flow.get("sell_pct"), 50.0)
    flow_adj = 0
    if plan_side == "BUY":
        if buy_pct >= 58.0:
            flow_adj = 4
        elif sell_pct >= 66.0:
            flow_adj = -4
    elif plan_side == "SELL":
        if sell_pct >= 58.0:
            flow_adj = 4
        elif buy_pct >= 66.0:
            flow_adj = -4

    return {
        "mtf_score": mtf_score,
        "mtf_hard_against": mtf_hard_against,
        "htf_aligned": htf_aligned,
        "b1h": b1h,
        "b4h": b4h,
        "b1d": b1d,
        "smt_adj": smt_adj,
        "smt_trap": smt_trap,
        "smt_note": smt_note,
        "flow_adj": flow_adj,
    }


def _sanitize_in_zone_plan(
    plan: dict[str, Any],
    plan_side: str,
    price: float,
    spread: float,
) -> tuple[dict[str, Any], bool, float, bool]:
    p = dict(plan)
    if not p or plan_side not in ("BUY", "SELL") or price <= 1000.0:
        return p, False, 0.0, False

    sl = safe_float(p.get("sl"), 0.0)
    tp1 = safe_float(p.get("tp1"), 0.0)
    lim = safe_float(p.get("limit_entry"), 0.0)
    if sl <= 1000.0 or tp1 <= 1000.0 or lim <= 1000.0:
        return p, False, 0.0, False

    # ១) $00 / $50 Round-Number SL Shield
    sl_nudged = False
    psych_sl = round(sl / 50.0) * 50.0
    if abs(sl - psych_sl) <= 1.80:
        if plan_side == "BUY":
            new_sl = round(psych_sl - 2.15, 2)
            if new_sl < sl and (lim - new_sl) <= 16.0:
                sl = new_sl
                p["sl"] = sl
                sl_nudged = True
        else:
            new_sl = round(psych_sl + 2.15, 2)
            if new_sl > sl and (new_sl - lim) <= 16.0:
                sl = new_sl
                p["sl"] = sl
                sl_nudged = True

    min_gap = max(spread * 1.4, 0.45)
    in_poi_discount = False
    rr_mkt = safe_float(p.get("rr_market"), 0.0)

    if plan_side == "BUY":
        if sl < price <= lim:
            in_poi_discount = True
            risk_m = max(0.80, price - sl)
            rr_mkt = round((tp1 - price) / risk_m, 2) if tp1 > price else 0.0
            p["rr_market"] = rr_mkt
            p["limit_status"] = "FILLED_ACTIVE"

        if lim >= (price - min_gap):
            deep_fvg = safe_float(p.get("deep_fvg_px"), 0.0)
            if 1000.0 < deep_fvg <= (price - min_gap) and (price - deep_fvg) <= 10.0:
                new_lim = round(deep_fvg + 0.25, 2)
            elif (price - sl) >= (min_gap + 1.10):
                new_lim = round(max(sl + 0.90, price - max(spread * 2.2, 1.15)), 2)
            else:
                new_lim = round(price - min_gap, 2)

            p["limit_entry"] = new_lim
            p["entry"] = new_lim
            lim = new_lim
            p["limit_distance_usd"] = round(abs(price - new_lim), 2)
            if in_poi_discount:
                p["zone_km"] = f"ក្នុងតំបន់ POI (Market R:R {rr_mkt:.1f}:1 | Discount Limit ${new_lim:.2f})"

        if lim > sl + 0.50 and tp1 > lim:
            risk_l = lim - sl
            p["rr_limit"] = round((tp1 - lim) / risk_l, 2)
            p["sl_pips"] = int(round(risk_l * 10))
            p["be"] = round(min(lim + risk_l * 0.95, (lim + tp1) * 0.52), 2)
            p["be_trigger"] = p["be"]
    else:
        if lim <= price < sl:
            in_poi_discount = True
            risk_m = max(0.80, sl - price)
            rr_mkt = round((price - tp1) / risk_m, 2) if price > tp1 else 0.0
            p["rr_market"] = rr_mkt
            p["limit_status"] = "FILLED_ACTIVE"

        if lim <= (price + min_gap):
            deep_fvg = safe_float(p.get("deep_fvg_px"), 0.0)
            if deep_fvg >= (price + min_gap) and (deep_fvg - price) <= 10.0:
                new_lim = round(deep_fvg - 0.25, 2)
            elif (sl - price) >= (min_gap + 1.10):
                new_lim = round(min(sl - 0.90, price + max(spread * 2.2, 1.15)), 2)
            else:
                new_lim = round(price + min_gap, 2)

            p["limit_entry"] = new_lim
            p["entry"] = new_lim
            lim = new_lim
            p["limit_distance_usd"] = round(abs(new_lim - price), 2)
            if in_poi_discount:
                p["zone_km"] = f"ក្នុងតំបន់ POI (Market R:R {rr_mkt:.1f}:1 | Premium Limit ${new_lim:.2f})"

        if sl > lim + 0.50 and lim > tp1:
            risk_l = sl - lim
            p["rr_limit"] = round((lim - tp1) / risk_l, 2)
            p["sl_pips"] = int(round(risk_l * 10))
            p["be"] = round(max(lim - risk_l * 0.95, (lim + tp1) * 0.48), 2)
            p["be_trigger"] = p["be"]

    return p, in_poi_discount, rr_mkt, sl_nudged


def _check_hysteresis_active(interval: str, plan_id: str | None, side: str) -> bool:
    if not plan_id or side not in ("BUY", "SELL"):
        return False
    now_ts = int(time.time())
    with _fusion_lock:
        prev = _last_fusion_state.get(interval)
        if not prev:
            return False
        return (
            prev.get("plan_id") == plan_id
            and prev.get("side") == side
            and prev.get("can_trade") is True
            and (now_ts - int(prev.get("ts", 0))) <= 5400
        )


def _save_hysteresis(interval: str, plan_id: str | None, side: str, can_trade: bool, score: int) -> None:
    with _fusion_lock:
        _last_fusion_state[interval] = {
            "plan_id": plan_id,
            "side": side,
            "can_trade": can_trade,
            "score": score,
            "ts": int(time.time()),
        }


def _build_institutional_alert_card(
    interval: str,
    exec_mode: str,
    plan_side: str,
    grade: str,
    master_score: int,
    agreement_pct: int,
    plan: dict[str, Any],
    ict: dict[str, Any],
    po3: dict[str, Any],
    council: dict[str, Any],
    inter: dict[str, Any],
    sess: dict[str, Any],
    news_sh: dict[str, Any],
) -> dict[str, Any]:
    can_trade = exec_mode in ("LIMIT_ONLY", "MARKET_OR_LIMIT")
    min_alert_sc = 64 if interval == "5m" else 68
    should_alert = bool(can_trade and master_score >= min_alert_sc and plan_side in ("BUY", "SELL") and plan.get("limit_entry"))

    plan_id = plan.get("plan_id") or "NOID"
    lim = safe_float(plan.get("limit_entry"), 0.0)
    mkt = safe_float(plan.get("market_entry"), lim)
    sl = safe_float(plan.get("sl"), 0.0)
    tp1 = safe_float(plan.get("tp1"), 0.0)
    rr = safe_float(plan.get("rr_market") if exec_mode == "MARKET_OR_LIMIT" else plan.get("rr_limit"), 0.0)

    is_mkt = exec_mode == "MARKET_OR_LIMIT"
    entry_disp = mkt if is_mkt else lim
    mode_lbl = f"{plan_side} ឥឡូវ" if is_mkt else f"{plan_side} LIMIT"

    badges: list[str] = []
    if ict.get("ready") and ict.get("bias") == plan_side:
        badges.extend(list(ict.get("checklist") or [])[:4])
    if council.get("auditor_ok"):
        badges.append(f"AUD {council.get('auditor_text', 'OK')}")
    badges.append("80% TP1" if po3.get("adr_state") == "EXHAUSTED" else "50% TP1 + BE")

    mag_state = str(ict.get("magnet_state") or "NONE")
    magnet_km = (
        "ប៉ះបន្ទាត់ទ្រេត + FVG (SNIPER)" if ict.get("trendline_touch")
        else ("មេដែក FVG កំពុងរុញចេញ (PUSH)" if mag_state == "MAGNET_PUSH"
              else ("តម្លៃក្នុងប្រអប់ FVG (IN ZONE)" if mag_state == "IN_FVG_ZONE"
                    else ("មេដែក FVG កំពុងទាញថយ (PULL)" if mag_state == "MAGNET_PULL" else "")))
    )

    dol = ict.get("dol_target") or plan.get("dol_target_px")
    dol_km = f"គោលដៅសាច់ប្រាក់ {'EQH/WeakH' if plan_side == 'BUY' else 'EQL/WeakL'}: ${float(dol):.2f}" if dol else ""
    macro_km = council.get("macro_line_km") or inter.get("summary_km") or ""
    sess_km = sess.get("name_km") or ""

    return {
        "should_alert": should_alert,
        "fingerprint": f"{interval}|{plan_side}|{plan_id}|{exec_mode}",
        "tf": interval.upper(),
        "side": plan_side,
        "exec_mode": exec_mode,
        "grade": grade,
        "score": master_score,
        "agreement_pct": agreement_pct,
        "title_km": f"{interval.upper()} {grade} • {mode_lbl} @ ${entry_disp:.2f} ({master_score}%)",
        "setup_badge": str(ict.get("setup_badge") or plan.get("poi_type") or "SMC POI"),
        "badges": badges[:5],
        "levels_line": f"E: ${entry_disp:.2f} | SL: ${sl:.2f} | TP1: ${tp1:.2f} (R:R {rr:.1f}:1)",
        "magnet_km": magnet_km,
        "dol_km": dol_km,
        "macro_km": macro_km,
        "session_km": sess_km,
        "news_caution": bool(news_sh.get("caution")),
    }


def apply_master_fusion(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload)
    brain = dict(out.get("brain") or {})
    deck = dict(out.get("session_deck") or {})
    b100 = brain.get("brains100") or {}
    raw_plan = brain.get("precision_plan") or brain.get("plan") or brain.get("preview_plan") or {}
    struct = out.get("chart_structure") or brain.get("chart_structure") or {}
    ict = out.get("ict_smc") or brain.get("ict_smc") or {}
    po3 = ict.get("po3") if isinstance(ict.get("po3"), dict) else {}
    news_sh = out.get("news_shield") or brain.get("news_shield") or {}
    two_stage = out.get("two_stage") or brain.get("two_stage") or {}
    inter = out.get("intermarket_1h") or brain.get("intermarket_1h") or {}
    sanity = out.get("sanity") or {}
    qmath = brain.get("quant_math") or {}
    cb = (out.get("shadow_audit") or {}).get("circuit_breaker") or deck.get("circuit_breaker") or {}
    sess = deck.get("session") or {}

    interval = str(out.get("interval") or "1h").lower()
    is_m5 = interval == "5m"
    is_htf = interval in ("1h", "4h", "1d")
    is_4h_plus = interval in ("4h", "1d")
    price = safe_float(out.get("bid") or out.get("price"), 0.0)
    spread = max(0.15, safe_float(out.get("spread"), 0.25))

    council = _extract_council_summary(out.get("ai_council"))

    p100 = int(safe_float(b100.get("pass_count"), 50))
    side_100 = _norm_side(b100.get("side"))
    v8_score = int(safe_float(brain.get("confidence_score"), 50))
    side_v8 = _norm_side(brain.get("side"))
    plan_side = _norm_side(raw_plan.get("side") or deck.get("side") or side_100 or council["side"])

    # ១) MT5 Limit Geometry Guard + $00/$50 Round-Number SL Shield
    plan, in_poi_discount, rr_mkt, sl_nudged = _sanitize_in_zone_plan(raw_plan, plan_side, price, spread)

    extra = _evaluate_mtf_smt_flow(out, plan_side, interval)

    # ២) ដោះសោរ M5 Dynamic Trendline / FVG POI (ជួសជុលបញ្ហា M5 ថា «គ្មាន OB/FVG ជិត» ពេលតម្លៃកំពុងប៉ះ Trendline/FVG!)
    ict_aligned = bool(ict.get("ready") and ict.get("bias") == plan_side)
    tl_touch = bool(ict_aligned and ict.get("trendline_touch"))
    if is_m5 and not plan.get("valid_poi") and ict_aligned and (tl_touch or ict.get("has_fvg") or ict.get("has_valid_ob")):
        if safe_float(ict.get("dist_usd"), 99.0) <= 5.5 and safe_float(plan.get("rr_limit"), 0.0) >= 1.45:
            plan["valid_poi"] = True
            plan["struct_block_km"] = ""
            plan["poi_type"] = str(ict.get("setup_badge") or "M5_TRENDLINE_FVG")
            plan["zone_km"] = f"M5 Sniper {plan['poi_type']} (${safe_float(plan.get('limit_entry'), price):.2f})"

    # ៣) Structure + Intermarket Macro + Dealing Range Zone
    struct_score = 52
    range_pos = safe_float(struct.get("range_pos_pct"), 50.0)
    deep_chase_zone = False

    if struct.get("ready") and plan_side in ("BUY", "SELL"):
        if struct.get("allowed_side") == plan_side:
            struct_score = 84
        elif struct.get("blocked_side") == plan_side:
            struct_score = 12
        else:
            struct_score = 58

        if plan_side == "BUY":
            if range_pos <= 40.0 or in_poi_discount or tl_touch:
                struct_score = min(100, struct_score + 12)
            elif range_pos >= 82.0:
                struct_score = max(10, struct_score - 16)
                deep_chase_zone = True
        else:
            if range_pos >= 60.0 or in_poi_discount or tl_touch:
                struct_score = min(100, struct_score + 12)
            elif range_pos <= 18.0:
                struct_score = max(10, struct_score - 16)
                deep_chase_zone = True

    if inter.get("ready") and inter.get("gold_bias"):
        gb = str(inter["gold_bias"]).upper()
        if (plan_side == "BUY" and "BULL" in gb) or (plan_side == "SELL" and "BEAR" in gb):
            struct_score = min(100, struct_score + 10)
        elif inter.get("hard_block_side") == plan_side:
            struct_score = 8

    # ៤) Quant Edge + ICT/SMC + Trendline + PO3 + News Catalyst Intelligence
    valid_poi = bool(plan.get("valid_poi", False))
    path_clear = bool(plan.get("path_clear", False))
    rr_lim = safe_float(plan.get("rr_limit"), 0.0)
    ev_r = safe_float(plan.get("ev_r"), 0.0)
    fill_prob = safe_float(plan.get("fill_prob_pct"), 0.0)
    conf_cnt = int(safe_float(plan.get("confluence_count"), 0))
    hurst = safe_float(plan.get("hurst") or qmath.get("hurst"), 0.50)

    ict_opposing_ob = bool(
        ict.get("ready")
        and ict.get("bias") in ("BUY", "SELL")
        and plan_side in ("BUY", "SELL")
        and ict.get("bias") != plan_side
        and (ict.get("has_valid_ob") or ict.get("has_breaker"))
        and safe_float(ict.get("dist_usd"), 99.0) <= 6.5
    )
    ict_adj = min(10, int(round(safe_float(ict.get("score_bonus"), 0) * 0.72))) if ict_aligned else (-5 if ict_opposing_ob else 0)

    # កម្លាំងព័ត៌មានធំពិភពលោក (News Catalyst Alignment: Fed / War / US Yields)
    news_adj = 0
    news_catalyst_km = ""
    if plan_side in ("BUY", "SELL") and council["news_bias"] in ("BUY", "SELL"):
        if council["news_bias"] == plan_side and council["news_score"] >= 68:
            news_adj = 5 if council["news_score"] >= 76 else 3
            news_catalyst_km = f"ព័ត៌មានធំគាំទ្រ {plan_side} ({council['news_score']}%)"
        elif council["news_bias"] != plan_side and council["news_score"] >= 75:
            news_adj = -6
            news_catalyst_km = f"ប្រយ័ត្នព័ត៌មានធំផ្ទុយទិស ({council['news_bias']} {council['news_score']}%)"

    po3_phase = str(po3.get("po3_phase") or "NEUTRAL")
    adr_state = str(po3.get("adr_state") or "FRESH_FUEL")
    po3_adj = 3 if po3_phase in ("JUDAS_DISCOUNT", "JUDAS_PREMIUM") else (-2 if po3_phase == "LATE_DISTRIBUTION" else 0)
    if adr_state == "EXHAUSTED":
        po3_adj -= 2

    quant_score = 50
    if valid_poi and path_clear:
        quant_score = 64
        if conf_cnt >= 2 or tl_touch or (ict_aligned and (ict.get("has_valid_ob") or ict.get("has_breaker"))):
            quant_score += 12
        if ev_r >= 0.18:
            quant_score += 14
        elif ev_r >= 0.05:
            quant_score += 8
        elif ev_r < 0.0 and not tl_touch:
            quant_score -= 10
        if max(rr_lim, rr_mkt) >= 1.6:
            quant_score += 8
        if fill_prob >= 55.0 or in_poi_discount or tl_touch:
            quant_score += 6
    else:
        quant_score = 22
    quant_score = max(0, min(100, quant_score))

    # ៥) Regime-Adaptive Weighting (M5 ផ្តល់ទម្ងន់ធំដល់ 1H/4H MTF + Trendline/FVG ជាង 5m Noise)
    c_sc = council["score"] if council["ready"] else p100
    if is_m5:
        regime_tag = "M5_SNIPER"
        raw_master = (
            0.22 * p100 + 0.22 * c_sc + 0.12 * v8_score
            + 0.14 * struct_score + 0.16 * extra["mtf_score"] + 0.14 * quant_score
        )
    elif hurst >= 0.54:
        regime_tag = "TRENDING"
        raw_master = (
            0.28 * p100 + 0.27 * c_sc + 0.13 * v8_score
            + 0.14 * struct_score + 0.10 * extra["mtf_score"] + 0.08 * quant_score
        )
    elif hurst <= 0.45:
        regime_tag = "MEAN_REVERT"
        raw_master = (
            0.30 * p100 + 0.24 * c_sc + 0.12 * v8_score
            + 0.12 * struct_score + 0.06 * extra["mtf_score"] + 0.16 * quant_score
        )
    else:
        regime_tag = "BALANCED"
        raw_master = (
            0.30 * p100 + 0.26 * c_sc + 0.14 * v8_score
            + 0.12 * struct_score + 0.08 * extra["mtf_score"] + 0.10 * quant_score
        )

    in_zone_bonus = 4 if ((in_poi_discount or tl_touch) and not two_stage.get("falling_knife") and max(rr_mkt, rr_lim) >= 1.5) else 0
    ts_adj = 6 if two_stage.get("confirmed") else in_zone_bonus
    master_score = int(round(raw_master + extra["smt_adj"] + extra["flow_adj"] + ts_adj + ict_adj + po3_adj + news_adj))
    master_score = max(0, min(99, master_score))

    # ៦) Multi-Brain Agreement
    votes: list[tuple[str, str]] = []
    if side_100 in ("BUY", "SELL"):
        votes.append(("100B", side_100))
    if council["side"] in ("BUY", "SELL"):
        votes.append(("COUNCIL", council["side"]))
    if side_v8 in ("BUY", "SELL"):
        votes.append(("V8", side_v8))
    if struct.get("allowed_side") in ("BUY", "SELL"):
        votes.append(("STRUCT", struct["allowed_side"]))
    if ict.get("ready") and ict.get("bias") in ("BUY", "SELL"):
        votes.append(("ICT_SMC", ict["bias"]))
    if extra["b1h"] in ("BUY", "SELL") and is_m5:
        votes.append(("1H", extra["b1h"]))
    if extra["b4h"] in ("BUY", "SELL") and interval in ("5m", "15m", "1h"):
        votes.append(("4H", extra["b4h"]))
    elif extra["b1d"] in ("BUY", "SELL") and is_4h_plus:
        votes.append(("1D", extra["b1d"]))

    agree_cnt = sum(1 for _, s in votes if s == plan_side) if plan_side in ("BUY", "SELL") else 0
    agreement_pct = int(round((agree_cnt / max(1, len(votes))) * 100.0))

    council_conflict = bool(
        council["ready"]
        and council["side"] in ("BUY", "SELL")
        and plan_side in ("BUY", "SELL")
        and council["side"] != plan_side
        and council["score"] >= 66
    )

    # ៧) Hard Block Checks
    sl_dist = max(0.5, safe_float(plan.get("sl_pips"), 50) / 10.0)
    spread_ratio = spread / sl_dist

    hard_block_msg = ""
    if sanity.get("glitch_detected"):
        hard_block_msg = f"ប្រព័ន្ធចាប់បានតម្លៃខុសប្រក្រតី (Feed Glitch: {sanity.get('note', 'Deviation')}) — ផ្អាកជួញដូរ"
    elif cb.get("locked"):
        hard_block_msg = cb.get("reason_km") or "Daily Drawdown Lock កំពុងសកម្ម"
    elif news_sh.get("blocked"):
        hard_block_msg = news_sh.get("reason_km") or "ជិតម៉ោងព័ត៌មានធំ USD — ផ្អាកជួញដូរ"
    elif sess.get("is_dead"):
        hard_block_msg = f"{sess.get('name_km', 'Dead Zone')}: ហាមចូលម៉ោងងាប់"
    elif spread > 1.25 or (valid_poi and spread_ratio > 0.16):
        hard_block_msg = f"Spread ខ្ពស់ពេក (${spread:.2f} = {spread_ratio * 100:.0f}% នៃ SL) — ស៊ីចំណេញខ្លាំង ហាមចូល"
    elif not council["auditor_ok"]:
        hard_block_msg = "Final Auditor មិនអនុម័ត — លេខគណនាមិនទាន់ឆ្លងស្តង់ដា"
    elif not council["doctor_ok"]:
        hard_block_msg = "Watchdog Doctor រកឃើញបញ្ហាទិន្នន័យ — ផ្អាកការបាញ់សញ្ញា"
    elif int(safe_float(b100.get("veto_count"), 0)) > 0:
        v0 = (b100.get("vetoes") or [{}])[0]
        hard_block_msg = f"Hard VETO ({v0.get('id', 'VETO')}): {v0.get('msg', 'ការពារដើមទុន')}"

    # ៨) Thresholds & M5 Sniper Trendline Unlock
    plan_id = plan.get("plan_id")
    was_active = _check_hysteresis_active(interval, plan_id, plan_side)
    min_rr = 1.65 if is_4h_plus else (1.55 if interval == "1h" else 1.45)

    if is_m5 and extra["htf_aligned"] and (tl_touch or (ict_aligned and (ict.get("has_fvg") or ict.get("has_valid_ob")))):
        entry_score_req = 59 if was_active else 62
    elif is_htf:
        entry_score_req = 63 if was_active else 67
    else:
        entry_score_req = 61 if was_active else 65

    min_agree_req = 60 if was_active else 65

    in_zone_sniper_ready = bool(
        (in_poi_discount or tl_touch)
        and valid_poi
        and path_clear
        and not two_stage.get("falling_knife")
        and agreement_pct >= (75 if is_m5 else 85)
        and master_score >= entry_score_req
        and max(rr_mkt, rr_lim) >= (1.50 if is_m5 else 2.20)
    )

    exec_mode = "WAIT"
    verdict = "WAIT"
    grade = "WAIT"
    headline_km = f"រង់ចាំចំណុចស្អាត ({interval.upper()})"
    reason_km = ""

    if hard_block_msg:
        exec_mode = "HARD_BLOCK"
        verdict = "BLOCKED"
        grade = "VETO"
        headline_km = "ហាមចូល — ប្រព័ន្ធការពារសកម្ម"
        reason_km = hard_block_msg
    elif struct.get("whip_spike_detected"):
        exec_mode = "WAIT"
        verdict = "WAIT"
        headline_km = "ទើបមានទៀនបោស SL — រង់ចាំទៀនស្ងប់"
        reason_km = struct.get("whip_note_km") or "ផ្អាកចូល ១-២ ទៀនសិន"
    elif council_conflict:
        exec_mode = "WAIT"
        verdict = "WAIT"
        headline_km = f"ខួរក្បាលផ្ទុយគ្នា — រង់ចាំស្របទិស ({interval.upper()})"
        reason_km = f"សភា AI ({council['side']} {council['score']}%) ផ្ទុយនឹង {plan_side} — ហាមចូលជើងស្ទាក់ស្ទើរ"
    elif extra["smt_trap"]:
        exec_mode = "WAIT"
        verdict = "WAIT"
        headline_km = f"អន្ទាក់ SMT XAU/XAG — ផ្អាកចូល {plan_side}"
        reason_km = f"{extra['smt_note']} — មាស និងប្រាក់មិនស្របគ្នា ងាយបកបុក SL"
    elif is_htf and struct.get("blocked_side") == plan_side:
        exec_mode = "WAIT"
        verdict = "WAIT"
        headline_km = f"ហាមចូល {plan_side} បញ្ច្រាសក្រាហ្វ {interval.upper()}"
        reason_km = struct.get("summary_km") or "រង់ចាំសញ្ញាស្របរចនាសម្ព័ន្ធក្រាហ្វ"
    elif extra["mtf_hard_against"] and (master_score < 76 or (conf_cnt < 2 and not (ict_aligned and ict.get("has_valid_ob")))):
        exec_mode = "WAIT"
        verdict = "WAIT"
        headline_km = f"ប្រឆាំងទិសធំ 1H/4H — ផ្អាកចូល {plan_side}"
        reason_km = f"ទិសធំ 4H ({extra['b4h']}) / 1D ({extra['b1d']}) បញ្ច្រាសទិស — ហាមចូលបញ្ច្រាសរលកធំ"
    elif two_stage.get("falling_knife"):
        exec_mode = "WAIT"
        verdict = "WAIT"
        grade = "ARMED"
        headline_km = f"ទៀន 5m កំពុងទម្លុះបញ្ច្រាស — ផ្អាកចូល {plan_side}"
        reason_km = two_stage.get("reason_km") or "រង់ចាំទៀន 5m ឈប់ហូរសិន"
    elif two_stage.get("stage") == "ARMED_HOLD" and not in_zone_sniper_ready:
        exec_mode = "WAIT"
        verdict = "WAIT"
        grade = "ARMED"
        headline_km = f"ចូលតំបន់ POI ({interval.upper()}) — ចាំទៀន 5m បញ្ជាក់"
        reason_km = two_stage.get("reason_km") or "រង់ចាំទៀន 5m បិទបកក្បាលសិន"
    elif not valid_poi or not path_clear or plan_side not in ("BUY", "SELL"):
        exec_mode = "WAIT"
        verdict = "WAIT"
        reason_km = str(plan.get("struct_block_km") or "គ្មាន Valid OB/Trendline/FVG ពិត ឬផ្លូវទៅ TP1 ជាប់ជញ្ជាំងទប់")
    elif max(rr_lim, rr_mkt) < min_rr:
        exec_mode = "WAIT"
        verdict = "WAIT"
        reason_km = f"R:R ទាបពេក ({max(rr_lim, rr_mkt):.1f}:1 < {min_rr:.1f}:1) — រង់ចាំតម្លៃថយល្អជាងនេះ"
    elif (
        master_score >= entry_score_req
        and agreement_pct >= min_agree_req
        and council["auditor_ok"]
        and council["doctor_ok"]
        and (ev_r >= 0.02 or in_zone_sniper_ready or tl_touch or (ict_aligned and ict.get("has_valid_ob") and rr_lim >= 1.60))
    ):
        verdict = plan_side
        force_limit_only = bool(
            (plan.get("limit_only") and not in_zone_sniper_ready)
            or sess.get("prefer_limit")
            or news_sh.get("caution")
            or deep_chase_zone
            or adr_state == "EXHAUSTED"
            or po3_phase == "LATE_DISTRIBUTION"
        )
        if (two_stage.get("confirmed") or in_zone_sniper_ready) and not force_limit_only:
            exec_mode = "MARKET_OR_LIMIT"
            if tl_touch:
                headline_km = f"M5 ប៉ះបន្ទាត់ទ្រេត — ចូល {plan_side} ឥឡូវ @ ${price:.2f} ({master_score}%)"
            elif in_zone_sniper_ready and not two_stage.get("confirmed"):
                headline_km = f"ចូលតំបន់ POI ថោកបំផុត — ចូល {plan_side} ឥឡូវ @ ${price:.2f}"
            else:
                headline_km = f"សភា AI + 5m បញ្ជាក់ — ចូល {plan_side} ឥឡូវ ({master_score}%)"
        else:
            exec_mode = "LIMIT_ONLY"
            headline_km = f"សភា AI អនុម័ត — ដាក់ {plan_side} LIMIT @ ${safe_float(plan.get('limit_entry'), 0.0):.2f}"

        if master_score >= 80 and agreement_pct >= 85 and (tl_touch or conf_cnt >= 2 or (ict_aligned and ict.get("has_valid_ob"))):
            grade = "S+"
        elif master_score >= 72 and agreement_pct >= 75:
            grade = "A++"
        else:
            grade = "A+"

        active_rr = rr_mkt if exec_mode == "MARKET_OR_LIMIT" and rr_mkt > 0 else rr_lim
        tags = [f"សភា AI {council['score']}%", f"100B {p100}/100"]
        if ict_aligned and ict.get("setup_badge") and ict["setup_badge"] != "NO_SMC_POI":
            tags.append(str(ict["setup_badge"]))
        if news_catalyst_km:
            tags.append(news_catalyst_km)
        if sl_nudged:
            tags.append("SL គេចលេខមូល ✓")
        tp_rule = "អស់សាំង ADR (បិទ 80% TP1)" if adr_state == "EXHAUSTED" else "បិទ 50% TP1 + BE"
        tags.extend([council["auditor_text"], f"ស្របទិស {agreement_pct}%", f"R:R {active_rr:.1f}:1", tp_rule])
        reason_km = " | ".join(tags)
    else:
        exec_mode = "WAIT"
        verdict = "WAIT"
        reason_km = (
            f"ពិន្ទុរួម {master_score}% (ត្រូវការ >= {entry_score_req}% | ស្របទិស {agreement_pct}%/{min_agree_req}% "
            f"| សភា AI {council['score']}% | {regime_tag})"
        )

    risk_mult = 1.0 if (grade == "S+" and not news_sh.get("caution") and not qmath.get("tail_shock")) else (0.90 if grade == "A++" else 0.75)
    if adr_state == "EXHAUSTED":
        risk_mult = min(risk_mult, 0.55)
    elif po3_phase == "LATE_DISTRIBUTION":
        risk_mult = min(risk_mult, 0.70)
    if news_sh.get("caution") or qmath.get("tail_shock"):
        risk_mult = min(risk_mult, 0.60)
    if sess.get("code") == "ASIAN_RANGE":
        risk_mult = min(risk_mult, 0.75)

    can_trade = exec_mode in ("LIMIT_ONLY", "MARKET_OR_LIMIT")
    _save_hysteresis(interval, plan_id, plan_side, can_trade, master_score)

    alert_card = _build_institutional_alert_card(
        interval=interval,
        exec_mode=exec_mode,
        plan_side=plan_side,
        grade=grade,
        master_score=master_score,
        agreement_pct=agreement_pct,
        plan=plan,
        ict=ict,
        po3=po3,
        council=council,
        inter=inter,
        sess=sess,
        news_sh=news_sh,
    )

    brain["can_trade"] = can_trade
    brain["is_danger"] = exec_mode == "HARD_BLOCK"
    brain["status"] = "BLOCKED" if exec_mode == "HARD_BLOCK" else ("READY" if can_trade else "WAIT")
    brain["side"] = plan_side if plan_side in ("BUY", "SELL") else "NONE"
    brain["grade"] = grade
    brain["confidence_score"] = master_score
    brain["action_km"] = headline_km
    if reason_km:
        prev_reasons = [r for r in (brain.get("reasons") or []) if r != reason_km]
        brain["reasons"] = [reason_km, *prev_reasons][:4]
    if plan:
        plan_copy = dict(plan)
        plan_copy["risk_multiplier"] = round(risk_mult, 2)
        if ict_aligned and ict.get("dol_target"):
            plan_copy["dol_target"] = ict["dol_target"]
        if can_trade:
            brain["plan"] = plan_copy
        brain["precision_plan"] = plan_copy
        brain["preview_plan"] = dict(plan_copy)

    deck["exec_mode"] = exec_mode
    deck["side"] = plan_side if plan_side in ("BUY", "SELL") else "WAIT"
    deck["master_score"] = master_score
    deck["headline_km"] = headline_km
    deck["reason_km"] = reason_km
    deck["risk_multiplier"] = round(risk_mult, 2)

    master_fusion = {
        "version": "V6-M5-TRENDLINE-NEWS",
        "verdict": verdict,
        "exec_mode": exec_mode,
        "master_score": master_score,
        "grade": grade,
        "regime": regime_tag,
        "agreement_pct": agreement_pct,
        "in_poi_discount": in_poi_discount,
        "trendline_touch": tl_touch,
        "sl_round_nudged": sl_nudged,
        "news_catalyst_km": news_catalyst_km,
        "risk_multiplier": round(risk_mult, 2),
        "council_score": council["score"],
        "council_side": council["side"],
        "units_pass": council["units_pass"],
        "units_total": council["units_total"],
        "auditor_ok": council["auditor_ok"],
        "auditor_text": council["auditor_text"],
        "doctor_ok": council["doctor_ok"],
        "doctor_score": council["doctor_score"],
        "macro_score": council["macro_score"],
        "macro_line_km": council["macro_line_km"] or inter.get("summary_km", ""),
        "mtf_1h": extra["b1h"],
        "mtf_4h": extra["b4h"],
        "mtf_1d": extra["b1d"],
        "smt_note": extra["smt_note"],
        "ict_badge": str(ict.get("setup_badge") or "NO_SMC_POI"),
        "ict_checklist": list(ict.get("checklist") or [])[:5],
        "ict_magnet": str(ict.get("magnet_state") or "NONE"),
        "ict_dol_target": ict.get("dol_target") or plan.get("dol_target_px"),
        "po3": po3,
        "hysteresis_locked": was_active and can_trade,
        "headline_km": headline_km,
        "reason_km": reason_km,
        "alert_card": alert_card,
    }

    out["brain"] = brain
    out["session_deck"] = deck
    out["master_fusion"] = master_fusion
    out["alert_card"] = alert_card
    return out