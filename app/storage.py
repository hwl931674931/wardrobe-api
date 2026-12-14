"""SQLite 持久层：任务状态、防重放、限流配额、流水线与审计日志。

安全加固要点：
- 使用 isolation_level=None 配合显式 BEGIN IMMEDIATE 事务，确保多进程/多线程并发写互斥，
  杜绝防重放 nonce 与日配额的 TOCTOU 竞态。
- 捕获 sqlite3.IntegrityError，将并发重复 nonce 稳定映射为 REPLAY 而非 500。
- 定期清理过期任务、过期结果 PNG、过期 nonce、过期限流记录、过期流水线与旧审计日志。
"""
import contextlib
import datetime
import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, Optional, Tuple

from . import config


def _db_path() -> str:
    d = config.DATA_DIR
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "wardrobe.db")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_key      TEXT PRIMARY KEY,
    user_hash     TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued',
    created_at    REAL NOT NULL,
    started_at    REAL,
    finished_at   REAL,
    elapsed       REAL DEFAULT 0,
    result_png    BLOB,
    error_code    TEXT,
    error_message TEXT,
    meta          TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_tasks_user ON tasks(user_hash);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_tasks_item ON tasks(user_hash, item_id);

CREATE TABLE IF NOT EXISTS task_tombstones (
    user_hash TEXT NOT NULL,
    item_id TEXT NOT NULL,
    task_key TEXT NOT NULL UNIQUE,
    error_code TEXT NOT NULL,
    attempt_id TEXT,
    PRIMARY KEY (user_hash, item_id)
);

CREATE TABLE IF NOT EXISTS task_attempts (
    task_key TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    PRIMARY KEY (task_key, attempt_id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           REAL NOT NULL,
    action       TEXT NOT NULL,
    user_hash    TEXT,
    item_id      TEXT,
    task_key     TEXT,
    client_ip    TEXT,
    provider     TEXT,
    status       TEXT,
    error_code   TEXT,
    elapsed_ms   INTEGER,
    detail       TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_log(user_hash);

CREATE TABLE IF NOT EXISTS used_nonce (
    nonce      TEXT PRIMARY KEY,
    user_hash  TEXT NOT NULL,
    item_id    TEXT NOT NULL,
    used_at    REAL NOT NULL,
    exp        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nonce_exp ON used_nonce(exp);

CREATE TABLE IF NOT EXISTS daily_quota (
    user_hash  TEXT NOT NULL,
    day        TEXT NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_hash, day)
);

CREATE TABLE IF NOT EXISTS rate_hit (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_hash  TEXT NOT NULL,
    ts         REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_user_ts ON rate_hit(user_hash, ts);

CREATE TABLE IF NOT EXISTS pipeline (
    user_hash   TEXT NOT NULL,
    item_id     TEXT NOT NULL,
    image_url   TEXT NOT NULL,
    stage       TEXT NOT NULL,
    precheck    TEXT,
    task_key    TEXT,
    describe    TEXT,
    error_code  TEXT,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (user_hash, item_id)
);
CREATE INDEX IF NOT EXISTS idx_pipeline_updated ON pipeline(updated_at);
"""


class Storage:
    """线程安全且跨进程事务原子的 SQLite 存储。"""

    def __init__(self, db_path: Optional[str] = None):
        path = db_path or _db_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        # isolation_level=None 启用显式事务控制，便于使用 BEGIN IMMEDIATE
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(tasks)")}
            if "result_json" not in columns:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN result_json TEXT")

    @contextlib.contextmanager
    def _write_tx(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._conn.execute("COMMIT")
            except Exception:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    # ---------- 任务 ----------
    def create_task(self, task_key: str, user_hash: str, item_id: str,
                    meta: Dict[str, Any]) -> None:
        with self._write_tx():
            self._conn.execute(
                "INSERT INTO tasks (task_key, user_hash, item_id, status, created_at, meta) "
                "VALUES (?, ?, ?, 'queued', ?, ?)",
                (task_key, user_hash, item_id, time.time(), json.dumps(meta))
            )

    def get_task(self, task_key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tasks WHERE task_key = ?", (task_key,)
            ).fetchone()
        return dict(row) if row else None

    def set_processing(self, task_key: str) -> None:
        with self._write_tx():
            self._conn.execute(
                "UPDATE tasks SET status='processing', started_at=? WHERE task_key=?",
                (time.time(), task_key)
            )

    def enqueue_generation(self, task_key, user_hash, item_id, meta, recreate_key=None):
        """只允许显式重建终态任务；普通提交永远幂等，含首次请求响应丢失。"""
        with self._write_tx():
            pipe = self._conn.execute(
                "SELECT task_key FROM pipeline WHERE user_hash=? AND item_id=?", (user_hash, item_id)
            ).fetchone()
            old = self._conn.execute(
                "SELECT * FROM task_tombstones WHERE user_hash=? AND item_id=?", (user_hash, item_id)
            ).fetchone()
            known = (pipe["task_key"] if pipe else None) or (old["task_key"] if old else None)
            if not known:
                legacy = self._conn.execute(
                    "SELECT task_key FROM tasks WHERE user_hash=? AND item_id=? ORDER BY created_at DESC LIMIT 1",
                    (user_hash, item_id),
                ).fetchone()
                known = legacy["task_key"] if legacy else None
            key = known or task_key
            if recreate_key and (not known or recreate_key != key):
                return key, "conflict", False
            row = self._conn.execute("SELECT * FROM tasks WHERE task_key=?", (key,)).fetchone()
            if recreate_key and self._conn.execute(
                "SELECT 1 FROM task_attempts WHERE task_key=? AND attempt_id=?", (key, meta.get("attempt_id")),
            ).fetchone():
                return key, row["status"] if row else "expired", False
            if not row and old and old["task_key"] == key:
                if old["error_code"] == "GENERATION_UNCERTAIN":
                    return key, "uncertain", False
                if old["error_code"] == "SAFETY_REJECTED":
                    return key, "rejected", False
                if not recreate_key or old["attempt_id"] == meta.get("attempt_id"):
                    return key, "expired", False
            elif not row and known and not recreate_key:
                return key, "expired", False
            if row:
                key = row["task_key"]
                if row["user_hash"] != user_hash or row["item_id"] != item_id:
                    return key, "conflict", False
                previous = json.loads(row["meta"] or "{}")
                if recreate_key == key and previous.get("attempt_id") != meta.get("attempt_id"):
                    if row["error_code"] == "GENERATION_UNCERTAIN":
                        return key, "uncertain", False
                    if row["error_code"] == "SAFETY_REJECTED":
                        return key, "rejected", False
                if (recreate_key != key or previous.get("attempt_id") == meta.get("attempt_id") or
                        row["status"] in ("queued", "processing") or
                        (row["result_png"] is not None and not (
                            row["status"] == "succeeded" and row["finished_at"] is not None and
                            time.time() - row["finished_at"] > config.DOWNLOAD_TTL
                        ))):
                    return key, row["status"], False
                self._conn.execute(
                    "UPDATE tasks SET status='queued', created_at=?, started_at=NULL, finished_at=NULL, elapsed=0, "
                    "result_png=NULL, result_json=NULL, error_code=NULL, error_message=NULL, meta=? WHERE task_key=?",
                    (time.time(), json.dumps(meta), key),
                )
            else:
                self._conn.execute(
                    "INSERT INTO tasks (task_key, user_hash, item_id, status, created_at, meta) VALUES (?, ?, ?, 'queued', ?, ?)",
                    (key, user_hash, item_id, time.time(), json.dumps(meta)),
                )
            if recreate_key:
                self._conn.execute(
                    "INSERT INTO task_attempts (task_key,attempt_id) VALUES (?,?)", (key, meta["attempt_id"]),
                )
            self._conn.execute(
                "INSERT INTO pipeline (user_hash,item_id,image_url,stage,task_key,updated_at) VALUES (?,?,?,'generate',?,?) "
                "ON CONFLICT(user_hash,item_id) DO UPDATE SET task_key=excluded.task_key,stage='generate', "
                "precheck=CASE WHEN pipeline.image_url=excluded.image_url AND ? IS NULL THEN pipeline.precheck ELSE NULL END, "
                "image_url=excluded.image_url,describe=NULL,error_code=NULL,updated_at=excluded.updated_at",
                (user_hash, item_id, meta["image_url"], key, time.time(), recreate_key),
            )
            return key, "queued", True

    def get_task_tombstone(self, key, user_hash):
        with self._lock:
            row = self._conn.execute(
                "SELECT item_id,error_code FROM task_tombstones WHERE task_key=? AND user_hash=?", (key, user_hash),
            ).fetchone()
            return dict(row) if row else None

    def recover_interrupted_tasks(self):
        """单进程启动时收敛上次中断的任务，不重发可能已经计费的请求。"""
        with self._write_tx():
            self._conn.execute(
                "UPDATE tasks SET status='failed', finished_at=?, "
                "error_code=CASE WHEN result_png IS NOT NULL THEN 'TASK_FINALIZE_INTERRUPTED' "
                "WHEN json_extract(meta,'$.generation_started')=1 OR "
                "(status='processing' AND json_type(meta,'$.attempt_id') IS NULL) THEN 'GENERATION_UNCERTAIN' "
                "ELSE 'TASK_LOST' END, error_message='任务在服务重启时中断' WHERE status IN ('queued','processing')",
                (time.time(),),
            )

    def save_task_vision(self, task_key, meta):
        with self._write_tx():
            self._conn.execute("UPDATE tasks SET meta=? WHERE task_key=?", (json.dumps(meta), task_key))

    def claim_generation_charge(self, task_key, user_hash):
        """在调用上游前一次性登记生图；恢复已落库 PNG 不会进入此处。"""
        day = datetime.datetime.now().strftime("%Y-%m-%d")
        with self._write_tx():
            row = self._conn.execute("SELECT meta FROM tasks WHERE task_key=?", (task_key,)).fetchone()
            meta = json.loads(row["meta"] or "{}")
            if meta.get("generation_started"):
                return "GENERATION_UNCERTAIN"
            if config.DAILY_QUOTA > 0:
                quota = self._conn.execute("SELECT used FROM daily_quota WHERE user_hash=? AND day=?", (user_hash, day)).fetchone()
                if quota and quota["used"] >= config.DAILY_QUOTA:
                    return "DAILY_QUOTA"
                self._conn.execute(
                    "INSERT INTO daily_quota (user_hash,day,used) VALUES (?,?,1) "
                    "ON CONFLICT(user_hash,day) DO UPDATE SET used=used+1", (user_hash, day),
                )
            meta["generation_started"] = True
            self._conn.execute("UPDATE tasks SET meta=? WHERE task_key=?", (json.dumps(meta), task_key))
            return ""

    def claim_failed_for_retry(self, task_key: str) -> bool:
        """原子抢占 failed 任务进入 processing，防止并发 resume 重复调度。

        仅在已有透明 PNG 时才允许补跑，避免对没有结果的失败任务空转或重复生图。
        """
        with self._write_tx():
            cur = self._conn.execute(
                "UPDATE tasks SET status='processing', started_at=?, error_code=NULL, error_message=NULL "
                "WHERE task_key=? AND status='failed' AND result_png IS NOT NULL",
                (time.time(), task_key),
            )
            return cur.rowcount == 1

    def save_generated_png(self, task_key: str, png_bytes: bytes) -> None:
        """生图结果先落库，任务仍保持 processing，等描述成功后才完成。"""
        with self._write_tx():
            self._conn.execute(
                "UPDATE tasks SET result_png=? WHERE task_key=?",
                (sqlite3.Binary(png_bytes), task_key)
            )

    def set_succeeded(self, task_key: str, png_bytes: bytes, elapsed: float, result: Optional[Dict[str, Any]] = None) -> None:
        with self._write_tx():
            self._conn.execute(
                "UPDATE tasks SET status='succeeded', result_png=?, result_json=?, finished_at=?, elapsed=?, "
                "error_code=NULL, error_message=NULL WHERE task_key=?",
                (sqlite3.Binary(png_bytes), json.dumps(result, ensure_ascii=False) if result else None, time.time(), elapsed, task_key)
            )

    def update_description(self, task_key: str, result: Dict[str, Any]) -> None:
        """只替换描述，不改变透明图、任务状态和额度。"""
        with self._write_tx():
            self._conn.execute(
                "UPDATE tasks SET result_json=? WHERE task_key=? AND status='succeeded'",
                (json.dumps(result, ensure_ascii=False), task_key),
            )

    def clear_result_png(self, task_key: str) -> None:
        """清除任务结果 PNG（一次性下载或安全拦截时调用）。"""
        with self._write_tx():
            self._conn.execute(
                "UPDATE tasks SET result_png=NULL WHERE task_key=?",
                (task_key,),
            )

    def set_failed(self, task_key: str, error_code: str, error_message: str, elapsed: float, keep_png: bool = False) -> None:
        with self._write_tx():
            if keep_png:
                self._conn.execute(
                    "UPDATE tasks SET status='failed', error_code=?, error_message=?, finished_at=?, elapsed=? "
                    "WHERE task_key=?",
                    (error_code, error_message, time.time(), elapsed, task_key)
                )
            else:
                self._conn.execute(
                    "UPDATE tasks SET status='failed', result_png=NULL, error_code=?, error_message=?, finished_at=?, elapsed=? "
                    "WHERE task_key=?",
                    (error_code, error_message, time.time(), elapsed, task_key)
                )

    # ---------- 限流、防重放与日配额（原子事务） ----------
    def allow_rate_key(self, bucket_key: str, limit: int, window_seconds: float = 60.0) -> bool:
        """滑动窗口限流，跨进程原子。"""
        if limit <= 0:
            return True
        now = time.time()
        with self._write_tx():
            self._conn.execute(
                "DELETE FROM rate_hit WHERE user_hash = ? AND ts < ?",
                (bucket_key, now - window_seconds),
            )
            n = self._conn.execute(
                "SELECT COUNT(*) FROM rate_hit WHERE user_hash = ? AND ts >= ?",
                (bucket_key, now - window_seconds),
            ).fetchone()[0]
            if n >= limit:
                return False
            self._conn.execute(
                "INSERT INTO rate_hit (user_hash, ts) VALUES (?, ?)",
                (bucket_key, now),
            )
            return True

    def allow_rate(self, user_hash: str) -> bool:
        """兼容旧调用：单用户每分钟生图限流。"""
        return self.allow_rate_key(f"gen:{user_hash}", config.RATE_LIMIT_PER_MIN)

    def allow_ip_rate(self, client_ip: str) -> bool:
        """按来源 IP 限流。"""
        if not client_ip or config.IP_RATE_LIMIT_PER_MIN <= 0:
            return True
        return self.allow_rate_key(f"ip:{client_ip}", config.IP_RATE_LIMIT_PER_MIN)

    def allow_read_rate(self, user_hash: str, client_ip: str) -> bool:
        """只读接口（query/download）独立限流：按用户读桶 + 高阈值 IP 桶原子检查。"""
        now = time.time()
        checks = []
        if user_hash and config.READ_RATE_LIMIT_PER_MIN > 0:
            checks.append((f"rd:{user_hash}", config.READ_RATE_LIMIT_PER_MIN))
        if client_ip and config.IP_RATE_LIMIT_PER_MIN > 0:
            checks.append((f"ip:{client_ip}", config.IP_RATE_LIMIT_PER_MIN))
        if not checks:
            return True
        with self._write_tx():
            for key, limit in checks:
                self._conn.execute("DELETE FROM rate_hit WHERE user_hash = ? AND ts < ?", (key, now - 60.0))
                cnt = self._conn.execute(
                    "SELECT COUNT(*) FROM rate_hit WHERE user_hash = ? AND ts >= ?",
                    (key, now - 60.0),
                ).fetchone()[0]
                if cnt >= limit:
                    return False
            for key, _ in checks:
                self._conn.execute("INSERT INTO rate_hit (user_hash, ts) VALUES (?, ?)", (key, now))
            return True

    def consume_action_atomic(
        self,
        *,
        nonce: str,
        user_hash: str,
        item_id: str,
        exp: float,
        client_ip: str,
        rate_bucket: str,
        rate_limit: int,
        quota_bucket: str,
        daily_quota: int,
    ) -> Tuple[bool, str]:
        """在单个 BEGIN IMMEDIATE 事务中原子校验并扣减：防重放 + 日配额 + 用户/IP 限流。

        返回 (ok, error_code)，error_code 为 "" / "REPLAY" / "DAILY_QUOTA" / "RATE_LIMITED"。
        """
        now = time.time()
        day = datetime.datetime.now().strftime("%Y-%m-%d")
        with self._write_tx():
            # 1. 防重放
            if self._conn.execute("SELECT 1 FROM used_nonce WHERE nonce = ?", (nonce,)).fetchone():
                return False, "REPLAY"

            # 2. 日配额检查（不提前扣减；<=0 表示不限制）
            if daily_quota > 0:
                row = self._conn.execute(
                    "SELECT used FROM daily_quota WHERE user_hash = ? AND day = ?",
                    (quota_bucket, day),
                ).fetchone()
                if row and row["used"] >= daily_quota:
                    return False, "DAILY_QUOTA"

            # 3. IP 与用户滑动窗口限流检查（被限流时不消耗 nonce 与日配额；<=0 表示不限制）
            ip_key = f"ip:{client_ip}" if client_ip else ""
            checks = []
            if rate_limit > 0:
                checks.append((rate_bucket, rate_limit))
            if ip_key and config.IP_RATE_LIMIT_PER_MIN > 0:
                checks.append((ip_key, config.IP_RATE_LIMIT_PER_MIN))
            for key, limit in checks:
                self._conn.execute("DELETE FROM rate_hit WHERE user_hash = ? AND ts < ?", (key, now - 60.0))
                cnt = self._conn.execute(
                    "SELECT COUNT(*) FROM rate_hit WHERE user_hash = ? AND ts >= ?",
                    (key, now - 60.0),
                ).fetchone()[0]
                if cnt >= limit:
                    return False, "RATE_LIMITED"

            # 4. 全部通过：原子落库 nonce、限流打点、日配额
            try:
                self._conn.execute(
                    "INSERT INTO used_nonce (nonce, user_hash, item_id, used_at, exp) VALUES (?, ?, ?, ?, ?)",
                    (nonce, user_hash, item_id, now, exp),
                )
            except sqlite3.IntegrityError:
                return False, "REPLAY"

            for key, _ in checks:
                self._conn.execute("INSERT INTO rate_hit (user_hash, ts) VALUES (?, ?)", (key, now))

            if daily_quota > 0:
                self._conn.execute(
                    "INSERT INTO daily_quota (user_hash, day, used) VALUES (?, ?, 1) "
                    "ON CONFLICT(user_hash, day) DO UPDATE SET used = used + 1",
                    (quota_bucket, day),
                )
            return True, ""

    def cleanup_expired(self, ttl: int) -> Dict[str, int]:
        """清理过期任务、过期结果图、过期 nonce、限流打点、流水线、旧日配额和历史审计日志。"""
        now = time.time()
        task_cutoff = now - ttl
        download_cutoff = now - config.DOWNLOAD_TTL
        pipeline_cutoff = now - config.PIPELINE_TTL
        audit_cutoff = now - (config.AUDIT_RETENTION_DAYS * 86400)
        quota_cutoff_day = (datetime.datetime.now() - datetime.timedelta(days=config.QUOTA_RETENTION_DAYS)).strftime("%Y-%m-%d")
        with self._write_tx():
            self._conn.execute(
                "INSERT INTO task_tombstones (user_hash,item_id,task_key,error_code,attempt_id) "
                "SELECT t.user_hash,t.item_id,t.task_key,COALESCE(t.error_code,'TASK_EXPIRED'),json_extract(t.meta,'$.attempt_id') "
                "FROM tasks t WHERE t.created_at < ? AND t.status IN ('succeeded','failed') AND t.task_key = "
                "COALESCE((SELECT p.task_key FROM pipeline p WHERE p.user_hash=t.user_hash AND p.item_id=t.item_id), "
                "(SELECT latest.task_key FROM tasks latest WHERE latest.user_hash=t.user_hash AND latest.item_id=t.item_id "
                "ORDER BY latest.created_at DESC, latest.task_key DESC LIMIT 1)) "
                "ON CONFLICT(user_hash,item_id) DO UPDATE SET task_key=excluded.task_key,error_code=excluded.error_code,attempt_id=excluded.attempt_id",
                (task_cutoff,),
            )
            cur_tasks = self._conn.execute(
                "DELETE FROM tasks WHERE created_at < ? AND status IN ('succeeded','failed')", (task_cutoff,),
            )
            cur_png = self._conn.execute(
                "UPDATE tasks SET result_png=NULL WHERE status='succeeded' AND finished_at IS NOT NULL AND finished_at < ? AND result_png IS NOT NULL",
                (download_cutoff,),
            )
            cur_nonce = self._conn.execute("DELETE FROM used_nonce WHERE exp < ?", (now - 60.0,))
            cur_rate = self._conn.execute("DELETE FROM rate_hit WHERE ts < ?", (now - 120.0,))
            cur_pipe = self._conn.execute("DELETE FROM pipeline WHERE updated_at < ?", (pipeline_cutoff,))
            cur_quota = self._conn.execute("DELETE FROM daily_quota WHERE day < ?", (quota_cutoff_day,))
            cur_audit = self._conn.execute("DELETE FROM audit_log WHERE ts < ?", (audit_cutoff,))
            return {
                "tasks": cur_tasks.rowcount,
                "pngs_purged": cur_png.rowcount,
                "nonces": cur_nonce.rowcount,
                "rate_hits": cur_rate.rowcount,
                "pipelines": cur_pipe.rowcount,
                "quotas": cur_quota.rowcount,
                "audits": cur_audit.rowcount,
            }

    # ---------- 审计 ----------
    def audit(self, action: str, *, user_hash: str = "", item_id: str = "",
              task_key: str = "", client_ip: str = "", provider: str = "",
              status: str = "", error_code: str = "", elapsed_ms: int = 0,
              detail: str = "") -> None:
        with self._write_tx():
            self._conn.execute(
                "INSERT INTO audit_log (ts, action, user_hash, item_id, task_key, client_ip, "
                "provider, status, error_code, elapsed_ms, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (time.time(), action, user_hash or "", item_id or "", task_key or "", client_ip or "",
                 provider or "", status or "", error_code or "", elapsed_ms, (detail or "")[:500])
            )

    def get_pipeline(self, user_hash: str, item_id: str):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM pipeline WHERE user_hash = ? AND item_id = ?",
                (user_hash, item_id),
            ).fetchone()
        return dict(row) if row else None

    def save_pipeline(self, user_hash: str, item_id: str, **fields):
        with self._write_tx():
            row = self._conn.execute(
                "SELECT * FROM pipeline WHERE user_hash = ? AND item_id = ?",
                (user_hash, item_id),
            ).fetchone()
            current = dict(row) if row else {
                "image_url": "", "stage": "precheck", "precheck": None, "task_key": None, "describe": None, "error_code": None
            }
            current.update(fields)
            self._conn.execute(
                "INSERT INTO pipeline (user_hash, item_id, image_url, stage, precheck, task_key, describe, error_code, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(user_hash, item_id) DO UPDATE SET image_url=excluded.image_url, stage=excluded.stage, "
                "precheck=excluded.precheck, task_key=excluded.task_key, describe=excluded.describe, "
                "error_code=excluded.error_code, updated_at=excluded.updated_at",
                (user_hash, item_id, current["image_url"], current["stage"], current["precheck"],
                 current["task_key"], current["describe"], current["error_code"], time.time()),
            )

    def close(self):
        with self._lock:
            self._conn.close()


# 全局单例
storage = Storage()
