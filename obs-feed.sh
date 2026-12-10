#!/usr/bin/env bash
set -euo pipefail

contest=${1:-142750}
screen=${2:-rotate}
port=${NOWCODER_OBS_PORT:-17660}
display=${NOWCODER_OBS_DISPLAY:-:195}
xvfb=${XVFB_BIN:-Xvfb}
ffmpeg=${FFMPEG_BIN:-ffmpeg}
for command in "$xvfb" "$ffmpeg" xdpyinfo xwininfo xauth mcookie; do
  if ! command -v "$command" >/dev/null; then
    echo "找不到命令：$command" >&2
    exit 1
  fi
done
directory=$(dirname "$(realpath "$0")")
if [[ ! $display =~ ^:[0-9]+$ ]]; then
  echo "无效的本地 X11 显示编号：$display" >&2
  exit 2
fi
if [[ -e "/tmp/.X${display#:}-lock" || -S "/tmp/.X11-unix/X${display#:}" ]]; then
  echo "虚拟显示器已被占用：$display" >&2
  exit 1
fi

runtime=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/nowcoder-obs.XXXXXX")
xvfb_pid=
presenter_pid=
encoder_pid=
cleanup() {
  [[ -z $encoder_pid ]] || kill "$encoder_pid" 2>/dev/null || true
  [[ -z $presenter_pid ]] || kill "$presenter_pid" 2>/dev/null || true
  [[ -z $xvfb_pid ]] || kill "$xvfb_pid" 2>/dev/null || true
  rm -f -- "$runtime/Xauthority"
  find "$runtime/java" -depth -delete
  rmdir -- "$runtime"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

mkdir "$runtime/java"
export DISPLAY=$display XAUTHORITY="$runtime/Xauthority"
unset WAYLAND_DISPLAY
export XDG_SESSION_TYPE=x11
touch "$XAUTHORITY"
chmod 600 "$XAUTHORITY"
printf 'add %s . %s\n' "$DISPLAY" "$(mcookie)" | xauth -q -f "$XAUTHORITY"
"$xvfb" "$DISPLAY" -auth "$XAUTHORITY" -nolisten tcp -noreset -screen 0 1920x1080x24 &
xvfb_pid=$!
for _ in {1..30}; do
  if xdpyinfo >/dev/null 2>&1; then break; fi
  kill -0 "$xvfb_pid"
  sleep 0.2
done
xdpyinfo >/dev/null

# ICPC Tools 2.7.1444 can race when simultaneous clients create a shared cache.
JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:+$JAVA_TOOL_OPTIONS }\"-Djava.io.tmpdir=$runtime/java\"" \
  "$directory/show.sh" "$contest" "$screen" 1 &
presenter_pid=$!
for _ in {1..50}; do
  if xwininfo -root -tree | awk '/Presentations - / {found=1} END {exit !found}'; then break; fi
  kill -0 "$presenter_pid"
  sleep 0.2
done
xwininfo -root -tree | awk '/Presentations - / {found=1} END {exit !found}'

"$ffmpeg" -nostdin -hide_banner -loglevel warning \
  -f x11grab -framerate 30 -video_size 1920x1080 -draw_mouse 0 -i "${DISPLAY}.0" \
  -an -c:v libx264 -threads 4 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
  -crf 20 -g 30 -x264-params repeat-headers=1 -f mpegts "udp://127.0.0.1:${port}?pkt_size=1316" &
encoder_pid=$!
wait -n "$presenter_pid" "$encoder_pid" "$xvfb_pid"
