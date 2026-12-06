# -*- coding: utf-8 -*-
"""乙路径（Beta）：改配意图旁路账册 + 双写两轨影子配比票。

阶段语义（任务书）：
1. submit_intent：改配意图写入 mix_change_intent，并在同一事务双写
   mix_shadow_ticket 的 book（账轨）/ reality（实轨）两张影子配比票，
   两轨同内容、同指纹、票号不同。此时正式 cast_batch.mix 与
   mix_witness_edge 旁证边**零改**。
2. promote_intent：升正。同一 BEGIN IMMEDIATE 事务内复用
   mix_witness.apply_formal_change 落地正式新配 + 旁证边，旧配归档只读，
   两轨影子票转 promoted 并挂 revision_id；此后拆模历史改读旁证集合。
   升正仍缺旁证 -> 拒绝，意图保持 pending（可补证后再升）。
3. reject_intent：意图驳回，两轨影子票 void，正式始终零改。

禁止只改活配比字段：任何阶段都不允许直接 UPDATE cast_batch.mix 而绕过本账册/门闩。
"""
from __future__ import annotations

import uuid
from typing import Any

from db import audit, connect, now_iso, immediate_tx
from services import mix_witness


def _intent_no() -> str:
    return "MIX-INT-" + uuid.uuid4().hex[:10].upper()


def _ticket_no(track: str) -> str:
    prefix = "SHD-BOOK-" if track == "book" else "SHD-REAL-"
    return prefix + uuid.uuid4().hex[:10].upper()


def get_intent(intent_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM mix_change_intent WHERE id=?", (intent_id,)).fetchone()
    return dict(row) if row else None


def list_intents(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM mix_change_intent ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["tickets"] = [dict(t) for t in conn.execute(
                "SELECT * FROM mix_shadow_ticket WHERE intent_id=? ORDER BY track", (r["id"],)).fetchall()]
            items.append(d)
    return items


def list_tickets(intent_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM mix_shadow_ticket WHERE intent_id=? ORDER BY track", (intent_id,)).fetchall()
    return [dict(r) for r in rows]


def submit_intent(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    cast_ref = data.get("cast_id") or data.get("cast_no") or data.get("ref")
    target_mix = str(data.get("target_mix") or data.get("new_mix") or data.get("mix") or "").strip()
    if cast_ref in (None, ""):
        raise ValueError("cast_no/cast_id不能为空")
    if not target_mix:
        raise ValueError("target_mix（意图新配比）不能为空")

    witness = mix_witness.extract_witness(data)

    with immediate_tx() as conn:
        cast = mix_witness.resolve_cast(conn, cast_ref)
        if cast is None:
            raise ValueError(f"浇筑记录不存在: {cast_ref}")
        base_mix = str(data.get("base_mix") or data.get("expected_mix") or cast["mix"]).strip()
        ts = now_iso()
        intent_no = _intent_no()
        cur = conn.execute(
            "INSERT INTO mix_change_intent(intent_no, cast_id, cast_no, base_mix, target_mix,"
            " witness_name, witness_ref, witness_note, reason, status, reject_reason, actor,"
            " created_at, decided_at) VALUES (?,?,?,?,?,?,?,?,?, 'pending', NULL, ?, ?, NULL)",
            (intent_no, cast["id"], cast["cast_no"], base_mix, target_mix,
             witness["witness_name"] or None, witness["witness_ref"] or None,
             witness["witness_note"] or None, str(data.get("reason") or ""),
             actor or "system", ts),
        )
        intent_id = int(cur.lastrowid)
        payload_hash = mix_witness.canonical_hash({
            "cast_no": cast["cast_no"], "base_mix": base_mix, "target_mix": target_mix,
            "witness_name": witness["witness_name"], "witness_ref": witness["witness_ref"],
            "witness_note": witness["witness_note"],
        })
        for track in ("book", "reality"):
            conn.execute(
                "INSERT INTO mix_shadow_ticket(intent_id, track, ticket_no, cast_no, mix,"
                " witness_name, witness_ref, payload_hash, status, revision_id, created_at)"
                " VALUES (?,?,?,?,?,?,?,?, 'shadow', NULL, ?)",
                (intent_id, track, _ticket_no(track), cast["cast_no"], target_mix,
                 witness["witness_name"] or None, witness["witness_ref"] or None,
                 payload_hash, ts),
            )

    audit("mix_change_intent", intent_id, "beta-submit",
          f"乙路径改配意图 {base_mix}->{target_mix}；双轨影子票 book+reality 双写；正式零改", actor)
    return {"intent": get_intent(intent_id), "tickets": list_tickets(intent_id)}


def promote_intent(intent_id: int, actor: str, witness: dict[str, Any] | None = None) -> dict[str, Any]:
    with immediate_tx() as conn:
        intent = conn.execute("SELECT * FROM mix_change_intent WHERE id=?", (intent_id,)).fetchone()
        if intent is None:
            raise ValueError(f"改配意图不存在: {intent_id}")
        if intent["status"] != "pending":
            raise mix_witness.MixGuardError(
                f"意图 {intent['intent_no']} 当前状态为 {intent['status']}，只有 pending 可升正")
        cast = mix_witness.resolve_cast(conn, intent["cast_id"] or intent["cast_no"])
        if cast is None:
            raise ValueError(f"意图关联浇筑记录不存在: {intent['cast_no']}")
        if str(cast["mix"]) != str(intent["base_mix"]):
            raise mix_witness.MixConflictError(
                f"意图 {intent['intent_no']} 基准漂移：意图基于 {intent['base_mix']}，"
                f"当前正式活配为 {cast['mix']}；请重新提交意图（同模具双改配至多一路）"
            )

        if witness is not None:
            w = mix_witness.coerce_witness(witness)
        else:
            w = {
                "witness_name": intent["witness_name"] or "",
                "witness_ref": intent["witness_ref"] or "",
                "witness_note": intent["witness_note"] or "",
            }
        if not mix_witness.witness_complete(w):
            raise mix_witness.MixGuardError(
                "乙路径升正被拒：改配意图必须挂齐见证旁证（witness_name + witness_ref）；"
                "无旁证新配不得升正，意图保持 pending，正式 casts 与旁证边零改"
            )

        change = mix_witness.apply_formal_change(
            conn, cast=cast, new_mix=intent["target_mix"], witness=w, actor=actor or "system",
            source="beta-promote", intent_id=intent_id, expected_mix=intent["base_mix"],
            reason=f"乙路径升正 {intent['intent_no']}：{intent['reason'] or '改配意图'}",
        )
        ts = now_iso()
        conn.execute(
            "UPDATE mix_change_intent SET status='promoted', decided_at=? WHERE id=?",
            (ts, intent_id),
        )
        conn.execute(
            "UPDATE mix_shadow_ticket SET status='promoted', revision_id=? WHERE intent_id=?",
            (change["revision_id"], intent_id),
        )
        cast_id = cast["id"]

    audit("mix_change_intent", intent_id, "beta-promote",
          f"乙路径升正 {intent['intent_no']} -> {intent['target_mix']}；"
          f"正式票 rev={change['revision_id']} 旁证边 edge={change['edge_id']}；旧配归档", actor)

    from services import casts_svc

    return {
        "intent": get_intent(intent_id),
        "tickets": list_tickets(intent_id),
        "change": change,
        "detail": casts_svc.cast_detail(cast_id),
    }


def reject_intent(intent_id: int, actor: str, reason: str = "") -> dict[str, Any]:
    with connect() as conn:
        intent = conn.execute("SELECT * FROM mix_change_intent WHERE id=?", (intent_id,)).fetchone()
        if intent is None:
            raise ValueError(f"改配意图不存在: {intent_id}")
        if intent["status"] != "pending":
            raise mix_witness.MixGuardError(
                f"意图 {intent['intent_no']} 状态为 {intent['status']}，不可驳回")
        conn.execute(
            "UPDATE mix_change_intent SET status='rejected', reject_reason=?, decided_at=? WHERE id=?",
            (reason or "工艺撤单", now_iso(), intent_id),
        )
        conn.execute("UPDATE mix_shadow_ticket SET status='void' WHERE intent_id=?", (intent_id,))
        conn.commit()
    audit("mix_change_intent", intent_id, "beta-reject",
          f"乙路径意图驳回 {intent['intent_no']}：{reason or '工艺撤单'}；影子票 void；正式零改", actor)
    return get_intent(intent_id)
