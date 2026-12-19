"""Public publishing must only disclose the reviewed bytes to the exact registry."""
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build import build, canonical_assets
spec = importlib.util.spec_from_file_location("publisher", ROOT / "scripts/publish-oci-release.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
DIGEST = "sha256:" + "a" * 64
REPO = publisher.DEFAULT_REPOSITORY

class PublicReleaseTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.root = Path(self.work.name)
        self.addCleanup(self.work.cleanup)
        self.dist = self.root / "dist"
        build("v0.1.0", dist=self.dist)

    def test_source_comments_are_not_exported(self):
        shutil.copytree(ROOT / "filters", self.root / "filters")
        shutil.copyfile(ROOT / "subscriptions.json", self.root / "subscriptions.json")
        path = self.root / "filters/mobile-app-nags.txt"
        path.write_text(path.read_text() + "! confidential internal hostname\n")
        self.assertNotIn(b"confidential", canonical_assets(self.root)["mobile-app-nags.txt"])
        path.write_text(path.read_text() + "internal.example##.private\n")
        with self.assertRaises(ValueError):
            canonical_assets(self.root)

    def test_visibility_is_exact(self):
        for visibility in (None, "private", "internal"):
            with patch.object(publisher, "package_visibility", return_value=visibility):
                with self.assertRaises(publisher.PublishError):
                    publisher.assert_visibility(REPO, "test")
        with patch.object(publisher, "package_visibility", return_value="private"):
            publisher.assert_visibility(REPO, "test", bootstrap=True)
        with patch.object(publisher, "package_visibility", return_value="public"):
            publisher.assert_visibility(REPO, "test")

    def test_wrong_destination_and_tampered_asset_fail_before_network(self):
        with patch.dict(os.environ, {"GITHUB_REF_NAME":"v0.1.0","OCI_REPOSITORY":"ghcr.io/other/leak"}, clear=True):
            with self.assertRaises(publisher.PublishError):
                publisher.publish(self.dist, [])
        (self.dist / "mobile-app-nags.txt").write_text("secret")
        with patch.dict(os.environ, {"GITHUB_REF_NAME":"v0.1.0"}, clear=True):
            with self.assertRaises(publisher.PublishError):
                publisher.publish(self.dist, [])
        with self.assertRaises(publisher.PublishError):
            publisher.selected_files(self.dist, ["release-manifest.json"], "0.1.0")

    def test_existing_release_is_verified_anonymously_and_never_overwritten(self):
        env = {"GITHUB_REF_NAME":"v0.1.0", "GHCR_USER":"test", "GHCR_TOKEN":"placeholder", "ORAS_BIN":"/not-used"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(publisher, "package_visibility", return_value="public"), \
             patch.object(publisher, "login"), \
             patch.object(publisher, "existing_digest", return_value=DIGEST), \
             patch.object(publisher, "push") as push, \
             patch.object(publisher, "verify_pulled") as verify:
            publisher.publish(self.dist, [])
            push.assert_not_called()
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(verify.call_args.args[1].name, "anonymous.json")
            self.assertEqual(verify.call_args.args[2], REPO + "@" + DIGEST)
        self.assertTrue((self.dist / "oci-artifact.json").exists())

    def test_private_bootstrap_does_not_report_success(self):
        env = {"GITHUB_REF_NAME":"v0.1.0", "GHCR_USER":"test", "GHCR_TOKEN":"placeholder", "ORAS_BIN":"/not-used", "OCI_BOOTSTRAP_PACKAGE":"1"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(publisher, "package_visibility", side_effect=[None, "private"]), \
             patch.object(publisher, "login"), \
             patch.object(publisher, "existing_digest", return_value=None), \
             patch.object(publisher, "push", return_value=DIGEST), \
             patch.object(publisher, "verify_pulled") as verify:
            with self.assertRaises(publisher.PublishError):
                publisher.publish(self.dist, [])
            self.assertEqual(verify.call_count, 1)
        self.assertFalse((self.dist / "oci-artifact.json").exists())

if __name__ == "__main__":
    unittest.main()
