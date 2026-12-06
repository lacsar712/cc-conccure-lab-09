# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib

from db import connect, ensure_db, now_iso
from auth import ensure_users


def seed_data() -> None:
    ensure_users()
    ensure_db()
    with connect() as conn:
        # 任取第一业务表判断是否已有种子
        first = 'cast_batch'
        n = conn.execute(f"SELECT COUNT(*) AS c FROM {first}").fetchone()["c"]
        if n:
            return
        ts = now_iso()
        cur = conn.execute(
            "INSERT INTO cast_batch(cast_no, mix, cubes, status, note, actor, created_at, updated_at, mix_version)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
            ['CAST-01', 'MIX-01', 11.0, '草稿', 'seed-casts', 'seeder', ts, ts],
        )
        cast_id = int(cur.lastrowid)
        # 种子原配基线票 + 基线见证旁证边：让初始浇筑就在旁证集合内（后续改配追加版本）。
        rev_cur = conn.execute(
            "INSERT INTO cast_mix_revision(cast_id, cast_no, version, mix, base_mix, source,"
            " status, witness_edge_id, intent_id, reason, actor, created_at, promoted_at)"
            " VALUES (?, 'CAST-01', 1, 'MIX-01', NULL, 'seed-baseline', 'active', NULL, NULL,"
            " '种子浇筑原配基线（旁证域首票）', 'seeder', ?, ?)",
            (cast_id, ts, ts),
        )
        rev_id = int(rev_cur.lastrowid)
        seed_hash = hashlib.sha256(b"SEED-CAST-01|MIX-01").hexdigest()[:16]
        edge_cur = conn.execute(
            "INSERT INTO mix_witness_edge(edge_no, cast_id, cast_no, revision_id, intent_id, mix,"
            " witness_name, witness_ref, witness_note, evidence_hash, status, actor, created_at)"
            " VALUES ('WIT-SEED-CAST-01', ?, 'CAST-01', ?, NULL, 'MIX-01', '种子旁站见证',"
            " 'SEED-WIT-CAST-01', '初始浇筑配比旁证（种子基线）', ?, 'valid', 'seeder', ?)",
            (cast_id, rev_id, seed_hash, ts),
        )
        conn.execute("UPDATE cast_mix_revision SET witness_edge_id=? WHERE id=?",
                     (int(edge_cur.lastrowid), rev_id))
        conn.execute("INSERT INTO demold_mark(demold_no, cast_no, mark_code, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['DEMO-02', 'CAST-02', 'MARK-02', '试拆', 'seed-demolds', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO std_pool(pool_no, demold_no, pool_c, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['POOL-03', 'DEMO-03', 13.0, '待入', 'seed-pools', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO field_cure(field_no, pool_no, site_c, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['FIEL-04', 'POOL-04', 14.0, '未齐', 'seed-fields', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO break_test(break_no, field_no, kn, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['BREA-05', 'FIEL-05', 15.0, '未记', 'seed-breaks', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO strength_grade(grade_no, break_no, mpa, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['GRAD-06', 'BREA-06', 16.0, '未评', 'seed-grades', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO age_ledger(age_no, grade_no, days, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['AGE_-07', 'GRAD-07', 17.0, '待记', 'seed-ages', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO report_issue(report_no, age_no, doc_code, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['REPO-08', 'AGE_-08', 'DOC_-08', '草稿', 'seed-reports', 'seeder', now_iso(), now_iso()])
        conn.commit()
