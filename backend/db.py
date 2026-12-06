# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("CONCCURE_DATA") or "/data")
DB_PATH = DATA / "conccure.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cast_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cast_no TEXT NOT NULL,
  mix TEXT NOT NULL,
  cubes REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT,
  mix_version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS demold_mark(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  demold_no TEXT NOT NULL,
  cast_no TEXT NOT NULL,
  mark_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT,
  mix_snapshot TEXT,
  mix_revision_id INTEGER
);
CREATE TABLE IF NOT EXISTS std_pool(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_no TEXT NOT NULL,
  demold_no TEXT NOT NULL,
  pool_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS field_cure(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  field_no TEXT NOT NULL,
  pool_no TEXT NOT NULL,
  site_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS break_test(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  break_no TEXT NOT NULL,
  field_no TEXT NOT NULL,
  kn REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS strength_grade(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  grade_no TEXT NOT NULL,
  break_no TEXT NOT NULL,
  mpa REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS age_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  age_no TEXT NOT NULL,
  grade_no TEXT NOT NULL,
  days REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS report_issue(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  report_no TEXT NOT NULL,
  age_no TEXT NOT NULL,
  doc_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- ===== 配比改配 · 见证旁证域（conccure-09 功能题）=====
-- 正式配比修订票：同一 cast_no 每次正式改配一张，最新一张 active，旧票 archived 只读。
CREATE TABLE IF NOT EXISTS cast_mix_revision(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cast_id INTEGER NOT NULL,
  cast_no TEXT NOT NULL,
  version INTEGER NOT NULL,
  mix TEXT NOT NULL,
  base_mix TEXT,
  source TEXT NOT NULL DEFAULT 'alpha',
  status TEXT NOT NULL DEFAULT 'active',
  witness_edge_id INTEGER,
  intent_id INTEGER,
  reason TEXT,
  actor TEXT,
  created_at TEXT,
  promoted_at TEXT,
  UNIQUE(cast_no, version)
);
CREATE INDEX IF NOT EXISTS idx_mix_rev_cast ON cast_mix_revision(cast_no, status);
-- 见证旁证边：跨表边，把 浇筑批次 / 配比修订票 / 见证人 钉成同一条证据链。
CREATE TABLE IF NOT EXISTS mix_witness_edge(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  edge_no TEXT UNIQUE,
  cast_id INTEGER,
  cast_no TEXT NOT NULL,
  revision_id INTEGER,
  intent_id INTEGER,
  mix TEXT NOT NULL,
  witness_name TEXT NOT NULL,
  witness_ref TEXT NOT NULL,
  witness_note TEXT,
  evidence_hash TEXT,
  status TEXT NOT NULL DEFAULT 'valid',
  actor TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_mix_edge_cast ON mix_witness_edge(cast_no, mix);
CREATE INDEX IF NOT EXISTS idx_mix_edge_rev ON mix_witness_edge(revision_id);
-- 乙路径旁路账册：改配意图（升正前绝不触碰正式 casts / 旁证边）。
CREATE TABLE IF NOT EXISTS mix_change_intent(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  intent_no TEXT UNIQUE NOT NULL,
  cast_id INTEGER,
  cast_no TEXT NOT NULL,
  base_mix TEXT NOT NULL,
  target_mix TEXT NOT NULL,
  witness_name TEXT,
  witness_ref TEXT,
  witness_note TEXT,
  reason TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  reject_reason TEXT,
  actor TEXT,
  created_at TEXT,
  decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_intent_cast ON mix_change_intent(cast_no, status);
-- 双写两轨影子配比票：book 账轨 / reality 实轨，同源同指纹。
CREATE TABLE IF NOT EXISTS mix_shadow_ticket(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  intent_id INTEGER NOT NULL,
  track TEXT NOT NULL,
  ticket_no TEXT NOT NULL UNIQUE,
  cast_no TEXT NOT NULL,
  mix TEXT NOT NULL,
  witness_name TEXT,
  witness_ref TEXT,
  payload_hash TEXT,
  status TEXT NOT NULL DEFAULT 'shadow',
  revision_id INTEGER,
  created_at TEXT,
  UNIQUE(intent_id, track)
);
-- 改配拒因留痕：浇筑详情可读（旁证空拒绝也落这里，边表保持空）。
CREATE TABLE IF NOT EXISTS mix_change_reject(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cast_no TEXT,
  cast_id INTEGER,
  attempted_mix TEXT,
  reason TEXT NOT NULL,
  actor TEXT,
  payload TEXT,
  created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def data_dir() -> Path:
    """运行期实时读取 CONCCURE_DATA（测试在 import 后 monkeypatch 环境变量也能隔离）。"""
    return Path(os.environ.get("CONCCURE_DATA") or str(DATA))


def db_path() -> Path:
    return data_dir() / "conccure.sqlite3"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    # 同模具并发改配时，写锁等待而非立即 database is locked
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


@contextmanager
def immediate_tx():
    """BEGIN IMMEDIATE 写事务：首个写者即拿 RESERVED 锁，并发改配串行化。

    正常退出 commit；异常 rollback；无论如何关闭连接。
    """
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _migrate(conn: sqlite3.Connection) -> None:
    """对旧快照库补列（新库 SCHEMA 已含这些列，此处幂等）。"""
    cast_cols = _table_columns(conn, "cast_batch")
    if "mix_version" not in cast_cols:
        conn.execute("ALTER TABLE cast_batch ADD COLUMN mix_version INTEGER NOT NULL DEFAULT 1")
    demold_cols = _table_columns(conn, "demold_mark")
    if "mix_snapshot" not in demold_cols:
        conn.execute("ALTER TABLE demold_mark ADD COLUMN mix_snapshot TEXT")
    if "mix_revision_id" not in demold_cols:
        conn.execute("ALTER TABLE demold_mark ADD COLUMN mix_revision_id INTEGER")


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
