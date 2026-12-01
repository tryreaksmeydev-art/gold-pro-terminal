import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "user_analytics.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

KH_TZ = timezone(timedelta(hours=7))
ADMIN_KEY = os.getenv("ADMIN_KEY", "tripisal2026").strip()
ONLINE_WINDOW_SEC = 35

_db_lock = threading.Lock()


def _now_kh() -> datetime:
    return datetime.now(KH_TZ)


def _today_kh() -> str:
    return _now_kh().strftime("%Y-%m-%d")


def _norm_app(raw: str | None) -> str:
    s = str(raw or "").strip().lower()
    if "reaksmey" in s or "desk" in s:
        return "try_reaksmey"
    return "tri_pisal"


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except Exception:
        return default


def _to_ts(val: Any) -> int:
    """បំប្លែងបានទាំង Unix Timestamp និងអក្សរកាលបរិច្ឆេទ ISO ពី Database ចាស់"""
    if val is None or val == "":
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip()
    try:
        return int(float(s))
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return 0


def _fmt_kh_ts(val: Any) -> str:
    ts = _to_ts(val)
    if ts <= 0:
        return "--"
    try:
        return datetime.fromtimestamp(ts, tz=KH_TZ).strftime("%d/%m %H:%M:%S")
    except Exception:
        return "--"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    phone TEXT PRIMARY KEY,
                    name TEXT DEFAULT '',
                    first_seen INTEGER DEFAULT 0,
                    last_seen INTEGER DEFAULT 0,
                    visits INTEGER DEFAULT 0,
                    total_seconds INTEGER DEFAULT 0,
                    pisal_visits INTEGER DEFAULT 0,
                    pisal_seconds INTEGER DEFAULT 0,
                    reaksmey_visits INTEGER DEFAULT 0,
                    reaksmey_seconds INTEGER DEFAULT 0,
                    last_app TEXT DEFAULT 'tri_pisal',
                    last_ip TEXT DEFAULT '',
                    user_agent TEXT DEFAULT ''
                )
                """
            )

            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            extra_cols = [
                ("phone", "TEXT DEFAULT ''"),
                ("name", "TEXT DEFAULT ''"),
                ("first_seen", "INTEGER DEFAULT 0"),
                ("last_seen", "INTEGER DEFAULT 0"),
                ("visits", "INTEGER DEFAULT 0"),
                ("total_seconds", "INTEGER DEFAULT 0"),
                ("pisal_visits", "INTEGER DEFAULT 0"),
                ("pisal_seconds", "INTEGER DEFAULT 0"),
                ("reaksmey_visits", "INTEGER DEFAULT 0"),
                ("reaksmey_seconds", "INTEGER DEFAULT 0"),
                ("last_app", "TEXT DEFAULT 'tri_pisal'"),
                ("last_ip", "TEXT DEFAULT ''"),
                ("user_agent", "TEXT DEFAULT ''"),
            ]
            for col, col_def in extra_cols:
                if col not in existing_cols:
                    try:
                        conn.execute(f"ALTER TABLE users ADD COLUMN {col} {col_def}")
                        existing_cols.add(col)
                    except sqlite3.OperationalError:
                        pass

            # បើ Database ចាស់ប្រើឈ្មោះ phone_number ឬ user_id ឱ្យទាញចូល phone ស្វ័យប្រវត្តិ
            for legacy_col in ("phone_number", "mobile", "user_id", "username"):
                if legacy_col in existing_cols:
                    try:
                        conn.execute(
                            f"UPDATE users SET phone = {legacy_col} WHERE (phone IS NULL OR phone = '') AND {legacy_col} IS NOT NULL"
                        )
                    except sqlite3.OperationalError:
                        pass

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_daily_stats (
                    day_kh TEXT NOT NULL,
                    app_key TEXT NOT NULL,
                    visits INTEGER DEFAULT 0,
                    total_seconds INTEGER DEFAULT 0,
                    PRIMARY KEY (day_kh, app_key)
                )
                """
            )
            conn.commit()
        finally:
            conn.close()


_init_db()


class AnalyticsInjectMiddleware(BaseHTTPMiddleware):
    """ភ្ជាប់ userGateTracker ចូល /reaksmey និង /desk ស្វ័យប្រវត្តិ ដោយមិនកែហ្វាល់ reaksmey.html"""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = (request.url.path or "").rstrip("/") or "/"
        ctype = (response.headers.get("content-type") or "").lower()
        if path in ("/reaksmey", "/desk") and "text/html" in ctype:
            chunks = [chunk async for chunk in response.body_iterator]
            body = b"".join(chunks)
            if b"userGateTracker.js" not in body and b"</body>" in body:
                snippet = (
                    b'\n<script type="module">'
                    b"import { userGateTracker } from '/static/js/components/userGateTracker.js?v=14.4';"
                    b"userGateTracker.init();"
                    b"</script>\n</body>"
                )
                body = body.replace(b"</body>", snippet, 1)
            headers = dict(response.headers)
            headers.pop("content-length", None)
            headers.pop("Content-Length", None)
            return Response(
                content=body,
                status_code=response.status_code,
                headers=headers,
                media_type="text/html",
            )
        return response


def attach_analytics_middleware(fastapi_app) -> None:
    if not getattr(fastapi_app.state, "_tp_analytics_mw", False):
        fastapi_app.add_middleware(AnalyticsInjectMiddleware)
        fastapi_app.state._tp_analytics_mw = True


def _check_admin(request: Request, key: str | None) -> None:
    supplied = (key or request.headers.get("x-admin-key") or "").strip()
    if supplied != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="លេខសម្ងាត់ Admin មិនត្រឹមត្រូវទេ!")


@router.post("/api/analytics/ping")
async def analytics_ping(request: Request):
    raw_body = await request.body()
    data: dict[str, Any] = {}
    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}

    phone = str(data.get("phone") or "").strip()[:32]
    visitor_id = str(data.get("visitor_id") or "").strip()[:40]
    user_key = phone or (f"guest:{visitor_id}" if visitor_id else "")
    name = str(data.get("name") or "").strip()[:60]
    app_key = _norm_app(data.get("app") or data.get("page") or data.get("path"))
    event = str(data.get("event") or "ping").strip().lower()

    delta_sec = max(0, min(60, _to_int(data.get("delta_sec"), 0)))
    is_visit = 1 if event in ("visit", "login") else 0

    now_ts = int(time.time())
    today = _today_kh()
    client_ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()[:48]
    ua = (request.headers.get("user-agent") or "")[:140]

    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO app_daily_stats (day_kh, app_key, visits, total_seconds)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(day_kh, app_key) DO UPDATE SET
                    visits = visits + excluded.visits,
                    total_seconds = total_seconds + excluded.total_seconds
                """,
                (today, app_key, is_visit, delta_sec),
            )

            if user_key:
                p_vis = is_visit if app_key == "tri_pisal" else 0
                p_sec = delta_sec if app_key == "tri_pisal" else 0
                r_vis = is_visit if app_key == "try_reaksmey" else 0
                r_sec = delta_sec if app_key == "try_reaksmey" else 0

                exists = conn.execute("SELECT 1 FROM users WHERE phone = ?", (user_key,)).fetchone()
                if exists:
                    conn.execute(
                        """
                        UPDATE users SET
                            name = CASE WHEN ? != '' THEN ? ELSE name END,
                            last_seen = ?,
                            visits = COALESCE(visits, 0) + ?,
                            total_seconds = COALESCE(total_seconds, 0) + ?,
                            pisal_visits = COALESCE(pisal_visits, 0) + ?,
                            pisal_seconds = COALESCE(pisal_seconds, 0) + ?,
                            reaksmey_visits = COALESCE(reaksmey_visits, 0) + ?,
                            reaksmey_seconds = COALESCE(reaksmey_seconds, 0) + ?,
                            last_app = ?,
                            last_ip = ?,
                            user_agent = ?
                        WHERE phone = ?
                        """,
                        (
                            name, name, now_ts, is_visit, delta_sec,
                            p_vis, p_sec, r_vis, r_sec,
                            app_key, client_ip, ua, user_key,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO users (
                            phone, name, first_seen, last_seen,
                            visits, total_seconds,
                            pisal_visits, pisal_seconds,
                            reaksmey_visits, reaksmey_seconds,
                            last_app, last_ip, user_agent
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            user_key, name, now_ts, now_ts,
                            max(1, is_visit), delta_sec,
                            p_vis, p_sec, r_vis, r_sec,
                            app_key, client_ip, ua,
                        ),
                    )
            conn.commit()
        finally:
            conn.close()

    return {"ok": True, "app": app_key, "ts": now_ts}


@router.get("/api/analytics/summary")
async def analytics_summary(
    request: Request,
    key: str | None = Query(default=None),
    scope: str = Query(default="all"),
):
    _check_admin(request, key)
    now_ts = int(time.time())
    today = _today_kh()
    scope = "today" if scope.lower() == "today" else "all"

    with _db_lock:
        conn = _get_conn()
        try:
            if scope == "today":
                rows = conn.execute(
                    "SELECT app_key, SUM(visits) AS v, SUM(total_seconds) AS s FROM app_daily_stats WHERE day_kh = ? GROUP BY app_key",
                    (today,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT app_key, SUM(visits) AS v, SUM(total_seconds) AS s FROM app_daily_stats GROUP BY app_key"
                ).fetchall()

            app_map = {
                "tri_pisal": {"visits": 0, "seconds": 0, "online": 0, "unique_users": 0},
                "try_reaksmey": {"visits": 0, "seconds": 0, "online": 0, "unique_users": 0},
            }
            for r in rows:
                k = _norm_app(r["app_key"])
                app_map[k]["visits"] = _to_int(r["v"], 0)
                app_map[k]["seconds"] = _to_int(r["s"], 0)

            user_rows = conn.execute(
                """
                SELECT phone, name, first_seen, last_seen,
                       visits, total_seconds,
                       pisal_visits, pisal_seconds,
                       reaksmey_visits, reaksmey_seconds,
                       last_app, last_ip
                FROM users
                LIMIT 300
                """
            ).fetchall()

            users_out = []
            online_total = 0
            for u in user_rows:
                last_seen = _to_ts(u["last_seen"])
                is_online = last_seen > 0 and (now_ts - last_seen) <= ONLINE_WINDOW_SEC
                last_app = _norm_app(u["last_app"])
                if is_online:
                    online_total += 1
                    app_map[last_app]["online"] += 1

                p_v = _to_int(u["pisal_visits"], 0)
                p_s = _to_int(u["pisal_seconds"], 0)
                r_v = _to_int(u["reaksmey_visits"], 0)
                r_s = _to_int(u["reaksmey_seconds"], 0)
                tot_v_u = _to_int(u["visits"], p_v + r_v)
                tot_s_u = _to_int(u["total_seconds"], p_s + r_s)

                # បើជាទិន្នន័យអ្នកប្រើចាស់ (មុនបំបែកទំព័រ) ឱ្យរាប់ចូល TRI PISAL
                if p_v == 0 and r_v == 0 and tot_v_u > 0:
                    p_v = tot_v_u
                if p_s == 0 and r_s == 0 and tot_s_u > 0:
                    p_s = tot_s_u

                if p_v > 0 or p_s > 0:
                    app_map["tri_pisal"]["unique_users"] += 1
                if r_v > 0 or r_s > 0:
                    app_map["try_reaksmey"]["unique_users"] += 1

                fav = "TRY REAKSMEY" if r_s > p_s else ("TRI PISAL" if p_s > r_s else ("TRY REAKSMEY" if r_v > p_v else "TRI PISAL"))
                users_out.append(
                    {
                        "phone": str(u["phone"] or "Unknown"),
                        "name": str(u["name"] or ""),
                        "online": is_online,
                        "last_app": last_app,
                        "_last_ts": last_seen,
                        "last_seen_kh": _fmt_kh_ts(last_seen),
                        "first_seen_kh": _fmt_kh_ts(u["first_seen"]),
                        "visits": tot_v_u,
                        "total_seconds": tot_s_u,
                        "pisal_visits": p_v,
                        "pisal_seconds": p_s,
                        "reaksmey_visits": r_v,
                        "reaksmey_seconds": r_s,
                        "favorite": fav,
                        "last_ip": str(u["last_ip"] or ""),
                    }
                )

            users_out.sort(key=lambda x: x["_last_ts"], reverse=True)
            for item in users_out:
                item.pop("_last_ts", None)
        finally:
            conn.close()

    p = app_map["tri_pisal"]
    r = app_map["try_reaksmey"]
    tot_v = p["visits"] + r["visits"]
    tot_s = p["seconds"] + r["seconds"]

    p["visits_pct"] = round((p["visits"] / tot_v) * 100, 1) if tot_v > 0 else 50.0
    r["visits_pct"] = round(100.0 - p["visits_pct"], 1) if tot_v > 0 else 50.0
    p["time_pct"] = round((p["seconds"] / tot_s) * 100, 1) if tot_s > 0 else 50.0
    r["time_pct"] = round(100.0 - p["time_pct"], 1) if tot_s > 0 else 50.0
    p["avg_seconds"] = int(round(p["seconds"] / p["visits"])) if p["visits"] > 0 else 0
    r["avg_seconds"] = int(round(r["seconds"] / r["visits"])) if r["visits"] > 0 else 0

    visits_winner = "TRY REAKSMEY" if r["visits"] > p["visits"] else ("TRI PISAL" if p["visits"] > r["visits"] else "TIE")
    time_winner = "TRY REAKSMEY" if r["seconds"] > p["seconds"] else ("TRI PISAL" if p["seconds"] > r["seconds"] else "TIE")

    return {
        "ok": True,
        "scope": scope,
        "today_kh": today,
        "server_time_kh": _now_kh().strftime("%d/%m/%Y %H:%M:%S ICT"),
        "totals": {
            "users": len(users_out),
            "online": online_total,
            "visits": tot_v,
            "seconds": tot_s,
        },
        "comparison": {
            "tri_pisal": p,
            "try_reaksmey": r,
            "visits_winner": visits_winner,
            "time_winner": time_winner,
        },
        "users": users_out,
    }


@router.get("/admin")
async def serve_admin_page():
    for candidate in (BASE_DIR / "static" / "admin.html", BASE_DIR / "admin.html"):
        if candidate.is_file():
            return FileResponse(str(candidate))
    raise HTTPException(
        status_code=404,
        detail=f"រកមិនឃើញហ្វាល់ admin.html ទេ! សូមបង្កើតហ្វាល់នៅ៖ {BASE_DIR / 'static' / 'admin.html'}",
    )