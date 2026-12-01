"""Gate-level models: a model's `netlist:` block puts a synthesis or P&R run's netlist and its PDK's cell models in the filelist."""

import re
from pathlib import Path

import pytest

from cli_helpers import run_cli
from signoff_support import MODELS_YAML, make_project

from rtl_buddy.config import gate_level
from rtl_buddy.config.model import ModelConfigLoader
from rtl_buddy.config.pdk_signoff import PdkSimModelsFile, resolve_sim_models
from rtl_buddy.errors import FatalRtlBuddyError

_SIGNOFF = "rtl-buddy-filetype: signoff_config\nruns: []\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    gate_level._ROOT_CFGS.clear()
    root = make_project(tmp_path / "repo", _SIGNOFF)
    monkeypatch.chdir(root)
    return root


def _with_model(root: Path, block: str) -> None:
    (root / "models.yaml").write_text(
        MODELS_YAML
        + "  - name: demo_gl\n    top: demo_top\n    filelist: [tb_glue.sv]\n"
        + "    netlist:\n"
        + "".join(f"      {line}\n" for line in block.splitlines())
    )
    (root / "tb_glue.sv").write_text("")


def _filelist(root: Path) -> list[str]:
    result = run_cli("filelist", "demo_gl", "gl.f")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = (root / "gl.f").read_text().splitlines()
    return [
        line.strip() for line in lines if line.strip() and not line.startswith("//")
    ]


def test_a_pnr_netlist_with_supply_pins_comes_after_the_pdk_models_and_defines(
    project,
):
    _with_model(project, "pnr: demo_pnr\nconfig: pnr.yaml\npower-pins: true")

    entries = _filelist(project)

    assert entries[:5] == [
        "+define+FUNCTIONAL",
        "+define+USE_POWER_PINS",
        "pdk/cells.v",
        "pdk/primitives.v",
        "artefacts/demo_pnr/demo_top.routed.pwr.v",
    ]
    assert entries[-1].endswith("tb_glue.sv")


def test_a_synth_netlist_takes_its_pdk_from_the_synth_platform(project):
    _with_model(project, "synth: demo_synth\nconfig: synth.yaml")

    entries = _filelist(project)

    assert "+define+USE_POWER_PINS" not in entries
    assert "artefacts/demo_synth/synth_netlist.v" in entries


def test_a_missing_netlist_names_the_command_that_writes_it(project):
    (project / "artefacts/demo_pnr/demo_top.routed.v").unlink()
    _with_model(project, "pnr: demo_pnr\nconfig: pnr.yaml")

    result = run_cli("filelist", "demo_gl", "gl.f")

    assert result.returncode != 0
    output = "".join((result.stdout + result.stderr).split())
    assert "hasnonetlistat" in output
    assert f"rbpnrdemo_pnr-c{project / 'pnr.yaml'}" in output


def test_a_pdk_without_sim_models_is_named(project):
    text = (project / "root_config.yaml").read_text()
    start = text.index("    sim-models:")
    end = text.index("\n\n", start)
    (project / "root_config.yaml").write_text(text[:start] + text[end + 1 :])
    _with_model(project, "pnr: demo_pnr\nconfig: pnr.yaml")

    result = run_cli("filelist", "demo_gl", "gl.f")

    output = " ".join((result.stdout + result.stderr).split())
    assert "PDK 'fakepdk' has no sim-models block" in output


@pytest.mark.parametrize(
    ("block", "message"),
    [
        pytest.param(
            "pnr: a\nsynth: b\nconfig: x.yaml", "names one run", id="two-runs"
        ),
        pytest.param("pnr: a", "config names the pnr.yaml", id="no-config"),
        pytest.param(
            "synth: a\nconfig: s.yaml\npower-pins: true",
            "a synthesis netlist has no supply pins",
            id="power-pins-on-synth",
        ),
        pytest.param(
            "pnr: a\nconfig: p.yaml\npowerpins: true",
            "unknown key 'powerpins'",
            id="misspelt-key",
        ),
    ],
)
def test_netlist_block_errors_name_the_problem(project, block, message):
    _with_model(project, block)

    with pytest.raises(FatalRtlBuddyError) as error:
        ModelConfigLoader(str(project / "models.yaml"))

    assert message in f"{error.value} {error.value.__cause__}"


def test_an_elaboration_reads_the_netlist_and_pdk_models_before_the_filelist(
    project,
):
    from rtl_buddy.config.elab import ElabConfig
    from rtl_buddy.tools.vlog_filelist import VlogFilelist

    _with_model(project, "pnr: demo_pnr\nconfig: pnr.yaml")
    model = ModelConfigLoader(str(project / "models.yaml")).get_model("demo_gl")
    out = project / "elab.f"

    count = VlogFilelist("elab/filelist", model, str(out)).write_elab_output(
        ElabConfig(model), str(out)
    )

    entries = [
        line.strip()
        for line in out.read_text().splitlines()
        if line.strip() and not line.startswith("//")
    ]
    assert entries == [
        "+define+FUNCTIONAL",
        str(project / "pdk/cells.v"),
        str(project / "pdk/primitives.v"),
        str(project / "artefacts/demo_pnr/demo_top.routed.v"),
        str(project / "tb_glue.sv"),
    ]
    assert count == 4


@pytest.mark.parametrize(
    ("defines", "message"),
    [
        ({"A": "1+define+B"}, "cannot be empty or contain whitespace or '+'"),
        ({"A": "x y"}, "cannot be empty or contain whitespace or '+'"),
        ({"A+B": None}, "is not a simple identifier"),
        ({"A": 1.5}, "must be a string, integer, boolean or null"),
    ],
)
def test_sim_model_defines_follow_the_model_define_rules(tmp_path, defines, message):
    for key in ("defines", "power_defines"):
        cfg = PdkSimModelsFile(files=["cells.v"], **{key: defines})
        with pytest.raises(FatalRtlBuddyError, match=re.escape(message)):
            resolve_sim_models(cfg, "p", str(tmp_path))


def test_sim_model_defines_render_as_model_defines(tmp_path):
    cfg = PdkSimModelsFile(
        files=["cells.v"], defines={"A": None, "B": True, "C": 3, "D": "x"}
    )

    models = resolve_sim_models(cfg, "p", str(tmp_path))

    assert models.defines == (("A", None), ("B", "1"), ("C", "3"), ("D", "x"))
    assert models.power_defines == ()
