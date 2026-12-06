# -*- coding: utf-8 -*-
"""Framework-agnostic handlers; adapters translate Request/Response."""
from __future__ import annotations

import json
import re
from importlib import import_module
from pathlib import Path
import os

from auth import ensure_users, login, user_of
from db import ensure_db
from seed import seed_data
from session_util import COOKIE, TOKEN_HDR, current_user, require_login, require_write
from services.policy import policy_bundle
from services import GATE_MOD

FRONTEND = Path(os.environ.get("LAB_FRONTEND") or str(Path(__file__).resolve().parents[1] / "frontend"))


def boot() -> None:
    ensure_users()
    ensure_db()
    seed_data()


def json_bytes(data, status: int = 200):
    return status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8"


def html_bytes(name: str):
    path = FRONTEND / name
    if not path.is_file():
        return 404, b"not found", "text/plain"
    return 200, path.read_text(encoding="utf-8").encode("utf-8"), "text/html; charset=utf-8"


def static_bytes(rel: str):
    base = FRONTEND.resolve()
    fp = (FRONTEND / rel).resolve()
    if not str(fp).startswith(str(base)) or not fp.is_file():
        return 404, b"not found", "text/plain"
    ctype = "application/octet-stream"
    if fp.suffix == ".css":
        ctype = "text/css; charset=utf-8"
    elif fp.suffix == ".js":
        ctype = "application/javascript; charset=utf-8"
    return 200, fp.read_bytes(), ctype


def handle(method: str, path: str, body: dict | None, cookies: dict, headers: dict, path_params: dict | None = None):
    """Return (status, body_bytes, content_type, set_cookie|None, del_cookie|None, redirect|None)."""
    class R:
        pass
    req = R()
    req.cookies = cookies or {}
    req.headers = headers or {}
    req.json_body = body or {}
    req.query = {}
    if "?" in path:
        path, qs = path.split("?", 1)
        for part in qs.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                req.query[k] = v

    path_params = path_params or {}

    def _user():
        return current_user(req)

    if method == "GET" and path == "/login":
        st, b, ct = html_bytes("login.html")
        return st, b, ct, None, None, None
    if method == "GET" and path in ("/", ""):
        if not _user():
            return 302, b"", "text/plain", None, None, "/login"
        # first page
        from services import FIRST_PAGE
        st, b, ct = html_bytes(f"{FIRST_PAGE}.html")
        return st, b, ct, None, None, None
    if method == "GET" and path.endswith(".html"):
        if not _user():
            return 302, b"", "text/plain", None, None, "/login"
        st, b, ct = html_bytes(path.lstrip("/"))
        return st, b, ct, None, None, None
    if method == "GET" and path.startswith("/static/"):
        st, b, ct = static_bytes(path[len("/static/"):])
        return st, b, ct, None, None, None

    if method == "POST" and path == "/api/login":
        token = login(str((body or {}).get("username") or ""), str((body or {}).get("password") or ""))
        if not token:
            return json_bytes({"error": "用户名或密码错误"}, 401) + (None, None, None)
        st, b, ct = json_bytes({"ok": True, "user": user_of(token), "token": token})
        return st, b, ct, (COOKIE, token), None, None
    if method == "POST" and path == "/api/logout":
        st, b, ct = json_bytes({"ok": True})
        return st, b, ct, None, COOKIE, None
    if method == "GET" and path == "/api/me":
        try:
            u = require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes({"user": u}) + (None, None, None)
    if method == "GET" and path == "/api/policy":
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(policy_bundle()) + (None, None, None)

    gate = import_module(f"services.{GATE_MOD}")
    if method == "GET" and path.startswith("/api/gate/snapshot"):
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(gate.snapshot(req.query.get("ref") or req.query.get("batch_no") or "")) + (None, None, None)
    if method == "GET" and path == "/api/gate/triage":
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(gate.triage()) + (None, None, None)
    if method == "GET" and path == "/api/gate/board":
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(gate.board()) + (None, None, None)

    # ================= 配比改配 · 见证旁证域（conccure-09）=================
    from services import casts_svc, demolds_svc, mix_ledger, mix_witness

    def _auth_write():
        return require_write(req)

    def _auth_read():
        return require_login(req)

    def _mix_http_error(exc: Exception):
        if isinstance(exc, mix_witness.MixConflictError):
            return json_bytes({"error": str(exc), "code": exc.code}, 409) + (None, None, None)
        if isinstance(exc, mix_witness.MixGuardError):
            return json_bytes({"error": str(exc), "code": exc.code}, 400) + (None, None, None)
        if isinstance(exc, PermissionError):
            return json_bytes({"error": str(exc)}, 403) + (None, None, None)
        if isinstance(exc, ValueError):
            status = 404 if "不存在" in str(exc) else 400
            return json_bytes({"error": str(exc)}, status) + (None, None, None)
        raise exc

    # 甲路径：改配比 + 同事务挂见证旁证边（旁证空 -> 400 且正式不改）
    if method == "POST" and (
        path == "/api/casts/mix-change"
        or re.fullmatch(r"/api/casts/\d+/mix-change", path)
    ):
        try:
            u = _auth_write()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 403) + (None, None, None)
        body = dict(body or {})
        m_id = re.fullmatch(r"/api/casts/(\d+)/mix-change", path)
        if m_id and not body.get("cast_id") and not body.get("cast_no"):
            body["cast_id"] = int(m_id.group(1))
        try:
            detail = casts_svc.change_mix(body, u["username"])
        except Exception as e:  # 门闩/冲突/参数 -> 对应状态码
            return _mix_http_error(e)
        return json_bytes({"ok": True, "item": detail["item"], "detail": detail}) + (None, None, None)

    # 浇筑详情（含拒因、修订票史、旁证附页边、门闩结论）
    if method == "GET" and (
        path == "/api/casts/detail" or re.fullmatch(r"/api/casts/\d+/detail", path)
    ):
        try:
            _auth_read()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 401) + (None, None, None)
        m_id = re.fullmatch(r"/api/casts/(\d+)/detail", path)
        ref = (req.query.get("cast_no") or req.query.get("id") or req.query.get("ref")
               or (m_id.group(1) if m_id else None))
        try:
            return json_bytes(casts_svc.cast_detail(ref)) + (None, None, None)
        except Exception as e:
            return _mix_http_error(e)

    # 拆模页旁证预检（只读）
    if method == "GET" and path == "/api/demolds/preflight":
        try:
            _auth_read()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 401) + (None, None, None)
        return json_bytes(demolds_svc.preflight(req.query.get("cast_no") or "")) + (None, None, None)

    # 旁证附页：跨表边列表 / 修订票史
    if method == "GET" and path == "/api/mix/witnesses":
        try:
            _auth_read()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 401) + (None, None, None)
        return json_bytes({"items": mix_witness.list_edges(
            cast_no=req.query.get("cast_no") or None)}) + (None, None, None)
    if method == "GET" and path == "/api/mix/revisions":
        try:
            _auth_read()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 401) + (None, None, None)
        return json_bytes({"items": mix_witness.list_revisions(
            cast_no=req.query.get("cast_no") or None,
            include_baseline=str(req.query.get("include_baseline") or "").lower()
            in ("1", "true", "yes"))}) + (None, None, None)

    # 旁证边跨表联查 · 双写账实对账
    if method == "GET" and path == "/api/mix/reconcile":
        try:
            _auth_read()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 401) + (None, None, None)
        return json_bytes(mix_witness.reconcile()) + (None, None, None)

    # 乙路径：旁路账册意图（提交=双写两轨影子票，正式零改）
    if method == "POST" and path in ("/api/mix/intent", "/api/mix/intents"):
        try:
            u = _auth_write()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 403) + (None, None, None)
        try:
            return json_bytes(mix_ledger.submit_intent(body or {}, u["username"])) + (None, None, None)
        except Exception as e:
            return _mix_http_error(e)
    if method == "GET" and path in ("/api/mix/intents", "/api/mix/intent"):
        try:
            _auth_read()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 401) + (None, None, None)
        return json_bytes({"items": mix_ledger.list_intents()}) + (None, None, None)

    m_promo = re.fullmatch(r"/api/mix/intents/(\d+)/(promote|reject)", path)
    if method == "POST" and m_promo:
        try:
            u = _auth_write()
        except PermissionError as e:
            return json_bytes({"error": str(e)}, 403) + (None, None, None)
        intent_id = int(m_promo.group(1))
        action = m_promo.group(2)
        try:
            if action == "promote":
                witness = (body or {}).get("witness")
                result = mix_ledger.promote_intent(intent_id, u["username"], witness=witness)
            else:
                result = mix_ledger.reject_intent(
                    intent_id, u["username"], str((body or {}).get("reason") or ""))
            return json_bytes({"ok": True, "result": result}) + (None, None, None)
        except Exception as e:
            return _mix_http_error(e)

    from services import API_MAP
    for slug, modname in API_MAP.items():
        base = f"/api/{slug}"
        if path == base and method == "GET":
            try:
                require_login(req)
            except PermissionError:
                return json_bytes({"error": "未登录"}, 401) + (None, None, None)
            svc = import_module(f"services.{modname}")
            return json_bytes({"items": svc.list_items()}) + (None, None, None)
        if path == base + "/summary" and method == "GET":
            try:
                require_login(req)
            except PermissionError:
                return json_bytes({"error": "未登录"}, 401) + (None, None, None)
            svc = import_module(f"services.{modname}")
            return json_bytes(svc.summarize()) + (None, None, None)
        if path == base and method == "POST":
            try:
                u = require_write(req)
            except PermissionError as e:
                return json_bytes({"error": str(e)}, 403) + (None, None, None)
            svc = import_module(f"services.{modname}")
            try:
                item = svc.create_item(body or {}, u["username"])
            except ValueError as e:
                return json_bytes({"error": str(e)}, 400) + (None, None, None)
            return json_bytes({"item": item}) + (None, None, None)
        if path.startswith(base + "/") and path.endswith("/status") and method == "POST":
            try:
                u = require_write(req)
            except PermissionError as e:
                return json_bytes({"error": str(e)}, 403) + (None, None, None)
            parts = path.strip("/").split("/")
            # api/{slug}/{id}/status
            try:
                item_id = int(parts[2])
            except Exception:
                return json_bytes({"error": "bad id"}, 400) + (None, None, None)
            svc = import_module(f"services.{modname}")
            try:
                item = svc.update_status(item_id, str((body or {}).get("status") or ""), u["username"])
            except ValueError as e:
                return json_bytes({"error": str(e)}, 400) + (None, None, None)
            return json_bytes({"item": item}) + (None, None, None)

    return 404, b"not found", "text/plain", None, None, None
