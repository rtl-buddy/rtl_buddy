"""Tests for ``rb hier-regression`` and the ``hier.yaml`` / ``hier_regression.yaml`` schema.

``rtl-buddy-view`` is stubbed with a script that records its argv and writes the ``--output`` file, so the tests pin the pass/fail rule without a real renderer.
"""

from __future__ import annotations

import json
import shlex
import stat
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rtl_buddy.config.hier import HierRegConfig, HierSuiteConfig
from rtl_buddy.config.root import (
    REG_CFG_PATH_KEYS,
    load_reg_cfg_paths,
    resolve_reg_cfg_path,
)
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.rtl_buddy import RtlBuddy

_PYTHON = shlex.quote(sys.executable)

# Fake renderer: appends its argv to a JSON-lines record, then writes ``--output``.
# ``--frontend fail`` exits 3 and ``--frontend empty`` writes an empty file.
_FAKE_VIEW = """#!/usr/bin/env bash
{python} - "$@" <<'PY'
import json, sys
argv = sys.argv[1:]
with open({record!r}, "a") as f:
    f.write(json.dumps(argv) + "\\n")
frontend = argv[argv.index("--frontend") + 1] if "--frontend" in argv else None
if frontend == "fail":
    print("parse error", file=sys.stderr)
    sys.exit(3)
body = "" if frontend == "empty" else "rendered\\n"
open(argv[argv.index("--output") + 1], "w").write(body)
PY
"""


def _install_fake_view(project: Path) -> tuple[Path, Path]:
    record = project / "view-argv.jsonl"
    script = project / "fake-view"
    script.write_text(_FAKE_VIEW.format(python=_PYTHON, record=str(record)))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script, record


def _calls(record: Path) -> list[list[str]]:
    if not record.exists():
        return []
    return [json.loads(line) for line in record.read_text().splitlines()]


def _view(name: str, extra: str = "") -> str:
    return (
        f"  - name: {name}\n"
        f"    desc: {name} view\n"
        "    model: example\n"
        "    model_path: ../models.yaml\n" + extra
    )


def _write_regression(project: Path, views: str) -> Path:
    suite_dir = project / "hier"
    suite_dir.mkdir(exist_ok=True)
    cfg = suite_dir / "hier.yaml"
    cfg.write_text(f"rtl-buddy-filetype: hier_config\n\nviews:\n{views}")
    (project / "hier_regression.yaml").write_text(
        "rtl-buddy-filetype: hier_reg_config\nhier-configs: [hier/hier.yaml]\n"
    )
    return cfg


def _invoke(
    project: Path, *args: str, machine: bool = False, rb: RtlBuddy | None = None
):
    """Run ``rb hier-regression`` against the fake renderer.

    Pass one ``rb`` to invoke twice in a test: a second instance would contend for the artefact-tree lock the first still holds.
    """
    script, record = _install_fake_view(project)
    argv = ["hier-regression", "--tool", str(script), *args]
    if machine:
        argv = ["--machine", *argv]
    rb = rb or RtlBuddy(name="test_hier_regression")
    return CliRunner().invoke(rb.app, argv), record


def _machine_rows(result) -> list[dict]:
    return json.loads(result.stdout)["payload"]["results"]


def test_suite_config_loads_views(minimal_project: Path):
    cfg = _write_regression(
        minimal_project,
        _view("tree") + _view("diagram", "    format: dot\n    reglvl: 2\n"),
    )
    suite = HierSuiteConfig(str(cfg))
    assert suite.get_view_names() == ["tree", "diagram"]
    tree, diagram = suite.get_views()
    assert (tree.format, tree.get_output_filename(), tree.get_reglvl()) == (
        "tree",
        "hier.txt",
        0,
    )
    assert (diagram.get_output_filename(), diagram.get_reglvl()) == ("hier.dot", 2)
    assert tree.get_top() == "example"


def test_suite_config_resolves_inputs_from_the_suite_directory(minimal_project: Path):
    cfg = _write_regression(
        minimal_project, _view("clocks", "    cdc_annotations: maps/domains.json\n")
    )
    (view,) = HierSuiteConfig(str(cfg)).get_views()
    assert view.cdc_annotations == str(
        minimal_project / "hier" / "maps" / "domains.json"
    )


@pytest.mark.parametrize(
    "views, match",
    [
        (_view("a") + _view("a"), "duplicate view name"),
        (_view("a", "    format: svg\n"), "format must be one of"),
        (_view("a/b"), "single path component"),
    ],
)
def test_suite_config_rejects_bad_views(minimal_project: Path, views: str, match: str):
    cfg = _write_regression(minimal_project, views)
    with pytest.raises(FatalRtlBuddyError, match=match):
        HierSuiteConfig(str(cfg))


def test_reg_config_loads_suites(minimal_project: Path):
    _write_regression(minimal_project, _view("tree"))
    reg = HierRegConfig(name="t", path=str(minimal_project / "hier_regression.yaml"))
    assert [s.get_view_names() for s in reg.get_suite_configs()] == [["tree"]]


def test_hier_reg_cfg_path_key_resolves(tmp_path: Path):
    assert REG_CFG_PATH_KEYS["hier"] == ("hier-reg-cfg-path", "hier_path")
    rc = tmp_path / "root_config.yaml"
    rc.write_text(
        "cfg-rtl-reg:\n"
        '  reg-cfg-path: "regression.yaml"\n'
        '  hier-reg-cfg-path: "ci/hier_regression.yaml"\n'
    )
    resolved = resolve_reg_cfg_path(load_reg_cfg_paths(rc), rc, "hier")
    assert resolved == str(tmp_path / "ci" / "hier_regression.yaml")


def test_regression_renders_each_view_into_its_own_artefact_dir(
    minimal_project: Path,
):
    _write_regression(
        minimal_project,
        _view("tree") + _view("diagram", "    format: dot\n    block_diagram: true\n"),
    )
    result, record = _invoke(minimal_project)
    assert result.exit_code == 0, result.output
    assert "tree" in result.output and "diagram" in result.output

    base = minimal_project / "hier" / "artefacts" / "hier-regression"
    assert (base / "tree" / "hier.txt").read_text() == "rendered\n"
    assert (base / "diagram" / "hier.dot").is_file()
    # Same model, separate filelists and logs.
    assert (base / "tree" / "hier.log").is_file()
    assert (base / "diagram" / "hier.f").is_file()

    tree_argv, diagram_argv = _calls(record)
    assert tree_argv[tree_argv.index("--format") + 1] == "tree"
    assert "--block-diagram" not in tree_argv
    assert "--block-diagram" in diagram_argv
    assert diagram_argv[diagram_argv.index("--output") + 1] == str(
        base / "diagram" / "hier.dot"
    )


def test_regression_skips_views_above_the_level(minimal_project: Path):
    _write_regression(minimal_project, _view("tree") + _view("deep", "    reglvl: 2\n"))
    rb = RtlBuddy(name="test_hier_regression")
    result, record = _invoke(minimal_project, rb=rb)
    assert result.exit_code == 0, result.output
    assert "SKIP" in result.output
    assert len(_calls(record)) == 1

    record.unlink()
    result, record = _invoke(minimal_project, "-l", "2", rb=rb)
    assert result.exit_code == 0, result.output
    assert "SKIP" not in result.output
    assert len(_calls(record)) == 2


def test_failing_view_fails_the_run_but_not_the_other_views(minimal_project: Path):
    _write_regression(
        minimal_project,
        _view("broken", "    frontend: fail\n")
        + _view("empty", "    frontend: empty\n")
        + _view("missing_map", "    cdc_annotations: nope.json\n")
        + _view("good"),
    )
    result, record = _invoke(minimal_project, machine=True)
    assert result.exit_code == 1, result.output
    rows = {r["name"]: r for r in _machine_rows(result)}
    assert {n: r["result"] for n, r in rows.items()} == {
        "broken": "FAIL",
        "empty": "FAIL",
        "missing_map": "FAIL",
        "good": "PASS",
    }
    assert "exited 3" in rows["broken"]["desc"]
    assert "no output" in rows["empty"]["desc"]
    assert "cdc-annotations file not found" in rows["missing_map"]["desc"]
    assert rows["broken"]["log"].endswith("hier-regression/broken/hier.log")
    assert rows["good"]["output"].endswith("hier-regression/good/hier.txt")
    assert all(r["suite"].endswith("hier/hier.yaml") for r in rows.values())
    # The view with the missing map never reaches the renderer.
    assert len(_calls(record)) == 3


def test_unresolvable_filelist_fails_only_its_view(minimal_project: Path):
    models = minimal_project / "models.yaml"
    models.write_text(
        models.read_text() + "  - name: broken\n"
        "    desc: filelist names a missing include directory\n"
        "    filelist:\n"
        '      - "+incdir+no_such_dir"\n'
        "      - src/example.sv\n"
    )
    _write_regression(
        minimal_project,
        _view("broken").replace("model: example", "model: broken") + _view("good"),
    )
    result, record = _invoke(minimal_project, machine=True)
    assert result.exit_code == 1, result.output
    rows = {r["name"]: r["result"] for r in _machine_rows(result)}
    assert rows == {"broken": "FAIL", "good": "PASS"}
    assert len(_calls(record)) == 1


def test_stale_render_does_not_pass_a_failing_view(minimal_project: Path):
    cfg = _write_regression(minimal_project, _view("tree"))
    rb = RtlBuddy(name="test_hier_regression")
    result, _ = _invoke(minimal_project, rb=rb)
    assert result.exit_code == 0, result.output
    out = minimal_project / "hier" / "artefacts" / "hier-regression" / "tree"
    assert (out / "hier.txt").is_file()

    cfg.write_text(cfg.read_text() + "    frontend: fail\n")
    result, _ = _invoke(minimal_project, rb=rb)
    assert result.exit_code == 1, result.output
    assert not (out / "hier.txt").exists()


def test_missing_manifest_is_fatal(minimal_project: Path):
    result, _ = _invoke(minimal_project)
    assert result.exit_code != 0
    assert isinstance(result.exception, FatalRtlBuddyError)
    assert "hier_regression.yaml not found" in str(result.exception)
