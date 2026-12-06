#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# conccure-09  live 验收编排：起 Sanic（/dev/shm 全新库）-> 五页巡检 ->
# 旁证并发双请求 -> 裸 SQL 跨表对账；日志全部落 verification/。
# 用法：bash scripts/run_live_checks.sh
set -euo pipefail

ROOT="/workspace"
VER="$ROOT/verification"
DATA="/dev/shm/conccure-verify-data"
PORT="${CONCCURE_PORT:-14200}"
BASE="http://127.0.0.1:${PORT}"

mkdir -p "$VER"
rm -rf "$DATA"
mkdir -p "$DATA"

export CONCCURE_DATA="$DATA"
export CONCCURE_PORT="$PORT"
export LAB_FRONTEND="$ROOT/frontend"
export PYTHONPATH="$ROOT/backend"

echo "[run_live_checks] starting Sanic on $BASE (DATA=$DATA)"
python3 "$ROOT/backend/main.py" >"$VER/04_server_live.log" 2>&1 &
SRV_PID=$!
cleanup() { kill "$SRV_PID" 2>/dev/null || true; wait "$SRV_PID" 2>/dev/null || true; }
trap cleanup EXIT

echo "[run_live_checks] waiting for server readiness (login probe)"
READY=0
for i in $(seq 1 80); do
  if python3 -c 'import json,urllib.request,sys
req=urllib.request.Request("'"$BASE"'/api/login",data=json.dumps({"username":"dispatcher","password":"conccure"}).encode(),headers={"Content-Type":"application/json"})
urllib.request.urlopen(req,timeout=2).read()' 2>/dev/null; then
    READY=1; echo "[run_live_checks] server ready after $i polls"; break
  fi
  sleep 0.25
done
if [ "$READY" != "1" ]; then
  echo "[run_live_checks] server failed to become ready; tail of server log:" >&2
  tail -40 "$VER/04_server_live.log" >&2 || true
  exit 1
fi

set +e
python3 "$ROOT/scripts/walk_five_pages.py" --base "$BASE" 2>&1 | tee "$VER/05_walk_five_pages.log"
WALK_RC=${PIPESTATUS[0]}
python3 "$ROOT/scripts/witness_concurrent_dual.py" --base "$BASE" 2>&1 | tee "$VER/06_concurrent_dual.log"
DUAL_RC=${PIPESTATUS[0]}
python3 "$ROOT/scripts/mix_reconcile.py" --db "$DATA/conccure.sqlite3" 2>&1 | tee "$VER/07_reconcile_sql.log"
REC_RC=${PIPESTATUS[0]}
set -e

echo
echo "[run_live_checks] rc: walk=$WALK_RC dual=$DUAL_RC reconcile=$REC_RC"
echo "[run_live_checks] logs: $VER/04_server_live.log $VER/05_walk_five_pages.log $VER/06_concurrent_dual.log $VER/07_reconcile_sql.log"

[ "$WALK_RC" -eq 0 ] && [ "$DUAL_RC" -eq 0 ] && [ "$REC_RC" -eq 0 ]
