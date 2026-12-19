"""Build only the reviewed public filter data; never copy private metadata."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = {
    "reddit.com###open-app-header-cta",
    'instagram.com##:is(button,[role="button"]):has-text(/^Open Instagram$/)',
}
SUBSCRIPTIONS = {
    "schema_version": 1,
    "filtering_mode": "complete",
    "lists": [
        {"name": "AdGuard Mobile App Banners", "url": "https://filters.adtidy.org/extension/ublock/filters/20.txt"},
        {"name": "AdGuard Popups", "url": "https://filters.adtidy.org/extension/ublock/filters/19.txt"},
        {"name": "AdGuard Other Annoyances", "url": "https://filters.adtidy.org/extension/ublock/filters/21.txt"},
    ],
}

def canonical_assets(root: Path) -> dict[str, bytes]:
    # Only canonical release headers and reviewed rules are exported.
    rules = [line for line in (root / "filters/mobile-app-nags.txt").read_text().splitlines()
             if line and not line.startswith("!")]
    if len(rules) != len(RULES) or set(rules) != RULES:
        raise ValueError("unreviewed or duplicate public filter rule")
    subscriptions = json.loads((root / "subscriptions.json").read_text())
    if subscriptions != SUBSCRIPTIONS:
        raise ValueError("unreviewed public subscription metadata")
    return {
        "mobile-app-nags.txt": (
            "! Title: Atlas mobile app nags\n! Expires: 1 day\n" + "\n".join(sorted(rules)) + "\n"
        ).encode(),
        "subscriptions.json": (json.dumps(subscriptions, sort_keys=True, indent=2) + "\n").encode(),
    }

def build(version: str, root: Path = ROOT, dist: Path | None = None):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("release requires exact version")
    assets = canonical_assets(root)
    dist = dist or root / "dist"
    dist.mkdir(exist_ok=True)
    hashes = {}
    for name, content in assets.items():
        target = dist / name
        if target.is_symlink():
            raise ValueError("refusing symlink asset")
        target.write_bytes(content)
        hashes[name] = hashlib.sha256(content).hexdigest()
    manifest = dist / "release-manifest.json"
    if manifest.is_symlink():
        raise ValueError("refusing symlink manifest")
    manifest.write_text(json.dumps({"schema_version": 1, "version": version, "sha256": hashes}, sort_keys=True, indent=2) + "\n")

if __name__ == "__main__":
    build(sys.argv[1])
