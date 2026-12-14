"""
TRI PISAL — INSTITUTIONAL ICT / SMC + DYNAMIC TRENDLINE ENGINE (V4.1)
Pure Python + NumPy (< 1.8ms, Closed-Candle Only, Zero Circular Imports, Render Free Safe):

Upgrades in V4.1:
1. Dynamic Diagonal Trendline Engine (Rising Support & Falling Resistance):
  - Connects clean Swing Lows / Swing Highs without body violations
  - Projects live trendline price (`now_px`) & detects exact `TRENDLINE_TOUCH` for M5 Sniper entries
  - Exports exact chart coordinates (`t1, p1, t2, p2`) for smcOverlay.js / Canvas drawing
2. Fixed 5M/15M ADR Floor Bug:
  - Prevents false "ADR 178%" exhaustion on lower timeframes by enforcing Gold's true daily ADR floor (>= 1.2% of price / $44+)
3. Retains Valid OB (Sweep+Gap), 3-Candle BISI/SIBI, IFVG, Breaker Blocks, OTE, IDM & PO3 Midnight Open.
4. Exports `pack_smc_for_chart()` so `reaksmey_desk.py` and `reaksmey.html` render Bull/Bear OB, FVG, CHoCH/BOS, Sweep & Liquidity directly.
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


def _detect_dynamic_trendlines(
    closed: list[dict],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    price: float,
) -> dict[str, Any]:
    """
    គណនាបន្ទាត់និន្នាការទ្រេតស្វ័យប្រវត្តិ (Rising Support Trendline & Falling Resistance Trendline)
    """
    n = len(closes)
    empty_res = {
        "bull": None,
        "bear": None,
        "bull_touch": False,
        "bear_touch": False,
        "bull_px": None,
        "bear_px": None,
    }
    if n < 18 or price <= 1000.0:
        return empty_res

    times = [int(safe_float(c.get("time"), 0)) for c in closed]
    body_lo = np.minimum(opens, closes)
    body_hi = np.maximum(opens, closes)

    piv_lo_idx: list[int] = []
    piv_hi_idx: list[int] = []
    for i in range(2, n - 2):
        if lows[i] <= np.min(lows[i - 2:i + 3]):
            piv_lo_idx.append(i)
        if highs[i] >= np.max(highs[i - 2:i + 3]):
            piv_hi_idx.append(i)

    tol_break = max(atr * 0.25, 0.65)
    touch_below = max(atr * 0.35, 1.10)
    touch_above = max(atr * 0.55, 1.85)
    last_bar_offset = float(max(0, n - 1))

    # ១) បន្ទាត់ទ្រេតឡើង (Bullish Rising Support Trendline)
    best_bull = None
    best_bull_score = -1e9
    lo_cands = piv_lo_idx[-8:]
    for a_i in range(len(lo_cands)):
        for b_i in range(a_i + 1, len(lo_cands)):
            i1, i2 = lo_cands[a_i], lo_cands[b_i]
            if (i2 - i1) < 5:
                continue
            p1, p2 = float(lows[i1]), float(lows[i2])
            if p2 <= p1 + 0.30:
                continue
            slope = (p2 - p1) / float(i2 - i1)
            idxs = np.arange(i1, n, dtype=float)
            line_vals = p1 + slope * (idxs - float(i1))
            violations = int(np.sum(body_lo[i1:n] < (line_vals - tol_break)))
            if violations > 1:
                continue

            now_px = round(p1 + slope * (last_bar_offset - float(i1)), 2)
            if now_px <= 1000.0 or abs(price - now_px) > max(atr * 5.0, 22.0):
                continue

            touches = int(np.sum(np.abs(lows[i1:n] - line_vals) <= max(atr * 0.30, 0.90)))
            dist_now = price - now_px
            near_bonus = 10.0 if (-touch_below <= dist_now <= touch_above) else 0.0
            sc = (touches * 4.0) + ((i2 - i1) * 0.15) - (violations * 5.0) + near_bonus
            if sc > best_bull_score:
                best_bull_score = sc
                best_bull = {
                    "side": "BUY",
                    "t1": times[i1],
                    "p1": round(p1, 2),
                    "t2": times[i2],
                    "p2": round(p2, 2),
                    "t_end": times[-1],
                    "now_px": now_px,
                    "touches": max(2, touches),
                    "dist_usd": round(dist_now, 2),
                    "touched": bool(-touch_below <= dist_now <= touch_above),
                }

    # ២) បន្ទាត់ទ្រេតចុះ (Bearish Falling Resistance Trendline)
    best_bear = None
    best_bear_score = -1e9
    hi_cands = piv_hi_idx[-8:]
    for a_i in range(len(hi_cands)):
        for b_i in range(a_i + 1, len(hi_cands)):
            i1, i2 = hi_cands[a_i], hi_cands[b_i]
            if (i2 - i1) < 5:
                continue
            p1, p2 = float(highs[i1]), float(highs[i2])
            if p2 >= p1 - 0.30:
                continue
            slope = (p2 - p1) / float(i2 - i1)
            idxs = np.arange(i1, n, dtype=float)
            line_vals = p1 + slope * (idxs - float(i1))
            violations = int(np.sum(body_hi[i1:n] > (line_vals + tol_break)))
            if violations > 1:
                continue

            now_px = round(p1 + slope * (last_bar_offset - float(i1)), 2)
            if now_px <= 1000.0 or abs(now_px - price) > max(atr * 5.0, 22.0):
                continue

            touches = int(np.sum(np.abs(highs[i1:n] - line_vals) <= max(atr * 0.30, 0.90)))
            dist_now = now_px - price
            near_bonus = 10.0 if (-touch_below <= dist_now <= touch_above) else 0.0
            sc = (touches * 4.0) + ((i2 - i1) * 0.15) - (violations * 5.0) + near_bonus
            if sc > best_bear_score:
                best_bear_score = sc
                best_bear = {
                    "side": "SELL",
                    "t1": times[i1],
                    "p1": round(p1, 2),
                    "t2": times[i2],
                    "p2": round(p2, 2),
                    "t_end": times[-1],
                    "now_px": now_px,
                    "touches": max(2, touches),
                    "dist_usd": round(dist_now, 2),
                    "touched": bool(-touch_below <= dist_now <= touch_above),
                }

    return {
        "bull": best_bull,
        "bear": best_bear,
        "bull_touch": bool(best_bull and best_bull["touched"]),
        "bear_touch": bool(best_bear and best_bear["touched"]),
        "bull_px": best_bull["now_px"] if best_bull else None,
        "bear_px": best_bear["now_px"] if best_bear else None,
    }


def _analyze_po3_adr_and_psych(
    candles: list[dict],
    price: float,
    atr: float,
) -> dict[str, Any]:
    """
    វិភាគ Power of 3 (NY Midnight Open), ធុងសាំង ADR ប្រចាំថ្ងៃ
    និងលេខមូលស្ថាប័ន ($00 / $50)
    """
    gold_min_adr = round(max(44.0, price * 0.0125), 1) if price > 1000.0 else 45.0
    fallback = {
        "ready": False,
        "ny_midnight_open": None,
        "today_range_usd": 0.0,
        "adr_usd": gold_min_adr,
        "adr_used_pct": 0.0,
        "adr_state": "FRESH_FUEL",
        "adr_km": "ធុងសាំង ADR៖ ធម្មតា",
        "nearest_psych": round(price / 50.0) * 50.0 if price > 1000.0 else None,
        "near_psych_magnet": False,
    }
    if not candles or len(candles) < 12 or price <= 1000.0:
        return fallback

    daily_hi: dict[int, float] = {}
    daily_lo: dict[int, float] = {}
    daily_cnt: dict[int, int] = {}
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
        daily_cnt[day_key] = daily_cnt.get(day_key, 0) + 1

        dt_utc = datetime.fromtimestamp(ts, tz=timezone.utc)
        if dt_utc.hour == 5 and dt_utc.minute == 0 and o > 1000.0:
            ny_open_px = round(o, 2)

    if ny_open_px is None and last_day_key is not None:
        for c in candles:
            ts = int(safe_float(c.get("time"), 0))
            o = safe_float(c.get("open"), 0.0)
            if ts > 0 and (ts // 86400) == last_day_key and o > 1000.0:
                ny_open_px = round(o, 2)
                break

    today_range = 0.0
    prior_ranges: list[float] = []
    if last_day_key is not None:
        today_range = round(max(0.0, daily_hi[last_day_key] - daily_lo[last_day_key]), 2)
        for dk, hi_v in daily_hi.items():
            if dk < last_day_key and daily_cnt.get(dk, 0) >= 6:
                rng = hi_v - daily_lo[dk]
                if rng >= 25.0:
                    prior_ranges.append(rng)

    if prior_ranges:
        adr_usd = round(max(gold_min_adr, min(130.0, float(np.median(prior_ranges)))), 1)
    else:
        adr_usd = round(max(gold_min_adr, min(110.0, atr * 9.0)), 1)

    adr_used_pct = round(min(150.0, (today_range / max(adr_usd, 1.0)) * 100.0), 1) if today_range > 0 else 0.0

    if adr_used_pct >= 98.0:
        adr_state = "EXHAUSTED"
        adr_km = f"អស់សាំងប្រចាំថ្ងៃ ADR {adr_used_pct:.0f}% (${today_range:.1f}/${adr_usd:.0f}) — ប្រយ័ត្នបកក្បាល"
    elif adr_used_pct >= 75.0:
        adr_state = "HIGH_USAGE"
        adr_km = f"សាំងប្រចាំថ្ងៃប្រើអស់ {adr_used_pct:.0f}% (${today_range:.1f}/${adr_usd:.0f}) — កាត់ចំណេញ TP1 + BE"
    else:
        adr_state = "FRESH_FUEL"
        adr_km = f"ធុងសាំង ADR នៅពេញ ({adr_used_pct:.0f}% | ${today_range:.1f}/${adr_usd:.0f})"

    nearest_50 = round(price / 50.0) * 50.0
    return {
        "ready": True,
        "ny_midnight_open": ny_open_px,
        "today_range_usd": today_range,
        "adr_usd": adr_usd,
        "adr_used_pct": adr_used_pct,
        "adr_state": adr_state,
        "adr_km": adr_km,
        "nearest_psych": round(nearest_50, 2),
        "near_psych_magnet": abs(price - nearest_50) <= 3.5,
    }


def _eval_po3_and_psych_for_side(
    po3_base: dict[str, Any],
    side: str,
    price: float,
    exact_entry: float | None,
    exact_sl: float | None,
) -> dict[str, Any]:
    ny_open = po3_base.get("ny_midnight_open")
    adr_usd = safe_float(po3_base.get("adr_usd"), 48.0)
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
                po3_km = f"PO3 មាស៖ ក្រោម NY Midnight Open (${ny_open:.1f})"
            elif diff >= adr_usd * 0.70:
                po3_phase = "LATE_DISTRIBUTION"
                po3_bonus = -2
                po3_km = f"PO3 ចុងរលក៖ លើ NY Midnight Open +${diff:.1f}"
            else:
                po3_phase = "EXPANSION"
                po3_bonus = 1
                po3_km = f"PO3 Expansion (${ny_open:.1f} | +${diff:.1f})"
        else:
            if price >= ny_open - 1.5:
                po3_phase = "JUDAS_PREMIUM"
                po3_bonus = 4
                po3_km = f"PO3 មាស៖ លើ NY Midnight Open (${ny_open:.1f})"
            elif (-diff) >= adr_usd * 0.70:
                po3_phase = "LATE_DISTRIBUTION"
                po3_bonus = -2
                po3_km = f"PO3 ចុងរលក៖ ក្រោម NY Midnight Open -${abs(diff):.1f}"
            else:
                po3_phase = "EXPANSION"
                po3_bonus = 1
                po3_km = f"PO3 Expansion (${ny_open:.1f} | -${abs(diff):.1f})"

    if adr_state == "EXHAUSTED":
        po3_bonus -= 2

    ref_entry = exact_entry or price
    psych_entry = round(ref_entry / 50.0) * 50.0
    entry_near_psych = abs(ref_entry - psych_entry) <= 2.2
    sl_round_trap = False
    psych_note_km = ""

    if exact_sl and exact_sl > 1000.0:
        psych_sl = round(exact_sl / 50.0) * 50.0
        if abs(exact_sl - psych_sl) <= 1.8:
            sl_round_trap = True
            psych_note_km = f"SL កៀកលេខមូល ${psych_sl:.0f}"
    if not psych_note_km and entry_near_psych:
        psych_note_km = f"Entry ក្បែរលេខមូល ${psych_entry:.0f}"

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
    closed: list[dict],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    spread: float,
    price: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    n = len(closes)
    times = [int(safe_float(c.get("time"), 0)) for c in closed]
    bisi_list: list[dict[str, Any]] = []
    sibi_list: list[dict[str, Any]] = []
    bull_ifvg: list[dict[str, Any]] = []
    bear_ifvg: list[dict[str, Any]] = []

    min_gap = max(0.30, atr * 0.14)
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
                    "kind": "bull",
                    "idx": i,
                    "start_time": times[i - 1],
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
                        "kind": "bear",
                        "start_time": times[i - 1],
                        "top": entry_px,
                        "bottom": round(h1, 2),
                        "entry_3rd": round(h1, 2),
                        "sl_1st": round(l3 + sl_buf, 2),
                        "dist_usd": round(abs(price - h1), 2),
                    })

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
                    "kind": "bear",
                    "idx": i,
                    "start_time": times[i - 1],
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
                        "kind": "bull",
                        "start_time": times[i - 1],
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
    closed: list[dict],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    spread: float,
    price: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int]:
    n = len(closes)
    times = [int(safe_float(c.get("time"), 0)) for c in closed]
    valid_bull: list[dict[str, Any]] = []
    valid_bear: list[dict[str, Any]] = []
    bull_breakers: list[dict[str, Any]] = []
    bear_breakers: list[dict[str, Any]] = []
    invalid_rejected = 0

    min_gap = max(0.28, atr * 0.12)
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

        if c_ob < o_ob and c_nxt > o_nxt and body_nxt >= atr * 0.55 and c_nxt > h_ob:
            sweep_ok = l_ob < prev_lo
            gap_ok = (l_3 - h_ob) >= min_gap
            unmitigated = not (len(sub_closes) > 0 and np.any(sub_closes < l_ob))

            if sweep_ok and gap_ok and unmitigated:
                valid_bull.append({
                    "type": "VALID_BULL_OB",
                    "side": "BUY",
                    "label": "OB",
                    "idx": i,
                    "start_time": times[i],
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
                    "start_time": times[i],
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(l_ob, 2),
                    "sl_exact": round(h_ob + sl_buf, 2),
                    "dist_usd": round(abs(price - l_ob), 2),
                })
            elif unmitigated:
                invalid_rejected += 1

        if c_ob > o_ob and c_nxt < o_nxt and body_nxt >= atr * 0.55 and c_nxt < l_ob:
            sweep_ok = h_ob > prev_hi
            gap_ok = (l_ob - h_3) >= min_gap
            unmitigated = not (len(sub_closes) > 0 and np.any(sub_closes > h_ob))

            if sweep_ok and gap_ok and unmitigated:
                valid_bear.append({
                    "type": "VALID_BEAR_OB",
                    "side": "SELL",
                    "label": "OB",
                    "idx": i,
                    "start_time": times[i],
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
                    "start_time": times[i],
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
    closed: list[dict],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    price: float,
) -> dict[str, Any]:
    n = len(closes)
    times = [int(safe_float(c.get("time"), 0)) for c in closed]
    tol = max(0.75, atr * 0.22)
    piv_hi: list[tuple[int, float]] = []
    piv_lo: list[tuple[int, float]] = []

    for i in range(max(2, n - 40), n - 2):
        if highs[i] >= np.max(highs[i - 2:i + 3]):
            piv_hi.append((i, float(highs[i])))
        if lows[i] <= np.min(lows[i - 2:i + 3]):
            piv_lo.append((i, float(lows[i])))

    eqh_px = None
    eqh_time = times[-1] if times else 0
    for a in range(len(piv_hi)):
        for b in range(a + 1, len(piv_hi)):
            if abs(piv_hi[a][1] - piv_hi[b][1]) <= tol:
                cand = round(max(piv_hi[a][1], piv_hi[b][1]), 2)
                if cand > price + atr * 0.4 and (eqh_px is None or cand < eqh_px):
                    eqh_px = cand
                    eqh_time = times[piv_hi[a][0]]

    eql_px = None
    eql_time = times[-1] if times else 0
    for a in range(len(piv_lo)):
        for b in range(a + 1, len(piv_lo)):
            if abs(piv_lo[a][1] - piv_lo[b][1]) <= tol:
                cand = round(min(piv_lo[a][1], piv_lo[b][1]), 2)
                if cand < price - atr * 0.4 and (eql_px is None or cand > eql_px):
                    eql_px = cand
                    eql_time = times[piv_lo[a][0]]

    idm_buy = False
    idm_sell = False
    sweep_events: list[dict[str, Any]] = []
    if n >= 12:
        prior_lo = float(np.min(lows[-12:-4]))
        prior_hi = float(np.max(highs[-12:-4]))
        recent_lo_idx = int(np.argmin(lows[-4:])) + (n - 4)
        recent_hi_idx = int(np.argmax(highs[-4:])) + (n - 4)
        recent_lo = float(lows[recent_lo_idx])
        recent_hi = float(highs[recent_hi_idx])
        last_c = float(closes[-1])
        if recent_lo < prior_lo and last_c > prior_lo:
            idm_buy = True
            sweep_events.append({
                "kind": "SSL",
                "label": "SWEEP",
                "price": round(prior_lo, 2),
                "sweep_price": round(recent_lo, 2),
                "start_time": times[max(0, n - 12)],
                "time": times[recent_lo_idx],
            })
        if recent_hi > prior_hi and last_c < prior_hi:
            idm_sell = True
            sweep_events.append({
                "kind": "BSL",
                "label": "SWEEP",
                "price": round(prior_hi, 2),
                "sweep_price": round(recent_hi, 2),
                "start_time": times[max(0, n - 12)],
                "time": times[recent_hi_idx],
            })

    liq_pools: list[dict[str, Any]] = []
    if eqh_px is not None:
        liq_pools.append({"kind": "EQH", "label": "EQH $$$", "price": eqh_px, "time": eqh_time})
    elif piv_hi:
        top_hi = max(piv_hi, key=lambda x: x[1])
        if top_hi[1] > price:
            liq_pools.append({"kind": "BSL", "label": "BSL $$$", "price": round(top_hi[1], 2), "time": times[top_hi[0]]})

    if eql_px is not None:
        liq_pools.append({"kind": "EQL", "label": "EQL $$$", "price": eql_px, "time": eql_time})
    elif piv_lo:
        bot_lo = min(piv_lo, key=lambda x: x[1])
        if bot_lo[1] < price:
            liq_pools.append({"kind": "SSL", "label": "SSL $$$", "price": round(bot_lo[1], 2), "time": times[bot_lo[0]]})

    return {
        "eqh_target": eqh_px,
        "eql_target": eql_px,
        "idm_buy_swept": idm_buy,
        "idm_sell_swept": idm_sell,
        "sweeps": sweep_events,
        "liquidity": liq_pools,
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
        "trendline_touch": False,
        "trendlines": {"bull": None, "bear": None, "bull_touch": False, "bear_touch": False},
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
        "alert_summary_km": "មិនទាន់មាន Valid OB, Trendline ឬ BISI/SIBI ច្បាស់លាស់",
        "chart_layers": {
            "demand_blocks": [],
            "supply_blocks": [],
            "fvgs": [],
            "breaks": [],
            "sweeps": [],
            "liquidity": [],
            "trendlines": {"bull": None, "bear": None},
        },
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
    trendlines = _detect_dynamic_trendlines(closed, opens, highs, lows, closes, atr, price)
    bisi_list, sibi_list, bull_ifvg, bear_ifvg = _detect_fvg_and_ifvg(closed, opens, highs, lows, closes, atr, spread, price)
    valid_bull_ob, valid_bear_ob, bull_brk, bear_brk, invalid_cnt = _detect_strict_valid_obs_and_breakers(
        closed, opens, highs, lows, closes, atr, spread, price
    )
    liq = _detect_eqh_eql_and_inducement(closed, highs, lows, closes, atr, price)

    # រៀបចំ CHoCH / BOS array សម្រាប់គូរលើក្រាហ្វិក
    times = [int(safe_float(c.get("time"), 0)) for c in closed]
    breaks_out: list[dict[str, Any]] = []
    prev_sh = float(np.max(highs[-16:-4])) if len(highs) >= 16 else float(np.max(highs))
    prev_sl = float(np.min(lows[-16:-4])) if len(lows) >= 16 else float(np.min(lows))
    last_c = float(closes[-1])
    if last_c > prev_sh:
        is_ch = float(closes[-4]) < prev_sl
        breaks_out.append({
            "type": "CHOCH_UP" if is_ch else "BOS_UP",
            "label": "CHoCH ↑" if is_ch else "BOS ↑",
            "price": round(prev_sh, 2),
            "start_time": times[max(0, len(times) - 14)],
            "end_time": times[-1],
        })
    elif last_c < prev_sl:
        is_ch = float(closes[-4]) > prev_sh
        breaks_out.append({
            "type": "CHOCH_DN" if is_ch else "BOS_DN",
            "label": "CHoCH ↓" if is_ch else "BOS ↓",
            "price": round(prev_sl, 2),
            "start_time": times[max(0, len(times) - 14)],
            "end_time": times[-1],
        })

    def _eval_side(side: str) -> dict[str, Any]:
        is_buy = side == "BUY"
        obs = valid_bull_ob if is_buy else valid_bear_ob
        fvgs = bisi_list if is_buy else sibi_list
        ifvgs = bull_ifvg if is_buy else bear_ifvg
        brks = bull_brk if is_buy else bear_brk
        idm_ok = liq["idm_buy_swept"] if is_buy else liq["idm_sell_swept"]
        dol = liq["eqh_target"] if is_buy else liq["eql_target"]
        tl = trendlines["bull"] if is_buy else trendlines["bear"]
        tl_touch = bool(tl and tl.get("touched"))

        top_ob = obs[0] if obs else None
        top_fvg = fvgs[0] if fvgs else None
        top_ifvg = ifvgs[0] if ifvgs else None
        top_brk = brks[0] if brks else None

        exact_entry = None
        exact_sl = None
        badge = "NO_SMC_POI"
        magnet_state = "NONE"

        if tl_touch and (top_ob or top_fvg):
            exact_entry = round(tl["now_px"], 2)
            exact_sl = (top_ob["sl_exact"] if top_ob else top_fvg["sl_1st"])
            badge = "TRENDLINE+FVG"
            magnet_state = "IN_FVG_ZONE"
        elif top_ob:
            exact_entry = top_ob["entry_edge"]
            exact_sl = top_ob["sl_exact"]
            badge = "VALID OB+BISI" if is_buy else "VALID OB+SIBI"
            magnet_state = top_fvg["magnet_state"] if top_fvg else "MAGNET_PULL"
        elif top_fvg:
            exact_entry = top_fvg["entry_3rd"]
            exact_sl = top_fvg["sl_1st"]
            badge = "BISI (FVG)" if is_buy else "SIBI (FVG)"
            magnet_state = top_fvg["magnet_state"]
        elif tl_touch:
            exact_entry = round(tl["now_px"], 2)
            exact_sl = round((tl["now_px"] - max(atr * 1.4, 3.8)) if is_buy else (tl["now_px"] + max(atr * 1.4, 3.8)), 2)
            badge = "TRENDLINE BOUNCE"
            magnet_state = "MAGNET_PUSH"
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

        if tl_touch:
            bonus += 5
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

        bonus += int(po3.get("po3_bonus", 0))
        bonus = max(-4, min(15, bonus))

        checks: list[str] = []
        if tl_touch:
            checks.append(f"Trendline ${tl['now_px']:.1f} ✓")
        if top_ob:
            checks.extend(["Valid OB ✓", "Sweep ✓", "FVG Gap ✓"])
        elif top_fvg:
            checks.extend([f"{'BISI' if is_buy else 'SIBI'} ✓", "FVG Gap ✓"])
        if po3["po3_phase"] in ("JUDAS_DISCOUNT", "JUDAS_PREMIUM"):
            checks.append("PO3 Judas ✓")
        if po3["adr_used_pct"] > 0:
            checks.append(f"ADR {int(round(po3['adr_used_pct']))}% {'⚠' if po3['adr_state'] == 'EXHAUSTED' else '✓'}")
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
            "ប៉ះបន្ទាត់ទ្រេត + FVG ត្រៀមលោត" if (tl_touch and (top_ob or top_fvg))
            else ("ប៉ះបន្ទាត់និន្នាការទ្រេត" if tl_touch
                  else ("មេដែក FVG កំពុងរុញចេញ" if magnet_state == "MAGNET_PUSH"
                        else ("ចូលក្នុងប្រអប់ FVG" if magnet_state == "IN_FVG_ZONE" else "រង់ចាំថយប៉ះមាត់ FVG")))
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
            "trendline_touch": tl_touch,
            "trendlines": trendlines,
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
            "chart_layers": {
                "demand_blocks": valid_bull_ob[:2],
                "supply_blocks": valid_bear_ob[:2],
                "fvgs": (bisi_list[:2] + sibi_list[:2]),
                "breaks": breaks_out,
                "sweeps": liq["sweeps"][-3:],
                "liquidity": liq["liquidity"],
                "trendlines": {"bull": trendlines["bull"], "bear": trendlines["bear"]},
            },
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


def pack_smc_for_chart(candles: list[dict], price: float, spread: float = 0.25, existing_smc: dict | None = None) -> dict[str, Any]:
    """ជួយបំបែកទិន្នន័យ SMC សម្រាប់បញ្ជូនទៅ _pack_chart() ក្នុង reaksmey_desk.py"""
    setup = analyze_ict_smc_setup(candles, price, spread)
    layers = setup.get("chart_layers") or {}
    ex = existing_smc or {}
    return {
        "bias": setup.get("bias", ex.get("bias", "NEUTRAL")),
        "setup_badge": setup.get("setup_badge", "NO_SMC_POI"),
        "demand_blocks": layers.get("demand_blocks") or ex.get("demand_blocks") or [],
        "supply_blocks": layers.get("supply_blocks") or ex.get("supply_blocks") or [],
        "fvgs": layers.get("fvgs") or ex.get("fvgs") or [],
        "breaks": layers.get("breaks") or ex.get("breaks") or [],
        "sweeps": layers.get("sweeps") or ex.get("sweeps") or [],
        "liquidity": layers.get("liquidity") or ex.get("liquidity") or [],
        "trendlines": layers.get("trendlines") or {"bull": None, "bear": None},
    }