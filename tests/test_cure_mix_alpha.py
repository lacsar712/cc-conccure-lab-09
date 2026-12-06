# -*- coding: utf-8 -*-
"""甲路径（Alpha）失败测：改配比写口必须同事务写新配比并挂见证旁证边。

验收点（任务书）：
- 旁证未挂 / 旁证空 -> 新配比不进正式，正式配比不动；
- 拒因落在浇筑详情（cast_detail.rejections）；
- 旁证边表为空，无新配比修订票；
- 旁证完整 -> 同一事务内 cast_batch.mix + cast_mix_revision + mix_witness_edge 齐写；
- 中途断旁证（写边失败）整笔回滚；
- 对账账实一致。

当前基线（conccure-09 快照）没有改配比写口与旁证边表，本文件应整体见红。
"""
from __future__ import annotations

import pytest

from services import casts_svc


def _mix_witness():
    from services import mix_witness

    return mix_witness


def _make_cast(cast_no: str = "CAST-ALPHA-01", mix: str = "MIX-ALPHA-BASE") -> dict:
    return casts_svc.create_item(
        {
            "cast_no": cast_no,
            "mix": mix,
            "cubes": 12.0,
            "status": "正式",
            "note": "alpha 夹具：改配漏旁证复现",
        },
        "dispatcher",
    )


def _good_witness(name: str = "赵见证", ref: str = "WIT-ALPHA-0001") -> dict:
    return {"witness_name": name, "witness_ref": ref, "witness_note": "浇筑现场旁站记录"}


# ---------------------------------------------------------------------------
# 失败测甲：新配比在而旁证空 —— 必须拒，且正式不动、边空、拒因入详情
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "witness_payload",
    [
        None,
        {},
        {"witness": None},
        {"witness": {}},
        {"witness": {"witness_name": "", "witness_ref": "WIT-X"}},
        {"witness": {"witness_name": "钱见证", "witness_ref": ""}},
        {"witness": {"witness_name": "钱见证"}},
        {"witness": {"witness_ref": "WIT-X"}},
    ],
)
def test_alpha_empty_witness_rejects_and_formal_unchanged(lab_db, witness_payload):
    mw = _mix_witness()
    cast = _make_cast()
    payload = {"cast_no": cast["cast_no"], "new_mix": "MIX-ALPHA-NEW"}
    if witness_payload is not None:
        payload.update(witness_payload)

    with pytest.raises(Exception) as excinfo:
        casts_svc.change_mix(payload, "dispatcher")
    reason = str(excinfo.value)
    assert "旁证" in reason, f"拒因必须点明旁证缺失，实际：{reason}"

    # 正式配比不动
    after = casts_svc.get_item(cast["id"])
    assert after["mix"] == "MIX-ALPHA-BASE"
    assert after["cast_no"] == "CAST-ALPHA-01"

    # 旁证边空（跨表联查）
    edges = mw.list_edges(cast_no=cast["cast_no"])
    assert edges == [], f"旁证空时不得产生边，实际 {edges}"

    # 没有任何指向新配比的正式修订票
    revisions = mw.list_revisions(cast_no=cast["cast_no"])
    assert all(r["mix"] != "MIX-ALPHA-NEW" for r in revisions)

    # 拒因在浇筑详情
    detail = casts_svc.cast_detail(cast["id"])
    assert detail["rejections"], "拒因必须写入并可在浇筑详情读到"
    assert any("旁证" in str(r.get("reason", "")) for r in detail["rejections"])
    assert detail["item"]["mix"] == "MIX-ALPHA-BASE"
    assert detail["mix_guard"]["ok"] is True  # 未被污染的原配比链仍然齐


def test_alpha_rejection_persists_reason_with_attempted_mix(lab_db):
    cast = _make_cast(cast_no="CAST-ALPHA-RJ")
    with pytest.raises(Exception):
        casts_svc.change_mix(
            {"cast_id": cast["id"], "new_mix": "MIX-BAD", "witness": {"witness_name": "   "}},
            "dispatcher",
        )
    detail = casts_svc.cast_detail(cast["id"])
    latest = detail["rejections"][0]
    assert latest["attempted_mix"] == "MIX-BAD"
    assert latest["actor"] == "dispatcher"


# ---------------------------------------------------------------------------
# 甲路径正常路：同事务三写齐（活配比 + 修订票 + 旁证边）
# ---------------------------------------------------------------------------

def test_alpha_good_change_writes_mix_revision_and_edge_together(lab_db):
    mw = _mix_witness()
    cast = _make_cast()
    result = casts_svc.change_mix(
        {
            "cast_no": cast["cast_no"],
            "new_mix": "MIX-ALPHA-2",
            "expected_mix": "MIX-ALPHA-BASE",
            "witness": _good_witness(),
            "reason": "工艺员调整活配比，见证人旁证",
        },
        "dispatcher",
    )

    # 返回即浇筑详情
    assert result["item"]["mix"] == "MIX-ALPHA-2"
    assert result["item"]["mix_version"] == 2

    detail = casts_svc.cast_detail(cast["id"])
    assert detail["item"]["mix"] == "MIX-ALPHA-2"
    active = [r for r in detail["revisions"] if r["status"] == "active"]
    assert len(active) == 1
    assert active[0]["mix"] == "MIX-ALPHA-2"
    assert active[0]["source"] == "alpha"

    # 旁证边与修订票互挂，且所证配比一致
    edges = detail["witnesses"]
    assert len(edges) == 1
    edge = edges[0]
    assert edge["mix"] == "MIX-ALPHA-2"
    assert edge["witness_name"] == "赵见证"
    assert edge["witness_ref"] == "WIT-ALPHA-0001"
    assert edge["status"] == "valid"
    assert edge["revision_id"] == active[0]["id"]
    assert active[0]["witness_edge_id"] == edge["id"]

    # 旧配降只读归档
    archived = [r for r in detail["revisions"] if r["status"] == "archived"]
    assert any(r["mix"] == "MIX-ALPHA-BASE" for r in archived)

    # 跨表账实对账平
    report = mw.reconcile()
    assert report["ok"] is True, report["mismatches"]


def test_alpha_second_change_appends_history_not_overwrite(lab_db):
    cast = _make_cast(cast_no="CAST-ALPHA-2CHG")
    casts_svc.change_mix(
        {"cast_no": cast["cast_no"], "new_mix": "MIX-A2", "witness": _good_witness("甲", "W-A2-1")},
        "dispatcher",
    )
    casts_svc.change_mix(
        {"cast_no": cast["cast_no"], "new_mix": "MIX-A3", "expected_mix": "MIX-A2",
         "witness": _good_witness("乙", "W-A2-2")},
        "dispatcher",
    )
    detail = casts_svc.cast_detail(cast["id"])
    assert detail["item"]["mix"] == "MIX-A3"
    assert len([e for e in detail["witnesses"] if e["status"] == "valid"]) == 2
    mixes = [r["mix"] for r in detail["revisions"]]
    assert mixes[0] == "MIX-A3"  # 最新在前
    assert set(mixes) == {"MIX-ALPHA-BASE", "MIX-A2", "MIX-A3"}
    report = _mix_witness().reconcile()
    assert report["ok"] is True, report["mismatches"]


# ---------------------------------------------------------------------------
# 事务原子性：写旁证边途中失败 -> 新配比与修订票一并回滚（断旁证整笔回滚）
# ---------------------------------------------------------------------------

def test_alpha_broken_witness_edge_rolls_back_whole_change(lab_db, monkeypatch):
    mw = _mix_witness()
    cast = _make_cast(cast_no="CAST-ALPHA-ROLLBACK")

    def _boom(conn, *args, **kwargs):
        raise RuntimeError("simulated witness-edge write failure")

    # 核心事务里“写边”这一步炸掉，模拟旁证边落库中断
    monkeypatch.setattr(mw, "_insert_witness_edge", _boom)

    with pytest.raises(RuntimeError, match="witness-edge"):
        casts_svc.change_mix(
            {"cast_no": cast["cast_no"], "new_mix": "MIX-ROLLBACK", "witness": _good_witness()},
            "dispatcher",
        )

    assert casts_svc.get_item(cast["id"])["mix"] == "MIX-ALPHA-BASE"
    assert mw.list_edges(cast_no=cast["cast_no"]) == []
    assert all(r["mix"] != "MIX-ROLLBACK" for r in mw.list_revisions(cast_no=cast["cast_no"]))


def test_alpha_unknown_cast_rejected(lab_db):
    with pytest.raises(Exception, match="不存在|未找到|not found"):
        casts_svc.change_mix(
            {"cast_no": "CAST-NOT-EXIST", "new_mix": "MIX-X", "witness": _good_witness()},
            "dispatcher",
        )
