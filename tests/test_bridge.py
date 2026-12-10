import json
import unittest
from unittest.mock import patch

from bridge import Feed, Nowcoder


class MockNowcoder(Nowcoder):
    status = "等待评测"

    def get(self, path, **params):
        if path.endswith("/contest-info"):
            return {
                "startTime": 1_000_000, "endTime": 2_000_000, "isFinished": True,
                "name": "Test contest", "rankingVisible": True, "type": 0,
                "settingInfo": {"needRankFrozen": True, "rankFrozenMillisecond": 200_000},
            }
        if path.endswith("/problem-list"):
            return {"data": [{"problemId": 7, "index": "A", "title": "Test problem"}]}
        if path.endswith("/real-time-rank-data"):
            return {
                "basicInfo": {"pageCount": 1, "rankCount": 1, "rankType": "ICPC"},
                "rankData": [{"uid": 1, "userName": "Team"}],
            }
        return {
            "basicInfo": {"pageCount": 1, "statusCount": 2},
            "data": [
                {"submissionId": 1, "submitTime": 1_800_000, "userId": 1,
                 "problemId": 7, "statusMessage": self.status},
                {"submissionId": 2, "submitTime": 2_300_000, "userId": 1,
                 "problemId": 7, "statusMessage": "答案正确"},
            ],
        }


class BridgeTests(unittest.TestCase):
    def test_freeze_excludes_verdict_and_final_feed_excludes_post_contest_submissions(self):
        mock = MockNowcoder("1")
        feed = Feed()
        with patch("bridge.time.time_ns", return_value=1_800_000 * 1_000_000):
            done, objects = mock.snapshot(None)
        self.assertFalse(done)
        self.assertEqual(list(objects["submissions"]), ["1"])
        self.assertEqual(objects["judgements"], {})

        mock.status = "答案正确"
        with patch("bridge.time.time_ns", return_value=1_900_000 * 1_000_000):
            done, frozen = mock.snapshot(None)
        self.assertFalse(done)
        self.assertIn("frozen", frozen["state"][""])
        self.assertEqual(frozen["judgements"], {})
        feed.update(frozen)

        with patch("bridge.time.time_ns", return_value=2_001_000 * 1_000_000):
            done, final = mock.snapshot(None)
        self.assertTrue(done)
        self.assertEqual(final["judgements"]["1"]["judgement_type_id"], "AC")
        self.assertIn("finalized", final["state"][""])
        start = len(feed.events)
        feed.update(final)
        self.assertEqual([json.loads(event)["type"] for event in feed.events[start:]], ["judgements", "state"])
        after = len(feed.events)
        feed.update(final)
        self.assertEqual(len(feed.events), after)

    def test_capped_window_requires_overlap(self):
        upstream = Nowcoder("1")
        window = [{"submissionId": i, "problemId": 7} for i in range(50, 250)]
        upstream.pages = lambda *args, **kwargs: (window, {"statusCount": 200})
        upstream.observed = {
            str(i): {"submissionId": i, "problemId": 7} for i in range(100)
        }
        self.assertEqual(len(upstream.submissions({"7": {"label": "A"}})), 250)
        upstream.observed = {}
        with self.assertRaisesRegex(ValueError, "200"):
            upstream.submissions({"7": {"label": "A"}})
