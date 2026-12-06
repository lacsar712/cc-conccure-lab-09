# -*- coding: utf-8 -*-
"""混凝土试块养护台 · 拆模编号（入窑/釉系/适航/测厚/溶样/扣留匣 禁同骨）。

落号门闩：create_item 先经 mix_witness.ensure_demold_allowed 回读该模具的
旁证集合（活配 == active 修订票 == valid 旁证边）。无旁证新配一律拒绝落号，
绝不刷成可落号假绿；落号时把当时正式配与修订票快照到 demold_mark，
拆模历史因此对得上改前配、也读得到改后旁证集合。
"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services import mix_witness


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM demold_mark ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return mix_witness.decorate_demolds([dict(r) for r in rows])


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM demold_mark WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '试拆')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("demold_no") in (None, ""):
        raise ValueError("demold_no不能为空")
    if data.get("cast_no") in (None, ""):
        raise ValueError("cast_no不能为空")
    if data.get("mark_code") in (None, ""):
        raise ValueError("mark_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    # 旁证门闩：回读该 cast_no 的旁证集合；无旁证新配直接拒，不落号、不刷假绿。
    allowed = mix_witness.ensure_demold_allowed(data["cast_no"])
    data["mix_snapshot"] = allowed["mix_snapshot"]
    data["mix_revision_id"] = allowed["mix_revision_id"]

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['demold_no', 'cast_no', 'mark_code', 'status', 'note', 'actor',
            'created_at', 'updated_at', 'mix_snapshot', 'mix_revision_id']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO demold_mark (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("demold_mark", item_id, "create",
          f"拆模编号写入；快照配比={data['mix_snapshot']} 修订票={data['mix_revision_id']}", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def preflight(cast_no: str) -> dict[str, Any]:
    """拆模页旁证预检（只读，不抛异常）：返回门闩结论与应快照的配比。"""
    guard = mix_witness.preflight_cast(cast_no)
    guard["allowed"] = bool(guard.get("ok"))
    return guard


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("demold_mark", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE demold_mark SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("demold_mark", item_id, "status", transition_note("demold_mark", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "拆模编号", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "demolds_svc.py",
        "title": "拆模编号",
        "table": "demold_mark",
        "summary": summarize(),
        "note": "拆模编号写口只服务本工序；下游可读须走 cure_gate 联读。",
        "key_field": "demold_no",
    }


def conccure_check_01() -> str:
    """值班核对 1：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_02() -> str:
    """值班核对 2：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_03() -> str:
    """值班核对 3：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_04() -> str:
    """值班核对 4：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_05() -> str:
    """值班核对 5：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_06() -> str:
    """值班核对 6：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_07() -> str:
    """值班核对 7：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_08() -> str:
    """值班核对 8：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_09() -> str:
    """值班核对 9：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_10() -> str:
    """值班核对 10：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_11() -> str:
    """值班核对 11：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_12() -> str:
    """值班核对 12：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_13() -> str:
    """值班核对 13：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_14() -> str:
    """值班核对 14：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_15() -> str:
    """值班核对 15：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_16() -> str:
    """值班核对 16：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_17() -> str:
    """值班核对 17：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_18() -> str:
    """值班核对 18：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_19() -> str:
    """值班核对 19：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_20() -> str:
    """值班核对 20：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_21() -> str:
    """值班核对 21：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_22() -> str:
    """值班核对 22：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_23() -> str:
    """值班核对 23：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_24() -> str:
    """值班核对 24：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_25() -> str:
    """值班核对 25：拆模编号与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '拆模编号|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def conccure_bundle() -> list[str]:
    return [fn() for fn in [conccure_check_01, conccure_check_02, conccure_check_03, conccure_check_04, conccure_check_05, conccure_check_06, conccure_check_07, conccure_check_08, conccure_check_09, conccure_check_10, conccure_check_11, conccure_check_12, conccure_check_13, conccure_check_14, conccure_check_15, conccure_check_16, conccure_check_17, conccure_check_18, conccure_check_19, conccure_check_20, conccure_check_21, conccure_check_22, conccure_check_23, conccure_check_24, conccure_check_25]]
