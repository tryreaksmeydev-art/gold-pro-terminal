# import math
# import os
# import sqlite3
# import threading
# import time
# from datetime import datetime, timedelta, timezone
# from typing import Any

# KH_TZ = timezone(timedelta(hours=7))


# def _sf(val: Any, default: float = 0.0) -> float:
#     try:
#         v = float(val)
#         return v if v == v and math.isfinite(v) else default
#     except Exception:
#         return default


# def _kh_session_name(ts: float | None = None) -> str:
#     """បែងចែកវគ្គទីផ្សារមាសតាមម៉ោងកម្ពុជា (ICT = UTC+7)"""
#     dt = datetime.fromtimestamp(ts or time.time(), tz=KH_TZ)
#     hr = dt.hour
#     if 6 <= hr < 13:
#         return "ASIA"
#     if 13 <= hr < 19:
#         return "LONDON"
#     if 19 <= hr <= 23:
#         return "NY_PEAK"
#     return "NY_LATE"


# def _range_bucket(range_pos_pct: int) -> str:
#     if range_pos_pct <= 28:
#         return "BOT"
#     if range_pos_pct >= 72:
#         return "TOP"
#     return "MID"


# def _trend_align_tag(side: str, htf_bias: str) -> str:
#     s = side.upper()
#     h = htf_bias.upper()
#     if s in ("BUY", "SELL") and s == h:
#         return "WITH_HTF"
#     if h == "NEUTRAL":
#         return "NEUTRAL_HTF"
#     return "COUNTER_HTF"


# class TradeMemoryBrain:
#     """
#     ខួរក្បាលសិក្សាលឿន V31 (SQLite WAL Mode • ល្បឿន < 2ms)
#     1) កត់ត្រា Feature Snapshot ពេលបើកជើង និងលទ្ធផល (PnL, R-Multiple, MFE, MAE) ពេលបិទជើង
#     2) រៀនលឿន (Fast-Learning): ខាត 2 ជើងជាប់គ្នាក្នុង Setup ដដែល (0W/2L) -> បិទ Setup នោះភ្លាម!
#     3) ចាក់សោតំបន់តម្លៃដែលទើបចាញ់ (Danger-Zone Blacklist 30-45 នាទី) ហាមជាន់ដានខាត
#     4) កាត់ពិន្ទុធ្ងន់ភ្លាមបើ Setup ធ្លាប់មានប្រវត្តិ BOUGHT_AT_TOP ឬ SOLD_AT_BOTTOM
#     """

#     def __init__(self, db_path: str | None = None) -> None:
#         base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#         data_dir = os.path.join(base_dir, "data")
#         os.makedirs(data_dir, exist_ok=True)
#         self.db_path = db_path or os.path.join(data_dir, "trade_memory.db")
#         self._lock = threading.Lock()
#         self._init_db()

#     def _connect(self) -> sqlite3.Connection:
#         conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
#         conn.row_factory = sqlite3.Row
#         conn.execute("PRAGMA journal_mode=WAL;")
#         conn.execute("PRAGMA synchronous=NORMAL;")
#         conn.execute("PRAGMA temp_store=MEMORY;")
#         return conn

#     def _init_db(self) -> None:
#         with self._lock:
#             conn = self._connect()
#             try:
#                 conn.executescript(
#                     """
#                     CREATE TABLE IF NOT EXISTS trades_log (
#                         id INTEGER PRIMARY KEY AUTOINCREMENT,
#                         command_id TEXT UNIQUE,
#                         device_id TEXT NOT NULL DEFAULT 'default',
#                         opened_ts REAL NOT NULL,
#                         closed_ts REAL DEFAULT 0,
#                         status TEXT NOT NULL DEFAULT 'OPEN',
#                         side TEXT NOT NULL,
#                         lot REAL NOT NULL DEFAULT 0.01,
#                         entry_px REAL NOT NULL DEFAULT 0,
#                         exit_px REAL DEFAULT 0,
#                         planned_sl REAL DEFAULT 0,
#                         planned_tp REAL DEFAULT 0,
#                         risk_usd REAL NOT NULL DEFAULT 1.5,
#                         session TEXT NOT NULL DEFAULT 'LONDON',
#                         htf_bias TEXT NOT NULL DEFAULT 'NEUTRAL',
#                         regime TEXT NOT NULL DEFAULT 'SWING',
#                         rsi REAL DEFAULT 50,
#                         atr REAL DEFAULT 1.5,
#                         eff_ratio REAL DEFAULT 0.25,
#                         range_pos_pct INTEGER DEFAULT 50,
#                         spread REAL DEFAULT 0.2,
#                         brain_score INTEGER DEFAULT 0,
#                         setup_key TEXT NOT NULL DEFAULT '',
#                         pnl_usd REAL DEFAULT 0,
#                         r_multiple REAL DEFAULT 0,
#                         mfe_usd REAL DEFAULT 0,
#                         mae_usd REAL DEFAULT 0,
#                         held_sec INTEGER DEFAULT 0,
#                         mistake_tag TEXT DEFAULT '',
#                         lesson_km TEXT DEFAULT ''
#                     );

#                     CREATE INDEX IF NOT EXISTS idx_trades_setup ON trades_log(setup_key, status);
#                     CREATE INDEX IF NOT EXISTS idx_trades_closed ON trades_log(closed_ts, status);
#                     CREATE INDEX IF NOT EXISTS idx_trades_dev ON trades_log(device_id, status);

#                     CREATE TABLE IF NOT EXISTS zone_blacklist (
#                         id INTEGER PRIMARY KEY AUTOINCREMENT,
#                         side TEXT NOT NULL,
#                         center_px REAL NOT NULL,
#                         radius_px REAL NOT NULL DEFAULT 2.50,
#                         reason_km TEXT NOT NULL DEFAULT '',
#                         created_ts REAL NOT NULL,
#                         expires_ts REAL NOT NULL
#                     );

#                     CREATE INDEX IF NOT EXISTS idx_zone_exp ON zone_blacklist(side, expires_ts);
#                     """
#                 )
#                 conn.commit()
#             finally:
#                 conn.close()

#     @staticmethod
#     def build_setup_key(
#         side: str,
#         session: str,
#         htf_bias: str,
#         range_pos_pct: int,
#     ) -> str:
#         align = _trend_align_tag(side, htf_bias)
#         rb = _range_bucket(range_pos_pct)
#         return f"{side.upper()}|{session}|{align}|{rb}"

#     def record_entry(
#         self,
#         *,
#         command_id: str,
#         device_id: str,
#         side: str,
#         lot: float,
#         entry_px: float,
#         planned_sl: float,
#         planned_tp: float,
#         risk_usd: float,
#         htf_bias: str,
#         regime: str,
#         rsi: float,
#         atr: float,
#         eff_ratio: float,
#         range_pos_pct: int,
#         spread: float,
#         brain_score: int,
#     ) -> None:
#         if not command_id or side not in ("BUY", "SELL"):
#             return
#         now_ts = time.time()
#         session = _kh_session_name(now_ts)
#         setup_key = self.build_setup_key(side, session, htf_bias, range_pos_pct)
#         safe_risk = max(0.30, _sf(risk_usd, 1.50))

#         with self._lock:
#             conn = self._connect()
#             try:
#                 conn.execute(
#                     """
#                     INSERT OR REPLACE INTO trades_log (
#                         command_id, device_id, opened_ts, status, side, lot,
#                         entry_px, planned_sl, planned_tp, risk_usd,
#                         session, htf_bias, regime, rsi, atr, eff_ratio,
#                         range_pos_pct, spread, brain_score, setup_key
#                     ) VALUES (?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
#                     """,
#                     (
#                         command_id,
#                         device_id or "default",
#                         now_ts,
#                         side.upper(),
#                         round(max(0.01, _sf(lot, 0.01)), 2),
#                         round(_sf(entry_px), 2),
#                         round(_sf(planned_sl), 2),
#                         round(_sf(planned_tp), 2),
#                         round(safe_risk, 2),
#                         session,
#                         htf_bias.upper(),
#                         regime.upper(),
#                         round(_sf(rsi, 50.0), 1),
#                         round(_sf(atr, 1.5), 2),
#                         round(_sf(eff_ratio, 0.25), 2),
#                         int(range_pos_pct),
#                         round(_sf(spread, 0.2), 2),
#                         int(brain_score),
#                         setup_key,
#                     ),
#                 )
#                 conn.commit()
#             finally:
#                 conn.close()

#     def mark_open_failed(self, command_id: str) -> None:
#         if not command_id:
#             return
#         with self._lock:
#             conn = self._connect()
#             try:
#                 conn.execute(
#                     "UPDATE trades_log SET status = 'FAILED' WHERE command_id = ? AND status = 'OPEN'",
#                     (command_id,),
#                 )
#                 conn.commit()
#             finally:
#                 conn.close()

#     def record_close(
#         self,
#         *,
#         device_id: str,
#         command_id: str = "",
#         side: str = "NONE",
#         pnl_usd: float = 0.0,
#         exit_px: float = 0.0,
#         mfe_usd: float = 0.0,
#         mae_usd: float = 0.0,
#         held_sec: int = 0,
#     ) -> dict[str, Any]:
#         now_ts = time.time()
#         pnl = round(_sf(pnl_usd), 2)
#         mfe = round(max(0.0, _sf(mfe_usd)), 2)
#         mae = round(min(0.0, _sf(mae_usd)), 2)

#         with self._lock:
#             conn = self._connect()
#             try:
#                 row = None
#                 if command_id:
#                     row = conn.execute(
#                         "SELECT * FROM trades_log WHERE command_id = ? LIMIT 1",
#                         (command_id,),
#                     ).fetchone()
#                 if row is None:
#                     row = conn.execute(
#                         """
#                         SELECT * FROM trades_log
#                         WHERE device_id = ? AND status = 'OPEN'
#                         ORDER BY opened_ts DESC LIMIT 1
#                         """,
#                         (device_id or "default",),
#                     ).fetchone()

#                 if row is None:
#                     use_side = side.upper() if side.upper() in ("BUY", "SELL") else "BUY"
#                     session = _kh_session_name(now_ts)
#                     cid = command_id or f"local_{int(now_ts)}"
#                     r_mult = round(pnl / 1.50, 2)
#                     tag = "CLEAN_WIN" if pnl > 0.05 else ("LOSS_GENERIC" if pnl < -0.05 else "BREAKEVEN")
#                     lesson = "ជើងឈ្នះស្អាត" if pnl > 0.05 else "ជើងខាត — ត្រូវតាមដានតំបន់តម្លៃ"
#                     conn.execute(
#                         """
#                         INSERT OR REPLACE INTO trades_log (
#                             command_id, device_id, opened_ts, closed_ts, status, side,
#                             entry_px, exit_px, risk_usd, session, setup_key,
#                             pnl_usd, r_multiple, mfe_usd, mae_usd, held_sec, mistake_tag, lesson_km
#                         ) VALUES (?, ?, ?, ?, 'CLOSED', ?, ?, ?, 1.5, ?, ?, ?, ?, ?, ?, ?, ?, ?)
#                         """,
#                         (
#                             cid,
#                             device_id or "default",
#                             now_ts - max(1, held_sec),
#                             now_ts,
#                             use_side,
#                             round(_sf(exit_px), 2),
#                             round(_sf(exit_px), 2),
#                             session,
#                             f"{use_side}|{session}|NEUTRAL_HTF|MID",
#                             pnl,
#                             r_mult,
#                             mfe,
#                             mae,
#                             int(max(0, held_sec)),
#                             tag,
#                             lesson,
#                         ),
#                     )
#                     if pnl <= -0.40 and exit_px > 1500:
#                         self._add_blacklist_locked(
#                             conn, use_side, exit_px, 3.00, f"ទើបចាញ់ {use_side} (${pnl:.2f})", 2100
#                         )
#                     conn.commit()
#                     return {"mistake_tag": tag, "lesson_km": lesson, "r_multiple": r_mult}

#                 t_side = str(row["side"]).upper()
#                 risk_usd = max(0.30, _sf(row["risk_usd"], 1.50))
#                 r_mult = round(pnl / risk_usd, 2)
#                 entry_px = _sf(row["entry_px"])
#                 rng_pct = int(row["range_pos_pct"] or 50)
#                 htf = str(row["htf_bias"] or "NEUTRAL").upper()
#                 eff_r = _sf(row["eff_ratio"], 0.25)
#                 atr = max(0.50, _sf(row["atr"], 1.50))
#                 dur = int(held_sec) if held_sec > 0 else int(max(1, now_ts - _sf(row["opened_ts"], now_ts)))

#                 mistake_tag, lesson_km = self._diagnose_trade(
#                     side=t_side,
#                     pnl=pnl,
#                     r_mult=r_mult,
#                     risk_usd=risk_usd,
#                     mfe=mfe,
#                     mae=mae,
#                     range_pos_pct=rng_pct,
#                     htf_bias=htf,
#                     eff_ratio=eff_r,
#                 )

#                 conn.execute(
#                     """
#                     UPDATE trades_log
#                     SET closed_ts = ?, status = 'CLOSED', exit_px = ?,
#                         pnl_usd = ?, r_multiple = ?, mfe_usd = ?, mae_usd = ?,
#                         held_sec = ?, mistake_tag = ?, lesson_km = ?
#                     WHERE id = ?
#                     """,
#                     (
#                         now_ts,
#                         round(_sf(exit_px), 2),
#                         pnl,
#                         r_mult,
#                         mfe,
#                         mae,
#                         dur,
#                         mistake_tag,
#                         lesson_km,
#                         row["id"],
#                     ),
#                 )

#                 if r_mult <= -0.45 and entry_px > 1500.0:
#                     radius = round(max(2.50, min(5.00, atr * 1.60)), 2)
#                     ttl_sec = 2700 if mistake_tag in ("BOUGHT_AT_TOP", "SOLD_AT_BOTTOM") else 1800
#                     self._add_blacklist_locked(
#                         conn,
#                         t_side,
#                         entry_px,
#                         radius,
#                         f"ហាម {t_side} ជាន់តំបន់ខាត ${entry_px:.2f} ({mistake_tag})",
#                         ttl_sec,
#                     )

#                 conn.commit()
#                 return {
#                     "mistake_tag": mistake_tag,
#                     "lesson_km": lesson_km,
#                     "r_multiple": r_mult,
#                     "setup_key": row["setup_key"],
#                 }
#             finally:
#                 conn.close()

#     @staticmethod
#     def _diagnose_trade(
#         *,
#         side: str,
#         pnl: float,
#         r_mult: float,
#         risk_usd: float,
#         mfe: float,
#         mae: float,
#         range_pos_pct: int,
#         htf_bias: str,
#         eff_ratio: float,
#     ) -> tuple[str, str]:
#         if r_mult >= 1.50:
#             return "RUNNER_WIN", f"ឈ្នះរលកធំ +{r_mult:.2f}R — រក្សា Setup នេះទុកជាគំរូ!"
#         if pnl > 0.05:
#             if mfe >= risk_usd * 1.50 and r_mult < 0.65:
#                 return "EARLY_TP_EXIT", f"ធ្លាប់ឡើងដល់ +${mfe:.2f} តែកាត់លឿនពេក (+${pnl:.2f})"
#             return "CLEAN_WIN", f"ឈ្នះស្អាត +{r_mult:.2f}R"
#         if abs(pnl) <= 0.05:
#             return "BREAKEVEN", "រួចខ្លួនស្មើដើម"

#         if r_mult <= -1.35:
#             return "SLIPPAGE_OVER_SL", f"ខាតលើស Hard SL ({r_mult:.2f}R) — មាសលោតលឿនពេក"
#         if side == "SELL" and range_pos_pct <= 28:
#             return "SOLD_AT_BOTTOM", f"កំហុស៖ លក់ចំបាត (Range {range_pos_pct}%) — ហាមដេញលក់បាត!"
#         if side == "BUY" and range_pos_pct >= 72:
#             return "BOUGHT_AT_TOP", f"កំហុស៖ ទិញចំកំពូល (Range {range_pos_pct}%) — ហាមដេញទិញកំពូល!"
#         if (side == "BUY" and htf_bias == "SELL") or (side == "SELL" and htf_bias == "BUY"):
#             return "COUNTER_TREND", f"កំហុស៖ ចូលបញ្ច្រាស Trend 5m ({htf_bias})"
#         if eff_ratio < 0.18:
#             return "CHOP_MARKET", f"កំហុស៖ ចូលពេលផ្សាររំញ័រគ្មានទិសដៅ (ER {eff_ratio})"
#         if mfe >= risk_usd * 0.70:
#             return "WIN_TURNED_LOSS", f"ធ្លាប់ចំណេញ +${mfe:.2f} តែបកជាខាត (${pnl:.2f})"
#         return "NORMAL_SL", f"កាត់ខាតតាមផែនការ ({r_mult:.2f}R)"

#     def _add_blacklist_locked(
#         self,
#         conn: sqlite3.Connection,
#         side: str,
#         center_px: float,
#         radius_px: float,
#         reason_km: str,
#         ttl_sec: int,
#     ) -> None:
#         now_ts = time.time()
#         conn.execute("DELETE FROM zone_blacklist WHERE expires_ts < ?", (now_ts,))
#         conn.execute(
#             """
#             INSERT INTO zone_blacklist (side, center_px, radius_px, reason_km, created_ts, expires_ts)
#             VALUES (?, ?, ?, ?, ?, ?)
#             """,
#             (side.upper(), round(center_px, 2), round(radius_px, 2), reason_km, now_ts, now_ts + ttl_sec),
#         )

#     # ==========================================================================
#     # V31 FAST-LEARNING MEMORY GATE (រៀនលឿន — ខាត 2 ដងជាប់គ្នាក្នុង Setup ដដែល -> VETO ភ្លាម!)
#     # ==========================================================================
#     def evaluate_entry_memory(
#         self,
#         *,
#         side: str,
#         price: float,
#         htf_bias: str,
#         range_pos_pct: int,
#     ) -> dict[str, Any]:
#         if side not in ("BUY", "SELL") or price <= 1500.0:
#             return {"allow": True, "score_delta": 0, "reason_km": "", "setup_key": ""}

#         now_ts = time.time()
#         session = _kh_session_name(now_ts)
#         setup_key = self.build_setup_key(side, session, htf_bias, range_pos_pct)

#         with self._lock:
#             conn = self._connect()
#             try:
#                 # 1) ឆែក Danger-Zone Blacklist
#                 zones = conn.execute(
#                     """
#                     SELECT center_px, radius_px, reason_km, expires_ts
#                     FROM zone_blacklist
#                     WHERE side = ? AND expires_ts > ?
#                     """,
#                     (side.upper(), now_ts),
#                 ).fetchall()
#                 for z in zones:
#                     c_px = _sf(z["center_px"])
#                     rad = max(2.0, _sf(z["radius_px"], 2.5))
#                     if abs(price - c_px) <= rad:
#                         rem_m = max(1, int((_sf(z["expires_ts"]) - now_ts) // 60) + 1)
#                         return {
#                             "allow": False,
#                             "score_delta": -20,
#                             "reason_km": f"SQLite ហាម {side} ជាន់តំបន់ខាត ${c_px:.2f} (សល់ {rem_m}នាទី)",
#                             "setup_key": setup_key,
#                         }

#                 # 2) ឆែកប្រវត្តិ Setup នេះ (រៀនលឿនតាំងពី 2 ជើង!)
#                 rows = conn.execute(
#                     """
#                     SELECT pnl_usd, r_multiple, mistake_tag, closed_ts
#                     FROM trades_log
#                     WHERE setup_key = ? AND status = 'CLOSED'
#                     ORDER BY closed_ts DESC
#                     LIMIT 25
#                     """,
#                     (setup_key,),
#                 ).fetchall()

#                 n = len(rows)
#                 if n == 0:
#                     return {
#                         "allow": True,
#                         "score_delta": 0,
#                         "reason_km": "SQLite Setup ថ្មី (0 ជើង)",
#                         "setup_key": setup_key,
#                     }

#                 wins = sum(1 for r in rows if _sf(r["pnl_usd"]) > 0.05)
#                 winrate = (wins / n) * 100.0
#                 avg_r = sum(_sf(r["r_multiple"]) for r in rows) / n

#                 # FAST VETO 1: បើ Setup នេះចាញ់ 2 ជើងជាប់គ្នា (0 ឈ្នះ, avg_r <= -0.70R) -> បិទភ្លាម មិនឱ្យចាញ់ជើងទី 3!
#                 if n >= 2 and wins == 0 and avg_r <= -0.70:
#                     return {
#                         "allow": False,
#                         "score_delta": -18,
#                         "reason_km": f"SQLite បិទ Setup ខាតជាប់ ({setup_key}: 0/{n}, Avg {avg_r:+.2f}R)",
#                         "setup_key": setup_key,
#                     }

#                 # FAST VETO 2: បើមាន >= 4 ជើង ហើយ Expectancy < -0.25R ឬ Winrate < 35% -> បិទភ្លាម!
#                 if n >= 4 and (avg_r <= -0.25 or winrate < 35.0):
#                     return {
#                         "allow": False,
#                         "score_delta": -15,
#                         "reason_km": f"SQLite បិទ Setup ខ្សោយ ({setup_key}: Win {winrate:.0f}%, Avg {avg_r:+.2f}R)",
#                         "setup_key": setup_key,
#                     }

#                 # PENALTY: បើជើងចុងក្រោយក្នុង 45 នាទីទើបខាតដោយ BOUGHT_AT_TOP / SOLD_AT_BOTTOM -> ដក 10 ពិន្ទុ!
#                 last_r = rows[0]
#                 if (
#                     str(last_r["mistake_tag"] or "") in ("BOUGHT_AT_TOP", "SOLD_AT_BOTTOM")
#                     and (now_ts - _sf(last_r["closed_ts"])) <= 2700.0
#                 ):
#                     return {
#                         "allow": True,
#                         "score_delta": -10,
#                         "reason_km": f"SQLite ដក 10 ពិន្ទុ (ទើបខាត {last_r['mistake_tag']})",
#                         "setup_key": setup_key,
#                     }

#                 if n >= 2 and (avg_r < 0.0 or winrate < 45.0):
#                     return {
#                         "allow": True,
#                         "score_delta": -6,
#                         "reason_km": f"SQLite ដក 6 ពិន្ទុ (Win {winrate:.0f}%, Avg {avg_r:+.2f}R)",
#                         "setup_key": setup_key,
#                     }

#                 if n >= 3 and winrate >= 60.0 and avg_r >= 0.35:
#                     return {
#                         "allow": True,
#                         "score_delta": +6,
#                         "reason_km": f"SQLite Setup ខ្លាំង! (Win {winrate:.0f}%, Avg {avg_r:+.2f}R)",
#                         "setup_key": setup_key,
#                     }

#                 return {
#                     "allow": True,
#                     "score_delta": 0,
#                     "reason_km": f"SQLite OK ({wins}/{n} • Avg {avg_r:+.2f}R)",
#                     "setup_key": setup_key,
#                 }
#             finally:
#                 conn.close()

#     def get_learning_report(self, limit: int = 30) -> dict[str, Any]:
#         now_ts = time.time()
#         with self._lock:
#             conn = self._connect()
#             try:
#                 closed = conn.execute(
#                     """
#                     SELECT * FROM trades_log
#                     WHERE status = 'CLOSED'
#                     ORDER BY closed_ts DESC
#                     LIMIT ?
#                     """,
#                     (max(5, min(200, limit)),),
#                 ).fetchall()

#                 total = len(closed)
#                 wins = sum(1 for r in closed if _sf(r["pnl_usd"]) > 0.05)
#                 losses = sum(1 for r in closed if _sf(r["pnl_usd"]) < -0.05)
#                 net_pnl = round(sum(_sf(r["pnl_usd"]) for r in closed), 2)
#                 avg_r = round((sum(_sf(r["r_multiple"]) for r in closed) / total), 2) if total > 0 else 0.0
#                 avg_mfe = round((sum(_sf(r["mfe_usd"]) for r in closed) / total), 2) if total > 0 else 0.0
#                 avg_mae = round((sum(_sf(r["mae_usd"]) for r in closed) / total), 2) if total > 0 else 0.0

#                 mistakes: dict[str, int] = {}
#                 for r in closed:
#                     mt = str(r["mistake_tag"] or "")
#                     if mt and mt not in ("CLEAN_WIN", "RUNNER_WIN", "BREAKEVEN"):
#                         mistakes[mt] = mistakes.get(mt, 0) + 1

#                 active_zones = conn.execute(
#                     """
#                     SELECT side, center_px, radius_px, reason_km, expires_ts
#                     FROM zone_blacklist
#                     WHERE expires_ts > ?
#                     ORDER BY expires_ts DESC
#                     """,
#                     (now_ts,),
#                 ).fetchall()

#                 setup_rows = conn.execute(
#                     """
#                     SELECT setup_key,
#                            COUNT(*) AS cnt,
#                            SUM(CASE WHEN pnl_usd > 0.05 THEN 1 ELSE 0 END) AS w,
#                            ROUND(AVG(r_multiple), 2) AS avg_r,
#                            ROUND(SUM(pnl_usd), 2) AS sum_pnl
#                     FROM trades_log
#                     WHERE status = 'CLOSED'
#                     GROUP BY setup_key
#                     ORDER BY sum_pnl DESC
#                     LIMIT 12
#                     """
#                 ).fetchall()

#                 return {
#                     "ok": True,
#                     "db_path": self.db_path,
#                     "summary": {
#                         "total_closed": total,
#                         "wins": wins,
#                         "losses": losses,
#                         "winrate_pct": round((wins / total) * 100.0, 1) if total > 0 else 0.0,
#                         "net_pnl_usd": net_pnl,
#                         "expectancy_r": avg_r,
#                         "avg_mfe_usd": avg_mfe,
#                         "avg_mae_usd": avg_mae,
#                     },
#                     "top_mistakes": mistakes,
#                     "active_danger_zones": [
#                         {
#                             "side": z["side"],
#                             "center_px": z["center_px"],
#                             "radius_px": z["radius_px"],
#                             "reason_km": z["reason_km"],
#                             "rem_min": max(1, int((_sf(z["expires_ts"]) - now_ts) // 60) + 1),
#                         }
#                         for z in active_zones
#                     ],
#                     "setup_performance": [dict(s) for s in setup_rows],
#                     "recent_trades": [
#                         {
#                             "side": r["side"],
#                             "lot": r["lot"],
#                             "entry": r["entry_px"],
#                             "exit": r["exit_px"],
#                             "pnl": r["pnl_usd"],
#                             "r": r["r_multiple"],
#                             "mfe": r["mfe_usd"],
#                             "mae": r["mae_usd"],
#                             "tag": r["mistake_tag"],
#                             "lesson_km": r["lesson_km"],
#                         }
#                         for r in closed[:12]
#                     ],
#                 }
#             finally:
#                 conn.close()

#     def clear_blacklists(self) -> None:
#         with self._lock:
#             conn = self._connect()
#             try:
#                 conn.execute("DELETE FROM zone_blacklist")
#                 conn.commit()
#             finally:
#                 conn.close()


# trade_memory = TradeMemoryBrain()