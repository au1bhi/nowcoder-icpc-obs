#!/usr/bin/env bash
set -euo pipefail

if (( $# < 1 || $# > 3 )) || [[ ! $1 =~ ^[0-9]+$ ]]; then
  echo "用法: $0 比赛ID [scoreboard|queue|clock|rotate] [显示器编号]" >&2
  exit 2
fi

# Presentation numbers in ICPC Tools 2.7.1444.
case "${2:-scoreboard}" in
  scoreboard) presentations=(58) ;;
  queue) presentations=(56) ;;
  clock) presentations=(13) ;;
  rotate) presentations=(58 56 13) ;;
  *) echo "未知的 Presenter 画面：$2" >&2; exit 2 ;;
esac

presenter_dir=${ICPC_PRESENTER_DIR:-"$HOME/icpctools/presentation"}
if [[ ! -x "$presenter_dir/standalone.sh" ]]; then
  echo "请将 ICPC_PRESENTER_DIR 设为包含 standalone.sh 的 Presentation Client 目录。" >&2
  exit 1
fi
cd "$presenter_dir"
url="http://127.0.0.1:${NOWCODER_ICPC_PORT:-8766}/api/contests/nowcoder-$1"
if ! headers=$(curl --fail --silent --max-time 5 --dump-header - --output /dev/null "$url"); then
  echo "牛客比赛 $1 的桥接器尚未就绪：$url" >&2
  exit 1
fi
# ICPC Tools keys its local cache by the user argument. Use a separate cache for
# each bridge instance and screen, so a fresh window never reads stale tokens.
instance=$(awk 'tolower($1)=="x-nowcoder-feed-instance:" {sub(/\r$/, "", $2); print $2}' <<< "$headers")
if [[ ! $instance =~ ^[0-9]+$ ]]; then
  echo "牛客桥接器响应缺少实例编号：$url" >&2
  exit 1
fi
exec ./standalone.sh "$url" "presentation-$instance-${2:-scoreboard}-${3:-1}" local \
  --display "${3:-1}" -p "${presentations[@]}"
