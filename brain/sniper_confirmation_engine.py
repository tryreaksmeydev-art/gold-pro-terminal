"""
TRI PISAL — TWO-STAGE SNIPER CONFIRMATION, INTERMARKET 1H LOCK & ACTIVE TRADE MANAGER (V1)
Self-contained module (zero imports from app/*, zero circular imports, Render Free safe):
1. Two-Stage Confirmation (1H/4H POI + 5m/15m Micro-CHoCH / Wick Rejection / Engulfing)
   - Prevents blind-limit falling-knife losses while preserving high-probability entries.
2. Intermarket 1H Structure Lock (DXY & US10Y 1H trend & breakout filter, 180s cached, fail-open).
3. Active Trade Manager (Auto-BE, Partial TP1, Time-Stop for stagnant trades, Early OB Invalidation Exit).
"""

import threading
import time
from typing import Any

import numpy as np

from .utils import safe_float

# ==================== 1. INTERMARKET 1H STRUCTURE LOCK (DXY + US10Y) ====================
_macro_lock = threading.Lock()
_macro_cache: dict[str, Any] = {"ts": 0.0, "data": None}
_MACRO_TTL_SEC = 180.0  # Cache 3 នាទី ការពារ Rate-Limit និង CPU លើ Render Free


def _analyze_1h_series_direction(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray) -> dict[str, Any]:
    if len(closes) < 16:
        return {"dir": "NEUTRAL", "breakout": False, "chg_3h_pct": 0.0, "last": 0.0}

    # EMA10 & EMA20 vectorized
    a10, a20 = 2.0 / 11.0, 2.0 / 21.0
    e10, e20 = float(closes[0]), float(closes[0])
    for v in closes[1:]:
        fv = float(v)
        e10 = fv * a10 + e10 * (1.0 - a10)
        e20 = fv * a20 + e20 * (1.0 - a20)

    last_c = float(closes[-1])
    prev3_c = float(closes[-4])
    chg_3h = ((last_c - prev3_c) / max(prev3_c, 1e-6)) * 100.0

    prev12_hi = float(np.max(highs[-13:-1]))
    prev12_lo = float(np.min(lows[-13:-1]))

    brk_up = last_c > prev12_hi and last_c > e10 > e20
    brk_dn = last_c < prev12_lo and last_c < e10 < e20

    if brk_up or (last_c > e10 > e20 and chg_3h >= 0.12):
        direction = "UP"
    elif brk_dn or (last_c < e10 < e20 and chg_3h <= -0.12):
        direction = "DOWN"
    else:
        direction = "NEUTRAL"

    return {
        "dir": direction,
        "breakout": bool(brk_up or brk_dn),
        "chg_3h_pct": round(chg_3h, 3),
        "last": round(last_c, 3),
    }


def _fetch_yf_1h_arrays(ticker: str) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    try:
        import yfinance as yf
        df = yf.download(ticker, period="5d", interval="1h", progress=False, auto_adjust=False, timeout=4)
        if df is None or df.empty or len(df) < 16:
            return None

        def _col(name: str) -> np.ndarray:
            s = df[name]
            if hasattr(s, "iloc") and getattr(s, "ndim", 1) > 1:
                s = s.iloc[:, 0]
            return s.to_numpy(dtype=float)

        c, h, l = _col("Close"), _col("High"), _col("Low")
        mask = np.isfinite(c) & np.isfinite(h) & np.isfinite(l) & (c > 0)
        if np.sum(mask) < 16:
            return None
        return c[mask], h[mask], l[mask]
    except Exception:
        return None


def get_intermarket_1h_lock(force_refresh: bool = False) -> dict[str, Any]:
    """
    វិភាគរចនាសម្ព័ន្ធ 1H របស់ DXY (ដុល្លារ) និង US10Y (ការប្រាក់ 10 ឆ្នាំ)៖
    - DXY UP + US10Y UP (ឬ DXY Breakout ឡើងខ្លាំង) -> hard_block_side = 'BUY' (ការពារកុំឱ្យទិញមាសបញ្ច្រាសដុល្លារ)
    - DXY DOWN + US10Y DOWN (ឬ DXY Breakout ចុះខ្លាំង) -> hard_block_side = 'SELL'
    """
    now = time.monotonic()
    with _macro_lock:
        if not force_refresh and _macro_cache["data"] is not None and (now - _macro_cache["ts"]) < _MACRO_TTL_SEC:
            return dict(_macro_cache["data"])

    fallback = {
        "ready": False,
        "dxy_dir": "NEUTRAL",
        "dxy_breakout": False,
        "dxy_chg_3h": 0.0,
        "dxy_last": None,
        "us10y_dir": "NEUTRAL",
        "us10y_breakout": False,
        "us10y_chg_3h": 0.0,
        "us10y_last": None,
        "gold_bias": "NEUTRAL",
        "hard_block_side": "NONE",
        "score_adj_buy": 0,
        "score_adj_sell": 0,
        "summary_km": "ម៉ាក្រូ 1H (DXY/US10Y)៖ ស្មើ/គ្មានសម្ពាធខ្លាំង",
    }

    dxy_arr = _fetch_yf_1h_arrays("DX-Y.NYB")
    tnx_arr = _fetch_yf_1h_arrays("^TNX")

    if dxy_arr is None and tnx_arr is None:
        with _macro_lock:
            _macro_cache["ts"] = now - (_MACRO_TTL_SEC * 0.5)  # retry sooner (90s)
            _macro_cache["data"] = fallback
        return fallback

    dxy = _analyze_1h_series_direction(*dxy_arr) if dxy_arr else {"dir": "NEUTRAL", "breakout": False, "chg_3h_pct": 0.0, "last": None}
    tnx = _analyze_1h_series_direction(*tnx_arr) if tnx_arr else {"dir": "NEUTRAL", "breakout": False, "chg_3h_pct": 0.0, "last": None}

    d_dir, t_dir = dxy["dir"], tnx["dir"]
    gold_bias = "NEUTRAL"
    hard_block_side = "NONE"
    adj_buy, adj_sell = 0, 0

    if d_dir == "UP" and (t_dir == "UP" or dxy["breakout"] or dxy["chg_3h_pct"] >= 0.22):
        gold_bias = "BEARISH_GOLD"
        adj_sell += 6
        adj_buy -= 8
        if dxy["breakout"] or (d_dir == "UP" and t_dir == "UP" and dxy["chg_3h_pct"] >= 0.18):
            hard_block_side = "BUY"
    elif d_dir == "DOWN" and (t_dir == "DOWN" or dxy["breakout"] or dxy["chg_3h_pct"] <= -0.22):
        gold_bias = "BULLISH_GOLD"
        adj_buy += 6
        adj_sell -= 8
        if dxy["breakout"] or (d_dir == "DOWN" and t_dir == "DOWN" and dxy["chg_3h_pct"] <= -0.18):
            hard_block_side = "SELL"
    elif d_dir == "UP":
        gold_bias = "SLIGHT_BEARISH"
        adj_sell += 3
        adj_buy -= 3
    elif d_dir == "DOWN":
        gold_bias = "SLIGHT_BULLISH"
        adj_buy += 3
        adj_sell -= 3

    d_txt = f"DXY {d_dir} ({dxy['chg_3h_pct']:+.2f}%)" if dxy["last"] else "DXY --"
    t_txt = f"US10Y {t_dir}" if tnx["last"] else "US10Y --"
    blk_txt = f" | ហាម {hard_block_side}" if hard_block_side != "NONE" else ""

    res = {
        "ready": True,
        "dxy_dir": d_dir,
        "dxy_breakout": bool(dxy["breakout"]),
        "dxy_chg_3h": dxy["chg_3h_pct"],
        "dxy_last": dxy["last"],
        "us10y_dir": t_dir,
        "us10y_breakout": bool(tnx["breakout"]),
        "us10y_chg_3h": tnx["chg_3h_pct"],
        "us10y_last": tnx["last"],
        "gold_bias": gold_bias,
        "hard_block_side": hard_block_side,
        "score_adj_buy": adj_buy,
        "score_adj_sell": adj_sell,
        "summary_km": f"ម៉ាក្រូ 1H៖ {d_txt} | {t_txt}{blk_txt}",
    }

    with _macro_lock:
        _macro_cache["ts"] = now
        _macro_cache["data"] = res
    return dict(res)


# ==================== 2. TWO-STAGE CONFIRMATION ENGINE (1H/4H POI + 5m/15m TRIGGER) ====================
def evaluate_two_stage_confirmation(
    side: str,
    price: float,
    limit_entry: float,
    sl: float,
    atr_htf: float,
    ltf_candles: list[dict] | None,
) -> dict[str, Any]:
    """
    ប្រព័ន្ធបញ្ជាក់ ២ ដំណាក់កាល (ការពារកុំឱ្យទម្លុះ Limit បុក SL)៖
    - WAITING_POI: តម្លៃនៅឆ្ងាយពីតំបន់ 1H/4H Limit (អាចដាក់ Pending Limit ឬរង់ចាំ)
    - ARMED_HOLD: តម្លៃចូលដល់តំបន់ Limit ហើយ ប៉ុន្តែទៀន 5m/15m មិនទាន់បញ្ជាក់បកក្បាល ឬកំពុងធ្លាក់ខ្លាំង (Falling Knife) -> ផ្អាក Market សិន
    - TRIGGERED_CONFIRMED: តម្លៃក្នុងតំបន់ Limit + ទៀន 5m/15m មាន Micro-CHoCH / Engulfing / Sweep Wick Rejection -> បើកភ្លើងខៀវបាញ់!
    """
    if side not in ("BUY", "SELL") or price <= 1000.0 or limit_entry <= 1000.0 or sl <= 1000.0:
        return {
            "stage": "WAITING_POI",
            "in_poi_zone": False,
            "confirmed": False,
            "falling_knife": False,
            "trigger_type": "NONE",
            "ltf_score": 0,
            "reason_km": "មិនទាន់មានតំបន់ POI គ្រប់គ្រាន់",
        }

    # កំណត់ដែនចាប់សញ្ញាជុំវិញតំបន់ Limit
    zone_radius = max(min(atr_htf * 0.45, 3.20), 1.60)
    if side == "BUY":
        in_zone = (sl < price <= limit_entry + zone_radius)
    else:
        in_zone = (limit_entry - zone_radius <= price < sl)

    if not in_zone:
        dist = abs(price - limit_entry)
        return {
            "stage": "WAITING_POI",
            "in_poi_zone": False,
            "confirmed": False,
            "falling_knife": False,
            "trigger_type": "NONE",
            "ltf_score": 0,
            "reason_km": f"តម្លៃនៅសល់ ${dist:.2f} ទៀតដល់តំបន់ POI — អាចដាក់ Pending Limit ឬរង់ចាំបញ្ជាក់ 5m",
        }

    if not ltf_candles or len(ltf_candles) < 8:
        return {
            "stage": "ARMED_HOLD",
            "in_poi_zone": True,
            "confirmed": False,
            "falling_knife": False,
            "trigger_type": "NO_LTF_DATA",
            "ltf_score": 0,
            "reason_km": "ចូលតំបន់ POI ហើយ — កំពុងផ្ទុកទៀន 5m ដើម្បីផ្ទៀងផ្ទាត់",
        }

    # ប្រើទៀន 5m/15m បិទរួចចុងក្រោយ ១០ ដើម (មិនឱ្យលោតចុះឡើងតាមទៀនមិនទាន់បិទ)
    closed = ltf_candles[:-1] if len(ltf_candles) >= 6 else ltf_candles
    recent = closed[-10:] if len(closed) >= 10 else closed
    c1 = recent[-1]
    c2 = recent[-2]
    prev_bars = recent[:-1]

    o1, h1, l1, cl1 = safe_float(c1.get("open")), safe_float(c1.get("high")), safe_float(c1.get("low")), safe_float(c1.get("close"))
    o2, h2, l2, cl2 = safe_float(c2.get("open")), safe_float(c2.get("high")), safe_float(c2.get("low")), safe_float(c2.get("close"))

    rng1 = max(h1 - l1, 0.08)
    body1 = abs(cl1 - o1)
    avg_rng = max(float(np.mean([max(safe_float(x.get("high")) - safe_float(x.get("low")), 0.1) for x in recent])), 0.25)

    # ពិនិត្យ Falling Knife / Rising Rocket (ទៀនបញ្ច្រាសធំពេក -> ហាមចូលដាច់ខាត!)
    falling_knife = False
    if side == "BUY" and cl1 < o1 and body1 >= avg_rng * 1.35 and (cl1 - l1) / rng1 < 0.20:
        falling_knife = True
    elif side == "SELL" and cl1 > o1 and body1 >= avg_rng * 1.35 and (h1 - cl1) / rng1 < 0.20:
        falling_knife = True

    if falling_knife:
        return {
            "stage": "ARMED_HOLD",
            "in_poi_zone": True,
            "confirmed": False,
            "falling_knife": True,
            "trigger_type": "FALLING_KNIFE_BLOCK",
            "ltf_score": 0,
            "reason_km": f"ទៀន 5m កំពុងទម្លុះបញ្ច្រាសខ្លាំង — ផ្អាកចូល {side} សិន ការពារកាំបិតធ្លាក់",
        }

    triggers: list[str] = []
    score = 0

    if side == "BUY":
        lower_wick = min(o1, cl1) - l1
        prev_lo = min((safe_float(x.get("low"), l1) for x in prev_bars[-6:]), default=l1)
        prev_hi4 = max((safe_float(x.get("high"), h1) for x in prev_bars[-4:]), default=h1)

        # 1) Liquidity Sweep + Rejection Wick
        if l1 <= prev_lo and cl1 > prev_lo and (lower_wick / rng1) >= 0.35:
            triggers.append("SWEEP_WICK")
            score += 45
        elif (lower_wick / rng1) >= 0.48 and cl1 >= o1:
            triggers.append("WICK_REJECT")
            score += 35

        # 2) Bullish Engulfing
        if cl2 < o2 and cl1 > o1 and cl1 >= o2 and body1 >= abs(cl2 - o2) * 0.90:
            triggers.append("ENGULFING")
            score += 45

        # 3) Micro-CHoCH Up (ទៀន 5m បិទផុតកំពូល 4 ដើមមុន)
        if cl1 > prev_hi4 and cl1 > o1:
            triggers.append("MICRO_CHOCH")
            score += 50

        # 4) Momentum Close Green after touching POI
        if cl1 > o1 and body1 >= avg_rng * 0.55 and price >= cl1 - avg_rng * 0.25:
            score += 20
    else:
        upper_wick = h1 - max(o1, cl1)
        prev_hi = max((safe_float(x.get("high"), h1) for x in prev_bars[-6:]), default=h1)
        prev_lo4 = min((safe_float(x.get("low"), l1) for x in prev_bars[-4:]), default=l1)

        if h1 >= prev_hi and cl1 < prev_hi and (upper_wick / rng1) >= 0.35:
            triggers.append("SWEEP_WICK")
            score += 45
        elif (upper_wick / rng1) >= 0.48 and cl1 <= o1:
            triggers.append("WICK_REJECT")
            score += 35

        if cl2 > o2 and cl1 < o1 and cl1 <= o2 and body1 >= abs(cl2 - o2) * 0.90:
            triggers.append("ENGULFING")
            score += 45

        if cl1 < prev_lo4 and cl1 < o1:
            triggers.append("MICRO_CHOCH")
            score += 50

        if cl1 < o1 and body1 >= avg_rng * 0.55 and price <= cl1 + avg_rng * 0.25:
            score += 20

    confirmed = score >= 45 or len(triggers) >= 1
    trig_label = "+".join(triggers[:2]) if triggers else "NONE"

    if confirmed:
        return {
            "stage": "TRIGGERED_CONFIRMED",
            "in_poi_zone": True,
            "confirmed": True,
            "falling_knife": False,
            "trigger_type": trig_label,
            "ltf_score": min(100, score),
            "reason_km": f"ទៀន 5m បញ្ជាក់ {trig_label} ក្នុងតំបន់ POI — បើកភ្លើងខៀវចូល {side}!",
        }

    return {
        "stage": "ARMED_HOLD",
        "in_poi_zone": True,
        "confirmed": False,
        "falling_knife": False,
        "trigger_type": "WAIT_REJECTION",
        "ltf_score": score,
        "reason_km": f"ចូលតំបន់ POI ហើយ — រង់ចាំទៀន 5m បិទមាន Wick Rejection ឬ Micro-CHoCH សិន",
    }


# ==================== 3. ACTIVE TRADE MANAGER (BE / TIME-STOP / EARLY INVALIDATION) ====================
def evaluate_active_trade_manager(
    side: str,
    entry: float,
    sl: float,
    tp1: float,
    price_now: float,
    opened_ts: int,
    interval: str = "1h",
    candles_htf: list[dict] | None = None,
    spread: float = 0.25,
) -> dict[str, Any]:
    """
    ម៉ាស៊ីនគ្រប់គ្រងជើងកំពុងបើកសម្រាប់ Mobile API (/api/mobile/manage):
    - INVALIDATION_EXIT: ទៀន 1H/4H បិទទម្លុះហួស 75% នៃ SL ប្រឆាំងទិស -> កាត់ខាតមុនដល់ SL ពេញ
    - PARTIAL_TP1: តម្លៃដល់ TP1 -> កាត់ 50% រួចរំកិល SL ឡើងលើ BE
    - MOVE_SL_BE: តម្លៃចំណេញដល់ >= 0.85R -> រំកិល SL មកស្មើដើម (+Spread) ការពារកុំឱ្យត្រឡប់មកខាត
    - TIME_STOP_EXIT: ជើងជាប់គាំងលើស 5 ម៉ោង (1H) ឬ 16 ម៉ោង (4H) មិនរត់ -> បិទស្មើដើម
    """
    side_u = str(side or "").upper()
    if side_u not in ("BUY", "SELL") or entry <= 1000.0 or sl <= 1000.0 or price_now <= 1000.0:
        return {
            "ok": False,
            "command": "HOLD",
            "new_sl": None,
            "r_now": 0.0,
            "reason_km": "ទិន្នន័យជើងជួញដូរមិនគ្រប់គ្រាន់",
        }

    risk = max(0.5, abs(entry - sl))
    pnl_usd = (price_now - entry) if side_u == "BUY" else (entry - price_now)
    r_now = round(pnl_usd / risk, 2)
    now_ts = int(time.time())
    elapsed_min = max(0, int((now_ts - int(opened_ts or now_ts)) // 60))

    be_price = round(entry + max(spread * 1.2, 0.30), 2) if side_u == "BUY" else round(entry - max(spread * 1.2, 0.30), 2)

    # 1) ពិនិត្យការប៉ះ TP1
    if tp1 > 1000.0:
        hit_tp1 = (price_now >= tp1) if side_u == "BUY" else (price_now <= tp1)
        if hit_tp1:
            return {
                "ok": True,
                "command": "PARTIAL_TP1",
                "close_pct": 50,
                "new_sl": be_price,
                "r_now": r_now,
                "elapsed_min": elapsed_min,
                "reason_km": f"ដល់ TP1 (${tp1:.2f}) — កាត់ចំណេញ 50% និងរំកិល SL មក ${be_price:.2f}",
            }

    # 2) ពិនិត្យ Early OB Invalidation (ទៀនបិទ HTF ទម្លុះជ្រៅ >= 0.75R ប្រឆាំងទិស)
    if candles_htf and len(candles_htf) >= 3:
        last_closed = candles_htf[-2]
        c_close = safe_float(last_closed.get("close"), price_now)
        c_time = int(safe_float(last_closed.get("time"), 0))
        if c_time > int(opened_ts or 0):
            adverse = (entry - c_close) if side_u == "BUY" else (c_close - entry)
            if adverse >= risk * 0.75 and r_now <= -0.65:
                return {
                    "ok": True,
                    "command": "INVALIDATION_EXIT",
                    "close_pct": 100,
                    "new_sl": None,
                    "r_now": r_now,
                    "elapsed_min": elapsed_min,
                    "reason_km": f"ទៀន {interval.upper()} បិទទម្លុះរចនាសម្ព័ន្ធ ({r_now:+.2f}R) — កាត់ចេញមុនដល់ SL ពេញដើម្បីសន្សំដើមទុន",
                }

    # 3) ពិនិត្យ Auto-Breakeven Trigger (ចំណេញដល់ >= 0.85R)
    if r_now >= 0.85:
        sl_already_safe = (sl >= entry) if side_u == "BUY" else (sl <= entry)
        if not sl_already_safe:
            return {
                "ok": True,
                "command": "MOVE_SL_BE",
                "close_pct": 0,
                "new_sl": be_price,
                "r_now": r_now,
                "elapsed_min": elapsed_min,
                "reason_km": f"ចំណេញដល់ +{r_now:.2f}R — រំកិល SL មក ${be_price:.2f} ការពារដើមទុន ១០០%",
            }

    # 4) ពិនិត្យ Time-Stop (ជើងស្ពឹកមិនរត់យូរពេក)
    tf_clean = str(interval or "1h").lower()
    max_stagnant_min = 960 if tf_clean in ("4h", "1d") else (300 if tf_clean == "1h" else 90)
    if elapsed_min >= max_stagnant_min and -0.25 <= r_now <= 0.35:
        return {
            "ok": True,
            "command": "TIME_STOP_EXIT",
            "close_pct": 100,
            "new_sl": None,
            "r_now": r_now,
            "elapsed_min": elapsed_min,
            "reason_km": f"ជើងជាប់គាំងអស់ {elapsed_min // 60}ម៉ោង {elapsed_min % 60}នាទី ({r_now:+.2f}R) — គួរបិទចេញរកជើងថ្មីល្អជាង",
        }

    return {
        "ok": True,
        "command": "HOLD",
        "close_pct": 0,
        "new_sl": None,
        "r_now": r_now,
        "elapsed_min": elapsed_min,
        "reason_km": f"បន្តកាន់ជើង {side_u} ({r_now:+.2f}R | រត់បាន {elapsed_min} នាទី)",
    }