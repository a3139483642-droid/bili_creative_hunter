from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS videos(
  bvid TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT, mid INTEGER,
  pubdate INTEGER, duration INTEGER, region INTEGER, metrics_json TEXT,
  first_seen INTEGER, last_seen INTEGER
);
CREATE TABLE IF NOT EXISTS analyses(
  bvid TEXT PRIMARY KEY, analyzed_at INTEGER, luna_json TEXT NOT NULL,
  content_value REAL, novelty REAL, usability REAL, confidence REAL,
  FOREIGN KEY(bvid) REFERENCES videos(bvid)
);
CREATE TABLE IF NOT EXISTS model_state(
  name TEXT PRIMARY KEY, payload_json TEXT NOT NULL, updated_at INTEGER
);
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, started_at INTEGER, finished_at INTEGER, stats_json TEXT
);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT, bvid TEXT, accepted INTEGER,
  usefulness REAL, note TEXT, created_at INTEGER, consumed INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS feedback_imports(
  fingerprint TEXT PRIMARY KEY, imported_at INTEGER NOT NULL
);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(path)
        self.con.executescript(SCHEMA)

    def close(self) -> None:
        self.con.commit()
        self.con.close()

    def upsert_video(self, video: dict[str, Any], now: int) -> None:
        metrics = {
            "stat": video.get("stat", {}),
            "pool_sources": video.get("pool_sources", []),
        }
        self.con.execute(
            "INSERT INTO videos VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(bvid) DO UPDATE SET "
            "title=excluded.title,author=excluded.author,mid=excluded.mid,pubdate=excluded.pubdate,"
            "duration=excluded.duration,region=excluded.region,metrics_json=excluded.metrics_json,last_seen=excluded.last_seen",
            (
                video["bvid"], video["title"], video.get("author"), video.get("mid"), video["pubdate"],
                video["duration"], video.get("region", 0), json.dumps(metrics, ensure_ascii=False), now, now,
            ),
        )

    def state(self, name: str) -> dict[str, Any] | None:
        row = self.con.execute("SELECT payload_json FROM model_state WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_state(self, name: str, payload: dict[str, Any], now: int) -> None:
        self.con.execute(
            "INSERT INTO model_state VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET "
            "payload_json=excluded.payload_json,updated_at=excluded.updated_at",
            (name, json.dumps(payload, ensure_ascii=False), now),
        )

    def import_feedback_file(self, path: Path, now: int) -> int:
        if not path.exists():
            return 0
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return 0
        imported = 0
        for result in payload.get("results", []) or []:
            feedback = result.get("用户反馈")
            if not isinstance(feedback, dict):
                continue
            rating = feedback.get("评分")
            accepted = feedback.get("是否认可")
            note = str(feedback.get("备注") or "").strip()
            if rating in ("", None) and accepted in ("", None) and not note:
                continue
            bvid = str(result.get("视频BVID") or "")
            if not bvid:
                match = re.search(r"BV[0-9A-Za-z]+", str(result.get("来源视频链接") or ""))
                bvid = match.group(0) if match else ""
            if not bvid:
                continue
            normalized_rating = None
            if rating not in ("", None):
                try:
                    number = float(rating)
                    normalized_rating = min(1.0, max(0.0, number / 5.0 if number >= 1 else number))
                except (TypeError, ValueError):
                    normalized_rating = None
            accepted_number = None
            if isinstance(accepted, bool):
                accepted_number = int(accepted)
            elif accepted not in ("", None):
                accepted_number = 1 if str(accepted).strip().lower() in ("1", "true", "yes", "是", "认可") else 0
            fingerprint_source = json.dumps(
                {"bvid": bvid, "评分": normalized_rating, "认可": accepted_number, "备注": note},
                ensure_ascii=False, sort_keys=True,
            )
            fingerprint = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()
            exists = self.con.execute("SELECT 1 FROM feedback_imports WHERE fingerprint=?", (fingerprint,)).fetchone()
            if exists:
                continue
            self.con.execute(
                "INSERT INTO feedback(bvid,accepted,usefulness,note,created_at,consumed) VALUES(?,?,?,?,?,0)",
                (bvid, accepted_number, normalized_rating, note, now),
            )
            self.con.execute("INSERT INTO feedback_imports VALUES(?,?)", (fingerprint, now))
            imported += 1
        return imported

    def consume_feedback(self, model: Any) -> int:
        rows = self.con.execute(
            "SELECT f.id,f.accepted,f.usefulness,v.title,v.author,v.mid,v.pubdate,v.duration,v.region,v.metrics_json "
            "FROM feedback f JOIN videos v ON v.bvid=f.bvid WHERE f.consumed=0 ORDER BY f.created_at"
        ).fetchall()
        consumed = 0
        for row in rows:
            feedback_id, accepted, usefulness, title, author, mid, pubdate, duration, region, raw_metrics = row
            stored = json.loads(raw_metrics or "{}")
            if "stat" in stored:
                stat = stored.get("stat") or {}
                sources = stored.get("pool_sources") or []
            else:
                stat = stored
                sources = []
            if usefulness is not None and accepted is not None:
                target = 0.75 * float(usefulness) + 0.25 * float(accepted)
            elif usefulness is not None:
                target = float(usefulness)
            else:
                target = float(accepted or 0)
            video = {
                "title": title, "author": author, "mid": mid, "pubdate": pubdate,
                "duration": duration, "region": region, "stat": stat, "pool_sources": sources,
            }
            model.update(video, target)
            self.con.execute("UPDATE feedback SET consumed=1 WHERE id=?", (feedback_id,))
            consumed += 1
        return consumed

    def save_analysis(self, bvid: str, now: int, result: dict[str, Any]) -> None:
        def score(value: Any) -> float:
            if isinstance(value, (int, float)):
                return min(1.0, max(0.0, float(value) / (100.0 if float(value) > 1 else 1.0)))
            text = str(value or "")
            match = re.search(r"(?:0(?:\.\d+)?|1(?:\.0+)?|\d{1,3}(?:\.\d+)?)", text)
            if match:
                number = float(match.group())
                return min(1.0, max(0.0, number / (100.0 if number > 1 else 1.0)))
            return 0.0
        self.con.execute(
            "INSERT OR REPLACE INTO analyses(bvid,analyzed_at,luna_json,content_value,novelty,usability,confidence) VALUES(?,?,?,?,?,?,?)",
            (
                bvid, now, json.dumps(result, ensure_ascii=False),
                score(result.get("创意有效性置信度", 0)), 0.0,
                score(result.get("AI制作可用性", 0)), score(result.get("内容理解置信度", 0)),
            ),
        )
