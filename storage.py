"""SQLite 持久化：运行记录、评论级/方面级结果、LLM 结果缓存、任务状态。

设计要点：
- 位置 data/app.db（已加入 .gitignore）；目录不可写或初始化失败时自动退化为
  进程内内存存储，页面功能不受影响（storage.mode 变为 "memory"）。
- 所有方法吞掉底层异常，不向界面抛 traceback；写失败只累加 write_errors。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from config import DB_PATH

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    scenario TEXT NOT NULL,
    created_at TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    mode TEXT,
    source TEXT,
    n_raw INTEGER DEFAULT 0,
    n_valid INTEGER DEFAULT 0,
    n_skipped INTEGER DEFAULT 0,
    duration_s REAL DEFAULT 0,
    params_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS reviews (
    run_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    content TEXT,
    date TEXT,
    rating REAL,
    likes INTEGER,
    overall_sentiment TEXT,
    confidence REAL,
    summary TEXT,
    PRIMARY KEY (run_id, review_id)
);
CREATE TABLE IF NOT EXISTS aspects (
    run_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    aspect TEXT NOT NULL,
    sentiment TEXT,
    evidence TEXT,
    confidence REAL,
    urgency TEXT,
    PRIMARY KEY (run_id, review_id, aspect)
);
CREATE TABLE IF NOT EXISTS cache (
    content_hash TEXT PRIMARY KEY,
    model TEXT,
    prompt_version TEXT,
    result_json TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS task_status (
    run_id TEXT NOT NULL,
    topic TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'todo',
    PRIMARY KEY (run_id, topic)
);
CREATE TABLE IF NOT EXISTS calibrations (
    run_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    sentiment TEXT,
    topics_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, review_id)
);
"""

TASK_STATUSES = ("todo", "doing", "done")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Storage:
    """SQLite + 内存双写；SQLite 不可用时自动只剩内存。"""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DB_PATH
        self.conn: sqlite3.Connection | None = None
        self.write_errors = 0
        self._lock = threading.Lock()

        # 内存镜像：读时优先 SQLite，写时双写，保证任何情况下页面都能跑
        self._mem_cache: dict[str, dict] = {}
        self._mem_runs: dict[str, dict] = {}
        self._mem_reviews: list[dict] = []
        self._mem_aspects: list[dict] = []
        self._mem_tasks: dict[tuple[str, str], str] = {}
        self._mem_calibrations: dict[tuple[str, str], dict] = {}

        self.mode = "memory"
        self._connect()

    def _connect(self) -> None:
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=5)
            conn.executescript(_SCHEMA)
            conn.commit()
            self.conn = conn
            self.mode = "sqlite"
        except Exception:
            self.conn = None
            self.mode = "memory"

    # ------------------------------------------------------------------
    # LLM 结果缓存
    # ------------------------------------------------------------------
    def cache_get(self, key: str) -> dict | None:
        if self.conn is not None:
            try:
                with self._lock:
                    row = self.conn.execute(
                        "SELECT result_json FROM cache WHERE content_hash = ?", (key,)
                    ).fetchone()
                if row:
                    return json.loads(row[0])
            except Exception:
                self.write_errors += 1
        return self._mem_cache.get(key)

    def cache_set(self, key: str, model: str, prompt_version: str, result: dict) -> None:
        self._mem_cache[key] = result
        if self.conn is not None:
            try:
                with self._lock:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO cache(content_hash, model, prompt_version, result_json, created_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (key, model, prompt_version, json.dumps(result, ensure_ascii=False), _now()),
                    )
                    self.conn.commit()
            except Exception:
                self.write_errors += 1

    # ------------------------------------------------------------------
    # 运行记录
    # ------------------------------------------------------------------
    def save_run(self, meta: dict, reviews: list[dict], aspects: list[dict]) -> None:
        """保存一次分析的元信息与结果（同 run_id 覆盖）。失败不影响主流程。"""
        run_id = str(meta["run_id"])
        self._mem_runs[run_id] = {
            **meta,
            "params": meta.get("params", {}),
            "n_raw": meta.get("n_raw", len(reviews)),
            "n_valid": meta.get("n_valid", len(reviews)),
        }
        self._mem_reviews = [r for r in self._mem_reviews if r.get("run_id") != run_id]
        self._mem_aspects = [a for a in self._mem_aspects if a.get("run_id") != run_id]
        self._mem_reviews.extend({**r, "run_id": run_id} for r in reviews)
        self._mem_aspects.extend({**a, "run_id": run_id} for a in aspects)

        if self.conn is None:
            return
        try:
            with self._lock:
                cur = self.conn.cursor()
                cur.execute("DELETE FROM reviews WHERE run_id = ?", (run_id,))
                cur.execute("DELETE FROM aspects WHERE run_id = ?", (run_id,))
                cur.execute(
                    "INSERT OR REPLACE INTO runs(run_id, scenario, created_at, model, prompt_version, mode, source,"
                    " n_raw, n_valid, n_skipped, duration_s, params_json)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        meta.get("scenario", ""),
                        meta.get("created_at", _now()),
                        meta.get("model", ""),
                        meta.get("prompt_version", ""),
                        meta.get("mode", ""),
                        meta.get("source", ""),
                        int(meta.get("n_raw", 0)),
                        int(meta.get("n_valid", 0)),
                        int(meta.get("n_skipped", 0)),
                        float(meta.get("duration_s", 0.0)),
                        json.dumps(meta.get("params", {}), ensure_ascii=False),
                    ),
                )
                cur.executemany(
                    "INSERT OR REPLACE INTO reviews(run_id, review_id, content, date, rating, likes,"
                    " overall_sentiment, confidence, summary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            run_id,
                            r.get("review_id", ""),
                            r.get("content", ""),
                            r.get("date", ""),
                            r.get("rating"),
                            int(r.get("likes") or 0),
                            r.get("overall_sentiment", ""),
                            r.get("confidence"),
                            r.get("summary", ""),
                        )
                        for r in reviews
                    ],
                )
                cur.executemany(
                    "INSERT OR REPLACE INTO aspects(run_id, review_id, aspect, sentiment, evidence, confidence, urgency)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            run_id,
                            a.get("review_id", ""),
                            a.get("aspect", ""),
                            a.get("sentiment", ""),
                            a.get("evidence", ""),
                            a.get("confidence"),
                            a.get("urgency", "low"),
                        )
                        for a in aspects
                    ],
                )
                self.conn.commit()
        except Exception:
            self.write_errors += 1

    def recent_runs(self, scenario: str, limit: int = 5) -> list[dict]:
        """按创建时间倒序返回同场景最近若干次运行（不含结果明细）。"""
        rows: list[dict] = []
        if self.conn is not None:
            try:
                with self._lock:
                    cur = self.conn.execute(
                        "SELECT run_id, scenario, created_at, model, prompt_version, mode, source,"
                        " n_raw, n_valid, n_skipped, duration_s, params_json FROM runs"
                        " WHERE scenario = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                        (scenario, int(limit)),
                    )
                    for r in cur.fetchall():
                        rows.append(
                            {
                                "run_id": r[0],
                                "scenario": r[1],
                                "created_at": r[2],
                                "model": r[3],
                                "prompt_version": r[4],
                                "mode": r[5],
                                "source": r[6],
                                "n_raw": r[7],
                                "n_valid": r[8],
                                "n_skipped": r[9],
                                "duration_s": r[10],
                                "params": json.loads(r[11] or "{}"),
                            }
                        )
                if rows:
                    return rows
            except Exception:
                self.write_errors += 1
        mem = [m for m in self._mem_runs.values() if m.get("scenario") == scenario]
        mem.sort(key=lambda m: str(m.get("created_at", "")), reverse=True)
        return mem[: int(limit)]

    # ------------------------------------------------------------------
    # 改进任务状态
    # ------------------------------------------------------------------
    def get_tasks(self, run_id: str) -> dict[str, str]:
        out: dict[str, str] = {}
        if self.conn is not None:
            try:
                with self._lock:
                    cur = self.conn.execute(
                        "SELECT topic, status FROM task_status WHERE run_id = ?", (run_id,)
                    )
                    out = {str(t): str(s) for t, s in cur.fetchall()}
            except Exception:
                self.write_errors += 1
        for (rid, topic), status in self._mem_tasks.items():
            if rid == run_id:
                out.setdefault(topic, status)
        return out

    def set_task(self, run_id: str, topic: str, status: str) -> None:
        if status not in TASK_STATUSES:
            status = "todo"
        self._mem_tasks[(run_id, topic)] = status
        if self.conn is not None:
            try:
                with self._lock:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO task_status(run_id, topic, status) VALUES (?, ?, ?)",
                        (run_id, topic, status),
                    )
                    self.conn.commit()
            except Exception:
                self.write_errors += 1


    # ------------------------------------------------------------------
    # 人工校准（修正 AI 情感 / 主题判定，作为反馈样本）
    # ------------------------------------------------------------------
    def get_calibrations(self, run_id: str) -> dict[str, dict]:
        """返回 {review_id: {"sentiment": str|None, "topics": [..], "updated_at": str}}。"""
        out: dict[str, dict] = {}
        if self.conn is not None:
            try:
                with self._lock:
                    cur = self.conn.execute(
                        "SELECT review_id, sentiment, topics_json, updated_at FROM calibrations WHERE run_id = ?",
                        (run_id,),
                    )
                    for rid, sentiment, topics_json, updated_at in cur.fetchall():
                        try:
                            topics = json.loads(topics_json or "[]")
                        except Exception:
                            topics = []
                        out[str(rid)] = {
                            "sentiment": sentiment,
                            "topics": [str(t) for t in topics] if isinstance(topics, list) else [],
                            "updated_at": str(updated_at),
                        }
            except Exception:
                self.write_errors += 1
        for (rid_run, rid), value in self._mem_calibrations.items():
            if rid_run == run_id:
                out.setdefault(rid, value)
        return out

    def set_calibration(
        self,
        run_id: str,
        review_id: str,
        sentiment: str | None,
        topics: list[str] | None,
    ) -> None:
        value = {
            "sentiment": sentiment if sentiment in ("positive", "neutral", "negative") else None,
            "topics": [str(t).strip() for t in (topics or []) if str(t).strip()],
            "updated_at": _now(),
        }
        self._mem_calibrations[(run_id, review_id)] = value
        if self.conn is not None:
            try:
                with self._lock:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO calibrations(run_id, review_id, sentiment, topics_json, updated_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (
                            run_id,
                            review_id,
                            value["sentiment"],
                            json.dumps(value["topics"], ensure_ascii=False),
                            value["updated_at"],
                        ),
                    )
                    self.conn.commit()
            except Exception:
                self.write_errors += 1

    def delete_calibration(self, run_id: str, review_id: str) -> None:
        self._mem_calibrations.pop((run_id, review_id), None)
        if self.conn is not None:
            try:
                with self._lock:
                    self.conn.execute(
                        "DELETE FROM calibrations WHERE run_id = ? AND review_id = ?", (run_id, review_id)
                    )
                    self.conn.commit()
            except Exception:
                self.write_errors += 1


def new_run_id(scenario: str) -> str:
    """生成短运行 ID：场景-时间戳-随机后缀。"""
    return f"{scenario}-{datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"

