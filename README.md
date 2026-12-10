# Nowcoder → ICPC Tools → OBS

将牛客公开 ACM 赛制比赛接入 ICPC Tools。Presenter 展示榜单、评测队列和比赛时钟，Resolver 在赛后揭晓封榜提交。需要直播时，可以将三个画面作为独立视频源导入 OBS，手动切换或重新排版。

This project turns public Nowcoder ACM contest data into an ICPC Contest API feed. It includes an editable OBS scene collection and a Linux pipeline for feeding Presenter views to OBS.

```mermaid
flowchart LR
    N["牛客公开比赛数据"] --> B["Python 桥接器"]
    B --> P["ICPC Presenter"]
    B -->|"赛后 NDJSON"| R["ICPC Resolver"]
    P -->|"三个本机视频源"| O["OBS 导播"]
```

## 安装

桥接器使用 **Python 3.10+** 标准库，由 **uv** 管理解释器、依赖和虚拟环境。分别下载并解压 Presenter 和 Resolver。展示脚本按 **ICPC Tools 2.7.1444** 的画面编号配置，OBS 导播验证于 Ubuntu 24.04 和 OBS Studio 33。 [ICPC Tools 官网](https://tools.icpc.global/)

```bash
git clone https://github.com/au1bhi/nowcoder-icpc-obs.git
cd nowcoder-icpc-obs
uv sync
export ICPC_PRESENTER_DIR="$HOME/icpctools/presentation"
```

`uv sync` 按 `uv.lock` 在项目内创建 `.venv`。本项目只用标准库，没有第三方依赖；新增依赖用 `uv add 包名`，开发依赖用 `uv add --dev 包名`。还没装 uv 时先执行：

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

将 `ICPC_PRESENTER_DIR` 改成包含 `standalone.sh` 的 Presentation Client 目录。ICPC Tools 需要 Java。只跑桥接器和导出，无需安装 OBS、FFmpeg 或 Xvfb。Linux 下要运行 OBS 视频发送器，可安装这些依赖。

```bash
sudo apt install default-jre curl xvfb xauth x11-utils util-linux ffmpeg fonts-noto-cjk
```

FFmpeg 需要 `x11grab` 输入和 `libx264` 编码器。可用 `FFMPEG_BIN` 和 `XVFB_BIN` 指定二进制路径。如需为 ICPC Tools 指定中文字体，可将 `ICPC_FONT` 设为本地字体文件路径。

## 同步比赛和展示

在第一个终端启动桥接器。下面用已结束的公开赛 `142750` 演示。接入正式比赛时传入对应的 ID 或牛客比赛链接。 [牛客示例赛](https://ac.nowcoder.com/acm/contest/142750)

```bash
uv run python bridge.py 142750
```

题目、正式榜和比赛提交公开后，桥接器会同步提交时间、评测状态和结果。在运行中的比赛里，每轮结束后默认等待 12 秒再更新。Presenter 读取本机 Contest API。

```bash
# 在另一个终端设置同一 Presenter 目录
export ICPC_PRESENTER_DIR="$HOME/icpctools/presentation"
./show.sh 142750 rotate
```

`rotate` 会轮播榜单、队列和时钟，也可以换成 `scoreboard`、`queue` 或 `clock`。第三个参数是显示器编号。默认桥接地址为 `http://127.0.0.1:8766/api/contests/nowcoder-142750`。如果修改 `bridge.py --port`，同时为展示脚本设置 `NOWCODER_ICPC_PORT`。

## 赛后滚榜

桥接器收到完整的已公开赛果后，会在 `data/nowcoder-比赛ID/event-feed.ndjson` 写出 Resolver 文件。历史比赛可用 `--once` 导出后退出。对未封榜的示例赛，可加 `--freeze-minutes 90` 演示赛后揭晓。

```bash
uv run python bridge.py 142750 --once --freeze-minutes 90
~/icpctools/resolver/resolver.sh "$PWD/data/nowcoder-142750-freeze90/event-feed.ndjson"
```

将 Resolver 路径改成实际解压位置。在 Resolver 中用右方向键向前，左方向键向后。

## OBS 导播与直播

先生成可导入的 OBS 场景集合。

```bash
uv run python obs/make_scene.py --title "牛客 ACM 比赛"
```

设置好 `ICPC_PRESENTER_DIR` 后，用会话启动器打开 OBS。它会启动本场比赛的桥接和三路视频源，等 OBS 退出后自动停止这些后台进程。使用前先退出已打开的 OBS 实例。

```bash
# 原生 OBS
uv run python obs_session.py 142750

# Flatpak OBS
uv run python obs_session.py 142750 --obs-command flatpak run com.obsproject.Studio
```

1. 在 OBS 选择「场景集合 → 导入」，打开 `build/Nowcoder-Control.json`，再切换到「牛客 · 导播」。
2. 在「设置 → 视频」将画布和输出设为 **1920×1080、30 FPS**。左下角可手动切换「三画面」「榜单」「评测队列」「比赛时钟」。
3. 在「三画面」里，榜单居左，评测队列和时钟居右。选中画面源后可拖动、缩放，按住 Alt 拖边可裁切。标题和各区标签为可编辑的文字源。底图引用仓库里的 PNG，移动仓库后可重新生成场景文件，或在 OBS 里更新底图路径。
4. 如需推到 B 站，在 OBS「设置 → 直播」选择「哔哩哔哩直播 - RTMP」，将 B 站直播中心给出的推流码填写到本机 OBS。如果需要使用指定服务器地址，选择「自定义」。确认观众应看到的画面后，在 OBS 开始直播，并在直播间核对。 [B 站直播中心](https://link.bilibili.com/p/center/index#/my-room/start-live)

默认三路分别发送到本机 UDP **17660–17662**。如需避开端口冲突，启动脚本时设置 `NOWCODER_OBS_BASE_PORT`，同时给场景生成器传入相同的 `--base-port`。虚拟显示器编号默认从 `:195` 开始，可用 `NOWCODER_OBS_BASE_DISPLAY` 修改。发送器只采集虚拟显示器里的 Presenter 画面，麦克风可在 OBS 单独添加。

一组经过 OBS 本地录制验证的输出设置为 **H.264、恒定 5000 kbps、关键帧 2 秒、AAC 160 kbps / 48 kHz**。本地录制可选择 MKV。编码器可按设备在 OBS 中选用硬件 H.264 或 x264。

### 手动启动与停止

也可以在两个终端分别运行 `uv run python bridge.py 142750` 和 `./obs-feeds.sh 142750`，再单独打开 OBS。这种方式下，退出 OBS 后要在两个终端分别按 Ctrl+C。三路 FFmpeg 会持续采集和编码，直到视频发送器停止。

如果曾用 `systemd-run --user` 按本机示例创建过这两个服务，可以这样停止。

```bash
systemctl --user stop nowcoder-obs-feed.service nowcoder-icpc-demo.service
```

## 数据范围

- 仅支持牛客公开的 ACM 罚时赛制。统计采用正式榜和比赛时间内的提交。封榜时暂缓发布封榜后的判题结果。
- 牛客公开状态查询实测会将单个查询截在约 200 条。遇到上限时会按题拆分查询，并用本次运行中连续采集的记录补齐。缺少连续历史时会报出缺口。可以用牛客主办方的「导出滚榜数据」处理这种情况。 [牛客滚榜指南](https://ac.nowcoder.com/discuss/1643010)
- 公开接口给出提交时间和结果，但没有单独的判题时间和测试点数量。归档用提交时间填充判题时间字段，Resolver 可能提示缺少测试点数量。
- ICPC Tools 按整分钟计罚时，牛客按秒计。接近的名次以牛客正式榜为准。历史公开赛已实测，开赛时的判题变化与封榜流程使用模拟数据验证。

## 开发验证

```bash
uv run python -m unittest discover -s tests -v
for script in show.sh obs-feed.sh obs-feeds.sh; do bash -n "$script"; done
```

代码和布局素材使用 [MIT License](LICENSE)。牛客、ICPC Tools 和 OBS Studio 是独立项目。
