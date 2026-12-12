"""SQLite store: remembers every posting so each run only scores new ones."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from .models import Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key         TEXT PRIMARY KEY,
    source      TEXT NOT NULL,
    company     TEXT NOT NULL,
    job_id      TEXT NOT NULL,
    title       TEXT NOT NULL,
    location    TEXT,
    url         TEXT,
    posted_at   TEXT,
    remote      INTEGER,
    verified    INTEGER NOT NULL DEFAULT 1,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    score       INTEGER,
    assessment  TEXT
);
"""


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def upsert(self, job: Job, today: str | None = None) -> bool:
        """Insert or refresh a job. Returns True if it is new."""
        today = today or date.today().isoformat()
        cur = self.db.execute("SELECT 1 FROM jobs WHERE key = ?", (job.key,))
        if cur.fetchone():
            self.db.execute(
                "UPDATE jobs SET last_seen = ?, title = ?, location = ?, url = ? WHERE key = ?",
                (today, job.title, job.location, job.url, job.key),
            )
            return False
        self.db.execute(
            "INSERT INTO jobs (key, source, company, job_id, title, location, url, posted_at,"
            " remote, verified, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job.key, job.source, job.company, job.job_id, job.title, job.location,
                job.url, job.posted_at,
                None if job.remote is None else int(job.remote),
                int(job.verified), today, today,
            ),
        )
        return True

    def needs_score(self, job: Job) -> bool:
        row = self.db.execute("SELECT score FROM jobs WHERE key = ?", (job.key,)).fetchone()
        return row is None or row["score"] is None

    def save_score(self, job: Job, score: int, assessment: dict) -> None:
        self.db.execute(
            "UPDATE jobs SET score = ?, assessment = ?, location = ?, remote = ? WHERE key = ?",
            (
                score, json.dumps(assessment), job.location,
                None if job.remote is None else int(job.remote), job.key,
            ),
        )

    def rows(self, since: str | None = None, min_score: int | None = None) -> list[dict]:
        sql, args = "SELECT * FROM jobs WHERE 1=1", []
        if since:
            sql += " AND first_seen >= ?"
            args.append(since)
        if min_score is not None:
            sql += " AND score >= ?"
            args.append(min_score)
        sql += " ORDER BY score IS NULL, score DESC, company, title"
        out = []
        for r in self.db.execute(sql, args):
            d = dict(r)
            d["assessment"] = json.loads(d["assessment"]) if d["assessment"] else {}
            out.append(d)
        return out

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()
