import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import empire


class EmpireTests(unittest.TestCase):
    def test_only_active_owner_company(self):
        base = {"plan": "comp", "status": "active", "source_url": "https://hsw365.net"}
        self.assertTrue(empire.is_owner_company(base))
        for change in [{"plan": "elite"}, {"status": "paused"},
                       {"source_url": "https://hsw365.net.evil.example"},
                       {"source_url": "https://hsw365.net@evil.example"},
                       {"source_url": None}]:
            self.assertFalse(empire.is_owner_company(dict(base, **change)))

    def test_catalog_plan_is_draft(self):
        plan = empire.build_plan(empire.load_catalog(), "2026-12-08")
        self.assertEqual(plan["date"], "2026-12-08")
        self.assertEqual(plan["status"], "draft")
        self.assertEqual(len(plan["tasks"]), 8)
        self.assertTrue(all(t["requires_owner_approval"] and t["status"] == "draft" for t in plan["tasks"]))
        self.assertTrue(all(v is None for v in plan["metrics"].values()))
        self.assertEqual({p["id"] for p in plan["offers"]}, set(empire.FOCUS))

    def test_missing_catalog_offer_not_invented(self):
        plan = empire.build_plan([{"id": "operator", "name": "iRun"}])
        self.assertEqual([p["id"] for p in plan["offers"]], ["operator"])
        self.assertTrue(all(set(t["offers"]) <= {"operator"} for t in plan["tasks"]))


if __name__ == "__main__":
    unittest.main()
