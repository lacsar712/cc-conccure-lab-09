# -*- coding: utf-8 -*-
"""争用失败测（Race）：同模具（同 cast_no）双改配并发，双改配至多一路。

覆盖两层：
1. 服务层线程并发直调 casts_svc.change_mix（Barrier 齐发）；
2. 全栈 http_core.handle 层并发双请求（带 dispatcher 令牌），
   对应 scripts/witness_concurrent_dual.py 的真实 HTTP 双请求。

不变量：
- 恰好一路成功，另一路被乐观并发/行锁判为冲突（不得两路都落正式）；
- 终态唯一 active 修订票、唯一 valid 旁证边，且边所证配比 == 正式活配；
- 跨表对账 ok，无孤儿边、无重复活跃票。

当前基线无 change_mix 写口，本文件应见红。
"""
from __future__ import annotations

import json
import threading

import pytest

from services import casts_svc


def _make_race_cast(cast_no: str = "CAST-RACE-01") -> dict:
    return casts_svc.create_item(
        {
            "cast_no": cast_no,
            "mix": "MIX-RACE-BASE",
            "cubes": 8.0,
            "status": "正式",
            "note": "race fixture 同模具双改配",
        },
        "dispatcher",
    )


def _run_dual_service(cast_no: str, mix_a: str = "MIX-RACE-A", mix_b: str = "MIX-RACE-B"):
    """齐发两路改配，返回结果列表 [(tag, outcome, payload)]。"""
    barrier = threading.Barrier(2)
    results: list[tuple] = []

    def worker(tag: str, target: str, ref: str):
        barrier.wait()  # 尽量同一时刻进入写口
        try:
            detail = casts_svc.change_mix(
                {
                    "cast_no": cast_no,
                    "new_mix": target,
                    "expected_mix": "MIX-RACE-BASE",
                    "witness": {"witness_name": f"见证-{tag}", "witness_ref": ref},
                },
                "dispatcher",
            )
            results.append((tag, "ok", detail["item"]["mix"]))
        except Exception as exc:  # 冲突路必须以异常出局
            results.append((tag, "err", f"{type(exc).__name__}: {exc}"))

    t1 = threading.Thread(target=worker, args=("A", mix_a, "WIT-RACE-A"))
    t2 = threading.Thread(target=worker, args=("B", mix_b, "WIT-RACE-B"))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert not t1.is_alive() and not t2.is_alive(), "并发线程超时未结束"
    return results


def test_race_same_mold_two_changes_at_most_one_formal_path(lab_db):
    from services import mix_witness

    cast = _make_race_cast()
    results = _run_dual_service(cast["cast_no"])

    oks = [r for r in results if r[1] == "ok"]
    errs = [r for r in results if r[1] == "err"]
    assert len(results) == 2, results
    assert len(oks) == 1, f"双改配必须至多一路成功，结果={results}"
    assert len(errs) == 1, f"败路必须显式冲突，结果={results}"
    assert "冲突" in errs[0][2] or "conflict" in errs[0][2].lower() or "版本" in errs[0][2], results

    winner_mix = oks[0][2]
    detail = casts_svc.cast_detail(cast["id"])
    assert detail["item"]["mix"] == winner_mix in {"MIX-RACE-A", "MIX-RACE-B"}

    active = [r for r in detail["revisions"] if r["status"] == "active"]
    assert len(active) == 1, f"只能有一张活跃正式票：{detail['revisions']}"
    valid_edges = [e for e in detail["witnesses"] if e["status"] == "valid"]
    assert len(valid_edges) == 1, f"只能有一条有效旁证边：{detail['witnesses']}"
    assert valid_edges[0]["mix"] == winner_mix
    assert valid_edges[0]["revision_id"] == active[0]["id"]

    # 败路的旁证不得留下孤儿边/影子修订
    all_edges = mix_witness.list_edges(cast_no=cast["cast_no"])
    assert len(all_edges) == 1
    report = mix_witness.reconcile()
    assert report["ok"] is True, report["mismatches"]


def test_race_http_dual_requests_via_handler(lab_db, dispatcher_token):
    """全栈双请求：HTTP 处理器层同样保证一路 200、一路 409。"""
    from http_core import handle

    cast = _make_race_cast(cast_no="CAST-RACE-HTTP")
    headers = {"X-Conccure-Token": dispatcher_token}
    barrier = threading.Barrier(2)
    statuses: dict[str, int] = {}
    bodies: dict[str, dict] = {}

    def call(tag: str, target: str, ref: str):
        barrier.wait()
        st, body, _ct, _setc, _delc, _redir = handle(
            "POST",
            "/api/casts/mix-change",
            {
                "cast_no": "CAST-RACE-HTTP",
                "new_mix": target,
                "expected_mix": "MIX-RACE-BASE",
                "witness": {"witness_name": f"HTTP见证-{tag}", "witness_ref": ref},
            },
            {},
            headers,
        )
        statuses[tag] = st
        bodies[tag] = json.loads(body.decode("utf-8") or "{}")

    t1 = threading.Thread(target=call, args=("A", "MIX-HTTP-A", "WIT-HTTP-A"))
    t2 = threading.Thread(target=call, args=("B", "MIX-HTTP-B", "WIT-HTTP-B"))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    assert sorted(statuses.values()) == [200, 409], (statuses, bodies)
    winner = casts_svc.cast_detail(cast["id"])["item"]["mix"]
    assert winner in {"MIX-HTTP-A", "MIX-HTTP-B"}
    # 409 路必须带可理解的冲突拒因
    loser_tag = next(t for t, st in statuses.items() if st == 409)
    assert "冲突" in bodies[loser_tag].get("error", "") or "版本" in bodies[loser_tag].get("error", "")


def test_race_three_concurrent_requests_single_winner(lab_db):
    """三路齐发：串行化 + 版本闸后仍只有一路正式。"""
    from services import mix_witness

    cast = _make_race_cast(cast_no="CAST-RACE-3")
    barrier = threading.Barrier(3)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(tag: str, target: str):
        barrier.wait()
        try:
            casts_svc.change_mix(
                {"cast_no": "CAST-RACE-3", "new_mix": target,
                 "expected_mix": "MIX-RACE-BASE",
                 "witness": {"witness_name": f"见证{tag}", "witness_ref": f"WIT3-{tag}"}},
                "dispatcher",
            )
            with lock:
                outcomes.append("ok")
        except Exception:
            with lock:
                outcomes.append("err")

    threads = [threading.Thread(target=worker, args=(t, f"MIX-3-{t}")) for t in "ABC"]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("err") == 2, outcomes
    detail = casts_svc.cast_detail(cast["id"])
    assert len([r for r in detail["revisions"] if r["status"] == "active"]) == 1
    assert mix_witness.reconcile()["ok"] is True
