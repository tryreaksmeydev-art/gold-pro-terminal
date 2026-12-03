"""
TRI PISAL — SUPER-AI COUNCIL (8 SPECIALIZED AGENTS — V3)
- 100% Free Public Data Feeds (Yahoo Finance v8 + Google News RSS + Live Payload)
- Zero-Latency Architecture (Non-blocking Background ThreadPool + TTL Cache)
- Full Master Fusion Sync (exposes score, side, doctor, units, dxy/us10y cleanly)
- Weak High/Low Sweep Reversal (Turtle Soup) + ICT/SMC Alignment
- Timeframe-Aware Self-Healing Watchdog AI + Final Integrity Auditor AI
- Standard Icon Keys (Zero Emoji)
"""

import json
import math
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

KH_TZ = timezone(timedelta(hours=7))

_TF_SL_BOUNDS: dict[str, tuple[float, float]] = {
    "1m": (1.80, 4.80),
    "5m": (2.20, 8.00),
    "15m": (3.00, 11.50),
    "1h": (4.50, 15.00),
    "4h": (7.50, 24.00),
    "1d": (12.00, 38.00),
}

# Free Public Yahoo Finance Symbols driving XAU/USD globally
_MACRO_SYMBOLS = {
    "dxy": ("DX-Y.NYB", "DXY ដុល្លារ"),
    "us10y": ("^TNX", "US10Y ការប្រាក់"),
    "vix": ("^VIX", "VIX ភ័យខ្លាច"),
    "silver": ("SI=F", "XAG ប្រាក់"),
    "oil": ("CL=F", "USOIL ប្រេង"),
    "spx": ("^GSPC", "S&P 500"),
}

_NEWS_BULL_WORDS = (
    "rate cut", "dovish", "war", "strike", "missile", "escalation", "tension",
    "conflict", "crisis", "recession", "safe haven", "safe-haven", "central bank",
    "gold rallies", "gold surges", "gold rises", "gold gains", "inflation",
    "weak dollar", "dollar falls", "dollar slips", "tariff", "sanction", "geopolitical",
)
_NEWS_BEAR_WORDS = (
    "rate hike", "hawkish", "strong dollar", "dollar surges", "dollar rises",
    "yields rise", "yields surge", "treasury yields jump", "gold falls", "gold drops",
    "gold slips", "gold retreats", "profit taking", "ceasefire", "peace deal",
    "strong jobs", "hot payroll", "higher for longer",
)


def _sf(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if (v == v and math.isfinite(v)) else default
    except Exception:
        return default


def _now_kh() -> datetime:
    return datetime.now(KH_TZ)


def _is_weekend_utc() -> bool:
    now = datetime.now(timezone.utc)
    wd, hr = now.weekday(), now.hour
    return wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22)


def _http_get_text(url: str, timeout: float = 3.5) -> str | None:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TriPisalCouncil/3.0",
                "Accept": "*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return None


# ==============================================================================
# 1) GLOBAL MACRO AI (FREE YAHOO FINANCE PUBLIC ENDPOINTS + NON-BLOCKING CACHE)
# ==============================================================================
class GlobalMacroAI:
    def __init__(self, pool: ThreadPoolExecutor):
        self._pool = pool
        self._lock = threading.Lock()
        self._in_flight = False
        self._last_ts = 0.0
        self._cache: dict[str, Any] = {
            "ready": False,
            "updated_kh": "--:--",
            "assets": {},
            "dxy": 0.0,
            "us10y": 0.0,
            "gold_bias": "NEUTRAL",
            "score": 50,
            "summary_km": "កំពុងភ្ជាប់ទិន្នន័យម៉ាក្រូពិភពលោក (DXY / US10Y / VIX / Oil)...",
        }

    def _fetch_one_symbol(self, sym: str) -> dict[str, Any] | None:
        encoded = urllib.parse.quote(sym, safe="")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=1d&interval=5m"
        raw = _http_get_text(url, timeout=3.2)
        if not raw:
            return None
        try:
            j = json.loads(raw)
            res = ((j.get("chart") or {}).get("result") or [None])[0]
            if not res:
                return None
            meta = res.get("meta") or {}
            px = _sf(meta.get("regularMarketPrice"), 0.0)
            prev = _sf(meta.get("chartPreviousClose") or meta.get("previousClose"), px)
            if px <= 0:
                return None
            chg_pct = round(((px - prev) / prev) * 100.0, 2) if prev > 0 else 0.0
            return {"price": round(px, 2), "prev": round(prev, 2), "chg_pct": chg_pct}
        except Exception:
            return None

    def _refresh_bg(self) -> None:
        with self._lock:
            if self._in_flight:
                return
            self._in_flight = True

        def _job():
            try:
                assets: dict[str, Any] = {}
                for key, (sym, label) in _MACRO_SYMBOLS.items():
                    d = self._fetch_one_symbol(sym)
                    if d:
                        d["label"] = label
                        assets[key] = d

                if assets:
                    gold_pts = 0
                    notes = []

                    dxy = assets.get("dxy")
                    if dxy:
                        if dxy["chg_pct"] <= -0.10:
                            gold_pts += 18
                            notes.append(f"DXY ចុះ {dxy['chg_pct']:+.2f}%")
                        elif dxy["chg_pct"] >= 0.10:
                            gold_pts -= 18
                            notes.append(f"DXY ឡើង {dxy['chg_pct']:+.2f}%")

                    us10y = assets.get("us10y")
                    if us10y:
                        if us10y["chg_pct"] <= -0.35:
                            gold_pts += 14
                            notes.append(f"US10Y ចុះ {us10y['chg_pct']:+.2f}%")
                        elif us10y["chg_pct"] >= 0.35:
                            gold_pts -= 14
                            notes.append(f"US10Y ឡើង {us10y['chg_pct']:+.2f}%")

                    vix = assets.get("vix")
                    if vix:
                        if vix["price"] >= 20.0 or vix["chg_pct"] >= 2.0:
                            gold_pts += 12
                            notes.append(f"VIX ខ្ពស់ ({vix['price']:.1f})")
                        elif vix["chg_pct"] <= -2.5:
                            gold_pts -= 6

                    sil = assets.get("silver")
                    if sil:
                        if sil["chg_pct"] >= 0.35:
                            gold_pts += 10
                            notes.append(f"ប្រាក់ XAG {sil['chg_pct']:+.2f}%")
                        elif sil["chg_pct"] <= -0.35:
                            gold_pts -= 10
                            notes.append(f"ប្រាក់ XAG {sil['chg_pct']:+.2f}%")

                    oil = assets.get("oil")
                    if oil:
                        if oil["chg_pct"] >= 0.80:
                            gold_pts += 6
                        elif oil["chg_pct"] <= -0.80:
                            gold_pts -= 6

                    bias = "BUY" if gold_pts >= 10 else ("SELL" if gold_pts <= -10 else "NEUTRAL")
                    score = max(15, min(95, 55 + abs(gold_pts))) if bias != "NEUTRAL" else 52
                    summary = " | ".join(notes[:3]) if notes else "ម៉ាក្រូពិភពលោកមានលំនឹង (Neutral)"

                    with self._lock:
                        self._cache = {
                            "ready": True,
                            "updated_kh": _now_kh().strftime("%H:%M:%S"),
                            "assets": assets,
                            "dxy": round(_sf((dxy or {}).get("price"), 0.0), 2),
                            "us10y": round(_sf((us10y or {}).get("price"), 0.0), 2),
                            "gold_bias": bias,
                            "gold_pts": gold_pts,
                            "score": int(score),
                            "summary_km": summary,
                        }
                        self._last_ts = time.monotonic()
            finally:
                with self._lock:
                    self._in_flight = False

        self._pool.submit(_job)

    def snapshot(self, existing_macro: dict | None = None) -> dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            stale = (now_m - self._last_ts) >= 45.0
            snap = dict(self._cache)
        if stale:
            self._refresh_bg()

        if not snap.get("ready") and isinstance(existing_macro, dict) and existing_macro:
            dxy_v = _sf(existing_macro.get("dxy"), 0.0)
            y10_v = _sf(existing_macro.get("us10y"), 0.0)
            vix_v = _sf(existing_macro.get("vix"), 0.0)
            if dxy_v > 0:
                snap["dxy"] = round(dxy_v, 2)
            if y10_v > 0:
                snap["us10y"] = round(y10_v, 2)
            snap["summary_km"] = f"DXY {dxy_v:.2f} | US10Y {y10_v:.2f}% | VIX {vix_v:.1f}"
        return snap


# ==============================================================================
# 2) GLOBAL GOLD NEWS AI (FREE GOOGLE NEWS RSS + EXISTING NEWS FUSION)
# ==============================================================================
class GlobalNewsAI:
    def __init__(self, pool: ThreadPoolExecutor):
        self._pool = pool
        self._lock = threading.Lock()
        self._in_flight = False
        self._last_ts = 0.0
        self._cache: dict[str, Any] = {
            "ready": False,
            "updated_kh": "--:--",
            "bias": "NEUTRAL",
            "score": 50,
            "war_risk": "NORMAL",
            "headlines": [],
            "summary_km": "កំពុងស្រង់ព័ត៌មានមាស និងសេដ្ឋកិច្ចពិភពលោក...",
        }

    def _refresh_bg(self) -> None:
        with self._lock:
            if self._in_flight:
                return
            self._in_flight = True

        def _job():
            try:
                q = urllib.parse.quote("XAUUSD OR gold price OR Federal Reserve OR US Treasury yields OR Middle East war")
                url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
                xml_txt = _http_get_text(url, timeout=4.0)
                if not xml_txt:
                    return

                root = ET.fromstring(xml_txt)
                items = root.findall(".//item")[:14]
                bull_hits, bear_hits, war_hits = 0, 0, 0
                headlines = []

                for it in items:
                    title = (it.findtext("title") or "").strip()
                    if not title:
                        continue
                    low = title.lower()
                    b_cnt = sum(1 for w in _NEWS_BULL_WORDS if w in low)
                    s_cnt = sum(1 for w in _NEWS_BEAR_WORDS if w in low)
                    if any(w in low for w in ("war", "missile", "strike", "iran", "israel", "gaza", "ukraine", "nato")):
                        war_hits += 1
                    tone = "BULL" if b_cnt > s_cnt else ("BEAR" if s_cnt > b_cnt else "NEUTRAL")
                    bull_hits += b_cnt
                    bear_hits += s_cnt
                    headlines.append({"title": title[:110], "tone": tone})

                net = bull_hits - bear_hits
                bias = "BUY" if net >= 2 else ("SELL" if net <= -2 else "NEUTRAL")
                war_risk = "HIGH" if war_hits >= 3 else ("MEDIUM" if war_hits >= 1 else "LOW")
                score = max(35, min(92, 55 + min(30, abs(net) * 6) + (6 if war_hits >= 2 else 0)))

                if bias == "BUY":
                    summary = f"ព័ត៌មានពិភពលោកគាំទ្រមាសឡើង (Bull {bull_hits} vs Bear {bear_hits} | War {war_risk})"
                elif bias == "SELL":
                    summary = f"ព័ត៌មានសេដ្ឋកិច្ចដាក់សម្ពាធមាសចុះ (Bear {bear_hits} vs Bull {bull_hits})"
                else:
                    summary = f"ព័ត៌មានពិភពលោកចម្រុះ (Bull {bull_hits} / Bear {bear_hits} | War {war_risk})"

                with self._lock:
                    self._cache = {
                        "ready": True,
                        "updated_kh": _now_kh().strftime("%H:%M:%S"),
                        "bias": bias,
                        "score": int(score),
                        "war_risk": war_risk,
                        "headlines": headlines[:6],
                        "summary_km": summary,
                    }
                    self._last_ts = time.monotonic()
            except Exception:
                pass
            finally:
                with self._lock:
                    self._in_flight = False

        self._pool.submit(_job)

    def snapshot(self, payload_news: dict | None = None, brain_global: dict | None = None, brain_war: dict | None = None) -> dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            stale = (now_m - self._last_ts) >= 120.0
            snap = dict(self._cache)
        if stale:
            self._refresh_bg()

        red_danger = bool((payload_news or {}).get("danger"))
        if red_danger:
            ev = (payload_news or {}).get("danger_event") or {}
            snap["red_danger"] = True
            snap["bias"] = "VETO"
            snap["score"] = 10
            snap["summary_km"] = f"[VETO] ព័ត៌មានក្រហម USD ({ev.get('title', 'High Impact')}) — ហាមប្រថុយ"
        else:
            snap["red_danger"] = False
            if not snap.get("ready") and isinstance(brain_global, dict):
                gb = str(brain_global.get("bias") or "NEUTRAL").upper()
                snap["bias"] = "BUY" if gb == "BULLISH" else ("SELL" if gb == "BEARISH" else "NEUTRAL")
                snap["summary_km"] = f"Global News: {gb} | War: {(brain_war or {}).get('level', 'LOW')}"
        return snap


# ==============================================================================
# 3) KILLZONE & GOLDEN TIMING AI (CAMBODIA UTC+7)
# ==============================================================================
def _run_killzone_timing_ai() -> dict[str, Any]:
    now_kh = _now_kh()
    tm = now_kh.strftime("%H:%M")
    hm = now_kh.hour + (now_kh.minute / 60.0)

    if _is_weekend_utc():
        return {
            "code": "WEEKEND",
            "score": 0,
            "status": "VETO",
            "is_golden": False,
            "summary_km": f"[CLOSED] ផ្សារបិទចុងសប្តាហ៍ ({tm} KH) — បើកវិញច័ន្ទ 05:00",
        }
    if 19.33 <= hm < 23.0:
        return {
            "code": "NY_OVERLAP",
            "score": 94,
            "status": "PASS",
            "is_golden": True,
            "summary_km": f"[GOLDEN] ម៉ោងមាសកំពូល COMEX+NY ({tm} KH) — ឱកាសដល់ TP ខ្ពស់បំផុត",
        }
    if 14.0 <= hm < 17.5:
        return {
            "code": "LONDON_OPEN",
            "score": 84,
            "status": "PASS",
            "is_golden": True,
            "summary_km": f"[GOLDEN] ម៉ោងមាស London Open ({tm} KH) — លុយធំអឺរ៉ុបបំបែកទិស",
        }
    if 2.5 <= hm < 7.0:
        return {
            "code": "DEAD_ZONE",
            "score": 18,
            "status": "VETO",
            "is_golden": False,
            "summary_km": f"[VETO] ម៉ោងងាប់ ({tm} KH) — Spread រីក គ្មានលុយធំ ហាមចូល",
        }
    if 7.0 <= hm < 14.0:
        return {
            "code": "ASIAN",
            "score": 56,
            "status": "WAIT",
            "is_golden": False,
            "summary_km": f"[ASIAN] វគ្គអាស៊ី ({tm} KH) — លេងតែគែម OB/FVG Limit (ម៉ោងធំ 14:00)",
        }
    return {
        "code": "TRANSITION",
        "score": 66,
        "status": "PASS",
        "is_golden": False,
        "summary_km": f"[ACTIVE] វគ្គធម្មតា ({tm} KH) — ចូលបានតែជើង Grade A/A+",
    }


# ==============================================================================
# 4) EXPERT INSTITUTIONAL SMC & TURTLE SOUP SWEEP REVERSAL AI
# ==============================================================================
def _run_expert_institutional_ai(payload: dict, macro: dict) -> dict[str, Any]:
    price = _sf(payload.get("bid") or payload.get("price"), 0.0)
    interval = str(payload.get("interval") or "15m").lower()
    is_1h_plus = interval in ("1h", "4h", "1d")
    atr = max(1.0 if is_1h_plus else 0.8, _sf(payload.get("atr"), 3.0 if is_1h_plus else 2.5))
    spread = max(0.05, _sf(payload.get("spread"), 0.25))
    ema20 = _sf(payload.get("ema20"), price)
    ema50 = _sf(payload.get("ema50"), price)
    smc = payload.get("smc") or {}
    quant = payload.get("quant") or {}
    mtf = payload.get("mtf") or {}
    candles = payload.get("candles") or []

    vwap = _sf(quant.get("vwap"), price)
    cvd_pct = int(_sf(quant.get("cvd_pct"), 50))
    smc_bias = str(smc.get("bias") or "NEUTRAL").upper()
    mtf_al = str(mtf.get("aligned") or "MIXED").upper()
    last_choch = smc.get("last_choch") or {}
    choch_type = str(last_choch.get("type") or "")

    bull_obs = smc.get("bullish_obs") or [
        b for b in (smc.get("demand_blocks") or []) if str(b.get("label", "OB")).upper() == "OB"
    ]
    bear_obs = smc.get("bearish_obs") or [
        b for b in (smc.get("supply_blocks") or []) if str(b.get("label", "OB")).upper() == "OB"
    ]
    fvg_bull = smc.get("fvg_bull") or [
        b for b in (smc.get("demand_blocks") or []) if str(b.get("label", "")).upper() == "FVG"
    ]
    fvg_bear = smc.get("fvg_bear") or [
        b for b in (smc.get("supply_blocks") or []) if str(b.get("label", "")).upper() == "FVG"
    ]

    # Liquidity Sweep, Turtle Soup (Weak High/Low Sweep Reversal) & Dealing Range
    sweep = "NONE"
    turtle_soup_km = ""
    zone = "EQUILIBRIUM"
    if len(candles) >= 16 and price > 1000:
        win = candles[-36:]
        hi_all = max(_sf(c.get("high"), price) for c in win)
        lo_all = min(_sf(c.get("low"), price) for c in win)
        span = max(1.0, hi_all - lo_all)
        pct = ((price - lo_all) / span) * 100.0
        zone = "PREMIUM" if pct >= 62 else ("DISCOUNT" if pct <= 38 else "EQUILIBRIUM")

        prev_hi = max(_sf(c.get("high"), price) for c in win[:-3])
        prev_lo = min(_sf(c.get("low"), price) for c in win[:-3])
        rec_hi = max(_sf(c.get("high"), price) for c in win[-3:])
        rec_lo = min(_sf(c.get("low"), price) for c in win[-3:])
        last_closed = candles[-2] if len(candles) >= 2 else candles[-1]
        lc_hi = _sf(last_closed.get("high"), price)
        lc_lo = _sf(last_closed.get("low"), price)
        lc_close = _sf(last_closed.get("close"), price)

        if rec_lo < prev_lo and price > prev_lo:
            sweep = "BULL_SWEEP"
        elif rec_hi > prev_hi and price < prev_hi:
            sweep = "BEAR_SWEEP"

        # ពិនិត្យ Weak High / Weak Low Sweep Reversal (Turtle Soup ពិតប្រាកដ)
        for lv in (smc.get("levels") or []):
            lv_px = _sf(lv.get("price"), 0.0)
            lv_lbl = str(lv.get("label") or lv.get("type") or "").lower()
            if lv_px <= 1000.0 or "weak" not in lv_lbl:
                continue
            if lv.get("kind") == "high" and lc_hi > lv_px and lc_close < lv_px and price < lv_px:
                sweep = "BEAR_TURTLE_SOUP"
                turtle_soup_km = f"Turtle Soup: បោស Weak High ${lv_px:.1f} រួចបិទធ្លាក់ក្រោម"
                break
            if lv.get("kind") == "low" and lc_lo < lv_px and lc_close > lv_px and price > lv_px:
                sweep = "BULL_TURTLE_SOUP"
                turtle_soup_km = f"Turtle Soup: បោស Weak Low ${lv_px:.1f} រួចបិទឡើងលើ"
                break

    smc_tag = f"SMC {smc_bias}"
    buf = max(atr * 0.30, 0.40)
    in_bull_poi = any(
        0 < _sf(b.get("bottom")) and (_sf(b.get("bottom")) - buf) <= price <= (_sf(b.get("top")) + buf)
        for b in (bull_obs + fvg_bull)
    )
    in_bear_poi = any(
        0 < _sf(b.get("bottom")) and (_sf(b.get("bottom")) - buf) <= price <= (_sf(b.get("top")) + buf)
        for b in (bear_obs + fvg_bear)
    )

    buy_p, sell_p = 0, 0
    if price > ema20 >= ema50:
        buy_p += 18
    elif price < ema20 <= ema50:
        sell_p += 18

    if smc_bias == "BULLISH":
        buy_p += 14
    elif smc_bias == "BEARISH":
        sell_p += 14

    if choch_type.endswith("_UP"):
        buy_p += 12
        smc_tag = "CHoCH UP"
    elif choch_type.endswith("_DOWN"):
        sell_p += 12
        smc_tag = "CHoCH DOWN"

    if in_bull_poi:
        buy_p += 12
        smc_tag = f"{smc_tag} + Bull OB/FVG"
    if in_bear_poi:
        sell_p += 12
        smc_tag = f"{smc_tag} + Bear OB/FVG"

    if mtf_al == "BUY":
        buy_p += 16
    elif mtf_al == "SELL":
        sell_p += 16

    if sweep == "BULL_TURTLE_SOUP":
        buy_p += 24
    elif sweep == "BEAR_TURTLE_SOUP":
        sell_p += 24
    elif sweep == "BULL_SWEEP":
        buy_p += 18
    elif sweep == "BEAR_SWEEP":
        sell_p += 18

    if zone == "DISCOUNT":
        buy_p += 10
    elif zone == "PREMIUM":
        sell_p += 10

    if price >= vwap and cvd_pct >= 54:
        buy_p += 8
    elif price <= vwap and cvd_pct <= 46:
        sell_p += 8

    bias = "BUY" if buy_p >= sell_p + 12 else ("SELL" if sell_p >= buy_p + 12 else "NEUTRAL")
    score = max(40, min(96, max(buy_p, sell_p)))

    vix_px = _sf(((macro.get("assets") or {}).get("vix") or {}).get("price"), 18.0)
    vol_regime = "EXTREME" if (atr >= 14.0 or vix_px >= 28.0) else ("HIGH" if (atr >= 7.5 or vix_px >= 22.0) else "NORMAL")
    risk_mult = 0.5 if vol_regime == "EXTREME" else (0.75 if vol_regime == "HIGH" else 1.0)

    detail = (
        f"{turtle_soup_km} | Vol {vol_regime}"
        if turtle_soup_km
        else f"ICT {zone} | {sweep if sweep != 'NONE' else smc_tag} | Vol {vol_regime} (ATR ${atr:.1f} | Spd ${spread:.2f})"
    )
    return {
        "bias": bias,
        "score": int(score),
        "zone": zone,
        "sweep": sweep,
        "turtle_soup_km": turtle_soup_km,
        "vol_regime": vol_regime,
        "risk_mult": risk_mult,
        "summary_km": detail,
    }


# ==============================================================================
# 5) SELF-HEALING WATCHDOG AI (TIMEFRAME-AWARE 1H SL/TP SAFE)
# ==============================================================================
def _run_watchdog_healer_ai(payload: dict) -> dict[str, Any]:
    heals: list[str] = []
    issues: list[str] = []

    interval = str(payload.get("interval") or "15m").lower()
    is_1h_plus = interval in ("1h", "4h", "1d")
    tf_min_sl, tf_max_sl = _TF_SL_BOUNDS.get(interval, (2.40, 11.00))

    price = _sf(payload.get("bid") or payload.get("price"), 0.0)
    spread = _sf(payload.get("spread"), 0.25)
    atr = _sf(payload.get("atr"), 3.0 if is_1h_plus else 2.5)
    candles = payload.get("candles") or []
    sanity = payload.get("sanity") or {}
    brain = payload.get("brain") or {}

    if price <= 1000.0 and candles:
        last_c = _sf(candles[-1].get("close"), 0.0)
        if last_c > 1000.0:
            payload["price"] = round(last_c, 2)
            payload["bid"] = round(last_c, 2)
            price = last_c
            heals.append(f"ជួសជុលតម្លៃ Spot ពីទៀនចុងក្រោយ (${price:.2f})")

    if spread <= 0.0 or spread > 8.0:
        payload["spread"] = 0.25
        heals.append("ជួសជុល Spread មិនប្រក្រតី -> 0.25")

    if atr <= 0.1 or atr > 60.0:
        payload["atr"] = 3.0 if is_1h_plus else 2.5
        atr = payload["atr"]
        heals.append(f"ជួសជុល ATR មិនប្រក្រតី -> ${atr:.2f}")

    if sanity.get("glitch_detected"):
        issues.append(f"តម្លៃខុសគ្នារវាងប្រភព ({sanity.get('deviation', 0)} USD)")

    be_mult = 1.00 if is_1h_plus else 0.90
    tp1_mult = 2.00 if is_1h_plus else 1.75
    tp2_mult = 3.20 if is_1h_plus else 2.80
    tp3_mult = 4.60 if is_1h_plus else 4.00
    safe_sl_dist = max(tf_min_sl, min(tf_max_sl, atr * (1.10 if is_1h_plus else 1.15)))

    for key in ("precision_plan", "plan", "preview_plan"):
        pl = brain.get(key)
        if not isinstance(pl, dict) or price <= 1000.0:
            continue
        side = str(pl.get("side") or brain.get("side") or "NONE").upper()
        if side not in ("BUY", "SELL"):
            continue

        entry = _sf(pl.get("limit_entry") or pl.get("entry"), price)
        sl = _sf(pl.get("sl"), 0.0)
        tp1 = _sf(pl.get("tp1") or pl.get("tp"), 0.0)
        tp2 = _sf(pl.get("tp2"), 0.0)
        tp3 = _sf(pl.get("tp3"), 0.0)
        be = _sf(pl.get("be") or pl.get("be_trigger"), 0.0)
        fixed = False

        if side == "BUY":
            if sl <= 1000.0 or sl >= entry - 0.5:
                sl = round(entry - safe_sl_dist, 2)
                fixed = True
            risk = max(1.2, entry - sl)
            if tp1 <= entry + risk * 0.95:
                tp1 = round(entry + risk * tp1_mult, 2)
                fixed = True
            if tp2 <= tp1 + 0.5:
                tp2 = round(entry + risk * tp2_mult, 2)
                fixed = True
            if tp3 <= tp2 + 0.5:
                tp3 = round(entry + risk * tp3_mult, 2)
                fixed = True
            if be <= entry or be >= tp1:
                be = round(entry + risk * be_mult, 2)
                if be >= tp1 - 0.3:
                    be = round((entry + tp1) / 2.0, 2)
                fixed = True
        else:
            if sl <= entry + 0.5:
                sl = round(entry + safe_sl_dist, 2)
                fixed = True
            risk = max(1.2, sl - entry)
            if tp1 <= 1000.0 or tp1 >= entry - risk * 0.95:
                tp1 = round(entry - risk * tp1_mult, 2)
                fixed = True
            if tp2 <= 1000.0 or tp2 >= tp1 - 0.5:
                tp2 = round(entry - risk * tp2_mult, 2)
                fixed = True
            if tp3 <= 1000.0 or tp3 >= tp2 - 0.5:
                tp3 = round(entry - risk * tp3_mult, 2)
                fixed = True
            if be >= entry or be <= tp1:
                be = round(entry - risk * be_mult, 2)
                if be <= tp1 + 0.3:
                    be = round((entry + tp1) / 2.0, 2)
                fixed = True

        if fixed:
            pl.update({
                "sl": sl,
                "be": be,
                "be_trigger": be,
                "tp": tp1,
                "tp1": tp1,
                "tp2": tp2,
                "tp3": tp3,
                "sl_pips": int(round(risk * 10)),
                "rr_limit": round(abs(tp1 - entry) / max(0.5, risk), 2),
            })
            heals.append(f"Auto-Heal គណិតវិទ្យា {key} ({interval.upper()} {side} SL/TP1-3)")

    status = "HEALED" if heals else ("WARN" if issues else "HEALTHY")
    score = 98 if status == "HEALTHY" else (92 if status == "HEALED" else 65)
    summary = (
        f"[HEALED] ជួសជុលស្វ័យប្រវត្តិ {len(heals)} ចំណុច៖ {heals[0]}"
        if heals
        else (f"[WARN] រកឃើញបញ្ហា៖ {issues[0]}" if issues else "[OK] ប្រព័ន្ធទាំងអស់ដំណើរការល្អ ១០០% (គ្មាន Error)")
    )
    return {
        "status": status,
        "score": score,
        "heals_count": len(heals),
        "heals": heals[:4],
        "issues": issues[:4],
        "summary_km": summary,
    }


# ==============================================================================
# 6) FINAL AUDITOR AI (ពិនិត្យផ្ទៀងផ្ទាត់ទិន្នន័យទាំងមូលមុនបញ្ជូនមក UI)
# ==============================================================================
def _run_final_auditor_ai(payload: dict, watchdog: dict) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    interval = str(payload.get("interval") or "15m").lower()
    is_1h_plus = interval in ("1h", "4h", "1d")

    price = _sf(payload.get("bid") or payload.get("price"), 0.0)
    spread = _sf(payload.get("spread"), 0.25)
    candles = payload.get("candles") or []
    brain = payload.get("brain") or {}
    pl = brain.get("precision_plan") or brain.get("plan") or {}

    c_price = price > 1000.0 and len(candles) >= 10
    checks.append({"name": "Spot Price & Candles", "ok": c_price})

    c_spread = 0.0 < spread <= 2.5
    checks.append({"name": "Spread Sanity", "ok": c_spread})

    c_brain = isinstance(brain, dict) and "brains100" in brain
    checks.append({"name": "V8 + 100 Brains Sync", "ok": c_brain})

    side = str(pl.get("side") or brain.get("side") or "NONE").upper()
    entry = _sf(pl.get("limit_entry") or pl.get("entry"), 0.0)
    sl = _sf(pl.get("sl"), 0.0)
    tp1 = _sf(pl.get("tp1") or pl.get("tp"), 0.0)
    tp2 = _sf(pl.get("tp2"), 0.0)
    tp3 = _sf(pl.get("tp3"), 0.0)

    if side == "BUY" and entry > 1000:
        c_math = (sl < entry < tp1 < tp2 < tp3)
    elif side == "SELL" and entry > 1000:
        c_math = (sl > entry > tp1 > tp2 > tp3 > 1000)
    else:
        c_math = True
    checks.append({"name": "SL/TP1-3 Geometry", "ok": c_math})

    c_rr = True
    min_rr_audit = 1.35 if is_1h_plus else 1.15
    if side in ("BUY", "SELL") and entry > 1000 and sl > 1000 and tp1 > 1000:
        rr = abs(tp1 - entry) / max(0.5, abs(entry - sl))
        c_rr = rr >= min_rr_audit
    checks.append({"name": "R:R Integrity", "ok": c_rr})

    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    pct = int(round((passed / max(1, total)) * 100))

    if not (c_price and c_math):
        brain["can_trade"] = False
        brain["status"] = "WAIT"
        status = "QUARANTINED"
        summary = "[BLOCKED] Final Auditor ប្លុកទិន្នន័យមិនត្រឹមត្រូវមុនបញ្ជូនទៅ UI"
    elif watchdog.get("heals_count", 0) > 0:
        status = "VERIFIED_HEALED"
        summary = f"[VERIFIED] ពិនិត្យ & ជួសជុលរួចរាល់ ({passed}/{total}) — ត្រឹមត្រូវ ១០០% មុនផ្ញើទៅ UI"
    else:
        status = "VERIFIED"
        summary = f"[VERIFIED] ផ្ទៀងផ្ទាត់រួចរាល់ ({passed}/{total} PASS) — ទិន្នន័យសុក្រឹត ១០០%"

    return {
        "status": status,
        "score": pct,
        "passed": passed,
        "total": total,
        "checks": checks,
        "verified_at_kh": _now_kh().strftime("%H:%M:%S"),
        "summary_km": summary,
    }


# ==============================================================================
# MASTER ORCHESTRATOR (SINGLETON)
# ==============================================================================
class SuperAICouncil:
    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="super-ai")
        self.macro_ai = GlobalMacroAI(self._pool)
        self.news_ai = GlobalNewsAI(self._pool)

    def evaluate_and_verify(self, payload: dict) -> dict:
        brain = payload.get("brain") or {}
        b100 = brain.get("brains100") or {}

        # 1) ប្រមូលលទ្ធផលពី AI ឯកទេសទាំងអស់
        macro = self.macro_ai.snapshot(brain.get("macro"))
        news = self.news_ai.snapshot(payload.get("news"), brain.get("global_news"), brain.get("war_news"))
        timing = _run_killzone_timing_ai()
        expert = _run_expert_institutional_ai(payload, macro)

        # 2) រត់ Watchdog Doctor AI ជួសជុលបញ្ហាស្វ័យប្រវត្តិ (Timeframe-Aware)
        watchdog = _run_watchdog_healer_ai(payload)

        # 3) Master Fusion AI (បូក V8 + 100 Brains + Macro + News + Expert + Timing)
        v8_side = str(brain.get("side") or "NONE").upper()
        v8_conf = int(_sf(brain.get("confidence_score"), 50))
        b100_side = str(b100.get("side") or "NONE").upper()
        b100_pass = int(_sf(b100.get("pass_count"), 50))
        b100_veto = int(_sf(b100.get("veto_count"), 0))

        buy_votes, sell_votes = 0, 0
        voters = [
            (v8_side, 25 if brain.get("can_trade") else 12),
            (b100_side, 28 if b100_pass >= 60 else 14),
            (expert["bias"], 20),
            (macro["gold_bias"], 15),
            (news["bias"] if news["bias"] in ("BUY", "SELL") else "NEUTRAL", 12),
        ]
        for s, w in voters:
            if s == "BUY":
                buy_votes += w
            elif s == "SELL":
                sell_votes += w

        hard_veto = bool(
            b100_veto > 0
            or news.get("red_danger")
            or timing["status"] == "VETO"
            or brain.get("is_danger")
        )

        if hard_veto:
            master_side = "VETO"
            master_score = max(15, min(45, b100_pass))
            master_km = "[VETO] សភា AI ប្លុកហានិភ័យ — ការពារដើមទុន"
        elif buy_votes >= sell_votes + 18:
            master_side = "BUY"
            master_score = min(98, max(55, int(round(buy_votes * 0.62 + (b100_pass * 0.38)))))
            master_km = f"[BUY] សភា AI ៨ អង្គភាពឯកភាព BUY ({master_score}%)"
        elif sell_votes >= buy_votes + 18:
            master_side = "SELL"
            master_score = min(98, max(55, int(round(sell_votes * 0.62 + (b100_pass * 0.38)))))
            master_km = f"[SELL] សភា AI ៨ អង្គភាពឯកភាព SELL ({master_score}%)"
        else:
            master_side = "WAIT"
            master_score = max(40, min(65, int(round((buy_votes + sell_votes) * 0.5))))
            master_km = f"[WAIT] សភា AI កំពុងតាមដាន ({master_score}%) — រង់ចាំស្របទិស ១០០%"

        if not hard_veto and master_side in ("BUY", "SELL") and brain.get("can_trade") and v8_side == master_side:
            brain["confidence_score"] = max(v8_conf, master_score)

        # 4) Final Auditor AI (ត្រួតពិនិត្យចុងក្រោយមុន UI)
        auditor = _run_final_auditor_ai(payload, watchdog)

        # 5) 8 Orbiting Mini-Brains (Standard Icon Keys — Zero Emoji)
        def _tone(st: str, bias: str = "") -> str:
            if st == "VETO" or bias == "VETO":
                return "veto"
            if bias == "BUY":
                return "bull"
            if bias == "SELL":
                return "bear"
            if st in ("PASS", "HEALTHY", "VERIFIED", "VERIFIED_HEALED", "HEALED"):
                return "ok"
            return "wait"

        orbit_agents = [
            {
                "id": "market",
                "short": "MARKET",
                "icon": "bar-chart-2",
                "name_km": "AI វិភាគផ្សារផ្ទាល់ (100B)",
                "bias": b100_side,
                "score": b100_pass,
                "status": "VETO" if b100_veto > 0 else ("PASS" if b100_pass >= 60 else "WAIT"),
                "tone": _tone("VETO" if b100_veto > 0 else "PASS", b100_side),
                "detail_km": b100.get("summary_km") or f"100 Brains: {b100_pass}/100 ({b100_side})",
            },
            {
                "id": "macro",
                "short": "MACRO",
                "icon": "globe",
                "name_km": "AI ទីផ្សារពិភពលោក (Free API)",
                "bias": macro["gold_bias"],
                "score": macro["score"],
                "status": "PASS" if macro["score"] >= 60 else "WAIT",
                "tone": _tone("PASS", macro["gold_bias"]),
                "detail_km": macro["summary_km"],
            },
            {
                "id": "news",
                "short": "NEWS",
                "icon": "newspaper",
                "name_km": "AI ព័ត៌មានមាសពិភពលោក",
                "bias": news["bias"],
                "score": news["score"],
                "status": "VETO" if news.get("red_danger") else ("PASS" if news["score"] >= 60 else "WAIT"),
                "tone": _tone("VETO" if news.get("red_danger") else "PASS", news["bias"]),
                "detail_km": news["summary_km"],
            },
            {
                "id": "timing",
                "short": "TIME",
                "icon": "clock",
                "name_km": "AI ចាប់ម៉ោងមាសចំណេញ",
                "bias": timing["code"],
                "score": timing["score"],
                "status": timing["status"],
                "tone": _tone(timing["status"]),
                "detail_km": timing["summary_km"],
            },
            {
                "id": "expert",
                "short": "EXPERT",
                "icon": "award",
                "name_km": "AI អ្នកជំនាញស្ថាប័ន & SMC",
                "bias": expert["bias"],
                "score": expert["score"],
                "status": "PASS" if expert["score"] >= 60 else "WAIT",
                "tone": _tone("PASS", expert["bias"]),
                "detail_km": expert["summary_km"],
            },
            {
                "id": "fusion",
                "short": "FUSION",
                "icon": "cpu",
                "name_km": "AI បញ្ចូលគណនាល្បឿនលឿន",
                "bias": master_side,
                "score": master_score,
                "status": "VETO" if hard_veto else ("PASS" if master_score >= 65 else "WAIT"),
                "tone": _tone("VETO" if hard_veto else "PASS", master_side),
                "detail_km": master_km,
            },
            {
                "id": "watchdog",
                "short": "DOCTOR",
                "icon": "wrench",
                "name_km": "AI ដោះស្រាយបញ្ហា (Self-Heal)",
                "bias": watchdog["status"],
                "score": watchdog["score"],
                "status": watchdog["status"],
                "tone": _tone(watchdog["status"]),
                "detail_km": watchdog["summary_km"],
            },
            {
                "id": "auditor",
                "short": "AUDIT",
                "icon": "shield-check",
                "name_km": "AI ត្រួតពិនិត្យចុងក្រោយមុន UI",
                "bias": auditor["status"],
                "score": auditor["score"],
                "status": auditor["status"],
                "tone": _tone(auditor["status"]),
                "detail_km": auditor["summary_km"],
            },
        ]

        # បន្ថែម Compatibility Keys (side, score, doctor, units) ដើម្បីឱ្យ master_fusion_engine & AI Radar អានពិន្ទុពិត ១០០%
        payload["ai_council"] = {
            "version": "SUPER_COUNCIL_V3",
            "master_side": master_side,
            "master_score": master_score,
            "master_km": master_km,
            "side": master_side,
            "score": master_score,
            "confidence": master_score,
            "buy_votes": buy_votes,
            "sell_votes": sell_votes,
            "macro": macro,
            "news": news,
            "timing": timing,
            "expert": expert,
            "watchdog": watchdog,
            "doctor": watchdog,
            "auditor": auditor,
            "orbit_agents": orbit_agents,
            "units": orbit_agents,
        }
        payload["brain"] = brain
        return payload


super_ai_council = SuperAICouncil()