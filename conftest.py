# -*- coding: utf-8 -*-
"""仓库级 pytest 引导：无论从哪个目录启动 pytest，都能 import backend 包。"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
