import json
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
class RulesTests(unittest.TestCase):
    def test_rules_are_narrow(self):
        rules = [s for s in (ROOT / "filters/mobile-app-nags.txt").read_text().splitlines() if s and not s.startswith("!")]
        self.assertEqual(len(rules), len(set(rules)))
        self.assertEqual(set(rules), {
            "reddit.com###open-app-header-cta",
            'instagram.com##:is(button,[role="button"]):has-text(/^Open Instagram$/)',
        })
    def test_subscriptions(self):
        data = json.loads((ROOT / "subscriptions.json").read_text())
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["filtering_mode"], "complete")
        self.assertEqual({x["url"] for x in data["lists"]}, {
            f"https://filters.adtidy.org/extension/ublock/filters/{n}.txt" for n in (19, 20, 21)
        })
