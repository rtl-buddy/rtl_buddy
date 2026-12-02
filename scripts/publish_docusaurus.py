#!/usr/bin/env python3
"""Copy one Docusaurus build into the versioned GitHub Pages tree."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path


_VERSION_RE = re.compile(r"(?:dev|v[0-9]+)")
_REDIRECT = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Redirecting</title>
  <meta http-equiv="refresh" content="0; url=latest/">
  <script>window.location.replace("latest/" + location.search + location.hash)</script>
</head>
<body>Redirecting to <a href="latest/">latest documentation</a>...</body>
</html>
"""


def _replace_tree(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)


def _version_key(item: dict) -> tuple[int, int]:
    version = item["version"]
    if version == "dev":
        return (0, 0)
    return (1, -int(version[1:]))


def publish(
    build_dir: Path,
    pages_dir: Path,
    *,
    version: str,
) -> None:
    """Publish a build under the URL prefix it was compiled for."""
    build_dir = build_dir.resolve()
    pages_dir = pages_dir.resolve()
    if version != "latest" and not _VERSION_RE.fullmatch(version):
        raise ValueError(f"invalid documentation version: {version}")
    if not (build_dir / "index.html").is_file():
        raise ValueError(f"Docusaurus build has no index.html: {build_dir}")
    if not (pages_dir / ".git").exists():
        raise ValueError(f"pages directory is not a git worktree: {pages_dir}")

    manifest_path = pages_dir / "versions.json"
    versions = json.loads(manifest_path.read_text()) if manifest_path.exists() else []
    if version == "latest":
        stable = json.loads((build_dir / "agent/catalog.json").read_text())[
            "rtl_buddy_version"
        ]
        if not re.fullmatch(r"v[0-9]+", stable):
            raise ValueError(f"invalid stable major: {stable}")
        for filename in ("sitemap.xml", "llms.txt"):
            shutil.copy2(build_dir / filename, pages_dir / filename)
        (pages_dir / "index.html").write_text(_REDIRECT)
        for item in versions:
            item["aliases"] = []
        entry_version = stable
        aliases = ["latest"]
    else:
        entry_version = version
        aliases = next(
            (item["aliases"] for item in versions if item["version"] == version), []
        )

    _replace_tree(build_dir, pages_dir / version)
    (pages_dir / ".nojekyll").touch()
    versions = [item for item in versions if item["version"] != entry_version]
    versions.append(
        {"version": entry_version, "title": entry_version, "aliases": aliases}
    )
    versions.sort(key=_version_key)
    manifest_path.write_text(json.dumps(versions, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--pages-dir", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    publish(args.build_dir, args.pages_dir, version=args.version)


if __name__ == "__main__":
    main()
