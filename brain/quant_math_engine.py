"""
TRI PISAL — INSTITUTIONAL QUANTITATIVE MATHEMATICS & STRICT SNIPER LIMIT/SL/TP ENGINE (V4)
Pure NumPy vectorized implementation (< 2ms execution, Render Free safe):
1. 1D Adaptive Kalman Filter (True Price State & Velocity)
2. Hurst Exponent (Trending vs Mean-Reverting vs Random Walk Regime)
3. Parkinson + EWMA Volatility Forecasting (RiskMetrics lambda=0.94)
4. Candle Wick Rejection & Liquidity Sweep Micro-Confirmation
5. Drift-Diffusion Barrier Hit Probability P(TP before SL) & Expected Value (EV)
6. Zero-Mid-Air Optimal Limit Solver + Deep Pullback FVG Backup Target
7. V4 Anti-Surge Sniper SL + Weak High/Low DOL Separation:
   - Prevents ATR surge blowup (caps 1H SL safely instead of 247p!)
   - Supports optional 15m/5m LTF micro-swing SL tightening
   - Separates Weak High/Low (Draw on Liquidity Magnet -> TP target) from Strong High/Low (True Wall)
"""

import math
from typing import Any

import numpy as np

from .utils import safe_float

# ដែនចម្ងាយ Limit ជាក់ស្តែងតាម Timeframe (Balanced High-Fill Mode)
_TF_OPTIMAL_LIMIT_CAP: dict[str, tuple[float, float]] = {
    "1m": (0.85, 2.20),
    "5m": (0.95, 3.40),
    "15m": (1.00, 4.80),
    "1h": (1.05, 6.50),
    "4h": (1.10, 10.50),
    "1d": (1.15, 16.00),
}


def _kalman_filter_1d(
    closes: np.ndarray,
    process_var: float = 0.08,
    meas_var: float | None = None,
) -> tuple[float, float, float, np.ndarray]:
    n = len(closes)
    if n < 5:
        px = float(closes[-1]) if n else 0.0
        return px, 0.0, 1.0, closes.copy()

    diffs = np.diff(closes)
    obs_var = float(np.var(diffs)) if len(diffs) >= 3 else 1.0
    r_var = max(meas_var if meas_var is not None else obs_var * 0.65, 1e-4)
    q_var = max(obs_var * process_var, 1e-5)

    x_est = float(closes[0])
    p_est = r_var
    filtered = np.empty(n, dtype=float)
    innovations = np.empty(n, dtype=float)

    for i in range(n):
        p_pred = p_est + q_var
        k_gain = p_pred / (p_pred + r_var)
        innov = float(closes[i]) - x_est
        x_est = x_est + k_gain * innov
        p_est = (1.0 - k_gain) * p_pred
        filtered[i] = x_est
        innovations[i] = innov

    look = min(5, n - 1)
    vel = float(filtered[-1] - filtered[-1 - look]) / float(look)
    innov_std = max(float(np.std(innovations[-min(24, n):])), 0.15)
    return float(filtered[-1]), vel, innov_std, filtered


def _compute_hurst_exponent(closes: np.ndarray) -> float:
    n = len(closes)
    if n < 24 or np.any(closes <= 0):
        return 0.50

    log_p = np.log(closes)
    max_lag = min(16, n // 3)
    if max_lag < 4:
        return 0.50

    lags = np.arange(2, max_lag + 1)
    tau, valid_lags = [], []
    for lag in lags:
        diff = log_p[lag:] - log_p[:-lag]
        std_val = float(np.std(diff))
        if std_val > 1e-12:
            tau.append(std_val)
            valid_lags.append(lag)

    if len(valid_lags) < 3:
        return 0.50

    poly = np.polyfit(np.log(valid_lags), np.log(tau), 1)
    return round(max(0.10, min(0.90, float(poly[0]))), 3)


def _compute_ewma_parkinson_vol(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    lam: float = 0.94,
) -> tuple[float, float]:
    n = len(closes)
    if n < 10 or np.any(closes <= 0) or np.any(lows <= 0):
        return 2.0, 1.0

    hl_ratio = np.maximum(highs / np.maximum(lows, 1e-6), 1.0)
    park_var = (np.log(hl_ratio) ** 2) / (4.0 * math.log(2.0))
    log_ret = np.diff(np.log(closes), prepend=math.log(closes[0]))
    inst_var = 0.60 * park_var + 0.40 * (log_ret ** 2)

    ewma_var = float(inst_var[0])
    for i in range(1, n):
        ewma_var = lam * ewma_var + (1.0 - lam) * float(inst_var[i])

    baseline_var = max(float(np.mean(inst_var[-min(48, n):])), 1e-12)
    vol_ratio = math.sqrt(max(ewma_var, 1e-12) / baseline_var)
    sigma_usd = max(0.25, math.sqrt(max(ewma_var, 1e-12)) * float(closes[-1]))
    return round(sigma_usd, 3), round(vol_ratio, 2)


def _compute_shannon_entropy(closes: np.ndarray, window: int = 24) -> float:
    if len(closes) < 8:
        return 0.75
    sub = closes[-min(window + 1, len(closes)):]
    rets = np.diff(sub)
    std = float(np.std(rets))
    if std <= 1e-9:
        return 0.50
    z = rets / std
    bins = np.digitize(z, [-1.0, -0.25, 0.25, 1.0])
    counts = np.bincount(bins, minlength=5).astype(float)
    probs = counts[counts > 0] / float(len(rets))
    ent = -float(np.sum(probs * np.log2(probs)))
    return round(max(0.0, min(1.0, ent / math.log2(5.0))), 3)


def _compute_tail_kurtosis(closes: np.ndarray, window: int = 36) -> float:
    if len(closes) < 12:
        return 0.0
    rets = np.diff(closes[-min(window + 1, len(closes)):])
    std = float(np.std(rets))
    if std <= 1e-9:
        return 0.0
    z = (rets - float(np.mean(rets))) / std
    return round(max(-2.0, min(20.0, float(np.mean(z ** 4)) - 3.0)), 2)


def analyze_candle_rejection(candles: list[dict]) -> dict[str, Any]:
    if not candles or len(candles) < 8:
        return {"signal": "NONE", "strength": 0, "note_km": ""}

    closed = candles[:-1] if len(candles) >= 4 else candles
    c1 = closed[-1]
    prev_bars = closed[-10:-1] if len(closed) >= 10 else closed[:-1]

    o1 = safe_float(c1.get("open"), 0.0)
    h1 = safe_float(c1.get("high"), 0.0)
    l1 = safe_float(c1.get("low"), 0.0)
    cl1 = safe_float(c1.get("close"), 0.0)
    rng = max(h1 - l1, 0.10)

    upper_wick = h1 - max(o1, cl1)
    lower_wick = min(o1, cl1) - l1
    prev_lo = min((safe_float(c.get("low"), l1) for c in prev_bars), default=l1)
    prev_hi = max((safe_float(c.get("high"), h1) for c in prev_bars), default=h1)

    bull_sweep = (l1 < prev_lo) and (cl1 > prev_lo) and (lower_wick / rng >= 0.35)
    bear_sweep = (h1 > prev_hi) and (cl1 < prev_hi) and (upper_wick / rng >= 0.35)

    if bull_sweep:
        return {
            "signal": "BULL_SWEEP_REJECT",
            "strength": 6,
            "note_km": f"ទើបបោស Liquidity ក្រោម ${prev_lo:.2f} មាន Wick ទិញទប់ខ្លាំង",
        }
    if bear_sweep:
        return {
            "signal": "BEAR_SWEEP_REJECT",
            "strength": 6,
            "note_km": f"ទើបបោស Liquidity លើ ${prev_hi:.2f} មាន Wick លក់សង្កត់ខ្លាំង",
        }

    if (lower_wick / rng) >= 0.48 and cl1 >= o1:
        return {"signal": "BULL_WICK", "strength": 3, "note_km": "មាន Wick ក្រោមទប់ទិញច្បាស់"}
    if (upper_wick / rng) >= 0.48 and cl1 <= o1:
        return {"signal": "BEAR_WICK", "strength": 3, "note_km": "មាន Wick លើសង្កត់លក់ច្បាស់"}

    return {"signal": "NONE", "strength": 0, "note_km": ""}


def compute_fill_probability(
    dist_usd: float,
    sigma_bar: float,
    hurst: float = 0.50,
    horizon_bars: float = 2.5,
) -> float:
    if dist_usd <= 0.15:
        return 0.96
    sig = max(sigma_bar, 0.50)
    trend_damp = 0.84 if hurst >= 0.56 else (1.12 if hurst <= 0.44 else 1.0)
    sigma_h = sig * math.sqrt(max(0.5, horizon_bars)) * trend_damp
    p_fill = math.erfc(dist_usd / (math.sqrt(2.0) * max(sigma_h, 0.35)))
    return round(max(0.08, min(0.96, p_fill)), 3)


def compute_barrier_probability(
    side: str,
    entry: float,
    sl: float,
    tp1: float,
    drift_per_bar: float,
    sigma_per_bar: float,
    spread: float = 0.25,
) -> dict[str, float]:
    if side not in ("BUY", "SELL") or entry <= 1000.0 or sl <= 1000.0 or tp1 <= 1000.0:
        return {"win_prob_pct": 50.0, "ev_r": 0.0, "kelly_risk_pct": 0.50, "edge_grade": "NEUTRAL"}

    d_sl = abs(entry - sl)
    d_tp = abs(tp1 - entry)
    if d_sl < 0.2 or d_tp < 0.2:
        return {"win_prob_pct": 50.0, "ev_r": 0.0, "kelly_risk_pct": 0.50, "edge_grade": "NEUTRAL"}

    mu = drift_per_bar if side == "BUY" else -drift_per_bar
    sig2 = max(sigma_per_bar ** 2, 0.25)
    k = max(-0.22, min(0.22, (2.0 * mu) / sig2))

    if abs(k) < 1e-5:
        p_win = d_sl / (d_sl + d_tp)
    else:
        exp_sl = math.exp(max(-20.0, min(20.0, -k * d_sl)))
        exp_tot = math.exp(max(-20.0, min(20.0, -k * (d_sl + d_tp))))
        denom = 1.0 - exp_tot
        p_win = (d_sl / (d_sl + d_tp)) if abs(denom) < 1e-9 else ((1.0 - exp_sl) / denom)

    p_win = max(0.20, min(0.84, p_win))
    rr = d_tp / d_sl
    cost_r = max(0.0, spread) / d_sl
    ev_r = (p_win * rr) - (1.0 - p_win) - cost_r

    full_kelly = ((p_win * rr) - (1.0 - p_win)) / max(rr, 0.5)
    q_kelly_pct = max(0.0, full_kelly * 0.25 * 100.0)
    safe_risk_pct = round(max(0.25, min(1.50, q_kelly_pct)), 2) if ev_r > 0.05 else 0.25

    edge_grade = (
        "STRONG_EDGE" if ev_r >= 0.35
        else ("POSITIVE_EDGE" if ev_r >= 0.14 else ("MARGINAL" if ev_r > 0.0 else "NEGATIVE_EDGE"))
    )

    return {
        "win_prob_pct": round(p_win * 100.0, 1),
        "ev_r": round(ev_r, 3),
        "kelly_risk_pct": safe_risk_pct,
        "edge_grade": edge_grade,
    }


def analyze_quant_math(candles: list[dict], price: float) -> dict[str, Any]:
    empty = {
        "ready": False,
        "kalman_price": round(price, 2),
        "kalman_slope": 0.0,
        "kalman_zscore": 0.0,
        "hurst": 0.50,
        "regime": "RANDOM_WALK",
        "regime_km": "ទីផ្សារគ្មានទិសដៅច្បាស់ (Random Walk)",
        "sigma_bar": 2.0,
        "vol_ratio": 1.0,
        "entropy": 0.75,
        "kurtosis": 0.0,
        "tail_shock": False,
        "rejection": {"signal": "NONE", "strength": 0, "note_km": ""},
        "math_buy_adj": 0,
        "math_sell_adj": 0,
        "notes_buy": [],
        "notes_sell": [],
        "warnings": [],
    }
    if not candles or len(candles) < 20:
        return empty

    closes = np.array([safe_float(c.get("close"), price) for c in candles[-96:]], dtype=float)
    highs = np.array([safe_float(c.get("high"), price) for c in candles[-96:]], dtype=float)
    lows = np.array([safe_float(c.get("low"), price) for c in candles[-96:]], dtype=float)
    if np.any(closes <= 0):
        return empty

    kf_px, kf_slope, innov_std, _ = _kalman_filter_1d(closes)
    hurst = _compute_hurst_exponent(closes)
    sigma_bar, vol_ratio = _compute_ewma_parkinson_vol(highs, lows, closes)
    entropy = _compute_shannon_entropy(closes)
    kurtosis = _compute_tail_kurtosis(closes)
    rej = analyze_candle_rejection(candles)

    cur_px = price if price > 1000.0 else float(closes[-1])
    z_score = round((cur_px - kf_px) / max(innov_std, sigma_bar * 0.45, 0.35), 2)
    tail_shock = bool(kurtosis >= 3.5 or vol_ratio >= 1.85)

    if hurst >= 0.56:
        regime, regime_km = "TRENDING", f"និន្នាការរឹងមាំ (Hurst {hurst:.2f})"
    elif hurst <= 0.44:
        regime, regime_km = "MEAN_REVERTING", f"ទំនោរវិលរកលំនឹង (Hurst {hurst:.2f})"
    else:
        regime, regime_km = "RANDOM_WALK", f"ទីផ្សាររញ៉េរញ៉ៃ/Noise (Hurst {hurst:.2f})"

    buy_adj, sell_adj = 0, 0
    notes_buy, notes_sell, warnings = [], [], []

    slope_thr = max(sigma_bar * 0.12, 0.15)
    if regime == "TRENDING":
        if kf_slope >= slope_thr and z_score > -0.5:
            buy_adj += 8
            notes_buy.append(f"Kalman+Hurst ឡើងរឹងមាំ (H={hurst:.2f} | v=+{kf_slope:.2f})")
        elif kf_slope <= -slope_thr and z_score < 0.5:
            sell_adj += 8
            notes_sell.append(f"Kalman+Hurst ចុះរឹងមាំ (H={hurst:.2f} | v={kf_slope:.2f})")
    elif regime == "MEAN_REVERTING":
        if z_score <= -1.35:
            buy_adj += 7
            notes_buy.append(f"Mean-Reversion តម្លៃថោកជ្រុល (Z={z_score:+.2f})")
        elif z_score >= 1.35:
            sell_adj += 7
            notes_sell.append(f"Mean-Reversion តម្លៃថ្លៃជ្រុល (Z={z_score:+.2f})")
    elif entropy >= 0.86:
        buy_adj -= 6
        sell_adj -= 6
        warnings.append(f"Entropy ខ្ពស់ ({entropy:.2f}) — ទីផ្សារ Noise ហាមប្រញាប់ចូល")

    if rej["signal"].startswith("BULL_"):
        buy_adj += rej["strength"]
        sell_adj -= rej["strength"] // 2
        if rej["note_km"]:
            notes_buy.insert(0, rej["note_km"])
    elif rej["signal"].startswith("BEAR_"):
        sell_adj += rej["strength"]
        buy_adj -= rej["strength"] // 2
        if rej["note_km"]:
            notes_sell.insert(0, rej["note_km"])

    if z_score >= 2.20:
        buy_adj -= 7
        warnings.append(f"តម្លៃហួស Kalman ខ្លាំង (Z=+{z_score:.2f}) — ហាមដេញ BUY Market")
    elif z_score <= -2.20:
        sell_adj -= 7
        warnings.append(f"តម្លៃធ្លាក់ហួស Kalman ខ្លាំង (Z={z_score:.2f}) — ហាមដេញ SELL Market")

    if tail_shock:
        warnings.append(f"រំញ័រខុសប្រក្រតី (Vol {vol_ratio:.1f}x | Kurt {kurtosis:.1f}) — បន្ថយ Lot សុវត្ថិភាព")

    return {
        "ready": True,
        "kalman_price": round(kf_px, 2),
        "kalman_slope": round(kf_slope, 3),
        "kalman_zscore": z_score,
        "hurst": hurst,
        "regime": regime,
        "regime_km": regime_km,
        "sigma_bar": sigma_bar,
        "vol_ratio": vol_ratio,
        "entropy": entropy,
        "kurtosis": kurtosis,
        "tail_shock": tail_shock,
        "rejection": rej,
        "math_buy_adj": max(-12, min(12, buy_adj)),
        "math_sell_adj": max(-12, min(12, sell_adj)),
        "notes_buy": notes_buy,
        "notes_sell": notes_sell,
        "warnings": warnings,
    }


def _is_weak_liquidity_level(lv: dict[str, Any]) -> bool:
    """បែងចែក Weak High/Low (Draw on Liquidity Magnet) ឱ្យដាច់ពី Strong High/Low (True Wall)"""
    txt = f"{lv.get('label', '')} {lv.get('type', '')} {lv.get('strength', '')}".lower()
    return "weak" in txt or "eqh" in txt or "eql" in txt or "dol" in txt


def solve_structural_sl_tp(
    side: str,
    entry: float,
    candles: list[dict],
    atr: float,
    spread: float,
    sl_min: float,
    sl_max: float,
    be_mult: float,
    tp1_mult: float,
    tp2_mult: float,
    tp3_mult: float,
    min_rr: float,
    matched_ob: dict | None,
    bull_obs: list[dict],
    bear_obs: list[dict],
    fvg_bull: list[dict],
    fvg_bear: list[dict],
    smc: dict,
    inst: dict,
    ltf_candles: list[dict] | None = None,
) -> dict[str, Any]:
    """
    V4 Anti-Surge Sniper SL + Weak High/Low DOL Separation Engine:
    1. ការពារ ATR Surge Blowup៖ កុំឱ្យ SL លោតធំដល់ 247p ពេលមានទៀនបុកខ្លាំង (រក្សា SL ក្នុងដែនស្អាត)។
    2. ប្រើ 15m/5m LTF Micro-Swing Refinement (បើមាន) ដើម្បីបង្រួម SL មក 50p–90p លើ 1H POI -> បង្កើន R:R ដល់ 2.5:1+។
    3. Weak High / Weak Low ជាមេដែក DOL (គោលដៅ TP1/TP2) មិនមែនជាជញ្ជាំងប្លុកផ្លូវទេ — មានតែ Strong Wall/OB/FVG ទើបប្លុក។
    """
    closed = candles[:-1] if len(candles) >= 4 else candles
    recent_6 = closed[-6:] if len(closed) >= 6 else closed
    struct_14 = closed[-14:] if len(closed) >= 14 else closed

    # ការពារកុំឱ្យ ATR Surge ទាញ sl_min / sl_max ហួសដែនស្តង់ដា Sniper
    eff_sl_min = min(sl_min, 8.50)
    eff_sl_max = min(sl_max, 13.50)
    if eff_sl_max < eff_sl_min * 1.15:
        eff_sl_max = round(eff_sl_min * 1.25, 2)

    sweep_buf = min(2.20, max(atr * 0.22, spread * 1.40, 0.55))
    wall_front_buf = max(spread * 1.25, 0.40)

    act_lo = min((safe_float(c.get("low"), entry) for c in recent_6), default=entry - atr * 0.6)
    act_hi = max((safe_float(c.get("high"), entry) for c in recent_6), default=entry + atr * 0.6)
    str_lo = min((safe_float(c.get("low"), entry) for c in struct_14), default=act_lo)
    str_hi = max((safe_float(c.get("high"), entry) for c in struct_14), default=act_hi)

    # ប្រសិនបើមាន LTF (15m/5m) candles -> រក micro swing ជិត Entry ដើម្បីបង្រួម SL បែប Sniper
    ltf_lo, ltf_hi = None, None
    if ltf_candles and len(ltf_candles) >= 6:
        ltf_win = ltf_candles[-12:-1] if len(ltf_candles) >= 12 else ltf_candles[:-1]
        if ltf_win:
            c_lo = min(safe_float(c.get("low"), entry) for c in ltf_win)
            c_hi = max(safe_float(c.get("high"), entry) for c in ltf_win)
            if 1000.0 < c_lo < entry and (eff_sl_min * 0.75) <= (entry - c_lo) <= eff_sl_max:
                ltf_lo = c_lo
            if c_hi > entry and (eff_sl_min * 0.75) <= (c_hi - entry) <= eff_sl_max:
                ltf_hi = c_hi

    sl_anchor_type = "SWING_PROTECTED"
    sl_oversized = False
    path_clear = True
    wall_note_km = ""
    dol_target_px = None

    if side == "BUY":
        anchor = act_lo
        if 1000.0 < str_lo < entry and (entry - str_lo) <= eff_sl_max:
            anchor = min(anchor, str_lo)
            sl_anchor_type = "STRUCTURAL_SWING"
        if matched_ob:
            ob_bot = safe_float(matched_ob.get("bottom"), 0.0)
            if 1000.0 < ob_bot < entry and (entry - ob_bot) <= eff_sl_max:
                anchor = ob_bot
                sl_anchor_type = "OB_INVALIDATION"

        raw_sl_dist = entry - (anchor - sweep_buf)

        # បើ SL លើ HTF ធំពេក (> eff_sl_max) តែមាន LTF micro-swing ស្អាត -> បង្រួម SL បែប Sniper!
        if raw_sl_dist > eff_sl_max and ltf_lo is not None:
            raw_sl_dist = entry - (ltf_lo - max(spread * 1.4, 0.55))
            sl_anchor_type = "LTF_SNIPER_REFINED"
        elif raw_sl_dist > eff_sl_max * 1.30:
            sl_oversized = True

        sl_dist = max(eff_sl_min, min(eff_sl_max, raw_sl_dist))
        sl = round(entry - sl_dist, 2)
        risk = max(1.0, entry - sl)

        # ញែក Strong Walls (ជញ្ជាំងទប់ពិត) និង Weak Highs (មេដែក DOL គោលដៅ TP)
        walls: list[float] = []
        dol_targets: list[float] = []

        for b in bear_obs:
            v = safe_float(b.get("bottom"), 0.0)
            if v > entry + risk * 0.55:
                walls.append(v - wall_front_buf)
        for f in fvg_bear:
            v = safe_float(f.get("bottom"), 0.0)
            if v > entry + risk * 0.55:
                walls.append(v - wall_front_buf)
        for lv in (smc.get("levels") or []):
            if lv.get("kind") == "high":
                v = safe_float(lv.get("price"), 0.0)
                if v > entry + risk * 0.55:
                    if _is_weak_liquidity_level(lv):
                        dol_targets.append(round(v, 2))
                    else:
                        walls.append(v - wall_front_buf)
        for k in ("pdh", "asian_high"):
            v = safe_float(inst.get(k), 0.0)
            if v > entry + risk * 0.55:
                dol_targets.append(round(v, 2))

        walls = sorted(set(round(w, 2) for w in walls))
        dol_targets = sorted(set(dol_targets))
        nearest_wall = walls[0] if walls else None
        dol_target_px = dol_targets[0] if dol_targets else None

        tp1_ideal = round(entry + risk * tp1_mult, 2)
        if nearest_wall is not None and nearest_wall < tp1_ideal:
            wall_rr = (nearest_wall - entry) / risk
            if wall_rr < min_rr:
                path_clear = False
                wall_note_km = f"ជាប់ជញ្ជាំងរឹងនៅ ${nearest_wall + wall_front_buf:.2f} (សល់តែ {wall_rr:.1f}R)"
                tp1 = round(nearest_wall, 2)
            else:
                tp1 = round(nearest_wall, 2)
                wall_note_km = f"TP1 តម្រឹមមុនជញ្ជាំងរឹង ${nearest_wall + wall_front_buf:.2f}"
        elif dol_target_px is not None and (entry + risk * min_rr) <= dol_target_px <= (entry + risk * (tp1_mult + 0.65)):
            # ដាក់ TP1 ចំអាងសាច់ប្រាក់ Weak High / PDH (DOL Magnet)!
            tp1 = round(dol_target_px - 0.25, 2)
            wall_note_km = f"គោលដៅ DOL (Weak High/PDH) ${dol_target_px:.2f}"
        else:
            tp1 = tp1_ideal
            if dol_target_px is not None:
                wall_note_km = f"មេដែក DOL លើ ${dol_target_px:.2f}"

        tp2 = round(max(entry + risk * tp2_mult, tp1 + risk * 1.00), 2)
        for w in (dol_targets + walls):
            if tp1 + risk * 0.70 < w < tp2:
                tp2 = round(w, 2)
                break
        tp3 = round(max(entry + risk * tp3_mult, tp2 + risk * 1.15), 2)
        be = round(min(entry + risk * be_mult, (entry + tp1) * 0.52), 2)
    else:
        anchor = act_hi
        if str_hi > entry and (str_hi - entry) <= eff_sl_max:
            anchor = max(anchor, str_hi)
            sl_anchor_type = "STRUCTURAL_SWING"
        if matched_ob:
            ob_top = safe_float(matched_ob.get("top"), 0.0)
            if ob_top > entry and (ob_top - entry) <= eff_sl_max:
                anchor = ob_top
                sl_anchor_type = "OB_INVALIDATION"

        raw_sl_dist = (anchor + sweep_buf) - entry

        if raw_sl_dist > eff_sl_max and ltf_hi is not None:
            raw_sl_dist = (ltf_hi + max(spread * 1.4, 0.55)) - entry
            sl_anchor_type = "LTF_SNIPER_REFINED"
        elif raw_sl_dist > eff_sl_max * 1.30:
            sl_oversized = True

        sl_dist = max(eff_sl_min, min(eff_sl_max, raw_sl_dist))
        sl = round(entry + sl_dist, 2)
        risk = max(1.0, sl - entry)

        walls = []
        dol_targets = []

        for b in bull_obs:
            v = safe_float(b.get("top"), 0.0)
            if 1000.0 < v < entry - risk * 0.55:
                walls.append(v + wall_front_buf)
        for f in fvg_bull:
            v = safe_float(f.get("top"), 0.0)
            if 1000.0 < v < entry - risk * 0.55:
                walls.append(v + wall_front_buf)
        for lv in (smc.get("levels") or []):
            if lv.get("kind") == "low":
                v = safe_float(lv.get("price"), 0.0)
                if 1000.0 < v < entry - risk * 0.55:
                    if _is_weak_liquidity_level(lv):
                        dol_targets.append(round(v, 2))
                    else:
                        walls.append(v + wall_front_buf)
        for k in ("pdl", "asian_low"):
            v = safe_float(inst.get(k), 0.0)
            if 1000.0 < v < entry - risk * 0.55:
                dol_targets.append(round(v, 2))

        walls = sorted(set(round(w, 2) for w in walls), reverse=True)
        dol_targets = sorted(set(dol_targets), reverse=True)
        nearest_wall = walls[0] if walls else None
        dol_target_px = dol_targets[0] if dol_targets else None

        tp1_ideal = round(entry - risk * tp1_mult, 2)
        if nearest_wall is not None and nearest_wall > tp1_ideal:
            wall_rr = (entry - nearest_wall) / risk
            if wall_rr < min_rr:
                path_clear = False
                wall_note_km = f"ជាប់បាតរឹងនៅ ${nearest_wall - wall_front_buf:.2f} (សល់តែ {wall_rr:.1f}R)"
                tp1 = round(nearest_wall, 2)
            else:
                tp1 = round(nearest_wall, 2)
                wall_note_km = f"TP1 តម្រឹមមុនបាតរឹង ${nearest_wall - wall_front_buf:.2f}"
        elif dol_target_px is not None and (entry - risk * (tp1_mult + 0.65)) <= dol_target_px <= (entry - risk * min_rr):
            tp1 = round(dol_target_px + 0.25, 2)
            wall_note_km = f"គោលដៅ DOL (Weak Low/PDL) ${dol_target_px:.2f}"
        else:
            tp1 = tp1_ideal
            if dol_target_px is not None:
                wall_note_km = f"មេដែក DOL ក្រោម ${dol_target_px:.2f}"

        tp2 = round(min(entry - risk * tp2_mult, tp1 - risk * 1.00), 2)
        for w in (dol_targets + walls):
            if tp2 < w < tp1 - risk * 0.70:
                tp2 = round(w, 2)
                break
        tp3 = round(min(entry - risk * tp3_mult, tp2 - risk * 1.15), 2)
        be = round(max(entry - risk * be_mult, (entry + tp1) * 0.48), 2)

    rr_final = round(abs(tp1 - entry) / max(0.5, risk), 2)
    return {
        "sl": sl,
        "be": be,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "risk": round(risk, 2),
        "rr": rr_final,
        "sl_anchor_type": sl_anchor_type,
        "sl_oversized": sl_oversized,
        "path_clear": path_clear,
        "wall_note_km": wall_note_km,
        "dol_target_px": dol_target_px,
    }


def solve_optimal_limit(
    side: str,
    price: float,
    interval: str,
    candles: list[dict],
    atr: float,
    spread: float,
    ema20: float,
    vwap: float,
    poc: float,
    bull_obs: list[dict],
    bear_obs: list[dict],
    fvg_bull: list[dict],
    fvg_bear: list[dict],
    sl_min: float,
    sl_max: float,
    tp1_mult: float,
    qmath: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Zero-Mid-Air EV-Max Optimal Limit Solver + Deep Pullback FVG Backup:
    - ជ្រើសរើសតែតំបន់ស្ថាប័នពិតប្រាកដ (OB+FVG, OB, FVG CE, Breakout Retest, Kalman, EMA20, VWAP, POC)
    - រក Deep Pullback FVG បន្ទាប់ទុកជាផែនការបម្រុងពេលផ្សារបុកឡើង/ធ្លាក់ចុះខ្លាំង
    """
    tf = str(interval or "1h").lower()
    qm = qmath if (qmath and qmath.get("ready")) else analyze_quant_math(candles, price)
    sigma_bar = max(safe_float(qm.get("sigma_bar"), atr * 0.70), 0.60)
    hurst = safe_float(qm.get("hurst"), 0.50)
    kf_px = safe_float(qm.get("kalman_price"), ema20)
    kf_slope = safe_float(qm.get("kalman_slope"), 0.0)

    sig_mult, hard_cap = _TF_OPTIMAL_LIMIT_CAP.get(tf, (1.00, 5.50))
    max_dist = min(hard_cap, max(2.00, sigma_bar * sig_mult))
    min_dist = max(spread * 1.80, 0.90 if tf in ("1h", "4h", "1d") else 0.55)
    front_run = min(max(spread * 0.85, 0.25), 0.70)

    closed = candles[:-1] if len(candles) >= 4 else candles
    c_last = candles[-1] if candles else {}
    c_prev = closed[-1] if closed else c_last

    prev_hi = safe_float(c_prev.get("high"), price)
    prev_lo = safe_float(c_prev.get("low"), price)
    cur_open = safe_float(c_last.get("open"), price)

    # ស្កេនរក Deep Pullback FVG បន្ទាប់ (ទោះនៅឆ្ងាយជាង max_dist ក៏ដោយ ទុកប្រាប់ក្នុង Deep Study)
    deep_fvg_px = None
    deep_fvg_km = ""
    fvg_src = fvg_bull if side == "BUY" else fvg_bear
    for fg in fvg_src:
        top_v, bot_v = safe_float(fg.get("top")), safe_float(fg.get("bottom"))
        edge = top_v if side == "BUY" else bot_v
        if side == "BUY" and 1000.0 < edge < price - min_dist:
            deep_fvg_px = round(edge, 2)
            deep_fvg_km = f"Bull FVG បម្រុង ${bot_v:.1f}-${top_v:.1f}"
            break
        if side == "SELL" and edge > price + min_dist:
            deep_fvg_px = round(edge, 2)
            deep_fvg_km = f"Bear FVG បម្រុង ${bot_v:.1f}-${top_v:.1f}"
            break

    candidates: list[dict[str, Any]] = []

    def _add_cand(raw_px: float, poi_type: str, label_km: str, base_weight: float, ob_ref: dict | None = None):
        if raw_px <= 1000.0:
            return
        adj_px = round(raw_px + front_run, 2) if side == "BUY" else round(raw_px - front_run, 2)
        dist = (price - adj_px) if side == "BUY" else (adj_px - price)
        if min_dist <= dist <= max_dist:
            candidates.append({
                "price": adj_px,
                "raw_price": round(raw_px, 2),
                "dist": round(dist, 2),
                "poi_type": poi_type,
                "label_km": label_km,
                "weight": base_weight,
                "ob_ref": ob_ref,
            })

    if side == "BUY":
        for ob in bull_obs[:3]:
            top_v, bot_v = safe_float(ob.get("top")), safe_float(ob.get("bottom"))
            has_fvg = bool(ob.get("has_fvg", False))
            tag = "Bullish OB+FVG" if has_fvg else "Bullish OB"
            _add_cand(top_v, "OB+FVG" if has_fvg else "BULLISH_OB", f"{tag} (${bot_v:.2f}-${top_v:.2f})", 1.40 if has_fvg else 1.25, ob)
        for fg in fvg_bull[:3]:
            ce_v, top_v, bot_v = safe_float(fg.get("ce")), safe_float(fg.get("top")), safe_float(fg.get("bottom"))
            _add_cand(ce_v, "BULLISH_FVG_CE", f"Bullish FVG CE (${bot_v:.2f}-${top_v:.2f})", 1.24)
            _add_cand(top_v, "BULLISH_FVG_TOP", f"Bullish FVG Top (${top_v:.2f})", 1.12)

        _add_cand(prev_hi, "BREAKOUT_RETEST", f"Breakout Retest (${prev_hi:.2f})", 1.22 if hurst >= 0.54 else 1.06)
        _add_cand(cur_open, "CANDLE_OPEN_FLIP", f"Impulse Open Flip (${cur_open:.2f})", 1.10)
        _add_cand(kf_px, "KALMAN_EQ", f"Kalman Equilibrium (${kf_px:.2f})", 1.18)
        _add_cand(ema20, "EMA20_SHELF", f"EMA20 Support (${ema20:.2f})", 1.16)
        if vwap > 1000.0:
            _add_cand(vwap, "VWAP_SUPPORT", f"Session VWAP (${vwap:.2f})", 1.18)
        if poc > 1000.0:
            _add_cand(poc, "POC_SUPPORT", f"Volume POC (${poc:.2f})", 1.15)
    else:
        for sob in bear_obs[:3]:
            top_v, bot_v = safe_float(sob.get("top")), safe_float(sob.get("bottom"))
            has_fvg = bool(sob.get("has_fvg", False))
            tag = "Bearish OB+FVG" if has_fvg else "Bearish OB"
            _add_cand(bot_v, "OB+FVG" if has_fvg else "BEARISH_OB", f"{tag} (${bot_v:.2f}-${top_v:.2f})", 1.40 if has_fvg else 1.25, sob)
        for fg in fvg_bear[:3]:
            ce_v, top_v, bot_v = safe_float(fg.get("ce")), safe_float(fg.get("top")), safe_float(fg.get("bottom"))
            _add_cand(ce_v, "BEARISH_FVG_CE", f"Bearish FVG CE (${bot_v:.2f}-${top_v:.2f})", 1.24)
            _add_cand(bot_v, "BEARISH_FVG_BOT", f"Bearish FVG Bottom (${bot_v:.2f})", 1.12)

        _add_cand(prev_lo, "BREAKOUT_RETEST", f"Breakdown Retest (${prev_lo:.2f})", 1.22 if hurst >= 0.54 else 1.06)
        _add_cand(cur_open, "CANDLE_OPEN_FLIP", f"Impulse Open Flip (${cur_open:.2f})", 1.10)
        _add_cand(kf_px, "KALMAN_EQ", f"Kalman Equilibrium (${kf_px:.2f})", 1.18)
        _add_cand(ema20, "EMA20_SHELF", f"EMA20 Resistance (${ema20:.2f})", 1.16)
        if vwap > 1000.0:
            _add_cand(vwap, "VWAP_RESIST", f"Session VWAP (${vwap:.2f})", 1.18)
        if poc > 1000.0:
            _add_cand(poc, "POC_RESIST", f"Volume POC (${poc:.2f})", 1.15)

    if not candidates:
        nearest_ref = round(deep_fvg_px if deep_fvg_px else (kf_px if kf_px > 1000.0 else ema20), 2)
        return {
            "valid_poi": False,
            "limit_entry": nearest_ref,
            "limit_dist": round(abs(price - nearest_ref), 2),
            "max_limit_dist": round(max_dist, 2),
            "poi_type": "NO_VALID_POI",
            "zone_km": f"គ្មាន OB/FVG/VWAP ជិត — រង់ចាំតម្លៃថយរក ${nearest_ref:.2f}" + (f" ({deep_fvg_km})" if deep_fvg_km else ""),
            "ob_ref": None,
            "confluence_count": 0,
            "fill_prob_pct": 0.0,
            "win_prob_pct": 50.0,
            "ev_r": 0.0,
            "kelly_risk_pct": 0.25,
            "edge_grade": "NO_POI",
            "deep_fvg_px": deep_fvg_px,
            "deep_fvg_km": deep_fvg_km,
            "quant_math": qm,
        }

    cluster_tol = max(0.45, sigma_bar * 0.30)
    est_sl_dist = max(min(sl_min, 8.50), min(min(sl_max, 13.50), max(atr * 0.75, sigma_bar * 1.05)))

    best = None
    best_score = -1e9

    for cand in candidates:
        px_c = cand["price"]
        dist_c = cand["dist"]
        conf_cnt = sum(1 for other in candidates if abs(other["price"] - px_c) <= cluster_tol)
        conf_bonus = min(0.50, max(0, conf_cnt - 1) * 0.16)

        p_fill = compute_fill_probability(dist_c, sigma_bar, hurst=hurst, horizon_bars=2.5)
        sl_est = (px_c - est_sl_dist) if side == "BUY" else (px_c + est_sl_dist)
        tp1_est = (px_c + est_sl_dist * tp1_mult) if side == "BUY" else (px_c - est_sl_dist * tp1_mult)

        barrier = compute_barrier_probability(
            side=side,
            entry=px_c,
            sl=sl_est,
            tp1=tp1_est,
            drift_per_bar=kf_slope,
            sigma_per_bar=sigma_bar,
            spread=spread,
        )
        ev_r = barrier["ev_r"]
        score = (p_fill ** 1.10) * max(0.08, ev_r + 0.40) * cand["weight"] * (1.0 + conf_bonus)

        if score > best_score:
            best_score = score
            best = {
                "valid_poi": True,
                "limit_entry": px_c,
                "limit_dist": dist_c,
                "max_limit_dist": round(max_dist, 2),
                "poi_type": cand["poi_type"],
                "zone_km": (
                    f"{cand['label_km']} ({conf_cnt}x Confluence)"
                    if conf_cnt >= 2 else cand["label_km"]
                ),
                "ob_ref": cand["ob_ref"],
                "confluence_count": conf_cnt,
                "fill_prob_pct": round(p_fill * 100.0, 1),
                "win_prob_pct": barrier["win_prob_pct"],
                "ev_r": ev_r,
                "kelly_risk_pct": barrier["kelly_risk_pct"],
                "edge_grade": barrier["edge_grade"],
                "deep_fvg_px": deep_fvg_px,
                "deep_fvg_km": deep_fvg_km,
                "quant_math": qm,
            }

    return best