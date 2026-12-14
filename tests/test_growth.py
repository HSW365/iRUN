import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from growth import rank

class GrowthTests(unittest.TestCase):
    def test_rank(self):
        def row(angle, leads):
            return dict(platform="instagram", angle=angle, views="1000", shares="2", saves="2", follows="5", qualified_leads=str(leads), sales="0")
        result = rank([row("education", 3)]*3 + [row("promo", 0)]*3 + [row("small", 10)])
        self.assertEqual([r["angle"] for r in result["ranked"]], ["education", "promo"])
    def test_missing(self):
        self.assertEqual(rank([{"platform":"instagram","angle":"x"}])["rejected_rows"], 1)
    def test_empty(self):
        self.assertEqual(rank([])["ranked"], [])

if __name__ == "__main__":
    unittest.main()
