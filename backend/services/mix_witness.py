# -*- coding: utf-8 -*-
"""配比改配 · 见证旁证边门闩（conccure-09）。

一条铁律贯穿三层（casts_svc / demolds_svc / cure_gate 各自调用本模块，
互不替对方兜底 —— 半修只改 casts 活配比字段时，demolds 与 cure_gate 仍红）：

    cast_batch.mix（活配比）
        == cast_mix_revision.status='active' 的 mix（正式修订票）
        == mix_witness_edge.status='valid' 的 mix（见证旁证边）
    且改配票（source=alpha / beta-promote）必须挂得到这条边。

旁证空 -> 不产生任何正式修订票/边，调用方整笔拒绝（甲路径在事务前拦截 +
事务内原子三写；任何写边失败随事务回滚）。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from db import connect, now_iso
from services.policy import MIX_BASELINE_SOURCES


class MixGuardError(ValueError):
    """旁证门闩拒绝：旁证缺失 / 链不一致（HTTP 400）。"""

    code = "mix_witness_missing"
    http_status = 400


class MixConflictError(MixGuardError):
    """同模具并发改配争用 / 基准漂移（HTTP 409，双改配至多一路）。"""

    code = "mix_conflict"
    http_status = 409


# ---------------------------------------------------------------------------
# 旁证载荷规范化
# ---------------------------------------------------------------------------

def extract_witness(payload: dict[str, Any] | None) -> dict[str, str]:
    """从改配载荷抽取旁证三件套。

    支持两种传法：
      {"witness": {"witness_name": "..", "witness_ref": ".."}}
      或扁平 {"witness_name": "..", "witness_ref": ".."}
    也兼容 witnesser / witness_no / evidence_ref 等别名。
    返回值只做 strip，不做完整性判断。
    """
    payload = payload or {}
    src = payload.get("witness")
    if not isinstance(src, dict):
        src = payload

    def pick(keys: tuple[str, ...]) -> str:
        for key in keys:
            value = src.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return ""

    note = src.get("witness_note")
    if note is None:
        note = src.get("note_witness")
    return {
        "witness_name": pick(("witness_name", "witnesser", "witness_person")),
        "witness_ref": pick(("witness_ref", "witness_no", "evidence_ref", "evidence_no", "wit_ref")),
        "witness_note": str(note or "").strip(),
    }


def coerce_witness(witness: Any) -> dict[str, str]:
    """把显式传入的旁证（dict 或含 witness 的载荷）规范化。"""
    if isinstance(witness, dict) and ("witness_name" in witness or "witness_ref" in witness):
        w = extract_witness(witness)
        # 允许 {"witness": {...}} 嵌套
        if not w["witness_name"] and isinstance(witness.get("witness"), dict):
            w = extract_witness(witness["witness"])
        return w
    return extract_witness({"witness": witness} if witness is not None else None)


def witness_complete(witness: dict[str, str] | None) -> bool:
    w = witness or {}
    return bool(str(w.get("witness_name") or "").strip() and str(w.get("witness_ref") or "").strip())


def canonical_hash(obj: dict[str, Any]) -> str:
    canon = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def _new_edge_no() -> str:
    return "WIT-EDGE-" + uuid.uuid4().hex[:12].upper()


def _as_int_ref(ref: Any) -> int | None:
    if isinstance(ref, int):
        return ref
    if isinstance(ref, str) and ref.strip().isdigit():
        return int(ref.strip())
    return None


# ---------------------------------------------------------------------------
# 跨表读取
# ---------------------------------------------------------------------------

def resolve_cast(conn, ref: Any):
    """按 id（纯数字）或 cast_no 定位浇筑批次，返回 Row 或 None。"""
    if ref is None or ref == "":
        return None
    cast_id = _as_int_ref(ref)
    if cast_id is not None:
        row = conn.execute("SELECT * FROM cast_batch WHERE id=?", (cast_id,)).fetchone()
        if row:
            return row
    return conn.execute("SELECT * FROM cast_batch WHERE cast_no=?", (str(ref).strip(),)).fetchone()


def list_edges(*, cast_no: str | None = None, cast_id: int | None = None, conn=None) -> list[dict]:
    own = conn is None
    c = conn or connect()
    try:
        sql = "SELECT * FROM mix_witness_edge WHERE 1=1"
        args: list[Any] = []
        if cast_no is not None:
            sql += " AND cast_no=?"
            args.append(cast_no)
        if cast_id is not None:
            sql += " AND cast_id=?"
            args.append(cast_id)
        sql += " ORDER BY id DESC"
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        if own:
            c.close()


def list_revisions(*, cast_no: str | None = None, cast_id: int | None = None,
                   conn=None, include_baseline: bool = False) -> list[dict]:
    """读取配比修订票史（最新在前）。

    默认只返回**改配票**（source=alpha / beta-promote 等非基线来源）——
    乙路径意图阶段不得产生任何正式改配票，故“意图后改配票列表为空”是硬不变量。
    建档原配票（create-baseline / seed-baseline / backfill-baseline）属于浇筑/种子
    基线记录，由 cast_detail["revisions"] 与 reconcile 全量呈现；需要全量时
    传 include_baseline=True。
    """
    own = conn is None
    c = conn or connect()
    try:
        sql = "SELECT * FROM cast_mix_revision WHERE 1=1"
        args: list[Any] = []
        if not include_baseline:
            placeholders = ", ".join("?" for _ in MIX_BASELINE_SOURCES)
            sql += f" AND COALESCE(source,'') NOT IN ({placeholders})"
            args.extend(MIX_BASELINE_SOURCES)
        if cast_no is not None:
            sql += " AND cast_no=?"
            args.append(cast_no)
        if cast_id is not None:
            sql += " AND cast_id=?"
            args.append(cast_id)
        sql += " ORDER BY version DESC, id DESC"
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        if own:
            c.close()


def get_active_revision(conn, cast_no: str):
    return conn.execute(
        "SELECT * FROM cast_mix_revision WHERE cast_no=? AND status='active' ORDER BY id DESC LIMIT 1",
        (cast_no,),
    ).fetchone()


# ---------------------------------------------------------------------------
# 拒因留痕（独立短连接；拒绝发生在主事务之外，保证拒因可查）
# ---------------------------------------------------------------------------

def record_rejection(*, cast_no: str | None, cast_id: int | None, attempted_mix: str,
                     reason: str, actor: str, payload: Any = None) -> None:
    try:
        payload_text = json.dumps(payload or {}, ensure_ascii=False, default=str)
    except Exception:
        payload_text = str(payload)
    with connect() as conn:
        conn.execute(
            "INSERT INTO mix_change_reject(cast_no, cast_id, attempted_mix, reason, actor, payload, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (cast_no, cast_id, attempted_mix, reason, actor or "system", payload_text[:4000], now_iso()),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# 事务内核：调用方必须已在 BEGIN IMMEDIATE 事务内，且负责 commit/rollback。
# 同事务三写：cast_batch 活配比 + cast_mix_revision 正式票 + mix_witness_edge 边。
# ---------------------------------------------------------------------------

def _insert_witness_edge(conn, *, cast, revision_id: int, intent_id: int | None,
                         new_mix: str, witness: dict[str, str], actor: str) -> dict:
    edge_no = _new_edge_no()
    evidence_hash = canonical_hash({
        "cast_no": cast["cast_no"], "revision_id": revision_id, "mix": new_mix, **witness,
    })
    cur = conn.execute(
        "INSERT INTO mix_witness_edge(edge_no, cast_id, cast_no, revision_id, intent_id, mix,"
        " witness_name, witness_ref, witness_note, evidence_hash, status, actor, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?, 'valid', ?, ?)",
        (edge_no, cast["id"], cast["cast_no"], revision_id, intent_id, new_mix,
         witness["witness_name"], witness["witness_ref"], witness.get("witness_note") or None,
         evidence_hash, actor or "system", now_iso()),
    )
    edge_id = int(cur.lastrowid)
    row = conn.execute("SELECT * FROM mix_witness_edge WHERE id=?", (edge_id,)).fetchone()
    return dict(row)


def apply_formal_change(conn, *, cast, new_mix: str, witness: dict[str, str], actor: str,
                        source: str = "alpha", intent_id: int | None = None,
                        expected_mix: str | None = None, reason: str | None = None) -> dict:
    """在调用方事务内落地一次正式改配。返回 {revision_id, edge_id, version}。"""
    new_mix = str(new_mix or "").strip()
    if not new_mix:
        raise ValueError("新配比 new_mix 不能为空")
    witness = coerce_witness(witness)
    if not witness_complete(witness):
        raise MixGuardError(
            "见证旁证为空：改配比必须同事务写新配比并挂见证旁证边"
            "（witness_name 与 witness_ref 必填）；旁证空则正式配比不改"
        )

    fresh = conn.execute("SELECT * FROM cast_batch WHERE id=?", (cast["id"],)).fetchone()
    if fresh is None:
        raise ValueError(f"浇筑记录不存在: {cast.get('cast_no') or cast.get('id')}")
    cast = fresh
    cast_no = cast["cast_no"]
    current_mix = str(cast["mix"])

    # 乐观基准闸：并发双改配时，败路在此出局（BEGIN IMMEDIATE 已把写事务串行化）。
    if expected_mix is not None and str(expected_mix).strip() and str(expected_mix).strip() != current_mix:
        raise MixConflictError(
            f"配比版本冲突：同模具 {cast_no} 的基准配 {expected_mix} 已被另一路改配推进到 "
            f"{current_mix}；双改配至多一路，本路整笔回滚"
        )

    existing = conn.execute(
        "SELECT * FROM cast_mix_revision WHERE cast_no=? ORDER BY version DESC, id DESC",
        (cast_no,),
    ).fetchall()
    ts = now_iso()
    if not existing:
        # 防御：老数据/绕过建档的直写批次，补一张原配基线票并立即归档（旧配只读留痕）。
        conn.execute(
            "INSERT INTO cast_mix_revision(cast_id, cast_no, version, mix, base_mix, source,"
            " status, witness_edge_id, intent_id, reason, actor, created_at, promoted_at)"
            " VALUES (?,?,1,?,NULL,'backfill-baseline','archived',NULL,NULL,?,?,?,?)",
            (cast["id"], cast_no, current_mix, "历史原配补登归档", actor or "system", ts, ts),
        )
        max_version = 1
    else:
        max_version = max(int(r["version"]) for r in existing)
        # 旧活跃票降只读归档（历史改读旁证集合时按版本/状态取）。
        conn.execute(
            "UPDATE cast_mix_revision SET status='archived' WHERE cast_no=? AND status='active'",
            (cast_no,),
        )

    new_version = max_version + 1
    rev_cur = conn.execute(
        "INSERT INTO cast_mix_revision(cast_id, cast_no, version, mix, base_mix, source,"
        " status, witness_edge_id, intent_id, reason, actor, created_at, promoted_at)"
        " VALUES (?,?,?,?,?,?,'active',NULL,?,?,?,?,?)",
        (cast["id"], cast_no, new_version, new_mix, current_mix, source, intent_id,
         reason or f"{source} 改配", actor or "system", ts, ts),
    )
    revision_id = int(rev_cur.lastrowid)

    # 同事务挂见证旁证边（这一步失败 -> 外层 rollback，新配比/修订票全部回滚）。
    edge = _insert_witness_edge(
        conn, cast=cast, revision_id=revision_id, intent_id=intent_id,
        new_mix=new_mix, witness=witness, actor=actor or "system",
    )
    conn.execute("UPDATE cast_mix_revision SET witness_edge_id=? WHERE id=?",
                (edge["id"], revision_id))
    conn.execute(
        "UPDATE cast_batch SET mix=?, mix_version=?, updated_at=? WHERE id=?",
        (new_mix, new_version, ts, cast["id"]),
    )
    return {"revision_id": revision_id, "edge_id": edge["id"], "version": new_version,
            "base_mix": current_mix, "new_mix": new_mix}


# ---------------------------------------------------------------------------
# 单层门闩：浇筑批次的旁证链状态（casts_svc 详情/列表、demolds、cure_gate 共用）
# ---------------------------------------------------------------------------

def cast_guard(conn, cast) -> dict[str, Any]:
    cast = dict(cast)
    cast_no = cast.get("cast_no")
    live_mix = str(cast.get("mix") or "")
    active = get_active_revision(conn, cast_no) if cast_no else None
    reasons: list[str] = []
    edge = None
    if active is not None and active["witness_edge_id"]:
        edge = conn.execute(
            "SELECT * FROM mix_witness_edge WHERE id=?", (active["witness_edge_id"],)
        ).fetchone()

    ok = True
    formal_mix = active["mix"] if active else None
    if active is None:
        ok = False
        reasons.append(f"模具 {cast_no} 没有正式配比修订票，活配 {live_mix} 不在旁证集合内")
    else:
        if live_mix != str(active["mix"]):
            ok = False
            reasons.append(
                f"活配比漂移：cast_batch.mix={live_mix} 与活跃修订票 v{active['version']}"
                f"({active['mix']}) 不一致——疑似只改活配比字段、漏挂见证旁证边"
            )
        if active["source"] not in MIX_BASELINE_SOURCES:
            if edge is None or edge["status"] != "valid":
                ok = False
                reasons.append(
                    f"改配票 v{active['version']}({active['mix']}) 未挂有效见证旁证边，"
                    "新配比不得进正式、不得落拆模号"
                )
            elif edge["mix"] != active["mix"] or edge["cast_no"] != cast_no:
                ok = False
                reasons.append("旁证边与修订票/浇筑批次跨表对不上（cast_no/mix 不一致）")

    return {
        "ok": ok,
        "cast_no": cast_no,
        "cast_id": cast.get("id"),
        "live_mix": live_mix,
        "formal_mix": formal_mix,
        "revision_id": active["id"] if active else None,
        "version": active["version"] if active else None,
        "source": active["source"] if active else None,
        "edge_id": edge["id"] if edge else None,
        "witnessed": bool(edge is not None and edge["status"] == "valid"),
        "reasons": reasons,
    }


def preflight_cast(cast_no: Any) -> dict[str, Any]:
    """只读预检：不抛异常，返回门闩结论（demolds 页面预检口用）。"""
    with connect() as conn:
        cast = resolve_cast(conn, cast_no)
        if cast is None:
            return {"ok": False, "cast_no": str(cast_no), "reasons": [
                f"拆模编号关联的浇筑记录 {cast_no} 不存在，旁证集合无从读取"]}
        return cast_guard(conn, cast)


def ensure_demold_allowed(cast_no: Any) -> dict[str, Any]:
    """demolds_svc 写口调用：旁证链不齐直接拒绝（假绿不得落号）。"""
    with connect() as conn:
        cast = resolve_cast(conn, cast_no)
        if cast is None:
            raise MixGuardError(
                f"拆模编号拒绝落号：关联浇筑记录 {cast_no} 不存在，旁证集合无从读取"
            )
        guard = cast_guard(conn, cast)
        if not guard["ok"]:
            raise MixGuardError(
                "拆模编号拒绝落号（见证旁证门闩）：" + "；".join(guard["reasons"])
            )
        return {
            "guard": guard,
            "mix_snapshot": guard["formal_mix"] or guard["live_mix"],
            "mix_revision_id": guard["revision_id"],
        }


# ---------------------------------------------------------------------------
# 列表行装饰：让浇筑列表 / 拆模历史 / 标养入池各自显示诚实徽标
# （无旁证新配永远得不到绿色“新配”徽）
# ---------------------------------------------------------------------------

def decorate_casts(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    with connect() as conn:
        for row in rows:
            d = dict(row)
            cast = conn.execute("SELECT * FROM cast_batch WHERE id=?", (d.get("id"),)).fetchone()
            guard = cast_guard(conn, cast) if cast is not None else {
                "ok": False, "formal_mix": None, "witnessed": False,
                "reasons": ["浇筑记录读取失败"]}
            d["mix_verified"] = bool(guard["ok"])
            if guard["ok"] and guard["witnessed"]:
                d["mix_badge"] = f"新配已旁证·{guard['formal_mix']}"
            elif guard["ok"]:
                d["mix_badge"] = f"建档基线配·{guard['formal_mix']}"
            else:
                d["mix_badge"] = "无旁证新配·禁落号"
            d["mix_guard_reasons"] = "；".join(guard["reasons"])
            out.append(d)
    return out


def decorate_demolds(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    with connect() as conn:
        for row in rows:
            d = dict(row)
            cast = resolve_cast(conn, d.get("cast_no"))
            guard = cast_guard(conn, cast) if cast is not None else {
                "ok": False, "formal_mix": None, "reasons": [
                    f"拆模 {d.get('demold_no')} 引用的 {d.get('cast_no')} 无浇筑记录"]}
            d["mix_verified"] = bool(guard["ok"])
            snapshot = d.get("mix_snapshot") or guard.get("formal_mix") or ""
            if guard["ok"]:
                d["mix_badge"] = f"拆模读旁证集合·{snapshot}" if snapshot else "拆模链齐"
            else:
                d["mix_badge"] = "无旁证链·拒落号"
            d["mix_guard_reasons"] = "；".join(guard["reasons"])
            out.append(d)
    return out


def pool_chain_badge(demold_no: Any) -> dict[str, Any]:
    """标养入池 -> 拆模编号 -> 浇筑 -> 旁证集合 的跨表链徽标。"""
    with connect() as conn:
        demold = conn.execute(
            "SELECT * FROM demold_mark WHERE demold_no=? ORDER BY id DESC LIMIT 1",
            (demold_no,),
        ).fetchone()
        if demold is None:
            return {"ok": False, "mix_badge": "链断·无拆模编号", "mix_verified": False,
                    "mix": None, "reasons": [f"池记录引用的拆模编号 {demold_no} 不存在"]}
        cast = resolve_cast(conn, demold["cast_no"])
        if cast is None:
            return {"ok": False, "mix_badge": f"链断·拆模{demold_no}无浇筑", "mix_verified": False,
                    "mix": demold["mix_snapshot"], "reasons": [
                        f"拆模 {demold_no} 引用浇筑 {demold['cast_no']} 不存在"]}
        guard = cast_guard(conn, cast)
        mix = demold["mix_snapshot"] or guard.get("formal_mix")
        if guard["ok"]:
            badge = f"新配已旁证·{mix}" if guard["witnessed"] else f"基线配·{mix}"
        else:
            badge = "无假新配徽·旁证缺失"
        return {"ok": bool(guard["ok"]), "mix_badge": badge, "mix_verified": bool(guard["ok"]),
                "mix": mix, "reasons": guard["reasons"]}


def decorate_pools(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    for row in rows:
        d = dict(row)
        chain = pool_chain_badge(d.get("demold_no"))
        d["mix_badge"] = chain["mix_badge"]
        d["mix_verified"] = chain["mix_verified"]
        d["mix_snapshot"] = chain["mix"]
        d["mix_guard_reasons"] = "；".join(chain["reasons"])
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# cure_gate 联读门闩：全量扫描三层假绿
# ---------------------------------------------------------------------------

def guard_report() -> dict[str, Any]:
    with connect() as conn:
        casts = conn.execute("SELECT * FROM cast_batch ORDER BY id").fetchall()
        findings: list[dict[str, Any]] = []
        for cast in casts:
            guard = cast_guard(conn, cast)
            if not guard["ok"]:
                findings.append({
                    "kind": "活配旁证缺失/漂移", "layer": "casts_svc", "severity": "hard",
                    "cast_no": cast["cast_no"], "mix": guard["live_mix"],
                    "detail": "；".join(guard["reasons"]),
                })
        for demold in conn.execute("SELECT * FROM demold_mark ORDER BY id").fetchall():
            cast = resolve_cast(conn, demold["cast_no"])
            if cast is None:
                findings.append({
                    "kind": "拆模引用缺浇筑", "layer": "demolds_svc", "severity": "warn",
                    "cast_no": demold["cast_no"], "demold_no": demold["demold_no"],
                    "detail": f"拆模 {demold['demold_no']} 引用 {demold['cast_no']}，跨表联查无浇筑记录",
                })
                continue
            guard = cast_guard(conn, cast)
            if not guard["ok"]:
                findings.append({
                    "kind": "拆模历史旁证不齐", "layer": "demolds_svc", "severity": "hard",
                    "cast_no": demold["cast_no"], "demold_no": demold["demold_no"],
                    "mix": demold["mix_snapshot"] or guard["live_mix"],
                    "detail": f"拆模 {demold['demold_no']} 历史链：" + "；".join(guard["reasons"]),
                })
        report = reconcile(conn=conn)
        for mismatch in report["mismatches"]:
            findings.append({
                "kind": "账实对账不平", "layer": "mix_witness", "severity": "hard",
                "cast_no": mismatch.get("cast_no"), "detail": mismatch.get("detail") or str(mismatch),
            })
        hard = [f for f in findings if f["severity"] == "hard"]
        return {
            "ok": not hard,
            "total_casts": len(casts),
            "hard_count": len(hard),
            "findings": findings,
            "reconcile": report,
            "summary_zh": ("配比旁证链齐套" if not hard else f"发现 {len(hard)} 条配比旁证硬阻断（假绿不得放行）"),
        }


# ---------------------------------------------------------------------------
# 跨表联查 · 双写账实对账
# ---------------------------------------------------------------------------

def reconcile(conn=None) -> dict[str, Any]:
    own = conn is None
    c = conn or connect()
    mismatches: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        counts = {
            "casts": c.execute("SELECT COUNT(*) AS n FROM cast_batch").fetchone()["n"],
            "revisions": c.execute("SELECT COUNT(*) AS n FROM cast_mix_revision").fetchone()["n"],
            "edges": c.execute("SELECT COUNT(*) AS n FROM mix_witness_edge").fetchone()["n"],
            "intents": c.execute("SELECT COUNT(*) AS n FROM mix_change_intent").fetchone()["n"],
            "shadow_tickets": c.execute("SELECT COUNT(*) AS n FROM mix_shadow_ticket").fetchone()["n"],
            "rejections": c.execute("SELECT COUNT(*) AS n FROM mix_change_reject").fetchone()["n"],
        }

        # R1 每条旁证边必须挂得到修订票，且 cast_no/mix 跨表一致。
        for edge in c.execute("SELECT * FROM mix_witness_edge").fetchall():
            rev = None
            if edge["revision_id"]:
                rev = c.execute("SELECT * FROM cast_mix_revision WHERE id=?",
                                (edge["revision_id"],)).fetchone()
            if rev is None:
                mismatches.append({"code": "edge_without_revision", "cast_no": edge["cast_no"],
                                   "detail": f"旁证边 {edge['edge_no']} 挂不到配比修订票"})
            elif rev["cast_no"] != edge["cast_no"] or rev["mix"] != edge["mix"]:
                mismatches.append({"code": "edge_revision_cross_mismatch", "cast_no": edge["cast_no"],
                                   "detail": f"边 {edge['edge_no']}({edge['mix']}) 与票 v{rev['version']}({rev['mix']}) 跨表不一致"})

        # R2 非基线 active 改配票必须有 valid 边且同配。
        for rev in c.execute("SELECT * FROM cast_mix_revision WHERE status='active'").fetchall():
            if rev["source"] in MIX_BASELINE_SOURCES:
                continue
            edge = c.execute("SELECT * FROM mix_witness_edge WHERE id=?",
                             (rev["witness_edge_id"],)).fetchone() if rev["witness_edge_id"] else None
            if edge is None or edge["status"] != "valid":
                mismatches.append({"code": "active_revision_without_witness", "cast_no": rev["cast_no"],
                                   "detail": f"活跃改配票 v{rev['version']} {rev['mix']} 没有有效旁证边"})
            elif edge["mix"] != rev["mix"] or edge["cast_no"] != rev["cast_no"]:
                mismatches.append({"code": "active_revision_edge_mismatch", "cast_no": rev["cast_no"],
                                   "detail": f"活跃票 {rev['mix']} 与其边 {edge['mix']} 不一致"})

        # R3 活配比必须等于该模具 active 票（抓“只改活字段”的漂移）。
        for cast in c.execute("SELECT * FROM cast_batch").fetchall():
            active = get_active_revision(c, cast["cast_no"])
            if active is None:
                mismatches.append({"code": "cast_without_active_revision", "cast_no": cast["cast_no"],
                                   "detail": f"浇筑 {cast['cast_no']} 无 active 配比票"})
            elif str(cast["mix"]) != str(active["mix"]):
                mismatches.append({"code": "live_mix_drift", "cast_no": cast["cast_no"],
                                   "detail": f"活配 {cast['mix']} ≠ 活跃票 {active['mix']}"})

        # R4 乙路径意图与双轨影子票的双写/升正/作废账实。
        for intent in c.execute("SELECT * FROM mix_change_intent ORDER BY id").fetchall():
            tickets = [dict(t) for t in c.execute(
                "SELECT * FROM mix_shadow_ticket WHERE intent_id=? ORDER BY track", (intent["id"],)).fetchall()]
            tracks = {t["track"] for t in tickets}
            hash0 = tickets[0]["payload_hash"] if tickets else None
            if intent["status"] == "pending":
                if len(tickets) != 2 or tracks != {"book", "reality"}:
                    mismatches.append({"code": "shadow_dual_write_broken", "cast_no": intent["cast_no"],
                                       "detail": f"意图 {intent['intent_no']} 双轨影子票不全: {sorted(tracks)}"})
                if len({t["payload_hash"] for t in tickets}) != 1:
                    mismatches.append({"code": "shadow_tracks_hash_diverge", "cast_no": intent["cast_no"],
                                       "detail": f"意图 {intent['intent_no']} 两轨影子票内容指纹不一致"})
                rev_n = c.execute("SELECT COUNT(*) AS n FROM cast_mix_revision WHERE intent_id=?",
                                  (intent["id"],)).fetchone()["n"]
                edge_n = c.execute("SELECT COUNT(*) AS n FROM mix_witness_edge WHERE intent_id=?",
                                   (intent["id"],)).fetchone()["n"]
                if rev_n or edge_n:
                    mismatches.append({"code": "pending_intent_touched_formal", "cast_no": intent["cast_no"],
                                       "detail": f"待升正意图 {intent['intent_no']} 却已写正式票/旁证边（必须零改）"})
                cast = resolve_cast(c, intent["cast_no"])
                if cast is not None and str(cast["mix"]) != str(intent["base_mix"]):
                    mismatches.append({"code": "pending_intent_base_drift", "cast_no": intent["cast_no"],
                                       "detail": f"意图 {intent['intent_no']} 基准 {intent['base_mix']} 已被推进为 {cast['mix']}"})
            elif intent["status"] == "promoted":
                rev = c.execute(
                    "SELECT * FROM cast_mix_revision WHERE intent_id=? AND status='active' ORDER BY id DESC LIMIT 1",
                    (intent["id"],)).fetchone()
                if rev is None:
                    mismatches.append({"code": "promoted_without_revision", "cast_no": intent["cast_no"],
                                       "detail": f"已升正意图 {intent['intent_no']} 无活跃正式票"})
                else:
                    edge = c.execute("SELECT * FROM mix_witness_edge WHERE revision_id=?",
                                     (rev["id"],)).fetchone()
                    if edge is None:
                        mismatches.append({"code": "promoted_without_edge", "cast_no": intent["cast_no"],
                                           "detail": f"已升正意图 {intent['intent_no']} 的正式票无旁证边"})
                if any(t["status"] != "promoted" for t in tickets):
                    mismatches.append({"code": "promoted_tickets_not_marked", "cast_no": intent["cast_no"],
                                       "detail": f"已升正意图 {intent['intent_no']} 存在未转 promoted 的影子票"})
            elif intent["status"] == "rejected":
                if any(t["status"] != "void" for t in tickets):
                    mismatches.append({"code": "rejected_tickets_not_void", "cast_no": intent["cast_no"],
                                       "detail": f"已驳回意图 {intent['intent_no']} 影子票未全部 void"})

        # R5 拆模历史快照若挂了修订票，必须能联到同配票。
        for demold in c.execute("SELECT * FROM demold_mark WHERE mix_revision_id IS NOT NULL").fetchall():
            rev = c.execute("SELECT * FROM cast_mix_revision WHERE id=?",
                            (demold["mix_revision_id"],)).fetchone()
            if rev is None:
                mismatches.append({"code": "demold_snapshot_revision_missing", "cast_no": demold["cast_no"],
                                   "detail": f"拆模 {demold['demold_no']} 快照票 {demold['mix_revision_id']} 不存在"})
            elif demold["mix_snapshot"] and str(demold["mix_snapshot"]) != str(rev["mix"]):
                mismatches.append({"code": "demold_snapshot_mix_mismatch", "cast_no": demold["cast_no"],
                                   "detail": f"拆模 {demold['demold_no']} 快照配 {demold['mix_snapshot']} 与票 {rev['mix']} 不符"})

        return {"ok": not mismatches, "mismatches": mismatches, "warnings": warnings, "counts": counts}
    finally:
        if own:
            c.close()
