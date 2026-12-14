import csv
import tempfile
import unittest
from pathlib import Path
from mango_bridge import selected_rows, draft, loopback_url

class MangoBridgeTests(unittest.TestCase):
    def test_review_required(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "leads.csv"
            path.write_text("company,phone,contact,reviewed,do_not_contact\nExample,+12025550123,,yes,no\nBlocked,+12025550124,,yes,yes\nUnreviewed,+12025550125,,no,no\n")
            self.assertEqual([r["company"] for r in selected_rows(path)], ["Example"])
    def test_no_remote_endpoint(self):
        with self.assertRaises(ValueError):
            loopback_url("https://example.com")
    def test_draft(self):
        self.assertIn("HSW365", draft("HVAC"))
