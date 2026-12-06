# -*- coding: utf-8 -*-
"""tests 包级夹具：每个测试拿到独立临时 SQLite（CONCCURE_DATA 重定向）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture
def lab_db(tmp_path, monkeypatch):
    """把 db 模块的 DATA/DB_PATH 指到 tmp_path，建表并写入基线种子。"""
    import db

    monkeypatch.setenv("CONCCURE_DATA", str(tmp_path))
    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "conccure.sqlite3")
    db.ensure_db()
    from seed import seed_data

    seed_data()
    return tmp_path


@pytest.fixture
def dispatcher_token(lab_db):
    from auth import login

    token = login("dispatcher", "conccure")
    assert token
    return token
