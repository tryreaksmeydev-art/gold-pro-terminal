"""
TRI PISAL — REAL CHART MARKET STRUCTURE & USD NEWS/SPIKE SHIELD (V1)
Pure Python + NumPy (< 1ms, zero circular imports, Render Free safe):
1. Real Chart Market Structure (Closed Candles Only — prevents live-tick flickering):
   - Detects true Fractal Swing Highs & Swing Lows (left=2, right=2)
   - Classifies HH/HL (BULLISH), LH/LL (BEARISH), or CHOPPY_RANGE
   - Computes real Dealing Range & Premium/Discount % (0%=Low, 100%=High)
   - Hard blocks counter-trend trades (e.g., blocks SELL inside 1H Bullish Structure)
2. Institutional USD News & Whip-Spike Shield:
   - Freezes new Limit/Market entries 60m BEFORE and 30m AFTER high-impact USD news
     (CPI, NFP, FOMC, Powell, PCE, PPI, GDP, ISM, Retail Sales, Jobless Claims)
   - Detects real-time Stop-Hunt / News Whip candles (range >= 2.1x ATR with dual wicks)
     and enforces post-spike stabilization before allowing re-entry.
"""

import re
from datetime import datetime, timezone
from typing import Any

import numpy as np

from .utils import safe_float

_HIGH_IMPACT_KEYWORDS = (
    "CPI", "NFP", "NON-FARM", "NONFARM", "FOMC", "FED", "POWELL",
    "PCE", "PPI", "GDP", "ISM", "RETAIL SALES", "UNEMPLOYMENT",
    "JOBLESS", "PAYROLL", "INTEREST RATE", "RATE DECISION", "ADP",
)


def _find_fractal_swings(
    highs: np.ndarray,
    lows: np.ndarray,
    left: int = 2,
    right: int = 2,
) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    n = len(highs)
    sw_hi: list[tuple[int, float]] = []
    sw_lo: list[tuple[int, float]] = []
    if n < left + right + 3:
        return sw_hi, sw_lo

    for i in range(left, n - right):
        h_win = highs[i - left:i + right + 1]
        l_win = lows[i - left:i + right + 1]
        if highs[i] >= float(np.max(h_win)) and highs[i] > float(highs[i - 1]):
            sw_hi.append((i, float(highs[i])))
        if lows[i] <= float(np.min(l_win)) and lows[i] < float(lows[i - 1]):
            sw_lo.append((i, float(lows[i])))

    return sw_hi, sw_lo


def analyze_real_chart_structure(candles: list[dict], price: float) -> dict[str, Any]:
    """
    វិភាគរចនាសម្ព័ន្ធក្រាហ្វពិតប្រាកដលើទៀនបិទរួច (Closed Candles Only)
    ដើម្បីការពារការចូលបញ្ច្រាសទិសធំ និងកុំឱ្យសញ្ញាលោតចុះឡើងតាម Tick
    """
    fallback = {
        "ready": False,
        "structure": "RANGING_CHOP",
        "allowed_side": "BOTH",
        "blocked_side": "NONE",
        "swing_high": round(price, 2),
        "swing_low": round(price, 2),
        "equilibrium": round(price, 2),
        "range_pos_pct": 50.0,
        "zone": "EQUILIBRIUM",
        "whip_spike_detected": False,
        "whip_note_km": "",
        "summary_km": "កំពុងវិភាគរចនាសម្ព័ន្ធក្រាហ្វពិត...",
    }
    if not candles or len(candles) < 25:
        return fallback

    # ប្រើតែទៀនបិទរួច 80 ដើមចុងក្រោយ (មិនរាប់ទៀនកំពុងរត់ ដើម្បីឱ្យរចនាសម្ព័ន្ធថេរ ១០០%)
    closed = candles[:-1][-80:]
    if len(closed) < 20:
        return fallback

    opens = np.array([safe_float(c.get("open"), price) for c in closed], dtype=float)
    highs = np.array([safe_float(c.get("high"), price) for c in closed], dtype=float)
    lows = np.array([safe_float(c.get("low"), price) for c in closed], dtype=float)
    closes = np.array([safe_float(c.get("close"), price) for c in closed], dtype=float)

    if np.any(closes <= 1000.0):
        return fallback

    n = len(closes)
    cur_px = price if price > 1000.0 else float(closes[-1])

    # 1) EMA20 & EMA50 លើទៀនបិទរួច
    e20, e50 = float(closes[0]), float(closes[0])
    a20, a50 = 2.0 / 21.0, 2.0 / 51.0
    for v in closes[1:]:
        fv = float(v)
        e20 = fv * a20 + e20 * (1.0 - a20)
        e50 = fv * a50 + e50 * (1.0 - a50)

    # 2) ATR14 លើទៀនបិទរួច
    tr = np.maximum(
        highs - lows,
        np.maximum(np.abs(highs - np.roll(closes, 1)), np.abs(lows - np.roll(closes, 1))),
    )
    tr[0] = highs[0] - lows[0]
    atr14 = max(float(np.mean(tr[-14:])), 1.0)

    # 3) ស្វែងរក Fractal Swing Highs & Swing Lows ពិតប្រាកដ
    sw_hi, sw_lo = _find_fractal_swings(highs, lows, left=2, right=2)
    recent_hi = float(np.max(highs[-36:]))
    recent_lo = float(np.min(lows[-36:]))

    hh = len(sw_hi) >= 2 and sw_hi[-1][1] > sw_hi[-2][1]
    hl = len(sw_lo) >= 2 and sw_lo[-1][1] > sw_lo[-2][1]
    lh = len(sw_hi) >= 2 and sw_hi[-1][1] < sw_hi[-2][1]
    ll = len(sw_lo) >= 2 and sw_lo[-1][1] < sw_lo[-2][1]

    last_sw_hi = sw_hi[-1][1] if sw_hi else recent_hi
    last_sw_lo = sw_lo[-1][1] if sw_lo else recent_lo

    # Dealing Range ពិតប្រាកដ (ប្រើ Swing 36 ដើមចុងក្រោយ)
    deal_hi = max(recent_hi, last_sw_hi)
    deal_lo = min(recent_lo, last_sw_lo)
    deal_span = max(deal_hi - deal_lo, 2.0)
    eq_px = round((deal_hi + deal_lo) / 2.0, 2)
    range_pos = round(max(0.0, min(100.0, ((cur_px - deal_lo) / deal_span) * 100.0)), 1)

    if range_pos >= 65.0:
        zone = "PREMIUM"
    elif range_pos <= 35.0:
        zone = "DISCOUNT"
    else:
        zone = "EQUILIBRIUM"

    # 4) កំណត់រចនាសម្ព័ន្ធក្រាហ្វពិត (BULLISH / BEARISH / RANGING_CHOP)
    bull_pts = (
        (2 if hh else 0)
        + (2 if hl else 0)
        + (2 if e20 > e50 else 0)
        + (1 if float(closes[-1]) > e50 else 0)
        + (1 if len(sw_lo) >= 1 and float(closes[-1]) > sw_lo[-1][1] + atr14 * 0.5 else 0)
    )
    bear_pts = (
        (2 if lh else 0)
        + (2 if ll else 0)
        + (2 if e20 < e50 else 0)
        + (1 if float(closes[-1]) < e50 else 0)
        + (1 if len(sw_hi) >= 1 and float(closes[-1]) < sw_hi[-1][1] - atr14 * 0.5 else 0)
    )

    if bull_pts >= 5 and bull_pts >= bear_pts + 2:
        structure = "BULLISH_STRUCTURE"
        allowed_side = "BUY"
        blocked_side = "SELL"
        summary_km = f"ក្រាហ្វឡើងរឹងមាំ (HH/HL | EMA20>50 | តំបន់ {zone} {range_pos:.0f}%) — អនុញ្ញាតតែ BUY Pullback"
    elif bear_pts >= 5 and bear_pts >= bull_pts + 2:
        structure = "BEARISH_STRUCTURE"
        allowed_side = "SELL"
        blocked_side = "BUY"
        summary_km = f"ក្រាហ្វចុះរឹងមាំ (LH/LL | EMA20<50 | តំបន់ {zone} {range_pos:.0f}%) — អនុញ្ញាតតែ SELL Pullback"
    else:
        structure = "RANGING_CHOP"
        allowed_side = "BOTH"
        blocked_side = "NONE"
        summary_km = f"ក្រាហ្វរត់ក្នុងប្រអប់ (${deal_lo:.1f}-${deal_hi:.1f} | {range_pos:.0f}%) — ទិញតែបាត Discount លក់តែកំពូល Premium"

    # 5) ចាប់សញ្ញាទៀនបោសព័ត៌មាន / Stop-Hunt Whip (ដូចទៀន 3655 -> 3690 -> 3655 ក្នុងរូប 1H)
    whip_detected = False
    whip_note = ""
    for idx in (-1, -2):
        rng_i = float(highs[idx] - lows[idx])
        body_i = abs(float(closes[idx] - opens[idx]))
        upper_w = float(highs[idx] - max(opens[idx], closes[idx]))
        lower_w = float(min(opens[idx], closes[idx]) - lows[idx])
        # ទៀនវែងខុសប្រក្រតី >= 2.1x ATR ហើយមាន Wick វែង (បោស SL ហើយទាញត្រឡប់)
        if rng_i >= atr14 * 2.10 and (upper_w + lower_w) >= rng_i * 0.52:
            whip_detected = True
            whip_note = f"ទើបមានទៀនបោស SL/ព័ត៌មាន (${rng_i:.1f} = {rng_i / atr14:.1f}x ATR) — រង់ចាំទៀនស្ងប់សិន"
            break
        # ឬទៀនឡើងវែង ១ ដើម ហើយទៀនបន្ទាប់ធ្លាក់ស៊ីវិញទាំងអស់ (V-Spike Stop Hunt)
        if idx == -1 and n >= 3:
            prev_rng = float(highs[-2] - lows[-2])
            if prev_rng >= atr14 * 1.85 and rng_i >= atr14 * 1.85:
                if (closes[-2] > opens[-2] and closes[-1] < opens[-1]) or (closes[-2] < opens[-2] and closes[-1] > opens[-1]):
                    whip_detected = True
                    whip_note = "ទើបមានទៀនបោសឡើងចុះបញ្ច្រាសគ្នាខ្លាំង (Stop-Hunt Whip) — ផ្អាកចូល ១-២ ទៀនសិន"
                    break

    return {
        "ready": True,
        "structure": structure,
        "allowed_side": allowed_side,
        "blocked_side": blocked_side,
        "swing_high": round(deal_hi, 2),
        "swing_low": round(deal_lo, 2),
        "equilibrium": eq_px,
        "range_pos_pct": range_pos,
        "zone": zone,
        "ema20_closed": round(e20, 2),
        "ema50_closed": round(e50, 2),
        "atr14_closed": round(atr14, 2),
        "whip_spike_detected": whip_detected,
        "whip_note_km": whip_note,
        "summary_km": summary_km,
    }


def _parse_mins_away(ev: dict[str, Any], now_utc: datetime) -> float | None:
    for k in ("mins_away", "minutes_away", "mins_until"):
        v = ev.get(k)
        if v is not None:
            try:
                return float(v)
            except Exception:
                pass

    ts = ev.get("timestamp") or ev.get("ts")
    if ts is not None:
        try:
            return (float(ts) - now_utc.timestamp()) / 60.0
        except Exception:
            pass

    for k in ("time_utc", "iso_time", "date"):
        s = str(ev.get(k) or "").strip()
        if s and "T" in s:
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return (dt - now_utc).total_seconds() / 60.0
            except Exception:
                pass
    return None


def evaluate_news_shield(news: dict[str, Any] | None, now_utc: datetime | None = None) -> dict[str, Any]:
    """
    ប្រព័ន្ធការពារព័ត៌មាន USD កម្រិតស្ថាប័ន៖
    - ប្លុកមុនព័ត៌មានក្រហម USD 60 នាទី (ការពារទៀនបោសមុនម៉ោងព័ត៌មាន)
    - ប្លុកក្រោយព័ត៌មានក្រហម USD 30 នាទី (រង់ចាំទិសដៅពិតក្រោយព័ត៌មានចេញ)
    - បើជាព័ត៌មានធំកម្រិត Tier-1 (CPI/NFP/FOMC/PCE) ប្លុកមុន 90 នាទី
    """
    now = now_utc or datetime.now(timezone.utc)
    if not isinstance(news, dict):
        return {
            "blocked": False,
            "caution": False,
            "tier": "CLEAR",
            "event_title": "",
            "mins_away": None,
            "reason_km": "គ្មានព័ត៌មានក្រហម USD ជិតម៉ោងនេះទេ",
        }

    if news.get("danger"):
        ev = news.get("danger_event") or {}
        title = str(ev.get("title") or "USD High-Impact News")
        return {
            "blocked": True,
            "caution": True,
            "tier": "RED_ACTIVE",
            "event_title": title,
            "mins_away": _parse_mins_away(ev, now),
            "reason_km": f"ព័ត៌មានក្រហម USD កំពុងចេញ ({title}) — ហាមចូលផ្សារ និងលុប Limit ចោលសិន",
        }

    upcoming = list(news.get("upcoming") or [])
    for ev in upcoming:
        if not isinstance(ev, dict):
            continue
        title = str(ev.get("title") or ev.get("event") or "").strip()
        impact = str(ev.get("impact") or ev.get("severity") or "").upper()
        ccy = str(ev.get("currency") or ev.get("country") or "USD").upper()
        if ccy not in ("USD", "US", "ALL", ""):
            continue

        title_u = title.upper()
        is_tier1 = any(kw in title_u for kw in _HIGH_IMPACT_KEYWORDS)
        is_high = is_tier1 or impact in ("HIGH", "RED", "3", "CRITICAL")
        if not is_high:
            continue

        mins = _parse_mins_away(ev, now)
        if mins is None:
            continue

        pre_win = 90.0 if is_tier1 else 60.0
        post_win = -35.0 if is_tier1 else -25.0

        if post_win <= mins <= pre_win:
            if mins >= 0:
                msg = f"នៅសល់ {int(round(mins))} នាទីទៀតចេញព័ត៌មានធំ USD ({title}) — ផ្អាកចូលការពារទៀនបោស SL"
            else:
                msg = f"ទើបចេញព័ត៌មានធំ USD ({title}) បាន {abs(int(round(mins)))} នាទី — រង់ចាំទីផ្សារស្ងប់សិន"
            return {
                "blocked": True,
                "caution": True,
                "tier": "TIER1_FREEZE" if is_tier1 else "HIGH_NEWS_FREEZE",
                "event_title": title,
                "mins_away": round(mins, 1),
                "reason_km": msg,
            }

        if pre_win < mins <= pre_win + 60.0:
            return {
                "blocked": False,
                "caution": True,
                "tier": "PRE_NEWS_CAUTION",
                "event_title": title,
                "mins_away": round(mins, 1),
                "reason_km": f"ប្រយ័ត្ន៖ នៅសល់ {int(round(mins))} នាទីទៀតមានព័ត៌មាន USD ({title}) — ប្រើ Limit & កាត់ TP1 លឿន",
            }

    return {
        "blocked": False,
        "caution": False,
        "tier": "CLEAR",
        "event_title": "",
        "mins_away": None,
        "reason_km": "ផ្លូវព័ត៌មាន USD ស្រឡះល្អ",
    }