import os
import json
import threading
from datetime import datetime, timezone

import numpy as np

from .utils import TZ_KH, safe_float, is_forex_weekend_closed as is_forex_weekend_utc
from .intraday_macro_smt import intraday_macro_smt

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPERT_MEMORY_PATH = os.path.join(BASE_DIR, "models", "expert_memory.json")
COMM_PIPS = 1.6
DAILY_MAX_LOSS_STREAK = 2
DAILY_MAX_LOSS_PIPS = -150.0  # -$15 លើ Lot 0.01 -> ចាក់សោរការពារគណនី


# ==================== CAMBODIA KILLZONE CLOCK (UTC+7 INSTITUTIONAL TIMING) ====================
def evaluate_cambodia_killzone(now_utc: datetime) -> dict:
    now_kh = now_utc.astimezone(TZ_KH)
    time_str = now_kh.strftime("%H:%M")
    hm = now_kh.hour + (now_kh.minute / 60.0)

    if is_forex_weekend_utc(now_utc):
        return {
            "code": "WEEKEND_CLOSED",
            "name_km": "ទីផ្សារបិទចុងសប្តាហ៍",
            "time_kh": time_str,
            "prob_pct": 0,
            "is_golden": False,
            "is_dead": True,
            "bonus": -30,
            "next_golden_km": "បើកវិញថ្ងៃច័ន្ទ 05:00 ព្រឹក (ម៉ោងមាសដំបូង 14:00 រសៀល)",
            "truth_km": "ទីផ្សារ Forex បិទចុងសប្តាហ៍ — មិនអាចជួញដូរបានទេ ប្រើពេលនេះតេស្ត Backtest និងរៀបផែនការ។",
        }

    if 19.33 <= hm < 23.0:
        return {
            "code": "NY_OVERLAP",
            "name_km": "ម៉ោងមាសកំពូល (COMEX + NY Overlap)",
            "time_kh": time_str,
            "prob_pct": 90,
            "is_golden": True,
            "is_dead": False,
            "bonus": 10,
            "next_golden_km": "កំពុងស្ថិតក្នុងម៉ោងមាសកំពូល (ដល់ 23:00 យប់)",
            "truth_km": "ម៉ោងលុយស្ថាប័នចូលខ្លាំងបំផុត (19:20-23:00) — មាសរត់ច្បាស់ ឱកាសដល់ TP ខ្ពស់បំផុត។",
        }

    if 14.0 <= hm < 17.5:
        return {
            "code": "LONDON_OPEN",
            "name_km": "ម៉ោងមាស London Open",
            "time_kh": time_str,
            "prob_pct": 78,
            "is_golden": True,
            "is_dead": False,
            "bonus": 7,
            "next_golden_km": "ម៉ោងមាសបន្ទាប់៖ 19:20 យប់ (COMEX + NY)",
            "truth_km": "ធនាគារអឺរ៉ុបបំបែក Asian Range (14:00-17:30) — ល្អខ្លាំងសម្រាប់ជួញដូរតាម Trend។",
        }

    if 23.0 <= hm or hm < 2.5:
        return {
            "code": "NY_LATE",
            "name_km": "វគ្គ NY ចុងថ្ងៃ",
            "time_kh": time_str,
            "prob_pct": 58,
            "is_golden": False,
            "is_dead": False,
            "bonus": 0,
            "next_golden_km": "ម៉ោងមាសបន្ទាប់៖ 14:00 រសៀល (London Open)",
            "truth_km": "លំហូរលុយចាប់ផ្តើមថយ ប្រយ័ត្នការកាត់ចំណេញបត់ក្បាល — យកតែជើង Grade A/A++ ឬដាក់ Limit។",
        }

    if 17.5 <= hm < 19.33:
        return {
            "code": "LONDON_LUNCH",
            "name_km": "វគ្គសម្រាកមុន NY (London Lunch)",
            "time_kh": time_str,
            "prob_pct": 48,
            "is_golden": False,
            "is_dead": False,
            "bonus": -3,
            "next_golden_km": "រង់ចាំម៉ោងមាសកំពូល 19:20 យប់ (COMEX + NY)",
            "truth_km": "ទីផ្សារច្រើនរត់ទទឹង ឬថយ Pullback មុនផ្សារអាមេរិកបើក — ល្អសម្រាប់ដាក់ Limit ចាំ។",
        }

    if 13.0 <= hm < 14.0:
        return {
            "code": "PRE_LONDON",
            "name_km": "មុន London បើក (ប្រយ័ត្នអន្ទាក់)",
            "time_kh": time_str,
            "prob_pct": 40,
            "is_golden": False,
            "is_dead": False,
            "bonus": -5,
            "next_golden_km": "រង់ចាំ 14:00 រសៀល (London Open)",
            "truth_km": "ម៉ោងងាយមាន Judas Swing បោកទិសបោស SL មុន London បើក — រង់ចាំ 14:00 សិន។",
        }

    if 7.0 <= hm < 13.0:
        return {
            "code": "ASIAN_SESSION",
            "name_km": "វគ្គអាស៊ី (Asian Range)",
            "time_kh": time_str,
            "prob_pct": 45,
            "is_golden": False,
            "is_dead": False,
            "bonus": -4,
            "next_golden_km": "ម៉ោងមាសបន្ទាប់៖ 14:00 រសៀល (London Open)",
            "truth_km": "វគ្គអាស៊ីមាសច្រើនរត់ក្នុងប្រអប់តូច — ហាមដេញ Breakout ចាំដាក់ Limit តែគែមប្រអប់។",
        }

    return {
        "code": "DEAD_ZONE",
        "name_km": "ម៉ោងងាប់ (Dead Zone / Rollover)",
        "time_kh": time_str,
        "prob_pct": 15,
        "is_golden": False,
        "is_dead": True,
        "bonus": -18,
        "next_golden_km": "ម៉ោងមាសបន្ទាប់៖ 14:00 រសៀល (London Open)",
        "truth_km": "ម៉ោង 02:30-07:00 គ្មានលុយធំ Spread រីក ងាយបោស SL — មិនគួរជួញដូរម៉ោងនេះទេ។",
    }


# ==================== SELF-LEARNING MEMORY + PAPER TRADE + DAILY TILT LOCK ====================
class ExpertSelfLearningMemory:
    def __init__(self, path: str = EXPERT_MEMORY_PATH):
        self.path = path
        self._lock = threading.Lock()
        self.state = {
            "total_wins": 0,
            "total_losses": 0,
            "mistakes_blocked": 0,
            "net_pips": 0.0,
            "patterns": {},
            "factor_stats": {},
            "active_trade": None,
            "learned_log": [],
            "last_replay_day": "",
            "daily_date": "",
            "daily_loss_streak": 0,
            "daily_net_pips": 0.0,
            "tilt_locked_until_ts": 0,
            "tilt_reason_km": "",
        }
        self._load()

    def _load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    for k in self.state:
                        if k in raw:
                            self.state[k] = raw[k]
        except Exception as e:
            print(f"[EXPERT_MEM] load fallback: {e}")

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            print(f"[EXPERT_MEM] save error: {e}")

    def _ensure_today(self):
        today = datetime.now(TZ_KH).strftime("%Y-%m-%d")
        if self.state.get("daily_date") != today:
            self.state["daily_date"] = today
            self.state["daily_loss_streak"] = 0
            self.state["daily_net_pips"] = 0.0
            self.state["tilt_locked_until_ts"] = 0
            self.state["tilt_reason_km"] = ""

    def get_tilt_status(self) -> dict:
        now_ts = int(datetime.now(timezone.utc).timestamp())
        with self._lock:
            self._ensure_today()
            until_ts = int(self.state.get("tilt_locked_until_ts", 0))
            active = until_ts > now_ts
            rem_mins = max(0, int((until_ts - now_ts) / 60)) if active else 0
            return {
                "locked": active,
                "rem_mins": rem_mins,
                "daily_loss_streak": int(self.state.get("daily_loss_streak", 0)),
                "daily_net_pips": round(float(self.state.get("daily_net_pips", 0.0)), 1),
                "reason_km": self.state.get("tilt_reason_km", "") if active else "",
            }

    def reset_tilt_lock(self) -> dict:
        with self._lock:
            self._ensure_today()
            self.state["tilt_locked_until_ts"] = 0
            self.state["tilt_reason_km"] = ""
            self.state["daily_loss_streak"] = 0
            self._save()
        return {"ok": True, "message_km": "បានដោះសោរ Daily Tilt Lock រួចរាល់"}

    def open_manual_paper_trade(self, report: dict) -> dict:
        now_utc = datetime.now(timezone.utc)
        if is_forex_weekend_utc(now_utc):
            return {"ok": False, "error": "ផ្សារបិទចុងសប្តាហ៍ — មិនអាចបើកជើងសាកបានទេ"}

        plan = (report or {}).get("plan") or {}
        side = str((report or {}).get("bias") or "BUY").upper()
        entry = safe_float(plan.get("entry") or report.get("price"), 0.0)
        sl = safe_float(plan.get("sl"), 0.0)
        tp1 = safe_float(plan.get("tp1"), 0.0)
        be_trigger = safe_float(plan.get("be_trigger"), entry)
        is_mkt = str(plan.get("entry_mode") or "NOW") == "NOW"
        if entry <= 1000 or sl <= 1000 or tp1 <= 1000:
            return {"ok": False, "error": "មិនទាន់មានតួលេខ Entry / SL / TP គ្រប់គ្រាន់"}

        now_ts = int(now_utc.timestamp())
        now_kh = now_utc.astimezone(TZ_KH).strftime("%d/%m %H:%M")
        sig = str(((report or {}).get("pattern_memory") or {}).get("signature") or f"MANUAL|{side}")

        with self._lock:
            if self.state.get("active_trade"):
                return {"ok": False, "error": "មានជើងសាកកំពុងរត់ស្រាប់ហើយ — សូមបិទជើងចាស់សិន"}
            self.state["active_trade"] = {
                "side": side,
                "signature": sig,
                "factors": ["MANUAL_PAPER"],
                "entry": round(entry, 2),
                "sl": round(sl, 2),
                "tp1": round(tp1, 2),
                "be_trigger": round(be_trigger, 2),
                "filled": is_mkt,
                "be_locked": False,
                "manual": True,
                "created_ts": now_ts,
                "filled_ts": now_ts,
                "open_kh": now_kh,
            }
            self._save()
            return {"ok": True, "trade": dict(self.state["active_trade"])}

    def close_manual_paper_trade(self, exit_price: float, spread: float = 0.25) -> dict:
        now_utc = datetime.now(timezone.utc)
        now_ts = int(now_utc.timestamp())
        now_kh = now_utc.astimezone(TZ_KH).strftime("%d/%m %H:%M")
        cost_pips = round((max(0.0, safe_float(spread, 0.25)) * 10.0) + COMM_PIPS, 1)

        with self._lock:
            self._ensure_today()
            act = self.state.get("active_trade")
            if not act:
                return {"ok": False, "error": "គ្មានជើងសាកកំពុងរត់ទេ"}

            side = act["side"]
            entry = float(act["entry"])
            px = exit_price if exit_price > 1000 else entry
            diff = (px - entry) if side == "BUY" else (entry - px)
            pips = round((diff * 10.0) - cost_pips, 1)
            is_win = pips > 0

            self._record_outcome_locked(act, px, pips, is_win, now_ts, now_kh, manual_close=True)
            self.state["active_trade"] = None
            self._save()
            return {"ok": True, "pips": pips, "is_win": is_win, "exit": round(px, 2)}

    def _record_outcome_locked(self, act: dict, exit_px: float, pips: float, is_win: bool, now_ts: int, now_kh: str, manual_close: bool = False):
        self._ensure_today()
        side = act["side"]
        entry = float(act["entry"])
        sig = act["signature"]

        pat = self.state["patterns"].setdefault(
            sig, {"wins": 0, "losses": 0, "streak_loss": 0, "streak_win": 0, "last_ts": now_ts}
        )
        for fk in (act.get("factors") or []):
            fs = self.state["factor_stats"].setdefault(fk, {"wins": 0, "losses": 0})
            if is_win:
                fs["wins"] = int(fs["wins"]) + 1
            else:
                fs["losses"] = int(fs["losses"]) + 1

        self.state["daily_net_pips"] = round(float(self.state.get("daily_net_pips", 0.0)) + pips, 1)

        if is_win:
            self.state["total_wins"] = int(self.state["total_wins"]) + 1
            pat["wins"] = int(pat["wins"]) + 1
            pat["streak_win"] = int(pat.get("streak_win", 0)) + 1
            pat["streak_loss"] = 0
            self.state["daily_loss_streak"] = 0
            tag = "បិទដៃ" if manual_close else "TP/BE"
            lesson_km = f"ឈ្នះ ({side} {tag} +{pips:.0f}p) — បង្កើនពិន្ទុទំនុកចិត្ត"
        else:
            self.state["total_losses"] = int(self.state["total_losses"]) + 1
            pat["losses"] = int(pat["losses"]) + 1
            pat["streak_loss"] = int(pat.get("streak_loss", 0)) + 1
            pat["streak_win"] = 0
            self.state["daily_loss_streak"] = int(self.state.get("daily_loss_streak", 0)) + 1
            lesson_km = f"ខាត ({side} {pips:.0f}p) — ចងចាំកំហុស & កាត់បន្ថយទម្រង់នេះ"

            if self.state["daily_loss_streak"] >= DAILY_MAX_LOSS_STREAK:
                self.state["tilt_locked_until_ts"] = now_ts + 14400
                self.state["tilt_reason_km"] = f"សោរការពារគណនី៖ ខាត {self.state['daily_loss_streak']} ជើងជាប់គ្នាថ្ងៃនេះ — សម្រាកដល់វគ្គបន្ទាប់"
            elif self.state["daily_net_pips"] <= DAILY_MAX_LOSS_PIPS:
                self.state["tilt_locked_until_ts"] = now_ts + 21600
                self.state["tilt_reason_km"] = f"សោរការពារគណនី៖ ខាតប្រចាំថ្ងៃ {self.state['daily_net_pips']}p ដល់ដែនកំណត់ — ឈប់ជួញដូរថ្ងៃនេះ"

        pat["last_ts"] = now_ts
        self.state["net_pips"] = round(float(self.state.get("net_pips", 0.0)) + pips, 1)
        self.state["learned_log"].insert(0, {
            "time_kh": now_kh,
            "side": side,
            "result": "WIN" if is_win else "LOSS",
            "pips": pips,
            "entry": round(entry, 2),
            "exit": round(exit_px, 2),
            "signature": sig,
            "lesson_km": lesson_km,
        })
        self.state["learned_log"] = self.state["learned_log"][:15]

    def inspect_pattern(self, sig: str, active_factors: list[str]) -> dict:
        with self._lock:
            rec = dict(self.state["patterns"].get(sig) or {})
            f_map = {k: dict(self.state["factor_stats"].get(k) or {}) for k in active_factors}

        w = int(rec.get("wins", 0))
        l = int(rec.get("losses", 0))
        sl_streak = int(rec.get("streak_loss", 0))
        sw_streak = int(rec.get("streak_win", 0))
        n = w + l
        raw_wr = round((w / n) * 100.0, 1) if n > 0 else None

        factor_adj = 0
        for fk, fv in f_map.items():
            fw, fl = int(fv.get("wins", 0)), int(fv.get("losses", 0))
            fn = fw + fl
            if fn >= 3:
                fwr = fw / fn
                if fwr >= 0.65:
                    factor_adj += 2
                elif fwr < 0.38:
                    factor_adj -= 2
        factor_adj = max(-6, min(6, factor_adj))

        blacklisted = (sl_streak >= 2) or (n >= 3 and (w / n) < 0.40)
        boosted = (not blacklisted) and ((sw_streak >= 2) or (n >= 3 and (w / n) >= 0.65))

        score_adj = factor_adj
        status_km = "ទម្រង់ថ្មី — កំពុងសិក្សាពីទីផ្សារពិត"
        if blacklisted:
            score_adj = -25
            status_km = f"ប្លុកកំហុសចាស់៖ ទម្រង់នេះធ្លាប់ឈ្នះ {w} / ខាត {l} — ហាមជាន់កំហុសដដែល"
        elif boosted:
            score_adj = min(14, 6 + sw_streak * 2 + max(0, factor_adj))
            status_km = f"ទម្រង់ឈ្នះខ្ពស់៖ ធ្លាប់ឈ្នះ {w} / ខាត {l} ({raw_wr}%)"
        elif l >= 1 and w == 0:
            score_adj = -8 + min(0, factor_adj)
            status_km = f"ប្រុងប្រយ័ត្ន៖ ទម្រង់នេះធ្លាប់ខាត {l} ដង"
        elif w >= 1:
            score_adj = 4 + factor_adj
            status_km = f"ធ្លាប់ឈ្នះ {w} / ខាត {l} ({raw_wr}%)"

        return {
            "signature": sig,
            "wins": w,
            "losses": l,
            "samples": n,
            "raw_win_rate": raw_wr,
            "blacklisted": blacklisted,
            "boosted": boosted,
            "score_adj": score_adj,
            "status_km": status_km,
        }

    def note_mistake_blocked(self):
        with self._lock:
            self.state["mistakes_blocked"] = int(self.state.get("mistakes_blocked", 0)) + 1
            self._save()

    def seed_from_replay(self, replay_trades: list[dict], traps_avoided: int) -> bool:
        today_str = datetime.now(TZ_KH).strftime("%Y-%m-%d")
        now_ts = int(datetime.now(timezone.utc).timestamp())

        with self._lock:
            if self.state.get("last_replay_day") == today_str:
                return False

            for tr in replay_trades:
                sig = tr["signature"]
                is_win = bool(tr["is_win"])
                pips = float(tr["pips"])

                pat = self.state["patterns"].setdefault(
                    sig, {"wins": 0, "losses": 0, "streak_loss": 0, "streak_win": 0, "last_ts": now_ts}
                )
                for fk in (tr.get("factors") or []):
                    fs = self.state["factor_stats"].setdefault(fk, {"wins": 0, "losses": 0})
                    if is_win:
                        fs["wins"] = int(fs["wins"]) + 1
                    else:
                        fs["losses"] = int(fs["losses"]) + 1

                if is_win:
                    self.state["total_wins"] = int(self.state["total_wins"]) + 1
                    pat["wins"] = int(pat["wins"]) + 1
                    pat["streak_win"] = int(pat.get("streak_win", 0)) + 1
                    pat["streak_loss"] = 0
                else:
                    self.state["total_losses"] = int(self.state["total_losses"]) + 1
                    pat["losses"] = int(pat["losses"]) + 1
                    pat["streak_loss"] = int(pat.get("streak_loss", 0)) + 1
                    pat["streak_win"] = 0
                pat["last_ts"] = now_ts
                self.state["net_pips"] = round(float(self.state.get("net_pips", 0.0)) + pips, 1)

            if replay_trades:
                w_cnt = sum(1 for t in replay_trades if t["is_win"])
                l_cnt = len(replay_trades) - w_cnt
                self.state["learned_log"].insert(0, {
                    "time_kh": datetime.now(TZ_KH).strftime("%d/%m %H:%M"),
                    "side": "REPLAY",
                    "result": "WIN" if w_cnt >= l_cnt else "LOSS",
                    "pips": round(sum(float(t["pips"]) for t in replay_trades), 1),
                    "entry": 0.0,
                    "exit": 0.0,
                    "signature": "5D_REPLAY",
                    "lesson_km": f"ហ្វឹកហាត់ 5 ថ្ងៃ៖ រៀន {len(replay_trades)} ជើង (ឈ្នះ {w_cnt}/ខាត {l_cnt}) | ការពារអន្ទាក់ {traps_avoided} ដង",
                })
                self.state["learned_log"] = self.state["learned_log"][:15]

            self.state["mistakes_blocked"] = int(self.state.get("mistakes_blocked", 0)) + int(traps_avoided)
            self.state["last_replay_day"] = today_str
            self._save()
            return True

    def track_and_learn(
        self,
        price: float,
        high: float,
        low: float,
        spread: float,
        new_trade: dict | None,
    ) -> dict:
        now_utc = datetime.now(timezone.utc)
        now_ts = int(now_utc.timestamp())
        now_kh = now_utc.astimezone(TZ_KH).strftime("%d/%m %H:%M")
        cost_pips = round((max(0.0, safe_float(spread, 0.25)) * 10.0) + COMM_PIPS, 1)
        changed = False

        with self._lock:
            self._ensure_today()
            act = self.state.get("active_trade")
            if act and price > 0 and not is_forex_weekend_utc(now_utc):
                hi = max(price, high) if high > 0 else price
                lo = min(price, low) if low > 0 else price

                if not act.get("filled", True):
                    if lo <= act["entry"] <= hi:
                        act["filled"] = True
                        act["filled_ts"] = now_ts
                        act["open_kh"] = now_kh
                        changed = True
                    elif (now_ts - int(act.get("created_ts", now_ts))) > 1800:
                        self.state["active_trade"] = None
                        act = None
                        changed = True

                if act and act.get("filled", True):
                    side = act["side"]
                    entry = float(act["entry"])
                    sl = float(act["sl"])
                    tp1 = float(act["tp1"])
                    be_trigger = float(act["be_trigger"])

                    if not act.get("be_locked"):
                        if (side == "BUY" and hi >= be_trigger) or (side == "SELL" and lo <= be_trigger):
                            act["be_locked"] = True
                            act["sl"] = round(entry + (0.25 if side == "BUY" else -0.25), 2)
                            sl = act["sl"]
                            changed = True

                    outcome, exit_px = None, price
                    if side == "BUY":
                        if lo <= sl:
                            outcome = "TRAIL_WIN" if act.get("be_locked") else "LOSS"
                            exit_px = sl
                        elif hi >= tp1:
                            outcome, exit_px = "WIN", tp1
                    else:
                        if hi >= sl:
                            outcome = "TRAIL_WIN" if act.get("be_locked") else "LOSS"
                            exit_px = sl
                        elif lo <= tp1:
                            outcome, exit_px = "WIN", tp1

                    if outcome:
                        diff = (exit_px - entry) if side == "BUY" else (entry - exit_px)
                        pips = round((diff * 10.0) - cost_pips, 1)
                        self._record_outcome_locked(act, exit_px, pips, pips > 0, now_ts, now_kh, manual_close=False)
                        self.state["active_trade"] = None
                        changed = True
                    elif (now_ts - int(act.get("filled_ts", now_ts))) > 14400:
                        self.state["active_trade"] = None
                        changed = True

            if new_trade and self.state.get("active_trade") is None and not is_forex_weekend_utc(now_utc):
                self.state["active_trade"] = {
                    "side": new_trade["side"],
                    "signature": new_trade["signature"],
                    "factors": new_trade.get("factors") or [],
                    "entry": new_trade["entry"],
                    "sl": new_trade["sl"],
                    "tp1": new_trade["tp1"],
                    "be_trigger": new_trade["be_trigger"],
                    "filled": bool(new_trade.get("is_market", True)),
                    "be_locked": False,
                    "manual": False,
                    "created_ts": now_ts,
                    "filled_ts": now_ts,
                    "open_kh": now_kh,
                }
                changed = True

            if changed:
                self._save()

            tw = int(self.state["total_wins"])
            tl = int(self.state["total_losses"])
            tot = tw + tl
            iq_level = min(99, 60 + min(25, tot * 2) + min(14, int(self.state["mistakes_blocked"])))

            return {
                "total_wins": tw,
                "total_losses": tl,
                "total_trades": tot,
                "win_rate": round((tw / tot) * 100.0, 1) if tot > 0 else None,
                "net_pips": round(float(self.state.get("net_pips", 0.0)), 1),
                "mistakes_blocked": int(self.state.get("mistakes_blocked", 0)),
                "patterns_learned": len(self.state["patterns"]),
                "iq_level": iq_level,
                "active_trade": self.state.get("active_trade"),
                "recent_lessons": self.state["learned_log"][:4],
            }


# ==================== MAIN INSTITUTIONAL ANALYST V13 PRO SNIPER (MARKET + LIMIT + SMC) ====================
class AdvancedExpertAnalyst:
    def __init__(self):
        self.memory = ExpertSelfLearningMemory()

    def _extract_smc_zones(self, smc: dict) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        bull_obs = list(smc.get("bullish_obs") or [])
        bear_obs = list(smc.get("bearish_obs") or [])
        fvg_bull = list(smc.get("fvg_bull") or [])
        fvg_bear = list(smc.get("fvg_bear") or [])

        if not bull_obs:
            bull_obs = [b for b in (smc.get("demand_blocks") or []) if str(b.get("label", "OB")).upper() == "OB"]
        if not bear_obs:
            bear_obs = [b for b in (smc.get("supply_blocks") or []) if str(b.get("label", "OB")).upper() == "OB"]
        if not fvg_bull:
            fvg_bull = [b for b in (smc.get("demand_blocks") or []) if str(b.get("label", "")).upper() == "FVG"]
        if not fvg_bear:
            fvg_bear = [b for b in (smc.get("supply_blocks") or []) if str(b.get("label", "")).upper() == "FVG"]

        bull_obs.sort(
            key=lambda b: (int(not b.get("mitigated", False)), int(bool(b.get("has_fvg", False))), safe_float(b.get("strength"), 50.0)),
            reverse=True,
        )
        bear_obs.sort(
            key=lambda b: (int(not b.get("mitigated", False)), int(bool(b.get("has_fvg", False))), safe_float(b.get("strength"), 50.0)),
            reverse=True,
        )
        return bull_obs, bear_obs, fvg_bull, fvg_bear

    def _compute_dealing_range_and_regime(self, candles: list[dict], price: float, ema20: float, ema50: float, atr: float) -> dict:
        if not candles or len(candles) < 12:
            return {
                "high": price + 5.0, "low": price - 5.0, "eq": price,
                "zone": "EQUILIBRIUM", "pct": 50.0,
                "ote_buy_hi": price, "ote_sell_lo": price,
                "sweep": "NONE", "sweep_km": "គ្មានការបោស SL ថ្មីៗ",
                "regime": "RANGING", "regime_km": "ទីផ្សារកំពុងសន្សំកម្លាំង (Ranging)",
            }

        win = candles[-48:] if len(candles) >= 48 else candles
        highs = np.array([safe_float(c.get("high"), price) for c in win], dtype=float)
        lows = np.array([safe_float(c.get("low"), price) for c in win], dtype=float)
        closes = np.array([safe_float(c.get("close"), price) for c in win], dtype=float)

        r_hi, r_lo = float(np.max(highs)), float(np.min(lows))
        span = max(r_hi - r_lo, 1.0)
        eq = r_lo + span * 0.50
        pos_pct = round(((price - r_lo) / span) * 100.0, 1)

        zone = "PREMIUM" if pos_pct >= 62.0 else ("DISCOUNT" if pos_pct <= 38.0 else "EQUILIBRIUM")
        ote_buy_hi = round(r_hi - span * 0.618, 2)
        ote_sell_lo = round(r_lo + span * 0.618, 2)

        net_move = abs(float(closes[-1] - closes[-min(16, len(closes))]))
        path_len = float(np.sum(np.abs(np.diff(closes[-min(16, len(closes)):]))))
        eff_ratio = net_move / max(path_len, 0.01)
        ema_sep = abs(ema20 - ema50)

        if eff_ratio >= 0.40 and ema_sep >= atr * 0.50:
            regime = "TRENDING"
            regime_km = "ទីផ្សារមាននិន្នាការច្បាស់ (Trending) — ល្អសម្រាប់ចូលតាម Pullback/Limit"
        elif eff_ratio < 0.20:
            regime = "CHOPPY"
            regime_km = "ទីផ្សាររញ៉េរញ៉ៃបោកទិស (Choppy) — ដាក់ Limit តែគែម OB/FVG"
        else:
            regime = "RANGING"
            regime_km = "ទីផ្សាររត់ក្នុងប្រអប់ (Ranging) — ចូលតែគែម Discount/Premium"

        sweep, sweep_km = "NONE", "គ្មានការបោស SL ថ្មីៗ"
        if len(win) >= 15:
            prev_hi, prev_lo = float(np.max(highs[:-3])), float(np.min(lows[:-3]))
            rec_hi, rec_lo = float(np.max(highs[-3:])), float(np.min(lows[-3:]))
            last_c = float(closes[-1])
            if rec_lo < prev_lo and last_c > prev_lo:
                sweep = "BULL_SWEEP"
                sweep_km = f"ទើបបោស SL ក្រោម ${prev_lo:.2f} រួចទាញឡើងវិញ — ស្ថាប័នប្រមូលទិញ"
            elif rec_hi > prev_hi and last_c < prev_hi:
                sweep = "BEAR_SWEEP"
                sweep_km = f"ទើបបោស SL លើ ${prev_hi:.2f} រួចទម្លាក់វិញ — ស្ថាប័នលក់ចេញ"

        return {
            "high": round(r_hi, 2), "low": round(r_lo, 2), "eq": round(eq, 2),
            "zone": zone, "pct": pos_pct,
            "ote_buy_hi": ote_buy_hi, "ote_sell_lo": ote_sell_lo,
            "sweep": sweep, "sweep_km": sweep_km,
            "regime": regime, "regime_km": regime_km,
        }

    def _calc_safe_lot_guide(self, sl_dist: float, spread: float) -> dict:
        eff_dist = max(sl_dist + spread, 1.5)

        def _lot_for(bal: float) -> float:
            raw = (bal * 0.01) / (eff_dist * 100.0)
            return round(max(0.01, min(1.0, raw)), 2)

        return {
            "sl_dist_usd": round(sl_dist, 2),
            "lot_100": _lot_for(100.0),
            "lot_500": _lot_for(500.0),
            "lot_1000": _lot_for(1000.0),
            "rule_km": f"SL ${sl_dist:.2f} | ប្រថុយ 1%៖ $100->{_lot_for(100.0):.2f} | $500->{_lot_for(500.0):.2f} | $1000->{_lot_for(1000.0):.2f} Lot",
        }

    def _build_7point_checklist(
        self,
        bias: str,
        price: float,
        ema20: float,
        ema50: float,
        dr: dict,
        smc: dict,
        cvd_pct: int,
        cvd_div: str,
        mtf_al: str,
        macro5m: dict,
        kz: dict,
        rr_val: float,
        news: dict,
        hard_traps: list[str],
    ) -> dict:
        trend_ok = (bias == "BUY" and price > ema20 and ema20 >= ema50) or (bias == "SELL" and price < ema20 and ema20 <= ema50)
        smc_bias = str(smc.get("bias") or "NEUTRAL").upper()
        smc_ok = (bias == "BUY" and smc_bias == "BULLISH") or (bias == "SELL" and smc_bias == "BEARISH")
        zone_ok = (
            smc_ok
            or (bias == "BUY" and (dr["zone"] in ("DISCOUNT", "EQUILIBRIUM") or dr["regime"] == "TRENDING"))
            or (bias == "SELL" and (dr["zone"] in ("PREMIUM", "EQUILIBRIUM") or dr["regime"] == "TRENDING"))
        )
        flow_ok = (bias == "BUY" and (cvd_pct >= 53 or cvd_div == "BULL_DIV")) or (bias == "SELL" and (cvd_pct <= 47 or cvd_div == "BEAR_DIV"))

        m_bias = str(macro5m.get("macro_gold_bias") or "NEUTRAL")
        smt_s = str(macro5m.get("smt_signal") or "NONE")
        macro_against = (bias == "BUY" and (m_bias == "BEARISH_GOLD" or smt_s == "BEAR_SMT")) or (bias == "SELL" and (m_bias == "BULLISH_GOLD" or smt_s == "BULL_SMT"))
        macro_ok = (not macro_against) and (
            (bias == "BUY" and (m_bias == "BULLISH_GOLD" or smt_s == "BULL_SMT" or mtf_al == "BUY"))
            or (bias == "SELL" and (m_bias == "BEARISH_GOLD" or smt_s == "BEAR_SMT" or mtf_al == "SELL"))
        )

        kz_ok = bool(kz.get("is_golden")) or (not kz.get("is_dead"))
        rr_ok = rr_val >= 1.50
        safety_ok = (not news.get("danger")) and (len(hard_traps) == 0)

        items = [
            {"id": "trend", "label": "និន្នាការ 5m (EMA20/50)", "ok": trend_ok, "val": f"{bias} Trend" if trend_ok else "ខ្សោយ/បញ្ច្រាស"},
            {"id": "zone", "label": "រចនាសម្ព័ន្ធ SMC / តំបន់", "ok": zone_ok, "val": f"{smc_bias} | {dr['pct']}%"},
            {"id": "flow", "label": "លំហូរលុយធំ (CVD)", "ok": flow_ok, "val": f"CVD {cvd_pct}%"},
            {"id": "macro", "label": "ម៉ាក្រូ 5m (DXY/US10Y/SMT)", "ok": macro_ok, "val": "ស្របទិស" if macro_ok else ("បញ្ច្រាស" if macro_against else f"MTF {mtf_al}")},
            {"id": "kz", "label": "ម៉ោងជួញដូរកម្ពុជា", "ok": kz_ok, "val": f"{kz.get('prob_pct', 0)}% ({kz.get('time_kh', '--')})"},
            {"id": "rr", "label": "សមាមាត្រ R:R (>= 1.5)", "ok": rr_ok, "val": f"{rr_val:.1f} : 1"},
            {"id": "safe", "label": "សុវត្ថិភាពព័ត៌មាន & VETO", "ok": safety_ok, "val": "ស្អាត" if safety_ok else f"ជាប់ {len(hard_traps)} VETO"},
        ]
        passed = sum(1 for it in items if it["ok"])
        return {
            "passed": passed,
            "total": 7,
            "verdict_km": (
                f"{passed}/7 ឆ្លងកាត់ — ទំនុកចិត្តខ្ពស់" if passed >= 6
                else (f"{passed}/7 ឆ្លងកាត់ — កម្រិតមធ្យម (គួរដាក់ Limit)" if passed >= 4 else f"{passed}/7 ឆ្លងកាត់ — ទាប ហាមប្រថុយ")
            ),
            "items": items,
        }

    def analyze(self, payload_5m: dict) -> dict:
        now_utc = datetime.now(timezone.utc)
        now_ts = int(now_utc.timestamp())
        candle_rem_sec = 300 - (now_ts % 300)
        kz = evaluate_cambodia_killzone(now_utc)
        tilt = self.memory.get_tilt_status()

        price = safe_float(payload_5m.get("price"), 0.0)
        spread = max(0.15, safe_float(payload_5m.get("spread"), 0.25))
        atr = max(safe_float(payload_5m.get("atr"), 2.0), 0.8)
        ema20 = safe_float(payload_5m.get("ema20"), price)
        ema50 = safe_float(payload_5m.get("ema50"), price)
        rsi = safe_float(payload_5m.get("rsi"), 50.0)
        candles = payload_5m.get("candles") or []
        smc = payload_5m.get("smc") or {}
        quant = payload_5m.get("quant") or {}
        mtf = payload_5m.get("mtf") or {}
        smt_old = payload_5m.get("smt") or {}
        news = payload_5m.get("news") or {}
        brain = payload_5m.get("brain") or {}
        inst = payload_5m.get("inst_levels") or {}

        macro5m = intraday_macro_smt.get_snapshot(candles)
        smt_sig = macro5m["smt_signal"] if macro5m["smt_signal"] != "NONE" else str(smt_old.get("signal") or "NONE")

        dr = self._compute_dealing_range_and_regime(candles, price, ema20, ema50, atr)
        vwap = safe_float(quant.get("vwap"), price)
        poc = safe_float(quant.get("poc"), price)
        cvd_pct = int(safe_float(quant.get("cvd_pct"), 50))
        cvd_div = str(quant.get("cvd_divergence") or "NONE")
        mtf_al = str(mtf.get("aligned") or "MIXED")

        bull_obs, bear_obs, fvg_bull, fvg_bear = self._extract_smc_zones(smc)
        last_choch = smc.get("last_choch") or {}
        choch_type = str(last_choch.get("type") or "")

        buy_score, sell_score = 0, 0
        f_buy, f_sell = [], []
        reasons_buy, reasons_sell = [], []

        if price > ema20 and ema20 >= ema50:
            buy_score += 18
            f_buy.append("EMA_TREND_UP")
            reasons_buy.append("និន្នាការ 5m ឡើងរឹងមាំ (លើ EMA 20/50)")
        elif price < ema20 and ema20 <= ema50:
            sell_score += 18
            f_sell.append("EMA_TREND_DN")
            reasons_sell.append("និន្នាការ 5m ចុះរឹងមាំ (ក្រោម EMA 20/50)")

        if smc.get("bias") == "BULLISH":
            buy_score += 10
            f_buy.append("SMC_BULL")
        elif smc.get("bias") == "BEARISH":
            sell_score += 10
            f_sell.append("SMC_BEAR")

        if choch_type.endswith("_UP"):
            buy_score += 12
            f_buy.append("CHOCH_UP")
            reasons_buy.insert(0, f"CHoCH ឡើងប្តូររចនាសម្ព័ន្ធពិតនៅ ${safe_float(last_choch.get('price')):.2f}")
        elif choch_type.endswith("_DOWN"):
            sell_score += 12
            f_sell.append("CHOCH_DN")
            reasons_sell.insert(0, f"CHoCH ចុះប្តូររចនាសម្ព័ន្ធពិតនៅ ${safe_float(last_choch.get('price')):.2f}")

        if dr["zone"] == "DISCOUNT":
            buy_score += 14
            sell_score = max(0, sell_score - 10)
            f_buy.append("DISCOUNT_ZONE")
            reasons_buy.append(f"តម្លៃនៅតំបន់ថោក Discount ({dr['pct']}%)")
        elif dr["zone"] == "PREMIUM":
            sell_score += 14
            buy_score = max(0, buy_score - 10)
            f_sell.append("PREMIUM_ZONE")
            reasons_sell.append(f"តម្លៃនៅតំបន់ថ្លៃ Premium ({dr['pct']}%)")

        if dr["sweep"] == "BULL_SWEEP":
            buy_score += 16
            f_buy.append("BULL_SWEEP")
            reasons_buy.insert(0, dr["sweep_km"])
        elif dr["sweep"] == "BEAR_SWEEP":
            sell_score += 16
            f_sell.append("BEAR_SWEEP")
            reasons_sell.insert(0, dr["sweep_km"])

        vwap_dist = price - vwap
        max_vwap_ext = max(atr * 3.0, 6.5)
        if 0.1 <= vwap_dist <= max_vwap_ext:
            buy_score += 10
            f_buy.append("VWAP_BULL")
            reasons_buy.append(f"តម្លៃលើ VWAP (${vwap:.1f}) | POC ${poc:.1f}")
        elif -max_vwap_ext <= vwap_dist <= -0.1:
            sell_score += 10
            f_sell.append("VWAP_BEAR")
            reasons_sell.append(f"តម្លៃក្រោម VWAP (${vwap:.1f}) | POC ${poc:.1f}")

        if cvd_div == "BULL_DIV" or cvd_pct >= 58:
            buy_score += 12
            f_buy.append("CVD_BULL")
            reasons_buy.append(f"លំហូរលុយធំទិញឈ្នះ (CVD {cvd_pct}%)")
        elif cvd_div == "BEAR_DIV" or cvd_pct <= 42:
            sell_score += 12
            f_sell.append("CVD_BEAR")
            reasons_sell.append(f"លំហូរលុយធំលក់ឈ្នះ (CVD {cvd_pct}%)")

        if macro5m["macro_gold_bias"] == "BULLISH_GOLD":
            buy_score += 10
            f_buy.append("MACRO_5M_BULL")
            reasons_buy.append(f"ម៉ាក្រូ 5m គាំទ្រមាសឡើង ({macro5m['summary_km']})")
        elif macro5m["macro_gold_bias"] == "BEARISH_GOLD":
            sell_score += 10
            f_sell.append("MACRO_5M_BEAR")
            reasons_sell.append(f"ម៉ាក្រូ 5m ដាក់សម្ពាធមាសចុះ ({macro5m['summary_km']})")

        if smt_sig == "BULL_SMT":
            buy_score += 12
            f_buy.append("SMT_BULL")
            reasons_buy.insert(0, macro5m["smt_km"])
        elif smt_sig == "BEAR_SMT":
            sell_score += 12
            f_sell.append("SMT_BEAR")
            reasons_sell.insert(0, macro5m["smt_km"])

        if mtf_al == "BUY":
            buy_score += 12
            f_buy.append("MTF_BUY")
            reasons_buy.append("MTF 4 Timeframes ស្របទិស BUY")
        elif mtf_al == "SELL":
            sell_score += 12
            f_sell.append("MTF_SELL")
            reasons_sell.append("MTF 4 Timeframes ស្របទិស SELL")

        if brain.get("side") == "BUY" and brain.get("can_trade"):
            buy_score += 12
            f_buy.append("V8_BUY")
        elif brain.get("side") == "SELL" and brain.get("can_trade"):
            sell_score += 12
            f_sell.append("V8_SELL")

        if buy_score >= sell_score:
            bias, raw_score, opp_score = "BUY", buy_score + kz["bonus"], sell_score
            active_factors, reasons = f_buy, reasons_buy
        else:
            bias, raw_score, opp_score = "SELL", sell_score + kz["bonus"], buy_score
            active_factors, reasons = f_sell, reasons_sell

        edge_margin = raw_score - opp_score

        vwap_tag = "ABOVE_VWAP" if price >= vwap else "BELOW_VWAP"
        cvd_tag = "CVD_BUY" if cvd_pct >= 55 else ("CVD_SELL" if cvd_pct <= 45 else "CVD_FLAT")
        pattern_sig = f"{bias}|{dr['zone']}|{vwap_tag}|{cvd_tag}|{mtf_al}|{kz['code']}"
        mem_check = self.memory.inspect_pattern(pattern_sig, active_factors)
        final_score = max(18, min(98, raw_score + mem_check["score_adj"]))

        # ==================== ញែកដាច់ HARD VETO vs CHASE GUARD (FORCE LIMIT) ====================
        hard_traps: list[str] = []
        chase_warnings: list[str] = []
        hard_stop = False

        if tilt["locked"]:
            hard_traps.append(tilt["reason_km"])
            hard_stop = True

        if kz["code"] == "WEEKEND_CLOSED":
            hard_traps.append("ទីផ្សារ Forex បិទចុងសប្តាហ៍ — បើកវិញថ្ងៃច័ន្ទ 05:00 ព្រឹក")
            hard_stop = True
        elif kz["is_dead"]:
            hard_traps.append(f"ម៉ោងងាប់ ({kz['time_kh']} កម្ពុជា) — Spread រីក គ្មានលុយធំ ហាមចូល")
            hard_stop = True

        if news.get("danger"):
            ev = news.get("danger_event") or {}
            hard_traps.append(f"ព័ត៌មានក្រហម USD ({ev.get('title', 'High Impact')}) — ងាយបោស SL ទាំងលើក្រោម")
            hard_stop = True

        if spread > 1.25:
            hard_traps.append(f"Spread រីកធំ (${spread:.2f}) — ថ្លៃដើមខ្ពស់ ផ្អាកចូលសិន")
            hard_stop = True

        if bias == "BUY" and macro5m["dxy_dir"] == "UP" and macro5m["dxy_chg_5m"] >= 0.08:
            hard_traps.append(f"ដុល្លារ DXY 5m កំពុងហក់ឡើងខ្លាំង (+{macro5m['dxy_chg_5m']:.2f}%) — ហាមទិញបញ្ច្រាស")
            hard_stop = True
        elif bias == "SELL" and macro5m["dxy_dir"] == "DOWN" and macro5m["dxy_chg_5m"] <= -0.08:
            hard_traps.append(f"ដុល្លារ DXY 5m កំពុងធ្លាក់ខ្លាំង ({macro5m['dxy_chg_5m']:.2f}%) — ហាមលក់បញ្ច្រាស")
            hard_stop = True

        if mem_check["blacklisted"]:
            hard_traps.append(f"ខួរក្បាលប្លុកកំហុសចាស់៖ ទម្រង់នេះធ្លាប់ខាត {mem_check['losses']} ដង — ហាមចូល")
            hard_stop = True
            self.memory.note_mistake_blocked()

        # Chase Guards: មិនប្លុក Limit ទេ! គ្រាន់តែហាមចូល Market ហើយបង្វែរទៅដាក់ LIMIT នៅតំបន់ Pullback ជំនួសវិញ
        if bias == "BUY" and vwap_dist > max_vwap_ext:
            chase_warnings.append(f"តម្លៃហួស VWAP (+${vwap_dist:.1f}) — ហាមដេញ Market ឱ្យដាក់ BUY LIMIT ចាំថយ")
        elif bias == "SELL" and vwap_dist < -max_vwap_ext:
            chase_warnings.append(f"តម្លៃធ្លាក់ហួស VWAP (${vwap_dist:.1f}) — ហាមដេញ Market ឱ្យដាក់ SELL LIMIT ចាំងើប")

        if bias == "BUY" and dr["zone"] == "PREMIUM" and dr["regime"] != "TRENDING":
            chase_warnings.append(f"តម្លៃនៅកំពូល Premium ({dr['pct']}%) — ដាក់ BUY LIMIT ចាំថយល្អជាងចូល Market")
        elif bias == "SELL" and dr["zone"] == "DISCOUNT" and dr["regime"] != "TRENDING":
            chase_warnings.append(f"តម្លៃនៅបាត Discount ({dr['pct']}%) — ដាក់ SELL LIMIT ចាំងើបល្អជាងចូល Market")

        if dr["regime"] == "CHOPPY":
            chase_warnings.append("ទីផ្សាររញ៉េរញ៉ៃ (Choppy) — កុំចូលកណ្តាលផ្លូវ ដាក់ Limit តែគែម OB/FVG")

        # ==================== PRECISION MARKET + LIMIT + SL/BE/TP1-3 ENGINE (5m SNIPER) ====================
        max_lim_dist = min(5.50, max(2.0, atr * 1.45))
        min_lim_gap = max(spread * 2.0, 0.70)
        min_sl_dist = max(2.20, atr * 0.85, spread * 3.5)
        max_sl_dist = min(8.20, max(min_sl_dist * 1.75, atr * 1.85))
        sl_buf = max(atr * 0.25, spread * 1.1)

        active_bars = candles[-10:] if len(candles) >= 10 else candles
        act_lo = min((safe_float(c.get("low"), price) for c in active_bars), default=price - atr * 1.1)
        act_hi = max((safe_float(c.get("high"), price) for c in active_bars), default=price + atr * 1.1)
        leg_span = max(0.5, act_hi - act_lo)
        fib_buy_38 = act_hi - leg_span * 0.382
        fib_sell_38 = act_lo + leg_span * 0.382

        poi_type = "EMA20_SHELF"
        sl_anchor_type = "ACTIVE_SWING"

        if bias == "BUY":
            near_bull_obs = [
                b for b in bull_obs
                if 1000.0 < safe_float(b.get("top"), 0.0) <= price - 0.20
                and (price - safe_float(b.get("top"), 0.0)) <= max_lim_dist
            ]
            near_bull_fvgs = [
                f for f in fvg_bull
                if 1000.0 < safe_float(f.get("top"), 0.0) <= price - 0.20
                and (price - safe_float(f.get("ce"), safe_float(f.get("top"), 0.0))) <= max_lim_dist
            ]
            nearest_bear_ob = next(
                (b for b in bear_obs if safe_float(b.get("bottom"), 0.0) > price + 0.5),
                None,
            )
            avoid_zone = (
                (round(safe_float(nearest_bear_ob["bottom"]), 2), round(safe_float(nearest_bear_ob["top"]), 2))
                if nearest_bear_ob else (round(dr["high"] - atr * 0.5, 2), dr["high"])
            )

            matched_ob = near_bull_obs[0] if near_bull_obs else None
            shelf_cands = [
                x for x in (ema20, vwap, act_lo + spread * 2.0, fib_buy_38)
                if (price - max_lim_dist) <= x <= (price - min_lim_gap)
            ]

            if matched_ob:
                ob_top = safe_float(matched_ob["top"])
                ob_bot = safe_float(matched_ob["bottom"])
                limit_entry = round(min(price - min_lim_gap, ob_top), 2)
                poi_type = "OB+FVG" if matched_ob.get("has_fvg") else "BULLISH_OB"
                zone_km = f"{'Bullish OB+FVG' if matched_ob.get('has_fvg') else 'Bullish OB'} (${ob_bot:.2f}-${ob_top:.2f})"
            elif near_bull_fvgs:
                fg = near_bull_fvgs[0]
                limit_entry = round(min(price - min_lim_gap, safe_float(fg.get("ce"), safe_float(fg["top"]))), 2)
                poi_type = "BULLISH_FVG_CE"
                zone_km = f"Bullish FVG 50% CE (${safe_float(fg['bottom']):.2f}-${safe_float(fg['top']):.2f})"
            elif shelf_cands:
                limit_entry = round(max(shelf_cands), 2)
                poi_type = "EMA20_PULLBACK_SHELF"
                zone_km = f"EMA20 / Pullback Shelf (${limit_entry:.2f})"
            else:
                limit_entry = round(price - min(max_lim_dist * 0.6, max(min_lim_gap, atr * 0.45)), 2)
                poi_type = "MICRO_PULLBACK"
                zone_km = f"Micro Pullback (${limit_entry:.2f})"

            # កំណត់ SL មុតតាម OB Invalidation ឬ Active Swing Low
            anchor_low = act_lo
            if matched_ob and 1000.0 < safe_float(matched_ob["bottom"]) < limit_entry and (limit_entry - safe_float(matched_ob["bottom"])) <= max_sl_dist:
                anchor_low = min(anchor_low, safe_float(matched_ob["bottom"]))
                sl_anchor_type = "OB_INVALIDATION"

            sl_dist = max(min_sl_dist, min(max_sl_dist, limit_entry - (anchor_low - sl_buf)))
            sl = round(limit_entry - sl_dist, 2)
            risk_lim = max(1.2, limit_entry - sl)
            risk_mkt = max(1.2, price - sl)

            be_trigger = round(limit_entry + risk_lim * 0.95, 2)
            tp1 = round(limit_entry + risk_lim * 1.85, 2)
            tp2 = round(limit_entry + risk_lim * 2.90, 2)
            tp3 = round(limit_entry + risk_lim * 4.10, 2)

            # តម្រឹម TP1 ទៅរក Opposing Liquidity (Bearish OB / PDH) បើនៅចន្លោះ R:R ល្អ
            opp_targets = [
                safe_float(b.get("bottom"), 0.0) - 0.35 for b in bear_obs
                if safe_float(b.get("bottom"), 0.0) > limit_entry + risk_lim * 1.45
            ]
            pdh = safe_float(inst.get("pdh"), 0.0)
            if pdh > limit_entry + risk_lim * 1.45:
                opp_targets.append(pdh - 0.35)
            if opp_targets:
                nearest_tgt = min(opp_targets)
                if nearest_tgt < tp1:
                    tp1 = round(nearest_tgt, 2)
            if tp2 <= tp1 + risk_lim * 0.65:
                tp2 = round(tp1 + risk_lim * 1.05, 2)
            if tp3 <= tp2 + risk_lim * 0.75:
                tp3 = round(tp2 + risk_lim * 1.20, 2)

            trailing_stop = round(max(ema20 - atr * 0.45, price - atr * 1.10), 2)
            rr_limit = round(abs(tp1 - limit_entry) / risk_lim, 2)
            rr_market = round((tp1 - price) / risk_mkt, 2) if tp1 > price else 0.0

            allow_market_now = (
                len(chase_warnings) == 0
                and abs(price - limit_entry) <= max(atr * 0.45, 1.35)
                and rr_market >= 1.35
            )
            entry_mode = "NOW" if allow_market_now else "WAIT_PULLBACK"
            entry = round(price, 2) if allow_market_now else limit_entry
            order_type = "BUY MARKET" if allow_market_now else "BUY LIMIT"
            entry_km = (
                f"ចូល BUY Market @ ${price:.2f} ឬដាក់ BUY Limit @ ${limit_entry:.2f} ({zone_km})"
                if allow_market_now
                else f"ដាក់ BUY LIMIT @ ${limit_entry:.2f} ({zone_km}) — ហាមដេញទិញនៅកំពូល"
            )
            avoid_km = f"ហាមទិញក្នុងតំបន់ ${avoid_zone[0]:.2f}-${avoid_zone[1]:.2f} (Bearish OB)"
            profit_stop_km = f"ដល់ ${be_trigger:.2f} រំកិល BE | កាត់ 50% នៅ ${tp1:.2f} | TP2 ${tp2:.2f} | Trailing ${trailing_stop:.2f}"
            loss_stop_km = f"ឈប់ទិញដាច់ខាត បើទៀន 5m បិទក្រោម ${sl:.2f} (SL)"
        else:
            near_bear_obs = [
                b for b in bear_obs
                if safe_float(b.get("bottom"), 0.0) >= price + 0.20
                and (safe_float(b.get("bottom"), 0.0) - price) <= max_lim_dist
            ]
            near_bear_fvgs = [
                f for f in fvg_bear
                if safe_float(f.get("bottom"), 0.0) >= price + 0.20
                and (safe_float(f.get("ce"), safe_float(f.get("bottom"), 0.0)) - price) <= max_lim_dist
            ]
            nearest_bull_ob = next(
                (b for b in bull_obs if 1000.0 < safe_float(b.get("top"), 0.0) < price - 0.5),
                None,
            )
            avoid_zone = (
                (round(safe_float(nearest_bull_ob["bottom"]), 2), round(safe_float(nearest_bull_ob["top"]), 2))
                if nearest_bull_ob else (dr["low"], round(dr["low"] + atr * 0.5, 2))
            )

            matched_ob = near_bear_obs[0] if near_bear_obs else None
            shelf_cands = [
                x for x in (ema20, vwap, act_hi - spread * 2.0, fib_sell_38)
                if (price + min_lim_gap) <= x <= (price + max_lim_dist)
            ]

            if matched_ob:
                ob_bot = safe_float(matched_ob["bottom"])
                ob_top = safe_float(matched_ob["top"])
                limit_entry = round(max(price + min_lim_gap, ob_bot), 2)
                poi_type = "OB+FVG" if matched_ob.get("has_fvg") else "BEARISH_OB"
                zone_km = f"{'Bearish OB+FVG' if matched_ob.get('has_fvg') else 'Bearish OB'} (${ob_bot:.2f}-${ob_top:.2f})"
            elif near_bear_fvgs:
                fg = near_bear_fvgs[0]
                limit_entry = round(max(price + min_lim_gap, safe_float(fg.get("ce"), safe_float(fg["bottom"]))), 2)
                poi_type = "BEARISH_FVG_CE"
                zone_km = f"Bearish FVG 50% CE (${safe_float(fg['bottom']):.2f}-${safe_float(fg['top']):.2f})"
            elif shelf_cands:
                limit_entry = round(min(shelf_cands), 2)
                poi_type = "EMA20_PULLBACK_SHELF"
                zone_km = f"EMA20 / Pullback Shelf (${limit_entry:.2f})"
            else:
                limit_entry = round(price + min(max_lim_dist * 0.6, max(min_lim_gap, atr * 0.45)), 2)
                poi_type = "MICRO_PULLBACK"
                zone_km = f"Micro Pullback (${limit_entry:.2f})"

            anchor_high = act_hi
            if matched_ob and safe_float(matched_ob["top"]) > limit_entry and (safe_float(matched_ob["top"]) - limit_entry) <= max_sl_dist:
                anchor_high = max(anchor_high, safe_float(matched_ob["top"]))
                sl_anchor_type = "OB_INVALIDATION"

            sl_dist = max(min_sl_dist, min(max_sl_dist, (anchor_high + sl_buf) - limit_entry))
            sl = round(limit_entry + sl_dist, 2)
            risk_lim = max(1.2, sl - limit_entry)
            risk_mkt = max(1.2, sl - price)

            be_trigger = round(limit_entry - risk_lim * 0.95, 2)
            tp1 = round(limit_entry - risk_lim * 1.85, 2)
            tp2 = round(limit_entry - risk_lim * 2.90, 2)
            tp3 = round(limit_entry - risk_lim * 4.10, 2)

            opp_targets = [
                safe_float(b.get("top"), 0.0) + 0.35 for b in bull_obs
                if 1000.0 < safe_float(b.get("top"), 0.0) < limit_entry - risk_lim * 1.45
            ]
            pdl = safe_float(inst.get("pdl"), 0.0)
            if 1000.0 < pdl < limit_entry - risk_lim * 1.45:
                opp_targets.append(pdl + 0.35)
            if opp_targets:
                nearest_tgt = max(opp_targets)
                if nearest_tgt > tp1:
                    tp1 = round(nearest_tgt, 2)
            if tp2 >= tp1 - risk_lim * 0.65:
                tp2 = round(tp1 - risk_lim * 1.05, 2)
            if tp3 >= tp2 - risk_lim * 0.75:
                tp3 = round(tp2 - risk_lim * 1.20, 2)

            trailing_stop = round(min(ema20 + atr * 0.45, price + atr * 1.10), 2)
            rr_limit = round(abs(tp1 - limit_entry) / risk_lim, 2)
            rr_market = round((price - tp1) / risk_mkt, 2) if price > tp1 else 0.0

            allow_market_now = (
                len(chase_warnings) == 0
                and abs(price - limit_entry) <= max(atr * 0.45, 1.35)
                and rr_market >= 1.35
            )
            entry_mode = "NOW" if allow_market_now else "WAIT_PULLBACK"
            entry = round(price, 2) if allow_market_now else limit_entry
            order_type = "SELL MARKET" if allow_market_now else "SELL LIMIT"
            entry_km = (
                f"ចូល SELL Market @ ${price:.2f} ឬដាក់ SELL Limit @ ${limit_entry:.2f} ({zone_km})"
                if allow_market_now
                else f"ដាក់ SELL LIMIT @ ${limit_entry:.2f} ({zone_km}) — ហាមដេញលក់នៅបាត"
            )
            avoid_km = f"ហាមលក់ក្នុងតំបន់ ${avoid_zone[0]:.2f}-${avoid_zone[1]:.2f} (Bullish OB)"
            profit_stop_km = f"ដល់ ${be_trigger:.2f} រំកិល BE | កាត់ 50% នៅ ${tp1:.2f} | TP2 ${tp2:.2f} | Trailing ${trailing_stop:.2f}"
            loss_stop_km = f"ឈប់លក់ដាច់ខាត បើទៀន 5m បិទលើ ${sl:.2f} (SL)"

        rr_active = rr_market if entry_mode == "NOW" else rr_limit
        risk_guide = self._calc_safe_lot_guide(abs(entry - sl), spread)
        checklist = self._build_7point_checklist(
            bias, price, ema20, ema50, dr, smc, cvd_pct, cvd_div, mtf_al, macro5m, kz, rr_limit, news, hard_traps
        )

        # អនុញ្ញាតឱ្យចូល Market ឬដាក់ Limit បាន ពេលគ្មាន Hard VETO និងពិន្ទុគ្រប់កម្រិត
        can_execute = (
            not hard_stop
            and len(hard_traps) == 0
            and final_score >= 60
            and edge_margin >= 14
            and rr_limit >= 1.50
        )

        # ==================== TRIPLE-LOCK SNIPER A++ CONSENSUS ====================
        lock1_ai = bool(
            can_execute
            and final_score >= 72
            and checklist["passed"] >= 5
            and (brain.get("side") == bias or brain.get("score_breakdown", {}).get("candidate_side") == bias)
        )
        lock2_structure = bool(
            (bias == "BUY" and (dr["sweep"] == "BULL_SWEEP" or choch_type.endswith("_UP")))
            or (bias == "SELL" and (dr["sweep"] == "BEAR_SWEEP" or choch_type.endswith("_DOWN")))
            or (dr["regime"] == "TRENDING" and edge_margin >= 22)
        )
        macro_against = (
            (bias == "BUY" and (macro5m["macro_gold_bias"] == "BEARISH_GOLD" or smt_sig == "BEAR_SMT"))
            or (bias == "SELL" and (macro5m["macro_gold_bias"] == "BULLISH_GOLD" or smt_sig == "BULL_SMT"))
        )
        lock3_macro = bool((not macro_against) and (not news.get("danger")) and (not kz["is_dead"]))

        is_sniper_app = lock1_ai and lock2_structure and lock3_macro
        locks_passed = int(lock1_ai) + int(lock2_structure) + int(lock3_macro)
        triple_lock = {
            "is_sniper_app": is_sniper_app,
            "locks_passed": locks_passed,
            "lock1_ai": lock1_ai,
            "lock2_structure": lock2_structure,
            "lock3_macro": lock3_macro,
            "label_km": "SNIPER A++ (សោរ 3/3 បើកពេញ)" if is_sniper_app else f"សោរស្ថាប័ន {locks_passed}/3",
        }

        all_traps = (hard_traps + chase_warnings)[:3]

        if hard_stop or hard_traps:
            verdict_code = "BLOCKED"
            grade = "TILT" if tilt["locked"] else "RISK"
            verdict_km = "ចាក់សោរការពារគណនីប្រចាំថ្ងៃ" if tilt["locked"] else "ហាមចូល — ជាប់ VETO ការពារដើមទុន"
            sub_km = hard_traps[0]
            if kz["code"] == "WEEKEND_CLOSED":
                entry_km = "ទីផ្សារបិទ — រង់ចាំថ្ងៃច័ន្ទម៉ោង 14:00 (London) ឬ 19:20 (NY Overlap)"
        elif is_sniper_app and entry_mode == "NOW":
            verdict_code = f"READY_{bias}"
            grade = "A++"
            verdict_km = f"SNIPER A++ ចូល {'BUY' if bias == 'BUY' else 'SELL'} ឥឡូវ ({final_score}%)"
            sub_km = f"សោរ 3/3 ស្របគ្នា 100% ({poi_type}) — ដាក់ SL ${sl:.2f} | TP1 ${tp1:.2f}"
        elif can_execute and entry_mode == "NOW":
            verdict_code = f"READY_{bias}"
            grade = "A+" if final_score >= 76 else "A"
            verdict_km = f"ចូល {bias} ឥឡូវ ({grade} | {final_score}%)"
            sub_km = f"ចូល Market @ ${price:.2f} ឬ Limit @ ${limit_entry:.2f} | SL ${sl:.2f} | R:R {rr_active:.1f}:1"
        elif can_execute:
            verdict_code = f"LIMIT_{bias}"
            grade = "A++" if is_sniper_app else ("A+" if final_score >= 76 else ("A" if final_score >= 68 else "B+"))
            verdict_km = f"ដាក់ {bias} LIMIT @ ${limit_entry:.2f} ({grade} | {final_score}%)"
            sub_km = chase_warnings[0] if chase_warnings else f"ដាក់ Limit ចាំនៅ {zone_km} ដើម្បីបាន SL ខ្លី និង R:R {rr_limit:.1f}:1"
        else:
            verdict_code = "WAIT"
            grade = "WATCH"
            verdict_km = f"ត្រៀមដាក់ {bias} LIMIT @ ${limit_entry:.2f} ({final_score}%)"
            sub_km = chase_warnings[0] if chase_warnings else "ពិន្ទុមិនទាន់ពេញលេញ — អាចត្រៀម Limit ឬរង់ចាំបញ្ជាក់សិន"

        last_hi = safe_float(candles[-1].get("high"), price) if candles else price
        last_lo = safe_float(candles[-1].get("low"), price) if candles else price
        new_trade = (
            {
                "side": bias,
                "signature": pattern_sig,
                "factors": active_factors,
                "entry": entry,
                "sl": sl,
                "tp1": tp1,
                "be_trigger": be_trigger,
                "is_market": entry_mode == "NOW",
            }
            if can_execute
            else None
        )
        mem_stats = self.memory.track_and_learn(price, last_hi, last_lo, spread, new_trade)

        backend_summary_km = (
            f"SMC: {smc.get('bias', 'NEUTRAL')} | P/D: {dr['zone']} ({dr['pct']}%) | VWAP ${vwap:.1f} | "
            f"CVD {cvd_pct}% | SMT: {smt_sig if smt_sig != 'NONE' else 'ស្មើ'} | MTF: {mtf_al} | RSI {rsi:.0f}"
        )

        return {
            "name_km": "អ្នកជំនាញវិភាគកម្រិតខ្ពស់ (5m Pro Sniper V13)",
            "interval": "5m",
            "price": round(price, 2),
            "spread": round(spread, 2),
            "candle_rem_sec": candle_rem_sec,
            "verdict_code": verdict_code,
            "grade": grade,
            "bias": bias,
            "can_execute": can_execute,
            "confidence": int(final_score),
            "verdict_km": verdict_km,
            "sub_km": sub_km,
            "triple_lock": triple_lock,
            "macro_5m": macro5m,
            "tilt_lock": tilt,
            "killzone": kz,
            "regime": {"code": dr["regime"], "km": dr["regime_km"]},
            "checklist": checklist,
            "traps": all_traps,
            "hard_traps": hard_traps,
            "chase_warnings": chase_warnings,
            "risk_guide": risk_guide,
            "plan": {
                "side": bias,
                "order_type": order_type,
                "entry": entry,
                "market_entry": round(price, 2),
                "limit_entry": limit_entry,
                "limit_dist": round(abs(price - limit_entry), 2),
                "entry_mode": entry_mode,
                "sl": sl,
                "be": be_trigger,
                "be_trigger": be_trigger,
                "trailing_stop": trailing_stop,
                "tp1": tp1,
                "tp2": tp2,
                "tp3": tp3,
                "sl_pips": int(round(risk_lim * 10)),
                "tp1_pips": int(round(abs(tp1 - limit_entry) * 10)),
                "tp2_pips": int(round(abs(tp2 - limit_entry) * 10)),
                "tp3_pips": int(round(abs(tp3 - limit_entry) * 10)),
                "rr": f"{rr_active:.1f} : 1",
                "rr_limit": rr_limit,
                "rr_market": rr_market,
                "poi_type": poi_type,
                "sl_anchor_type": sl_anchor_type,
                "zone_km": zone_km,
                "invalidation_5m": sl,
                "avoid_zone": [avoid_zone[0], avoid_zone[1]],
            },
            "guidance": {
                "trend_km": f"ផ្សារ 5m {'កំពុងឡើង (Uptrend)' if bias == 'BUY' else 'កំពុងចុះ (Downtrend)'} ${dr['low']:.2f} -> ${dr['high']:.2f} | {dr['zone']} ({dr['pct']}%)",
                "entry_km": entry_km,
                "avoid_km": avoid_km,
                "profit_stop_km": profit_stop_km,
                "loss_stop_km": loss_stop_km,
            },
            "backend_summary_km": backend_summary_km,
            "reasons": reasons[:4],
            "pattern_memory": mem_check,
            "learning_brain": mem_stats,
        }

    # ==================== 5-DAY AUTO-REPLAY BACKTEST & CALIBRATION ====================
    def _load_5day_5m_bars(self, fallback_candles: list[dict]) -> tuple[list[dict], str]:
        try:
            import yfinance as yf
            df = yf.download("GC=F", period="5d", interval="5m", progress=False, auto_adjust=False)
            if df is not None and not df.empty and len(df) >= 120:
                bars = []
                for idx, row in df.iterrows():
                    o = safe_float(row["Open"].iloc[0] if hasattr(row["Open"], "iloc") else row["Open"])
                    h = safe_float(row["High"].iloc[0] if hasattr(row["High"], "iloc") else row["High"])
                    l = safe_float(row["Low"].iloc[0] if hasattr(row["Low"], "iloc") else row["Low"])
                    c = safe_float(row["Close"].iloc[0] if hasattr(row["Close"], "iloc") else row["Close"])
                    if c > 0 and h >= l:
                        bars.append({"time": int(idx.timestamp()), "open": o, "high": h, "low": l, "close": c})
                if len(bars) >= 120:
                    return bars, f"5 ថ្ងៃចុងក្រោយ ({len(bars)} ទៀន 5m)"
        except Exception as e:
            print(f"[REPLAY] yfinance fallback: {e}")

        clean = [c for c in (fallback_candles or []) if safe_float(c.get("close"), 0.0) > 0]
        return clean, f"ទិន្នន័យផ្ទាល់ ({len(clean)} ទៀន 5m)"

    def run_5day_replay(
        self,
        fallback_candles: list[dict] | None = None,
        spread: float = 0.30,
        train_memory: bool = True,
    ) -> dict:
        bars, source_km = self._load_5day_5m_bars(fallback_candles or [])
        if len(bars) < 65:
            return {"error": "ទិន្នន័យទៀន 5m មិនទាន់គ្រប់គ្រាន់សម្រាប់រត់តេស្ត (ត្រូវការយ៉ាងតិច 65 ទៀន)"}

        closes = np.array([safe_float(b["close"]) for b in bars], dtype=float)
        highs = np.array([safe_float(b["high"]) for b in bars], dtype=float)
        lows = np.array([safe_float(b["low"]) for b in bars], dtype=float)
        opens = np.array([safe_float(b["open"]) for b in bars], dtype=float)
        times = [int(safe_float(b.get("time"), 0)) for b in bars]

        ema20 = np.zeros_like(closes)
        ema50 = np.zeros_like(closes)
        ema20[0], ema50[0] = closes[0], closes[0]
        a20, a50 = 2.0 / 21.0, 2.0 / 51.0
        for i in range(1, len(closes)):
            ema20[i] = closes[i] * a20 + ema20[i - 1] * (1.0 - a20)
            ema50[i] = closes[i] * a50 + ema50[i - 1] * (1.0 - a50)

        tr = np.maximum(highs - lows, np.maximum(np.abs(highs - np.roll(closes, 1)), np.abs(lows - np.roll(closes, 1))))
        tr[0] = highs[0] - lows[0]
        atr14 = np.maximum(np.convolve(tr, np.ones(14) / 14.0, mode="same"), 0.8)

        cost_pips = round((max(0.15, safe_float(spread, 0.30)) * 10.0) + COMM_PIPS, 1)
        trades: list[dict] = []
        traps_avoided = 0
        equity_curve = [0.0]
        peak_eq = 0.0
        max_dd_pips = 0.0

        i, n = 55, len(bars)
        while i < n - 6:
            ts = times[i]
            dt_utc = datetime.fromtimestamp(ts, tz=timezone.utc) if ts > 0 else datetime.now(timezone.utc)
            dt_kh = dt_utc.astimezone(TZ_KH)
            hm = dt_kh.hour + dt_kh.minute / 60.0

            if 2.5 <= hm < 7.0:
                traps_avoided += 1
                i += 1
                continue

            is_golden = (14.0 <= hm < 17.5) or (19.33 <= hm < 23.0)
            px, e20, e50, atr = float(closes[i]), float(ema20[i]), float(ema50[i]), float(atr14[i])

            r_hi = float(np.max(highs[i - 47:i + 1]))
            r_lo = float(np.min(lows[i - 47:i + 1]))
            span = max(r_hi - r_lo, 1.0)
            pos_pct = ((px - r_lo) / span) * 100.0
            zone = "PREMIUM" if pos_pct >= 62.0 else ("DISCOUNT" if pos_pct <= 38.0 else "EQUILIBRIUM")
            vwap = float(np.mean((highs[i - 35:i + 1] + lows[i - 35:i + 1] + closes[i - 35:i + 1]) / 3.0))

            net_m = abs(float(closes[i] - closes[i - 15]))
            path_l = float(np.sum(np.abs(np.diff(closes[i - 15:i + 1]))))
            eff = net_m / max(path_l, 0.01)

            prev_hi = float(np.max(highs[i - 14:i - 2]))
            prev_lo = float(np.min(lows[i - 14:i - 2]))
            bull_sweep = float(np.min(lows[i - 2:i + 1])) < prev_lo and px > prev_lo
            bear_sweep = float(np.max(highs[i - 2:i + 1])) > prev_hi and px < prev_hi

            buy_pts, sell_pts, fb, fs = 0, 0, [], []
            if px > e20 and e20 >= e50:
                buy_pts += 22; fb.append("EMA_TREND_UP")
            elif px < e20 and e20 <= e50:
                sell_pts += 22; fs.append("EMA_TREND_DN")

            if zone == "DISCOUNT":
                buy_pts += 18; fb.append("DISCOUNT_ZONE")
            elif zone == "PREMIUM":
                sell_pts += 18; fs.append("PREMIUM_ZONE")

            if bull_sweep:
                buy_pts += 18; fb.append("BULL_SWEEP")
            elif bear_sweep:
                sell_pts += 18; fs.append("BEAR_SWEEP")

            vwap_d = px - vwap
            max_ext = max(atr * 3.0, 6.0)
            if 0.0 <= vwap_d <= max_ext:
                buy_pts += 12; fb.append("VWAP_BULL")
            elif -max_ext <= vwap_d <= 0.0:
                sell_pts += 12; fs.append("VWAP_BEAR")

            if px > float(opens[i]):
                buy_pts += 8
            elif px < float(opens[i]):
                sell_pts += 8

            if is_golden:
                if buy_pts > sell_pts:
                    buy_pts += 10
                elif sell_pts > buy_pts:
                    sell_pts += 10

            side = "BUY" if buy_pts >= sell_pts else "SELL"
            score = buy_pts if side == "BUY" else sell_pts
            margin = abs(buy_pts - sell_pts)
            factors = fb if side == "BUY" else fs

            if score >= 56 and margin >= 18:
                if eff < 0.22:
                    traps_avoided += 1; i += 1; continue
                if side == "BUY" and (zone == "PREMIUM" and eff < 0.42 or vwap_d > max_ext):
                    traps_avoided += 1; i += 1; continue
                if side == "SELL" and (zone == "DISCOUNT" and eff < 0.42 or vwap_d < -max_ext):
                    traps_avoided += 1; i += 1; continue

                entry = px
                risk = max(atr * 1.35, 2.2)
                sl = (entry - risk) if side == "BUY" else (entry + risk)
                be_trig = (entry + risk * 0.95) if side == "BUY" else (entry - risk * 0.95)
                tp1 = (entry + risk * 1.85) if side == "BUY" else (entry - risk * 1.85)

                be_locked = False
                exit_px = float(closes[min(n - 1, i + 36)])
                outcome = "TIME"
                exit_idx = min(n - 1, i + 36)

                for j in range(i + 1, min(n, i + 37)):
                    hj, lj = float(highs[j]), float(lows[j])
                    if not be_locked:
                        if (side == "BUY" and hj >= be_trig) or (side == "SELL" and lj <= be_trig):
                            be_locked = True
                            sl = entry + (0.25 if side == "BUY" else -0.25)

                    if side == "BUY":
                        if lj <= sl:
                            exit_px, outcome, exit_idx = sl, ("BE_WIN" if be_locked else "LOSS"), j; break
                        if hj >= tp1:
                            exit_px, outcome, exit_idx = tp1, "TP1_WIN", j; break
                    else:
                        if hj >= sl:
                            exit_px, outcome, exit_idx = sl, ("BE_WIN" if be_locked else "LOSS"), j; break
                        if lj <= tp1:
                            exit_px, outcome, exit_idx = tp1, "TP1_WIN", j; break

                diff = (exit_px - entry) if side == "BUY" else (entry - exit_px)
                pips = round((diff * 10.0) - cost_pips, 1)
                kz_tag = "NY_OVERLAP" if (19.33 <= hm < 23.0) else ("LONDON_OPEN" if (14.0 <= hm < 17.5) else "OTHER")
                sig = f"{side}|{zone}|{'ABOVE_VWAP' if px >= vwap else 'BELOW_VWAP'}|REPLAY|MIXED|{kz_tag}"

                trades.append({
                    "time_kh": dt_kh.strftime("%d/%m %H:%M"),
                    "side": side,
                    "entry": round(entry, 2),
                    "exit": round(exit_px, 2),
                    "outcome": outcome,
                    "pips": pips,
                    "is_win": pips > 0,
                    "signature": sig,
                    "factors": factors,
                })

                cur_eq = round(equity_curve[-1] + pips, 1)
                equity_curve.append(cur_eq)
                if cur_eq > peak_eq:
                    peak_eq = cur_eq
                max_dd_pips = max(max_dd_pips, round(peak_eq - cur_eq, 1))
                i = exit_idx + 2
                continue

            i += 1

        total = len(trades)
        wins = sum(1 for t in trades if t["is_win"])
        losses = total - wins
        gross_win = sum(t["pips"] for t in trades if t["pips"] > 0)
        gross_loss = abs(sum(t["pips"] for t in trades if t["pips"] < 0))
        net_pips = round(sum(t["pips"] for t in trades), 1)
        win_rate = round((wins / total) * 100.0, 1) if total > 0 else 0.0
        pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (9.99 if gross_win > 0 else 0.0)

        seeded = self.memory.seed_from_replay(trades, traps_avoided) if (train_memory and trades) else False
        return {
            "source_km": source_km,
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "win_rate": win_rate,
            "profit_factor": pf,
            "net_pips": net_pips,
            "net_usd_001": round(net_pips * 0.10, 2),
            "max_dd_pips": max_dd_pips,
            "traps_avoided": traps_avoided,
            "cost_pips": cost_pips,
            "trained_memory": seeded,
            "recent_trades": list(reversed(trades[-6:])),
        }


expert_analyst = AdvancedExpertAnalyst()