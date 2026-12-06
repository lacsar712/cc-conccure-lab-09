#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""五页依次翻验收脚本（真实 HTTP，stdlib only）。

严格按任务书顺序翻页：
  1 试块浇筑   /casts.html    -> /api/casts、/api/mix/reconcile、/api/mix/intents
  2 龄期台账   /ages.html     -> /api/ages
  3 报告签发   /reports.html   -> /api/reports
  4 拆模编号   /demolds.html   -> /api/demolds + /api/demolds/preflight?cast_no=CAST-01
  5 标养入池   /pools.html    -> /api/pools
并校验三个页面脚本确实挂了配比旁证接线，以及 /api/gate/board 的 mix_guard 三层门闩。

任一检查失败退出码 1。
"""
from __future__ import annotations

import argparse
import json
import sys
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

    def call(self, method: str, path: str, body=None, raw=False):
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
                content = resp.read().decode("utf-8", errors="replace")
                if raw:
                    return resp.status, content
                try:
                    return resp.status, json.loads(content) if content else {}
                except json.JSONDecodeError:
                    return resp.status, {"_raw": content[:500]}
        except urllib.error.HTTPError as exc:
            content = exc.read().decode("utf-8", errors="replace")
            if raw:
                return exc.code, content
            try:
                return exc.code, json.loads(content) if content else {"_raw": content[:300]}
            except json.JSONDecodeError:
                return exc.code, {"_raw": content[:300]}

    def login(self) -> bool:
        st, data = self.call("POST", "/api/login",
                             {"username": "dispatcher", "password": "conccure"})
        if st == 200 and data.get("token"):
            self.token = data["token"]
            print(f"[登录] dispatcher 成功（token {self.token[:8]}…）")
            return True
        print(f"[登录] 失败 st={st} {data}")
        return False


PAGES = [
    {
        "order": 1, "name": "试块浇筑", "page": "/casts.html",
        "markers": ["试块浇筑", "mix-change-form", "见证旁证", "cast-detail"],
        "apis": [
            ("GET", "/api/casts", lambda d: isinstance(d.get("items"), list)),
            ("GET", "/api/casts/summary", lambda d: "total" in d),
            ("GET", "/api/mix/reconcile", lambda d: "ok" in d and "mismatches" in d),
            ("GET", "/api/mix/intents", lambda d: isinstance(d.get("items"), list)),
            ("GET", "/api/gate/triage", lambda d: isinstance(d.get("items"), list)),
        ],
        "assets": [("/static/js/pages/casts.js", ["/api/casts/mix-change", "witness_name", "renderDetail"])],
    },
    {
        "order": 2, "name": "龄期台账", "page": "/ages.html",
        "markers": ["龄期台账", "age_no"],
        "apis": [
            ("GET", "/api/ages", lambda d: isinstance(d.get("items"), list)),
            ("GET", "/api/ages/summary", lambda d: "total" in d),
        ],
        "assets": [],
    },
    {
        "order": 3, "name": "报告签发", "page": "/reports.html",
        "markers": ["报告签发", "report_no"],
        "apis": [
            ("GET", "/api/reports", lambda d: isinstance(d.get("items"), list)),
            ("GET", "/api/reports/summary", lambda d: "total" in d),
        ],
        "assets": [],
    },
    {
        "order": 4, "name": "拆模编号", "page": "/demolds.html",
        "markers": ["拆模编号", "btn-preflight", "旁证预检"],
        "apis": [
            ("GET", "/api/demolds", lambda d: isinstance(d.get("items"), list)),
            ("GET", "/api/demolds/summary", lambda d: "total" in d),
            ("GET", "/api/demolds/preflight?cast_no=CAST-01",
             lambda d: d.get("cast_no") == "CAST-01" and "ok" in d),
        ],
        "assets": [("/static/js/pages/demolds.js", ["/api/demolds/preflight", "mix_snapshot", "旁证"])],
    },
    {
        "order": 5, "name": "标养入池", "page": "/pools.html",
        "markers": ["标养入池", "配比链徽标", "btn-reconcile"],
        "apis": [
            ("GET", "/api/pools", lambda d: isinstance(d.get("items"), list)),
            ("GET", "/api/pools/summary", lambda d: "total" in d),
            ("GET", "/api/mix/reconcile", lambda d: "ok" in d),
        ],
        "assets": [("/static/js/pages/pools.js", ["mix_badge", "配比链", "/api/mix/reconcile"])],
    },
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:14200")
    args = ap.parse_args()
    cli = Client(args.base)
    print(f"== walk_five_pages 五页依次翻 :: {args.base} ==")
    if not cli.login():
        return 2

    for spec in PAGES:
        print(f"\n---- 第 {spec['order']} 页：{spec['name']} {spec['page']} ----")
        st, html = cli.call("GET", spec["page"], raw=True)
        check(f"页面 GET 200", st == 200 and isinstance(html, str), f"status={st} bytes={len(html or '')}")
        check("未被重定向到登录页", "login-card" not in (html or ""), "")
        for marker in spec["markers"]:
            check(f"页面含标记 {marker!r}", marker in (html or ""))
        for method, path, predicate in spec["apis"]:
            st, data = cli.call(method, path)
            ok = False
            try:
                ok = st == 200 and bool(predicate(data))
            except Exception:
                ok = False
            extra = ""
            if path.endswith("reconcile") and isinstance(data, dict):
                extra = f"reconcile.ok={data.get('ok')} mismatches={len(data.get('mismatches', []))}"
            elif "preflight" in path and isinstance(data, dict):
                extra = f"preflight.ok={data.get('ok')} reasons={data.get('reasons')}"
            elif isinstance(data, dict) and "items" in data:
                extra = f"items={len(data.get('items') or [])}"
            check(f"API {method} {path}", ok, f"status={st} {extra}")
        for asset, needles in spec["assets"]:
            st, js = cli.call("GET", asset, raw=True)
            check(f"静态脚本 {asset} 200", st == 200 and isinstance(js, str) and len(js) > 100, f"status={st}")
            for needle in needles:
                check(f"脚本接线含 {needle!r}", needle in (js or ""))

    # 联读门闩总览：三层 mix_guard 必须在场且给出布尔结论
    print("\n---- 联读门闩 /api/gate/board ----")
    st, board = cli.call("GET", "/api/gate/board")
    mg = board.get("mix_guard", {}) if isinstance(board, dict) else {}
    check("board 200 且含 mix_guard", st == 200 and isinstance(mg, dict) and "ok" in mg,
          f"ok={mg.get('ok')} hard={mg.get('hard_count')} findings={len(mg.get('findings', []))}")
    st, triage = cli.call("GET", "/api/gate/triage")
    kinds = {i.get("kind") for i in triage.get("items", [])} if isinstance(triage, dict) else set()
    check("triage 可返回配比旁证类条目（红态时）或结构完整", st == 200 and "items" in triage,
          f"count={triage.get('count')} kinds={sorted(kinds)}")

    print(f"\n== 五页巡检结果：PASS={PASS} FAIL={FAIL} ==")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
