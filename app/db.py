"""SQLite is authoritative; artifacts live beneath UUID project directories."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from . import config

@contextmanager
def connection():
    config.DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DATA / "studio.sqlite", timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, updated REAL, body TEXT NOT NULL)")
        yield conn
        conn.commit()
    finally:
        conn.close()

def create(title, language, text):
    p = dict(id=uuid.uuid4().hex, title=title, language=language, text=text,
             scenes=[], status="draft", progress=0, error=None, operation=None, job_id=None,
             rendered=False, warnings=[])
    with connection() as c:
        c.execute("INSERT INTO projects VALUES (?, ?, ?)", (p["id"], time.time(), json.dumps(p)))
    return p

def get(pid):
    with connection() as c:
        row = c.execute("SELECT body FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        raise KeyError(pid)
    return json.loads(row["body"])

def change(pid, fn):
    with connection() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT body FROM projects WHERE id=?", (pid,)).fetchone()
        if not row:
            raise KeyError(pid)
        p = json.loads(row["body"])
        fn(p)
        c.execute("UPDATE projects SET updated=?, body=? WHERE id=?", (time.time(), json.dumps(p), pid))
    return p

def listing(offset, limit):
    with connection() as c:
        rows = c.execute("SELECT body FROM projects ORDER BY updated DESC,id LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        total = c.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    return {"items": [{k:p[k] for k in ("id","title","status","progress","rendered")} for p in (json.loads(r[0]) for r in rows)], "total":total}

def root(pid):
    # Only IDs returned by SQLite are used here.
    p = config.DATA / "projects" / pid
    p.mkdir(parents=True, exist_ok=True)
    return p
