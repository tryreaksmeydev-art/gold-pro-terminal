"""
TRI PISAL — INSTITUTIONAL ICT / SMC MASTER ENGINE (V1)
Pure Python + NumPy (< 1.2ms, Closed-Candle Only, Zero Circular Imports, Render Free Safe):

Implements the 7 Core Institutional Pro Trader Concepts:
1. Strict Valid vs Invalid Order Block Validator:
   - Requires Liquidity Sweep of previous candle high/low (Sweep ✓)
   - Requires adjacent Imbalance / FVG Gap (Gap ✓) — No Gap = INVALID OB
   - Requires Displacement body & unmitigated status
2. Exact 3-Candle BISI (Bullish FVG) & SIBI (Bearish FVG) Engine:
   - Bullish Entry = Low of 3rd candle (top edge of FVG), Exact SL = Below Low of 1st candle
   - Bearish Entry = High of 3rd candle (bottom edge of FVG), Exact SL = Above High of 1st candle
   - Tracks Magnet State: MAGNET_PULL (retracing into FVG) vs MAGNET_PUSH (rejecting out of FVG)
3. Inversion FVG (IFVG): Failed FVG flipping into high-probability support/resistance.
4. OTE (Optimal Trade Entry — Fibonacci 0.618–0.786) & Premium/Discount alignment.
5. Draw on Liquidity (EQH / EQL): Equal Highs / Equal Lows institutional TP magnets.
6. Inducement (IDM) Sweep Detection: Confirms retail stop-hunt before real institutional move.
7. Crisp Institutional Alert Card: Replaces noisy paragraphs with high-signal checklist badges.
"""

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


def _detect_fvg_and_ifvg(
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    spread: float,
    price: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    ស្កេនរក BISI (Bullish FVG), SIBI (Bearish FVG) និង Inversion FVG (IFVG) តាមក្បួនទៀន ៣ ដើមពិតប្រាកដ
    """
    n = len(closes)
    bisi_list: list[dict[str, Any]] = []
    sibi_list: list[dict[str, Any]] = []
    bull_ifvg: list[dict[str, Any]] = []
    bear_ifvg: list[dict[str, Any]] = []

    min_gap = max(0.35, atr * 0.14)
    sl_buf = max(spread * 1.4, 0.35)
    start_idx = max(1, n - 45)

    for i in range(start_idx, n - 1):
        # ទៀនទី ១ = i-1, ទៀនទី ២ (Displacement) = i, ទៀនទី ៣ = i+1
        h1, l1 = float(highs[i - 1]), float(lows[i - 1])
        o2, c2 = float(opens[i]), float(closes[i])
        h3, l3 = float(highs[i + 1]), float(lows[i + 1])
        body2 = abs(c2 - o2)

        sub_lows = lows[i + 2:] if (i + 2) < n else np.array([])
        sub_highs = highs[i + 2:] if (i + 2) < n else np.array([])
        sub_closes = closes[i + 2:] if (i + 2) < n else np.array([])

        # 1) BISI (Bullish FVG): Low នៃទៀនទី ៣ > High នៃទៀនទី ១
        if c2 > o2 and l3 > h1 and (l3 - h1) >= min_gap and body2 >= atr * 0.45:
            broken_down = bool(len(sub_closes) > 0 and np.any(sub_closes < h1))
            touched = bool(len(sub_lows) > 0 and np.min(sub_lows) <= l3)
            entry_px = round(l3, 2)             # មាត់លើ FVG (Low ទៀនទី ៣)
            ce_px = round((l3 + h1) / 2.0, 2)   # 50% CE
            sl_px = round(l1 - sl_buf, 2)       # ក្រោម Low ទៀនទី ១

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
                # ទៀនបិទទម្លុះ BISI ចុះក្រោម -> ក្លាយជា Bearish IFVG (ជញ្ជាំងទប់ SELL)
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

        # 2) SIBI (Bearish FVG): High នៃទៀនទី ៣ < Low នៃទៀនទី ១
        if c2 < o2 and h3 < l1 and (l1 - h3) >= min_gap and body2 >= atr * 0.45:
            broken_up = bool(len(sub_closes) > 0 and np.any(sub_closes > l1))
            touched = bool(len(sub_highs) > 0 and np.max(sub_highs) >= h3)
            entry_px = round(h3, 2)             # មាត់ក្រោម FVG (High ទៀនទី ៣)
            ce_px = round((l1 + h3) / 2.0, 2)   # 50% CE
            sl_px = round(h1 + sl_buf, 2)       # លើ High ទៀនទី ១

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
                # ទៀនបិទទម្លុះ SIBI ឡើងលើ -> ក្លាយជា Bullish IFVG (ជញ្ជាំងទ្រ BUY)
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


def _detect_strict_valid_obs(
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    spread: float,
    price: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """
    តម្រង VALID ORDER BLOCK ដាច់ខាតតាមក្បួនស្ថាប័ន៖
    1. Liquidity Sweep ✓: ទៀន OB ត្រូវតែទម្លុះបោស High/Low នៃទៀនមុន
    2. Imbalance / Gap ✓: ត្រូវតែមាន FVG Gap នៅជាប់ OB (គ្មាន Gap = INVALID OB ✗)
    3. Displacement ✓: ទៀនបន្ទាប់ត្រូវរុញចេញខ្លាំង (>= 0.60x ATR)
    """
    n = len(closes)
    valid_bull: list[dict[str, Any]] = []
    valid_bear: list[dict[str, Any]] = []
    invalid_rejected = 0

    min_gap = max(0.30, atr * 0.12)
    sl_buf = max(spread * 1.4, 0.35)
    start_idx = max(2, n - 45)

    for i in range(start_idx, n - 2):
        o_ob, h_ob, l_ob, c_ob = float(opens[i]), float(highs[i]), float(lows[i]), float(closes[i])
        o_nxt, c_nxt = float(opens[i + 1]), float(closes[i + 1])
        h_3, l_3 = float(highs[i + 2]), float(lows[i + 2])
        body_nxt = abs(c_nxt - o_nxt)

        prev_lo = float(np.min(lows[max(0, i - 2):i]))
        prev_hi = float(np.max(highs[max(0, i - 2):i]))

        sub_closes = closes[i + 3:] if (i + 3) < n else np.array([])

        # --- Bullish OB Candidate (ទៀនក្រហមចុងក្រោយ មុនហក់ឡើងខ្លាំង) ---
        if c_ob < o_ob and c_nxt > o_nxt and body_nxt >= atr * 0.60 and c_nxt > h_ob:
            sweep_ok = l_ob < prev_lo             # បោស Liquidity បាតទៀនមុន
            gap_ok = (l_3 - h_ob) >= min_gap      # មាន FVG Gap នៅជាប់ OB
            unmitigated = not (len(sub_closes) > 0 and np.any(sub_closes < l_ob))

            if sweep_ok and gap_ok and unmitigated:
                valid_bull.append({
                    "type": "VALID_BULL_OB",
                    "side": "BUY",
                    "idx": i,
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(l_3, 2),          # មាត់លើ FVG ជាប់ OB (Entry ស្អាតបំផុត)
                    "ob_open": round(o_ob, 2),
                    "sl_exact": round(l_ob - sl_buf, 2),  # ក្រោមបាតទៀន OB (ទៀនទី ១)
                    "gap_usd": round(l_3 - h_ob, 2),
                    "sweep_ok": True,
                    "gap_ok": True,
                    "dist_usd": round(abs(price - l_3), 2),
                })
            elif unmitigated:
                invalid_rejected += 1

        # --- Bearish OB Candidate (ទៀនបៃតងចុងក្រោយ មុនធ្លាក់ចុះខ្លាំង) ---
        if c_ob > o_ob and c_nxt < o_nxt and body_nxt >= atr * 0.60 and c_nxt < l_ob:
            sweep_ok = h_ob > prev_hi             # បោស Liquidity កំពូលទៀនមុន
            gap_ok = (l_ob - h_3) >= min_gap      # មាន FVG Gap នៅជាប់ OB
            unmitigated = not (len(sub_closes) > 0 and np.any(sub_closes > h_ob))

            if sweep_ok and gap_ok and unmitigated:
                valid_bear.append({
                    "type": "VALID_BEAR_OB",
                    "side": "SELL",
                    "idx": i,
                    "top": round(h_ob, 2),
                    "bottom": round(l_ob, 2),
                    "entry_edge": round(h_3, 2),          # មាត់ក្រោម FVG ជាប់ OB
                    "ob_open": round(o_ob, 2),
                    "sl_exact": round(h_ob + sl_buf, 2),  # លើកំពូលទៀន OB (ទៀនទី ១)
                    "gap_usd": round(l_ob - h_3, 2),
                    "sweep_ok": True,
                    "gap_ok": True,
                    "dist_usd": round(abs(price - h_3), 2),
                })
            elif unmitigated:
                invalid_rejected += 1

    valid_bull.sort(key=lambda x: (x["dist_usd"], -x["idx"]))
    valid_bear.sort(key=lambda x: (x["dist_usd"], -x["idx"]))
    return valid_bull, valid_bear, invalid_rejected


def _detect_eqh_eql_and_inducement(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    atr: float,
    price: float,
) -> dict[str, Any]:
    """
    ស្កេនរក EQH / EQL (Draw on Liquidity - គោលដៅ TP) និង Inducement (IDM) Sweep
    """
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

    # Inducement (IDM) Sweep ក្នុង 6 ទៀនបិទចុងក្រោយ
    idm_buy = False
    idm_sell = False
    if n >= 12:
        prior_lo = float(np.min(lows[-12:-4]))
        prior_hi = float(np.max(highs[-12:-4]))
        recent_lo = float(np.min(lows[-4:]))
        recent_hi = float(np.max(highs[-4:]))
        last_c = float(closes[-1])
        # បោសបាតខ្លីហើយបិទឡើងវិញ -> IDM Sweep សម្រាប់ BUY
        if recent_lo < prior_lo and last_c > prior_lo:
            idm_buy = True
        # បោសកំពូលខ្លីហើយបិទធ្លាក់វិញ -> IDM Sweep សម្រាប់ SELL
        if recent_hi > prior_hi and last_c < prior_hi:
            idm_sell = True

    return {
        "eqh_target": eqh_px,
        "eql_target": eql_px,
        "idm_buy_swept": idm_buy,
        "idm_sell_swept": idm_sell,
    }


def _compute_ote_status(highs: np.ndarray, lows: np.ndarray, entry_px: float, side: str) -> dict[str, Any]:
    """គណនាតំបន់មាស OTE (Fibonacci 61.8% – 78.6%) លើ Dealing Range 36 ទៀនចុងក្រោយ"""
    if len(highs) < 10 or entry_px <= 1000.0 or side not in ("BUY", "SELL"):
        return {"in_ote": False, "in_zone": False, "fib_pct": 50.0}

    hi = float(np.max(highs[-36:]))
    lo = float(np.min(lows[-36:]))
    span = max(hi - lo, 2.0)

    if side == "BUY":
        # Retracement ពីកំពូលចុះមកបាត (61.8% ដល់ 78.6%)
        retrace = ((hi - entry_px) / span) * 100.0
        in_ote = 58.0 <= retrace <= 82.0
        in_discount = retrace >= 50.0
        return {"in_ote": in_ote, "in_zone": in_discount, "fib_pct": round(max(0.0, min(100.0, retrace)), 1)}

    # Retracement ពីបាតឡើងទៅកំពូល
    retrace = ((entry_px - lo) / span) * 100.0
    in_ote = 58.0 <= retrace <= 82.0
    in_premium = retrace >= 50.0
    return {"in_ote": in_ote, "in_zone": in_premium, "fib_pct": round(max(0.0, min(100.0, retrace)), 1)}


def analyze_ict_smc_setup(
    candles: list[dict],
    price: float,
    spread: float = 0.25,
    preferred_side: str = "NONE",
) -> dict[str, Any]:
    """
    ម៉ាស៊ីនវិភាគ ICT/SMC ពេញលេញលើទៀនបិទរួច (Closed Candles Only — មិនញ័រលោតដូរតាម Tick)
    """
    fallback = {
        "ready": False,
        "bias": "NONE",
        "setup_grade": "NONE",
        "setup_badge": "NO_SMC_POI",
        "score_bonus": 0,
        "has_valid_ob": False,
        "has_fvg": False,
        "has_ifvg": False,
        "sweep_ok": False,
        "gap_ok": False,
        "in_ote": False,
        "idm_swept": False,
        "magnet_state": "NONE",
        "exact_entry": None,
        "exact_sl": None,
        "dol_target": None,
        "invalid_obs_filtered": 0,
        "checklist": [],
        "alert_summary_km": "មិនទាន់មាន Valid OB ឬ BISI/SIBI ច្បាស់លាស់",
    }
    if not candles or len(candles) < 20 or price <= 1000.0:
        return fallback

    closed = candles[:-1][-65:]
    if len(closed) < 15:
        return fallback

    opens = np.array([safe_float(c.get("open"), price) for c in closed], dtype=float)
    highs = np.array([safe_float(c.get("high"), price) for c in closed], dtype=float)
    lows = np.array([safe_float(c.get("low"), price) for c in closed], dtype=float)
    closes = np.array([safe_float(c.get("close"), price) for c in closed], dtype=float)
    if np.any(closes <= 1000.0):
        return fallback

    atr = _calc_atr14(highs, lows, closes)
    bisi_list, sibi_list, bull_ifvg, bear_ifvg = _detect_fvg_and_ifvg(opens, highs, lows, closes, atr, spread, price)
    valid_bull_ob, valid_bear_ob, invalid_cnt = _detect_strict_valid_obs(opens, highs, lows, closes, atr, spread, price)
    liq = _detect_eqh_eql_and_inducement(highs, lows, closes, atr, price)

    # រើស Setup ខ្លាំងបំផុតតាមទិសដែលត្រូវការ (ឬទិសដែលជិតតម្លៃបច្ចុប្បន្នបំផុត)
    def _eval_side(side: str) -> dict[str, Any]:
        is_buy = side == "BUY"
        obs = valid_bull_ob if is_buy else valid_bear_ob
        fvgs = bisi_list if is_buy else sibi_list
        ifvgs = bull_ifvg if is_buy else bear_ifvg
        idm_ok = liq["idm_buy_swept"] if is_buy else liq["idm_sell_swept"]
        dol = liq["eqh_target"] if is_buy else liq["eql_target"]

        top_ob = obs[0] if obs else None
        top_fvg = fvgs[0] if fvgs else None
        top_ifvg = ifvgs[0] if ifvgs else None

        # កំណត់ Entry & SL តាមក្បួនទៀន ៣ ដើមពិតប្រាកដ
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
        elif top_ifvg:
            exact_entry = top_ifvg["entry_3rd"]
            exact_sl = top_ifvg["sl_1st"]
            badge = "BULL IFVG" if is_buy else "BEAR IFVG"
            magnet_state = "MAGNET_PUSH"

        ote = _compute_ote_status(highs, lows, exact_entry or price, side)

        # គណនាពិន្ទុបន្ថែមសម្រាប់ Master Fusion (0 ដល់ +12)
        bonus = 0
        if top_ob:
            bonus += 6       # Valid OB (មានទាំង Liquidity Sweep + FVG Gap)
        elif top_fvg:
            bonus += 4       # BISI / SIBI ស្អាត
        elif top_ifvg:
            bonus += 3       # Inversion FVG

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

        # បង្កើត Checklist ខ្លីៗ ច្បាស់ៗ (សម្រាប់សារជូនដំណឹង & UI)
        checks: list[str] = []
        if top_ob:
            checks.append("Valid OB ✓")
            checks.append("Sweep ✓")
            checks.append("FVG Gap ✓")
        elif top_fvg:
            checks.append(f"{'BISI' if is_buy else 'SIBI'} ✓")
            checks.append("FVG Gap ✓")
        if top_ifvg:
            checks.append("IFVG ✓")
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
            "score_bonus": min(12, bonus),
            "has_valid_ob": bool(top_ob),
            "has_fvg": bool(top_fvg or top_ob),
            "has_ifvg": bool(top_ifvg),
            "sweep_ok": bool(top_ob),
            "gap_ok": bool(top_ob or top_fvg),
            "in_ote": bool(ote["in_ote"]),
            "fib_pct": ote["fib_pct"],
            "idm_swept": bool(idm_ok),
            "magnet_state": magnet_state,
            "exact_entry": exact_entry,
            "exact_sl": exact_sl,
            "dol_target": dol,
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