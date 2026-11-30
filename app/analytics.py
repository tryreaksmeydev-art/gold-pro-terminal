import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()

DB_PATH = Path("data/user_analytics.db")
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
ADMIN_KEY = os.getenv("ADMIN_KEY", "tripisal2026").strip()

_db_lock = threading.Lock()
KH_TZ = timezone(timedelta(hours=7))


def _now_kh() -> datetime:
    return datetime.now(KH_TZ)


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db():
    with _db_lock:
        conn = _get_conn()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    phone TEXT PRIMARY KEY,
                    device_model TEXT,
                    user_agent TEXT,
                    first_seen TEXT,
                    last_seen TEXT
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    phone TEXT NOT NULL,
                    device_model TEXT,
                    visit_date TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    last_ping_at TEXT NOT NULL,
                    duration_sec INTEGER DEFAULT 0,
                    feature_secs TEXT DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_date ON sessions(visit_date);
                CREATE INDEX IF NOT EXISTS idx_sessions_phone ON sessions(phone);
                """
            )
            conn.commit()
        finally:
            conn.close()


_init_db()


def _clean_phone(raw: str) -> str:
    cleaned = re.sub(r"[^\d+]", "", (raw or "").strip())
    if len(re.sub(r"\D", "", cleaned)) < 8 or len(cleaned) > 16:
        raise HTTPException(status_code=400, detail="លេខទូរស័ព្ទមិនត្រឹមត្រូវ")
    return cleaned


class StartSessionReq(BaseModel):
    phone: str
    device_model: str = "Unknown Device"


class PingSessionReq(BaseModel):
    session_id: str
    delta_sec: int = 15
    feature: str = "ក្រាហ្វិកផ្ទាល់ (Chart)"


@router.post("/api/analytics/start")
async def start_session(payload: StartSessionReq, request: Request):
    phone = _clean_phone(payload.phone)
    device = (payload.device_model or "Unknown Device").strip()[:80]
    ua = (request.headers.get("user-agent") or "")[:240]

    now = _now_kh()
    now_iso = now.strftime("%Y-%m-%d %H:%M:%S")
    visit_date = now.strftime("%Y-%m-%d")
    sid = uuid.uuid4().hex

    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO users (phone, device_model, user_agent, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(phone) DO UPDATE SET
                    device_model = excluded.device_model,
                    user_agent = excluded.user_agent,
                    last_seen = excluded.last_seen
                """,
                (phone, device, ua, now_iso, now_iso),
            )
            conn.execute(
                """
                INSERT INTO sessions (session_id, phone, device_model, visit_date, started_at, last_ping_at, duration_sec, feature_secs)
                VALUES (?, ?, ?, ?, ?, ?, 0, '{}')
                """,
                (sid, phone, device, visit_date, now_iso, now_iso),
            )
            conn.commit()
        finally:
            conn.close()

    return {"ok": True, "session_id": sid, "phone": phone}


@router.post("/api/analytics/ping")
async def ping_session(request: Request):
    try:
        body = await request.json()
    except Exception:
        return {"ok": False}

    sid = str(body.get("session_id") or "").strip()
    if not sid:
        return {"ok": False}

    delta = int(body.get("delta_sec") or 0)
    delta = max(0, min(delta, 120))  # ការពារកុំឱ្យលោតវិនាទីខុសធម្មតា
    feature = str(body.get("feature") or "ក្រាហ្វិកផ្ទាល់ (Chart)").strip()[:60]
    now_iso = _now_kh().strftime("%Y-%m-%d %H:%M:%S")

    with _db_lock:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT phone, duration_sec, feature_secs FROM sessions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            if not row:
                return {"ok": False}

            try:
                fmap = json.loads(row["feature_secs"] or "{}")
            except Exception:
                fmap = {}

            if delta > 0:
                fmap[feature] = int(fmap.get(feature, 0)) + delta

            new_dur = int(row["duration_sec"] or 0) + delta
            conn.execute(
                """
                UPDATE sessions
                SET last_ping_at = ?, duration_sec = ?, feature_secs = ?
                WHERE session_id = ?
                """,
                (now_iso, new_dur, json.dumps(fmap, ensure_ascii=False), sid),
            )
            conn.execute("UPDATE users SET last_seen = ? WHERE phone = ?", (now_iso, row["phone"]))
            conn.commit()
        finally:
            conn.close()

    return {"ok": True}


@router.get("/api/admin/analytics")
async def get_admin_analytics(
    date: str | None = None,
    x_admin_key: str | None = Header(default=None),
):
    if (x_admin_key or "").strip() != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="លេខសម្ងាត់ Admin មិនត្រឹមត្រូវ")

    target_date = (date or _now_kh().strftime("%Y-%m-%d")).strip()

    with _db_lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """
                SELECT s.phone, s.device_model, s.started_at, s.last_ping_at, s.duration_sec, s.feature_secs
                FROM sessions s
                WHERE s.visit_date = ?
                ORDER BY s.last_ping_at DESC
                """,
                (target_date,),
            ).fetchall()

            total_users_all = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()

    by_phone: dict[str, dict] = {}
    global_features: dict[str, int] = {}
    total_visits = 0
    total_sec_all = 0

    for r in rows:
        phone = r["phone"]
        dur = int(r["duration_sec"] or 0)
        total_visits += 1
        total_sec_all += dur

        try:
            fmap = json.loads(r["feature_secs"] or "{}")
        except Exception:
            fmap = {}

        if phone not in by_phone:
            by_phone[phone] = {
                "phone": phone,
                "device_model": r["device_model"] or "Unknown",
                "visits": 0,
                "total_sec": 0,
                "last_seen": r["last_ping_at"],
                "features": {},
            }

        entry = by_phone[phone]
        entry["visits"] += 1
        entry["total_sec"] += dur
        if (r["last_ping_at"] or "") > (entry["last_seen"] or ""):
            entry["last_seen"] = r["last_ping_at"]
            entry["device_model"] = r["device_model"] or entry["device_model"]

        for fname, fsec in fmap.items():
            sec_i = int(fsec or 0)
            entry["features"][fname] = entry["features"].get(fname, 0) + sec_i
            global_features[fname] = global_features.get(fname, 0) + sec_i

    users_list = []
    for item in by_phone.values():
        visits = max(1, item["visits"])
        tot_min = round(item["total_sec"] / 60.0, 1)
        avg_min = round((item["total_sec"] / visits) / 60.0, 1)

        sorted_feats = sorted(item["features"].items(), key=lambda x: x[1], reverse=True)
        top_feat = sorted_feats[0][0] if sorted_feats else "ក្រាហ្វិកផ្ទាល់ (Chart)"
        feat_breakdown = [
            {"name": k, "minutes": round(v / 60.0, 1)} for k, v in sorted_feats[:4]
        ]

        users_list.append(
            {
                "phone": item["phone"],
                "device_model": item["device_model"],
                "visits": item["visits"],
                "total_minutes": tot_min,
                "avg_minutes": avg_min,
                "top_feature": top_feat,
                "features": feat_breakdown,
                "last_seen": item["last_seen"],
            }
        )

    users_list.sort(key=lambda x: (x["visits"], x["total_minutes"]), reverse=True)
    top_global_feat = (
        max(global_features.items(), key=lambda x: x[1])[0]
        if global_features
        else "គ្មានទិន្នន័យ"
    )

    return {
        "date": target_date,
        "summary": {
            "unique_users_today": len(users_list),
            "total_users_all_time": total_users_all,
            "total_visits_today": total_visits,
            "total_minutes_today": round(total_sec_all / 60.0, 1),
            "top_feature_today": top_global_feat,
        },
        "users": users_list,
    }


@router.get("/admin")
async def serve_admin_page():
    return FileResponse("static/admin.html")