#!/usr/bin/env bash
# install.sh — 一次性装好运行环境并自检
set -euo pipefail
cd "$(dirname "$0")"

echo "== 1/3 创建 venv"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi

echo "== 2/3 安装依赖"
./.venv/bin/pip -q install --upgrade pip
./.venv/bin/pip -q install -r requirements.txt

echo "== 3/3 连通性自检"
./.venv/bin/python code/search.py --whoami misumi || {
  echo "！！连不上站点。检查网络/防火墙；如用代理请先 bash code/start_proxy.sh 并 export PART_HUNTER_PROXY=1"
  exit 1
}

echo ""
echo "安装完成。试跑："
echo "  ./.venv/bin/python code/hunt.py --query \"找 M3 内六角螺丝的 SolidWorks 模型\""
