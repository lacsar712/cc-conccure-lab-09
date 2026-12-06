# 混凝土试块养护台 · cc-conccure-lab

其他垂类 · 混凝土试块养护台（从零新建，禁同皮换骨）。

- 端口：**14200**
- 栈：sanic
- 导航壳：right / 主题 slate
- 主链：试块浇筑 → 拆模编号 → 标养入池 → 同条件养护 → 抗压破型 → 强度评定 → 龄期台账 → 报告签发
- 登录：`dispatcher` / `conccure`；`observer` / `conccure`
- 禁同骨：入窑/釉系/适航/测厚/溶样/扣留匣
- 15 切口：`题库/conccure_15切口规划_20261204.md`

```powershell
cd claude-workspace/scripts
python _smoke_lab_access.py --dir ..\cc-conccure-lab --keep-up
```

## conccure-09 · 配比改配与见证旁证域（验收留痕）

任务铁律：工艺员改 casts 活配比必须同事务写新配比正式票并挂见证旁证边；旁证空则配比正式不改；浇筑列表、旁证附页、拆模历史三层同拒；同模具并发双改配至多一路；甲路径断旁证整笔回滚；乙路径意图进旁路账册双写 book/reality 两轨影子票，升正前正式 casts 与旁证零改。

- 核心实现：`backend/services/mix_witness.py`（跨表铁律 `cast_batch.mix == active cast_mix_revision.mix == valid mix_witness_edge.mix`；`casts_svc` / `demolds_svc` / `cure_gate` / `pools_svc` 各自独立调用，半修只改 casts 活字段时其余三层仍红）、`backend/services/mix_ledger.py`（意图 + 双轨影子票 + 升正/驳回）、`backend/db.py`（`BEGIN IMMEDIATE` + `busy_timeout` + 五张新表）、`backend/http_core.py`（`/api/casts/mix-change`、`/api/casts/detail`、`/api/demolds/preflight`、`/api/mix/*` 路由，400/403/404/409 映射）。
- 失败测（先红后绿，日志在 `verification/`）：`tests/test_cure_mix_alpha.py`（13）、`tests/test_cure_mix_beta.py`（7）、`tests/test_cure_mix_race.py`（3）。
  - `TMPDIR=/dev/shm python3 -m pytest tests/test_cure_mix_alpha.py tests/test_cure_mix_beta.py tests/test_cure_mix_race.py -v` → 23 passed（`verification/02_mix_green.log`）
  - `TMPDIR=/dev/shm python3 -m pytest tests/ -v` → 25 passed（`verification/03_full_green.log`、`08_final_regression.log`）
  - 红证据：`verification/00_baseline_full_suite.log`、`verification/01_red_first.log`
- 活体验收（起 14200 端口 + `/dev/shm` 全新库，自动跑全部脚本并留日志）：`bash scripts/run_live_checks.sh`
  - `verification/05_walk_five_pages.log`：五页严格按 试块浇筑→龄期台账→报告签发→拆模编号→标养入池 翻页 + API/静态接线，53 项全过；
  - `verification/06_concurrent_dual.log`：真实 HTTP Barrier 双请求恰为 200/409、空旁证 400、乙路径意图/升正/驳回全链路，31 项全过；
  - `verification/07_reconcile_sql.log`：`scripts/mix_reconcile.py` 裸 SQL 跨表 R1–R5 对账 OK（可独立对任意 `--db` 运行）。
- 单独运行：`python3 scripts/walk_five_pages.py`、`python3 scripts/witness_concurrent_dual.py --base http://127.0.0.1:14200`、`python3 scripts/mix_reconcile.py --db /dev/shm/conccure-verify-data/conccure.sqlite3`。
- 页面接线：`casts.html` + `js/pages/casts.js`（甲路径改配表单含 witness 三件套与 expected_mix；浇筑详情含门闩结论/修订票史/旁证附页/拒因；对账；乙路径账册）、`demolds.html` + `js/pages/demolds.js`（落号前预检、快照配比/修订票列、服务端拒绝红因展示）、`pools.html` + `js/pages/pools.js`（池→拆模→浇筑→旁证集合链徽标，无旁证新配只给红徽“无假新配徽·旁证缺失”）。
