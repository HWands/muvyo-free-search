#!/bin/sh
# 容器入口：先起 Xvfb 虚拟显示，再以「有界面」模式启动 Chrome 驱动的求解器
set -eu

PORT="${PORT:-8192}"
PROFILE_DIR="${PROFILE_DIR:-/data/chrome-profile}"
# 如果没有外部指定 DISPLAY，用 :99
if [ -z "${DISPLAY:-}" ]; then
  DISPLAY=":99"
  export DISPLAY
fi

mkdir -p "$PROFILE_DIR"

# 已有 X server 在跑就复用，否则启动 Xvfb
DISP_NUM="${DISPLAY#:}"
DISP_NUM="${DISP_NUM%%.*}"
if [ ! -S "/tmp/.X11-unix/X${DISP_NUM}" ]; then
  Xvfb "$DISPLAY" -screen 0 1366x900x24 -nolisten tcp -ac >/tmp/xvfb.log 2>&1 &
  i=0
  while [ ! -S "/tmp/.X11-unix/X${DISP_NUM}" ] && [ "$i" -lt 50 ]; do
    sleep 0.1
    i=$((i + 1))
  done
fi

exec python3 -u /app/solver.py --host 0.0.0.0 --port "$PORT" --profile "$PROFILE_DIR" "$@"
