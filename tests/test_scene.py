import unittest
from pathlib import Path

from obs.make_scene import SCENES, create_scene_collection


class SceneTests(unittest.TestCase):
    def test_combined_scene_uses_three_editable_local_feeds_and_valid_references(self):
        collection = create_scene_collection(18000, title="测试比赛")
        self.assertEqual([entry["name"] for entry in collection["scene_order"]], list(SCENES))
        sources = {source["uuid"]: source for source in collection["sources"]}
        combined = next(source for source in sources.values() if source["name"] == SCENES[0])
        media = []
        for entry in combined["settings"]["items"]:
            source = sources[entry["source_uuid"]]
            if source["id"] == "ffmpeg_source":
                self.assertFalse(entry["locked"])
                media.append(source["settings"]["input"])
            elif source["id"] == "image_source":
                self.assertTrue(Path(source["settings"]["file"]).is_file())
        self.assertEqual(len(media), 3)
        for offset, url in enumerate(media):
            self.assertTrue(url.startswith(f"udp://127.0.0.1:{18000 + offset}?"))
        self.assertTrue(any(s["settings"].get("text") == "测试比赛" for s in sources.values()))
