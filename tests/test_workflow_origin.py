"""Same-named mirrors must never run the committed GitHub-only workflow jobs."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GITHUB_ONLY = "github.server_url == 'https://github.com'"
RELEASE_REPO = "github.repository == 'Lunary-Lab-OSS/atlas-browser-filters'"


class WorkflowOriginTests(unittest.TestCase):
    def test_all_workflow_jobs_are_github_host_fenced(self):
        workflows = ROOT / ".github" / "workflows"
        self.assertEqual({p.name for p in workflows.glob("*.yml")}, {"validate.yml", "release.yml"})
        for name, expected in {
            "validate.yml": {"filters"},
            "release.yml": {"release", "subscription"},
        }.items():
            text = (workflows / name).read_text()
            jobs = re.findall(r"^  ([a-z_]+):\n    if: ([^\n]+)\n", text.split("\njobs:\n", 1)[1], re.M)
            self.assertEqual({job for job, _ in jobs}, expected)
            for _, condition in jobs:
                self.assertEqual(condition, GITHUB_ONLY if name == "validate.yml" else GITHUB_ONLY + " && " + RELEASE_REPO)


if __name__ == "__main__":
    unittest.main()
