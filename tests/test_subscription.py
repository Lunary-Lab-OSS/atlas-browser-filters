import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build import build

spec = importlib.util.spec_from_file_location("subscription", ROOT / "scripts/publish-subscription.py")
subscription = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subscription)


class SubscriptionTests(unittest.TestCase):
    def test_canonical_output_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build("v0.1.0", dist=root)
            self.assertEqual(subscription.validate(root, "v0.1.0"), (root / "mobile-app-nags.txt").read_bytes())
            (root / "mobile-app-nags.txt").write_text("untrusted")
            with self.assertRaises(ValueError):
                subscription.validate(root, "v0.1.0")

    def test_wrong_version_and_unexpected_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build("v0.1.0", dist=root)
            with self.assertRaises(ValueError):
                subscription.validate(root, "v0.2.0")
            (root / "unexpected.txt").write_text("not part of release")
            with self.assertRaises(ValueError):
                subscription.validate(root, "v0.1.0")

    def test_refuses_rollback_before_pull(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            (output / "release.json").write_text(json.dumps({"version": "v0.2.0", "digest": "sha256:" + "a" * 64}))
            with patch.object(subscription, "oras", side_effect=["v0.1.0", json.dumps({"digest": "sha256:" + "b" * 64})]) as call:
                with self.assertRaisesRegex(ValueError, "rollback"):
                    subscription.publish(output)
                self.assertEqual(call.call_count, 2)


if __name__ == "__main__":
    unittest.main()
