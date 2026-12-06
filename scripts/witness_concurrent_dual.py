#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旁证并发双请求脚本（真实 HTTP，stdlib only）。

 against 运行中的 conccure 服务（默认 http://127.0.0.1:14200）：

  场景 0  登录 dispatcher/conccure 拿令牌；
  场景 1  建唯一浇筑单 CAST-DUAL-<ts>（基线 MIX-DUAL-BASE）；
  场景 2  空旁证改配 -> 必须 400 且拒因含“旁证”，正式配不动、边空、详情有拒因；
  场景 3  Barrier(2) 齐发同模具双改配（不同新配/旁证，同一 expected_mix）
          -> 恰好一个 200、一个 409（冲突/版本），终态唯一 active 票 + 唯一 valid 边；
  场景 4  /api/mix/reconcile 账实对账 ok；
  场景 5  乙路径 HTTP 全链路：提交意图双轨影子票 -> 无旁证升正 400 且意图 pending
          -> 带旁证升正 200（beta-promote 正式票+边）-> 对账平；
  场景 6  乙路径驳回：提交意图 -> reject -> 两轨票 void，正式零改。

任一断言失败打印 FAIL 并以退出码 1 结束。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}" + (f" :: {detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"  [FAIL] {name}" + (f" :: {detail}" if detail else ""))


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.token = ""
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def request(self, method: str, path: str, body=None):
        url = self.base + path
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if self.token:
            headers["X-Conccure-Token"] = self.token
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                payload = {"error": raw[:300]}
            return exc.code, payload

    def login(self) -> bool:
        st, data = self.request("POST", "/api/login",
                                {"username": "dispatcher", "password": "conccure"})
        if st == 200 and data.get("token"):
            self.token = data["token"]
            print(f"[登录] 200 user={data.get('user', {}).get('username')} role={data.get('user', {}).get('role')}")
            return True
        print(f"[登录] 失败 status={st} data={data}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("BASE_URL", "http://127.0.0.1:14200"))
    args = ap.parse_args()
    cli = Client(args.base)
    ts = time.strftime("%m%d%H%M%S")

    print(f"== witness_concurrent_dual :: {args.base} ==")
    if not cli.login():
        return 2

    # ---- 场景 1：建唯一浇筑单 ---------------------------------------------
    cast_no = f"CAST-DUAL-{ts}"
    st, data = cli.request("POST", "/api/casts", {
        "cast_no": cast_no, "mix": "MIX-DUAL-BASE", "cubes": 12.0,
        "status": "正式", "note": "并发双请求脚本夹具",
    })
    check("建浇筑单 200", st == 200 and data.get("item", {}).get("cast_no") == cast_no, f"status={st}")

    # ---- 场景 2：空旁证必须被拒且正式不动 ----------------------------------
    print("\n[场景2] 空旁证改配 -> 400 + 拒因落详情 + 正式零改")
    st, data = cli.request("POST", "/api/casts/mix-change", {
        "cast_no": cast_no, "new_mix": "MIX-DUAL-EMPTY",
        "expected_mix": "MIX-DUAL-BASE", "witness": {},
    })
    check("空旁证返回 400", st == 400, f"status={st} body={data}")
    check("拒因文案含“旁证”", "旁证" in str(data.get("error", "")), str(data.get("error", ""))[:120])

    st, detail = cli.request("GET", f"/api/casts/detail?cast_no={cast_no}")
    item = detail.get("item", {})
    check("正式活配仍为基线", item.get("mix") == "MIX-DUAL-BASE", f"mix={item.get('mix')}")
    check("旁证边仍为空", len(detail.get("witnesses", [])) == 0, f"edges={len(detail.get('witnesses', []))}")
    check("改配票仍只有建档基线", len([r for r in detail.get("revisions", []) if r.get("source") != "create-baseline"]) == 0)
    check("详情含拒因且记录尝试新配",
          any(r.get("attempted_mix") == "MIX-DUAL-EMPTY" for r in detail.get("rejections", [])),
          f"rejections={len(detail.get('rejections', []))}")
    check("门闩对基线单结论 ok", detail.get("mix_guard", {}).get("ok") is True)

    # ---- 场景 3：Barrier 齐发同模具双改配 ---------------------------------
    print("\n[场景3] Barrier(2) 并发双改配（同 expected_mix，不同新配/旁证）")
    barrier = threading.Barrier(2)
    outcomes: dict[str, tuple[int, dict]] = {}
    lock = threading.Lock()

    def dual(tag: str, target: str, wit_ref: str):
        barrier.wait()
        st, body = cli.request("POST", "/api/casts/mix-change", {
            "cast_no": cast_no, "new_mix": target, "expected_mix": "MIX-DUAL-BASE",
            "witness": {"witness_name": f"并发见证-{tag}", "witness_ref": wit_ref,
                        "witness_note": f"双请求齐发 {tag}"},
        })
        with lock:
            outcomes[tag] = (st, body)

    t1 = threading.Thread(target=dual, args=("A", "MIX-DUAL-A", f"WIT-DUAL-A-{ts}"))
    t2 = threading.Thread(target=dual, args=("B", "MIX-DUAL-B", f"WIT-DUAL-B-{ts}"))
    t1.start(); t2.start(); t1.join(30); t2.join(30)

    statuses = sorted(v[0] for v in outcomes.values())
    check("两路状态码恰为 [200, 409]", statuses == [200, 409], f"outcomes={ {k: v[0] for k, v in outcomes.items()} }")
    loser = next((tag for tag, (st, _) in outcomes.items() if st == 409), None)
    if loser:
        err = str(outcomes[loser][1].get("error", ""))
        check("409 败路给出冲突/版本拒因", ("冲突" in err or "版本" in err), err[:160])
    winner = next((tag for tag, (st, _) in outcomes.items() if st == 200), None)
    check("恰好一路成功", winner is not None and len([1 for st, _ in outcomes.values() if st == 200]) == 1)

    st, detail = cli.request("GET", f"/api/casts/detail?cast_no={cast_no}")
    final_mix = detail.get("item", {}).get("mix")
    check("终态活配为胜路新配 A/B", final_mix in {"MIX-DUAL-A", "MIX-DUAL-B"}, f"final={final_mix}")
    active = [r for r in detail.get("revisions", []) if r.get("status") == "active"]
    valid_edges = [e for e in detail.get("witnesses", []) if e.get("status") == "valid"]
    check("终态唯一 active 修订票", len(active) == 1, f"active={len(active)}")
    check("终态唯一 valid 旁证边", len(valid_edges) == 1, f"edges={len(valid_edges)}")
    if active and valid_edges:
        check("边与票互挂且所证配比=终态活配",
              valid_edges[0]["revision_id"] == active[0]["id"]
              and valid_edges[0]["mix"] == active[0]["mix"] == final_mix,
              f"edge_rev={valid_edges[0]['revision_id']} rev_id={active[0]['id']}")

    st, rep = cli.request("GET", "/api/mix/reconcile")
    check("并发后跨表对账 ok", st == 200 and rep.get("ok") is True,
          f"ok={rep.get('ok')} mismatches={json.dumps(rep.get('mismatches', []), ensure_ascii=False)[:300]}")

    # ---- 场景 5：乙路径 HTTP 全链路（升正） -------------------------------
    beta_no = f"CAST-BETA-HTTP-{ts}"
    st, data = cli.request("POST", "/api/casts", {
        "cast_no": beta_no, "mix": "MIX-BETA-BASE", "cubes": 9.0, "status": "正式",
    })
    check("乙场景建单 200", st == 200, f"status={st}")

    st, out = cli.request("POST", "/api/mix/intent", {
        "cast_no": beta_no, "target_mix": "MIX-BETA-HTTP-NEW",
        "reason": "HTTP 脚本乙路径",
    })
    intent = out.get("intent", {})
    tickets = out.get("tickets", [])
    iid = intent.get("id")
    tracks = {t.get("track") for t in tickets}
    check("意图提交 200 且双写两轨", st == 200 and iid and tracks == {"book", "reality"}
          and len({t.get("ticket_no") for t in tickets}) == 2, f"st={st} tracks={tracks}")
    check("两轨 payload_hash 同源", len({t.get("payload_hash") for t in tickets}) == 1)
    st, detail = cli.request("GET", f"/api/casts/detail?cast_no={beta_no}")
    check("意图阶段正式零改", detail.get("item", {}).get("mix") == "MIX-BETA-BASE")
    check("意图阶段旁证边零改", len(detail.get("witnesses", [])) == 0)

    st, data = cli.request("POST", f"/api/mix/intents/{iid}/promote", {})
    check("无旁证升正被拒 400", st == 400 and "旁证" in str(data.get("error", "")), f"st={st} err={data.get('error')}")
    st, lst = cli.request("GET", "/api/mix/intents")
    cur = next((i for i in lst.get("items", []) if i["id"] == iid), None)
    check("被拒升正后意图仍 pending", cur and cur.get("status") == "pending", f"status={cur and cur.get('status')}")

    st, res = cli.request("POST", f"/api/mix/intents/{iid}/promote", {
        "witness": {"witness_name": "周见证", "witness_ref": f"WIT-BETA-HTTP-{ts}",
                    "witness_note": "HTTP 带证升正"},
    })
    result = res.get("result", {})
    check("带旁证升正 200", st == 200 and result.get("intent", {}).get("status") == "promoted", f"st={st} body={str(res)[:200]}")
    st, detail = cli.request("GET", f"/api/casts/detail?cast_no={beta_no}")
    active = [r for r in detail.get("revisions", []) if r.get("status") == "active"]
    check("升正后活配=目标新配", detail.get("item", {}).get("mix") == "MIX-BETA-HTTP-NEW")
    check("升正活跃票来源 beta-promote 且挂边",
          len(active) == 1 and active[0].get("source") == "beta-promote"
          and bool(active[0].get("witness_edge_id")), f"active={active}")
    check("旧配降 archived", any(r.get("mix") == "MIX-BETA-BASE" and r.get("status") == "archived"
                                 for r in detail.get("revisions", [])))
    st, rep = cli.request("GET", "/api/mix/reconcile")
    check("升正后对账 ok", rep.get("ok") is True,
          json.dumps(rep.get("mismatches", []), ensure_ascii=False)[:300])

    # ---- 场景 6：乙路径驳回 -----------------------------------------------
    rej_no = f"CAST-BETA-REJ-{ts}"
    cli.request("POST", "/api/casts", {"cast_no": rej_no, "mix": "MIX-REJ-BASE", "cubes": 7.0, "status": "正式"})
    st, out = cli.request("POST", "/api/mix/intent",
                          {"cast_no": rej_no, "target_mix": "MIX-REJ-X", "reason": "待驳回"})
    rid = out.get("intent", {}).get("id")
    st, data = cli.request("POST", f"/api/mix/intents/{rid}/reject", {"reason": "HTTP 脚本撤单"})
    check("驳回 200", st == 200, f"st={st}")
    st, lst = cli.request("GET", "/api/mix/intents")
    cur = next((i for i in lst.get("items", []) if i["id"] == rid), None)
    check("意图 rejected 且两轨票 void",
          cur and cur.get("status") == "rejected"
          and all(t.get("status") == "void" for t in cur.get("tickets", [])),
          f"intent={cur and cur.get('status')} tickets={cur and [t.get('status') for t in cur.get('tickets', [])]}")
    st, detail = cli.request("GET", f"/api/casts/detail?cast_no={rej_no}")
    check("驳回后正式配比零改", detail.get("item", {}).get("mix") == "MIX-REJ-BASE")

    print(f"\n== 结果：PASS={PASS} FAIL={FAIL} ==")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
