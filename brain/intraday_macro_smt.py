import time
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np
import yfinance as yf

from .utils import safe_float, is_forex_weekend_closed as is_forex_weekend_utc


class IntradayMacroSmtEngine:
    """
    ម៉ាស៊ីនវាស់សន្ទុះ 5m ផ្ទាល់របស់ទីផ្សារពិភពលោក (DXY, US10Y, Silver SMT)
    - ដក SI=F ចេញទាំងស្រុង បំបាត់ Error '$SI=F possibly delisted' 100%
    - ទាញទិន្នន័យព្រមគ្នា (Parallel) លឿនជាងមុន 3 ដង + Cache 60s
    - គណនា SMT Divergence តាមសរសៃ High/Low ពិតប្រាកដរាល់ពេលមានទៀនមាសថ្មី
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="macro-smt")
        self._cache_ts = 0.0
        self._cache_data = self._empty_state()
        self._ag_ohlc: dict[str, np.ndarray] | None = None

    def _empty_state(self, note: str = "កំពុងភ្ជាប់ទិន្នន័យម៉ាក្រូ 5m...") -> dict:
        return {
            "dxy_px": None,
            "dxy_chg_5m": 0.0,
            "dxy_dir": "FLAT",
            "us10y_px": None,
            "us10y_chg_5m": 0.0,
            "us10y_dir": "FLAT",
            "silver_px": None,
            "silver_chg_5m": 0.0,
            "silver_dir": "FLAT",
            "silver_source": "--",
            "macro_gold_bias": "NEUTRAL",
            "smt_signal": "NONE",
            "smt_km": "ប្រាក់ (XAG) ដើរស្របនឹងមាស",
            "summary_km": note,
            "updated_ts": 0,
        }

    def _fetch_5m_ohlc(self, symbols: tuple[str, ...]) -> tuple[dict[str, np.ndarray] | None, str]:
        for sym in symbols:
            try:
                tkr = yf.Ticker(sym)
                df = tkr.history(period="2d", interval="5m")
                if df is not None and not df.empty and len(df) >= 8:
                    sub = df[["High", "Low", "Close"]].dropna()
                    if len(sub) >= 8 and float(sub["Close"].iloc[-1]) > 0:
                        tail = sub.tail(24)
                        return {
                            "high": tail["High"].to_numpy(dtype=float),
                            "low": tail["Low"].to_numpy(dtype=float),
                            "close": tail["Close"].to_numpy(dtype=float),
                        }, sym
            except Exception:
                continue
        return None, "--"

    def _calc_momentum(self, ohlc: dict[str, np.ndarray] | None, flat_thresh_pct: float = 0.03) -> tuple[float | None, float, str]:
        if not ohlc or len(ohlc["close"]) < 4:
            return None, 0.0, "FLAT"
        arr = ohlc["close"]
        last_v = float(arr[-1])
        ref_v = float(arr[-4])
        if ref_v <= 0:
            return round(last_v, 3), 0.0, "FLAT"
        chg_pct = ((last_v - ref_v) / ref_v) * 100.0
        direction = "UP" if chg_pct >= flat_thresh_pct else ("DOWN" if chg_pct <= -flat_thresh_pct else "FLAT")
        return round(last_v, 3), round(chg_pct, 3), direction

    def _compute_smt(self, gold_candles: list[dict], ag_ohlc: dict[str, np.ndarray] | None) -> tuple[str, str]:
        if not gold_candles or len(gold_candles) < 10 or not ag_ohlc or len(ag_ohlc["close"]) < 10:
            return "NONE", "ប្រាក់ (XAG) ដើរស្របនឹងមាស"

        g_slice = gold_candles[-12:]
        g_hi = np.array([safe_float(c.get("high"), 0.0) for c in g_slice], dtype=float)
        g_lo = np.array([safe_float(c.get("low"), 0.0) for c in g_slice], dtype=float)
        if np.any(g_hi <= 0) or np.any(g_lo <= 0):
            return "NONE", "ប្រាក់ (XAG) ដើរស្របនឹងមាស"

        s_hi = ag_ohlc["high"][-12:]
        s_lo = ag_ohlc["low"][-12:]

        # ប្រៀបធៀបសរសៃ High/Low 3 ទៀនចុងក្រោយ ធៀបនឹង 9 ទៀនមុន
        g_prev_lo, g_rec_lo = float(np.min(g_lo[:-3])), float(np.min(g_lo[-3:]))
        g_prev_hi, g_rec_hi = float(np.max(g_hi[:-3])), float(np.max(g_hi[-3:]))

        s_prev_lo, s_rec_lo = float(np.min(s_lo[:-3])), float(np.min(s_lo[-3:]))
        s_prev_hi, s_rec_hi = float(np.max(s_hi[:-3])), float(np.max(s_hi[-3:]))

        # Bullish SMT: មាសចុះបោសបាតថ្មី (Lower Low) តែប្រាក់រឹងមិនចុះតាម (Higher Low)
        if g_rec_lo < g_prev_lo and s_rec_lo > s_prev_lo:
            return "BULL_SMT", "⚡ SMT ▲ ៖ ប្រាក់ (XAG) រឹងមិនចុះតាមមាស — ស្ថាប័នលួចប្រមូលទិញ!"
        # Bearish SMT: មាសឡើងបោសកំពូលថ្មី (Higher High) តែប្រាក់ខ្សោយមិនឡើងតាម (Lower High)
        if g_rec_hi > g_prev_hi and s_rec_hi < s_prev_hi:
            return "BEAR_SMT", "⚡ SMT ▼ ៖ ប្រាក់ (XAG) ខ្សោយមិនឡើងតាមមាស — អន្ទាក់លក់ចុះ!"

        return "NONE", "ប្រាក់ (XAG) ដើរស្របនឹងមាស"

    def get_snapshot(self, gold_candles: list[dict] | None = None, force: bool = False) -> dict:
        now_utc = datetime.now(timezone.utc)
        if is_forex_weekend_utc(now_utc):
            return self._empty_state("ផ្សារបិទចុងសប្តាហ៍ — បង្កកទិន្នន័យ DXY / US10Y / Silver")

        now_mono = time.monotonic()
        with self._lock:
            is_fresh = (not force) and ((now_mono - self._cache_ts) < 60.0) and self._cache_data.get("updated_ts", 0) > 0
            cached_snap = dict(self._cache_data) if is_fresh else None
            cached_ag = self._ag_ohlc if is_fresh else None

        # ទោះ Macro នៅក្នុង Cache 60s ក៏គណនា SMT ឡើងវិញតាមទៀនមាសថ្មីភ្លាមៗដែរ
        if cached_snap is not None:
            if gold_candles:
                smt_sig, smt_km = self._compute_smt(gold_candles, cached_ag)
                cached_snap["smt_signal"] = smt_sig
                cached_snap["smt_km"] = smt_km
            return cached_snap

        # ទាញទិន្នន័យទាំង 3 ព្រមគ្នា (Parallel) — មិនប្រើ SI=F ទៀតទេ
        f_dxy = self._pool.submit(self._fetch_5m_ohlc, ("DX-Y.NYB", "UUP"))
        f_y10 = self._pool.submit(self._fetch_5m_ohlc, ("^TNX",))
        f_ag = self._pool.submit(self._fetch_5m_ohlc, ("XAGUSD=X", "SLV", "PSLV"))

        try:
            dxy_ohlc, _ = f_dxy.result(timeout=5.0)
        except Exception:
            dxy_ohlc = None
        try:
            y10_ohlc, _ = f_y10.result(timeout=5.0)
        except Exception:
            y10_ohlc = None
        try:
            ag_ohlc, ag_src = f_ag.result(timeout=5.0)
        except Exception:
            ag_ohlc, ag_src = None, "--"

        dxy_px, dxy_chg, dxy_dir = self._calc_momentum(dxy_ohlc, flat_thresh_pct=0.025)
        y10_px, y10_chg, y10_dir = self._calc_momentum(y10_ohlc, flat_thresh_pct=0.08)
        ag_px, ag_chg, ag_dir = self._calc_momentum(ag_ohlc, flat_thresh_pct=0.05)

        gold_macro_pts = 0
        if dxy_dir == "DOWN":
            gold_macro_pts += 2
        elif dxy_dir == "UP":
            gold_macro_pts -= 2

        if y10_dir == "DOWN":
            gold_macro_pts += 1
        elif y10_dir == "UP":
            gold_macro_pts -= 1

        if ag_dir == "UP":
            gold_macro_pts += 1
        elif ag_dir == "DOWN":
            gold_macro_pts -= 1

        macro_bias = "BULLISH_GOLD" if gold_macro_pts >= 2 else ("BEARISH_GOLD" if gold_macro_pts <= -2 else "NEUTRAL")
        smt_sig, smt_km = self._compute_smt(gold_candles or [], ag_ohlc)

        dxy_arrow = "▲" if dxy_dir == "UP" else ("▼" if dxy_dir == "DOWN" else "→")
        y10_arrow = "▲" if y10_dir == "UP" else ("▼" if y10_dir == "DOWN" else "→")
        ag_arrow = "▲" if ag_dir == "UP" else ("▼" if ag_dir == "DOWN" else "→")

        dxy_str = f"DXY {dxy_px:.2f}{dxy_arrow}" if dxy_px else "DXY --"
        y10_str = f"US10Y {y10_px:.2f}%{y10_arrow}" if y10_px else "US10Y --"
        ag_str = f"Silver {ag_px:.2f}{ag_arrow}" if ag_px else "Silver --"

        bias_km = (
            "គាំទ្រមាសឡើង ▲" if macro_bias == "BULLISH_GOLD"
            else ("ដាក់សម្ពាធមាសចុះ ▼" if macro_bias == "BEARISH_GOLD" else "ម៉ាក្រូស្មើ")
        )

        snap = {
            "dxy_px": dxy_px,
            "dxy_chg_5m": dxy_chg,
            "dxy_dir": dxy_dir,
            "us10y_px": y10_px,
            "us10y_chg_5m": y10_chg,
            "us10y_dir": y10_dir,
            "silver_px": ag_px,
            "silver_chg_5m": ag_chg,
            "silver_dir": ag_dir,
            "silver_source": ag_src,
            "macro_gold_bias": macro_bias,
            "smt_signal": smt_sig,
            "smt_km": smt_km,
            "summary_km": f"{dxy_str} • {y10_str} • {ag_str} ({bias_km})",
            "updated_ts": int(now_utc.timestamp()),
        }

        with self._lock:
            self._cache_ts = now_mono
            self._cache_data = snap
            self._ag_ohlc = ag_ohlc
        return dict(snap)


intraday_macro_smt = IntradayMacroSmtEngine()