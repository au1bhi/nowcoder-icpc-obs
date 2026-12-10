#!/usr/bin/env bash
set -euo pipefail

contest=${1:-142750}
directory=$(dirname "$(realpath "$0")")
pids=()
stop_feeds() {
  if (( ${#pids[@]} )); then
    kill "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
  fi
}
trap stop_feeds EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

base_display=${NOWCODER_OBS_BASE_DISPLAY:-195}
base_port=${NOWCODER_OBS_BASE_PORT:-17660}
if [[ ! $base_display =~ ^[0-9]{1,5}$ || ! $base_port =~ ^[0-9]{1,5}$ ]] ||
   (( 10#$base_port < 1024 || 10#$base_port > 65533 )); then
  echo "显示器编号须为数字，本机端口起点须在 1024–65533 之间。" >&2
  exit 2
fi
screens=(scoreboard queue clock)
for i in "${!screens[@]}"; do
  NOWCODER_OBS_DISPLAY=":$((10#$base_display + i))" NOWCODER_OBS_PORT="$((10#$base_port + i))" \
    "$directory/obs-feed.sh" "$contest" "${screens[i]}" &
  pids+=("$!")
done
# If a sender stops unexpectedly, let systemd restart the group.
wait -n "${pids[@]}" || exit 1
exit 1
