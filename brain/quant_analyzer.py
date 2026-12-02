import pandas as pd
from .utils import safe_float

# ពិដាន SL ស្តង់ដារតាម Timeframe (ពង្រឹង 1H & 4H ឱ្យមុត មាន R:R ខ្ពស់ និងការពារការបោសសរសៃ)
_TF_SL_BOUNDS: dict[str, tuple[float, float]] = {
    "1m": (1.80, 4.50),
    "5m": (2.20, 7.20),
    "15m": (2.80, 10.50),
    "1h": (4.50, 13.50),
    "4h": (7.00, 20.00),
    "1d": (11.00, 32.00),
}

# ចម្ងាយអតិបរមានៃ Limit Entry ពីតម្លៃផ្សារពិត (ការពារដាច់ខាតកុំឱ្យ Limit លោតទៅឆ្ងាយ $30+ ដូចមុន)
_TF_MAX_LIMIT_DIST: dict[str, tuple[float, float]] = {
    # (atr_multiplier, hard_cap_usd)
    "1m": (0.65, 2.80),
    "5m": (0.70, 4.50),
    "15m": (0.75, 6.80),
    "1h": (0.75, 10.50),
    "4h": (0.80, 16.00),
    "1d": (0.85, 24.00),
}


def _get_smc_zones(smc: dict) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """ទាញយក Bullish OB, Bearish OB, Bullish FVG, Bearish FVG ដោយគាំទ្រទាំង Schema ថ្មី និងចាស់"""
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
            safe_float(b.get("strength"), 50.0),
        ),
        reverse=True,
    )
    bear_obs.sort(
        key=lambda b: (
            int(not b.get("mitigated", False)),
            int(bool(b.get("has_fvg", False))),
            safe_float(b.get("strength"), 50.0),
        ),
        reverse=True,
    )
    return bull_obs, bear_obs, fvg_bull, fvg_bear


def analyze_microstructure(
    candles: list,
    price: float,
    ema20: float,
    ema50: float,
    atr_val: float,
    smc: dict,
    order_flow: dict | None = None,
) -> dict:
    res = {
        "buy_pts": 0, "sell_pts": 0,
        "notes_buy": [], "notes_sell": [],
        "bull_reversal": False, "bear_reversal": False,
        "close_confirmed_buy": False, "close_confirmed_sell": False,
        "buy_pressure_pct": 50,
        "falling_knife": False, "rising_rocket": False,
        "in_bullish_ob": None, "in_bearish_ob": None,
        "in_bullish_fvg": None, "in_bearish_fvg": None,
        "ob_fvg_confluence": None,
        "recent_choch_side": "NONE",
        "recent_bos_side": "NONE",
        "sweep_note": None, "climax": None,
    }
    if not candles or len(candles) < 8:
        return res

    c0, c1, c2 = candles[-1], candles[-2], candles[-3]
    o0, h0, l0, cl0 = safe_float(c0.get("open")), safe_float(c0.get("high")), safe_float(c0.get("low")), safe_float(c0.get("close"), price)
    o1, h1, l1, cl1 = safe_float(c1.get("open")), safe_float(c1.get("high")), safe_float(c1.get("low")), safe_float(c1.get("close"))
    o2, h2, l2, cl2 = safe_float(c2.get("open")), safe_float(c2.get("high")), safe_float(c2.get("low")), safe_float(c2.get("close"))
    if h1 <= 0 or l1 <= 0 or h1 < l1:
        return res

    # 0) Buy/Sell Pressure (%)
    if order_flow and int(order_flow.get("trades_count", 0)) >= 15:
        buy_press = int(round(max(0.0, min(100.0, safe_float(order_flow.get("buy_pct"), 50.0)))))
    else:
        buy_vol, tot_vol = 0.0, 0.0
        for c in candles[-5:]:
            ch, cl_l, cc = safe_float(c.get("high")), safe_float(c.get("low")), safe_float(c.get("close"))
            rng = max(ch - cl_l, 0.01)
            wt = max(safe_float(c.get("volume"), 0.0), rng)
            buy_vol += max(0.0, min(1.0, (cc - cl_l) / rng)) * wt
            tot_vol += wt
        buy_press = int(round((buy_vol / tot_vol) * 100)) if tot_vol > 0 else 50

    res["buy_pressure_pct"] = buy_press
    if buy_press >= 60:
        res["buy_pts"] += 7
        res["notes_buy"].append(f"កម្លាំងលុយទិញឈ្នះ ({buy_press}%)")
    elif buy_press <= 40:
        res["sell_pts"] += 7
        res["notes_sell"].append(f"កម្លាំងលុយលក់ឈ្នះ ({100 - buy_press}%)")

    rng1 = max(h1 - l1, 0.01)
    body1 = abs(cl1 - o1)
    up_wick1 = h1 - max(o1, cl1)
    lo_wick1 = min(o1, cl1) - l1
    close_pos1 = (cl1 - l1) / rng1

    rng0 = max(h0 - l0, 0.01)
    up_wick0 = h0 - max(o0, cl0)
    lo_wick0 = min(o0, cl0) - l0

    atr_ref = max(safe_float(atr_val, 2.0), 0.6)
    c1_green, c1_red = cl1 > o1, cl1 < o1
    c0_green, c0_red = cl0 > o0, cl0 < o0

    bull_obs, bear_obs, fvg_bull, fvg_bear = _get_smc_zones(smc or {})

    # 1A) Bullish OB & Bearish OB Institutional Reaction
    ob_buf = max(atr_ref * 0.32, 0.40)
    for ob in bull_obs:
        b_bot, b_top = safe_float(ob.get("bottom")), safe_float(ob.get("top"))
        if 0 < b_bot and (b_bot - ob_buf) <= price <= (b_top + ob_buf):
            res["in_bullish_ob"] = (b_bot, b_top)
            unmit = not bool(ob.get("mitigated", False))
            has_fvg = bool(ob.get("has_fvg", False))
            if c0_green or c1_green or (lo_wick1 >= body1 * 0.9):
                pts = 10 + (3 if unmit else 0) + (3 if has_fvg else 0)
                res["buy_pts"] += pts
                res["bull_reversal"] = True
                tag = "Unmitigated Bullish OB+FVG" if (unmit and has_fvg) else ("Fresh Bullish OB" if unmit else "Bullish OB")
                res["notes_buy"].insert(0, f"តម្លៃប៉ះ {tag} (${b_bot:.2f}-${b_top:.2f}) ហើយស្ទុះឡើង")
                if has_fvg:
                    res["ob_fvg_confluence"] = "BUY"
            break

    for sob in bear_obs:
        s_bot, s_top = safe_float(sob.get("bottom")), safe_float(sob.get("top"))
        if 0 < s_bot and (s_bot - ob_buf) <= price <= (s_top + ob_buf):
            res["in_bearish_ob"] = (s_bot, s_top)
            unmit = not bool(sob.get("mitigated", False))
            has_fvg = bool(sob.get("has_fvg", False))
            if c0_red or c1_red or (up_wick1 >= body1 * 0.9):
                pts = 10 + (3 if unmit else 0) + (3 if has_fvg else 0)
                res["sell_pts"] += pts
                res["bear_reversal"] = True
                tag = "Unmitigated Bearish OB+FVG" if (unmit and has_fvg) else ("Fresh Bearish OB" if unmit else "Bearish OB")
                res["notes_sell"].insert(0, f"តម្លៃប៉ះ {tag} (${s_bot:.2f}-${s_top:.2f}) ហើយទម្លាក់ចុះ")
                if has_fvg:
                    res["ob_fvg_confluence"] = "SELL"
            break

    # 1B) Bullish FVG & Bearish FVG Reaction
    fvg_buf = max(atr_ref * 0.22, 0.30)
    for fg in fvg_bull:
        f_bot, f_top = safe_float(fg.get("bottom")), safe_float(fg.get("top"))
        f_ce = safe_float(fg.get("ce"), (f_bot + f_top) / 2.0)
        if 0 < f_bot and (f_bot - fvg_buf) <= price <= (f_top + fvg_buf):
            res["in_bullish_fvg"] = (f_bot, f_top)
            if c0_green or c1_green or l0 <= f_ce <= cl0:
                pts = 9 if bool(fg.get("displacement", False)) else 7
                res["buy_pts"] += pts
                res["bull_reversal"] = True
                res["notes_buy"].append(f"តម្លៃបំពេញ Bullish FVG (${f_bot:.2f}-${f_top:.2f} | CE ${f_ce:.2f}) ហើយងើបឡើង")
                if res["in_bullish_ob"] is not None:
                    res["buy_pts"] += 4
                    res["ob_fvg_confluence"] = "BUY"
            break

    for fg in fvg_bear:
        f_bot, f_top = safe_float(fg.get("bottom")), safe_float(fg.get("top"))
        f_ce = safe_float(fg.get("ce"), (f_bot + f_top) / 2.0)
        if 0 < f_bot and (f_bot - fvg_buf) <= price <= (f_top + fvg_buf):
            res["in_bearish_fvg"] = (f_bot, f_top)
            if c0_red or c1_red or h0 >= f_ce >= cl0:
                pts = 9 if bool(fg.get("displacement", False)) else 7
                res["sell_pts"] += pts
                res["bear_reversal"] = True
                res["notes_sell"].append(f"តម្លៃបំពេញ Bearish FVG (${f_bot:.2f}-${f_top:.2f} | CE ${f_ce:.2f}) ហើយធ្លាក់ចុះ")
                if res["in_bearish_ob"] is not None:
                    res["sell_pts"] += 4
                    res["ob_fvg_confluence"] = "SELL"
            break

    # 2) Strong Candle Close Confirmation
    ema_top, ema_bot = max(ema20, ema50), min(ema20, ema50)
    if c1_green and cl1 > ema20 and body1 >= rng1 * 0.42 and close_pos1 >= 0.65:
        res["close_confirmed_buy"] = True
    if c1_red and cl1 < ema20 and body1 >= rng1 * 0.42 and close_pos1 <= 0.35:
        res["close_confirmed_sell"] = True

    # 3) Liquidity Sweep
    prev_window = candles[-16:-2]
    prev_low = min((safe_float(c.get("low"), 1e9) for c in prev_window), default=l1)
    prev_high = max((safe_float(c.get("high"), 0.0) for c in prev_window), default=h1)
    if l1 < prev_low and cl1 > prev_low and lo_wick1 >= max(body1 * 0.85, rng1 * 0.35):
        res["buy_pts"] += 11
        res["bull_reversal"] = True
        res["sweep_note"] = f"Liquidity Sweep (បោស SL ក្រោម ${prev_low:.2f})"
        res["notes_buy"].append(res["sweep_note"])
    elif h1 > prev_high and cl1 < prev_high and up_wick1 >= max(body1 * 0.85, rng1 * 0.35):
        res["sell_pts"] += 11
        res["bear_reversal"] = True
        res["sweep_note"] = f"Liquidity Sweep (បោស SL លើ ${prev_high:.2f})"
        res["notes_sell"].append(res["sweep_note"])

    # 4) Recent SMC Break (CHoCH vs BOS)
    last_ts = safe_float(c0.get("time"), 0.0)
    prev8_ts = safe_float(candles[-min(8, len(candles))].get("time"), 0.0)
    for br in reversed((smc or {}).get("breaks") or []):
        end_t = safe_float(br.get("end_time"), 0.0)
        if prev8_ts <= end_t <= last_ts + 86400:
            btype = str(br.get("type") or "")
            lbl = str(br.get("label") or ("CHoCH" if "CHOCH" in btype.upper() else "BOS"))
            is_choch = bool(br.get("is_choch")) or lbl.upper() == "CHOCH"
            has_disp = bool(br.get("displacement", True))
            pts = (14 if has_disp else 11) if is_choch else (10 if has_disp else 8)

            if btype.endswith("_UP"):
                res["buy_pts"] += pts
                if is_choch:
                    res["recent_choch_side"] = "BUY"
                    res["bull_reversal"] = True
                    res["notes_buy"].insert(0, f"CHoCH ឡើងប្តូររចនាសម្ព័ន្ធពិតនៅ ${safe_float(br.get('price')):.2f}")
                else:
                    res["recent_bos_side"] = "BUY"
                    res["notes_buy"].append(f"BOS បន្តនិន្នាការឡើងនៅ ${safe_float(br.get('price')):.2f}")
            elif btype.endswith("_DOWN") or btype.endswith("_DN"):
                res["sell_pts"] += pts
                if is_choch:
                    res["recent_choch_side"] = "SELL"
                    res["bear_reversal"] = True
                    res["notes_sell"].insert(0, f"CHoCH ចុះប្តូររចនាសម្ព័ន្ធពិតនៅ ${safe_float(br.get('price')):.2f}")
                else:
                    res["recent_bos_side"] = "SELL"
                    res["notes_sell"].append(f"BOS បន្តនិន្នាការចុះនៅ ${safe_float(br.get('price')):.2f}")
            break

    # 5) Reversal, EMA20 Pullback Rejection & Momentum
    bull_pin = (lo_wick1 / rng1) >= 0.44 and lo_wick1 > body1 * 1.10
    bear_pin = (up_wick1 / rng1) >= 0.44 and up_wick1 > body1 * 1.10
    bull_engulf = c1_green and (cl2 < o2) and cl1 >= o2 and body1 >= rng1 * 0.45
    bear_engulf = c1_red and (cl2 > o2) and cl1 <= o2 and body1 >= rng1 * 0.45

    # EMA20 Dynamic Retest Bounce (ខ្លាំងណាស់លើ 1H & 4H)
    if price > ema20 and ema20 > ema50 and l1 <= ema20 + atr_ref * 0.25 and cl1 > ema20 and (c0_green or c1_green):
        res["buy_pts"] += 7
        res["bull_reversal"] = True
        res["notes_buy"].append(f"តម្លៃថយប៉ះ EMA 20 (${ema20:.2f}) ហើយស្ទុះបន្តនិន្នាការឡើង")
    elif price < ema20 and ema20 < ema50 and h1 >= ema20 - atr_ref * 0.25 and cl1 < ema20 and (c0_red or c1_red):
        res["sell_pts"] += 7
        res["bear_reversal"] = True
        res["notes_sell"].append(f"តម្លៃងើបប៉ះ EMA 20 (${ema20:.2f}) ហើយធ្លាក់បន្តនិន្នាការចុះ")

    if (bull_pin or bull_engulf or (c1_green and body1 >= rng1 * 0.48)) and cl0 >= l1:
        res["bull_reversal"] = True
    if (bear_pin or bear_engulf or (c1_red and body1 >= rng1 * 0.48)) and cl0 <= h1:
        res["bear_reversal"] = True

    if price < ema20 and ((c1_red and c0_red) or (c1_red and cl0 < l1) or ((ema20 - price) > atr_ref * 0.65 and not res["bull_reversal"])):
        res["falling_knife"] = True
    if price > ema20 and ((c1_green and c0_green) or (c1_green and cl0 > h1) or ((price - ema20) > atr_ref * 0.65 and not res["bear_reversal"])):
        res["rising_rocket"] = True

    if price > ema20 and ema20 >= ema50:
        res["buy_pts"] += 14
        res["notes_buy"].append("និន្នាការ EMA 20 > EMA 50")
    elif price < ema20 and ema20 <= ema50:
        res["sell_pts"] += 14
        res["notes_sell"].append("និន្នាការ EMA 20 < EMA 50")
    elif price > ema20:
        res["buy_pts"] += 6
    elif price < ema20:
        res["sell_pts"] += 6

    if price > ema20 and (c1_green or c0_green) and cl0 >= cl2:
        res["buy_pts"] += 6
    elif price < ema20 and (c1_red or c0_red) and cl0 <= cl2:
        res["sell_pts"] += 6

    if bull_engulf:
        res["buy_pts"] += 8
        res["notes_buy"].append("ទៀន Bullish Engulfing")
    elif bear_engulf:
        res["sell_pts"] += 8
        res["notes_sell"].append("ទៀន Bearish Engulfing")

    if (up_wick1 / rng1) >= 0.55 or (rng0 >= atr_ref * 0.6 and (up_wick0 / rng0) >= 0.58):
        res["buy_pts"] = max(0, res["buy_pts"] - 8)
    if (lo_wick1 / rng1) >= 0.55 or (rng0 >= atr_ref * 0.6 and (lo_wick0 / rng0) >= 0.58):
        res["sell_pts"] = max(0, res["sell_pts"] - 8)

    if price > ema_top and c0_green and (cl0 - o0) >= atr_ref * 0.45 and o0 <= ema_top + atr_ref * 0.35:
        res["buy_pts"] += 12
        res["bull_reversal"] = True
        res["falling_knife"] = False
        res["notes_buy"].insert(0, f"ទៀនបៃតងហក់បែក EMA (${ema_top:.2f})")
    elif price < ema_bot and c0_red and (o0 - cl0) >= atr_ref * 0.45 and o0 >= ema_bot - atr_ref * 0.35:
        res["sell_pts"] += 12
        res["bear_reversal"] = True
        res["rising_rocket"] = False
        res["notes_sell"].insert(0, f"ទៀនក្រហមបែកធ្លាក់ក្រោម EMA (${ema_bot:.2f})")

    if rng1 >= atr_ref * 2.6:
        res["climax"] = f"ទៀនហក់ធំជ្រុល (${rng1:.2f}) — គួរប្រើ Lot តូច"

    return res


def score_fundamentals(
    dxy_r1: float,
    us10y_d5: float,
    vix_val: float | None,
    global_news: dict,
    war_news: dict,
) -> dict:
    buy_f, sell_f = 0, 0
    notes_buy, notes_sell = [], []

    if dxy_r1 <= -0.30:
        buy_f += 7
        notes_buy.append(f"DXY ចុះខ្សោយ ({dxy_r1:+.2f}%)")
    elif dxy_r1 <= -0.10:
        buy_f += 3
    elif dxy_r1 >= 0.30:
        sell_f += 7
        notes_sell.append(f"DXY ឡើងខ្លាំង ({dxy_r1:+.2f}%)")
    elif dxy_r1 >= 0.10:
        sell_f += 3

    if us10y_d5 <= -0.08:
        buy_f += 5
        notes_buy.append("US10Y ធ្លាក់ចុះ")
    elif us10y_d5 >= 0.08:
        sell_f += 5
        notes_sell.append("US10Y ហក់ឡើង")

    if vix_val is not None and vix_val >= 22.0:
        buy_f += 3

    g_bias, g_score = global_news.get("bias", "NEUTRAL"), safe_float(global_news.get("score"), 0.0)
    if g_bias == "BULLISH":
        buy_f += 6
        notes_buy.append(f"ព័ត៌មានមាសគាំទ្រ BUY ({g_score:+.2f})")
    elif g_bias == "BEARISH":
        sell_f += 6
        notes_sell.append(f"ព័ត៌មានមាសគាំទ្រ SELL ({g_score:+.2f})")

    w_level, w_impact = war_news.get("level", "LOW"), war_news.get("gold_impact", "NEUTRAL")
    if w_level == "HIGH" and w_impact == "BULLISH":
        buy_f += 5
        notes_buy.append("សង្គ្រាម HIGH ជំរុញ Safe-Haven")
    elif w_level == "MEDIUM" and w_impact == "BULLISH":
        buy_f += 3
    elif w_level == "COOLING":
        sell_f += 4
        notes_sell.append("សង្គ្រាមធូរស្រាល")

    return {"buy_pts": min(25, buy_f), "sell_pts": min(25, sell_f), "notes_buy": notes_buy, "notes_sell": notes_sell}


def compute_exit_shield(
    price: float,
    ema20: float,
    rsi: float,
    spread: float,
    ms: dict,
    cal_news: dict,
    active_side: str,
) -> dict:
    if cal_news.get("danger"):
        return {
            "state": "EXIT_NOW", "level": "DANGER", "icon": "shield-alert",
            "title_km": "ឈប់ភ្លាម (ព័ត៌មានក្រហម USD)",
            "action_km": "បិទ Order ទាំងអស់មុនព័ត៌មានចេញ",
        }
    if spread > 1.50:
        return {
            "state": "EXIT_NOW", "level": "DANGER", "icon": "shield-alert",
            "title_km": "ឈប់ភ្លាម (Spread រីកខ្លាំង)",
            "action_km": f"Spread ${spread:.2f} — ផ្អាកជួញដូរ",
        }
    if rsi >= 76.0 or (active_side == "BUY" and (ms.get("in_bearish_ob") or ms.get("in_bearish_fvg"))):
        return {
            "state": "TAKE_PROFIT", "level": "WARN", "icon": "target",
            "title_km": "គួរបិទ BUY ឬការពារចំណេញភ្លាម",
            "action_km": "តម្លៃបុក Bearish OB/FVG ឬ RSI ខ្ពស់ — កាត់យកចំណេញ ឬរំកិល SL កៀកតម្លៃ",
        }
    if rsi <= 24.0 or (active_side == "SELL" and (ms.get("in_bullish_ob") or ms.get("in_bullish_fvg"))):
        return {
            "state": "TAKE_PROFIT", "level": "WARN", "icon": "target",
            "title_km": "គួរបិទ SELL ឬការពារចំណេញភ្លាម",
            "action_km": "តម្លៃបុក Bullish OB/FVG ឬ RSI ទាប — កាត់យកចំណេញ ឬរំកិល SL កៀកតម្លៃ",
        }
    if active_side == "BUY" and (ms.get("recent_choch_side") == "SELL" or ms.get("falling_knife") or price < ema20):
        return {
            "state": "CUT_NOW", "level": "DANGER", "icon": "scissors",
            "title_km": "បញ្ឈប់ BUY ភ្លាម (បែក CHoCH ចុះ ឬក្រោម EMA 20)",
            "action_km": "រចនាសម្ព័ន្ធប្តូរចុះ — កាត់ខាតលឿនកុំកាន់បន្ត",
        }
    if active_side == "SELL" and (ms.get("recent_choch_side") == "BUY" or ms.get("rising_rocket") or price > ema20):
        return {
            "state": "CUT_NOW", "level": "DANGER", "icon": "scissors",
            "title_km": "បញ្ឈប់ SELL ភ្លាម (បែក CHoCH ឡើង ឬលើ EMA 20)",
            "action_km": "រចនាសម្ព័ន្ធប្តូរឡើង — កាត់ខាតលឿនកុំកាន់បន្ត",
        }
    if active_side in ("BUY", "SELL"):
        return {
            "state": "HOLD_SAFE", "level": "SAFE", "icon": "shield-check",
            "title_km": f"កាន់ {active_side} បាន (សុវត្ថិភាព)",
            "action_km": "ដាក់ SL ដាច់ខាត | ចំណេញ 50% រំកិល BE ភ្លាម",
        }
    return {
        "state": "STANDBY", "level": "INFO", "icon": "activity",
        "title_km": "ប្រព័ន្ធការពារសកម្ម",
        "action_km": "រង់ចាំចំណុចចូលច្បាស់នៅ OB ឬ FVG (មិនដេញតម្លៃ)",
    }


def build_beginner_guide(
    price: float,
    interval_key: str,
    market_state: dict,
    smc: dict,
    candles: list,
    active_side: str,
    can_trade: bool,
    plan: dict | None,
    preview_plan: dict | None,
    buy_trig: float,
    sell_trig: float,
    global_news: dict,
    war_news: dict,
    macro: dict,
) -> dict:
    recent = candles[-20:] if candles else []
    rng_hi = max((safe_float(c.get("high"), price) for c in recent), default=price + 3.0)
    rng_lo = min((safe_float(c.get("low"), price) for c in recent), default=price - 3.0)
    tf_km = {"1m": "១នាទី", "5m": "៥នាទី", "15m": "១៥នាទី", "1h": "១ម៉ោង", "4h": "៤ម៉ោង", "1d": "១ថ្ងៃ"}.get(interval_key, interval_key)

    ref_plan = plan or preview_plan
    bias_side = active_side if active_side in ("BUY", "SELL") else ("BUY" if (ref_plan and ref_plan["tp"] > ref_plan["entry"]) else "SELL")

    tcode = market_state.get("trend_code", "SIDEWAY")
    if tcode == "SIDEWAY" or (not can_trade and abs(rng_hi - rng_lo) <= 8.0):
        row1 = {"icon": "range", "prefix": "ផ្សារកំពុង Sideway", "hl": f"{rng_lo:,.2f} - {rng_hi:,.2f}", "suffix": "កុំចូលនៅកណ្តាល"}
    elif "UP" in tcode or "BULL" in tcode:
        row1 = {"icon": "up", "prefix": "ផ្សារកំពុងឡើង (Uptrend)", "hl": f"{rng_lo:,.2f} -> {rng_hi:,.2f}", "suffix": "ផ្តោតរកឱកាស BUY"}
    else:
        row1 = {"icon": "down", "prefix": "ផ្សារកំពុងចុះ (Downtrend)", "hl": f"{rng_hi:,.2f} -> {rng_lo:,.2f}", "suffix": "ផ្តោតរកឱកាស SELL"}

    if ref_plan:
        ent = ref_plan["entry"]
        if bias_side == "BUY":
            row2 = {"icon": "target_buy", "prefix": "ចូលទិញ (BUY) នៅ" if (can_trade and ref_plan.get("entry_state") == "IN_ZONE") else "ចាំទិញ (BUY) នៅ", "hl": f"${ent:,.2f}", "suffix": "កុំដេញទិញនៅកំពូល"}
        else:
            row2 = {"icon": "target_sell", "prefix": "ចូលលក់ (SELL) នៅ" if (can_trade and ref_plan.get("entry_state") == "IN_ZONE") else "ចាំលក់ (SELL) នៅ", "hl": f"${ent:,.2f}", "suffix": "កុំដេញលក់នៅបាត"}
    else:
        row2 = {"icon": "target_buy", "prefix": "ចាំបែកលើ", "hl": f"${buy_trig:,.2f}", "suffix": f"ដើម្បី BUY ឬក្រោម ${sell_trig:,.2f} SELL"}

    bull_obs, bear_obs, _, _ = _get_smc_zones(smc or {})
    if bias_side == "SELL":
        if bull_obs:
            b_lo, b_hi = safe_float(bull_obs[0].get("bottom"), rng_lo), safe_float(bull_obs[0].get("top"), rng_lo + 2.0)
            row3 = {"icon": "avoid", "prefix": "កុំលក់នៅ", "hl": f"{b_lo:,.2f} - {b_hi:,.2f}", "suffix": "អ្នកទិញច្រើន (Bullish OB)"}
        else:
            row3 = {"icon": "avoid", "prefix": "កុំលក់នៅ", "hl": f"{rng_lo:,.2f} - {rng_lo + 2.5:,.2f}", "suffix": "តំបន់ទ្រក្រោម (Support)"}
    else:
        if bear_obs:
            s_lo, s_hi = safe_float(bear_obs[0].get("bottom"), rng_hi - 2.0), safe_float(bear_obs[0].get("top"), rng_hi)
            row3 = {"icon": "avoid", "prefix": "កុំទិញនៅ", "hl": f"{s_lo:,.2f} - {s_hi:,.2f}", "suffix": "អ្នកលក់ច្រើន (Bearish OB)"}
        else:
            row3 = {"icon": "avoid", "prefix": "កុំទិញនៅ", "hl": f"{rng_hi - 2.5:,.2f} - {rng_hi:,.2f}", "suffix": "តំបន់ទប់លើ (Resistance)"}

    stop_px = ref_plan["sl"] if ref_plan else (sell_trig if bias_side == "BUY" else buy_trig)
    if bias_side == "BUY":
        row4 = {"icon": "stop", "prefix": f"ឈប់ទិញ បើទៀន {tf_km} បិទក្រោម", "hl": f"${stop_px:,.2f}", "suffix": ""}
    else:
        row4 = {"icon": "stop", "prefix": f"ឈប់លក់ បើទៀន {tf_km} បិទលើ", "hl": f"${stop_px:,.2f}", "suffix": ""}

    w_lvl = war_news.get("level", "LOW")
    w_km = "តានតឹងខ្លាំង (ទ្រមាស)" if w_lvl == "HIGH" else ("មធ្យម" if w_lvl == "MEDIUM" else ("ធូរស្រាល" if w_lvl == "COOLING" else "ស្ងប់ស្ងាត់"))
    g_bias = global_news.get("bias", "NEUTRAL")
    g_km = "គាំទ្រឡើង" if g_bias == "BULLISH" else ("សម្ពាធចុះ" if g_bias == "BEARISH" else "លំនឹង")

    return {
        "rows": [row1, row2, row3, row4],
        "war_km": w_km, "war_level": w_lvl,
        "econ_km": g_km, "econ_bias": g_bias,
        "dxy": f"{macro.get('dxy')}" if macro.get("dxy") is not None else "--",
        "us10y": f"{macro.get('us10y')}%" if macro.get("us10y") is not None else "--",
        "footer_km": f"ទៀនបិទ = ទៀនចប់ {tf_km} មិនមែនគ្រាន់តែប៉ះ | គណនាផ្ទាល់ពីទីផ្សារពិត",
    }


def compute_true_triggers(price: float, spread: float, ema20: float, ema50: float, candles: list, smc: dict) -> tuple[float, float]:
    """គណនាតម្លៃបំបែក BUY / SELL ជាក់ស្តែង ធានាថា BUY > price និង SELL < price ជានិច្ច"""
    min_gap = max(spread * 1.6, 0.60)
    recent = candles[-10:] if candles else []
    swing_hi = max((safe_float(c.get("high"), price) for c in recent), default=price + 1.8)
    swing_lo = min((safe_float(c.get("low"), price) for c in recent), default=price - 1.8)

    bull_obs, bear_obs, _, _ = _get_smc_zones(smc or {})

    up_cands = [x for x in (ema20, ema50, swing_hi) if x > price + min_gap]
    for sob in bear_obs:
        t = safe_float(sob.get("top"), 0.0)
        if t > price + min_gap:
            up_cands.append(t)
    buy_trig = round(min(up_cands) if up_cands else (price + max(min_gap, 1.40)), 2)

    dn_cands = [x for x in (ema20, ema50, swing_lo) if 0 < x < price - min_gap]
    for ob in bull_obs:
        b = safe_float(ob.get("bottom"), 0.0)
        if 0 < b < price - min_gap:
            dn_cands.append(b)
    sell_trig = round(max(dn_cands) if dn_cands else (price - max(min_gap, 1.40)), 2)
    return buy_trig, sell_trig


def describe_market(r0, payload: dict, global_news: dict, war_news: dict, session_kz: dict) -> dict:
    price = safe_float(payload.get("price"), 0.0)
    ema20, ema50 = safe_float(payload.get("ema20"), price), safe_float(payload.get("ema50"), price)
    rsi, atr = safe_float(payload.get("rsi"), 50.0), safe_float(payload.get("atr"), 2.5)
    smc = payload.get("smc") or {}
    smc_bias = smc.get("bias", "NEUTRAL")
    adx = safe_float(r0.get("adx_14"), 20.0) if (r0 is not None and pd.notna(r0.get("adx_14"))) else 20.0

    if price > ema20 and ema20 > ema50:
        trend_code, trend_km = "UPTREND", ("ទីផ្សារឡើងខ្លាំង (Strong Uptrend)" if adx >= 25 else "ទីផ្សារកំពុងឡើង (Uptrend)")
    elif price < ema20 and ema20 < ema50:
        trend_code, trend_km = "DOWNTREND", ("ទីផ្សារចុះខ្លាំង (Strong Downtrend)" if adx >= 25 else "ទីផ្សារកំពុងចុះ (Downtrend)")
    elif price < ema20:
        trend_code, trend_km = "BEARISH_PRESSURE", "សម្ពាធលក់ក្រោម EMA 20"
    elif price > ema20:
        trend_code, trend_km = "BULLISH_PRESSURE", "សម្ពាធទិញលើ EMA 20"
    else:
        trend_code, trend_km = "SIDEWAY", "ទីផ្សាររត់ទទឹង (Sideway)"

    vol_km = "រត់លឿនខ្លាំង" if atr >= 5.5 else ("ល្បឿនល្អ" if atr >= 1.8 else "ស្ងប់ស្ងាត់")
    war_tag = f" | សង្គ្រាម: {war_news.get('level', 'LOW')}" if war_news.get("level") in ("HIGH", "MEDIUM") else ""
    return {
        "trend_code": trend_code, "trend_km": trend_km, "volatility_km": vol_km,
        "summary_km": f"{trend_km} | SMC {smc_bias} | {vol_km} ({session_kz['name_km']}){war_tag}",
        "adx": round(adx, 1), "rsi": round(rsi, 1), "smc_bias": smc_bias,
        "news_km": global_news.get("summary_km", ""),
    }


def build_precision_plan(
    side: str,
    price: float,
    payload: dict,
    atr_chart: float,
    spread: float,
    inst: dict,
    grade: str,
    is_scalp: bool = False,
) -> dict | None:
    """
    Sniper 1H & 4H Actionable Limit + Structural SL/TP Engine:
    - Caps Limit distance strictly per Timeframe (1H <= $10.50, 4H <= $16.00) so orders actually fill.
    - Tier 1 POI: Near OB+FVG -> Near OB -> Near FVG 50% CE -> Active Pullback Shelf (EMA20 / VWAP / Recent HL-LH).
    - Tighter Structural SL anchored to Active Pullback Swing / Near OB + Sweep Buffer.
    - High-probability TP1 / TP2 / TP3 aligned with Opposing Liquidity & Institutional Levels.
    """
    if side not in ("BUY", "SELL") or price <= 0:
        return None

    candles = payload.get("candles") or []
    ema20 = safe_float(payload.get("ema20"), price)
    vwap = safe_float((payload.get("quant") or {}).get("vwap"), 0.0)
    smc = payload.get("smc") or {}
    interval_key = str(payload.get("interval") or "15m").lower()
    is_1h = interval_key == "1h"
    is_4h_plus = interval_key in ("4h", "1d")
    is_htf = is_1h or is_4h_plus

    atr_val = max(safe_float(atr_chart, 4.5 if is_htf else 2.0), 1.2 if is_htf else 0.6)
    spd = max(safe_float(spread, 0.30), 0.15)

    tf_min_sl, tf_max_sl = _TF_SL_BOUNDS.get(interval_key, (2.80, 10.50))
    lim_atr_mult, lim_hard_cap = _TF_MAX_LIMIT_DIST.get(interval_key, (0.75, 6.80))
    max_limit_dist = min(lim_hard_cap, max(2.2, atr_val * lim_atr_mult))
    min_limit_gap = max(spd * 2.2, 0.70 if not is_htf else 1.20)

    bull_obs, bear_obs, fvg_bull, fvg_bear = _get_smc_zones(smc)

    # ប្រវែង Active Swing ខ្លីល្មមដើម្បីចាប់ជើង Pullback ថ្មីបំផុត (មិនលោតទៅបាតចាស់ឆ្ងាយពេក)
    active_bars = candles[-8:] if len(candles) >= 8 else candles
    struct_bars = candles[-14:] if len(candles) >= 14 else candles

    active_low = min((safe_float(c.get("low"), price) for c in active_bars), default=price - atr_val * 0.9)
    active_high = max((safe_float(c.get("high"), price) for c in active_bars), default=price + atr_val * 0.9)
    struct_low = min((safe_float(c.get("low"), price) for c in struct_bars), default=active_low)
    struct_high = max((safe_float(c.get("high"), price) for c in struct_bars), default=active_high)

    # គណនាកម្រិត Retracement 38.2% - 50% នៃជើង 6 ទៀនចុងក្រោយ (សម្រាប់ 1H/4H Pullback ស្អាត)
    leg_span = max(0.5, active_high - active_low)
    fib_buy_38 = active_high - leg_span * 0.382
    fib_sell_38 = active_low + leg_span * 0.382

    poi_type = "EMA20_SHELF"
    poi_zone_km = f"EMA20 / Pullback (${ema20:.2f})"
    matched_ob = None
    deep_zone_km = ""

    # ១) កំណត់ចំណុច Entry ជាក់ស្តែង (ធានាថាមិនឆ្ងាយហួស max_limit_dist ឡើយ!)
    if side == "BUY":
        # រក OB/FVG ដែលនៅក្នុងដែនជិតអាចចូលបានពិត (<= max_limit_dist)
        near_obs = [
            b for b in bull_obs
            if 0 < safe_float(b.get("top"), 0.0) <= price - 0.20
            and (price - safe_float(b.get("top"), 0.0)) <= max_limit_dist
        ]
        near_fvgs = [
            f for f in fvg_bull
            if 0 < safe_float(f.get("top"), 0.0) <= price - 0.20
            and (price - safe_float(f.get("ce"), safe_float(f.get("top"), 0.0))) <= max_limit_dist
        ]
        if not near_obs and bull_obs:
            deep_zone_km = f"Deep OB ${safe_float(bull_obs[0]['top']):.1f}"
        elif not near_fvgs and fvg_bull:
            deep_zone_km = f"Deep FVG ${safe_float(fvg_bull[0]['ce']):.1f}"

        # ប្រមូលកម្រិត Support ជិតៗ (EMA20, VWAP, Recent Pullback Low, Fib 38.2%)
        shelf_cands = [
            x for x in (ema20, vwap, active_low + spd * 2.0, fib_buy_38)
            if (price - max_limit_dist) <= x <= (price - min_limit_gap)
        ]

        if near_obs:
            matched_ob = near_obs[0]
            ob_top = safe_float(matched_ob.get("top"), price - min_limit_gap)
            ob_bot = safe_float(matched_ob.get("bottom"), ob_top - atr_val * 0.5)
            limit_p = round(min(price - min_limit_gap, ob_top), 2)
            poi_type = "OB+FVG" if matched_ob.get("has_fvg") else "BULLISH_OB"
            poi_zone_km = f"{'Bullish OB+FVG' if matched_ob.get('has_fvg') else 'Bullish OB'} (${ob_bot:.2f}-${ob_top:.2f})"
        elif near_fvgs:
            fg = near_fvgs[0]
            f_ce = safe_float(fg.get("ce"), safe_float(fg.get("top"), price - min_limit_gap))
            limit_p = round(min(price - min_limit_gap, f_ce), 2)
            poi_type = "BULLISH_FVG_CE"
            poi_zone_km = f"Bullish FVG 50% CE (${safe_float(fg['bottom']):.2f}-${safe_float(fg['top']):.2f})"
        elif shelf_cands:
            # យកតម្លៃ Support ខ្ពស់ជាងគេដែលនៅក្នុងដែន (ងាយប៉ះ Limit ជាងគេ មិនខកជើង)
            limit_p = round(max(shelf_cands), 2)
            poi_type = "1H_EMA20_SHELF" if is_1h else ("4H_EMA20_SHELF" if is_4h_plus else "EMA20_PULLBACK")
            poi_zone_km = f"Active Pullback Shelf (${limit_p:.2f})" + (f" | {deep_zone_km}" if deep_zone_km else "")
        else:
            default_pull = min(max_limit_dist * 0.60, max(min_limit_gap, atr_val * 0.35))
            limit_p = round(price - default_pull, 2)
            poi_type = "MICRO_PULLBACK"
            poi_zone_km = f"Micro Pullback (${limit_p:.2f})" + (f" | {deep_zone_km}" if deep_zone_km else "")

        dist_to_limit = max(0.0, price - limit_p)
        in_zone_thr = min(3.2 if is_1h else (4.8 if is_4h_plus else 1.8), atr_val * 0.32)
        if dist_to_limit <= in_zone_thr:
            entry_state, entry_km, entry_p = "IN_ZONE", "ចូលបានឥឡូវ", round(price, 2)
        else:
            entry_state, entry_km, entry_p = "PULLBACK", f"ដាក់ BUY Limit (សល់ ${dist_to_limit:.2f})", limit_p
    else:
        near_obs = [
            b for b in bear_obs
            if safe_float(b.get("bottom"), 0.0) >= price + 0.20
            and (safe_float(b.get("bottom"), 0.0) - price) <= max_limit_dist
        ]
        near_fvgs = [
            f for f in fvg_bear
            if safe_float(f.get("bottom"), 0.0) >= price + 0.20
            and (safe_float(f.get("ce"), safe_float(f.get("bottom"), 0.0)) - price) <= max_limit_dist
        ]
        if not near_obs and bear_obs:
            deep_zone_km = f"Deep OB ${safe_float(bear_obs[0]['bottom']):.1f}"
        elif not near_fvgs and fvg_bear:
            deep_zone_km = f"Deep FVG ${safe_float(fvg_bear[0]['ce']):.1f}"

        shelf_cands = [
            x for x in (ema20, vwap, active_high - spd * 2.0, fib_sell_38)
            if (price + min_limit_gap) <= x <= (price + max_limit_dist)
        ]

        if near_obs:
            matched_ob = near_obs[0]
            ob_bot = safe_float(matched_ob.get("bottom"), price + min_limit_gap)
            ob_top = safe_float(matched_ob.get("top"), ob_bot + atr_val * 0.5)
            limit_p = round(max(price + min_limit_gap, ob_bot), 2)
            poi_type = "OB+FVG" if matched_ob.get("has_fvg") else "BEARISH_OB"
            poi_zone_km = f"{'Bearish OB+FVG' if matched_ob.get('has_fvg') else 'Bearish OB'} (${ob_bot:.2f}-${ob_top:.2f})"
        elif near_fvgs:
            fg = near_fvgs[0]
            f_ce = safe_float(fg.get("ce"), safe_float(fg.get("bottom"), price + min_limit_gap))
            limit_p = round(max(price + min_limit_gap, f_ce), 2)
            poi_type = "BEARISH_FVG_CE"
            poi_zone_km = f"Bearish FVG 50% CE (${safe_float(fg['bottom']):.2f}-${safe_float(fg['top']):.2f})"
        elif shelf_cands:
            limit_p = round(min(shelf_cands), 2)
            poi_type = "1H_EMA20_SHELF" if is_1h else ("4H_EMA20_SHELF" if is_4h_plus else "EMA20_PULLBACK")
            poi_zone_km = f"Active Pullback Shelf (${limit_p:.2f})" + (f" | {deep_zone_km}" if deep_zone_km else "")
        else:
            default_pull = min(max_limit_dist * 0.60, max(min_limit_gap, atr_val * 0.35))
            limit_p = round(price + default_pull, 2)
            poi_type = "MICRO_PULLBACK"
            poi_zone_km = f"Micro Pullback (${limit_p:.2f})" + (f" | {deep_zone_km}" if deep_zone_km else "")

        dist_to_limit = max(0.0, limit_p - price)
        in_zone_thr = min(3.2 if is_1h else (4.8 if is_4h_plus else 1.8), atr_val * 0.32)
        if dist_to_limit <= in_zone_thr:
            entry_state, entry_km, entry_p = "IN_ZONE", "ចូលបានឥឡូវ", round(price, 2)
        else:
            entry_state, entry_km, entry_p = "PULLBACK", f"ដាក់ SELL Limit (សល់ ${dist_to_limit:.2f})", limit_p

    # ២) គណនា SL មុតតាម Active Pullback Swing / Near OB (1H: $4.50-$13.50, 4H: $7.00-$20.00)
    min_sl = max(tf_min_sl, atr_val * (0.70 if is_htf else (0.80 if is_scalp else 0.90)), spd * 3.5)
    max_sl = min(tf_max_sl, max(min_sl * 1.75, atr_val * (1.35 if is_htf else 1.85)))
    if max_sl < min_sl:
        max_sl = min_sl * 1.20

    buf = max(atr_val * (0.25 if is_1h else (0.28 if is_4h_plus else 0.22)), spd * 1.15)

    if is_4h_plus:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr_tp1 = 1.00, 2.10, 3.30, 4.60, 1.65
    elif is_1h:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr_tp1 = 1.00, 2.00, 3.10, 4.30, 1.60
    elif is_scalp:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr_tp1 = 0.90, 1.75, 2.75, 3.80, 1.45
    else:
        be_mult, tp1_mult, tp2_mult, tp3_mult, min_rr_tp1 = 0.95, 1.90, 3.00, 4.20, 1.55

    sl_anchor_type = "ACTIVE_SWING"

    if side == "BUY":
        anchor_low = active_low
        if 0 < struct_low < entry_p and (entry_p - struct_low) <= max_sl:
            anchor_low = min(anchor_low, struct_low)
            sl_anchor_type = "STRUCTURAL_SWING"

        if matched_ob:
            ob_bot = safe_float(matched_ob.get("bottom"), 0.0)
            if 0 < ob_bot < entry_p and (entry_p - ob_bot) <= max_sl:
                anchor_low = min(anchor_low, ob_bot)
                sl_anchor_type = "OB_INVALIDATION"

        sl_dist = max(min_sl, min(max_sl, entry_p - (anchor_low - buf)))
        sl_p = round(entry_p - sl_dist, 2)
        tp1_p = round(entry_p + sl_dist * tp1_mult, 2)
        tp2_p = round(entry_p + sl_dist * tp2_mult, 2)
        tp3_p = round(entry_p + sl_dist * tp3_mult, 2)

        opp_targets: list[float] = []
        for sob in bear_obs:
            v = safe_float(sob.get("bottom"), 0.0)
            if v > entry_p + sl_dist * min_rr_tp1:
                opp_targets.append(v - 0.35)
        for fg in fvg_bear:
            v = safe_float(fg.get("bottom"), 0.0)
            if v > entry_p + sl_dist * min_rr_tp1:
                opp_targets.append(v - 0.30)
        for lv in (smc.get("levels") or []):
            if lv.get("kind") == "high":
                v = safe_float(lv.get("price"), 0.0)
                if v > entry_p + sl_dist * min_rr_tp1:
                    opp_targets.append(v - 0.35)
        for k in ("pdh", "asian_high"):
            v = safe_float((inst or {}).get(k), 0.0)
            if v > entry_p + sl_dist * min_rr_tp1:
                opp_targets.append(v - 0.35)

        opp_targets = sorted(set(round(x, 2) for x in opp_targets))
        for tgt in opp_targets:
            if tgt < tp1_p:
                tp1_p = tgt
                break
        for tgt in opp_targets:
            if tp1_p + sl_dist * 0.65 < tgt < tp2_p:
                tp2_p = tgt
                break

        if tp1_p <= entry_p + sl_dist * min_rr_tp1:
            tp1_p = round(entry_p + sl_dist * (min_rr_tp1 + 0.15), 2)
        if tp2_p <= tp1_p + sl_dist * 0.65:
            tp2_p = round(tp1_p + sl_dist * 1.05, 2)
        if tp3_p <= tp2_p + sl_dist * 0.75:
            tp3_p = round(tp2_p + sl_dist * 1.20, 2)

        be_trigger = round(entry_p + sl_dist * be_mult, 2)
    else:
        anchor_high = active_high
        if struct_high > entry_p and (struct_high - entry_p) <= max_sl:
            anchor_high = max(anchor_high, struct_high)
            sl_anchor_type = "STRUCTURAL_SWING"

        if matched_ob:
            ob_top = safe_float(matched_ob.get("top"), 0.0)
            if ob_top > entry_p and (ob_top - entry_p) <= max_sl:
                anchor_high = max(anchor_high, ob_top)
                sl_anchor_type = "OB_INVALIDATION"

        sl_dist = max(min_sl, min(max_sl, (anchor_high + buf) - entry_p))
        sl_p = round(entry_p + sl_dist, 2)
        tp1_p = round(entry_p - sl_dist * tp1_mult, 2)
        tp2_p = round(entry_p - sl_dist * tp2_mult, 2)
        tp3_p = round(entry_p - sl_dist * tp3_mult, 2)

        opp_targets = []
        for ob in bull_obs:
            v = safe_float(ob.get("top"), 0.0)
            if 0 < v < entry_p - sl_dist * min_rr_tp1:
                opp_targets.append(v + 0.35)
        for fg in fvg_bull:
            v = safe_float(fg.get("top"), 0.0)
            if 0 < v < entry_p - sl_dist * min_rr_tp1:
                opp_targets.append(v + 0.30)
        for lv in (smc.get("levels") or []):
            if lv.get("kind") == "low":
                v = safe_float(lv.get("price"), 0.0)
                if 0 < v < entry_p - sl_dist * min_rr_tp1:
                    opp_targets.append(v + 0.35)
        for k in ("pdl", "asian_low"):
            v = safe_float((inst or {}).get(k), 0.0)
            if 0 < v < entry_p - sl_dist * min_rr_tp1:
                opp_targets.append(v + 0.35)

        opp_targets = sorted(set(round(x, 2) for x in opp_targets), reverse=True)
        for tgt in opp_targets:
            if tgt > tp1_p:
                tp1_p = tgt
                break
        for tgt in opp_targets:
            if tp2_p < tgt < tp1_p - sl_dist * 0.65:
                tp2_p = tgt
                break

        if tp1_p >= entry_p - sl_dist * min_rr_tp1:
            tp1_p = round(entry_p - sl_dist * (min_rr_tp1 + 0.15), 2)
        if tp2_p >= tp1_p - sl_dist * 0.65:
            tp2_p = round(tp1_p - sl_dist * 1.05, 2)
        if tp3_p >= tp2_p - sl_dist * 0.75:
            tp3_p = round(tp2_p - sl_dist * 1.20, 2)

        be_trigger = round(entry_p - sl_dist * be_mult, 2)

    rr1_val = round(abs(tp1_p - entry_p) / max(sl_dist, 0.1), 2)
    rr2_val = round(abs(tp2_p - entry_p) / max(sl_dist, 0.1), 2)
    rr3_val = round(abs(tp3_p - entry_p) / max(sl_dist, 0.1), 2)
    return {
        "side": side,
        "interval": interval_key,
        "entry": entry_p, "limit_entry": limit_p, "market_entry": round(price, 2),
        "sl": sl_p, "be": be_trigger, "be_trigger": be_trigger,
        "tp": tp1_p, "tp1": tp1_p, "tp2": tp2_p, "tp3": tp3_p,
        "sl_dist": round(sl_dist, 2), "sl_pips": int(round(sl_dist * 10)),
        "tp_pips": int(round(abs(tp1_p - entry_p) * 10)),
        "tp2_pips": int(round(abs(tp2_p - entry_p) * 10)),
        "tp3_pips": int(round(abs(tp3_p - entry_p) * 10)),
        "rr_num": rr1_val, "rr": f"{rr1_val:.1f} : 1", "rr2": f"{rr2_val:.1f} : 1", "rr3": f"{rr3_val:.1f} : 1",
        "poi_type": poi_type,
        "zone_km": poi_zone_km,
        "sl_anchor_type": sl_anchor_type,
        "entry_state": entry_state, "entry_km": entry_km,
        "exit_km": f"ដល់ ${be_trigger:.2f} រំកិល BE | កាត់ 50% នៅ ${tp1_p:.2f} | TP2 ${tp2_p:.2f}",
        "suggested_risk_pct": 1.0 if grade in ("A++", "A+") else (0.75 if grade in ("A", "B+") else 0.5),
    }