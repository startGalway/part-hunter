#!/usr/bin/env bash
# start_proxy.sh — 启动/重启独立 mihomo 抓取代理（127.0.0.1:9789 混合口 + 9890- 每节点专口）
# 不修改系统 Clash 配置、不改系统代理、不开 TUN；只监听 127.0.0.1。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo"
CFG="$ROOT/proxy/mihomo-crawl.yaml"
PID="$ROOT/proxy/mihomo.pid"
LOG="$ROOT/logs/mihomo.log"

if [ ! -x "$BIN" ]; then echo "缺少 mihomo 内核: $BIN"; exit 1; fi
if [ ! -f "$CFG" ]; then echo "缺少配置: $CFG"; exit 1; fi

if [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null; then
  echo "已在运行 pid=$(cat "$PID")，先停止"; kill "$(cat "$PID")" || true; sleep 1
fi
nohup "$BIN" -d "$ROOT/proxy" -f "$CFG" >>"$LOG" 2>&1 &
echo $! > "$PID"
for i in $(seq 1 30); do
  if curl -s --max-time 2 -H "Authorization: Bearer crawl-secret" http://127.0.0.1:9099/version >/dev/null; then
    echo "mihomo 就绪 pid=$(cat "$PID")  混合口 127.0.0.1:9789  控制口 127.0.0.1:9099"
    exit 0
  fi
  sleep 0.5
done
echo "启动超时，检查 $LOG"; tail -20 "$LOG"; exit 1
