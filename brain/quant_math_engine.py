"""
TRI PISAL — INSTITUTIONAL QUANTITATIVE MATHEMATICS & OPTIMAL LIMIT ENGINE (V2)
Pure NumPy vectorized implementation (< 2ms execution, Render Free safe):
1. 1D Adaptive Kalman Filter (True Price State & Velocity)
2. Hurst Exponent (Trending vs Mean-Reverting vs Random Walk Regime)
3. Parkinson + EWMA Volatility Forecasting (RiskMetrics lambda=0.94)
4. Z-Score Equilibrium & Excess Kurtosis Tail-Risk Detector
5. Drift-Diffusion Barrier Hit Probability P(TP before SL) & Expected Value (EV)
6. Reflection-Principle Fill Probability P(Fill Limit) + EV-Max Optimal Limit Solver
7. Fractional Kelly Criterion (Quarter-Kelly Risk %) & Shannon Return Entropy
"""

import math
from typing import Any

import numpy as np

from .utils import safe_float

# ដែនចម្ងាយ Limit ជាក់ស្តែង (Balanced High-Fill Mode — មិនឱ្យចាំ 100-180 នាទីទៀតឡើយ)
_TF_OPTIMAL_LIMIT_CAP: dict[str, tuple[float, float]] = {
    # (sigma_multiplier, hard_cap_usd)
    "1m": (0.85, 2.20),
    "5m": (0.95, 3.40),
    "15m": (1.00, 4.80),
    "1h": (1.05, 6.50),
    "4h": (1.10, 10.50),
    "1d": (1.15, 16.00),
}


def _kalman_filter_1d(closes: np.ndarray, process_var: float = 0.08, meas_var: float | None = None) -> tuple[float, float, float, np.ndarray]:
    """
    1D Adaptive Kalman Filter with Position + Velocity estimation.
    Returns: (filtered_price, velocity_per_bar, innovation_std, filtered_series)
    """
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
    """
    Fast multi-lag Variance Scaling Hurst Exponent estimator on log-prices.
    H > 0.55 => Persistent / Trending
    H < 0.45 => Anti-Persistent / Mean-Reverting
    0.45..0.55 => Random Walk / Noise
    """
    n = len(closes)
    if n < 24 or np.any(closes <= 0):
        return 0.50

    log_p = np.log(closes)
    max_lag = min(16, n // 3)
    if max_lag < 4:
        return 0.50

    lags = np.arange(2, max_lag + 1)
    tau = []
    valid_lags = []
    for lag in lags:
        diff = log_p[lag:] - log_p[:-lag]
        std_val = float(np.std(diff))
        if std_val > 1e-12:
            tau.append(std_val)
            valid_lags.append(lag)

    if len(valid_lags) < 3:
        return 0.50

    poly = np.polyfit(np.log(valid_lags), np.log(tau), 1)
    h = float(poly[0])
    return round(max(0.10, min(0.90, h)), 3)


def _compute_ewma_parkinson_vol(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, lam: float = 0.94) -> tuple[float, float]:
    """
    Combines Parkinson High-Low range variance with RiskMetrics EWMA (lambda=0.94).
    Returns: (sigma_usd_per_bar, vol_ratio_vs_baseline)
    """
    n = len(closes)
    if n < 10 or np.any(closes <= 0) or np.any(lows <= 0):
        return 2.0, 1.0

    hl_ratio = np.maximum(highs / np.maximum(lows, 1e-6), 1.0)
    park_var = (np.log(hl_ratio) ** 2) / (4.0 * math.log(2.0))

    log_ret = np.diff(np.log(closes), prepend=math.log(closes[0]))
    cc_var = log_ret ** 2

    inst_var = 0.60 * park_var + 0.40 * cc_var

    ewma_var = float(inst_var[0])
    for i in range(1, n):
        ewma_var = lam * ewma_var + (1.0 - lam) * float(inst_var[i])

    baseline_var = max(float(np.mean(inst_var[-min(48, n):])), 1e-12)
    vol_ratio = math.sqrt(max(ewma_var, 1e-12) / baseline_var)
    sigma_usd = max(0.25, math.sqrt(max(ewma_var, 1e-12)) * float(closes[-1]))
    return round(sigma_usd, 3), round(vol_ratio, 2)


def _compute_shannon_entropy(closes: np.ndarray, window: int = 24) -> float:
    """Normalized Shannon Entropy (0.0 = ordered/directional, 1.0 = pure random noise)."""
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
    norm_ent = ent / math.log2(5.0)
    return round(max(0.0, min(1.0, norm_ent)), 3)


def _compute_tail_kurtosis(closes: np.ndarray, window: int = 36) -> float:
    """Excess Kurtosis of recent returns (> 3.0 indicates fat-tail / shock regime)."""
    if len(closes) < 12:
        return 0.0
    rets = np.diff(closes[-min(window + 1, len(closes)):])
    std = float(np.std(rets))
    if std <= 1e-9:
        return 0.0
    z = (rets - float(np.mean(rets))) / std
    kurt = float(np.mean(z ** 4)) - 3.0
    return round(max(-2.0, min(20.0, kurt)), 2)


def compute_fill_probability(dist_usd: float, sigma_bar: float, hurst: float = 0.50, horizon_bars: float = 2.5) -> float:
    """
    First-Passage Reflection Principle approximation for Limit Fill Probability
    within `horizon_bars`: P(min_t B_t <= -d) = erfc(d / (sqrt(2) * sigma_H)).
    Adjusts effective pullback reach down when Hurst > 0.55 (strong trend pulls back less).
    """
    if dist_usd <= 0.15:
        return 0.96
    sig = max(sigma_bar, 0.50)
    # ពេលនិន្នាការខ្លាំង (Hurst > 0.55) ទីផ្សារថយខ្លីជាងធម្មតា -> កាត់បន្ថយ pullback reach បន្តិច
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
    """
    Closed-form First-Passage Barrier Hit Probability for Drift-Diffusion Process:
    P(Hit TP1 before SL) given signed drift mu and volatility sigma.
    """
    if side not in ("BUY", "SELL") or entry <= 1000.0 or sl <= 1000.0 or tp1 <= 1000.0:
        return {
            "win_prob_pct": 50.0,
            "ev_r": 0.0,
            "kelly_risk_pct": 0.50,
            "edge_grade": "NEUTRAL",
        }

    d_sl = abs(entry - sl)
    d_tp = abs(tp1 - entry)
    if d_sl < 0.2 or d_tp < 0.2:
        return {
            "win_prob_pct": 50.0,
            "ev_r": 0.0,
            "kelly_risk_pct": 0.50,
            "edge_grade": "NEUTRAL",
        }

    mu = drift_per_bar if side == "BUY" else -drift_per_bar
    sig2 = max(sigma_per_bar ** 2, 0.25)

    raw_k = (2.0 * mu) / sig2
    k = max(-0.22, min(0.22, raw_k))

    if abs(k) < 1e-5:
        p_win = d_sl / (d_sl + d_tp)
    else:
        exp_sl = math.exp(max(-20.0, min(20.0, -k * d_sl)))
        exp_tot = math.exp(max(-20.0, min(20.0, -k * (d_sl + d_tp))))
        denom = 1.0 - exp_tot
        if abs(denom) < 1e-9:
            p_win = d_sl / (d_sl + d_tp)
        else:
            p_win = (1.0 - exp_sl) / denom

    p_win = max(0.20, min(0.84, p_win))
    rr = d_tp / d_sl
    cost_r = max(0.0, spread) / d_sl

    ev_r = (p_win * rr) - (1.0 - p_win) - cost_r

    full_kelly = ((p_win * rr) - (1.0 - p_win)) / max(rr, 0.5)
    q_kelly_pct = max(0.0, full_kelly * 0.25 * 100.0)
    safe_risk_pct = round(max(0.25, min(1.50, q_kelly_pct)), 2) if ev_r > 0.05 else 0.25

    edge_grade = (
        "STRONG_EDGE" if ev_r >= 0.35
        else ("POSITIVE_EDGE" if ev_r >= 0.12 else ("MARGINAL" if ev_r > 0.0 else "NEGATIVE_EDGE"))
    )

    return {
        "win_prob_pct": round(p_win * 100.0, 1),
        "ev_r": round(ev_r, 3),
        "kelly_risk_pct": safe_risk_pct,
        "edge_grade": edge_grade,
    }


def analyze_quant_math(candles: list[dict], price: float) -> dict[str, Any]:
    """
    Main entrypoint for Quantitative Math Engine.
    Computes Kalman state, Hurst regime, EWMA-Parkinson volatility, Z-Score, Entropy & Tail Risk.
    """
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

    cur_px = price if price > 1000.0 else float(closes[-1])
    z_score = round((cur_px - kf_px) / max(innov_std, sigma_bar * 0.45, 0.35), 2)
    tail_shock = bool(kurtosis >= 3.5 or vol_ratio >= 1.85)

    if hurst >= 0.56:
        regime = "TRENDING"
        regime_km = f"និន្នាការរឹងមាំ (Hurst {hurst:.2f})"
    elif hurst <= 0.44:
        regime = "MEAN_REVERTING"
        regime_km = f"ទំនោរវិលរកលំនឹង (Hurst {hurst:.2f})"
    else:
        regime = "RANDOM_WALK"
        regime_km = f"ទីផ្សាររញ៉េរញ៉ៃ/Noise (Hurst {hurst:.2f})"

    buy_adj = 0
    sell_adj = 0
    notes_buy: list[str] = []
    notes_sell: list[str] = []
    warnings: list[str] = []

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
            notes_buy.append(f"Mean-Reversion តម្លៃថោកជ្រុល (Z={z_score:+.2f} | H={hurst:.2f})")
        elif z_score >= 1.35:
            sell_adj += 7
            notes_sell.append(f"Mean-Reversion តម្លៃថ្លៃជ្រុល (Z={z_score:+.2f} | H={hurst:.2f})")
    else:
        if entropy >= 0.86:
            buy_adj -= 5
            sell_adj -= 5
            warnings.append(f"Entropy ខ្ពស់ ({entropy:.2f}) — ទីផ្សាររញ៉េរញ៉ៃ គួរដាក់ Limit ឬរង់ចាំ")

    if z_score >= 2.25:
        buy_adj -= 7
        warnings.append(f"តម្លៃហួសលំនឹង Kalman ខ្លាំង (Z=+{z_score:.2f}) — ហាមដេញ BUY Market")
    elif z_score <= -2.25:
        sell_adj -= 7
        warnings.append(f"តម្លៃធ្លាក់ហួសលំនឹង Kalman ខ្លាំង (Z={z_score:.2f}) — ហាមដេញ SELL Market")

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
        "math_buy_adj": max(-10, min(10, buy_adj)),
        "math_sell_adj": max(-10, min(10, sell_adj)),
        "notes_buy": notes_buy,
        "notes_sell": notes_sell,
        "warnings": warnings,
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
    EV-Max Optimal Limit Solver (Balanced High-Fill Institutional Mode):
    1. Builds multi-candidate institutional pool within a strict actionable cap (1H <= $6.50, 4H <= $10.50).
    2. Computes Confluence Clustering (multiple overlapping institutional levels).
    3. Applies MT5 Front-Run Buffer (+spread for BUY LIMIT, -spread for SELL LIMIT).
    4. Evaluates every candidate with Score = P_fill(L) * max(0.05, EV_net(L)) * (1 + ConfluenceBonus).
    5. Picks the single highest-scoring Limit that maximizes real-world fill rate AND expected profit.
    """
    tf = str(interval or "1h").lower()
    qm = qmath if (qmath and qmath.get("ready")) else analyze_quant_math(candles, price)
    sigma_bar = max(safe_float(qm.get("sigma_bar"), atr * 0.70), 0.60)
    hurst = safe_float(qm.get("hurst"), 0.50)
    kf_px = safe_float(qm.get("kalman_price"), ema20)
    kf_slope = safe_float(qm.get("kalman_slope"), 0.0)

    sig_mult, hard_cap = _TF_OPTIMAL_LIMIT_CAP.get(tf, (1.00, 5.50))
    # ដែនចម្ងាយ Limit តឹងរ៉ឹងមិនឱ្យឆ្ងាយដល់ $15 លើ 1H ឡើយ
    max_dist = min(hard_cap, max(2.00, sigma_bar * sig_mult))
    min_dist = max(spread * 1.80, 0.90 if tf in ("1h", "4h", "1d") else 0.55)
    front_run = min(max(spread * 0.85, 0.25), 0.75)

    # ប្រើទៀនបិទរួច + ទៀនចុងក្រោយសម្រាប់ Breakout-Retest Level
    closed = candles[:-1] if len(candles) >= 4 else candles
    c_last = candles[-1] if candles else {}
    c_prev = closed[-1] if closed else c_last

    prev_hi = safe_float(c_prev.get("high"), price)
    prev_lo = safe_float(c_prev.get("low"), price)
    cur_open = safe_float(c_last.get("open"), price)

    recent_6 = closed[-6:] if len(closed) >= 6 else closed
    r6_hi = max((safe_float(c.get("high"), price) for c in recent_6), default=price + atr * 0.5)
    r6_lo = min((safe_float(c.get("low"), price) for c in recent_6), default=price - atr * 0.5)
    leg_hi = max(r6_hi, price)
    leg_lo = min(r6_lo, price)
    leg_span = max(1.0, leg_hi - leg_lo)

    candidates: list[dict[str, Any]] = []

    def _add_cand(raw_px: float, poi_type: str, label_km: str, base_weight: float, ob_ref: dict | None = None):
        if raw_px <= 1000.0:
            return
        # Front-Run Buffer សម្រាប់ MT5 (BUY LIMIT បូកបន្តិចឱ្យងាយប៉ះ Ask, SELL LIMIT ដកបន្តិចឱ្យងាយប៉ះ Bid)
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
        # 1) Near Bullish OB & OB+FVG
        for ob in bull_obs[:3]:
            top_v, bot_v = safe_float(ob.get("top")), safe_float(ob.get("bottom"))
            has_fvg = bool(ob.get("has_fvg", False))
            tag = "Bullish OB+FVG" if has_fvg else "Bullish OB"
            _add_cand(top_v, "OB+FVG" if has_fvg else "BULLISH_OB", f"{tag} (${bot_v:.2f}-${top_v:.2f})", 1.35 if has_fvg else 1.22, ob)

        # 2) Near Bullish FVG 50% CE & Top
        for fg in fvg_bull[:3]:
            ce_v, top_v, bot_v = safe_float(fg.get("ce")), safe_float(fg.get("top")), safe_float(fg.get("bottom"))
            _add_cand(ce_v, "BULLISH_FVG_CE", f"Bullish FVG CE (${bot_v:.2f}-${top_v:.2f})", 1.20)
            _add_cand(top_v, "BULLISH_FVG_TOP", f"Bullish FVG Top (${top_v:.2f})", 1.12)

        # 3) Breakout-Retest Flip (កំពូលទៀនមុន / តម្លៃបើកទៀនថ្មី — ខ្លាំងបំផុតពេល Strong Uptrend!)
        _add_cand(prev_hi, "BREAKOUT_RETEST", f"Breakout Retest (${prev_hi:.2f})", 1.25 if hurst >= 0.54 else 1.08)
        _add_cand(cur_open, "CANDLE_OPEN_FLIP", f"Impulse Open Flip (${cur_open:.2f})", 1.14)

        # 4) Kalman Equilibrium, EMA20, VWAP, POC
        _add_cand(kf_px, "KALMAN_EQ", f"Kalman Equilibrium (${kf_px:.2f})", 1.18)
        _add_cand(ema20, "EMA20_SHELF", f"EMA20 Support (${ema20:.2f})", 1.15)
        if vwap > 1000.0:
            _add_cand(vwap, "VWAP_SUPPORT", f"Session VWAP (${vwap:.2f})", 1.16)
        if poc > 1000.0:
            _add_cand(poc, "POC_SUPPORT", f"Volume POC (${poc:.2f})", 1.14)

        # 5) Shallow & Standard Fib Retracements (23.6% សម្រាប់ Strong Trend, 38.2% សម្រាប់ Normal)
        fib23 = leg_hi - leg_span * 0.236
        fib38 = leg_hi - leg_span * 0.382
        _add_cand(fib23, "FIB_236_SHALLOW", f"Shallow Pullback 23.6% (${fib23:.2f})", 1.12 if hurst >= 0.55 else 1.00)
        _add_cand(fib38, "FIB_382_OTE", f"Pullback 38.2% (${fib38:.2f})", 1.10)

        # Fallback បើតម្លៃហក់ខ្លាំងហួសគ្រប់បេក្ខជន -> បង្កើត Optimal Shallow Retest នៅ ~35% នៃ max_dist
        if not candidates:
            opt_pull = min(max_dist * 0.45, max(min_dist + 0.35, sigma_bar * 0.40))
            fb_px = round(price - opt_pull, 2)
            candidates.append({
                "price": fb_px, "raw_price": fb_px, "dist": round(price - fb_px, 2),
                "poi_type": "KALMAN_SHALLOW_RETEST",
                "label_km": f"Optimal Shallow Retest (${fb_px:.2f})",
                "weight": 1.05, "ob_ref": None,
            })
    else:
        for sob in bear_obs[:3]:
            top_v, bot_v = safe_float(sob.get("top")), safe_float(sob.get("bottom"))
            has_fvg = bool(sob.get("has_fvg", False))
            tag = "Bearish OB+FVG" if has_fvg else "Bearish OB"
            _add_cand(bot_v, "OB+FVG" if has_fvg else "BEARISH_OB", f"{tag} (${bot_v:.2f}-${top_v:.2f})", 1.35 if has_fvg else 1.22, sob)

        for fg in fvg_bear[:3]:
            ce_v, top_v, bot_v = safe_float(fg.get("ce")), safe_float(fg.get("top")), safe_float(fg.get("bottom"))
            _add_cand(ce_v, "BEARISH_FVG_CE", f"Bearish FVG CE (${bot_v:.2f}-${top_v:.2f})", 1.20)
            _add_cand(bot_v, "BEARISH_FVG_BOT", f"Bearish FVG Bottom (${bot_v:.2f})", 1.12)

        _add_cand(prev_lo, "BREAKOUT_RETEST", f"Breakdown Retest (${prev_lo:.2f})", 1.25 if hurst >= 0.54 else 1.08)
        _add_cand(cur_open, "CANDLE_OPEN_FLIP", f"Impulse Open Flip (${cur_open:.2f})", 1.14)

        _add_cand(kf_px, "KALMAN_EQ", f"Kalman Equilibrium (${kf_px:.2f})", 1.18)
        _add_cand(ema20, "EMA20_SHELF", f"EMA20 Resistance (${ema20:.2f})", 1.15)
        if vwap > 1000.0:
            _add_cand(vwap, "VWAP_RESIST", f"Session VWAP (${vwap:.2f})", 1.16)
        if poc > 1000.0:
            _add_cand(poc, "POC_RESIST", f"Volume POC (${poc:.2f})", 1.14)

        fib23 = leg_lo + leg_span * 0.236
        fib38 = leg_lo + leg_span * 0.382
        _add_cand(fib23, "FIB_236_SHALLOW", f"Shallow Pullback 23.6% (${fib23:.2f})", 1.12 if hurst >= 0.55 else 1.00)
        _add_cand(fib38, "FIB_382_OTE", f"Pullback 38.2% (${fib38:.2f})", 1.10)

        if not candidates:
            opt_pull = min(max_dist * 0.45, max(min_dist + 0.35, sigma_bar * 0.40))
            fb_px = round(price + opt_pull, 2)
            candidates.append({
                "price": fb_px, "raw_price": fb_px, "dist": round(fb_px - price, 2),
                "poi_type": "KALMAN_SHALLOW_RETEST",
                "label_km": f"Optimal Shallow Retest (${fb_px:.2f})",
                "weight": 1.05, "ob_ref": None,
            })

    # វាយតម្លៃបេក្ខជននីមួយៗតាមសមីការ៖ Score = P_fill * max(0.08, EV_net + 0.35) * Weight * (1 + Confluence)
    cluster_tol = max(0.45, sigma_bar * 0.30)
    est_sl_dist = max(sl_min, min(sl_max, max(atr * 0.85, sigma_bar * 1.15)))

    best = None
    best_score = -1e9

    for cand in candidates:
        px_c = cand["price"]
        dist_c = cand["dist"]

        # រាប់ចំនួនកត្តាស្ថាប័នដែលត្រួតស៊ីគ្នានៅជិតតម្លៃនេះ (Confluence Cluster)
        conf_cnt = sum(1 for other in candidates if abs(other["price"] - px_c) <= cluster_tol)
        conf_bonus = min(0.45, max(0, conf_cnt - 1) * 0.14)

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

        # ពិន្ទុរួម៖ ផ្តល់តុល្យភាពខ្ពស់ដល់ឱកាសប៉ះ Limit (P_fill) និងគុណភាពចំណេញ (EV + Confluence)
        score = (p_fill ** 1.15) * max(0.08, ev_r + 0.40) * cand["weight"] * (1.0 + conf_bonus)

        if score > best_score:
            best_score = score
            best = {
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
                "quant_math": qm,
            }

    return best