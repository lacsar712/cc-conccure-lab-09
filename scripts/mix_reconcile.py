#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旁证边跨表联查 · 双写账实对账（独立 SQL 口径，不 import backend）。

用法：
    python3 scripts/mix_reconcile.py --db /dev/shm/conccure-verify-data/conccure.sqlite3
    CONCCURE_DATA=/path/to/data python3 scripts/mix_reconcile.py

退出码：0 = R1–R5 全部账实相符；1 = 发现不一致（并打印明细）；2 = 用法/数据库错误。

检查口径与 backend/services/mix_witness.py 的 reconcile() 对齐，但这里用裸
sqlite3 跨表 JOIN 独立实现一遍，作为“旁证边跨表联查双写账实对账”的外部证据。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

BASELINE_SOURCES = ("create-baseline", "seed-baseline", "backfill-baseline")


def main() -> int:
    ap = argparse.ArgumentParser(description="配比旁证域跨表账实对账")
    ap.add_argument("--db", default="", help="conccure.sqlite3 路径；缺省读 CONCCURE_DATA/conccure.sqlite3")
    args = ap.parse_args()

    db_path = args.db or os.path.join(os.environ.get("CONCCURE_DATA", ""), "conccure.sqlite3")
    if not db_path or not Path(db_path).is_file():
        print(f"[FATAL] 找不到数据库: {db_path!r}（用 --db 或设置 CONCCURE_DATA）")
        return 2

    mismatches: list[dict] = []
    warnings: list[str] = []
    try:
        conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        print(f"[FATAL] 打开数据库失败: {exc}")
        return 2

    def add(code: str, cast_no: str | None, detail: str) -> None:
        mismatches.append({"code": code, "cast_no": cast_no or "", "detail": detail})
        print(f"  [MISMATCH] {code} cast={cast_no or '-'} :: {detail}")

    print(f"== mix_reconcile 跨表联查 :: {db_path} ==")
    counts = {}
    for table in ("cast_batch", "cast_mix_revision", "mix_witness_edge",
                  "mix_change_intent", "mix_shadow_ticket", "mix_change_reject",
                  "demold_mark", "std_pool"):
        try:
            counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except sqlite3.Error:
            counts[table] = "表不存在"
    print("  counts:", " ".join(f"{k}={v}" for k, v in counts.items()))

    # R1 每条旁证边必须挂得到修订票，且 cast_no / mix 跨表一致（LEFT JOIN 联查）。
    print("\n[R1] 旁证边 -> 修订票 互挂与同配联查")
    rows = conn.execute(
        """
        SELECT e.id AS eid, e.edge_no, e.cast_no AS ecast, e.mix AS emix,
               e.revision_id, r.id AS rid, r.cast_no AS rcast, r.mix AS rmix, r.status AS rstatus
        FROM mix_witness_edge e
        LEFT JOIN cast_mix_revision r ON r.id = e.revision_id
        """
    ).fetchall()
    for e in rows:
        if e["revision_id"] is None or e["rid"] is None:
            add("edge_without_revision", e["ecast"], f"边 {e['edge_no']} 挂不到修订票 (revision_id={e['revision_id']})")
        elif e["rcast"] != e["ecast"] or e["rmix"] != e["emix"]:
            add("edge_revision_cross_mismatch", e["ecast"],
                f"边 {e['edge_no']}({e['emix']}) 与票#{e['rid']}({e['rmix']}/{e['rcast']}) 跨表不一致")
    print(f"  checked edges={len(rows)}")

    # R2 非基线 active 改配票必须有 valid 边且同配。
    print("\n[R2] 活跃改配票 -> 有效旁证边")
    ph = ",".join("?" for _ in BASELINE_SOURCES)
    revs = conn.execute(
        f"""
        SELECT r.*, e.id AS eid, e.status AS estatus, e.mix AS emix, e.cast_no AS ecast
        FROM cast_mix_revision r
        LEFT JOIN mix_witness_edge e ON e.id = r.witness_edge_id
        WHERE r.status='active' AND COALESCE(r.source,'') NOT IN ({ph})
        """,
        BASELINE_SOURCES,
    ).fetchall()
    for r in revs:
        if r["eid"] is None or r["estatus"] != "valid":
            add("active_revision_without_witness", r["cast_no"],
                f"活跃改配票 v{r['version']} {r['mix']}({r['source']}) 无有效旁证边")
        elif r["emix"] != r["mix"] or r["ecast"] != r["cast_no"]:
            add("active_revision_edge_mismatch", r["cast_no"],
                f"活跃票 {r['mix']} 与边 {r['emix']} 跨表不一致")
    print(f"  checked active change revisions={len(revs)}")

    # R3 活配比必须等于该模具 active 票（抓“只改活字段”）。
    print("\n[R3] cast_batch.mix = 活跃修订票.mix")
    casts = conn.execute("SELECT id, cast_no, mix FROM cast_batch").fetchall()
    for c in casts:
        a = conn.execute(
            "SELECT * FROM cast_mix_revision WHERE cast_no=? AND status='active' ORDER BY version DESC, id DESC LIMIT 1",
            (c["cast_no"],),
        ).fetchone()
        if a is None:
            add("cast_without_active_revision", c["cast_no"], f"浇筑 {c['cast_no']} 无 active 配比票（活配 {c['mix']} 无正式票）")
        elif str(c["mix"]) != str(a["mix"]):
            add("live_mix_drift", c["cast_no"],
                f"活配 {c['mix']} != 活跃票 v{a['version']} {a['mix']}（疑似只改活配比字段、漏挂旁证边）")
    print(f"  checked casts={len(casts)}")

    # R4 乙路径意图 ↔ 双轨影子票账实。
    print("\n[R4] mix_change_intent ↔ mix_shadow_ticket(book/reality)")
    intents = conn.execute("SELECT * FROM mix_change_intent ORDER BY id").fetchall()
    for it in intents:
        tickets = conn.execute(
            "SELECT * FROM mix_shadow_ticket WHERE intent_id=? ORDER BY track", (it["id"],)
        ).fetchall()
        tracks = {t["track"] for t in tickets}
        hashes = {t["payload_hash"] for t in tickets}
        if it["status"] == "pending":
            if len(tickets) != 2 or tracks != {"book", "reality"}:
                add("shadow_dual_write_broken", it["cast_no"],
                    f"意图 {it['intent_no']} 双轨影子票不全: tracks={sorted(tracks)} n={len(tickets)}")
            if len(hashes) != 1:
                add("shadow_tracks_hash_diverge", it["cast_no"],
                    f"意图 {it['intent_no']} 两轨 payload_hash 不一致: {sorted(h for h in hashes if h)}")
            rn = conn.execute("SELECT COUNT(*) FROM cast_mix_revision WHERE intent_id=?", (it["id"],)).fetchone()[0]
            en = conn.execute("SELECT COUNT(*) FROM mix_witness_edge WHERE intent_id=?", (it["id"],)).fetchone()[0]
            if rn or en:
                add("pending_intent_touched_formal", it["cast_no"],
                    f"待升正意图 {it['intent_no']} 已写正式票 {rn} 张/边 {en} 条（必须零改）")
            c = conn.execute("SELECT mix FROM cast_batch WHERE cast_no=?", (it["cast_no"],)).fetchone()
            if c is not None and str(c["mix"]) != str(it["base_mix"]):
                add("pending_intent_base_drift", it["cast_no"],
                    f"意图 {it['intent_no']} 基准 {it['base_mix']} 已漂移为 {c['mix']}")
        elif it["status"] == "promoted":
            rev = conn.execute(
                "SELECT * FROM cast_mix_revision WHERE intent_id=? AND status='active' ORDER BY id DESC LIMIT 1",
                (it["id"],),
            ).fetchone()
            if rev is None:
                add("promoted_without_revision", it["cast_no"], f"已升正意图 {it['intent_no']} 无活跃正式票")
            else:
                edge = conn.execute("SELECT * FROM mix_witness_edge WHERE revision_id=?", (rev["id"],)).fetchone()
                if edge is None:
                    add("promoted_without_edge", it["cast_no"], f"已升正意图 {it['intent_no']} 正式票无旁证边")
            bad_t = [t["ticket_no"] for t in tickets if t["status"] != "promoted"]
            if bad_t:
                add("promoted_tickets_not_marked", it["cast_no"], f"影子票未全部 promoted: {bad_t}")
        elif it["status"] == "rejected":
            bad_t = [t["ticket_no"] for t in tickets if t["status"] != "void"]
            if bad_t:
                add("rejected_tickets_not_void", it["cast_no"], f"已驳回意图 {it['intent_no']} 影子票未全部 void: {bad_t}")
    print(f"  checked intents={len(intents)}")

    # R5 拆模历史快照票一致。
    print("\n[R5] demold_mark.mix_snapshot / mix_revision_id 联查")
    demolds = conn.execute(
        "SELECT d.*, r.mix AS rmix FROM demold_mark d LEFT JOIN cast_mix_revision r ON r.id=d.mix_revision_id "
        "WHERE d.mix_revision_id IS NOT NULL"
    ).fetchall()
    for d in demolds:
        if d["rmix"] is None:
            add("demold_snapshot_revision_missing", d["cast_no"],
                f"拆模 {d['demold_no']} 快照票 #{d['mix_revision_id']} 不存在")
        elif d["mix_snapshot"] and str(d["mix_snapshot"]) != str(d["rmix"]):
            add("demold_snapshot_mix_mismatch", d["cast_no"],
                f"拆模 {d['demold_no']} 快照 {d['mix_snapshot']} != 票 {d['rmix']}")
    print(f"  checked snapshot demolds={len(demolds)}")

    # 附加链路口径警告（种子快照里的占位悬空引用，只警告不判失败）。
    print("\n[WARN] 主链跨表悬空引用（不影响配比 R1–R5 结论）")
    for d in conn.execute("SELECT demold_no, cast_no FROM demold_mark").fetchall():
        if conn.execute("SELECT 1 FROM cast_batch WHERE cast_no=?", (d["cast_no"],)).fetchone() is None:
            warnings.append(f"demold {d['demold_no']} -> cast {d['cast_no']} 不存在")
    for p in conn.execute("SELECT pool_no, demold_no FROM std_pool").fetchall():
        if conn.execute("SELECT 1 FROM demold_mark WHERE demold_no=?", (p["demold_no"],)).fetchone() is None:
            warnings.append(f"pool {p['pool_no']} -> demold {p['demold_no']} 不存在")
    for w in warnings:
        print(f"  [WARN] {w}")

    conn.close()
    print("\n== 对账结论 ==")
    if mismatches:
        print(f"  FAIL: {len(mismatches)} 条账实不符；R1–R5 未通过。")
        return 1
    print(f"  OK: R1–R5 全部通过，账实一致（警告 {len(warnings)} 条）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
