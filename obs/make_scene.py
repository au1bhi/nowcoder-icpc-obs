#!/usr/bin/env python3
"""Generate a credential-free OBS scene collection for the local Presenter feeds."""
import argparse
import json
from pathlib import Path
from uuid import uuid4


CANVAS = (1920, 1080)
SCENES = ("三画面", "榜单", "评测队列", "比赛时钟")
COLLECTION = "牛客 · 导播"
ASSET = Path(__file__).with_name("live-layout.png")
DEFAULT_EXPORT = Path(__file__).resolve().parents[1] / "build" / "Nowcoder-Control.json"


def source(name, kind, settings, *, versioned_id=None):
    return {
        "name": name, "uuid": str(uuid4()), "id": kind, "versioned_id": versioned_id or kind,
        "settings": settings, "enabled": True, "muted": kind == "ffmpeg_source",
        "volume": 1.0, "balance": 0.5, "mixers": 0,
    }


def item(identifier, input_source, x, y, scale=1.0, *, crop_top=0, crop_bottom=0, locked=False):
    width, height = CANVAS
    return {
        "name": input_source["name"], "source_uuid": input_source["uuid"], "id": identifier,
        "visible": True, "locked": locked, "align": 5, "rot": 0.0,
        "pos": {"x": x, "y": y}, "pos_rel": {"x": (2 * x - width) / height, "y": (2 * y - height) / height},
        "scale": {"x": scale, "y": scale}, "scale_rel": {"x": scale, "y": scale},
        "scale_ref": {"x": width, "y": height},
        "crop_top": crop_top, "crop_bottom": crop_bottom, "crop_left": 0, "crop_right": 0,
        "bounds_type": 0, "scale_filter": "lanczos" if scale < 1 else "disable",
    }


def create_scene_collection(base_port, asset=ASSET, title="牛客 ACM 比赛"):
    media = []
    for offset, label in enumerate(SCENES[1:]):
        media.append(source(f"{label} · Presenter", "ffmpeg_source", {
            "is_local_file": False, "input_format": "mpegts",
            "input": (f"udp://127.0.0.1:{base_port + offset}"
                      "?localaddr=127.0.0.1&fifo_size=8192&overrun_nonfatal=1"),
            "restart_on_activate": False, "close_when_inactive": False,
            "buffering_mb": 2, "reconnect_delay_sec": 2, "clear_on_media_end": True,
        }))

    background = source("版式 · 底图", "image_source", {"file": str(asset.resolve())})
    combined = [
        item(1, background, 0, 0, locked=True),
        item(2, media[0], 54, 235, 0.65, crop_top=56),
        item(3, media[1], 1370, 214, 496 / 1920, crop_top=56),
        item(4, media[2], 1370, 725, 496 / 1920, crop_top=315, crop_bottom=276),
    ]
    labels = []
    for label, value, x, y, size in (
        ("标题", title, 57, 35, 53),
        ("榜单标签", "实时榜单", 54, 154, 31),
        ("评测队列标签", "评测队列", 1370, 154, 31),
        ("时钟标签", "比赛时钟", 1370, 594, 31),
    ):
        text = source(f"版式 · {label}", "text_ft2_source", {
            "text": value, "from_file": False,
            "font": {"face": "Noto Sans CJK SC", "style": "Bold", "size": size, "flags": 1},
            "color1": 0xFFF3F5F7, "color2": 0xFFF3F5F7,
        }, versioned_id="text_ft2_source_v2")
        labels.append(text)
        combined.append(item(len(combined) + 1, text, x, y, locked=True))

    all_items = [combined] + [[item(1, input_source, 0, 0)] for input_source in media]
    scenes = [
        source(name, "scene", {"id_counter": len(items), "custom_size": False, "items": items})
        for name, items in zip(SCENES, all_items)
    ]
    return {
        "name": COLLECTION, "sources": [*media, background, *labels, *scenes], "groups": [],
        "scene_order": [{"name": name} for name in SCENES],
        "current_scene": SCENES[0], "current_program_scene": SCENES[0], "transition_duration": 300,
        "resolution": {"x": CANVAS[0], "y": CANVAS[1]}, "version": 2,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_EXPORT)
    parser.add_argument("--title", default="牛客 ACM 比赛")
    parser.add_argument("--base-port", type=int, default=17660, help="first of the three local UDP ports")
    args = parser.parse_args()
    if not 1024 <= args.base_port <= 65533:
        parser.error("--base-port must be between 1024 and 65533")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    scene = create_scene_collection(args.base_port, title=args.title)
    args.output.write_text(json.dumps(scene, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
