import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from tiktok_growth import report, collect

class GrowthTests(unittest.TestCase):
    def test_rank_and_delta(self):
        def video(id, shares):
            return dict(id=id, view_count=1000, like_count=20, comment_count=2, share_count=shares)
        r = report({"follower_count": 120}, [video("a", 3), video("b", 8), {"id": "missing"}],
                   {"profile": {"follower_count": 100}})
        self.assertEqual(r["follower_change_since_previous_snapshot"], 20)
        self.assertEqual([v["id"] for v in r["ranked_videos"]], ["b", "a"])
    def test_unknown(self):
        self.assertIsNone(report({}, [])["follower_change_since_previous_snapshot"])
    def test_pagination_dedup(self):
        class Response:
            def __init__(self, data): self.data = data
            def raise_for_status(self): pass
            def json(self): return {"data": self.data, "error": {"code": "ok"}}
        class Session:
            def request(self, method, url, **kwargs):
                if method == "GET": return Response({"user":{"follower_count":10}})
                if "cursor" not in kwargs["json"]: return Response({"videos":[{"id":"1"}], "has_more":True, "cursor":2})
                return Response({"videos":[{"id":"1"},{"id":"2"}], "has_more":False})
        profile, videos = collect(Session(), "test")
        self.assertEqual(len(videos), 2)

if __name__ == "__main__":
    unittest.main()
