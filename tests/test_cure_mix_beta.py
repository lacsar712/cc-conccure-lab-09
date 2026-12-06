# -*- coding: utf-8 -*-
"""乙路径（Beta）失败测：改配意图进旁路账册，双写两轨影子配比票。

任务书硬性要求：
- 意图阶段：mix_change_intent + mix_shadow_ticket(book/reality 两轨) 双写；
  正式 cast_batch.mix 与 mix_witness_edge 旁证边零改；
- 失败测乙：demolds 不得把“无旁证新配”刷成可落号假绿；
  casts_svc / demolds_svc / cure_gate 三层各自见红，半修只改 casts 救不齐；
- 升正：同事务写正式新配 + 旁证边，两轨影子票转 promoted，
  旧配降 archived 只读归档；升正后拆模历史改读旁证集合（快照修订票）；
- 升正仍缺旁证 -> 拒绝升正，意图保持 pending。

当前基线没有旁路账册/影子票/旁证门闩，本文件应整体见红。
"""
from __future__ import annotations

import json

import pytest

from services import casts_svc, cure_gate, demolds_svc


def _mw():
    from services import mix_witness

    return mix_witness


def _ledger():
    from services import mix_ledger

    return mix_ledger


def _make_cast(cast_no: str = "CAST-BETA-01", mix: str = "MIX-BETA-BASE") -> dict:
    return casts_svc.create_item(
        {
            "cast_no": cast_no,
            "mix": mix,
            "cubes": 10.0,
            "status": "正式",
            "note": "beta 夹具",
        },
        "dispatcher",
    )


def _corrupt_live_mix(cast_id: int, new_mix: str) -> None:
    """夹具复现事故：绕过写口直接把活配比改成无旁证新配（任务书禁止的只改活字段）。"""
    import db

    with db.connect() as conn:
        conn.execute("UPDATE cast_batch SET mix=?, updated_at=? WHERE id=?",
                      (new_mix, db.now_iso(), cast_id))
        conn.commit()


# ---------------------------------------------------------------------------
# 乙路径意图：旁路账册 + 双轨影子票；正式 casts 与旁证零改
# ---------------------------------------------------------------------------

def test_beta_intent_dual_writes_two_shadow_tracks_without_touching_formal(lab_db):
    mw = _mw()
    ledger = _ledger()
    cast = _make_cast()

    out = ledger.submit_intent(
        {
            "cast_no": cast["cast_no"],
            "target_mix": "MIX-BETA-SHADOW",
            "reason": "工艺员提改配意图，旁证待升正挂边",
            "witness": {"witness_name": "孙见证", "witness_ref": "WIT-BETA-1",
                         "witness_note": "双轨影子票"},
        },
        "dispatcher",
    )
    intent = out["intent"]
    tickets = out["tickets"]

    assert intent["status"] == "pending"
    assert intent["base_mix"] == "MIX-BETA-BASE"
    assert intent["target_mix"] == "MIX-BETA-SHADOW"

    # 双写两轨
    assert len(tickets) == 2
    tracks = {t["track"] for t in tickets}
    assert tracks == {"book", "reality"}
    assert len({t["ticket_no"] for t in tickets}) == 2
    # 两轨账实同源：内容指纹一致
    assert tickets[0]["payload_hash"] == tickets[1]["payload_hash"]
    assert tickets[0]["mix"] == tickets[1]["mix"] == "MIX-BETA-SHADOW"
    assert all(t["status"] == "shadow" for t in tickets)

    # 正式 casts 零改
    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-BETA-BASE"
    # 旁证边零改、正式修订票零改
    assert mw.list_edges(cast_no=cast["cast_no"]) == []
    assert mw.list_revisions(cast_no=cast["cast_no"]) == []


def test_beta_intent_without_witness_is_still_only_shadow(lab_db):
    """无旁证的意图也只能躺在旁路账册，不得渗进正式列。"""
    ledger = _ledger()
    cast = _make_cast(cast_no="CAST-BETA-NOWIT")
    out = ledger.submit_intent(
        {"cast_no": cast["cast_no"], "target_mix": "MIX-SHADOW-NOWIT"},
        "dispatcher",
    )
    assert out["intent"]["status"] == "pending"
    row = next(r for r in casts_svc.list_items() if r["cast_no"] == "CAST-BETA-NOWIT")
    assert row["mix"] == "MIX-BETA-BASE"
    assert row.get("mix_verified") is True  # 正式链仍是有基线的旧配


# ---------------------------------------------------------------------------
# 失败测乙核心：无旁证新配不得被 demolds 刷成可落号假绿；三层同红
# ---------------------------------------------------------------------------

def test_beta_demolds_must_not_paint_unwitnessed_new_mix_green(lab_db):
    mw = _mw()
    cast = _make_cast(cast_no="CAST-BETA-GREEN", mix="MIX-GREEN-BASE")

    # 复现“改了活配比、旁证边没写上”的事故态
    _corrupt_live_mix(cast["id"], "MIX-GREEN-NEW")

    # 层 1：casts_svc 列表/详情必须把该配标为未旁证（不得显示假新配徽）
    row = next(r for r in casts_svc.list_items() if r["cast_no"] == "CAST-BETA-GREEN")
    assert row["mix"] == "MIX-GREEN-NEW"
    assert row["mix_verified"] is False
    assert "无旁证" in str(row.get("mix_badge", "")) or "未旁证" in str(row.get("mix_badge", ""))
    detail = casts_svc.cast_detail(cast["id"])
    assert detail["mix_guard"]["ok"] is False
    assert detail["mix_guard"]["reasons"]

    # 层 2：demolds_svc 不得对无旁证新配落拆模编号（假绿 = 可落号）
    with pytest.raises(Exception) as excinfo:
        demolds_svc.create_item(
            {
                "demold_no": "DEMO-BETA-G1",
                "cast_no": "CAST-BETA-GREEN",
                "mark_code": "MARK-BETA-G1",
                "status": "试拆",
                "note": "试图给无旁证新配落号",
            },
            "dispatcher",
        )
    assert "旁证" in str(excinfo.value)
    assert not any(d["demold_no"] == "DEMO-BETA-G1" for d in demolds_svc.list_items())

    # demolds 预检口同样给出红结论
    pre = demolds_svc.preflight("CAST-BETA-GREEN")
    assert pre["ok"] is False

    # 层 3：cure_gate 联读门闩必须见红，triage 能列出该模具
    board = cure_gate.board()
    assert board["mix_guard"]["ok"] is False
    finding_refs = {f["cast_no"] for f in board["mix_guard"]["findings"]}
    assert "CAST-BETA-GREEN" in finding_refs

    snap = cure_gate.snapshot()
    assert snap["mix_guard"]["ok"] is False
    triage = cure_gate.triage()
    assert any(
        i.get("kind") == "配比旁证" and i.get("ref") == "CAST-BETA-GREEN"
        for i in triage["items"]
    )

    # 对账脚本口径：账实不符必须报出
    report = mw.reconcile()
    assert report["ok"] is False
    assert any("CAST-BETA-GREEN" in json.dumps(m, ensure_ascii=False) for m in report["mismatches"])


def test_beta_half_fix_in_casts_only_still_leaves_demold_red(lab_db, monkeypatch):
    """模拟“半修只改 casts 配比”：即便 casts 层有了守卫，demolds/cure_gate 仍须独立见红。

    做法：把 casts_svc.change_mix 替换成“只改活字段”的旧坏行为，
    而 demolds_svc / cure_gate 仍走自己的旁证门闩 -> 后两层必须继续拒/红。
    这保证三个红不是靠单点救齐。
    """
    cast = _make_cast(cast_no="CAST-BETA-HALF")

    def _half_fix_change(payload, actor):
        # 旧坏写法：只 UPDATE 活配比字段，不写修订票、不挂边
        import db

        with db.connect() as conn:
            conn.execute("UPDATE cast_batch SET mix=? WHERE id=?",
                         (payload["new_mix"], cast["id"]))
            conn.commit()
        return casts_svc.cast_detail(cast["id"])

    monkeypatch.setattr(casts_svc, "change_mix", _half_fix_change)
    casts_svc.change_mix({"cast_no": "CAST-BETA-HALF", "new_mix": "MIX-HALF-NEW"}, "dispatcher")

    # casts 半修后活配确实变了（坏状态被制造出来）
    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-HALF-NEW"

    # demolds 仍红：拒绝落号
    with pytest.raises(Exception, match="旁证"):
        demolds_svc.create_item(
            {"demold_no": "DEMO-HALF-1", "cast_no": "CAST-BETA-HALF",
             "mark_code": "MK-HALF", "status": "试拆"},
            "dispatcher",
        )
    # cure_gate 仍红
    assert cure_gate.board()["mix_guard"]["ok"] is False


# ---------------------------------------------------------------------------
# 乙路径升正：正式 + 旁证同事务落地，历史改读旁证集合，旧配归档只读
# ---------------------------------------------------------------------------

def test_beta_promote_attaches_witness_and_archives_old_mix(lab_db):
    mw = _mw()
    ledger = _ledger()
    cast = _make_cast(cast_no="CAST-BETA-PROMO", mix="MIX-PROMO-BASE")

    submitted = ledger.submit_intent(
        {
            "cast_no": "CAST-BETA-PROMO",
            "target_mix": "MIX-PROMO-NEW",
            "witness": {"witness_name": "周见证", "witness_ref": "WIT-BETA-PROMO",
                        "witness_note": "升正旁证"},
        },
        "dispatcher",
    )
    intent_id = submitted["intent"]["id"]

    promoted = ledger.promote_intent(intent_id, "dispatcher")
    assert promoted["intent"]["status"] == "promoted"

    # 正式 casts 已切新配
    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-PROMO-NEW"

    # 旁证边落地且与修订票互挂
    edges = mw.list_edges(cast_no="CAST-BETA-PROMO")
    assert len(edges) == 1
    assert edges[0]["mix"] == "MIX-PROMO-NEW"
    assert edges[0]["witness_ref"] == "WIT-BETA-PROMO"

    detail = casts_svc.cast_detail(cast["id"])
    active = [r for r in detail["revisions"] if r["status"] == "active"]
    archived = [r for r in detail["revisions"] if r["status"] == "archived"]
    assert len(active) == 1 and active[0]["mix"] == "MIX-PROMO-NEW"
    assert active[0]["source"] == "beta-promote"
    assert any(r["mix"] == "MIX-PROMO-BASE" for r in archived)  # 旧配降只读归档

    # 两轨影子票同步升正
    tickets = ledger.list_tickets(intent_id)
    assert len(tickets) == 2
    assert all(t["status"] == "promoted" for t in tickets)
    assert all(t["revision_id"] == active[0]["id"] for t in tickets)

    # 升正后拆模可按旁证集合落号；拆模历史快照当时正式配（对得上改前/改后）
    demold = demolds_svc.create_item(
        {"demold_no": "DEMO-BETA-PROMO", "cast_no": "CAST-BETA-PROMO",
         "mark_code": "MARK-PROMO", "status": "试拆", "note": "升正后落号"},
        "dispatcher",
    )
    assert demold["mix_snapshot"] == "MIX-PROMO-NEW"
    assert demold["mix_revision_id"] == active[0]["id"]

    # 对账平
    report = mw.reconcile()
    assert report["ok"] is True, report["mismatches"]


def test_beta_promote_without_witness_stays_pending_and_formal_untouched(lab_db):
    mw = _mw()
    ledger = _ledger()
    cast = _make_cast(cast_no="CAST-BETA-NOPROMO")
    submitted = ledger.submit_intent(
        {"cast_no": "CAST-BETA-NOPROMO", "target_mix": "MIX-NO-WIT-PROMO"},
        "dispatcher",
    )
    intent_id = submitted["intent"]["id"]

    with pytest.raises(Exception, match="旁证"):
        ledger.promote_intent(intent_id, "dispatcher")

    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-BETA-BASE"
    assert mw.list_edges(cast_no="CAST-BETA-NOPROMO") == []
    again = ledger.get_intent(intent_id)
    assert again["status"] == "pending"

    # 补旁证后可升正（升正口允许随请求带旁证）
    promoted = ledger.promote_intent(
        intent_id, "dispatcher",
        witness={"witness_name": "补证见证", "witness_ref": "WIT-BETA-LATE"},
    )
    assert promoted["intent"]["status"] == "promoted"
    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-NO-WIT-PROMO"
    assert len(mw.list_edges(cast_no="CAST-BETA-NOPROMO")) == 1


def test_beta_reject_intent_voids_shadow_tickets(lab_db):
    ledger = _ledger()
    cast = _make_cast(cast_no="CAST-BETA-REJ")
    submitted = ledger.submit_intent(
        {"cast_no": "CAST-BETA-REJ", "target_mix": "MIX-REJ"},
        "dispatcher",
    )
    ledger.reject_intent(submitted["intent"]["id"], "dispatcher", "工艺撤单")
    intent = ledger.get_intent(submitted["intent"]["id"])
    assert intent["status"] == "rejected"
    assert "撤单" in intent["reject_reason"]
    assert all(t["status"] == "void" for t in ledger.list_tickets(submitted["intent"]["id"]))
    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-BETA-BASE"
