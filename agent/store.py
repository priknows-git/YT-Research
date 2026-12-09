import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "research.db")
_init_lock = threading.Lock()


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def dumps(value):
    return json.dumps(value, ensure_ascii=False)


def loads(value, fallback=None):
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except Exception:
        return fallback


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _init_lock:
        conn = connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    stats TEXT,
                    report TEXT,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS videos (
                    run_id TEXT NOT NULL,
                    video_id TEXT NOT NULL,
                    title TEXT,
                    url TEXT,
                    channel TEXT,
                    duration INTEGER,
                    view_count INTEGER,
                    published TEXT,
                    transcript_status TEXT,
                    transcript_chars INTEGER,
                    summary TEXT,
                    raw_json TEXT,
                    PRIMARY KEY (run_id, video_id)
                );
                CREATE TABLE IF NOT EXISTS steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    step TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    duration_ms INTEGER,
                    input_json TEXT,
                    output_json TEXT,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_steps_run ON steps(run_id);
                CREATE INDEX IF NOT EXISTS idx_videos_run ON videos(run_id);
                """
            )
            conn.commit()
        finally:
            conn.close()


def create_run(run_id, topic):
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO runs (id, topic, status, created_at) VALUES (?, ?, ?, ?)",
            (run_id, topic, "queued", utcnow()),
        )
        conn.commit()
    finally:
        conn.close()


def update_run(run_id, status=None, report=None, stats=None, error=None, complete=False):
    sets = []
    values = []
    if status is not None:
        sets.append("status = ?")
        values.append(status)
    if report is not None:
        sets.append("report = ?")
        values.append(dumps(report))
    if stats is not None:
        sets.append("stats = ?")
        values.append(dumps(stats))
    if error is not None:
        sets.append("error = ?")
        values.append(error)
    if complete:
        sets.append("completed_at = ?")
        values.append(utcnow())
    if not sets:
        return
    values.append(run_id)
    conn = connect()
    try:
        conn.execute("UPDATE runs SET " + ", ".join(sets) + " WHERE id = ?", values)
        conn.commit()
    finally:
        conn.close()


def save_video(run_id, video):
    conn = connect()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO videos
            (run_id, video_id, title, url, channel, duration, view_count, published,
             transcript_status, transcript_chars, summary, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                video.get("video_id"),
                video.get("title"),
                video.get("url"),
                video.get("channel"),
                video.get("duration"),
                video.get("view_count"),
                video.get("published"),
                video.get("transcript_status"),
                video.get("transcript_chars", 0),
                video.get("summary", ""),
                dumps(video),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def start_step(run_id, step, input_data=None):
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO steps (run_id, step, status, started_at, input_json) VALUES (?, ?, ?, ?, ?)",
            (run_id, step, "running", utcnow(), dumps(input_data or {})),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def finish_step(step_id, output_data=None, status="completed", error=None, started_at=None):
    ended = datetime.now(timezone.utc)
    duration_ms = None
    if started_at:
        try:
            started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            duration_ms = int((ended - started).total_seconds() * 1000)
        except Exception:
            duration_ms = None
    conn = connect()
    try:
        conn.execute(
            "UPDATE steps SET status = ?, ended_at = ?, duration_ms = ?, output_json = ?, error = ? WHERE id = ?",
            (status, ended.isoformat(), duration_ms, dumps(output_data or {}), error, step_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_run(run_id):
    conn = connect()
    try:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not run:
            return None
        videos = conn.execute(
            "SELECT * FROM videos WHERE run_id = ? ORDER BY rowid", (run_id,)
        ).fetchall()
        steps = conn.execute(
            "SELECT * FROM steps WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        return serialize_run(run, videos, steps)
    finally:
        conn.close()


def list_runs(limit=20):
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            {
                "id": row["id"],
                "topic": row["topic"],
                "status": row["status"],
                "created_at": row["created_at"],
                "completed_at": row["completed_at"],
                "stats": loads(row["stats"], {}),
                "error": row["error"],
            }
            for row in rows
        ]
    finally:
        conn.close()


def serialize_run(run, videos, steps):
    return {
        "id": run["id"],
        "topic": run["topic"],
        "status": run["status"],
        "created_at": run["created_at"],
        "completed_at": run["completed_at"],
        "stats": loads(run["stats"], {}),
        "report": loads(run["report"], None),
        "error": run["error"],
        "videos": [
            {
                "video_id": v["video_id"],
                "title": v["title"],
                "url": v["url"],
                "channel": v["channel"],
                "duration": v["duration"],
                "view_count": v["view_count"],
                "published": v["published"],
                "transcript_status": v["transcript_status"],
                "transcript_chars": v["transcript_chars"],
                "summary": v["summary"],
                "raw": loads(v["raw_json"], {}),
            }
            for v in videos
        ],
        "steps": [
            {
                "id": s["id"],
                "step": s["step"],
                "status": s["status"],
                "started_at": s["started_at"],
                "ended_at": s["ended_at"],
                "duration_ms": s["duration_ms"],
                "input": loads(s["input_json"], {}),
                "output": loads(s["output_json"], {}),
                "error": s["error"],
            }
            for s in steps
        ],
    }
