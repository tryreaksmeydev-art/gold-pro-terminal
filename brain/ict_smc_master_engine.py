"""
TRI PISAL — INSTITUTIONAL ICT / SMC MASTER ENGINE (V3 — PO3 AMD + ADR FUEL + $00/$50 SHIELD)
Pure Python + NumPy (< 1.5ms, Closed-Candle Only, Zero Circular Imports, Render Free Safe):

Implements Institutional Pro-Desk Mechanics (Zero Retail Indicator Bloat):
1. Strict Valid vs Invalid Order Block Validator (Liquidity Sweep ✓ + Adjacent FVG Gap ✓)
2. Exact 3-Candle BISI (Bullish FVG) & SIBI (Bearish FVG) + Magnet State (PULL / IN_ZONE / PUSH)
3. Inversion FVG (IFVG) & Breaker Blocks (BULL_BREAKER / BEAR_BREAKER)
4. OTE (Fibonacci 0.618–0.786), Draw on Liquidity (EQH / EQL) & Inducement (IDM) Sweep
5. NEW — Power of 3 (AMD) + NY Midnight Open (00:00 NY / 05:00 UTC) Judas Swing Detector
6. NEW — Daily ADR Fuel Tank (Measures Daily Range Exhaustion % to stop late-chase traps)
7. NEW — XAU/USD Psychological $00 / $50 Round-Number Stop-Hunt Shield
"""

from datetime import datetime, timezone
from typing import Any

import numpy as np

from .utils import safe_float


def _calc_atr14(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray) -> float:
    if len(closes) < 5:
        return 3.0
    prev_c = np.roll(closes, 1)
    prev_c[0] = closes[0]
    tr = np.maximum(highs - lows, np.maximum(np.abs(highs - prev_c), np.abs(lows - prev_c)))
    win = min(14, len(tr))
    return max(float(np.mean(tr[-win:])), 0.80)


def _analyze_po3_adr_and_psych(
    candles: list[dict],
    price: float,
    atr: float,
) -> dict[str, Any]:
    """
    វិភាគ Power of 3 (NY Midnight Open), ធុងសាំងប្រចាំថ្ងៃ (ADR Fuel Tank)
    និងលេខមូលស្ថាប័ន ($00 / $50) ពីទៀនផ្ទាល់ (Zero Extra API Calls)
    """
    fallback = {
        "ready": False,
        "ny_midnight_open": None,
        "today_range_usd": 0.0,
        "adr_usd": 45.0,
        "adr_used_pct": 0.0,
        "adr_state": "FRESH_FUEL",
        "adr_km": "ធុងសាំង ADR៖ ធម្មតា",
        "nearest_psych": round(price / 50.0) * 50.0 if price > 1000.0 else None,
        "near_psych_magnet": False,
    }
    if not candles or len(candles) < 12 or price <= 1000.0:
        return fallback

    # 1) ប្រមូល Range ប្រចាំថ្ងៃ និងរកតម្លៃបើក NY Midnight Open (05:00 UTC ≈ 12:00 ថ្ងៃត្រង់ម៉ោងខ្មែរ)
    daily_hi: dict[int, float] = {}
    daily_lo: dict[int, float] = {}
    ny_open_px: float | None = None
    last_day_key: int | None = None

    for c in candles:
        ts = int(safe_float(c.get("time"), 0))
        o = safe_float(c.get("open"), 0.0)
        h = safe_float(c.get("high"), 0.0)
        l = safe_float(c.get("low"), 0.0)
        if ts <= 0 or h <= 1000.0 or l <= 1000.0:
            continue

        day_key = ts // 86400
        last_day_key = day_key
        daily_hi[day_key] = max(daily_hi.get(day_key, h), h)
        daily_lo[day_key] = min(daily_lo.get(day_key, l), l)

        dt_utc = datetime.fromtimestamp(ts, tz=timezone.utc)
        # 05:00 UTC = 00:00 NY EST (ឬទៀនដំបូងក្រោយ 05:00 UTC នៃថ្ងៃនីមួយៗ)
        if dt_utc.hour == 5 and dt_utc.minute == 0 and o > 1000.0:
            ny_open_px = round(o, 2)

    # បើគ្មានទៀនចំម៉ោង 05:00 UTC (ឧ. លើ 4H ឬ 1m) -> ប្រើ Open ដំបូងនៃថ្ងៃបច្ចុប្បន្ន
    if ny_open_px is None and last_day_key is not None:
        for c in candles:
            ts = int(safe_float(c.get("time"), 0))
            o = safe_float(c.get("open"), 0.0)
            if ts > 0 and (ts // 86400) == last_day_key and o > 1000.0:
                ny_open_px = round(o, 2)
                break

    # 2) គណនា ADR ប្រចាំថ្ងៃ (Average Daily Range) និង % សាំងដែលបានប្រើថ្ងៃនេះ
    today_range = 0.0
    prior_ranges: list[float] = []
    if last_day_key is not None:
        today_range = round(max(0.0, daily_hi[last_day_key] - daily_lo[last_day_key]), 2)
        for dk, hi_v in daily_hi.items():
            if dk < last_day_key:
                rng = hi_v - daily_lo[dk]
                if rng >= 10.0:
                    prior_ranges.append(rng)

    if prior_ranges:
        adr_usd = round(max(28.0, min(120.0, float(np.median(prior_ranges)))), 1)
    else:
        adr_usd = round(max(36.0, min(95.0, atr * 8.5)), 1)

    adr_used_pct = round((today_range / max(adr_usd, 1.0)) * 100.0, 1) if today_range > 0 else 0.0

    if adr_used_pct >= 92.0:
        adr_state = "EXHAUSTED"
        adr_km = f"អស់សាំងប្រចាំថ្ងៃ ADR {adr_used_pct:.0f}% (${today_range:.1f}/${adr_usd:.0f}) — ហាមដេញបុកបន្ត ប្រយ័ត្នបកក្បាល"
    elif adr_used_pct >= 72.0:
        adr_state = "HIGH_USAGE"
        adr_km = f"សាំងប្រចាំថ្ងៃប្រើអស់ {adr_used_pct:.0f}% (${today_range:.1f}/${adr_usd:.0f}) — ផ្តោតកាត់ចំណេញ TP1 + BE"
    else:
        adr_state = "FRESH_FUEL"
        adr_km = f"ធុងសាំង ADR នៅពេញ ({adr_used_pct:.0f}% | ${today_range:.1f}/${adr_usd:.0f}) — មានកម្លាំងរត់ដល់ TP2/TP3"

    # 3) លេខមូលស្ថាប័ន ($00 / $50 Psychological Magnet)
    nearest_50 = round(price / 50.0) * 50.0
    near_psych = abs(price - nearest_50) <= 3.5

    return {
        "ready": True,
        "ny_midnight_open": ny_open_px,
        "today_range_usd": today_range,
        "adr_usd": adr_usd,
        "adr_used_pct": adr_used_pct,
        "adr_state": adr_state,
        "adr_km": adr_km,
        "nearest_psych": round(nearest_50, 2),
        "near_psych_magnet": near_psych,
    }


def _eval_po3_and_psych_for_side(
    po3_base: dict[str, Any],
    side: str,
    price: float,
    exact_entry: float | None,
    exact_sl: float | None,
) -> dict[str, Any]:
    """វាយតម្លៃ Power of 3 (AMD Phase) និងអន្ទាក់លេខមូល $00/$50 សម្រាប់ទិស BUY ឬ SELL"""
    ny_open = po3_base.get("ny_midnight_open")
    adr_usd = safe_float(po3_base.get("adr_usd"), 45.0)
    adr_state = str(po3_base.get("adr_state") or "FRESH_FUEL")

    po3_phase = "NEUTRAL"
    po3_bonus = 0
    po3_km = ""

    if ny_open and ny_open > 1000.0 and side in ("BUY", "SELL"):
        diff = round(price - ny_open, 2)
        if side == "BUY":
            if price <= ny_open + 1.5:
                po3_phase = "JUDAS_DISCOUNT"
                po3_bonus = 4
                po3_km = f"PO3 មាស៖ ទិញក្រោម NY Midnight Open (${ny_open:.1f}) — តំបន់ Judas Discount"
            elif diff >= adr_usd * 0.55:
                po3_phase = "LATE_DISTRIBUTION"
                po3_bonus = -3
                po3_km = f"PO3 ចុងរលក៖ តម្លៃហួស NY Midnight Open +${diff:.1f} — ប្រយ័ត្នធនាគារកាត់ចំណេញ"
            else:
                po3_phase = "EXPANSION"
                po3_bonus = 1
                po3_km = f"PO3 Expansion៖ លើ NY Midnight Open (${ny_open:.1f} | +${diff:.1f})"
        else:
            if price >= ny_open - 1.5:
                po3_phase = "JUDAS_PREMIUM"
                po3_bonus = 4
                po3_km = f"PO3 មាស៖ លក់លើ NY Midnight Open (${ny_open:.1f}) — តំបន់ Judas Premium"
            elif (-diff) >= adr_usd * 0.55:
                po3_phase = "LATE_DISTRIBUTION"
                po3_bonus = -3
                po3_km = f"PO3 ចុងរលក៖ តម្លៃធ្លាក់ហួស NY Midnight Open -${abs(diff):.1f} — ប្រយ័ត្នបកឡើងវិញ"
            else:
                po3_phase = "EXPANSION"
                po3_bonus = 1
                po3_km = f"PO3 Expansion៖ ក្រោម NY Midnight Open (${ny_open:.1f} | -${abs(diff):.1f})"

    if adr_state == "EXHAUSTED":
        po3_bonus -= 3

    # ពិនិត្យអន្ទាក់លេខមូល $00 / $50 លើ Entry & SL
    ref_entry = exact_entry or price
    psych_entry = round(ref_entry / 50.0) * 50.0
    entry_near_psych = abs(ref_entry - psych_entry) <= 2.2
    sl_round_trap = False
    psych_note_km = ""

    if exact_sl and exact_sl > 1000.0:
        psych_sl = round(exact_sl / 50.0) * 50.0
        if abs(exact_sl - psych_sl) <= 1.8:
            sl_round_trap = True
            psych_note_km = f"ប្រយ័ត្ន SL កៀកលេខមូល ${psych_sl:.0f} (ងាយត្រូវបោស)"
    if not psych_note_km and entry_near_psych:
        psych_note_km = f"Entry ក្បែរលេខមូល ${psych_entry:.0f} (អាចរលាស់ Wick បោស $1.5-$2.0)"

    return {
        "ny_midnight_open": ny_open,
        "po3_phase": po3_phase,
        "po3_bonus": po3_bonus,
        "po3_km": po3_km,
        "adr_usd": adr_usd,
        "adr_used_pct": po3_base.get("adr_used_pct", 0.0),
        "adr_state": adr_state,
        "adr_km": po3_base.get("adr_km", ""),
        "entry_near_psych": entry_near_psych,
        "sl_round_trap": sl_round_trap,
        "psych_level": round(psych_entry, 2),
        "psych_note_km": psych_note_km,
    }


def _detect_fvg_and_ifvg(
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    spread: float,
    price: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    n = len(closes)
    bisi_list: list[dict[str, Any]] = []
    sibi_list: list[dict[str, Any]] = []
    bull_ifvg: list[dict[str, Any]] = []
    bear_ifvg: list[dict[str, Any]] = []

    min_gap = max(0.35, atr * 0.14)
    sl_buf = max(spread * 1.4, 0.35)
    start_idx = max(1, n - 45)

    for i in range(start_idx, n - 1):
        h1, l1 = float(highs[i - 1]), float(lows[i - 1])
        o2, c2 = float(opens[i]), float(closes[i])
        h3, l3 = float(highs[i + 1]), float(lows[i + 1])
        body2 = abs(c2 - o2)

        sub_lows = lows[i + 2:] if (i + 2) < n else np.array([])
        sub_highs = highs[i + 2:] if (i + 2) < n else np.array([])
        sub_closes = closes[i + 2:] if (i + 2) < n else np.array([])

        # 1) BISI (Bullish FVG)
        if c2 > o2 and l3 > h1 and (l3 - h1) >= min_gap and body2 >= atr * 0.45:
            broken_down = bool(len(sub_closes) > 0 and np.any(sub_closes < h1))
            touched = bool(len(sub_lows) > 0 and np.min(sub_lows) <= l3)
            entry_px = round(l3, 2)
            ce_px = round((l3 + h1) / 2.0, 2)
            sl_px = round(l1 - sl_buf, 2)

            if not broken_down:
                magnet = "MAGNET_PUSH" if (touched and price > entry_px) else (
                    "IN_FVG_ZONE" if (h1 <= price <= l3) else "MAGNET_PULL"
                )
                bisi_list.append({
                    "type": "BISI",
                    "side": "BUY",
                    "idx": i,
                    "top": entry_px,
                    "bottom": round(h1, 2),
                    "ce": ce_px,
                    "entry_3rd": entry_px,
                    "sl_1st": sl_px,
                    "gap_usd": round(l3 - h1, 2),
                    "touched": touched,
                    "magnet_state": magnet,
                    "dist_usd": round(abs(price - entry_px), 2),
                })
            else:
                reclaimed_up = bool(len(sub_closes) > 0 and float(sub_closes[-1]) > l3)
                if not reclaimed_up and price <= l3 + atr * 0.8:
                    bear_ifvg.append({
                        "type": "BEAR_IFVG",
                        "side": "SELL",
                        "top": entry_px,
                        "bottom": round(h1, 2),
                        "entry_3rd": round(h1, 2),
                        "sl_1st": round(l3 + sl_buf, 2),
                        "dist_usd": round(abs(price - h1), 2),
                    })

        # 2) SIBI (Bearish FVG)
        if c2 < o2 and h3 < l1 and (l1 - h3) >= min_gap and body2 >= atr * 0.45:
            broken_up = bool(len(sub_closes) > 0 and np.any(sub_closes > l1))
            touched = bool(len(sub_highs) > 0 and np.max(sub_highs) >= h3)
            entry_px = round(h3, 2)
            ce_px = round((l1 + h3) / 2.0, 2)
            sl_px = round(h1 + sl_buf, 2)

            if not broken_up:
                magnet = "MAGNET_PUSH" if (touched and price < entry_px) else (
                    "IN_FVG_ZONE" if (h3 <= price <= l1) else "MAGNET_PULL"
                )
                sibi_list.append({
                    "type": "SIBI",
                    "side": "SELL",
                    "idx": i,
                    "top": round(l1, 2),
                    "bottom": entry_px,
                    "ce": ce_px,
                    "entry_3rd": entry_px,
                    "sl_1st": sl_px,
                    "gap_usd": round(l1 - h3, 2),
                    "touched": touched,
                    "magnet_state": magnet,
                    "dist_usd": round(abs(price - entry_px), 2),
                })
            else:
                reclaimed_dn = bool(len(sub_closes) > 0 and float(sub_closes[-1]) < h3)
                if not reclaimed_dn and price >= h3 - atr * 0.8:
                    bull_ifvg.append({
                        "type": "BULL_IFVG",
                        "side": "BUY",
                        "top": round(l1, 2),
                        "bottom": entry_px,
                        "entry_3rd": round(l1, 2),
                        "sl_1st": round(h3 - sl_buf, 2),
                        "dist_usd": round(abs(price - l1), 2),
                    })

    bisi_list.sort(key=lambda x: (x["dist_usd"], -x["idx"]))
    sibi_list.sort(key=lambda x: (x["dist_usd"], -x["idx"]))
    bull_ifvg.sort(key=lambda x: x["dist_usd"])
    bear_ifvg.sort(key=lambda x: x["dist_usd"])
    return bisi_list, sibi_list, bull_ifvg, bear_ifvg


def _detect_strict_valid_obs_and_breakers(
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    spread: float,
    price: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int]:
    n = len(closes)
    valid_bull: list[dict[str, Any]] = []
    valid_bear: list[dict[str, Any]] = []
    bull_breakers: list[dict[str, Any]] = []
    bear_breakers: list[dict[str, Any]] = []
    invalid_rejected = 0

    min_gap = max(0.30, atr * 0.12)
    sl_buf = max(spread * 1.4, 0.35)
    start_idx = max(3, n - 45)

    for i in range(start_idx, n - 2):
        o_ob, h_ob, l_ob, c_ob = float(opens[i]), float(highs[i]), float(lows[i]), float(closes[i])
        o_nxt, c_nxt = float(opens[i + 1]), float(closes[i + 1])
        h_3, l_3 = float(highs[i + 2]), float(lows[i + 2])
        body_nxt = abs(c_nxt - o_nxt)

        prev_lo = float(np.min(lows[max(0, i - 3):i]))
        prev_hi = float(np.max(highs[max(0, i - 3):i]))
        sub_closes = closes[i + 3:] if (i + 3) < n else np.array([])

        # --- Bullish OB Candidate ---
        if c_ob < o_ob and c_nxt > o_nxt and body_nxt >= atr * 0.55 and c_nxt > h_ob:
            sweep_ok = l_ob < prev_lo
            gap_ok = (l_3 - h_ob) >= min_gap
            unmitigated = not (len(sub_closes) > 0 and np.any(sub_closes < l_ob))

            if sweep_ok and gap_ok and unmitigated:
                valid_bull.append({
                    "type": "VALID_BULL_OB",
                    "side": "BUY",
                    "idx": i,
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(l_3, 2),
                    "sl_exact": round(l_ob - sl_buf, 2),
                    "gap_usd": round(l_3 - h_ob, 2),
                    "dist_usd": round(abs(price - l_3), 2),
                })
            elif not unmitigated and len(sub_closes) >= 2 and float(sub_closes[-1]) < l_ob and price >= l_ob - atr * 0.9:
                bear_breakers.append({
                    "type": "BEAR_BREAKER",
                    "side": "SELL",
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(l_ob, 2),
                    "sl_exact": round(h_ob + sl_buf, 2),
                    "dist_usd": round(abs(price - l_ob), 2),
                })
            elif unmitigated:
                invalid_rejected += 1

        # --- Bearish OB Candidate ---
        if c_ob > o_ob and c_nxt < o_nxt and body_nxt >= atr * 0.55 and c_nxt < l_ob:
            sweep_ok = h_ob > prev_hi
            gap_ok = (l_ob - h_3) >= min_gap
            unmitigated = not (len(sub_closes) > 0 and np.any(sub_closes > h_ob))

            if sweep_ok and gap_ok and unmitigated:
                valid_bear.append({
                    "type": "VALID_BEAR_OB",
                    "side": "SELL",
                    "idx": i,
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(h_3, 2),
                    "sl_exact": round(h_ob + sl_buf, 2),
                    "gap_usd": round(l_ob - h_3, 2),
                    "dist_usd": round(abs(price - h_3), 2),
                })
            elif not unmitigated and len(sub_closes) >= 2 and float(sub_closes[-1]) > h_ob and price <= h_ob + atr * 0.9:
                bull_breakers.append({
                    "type": "BULL_BREAKER",
                    "side": "BUY",
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(h_ob, 2),
                    "sl_exact": round(l_ob - sl_buf, 2),
                    "dist_usd": round(abs(price - h_ob), 2),
                })
            elif unmitigated:
                invalid_rejected += 1

    valid_bull.sort(key=lambda x: (x["dist_usd"], -x["idx"]))
    valid_bear.sort(key=lambda x: (x["dist_usd"], -x["idx"]))
    bull_breakers.sort(key=lambda x: x["dist_usd"])
    bear_breakers.sort(key=lambda x: x["dist_usd"])
    return valid_bull, valid_bear, bull_breakers, bear_breakers, invalid_rejected


def _detect_eqh_eql_and_inducement(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    price: float,
) -> dict[str, Any]:
    n = len(closes)
    tol = max(0.75, atr * 0.22)
    piv_hi: list[float] = []
    piv_lo: list[float] = []

    for i in range(max(2, n - 40), n - 2):
        if highs[i] >= np.max(highs[i - 2:i + 3]):
            piv_hi.append(float(highs[i]))
        if lows[i] <= np.min(lows[i - 2:i + 3]):
            piv_lo.append(float(lows[i]))

    eqh_px = None
    for a in range(len(piv_hi)):
        for b in range(a + 1, len(piv_hi)):
            if abs(piv_hi[a] - piv_hi[b]) <= tol:
                cand = round(max(piv_hi[a], piv_hi[b]), 2)
                if cand > price + atr * 0.4:
                    eqh_px = cand if eqh_px is None else min(eqh_px, cand)

    eql_px = None
    for a in range(len(piv_lo)):
        for b in range(a + 1, len(piv_lo)):
            if abs(piv_lo[a] - piv_lo[b]) <= tol:
                cand = round(min(piv_lo[a], piv_lo[b]), 2)
                if cand < price - atr * 0.4:
                    eql_px = cand if eql_px is None else max(eql_px, cand)

    idm_buy = False
    idm_sell = False
    if n >= 12:
        prior_lo = float(np.min(lows[-12:-4]))
        prior_hi = float(np.max(highs[-12:-4]))
        recent_lo = float(np.min(lows[-4:]))
        recent_hi = float(np.max(highs[-4:]))
        last_c = float(closes[-1])
        if recent_lo < prior_lo and last_c > prior_lo:
            idm_buy = True
        if recent_hi > prior_hi and last_c < prior_hi:
            idm_sell = True

    return {
        "eqh_target": eqh_px,
        "eql_target": eql_px,
        "idm_buy_swept": idm_buy,
        "idm_sell_swept": idm_sell,
    }


def _compute_ote_status(highs: np.ndarray, lows: np.ndarray, entry_px: float, side: str) -> dict[str, Any]:
    if len(highs) < 10 or entry_px <= 1000.0 or side not in ("BUY", "SELL"):
        return {"in_ote": False, "in_zone": False, "fib_pct": 50.0}

    hi = float(np.max(highs[-36:]))
    lo = float(np.min(lows[-36:]))
    span = max(hi - lo, 2.0)

    if side == "BUY":
        retrace = ((hi - entry_px) / span) * 100.0
        return {"in_ote": 58.0 <= retrace <= 82.0, "in_zone": retrace >= 50.0, "fib_pct": round(max(0.0, min(100.0, retrace)), 1)}

    retrace = ((entry_px - lo) / span) * 100.0
    return {"in_ote": 58.0 <= retrace <= 82.0, "in_zone": retrace >= 50.0, "fib_pct": round(max(0.0, min(100.0, retrace)), 1)}


def analyze_ict_smc_setup(
    candles: list[dict],
    price: float,
    spread: float = 0.25,
    preferred_side: str = "NONE",
) -> dict[str, Any]:
    fallback = {
        "ready": False,
        "bias": "NONE",
        "setup_grade": "NONE",
        "setup_badge": "NO_SMC_POI",
        "score_bonus": 0,
        "has_valid_ob": False,
        "has_fvg": False,
        "has_ifvg": False,
        "has_breaker": False,
        "sweep_ok": False,
        "gap_ok": False,
        "in_ote": False,
        "idm_swept": False,
        "magnet_state": "NONE",
        "exact_entry": None,
        "exact_sl": None,
        "dol_target": None,
        "po3": {},
        "invalid_obs_filtered": 0,
        "checklist": [],
        "alert_summary_km": "មិនទាន់មាន Valid OB, Breaker ឬ BISI/SIBI ច្បាស់លាស់",
    }
    if not candles or len(candles) < 20 or price <= 1000.0:
        return fallback

    all_closed = candles[:-1]
    closed = all_closed[-65:]
    if len(closed) < 15:
        return fallback

    opens = np.array([safe_float(c.get("open"), price) for c in closed], dtype=float)
    highs = np.array([safe_float(c.get("high"), price) for c in closed], dtype=float)
    lows = np.array([safe_float(c.get("low"), price) for c in closed], dtype=float)
    closes = np.array([safe_float(c.get("close"), price) for c in closed], dtype=float)
    if np.any(closes <= 1000.0):
        return fallback

    atr = _calc_atr14(highs, lows, closes)
    po3_base = _analyze_po3_adr_and_psych(all_closed, price, atr)
    bisi_list, sibi_list, bull_ifvg, bear_ifvg = _detect_fvg_and_ifvg(opens, highs, lows, closes, atr, spread, price)
    valid_bull_ob, valid_bear_ob, bull_brk, bear_brk, invalid_cnt = _detect_strict_valid_obs_and_breakers(
        opens, highs, lows, closes, atr, spread, price
    )
    liq = _detect_eqh_eql_and_inducement(highs, lows, closes, atr, price)

    def _eval_side(side: str) -> dict[str, Any]:
        is_buy = side == "BUY"
        obs = valid_bull_ob if is_buy else valid_bear_ob
        fvgs = bisi_list if is_buy else sibi_list
        ifvgs = bull_ifvg if is_buy else bear_ifvg
        brks = bull_brk if is_buy else bear_brk
        idm_ok = liq["idm_buy_swept"] if is_buy else liq["idm_sell_swept"]
        dol = liq["eqh_target"] if is_buy else liq["eql_target"]

        top_ob = obs[0] if obs else None
        top_fvg = fvgs[0] if fvgs else None
        top_ifvg = ifvgs[0] if ifvgs else None
        top_brk = brks[0] if brks else None

        exact_entry = None
        exact_sl = None
        badge = "NO_SMC_POI"
        magnet_state = "NONE"

        if top_ob:
            exact_entry = top_ob["entry_edge"]
            exact_sl = top_ob["sl_exact"]
            badge = "VALID OB+BISI" if is_buy else "VALID OB+SIBI"
            magnet_state = top_fvg["magnet_state"] if top_fvg else "MAGNET_PULL"
        elif top_fvg:
            exact_entry = top_fvg["entry_3rd"]
            exact_sl = top_fvg["sl_1st"]
            badge = "BISI (FVG)" if is_buy else "SIBI (FVG)"
            magnet_state = top_fvg["magnet_state"]
        elif top_brk:
            exact_entry = top_brk["entry_edge"]
            exact_sl = top_brk["sl_exact"]
            badge = "BULL BREAKER" if is_buy else "BEAR BREAKER"
            magnet_state = "MAGNET_PUSH"
        elif top_ifvg:
            exact_entry = top_ifvg["entry_3rd"]
            exact_sl = top_ifvg["sl_1st"]
            badge = "BULL IFVG" if is_buy else "BEAR IFVG"
            magnet_state = "MAGNET_PUSH"

        ote = _compute_ote_status(highs, lows, exact_entry or price, side)
        po3 = _eval_po3_and_psych_for_side(po3_base, side, price, exact_entry, exact_sl)

        bonus = 0
        if top_ob:
            bonus += 6
        elif top_fvg:
            bonus += 4
        elif top_brk or top_ifvg:
            bonus += 4

        if ote["in_ote"]:
            bonus += 3
        elif ote["in_zone"]:
            bonus += 1
        if idm_ok:
            bonus += 3
        if magnet_state == "MAGNET_PUSH":
            bonus += 2
        if dol is not None:
            bonus += 1

        # បូក/ដកពិន្ទុតាម Power of 3 (NY Midnight Open) & ADR Fuel Tank
        bonus += int(po3.get("po3_bonus", 0))
        bonus = max(-4, min(14, bonus))

        checks: list[str] = []
        if top_ob:
            checks.extend(["Valid OB ✓", "Sweep ✓", "FVG Gap ✓"])
        elif top_fvg:
            checks.extend([f"{'BISI' if is_buy else 'SIBI'} ✓", "FVG Gap ✓"])
        if po3["po3_phase"] in ("JUDAS_DISCOUNT", "JUDAS_PREMIUM"):
            checks.append("PO3 Judas ✓")
        if po3["adr_state"] == "EXHAUSTED":
            checks.append(f"ADR {int(round(po3['adr_used_pct']))}% ⚠")
        elif po3["adr_used_pct"] > 0:
            checks.append(f"ADR {int(round(po3['adr_used_pct']))}% ✓")
        if top_brk:
            checks.append("Breaker ✓")
        if ote["in_ote"]:
            checks.append(f"OTE {int(round(ote['fib_pct']))}% ✓")
        if idm_ok:
            checks.append("IDM Sweep ✓")
        if dol is not None:
            checks.append(f"DOL ${dol:.1f}")

        dist = abs(price - exact_entry) if exact_entry else 999.0
        grade = "A+" if bonus >= 9 else ("A" if bonus >= 6 else ("B" if bonus >= 3 else "NONE"))

        mag_km = (
            "មេដែក FVG កំពុងរុញចេញ" if magnet_state == "MAGNET_PUSH"
            else ("ចូលក្នុងប្រអប់ FVG" if magnet_state == "IN_FVG_ZONE" else "រង់ចាំថយប៉ះមាត់ FVG")
        )
        summary_parts = [badge]
        if checks:
            summary_parts.append(" • ".join(checks[:4]))
        if exact_entry and exact_sl:
            summary_parts.append(f"{mag_km} | E ${exact_entry:.2f} / SL ${exact_sl:.2f}")

        return {
            "ready": True,
            "bias": side if bonus >= 3 else "NONE",
            "setup_grade": grade,
            "setup_badge": badge,
            "score_bonus": bonus,
            "has_valid_ob": bool(top_ob),
            "has_fvg": bool(top_fvg or top_ob),
            "has_ifvg": bool(top_ifvg),
            "has_breaker": bool(top_brk),
            "sweep_ok": bool(top_ob or idm_ok),
            "gap_ok": bool(top_ob or top_fvg),
            "in_ote": bool(ote["in_ote"]),
            "fib_pct": ote["fib_pct"],
            "idm_swept": bool(idm_ok),
            "magnet_state": magnet_state,
            "exact_entry": exact_entry,
            "exact_sl": exact_sl,
            "dol_target": dol,
            "po3": po3,
            "dist_usd": round(dist, 2),
            "invalid_obs_filtered": invalid_cnt,
            "checklist": checks,
            "alert_summary_km": " | ".join(summary_parts),
        }

    pref = str(preferred_side or "NONE").upper()
    if pref in ("BUY", "SELL"):
        return _eval_side(pref)

    buy_res = _eval_side("BUY")
    sell_res = _eval_side("SELL")
    if buy_res["score_bonus"] > sell_res["score_bonus"]:
        return buy_res
    if sell_res["score_bonus"] > buy_res["score_bonus"]:
        return sell_res
    return buy_res if buy_res["dist_usd"] <= sell_res["dist_usd"] else sell_res