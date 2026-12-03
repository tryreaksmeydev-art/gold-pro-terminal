from concurrent.futures import TimeoutError as FuturesTimeout
import numpy as np
import pandas as pd
import yfinance as yf

from .config import mtf_executor, http_session, safe_float
from .cache import cache
from .feeds import fetch_gold_data


# ==================== #2 GOLD (XAU) vs SILVER (XAG) SMT DIVERGENCE ====================
def _fetch_silver_df_raw(interval: str) -> pd.DataFrame | None:
    try:
        ticker = yf.Ticker("SI=F")
        if interval == "4h":
            df = ticker.history(period="1mo", interval="1h")
            if df is not None and not df.empty:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                df = df.resample("4h").agg({
                    "Open": "first", "High": "max", "Low": "min", "Close": "last",
                }).dropna()
        else:
            period = {"1m": "1d", "5m": "5d", "15m": "5d", "1h": "1mo", "1d": "3mo"}.get(interval, "5d")
            yf_int = interval if interval in ("1m", "5m", "15m", "1h", "1d") else "15m"
            df = ticker.history(period=period, interval=yf_int)

        if df is not None and not df.empty:
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.reset_index()
            tcol = "Datetime" if "Datetime" in df.columns else ("Date" if "Date" in df.columns else df.columns[0])
            df = df.rename(columns={
                tcol: "datetime", "Open": "open", "High": "high", "Low": "low", "Close": "close",
            })
            df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
            df = df[["datetime", "open", "high", "low", "close"]].dropna().tail(80).reset_index(drop=True)
            if len(df) >= 15:
                return df
    except Exception:
        pass
    return None


def _fetch_silver_live_px() -> float | None:
    try:
        url = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAG/USD"
        res = http_session.get(url, timeout=(1.8, 2.5))
        if res.status_code == 200:
            data = res.json()
            if isinstance(data, list) and data:
                for item in data:
                    for sp in (item.get("spreadProfilePrices") or []):
                        bid, ask = safe_float(sp.get("bid"), 0.0), safe_float(sp.get("ask"), 0.0)
                        if bid > 5 and ask > 5:
                            return safe_float((bid + ask) / 2.0, 0.0, 3)
    except Exception:
        pass
    return None


def get_smt_divergence(gold_df: pd.DataFrame | None, interval: str = "15m") -> dict:
    """
    ចាប់សញ្ញា SMT Divergence រវាងមាស (XAU) និងប្រាក់ (XAG)៖
    - BULL_SMT: មាសទម្លាក់បាតថ្មី (Lower Low) តែប្រាក់មិនចុះតាម (Higher Low) -> បោស SL ត្រៀមឡើង
    - BEAR_SMT: មាសឡើងកំពូលថ្មី (Higher High) តែប្រាក់មិនឡើងតាម (Lower High) -> បោស SL ត្រៀមចុះ
    """
    empty = {
        "signal": "NONE",
        "label_km": "XAU/XAG ស្របគ្នា",
        "detail_km": "មាស និងប្រាក់កំពុងដើរស្របទិសដៅគ្នាធម្មតា",
        "silver_px": None,
        "strength": 0,
    }
    if gold_df is None or len(gold_df) < 20:
        return empty

    ttl = 25.0 if interval in ("1m", "5m") else 45.0
    xag_df = cache.get_or_fetch(f"silver_{interval}", ttl, lambda: _fetch_silver_df_raw(interval))
    xag_live = cache.get_or_fetch("silver_live_px", 10.0, _fetch_silver_live_px)

    if xag_df is None or len(xag_df) < 20:
        empty["silver_px"] = xag_live
        return empty

    try:
        g_hi = gold_df["high"].to_numpy(dtype=float)[-18:]
        g_lo = gold_df["low"].to_numpy(dtype=float)[-18:]
        s_hi = xag_df["high"].to_numpy(dtype=float)[-18:]
        s_lo = xag_df["low"].to_numpy(dtype=float)[-18:]
        if len(g_hi) < 16 or len(s_hi) < 16:
            empty["silver_px"] = xag_live or safe_float(xag_df["close"].iloc[-1], 0.0, 3)
            return empty

        g_prev_hi, g_rec_hi = float(np.max(g_hi[:10])), float(np.max(g_hi[10:]))
        g_prev_lo, g_rec_lo = float(np.min(g_lo[:10])), float(np.min(g_lo[10:]))
        s_prev_hi, s_rec_hi = float(np.max(s_hi[:10])), float(np.max(s_hi[10:]))
        s_prev_lo, s_rec_lo = float(np.min(s_lo[:10])), float(np.min(s_lo[10:]))

        silver_px = xag_live or safe_float(xag_df["close"].iloc[-1], 0.0, 3)

        if g_rec_lo < g_prev_lo * 0.9997 and s_rec_lo > s_prev_lo * 1.0004:
            return {
                "signal": "BULL_SMT",
                "label_km": "SMT ▲ បោស SL ឡើង",
                "detail_km": "មាសទម្លាក់បាតថ្មី តែប្រាក់ (XAG) មិនចុះតាម — ស្ថាប័នលួចប្រមូលទិញ",
                "silver_px": silver_px,
                "strength": 9,
            }

        if g_rec_hi > g_prev_hi * 1.0003 and s_rec_hi < s_prev_hi * 0.9996:
            return {
                "signal": "BEAR_SMT",
                "label_km": "SMT ▼ បោស SL ចុះ",
                "detail_km": "មាសហក់កំពូលថ្មី តែប្រាក់ (XAG) មិនឡើងតាម — អន្ទាក់លក់ចេញ",
                "silver_px": silver_px,
                "strength": 9,
            }

        empty["silver_px"] = silver_px
        return empty
    except Exception:
        return empty


# ==================== #3 MULTI-TIMEFRAME SNIPER SCANNER (1m - 4H) ====================
def _score_single_tf_fast(df: pd.DataFrame | None) -> dict:
    fallback = {
        "side": "WAIT",
        "grade": "WAIT",
        "score": 50,
        "rsi": 50.0,
        "is_sniper": False,
        "trend_dir": "NEUTRAL",
    }
    if df is None or len(df) < 32:
        return fallback

    # ប្រើទៀនបិទរួច (Closed Candles) សម្រាប់គណនា Indicator & Structure កុំឱ្យញ័រតាម Tick
    closed_df = df.iloc[:-1] if len(df) >= 35 else df

    c = pd.to_numeric(closed_df["close"], errors="coerce").dropna()
    h = pd.to_numeric(closed_df["high"], errors="coerce").dropna()
    l = pd.to_numeric(closed_df["low"], errors="coerce").dropna()
    o = pd.to_numeric(closed_df["open"], errors="coerce").dropna() if "open" in closed_df.columns else c
    if len(c) < 30:
        return fallback

    px = float(c.iloc[-1])
    ema20 = float(c.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(c.ewm(span=50, adjust=False).mean().iloc[-1])

    delta = c.diff()
    ag = delta.clip(lower=0.0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    al = (-delta).clip(lower=0.0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = ag / al.replace(0.0, np.nan)
    rsi = safe_float((100.0 - (100.0 / (1.0 + rs))).fillna(50.0).iloc[-1], 50.0, 1)

    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    hist = float((macd - macd.ewm(span=9, adjust=False).mean()).iloc[-1])

    # Swing Structure (20 ទៀនបិទចុងក្រោយ)
    h_prev, h_rec = float(h.iloc[-20:-8].max()), float(h.iloc[-8:].max())
    l_prev, l_rec = float(l.iloc[-20:-8].min()), float(l.iloc[-8:].min())
    bull_struct = (h_rec > h_prev) and (l_rec >= l_prev)
    bear_struct = (l_rec < l_prev) and (h_rec <= h_prev)

    # និន្នាការមេប្រចាំ TF (ទោះកំពុង WAIT/Pullback ក៏ដឹងថាទិសធំឡើងឬចុះ)
    if px > ema20 and ema20 > ema50:
        trend_dir = "BUY"
    elif px < ema20 and ema20 < ema50:
        trend_dir = "SELL"
    elif bull_struct and px > ema50:
        trend_dir = "BUY"
    elif bear_struct and px < ema50:
        trend_dir = "SELL"
    else:
        trend_dir = "NEUTRAL"

    open_last = float(o.iloc[-1])
    rng = max(float(h.iloc[-1]) - float(l.iloc[-1]), 0.05)
    body_bull = px > open_last and ((px - float(l.iloc[-1])) / rng) >= 0.58
    body_bear = px < open_last and ((float(h.iloc[-1]) - px) / rng) >= 0.58

    buy_s, sell_s = 0, 0
    if px > ema20 and ema20 > ema50:
        buy_s += 32
    elif px > ema20:
        buy_s += 16
    if px < ema20 and ema20 < ema50:
        sell_s += 32
    elif px < ema20:
        sell_s += 16

    if bull_struct:
        buy_s += 16
    if bear_struct:
        sell_s += 16

    if hist > 0:
        buy_s += 18
    elif hist < 0:
        sell_s += 18

    if 44 <= rsi <= 68:
        buy_s += 14
    elif rsi > 76:
        buy_s -= 8  # ការពារដេញទិញលើកំពូល Overbought
    elif rsi < 32:
        buy_s += 8

    if 32 <= rsi <= 56:
        sell_s += 14
    elif rsi < 24:
        sell_s -= 8  # ការពារដេញលក់នៅបាត Oversold
    elif rsi > 68:
        sell_s += 8

    if body_bull:
        buy_s += 14
    if body_bear:
        sell_s += 14

    if buy_s >= 64 and (buy_s - sell_s) >= 20:
        grade = "A+" if buy_s >= 80 else ("A" if buy_s >= 72 else "B")
        return {
            "side": "BUY",
            "grade": grade,
            "score": min(95, buy_s),
            "rsi": rsi,
            "is_sniper": grade in ("A+", "A"),
            "trend_dir": trend_dir,
        }
    if sell_s >= 64 and (sell_s - buy_s) >= 20:
        grade = "A+" if sell_s >= 80 else ("A" if sell_s >= 72 else "B")
        return {
            "side": "SELL",
            "grade": grade,
            "score": min(95, sell_s),
            "rsi": rsi,
            "is_sniper": grade in ("A+", "A"),
            "trend_dir": trend_dir,
        }

    return {
        "side": "WAIT",
        "grade": "WAIT",
        "score": max(0, max(buy_s, sell_s)),
        "rsi": rsi,
        "is_sniper": False,
        "trend_dir": trend_dir,
    }


def _compute_mtf_scanner_raw() -> dict:
    tfs = [("1m", "1m"), ("5m", "5m"), ("15m", "15m"), ("1h", "1H"), ("4h", "4H")]
    futures = {code: mtf_executor.submit(fetch_gold_data, code) for code, _ in tfs}
    by_code: dict[str, dict] = {}

    for code, label in tfs:
        try:
            df, _, _, _ = futures[code].result(timeout=6.0)
        except (FuturesTimeout, Exception):
            df = None
        sc = _score_single_tf_fast(df)
        by_code[code] = {"tf": code, "label": label, **sc}

    # ១) កំណត់និន្នាការមេ HTF (1H & 4H) ដើម្បីការពារអន្ទាក់ LTF បញ្ច្រាសទិសធំ
    d1h = by_code.get("1h") or {}
    d4h = by_code.get("4h") or {}
    bias_1h = d1h.get("side") if d1h.get("side") in ("BUY", "SELL") else d1h.get("trend_dir", "NEUTRAL")
    bias_4h = d4h.get("side") if d4h.get("side") in ("BUY", "SELL") else d4h.get("trend_dir", "NEUTRAL")

    if bias_1h in ("BUY", "SELL") and bias_4h == bias_1h:
        htf_bias = bias_1h
    elif bias_1h in ("BUY", "SELL") and bias_4h == "NEUTRAL":
        htf_bias = bias_1h
    elif bias_4h in ("BUY", "SELL") and bias_1h == "NEUTRAL":
        htf_bias = bias_4h
    else:
        htf_bias = "NEUTRAL"

    # ២) បិទសញ្ញា 1m / 5m ដែលបញ្ច្រាសនិន្នាការ 1H/4H (ការពារច្រឡំចូលអន្ទាក់ Pullback)
    if htf_bias in ("BUY", "SELL"):
        for ltf_code in ("1m", "5m"):
            it = by_code.get(ltf_code)
            if it and it.get("side") in ("BUY", "SELL") and it["side"] != htf_bias:
                it["side"] = "WAIT"
                it["grade"] = "WAIT"
                it["is_sniper"] = False
                it["blocked_htf"] = True

        it15 = by_code.get("15m")
        if it15 and it15.get("side") in ("BUY", "SELL") and it15["side"] != htf_bias and it15.get("score", 0) < 82:
            it15["side"] = "WAIT"
            it15["grade"] = "WAIT"
            it15["is_sniper"] = False
            it15["blocked_htf"] = True

    # ៣) ជ្រើសរើស «ល្អបំផុត (Best TF)» តាមទម្ងន់ស្ថាប័ន (ដក 1m ចេញដាច់ខាត)
    tf_weights = {"4h": 1.18, "1h": 1.15, "15m": 1.00, "5m": 0.85, "1m": 0.0}
    items = [by_code[code] for code, _ in tfs]
    best = None
    best_weighted = -1.0

    for entry in items:
        code = entry["tf"]
        w = tf_weights.get(code, 0.0)
        if w <= 0.0 or entry.get("side") not in ("BUY", "SELL"):
            continue
        # 5m អាចក្លាយជា Best បាន លុះត្រាតែជា Sniper A/A+ និងស្របទិស HTF ពេញលេញ
        if code == "5m" and (not entry.get("is_sniper") or (htf_bias in ("BUY", "SELL") and entry["side"] != htf_bias)):
            continue

        weighted_sc = float(entry.get("score", 0)) * w
        if weighted_sc > best_weighted:
            best_weighted = weighted_sc
            best = entry

    return {"items": items, "best": best, "htf_bias": htf_bias}


def get_mtf_scanner() -> dict:
    res = cache.get_or_fetch("mtf_sniper_scanner", 15.0, _compute_mtf_scanner_raw)
    return res or {"items": [], "best": None, "htf_bias": "NEUTRAL"}