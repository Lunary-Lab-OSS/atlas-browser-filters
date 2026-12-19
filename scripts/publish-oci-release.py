#!/usr/bin/env python3
"""Publish the release asset set to the exact approved GHCR package as one OCI artifact (oras).

The tag is immutable: an existing tag is reported, never overwritten, so a
digest pinned by consumers (atlas-dotfiles) keeps resolving to the same bytes.
The output must be public. Initial creation can be private until the owner explicitly changes that package only; the job remains incomplete until anonymous digest retrieval succeeds.

Usage:
  publish-oci-release.py DIST_DIR [FILE ...]
    FILE defaults to the release asset set asserted by upload-release-assets.py.

Env:
  GITHUB_REF_NAME   tag, e.g. v1.53.0
  GHCR_USER         registry username
  GHCR_TOKEN        token with write:packages
  ORAS_BIN          use this oras binary instead of the mise.lock pin
  GITHUB_STEP_SUMMARY  digest is appended here when set
  ATLAS_DRY_RUN     1 = print the push plan, no network
  OCI_BOOTSTRAP_PACKAGE  1 = allow the first push that creates the package
                    (operator only; the default refuses to publish into a
                    package whose visibility cannot be checked first)

Writes DIST_DIR/oci-artifact.json with the reference and digest.
Exit codes: 0 ok, 2 missing assets, 1 install, registry or visibility failure.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ORAS_TOOL = "aqua:oras-project/oras"
DEFAULT_REPOSITORY = "ghcr.io/lunary-lab-oss/atlas-browser-filters"
ARTIFACT_TYPE = "application/vnd.lunary-lab-oss.atlas-browser-filters.release.v1"
MEDIA_TYPES = {".txt": "text/plain", ".json": "application/json"}
MISE_PLATFORMS = {
    ("Linux", "x86_64"): "linux-x64",
    ("Linux", "aarch64"): "linux-arm64",
    ("Darwin", "x86_64"): "macos-x64",
    ("Darwin", "arm64"): "macos-arm64",
}


class PublishError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def release_asset_names(version: str) -> list[str]:
    return ["mobile-app-nags.txt", "subscriptions.json", "release-manifest.json"]


def mise_platform() -> str:
    key = (platform.system(), platform.machine())
    if key not in MISE_PLATFORMS:
        raise PublishError(f"no oras pin for platform {key}")
    return MISE_PLATFORMS[key]


def platform_pin_fields(lock_text: str, mise_os: str) -> dict[str, str]:
    key = re.escape(f'"platforms.{mise_os}"')
    tool = re.escape(f'tools."{ORAS_TOOL}"')
    table = re.search(rf"^\[{tool}\.{key}\]\n((?:[^\[\n].*\n?)*)", lock_text, re.MULTILINE)
    inline = re.search(rf"^{key}\s*=\s*\{{(.*)\}}", lock_text, re.MULTILINE)
    if table:
        body = table.group(1)
    elif inline and f'[[tools."{ORAS_TOOL}"]]' in lock_text:
        body = inline.group(1)
    else:
        return {}
    return dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', body))


def locked_oras(lock_path: Path, mise_os: str) -> tuple[str, str]:
    lock_text = lock_path.read_text()
    if f'[[tools."{ORAS_TOOL}"]]' not in lock_text:
        raise PublishError(f"{lock_path} has no {ORAS_TOOL} entry")
    pin = platform_pin_fields(lock_text, mise_os)
    if not pin.get("url") or not re.fullmatch(r"sha256:[0-9a-f]{64}", pin.get("checksum", "")):
        raise PublishError(f"{lock_path} has no sha256 pin for {ORAS_TOOL} on {mise_os}")
    return pin["url"], pin["checksum"].removeprefix("sha256:")


def verified_download(url: str, sha256: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as resp:
        payload = resp.read()
    actual = hashlib.sha256(payload).hexdigest()
    if actual != sha256:
        raise PublishError(f"oras sha256 mismatch: expected {sha256}, got {actual}")
    return payload


def install_oras(lock_path: Path, bin_dir: Path) -> Path:
    url, sha256 = locked_oras(lock_path, mise_platform())
    archive = bin_dir / "oras.tar.gz"
    archive.write_bytes(verified_download(url, sha256))
    binary = bin_dir / "oras"
    with tarfile.open(archive) as tar:
        binary.write_bytes(tar.extractfile(tar.getmember("oras")).read())
    binary.chmod(0o755)
    return binary


def oras(binary: Path, args: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run([str(binary), *args], text=True, capture_output=True, **kwargs)


def registry_host(repository: str) -> str:
    return repository.split("/", 1)[0]


def login(binary: Path, config: Path, repository: str, user: str, token: str) -> None:
    result = oras(
        binary,
        [
            "login",
            registry_host(repository),
            "--registry-config",
            str(config),
            "--username",
            user,
            "--password-stdin",
        ],
        input=token,
    )
    if result.returncode != 0:
        raise PublishError(f"oras login failed: {result.stderr.strip()}")


def existing_digest(binary: Path, config: Path, reference: str) -> str | None:
    result = oras(
        binary, ["manifest", "fetch", "--registry-config", str(config), "--descriptor", reference]
    )
    if result.returncode == 0:
        return json.loads(result.stdout)["digest"]
    if result.stderr.strip().endswith(": not found"):
        return None
    raise PublishError(f"cannot tell whether {reference} exists: {result.stderr.strip()}")


def push_arguments(reference: str, files: list[str], version: str) -> list[str]:
    args = [
        "push",
        reference,
        "--artifact-type",
        ARTIFACT_TYPE,
        "--annotation",
        f"org.opencontainers.image.version={version}",
        "--annotation",
        "org.opencontainers.image.title=atlas-browser-filters",
        "--format",
        "go-template={{.digest}}",
    ]
    return args + [f"{name}:{MEDIA_TYPES[Path(name).suffix]}" for name in files]


def push(binary: Path, config: Path, dist: Path, args: list[str]) -> str:
    result = oras(binary, [*args[:2], "--registry-config", str(config), *args[2:]], cwd=dist)
    if result.returncode != 0:
        raise PublishError(f"oras push failed: {result.stderr.strip()}")
    return result.stdout.strip()


def package_visibility(repository: str, token: str) -> str | None:
    _, org, package = repository.split("/", 2)
    url = f"https://api.github.com/orgs/{org}/packages/container/{package}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "atlas-agent/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)["visibility"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise PublishError(f"cannot read GHCR package visibility: HTTP {exc.code}") from exc


def assert_visibility(repository: str, token: str, *, bootstrap: bool = False) -> None:
    visibility = package_visibility(repository, token)
    if visibility == "public" or (bootstrap and visibility in (None, "private")):
        return
    raise PublishError(f"{repository}: public visibility required; owner may set only this package public")


def verify_pulled(binary: Path, config: Path, reference: str, dist: Path, files: list[str]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        result = oras(binary, ["pull", "--registry-config", str(config), "--output", tmp, reference])
        if result.returncode != 0:
            raise PublishError("digest pull failed")
        if {p.name for p in target.iterdir()} != set(files):
            raise PublishError("unexpected artifact entries")
        for name in files:
            actual = target / name
            if actual.is_symlink() or not actual.is_file() or actual.read_bytes() != (dist / name).read_bytes():
                raise PublishError("published content differs from canonical release")


def record(dist: Path, reference: str, digest: str, pushed: bool, files: list[str]) -> None:
    # OCI image-spec 1.1.1 descriptor grammar, including extension algorithms.
    if not isinstance(digest, str) or not re.fullmatch(
        r"[a-z0-9]+(?:[+._-][a-z0-9]+)*:[a-zA-Z0-9=_-]+", digest
    ):
        raise PublishError("invalid OCI artifact digest")
    algorithm, encoded = digest.split(":", 1)
    size = {"sha256": 64, "sha384": 96, "sha512": 128}.get(algorithm)
    if size is not None and not re.fullmatch(rf"[a-f0-9]{{{size}}}", encoded):
        raise PublishError("invalid OCI artifact digest")
    pinned = f"{reference.rsplit(':', 1)[0]}@{digest}"
    document = {
        "reference": reference,
        "digest": digest,
        "pinned": pinned,
        "pushed": pushed,
        "files": files,
    }
    (dist / "oci-artifact.json").write_text(json.dumps(document, indent=2) + "\n")
    line = f"{'pushed' if pushed else 'already published'} {reference} -> {pinned}"
    print(line, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as out:
            out.write(f"OCI artifact: `{pinned}` ({reference})\n")


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise PublishError(f"{name} is required")
    return value


def selected_files(dist: Path, requested: list[str], version: str) -> list[str]:
    names = release_asset_names(version)
    if requested and requested != names:
        raise PublishError("release must contain only the exact approved asset set")
    missing = [n for n in names if (dist / n).is_symlink() or not (dist / n).is_file()]
    if missing:
        raise PublishError(f"missing release assets in {dist}: {missing}", code=2)
    unsupported = [n for n in names if Path(n).suffix not in MEDIA_TYPES]
    if unsupported:
        raise PublishError(f"only .txt and .json assets are published: {unsupported}", code=2)
    if "release-manifest.json" not in names:
        raise PublishError("release-manifest.json must be part of the artifact", code=2)
    return names


def publish(dist: Path, requested: list[str]) -> None:
    tag = required_env("GITHUB_REF_NAME")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise PublishError(f"GITHUB_REF_NAME must be a v* tag, got {tag!r}")
    repository = DEFAULT_REPOSITORY
    if os.environ.get("OCI_REPOSITORY", repository) != repository:
        raise PublishError("unapproved release repository")
    reference = f"{repository}:{tag}"
    files = selected_files(dist, requested, tag[1:])
    # Reconstruct the approved public output independently before any registry request.
    from build import build
    with tempfile.TemporaryDirectory() as tmp:
        canonical = Path(tmp)
        build(tag, dist=canonical)
        if any((dist / name).read_bytes() != (canonical / name).read_bytes() for name in files):
            raise PublishError("public output does not match canonical sanitized build")
    args = push_arguments(reference, files, tag[1:])
    if os.environ.get("ATLAS_DRY_RUN") == "1":
        print("[dry-run] oras " + " ".join(args))
        return
    user, token = required_env("GHCR_USER"), required_env("GHCR_TOKEN")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        binary = (
            Path(os.environ["ORAS_BIN"])
            if os.environ.get("ORAS_BIN")
            else install_oras(REPO_ROOT / "mise.lock", work)
        )
        config = work / "registry-config.json"
        bootstrap = tag == "v0.1.0" and os.environ.get("OCI_BOOTSTRAP_PACKAGE") == "1"
        assert_visibility(repository, token, bootstrap=bootstrap)
        login(binary, config, repository, user, token)
        digest = existing_digest(binary, config, reference)
        pushed = digest is None
        if pushed:
            digest = push(binary, config, dist, args)
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
            raise PublishError("invalid published digest")
        pinned = f"{repository}@{digest}"
        verify_pulled(binary, config, pinned, dist, files)
        # First creation may be private. Preserve the immutable tag and fail until
        # the owner flips this exact package. On retry, verify the existing bytes.
        assert_visibility(repository, token)
        anonymous = work / "anonymous.json"
        anonymous.write_text('{"auths": {}}')
        verify_pulled(binary, anonymous, pinned, dist, files)
        record(dist, reference, digest, pushed, files)


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        publish(Path(sys.argv[1]), sys.argv[2:])
    except PublishError as exc:
        print(f"::error::{exc}", flush=True)
        sys.exit(exc.code)


if __name__ == "__main__":
    main()
