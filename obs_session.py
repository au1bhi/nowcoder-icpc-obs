#!/usr/bin/env python3
"""Run one contest's local video feeds for the lifetime of an OBS session."""
import argparse
from contextlib import ExitStack
import http.client
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time

from bridge import contest_id

ROOT = Path(__file__).resolve().parent


def stop_group(process):
    """Stop the children as well as the wrapper that started them."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        process.wait()
        return

    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        process.poll()
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)

    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def start_background(stack, command, env=None):
    process = subprocess.Popen(command, env=env, start_new_session=True)
    stack.callback(stop_group, process)
    return process


def wait_for_contest(process, port, contest):
    path = f"/api/contests/nowcoder-{contest}"
    while process.poll() is None:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            connection.request("GET", path)
            with connection.getresponse() as response:
                response.read()
                if response.status == 200 and response.getheader("X-Nowcoder-Feed-Instance"):
                    return
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(0.2)
    raise RuntimeError(f"比赛桥接已退出（{process.returncode}），请检查上方输出")


def run_session(args):
    obs_command = args.obs_command if args.obs_command is not None else ["obs"]
    if not obs_command or not shutil.which(obs_command[0]):
        raise ValueError("找不到 OBS 启动命令，请使用 --obs-command 指定")
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", args.port))
        except OSError as error:
            raise OSError(f"无法使用本机端口 {args.port}，请停止已有桥接或换一个端口") from error

    bridge_command = [sys.executable, str(ROOT / "bridge.py"), args.contest, "--port", str(args.port)]
    if args.freeze_minutes is not None:
        bridge_command.extend(["--freeze-minutes", str(args.freeze_minutes)])

    with ExitStack() as background:
        bridge = start_background(background, bridge_command)
        wait_for_contest(bridge, args.port, args.contest)
        env = dict(os.environ, NOWCODER_ICPC_PORT=str(args.port))
        start_background(background, [str(ROOT / "obs-feeds.sh"), args.contest], env=env)
        # Leave OBS in control of closing a recording or external stream.
        return subprocess.Popen(obs_command, start_new_session=True).wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contest", type=contest_id)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--freeze-minutes", type=int)
    parser.add_argument("--obs-command", nargs=argparse.REMAINDER,
                        help="OBS command with arguments, for example flatpak run com.obsproject.Studio")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port 须在 1–65535 之间")

    def stop_on_term(_signum, _frame):
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, stop_on_term)
    try:
        return run_session(args)
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
