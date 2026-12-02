import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
SPEC = importlib.util.spec_from_file_location(
    "publish_docusaurus", REPO_ROOT / "scripts/publish_docusaurus.py"
)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
publish = MODULE.publish


def _build(path: Path, marker: str) -> Path:
    path.mkdir()
    (path / "index.html").write_text(marker)
    (path / "404.html").write_text(marker)
    (path / "llms.txt").write_text(marker)
    (path / "concepts/tests").mkdir(parents=True)
    (path / "concepts/tests/index.html").write_text(marker)
    (path / "agent").mkdir()
    (path / "agent/catalog.json").write_text(json.dumps({"rtl_buddy_version": "v6"}))
    (path / "assets/js").mkdir(parents=True)
    (path / "assets/js/main.js").write_text(marker)
    return path


def _pages(path: Path) -> Path:
    path.mkdir()
    (path / ".git").write_text("gitdir: elsewhere")
    (path / "v5").mkdir()
    (path / "v5/index.html").write_text("v5")
    (path / "versions.json").write_text(
        json.dumps(
            [
                {"version": "dev", "title": "dev", "aliases": []},
                {"version": "v5", "title": "v5", "aliases": ["latest"]},
            ]
        )
    )
    return path


def test_publish_preserves_old_versions_and_updates_latest(tmp_path):
    build = _build(tmp_path / "build", "v6")
    pages = _pages(tmp_path / "pages")

    stable = _build(tmp_path / "stable", "stable release")
    (stable / "sitemap.xml").write_text("stable URLs")
    (pages / "latest").mkdir()
    (pages / "latest/index.html").write_text("redirect to numbered build")
    publish(stable, pages, version="latest")
    publish(build, pages, version="v6")

    assert (pages / "v5/index.html").read_text() == "v5"
    assert (pages / "v6/index.html").read_text() == "v6"
    assert (pages / "latest/concepts/tests/index.html").read_text() == "stable release"
    assert (pages / "latest/assets/js/main.js").read_text() == "stable release"
    assert (pages / "sitemap.xml").read_text() == "stable URLs"
    assert (pages / "llms.txt").read_text() == "stable release"
    assert "latest/" in (pages / "index.html").read_text()
    versions = json.loads((pages / "versions.json").read_text())
    assert [item["version"] for item in versions] == ["dev", "v6", "v5"]
    assert next(item for item in versions if item["version"] == "v6")["aliases"] == [
        "latest"
    ]
    assert next(item for item in versions if item["version"] == "v5")["aliases"] == []


def test_publish_dev_does_not_replace_latest(tmp_path):
    build = _build(tmp_path / "build", "dev")
    pages = _pages(tmp_path / "pages")
    (pages / "latest").mkdir()
    (pages / "latest/index.html").write_text("stable")

    publish(build, pages, version="dev")

    assert (pages / "dev/index.html").read_text() == "dev"
    assert (pages / "latest/index.html").read_text() == "stable"


def test_publish_rejects_unsafe_version(tmp_path):
    build = _build(tmp_path / "build", "bad")
    pages = _pages(tmp_path / "pages")

    with pytest.raises(ValueError, match="invalid documentation version"):
        publish(build, pages, version="../latest")
