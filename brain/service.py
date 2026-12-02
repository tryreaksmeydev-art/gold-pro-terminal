import time
import threading
from datetime import datetime, timezone

import pandas as pd

from .config import MODEL_PATH
from .utils import safe_float, is_forex_weekend_closed, get_session_killzone
from .audit_tracker import SignalWinRateTracker
from .news_service import ExternalContextService
from .ml_engine import V8ModelEngine
from .quant_math_engine import analyze_quant_math, compute_barrier_probability
from . import quant_analyzer as qa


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
    return bull_obs, bear_obs, fvg_bull, fvg_bear


class GoldBrainService:
    """Orchestrator នៃខួរក្បាល AI V15 Institutional Quant (Kalman + Hurst + EV/Kelly + SMC)"""

    def __init__(self, model_path: str = MODEL_PATH):
        self.ml = V8ModelEngine(model_path=model_path)
        self.context = ExternalContextService()
        self.tracker = SignalWinRateTracker()

        self._lock = threading.Lock()
        self._last_signal_mem: dict[str, dict] = {}

    @property
    def bundle(self):
        return self.ml.bundle

    @property
    def load_error(self):
        return self.ml.load_error

    def _get_external_context_fast(self):
        return self.context.get_external_context_fast()

    def fetch_global_news(self, session=None, ttl: float = 300.0) -> dict:
        return self.context.fetch_global_news(ttl=ttl)

    def fetch_war_news(self, session=None, ttl: float = 300.0) -> dict:
        return self.context.fetch_war_news(ttl=ttl)

    def evaluate(self, df_1h: pd.DataFrame | None, payload: dict, session=None) -> dict:
        self.ml.ensure_loaded()
        global_news, war_news, raw_m, feat_m = self.context.get_external_context_fast()

        hard_blocks, trap_blocks, soft_warnings = [], [], []
        buy_reasons, sell_reasons = [], []

        price = safe_float(payload.get("price"), 0.0)
        spread = safe_float(payload.get("spread"), 0.25)
        rsi = safe_float(payload.get("rsi"), 50.0)
        ema20 = safe_float(payload.get("ema20"), price)
        ema50 = safe_float(payload.get("ema50"), price)
        interval_key = str(payload.get("interval") or "15m").lower()
        is_1h_plus = interval_key in ("1h", "4h", "1d")
        atr_chart = max(safe_float(payload.get("atr"), 3.0 if is_1h_plus else 2.0), 1.0 if is_1h_plus else 0.6)

        cal_news = payload.get("news") or {}
        mtf = payload.get("mtf") or {}
        inst = payload.get("inst_levels") or {}
        smc = payload.get("smc") or {}
        candles = payload.get("candles") or []
        order_flow = payload.get("order_flow") or None
        sanity = payload.get("sanity") or {}
        quant = payload.get("quant") or {}
        smt = payload.get("smt") or {}

        # ---------- INSTITUTIONAL QUANTITATIVE MATH ENGINE (Kalman + Hurst + EWMA Vol + Entropy) ----------
        qmath = analyze_quant_math(candles, price)
        if qmath.get("ready"):
            buy_reasons.extend(qmath.get("notes_buy") or [])
            sell_reasons.extend(qmath.get("notes_sell") or [])
            soft_warnings.extend(qmath.get("warnings") or [])

        circuit_breaker = self.tracker.get_loss_streak(interval_key)
        if circuit_breaker.get("active") and circuit_breaker.get("reason_km"):
            soft_warnings.append(circuit_breaker["reason_km"])

        now_utc = datetime.now(timezone.utc)
        session_kz = get_session_killzone(now_utc)

        macro_snapshot = {"dxy": None, "us10y": None, "vix": None, "real10": None}
        dxy_r1, us10y_d5 = 0.0, 0.0
        if raw_m is not None and not raw_m.empty:
            last_m = raw_m.iloc[-1]
            macro_snapshot = {
                "dxy": round(float(last_m["dxy"]), 2) if pd.notna(last_m.get("dxy")) else None,
                "us10y": round(float(last_m["us10y"]), 2) if pd.notna(last_m.get("us10y")) else None,
                "vix": round(float(last_m["vix"]), 2) if pd.notna(last_m.get("vix")) else None,
                "real10": round(float(last_m["real10"]), 2) if pd.notna(last_m.get("real10")) else None,
            }
        if feat_m is not None and not feat_m.empty:
            lf = feat_m.iloc[-1]
            dxy_r1, us10y_d5 = safe_float(lf.get("dxy_r1"), 0.0), safe_float(lf.get("us10y_d5"), 0.0)

        # ---------- PILLAR 1: 10-YEAR V8 ENSEMBLE (Max 30 pts) ----------
        p1_buy, p1_sell, v8_confirmed_side = 0, 0, "NONE"
        ai_prob, ai_pct, bar_time, v8_agreement = None, None, None, 0.0
        v8_res, r0 = None, None
        min_pct = self.ml.min_percentile
        a_plus_pct = self.ml.grade_a_plus_pct

        if not self.ml.is_ready:
            soft_warnings.append("ម៉ូដែល V8 មិនទាន់ផ្ទុក — កំពុងប្រើ Quant Math + SMC")
        elif df_1h is not None and len(df_1h) >= 60:
            try:
                v8_res = self.ml.infer_cached(df_1h, feat_m, self.context.get_events(), atr_chart)
                if v8_res:
                    r0, cand_side, bar_time = v8_res["r0"], v8_res["cand_side"], v8_res["bar_time"]
                    ai_prob, ai_pct, v8_agreement = v8_res["ai_prob"], v8_res["ai_pct"], v8_res["agreement"]
                    d_buy, d_sell = v8_res["d_buy"], v8_res["d_sell"]
                    ag_mult = 0.65 + (0.35 * v8_agreement)

                    if cand_side == 1 and d_buy["pct"] >= min_pct:
                        v8_confirmed_side, p1_buy = "BUY", int(round(30 * ag_mult))
                        buy_reasons.append(f"V8 អនុម័ត BUY (Rank {d_buy['pct']*100:.0f}%)")
                    elif cand_side == -1 and d_sell["pct"] >= min_pct:
                        v8_confirmed_side, p1_sell = "SELL", int(round(30 * ag_mult))
                        sell_reasons.append(f"V8 អនុម័ត SELL (Rank {d_sell['pct']*100:.0f}%)")
                    else:
                        diff_pct = d_buy["pct"] - d_sell["pct"]
                        if d_buy["pct"] >= min_pct and diff_pct >= 0.05:
                            p1_buy = int(round(16 * ag_mult))
                            buy_reasons.append(f"V8 ផ្អៀង BUY ({d_buy['pct']*100:.0f}%)")
                        elif d_sell["pct"] >= min_pct and diff_pct <= -0.05:
                            p1_sell = int(round(16 * ag_mult))
                            sell_reasons.append(f"V8 ផ្អៀង SELL ({d_sell['pct']*100:.0f}%)")
            except Exception as e:
                soft_warnings.append(f"V8 Sync: {str(e)[:50]}")

        market_state = qa.describe_market(r0, payload, global_news, war_news, session_kz)
        if qmath.get("ready"):
            market_state["math_regime"] = qmath.get("regime")
            market_state["hurst"] = qmath.get("hurst")

        # ---------- HARD SAFETY GATES ----------
        if price <= 0:
            hard_blocks.append("មិនទាន់ទទួលបានតម្លៃមាសផ្ទាល់")
        if sanity.get("glitch_detected"):
            hard_blocks.append(f"ប្រព័ន្ធការពារ Feed Glitch៖ {sanity.get('note', 'តម្លៃខុសប្រក្រតី')}")
        if is_forex_weekend_closed(now_utc):
            hard_blocks.append("ទីផ្សារ Forex បិទចុងសប្តាហ៍ (បើកអាទិត្យ 22:00 UTC)")
        if cal_news.get("danger"):
            ev = cal_news.get("danger_event") or {}
            hard_blocks.append(f"ព័ត៌មានក្រហម USD ({ev.get('title', 'Red News')}) ជិតចេញ")
        if spread > 1.40:
            hard_blocks.append(f"Spread រីកខ្ពស់ខ្លាំង (${spread:.2f}) — ហានិភ័យ Slippage")
        elif spread > 0.80:
            soft_warnings.append(f"Spread រាងធំ (${spread:.2f}) — គួរប្រើ Lot តូច")

        # ---------- PILLAR 2: MICROSTRUCTURE + OB/FVG/CHoCH + QUANT + SMT + MTF (Max 48 pts) ----------
        ms = qa.analyze_microstructure(candles, price, ema20, ema50, atr_chart, smc, order_flow=order_flow)
        p2_buy, p2_sell = ms["buy_pts"], ms["sell_pts"]
        buy_reasons.extend(ms["notes_buy"])
        sell_reasons.extend(ms["notes_sell"])

        smc_bias = smc.get("bias", "NEUTRAL")
        if smc_bias == "BULLISH":
            p2_buy += 7
        elif smc_bias == "BEARISH":
            p2_sell += 7

        if ms.get("ob_fvg_confluence") == "BUY":
            p2_buy += 5
            buy_reasons.insert(0, "Confluence ខ្លាំង៖ Bullish OB + FVG ត្រួតស៊ីគ្នា")
        elif ms.get("ob_fvg_confluence") == "SELL":
            p2_sell += 5
            sell_reasons.insert(0, "Confluence ខ្លាំង៖ Bearish OB + FVG ត្រួតស៊ីគ្នា")

        tfs = {
            str(t.get("label") or "").upper(): str(t.get("bias") or "NEUTRAL").upper()
            for t in (mtf.get("timeframes") or [])
        }
        tf_15m = tfs.get("15M", "NEUTRAL")
        tf_1h = tfs.get("1H", "NEUTRAL")
        htf_buy = sum(1 for k in ("1H", "4H", "1D") if tfs.get(k) == "BUY")
        htf_sell = sum(1 for k in ("1H", "4H", "1D") if tfs.get(k) == "SELL")
        mtf_aligned = str(mtf.get("aligned") or "MIXED").upper()

        if mtf_aligned == "BUY":
            p2_buy += 16
            buy_reasons.append("MTF 4 Timeframes ស្របទិស BUY")
        elif mtf_aligned == "SELL":
            p2_sell += 16
            sell_reasons.append("MTF 4 Timeframes ស្របទិស SELL")
        else:
            if tf_15m == "BUY" and tf_1h == "BUY":
                p2_buy += 11
                buy_reasons.append("15m + 1H ស្របទិស BUY")
            elif htf_buy >= 2:
                p2_buy += 9
                buy_reasons.append("HTF ធំគាំទ្រ BUY")

            if tf_15m == "SELL" and tf_1h == "SELL":
                p2_sell += 11
                sell_reasons.append("15m + 1H ស្របទិស SELL")
            elif htf_sell >= 2:
                p2_sell += 9
                sell_reasons.append("HTF ធំគាំទ្រ SELL")

        vwap_val = safe_float(quant.get("vwap"), 0.0)
        vwap_dist = (price - vwap_val) if (vwap_val > 0 and price > 0) else 0.0
        cvd_div = str(quant.get("cvd_divergence") or "NONE")
        cvd_pct = int(safe_float(quant.get("cvd_pct"), 50))
        max_healthy_vwap = max(atr_chart * 3.2, 6.5)

        if quant:
            if vwap_val > 0:
                if 0.25 <= vwap_dist <= max_healthy_vwap:
                    p2_buy += 5
                    buy_reasons.append(f"តម្លៃលើ VWAP (${vwap_val:.1f})")
                elif -max_healthy_vwap <= vwap_dist <= -0.25:
                    p2_sell += 5
                    sell_reasons.append(f"តម្លៃក្រោម VWAP (${vwap_val:.1f})")

            if cvd_div == "BULL_DIV":
                p2_buy += 9
                p2_sell = max(0, p2_sell - 8)
                buy_reasons.insert(0, "CVD Divergence (BULL) — ស្ថាប័នលួចប្រមូលទិញ")
            elif cvd_div == "BEAR_DIV":
                p2_sell += 9
                p2_buy = max(0, p2_buy - 8)
                sell_reasons.insert(0, "CVD Divergence (BEAR) — ស្ថាប័នលួចលក់ចេញ")

            if cvd_pct >= 60:
                p2_buy += 5
            elif cvd_pct <= 40:
                p2_sell += 5

            poc_v = safe_float(quant.get("poc"), 0.0)
            if poc_v > 0:
                if price > poc_v and (price - poc_v) <= atr_chart * 1.6:
                    p2_buy += 4
                elif price < poc_v and (poc_v - price) <= atr_chart * 1.6:
                    p2_sell += 4

            if quant.get("squeeze_state") == "FIRING":
                if p2_buy > p2_sell:
                    p2_buy += 4
                    buy_reasons.append("Volatility Squeeze កំពុងផ្ទុះឡើង")
                elif p2_sell > p2_buy:
                    p2_sell += 4
                    sell_reasons.append("Volatility Squeeze កំពុងផ្ទុះចុះ")

        smt_sig = smt.get("signal", "NONE")
        if smt_sig == "BULL_SMT":
            p2_buy += 9
            p2_sell = max(0, p2_sell - 9)
            buy_reasons.insert(0, "XAU/XAG SMT (BULL) — ប្រាក់រឹងមិនចុះតាមមាស")
        elif smt_sig == "BEAR_SMT":
            p2_sell += 9
            p2_buy = max(0, p2_buy - 9)
            sell_reasons.insert(0, "XAU/XAG SMT (BEAR) — ប្រាក់ខ្សោយមិនឡើងតាមមាស")

        # ---------- LIVE STRUCTURE BREAKOUT & CHoCH DETECTION ----------
        recent_bull_break = ms.get("recent_choch_side") == "BUY" or ms.get("recent_bos_side") == "BUY"
        recent_bear_break = ms.get("recent_choch_side") == "SELL" or ms.get("recent_bos_side") == "SELL"
        recent_choch_side = ms.get("recent_choch_side", "NONE")

        if candles and len(candles) >= 8 and not (recent_bull_break or recent_bear_break):
            win_start_ts = safe_float(candles[-12 if len(candles) >= 12 else 0].get("time"), 0.0)
            for br in reversed(smc.get("breaks") or []):
                end_t = safe_float(br.get("end_time"), 0.0)
                if end_t >= win_start_ts:
                    bt = str(br.get("type") or "")
                    if bt.endswith("_DOWN") or bt.endswith("_DN"):
                        recent_bear_break = True
                    elif bt.endswith("_UP"):
                        recent_bull_break = True
                    break

        bull_breakout_live = False
        bear_breakdown_live = False
        if candles and len(candles) >= 7:
            prev6_hi = max(safe_float(c.get("high"), 0.0) for c in candles[-7:-1])
            prev6_lo = min(safe_float(c.get("low"), 1e9) for c in candles[-7:-1])
            if prev6_hi > 0 and price > prev6_hi and price > ema20:
                bull_breakout_live = True
                recent_bull_break = True
                p2_buy += 8
                p2_sell = max(0, p2_sell - 14)
            if prev6_lo < 1e8 and price < prev6_lo and price < ema20:
                bear_breakdown_live = True
                recent_bear_break = True
                p2_sell += 8
                p2_buy = max(0, p2_buy - 14)

        p2_buy, p2_sell = min(48, p2_buy), min(48, p2_sell)
        if ms["falling_knife"] or bear_breakdown_live or recent_choch_side == "SELL":
            p1_buy = int(p1_buy * 0.25)
        if ms["rising_rocket"] or bull_breakout_live or recent_choch_side == "BUY":
            p1_sell = int(p1_sell * 0.25)

        # ---------- PILLAR 3: MACRO + NEWS + KILLZONE + QUANT MATH (Max 25 pts + Math Adj) ----------
        fund = qa.score_fundamentals(dxy_r1, us10y_d5, macro_snapshot.get("vix"), global_news, war_news)
        p3_buy, p3_sell = fund["buy_pts"], fund["sell_pts"]
        buy_reasons.extend(fund["notes_buy"])
        sell_reasons.extend(fund["notes_sell"])

        math_buy_adj = int(qmath.get("math_buy_adj", 0)) if qmath.get("ready") else 0
        math_sell_adj = int(qmath.get("math_sell_adj", 0)) if qmath.get("ready") else 0

        kz_bonus = int(safe_float(session_kz.get("bonus"), 0))
        buy_pts = max(0, min(100, p1_buy + p2_buy + p3_buy + math_buy_adj + (kz_bonus if p2_buy > p2_sell else 0)))
        sell_pts = max(0, min(100, p1_sell + p2_sell + p3_sell + math_sell_adj + (kz_bonus if p2_sell > p2_buy else 0)))
        if rsi >= 72.0:
            buy_pts = max(0, buy_pts - 8)
        if rsi <= 28.0:
            sell_pts = max(0, sell_pts - 8)

        # ---------- ANTI-TRAP OB & FVG CONTEXT DETECTION ----------
        bull_obs, bear_obs, fvg_bull, fvg_bear = _extract_smc_zones(smc)

        near_bear_ob = None
        for sob in bear_obs:
            s_bot, s_top = safe_float(sob.get("bottom")), safe_float(sob.get("top"))
            if s_bot > 0 and (s_bot - atr_chart * 0.70) <= price <= (s_top + atr_chart * 0.30):
                near_bear_ob = (s_bot, s_top)
                break

        near_bull_ob = None
        for ob in bull_obs:
            b_bot, b_top = safe_float(ob.get("bottom")), safe_float(ob.get("top"))
            if b_bot > 0 and (b_bot - atr_chart * 0.30) <= price <= (b_top + atr_chart * 0.70):
                near_bull_ob = (b_bot, b_top)
                break

        near_bear_fvg = None
        for fg in fvg_bear:
            f_bot, f_top = safe_float(fg.get("bottom")), safe_float(fg.get("top"))
            if f_bot > 0 and not fg.get("mitigated", False) and (f_bot - atr_chart * 0.45) <= price <= (f_top + atr_chart * 0.20):
                near_bear_fvg = (f_bot, f_top)
                break

        near_bull_fvg = None
        for fg in fvg_bull:
            f_bot, f_top = safe_float(fg.get("bottom")), safe_float(fg.get("top"))
            if f_bot > 0 and not fg.get("mitigated", False) and (f_bot - atr_chart * 0.20) <= price <= (f_top + atr_chart * 0.45):
                near_bull_fvg = (f_bot, f_top)
                break

        live_c = candles[-1] if candles else {}
        c0_o, c0_c = safe_float(live_c.get("open"), price), safe_float(live_c.get("close"), price)
        live_candle_red = (c0_o - c0_c) >= max(atr_chart * 0.28, 0.35)
        live_candle_green = (c0_c - c0_o) >= max(atr_chart * 0.28, 0.35)

        of_trades = int(safe_float((order_flow or {}).get("trades_count"), 0))
        of_buy_pct = safe_float((order_flow or {}).get("buy_pct"), 50.0)
        of_sell_pct = safe_float((order_flow or {}).get("sell_pct"), 50.0)
        has_live_flow = of_trades >= 15

        # ---------- DECISION & BALANCED SNIPER THRESHOLDS ----------
        margin = buy_pts - sell_pts
        with self._lock:
            prev_mem = self._last_signal_mem.get(interval_key)
        was_same = prev_mem is not None and (time.monotonic() - prev_mem["ts"]) < 90.0

        cb_active = bool(circuit_breaker.get("active"))
        is_dead_session = kz_bonus < 0
        dead_extra = 6 if is_dead_session else 0

        base_thresh = ((68 if cb_active else 62) if interval_key in ("1m", "5m") else (66 if cb_active else 60)) + dead_extra
        min_margin = 24 if cb_active else 20
        min_rr_req = 1.60 if is_1h_plus else 1.50

        buy_thresh = (base_thresh - 3) if (was_same and prev_mem["side"] == "BUY" and not cb_active) else base_thresh
        sell_thresh = (base_thresh - 3) if (was_same and prev_mem["side"] == "SELL" and not cb_active) else base_thresh

        candidate_side, raw_score, pass_reasons = "NONE", max(buy_pts, sell_pts), []
        if buy_pts >= buy_thresh and margin >= min_margin:
            candidate_side, raw_score, pass_reasons = "BUY", buy_pts, buy_reasons
        elif sell_pts >= sell_thresh and (-margin) >= min_margin:
            candidate_side, raw_score, pass_reasons = "SELL", sell_pts, sell_reasons

        is_scalp = (not is_1h_plus) and (candidate_side != "NONE") and (mtf_aligned != candidate_side or raw_score < 70)
        ema_top, ema_bot = max(ema20, ema50), min(ema20, ema50)
        bias_for_preview = candidate_side if candidate_side != "NONE" else (
            "BUY" if price > ema_top else ("SELL" if price < ema_bot else ("BUY" if buy_pts >= sell_pts else "SELL"))
        )
        preview_plan = (
            qa.build_precision_plan(bias_for_preview, price, payload, atr_chart, spread, inst, "A", is_scalp=is_scalp)
            if price > 0 else None
        )
        is_pullback_limit = bool(preview_plan and preview_plan.get("entry_state") in ("PULLBACK", "EXTENDED"))

        # ---------- BARRIER PROBABILITY & EV CALCULATION ON PREVIEW PLAN ----------
        preview_barrier = None
        if preview_plan and qmath.get("ready"):
            preview_barrier = compute_barrier_probability(
                side=bias_for_preview,
                entry=safe_float(preview_plan.get("limit_entry") or preview_plan.get("entry"), price),
                sl=safe_float(preview_plan.get("sl"), 0.0),
                tp1=safe_float(preview_plan.get("tp1") or preview_plan.get("tp"), 0.0),
                drift_per_bar=safe_float(qmath.get("kalman_slope"), 0.0),
                sigma_per_bar=safe_float(qmath.get("sigma_bar"), atr_chart * 0.7),
                spread=spread,
            )
            preview_plan["win_prob_pct"] = preview_barrier["win_prob_pct"]
            preview_plan["ev_r"] = preview_barrier["ev_r"]
            preview_plan["kelly_risk_pct"] = preview_barrier["kelly_risk_pct"]
            preview_plan["edge_grade"] = preview_barrier["edge_grade"]

        # ---------- 7-LOCK SNIPER GATES (CHoCH + OB + FVG + MTF + FLOW + R:R + QUANT EV) ----------
        real_risk_blocks = []
        if cb_active and candidate_side != "NONE" and raw_score < 72:
            trap_blocks.append("Anti-Chop៖ រង់ចាំសញ្ញាកម្រិត A (>=72%) ទើបអនុញ្ញាតឱ្យចូល")

        if candidate_side != "NONE" and qmath.get("ready"):
            # ប្លុកជើងដែលមាន Expected Value អវិជ្ជមាន (EV <= 0.0R)
            if preview_barrier and preview_barrier["ev_r"] <= 0.0:
                trap_blocks.append(
                    f"Quant EV ទាប ({preview_barrier['ev_r']:+.2f}R | Win {preview_barrier['win_prob_pct']:.0f}%) — រង់ចាំចំណុច Limit ល្អជាង"
                )
            # ប្លុកទីផ្សារ Noise សុទ្ធ (Random Walk + Entropy ខ្ពស់ខ្លាំង)
            if qmath.get("regime") == "RANDOM_WALK" and safe_float(qmath.get("entropy"), 0.0) >= 0.90 and raw_score < 72:
                trap_blocks.append(f"ទីផ្សារ Noise ខ្ពស់ (Entropy {qmath['entropy']:.2f}) — រង់ចាំទិសដៅច្បាស់សិន")

        if candidate_side == "BUY":
            if mtf_aligned == "SELL" or htf_sell >= 2 or (interval_key in ("1m", "5m") and tf_15m == "SELL" and tf_1h == "SELL"):
                real_risk_blocks.append("ហាម BUY បញ្ច្រាសទិសធំ (MTF/HTF កំពុង SELL ខ្លាំង)")
            if smt_sig == "BEAR_SMT":
                real_risk_blocks.append("ហាម BUY៖ ជាប់អន្ទាក់ XAU/XAG BEAR_SMT")
            if recent_choch_side == "SELL":
                real_risk_blocks.append("ហាម BUY៖ ក្រាហ្វិកទើបបែក CHoCH ចុះប្តូរទិសពិត")
            elif recent_bear_break or bear_breakdown_live:
                real_risk_blocks.append("ហាម BUY៖ ក្រាហ្វិកទើបបែក BOS ចុះ")
            if price < ema_bot and ms.get("in_bullish_ob") is None:
                real_risk_blocks.append(f"ហាម BUY បញ្ច្រាស Trend៖ តម្លៃនៅក្រោម EMA 20/50 (${ema_bot:.2f})")
            elif ms["falling_knife"] or (price < ema20 and not ms["bull_reversal"]):
                real_risk_blocks.append("ហាមចាប់កាំបិតធ្លាក់ — ចាំឡើងផុត EMA 20 ឬមាន Bullish Reversal សិន")
            if cvd_div == "BEAR_DIV":
                real_risk_blocks.append("ហាម BUY៖ លុយធំកំពុងលក់ចេញ (BEAR_DIV)")

            if not is_pullback_limit:
                if near_bear_ob is not None:
                    trap_blocks.append(f"ហាម BUY បុកកំពូល Bearish OB (${near_bear_ob[0]:.2f}-${near_bear_ob[1]:.2f})")
                elif near_bear_fvg is not None:
                    trap_blocks.append(f"ហាម BUY បុកតំបន់ Bearish FVG (${near_bear_fvg[0]:.2f}-${near_bear_fvg[1]:.2f})")
                if qmath.get("ready") and safe_float(qmath.get("kalman_zscore"), 0.0) >= 2.30:
                    trap_blocks.append(f"តម្លៃហួស Kalman Z=+{qmath['kalman_zscore']:.2f} — ហាមដេញ BUY Market ចាំដាក់ Limit")
                if vwap_val > 0 and vwap_dist > max(atr_chart * 3.5, 7.5):
                    trap_blocks.append(f"ហួស VWAP ឆ្ងាយពេក (+${vwap_dist:.1f}) — ចាំថយដាក់ Limit")
                if live_candle_red and ms["buy_pressure_pct"] < 46:
                    trap_blocks.append("ទៀនផ្ទាល់កំពុងទម្លាក់ក្រហម — ចាំឈប់ចុះសិន")
                if has_live_flow and of_sell_pct >= 62.0:
                    trap_blocks.append(f"លំហូរលក់ទប់ខ្លាំង ({of_sell_pct:.0f}%) — ចាំដាក់ Limit")
                if rsi >= 74.0:
                    real_risk_blocks.append(f"RSI ({rsi:.0f}) ខ្ពស់ជ្រុល — ចាំថយសិន")
            else:
                if has_live_flow and of_sell_pct >= 62.0:
                    soft_warnings.append(f"Book លក់ទប់ {of_sell_pct:.0f}% — ដាក់ BUY Limit ចាំថយល្អជាងដេញ")

            if preview_plan and preview_plan.get("rr_num", 2.0) < min_rr_req:
                trap_blocks.append(f"R:R ទាប ({preview_plan['rr']}) — ត្រូវការ >= {min_rr_req:.2f}:1")

        elif candidate_side == "SELL":
            if mtf_aligned == "BUY" or htf_buy >= 2 or (interval_key in ("1m", "5m") and tf_15m == "BUY" and tf_1h == "BUY"):
                real_risk_blocks.append("ហាម SELL បញ្ច្រាសទិសធំ (MTF/HTF កំពុង BUY ខ្លាំង)")
            if smt_sig == "BULL_SMT":
                real_risk_blocks.append("ហាម SELL៖ ជាប់អន្ទាក់ XAU/XAG BULL_SMT")
            if recent_choch_side == "BUY":
                real_risk_blocks.append("ហាម SELL៖ ក្រាហ្វិកទើបបែក CHoCH ឡើងប្តូរទិសពិត")
            elif recent_bull_break or bull_breakout_live:
                real_risk_blocks.append("ហាម SELL៖ ក្រាហ្វិកទើបបែក BOS ឡើង")
            if price > ema_top and ms.get("in_bearish_ob") is None:
                real_risk_blocks.append(f"ហាម SELL បញ្ច្រាស Trend៖ តម្លៃនៅលើ EMA 20/50 (${ema_top:.2f})")
            elif ms["rising_rocket"] or (price > ema20 and not ms["bear_reversal"]):
                real_risk_blocks.append("ហាមទប់ឡាន — ចាំធ្លាក់ក្រោម EMA 20 ឬមាន Bearish Reversal សិន")
            if cvd_div == "BULL_DIV":
                real_risk_blocks.append("ហាម SELL៖ លុយធំកំពុងប្រមូលទិញ (BULL_DIV)")
            if has_live_flow and of_buy_pct >= 68.0:
                real_risk_blocks.append(f"ហាម SELL៖ លុយទិញសម្រុកចូលខ្លាំង ({of_buy_pct:.0f}%)")

            if not is_pullback_limit:
                if near_bull_ob is not None:
                    trap_blocks.append(f"ហាម SELL បុកបាត Bullish OB (${near_bull_ob[0]:.2f}-${near_bull_ob[1]:.2f})")
                elif near_bull_fvg is not None:
                    trap_blocks.append(f"ហាម SELL បុកតំបន់ Bullish FVG (${near_bull_fvg[0]:.2f}-${near_bull_fvg[1]:.2f})")
                if qmath.get("ready") and safe_float(qmath.get("kalman_zscore"), 0.0) <= -2.30:
                    trap_blocks.append(f"តម្លៃធ្លាក់ហួស Kalman Z={qmath['kalman_zscore']:.2f} — ហាមដេញ SELL Market ចាំដាក់ Limit")
                if vwap_val > 0 and vwap_dist < -max(atr_chart * 3.5, 7.5):
                    trap_blocks.append(f"ហួស VWAP ក្រោមឆ្ងាយពេក (${vwap_dist:.1f}) — ចាំដាក់ Limit")
                if live_candle_green and ms["buy_pressure_pct"] > 54:
                    trap_blocks.append("ទៀនផ្ទាល់កំពុងហក់បៃតង — ចាំឈប់ឡើងសិន")
                if has_live_flow and of_buy_pct >= 62.0:
                    trap_blocks.append(f"លំហូរទិញទប់ខ្លាំង ({of_buy_pct:.0f}%) — ចាំដាក់ Limit")
                if rsi <= 26.0:
                    real_risk_blocks.append(f"RSI ({rsi:.0f}) ទាបជ្រុល — ចាំងើបសិន")
            else:
                if has_live_flow and of_buy_pct >= 62.0:
                    soft_warnings.append(f"Book ទិញទប់ {of_buy_pct:.0f}% — ដាក់ SELL Limit ចាំងើបល្អជាងដេញលក់បាត")

            if preview_plan and preview_plan.get("rr_num", 2.0) < min_rr_req:
                trap_blocks.append(f"R:R ទាប ({preview_plan['rr']}) — ត្រូវការ >= {min_rr_req:.2f}:1")

        buy_trig, sell_trig = qa.compute_true_triggers(price, spread, ema20, ema50, candles, smc)

        high_conf_alert, sniper_text_km, close_confirmed = False, "", False
        status_icon = "clock"
        final_barrier = preview_barrier

        if hard_blocks or real_risk_blocks:
            status, can_trade, grade, final_side, is_danger = "BLOCKED", False, "RISK", "NONE", True
            status_icon = "shield-alert"
            confidence_score = 20
            action_km = "[BLOCKED] ហាមចូល (ការពារអន្ទាក់)"
            reasons = hard_blocks + real_risk_blocks + soft_warnings
            hud_hint_km, toast_detail_km, plan = f"[BLOCKED] {reasons[0]}", reasons[0], None
        elif candidate_side == "NONE" or trap_blocks:
            status, can_trade, grade, final_side, is_danger = "WAIT", False, "WATCH", "NONE", False
            status_icon = "clock"
            confidence_score = min(58, max(35, raw_score))
            action_km = f"[WAIT] រង់ចាំចំណុចល្អ (ផ្អៀង {bias_for_preview})"
            reasons = trap_blocks if trap_blocks else [f"រង់ចាំបែកលើ ${buy_trig:.2f} ដើម្បី BUY ឬក្រោម ${sell_trig:.2f} ដើម្បី SELL"]
            hud_hint_km, toast_detail_km, plan = f"BUY > ${buy_trig:.2f} | SELL < ${sell_trig:.2f}", reasons[0], None
        else:
            final_side, can_trade, is_danger, status = candidate_side, True, False, f"APPROVED_{candidate_side}"
            status_icon = "trending-up" if final_side == "BUY" else "trending-down"
            close_confirmed = ms["close_confirmed_buy"] if final_side == "BUY" else ms["close_confirmed_sell"]
            with self._lock:
                self._last_signal_mem[interval_key] = {"side": final_side, "ts": time.monotonic()}

            if v8_confirmed_side == final_side and ai_pct is not None and ai_pct >= a_plus_pct and raw_score >= 76:
                grade = "A+"
            elif raw_score >= 70:
                grade = "A"
            else:
                grade = "B+"

            confidence_score = raw_score
            plan = qa.build_precision_plan(final_side, price, payload, atr_chart, spread, inst, grade, is_scalp=False)

            # បំពាក់ Exact Barrier Win Prob + EV + Quarter-Kelly Risk លើផែនការចុងក្រោយ
            if plan and qmath.get("ready"):
                final_barrier = compute_barrier_probability(
                    side=final_side,
                    entry=safe_float(plan.get("entry"), price),
                    sl=safe_float(plan.get("sl"), 0.0),
                    tp1=safe_float(plan.get("tp1") or plan.get("tp"), 0.0),
                    drift_per_bar=safe_float(qmath.get("kalman_slope"), 0.0),
                    sigma_per_bar=safe_float(qmath.get("sigma_bar"), atr_chart * 0.7),
                    spread=spread,
                )
                plan["win_prob_pct"] = final_barrier["win_prob_pct"]
                plan["ev_r"] = final_barrier["ev_r"]
                plan["kelly_risk_pct"] = final_barrier["kelly_risk_pct"]
                plan["edge_grade"] = final_barrier["edge_grade"]
                kelly_r = final_barrier["kelly_risk_pct"]
                if qmath.get("tail_shock"):
                    kelly_r = round(max(0.25, kelly_r * 0.55), 2)
                plan["suggested_risk_pct"] = kelly_r

            mtf_not_opp = (
                (final_side == "BUY" and mtf_aligned != "SELL" and htf_sell < 2)
                or (final_side == "SELL" and mtf_aligned != "BUY" and htf_buy < 2)
            )
            ev_ok = (final_barrier is None) or (final_barrier["ev_r"] >= 0.12)
            if grade in ("A+", "A") and confidence_score >= 70 and mtf_not_opp and ev_ok and plan and plan.get("rr_num", 0.0) >= min_rr_req:
                high_conf_alert = True
                status_icon = "target"
                act_word = "ទិញ (BUY)" if final_side == "BUY" else "លក់ (SELL)"
                ev_str = f" | EV {final_barrier['ev_r']:+.2f}R" if final_barrier else ""
                sniper_text_km = (
                    f"[SNIPER] ឱកាសខ្ពស់ {confidence_score}% ({grade}{ev_str}) | "
                    f"គួរ{act_word} នៅ ${plan['entry']:.2f} | SL ${plan['sl']:.2f} | TP1 ${plan['tp']:.2f}"
                )

            side_km = "ទិញ (BUY)" if final_side == "BUY" else "លក់ (SELL)"
            conf_tag = "បិទទៀនបញ្ជាក់" if close_confirmed else "ទៀនកំពុងរត់"
            if plan and plan["entry_state"] in ("PULLBACK", "EXTENDED"):
                action_km = f"[LIMIT] ដាក់ {side_km} Limit នៅ ${plan['entry']:.2f} | {grade}"
                hud_hint_km = f"[LIMIT] {final_side} @ ${plan['entry']:.2f}"
            else:
                action_km = f"[ENTRY] ចូល {side_km} | {grade} ({conf_tag})"
                hud_hint_km = f"{'[SNIPER]' if high_conf_alert else '[SIGNAL]'} {final_side} ({grade} | {confidence_score}%)"
            reasons = (pass_reasons[:3] if pass_reasons else ["សញ្ញាបច្ចេកទេសស្របគ្នា"]) + soft_warnings
            toast_detail_km = sniper_text_km or " | ".join(reasons[:2])

        if final_barrier:
            qmath["win_prob_pct"] = final_barrier["win_prob_pct"]
            qmath["ev_r"] = final_barrier["ev_r"]
            qmath["kelly_risk_pct"] = final_barrier["kelly_risk_pct"]
            qmath["edge_grade"] = final_barrier["edge_grade"]

        exit_shield = qa.compute_exit_shield(price, ema20, rsi, spread, ms, cal_news, final_side if can_trade else "NONE")
        beginner_guide = qa.build_beginner_guide(
            price, interval_key, market_state, smc, candles,
            final_side, can_trade, plan, preview_plan,
            buy_trig, sell_trig, global_news, war_news, macro_snapshot,
        )
        last_hi = safe_float(candles[-1].get("high"), price) if candles else price
        last_lo = safe_float(candles[-1].get("low"), price) if candles else price
        audit_rec = (
            {
                "side": final_side, "grade": grade, "confidence": int(confidence_score),
                "is_sniper": high_conf_alert, "entry_state": plan.get("entry_state", "IN_ZONE"),
                "entry": plan["entry"], "sl": plan["sl"], "tp": plan["tp"],
            }
            if (can_trade and plan)
            else None
        )
        signal_stats = self.tracker.update_and_record(
            interval_key, price, last_hi, last_lo, audit_rec, spread=spread
        )

        return {
            "version": self.ml.version_label,
            "deployable": self.ml.deployable,
            "icon": status_icon,
            "tactical_mode": (
                "V8_CONFIRMED" if (can_trade and v8_confirmed_side == final_side)
                else ("QUANT_CONFLUENCE" if can_trade else "WAIT")
            ),
            "status": status, "grade": grade, "is_danger": is_danger,
            "high_conf_alert": high_conf_alert, "close_confirmed": close_confirmed,
            "buy_pressure_pct": ms["buy_pressure_pct"], "sniper_text_km": sniper_text_km,
            "confidence_score": int(confidence_score), "action_km": action_km,
            "hud_hint_km": hud_hint_km, "toast_detail_km": toast_detail_km,
            "can_trade": can_trade, "side": final_side,
            "ai_rank_pct": round(ai_pct * 100, 1) if ai_pct is not None else None,
            "ai_prob": round(ai_prob * 100, 1) if ai_prob is not None else None,
            "v8_agreement_pct": int(round(v8_agreement * 100)) if v8_res else None,
            "cutoff_pct": round(min_pct * 100, 0), "bar_time": bar_time,
            "session_edge": session_kz, "liquidity_sweep": ms["sweep_note"],
            "smc_context": {
                "recent_choch_side": recent_choch_side,
                "ob_fvg_confluence": ms.get("ob_fvg_confluence"),
                "in_bullish_ob": ms.get("in_bullish_ob"),
                "in_bearish_ob": ms.get("in_bearish_ob"),
                "in_bullish_fvg": ms.get("in_bullish_fvg"),
                "in_bearish_fvg": ms.get("in_bearish_fvg"),
            },
            "quant_math": qmath,
            "market_state": market_state, "exit_shield": exit_shield,
            "beginner_guide": beginner_guide, "quant": quant,
            "smt": smt, "circuit_breaker": circuit_breaker,
            "reasons": reasons, "passed": pass_reasons, "warnings": soft_warnings,
            "plan": plan, "preview_plan": preview_plan, "signal_stats": signal_stats,
            "pillars": {
                "v8_ai": {"buy": p1_buy, "sell": p1_sell, "max": 30},
                "structure_smc": {"buy": p2_buy, "sell": p2_sell, "max": 48},
                "macro_news": {"buy": p3_buy, "sell": p3_sell, "max": 25},
                "quant_math": {"buy": math_buy_adj, "sell": math_sell_adj, "max": 10},
            },
            "score_breakdown": {"buy_pts": buy_pts, "sell_pts": sell_pts, "margin": margin, "candidate_side": candidate_side},
            "macro": macro_snapshot, "global_news": global_news, "war_news": war_news,
        }


brain_service = GoldBrainService()