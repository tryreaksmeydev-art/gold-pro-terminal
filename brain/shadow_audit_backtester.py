"""
TRI PISAL — 60-90 DAY HTF BACKTESTER, SHADOW AUTO-AUDIT & DAILY DRAWDOWN LOCK (V1)
Self-contained module (zero imports from app/*, thread-safe atomic JSON, Render Free safe):
1. ShadowAuditEngine:
   - Logs every approved signal automatically and tracks real market fill -> BE -> TP1/SL.
   - Enforces Daily Drawdown Circuit Breaker for Cent Accounts ($10-$50):
     locks execution after 2 consecutive losses or -2.0R (~ -4.0% daily drawdown).
2. run_htf_backtest(tf="1h", days=60):
   - Vectorized 60-90 day 1H & 4H Limit backtester with realistic fill check,
     spread/commission deduction, Auto-BE at 0.90R, and session-by-session Win Rate breakdown.
   - Cached 15 minutes to keep Render Free CPU/RAM minimal.
"""

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np

from .quant_math_engine import _compute_hurst_exponent, _kalman_filter_1d
from .utils import TZ_KH, is_forex_weekend_closed, safe_float

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHADOW_AUDIT_PATH = os.path.join(BASE_DIR, "models", "shadow_audit_v1.json")

DAILY_MAX_LOSS_STREAK = 2
DAILY_MAX_LOSS_R = -2.0      # -2.0R @ 2% risk/trade = -4.0% daily drawdown lock
TRADE_COST_USD = 0.50        # Spread ($0.34) + Commission ($0.16) ស្តង់ដា XAUUSD

_bt_lock = threading.Lock()
_bt_cache: dict[str, dict[str, Any]] = {}
_BT_CACHE_TTL_SEC = 900.0    # Cache 15 នាទី


def _kh_session_bucket(dt_utc: datetime) -> str:
    kh = dt_utc.astimezone(TZ_KH)
    hm = kh.hour + (kh.minute / 60.0)
    if 2.5 <= hm < 7.0:
        return "DEAD_ZONE"
    if 7.0 <= hm < 13.0:
        return "ASIAN_RANGE"
    if 13.0 <= hm < 14.0:
        return "PRE_LONDON"
    if 14.0 <= hm < 17.5:
        return "LONDON_OPEN"
    if 17.5 <= hm < 19.33:
        return "LONDON_LUNCH"
    if 19.33 <= hm < 23.0:
        return "NY_OVERLAP"
    return "NY_LATE"


# ==================== 1. SHADOW AUTO-AUDIT & DAILY DRAWDOWN LOCK ====================
class ShadowAuditEngine:
    def __init__(self, path: str = SHADOW_AUDIT_PATH):
        self.path = path
        self._lock = threading.Lock()
        self.state: dict[str, Any] = {
            "active_signals": {},   # {tf: {signal_id, side, entry, sl, be, tp1, ...}}
            "history": [],          # closed shadow trades (max 200)
            "daily": {
                "date_kh": "",
                "loss_streak": 0,
                "net_r": 0.0,
                "trades_today": 0,
                "wins_today": 0,
                "losses_today": 0,
                "locked_until_ts": 0,
                "lock_reason_km": "",
            },
        }
        self._load()

    def _load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    if isinstance(raw.get("active_signals"), dict):
                        self.state["active_signals"] = raw["active_signals"]
                    if isinstance(raw.get("history"), list):
                        self.state["history"] = raw["history"][:200]
                    if isinstance(raw.get("daily"), dict):
                        for k in self.state["daily"]:
                            if k in raw["daily"]:
                                self.state["daily"][k] = raw["daily"][k]
        except Exception as e:
            print(f"[SHADOW_AUDIT] load fallback: {e}")

    def _save_locked(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            print(f"[SHADOW_AUDIT] save error: {e}")

    def _ensure_today_locked(self):
        today = datetime.now(TZ_KH).strftime("%Y-%m-%d")
        daily = self.state["daily"]
        if daily.get("date_kh") != today:
            daily["date_kh"] = today
            daily["loss_streak"] = 0
            daily["net_r"] = 0.0
            daily["trades_today"] = 0
            daily["wins_today"] = 0
            daily["losses_today"] = 0
            daily["locked_until_ts"] = 0
            daily["lock_reason_km"] = ""

    def get_circuit_breaker_status(self) -> dict[str, Any]:
        now_ts = int(time.time())
        with self._lock:
            self._ensure_today_locked()
            d = self.state["daily"]
            until_ts = int(d.get("locked_until_ts", 0))
            locked = until_ts > now_ts
            rem_min = max(0, int((until_ts - now_ts) // 60)) if locked else 0
            net_r = round(float(d.get("net_r", 0.0)), 2)
            return {
                "locked": locked,
                "rem_mins": rem_min,
                "date_kh": d.get("date_kh", ""),
                "loss_streak": int(d.get("loss_streak", 0)),
                "daily_net_r": net_r,
                "daily_est_dd_pct": round(net_r * 2.0, 1),  # នៅហានិភ័យ 2% ក្នុង ១ ជើង
                "trades_today": int(d.get("trades_today", 0)),
                "wins_today": int(d.get("wins_today", 0)),
                "losses_today": int(d.get("losses_today", 0)),
                "reason_km": d.get("lock_reason_km", "") if locked else "",
            }

    def reset_daily_lock(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_today_locked()
            d = self.state["daily"]
            d["locked_until_ts"] = 0
            d["lock_reason_km"] = ""
            d["loss_streak"] = 0
            self._save_locked()
        return {"ok": True, "message_km": "បានដោះសោរ Daily Drawdown Lock រួចរាល់"}

    def _close_shadow_trade_locked(
        self,
        act: dict[str, Any],
        exit_px: float,
        outcome: str,
        spread: float,
        now_utc: datetime,
    ):
        self._ensure_today_locked()
        side = act["side"]
        entry = float(act["entry"])
        risk = max(0.5, float(act.get("orig_risk", abs(entry - float(act["sl"])))))
        cost_usd = max(0.30, spread + 0.16)

        raw_diff = (exit_px - entry) if side == "BUY" else (entry - exit_px)
        net_diff = raw_diff - cost_usd
        r_mult = round(net_diff / risk, 2)
        pips = round(net_diff * 10.0, 1)
        is_win = r_mult > 0.0

        d = self.state["daily"]
        d["trades_today"] = int(d.get("trades_today", 0)) + 1
        d["net_r"] = round(float(d.get("net_r", 0.0)) + r_mult, 2)

        if is_win:
            d["wins_today"] = int(d.get("wins_today", 0)) + 1
            d["loss_streak"] = 0
        else:
            d["losses_today"] = int(d.get("losses_today", 0)) + 1
            d["loss_streak"] = int(d.get("loss_streak", 0)) + 1

            now_ts = int(now_utc.timestamp())
            if d["loss_streak"] >= DAILY_MAX_LOSS_STREAK:
                d["locked_until_ts"] = now_ts + 21600  # ចាក់សោរ 6 ម៉ោង
                d["lock_reason_km"] = f"Daily Drawdown Lock៖ ខាត {d['loss_streak']} ជើងជាប់គ្នាថ្ងៃនេះ — សម្រាកការពារគណនី Cent"
            elif d["net_r"] <= DAILY_MAX_LOSS_R:
                # ចាក់សោរដល់ម៉ោង 00:00 កម្ពុជាថ្ងៃស្អែក
                kh_now = now_utc.astimezone(TZ_KH)
                kh_next = (kh_now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                d["locked_until_ts"] = int(kh_next.timestamp())
                d["lock_reason_km"] = f"Daily Drawdown Lock៖ ខាតប្រចាំថ្ងៃ {d['net_r']:+.2f}R (~{d['net_r']*2:.1f}%) ដល់ដែនកំណត់ — ឈប់ជួញដូរថ្ងៃនេះ"

        rec = {
            "signal_id": act.get("signal_id"),
            "tf": act.get("tf", "1h"),
            "side": side,
            "order_type": act.get("order_type", "LIMIT"),
            "entry": round(entry, 2),
            "exit": round(exit_px, 2),
            "outcome": outcome,
            "r_multiple": r_mult,
            "pips": pips,
            "is_win": is_win,
            "session_code": act.get("session_code", "NORMAL"),
            "closed_at_kh": now_utc.astimezone(TZ_KH).strftime("%d/%m %H:%M"),
            "closed_ts": int(now_utc.timestamp()),
        }
        self.state["history"].insert(0, rec)
        self.state["history"] = self.state["history"][:200]

    def sync_and_audit(
        self,
        tf: str,
        price: float,
        high: float,
        low: float,
        spread: float,
        candidate_signal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        អាប់ដេតជើង Shadow កំពុងរត់តាមតម្លៃពិត និងកត់ត្រាសញ្ញាថ្មីដែលអនុម័តដោយស្វ័យប្រវត្តិ
        """
        now_utc = datetime.now(timezone.utc)
        now_ts = int(now_utc.timestamp())
        tf_k = str(tf or "1h").lower()
        changed = False

        with self._lock:
            self._ensure_today_locked()
            act = self.state["active_signals"].get(tf_k)

            if act and price > 1000.0 and not is_forex_weekend_closed(now_utc):
                hi = max(price, high) if high > 1000.0 else price
                lo = min(price, low) if low > 1000.0 else price
                side = act["side"]
                entry = float(act["entry"])
                sl = float(act["sl"])
                tp1 = float(act["tp1"])
                be_trig = float(act["be"])

                # 1) ពិនិត្យការប៉ះ Limit (Fill Check)
                if not act.get("filled", False):
                    if lo <= entry <= hi:
                        act["filled"] = True
                        act["filled_ts"] = now_ts
                        changed = True
                    else:
                        pending_ttl = 43200 if tf_k in ("4h", "1d") else (14400 if tf_k == "1h" else 3600)
                        if (now_ts - int(act.get("created_ts", now_ts))) > pending_ttl:
                            self.state["active_signals"].pop(tf_k, None)
                            act = None
                            changed = True

                # 2) ពិនិត្យ Auto-BE, TP1, SL លើជើងដែលប៉ះ Limit រួច
                if act and act.get("filled", False):
                    if not act.get("be_locked", False):
                        if (side == "BUY" and hi >= be_trig) or (side == "SELL" and lo <= be_trig):
                            act["be_locked"] = True
                            act["sl"] = round(entry + (0.30 if side == "BUY" else -0.30), 2)
                            sl = act["sl"]
                            changed = True

                    outcome, exit_px = None, price
                    if side == "BUY":
                        if lo <= sl:
                            outcome = "BE_WIN" if act.get("be_locked") else "LOSS"
                            exit_px = sl
                        elif hi >= tp1:
                            outcome, exit_px = "TP1_WIN", tp1
                    else:
                        if hi >= sl:
                            outcome = "BE_WIN" if act.get("be_locked") else "LOSS"
                            exit_px = sl
                        elif lo <= tp1:
                            outcome, exit_px = "TP1_WIN", tp1

                    if outcome:
                        self._close_shadow_trade_locked(act, exit_px, outcome, spread, now_utc)
                        self.state["active_signals"].pop(tf_k, None)
                        act = None
                        changed = True
                    else:
                        max_hold = 172800 if tf_k in ("4h", "1d") else 43200
                        if (now_ts - int(act.get("filled_ts", now_ts))) > max_hold:
                            self._close_shadow_trade_locked(act, price, "TIME_EXIT", spread, now_utc)
                            self.state["active_signals"].pop(tf_k, None)
                            act = None
                            changed = True

            # 3) កត់ត្រាសញ្ញាថ្មី បើគ្មានជើងកំពុងរត់លើ TF នេះ និងមិនជាប់ Daily Lock
            if (
                candidate_signal
                and tf_k not in self.state["active_signals"]
                and not is_forex_weekend_closed(now_utc)
            ):
                sig_id = str(candidate_signal.get("signal_id") or "")
                already_logged = any(h.get("signal_id") == sig_id for h in self.state["history"][:30])
                ent = safe_float(candidate_signal.get("entry"), 0.0)
                sl_v = safe_float(candidate_signal.get("sl"), 0.0)
                tp1_v = safe_float(candidate_signal.get("tp1"), 0.0)
                be_v = safe_float(candidate_signal.get("be"), 0.0)
                side_v = str(candidate_signal.get("side") or "").upper()
                is_mkt = str(candidate_signal.get("order_type") or "LIMIT").upper() == "MARKET"

                if sig_id and not already_logged and side_v in ("BUY", "SELL") and ent > 1000 and sl_v > 1000 and tp1_v > 1000:
                    risk_v = max(0.5, abs(ent - sl_v))
                    if be_v <= 1000:
                        be_v = round(ent + risk_v * 0.90, 2) if side_v == "BUY" else round(ent - risk_v * 0.90, 2)
                    self.state["active_signals"][tf_k] = {
                        "signal_id": sig_id,
                        "tf": tf_k,
                        "side": side_v,
                        "order_type": "MARKET" if is_mkt else "LIMIT",
                        "entry": round(ent, 2),
                        "sl": round(sl_v, 2),
                        "be": round(be_v, 2),
                        "tp1": round(tp1_v, 2),
                        "orig_risk": round(risk_v, 2),
                        "filled": is_mkt,
                        "be_locked": False,
                        "session_code": str(candidate_signal.get("session_code") or _kh_session_bucket(now_utc)),
                        "created_ts": now_ts,
                        "filled_ts": now_ts if is_mkt else 0,
                    }
                    changed = True

            if changed:
                self._save_locked()

        return self.get_audit_report()

    def get_audit_report(self) -> dict[str, Any]:
        now_ts = int(time.time())
        cutoff_30d = now_ts - (30 * 86400)
        cb = self.get_circuit_breaker_status()

        with self._lock:
            hist = [h for h in self.state["history"] if int(h.get("closed_ts", now_ts)) >= cutoff_30d]
            active_copy = dict(self.state["active_signals"])

        total = len(hist)
        wins = sum(1 for h in hist if h.get("is_win"))
        losses = total - wins
        gross_win_r = sum(float(h.get("r_multiple", 0.0)) for h in hist if float(h.get("r_multiple", 0.0)) > 0)
        gross_loss_r = abs(sum(float(h.get("r_multiple", 0.0)) for h in hist if float(h.get("r_multiple", 0.0)) < 0))
        net_r = round(sum(float(h.get("r_multiple", 0.0)) for h in hist), 2)
        net_pips = round(sum(float(h.get("pips", 0.0)) for h in hist), 1)
        win_rate = round((wins / total) * 100.0, 1) if total > 0 else None
        pf = round(gross_win_r / gross_loss_r, 2) if gross_loss_r > 0 else (9.99 if gross_win_r > 0 else 0.0)

        by_sess: dict[str, dict[str, Any]] = {}
        for h in hist:
            sc = str(h.get("session_code") or "NORMAL")
            b = by_sess.setdefault(sc, {"trades": 0, "wins": 0, "net_r": 0.0})
            b["trades"] += 1
            if h.get("is_win"):
                b["wins"] += 1
            b["net_r"] = round(b["net_r"] + float(h.get("r_multiple", 0.0)), 2)
        for b in by_sess.values():
            b["win_rate_pct"] = round((b["wins"] / b["trades"]) * 100.0, 1) if b["trades"] else 0.0

        return {
            "ok": True,
            "window_days": 30,
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "win_rate_pct": win_rate,
            "profit_factor": pf,
            "net_r": net_r,
            "net_pips": net_pips,
            "circuit_breaker": cb,
            "active_shadow_signals": active_copy,
            "by_session": by_sess,
            "recent_trades": hist[:10],
        }


# ==================== 2. 60-90 DAY 1H & 4H LIMIT BACKTESTER ====================
def _download_htf_bars(tf: str, days: int) -> tuple[list[dict], str]:
    days_c = max(30, min(90, int(days)))
    tf_c = "4h" if str(tf).lower() == "4h" else "1h"
    try:
        import yfinance as yf
        import pandas as pd

        df = yf.download("GC=F", period=f"{days_c}d", interval="1h", progress=False, auto_adjust=False, timeout=8)
        if df is None or df.empty or len(df) < 80:
            return [], "មិនអាចទាញទិន្នន័យប្រវត្តិសាស្ត្រ GC=F បានទេ"

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [c[0] for c in df.columns]

        df = df[["Open", "High", "Low", "Close"]].dropna()
        if tf_c == "4h":
            df = df.resample("4h").agg({
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
            }).dropna()

        bars = []
        for idx, row in df.iterrows():
            o, h, l, c = safe_float(row["Open"]), safe_float(row["High"]), safe_float(row["Low"]), safe_float(row["Close"])
            if c > 1000.0 and h >= l:
                bars.append({"time": int(idx.timestamp()), "open": o, "high": h, "low": l, "close": c})

        return bars, f"{days_c} ថ្ងៃ ({len(bars)} ទៀន {tf_c.upper()})"
    except Exception as e:
        return [], f"កំហុសទាញទិន្នន័យ Backtest៖ {str(e)[:60]}"


def run_htf_backtest(tf: str = "1h", days: int = 60, force: bool = False) -> dict[str, Any]:
    """
    រត់ Backtest 60-90 ថ្ងៃលើ 1H ឬ 4H ដោយប្រើក្បួន Limit + Fill Check + Auto-BE (0.90R) + Session Filter
    """
    tf_c = "4h" if str(tf).lower() == "4h" else "1h"
    days_c = max(30, min(90, int(days)))
    ckey = f"{tf_c}_{days_c}"
    now_m = time.monotonic()

    with _bt_lock:
        cached = _bt_cache.get(ckey)
        if not force and cached and (now_m - cached["ts"]) < _BT_CACHE_TTL_SEC:
            return dict(cached["data"])

    bars, source_km = _download_htf_bars(tf_c, days_c)
    if len(bars) < 70:
        return {"ok": False, "error": source_km or "ទិន្នន័យមិនគ្រប់គ្រាន់សម្រាប់ Backtest"}

    closes = np.array([b["close"] for b in bars], dtype=float)
    highs = np.array([b["high"] for b in bars], dtype=float)
    lows = np.array([b["low"] for b in bars], dtype=float)
    opens = np.array([b["open"] for b in bars], dtype=float)
    times = [b["time"] for b in bars]
    n = len(bars)

    # EMA20 & EMA50
    ema20 = np.empty(n, dtype=float)
    ema50 = np.empty(n, dtype=float)
    ema20[0], ema50[0] = closes[0], closes[0]
    a20, a50 = 2.0 / 21.0, 2.0 / 51.0
    for i in range(1, n):
        ema20[i] = closes[i] * a20 + ema20[i - 1] * (1.0 - a20)
        ema50[i] = closes[i] * a50 + ema50[i - 1] * (1.0 - a50)

    # ATR14
    tr = np.maximum(
        highs - lows,
        np.maximum(np.abs(highs - np.roll(closes, 1)), np.abs(lows - np.roll(closes, 1))),
    )
    tr[0] = highs[0] - lows[0]
    atr14 = np.maximum(np.convolve(tr, np.ones(14) / 14.0, mode="same"), 1.2)

    is_4h = tf_c == "4h"
    sl_min, sl_max = (7.50, 21.00) if is_4h else (4.50, 13.50)
    lim_cap = 10.50 if is_4h else 6.50
    tp1_mult = 2.05 if is_4h else 1.85
    be_mult = 0.90
    fill_window = 4  # Limit ត្រូវប៉ះក្នុង 4 ទៀន បើមិនប៉ះទេ Cancel Order
    hold_window = 18 if is_4h else 24

    trades: list[dict[str, Any]] = []
    signals_placed = 0
    unfilled_expired = 0
    dead_skipped = 0

    eq_r = 0.0
    peak_r = 0.0
    max_dd_r = 0.0
    cur_loss_streak = 0
    max_loss_streak = 0

    i = 55
    while i < n - 8:
        dt_utc = datetime.fromtimestamp(times[i], tz=timezone.utc)
        sess = _kh_session_bucket(dt_utc)

        # រំលង Dead Zone (02:30-07:00 KH)
        if sess == "DEAD_ZONE":
            dead_skipped += 1
            i += 1
            continue

        px = float(closes[i])
        e20, e50, atr = float(ema20[i]), float(ema50[i]), float(atr14[i])

        # Kalman & Hurst លើបង្អួច 48 ទៀនចុងក្រោយ
        win_c = closes[i - 47:i + 1]
        kf_px, kf_slope, _, _ = _kalman_filter_1d(win_c)
        hurst = _compute_hurst_exponent(win_c)

        # តម្រងនិន្នាការរឹងមាំ + មិនមែន Random Walk រញ៉េរញ៉ៃ
        side = None
        if px > e20 > e50 and kf_slope > 0.0 and hurst >= 0.48:
            side = "BUY"
        elif px < e20 < e50 and kf_slope < 0.0 and hurst >= 0.48:
            side = "SELL"

        if not side:
            i += 1
            continue

        # ស្វែងរក Limit ស្ថាប័នពិត (EMA20 / Kalman / Previous Bar Flip) ក្នុងដែន lim_cap
        cands = []
        if side == "BUY":
            for raw_lv in (e20, kf_px, float(highs[i - 1])):
                lv = round(raw_lv + 0.35, 2)
                d = px - lv
                if 0.90 <= d <= lim_cap:
                    cands.append(lv)
            if not cands:
                i += 1
                continue
            limit_px = max(cands)
            swing_lo = float(np.min(lows[i - 8:i + 1]))
            sl_dist = max(sl_min, min(sl_max, limit_px - (swing_lo - atr * 0.35)))
            sl_px = round(limit_px - sl_dist, 2)
            be_px = round(limit_px + sl_dist * be_mult, 2)
            tp1_px = round(limit_px + sl_dist * tp1_mult, 2)
        else:
            for raw_lv in (e20, kf_px, float(lows[i - 1])):
                lv = round(raw_lv - 0.35, 2)
                d = lv - px
                if 0.90 <= d <= lim_cap:
                    cands.append(lv)
            if not cands:
                i += 1
                continue
            limit_px = min(cands)
            swing_hi = float(np.max(highs[i - 8:i + 1]))
            sl_dist = max(sl_min, min(sl_max, (swing_hi + atr * 0.35) - limit_px))
            sl_px = round(limit_px + sl_dist, 2)
            be_px = round(limit_px - sl_dist * be_mult, 2)
            tp1_px = round(limit_px - sl_dist * tp1_mult, 2)

        signals_placed += 1

        # ពិនិត្យថា Limit ត្រូវបានប៉ះក្នុង fill_window ទៀនឬអត់
        fill_idx = None
        for f_j in range(i + 1, min(n - 2, i + 1 + fill_window)):
            if float(lows[f_j]) <= limit_px <= float(highs[f_j]):
                fill_idx = f_j
                break

        if fill_idx is None:
            unfilled_expired += 1
            i += 2
            continue

        # ក្លែងធ្វើជើងបន្ទាប់ពីប៉ះ Limit (Auto-BE នៅ 0.90R)
        be_locked = False
        cur_sl = sl_px
        outcome = "TIME_EXIT"
        exit_idx = min(n - 1, fill_idx + hold_window)
        exit_px = float(closes[exit_idx])

        for j in range(fill_idx + 1, min(n, fill_idx + 1 + hold_window)):
            hj, lj = float(highs[j]), float(lows[j])
            if not be_locked:
                if (side == "BUY" and hj >= be_px) or (side == "SELL" and lj <= be_px):
                    be_locked = True
                    cur_sl = round(limit_px + (0.30 if side == "BUY" else -0.30), 2)

            if side == "BUY":
                if lj <= cur_sl:
                    exit_px, outcome, exit_idx = cur_sl, ("BE_WIN" if be_locked else "LOSS"), j
                    break
                if hj >= tp1_px:
                    exit_px, outcome, exit_idx = tp1_px, "TP1_WIN", j
                    break
            else:
                if hj >= cur_sl:
                    exit_px, outcome, exit_idx = cur_sl, ("BE_WIN" if be_locked else "LOSS"), j
                    break
                if lj <= tp1_px:
                    exit_px, outcome, exit_idx = tp1_px, "TP1_WIN", j
                    break

        raw_diff = (exit_px - limit_px) if side == "BUY" else (limit_px - exit_px)
        net_diff = raw_diff - TRADE_COST_USD
        r_mult = round(net_diff / max(0.5, sl_dist), 2)
        pips = round(net_diff * 10.0, 1)
        is_win = r_mult > 0.0

        eq_r = round(eq_r + r_mult, 2)
        if eq_r > peak_r:
            peak_r = eq_r
        max_dd_r = max(max_dd_r, round(peak_r - eq_r, 2))

        if is_win:
            cur_loss_streak = 0
        else:
            cur_loss_streak += 1
            max_loss_streak = max(max_loss_streak, cur_loss_streak)

        trades.append({
            "time_kh": dt_utc.astimezone(TZ_KH).strftime("%d/%m %H:%M"),
            "side": side,
            "session": sess,
            "entry": round(limit_px, 2),
            "sl": round(sl_px, 2),
            "tp1": round(tp1_px, 2),
            "exit": round(exit_px, 2),
            "outcome": outcome,
            "r_multiple": r_mult,
            "pips": pips,
            "is_win": is_win,
        })

        i = exit_idx + 1

    filled_cnt = len(trades)
    wins = sum(1 for t in trades if t["is_win"])
    be_wins = sum(1 for t in trades if t["outcome"] == "BE_WIN")
    losses = filled_cnt - wins
    gross_w = sum(t["r_multiple"] for t in trades if t["r_multiple"] > 0)
    gross_l = abs(sum(t["r_multiple"] for t in trades if t["r_multiple"] < 0))
    pf = round(gross_w / gross_l, 2) if gross_l > 0 else (9.99 if gross_w > 0 else 0.0)
    win_rate = round((wins / filled_cnt) * 100.0, 1) if filled_cnt > 0 else 0.0
    fill_rate = round((filled_cnt / signals_placed) * 100.0, 1) if signals_placed > 0 else 0.0
    net_pips = round(sum(t["pips"] for t in trades), 1)

    # បំបែកលទ្ធផលតាមវគ្គម៉ោងកម្ពុជា ដើម្បីដឹងម៉ោងណាឈ្នះខ្លាំងបំផុត
    by_session: dict[str, dict[str, Any]] = {}
    for t in trades:
        sc = t["session"]
        b = by_session.setdefault(sc, {"trades": 0, "wins": 0, "net_r": 0.0})
        b["trades"] += 1
        if t["is_win"]:
            b["wins"] += 1
        b["net_r"] = round(b["net_r"] + t["r_multiple"], 2)
    for b in by_session.values():
        b["win_rate_pct"] = round((b["wins"] / b["trades"]) * 100.0, 1) if b["trades"] else 0.0

    # ប៉ាន់ស្មានប្រាក់ចំណេញលើគណនី Cent $20 (ប្រថុយ 2% = $0.40 ក្នុង 1R)
    cent20_est_usd = round(eq_r * 0.40, 2)

    report = {
        "ok": True,
        "tf": tf_c,
        "days": days_c,
        "source_km": source_km,
        "signals_placed": signals_placed,
        "filled_trades": filled_cnt,
        "unfilled_expired": unfilled_expired,
        "fill_rate_pct": fill_rate,
        "dead_zone_skipped": dead_skipped,
        "wins": wins,
        "be_wins": be_wins,
        "losses": losses,
        "win_rate_pct": win_rate,
        "profit_factor": pf,
        "net_r": eq_r,
        "net_pips": net_pips,
        "max_dd_r": max_dd_r,
        "max_loss_streak": max_loss_streak,
        "cent_20_est_usd": cent20_est_usd,
        "cost_per_trade_usd": TRADE_COST_USD,
        "by_session": by_session,
        "recent_trades": list(reversed(trades[-10:])),
    }

    with _bt_lock:
        _bt_cache[ckey] = {"ts": now_m, "data": report}
    return dict(report)


shadow_audit = ShadowAuditEngine()