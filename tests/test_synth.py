"""Tests for the synthesis flow: config, Yosys and OpenROAD backends, and the synth gates."""

import hashlib
import logging
import shutil
import subprocess
from contextlib import nullcontext
from pathlib import Path
from textwrap import dedent

import pytest

from rtl_buddy.config.synth import (
    SynthConfig,
    SynthRegConfig,
    SynthSuiteConfig,
    SynthToolConfig,
    SynthToolConfigFile,
)
from rtl_buddy.runner.synth_results import (
    SynthFailResults,
    SynthPassResults,
    SynthSkipResults,
)
from rtl_buddy.errors import FilelistError
from rtl_buddy.process_utils import ManagedProcessResult
from rtl_buddy.tools import synth_yosys as synth_yosys_module
from rtl_buddy.tools.synth_openroad import REPAIR_DESIGN_TCL
from rtl_buddy.tools.synth_yosys import YosysSynth
from rtl_buddy.tools.vlog_filelist import VlogFilelist


# Helpers


def _tool_cfg(name="yosys", exe="yosys", synth_args="", abc_args=""):
    cfg_file = SynthToolConfigFile(
        name=name,
        tool=exe,
        opts=_make_opts_file(synth_args, abc_args),
    )
    return SynthToolConfig(cfg_file)


def _make_opts_file(synth_args="", abc_args=""):
    from rtl_buddy.config.synth import SynthToolOptsFile

    return SynthToolOptsFile(synth_args=synth_args, abc_args=abc_args)


def _make_synth_cfg(
    *,
    name="test_synth",
    model_name="my_module",
    model_path="/fake/models.yaml",
    tool="yosys",
    constraints=None,
    params=None,
    defines=None,
    platform=None,
    reglvl=None,
    tool_overrides=None,
    lib_paths=None,
    lef_paths=None,
):
    from rtl_buddy.config.model import ModelConfig

    model = ModelConfig(name=model_name, filelist=[], path=model_path)
    return SynthConfig(
        name=name,
        desc="test synth",
        model=model,
        tool=tool,
        constraints=constraints,
        params=params,
        defines=defines,
        platform=platform,
        _reglvl=reglvl,
        tool_overrides=tool_overrides,
        lib_paths=list(lib_paths or []),
        lef_paths=list(lef_paths or []),
    )


def _make_yosys(tmp_path, synth_cfg=None, tool_cfg=None, root_cfg=None):
    synth_cfg = synth_cfg or _make_synth_cfg()
    tool_cfg = tool_cfg or _tool_cfg()
    return YosysSynth(
        name="test/yosys",
        synth_cfg=synth_cfg,
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )


# SynthToolConfig


def test_synth_tool_config_returns_base_opts():
    cfg = _tool_cfg(synth_args="-flatten", abc_args="-fast")
    opts = cfg.get_opts()
    assert opts.synth_args == "-flatten"
    assert opts.abc_args == "-fast"


def test_synth_tool_config_overrides_merge_over_base():
    cfg = _tool_cfg(synth_args="-flatten", abc_args="")
    opts = cfg.get_opts({"synth_args": "-flatten -nordff", "abc_args": "-fast"})
    assert opts.synth_args == "-flatten -nordff"
    assert opts.abc_args == "-fast"


def test_synth_tool_config_partial_override_keeps_unset_base():
    cfg = _tool_cfg(synth_args="-flatten", abc_args="-O2")
    opts = cfg.get_opts({"synth_args": "-nordff"})
    assert opts.synth_args == "-nordff"
    assert opts.abc_args == "-O2"


def test_synth_tool_config_none_override_returns_base():
    cfg = _tool_cfg(synth_args="-flatten")
    assert cfg.get_opts(None).synth_args == "-flatten"
    assert cfg.get_opts({}).synth_args == "-flatten"


def test_synth_tool_config_single_unit_defaults_to_false():
    assert _tool_cfg().get_opts().single_unit is False
    assert _tool_cfg().get_opts({}).single_unit is False


def test_synth_tool_config_single_unit_from_opts_file():
    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(frontend="slang", single_unit=True),
        )
    )
    assert cfg.get_opts().single_unit is True


def test_synth_tool_config_single_unit_override_sets_true():
    cfg = _tool_cfg()
    assert cfg.get_opts({"single_unit": True}).single_unit is True


def test_synth_tool_config_single_unit_override_can_disable_base():
    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys", tool="yosys", opts=SynthToolOptsFile(single_unit=True)
        )
    )
    assert cfg.get_opts({"single_unit": False}).single_unit is False


def test_synth_tool_config_best_effort_hierarchy_defaults_to_false():
    assert _tool_cfg().get_opts().best_effort_hierarchy is False
    assert _tool_cfg().get_opts({}).best_effort_hierarchy is False


def test_synth_tool_config_best_effort_hierarchy_from_opts_file():
    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(frontend="slang", best_effort_hierarchy=True),
        )
    )
    assert cfg.get_opts().best_effort_hierarchy is True


def test_synth_tool_config_best_effort_hierarchy_override_sets_true():
    cfg = _tool_cfg()
    assert cfg.get_opts({"best_effort_hierarchy": True}).best_effort_hierarchy is True


def test_synth_tool_config_best_effort_hierarchy_override_can_disable_base():
    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(best_effort_hierarchy=True),
        )
    )
    assert cfg.get_opts({"best_effort_hierarchy": False}).best_effort_hierarchy is False


def test_synth_tool_config_best_effort_hierarchy_is_a_known_override(caplog):
    cfg = _tool_cfg()
    with caplog.at_level("WARNING"):
        cfg.get_opts({"best_effort_hierarchy": True, "frontend": "slang"})
    assert "unknown key" not in caplog.text


def test_synth_tool_config_best_effort_hierarchy_non_bool_raises():
    """A quoted "true" is a truthy str and is rejected, not applied."""
    from rtl_buddy.errors import FatalRtlBuddyError

    cfg = _tool_cfg()
    with pytest.raises(FatalRtlBuddyError, match="must be a bool"):
        cfg.get_opts({"best_effort_hierarchy": "true"})


def test_synth_tool_config_kebab_override_key_warns(caplog):
    """A kebab-case `single-unit` under tool_overrides is ignored with a warning, not rejected."""
    cfg = _tool_cfg()
    with caplog.at_level("WARNING"):
        opts = cfg.get_opts({"single-unit": True})
    assert "'single-unit'" in caplog.text
    assert "'single-unit' -> 'single_unit'" in caplog.text
    assert "tool_overrides.yosys" in caplog.text
    # Warned about, not applied: the base value stands.
    assert opts.single_unit is False


def test_synth_tool_config_misspelled_override_key_warns(caplog):
    cfg = _tool_cfg()
    with caplog.at_level("WARNING"):
        cfg.get_opts({"singel_unit": True})
    assert "singel_unit" in caplog.text


def test_synth_tool_config_unknown_override_keeps_known_keys(caplog):
    """One bad key does not discard the good ones in the same block."""
    cfg = _tool_cfg(synth_args="-flatten")
    with caplog.at_level("WARNING"):
        opts = cfg.get_opts({"synth_args": "-nordff", "nonsense": 1})
    assert opts.synth_args == "-nordff"
    assert "nonsense" in caplog.text


def test_synth_tool_config_unknown_override_lists_accepted_keys(caplog):
    from rtl_buddy.config.synth import SYNTH_TOOL_OVERRIDE_KEYS

    cfg = _tool_cfg()
    with caplog.at_level("WARNING"):
        cfg.get_opts({"nonsense": 1})
    for key in SYNTH_TOOL_OVERRIDE_KEYS:
        assert key in caplog.text


def test_synth_tool_config_known_override_is_quiet(caplog):
    cfg = _tool_cfg()
    with caplog.at_level("WARNING"):
        cfg.get_opts({"single_unit": True, "frontend": "slang"})
    assert "unknown key" not in caplog.text


def test_synth_tool_config_openroad_strategy_override_still_accepted():
    """SynthToolConfig is shared by the yosys and openroad entries, so the accepted keys cover both tools' knobs."""
    cfg = _tool_cfg(name="openroad", exe="openroad")
    assert cfg.get_opts({"strategy": "TIMING"}).strategy == "TIMING"


def test_synth_tool_config_single_unit_non_bool_raises():
    from rtl_buddy.errors import FatalRtlBuddyError

    cfg = _tool_cfg()
    with pytest.raises(FatalRtlBuddyError, match="must be a bool"):
        cfg.get_opts({"single_unit": "true"})


def test_synth_tool_config_single_unit_null_raises():
    """`single_unit:` with an empty YAML value (None) is fatal, not a fall-through to the base value."""
    from rtl_buddy.errors import FatalRtlBuddyError

    cfg = _tool_cfg()
    with pytest.raises(FatalRtlBuddyError) as exc:
        cfg.get_opts({"single_unit": None})
    assert "must be a bool" in str(exc.value)
    assert "NoneType" in str(exc.value)


def test_synth_tool_config_non_mapping_override_block_raises():
    """A non-mapping `tool_overrides.yosys` block raises an error naming the file and the expected shape."""
    from rtl_buddy.errors import FatalRtlBuddyError

    cfg = _tool_cfg()
    with pytest.raises(FatalRtlBuddyError, match="must be a mapping, got str"):
        cfg.get_opts("slang")


# SynthConfig


def test_synth_config_top_is_model_name():
    cfg = _make_synth_cfg(model_name="my_top")
    assert cfg.get_top() == "my_top"


def test_synth_config_reglvl_int():
    cfg = _make_synth_cfg(reglvl=500)
    assert cfg.get_reglvl("yosys") == 500


def test_synth_config_reglvl_none_defaults_to_zero():
    cfg = _make_synth_cfg(reglvl=None)
    assert cfg.get_reglvl("yosys") == 0


def test_synth_config_reglvl_dict_tool_specific():
    cfg = _make_synth_cfg(reglvl={"yosys": 100, "dc": 200, "default": 50})
    assert cfg.get_reglvl("yosys") == 100
    assert cfg.get_reglvl("dc") == 200
    assert cfg.get_reglvl("quartus") == 50


def test_synth_config_tool_overrides_for_matching_tool():
    cfg = _make_synth_cfg(tool_overrides={"yosys": {"abc_args": "-fast"}})
    assert cfg.get_tool_overrides_for("yosys") == {"abc_args": "-fast"}


def test_synth_config_tool_overrides_for_non_matching_tool():
    cfg = _make_synth_cfg(tool_overrides={"yosys": {"abc_args": "-fast"}})
    assert cfg.get_tool_overrides_for("dc") is None


def test_synth_config_tool_overrides_none():
    cfg = _make_synth_cfg(tool_overrides=None)
    assert cfg.get_tool_overrides_for("yosys") is None


# SynthSuiteConfig YAML loading

_SUITE_YAML = dedent("""\
    rtl-buddy-filetype: synth_config

    syntheses:
      - name: "synth_a"
        desc: "First synth"
        model: "mod_a"
        model_path: "{models_path}"
        tool: "yosys"
        reglvl: 0
      - name: "synth_b"
        desc: "Second synth"
        model: "mod_b"
        model_path: "{models_path}"
        tool: "yosys"
        reglvl: 1000
        params:
          WIDTH: 8
        defines:
          TARGET_SYNTH: 1
""")

_MODELS_YAML = dedent("""\
    rtl-buddy-filetype: model_config

    models:
      - name: "mod_a"
        filelist: ["top_a.sv"]
      - name: "mod_b"
        filelist: ["top_b.sv"]
""")


def _write_suite(tmp_path):
    models_yaml = tmp_path / "models.yaml"
    models_yaml.write_text(_MODELS_YAML)
    suite_yaml = tmp_path / "synth.yaml"
    suite_yaml.write_text(_SUITE_YAML.format(models_path="models.yaml"))
    return suite_yaml


def test_synth_suite_config_loads_all_syntheses(tmp_path):
    suite_yaml = _write_suite(tmp_path)
    cfg = SynthSuiteConfig(str(suite_yaml))
    assert cfg.get_synth_names() == ["synth_a", "synth_b"]


def test_synth_suite_config_get_by_name(tmp_path):
    suite_yaml = _write_suite(tmp_path)
    cfg = SynthSuiteConfig(str(suite_yaml))
    results = cfg.get_syntheses("synth_a")
    assert len(results) == 1
    assert results[0].get_name() == "synth_a"
    assert results[0].get_top() == "mod_a"


def test_synth_suite_config_params_and_defines_loaded(tmp_path):
    suite_yaml = _write_suite(tmp_path)
    cfg = SynthSuiteConfig(str(suite_yaml))
    synth_b = cfg.get_syntheses("synth_b")[0]
    assert synth_b.get_params() == {"WIDTH": 8}
    assert synth_b.get_defines() == {"TARGET_SYNTH": 1}


def test_synth_suite_config_duplicate_synthesis_raises(tmp_path):
    """Two syntheses with the same name in one synth.yaml are a hard error."""
    from rtl_buddy.errors import FatalRtlBuddyError

    models_yaml = tmp_path / "models.yaml"
    models_yaml.write_text(_MODELS_YAML)
    body = dedent("""\
        rtl-buddy-filetype: synth_config

        syntheses:
          - name: "dup"
            desc: "first"
            model: "mod_a"
            model_path: "models.yaml"
            tool: "yosys"
            reglvl: 0
          - name: "dup"
            desc: "second"
            model: "mod_b"
            model_path: "models.yaml"
            tool: "yosys"
            reglvl: 0
    """)
    path = tmp_path / "synth.yaml"
    path.write_text(body)
    with pytest.raises(FatalRtlBuddyError, match="duplicate synthesis name 'dup'"):
        SynthSuiteConfig(str(path))


def test_synth_suite_config_missing_name_raises(tmp_path):
    from rtl_buddy.errors import FatalRtlBuddyError

    suite_yaml = _write_suite(tmp_path)
    cfg = SynthSuiteConfig(str(suite_yaml))
    with pytest.raises(FatalRtlBuddyError, match="not found"):
        cfg.get_syntheses("nonexistent")


# SynthRegConfig YAML loading

_REG_YAML = dedent("""\
    rtl-buddy-filetype: synth_reg_config

    synth-configs:
      - "sandbox/synth.yaml"
""")


def test_synth_reg_config_loads_suite_paths(tmp_path):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    models_yaml = sandbox / "models.yaml"
    models_yaml.write_text(_MODELS_YAML)
    suite_yaml = sandbox / "synth.yaml"
    suite_yaml.write_text(_SUITE_YAML.format(models_path="models.yaml"))

    reg_yaml = tmp_path / "synth_regression.yaml"
    reg_yaml.write_text(_REG_YAML)

    reg_cfg = SynthRegConfig(name="reg", path=str(reg_yaml))
    suites = reg_cfg.get_suite_configs()
    assert len(suites) == 1
    assert suites[0].get_synth_names() == ["synth_a", "synth_b"]


_SINGLE_UNIT_SUITE_YAML = dedent("""\
    rtl-buddy-filetype: synth_config

    syntheses:
      - name: "synth_su"
        desc: "single-unit slang synth"
        model: "mod_a"
        model_path: "models.yaml"
        tool: "yosys"
        reglvl: 0
        tool_overrides:
          yosys:
            single_unit: true
""")


def _write_single_unit_suite(tmp_path):
    (tmp_path / "models.yaml").write_text(_MODELS_YAML)
    suite_yaml = tmp_path / "synth.yaml"
    suite_yaml.write_text(_SINGLE_UNIT_SUITE_YAML)
    return suite_yaml


def test_synth_suite_config_preserves_single_unit_override(tmp_path):
    cfg = SynthSuiteConfig(str(_write_single_unit_suite(tmp_path)))
    overrides = cfg.get_syntheses("synth_su")[0].get_tool_overrides_for("yosys")
    assert overrides == {"single_unit": True}
    # YAML `true` must survive as a bool, not the string "true".
    assert overrides["single_unit"] is True


def test_synth_suite_config_single_unit_reaches_tool_opts(tmp_path):
    cfg = SynthSuiteConfig(str(_write_single_unit_suite(tmp_path)))
    synth_cfg = cfg.get_syntheses("synth_su")[0]
    tool_cfg = _tool_cfg()
    opts = tool_cfg.get_opts(synth_cfg.get_tool_overrides_for("yosys"))
    assert opts.single_unit is True


def test_synth_reg_config_preserves_single_unit_override(tmp_path):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    _write_single_unit_suite(sandbox)
    reg_yaml = tmp_path / "synth_regression.yaml"
    reg_yaml.write_text(_REG_YAML)

    reg_cfg = SynthRegConfig(name="reg", path=str(reg_yaml))
    synth_cfg = reg_cfg.get_suite_configs()[0].get_syntheses("synth_su")[0]
    assert synth_cfg.get_tool_overrides_for("yosys")["single_unit"] is True


# SynthResults


def test_synth_pass_results_is_pass():
    assert SynthPassResults("r").is_pass()
    assert SynthPassResults("r").results["result"] == "PASS"


def test_synth_fail_results_is_not_pass():
    r = SynthFailResults("r", desc="Tool exited with code 1")
    assert not r.is_pass()
    assert r.results["result"] == "FAIL"
    assert "code 1" in r.results["desc"]


def test_synth_skip_results_is_pass():
    assert SynthSkipResults("r", desc="skipped").is_pass()


# YosysSynth artefact paths


def test_yosys_synth_artefact_dir_created(tmp_path):
    ys = _make_yosys(tmp_path)
    assert Path(ys.artefact_dir).is_dir()
    assert Path(ys.artefact_dir).name == "test_synth"


# YosysSynth _source_files_from_filelist


def test_source_files_strips_v_prefix(tmp_path):
    fl = tmp_path / "synth.f"
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl.write_text(f"-v {sv}\n")
    ys = _make_yosys(tmp_path)
    paths = ys._source_files_from_filelist(str(fl))
    assert paths == [str(sv)]


def test_source_files_plain_path(tmp_path):
    fl = tmp_path / "synth.f"
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl.write_text(f"{sv}\n")
    ys = _make_yosys(tmp_path)
    paths = ys._source_files_from_filelist(str(fl))
    assert paths == [str(sv)]


def test_source_files_skips_incdir(tmp_path):
    fl = tmp_path / "synth.f"
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl.write_text(f"+incdir+../inc\n-v {sv}\n")
    ys = _make_yosys(tmp_path)
    paths = ys._source_files_from_filelist(str(fl))
    assert paths == [str(sv)]


def test_source_files_skips_comments_and_blank_lines(tmp_path):
    fl = tmp_path / "synth.f"
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl.write_text(f"// generated\n\n-v {sv}\n")
    ys = _make_yosys(tmp_path)
    paths = ys._source_files_from_filelist(str(fl))
    assert paths == [str(sv)]


def test_source_files_resolves_relative_paths(tmp_path):
    fl = tmp_path / "synth.f"
    sv = tmp_path / "src" / "top.sv"
    sv.parent.mkdir()
    sv.write_text("")
    fl.write_text("-v src/top.sv\n")
    ys = _make_yosys(tmp_path)
    paths = ys._source_files_from_filelist(str(fl))
    assert paths == [str(sv)]


def test_filelist_with_incdir_does_not_leak_directory(tmp_path):
    # `+incdir+<path>` in the model filelist must not leak into synth.f as a bare directory that looks like a source file.
    sv = tmp_path / "top.sv"
    sv.write_text("")
    sub_f = tmp_path / "src.f"
    sub_f.write_text("+incdir+.\ntop.sv\n")
    from rtl_buddy.config.model import ModelConfig

    model = ModelConfig(
        name="m", filelist=[f"-F {sub_f}"], path=str(tmp_path / "models.yaml")
    )
    out = tmp_path / "synth.f"
    VlogFilelist(name="t", model_cfg=model, output_path=str(out)).write_output(
        output_filepath=str(out), unroll=True, strip=False, deduplicate=True
    )
    ys = _make_yosys(tmp_path)
    paths = ys._source_files_from_filelist(str(out))
    assert paths == [str(sv)], (
        f"+incdir+ leaked into source list: {paths!r}; synth.f was:\n{out.read_text()}"
    )


# YosysSynth _write_script


def test_write_script_basic(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(tmp_path, synth_cfg=_make_synth_cfg(model_name="my_top"))
    script_path = ys._write_script(str(fl))
    script = Path(script_path).read_text()

    assert f"read_verilog -sv -defer {sv}" in script
    assert "synth -top my_top" in script
    assert "write_rtlil" in script


def test_write_script_strips_formal_cells_after_synth(tmp_path):
    """Formal cells ($assert/$assume/$cover) are stripped after synth and before the netlist is written, because structural `read_verilog` in OpenROAD/OpenSTA rejects them."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(tmp_path, synth_cfg=_make_synth_cfg(model_name="my_top"))
    script = Path(ys._write_script(str(fl))).read_text()

    assert "chformal -remove" in script
    assert script.index("chformal -remove") > script.index("synth -top my_top")
    assert script.index("chformal -remove") < script.index("write_rtlil")


def test_write_script_includes_synth_args(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(
        tmp_path,
        tool_cfg=_tool_cfg(synth_args="-flatten"),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "synth -top my_module -flatten" in script


def test_write_script_includes_abc_args(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(tmp_path, tool_cfg=_tool_cfg(abc_args="-fast"))
    script = Path(ys._write_script(str(fl))).read_text()
    assert "abc -fast" in script


def test_write_script_no_abc_when_empty(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(tmp_path, tool_cfg=_tool_cfg(abc_args=""))
    script = Path(ys._write_script(str(fl))).read_text()
    assert "\nabc " not in script


def test_write_script_params(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", params={"WIDTH": 8, "DEPTH": 16}),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "chparam -set WIDTH 8 top" in script
    assert "chparam -set DEPTH 16 top" in script


def test_write_script_defines(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(defines={"TARGET_SYNTH": 1, "WIDTH": 8}),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "-D TARGET_SYNTH=1" in script
    assert "-D WIDTH=8" in script


def test_write_script_tool_overrides_applied(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            tool_overrides={"yosys": {"synth_args": "-nordff", "abc_args": "-fast"}}
        ),
        tool_cfg=_tool_cfg(synth_args="-flatten", abc_args=""),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "synth -top my_module -nordff" in script
    assert "abc -fast" in script


# YosysSynth frontend: slang


def _slang_tool_cfg(plugin_path: str):
    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="slang", plugin_path=plugin_path),
    )
    return SynthToolConfig(cfg_file)


class _FakeRoot:
    """Minimal stand-in for RootConfig.get_project_rootdir()."""

    def __init__(self, rootdir: str):
        self._rootdir = rootdir

    def get_project_rootdir(self) -> str:
        return self._rootdir


def test_write_script_frontend_slang_emits_plugin_and_read_slang(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="my_top"),
        tool_cfg=_slang_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()

    assert f"plugin -i {plugin}" in script
    assert "read_slang --std 1800-2017 --top my_top" in script
    assert f"{sv}" in script
    # The legacy verilog frontend is not emitted.
    assert "read_verilog -sv -defer" not in script


def test_write_script_frontend_slang_resolves_relative_plugin_path(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin_rel = "tools/slang.so"
    (tmp_path / "tools").mkdir()
    plugin_abs = tmp_path / plugin_rel
    plugin_abs.write_text("")

    ys = _make_yosys(
        tmp_path,
        tool_cfg=_slang_tool_cfg(plugin_rel),
        root_cfg=_FakeRoot(str(tmp_path)),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert f"plugin -i {plugin_abs.resolve()}" in script


def test_write_script_frontend_slang_folds_params_into_G(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", params={"WIDTH": 8, "DEPTH": 16}),
        tool_cfg=_slang_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()

    assert "-GWIDTH=8" in script
    assert "-GDEPTH=16" in script
    # Slang elaborates eagerly; a later chparam would arrive too late.
    assert "chparam" not in script


def test_write_script_frontend_slang_folds_defines_into_D(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(defines={"SYNTH": 1, "FOO": "bar"}),
        tool_cfg=_slang_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "-DSYNTH=1" in script
    assert "-DFOO=bar" in script


def test_write_script_frontend_slang_missing_plugin_path_raises(tmp_path, monkeypatch):
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    monkeypatch.delenv(SLANG_PLUGIN_ENV, raising=False)
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="slang", plugin_path=""),
    )
    ys = _make_yosys(tmp_path, tool_cfg=SynthToolConfig(cfg_file))
    # The error names both configuration channels.
    with pytest.raises(FatalRtlBuddyError, match="plugin-path"):
        ys._write_script(str(fl))
    with pytest.raises(FatalRtlBuddyError, match=SLANG_PLUGIN_ENV):
        ys._write_script(str(fl))


def test_write_script_frontend_slang_env_fallback(tmp_path, monkeypatch):
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    monkeypatch.setenv(SLANG_PLUGIN_ENV, str(plugin))
    ys = _make_yosys(tmp_path, tool_cfg=_slang_tool_cfg(""))
    script = Path(ys._write_script(str(fl))).read_text()
    assert f"plugin -i {plugin}" in script


def test_write_script_frontend_slang_relative_env_rejected(tmp_path, monkeypatch):
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    monkeypatch.setenv(SLANG_PLUGIN_ENV, "build/slang.so")
    ys = _make_yosys(tmp_path, tool_cfg=_slang_tool_cfg(""))
    with pytest.raises(FatalRtlBuddyError, match="absolute"):
        ys._write_script(str(fl))


def test_write_script_frontend_slang_config_wins_over_env(tmp_path, monkeypatch):
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    configured = tmp_path / "configured.so"
    configured.write_text("")

    monkeypatch.setenv(SLANG_PLUGIN_ENV, str(tmp_path / "env.so"))
    ys = _make_yosys(tmp_path, tool_cfg=_slang_tool_cfg(str(configured)))
    script = Path(ys._write_script(str(fl))).read_text()
    assert f"plugin -i {configured}" in script
    assert "env.so" not in script


def test_write_script_frontend_unknown_raises(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="vhdl"),
    )
    ys = _make_yosys(tmp_path, tool_cfg=SynthToolConfig(cfg_file))
    with pytest.raises(FatalRtlBuddyError, match="unknown synth frontend"):
        ys._write_script(str(fl))


def test_write_script_default_frontend_is_verilog(tmp_path):
    """Without a frontend field, root_config.yaml uses `read_verilog -sv -defer`."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(tmp_path)
    script = Path(ys._write_script(str(fl))).read_text()
    assert "read_verilog -sv -defer" in script
    assert "plugin -i" not in script
    assert "read_slang" not in script


def test_write_script_explicit_frontend_verilog(tmp_path):
    """``frontend: "verilog"`` produces the same output as the default."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg_file = SynthToolConfigFile(
        name="yosys", tool="yosys", opts=SynthToolOptsFile(frontend="verilog")
    )
    ys = _make_yosys(tmp_path, tool_cfg=SynthToolConfig(cfg_file))
    script = Path(ys._write_script(str(fl))).read_text()
    assert "read_verilog -sv -defer" in script
    assert "plugin -i" not in script
    assert "read_slang" not in script


def test_write_script_frontend_slang_quotes_path_with_spaces(tmp_path):
    """Source paths with spaces are shell-quoted on the read_slang line, as is the plugin path.

    The slang path reads all sources on one line, so an unquoted space breaks elaboration.
    """
    spacey_dir = tmp_path / "dir with spaces"
    spacey_dir.mkdir()
    sv = spacey_dir / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = spacey_dir / "slang.so"
    plugin.write_text("")

    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    ys = _make_yosys(tmp_path, tool_cfg=SynthToolConfig(cfg_file))
    script = Path(ys._write_script(str(fl))).read_text()
    # The unquoted path must not appear.
    assert f"read_slang --std 1800-2017 --top my_module {sv}" not in script
    # Source and plugin paths appear in shlex.quote form (single quotes).
    assert f"'{sv}'" in script
    assert f"'{plugin}'" in script


def test_write_script_frontend_slang_quotes_define_value_with_spaces(tmp_path):
    """Define values with spaces are quoted on the read_slang line."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    ys = _make_yosys(
        tmp_path,
        tool_cfg=SynthToolConfig(cfg_file),
        synth_cfg=_make_synth_cfg(defines={"MULTI": "a b c"}),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    # Quoted: -DMULTI='a b c'. Unquoted, Yosys would parse three tokens.
    assert "-DMULTI='a b c'" in script


def test_write_script_frontend_slang_whitespace_only_plugin_path_raises(
    tmp_path, monkeypatch
):
    """A whitespace-only plugin path raises the same FatalRtlBuddyError as an empty one."""
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    monkeypatch.delenv(SLANG_PLUGIN_ENV, raising=False)
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="slang", plugin_path="   "),
    )
    ys = _make_yosys(tmp_path, tool_cfg=SynthToolConfig(cfg_file))
    with pytest.raises(FatalRtlBuddyError, match="plugin-path"):
        ys._write_script(str(fl))


def test_tool_overrides_can_flip_frontend_to_slang(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    # The tool config defaults to verilog; the per-block override flips to slang.
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            tool_overrides={"yosys": {"frontend": "slang", "plugin_path": str(plugin)}}
        ),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "read_slang" in script
    assert "read_verilog -sv -defer" not in script


def _slang_single_unit_tool_cfg(plugin_path: str):
    from rtl_buddy.config.synth import SynthToolOptsFile

    return SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(
                frontend="slang", plugin_path=plugin_path, single_unit=True
            ),
        )
    )


def test_write_script_slang_single_unit_from_tool_opts(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="my_top"),
        tool_cfg=_slang_single_unit_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert f"read_slang --std 1800-2017 --top my_top --single-unit {sv}" in script


def test_write_script_slang_single_unit_precedes_define_and_param_flags(tmp_path):
    """--single-unit sits between --top and the -D/-G flags."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="my_top", params={"WIDTH": 8}, defines={"TARGET_SYNTH": 1}
        ),
        tool_cfg=_slang_single_unit_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert (
        "read_slang --std 1800-2017 --top my_top --single-unit "
        f"-DTARGET_SYNTH=1 -GWIDTH=8 {sv}" in script
    )


def test_write_script_slang_single_unit_via_tool_overrides(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="my_top",
            tool_overrides={
                "yosys": {
                    "frontend": "slang",
                    "plugin_path": str(plugin),
                    "single_unit": True,
                }
            },
        ),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert f"read_slang --std 1800-2017 --top my_top --single-unit {sv}" in script


def test_write_script_slang_omits_single_unit_by_default(tmp_path):
    """Without the option, --single-unit is omitted."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="my_top"),
        tool_cfg=_slang_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "--single-unit" not in script
    assert f"read_slang --std 1800-2017 --top my_top {sv}" in script


def test_write_script_single_unit_with_verilog_frontend_warns_and_is_ignored(
    tmp_path, caplog
):
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(frontend="verilog", single_unit=True),
        )
    )
    ys = _make_yosys(tmp_path, tool_cfg=tool_cfg)
    with caplog.at_level("WARNING"):
        script = Path(ys._write_script(str(fl))).read_text()

    assert "--single-unit" not in script
    assert "read_verilog -sv -defer" in script
    assert "single_unit" in caplog.text and "slang" in caplog.text


def test_write_script_slang_best_effort_hierarchy_from_tool_opts(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(
                frontend="slang",
                plugin_path=str(plugin),
                best_effort_hierarchy=True,
            ),
        )
    )
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="my_top"),
        tool_cfg=tool_cfg,
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert (
        f"read_slang --std 1800-2017 --top my_top --best-effort-hierarchy {sv}"
        in script
    )


def test_write_script_slang_best_effort_hierarchy_follows_single_unit(tmp_path):
    """The hierarchy flag sits right after --single-unit and before the -D/-G flags."""
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(
                frontend="slang",
                plugin_path=str(plugin),
                single_unit=True,
                best_effort_hierarchy=True,
            ),
        )
    )
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="my_top", params={"WIDTH": 8}, defines={"TARGET_SYNTH": 1}
        ),
        tool_cfg=tool_cfg,
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert (
        "read_slang --std 1800-2017 --top my_top --single-unit "
        f"--best-effort-hierarchy -DTARGET_SYNTH=1 -GWIDTH=8 {sv}" in script
    )


def test_write_script_slang_best_effort_hierarchy_via_tool_overrides(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="my_top",
            tool_overrides={
                "yosys": {
                    "frontend": "slang",
                    "plugin_path": str(plugin),
                    "best_effort_hierarchy": True,
                }
            },
        ),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert (
        f"read_slang --std 1800-2017 --top my_top --best-effort-hierarchy {sv}"
        in script
    )


def test_write_script_slang_omits_best_effort_hierarchy_by_default(tmp_path):
    """Without the option, the hierarchy flag is omitted."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="my_top"),
        tool_cfg=_slang_tool_cfg(str(plugin)),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "--best-effort-hierarchy" not in script
    assert f"read_slang --std 1800-2017 --top my_top {sv}" in script


def test_write_script_best_effort_hierarchy_with_verilog_frontend_warns(
    tmp_path, caplog
):
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(frontend="verilog", best_effort_hierarchy=True),
        )
    )
    ys = _make_yosys(tmp_path, tool_cfg=tool_cfg)
    with caplog.at_level("WARNING"):
        script = Path(ys._write_script(str(fl))).read_text()

    assert "--best-effort-hierarchy" not in script
    assert "read_verilog -sv -defer" in script
    assert "best_effort_hierarchy" in caplog.text and "slang" in caplog.text


# YosysSynth run() pass/fail detection


def _fake_managed_process(returncode=0, write_log=None, calls=None):
    calls = calls if calls is not None else []

    def _run_managed_process(cmd, stdout, stderr, **kwargs):
        calls.append({"cmd": cmd, "stdout": stdout, "stderr": stderr, **kwargs})
        if write_log:
            stdout.write(write_log)
        return ManagedProcessResult(returncode=returncode)

    return _run_managed_process


def _setup_run(tmp_path):
    """Write a minimal valid filelist so _write_filelist succeeds."""
    sv = tmp_path / "top.sv"
    sv.write_text("module my_module(); endmodule")

    models_yaml = tmp_path / "models.yaml"
    models_yaml.write_text(
        dedent(f"""\
        rtl-buddy-filetype: model_config
        models:
          - name: "my_module"
            filelist: ["-v {sv}"]
        """)
    )
    from rtl_buddy.config.model import ModelConfig

    model = ModelConfig(name="my_module", filelist=[f"-v {sv}"], path=str(models_yaml))
    return model


def test_run_returns_pass_on_clean_exit(tmp_path, monkeypatch):
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _fake_managed_process(returncode=0)
    )
    result = ys.run()
    assert isinstance(result, SynthPassResults)


def test_run_returns_fail_on_nonzero_exit(tmp_path, monkeypatch):
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _fake_managed_process(returncode=1)
    )
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "code 1" in result.results["desc"]


def test_run_returns_fail_on_error_in_log(tmp_path, monkeypatch):
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module,
        "run_managed_process",
        _fake_managed_process(returncode=0, write_log="ERROR: something went wrong\n"),
    )
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "ERROR" in result.results["desc"]


def test_run_uses_managed_process_for_yosys(tmp_path, monkeypatch):
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    calls = []
    monkeypatch.setattr(
        synth_yosys_module,
        "run_managed_process",
        _fake_managed_process(returncode=0, calls=calls),
    )

    result = ys.run()

    assert isinstance(result, SynthPassResults)
    assert calls
    assert calls[0]["stderr"] == synth_yosys_module.subprocess.STDOUT


# YosysSynth library-mapped flow


class _FakePlatformCfg:
    def __init__(self, path, dont_use_cells=()):
        self._path = path
        self._dont_use_cells = list(dont_use_cells)

    def get_paths(self):
        return [self._path] if isinstance(self._path, str) else list(self._path)

    def get_dont_use_cells(self):
        return list(self._dont_use_cells)


class _FakeRootCfg:
    def __init__(self, lib_map, dont_use_cells=()):
        self._lib_map = lib_map
        self._dont_use_cells = list(dont_use_cells)

    def get_synth_platform_cfg(self, name):
        from rtl_buddy.errors import FatalRtlBuddyError

        if name not in self._lib_map:
            raise FatalRtlBuddyError(f"synthesis library '{name}' not found")
        return _FakePlatformCfg(self._lib_map[name], self._dont_use_cells)


def test_write_script_lib_flow_emits_read_liberty_and_mapping(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    root_cfg = _FakeRootCfg({"mylib": str(lib)})
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="mylib"),
        root_cfg=root_cfg,
    )
    script = Path(ys._write_script(str(fl))).read_text()

    assert f"read_liberty -lib {lib}" in script
    assert f"dfflibmap -liberty {lib}" in script
    assert f"abc -liberty {lib}" in script
    assert "write_verilog" in script
    assert "write_rtlil" not in script
    # A PDK that excludes nothing leaves both mapping lines untouched.
    assert "-dont_use" not in script


def test_write_script_passes_pdk_dont_use_cells_to_dfflibmap_and_abc(tmp_path):
    """`cfg-pdks.dont-use-cells` is one list: P&R emits `set_dont_use` and Yosys excludes the same patterns from tech mapping."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    root_cfg = _FakeRootCfg({"mylib": str(lib)}, dont_use_cells=["AND2_X1", "*_X32"])
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="mylib"),
        root_cfg=root_cfg,
    )
    script = Path(ys._write_script(str(fl))).read_text()

    assert f"dfflibmap -dont_use AND2_X1 -dont_use *_X32 -liberty {lib}" in script
    assert f"abc -liberty {lib} -dont_use AND2_X1 -dont_use *_X32" in script


def test_write_script_lib_flow_no_standalone_abc(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    root_cfg = _FakeRootCfg({"mylib": str(lib)})
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="mylib"),
        tool_cfg=_tool_cfg(abc_args="-fast"),
        root_cfg=root_cfg,
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert "\nabc -fast" not in script


def test_write_script_no_lib_flow_unchanged(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")

    ys = _make_yosys(tmp_path, synth_cfg=_make_synth_cfg(platform=None))
    script = Path(ys._write_script(str(fl))).read_text()

    assert "read_liberty" not in script
    assert "dfflibmap" not in script
    assert "write_rtlil" in script
    assert "write_verilog" not in script


def test_resolve_lib_paths_unknown_name_raises(tmp_path):
    from rtl_buddy.errors import FatalRtlBuddyError

    root_cfg = _FakeRootCfg({})
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="unknown_lib"),
        root_cfg=root_cfg,
    )
    with pytest.raises(FatalRtlBuddyError, match="not found"):
        ys._resolve_lib_paths()


# SDC clock period parsing


def test_parse_clock_period_ps_basic(tmp_path, constraint_backend):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -period 10.0 [get_ports clk]\n")
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_parse_clock_period_ps_fractional(tmp_path, constraint_backend):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -period 3.333 [get_ports clk]\n")
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 3333


def test_parse_clock_period_ps_multi_clock_returns_minimum(
    tmp_path, constraint_backend
):
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "create_clock -period 10.0 [get_ports clk_fast]\n"
        "create_clock -period 40.0 [get_ports clk_slow]\n"
    )
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_parse_clock_period_ps_no_clock_returns_none(tmp_path, constraint_backend):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("set_input_delay 2.0 -clock clk [all_inputs]\n")
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) is None


def test_parse_clock_period_ps_missing_file_returns_none(tmp_path, constraint_backend):
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(tmp_path / "missing.sdc")) is None


# Legal SDC shapes that a per-line regex would read as "no clock".


def test_parse_clock_period_ps_line_continuation(tmp_path, constraint_backend):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -name clk \\\n    -period 10.0 [get_ports clk]\n")
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_parse_clock_period_ps_braced_value(tmp_path, constraint_backend):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -name clk -period {10.0} [get_ports clk]\n")
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_parse_clock_period_ps_braced_value_with_trailing_comment(
    tmp_path, constraint_backend
):
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "create_clock -name clk -period {10.0} [get_ports clk] # main clock\n"
    )
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_parse_clock_period_ps_hash_inside_braces_is_not_a_comment(
    tmp_path, constraint_backend
):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -name clk#1 -period 10 [get_ports {clk#1}]\n")
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_parse_clock_period_ps_variable_warns_once_and_is_not_silence(
    tmp_path, tokenizer_backend, caplog
):
    # `-period $p` cannot be evaluated without an interp and is reported as unevaluated, not as "no create_clock".
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "set p 10\n"
        "create_clock -name a -period $p [get_ports a]\n"
        "create_clock -name b -period $p [get_ports b]\n"
    )
    ys = _make_yosys(tmp_path)
    with caplog.at_level(logging.WARNING):
        assert ys._parse_clock_period_ps(str(sdc)) is None
    unevaluated = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.sdc_period_unevaluated"
    ]
    # one per create_clock that needs evaluating ...
    assert [r.rtl_fields["line"] for r in unevaluated] == [2, 3]
    # ... but one "uses Tcl we do not evaluate" warning per file
    skipped = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "constraints.tokenizer_skipped"
    ]
    assert len(skipped) == 1
    assert skipped[0].rtl_fields["source"] == str(sdc)


def test_parse_clock_period_ps_expr_value_is_unevaluated(
    tmp_path, tokenizer_backend, caplog
):
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -name clk -period [expr 20.0 / 2] [get_ports clk]\n")
    ys = _make_yosys(tmp_path)
    with caplog.at_level(logging.WARNING):
        assert ys._parse_clock_period_ps(str(sdc)) is None
    [rec] = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.sdc_period_unevaluated"
    ]
    assert rec.rtl_fields["line"] == 1
    assert "expr" in rec.rtl_fields["value"]


def test_parse_clock_period_ps_mixes_evaluated_and_unevaluated(
    tmp_path, tokenizer_backend, caplog
):
    # A readable clock alongside an unevaluated one still constrains abc.
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "create_clock -name a -period $p [get_ports a]\n"
        "create_clock -name b -period 4.0 [get_ports b]\n"
    )
    ys = _make_yosys(tmp_path)
    with caplog.at_level(logging.WARNING):
        assert ys._parse_clock_period_ps(str(sdc)) == 4000
    # only one real period, so no multi-clock warning
    assert not [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.sdc_multi_clock"
    ]


def test_parse_clock_period_ps_evaluates_a_variable_period(
    tmp_path, constraint_backend, caplog, request
):
    """`set p 10` with `[expr {$p*2}]` is a 20 ns clock when an interp is available.

    The tokenizer fallback cannot evaluate it, which the xfail below pins; it must report that instead of missing it silently.
    """
    if constraint_backend == "tokenizer":
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                reason="the tokenizer evaluates no Tcl; it warns instead (#642)",
            )
        )
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "set p 10\ncreate_clock -name clk -period [expr {$p*2}] [get_ports clk]\n"
    )
    ys = _make_yosys(tmp_path)
    with caplog.at_level(logging.WARNING):
        got = ys._parse_clock_period_ps(str(sdc))
    if constraint_backend == "tokenizer":
        assert [
            r.rtl_fields["source"]
            for r in caplog.records
            if getattr(r, "rtl_event", None) == "constraints.tokenizer_skipped"
        ] == [str(sdc)]
        assert [
            r.rtl_fields["value"]
            for r in caplog.records
            if getattr(r, "rtl_event", None) == "synth.sdc_period_unevaluated"
        ] == ["[expr {$p*2}]"]
    assert got == 20000


def test_parse_clock_period_ps_reads_a_variable_period_beside_a_validating_proc(
    tmp_path, tcl_backend, caplog
):
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "proc window {kind clock patterns} {\n"
        "  foreach p [get_ports $patterns] {\n"
        "    if {[get_property $p direction] ne $kind} { error bad }\n"
        "  }\n"
        "  set_input_delay -clock $clock 0.5 [get_ports $patterns]\n"
        "}\n"
        "set clk_period 2.0\n"
        "create_clock -name clk -period $clk_period [get_ports clk]\n"
        "window input clk {a b}\n"
    )
    ys = _make_yosys(tmp_path)
    with caplog.at_level(logging.WARNING):
        got = ys._parse_clock_period_ps(str(sdc))
    assert [(r.rtl_event, r.rtl_fields) for r in caplog.records] == [
        ("constraints.tcl_checks_skipped", {"source": str(sdc), "count": 2})
    ]
    assert got == 2000


def test_parse_clock_period_ps_unresolvable_collection_is_unevaluated(
    tmp_path, tcl_backend, caplog
):
    # An interp evaluates `$p` and `[expr]`, but a period from a design query stays unevaluated and is reported as such.
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "create_clock -name clk -period [get_property PERIOD] \\\n  [get_ports clk]\n"
    )
    ys = _make_yosys(tmp_path)
    with caplog.at_level(logging.WARNING):
        assert ys._parse_clock_period_ps(str(sdc)) is None
    [rec] = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.sdc_period_unevaluated"
    ]
    assert rec.rtl_fields["value"] == "[get_property PERIOD]"
    assert rec.rtl_fields["line"] == 1


def test_parse_clock_period_ps_ignores_commented_out_clock(
    tmp_path, constraint_backend
):
    sdc = tmp_path / "c.sdc"
    sdc.write_text(
        "# create_clock -name old -period 1.0 [get_ports clk]\n"
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
    )
    ys = _make_yosys(tmp_path)
    assert ys._parse_clock_period_ps(str(sdc)) == 10000


def test_write_script_lib_flow_with_sdc_adds_D_flag(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -period 5.0 [get_ports clk]\n")

    root_cfg = _FakeRootCfg({"mylib": str(lib)})
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="mylib", constraints=str(sdc)),
        root_cfg=root_cfg,
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert f"abc -liberty {lib} -D 5000" in script


# Area and cell-count log scrape, anchored to the top module


# Verbatim `stat -liberty` on a hierarchical design (yosys 0.64): one section per module (a submodule first), then a `=== design hierarchy ===` roll-up. Only the roll-up counts and its `Chip area for top module` line include the submodules.
_HIER_STAT_LOG = dedent("""\
    5. Printing statistics.

    === sub ===

            +----------Local Count, excluding submodules.
            |        +-Local Area, excluding submodules.
            9        - wires
            4        - ports
            2    5.586 cells
            1    1.064   AND2_X1
            1    4.522   DFF_X1

       Chip area for module '\\sub': 5.586000
         of which used for sequential elements: 4.522000 (80.95%)

    === my_module ===

            +----------Local Count, excluding submodules.
            |        +-Local Area, excluding submodules.
           14        - wires
            6        - ports
            3    7.182 cells
            1    4.522   DFF_X1
            1    1.064   OR2_X1
            1    1.596   XOR2_X1
            1        - submodules
            1        -   sub

       Chip area for module '\\my_module': 7.182000
         of which used for sequential elements: 4.522000 (62.96%)

    === design hierarchy ===

            +----------Count including submodules.
            |        +-Area including submodules.
            5   12.768 my_module
            2    5.586 sub

            +----------Count including submodules.
            |        +-Area including submodules.
           23        - wires
           10        - ports
            5   12.768 cells
            1    1.064   AND2_X1
            2    9.044   DFF_X1
            1    1.064   OR2_X1
            1    1.596   XOR2_X1
            1    5.586 submodules
            1    5.586   sub

       Chip area for top module '\\my_module': 12.768000
         of which used for sequential elements: 9.044000 (70.83%)
    """)

# The same tool on a flat design: one section, one area line, no roll-up.
_FLAT_STAT_LOG = dedent("""\
    5. Printing statistics.

    === my_module ===

            +----------Local Count, excluding submodules.
            |        +-Local Area, excluding submodules.
            9        - wires
            4        - ports
            2    5.586 cells
            1    1.064   AND2_X1
            1    4.522   DFF_X1

       Chip area for module '\\my_module': 5.586000
         of which used for sequential elements: 4.522000 (80.95%)
    """)


def test_scrape_anchors_the_area_and_cells_to_the_top_module(tmp_path):
    """The area and cells come from the top's roll-up, not the first module Yosys printed."""
    ys = _make_yosys(tmp_path)
    assert ys._parse_area_um2(_HIER_STAT_LOG, "my_module") == pytest.approx(12.768)
    assert ys._parse_gate_count(_HIER_STAT_LOG, "my_module") == 5


def test_scrape_without_a_top_falls_back_to_the_last_match(tmp_path):
    """Without a top, the last match is used: Yosys prints the whole-design roll-up last."""
    ys = _make_yosys(tmp_path)
    assert ys._parse_area_um2(_HIER_STAT_LOG) == pytest.approx(12.768)
    assert ys._parse_gate_count(_HIER_STAT_LOG) == 5


def test_scrape_reads_a_flat_designs_single_section(tmp_path):
    """A flat design has no roll-up; the top's own section is the design."""
    ys = _make_yosys(tmp_path)
    assert ys._parse_area_um2(_FLAT_STAT_LOG, "my_module") == pytest.approx(5.586)
    assert ys._parse_gate_count(_FLAT_STAT_LOG, "my_module") == 2
    assert ys._parse_area_um2(_FLAT_STAT_LOG) == pytest.approx(5.586)
    assert ys._parse_gate_count(_FLAT_STAT_LOG) == 2


def test_scrape_of_a_top_absent_from_the_log_falls_back(tmp_path):
    """An anchor that matches nothing (a renamed parameterised top, another design's log) falls back to the no-top case."""
    ys = _make_yosys(tmp_path)
    assert ys._parse_area_um2(_HIER_STAT_LOG, "other_top") == pytest.approx(12.768)
    assert ys._parse_gate_count(_HIER_STAT_LOG, "other_top") == 5


def test_scrape_prefers_the_last_stat_report_in_the_log(tmp_path):
    """The last `stat` report in the log wins: `synth` prints its own mid-script, so a flattening flow has a hierarchical report above the final flat one."""
    ys = _make_yosys(tmp_path)
    log = _HIER_STAT_LOG + _FLAT_STAT_LOG
    assert ys._parse_area_um2(log, "my_module") == pytest.approx(5.586)
    assert ys._parse_gate_count(log, "my_module") == 2


def test_scrape_of_a_log_with_no_area_line_is_none(tmp_path):
    ys = _make_yosys(tmp_path)
    assert ys._parse_area_um2("no area here\n", "my_module") is None
    assert ys._parse_gate_count("no cells here\n", "my_module") is None


# VlogFilelist strip=True


def _write_models(tmp_path, filelist_entries):
    from rtl_buddy.config.model import ModelConfig

    fl_file = tmp_path / "src.f"
    fl_file.write_text("\n".join(filelist_entries) + "\n")
    return ModelConfig(
        name="m",
        filelist=[f"-F {fl_file}"],
        path=str(tmp_path / "models.yaml"),
    )


def test_vlog_filelist_strip_removes_option_prefix(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    model = _write_models(tmp_path, [f"-v {sv}"])
    out = tmp_path / "out.f"
    fl = VlogFilelist(name="t", model_cfg=model, output_path=str(out))
    fl.write_output(output_filepath=str(out), unroll=True, strip=True)
    lines = [
        ln for ln in out.read_text().splitlines() if ln and not ln.startswith("//")
    ]
    assert all(not ln.startswith("-") for ln in lines), (
        f"Option prefix not stripped: {lines}"
    )


def test_vlog_filelist_strip_false_keeps_option_prefix(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    model = _write_models(tmp_path, [f"-v {sv}"])
    out = tmp_path / "out.f"
    fl = VlogFilelist(name="t", model_cfg=model, output_path=str(out))
    fl.write_output(output_filepath=str(out), unroll=True, strip=False)
    lines = [
        ln for ln in out.read_text().splitlines() if ln and not ln.startswith("//")
    ]
    assert any(ln.startswith("-v ") for ln in lines), f"Expected -v prefix: {lines}"


# SynthPassResults tns_ps field


def test_synth_pass_results_tns_stored():
    r = SynthPassResults("r", tns_ps=-500.0)
    assert r.results["tns_ps"] == -500.0
    assert r.is_pass()


def test_synth_pass_results_tns_absent_when_none():
    r = SynthPassResults("r")
    assert "tns_ps" not in r.results


def test_synth_pass_results_all_fields():
    r = SynthPassResults(
        "r", area_um2=100.0, gate_count=42, wns_ps=200.0, tns_ps=-100.0
    )
    assert r.results["area_um2"] == 100.0
    assert r.results["gate_count"] == 42
    assert r.results["wns_ps"] == 200.0
    assert r.results["tns_ps"] == -100.0


# SynthToolConfig strategy option


def test_synth_tool_config_strategy_default_empty():
    cfg = _tool_cfg()
    assert cfg.get_opts().strategy == ""


def test_synth_tool_config_strategy_override():
    from rtl_buddy.config.synth import SynthToolConfigFile, SynthToolOptsFile

    opts_file = SynthToolOptsFile(synth_args="", abc_args="", strategy="TIMING")
    cfg_file = SynthToolConfigFile(name="openroad", tool="openroad", opts=opts_file)
    cfg = SynthToolConfig(cfg_file)
    assert cfg.get_opts().strategy == "TIMING"


def test_synth_tool_config_strategy_via_override_dict():
    cfg = _tool_cfg()
    opts = cfg.get_opts({"strategy": "AREA"})
    assert opts.strategy == "AREA"


# SynthPlatformConfig pdk, corner and lef paths


def _make_pdk(name, root_cfg_path, *, tech_lef="", macro_lef="", corners=None):
    from rtl_buddy.config.pdk import PdkConfig, PdkConfigFile

    return PdkConfig(
        PdkConfigFile(
            name=name,
            corners=corners or {"typ": "lib/cells.lib"},
            tech_lef=tech_lef,
            macro_lef=macro_lef,
        ),
        root_cfg_path,
    )


def test_synth_platform_config_lef_paths_empty_when_pdk_has_no_lef(tmp_path):
    from rtl_buddy.config.synth import SynthPlatformConfigFile, SynthPlatformConfig

    root_cfg_path = str(tmp_path / "root_config.yaml")
    pdk = _make_pdk("nangate45", root_cfg_path)
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(name="nangate45_typ", pdk="nangate45"),
        lambda _name: pdk,
    )
    assert cfg.get_lef_paths() == []
    assert cfg.get_paths() == [str(tmp_path / "lib" / "cells.lib")]


def test_synth_platform_config_reads_every_macro_lef_in_order(tmp_path):
    from rtl_buddy.config.synth import SynthPlatformConfigFile, SynthPlatformConfig

    root_cfg_path = str(tmp_path / "root_config.yaml")
    pdk = _make_pdk(
        "asap7",
        root_cfg_path,
        tech_lef="lef/tech.lef",
        macro_lef=["lef/cells_R.lef", "lef/cells_L.lef"],
    )
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(name="asap7_ss", pdk="asap7"), lambda _name: pdk
    )
    assert cfg.get_lef_paths() == [
        str(tmp_path / "lef" / "tech.lef"),
        str(tmp_path / "lef" / "cells_R.lef"),
        str(tmp_path / "lef" / "cells_L.lef"),
    ]


def test_synth_platform_config_lef_paths_from_pdk(tmp_path):
    from rtl_buddy.config.synth import SynthPlatformConfigFile, SynthPlatformConfig

    root_cfg_path = str(tmp_path / "root_config.yaml")
    pdk = _make_pdk(
        "nangate45",
        root_cfg_path,
        tech_lef="lef/tech.lef",
        macro_lef="lef/cells.lef",
    )
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(name="nangate45_typ", pdk="nangate45"),
        lambda _name: pdk,
    )
    assert cfg.get_lef_paths() == [
        str(tmp_path / "lef" / "tech.lef"),
        str(tmp_path / "lef" / "cells.lef"),
    ]


# OpenRoadSynth artefact paths and script generation


class _FakePlatformCfgWithLef:
    def __init__(self, path, lef_paths=None, dont_use_cells=()):
        self._path = path
        self._lef_paths = lef_paths or []
        self._dont_use_cells = list(dont_use_cells)

    def get_paths(self):
        return [self._path] if isinstance(self._path, str) else list(self._path)

    def get_lef_paths(self):
        return self._lef_paths

    def get_dont_use_cells(self):
        return list(self._dont_use_cells)


class _FakeRootCfgOR:
    def __init__(self, lib_map, lef_map=None, dont_use_cells=()):
        self._lib_map = lib_map
        self._lef_map = lef_map or {}
        self._dont_use_cells = list(dont_use_cells)

    def get_synth_platform_cfg(self, name):
        from rtl_buddy.errors import FatalRtlBuddyError

        if name not in self._lib_map:
            raise FatalRtlBuddyError(f"synthesis library '{name}' not found")
        lef_paths = self._lef_map.get(name, [])
        return _FakePlatformCfgWithLef(
            self._lib_map[name], lef_paths, self._dont_use_cells
        )

    def get_synth_tool_cfg(self, name):
        from rtl_buddy.errors import FatalRtlBuddyError

        raise FatalRtlBuddyError(f"tool '{name}' not found")


def _make_or_tool_cfg(strategy=""):
    from rtl_buddy.config.synth import SynthToolConfigFile, SynthToolOptsFile

    opts_file = SynthToolOptsFile(synth_args="", abc_args="", strategy=strategy)
    cfg_file = SynthToolConfigFile(name="openroad", tool="openroad", opts=opts_file)
    return SynthToolConfig(cfg_file)


def _make_openroad(tmp_path, synth_cfg=None, tool_cfg=None, root_cfg=None):
    from rtl_buddy.tools.synth_openroad import OpenRoadSynth

    synth_cfg = synth_cfg or _make_synth_cfg()
    tool_cfg = tool_cfg or _make_or_tool_cfg()
    return OpenRoadSynth(
        name="test/openroad",
        synth_cfg=synth_cfg,
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
        yosys_executable="yosys",
    )


def test_openroad_synth_artefact_dir_created(tmp_path):
    or_synth = _make_openroad(tmp_path)
    assert Path(or_synth.artefact_dir).is_dir()
    assert Path(or_synth.artefact_dir).name == "test_synth"


def test_openroad_yosys_script_has_liberty_and_netlist(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert f"read_liberty -lib {lib}" in script
    assert f"dfflibmap -liberty {lib}" in script
    assert f"abc -liberty {lib}" in script
    assert "write_verilog" in script
    assert "write_rtlil" not in script


def test_openroad_stages_both_honour_pdk_dont_use_cells(tmp_path):
    """Stage 1 maps with the exclusions; stage 2 may resynthesize, so it needs `set_dont_use` after `link_design` (OpenROAD 26Q2 refuses it with no linked network)."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "tech.lef"
    lef.write_text("")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)},
        lef_map={"mylib": [str(lef)]},
        dont_use_cells=["AND2_X1", "*_X32"],
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )

    yosys_script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert f"dfflibmap -dont_use AND2_X1 -dont_use *_X32 -liberty {lib}" in yosys_script
    assert f"abc -liberty {lib} -dont_use AND2_X1 -dont_use *_X32 " in yosys_script

    or_script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    assert "set_dont_use [list AND2_X1 *_X32]" in or_script
    assert or_script.index("link_design") < or_script.index("set_dont_use")
    assert or_script.index("set_dont_use") < or_script.index("report_design_area")


def test_openroad_dont_use_comes_before_the_resynthesis(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "tech.lef"
    lef.write_text("")
    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)},
        lef_map={"mylib": [str(lef)]},
        dont_use_cells=["AND2_X1"],
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )
    or_synth._resynth_cmd = lambda: "resynth_annealing"

    or_script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()

    assert or_script.index("set_dont_use") < or_script.index("resynth_annealing")


def test_openroad_script_has_no_dont_use_when_the_pdk_names_none(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "tech.lef"
    lef.write_text("")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )

    assert "-dont_use" not in Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert (
        "set_dont_use"
        not in Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    )


def test_openroad_yosys_script_strips_formal_cells_after_synth(tmp_path):
    """The OpenROAD backend's stage-1 yosys script strips formal cells after synth and before the netlist is written, as the YosysSynth script does."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    root_cfg = _FakeRootCfgOR(lib_map={"mylib": str(lib)})
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert "chformal -remove" in script
    assert script.index("chformal -remove") > script.index("synth -top top")
    assert script.index("chformal -remove") < script.index("write_verilog")


def test_openroad_or_script_has_lef_liberty_verilog_sdc(tmp_path):
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -period 10.0 [get_ports clk]\n")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top", platform="mylib", constraints=str(sdc)
        ),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()

    assert f"read_lef {lef}" in script
    assert f"read_liberty {lib}" in script
    assert "read_verilog" in script
    assert "link_design top" in script
    assert f"read_sdc {sdc}" in script
    assert "report_design_area" in script
    assert "report_checks -path_delay max" in script
    assert "report_worst_slack -max" in script
    assert "report_tns" in script


def test_openroad_or_script_no_sdc_omits_timing_reports(tmp_path):
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib", constraints=None),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()

    assert "read_sdc" not in script
    assert "report_wns" not in script
    assert "report_tns" not in script
    assert "report_design_area" in script


def _bb_src(tmp_path, module="mymacro", extra_module=None):
    """A source file with one (* blackbox *) module, and optionally a real one."""
    body = (
        "(* blackbox *)\n"
        f"module {module} (\n"
        "  input  wire        clk,\n"
        "  input  wire [7:0]  addr,\n"
        "  output wire [31:0] q\n"
        ");\n"
        "  reg [31:0] mem [0:255];\n"
        "  always @(posedge clk) q <= mem[addr];\n"
        "endmodule\n"
    )
    if extra_module:
        body += f"module {extra_module} (input wire a, output wire z);\n"
        body += "  assign z = ~a;\n"
        body += "endmodule\n"
    src = tmp_path / "macro_bb.v"
    src.write_text(body)
    return src


def _write_filelist(or_synth, src):
    """The stub writer reads the filelist the Yosys stage generated in the artefact directory."""
    fl = Path(or_synth._filelist_path())
    fl.parent.mkdir(parents=True, exist_ok=True)
    fl.write_text(f"-v {src}\n")
    return fl


def test_masters_from_lef_and_liberty_reads_both(tmp_path):
    lef = tmp_path / "macro.lef"
    lef.write_text(
        "VERSION 5.7 ;\nMACRO mymacro\n  CLASS BLOCK ;\n  SIZE 10 BY 10 ;\nEND mymacro\n"
    )
    lib = tmp_path / "macro.lib"
    lib.write_text('library (l) {\n  cell ("othermacro") {\n    area : 1 ;\n  }\n}\n')

    or_synth = _make_openroad(tmp_path)
    masters = or_synth._masters_from_lef_and_liberty([str(lef)], [str(lib)])

    assert masters == {"mymacro", "othermacro"}


def test_masters_from_lef_and_liberty_reads_a_split_cell_declaration(tmp_path):
    """Some generated Liberty puts the cell name on the line after `cell`."""
    lib = tmp_path / "split.lib"
    lib.write_text(
        'library (l) {\n  cell\n  ("splitmacro") {\n    area : 1 ;\n  }\n}\n'
    )

    or_synth = _make_openroad(tmp_path)
    assert or_synth._masters_from_lef_and_liberty([], [str(lib)]) == {"splitmacro"}


def test_masters_from_lef_and_liberty_ignores_lef_cells_in_liberty_position(tmp_path):
    """A LEF is scanned for MACRO only and a Liberty for `cell (...)` only, so stray lines of the other kind add no name."""
    lef = tmp_path / "odd.lef"
    lef.write_text("MACRO realmacro\n  CLASS BLOCK ;\nEND realmacro\n")
    lib = tmp_path / "odd.lib"
    lib.write_text("library (l) {\n  cell (realcell) { area : 1 ; }\n}\n")

    or_synth = _make_openroad(tmp_path)
    assert or_synth._masters_from_lef_and_liberty([str(lef)], [str(lib)]) == {
        "realmacro",
        "realcell",
    }


def test_masters_from_lef_and_liberty_tolerates_missing_files(tmp_path):
    or_synth = _make_openroad(tmp_path)
    assert or_synth._masters_from_lef_and_liberty(["/nope.lef"], ["/nope.lib"]) == set()


def _plan(or_synth, masters=()):
    """The stub plan for the artefact filelist, with `masters` as the LEF/Liberty macros."""
    or_synth._masters_from_lef_and_liberty = lambda lefs, libs: set(masters)
    return or_synth._blackbox_stub_plan(or_synth._filelist_path(), [], [])


def test_blackbox_stub_planned_when_no_lef_or_liberty_master(tmp_path):
    """Without a LEF or Liberty master, link_design needs the blackbox stub."""
    src = _bb_src(tmp_path)
    or_synth = _make_openroad(
        tmp_path, synth_cfg=_make_synth_cfg(name="test_synth", model_name="top")
    )
    _write_filelist(or_synth, src)

    assert _plan(or_synth) == [
        (str(Path(or_synth.artefact_dir) / "or_macro_bb.v"), ["mymacro"])
    ]


def test_blackbox_stub_dropped_when_lef_supplies_the_master(tmp_path):
    """A macro whose LEF the script reads is not also declared in Verilog, since the Verilog module would shadow the LEF master."""
    src = _bb_src(tmp_path)
    or_synth = _make_openroad(
        tmp_path, synth_cfg=_make_synth_cfg(name="test_synth", model_name="top")
    )
    _write_filelist(or_synth, src)

    assert _plan(or_synth, {"mymacro"}) == []


def test_blackbox_stub_plan_leaves_out_a_files_other_modules(tmp_path):
    """rtl_buddy#762: a real module beside the stub is in the netlist already, and its SV would fail STA-0171."""
    src = _bb_src(tmp_path, extra_module="glue")
    or_synth = _make_openroad(
        tmp_path, synth_cfg=_make_synth_cfg(name="test_synth", model_name="top")
    )
    _write_filelist(or_synth, src)

    [(stub, names)] = _plan(or_synth)
    assert names == ["mymacro"]
    # With the blackbox mastered, nothing is left to stub.
    or_synth._bb_stub_plan = None
    assert _plan(or_synth, {"mymacro"}) == []


_MIXED_SV = """\
// A blackbox stub and SystemVerilog in one file (rtl_buddy#762).
(* blackbox *)
module mymacro (
  input  logic       clk,
  input  logic [7:0] d,
  output logic [7:0] q
);
endmodule

module glue (input logic clk, input logic [7:0] a, output logic [7:0] z);
  always_ff @(posedge clk) z <= ~a;
endmodule

(* blackbox *) module unused_bb (input logic a);
endmodule
"""

_MIXED_TOP = """\
module top (input logic clk, input logic [7:0] d, output logic [7:0] q);
  logic [7:0] m;
  mymacro u_m (.clk(clk), .d(d), .q(m));
  glue    u_g (.clk(clk), .a(m), .z(q));
endmodule
"""


def _mixed_or_synth(tmp_path):
    """An OpenROAD run over `_MIXED_SV` and `_MIXED_TOP`, with an empty Liberty and LEF."""
    mixed = tmp_path / "mixed.sv"
    mixed.write_text(_MIXED_SV)
    top = tmp_path / "top.sv"
    top.write_text(_MIXED_TOP)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            name="test_synth", model_name="top", platform="mylib"
        ),
        root_cfg=root_cfg,
    )
    fl = Path(or_synth._filelist_path())
    fl.write_text(f"-v {mixed}\n{top}\n")
    return or_synth, fl, lib, lef


def test_yosys_script_writes_only_the_blackboxes_after_the_netlist(tmp_path):
    """Stage 1 writes each file's blackboxes as Verilog-2001 stubs, after the netlist and before `stat`."""
    or_synth, fl, _, _ = _mixed_or_synth(tmp_path)
    lines = Path(or_synth._write_yosys_script(str(fl))).read_text().splitlines()

    stub = Path(or_synth.artefact_dir) / "or_mixed.sv"
    netlist = lines.index(f"write_verilog {or_synth._yosys_netlist_path()}")
    assert lines[netlist + 1 : netlist + 4] == [
        "select =mymacro =unused_bb",
        f"write_verilog -noattr -blackboxes -selected {stub}",
        "select -clear",
    ]
    assert lines[netlist + 4].startswith("stat")


def test_yosys_script_writes_no_stub_without_a_blackbox(tmp_path):
    or_synth, fl, _, _ = _mixed_or_synth(tmp_path)
    Path(fl).write_text(f"{tmp_path / 'top.sv'}\n")
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert "-blackboxes" not in script
    assert "select" not in script


def test_or_script_reads_a_stub_only_once_yosys_wrote_a_module(tmp_path):
    """Stage 2 reads a stub that declares a module; one with none (every blackbox unused) or none at all is skipped."""
    or_synth, fl, lib, lef = _mixed_or_synth(tmp_path)
    stub = Path(or_synth.artefact_dir) / "or_mixed.sv"

    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    assert str(stub) not in script

    stub.write_text("/* Generated by Yosys */\n")
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    assert str(stub) not in script

    stub.write_text("module mymacro(clk, d, q);\n  input clk;\nendmodule\n")
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    netlist = f"read_verilog {or_synth._yosys_netlist_path()}"
    assert f"{netlist}\nread_verilog {stub}\nlink_design top" in script


def test_or_script_stub_read_for_a_verilog_stub_file_is_unchanged(tmp_path):
    """A Verilog-2001 stub alone in its file keeps its `read_verilog <artefacts>/or_<file>` line."""
    src = _bb_src(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            name="test_synth", model_name="top", platform="mylib"
        ),
        root_cfg=root_cfg,
    )
    fl = _write_filelist(or_synth, src)
    ys = Path(or_synth._write_yosys_script(str(fl))).read_text()
    stub = Path(or_synth.artefact_dir) / "or_macro_bb.v"
    assert f"write_verilog -noattr -blackboxes -selected {stub}" in ys

    stub.write_text("module mymacro(clk, addr, q);\nendmodule\n")
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    assert f"read_verilog {stub}\nlink_design top" in script


_YOSYS = shutil.which("yosys")
_OPENROAD = shutil.which("openroad")


@pytest.mark.skipif(_YOSYS is None, reason="yosys not installed")
def test_yosys_writes_a_verilog_2001_stub_from_a_mixed_sv_file(tmp_path):
    """rtl_buddy#762 end to end: the stub Yosys writes from a mixed SV file declares only the
    blackbox, in Verilog-2001, and OpenROAD's `read_verilog` accepts it.
    """
    or_synth, fl, _, _ = _mixed_or_synth(tmp_path)
    cmds = or_synth._blackbox_stub_cmds(str(fl), [])
    script = tmp_path / "stub.ys"
    script.write_text(
        "\n".join(
            [
                f"read_verilog -sv -defer {tmp_path / 'mixed.sv'}",
                f"read_verilog -sv -defer {tmp_path / 'top.sv'}",
                "synth -top top",
                *cmds,
            ]
        )
        + "\n"
    )
    subprocess.run([_YOSYS, "-q", "-s", str(script)], check=True, capture_output=True)

    stub = Path(or_synth.artefact_dir) / "or_mixed.sv"
    text = stub.read_text()
    assert "module mymacro(clk, d, q);" in text
    assert "input [7:0] d;" in text and "output [7:0] q;" in text
    for absent in ("glue", "unused_bb", "logic", "always", "(*"):
        assert absent not in text
    assert or_synth._or_blackbox_stubs([], []) == [str(stub)]

    if _OPENROAD is None:
        return
    tcl = tmp_path / "read.tcl"
    tcl.write_text(f"read_verilog {stub}\n")
    result = subprocess.run(
        [_OPENROAD, "-no_init", "-exit", str(tcl)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "STA-0171" not in result.stdout + result.stderr


def test_or_script_omits_stub_read_for_a_lef_backed_macro(tmp_path):
    """The script writer omits the stub read_verilog for a LEF-backed macro."""
    src = _bb_src(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "macro.lef"
    lef.write_text("MACRO mymacro\n  CLASS BLOCK ;\nEND mymacro\n")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            name="test_synth", model_name="top", platform="mylib"
        ),
        root_cfg=root_cfg,
    )
    _write_filelist(or_synth, src)
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()

    assert f"read_lef {lef}" in script
    assert "or_macro_bb.v" not in script
    assert "link_design top" in script


def test_openroad_or_script_timing_strategy_adds_resynth(tmp_path):
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -period 10.0 [get_ports clk]\n")

    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top", platform="mylib", constraints=str(sdc)
        ),
        tool_cfg=_make_or_tool_cfg(strategy="TIMING"),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    assert "resynth_annealing" in script


# OpenRoadSynth frontend pickup from the yosys tool config


class _FakeRootCfgORWithYosys:
    """Variant of _FakeRootCfgOR that exposes a yosys tool config so the elaboration stage finds frontend and plugin-path settings."""

    def __init__(self, lib_map, lef_map=None, yosys_opts=None):
        self._lib_map = lib_map
        self._lef_map = lef_map or {}
        self._yosys_opts = yosys_opts

    def get_synth_platform_cfg(self, name):
        from rtl_buddy.errors import FatalRtlBuddyError

        if name not in self._lib_map:
            raise FatalRtlBuddyError(f"synthesis library '{name}' not found")
        lef_paths = self._lef_map.get(name, [])
        return _FakePlatformCfgWithLef(self._lib_map[name], lef_paths)

    def get_synth_tool_cfg(self, name):
        from rtl_buddy.errors import FatalRtlBuddyError
        from rtl_buddy.config.synth import SynthToolConfigFile

        if name != "yosys" or self._yosys_opts is None:
            raise FatalRtlBuddyError(f"tool '{name}' not found")
        cfg_file = SynthToolConfigFile(
            name="yosys", tool="yosys", opts=self._yosys_opts
        )
        return SynthToolConfig(cfg_file)


def test_openroad_yosys_stage_picks_up_yosys_frontend_from_root_cfg(tmp_path):
    """With `tool: openroad`, the Yosys elaboration stage reads frontend and plugin-path from the yosys tool config and tool_overrides.yosys, not from the openroad tool config."""
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    root_cfg = _FakeRootCfgORWithYosys(
        lib_map={"mylib": str(lib)},
        yosys_opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert f"plugin -i {plugin}" in script
    assert "read_slang --std 1800-2017 --top top" in script
    assert "read_verilog -sv -defer" not in script


def test_openroad_yosys_stage_picks_up_yosys_tool_overrides(tmp_path):
    """A `tool_overrides.yosys` block in synth.yaml reaches the OpenROAD backend's Yosys elaboration stage."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    from rtl_buddy.config.synth import SynthToolOptsFile

    # The yosys tool defaults to the verilog frontend; the per-block override flips to slang.
    root_cfg = _FakeRootCfgORWithYosys(
        lib_map={"mylib": str(lib)},
        yosys_opts=SynthToolOptsFile(),  # all defaults: frontend="verilog"
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top",
            platform="mylib",
            tool_overrides={"yosys": {"frontend": "slang", "plugin_path": str(plugin)}},
        ),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert "read_slang" in script
    assert "read_verilog -sv -defer" not in script


def test_openroad_falls_back_to_openroad_opts_when_no_yosys_tool_cfg(tmp_path):
    """Without a yosys tool entry, the OpenROAD backend falls back to its own opts (default frontend verilog)."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    root_cfg = _FakeRootCfgOR(lib_map={"mylib": str(lib)})
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert "read_verilog -sv -defer" in script
    assert "read_slang" not in script


def test_openroad_yosys_stage_forwards_single_unit(tmp_path):
    """A single_unit override on the yosys block reaches the read_slang of the OpenROAD elaboration stage."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    from rtl_buddy.config.synth import SynthToolOptsFile

    root_cfg = _FakeRootCfgORWithYosys(
        lib_map={"mylib": str(lib)},
        yosys_opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top",
            platform="mylib",
            tool_overrides={"yosys": {"single_unit": True}},
        ),
        root_cfg=root_cfg,
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert f"read_slang --std 1800-2017 --top top --single-unit {sv}" in script


def test_openroad_yosys_stage_surfaces_bad_single_unit_type(tmp_path):
    """A config error while resolving yosys opts is not swallowed by the `no yosys tool entry` fallback, which covers the lookup only; otherwise `frontend: slang` would silently become read_verilog."""
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    root_cfg = _FakeRootCfgORWithYosys(
        lib_map={"mylib": str(lib)},
        yosys_opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top",
            platform="mylib",
            tool_overrides={"yosys": {"single_unit": "yes"}},
        ),
        root_cfg=root_cfg,
    )
    with pytest.raises(FatalRtlBuddyError, match="must be a bool"):
        or_synth._write_yosys_script(str(fl))


def test_openroad_yosys_stage_warns_on_unknown_yosys_override(tmp_path, caplog):
    """An unknown key warns, and the yosys opts still win over the openroad tool's opts."""
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    root_cfg = _FakeRootCfgORWithYosys(
        lib_map={"mylib": str(lib)},
        yosys_opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top",
            platform="mylib",
            tool_overrides={"yosys": {"single-unit": True}},
        ),
        root_cfg=root_cfg,
    )
    with caplog.at_level("WARNING"):
        script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert "'single-unit' -> 'single_unit'" in caplog.text
    assert "read_slang" in script
    assert "--single-unit" not in script


# OpenRoadSynth output parsing


def test_openroad_parse_area():
    or_synth = _make_openroad(Path("/tmp"))
    log = "Design area 179 um^2 100% utilization.\n"
    assert or_synth._parse_or_area_um2(log) == 179.0


def test_openroad_parse_wns_met():
    or_synth = _make_openroad(Path("/tmp"))
    assert or_synth._parse_or_wns("            6.754   slack (MET)\n") == pytest.approx(
        6.754
    )


def test_openroad_parse_wns_violated():
    or_synth = _make_openroad(Path("/tmp"))
    assert or_synth._parse_or_wns(
        "           -0.431   slack (VIOLATED)\n"
    ) == pytest.approx(-0.431)


def test_openroad_parse_wns_prefers_report_worst_slack():
    # `report_worst_slack -max` is authoritative over per-group path summaries, which may appear in any order.
    log = (
        "            6.754   slack (MET)\n"
        "           -0.431   slack (VIOLATED)\n"
        "worst slack max -2.150\n"
    )
    or_synth = _make_openroad(Path("/tmp"))
    assert or_synth._parse_or_wns(log) == pytest.approx(-2.150)


def test_openroad_parse_wns_multi_group_fallback_picks_min():
    # A legacy log without `report_worst_slack`: scan every `slack (...)` line and return the minimum; the first match is not the WNS on multi-clock designs.
    log = (
        "            3.054   slack (MET)\n"
        "           -2.000   slack (VIOLATED)\n"
        "          -11.867   slack (VIOLATED)\n"
        "         -556.494   slack (VIOLATED)\n"
        "            5.919   slack (MET)\n"
    )
    or_synth = _make_openroad(Path("/tmp"))
    assert or_synth._parse_or_wns(log) == pytest.approx(-556.494)


def test_openroad_parse_tns_with_corner():
    or_synth = _make_openroad(Path("/tmp"))
    assert or_synth._parse_or_tns("tns max -3.964\n") == pytest.approx(-3.964)


def test_openroad_parse_area_missing_returns_none():
    or_synth = _make_openroad(Path("/tmp"))
    assert or_synth._parse_or_area_um2("no area here\n") is None


def test_openroad_scrapes_the_yosys_log_for_the_top_module(tmp_path):
    """Stage 1's Yosys log is scraped like the `yosys` backend's: anchored to the top, last match otherwise."""
    or_synth = _make_openroad(tmp_path)
    assert or_synth._parse_area_um2(_HIER_STAT_LOG, "my_module") == pytest.approx(
        12.768
    )
    assert or_synth._parse_gate_count(_HIER_STAT_LOG, "my_module") == 5
    assert or_synth._parse_area_um2(_HIER_STAT_LOG) == pytest.approx(12.768)
    assert or_synth._parse_gate_count(_HIER_STAT_LOG) == 5
    assert or_synth._parse_area_um2(_FLAT_STAT_LOG, "my_module") == pytest.approx(5.586)
    assert or_synth._parse_gate_count(_FLAT_STAT_LOG, "my_module") == 2


# OpenRoadSynth run() fails without library or lef


def test_openroad_run_fails_without_library(tmp_path, monkeypatch):
    or_synth = _make_openroad(tmp_path, synth_cfg=_make_synth_cfg(platform=None))
    result = or_synth.run()
    assert isinstance(result, SynthFailResults)
    assert "liberty" in result.results["desc"].lower()


def test_openroad_run_fails_without_lef(tmp_path, monkeypatch):
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    root_cfg = _FakeRootCfgOR(lib_map={"mylib": str(lib)}, lef_map={})
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="mylib"),
        root_cfg=root_cfg,
    )
    result = or_synth.run()
    assert isinstance(result, SynthFailResults)
    assert "lef" in result.results["desc"].lower()


def test_synth_suite_config_loads_xfail_flags(tmp_path):
    (tmp_path / "models.yaml").write_text(_MODELS_YAML)
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config

        syntheses:
          - name: "synth_xfail"
            desc: "expected-fail synth, non-strict"
            model: "mod_a"
            model_path: "models.yaml"
            tool: "yosys"
            xfail: true
          - name: "synth_xfail_strict"
            desc: "expected-fail synth, strict"
            model: "mod_a"
            model_path: "models.yaml"
            tool: "yosys"
            xfail_strict: true
          - name: "synth_normal"
            desc: "normal"
            model: "mod_a"
            model_path: "models.yaml"
            tool: "yosys"
    """)
    )
    cfg = SynthSuiteConfig(str(tmp_path / "synth.yaml"))
    assert cfg.get_syntheses("synth_xfail")[0].is_xfail() is True
    assert cfg.get_syntheses("synth_xfail")[0].get_xfail_strict() is False
    assert cfg.get_syntheses("synth_xfail_strict")[0].is_xfail() is True
    assert cfg.get_syntheses("synth_xfail_strict")[0].get_xfail_strict() is True
    assert cfg.get_syntheses("synth_normal")[0].is_xfail() is False


# Log events: human messages


@pytest.mark.parametrize(
    "event,fields,expected_substrings",
    [
        (
            "synth.single_unit_ignored",
            {"frontend": "verilog", "top": "my_top"},
            ["single_unit", "verilog", "slang"],
        ),
        (
            "synth.best_effort_hierarchy_ignored",
            {"frontend": "verilog", "top": "my_top"},
            ["best_effort_hierarchy", "verilog", "slang"],
        ),
        (
            "synth_tool_config.unknown_override",
            {
                "tool": "yosys",
                "unknown": ["single-unit"],
                "accepted": ["frontend", "single_unit"],
                "hints": ["'single-unit' -> 'single_unit'"],
            },
            [
                "tool_overrides.yosys",
                "single-unit",
                "ignored",
                "single_unit",
                "did you mean",
                "snake_case",
            ],
        ),
        (
            "synth.abc_args_ignored",
            {"synth": "demo", "abc_args": "-fast"},
            ["abc-args", "-fast", "demo", "abc-script"],
        ),
        (
            "synth_tool_config.override_type",
            {"tool": "yosys", "key": "single_unit", "expected": "bool", "got": "str"},
            ["tool_overrides.yosys.single_unit", "bool", "str"],
        ),
        (
            "synth_tool_config.override_not_mapping",
            {"tool": "yosys", "got": "str"},
            ["tool_overrides.yosys", "mapping", "str"],
        ),
        pytest.param(
            "synth.failed",
            {"synth": "demo", "returncode": 17, "log": "a/synth_yosys.log"},
            ['"demo"', "exited with code 17", "a/synth_yosys.log"],
            id="synth.failed-exit",
        ),
        pytest.param(
            "synth.failed",
            {
                "synth": "demo",
                "returncode": -9,
                "signal": "SIGKILL",
                "log": "a/synth_yosys.log",
            },
            ["killed by SIGKILL", "out-of-memory", "a/synth_yosys.log"],
            id="synth.failed-sigkill",
        ),
        pytest.param(
            "synth.failed",
            {"synth": "demo", "returncode": 0, "log": "a/synth_yosys.log"},
            ["exited 0", "correctness gate", "a/synth_yosys.log"],
            id="synth.failed-check",
        ),
        pytest.param(
            "synth.failed",
            {"synth": "demo", "log": "a/synth_yosys.log"},
            ['"demo"', "before the tool started"],
            id="synth.failed-not-started",
        ),
    ],
)
def test_synth_override_human_messages_are_specific(event, fields, expected_substrings):
    """Every WARNING/ERROR event has a dedicated human message case; otherwise `rtl_buddy.log` renders the lossy dotted-event fallback."""
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(event, fields)
    assert msg != event.replace(".", " ")
    for sub in expected_substrings:
        assert sub in msg, f"{event}: {sub!r} not in {msg!r}"


# Synthesis netlists are cleared before each run


def test_yosys_failed_rerun_leaves_no_stale_netlist(tmp_path, monkeypatch):
    """A failed rerun leaves no stale `synth_netlist.v` or `synth.rtlil`, which `rb pnr` and `rb power` resolve by `isfile` alone."""
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )

    mapped = Path(ys.artefact_dir) / "synth_netlist.v"
    rtlil = Path(ys.artefact_dir) / "synth.rtlil"
    mapped.write_text("module stale_top(); endmodule\n")
    rtlil.write_text("# stale rtlil\n")

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _fake_managed_process(returncode=1)
    )

    result = ys.run()

    assert isinstance(result, SynthFailResults)
    assert not mapped.exists()
    assert not rtlil.exists()


def test_yosys_backend_kill_names_the_signal(tmp_path, monkeypatch, caplog):
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    calls = []
    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module,
        "run_managed_process",
        _fake_managed_process(returncode=-9, calls=calls),
    )

    with caplog.at_level(logging.WARNING):
        result = ys.run()

    log = ys._log_path()
    assert len(calls) == 1
    assert isinstance(result, SynthFailResults)
    assert result.results["desc"].startswith(
        "Yosys was killed by SIGKILL (returncode -9); a SIGKILL usually comes "
        "from the out-of-memory killer"
    )
    assert result.results["desc"].endswith(f"; see {log}")
    assert [
        r.rtl_fields
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.failed"
    ] == [{"synth": "s", "returncode": -9, "signal": "SIGKILL", "log": log}]


def test_openroad_failed_yosys_stage_leaves_no_stale_netlist(tmp_path, monkeypatch):
    """A failed stage 1 leaves no netlist for stage 2, `rb pnr` or `rb power`."""
    from rtl_buddy.tools import synth_openroad as synth_openroad_module

    model = _setup_run(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="openroad",
        constraints=None,
        params=None,
        defines=None,
        platform="mylib",
        _reglvl=None,
        tool_overrides=None,
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=synth_cfg,
        root_cfg=_FakeRootCfgOR(
            lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
        ),
    )

    mapped = Path(or_synth.artefact_dir) / "synth_netlist.v"
    rtlil = Path(or_synth.artefact_dir) / "synth.rtlil"
    mapped.write_text("module stale_top(); endmodule\n")
    rtlil.write_text("# stale rtlil\n")

    monkeypatch.setattr(
        synth_openroad_module, "task_status", lambda *a, **kw: nullcontext()
    )

    def _yosys_dies(cmd, **kwargs):
        class _R:
            returncode = 1

        return _R()

    monkeypatch.setattr(synth_openroad_module.subprocess, "run", _yosys_dies)

    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert result.results["desc"].startswith("Yosys exited with code 1; see ")
    assert not mapped.exists()
    assert not rtlil.exists()


def test_yosys_filelist_failure_still_clears_the_netlist(tmp_path, monkeypatch):
    """The clear is the first thing run() does, so a rerun that dies before yosys (here a filelist error) leaves no netlist."""
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )

    mapped = Path(ys.artefact_dir) / "synth_netlist.v"
    rtlil = Path(ys.artefact_dir) / "synth.rtlil"
    mapped.write_text("module stale_top(); endmodule\n")
    rtlil.write_text("# stale rtlil\n")

    def _boom(*a, **kw):
        raise FilelistError("source file vanished")

    monkeypatch.setattr(YosysSynth, "_write_filelist", _boom)

    result = ys.run()

    assert isinstance(result, SynthFailResults)
    assert "Filelist error" in result.results["desc"]
    assert not mapped.exists()
    assert not rtlil.exists()


def test_openroad_pre_yosys_gate_still_clears_the_netlist(tmp_path):
    """run() clears before every gate, so a return that never reaches yosys (here the "requires Liberty" gate and the non-automatic-function gate) leaves no netlist."""
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="openroad",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    or_synth = _make_openroad(tmp_path, synth_cfg=synth_cfg)

    mapped = Path(or_synth.artefact_dir) / "synth_netlist.v"
    rtlil = Path(or_synth.artefact_dir) / "synth.rtlil"
    mapped.write_text("module stale_top(); endmodule\n")
    rtlil.write_text("# stale rtlil\n")

    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert "requires Liberty" in result.results["desc"]
    assert not mapped.exists()
    assert not rtlil.exists()


def test_openroad_failed_sta_stage_removes_the_netlist(tmp_path, monkeypatch):
    """A stage 2 failure after a successful stage 1 removes stage 1's netlist, because `rb synth` reports FAIL."""
    from rtl_buddy.tools import synth_openroad as synth_openroad_module

    model = _setup_run(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="openroad",
        constraints=None,
        params=None,
        defines=None,
        platform="mylib",
        _reglvl=None,
        tool_overrides=None,
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=synth_cfg,
        root_cfg=_FakeRootCfgOR(
            lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
        ),
    )
    netlist = Path(or_synth.artefact_dir) / "synth_netlist.v"

    monkeypatch.setattr(
        synth_openroad_module, "task_status", lambda *a, **kw: nullcontext()
    )

    def _stages(cmd, **kwargs):
        class _R:
            returncode = 0

        exe = str(cmd[0])
        if "yosys" in exe:
            # Stage 1 succeeds and publishes the netlist.
            netlist.write_text("module demo_top(); endmodule\n")
            return _R()
        # Stage 2 (OpenROAD STA) dies.
        _R.returncode = 1
        return _R()

    monkeypatch.setattr(synth_openroad_module.subprocess, "run", _stages)

    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert netlist.exists() is False, "a failed synthesis must publish no netlist"


def test_yosys_nonzero_exit_after_writing_removes_the_netlist(tmp_path, monkeypatch):
    """A nonzero Yosys exit after it wrote the netlist removes the netlist; the trailing `stat` runs after the write."""
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    netlist = Path(ys.artefact_dir) / "synth_netlist.v"

    def _writes_then_dies(cmd, stdout, stderr, **kwargs):
        netlist.write_text("module my_module(); endmodule\n")
        return ManagedProcessResult(returncode=1)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(synth_yosys_module, "run_managed_process", _writes_then_dies)

    result = ys.run()

    assert isinstance(result, SynthFailResults)
    assert "code 1" in result.results["desc"]
    assert not netlist.exists()


def test_yosys_error_line_after_writing_removes_the_netlist(tmp_path, monkeypatch):
    """An `ERROR:` line in the log after the netlist was written removes the netlist."""
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    netlist = Path(ys.artefact_dir) / "synth_netlist.v"

    def _writes_then_errors(cmd, stdout, stderr, **kwargs):
        netlist.write_text("module my_module(); endmodule\n")
        stdout.write("ERROR: cell type not found in liberty\n")
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(synth_yosys_module, "run_managed_process", _writes_then_errors)

    result = ys.run()

    assert isinstance(result, SynthFailResults)
    assert "ERROR(s) in synthesis log" in result.results["desc"]
    assert not netlist.exists()


def test_openroad_yosys_stage_writes_then_fails_removes_the_netlist(
    tmp_path, monkeypatch
):
    """A stage-1 crash after the netlist was written also removes it."""
    from rtl_buddy.tools import synth_openroad as synth_openroad_module

    model = _setup_run(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="openroad",
        constraints=None,
        params=None,
        defines=None,
        platform="mylib",
        _reglvl=None,
        tool_overrides=None,
    )
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=synth_cfg,
        root_cfg=_FakeRootCfgOR(
            lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
        ),
    )
    netlist = Path(or_synth.artefact_dir) / "synth_netlist.v"

    monkeypatch.setattr(
        synth_openroad_module, "task_status", lambda *a, **kw: nullcontext()
    )

    def _stage1_writes_then_dies(cmd, **kwargs):
        netlist.write_text("module demo_top(); endmodule\n")

        class _R:
            returncode = 1

        return _R()

    monkeypatch.setattr(
        synth_openroad_module.subprocess, "run", _stage1_writes_then_dies
    )

    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert result.results["desc"].startswith("Yosys exited with code 1; see ")
    assert not netlist.exists()


# Static-lifetime gate and conflicting-driver gate

# The repro, trimmed to the two declarations that matter: `inc` is on line 3 and `same` on line 4.
_STATIC_FN_SRC = dedent("""\
    module my_module;
      typedef logic [4:0] ptr_t;
      function ptr_t inc(input ptr_t p);     return p + 1; endfunction
      function bit   same(input ptr_t a, b); return (a == b); endfunction
    endmodule
""")

_AUTOMATIC_FN_SRC = _STATIC_FN_SRC.replace(
    "function ptr_t", "function automatic ptr_t"
).replace("function bit   same", "function automatic bit same")


def _setup_run_with_source(tmp_path, text):
    """A one-source model whose RTL is `text`."""
    sv = tmp_path / "top.sv"
    sv.write_text(text)
    models_yaml = tmp_path / "models.yaml"
    models_yaml.write_text(
        dedent(f"""\
        rtl-buddy-filetype: model_config
        models:
          - name: "my_module"
            filelist: ["-v {sv}"]
        """)
    )
    from rtl_buddy.config.model import ModelConfig

    return ModelConfig(
        name="my_module", filelist=[f"-v {sv}"], path=str(models_yaml)
    ), sv


def _gate_yosys(
    tmp_path, text, *, opts_overrides=None, tool_overrides=None, defines=None
):
    from rtl_buddy.config.synth import SynthToolOptsFile

    tmp_path = Path(tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    model, sv = _setup_run_with_source(tmp_path, text)
    opts = SynthToolOptsFile(**(opts_overrides or {}))
    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(name="yosys", tool="yosys", opts=opts)
    )
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=defines,
        platform=None,
        _reglvl=None,
        tool_overrides=tool_overrides,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=tool_cfg, suite_dir=str(tmp_path)
    )
    return ys, sv


def _patch_yosys(monkeypatch, *, returncode=0, write_log=None, calls=None):
    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module,
        "run_managed_process",
        _fake_managed_process(returncode=returncode, write_log=write_log, calls=calls),
    )


def test_static_functions_error_fails_before_yosys(tmp_path, monkeypatch):
    calls = []
    ys, sv = _gate_yosys(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    _patch_yosys(monkeypatch, calls=calls)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    desc = result.results["desc"]
    assert f"{sv}:3: function inc" in desc
    assert f"{sv}:4: function same" in desc
    # The gate is a pre-synthesis check: yosys must not have been started.
    assert calls == []


def test_static_functions_error_logs_an_error_event(tmp_path, monkeypatch, caplog):
    import logging

    ys, _ = _gate_yosys(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.DEBUG):
        ys.run()
    # caplog renders the human message, not the dotted event name.
    assert "without an explicit automatic lifetime" in caplog.text


def test_static_functions_warn_passes_and_warns_per_finding(
    tmp_path, monkeypatch, caplog
):
    import logging

    ys, _ = _gate_yosys(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "warn"}
    )
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        result = ys.run()
    assert isinstance(result, SynthPassResults)
    assert caplog.text.count("has static lifetime") == 2
    # The finding survives into the machine-readable envelope.
    assert result.results["static_function_findings"] == 2


def test_static_functions_allow_is_silent(tmp_path, monkeypatch, caplog):
    import logging

    ys, _ = _gate_yosys(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        result = ys.run()
    assert isinstance(result, SynthPassResults)
    assert "static lifetime" not in caplog.text
    assert "static_function_findings" not in result.results


def test_static_functions_default_verilog_frontend_warns(tmp_path, monkeypatch, caplog):
    import logging

    ys, _ = _gate_yosys(tmp_path, _STATIC_FN_SRC)
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        result = ys.run()
    assert isinstance(result, SynthPassResults)
    assert "has static lifetime" in caplog.text


def test_static_functions_gate_is_quiet_on_automatic_sources(
    tmp_path, monkeypatch, caplog
):
    import logging

    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        result = ys.run()
    assert isinstance(result, SynthPassResults)
    assert "static lifetime" not in caplog.text


def test_static_functions_mode_settable_per_run_via_tool_overrides(
    tmp_path, monkeypatch
):
    ys, _ = _gate_yosys(
        tmp_path,
        _STATIC_FN_SRC,
        tool_overrides={"yosys": {"static_functions": "error"}},
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthFailResults)


def test_static_functions_invalid_mode_is_fatal(tmp_path, monkeypatch):
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "loud"}
    )
    _patch_yosys(monkeypatch)
    with pytest.raises(FatalRtlBuddyError, match="static-functions"):
        ys.run()


def test_static_functions_default_is_error_for_slang_and_warn_for_verilog():
    from rtl_buddy.config.synth import SynthToolOpts, resolve_static_functions_mode

    assert resolve_static_functions_mode(SynthToolOpts(frontend="slang")) == "error"
    assert resolve_static_functions_mode(SynthToolOpts(frontend="verilog")) == "warn"
    # An explicit setting wins over the frontend-derived default.
    assert (
        resolve_static_functions_mode(
            SynthToolOpts(frontend="slang", static_functions="warn")
        )
        == "warn"
    )


def test_conflicting_drivers_default_error_fails_the_run(tmp_path, monkeypatch):
    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_yosys(
        monkeypatch,
        write_log=(
            "Warning: multiple conflicting drivers for bad.\\inc.p [4]:\n"
            "    port A[4] of cell $add\n"
            "Warning: multiple conflicting drivers for bad.\\inc.p [3]:\n"
        ),
    )
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "2 'multiple conflicting drivers'" in result.results["desc"]
    assert "synth.log" in result.results["desc"]


def test_conflicting_drivers_allow_keeps_the_run_passing(tmp_path, monkeypatch):
    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={"static_functions": "allow", "conflicting_drivers": "allow"},
    )
    _patch_yosys(
        monkeypatch,
        write_log="Warning: multiple conflicting drivers for bad.\\inc.p [4]:\n",
    )
    assert isinstance(ys.run(), SynthPassResults)


def test_conflicting_drivers_invalid_mode_is_fatal(tmp_path, monkeypatch):
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={"static_functions": "allow", "conflicting_drivers": "warn"},
    )
    _patch_yosys(monkeypatch, write_log="")
    with pytest.raises(FatalRtlBuddyError, match="conflicting-drivers"):
        ys.run()


@pytest.mark.parametrize(
    "line, expected",
    [
        # The real yosys `check` warning, verbatim.
        ("Warning: multiple conflicting drivers for bad.\\inc.p [4]:", True),
        # The same message reported against a source location.
        ("bad.sv:9: Warning: multiple conflicting drivers for bad.\\p:", True),
        # `check -h` help text, echoed into the log by a `help check`.
        ("  - two or more conflicting drivers for one wire", False),
        # A command echo or a comment that merely names the phrase.
        ("yosys> echo multiple conflicting drivers", False),
        ("# multiple conflicting drivers", False),
    ],
)
def test_conflicting_driver_regex_is_anchored_on_the_warning(line, expected):
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    assert bool(find_conflicting_driver_warnings(line + "\n")) is expected


# Unbound interface instances

# Verbatim yosys `hierarchy` warning. `synth` runs `hierarchy` several times, so a log repeats the line; the finder counts instances, not lines.
_UNBOUND_IF_WARNING = (
    "Warning: Could not find interface instance for `bus' in `wrapper_top'\n"
)


def test_unresolved_interfaces_default_warns_without_failing(
    tmp_path, monkeypatch, caplog
):
    """The default for unresolved interfaces warns without failing: the fallback netlist is correct when the interface has no ports the subtree reads, so the default cannot be `error`."""
    import logging

    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_yosys(monkeypatch, write_log=_UNBOUND_IF_WARNING * 3)
    with caplog.at_level(logging.WARNING):
        result = ys.run()
    assert isinstance(result, SynthPassResults)
    # De-duplicated: three `hierarchy` passes, one instance, one warning.
    assert caplog.text.count("wrapper_top.bus") == 1
    # The finding survives into the machine-readable envelope, so a passing run with possibly missing port connections says so.
    assert result.results["unresolved_interfaces"] == 1


def test_unresolved_interfaces_error_fails_the_run(tmp_path, monkeypatch):
    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "unresolved_interfaces": "error",
        },
    )
    _patch_yosys(
        monkeypatch,
        write_log=(
            _UNBOUND_IF_WARNING
            + "Warning: Could not find interface instance for `dbg' in `core'\n"
        ),
    )
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "2 unbound interface instance(s)" in result.results["desc"]
    assert "wrapper_top.bus" in result.results["desc"]
    assert "core.dbg" in result.results["desc"]


def test_unresolved_interfaces_error_drops_the_netlist(tmp_path, monkeypatch):
    """An `error` gate removes the netlist, because Yosys wrote it before the gate fired and the start-of-run cleanup cannot have."""
    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "unresolved_interfaces": "error",
        },
    )
    mapped = Path(ys.artefact_dir) / "synth_netlist.v"

    def _yosys_writes_then_warns(cmd, stdout, stderr, **kwargs):
        mapped.write_text("module disconnected(); endmodule\n")
        stdout.write(_UNBOUND_IF_WARNING)
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _yosys_writes_then_warns
    )
    assert isinstance(ys.run(), SynthFailResults)
    assert not mapped.exists()


def test_unresolved_interfaces_allow_is_silent(tmp_path, monkeypatch, caplog):
    import logging

    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "unresolved_interfaces": "allow",
        },
    )
    _patch_yosys(monkeypatch, write_log=_UNBOUND_IF_WARNING)
    with caplog.at_level(logging.WARNING):
        result = ys.run()
    assert isinstance(result, SynthPassResults)
    assert "interface instance" not in caplog.text
    assert "unresolved_interfaces" not in result.results


def test_unresolved_interfaces_invalid_mode_is_fatal(tmp_path, monkeypatch):
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "unresolved_interfaces": "loud",
        },
    )
    _patch_yosys(monkeypatch, write_log="")
    with pytest.raises(FatalRtlBuddyError, match="unresolved-interfaces"):
        ys.run()


def test_unresolved_interfaces_mode_settable_per_run_via_tool_overrides(
    tmp_path, monkeypatch
):
    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={"static_functions": "allow"},
        tool_overrides={"yosys": {"unresolved_interfaces": "error"}},
    )
    _patch_yosys(monkeypatch, write_log=_UNBOUND_IF_WARNING)
    assert isinstance(ys.run(), SynthFailResults)


def test_unresolved_interfaces_default_is_warn():
    from rtl_buddy.config.synth import (
        SynthToolOpts,
        resolve_unresolved_interfaces_mode,
    )

    assert resolve_unresolved_interfaces_mode(SynthToolOpts()) == "warn"
    assert resolve_unresolved_interfaces_mode(SynthToolOpts(frontend="slang")) == "warn"
    assert (
        resolve_unresolved_interfaces_mode(SynthToolOpts(unresolved_interfaces="error"))
        == "error"
    )


@pytest.mark.parametrize(
    "line, expected",
    [
        # The real yosys `hierarchy` warning, verbatim.
        ("Warning: Could not find interface instance for `bus' in `top'", True),
        # The same message reported against a source location.
        ("top.sv:9: Warning: Could not find interface instance for `b' in `t'", True),
        # A command echo or a comment that merely names the phrase.
        ("yosys> echo Could not find interface instance", False),
        ("# Could not find interface instance for `bus' in `top'", False),
        # The sibling implicit-declaration noise from the same elaboration is a different warning and is not counted.
        ("top.sv:30: Warning: Identifier `\\bus.paddr' is implicitly declared.", False),
    ],
)
def test_unresolved_interface_regex_is_anchored_on_the_warning(line, expected):
    from rtl_buddy.tools.synth_yosys import find_unresolved_interface_warnings

    assert bool(find_unresolved_interface_warnings(line + "\n")) is expected


def test_unresolved_interface_finder_keeps_each_instance_once_in_order():
    from rtl_buddy.tools.synth_yosys import (
        describe_unresolved_interfaces,
        find_unresolved_interface_warnings,
    )

    log = (
        _UNBOUND_IF_WARNING
        + "Warning: Could not find interface instance for `dbg' in `core'\n"
        + _UNBOUND_IF_WARNING
    )
    hits = find_unresolved_interface_warnings(log)
    assert hits == [("bus", "wrapper_top"), ("dbg", "core")]
    assert describe_unresolved_interfaces(hits) == "wrapper_top.bus, core.dbg"


@pytest.mark.parametrize(
    "event, fields, expected_substrings",
    [
        (
            "synth.static_functions",
            {
                "synth": "block",
                "frontend": "slang",
                "count": 2,
                "findings": ["bad.sv:9: function inc", "bad.sv:10: function same"],
            },
            [
                "block",
                "bad.sv:9: function inc",
                "bad.sv:10: function same",
                "slang",
                "static-functions",
            ],
        ),
        (
            "synth.static_function",
            {
                "synth": "block",
                "frontend": "verilog",
                "path": "bad.sv",
                "line": 9,
                "kind": "function",
                "subroutine": "inc",
            },
            ["bad.sv:9", "function inc", "static lifetime"],
        ),
        (
            "synth.conflicting_drivers",
            {"synth": "block", "count": 5, "log": "artefacts/block/synth.log"},
            ["block", "5", "artefacts/block/synth.log", "conflicting-drivers"],
        ),
        (
            "synth.unresolved_interfaces",
            {
                "synth": "block",
                "frontend": "verilog",
                "count": 1,
                "instances": ["top.bus"],
                "log": "artefacts/block/synth.log",
            },
            [
                "block",
                "top.bus",
                "artefacts/block/synth.log",
                "unresolved-interfaces",
            ],
        ),
        (
            "synth.unresolved_interface",
            {
                "synth": "block",
                "frontend": "verilog",
                "instance": "bus",
                "module": "top",
                "log": "artefacts/block/synth.log",
            },
            ["top.bus", "undriven", "slang"],
        ),
    ],
)
def test_gate_human_messages_are_specific(event, fields, expected_substrings):
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(event, fields)
    assert msg != event.replace(".", " ")
    for sub in expected_substrings:
        assert sub in msg, f"{event}: {sub!r} not in {msg!r}"


# Tristate buses are not conflicting drivers

# Verbatim yosys `check` output for two `assign bus = en ? d : 'z;` on an `inout wire [7:0] bus`. Yosys renders an inout port as "module input".
_TRISTATE_WARNING = (
    "Warning: multiple conflicting drivers for tri_top.\\bus [7]:\n"
    "    port Y[7] of cell $2 ($tribuf)\n"
    "    port Y[7] of cell $0 ($tribuf)\n"
    "    module input bus[7]\n"
)

# Corruption shape: one shared formal driven by two flops.
_SHARED_FORMAL_WARNING = (
    "Warning: multiple conflicting drivers for bad.\\inc.p [4]:\n"
    "    port Q[4] of cell $driver$inc.p ($dff)\n"
    "    port Q[4] of cell $driver$rptr ($dff)\n"
)


def test_tristate_only_warnings_are_not_counted():
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    assert find_conflicting_driver_warnings(_TRISTATE_WARNING * 3) == []


def test_shared_formal_warnings_are_counted():
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    assert len(find_conflicting_driver_warnings(_SHARED_FORMAL_WARNING * 2)) == 2


def test_a_mixed_log_counts_only_the_real_conflicts():
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    log = (
        "Executing CHECK pass.\n"
        + _TRISTATE_WARNING
        + _SHARED_FORMAL_WARNING
        + _TRISTATE_WARNING
        + "Warnings: 3 unique messages, 3 total\n"
    )
    hits = find_conflicting_driver_warnings(log)
    assert len(hits) == 1
    assert "inc.p" in hits[0]


def test_a_tribuf_mixed_with_a_flop_driver_is_still_counted():
    """One non-tristate driver means the bus is not a clean tristate bus."""
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    log = (
        "Warning: multiple conflicting drivers for m.\\w [0]:\n"
        "    port Y[0] of cell $1 ($tribuf)\n"
        "    port Q[0] of cell $2 ($dff)\n"
    )
    assert len(find_conflicting_driver_warnings(log)) == 1


def test_lower_case_tbuf_cell_type_is_recognised():
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    log = (
        "Warning: multiple conflicting drivers for m.\\w [0]:\n"
        "    port Y[0] of cell $1 ($_TBUF_)\n"
        "    port Y[0] of cell $2 ($_TBUF_)\n"
        "    module inout w[0]\n"
    )
    assert find_conflicting_driver_warnings(log) == []


def test_a_warning_with_no_driver_lines_is_counted():
    """An unparsed warning counts as a real one."""
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    log = "Warning: multiple conflicting drivers for m.\\w [0]:\nEnd of script.\n"
    assert len(find_conflicting_driver_warnings(log)) == 1


def test_process_action_drivers_are_counted():
    from rtl_buddy.tools.synth_yosys import find_conflicting_driver_warnings

    log = (
        "Warning: multiple conflicting drivers for m.\\w [0]:\n"
        "    action \\w <= \\a (case rule) in process $proc$m.sv:3$1\n"
        "    action \\w <= \\b (sync rule) in process $proc$m.sv:9$2\n"
    )
    assert len(find_conflicting_driver_warnings(log)) == 1


def test_tristate_run_passes_end_to_end(tmp_path, monkeypatch):
    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_yosys(monkeypatch, write_log=_TRISTATE_WARNING * 16)
    assert isinstance(ys.run(), SynthPassResults)


# Filelist incdirs and defines reach the scan


def test_filelist_scan_context_collects_incdirs_and_defines(tmp_path):
    from rtl_buddy.tools.synth_yosys import filelist_scan_context

    fl = tmp_path / "synth.f"
    fl.write_text(
        dedent("""\
            // rtl-buddy generated model filelist
            +incdir+inc
            +incdir+a+b
            +define+SYNTHESIS=1
            +define+DEBUG
            -v top.sv
        """)
    )
    incdirs, defines = filelist_scan_context(str(fl))
    assert incdirs == [
        str(tmp_path / "inc"),
        str(tmp_path / "a"),
        str(tmp_path / "b"),
    ]
    # A bare `+define+DEBUG` is None, not "": whether it matches a run `defines:` value depends on the frontend (slang normalises bare to 1, read_verilog to empty).
    assert defines == {"SYNTHESIS": "1", "DEBUG": None}


def test_filelist_scan_context_on_a_missing_file_is_empty(tmp_path):
    from rtl_buddy.tools.synth_yosys import filelist_scan_context

    assert filelist_scan_context(str(tmp_path / "nope.f")) == ([], {})


def test_included_header_is_scanned_by_the_synth_gate(tmp_path, monkeypatch):
    """Declarations in an `include`d header are scanned by the synth gate."""
    (tmp_path / "fns.svh").write_text(
        "function ptr_t inc(input ptr_t p);     return p + 1; endfunction\n"
    )
    src = dedent("""\
        module my_module;
          typedef logic [4:0] ptr_t;
        `include "fns.svh"
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "fns.svh:1: function inc" in result.results["desc"]


_IFNDEF_SRC = dedent("""\
    module my_module;
    `ifndef {macro}
      function bit dbg(input bit x); return x; endfunction
    `endif
    endmodule
""")


def test_run_defines_suppress_an_excluded_ifdef_region(tmp_path, monkeypatch):
    """`defines:` on the synth.yaml entry seeds the scan's preprocessor."""
    src = _IFNDEF_SRC.format(macro="FAST_SIM_ONLY")
    ys, _ = _gate_yosys(
        tmp_path,
        src,
        opts_overrides={"static_functions": "error"},
        defines={"FAST_SIM_ONLY": 1},
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)

    ys_no_define, _ = _gate_yosys(
        tmp_path / "nodef", src, opts_overrides={"static_functions": "error"}
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys_no_define.run(), SynthFailResults)


# Machine output


def test_static_function_findings_reaches_the_machine_payload():
    from rtl_buddy.rtl_buddy import RtlBuddy

    results = SynthPassResults(
        name="s/results", gate_count=46, static_function_findings=2
    )
    row = RtlBuddy._synth_result_row(
        object(), {"synth_name": "block", "results": results}
    )
    assert row["static_function_findings"] == 2
    assert row["gate_count"] == 46


def test_machine_payload_omits_the_field_when_the_gate_found_nothing():
    from rtl_buddy.rtl_buddy import RtlBuddy

    results = SynthPassResults(name="s/results", gate_count=46)
    row = RtlBuddy._synth_result_row(
        object(), {"synth_name": "block", "results": results}
    )
    assert "static_function_findings" not in row


# Gate-mode validation happens before yosys runs


def test_conflicting_drivers_invalid_mode_is_fatal_before_yosys(tmp_path, monkeypatch):
    """The mode is resolved at the top of run(), so a misspelling is fatal even when the log would not have tripped the gate."""
    from rtl_buddy.errors import FatalRtlBuddyError

    calls = []
    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={"conflicting_drivers": "warn"},
    )
    _patch_yosys(monkeypatch, write_log="", calls=calls)
    with pytest.raises(FatalRtlBuddyError, match="conflicting-drivers"):
        ys.run()
    assert calls == []


# Frontend-aware error message


def test_static_functions_message_explains_corruption_for_slang():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "synth.static_functions",
        {
            "synth": "block",
            "frontend": "slang",
            "count": 1,
            "findings": ["bad.sv:9: function inc"],
        },
    )
    assert "silently merges registers" in msg
    assert "not portable" not in msg


def test_static_functions_message_explains_portability_for_verilog():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "synth.static_functions",
        {
            "synth": "block",
            "frontend": "verilog",
            "count": 1,
            "findings": ["bad.sv:9: function inc"],
        },
    )
    assert "inlines each call site" in msg
    assert "not portable" in msg


def test_static_functions_message_reports_the_truncated_remainder():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "synth.static_functions",
        {
            "synth": "block",
            "frontend": "slang",
            "count": 30,
            "findings": ["bad.sv:1: function f1"],
            "truncated": 29,
        },
    )
    assert "and 29 more" in msg


def test_static_functions_event_caps_the_findings_list(tmp_path, monkeypatch, caplog):
    """A machine log line carries a capped findings list plus the count and the dropped total."""
    import logging

    from rtl_buddy.tools.synth_yosys import MAX_EVENT_FINDINGS

    body = "\n".join(
        f"  function int f{i}; return 1; endfunction"
        for i in range(MAX_EVENT_FINDINGS + 5)
    )
    ys, _ = _gate_yosys(
        tmp_path,
        f"module my_module;\n{body}\nendmodule\n",
        opts_overrides={"static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.ERROR):
        ys.run()
    events = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", "") == "synth.static_functions"
    ]
    assert len(events) == 1
    assert len(events[0].rtl_fields["findings"]) == MAX_EVENT_FINDINGS
    assert events[0].rtl_fields["count"] == MAX_EVENT_FINDINGS + 5
    assert events[0].rtl_fields["truncated"] == 5


# The OpenROAD backend has the same gates


def _gate_openroad(tmp_path, text, *, opts_overrides=None):
    """An OpenROAD backend with Liberty and LEF over a one-source model.

    `_FakeRootCfgOR.get_synth_tool_cfg` raises, so stage 1 falls back to the backend's own opts, where the gate settings go.
    """
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.tools.synth_openroad import OpenRoadSynth

    tmp_path = Path(tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    model, sv = _setup_run_with_source(tmp_path, text)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "tech.lef"
    lef.write_text("")
    root_cfg = _FakeRootCfgOR(
        lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
    )
    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="openroad",
            tool="openroad",
            opts=SynthToolOptsFile(**(opts_overrides or {})),
        )
    )
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="openroad",
        constraints=None,
        params=None,
        defines=None,
        platform="mylib",
        _reglvl=None,
        tool_overrides=None,
    )
    or_synth = OpenRoadSynth(
        name="t",
        synth_cfg=synth_cfg,
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
        yosys_executable="yosys",
    )
    fl = Path(or_synth._filelist_path())
    fl.parent.mkdir(parents=True, exist_ok=True)
    fl.write_text(f"-v {sv}\n")
    return or_synth, str(fl), sv


def _patch_openroad_yosys(monkeypatch, *, returncode=0, write_log="", calls=None):
    from rtl_buddy.tools import synth_openroad as or_module

    calls = calls if calls is not None else []

    class _Result:
        def __init__(self, rc):
            self.returncode = rc

    def _run(cmd, stdout=None, stderr=None, **kwargs):
        calls.append(cmd)
        if stdout is not None and write_log:
            stdout.write(write_log)
        return _Result(returncode)

    monkeypatch.setattr(or_module, "task_status", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(or_module.subprocess, "run", _run)
    return calls


def test_openroad_stage1_fails_on_static_lifetime_functions(tmp_path, monkeypatch):
    or_synth, fl, sv = _gate_openroad(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    calls = _patch_openroad_yosys(monkeypatch)
    gate_count, ok, desc = or_synth._run_yosys_stage(fl)
    assert (gate_count, ok) == (None, False)
    assert f"{sv}:3: function inc" in desc
    # The gate runs before elaboration, so yosys was never started.
    assert calls == []


def test_openroad_run_surfaces_the_gate_description(tmp_path, monkeypatch):
    """`run()` reports the finding, not the generic stage-failure text."""
    or_synth, _, sv = _gate_openroad(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    _patch_openroad_yosys(monkeypatch)
    result = or_synth.run()
    assert isinstance(result, SynthFailResults)
    assert "explicit automatic lifetime" in result.results["desc"]
    assert f"{sv}:3: function inc" in result.results["desc"]


def test_openroad_stage1_warn_mode_records_the_findings(tmp_path, monkeypatch, caplog):
    import logging

    or_synth, fl, _ = _gate_openroad(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "warn"}
    )
    _patch_openroad_yosys(monkeypatch, write_log="Chip area for module: 1.0\n")
    with caplog.at_level(logging.WARNING):
        _, ok, desc = or_synth._run_yosys_stage(fl)
    assert (ok, desc) == (True, None)
    assert caplog.text.count("has static lifetime") == 2
    assert or_synth.static_function_findings == 2


def test_openroad_stage1_allow_mode_is_quiet(tmp_path, monkeypatch, caplog):
    import logging

    or_synth, fl, _ = _gate_openroad(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_openroad_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        _, ok, _desc = or_synth._run_yosys_stage(fl)
    assert ok is True
    assert "static lifetime" not in caplog.text


def test_openroad_stage1_fails_on_conflicting_drivers(tmp_path, monkeypatch):
    or_synth, fl, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_openroad_yosys(monkeypatch, write_log=_SHARED_FORMAL_WARNING * 3)
    gate_count, ok, desc = or_synth._run_yosys_stage(fl)
    assert (gate_count, ok) == (None, False)
    assert "3 'multiple conflicting drivers'" in desc
    assert "synth_yosys.log" in desc


def test_openroad_stage1_ignores_a_tristate_bus(tmp_path, monkeypatch):
    or_synth, fl, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_openroad_yosys(monkeypatch, write_log=_TRISTATE_WARNING * 8)
    _, ok, desc = or_synth._run_yosys_stage(fl)
    assert (ok, desc) == (True, None)


# Stage-1 failures report the Yosys exit status (#1104)

_SIGKILL_HINT = (
    "; a SIGKILL usually comes from the out-of-memory killer or the batch "
    "scheduler's memory or time limit, so the log can end without an error"
)


def _synth_failed_events(caplog) -> list[dict]:
    return [
        r.rtl_fields
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.failed"
    ]


@pytest.mark.parametrize(
    "returncode, signal_name, desc_head",
    [
        pytest.param(17, None, "Yosys exited with code 17", id="exit-17"),
        pytest.param(
            -9,
            "SIGKILL",
            "Yosys was killed by SIGKILL (returncode -9)" + _SIGKILL_HINT,
            id="sigkill",
        ),
    ],
)
def test_openroad_stage1_tool_exit_reports_the_returncode(
    tmp_path, monkeypatch, caplog, returncode, signal_name, desc_head
):
    """A Yosys exit or kill reaches the result and `synth.failed` as itself, not a fixed -1."""
    or_synth, _fl, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    calls = _patch_openroad_yosys(
        monkeypatch, returncode=returncode, write_log="partial log\n"
    )
    with caplog.at_level(logging.WARNING):
        result = or_synth.run()

    log = or_synth._yosys_log_path()
    assert [c[0] for c in calls] == ["yosys"]
    assert Path(log).read_text() == "partial log\n"
    assert isinstance(result, SynthFailResults)
    assert result.results["desc"] == f"{desc_head}; see {log}"
    expected = {"synth": "s", "returncode": returncode, "log": log}
    if signal_name is not None:
        expected["signal"] = signal_name
    assert _synth_failed_events(caplog) == [expected]


@pytest.mark.parametrize(
    "write_log, desc_fragment",
    [
        pytest.param(
            "ERROR: Module `missing' not found!\n", "1 ERROR(s) in ", id="error-line"
        ),
        pytest.param(
            _SHARED_FORMAL_WARNING, "1 'multiple conflicting drivers'", id="gate"
        ),
    ],
)
def test_openroad_stage1_check_after_clean_exit_reports_returncode_0(
    tmp_path, monkeypatch, caplog, write_log, desc_fragment
):
    """A log check or gate failing after Yosys exited 0 reports returncode 0, not a tool exit."""
    or_synth, _fl, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    calls = _patch_openroad_yosys(monkeypatch, returncode=0, write_log=write_log)
    with caplog.at_level(logging.WARNING):
        result = or_synth.run()

    log = or_synth._yosys_log_path()
    assert [c[0] for c in calls] == ["yosys"]
    assert isinstance(result, SynthFailResults)
    assert desc_fragment in result.results["desc"]
    assert log in result.results["desc"]
    assert _synth_failed_events(caplog) == [{"synth": "s", "returncode": 0, "log": log}]


def test_openroad_stage1_gate_before_yosys_reports_no_returncode(
    tmp_path, monkeypatch, caplog
):
    """A gate that fails before Yosys starts leaves `returncode` out of `synth.failed`."""
    or_synth, _fl, sv = _gate_openroad(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    calls = _patch_openroad_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        result = or_synth.run()

    assert calls == []
    assert isinstance(result, SynthFailResults)
    assert f"{sv}:3: function inc" in result.results["desc"]
    assert _synth_failed_events(caplog) == [
        {"synth": "s", "log": or_synth._yosys_log_path()}
    ]


def test_openroad_stage2_kill_names_the_signal(tmp_path, monkeypatch, caplog):
    from rtl_buddy.tools import synth_openroad as synth_openroad_module

    or_synth, lib, lef = _repair_openroad(tmp_path, repair=False, sdc=False)
    calls = []

    def _openroad_killed(cmd, stdout, **kwargs):
        calls.append(cmd)

        class _R:
            returncode = -9

        return _R()

    monkeypatch.setattr(
        synth_openroad_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(synth_openroad_module.subprocess, "run", _openroad_killed)
    with caplog.at_level(logging.WARNING):
        res = or_synth._run_or_stage(10, [str(lef)], [str(lib)])

    assert len(calls) == 1
    assert isinstance(res, SynthFailResults)
    assert res.results["desc"] == (
        "OpenROAD was killed by SIGKILL (returncode -9)" + _SIGKILL_HINT
    )
    assert _synth_failed_events(caplog) == [
        {
            "synth": or_synth.synth_cfg.get_name(),
            "returncode": -9,
            "signal": "SIGKILL",
            "log": or_synth._or_log_path(),
        }
    ]


def test_openroad_stage1_conflicting_drivers_allow(tmp_path, monkeypatch):
    or_synth, fl, _ = _gate_openroad(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "conflicting_drivers": "allow",
        },
    )
    _patch_openroad_yosys(monkeypatch, write_log=_SHARED_FORMAL_WARNING)
    _, ok, desc = or_synth._run_yosys_stage(fl)
    assert (ok, desc) == (True, None)


def test_openroad_stage1_fails_on_unbound_interfaces(tmp_path, monkeypatch):
    """Stage 1 elaborates with the same frontend and gates unbound interfaces the same way."""
    or_synth, fl, _ = _gate_openroad(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "unresolved_interfaces": "error",
        },
    )
    _patch_openroad_yosys(monkeypatch, write_log=_UNBOUND_IF_WARNING * 3)
    gate_count, ok, desc = or_synth._run_yosys_stage(fl)
    assert (gate_count, ok) == (None, False)
    assert "1 unbound interface instance(s)" in desc
    assert "wrapper_top.bus" in desc


def test_openroad_stage1_unbound_interfaces_default_warns(
    tmp_path, monkeypatch, caplog
):
    import logging

    or_synth, fl, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    _patch_openroad_yosys(monkeypatch, write_log=_UNBOUND_IF_WARNING * 2)
    with caplog.at_level(logging.WARNING):
        _, ok, desc = or_synth._run_yosys_stage(fl)
    assert (ok, desc) == (True, None)
    assert caplog.text.count("wrapper_top.bus") == 1


# The gates must not outrun the stale-netlist cleanup


def test_yosys_gate_failure_on_rerun_leaves_no_stale_netlist(tmp_path, monkeypatch):
    """A rerun that fails the static-functions gate returns before yosys and still clears the previous run's netlist.

    The cleanup is the first action of `run()`; `rb pnr` and `rb power` resolve `synth_netlist.v` by `isfile` alone.
    """
    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    mapped = Path(ys.artefact_dir) / "synth_netlist.v"
    rtlil = Path(ys.artefact_dir) / "synth.rtlil"

    def _yosys_writes_a_netlist(cmd, stdout, stderr, **kwargs):
        mapped.write_text("module my_module(); endmodule\n")
        rtlil.write_text("# rtlil\n")
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _yosys_writes_a_netlist
    )
    assert isinstance(ys.run(), SynthPassResults)
    assert mapped.exists() and rtlil.exists()

    # Rerun the same synthesis after the RTL grew a static-lifetime function.
    rerun, _ = _gate_yosys(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    assert rerun.artefact_dir == ys.artefact_dir
    calls = []
    _patch_yosys(monkeypatch, calls=calls)
    result = rerun.run()

    assert isinstance(result, SynthFailResults)
    assert "explicit automatic lifetime" in result.results["desc"]
    assert calls == []
    assert not mapped.exists()
    assert not rtlil.exists()


def test_yosys_conflicting_drivers_failure_leaves_no_stale_netlist(
    tmp_path, monkeypatch
):
    """The conflicting-driver gate returns after yosys wrote a netlist from a design whose shared net folded to `x`; that netlist is removed."""
    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    mapped = Path(ys.artefact_dir) / "synth_netlist.v"
    mapped.write_text("module stale(); endmodule\n")

    _patch_yosys(monkeypatch, write_log=_SHARED_FORMAL_WARNING * 4)
    result = ys.run()

    assert isinstance(result, SynthFailResults)
    assert "multiple conflicting drivers" in result.results["desc"]
    assert not mapped.exists()


def test_openroad_gate_failure_on_rerun_leaves_no_stale_netlist(tmp_path, monkeypatch):
    """The OpenROAD backend's stage-1 gates also clear a stale netlist on rerun."""
    from rtl_buddy.tools import synth_openroad as or_module

    or_synth, _, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    mapped = Path(or_synth.artefact_dir) / "synth_netlist.v"
    rtlil = Path(or_synth.artefact_dir) / "synth.rtlil"

    class _Ok:
        returncode = 0

    def _tools_succeed(cmd, stdout=None, stderr=None, **kwargs):
        if "yosys" in cmd[0]:
            mapped.write_text("module my_module(); endmodule\n")
            rtlil.write_text("# rtlil\n")
        return _Ok()

    monkeypatch.setattr(or_module, "task_status", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(or_module.subprocess, "run", _tools_succeed)
    assert isinstance(or_synth.run(), SynthPassResults)
    assert mapped.exists() and rtlil.exists()

    rerun, _, _ = _gate_openroad(
        tmp_path, _STATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    assert rerun.artefact_dir == or_synth.artefact_dir
    calls = _patch_openroad_yosys(monkeypatch)
    result = rerun.run()

    assert isinstance(result, SynthFailResults)
    assert "explicit automatic lifetime" in result.results["desc"]
    assert calls == []
    assert not mapped.exists()
    assert not rtlil.exists()


def test_openroad_conflicting_drivers_failure_leaves_no_stale_netlist(
    tmp_path, monkeypatch
):
    or_synth, _, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    mapped = Path(or_synth.artefact_dir) / "synth_netlist.v"
    mapped.write_text("module stale(); endmodule\n")

    _patch_openroad_yosys(monkeypatch, write_log=_SHARED_FORMAL_WARNING * 2)
    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert "multiple conflicting drivers" in result.results["desc"]
    assert not mapped.exists()


# The scan follows the frontend's compilation-unit boundary


def _two_source_ifndef_model(tmp_path):
    """Two sources: the first defines a macro the second guards on."""
    a = tmp_path / "a.sv"
    b = tmp_path / "b.sv"
    a.write_text("`define SHARED 1\nmodule a; endmodule\n")
    b.write_text(
        "module my_module;\n`ifndef SHARED\n"
        "  function bit dbg(input bit x); return x; endfunction\n"
        "`endif\nendmodule\n"
    )
    models_yaml = tmp_path / "models.yaml"
    models_yaml.write_text(
        dedent(f"""\
        rtl-buddy-filetype: model_config
        models:
          - name: "my_module"
            filelist: ["-v {a}", "-v {b}"]
        """)
    )
    from rtl_buddy.config.model import ModelConfig

    return ModelConfig(
        name="my_module", filelist=[f"-v {a}", f"-v {b}"], path=str(models_yaml)
    )


def _yosys_for_model(tmp_path, model, opts_overrides):
    from rtl_buddy.config.synth import SynthToolOptsFile

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys", tool="yosys", opts=SynthToolOptsFile(**opts_overrides)
        )
    )
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    return YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=tool_cfg, suite_dir=str(tmp_path)
    )


def test_gate_does_not_carry_a_define_between_sources_without_single_unit(
    tmp_path, monkeypatch
):
    """slang compiles each file separately by default, so `SHARED` is not defined while b.sv is read and the guarded function is compiled."""
    model = _two_source_ifndef_model(tmp_path)
    ys = _yosys_for_model(
        tmp_path,
        model,
        {
            "frontend": "slang",
            "plugin_path": "/x/slang.so",
            "static_functions": "error",
        },
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function dbg" in result.results["desc"]


def test_gate_carries_a_define_between_sources_under_single_unit(tmp_path, monkeypatch):
    model = _two_source_ifndef_model(tmp_path)
    ys = _yosys_for_model(
        tmp_path,
        model,
        {
            "frontend": "slang",
            "plugin_path": "/x/slang.so",
            "single_unit": True,
            "static_functions": "error",
        },
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_verilog_frontend_ignores_single_unit_for_the_scan_too(tmp_path, monkeypatch):
    """`single-unit` is slang-only; the verilog frontend ignores it with a warning, so the scan ignores it too."""
    model = _two_source_ifndef_model(tmp_path)
    ys = _yosys_for_model(
        tmp_path,
        model,
        {"frontend": "verilog", "single_unit": True, "static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function dbg" in result.results["desc"]


# The scan models the Yosys invocation exactly


def _gate_yosys_with_filelist_define(tmp_path, src, macro, *, opts_overrides=None):
    """A model whose filelist carries `+define+<macro>=1`."""
    from rtl_buddy.config.model import ModelConfig
    from rtl_buddy.config.synth import SynthToolOptsFile

    tmp_path = Path(tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    sv = tmp_path / "top.sv"
    sv.write_text(src)
    models_yaml = tmp_path / "models.yaml"
    entries = [f"+define+{macro}=1", f"-v {sv}"]
    models_yaml.write_text(
        dedent(f"""\
        rtl-buddy-filetype: model_config
        models:
          - name: "my_module"
            filelist: {entries!r}
        """)
    )
    model = ModelConfig(name="my_module", filelist=entries, path=str(models_yaml))
    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys",
            tool="yosys",
            opts=SynthToolOptsFile(**(opts_overrides or {})),
        )
    )
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    return YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=tool_cfg, suite_dir=str(tmp_path)
    )


def test_filelist_define_suppresses_a_finding(tmp_path, monkeypatch):
    """`_write_script()` passes the filelist's `+define+` entries to Yosys, so a region they exclude is not elaborated and is not reported."""
    ys = _gate_yosys_with_filelist_define(
        tmp_path,
        _IFNDEF_SRC.format(macro="FAST_SIM_ONLY"),
        "FAST_SIM_ONLY",
        opts_overrides={"static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_filelist_define_reaches_the_yosys_script(tmp_path, monkeypatch):
    ys = _gate_yosys_with_filelist_define(
        tmp_path,
        "module my_module; endmodule\n",
        "FAST_SIM_ONLY",
        opts_overrides={"static_functions": "allow"},
    )
    _patch_yosys(monkeypatch)
    ys.run()
    script = Path(ys._script_path()).read_text()
    assert "-D FAST_SIM_ONLY=1" in script


def test_filelist_defines_the_run_overrides_are_warned_about(
    tmp_path, monkeypatch, caplog
):
    import logging

    ys = _gate_yosys_with_filelist_define(
        tmp_path,
        "module my_module; endmodule\n",
        "FAST_SIM_ONLY",
        opts_overrides={"static_functions": "error"},
    )
    ys.synth_cfg.defines = {"FAST_SIM_ONLY": 0}
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        ys.run()
    events = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", "") == "synth.filelist_defines_overridden"
    ]
    assert len(events) == 1
    assert events[0].rtl_fields["overridden"] == [
        "FAST_SIM_ONLY (filelist='1', synth='0')"
    ]
    assert events[0].levelno == logging.WARNING
    script = Path(ys._script_path()).read_text()
    assert "-D FAST_SIM_ONLY=0" in script
    assert "-D FAST_SIM_ONLY=1" not in script


def test_filelist_defines_warning_fires_even_when_the_gate_is_off(
    tmp_path, monkeypatch, caplog
):
    """The filelist-defines warning fires whatever the gate is set to."""
    import logging

    ys = _gate_yosys_with_filelist_define(
        tmp_path,
        "module my_module; endmodule\n",
        "FAST_SIM_ONLY",
        opts_overrides={"static_functions": "allow"},
    )
    ys.synth_cfg.defines = {"FAST_SIM_ONLY": 0}
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        ys.run()
    assert any(
        getattr(r, "rtl_event", "") == "synth.filelist_defines_overridden"
        for r in caplog.records
    )


def test_a_filelist_define_the_run_also_sets_identically_is_not_warned_about(
    tmp_path, monkeypatch, caplog
):
    import logging

    ys = _gate_yosys_with_filelist_define(
        tmp_path,
        "module my_module; endmodule\n",
        "FAST_SIM_ONLY",
        opts_overrides={"static_functions": "error"},
    )
    ys.synth_cfg.defines = {"FAST_SIM_ONLY": 1}
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        ys.run()
    assert not any(
        getattr(r, "rtl_event", "") == "synth.filelist_defines_overridden"
        for r in caplog.records
    )


def test_a_filelist_with_no_defines_is_quiet(tmp_path, monkeypatch, caplog):
    import logging

    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )
    _patch_yosys(monkeypatch)
    with caplog.at_level(logging.WARNING):
        ys.run()
    assert not any(
        getattr(r, "rtl_event", "") == "synth.filelist_defines_overridden"
        for r in caplog.records
    )


def test_synthesis_macro_is_implicitly_defined(tmp_path, monkeypatch):
    """Both Yosys frontends define `SYNTHESIS` themselves (`read_verilog`, and yosys-slang unless `--no-synthesis-define`, which rtl_buddy never passes), so an `` `ifndef SYNTHESIS `` helper is not reported."""
    ys, _ = _gate_yosys(
        tmp_path,
        _IFNDEF_SRC.format(macro="SYNTHESIS"),
        opts_overrides={"static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_ifdef_synthesis_region_is_still_scanned(tmp_path, monkeypatch):
    """An `` `ifdef SYNTHESIS `` region is compiled, so a static-lifetime declaration inside it is a finding."""
    src = dedent("""\
        module my_module;
        `ifdef SYNTHESIS
          function bit synth_only(input bit x); return x; endfunction
        `endif
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function synth_only" in result.results["desc"]


def test_lifetime_scan_inputs_seeds_the_implicit_defines(tmp_path):
    from rtl_buddy.tools.synth_yosys import implicit_defines, lifetime_scan_inputs

    fl = tmp_path / "synth.f"
    fl.write_text("+incdir+inc\n+define+FROM_FILELIST=1\n-v top.sv\n")
    incdirs, defines = lifetime_scan_inputs(str(fl), "s", {"FROM_RUN": 2}, "verilog")
    assert incdirs == [str(tmp_path / "inc")]
    # Filelist macros are applied as `_write_script()` passes them.
    assert defines["FROM_FILELIST"] == "1"
    assert defines["FROM_RUN"] == "2"
    assert defines["SYNTHESIS"] == implicit_defines("verilog")["SYNTHESIS"]


# The conflicting-driver gate deletes the netlist it just made


def test_conflicting_drivers_failure_removes_the_new_netlist(tmp_path, monkeypatch):
    """Yosys has already run `write_verilog`/`write_rtlil` when the gate fires, so the netlist at the fixed path is this run's product, which the start-of-run cleanup cannot have removed."""
    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    mapped = Path(ys.artefact_dir) / "synth_netlist.v"
    rtlil = Path(ys.artefact_dir) / "synth.rtlil"

    def _yosys_writes_then_warns(cmd, stdout, stderr, **kwargs):
        # The netlist is created by this run, after the start-of-run cleanup.
        mapped.write_text("module corrupted(); endmodule\n")
        rtlil.write_text("# corrupted rtlil\n")
        stdout.write(_SHARED_FORMAL_WARNING * 5)
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _yosys_writes_then_warns
    )
    result = ys.run()

    assert isinstance(result, SynthFailResults)
    assert "multiple conflicting drivers" in result.results["desc"]
    assert not mapped.exists()
    assert not rtlil.exists()


def test_conflicting_drivers_allow_keeps_the_new_netlist(tmp_path, monkeypatch):
    """`allow` accepts the warnings, so the netlist survives."""
    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={
            "static_functions": "allow",
            "conflicting_drivers": "allow",
        },
    )
    mapped = Path(ys.artefact_dir) / "synth_netlist.v"

    def _yosys_writes_then_warns(cmd, stdout, stderr, **kwargs):
        mapped.write_text("module accepted(); endmodule\n")
        stdout.write(_SHARED_FORMAL_WARNING)
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _yosys_writes_then_warns
    )
    assert isinstance(ys.run(), SynthPassResults)
    assert mapped.exists()


def test_openroad_conflicting_drivers_removes_the_new_netlist(tmp_path, monkeypatch):
    from rtl_buddy.tools import synth_openroad as or_module

    or_synth, _, _ = _gate_openroad(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "allow"}
    )
    mapped = Path(or_synth.artefact_dir) / "synth_netlist.v"
    rtlil = Path(or_synth.artefact_dir) / "synth.rtlil"

    class _Ok:
        returncode = 0

    def _yosys_writes_then_warns(cmd, stdout=None, stderr=None, **kwargs):
        mapped.write_text("module corrupted(); endmodule\n")
        rtlil.write_text("# corrupted rtlil\n")
        if stdout is not None:
            stdout.write(_SHARED_FORMAL_WARNING * 3)
        return _Ok()

    monkeypatch.setattr(or_module, "task_status", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(or_module.subprocess, "run", _yosys_writes_then_warns)
    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert "multiple conflicting drivers" in result.results["desc"]
    assert not mapped.exists()
    assert not rtlil.exists()


# OpenROAD resolves the gate modes first


def test_openroad_invalid_gate_mode_is_fatal_before_the_liberty_check(tmp_path):
    """A misspelled mode is fatal even on a run that would have returned early for a missing Liberty."""
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_openroad import OpenRoadSynth

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="openroad",
            tool="openroad",
            opts=SynthToolOptsFile(conflicting_drivers="warn"),
        )
    )
    or_synth = OpenRoadSynth(
        name="t",
        synth_cfg=_make_synth_cfg(platform=None),
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=None,
        yosys_executable="yosys",
    )
    with pytest.raises(FatalRtlBuddyError, match="conflicting-drivers"):
        or_synth.run()


def test_openroad_invalid_static_functions_mode_is_fatal_before_lef(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_openroad import OpenRoadSynth

    lib = tmp_path / "cells.lib"
    lib.write_text("")
    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="openroad",
            tool="openroad",
            opts=SynthToolOptsFile(static_functions="loud"),
        )
    )
    or_synth = OpenRoadSynth(
        name="t",
        synth_cfg=_make_synth_cfg(platform="mylib"),
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}, lef_map={}),
        yosys_executable="yosys",
    )
    with pytest.raises(FatalRtlBuddyError, match="static-functions"):
        or_synth.run()


def test_filelist_defines_overridden_has_a_dedicated_human_message():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "synth.filelist_defines_overridden",
        {
            "synth": "block",
            "overridden": [
                "A (filelist='1', synth='0')",
                "B (filelist=bare, synth='2')",
            ],
            "count": 2,
            "filelist": "synth.f",
        },
    )
    assert msg != "synth filelist_defines_overridden"
    for sub in ("block", "A (filelist='1', synth='0')", "B (filelist=bare", "defines:"):
        assert sub in msg
    assert "Verilator" in msg and "Icarus" in msg


# `undefineall follows the frontend in use

_UNDEFINEALL_FLOW_SRC = dedent("""\
    module my_module;
    `define GUARD 1
    `undefineall
    `ifndef GUARD
      function bit dbg(input bit x); return x; endfunction
    `endif
    endmodule
""")


def test_undefineall_no_longer_suppresses_a_finding(tmp_path, monkeypatch):
    """`` `undefineall `` does not suppress a finding.

    After `` `define GUARD `` and `` `undefineall ``, a static function under `` `ifndef GUARD `` is compiled by Yosys, so the gate reports it.
    """
    ys, _ = _gate_yosys(
        tmp_path,
        _UNDEFINEALL_FLOW_SRC,
        opts_overrides={"static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function dbg" in result.results["desc"]


def test_undefineall_keeps_the_run_defines_under_slang(tmp_path, monkeypatch):
    """slang's undefineAll() re-applies options.predefines, so a `defines:` macro survives `` `undefineall `` and its guarded region stays uncompiled."""
    src = dedent("""\
        module my_module;
        `undefineall
        `ifndef FAST_SIM_ONLY
          function bit dbg(input bit x); return x; endfunction
        `endif
        endmodule
    """)
    ys, _ = _gate_yosys(
        tmp_path,
        src,
        opts_overrides={
            "frontend": "slang",
            "plugin_path": "/x/slang.so",
            "static_functions": "error",
        },
        defines={"FAST_SIM_ONLY": 1},
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_undefineall_drops_the_run_defines_under_the_verilog_frontend(
    tmp_path, monkeypatch
):
    """Yosys's read_verilog clears global_defines_cache too, so the guarded region is compiled under the verilog frontend."""
    src = dedent("""\
        module my_module;
        `undefineall
        `ifndef FAST_SIM_ONLY
          function bit dbg(input bit x); return x; endfunction
        `endif
        endmodule
    """)
    ys, _ = _gate_yosys(
        tmp_path,
        src,
        opts_overrides={"frontend": "verilog", "static_functions": "error"},
        defines={"FAST_SIM_ONLY": 1},
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function dbg" in result.results["desc"]


def test_openroad_undefineall_follows_the_elaboration_frontend(tmp_path, monkeypatch):
    or_synth, fl, _ = _gate_openroad(
        tmp_path,
        _UNDEFINEALL_FLOW_SRC,
        opts_overrides={"static_functions": "error"},
    )
    _patch_openroad_yosys(monkeypatch)
    _gate_count, ok, desc = or_synth._run_yosys_stage(fl)
    assert ok is False
    assert "function dbg" in desc


# Gate modes resolve before the filelist write


def test_invalid_gate_mode_is_fatal_even_when_the_filelist_fails(tmp_path, monkeypatch):
    """A misspelled mode is a config error and stays fatal when a FilelistError also occurs; modes resolve before the filelist write, as on the OpenROAD path."""
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={"conflicting_drivers": "warn"},
    )

    def _boom(*a, **kw):
        raise FilelistError("source file vanished")

    monkeypatch.setattr(YosysSynth, "_write_filelist", _boom)
    with pytest.raises(FatalRtlBuddyError, match="conflicting-drivers"):
        ys.run()


def test_invalid_static_functions_mode_is_fatal_even_when_the_filelist_fails(
    tmp_path, monkeypatch
):
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path,
        _AUTOMATIC_FN_SRC,
        opts_overrides={"static_functions": "loud"},
    )

    def _boom(*a, **kw):
        raise FilelistError("source file vanished")

    monkeypatch.setattr(YosysSynth, "_write_filelist", _boom)
    with pytest.raises(FatalRtlBuddyError, match="static-functions"):
        ys.run()


def test_a_failing_filelist_with_valid_modes_is_still_an_ordinary_failure(
    tmp_path, monkeypatch
):
    """A real filelist error with valid modes is still an ordinary failure."""
    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"static_functions": "error"}
    )

    def _boom(*a, **kw):
        raise FilelistError("source file vanished")

    monkeypatch.setattr(YosysSynth, "_write_filelist", _boom)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "Filelist error" in result.results["desc"]


# Implicit defines are frontend-specific


def test_implicit_defines_differ_by_frontend():
    """`read_verilog` predefines YOSYS as well as SYNTHESIS; slang predefines SYNTHESIS plus its own built-ins and no YOSYS."""
    from rtl_buddy.tools.synth_yosys import implicit_defines

    verilog = implicit_defines("verilog")
    slang = implicit_defines("slang")
    assert verilog["YOSYS"] == "1"
    assert verilog["SYNTHESIS"] == "1"
    assert "YOSYS" not in slang
    assert slang["SYNTHESIS"] == "1"
    assert "__slang__" in slang
    assert "__slang__" not in verilog
    # Callers mutate the result, so it must be a fresh dict each time.
    verilog["SCRATCH"] = "1"
    assert "SCRATCH" not in implicit_defines("verilog")


_IFNDEF_YOSYS_SRC = dedent("""\
    module my_module;
    `ifndef YOSYS
      function bit dbg(input bit x); return x; endfunction
    `endif
    endmodule
""")


def test_ifndef_yosys_is_not_reported_under_the_verilog_frontend(tmp_path, monkeypatch):
    ys, _ = _gate_yosys(
        tmp_path,
        _IFNDEF_YOSYS_SRC,
        opts_overrides={"frontend": "verilog", "static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_ifndef_yosys_is_reported_under_the_slang_frontend(tmp_path, monkeypatch):
    """slang does not define YOSYS, so a helper guarded by `ifndef YOSYS` is compiled and reported."""
    ys, _ = _gate_yosys(
        tmp_path,
        _IFNDEF_YOSYS_SRC,
        opts_overrides={
            "frontend": "slang",
            "plugin_path": "/x/slang.so",
            "static_functions": "error",
        },
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function dbg" in result.results["desc"]


def test_ifndef_slang_builtin_is_not_reported_under_slang(tmp_path, monkeypatch):
    src = dedent("""\
        module my_module;
        `ifndef __slang__
          function bit dbg(input bit x); return x; endfunction
        `endif
        endmodule
    """)
    ys, _ = _gate_yosys(
        tmp_path,
        src,
        opts_overrides={
            "frontend": "slang",
            "plugin_path": "/x/slang.so",
            "static_functions": "error",
        },
    )
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_ifdef_yosys_region_is_scanned_under_the_verilog_frontend(
    tmp_path, monkeypatch
):
    """An `` `ifdef YOSYS `` region is compiled under the verilog frontend and scanned."""
    src = dedent("""\
        module my_module;
        `ifdef YOSYS
          function bit yosys_only(input bit x); return x; endfunction
        `endif
        endmodule
    """)
    ys, _ = _gate_yosys(
        tmp_path,
        src,
        opts_overrides={"frontend": "verilog", "static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function yosys_only" in result.results["desc"]


# Frontend config errors stay fatal


def test_unknown_frontend_is_fatal_even_with_a_static_function(tmp_path, monkeypatch):
    """The gate's early return precedes `_write_script()`, so `run()` checks the frontend itself; otherwise a config error becomes a plain FAIL."""
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path,
        _STATIC_FN_SRC,
        opts_overrides={"frontend": "slangg", "static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    with pytest.raises(FatalRtlBuddyError, match="unknown synth frontend"):
        ys.run()


def test_slang_without_a_plugin_is_fatal_even_with_a_static_function(
    tmp_path, monkeypatch
):
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    monkeypatch.delenv(SLANG_PLUGIN_ENV, raising=False)
    ys, _ = _gate_yosys(
        tmp_path,
        _STATIC_FN_SRC,
        opts_overrides={"frontend": "slang", "static_functions": "error"},
    )
    _patch_yosys(monkeypatch)
    with pytest.raises(FatalRtlBuddyError, match="requires opts.plugin-path"):
        ys.run()


def test_unknown_frontend_is_fatal_before_the_filelist_too(tmp_path, monkeypatch):
    from rtl_buddy.errors import FatalRtlBuddyError

    ys, _ = _gate_yosys(
        tmp_path, _AUTOMATIC_FN_SRC, opts_overrides={"frontend": "vlog"}
    )

    def _boom(*a, **kw):
        raise FilelistError("source file vanished")

    monkeypatch.setattr(YosysSynth, "_write_filelist", _boom)
    with pytest.raises(FatalRtlBuddyError, match="unknown synth frontend"):
        ys.run()


def test_openroad_unknown_frontend_is_fatal_before_the_liberty_check(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_openroad import OpenRoadSynth

    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="openroad",
            tool="openroad",
            opts=SynthToolOptsFile(frontend="slangg"),
        )
    )
    or_synth = OpenRoadSynth(
        name="t",
        synth_cfg=_make_synth_cfg(platform=None),
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=None,
        yosys_executable="yosys",
    )
    with pytest.raises(FatalRtlBuddyError, match="unknown synth frontend"):
        or_synth.run()


def test_openroad_slang_without_a_plugin_is_fatal_before_stage_one(
    tmp_path, monkeypatch
):
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError
    from rtl_buddy.tools.synth_openroad import OpenRoadSynth
    from rtl_buddy.tools.synth_yosys import SLANG_PLUGIN_ENV

    monkeypatch.delenv(SLANG_PLUGIN_ENV, raising=False)
    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="openroad", tool="openroad", opts=SynthToolOptsFile(frontend="slang")
        )
    )
    or_synth = OpenRoadSynth(
        name="t",
        synth_cfg=_make_synth_cfg(platform=None),
        tool_cfg=tool_cfg,
        suite_dir=str(tmp_path),
        root_cfg=None,
        yosys_executable="yosys",
    )
    with pytest.raises(FatalRtlBuddyError, match="requires opts.plugin-path"):
        or_synth.run()


def test_validate_frontend_returns_the_resolved_plugin_path(tmp_path):
    from rtl_buddy.config.synth import SynthToolOpts
    from rtl_buddy.tools.synth_yosys import validate_frontend

    plugin = tmp_path / "slang.so"
    plugin.write_text("")
    assert validate_frontend(SynthToolOpts(frontend="verilog"), None) is None
    assert validate_frontend(
        SynthToolOpts(frontend="slang", plugin_path=str(plugin)), None
    ) == str(plugin)


def test_a_valid_frontend_still_reaches_the_gate(tmp_path, monkeypatch):
    """A valid frontend still reaches the gate and its finding."""
    ys, _ = _gate_yosys(
        tmp_path,
        _STATIC_FN_SRC,
        opts_overrides={
            "frontend": "slang",
            "plugin_path": "/x/slang.so",
            "static_functions": "error",
        },
    )
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function inc" in result.results["desc"]


# Attributes do not exempt a declaration


def test_an_attributed_static_function_still_fails_the_gate(tmp_path, monkeypatch):
    """`(* \\extern = 1 *)` is an attribute carrying a user identifier, not an `extern` prototype, and does not exempt the declaration it decorates."""
    src = dedent("""\
        module my_module;
          (* \\extern = 1 *) function bit dbg(input bit x); return x; endfunction
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function dbg" in result.results["desc"]


def test_a_keep_attribute_does_not_change_the_gate_verdict(tmp_path, monkeypatch):
    src = dedent("""\
        module my_module;
          (* keep *) function automatic bit ok(input bit x); return x; endfunction
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


# Filelist +define+ entries are forwarded to Yosys; the run's `defines:` win


def _scan_inputs(tmp_path, filelist_body, run_defines, frontend):
    from rtl_buddy.tools.synth_yosys import lifetime_scan_inputs

    fl = tmp_path / "synth.f"
    fl.write_text(filelist_body)
    return lifetime_scan_inputs(str(fl), "block", run_defines, frontend)


def _defines_event(caplog):
    return [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", "") == "synth.filelist_defines_overridden"
    ]


def test_merge_defines_keeps_filelist_order_and_lets_the_run_win():
    from rtl_buddy.tools.synth_yosys import merge_defines

    merged, overridden = merge_defines(
        {"A": "1", "B": None, "C": "x"}, {"C": "y", "D": 4}
    )
    assert list(merged.items()) == [("A", "1"), ("B", None), ("C", "y"), ("D", "4")]
    assert overridden == ["C (filelist='x', synth='y')"]


def test_merge_defines_with_no_run_defines_is_the_filelist():
    from rtl_buddy.tools.synth_yosys import merge_defines

    assert merge_defines({"A": None}, None) == ({"A": None}, [])


def test_an_explicit_filelist_value_is_compared_literally(tmp_path, caplog):
    """A value written with `=` is compared literally; a bare entry cannot be compared (see the ambiguity tests below)."""
    import logging

    with caplog.at_level(logging.WARNING):
        _scan_inputs(tmp_path, "+define+W=8\n", {"W": 8}, "slang")
        _scan_inputs(tmp_path, "+define+E=\n", {"E": ""}, "verilog")
    assert _defines_event(caplog) == []


def test_a_conflicting_filelist_value_is_warned_with_both_values(tmp_path, caplog):
    """A conflicting filelist value is warned about with both values, since simulation and synthesis would build different designs."""
    import logging

    with caplog.at_level(logging.WARNING):
        _incdirs, defines = _scan_inputs(
            tmp_path, "+define+WIDTH=8\n", {"WIDTH": 16}, "verilog"
        )
    events = _defines_event(caplog)
    assert len(events) == 1
    fields = events[0].rtl_fields
    assert fields["overridden"] == ["WIDTH (filelist='8', synth='16')"]
    assert fields["count"] == 1
    # The scan models the Yosys invocation: the run's value is the one used.
    assert defines["WIDTH"] == "16"


def test_a_filelist_only_define_is_applied_quietly(tmp_path, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        _incdirs, defines = _scan_inputs(
            tmp_path, "+define+ONLY_IN_FILELIST=1\n", None, "verilog"
        )
    assert _defines_event(caplog) == []
    assert defines["ONLY_IN_FILELIST"] == "1"


def test_a_filelist_define_overrides_an_implicit_macro_in_the_scan(tmp_path, caplog):
    """`+define+SYNTHESIS=0` is passed as `-D SYNTHESIS=0`, like a run `defines: {SYNTHESIS: 0}`, and the scan layers it the same way."""
    import logging

    with caplog.at_level(logging.WARNING):
        _incdirs, defines = _scan_inputs(
            tmp_path, "+define+SYNTHESIS=0\n", None, "verilog"
        )
    assert _defines_event(caplog) == []
    assert defines["SYNTHESIS"] == "0"


@pytest.mark.parametrize(("frontend", "expected"), [("slang", "1"), ("verilog", "")])
def test_a_bare_filelist_define_takes_the_frontend_meaning(
    tmp_path, caplog, frontend, expected
):
    """A bare `+define+X` is passed to Yosys valueless, so the scan gives it the selected frontend's valueless meaning: an empty body under `read_verilog`, 1 under slang."""
    import logging

    with caplog.at_level(logging.WARNING):
        _incdirs, defines = _scan_inputs(tmp_path, "+define+DEBUG\n", None, frontend)
    assert _defines_event(caplog) == []
    assert defines["DEBUG"] == expected


@pytest.mark.parametrize("frontend", ["slang", "verilog"])
def test_a_bare_filelist_define_paired_with_a_run_value_is_reported(
    tmp_path, caplog, frontend
):
    """A bare entry has no single meaning (Verilator and `read_verilog` give an empty body, Icarus and slang give 1), so any run value on top is reported as an override, never as a match."""
    import logging

    with caplog.at_level(logging.WARNING):
        _incdirs, defines = _scan_inputs(
            tmp_path, "+define+DEBUG\n", {"DEBUG": 1}, frontend
        )
    events = _defines_event(caplog)
    assert len(events) == 1
    assert events[0].rtl_fields["overridden"] == ["DEBUG (filelist=bare, synth='1')"]
    assert defines["DEBUG"] == "1"


def test_all_overrides_are_reported_in_one_event(tmp_path, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        _scan_inputs(
            tmp_path,
            "+define+W=8\n+define+KEPT=1\n+define+BARE\n",
            {"W": 16, "BARE": 1},
            "verilog",
        )
    events = _defines_event(caplog)
    assert len(events) == 1
    fields = events[0].rtl_fields
    assert fields["overridden"] == [
        "W (filelist='8', synth='16')",
        "BARE (filelist=bare, synth='1')",
    ]
    assert fields["count"] == 2


def test_write_script_forwards_filelist_defines_before_the_run_defines(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"+define+FROM_FL=8\n+define+BARE\n+define+W=8\n-v {sv}\n")

    ys = _make_yosys(tmp_path, synth_cfg=_make_synth_cfg(defines={"W": 16, "R": 1}))
    script = Path(ys._write_script(str(fl))).read_text()
    read_line = next(ln for ln in script.splitlines() if ln.startswith("read_verilog"))
    assert "-D FROM_FL=8 -D BARE -D W=16 -D R=1 " in read_line
    assert "W=8" not in read_line


def _incdir_filelist(tmp_path):
    """A filelist whose `+incdir+` is relative to the filelist itself (as with `-F`-nested filelists), so forwarding must resolve it."""
    gen = tmp_path / "gen"
    gen.mkdir()
    (tmp_path / "inc").mkdir()
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = gen / "synth.f"
    fl.write_text(f"+incdir+../inc\n+incdir+../inc\n-v {sv}\n")
    return fl


@pytest.mark.parametrize("frontend", ["verilog", "slang"])
def test_write_script_forwards_filelist_incdirs(tmp_path, frontend):
    from rtl_buddy.config.synth import SynthToolOptsFile

    fl = _incdir_filelist(tmp_path)
    plugin = tmp_path / "slang.so"
    plugin.write_text("")
    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend=frontend, plugin_path=str(plugin)),
    )
    ys = _make_yosys(
        tmp_path,
        tool_cfg=SynthToolConfig(cfg_file),
        synth_cfg=_make_synth_cfg(defines={"R": 1}),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    read_cmd = "read_verilog" if frontend == "verilog" else "read_slang"
    read_line = next(ln for ln in script.splitlines() if ln.startswith(read_cmd))
    sep = " " if frontend == "verilog" else ""
    assert read_line.count(f"-I {tmp_path / 'inc'} ") == 1
    assert f"-I {tmp_path / 'inc'} -D{sep}R=1 " in read_line


def test_openroad_yosys_script_forwards_filelist_incdirs(tmp_path):
    fl = _incdir_filelist(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    read_line = next(ln for ln in script.splitlines() if ln.startswith("read_verilog"))
    assert f"read_verilog -sv -defer -I {tmp_path / 'inc'} " in read_line


def test_openroad_yosys_script_forwards_filelist_defines(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"+define+FROM_FL=8\n+define+W=8\n-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top", platform="mylib", defines={"W": 16}
        ),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    read_line = next(ln for ln in script.splitlines() if ln.startswith("read_verilog"))
    assert "-D FROM_FL=8 -D W=16 " in read_line
    assert "W=8" not in read_line


def test_write_script_slang_forwards_filelist_defines(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"+define+FROM_FL=8\n+define+BARE\n-v {sv}\n")
    plugin = tmp_path / "slang.so"
    plugin.write_text("")

    from rtl_buddy.config.synth import SynthToolOptsFile

    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend="slang", plugin_path=str(plugin)),
    )
    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(defines={"R": 1}),
        tool_cfg=SynthToolConfig(cfg_file),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    read_line = next(ln for ln in script.splitlines() if ln.startswith("read_slang"))
    assert "-DFROM_FL=8 -DBARE -DR=1 " in read_line


@pytest.mark.parametrize("frontend", ["verilog", "slang"])
def test_a_verilog_literal_define_value_reaches_yosys_verbatim(tmp_path, frontend):
    """`shlex.quote` would turn 8'hff into '8'"'"'hff', and Yosys passes the quote characters through to the frontend."""
    from rtl_buddy.config.synth import SynthToolOptsFile

    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f'+define+MASK=8\'hff\n+define+MSG="ok"\n-v {sv}\n')
    plugin = tmp_path / "slang.so"
    plugin.write_text("")
    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend=frontend, plugin_path=str(plugin)),
    )
    ys = _make_yosys(
        tmp_path,
        tool_cfg=SynthToolConfig(cfg_file),
        synth_cfg=_make_synth_cfg(defines={"RUN": "4'd3"}),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    sep = " " if frontend == "verilog" else ""
    assert f"-D{sep}MASK=8'hff -D{sep}MSG=\"ok\" -D{sep}RUN=4'd3 " in script


def _whitespace_define_filelist(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"+define+MSG=a b\n-v {sv}\n")
    return fl


@pytest.mark.parametrize("frontend", ["verilog", "slang"])
def test_a_whitespace_filelist_define_value_is_fatal(tmp_path, frontend):
    """A yosys script line is split on whitespace and quoting does not survive, so `+define+MSG=a b` is refused up front instead of failing on a mangled source path."""
    from rtl_buddy.config.synth import SynthToolOptsFile
    from rtl_buddy.errors import FatalRtlBuddyError

    fl = _whitespace_define_filelist(tmp_path)
    plugin = tmp_path / "slang.so"
    plugin.write_text("")
    cfg_file = SynthToolConfigFile(
        name="yosys",
        tool="yosys",
        opts=SynthToolOptsFile(frontend=frontend, plugin_path=str(plugin)),
    )
    ys = _make_yosys(tmp_path, tool_cfg=SynthToolConfig(cfg_file))
    with pytest.raises(FatalRtlBuddyError, match=r"\+define\+MSG=a b.*whitespace"):
        ys._write_script(str(fl))


def test_a_whitespace_filelist_define_value_is_fatal_for_openroad(tmp_path):
    from rtl_buddy.errors import FatalRtlBuddyError

    fl = _whitespace_define_filelist(tmp_path)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
    )
    with pytest.raises(FatalRtlBuddyError, match="whitespace"):
        or_synth._write_yosys_script(str(fl))


# Anonymous struct return types


def test_an_out_of_block_method_returning_an_anonymous_struct_passes_the_gate(
    tmp_path, monkeypatch
):
    """The `;` inside an anonymous struct return type does not stop the header scan, so an out-of-block class method is not reported as a static free function."""
    src = dedent("""\
        module my_module;
          function struct packed { logic a; } C::f(); return 0; endfunction
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_a_module_scope_struct_returning_function_still_fails_the_gate(
    tmp_path, monkeypatch
):
    src = dedent("""\
        module my_module;
          function struct packed { logic a; } free_fn(); return 0; endfunction
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function free_fn" in result.results["desc"]


# Type-reference return types


def test_an_out_of_block_method_returning_a_type_reference_passes_the_gate(
    tmp_path, monkeypatch
):
    """`type(int)`'s `(` is not taken for the argument list, so an automatic out-of-block class method passes the slang gate."""
    src = dedent("""\
        module my_module;
          function type(int) C::f(); return 0; endfunction
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    assert isinstance(ys.run(), SynthPassResults)


def test_a_module_scope_type_reference_function_fails_with_its_own_name(
    tmp_path, monkeypatch
):
    src = dedent("""\
        module my_module;
          function type(x) free_fn(); return 0; endfunction
        endmodule
    """)
    ys, _ = _gate_yosys(tmp_path, src, opts_overrides={"static_functions": "error"})
    _patch_yosys(monkeypatch)
    result = ys.run()
    assert isinstance(result, SynthFailResults)
    assert "function free_fn" in result.results["desc"]


# Per-module `stat -json` and phys-model.json


_STAT_JSON = """{
   "modules": {
      "\\\\my_module": {"num_cells": 3, "area": 12.5},
      "\\\\sub": {"num_cells": 1, "area": 4.0}
   },
      "design": {"num_cells": 4, "area": 12.5}
}
"""


def test_write_script_emits_the_stat_json_dump(tmp_path):
    """`stat -json` prints to the console, so it needs `tee -o`; `-q` keeps the document out of `synth.log`, which is scraped line by line."""
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    ys = _make_yosys(tmp_path)

    script = Path(ys._write_script(str(fl))).read_text()

    assert f"tee -q -o {ys._stats_path()} stat -json\n" in script


def test_write_script_stat_json_takes_the_liberty_that_gives_it_areas(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    class _RootCfg:
        def get_synth_platform_cfg(self, name):
            class _P:
                def get_paths(self_inner):
                    return [str(lib)]

                def get_dont_use_cells(self_inner):
                    return []

            return _P()

    ys = _make_yosys(
        tmp_path,
        synth_cfg=_make_synth_cfg(platform="mylib"),
        root_cfg=_RootCfg(),
    )

    script = Path(ys._write_script(str(fl))).read_text()

    assert f"tee -q -o {ys._stats_path()} stat -json -liberty {lib}" in script


def test_openroad_stage1_script_emits_the_stat_json_dump(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")

    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
    )

    script = Path(or_synth._write_yosys_script(str(fl))).read_text()

    assert f"tee -q -o {or_synth._stats_path()} stat -json -liberty {lib}" in script


def _run_yosys_with(
    tmp_path,
    monkeypatch,
    *,
    stats_text=None,
    log_text="",
    netlist_text=None,
    constraints=None,
    during_run=None,
):
    """Run a YosysSynth whose fake Yosys writes `stats_text` and a log.

    ``during_run`` is called while the fake Yosys is "running", where a test can change the run's inputs.
    """
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=constraints,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )

    def _run_managed_process(cmd, stdout, stderr, **kwargs):
        if during_run is not None:
            during_run()
        stdout.write(log_text)
        if stats_text is not None:
            Path(ys._stats_path()).write_text(stats_text)
        if netlist_text is not None:
            Path(ys._netlist_path()).write_text(netlist_text)
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(synth_yosys_module, "run_managed_process", _run_managed_process)
    return ys, ys.run()


def test_a_passing_synth_publishes_the_phys_model(tmp_path, monkeypatch):
    from rtl_buddy.phys.manifest import load_manifest
    from rtl_buddy.phys.model import load_model

    ys, result = _run_yosys_with(
        tmp_path,
        monkeypatch,
        stats_text=_STAT_JSON,
        log_text="Chip area for module '\\my_module': 12.500000\n",
    )

    assert isinstance(result, SynthPassResults)
    model_path = result.results["phys_model"]
    model = load_model(model_path)
    assert model["design"]["top"] == "my_module"
    assert [row["module"] for row in model["modules"]] == ["my_module", "sub"]
    assert model["modules"][0]["area_um2"] == 12.5
    # The totals come from the log scrape, not the stat dump, so the two can be compared.
    assert model["totals"]["area_um2"] == 12.5

    manifest = load_manifest(Path(ys.artefact_dir) / "phys-manifest.json")
    assert manifest["command"] == "synth"
    assert manifest["synth"]["backend"] == "yosys"
    assert manifest["power"]["backend"] is None
    assert manifest["synth"]["stats"].endswith("synth_stat.json")


def test_a_passing_synth_totals_the_top_module_not_a_submodule(tmp_path, monkeypatch):
    """A passing synth totals the top module, not a submodule.

    The totals are a scrape of the flow's log, independent of the `stat -json` rows, so on a hierarchical log the first `Chip area for module` line (a submodule) must not be used.
    """
    from rtl_buddy.phys.model import load_model

    _ys, result = _run_yosys_with(
        tmp_path, monkeypatch, stats_text=_STAT_JSON, log_text=_HIER_STAT_LOG
    )

    assert isinstance(result, SynthPassResults)
    assert result.results["area_um2"] == pytest.approx(12.768)
    assert result.results["gate_count"] == 5
    totals = load_model(result.results["phys_model"])["totals"]
    assert totals["area_um2"] == pytest.approx(12.768)
    assert totals["cell_count"] == 5


def test_a_passing_synth_binds_the_model_to_the_netlist_it_wrote(tmp_path, monkeypatch):
    """A passing synth binds the model to the netlist it wrote; a power half already in the directory carries forward only if measured on that hash."""
    from rtl_buddy.phys.model import load_model

    netlist = "module my_module(); endmodule\n"
    _ys, result = _run_yosys_with(
        tmp_path, monkeypatch, stats_text=_STAT_JSON, netlist_text=netlist
    )

    model = load_model(result.results["phys_model"])
    assert (
        model["provenance"]["synth"]["netlist_sha256"]
        == hashlib.sha256(netlist.encode()).hexdigest()
    )
    assert model["provenance"]["power"]["netlist_sha256"] is None


def test_a_synth_without_a_readable_stat_dump_still_passes(tmp_path, monkeypatch):
    """A Yosys that never reached its `stat -json` line costs the document its module rows and nothing else."""
    from rtl_buddy.phys.model import load_model

    _ys, result = _run_yosys_with(tmp_path, monkeypatch, stats_text=None)

    assert isinstance(result, SynthPassResults)
    assert load_model(result.results["phys_model"])["modules"] is None


def test_a_failed_synth_rerun_withdraws_the_modules_half_it_published(
    tmp_path, monkeypatch
):
    """A failed rerun withdraws the modules half it published.

    The clear deletes `synth_stat.json` but publication happens only on a pass, so the previous per-module areas would remain in `phys-model.json`. The power half survives.
    """
    from rtl_buddy.phys.model import load_model
    from rtl_buddy.phys.publish import publish_power

    ys, result = _run_yosys_with(
        tmp_path,
        monkeypatch,
        stats_text=_STAT_JSON,
        log_text="Chip area for module '\\my_module': 12.500000\n",
    )
    model_path = Path(result.results["phys_model"])
    assert load_model(model_path)["modules"]

    # A power run in the same artefact directory, as a co-named `rb power` would leave it.
    publish_power(
        artefact_dir=ys.artefact_dir,
        top="my_module",
        backend="openroad",
        run="demo_power",
        total_w=2.83e-05,
    )

    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _fake_managed_process(returncode=1)
    )
    assert isinstance(ys.run(), SynthFailResults)

    model = load_model(model_path)
    assert model["modules"] is None
    assert model["totals"]["area_um2"] is None
    assert model["totals"]["total_uw"] == pytest.approx(28.3)


def test_a_failed_synth_clears_the_previous_runs_stat_dump(tmp_path, monkeypatch):
    """A failed synth clears the previous run's stat dump, since `synth_stat.json` is read back within the same `run()`."""
    model = _setup_run(tmp_path)
    synth_cfg = SynthConfig(
        name="s",
        desc="",
        model=model,
        tool="yosys",
        constraints=None,
        params=None,
        defines=None,
        platform=None,
        _reglvl=None,
        tool_overrides=None,
    )
    ys = YosysSynth(
        "t", synth_cfg=synth_cfg, tool_cfg=_tool_cfg(), suite_dir=str(tmp_path)
    )
    stale = Path(ys._stats_path())
    stale.write_text(_STAT_JSON)

    monkeypatch.setattr(
        synth_yosys_module, "task_status", lambda *a, **kw: nullcontext()
    )
    monkeypatch.setattr(
        synth_yosys_module, "run_managed_process", _fake_managed_process(returncode=1)
    )

    assert isinstance(ys.run(), SynthFailResults)
    assert not stale.exists()


# What feeds the config digest, per backend and path


def _effort_cfg(
    name="standard", synth_args="", abc_args="", pre_sta_tcl="", abc_script=""
):
    from rtl_buddy.config.synth import (
        SynthEffortConfig,
        SynthEffortConfigFile,
        SynthEffortOpenroadFile,
        SynthEffortYosysFile,
    )

    return SynthEffortConfig(
        SynthEffortConfigFile(
            name=name,
            yosys=SynthEffortYosysFile(
                synth_args=synth_args, abc_args=abc_args, abc_script=abc_script
            ),
            openroad=SynthEffortOpenroadFile(pre_sta_tcl=pre_sta_tcl),
        )
    )


def _yosys_digest(
    tmp_path, *, mapped, tool_overrides=None, effort=None, lib_paths=None
):
    """The options digest a YosysSynth publishes on `mapped`'s branch."""
    from rtl_buddy.phys.provenance import options_digest

    ys = YosysSynth(
        name="t/yosys",
        synth_cfg=_make_synth_cfg(tool_overrides=tool_overrides, lib_paths=lib_paths),
        tool_cfg=_tool_cfg(),
        suite_dir=str(tmp_path),
        effort_cfg=effort or _effort_cfg(),
    )
    return options_digest(ys._phys_options(mapped=mapped))


def test_a_mapped_yosys_run_ignores_abc_args_and_says_so_in_its_digest(tmp_path):
    """A mapped yosys run ignores `abc_args` and its digest says so.

    The mapped branch passes `abc-script` to `abc -liberty`, never `abc_args`, so `abc_args` cannot distinguish two identical netlists.
    """
    plain = _yosys_digest(tmp_path, mapped=True)
    with_abc = _yosys_digest(
        tmp_path, mapped=True, tool_overrides={"yosys": {"abc_args": "-fast"}}
    )
    assert plain is not None
    assert plain == with_abc

    # The unmapped branch emits `abc <abc_args>`, so there the field is a real difference: the digested subset is per path, not per backend.
    assert _yosys_digest(tmp_path, mapped=False) != _yosys_digest(
        tmp_path, mapped=False, tool_overrides={"yosys": {"abc_args": "-fast"}}
    )
    # The two branches are distinguishable.
    assert _yosys_digest(tmp_path, mapped=False) != plain


def test_a_yosys_run_never_digests_the_strategy_no_yosys_script_reads(tmp_path):
    """`strategy` is a stage-2 OpenROAD knob; this backend has no stage 2 and its script never reads it."""
    for mapped in (True, False):
        assert _yosys_digest(tmp_path, mapped=mapped) == _yosys_digest(
            tmp_path, mapped=mapped, tool_overrides={"yosys": {"strategy": "TIMING"}}
        )


def test_a_yosys_run_digests_the_synth_args_its_script_appends(tmp_path):
    """An input the script reads must move the digest."""
    assert _yosys_digest(tmp_path, mapped=True) != _yosys_digest(
        tmp_path, mapped=True, tool_overrides={"yosys": {"synth_args": "-flatten"}}
    )
    # The effort's value reaches the script through the same resolved field, so it moves the digest too.
    assert _yosys_digest(tmp_path, mapped=True) != _yosys_digest(
        tmp_path, mapped=True, effort=_effort_cfg(synth_args="-flatten")
    )


def test_a_mapped_yosys_run_digests_the_liberty_it_mapped_against(tmp_path):
    """A mapped yosys run digests the liberty it mapped against.

    Otherwise one design and effort with two corners named through `lib-paths` give two areas under one `options_sha256`.
    """
    slow = _yosys_digest(tmp_path, mapped=True, lib_paths=["/pdk/slow.lib"])
    fast = _yosys_digest(tmp_path, mapped=True, lib_paths=["/pdk/fast.lib"])

    assert slow is not None and slow != fast

    # A second library is a different library set.
    assert (
        _yosys_digest(tmp_path, mapped=True, lib_paths=["/pdk/slow.lib", "/pdk/io.lib"])
        != slow
    )
    # `read_liberty` is order-sensitive, so a different order is a different experiment.
    assert _yosys_digest(
        tmp_path, mapped=True, lib_paths=["/pdk/io.lib", "/pdk/slow.lib"]
    ) != _yosys_digest(
        tmp_path, mapped=True, lib_paths=["/pdk/slow.lib", "/pdk/io.lib"]
    )
    # The same set twice is the same experiment.
    assert _yosys_digest(tmp_path, mapped=True, lib_paths=["/pdk/slow.lib"]) == slow


def test_an_unmapped_yosys_run_has_no_library_to_digest(tmp_path):
    """`mapped` is `bool(self._resolve_lib_paths())`, so the unmapped branch has an empty set by definition and records no library key."""
    assert "libs" in _yosys_digest_fed(tmp_path, mapped=True)
    assert "libs" not in _yosys_digest_fed(tmp_path, mapped=False)


def _yosys_digest_fed(tmp_path, *, mapped, lib_paths=None):
    """The mapping `_yosys_digest` hashes, for tests that read keys."""
    ys = YosysSynth(
        name="t/yosys",
        synth_cfg=_make_synth_cfg(lib_paths=lib_paths or ["/pdk/slow.lib"]),
        tool_cfg=_tool_cfg(),
        suite_dir=str(tmp_path),
        effort_cfg=_effort_cfg(),
    )
    return ys._phys_options(mapped=mapped)


def test_the_library_fingerprint_is_project_relative_where_it_can_be(tmp_path):
    """The library fingerprint is project-relative where it can be, so the same checkout on two machines is one library set; a PDK outside the project keeps its absolute path."""
    from rtl_buddy.tools.synth_yosys import library_fingerprint

    class _Root:
        def get_project_rootdir(self):
            return str(tmp_path)

    inside = tmp_path / "pdk" / "slow.lib"
    assert library_fingerprint([str(inside), "/opt/pdk/fast.lib"], _Root()) == [
        "pdk/slow.lib",
        "/opt/pdk/fast.lib",
    ]
    # No project root: the resolved paths stand. A fingerprint helper must not raise, since it feeds a publish that never fails a synthesis already on disk.
    assert library_fingerprint([str(inside)], None) == [str(inside)]
    assert library_fingerprint([str(inside)], object()) == [str(inside)]


def test_the_slang_plugin_is_fingerprinted_as_the_script_loads_it(tmp_path):
    """The slang plugin is fingerprinted as the script loads it.

    The script loads `resolve_plugin_path`'s answer, so a plugin chosen through `RTL_BUDDY_SLANG_PLUGIN` (empty `plugin_path`) digests differently per build, and a relative path digests the same as its absolute form.
    """
    from rtl_buddy.config.synth import SynthToolOpts
    from rtl_buddy.tools.synth_yosys import (
        SLANG_PLUGIN_ENV,
        elaboration_fingerprint,
    )

    class _Root:
        def get_project_rootdir(self):
            return str(tmp_path)

    def _fed(plugin_path, env=None, root_cfg=None):
        import os as _os

        opts = SynthToolOpts(frontend="slang", plugin_path=plugin_path)
        previous = _os.environ.get(SLANG_PLUGIN_ENV)
        if env is None:
            _os.environ.pop(SLANG_PLUGIN_ENV, None)
        else:
            _os.environ[SLANG_PLUGIN_ENV] = env
        try:
            return elaboration_fingerprint(opts, root_cfg)["plugin_path"]
        finally:
            if previous is None:
                _os.environ.pop(SLANG_PLUGIN_ENV, None)
            else:
                _os.environ[SLANG_PLUGIN_ENV] = previous

    # The env fallback is an identity, not an absence.
    assert _fed(None, env="/opt/a/slang.so") == "/opt/a/slang.so"
    assert _fed(None, env="/opt/a/slang.so") != _fed(None, env="/opt/b/slang.so")
    # Two spellings of one plugin converge.
    absolute = str(tmp_path / "plug" / "slang.so")
    assert _fed("plug/slang.so", root_cfg=_Root()) == absolute
    assert _fed(absolute, root_cfg=_Root()) == absolute
    # Nothing configured is still nothing.
    assert _fed(None) is None


def test_the_verilog_frontend_records_no_plugin_at_all(tmp_path):
    """The verilog read emitter loads no plugin, so no plugin is recorded for it."""
    from rtl_buddy.config.synth import SynthToolOpts
    from rtl_buddy.tools.synth_yosys import elaboration_fingerprint

    fed = elaboration_fingerprint(
        SynthToolOpts(frontend="verilog", plugin_path="/opt/a/slang.so"), None
    )
    assert "plugin_path" not in fed and "single_unit" not in fed
    assert "best_effort_hierarchy" not in fed


def test_the_slang_fingerprint_records_best_effort_hierarchy():
    """Two slang runs differing only in the hierarchy flag digest differently."""
    from rtl_buddy.config.synth import SynthToolOpts
    from rtl_buddy.tools.synth_yosys import elaboration_fingerprint

    def _fed(flag):
        return elaboration_fingerprint(
            SynthToolOpts(
                frontend="slang",
                plugin_path="/opt/a/slang.so",
                best_effort_hierarchy=flag,
            ),
            None,
        )

    assert _fed(False)["best_effort_hierarchy"] is False
    assert _fed(True)["best_effort_hierarchy"] is True


def test_a_synth_run_digests_the_merged_define_table_its_script_fed(tmp_path):
    """A synth run digests the merged define table its script was fed.

    `_write_script` feeds the frontend `elaboration_defines()`, the filelist's `+define+` entries with the run's `defines:` on top; the digest must not record `synth.yaml`'s field alone.
    """
    from rtl_buddy.phys.provenance import options_digest

    sv = tmp_path / "top.sv"
    sv.write_text("")

    def _digest(filelist_defines):
        ys = _make_yosys(tmp_path, synth_cfg=_make_synth_cfg(defines={"MODE": "fast"}))
        fl = Path(ys._filelist_path())
        fl.parent.mkdir(parents=True, exist_ok=True)
        fl.write_text(
            "".join(f"+define+{d}\n" for d in filelist_defines) + f"-v {sv}\n"
        )
        ys._write_script(str(fl))
        return options_digest(ys._phys_options(mapped=False))

    narrow = _digest(["WIDTH=8"])
    wide = _digest(["WIDTH=16"])

    assert narrow is not None and narrow != wide
    # A bare entry is its own value, and adding one is a change.
    assert _digest(["WIDTH=8", "DEBUG"]) != narrow
    # The same filelist twice is the same experiment.
    assert _digest(["WIDTH=8"]) == narrow


def test_the_openroad_backend_digests_its_merged_defines_too(tmp_path):
    """Both backends feed their frontend the same merged mapping and both digest it."""
    from rtl_buddy.phys.provenance import options_digest

    sv = tmp_path / "top.sv"
    sv.write_text("")
    lib = tmp_path / "slow.lib"
    lib.write_text("")

    def _digest(filelist_defines):
        or_synth = _make_openroad(
            tmp_path, synth_cfg=_make_synth_cfg(lib_paths=[str(lib)])
        )
        fl = Path(or_synth._filelist_path())
        fl.parent.mkdir(parents=True, exist_ok=True)
        fl.write_text(
            "".join(f"+define+{d}\n" for d in filelist_defines) + f"-v {sv}\n"
        )
        or_synth._write_yosys_script(str(fl))
        return options_digest(or_synth._phys_options())

    assert _digest(["WIDTH=8"]) != _digest(["WIDTH=16"])
    assert _digest(["WIDTH=8"]) == _digest(["WIDTH=8"])


def _openroad_digest(
    tmp_path,
    *,
    tool_overrides=None,
    effort=None,
    strategy="",
    lib_paths=None,
    lef_paths=None,
):
    """The options digest an OpenRoadSynth publishes."""
    from rtl_buddy.phys.provenance import options_digest

    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            tool_overrides=tool_overrides, lib_paths=lib_paths, lef_paths=lef_paths
        ),
        tool_cfg=_make_or_tool_cfg(strategy=strategy),
    )
    or_synth.effort_cfg = effort or _effort_cfg()
    return options_digest(or_synth._phys_options())


def test_an_openroad_run_digests_the_synth_args_its_stage_1_reads(tmp_path):
    """An openroad run digests the resolved synth args its stage 1 reads.

    `_write_yosys_script` appends the resolved `synth_args` (run override, then effort, then tool config) to `synth -top`, so each source moves the digest. `abc_args` is read by neither stage.
    """
    base = _openroad_digest(tmp_path)
    assert base is not None

    flatten_effort = _openroad_digest(
        tmp_path, effort=_effort_cfg(synth_args="-flatten")
    )
    assert flatten_effort != base
    # The same args from an override are the same experiment, under either key.
    assert (
        _openroad_digest(tmp_path, tool_overrides={"yosys": {"synth_args": "-flatten"}})
        == flatten_effort
    )
    assert (
        _openroad_digest(
            tmp_path, tool_overrides={"openroad": {"synth_args": "-flatten"}}
        )
        == flatten_effort
    )
    # `abc_args` from either source is not read: stage 1's ABC line takes `abc-script` only.
    assert (
        _openroad_digest(tmp_path, tool_overrides={"openroad": {"abc_args": "-fast"}})
        == base
    )
    assert _openroad_digest(tmp_path, effort=_effort_cfg(abc_args="-fast")) == base


def test_an_openroad_run_digests_the_libraries_and_lefs_it_resolves(tmp_path):
    """An openroad run digests the libraries and LEFs it resolves.

    `_resolve_lib_paths` and `_resolve_lef_paths` append the config's `lib-paths` and `lef-paths` to the platform's, and with no platform they are the whole list, so the platform name alone does not identify them.
    """
    base = _openroad_digest(tmp_path, lib_paths=["/pdk/slow.lib"])
    assert base is not None

    assert _openroad_digest(tmp_path, lib_paths=["/pdk/fast.lib"]) != base
    assert (
        _openroad_digest(tmp_path, lib_paths=["/pdk/slow.lib", "/pdk/io.lib"]) != base
    )
    # LEF is stage 2's own input and moves the digest on its own.
    assert (
        _openroad_digest(
            tmp_path, lib_paths=["/pdk/slow.lib"], lef_paths=["/pdk/macro.lef"]
        )
        != base
    )
    # The same pair twice is the same experiment.
    assert _openroad_digest(tmp_path, lib_paths=["/pdk/slow.lib"]) == base


def test_an_openroad_run_digests_the_strategy_as_the_command_it_selects(tmp_path):
    """The digest records the command `_resynth_cmd` selects for the strategy, not the string: `TIMING` and `TIMING_ANNEAL` are one run, and anything selecting no resynthesis is another."""
    annealing = _openroad_digest(tmp_path, strategy="TIMING")
    assert annealing == _openroad_digest(tmp_path, strategy="timing_anneal")
    assert annealing != _openroad_digest(tmp_path, strategy="TIMING_GENETIC")
    assert annealing != _openroad_digest(tmp_path, strategy="AREA")
    # `AREA` and an unrecognised value both emit nothing and produce the same netlist.
    assert _openroad_digest(tmp_path, strategy="AREA") == _openroad_digest(
        tmp_path, strategy="whatever"
    )


def test_an_openroad_run_digests_the_pre_sta_tcl_it_actually_runs(tmp_path):
    """The effort's `pre-sta-tcl` is content, executed verbatim by `_write_or_script`, so the digest must record it: two efforts with one name and different Tcl are two experiments."""
    base = _openroad_digest(tmp_path)
    floorplan = _openroad_digest(
        tmp_path, effort=_effort_cfg(pre_sta_tcl="initialize_floorplan\n")
    )
    assert base != floorplan
    assert floorplan != _openroad_digest(
        tmp_path, effort=_effort_cfg(pre_sta_tcl="global_placement\n")
    )
    # Trailing whitespace never reaches OpenROAD (the writer rstrips it), so it is not a different experiment.
    assert floorplan == _openroad_digest(
        tmp_path, effort=_effort_cfg(pre_sta_tcl="initialize_floorplan\n\n  ")
    )


# A stale half that cannot be withdrawn stops the run


def _lock_the_publication(monkeypatch):
    """Make every `_publication_lock` acquisition time out, as a holder that outlives `PUBLISH_LOCK_TIMEOUT_SEC` does."""
    import contextlib

    from rtl_buddy.phys import publish as publish_mod

    @contextlib.contextmanager
    def _held(_artefact_dir):
        raise TimeoutError("phys-publish.lock: another publish has held the lock")
        yield  # pragma: no cover - unreachable, keeps this a context manager

    monkeypatch.setattr(publish_mod, "_publication_lock", _held)


def test_a_half_that_cannot_be_withdrawn_stops_the_synth_run(tmp_path, monkeypatch):
    """A failed withdrawal of the modules half stops the run before Yosys starts.

    The clear deletes `synth_stat.json` and withdraws the module rows read from it; proceeding after a failed withdrawal would leave the previous areas discoverable over a file that no longer exists.
    """
    from rtl_buddy.phys.model import load_model

    ys, result = _run_yosys_with(
        tmp_path,
        monkeypatch,
        stats_text=_STAT_JSON,
        log_text="Chip area for module '\\my_module': 12.500000\n",
    )
    model_path = Path(result.results["phys_model"])
    assert load_model(model_path)["modules"]

    _lock_the_publication(monkeypatch)

    def _never_reached(*a, **kw):  # pragma: no cover - the point of the gate
        raise AssertionError("Yosys ran over a publication it could not withdraw")

    monkeypatch.setattr(synth_yosys_module, "run_managed_process", _never_reached)
    rerun = ys.run()

    assert isinstance(rerun, SynthFailResults)
    desc = rerun.results["desc"]
    assert "could not be withdrawn" in desc
    assert "phys-publish.lock" in desc
    # Still there, which is why the run stopped.
    assert load_model(model_path)["modules"]


def test_the_openroad_backend_stops_on_the_same_failed_withdrawal(
    tmp_path, monkeypatch
):
    """Both synthesis backends publish the same half into the same directory, so both refuse to run over one they could not withdraw."""
    from rtl_buddy.phys.publish import publish_synth
    from rtl_buddy.tools import synth_openroad as synth_openroad_module

    or_synth = _make_openroad(tmp_path)
    publish_synth(
        artefact_dir=or_synth.artefact_dir,
        top="my_module",
        backend="openroad",
        run="test_synth",
        area_um2=12.5,
    )

    _lock_the_publication(monkeypatch)

    def _never_reached(*a, **kw):  # pragma: no cover - the point of the gate
        raise AssertionError("OpenROAD ran over a publication it could not withdraw")

    monkeypatch.setattr(synth_openroad_module.subprocess, "run", _never_reached)
    result = or_synth.run()

    assert isinstance(result, SynthFailResults)
    assert "could not be withdrawn" in result.results["desc"]


# The constraints hash is of the bytes the tool read


def test_an_sdc_edited_during_a_synth_records_no_constraints_hash(
    tmp_path, monkeypatch, caplog
):
    """An SDC edited during a synth records no constraints hash.

    The SDC is hashed at script generation and confirmed when the run ends; a file that moved has no identity the run can vouch for.
    """
    from rtl_buddy.phys.model import load_model
    from rtl_buddy.phys.publish import sha256_of

    sdc = tmp_path / "demo.sdc"
    sdc.write_text("create_clock -period 2.0 [get_ports clk]\n")

    with caplog.at_level("WARNING"):
        _ys, result = _run_yosys_with(
            tmp_path,
            monkeypatch,
            stats_text=_STAT_JSON,
            constraints=str(sdc),
            during_run=lambda: sdc.write_text(
                "create_clock -period 9.0 [get_ports clk]\n"
            ),
        )

    config = load_model(result.results["phys_model"])["provenance"]["synth"]["config"]
    # Neither hash: not the bytes at the start, not the ones on disk now.
    assert config["constraints_sha256"] is None
    assert sha256_of(sdc) is not None
    # The path is still recorded: which file the run read is known.
    assert config["constraints"].endswith("demo.sdc")
    assert "constraints_changed_during_run" in caplog.text


def test_an_untouched_sdc_is_recorded_by_the_hash_taken_at_generation(
    tmp_path, monkeypatch
):
    """An untouched SDC is recorded by the hash taken at generation: hash-before and confirm-after agree."""
    from rtl_buddy.phys.model import load_model
    from rtl_buddy.phys.publish import sha256_of

    sdc = tmp_path / "demo.sdc"
    sdc.write_text("create_clock -period 2.0 [get_ports clk]\n")

    _ys, result = _run_yosys_with(
        tmp_path, monkeypatch, stats_text=_STAT_JSON, constraints=str(sdc)
    )

    config = load_model(result.results["phys_model"])["provenance"]["synth"]["config"]
    assert config["constraints_sha256"] == sha256_of(sdc)


def test_the_openroad_backend_hashes_its_sdc_at_script_generation(tmp_path):
    """Both backends hash the SDC at script generation, the earliest point in a run that has one; stage 1's for OpenROAD."""
    from rtl_buddy.phys.publish import sha256_of

    sdc = tmp_path / "demo.sdc"
    sdc.write_text("create_clock -period 2.0 [get_ports clk]\n")
    or_synth = _make_openroad(tmp_path, synth_cfg=_make_synth_cfg(constraints=str(sdc)))

    assert or_synth._constraints_sha256 is None
    or_synth._hash_constraints()
    captured = or_synth._constraints_sha256
    assert captured == sha256_of(sdc)

    # Replaced after the capture, as a concurrent editor would; the confirmation withdraws the digest.
    sdc.write_text("create_clock -period 9.0 [get_ports clk]\n")
    or_synth._confirm_constraints_unchanged()

    assert or_synth._constraints_sha256 is None


# OpenROAD thread count on the timing stage


def _or_threads_script(tmp_path, monkeypatch, threads):
    from rtl_buddy.config import openroad_threads

    monkeypatch.delenv("SLURM_JOB_ID", raising=False)
    monkeypatch.setattr(openroad_threads, "_affinity_count", lambda: None)
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    synth_cfg = _make_synth_cfg(model_name="top", platform="mylib", tool="openroad")
    synth_cfg.threads = threads
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=synth_cfg,
        root_cfg=_FakeRootCfgOR(
            lib_map={"mylib": str(lib)}, lef_map={"mylib": [str(lef)]}
        ),
    )
    script = Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text()
    return or_synth, script


def test_openroad_or_script_unset_threads_emits_nothing(tmp_path, monkeypatch):
    or_synth, script = _or_threads_script(tmp_path, monkeypatch, None)
    assert "set_thread_count" not in script
    assert script.startswith("read_lef ")
    # OpenROAD picks its own count and logs none, so the count is unknown.
    res = or_synth._with_threads(SynthPassResults(name="x/results"))
    assert res.results["openroad_threads"]["effective"] is None


def test_openroad_or_script_threads_come_first(tmp_path, monkeypatch):
    or_synth, script = _or_threads_script(tmp_path, monkeypatch, 3)
    assert script.startswith("set_thread_count 3\nread_lef ")
    Path(or_synth._or_log_path()).write_text("[INFO ORD-0030] Using 3 thread(s).\n")
    res = or_synth._with_threads(SynthPassResults(name="x/results"))
    assert res.results["openroad_threads"] == {
        "requested": 3,
        "effective": 3,
        "allocation": None,
        "allocation_source": None,
    }


# Mapped-run ABC script


def _mapped_sources(tmp_path):
    sv = tmp_path / "top.sv"
    sv.write_text("")
    fl = tmp_path / "synth.f"
    fl.write_text(f"-v {sv}\n")
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    return fl, lib


def _mapped_yosys(tmp_path, lib, *, effort=None, tool_cfg=None, **synth_kwargs):
    return YosysSynth(
        name="t/yosys",
        synth_cfg=_make_synth_cfg(platform="mylib", **synth_kwargs),
        tool_cfg=tool_cfg or _tool_cfg(),
        suite_dir=str(tmp_path),
        root_cfg=_FakeRootCfg({"mylib": str(lib)}, dont_use_cells=["AND2_X1"]),
        effort_cfg=effort or _effort_cfg(),
    )


def _mapped_openroad(tmp_path, lib, *, effort=None, tool_overrides=None):
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top", platform="mylib", tool_overrides=tool_overrides
        ),
        root_cfg=_FakeRootCfgOR(
            lib_map={"mylib": str(lib)}, dont_use_cells=["AND2_X1"]
        ),
    )
    or_synth.effort_cfg = effort or _effort_cfg()
    return or_synth


def _abc_line(script: str) -> str:
    return next(line for line in script.splitlines() if line.startswith("abc "))


def test_default_mapped_abc_script_has_no_dc2():
    """`dc2` rebuilds the log-depth carry network `techmap` produces as a ripple chain."""
    from rtl_buddy.tools.synth_yosys import DEFAULT_MAPPED_ABC_SCRIPT

    assert "dc2" not in DEFAULT_MAPPED_ABC_SCRIPT
    assert "&nf {D}" in DEFAULT_MAPPED_ABC_SCRIPT


def test_default_mapped_abc_script_has_no_fraig_sweep():
    """`&fraig -x` is an unbounded SAT sweep that does not finish on deep arithmetic (#711)."""
    from rtl_buddy.tools.synth_yosys import DEFAULT_MAPPED_ABC_SCRIPT

    assert "fraig" not in DEFAULT_MAPPED_ABC_SCRIPT
    # The sequential sweep and retiming stay ahead of the choice-based mapping.
    assert DEFAULT_MAPPED_ABC_SCRIPT.startswith("strash; scorr; dretime; ")


def test_yosys_mapped_run_defaults_to_the_script_without_dc2(tmp_path):
    from rtl_buddy.tools.synth_yosys import DEFAULT_MAPPED_ABC_SCRIPT

    fl, lib = _mapped_sources(tmp_path)
    script = Path(_mapped_yosys(tmp_path, lib)._write_script(str(fl))).read_text()
    assert _abc_line(script) == (
        f'abc -liberty {lib} -dont_use AND2_X1 -script "+{DEFAULT_MAPPED_ABC_SCRIPT}"'
    )
    assert "dc2" not in script


def test_openroad_stage_1_defaults_to_the_script_without_dc2(tmp_path):
    from rtl_buddy.tools.synth_yosys import DEFAULT_MAPPED_ABC_SCRIPT

    fl, lib = _mapped_sources(tmp_path)
    or_synth = _mapped_openroad(tmp_path, lib)
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _abc_line(script) == (
        f'abc -liberty {lib} -dont_use AND2_X1 -script "+{DEFAULT_MAPPED_ABC_SCRIPT}"'
    )
    assert "dc2" not in script


def test_effort_abc_script_replaces_the_yosys_mapped_script(tmp_path):
    """The SDC delay target and the `stime -p` report stay; `-liberty` and `-dont_use` stay."""
    fl, lib = _mapped_sources(tmp_path)
    sdc = tmp_path / "c.sdc"
    sdc.write_text("create_clock -period 5.0 [get_ports clk]\n")
    ys = _mapped_yosys(
        tmp_path,
        lib,
        effort=_effort_cfg(abc_script="strash; dretime; map {D}"),
        constraints=str(sdc),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert _abc_line(script) == (
        f"abc -liberty {lib} -dont_use AND2_X1 -D 5000 "
        '-script "+strash; dretime; map {D}; stime -p"'
    )


def test_effort_abc_script_replaces_the_openroad_stage_1_script(tmp_path):
    fl, lib = _mapped_sources(tmp_path)
    or_synth = _mapped_openroad(
        tmp_path, lib, effort=_effort_cfg(abc_script="strash; dretime; map {D}")
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _abc_line(script) == (
        f'abc -liberty {lib} -dont_use AND2_X1 -script "+strash; dretime; map {{D}}"'
    )


def test_abc_script_precedence_is_override_then_effort_then_tool(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile

    fl, lib = _mapped_sources(tmp_path)
    tool_cfg = SynthToolConfig(
        SynthToolConfigFile(
            name="yosys", tool="yosys", opts=SynthToolOptsFile(abc_script="tool")
        )
    )

    def _script(**kwargs):
        ys = _mapped_yosys(tmp_path, lib, tool_cfg=tool_cfg, **kwargs)
        return _abc_line(Path(ys._write_script(str(fl))).read_text())

    assert _script().endswith('-script "+tool"')
    assert _script(effort=_effort_cfg(abc_script="effort")).endswith(
        '-script "+effort"'
    )
    assert _script(
        effort=_effort_cfg(abc_script="effort"),
        tool_overrides={"yosys": {"abc_script": "run"}},
    ).endswith('-script "+run"')


def test_openroad_abc_script_override_beats_the_effort(tmp_path):
    """With no yosys tool config the openroad backend reads `tool_overrides.openroad`."""
    fl, lib = _mapped_sources(tmp_path)
    or_synth = _mapped_openroad(
        tmp_path,
        lib,
        effort=_effort_cfg(abc_script="effort"),
        tool_overrides={"openroad": {"abc_script": "run"}},
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _abc_line(script).endswith('-script "+run"')


def test_abc_script_block_scalar_newline_is_stripped(tmp_path):
    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(tmp_path, lib, effort=_effort_cfg(abc_script="strash; map\n"))
    assert _abc_line(Path(ys._write_script(str(fl))).read_text()).endswith(
        '-script "+strash; map"'
    )


@pytest.mark.parametrize("bad", ['strash; "map"', "strash;\nmap"])
def test_abc_script_that_cannot_be_quoted_is_fatal(tmp_path, bad):
    from rtl_buddy.errors import FatalRtlBuddyError

    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(tmp_path, lib, effort=_effort_cfg(abc_script=bad))
    with pytest.raises(FatalRtlBuddyError, match="abc-script"):
        ys._write_script(str(fl))


def test_abc_script_override_must_be_a_string():
    from rtl_buddy.errors import FatalRtlBuddyError

    with pytest.raises(FatalRtlBuddyError, match="abc_script"):
        _tool_cfg().get_opts({"abc_script": ["strash", "map"]})


def test_effort_abc_script_loads_from_yaml():
    from serde.yaml import from_yaml

    from rtl_buddy.config.synth import SynthEffortConfig, SynthEffortConfigFile

    effort = SynthEffortConfig(
        from_yaml(
            SynthEffortConfigFile,
            "name: light\nyosys:\n  abc-script: strash; dretime; map {D}\n",
        )
    )
    assert effort.get_yosys_abc_script() == "strash; dretime; map {D}"


@pytest.mark.parametrize("backend", ["yosys", "openroad"])
def test_mapped_run_warns_that_abc_args_are_ignored(tmp_path, caplog, backend):
    fl, lib = _mapped_sources(tmp_path)
    effort = _effort_cfg(abc_args="-fast")
    with caplog.at_level(logging.WARNING):
        if backend == "yosys":
            _mapped_yosys(tmp_path, lib, effort=effort)._write_script(str(fl))
        else:
            _mapped_openroad(tmp_path, lib, effort=effort)._write_yosys_script(str(fl))
    events = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.abc_args_ignored"
    ]
    assert [r.rtl_fields["abc_args"] for r in events] == ["-fast"]


def test_unmapped_run_uses_abc_args_without_warning(tmp_path, caplog):
    fl, _ = _mapped_sources(tmp_path)
    ys = YosysSynth(
        name="t/yosys",
        synth_cfg=_make_synth_cfg(),
        tool_cfg=_tool_cfg(),
        suite_dir=str(tmp_path),
        effort_cfg=_effort_cfg(abc_args="-fast", abc_script="ignored"),
    )
    with caplog.at_level(logging.WARNING):
        script = Path(ys._write_script(str(fl))).read_text()
    assert "\nabc -fast\n" in script
    assert "ignored" not in script
    assert not [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "synth.abc_args_ignored"
    ]


def test_mapped_digests_move_with_the_abc_script(tmp_path):
    base = _yosys_digest(tmp_path, mapped=True)
    assert base != _yosys_digest(
        tmp_path, mapped=True, effort=_effort_cfg(abc_script="strash; map")
    )
    # The unmapped branch never reads it.
    assert _yosys_digest(tmp_path, mapped=False) == _yosys_digest(
        tmp_path, mapped=False, effort=_effort_cfg(abc_script="strash; map")
    )
    assert _openroad_digest(tmp_path) != _openroad_digest(
        tmp_path, effort=_effort_cfg(abc_script="strash; map")
    )


# Yosys-stage keys of a `tool: openroad` run (#701)


def _synth_line(script: str) -> str:
    return next(line for line in script.splitlines() if line.startswith("synth -top"))


def _or_tool_cfg_with(**opts):
    from rtl_buddy.config.synth import SynthToolOptsFile

    return SynthToolConfig(
        SynthToolConfigFile(
            name="openroad", tool="openroad", opts=SynthToolOptsFile(**opts)
        )
    )


def test_openroad_stage_1_reads_synth_args_from_the_yosys_tool_entry(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile

    fl, lib = _mapped_sources(tmp_path)
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        root_cfg=_FakeRootCfgORWithYosys(
            lib_map={"mylib": str(lib)},
            yosys_opts=SynthToolOptsFile(synth_args="-flatten"),
        ),
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _synth_line(script) == "synth -top top -flatten"


def test_openroad_stage_1_reads_synth_args_from_its_own_entry_without_a_yosys_one(
    tmp_path,
):
    fl, lib = _mapped_sources(tmp_path)
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        tool_cfg=_or_tool_cfg_with(synth_args="-noabc"),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _synth_line(script) == "synth -top top -noabc"


def test_openroad_synth_args_precedence_is_override_then_effort_then_tool(tmp_path):
    fl, lib = _mapped_sources(tmp_path)

    def _line(effort=None, tool_overrides=None):
        or_synth = _make_openroad(
            tmp_path,
            synth_cfg=_make_synth_cfg(
                model_name="top", platform="mylib", tool_overrides=tool_overrides
            ),
            tool_cfg=_or_tool_cfg_with(synth_args="-tool"),
            root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
        )
        or_synth.effort_cfg = effort or _effort_cfg()
        return _synth_line(Path(or_synth._write_yosys_script(str(fl))).read_text())

    assert _line() == "synth -top top -tool"
    assert _line(effort=_effort_cfg(synth_args="-effort")) == "synth -top top -effort"
    assert (
        _line(
            effort=_effort_cfg(synth_args="-effort"),
            tool_overrides={"yosys": {"synth_args": "-run"}},
        )
        == "synth -top top -run"
    )


def test_openroad_stage_1_reads_tool_overrides_yosys_without_a_yosys_entry(tmp_path):
    """The documented `yosys` override key works on a project with only an `openroad` tool entry."""
    fl, lib = _mapped_sources(tmp_path)
    or_synth = _mapped_openroad(
        tmp_path,
        lib,
        effort=_effort_cfg(abc_script="effort"),
        tool_overrides={"yosys": {"abc_script": "run", "synth_args": "-flatten"}},
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _abc_line(script).endswith('-script "+run"')
    assert _synth_line(script) == "synth -top top -flatten"


def test_openroad_stage_1_merges_both_override_keys_with_yosys_winning(tmp_path):
    from rtl_buddy.config.synth import SynthToolOptsFile

    fl, lib = _mapped_sources(tmp_path)
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top",
            platform="mylib",
            tool_overrides={
                "openroad": {"abc_script": "legacy", "synth_args": "-legacy"},
                "yosys": {"abc_script": "documented"},
            },
        ),
        # The `openroad` key is read even when a `yosys` entry exists.
        root_cfg=_FakeRootCfgORWithYosys(
            lib_map={"mylib": str(lib)}, yosys_opts=SynthToolOptsFile()
        ),
    )
    script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert '-script "+documented"' in _abc_line(script)
    assert _synth_line(script) == "synth -top top -legacy"


def test_openroad_effort_without_openroad_falls_back_with_both_override_keys(
    tmp_path,
):
    """`openroad.run: false` hands a `tool: openroad` run to YosysSynth with the `yosys` entry, which still reads `tool_overrides.openroad`."""
    from rtl_buddy.config.synth import SynthToolOptsFile

    fl, lib = _mapped_sources(tmp_path)
    ys = YosysSynth(
        name="t/yosys",
        synth_cfg=_make_synth_cfg(
            model_name="top",
            tool="openroad",
            platform="mylib",
            tool_overrides={
                "openroad": {"synth_args": "-legacy"},
                "yosys": {"abc_script": "documented"},
            },
        ),
        tool_cfg=SynthToolConfig(
            SynthToolConfigFile(name="yosys", tool="yosys", opts=SynthToolOptsFile())
        ),
        suite_dir=str(tmp_path),
        root_cfg=_FakeRootCfg({"mylib": str(lib)}),
        effort_cfg=_effort_cfg(),
    )
    script = Path(ys._write_script(str(fl))).read_text()
    assert _synth_line(script) == "synth -top top -legacy"
    assert '-script "+documented' in _abc_line(script)


def test_yosys_stage_overrides_reject_a_non_mapping_block():
    from rtl_buddy.errors import FatalRtlBuddyError

    cfg = _make_synth_cfg(
        tool="openroad",
        tool_overrides={"openroad": ["synth_args"], "yosys": {"synth_args": "-x"}},
    )
    with pytest.raises(FatalRtlBuddyError, match="tool_overrides.openroad must be"):
        cfg.get_yosys_stage_overrides("openroad")


def test_yosys_stage_overrides_for_a_yosys_run_are_the_yosys_block():
    cfg = _make_synth_cfg(
        tool_overrides={"yosys": {"synth_args": "-x"}, "openroad": {"strategy": "AREA"}}
    )
    assert cfg.get_yosys_stage_overrides("yosys") == {"synth_args": "-x"}


class _FakeRootCfgTools:
    def __init__(self, **tool_opts):
        from rtl_buddy.config.synth import SynthToolOptsFile

        self._cfgs = {
            name: SynthToolConfig(
                SynthToolConfigFile(
                    name=name, tool=name, opts=SynthToolOptsFile(**opts)
                )
            )
            for name, opts in tool_opts.items()
        }

    def get_synth_tool_cfg(self, name):
        from rtl_buddy.errors import FatalRtlBuddyError

        if name not in self._cfgs:
            raise FatalRtlBuddyError(f"tool '{name}' not found")
        return self._cfgs[name]


def _warn_ignored(caplog, synth_cfg, root_cfg):
    from rtl_buddy.config.synth import warn_ignored_synth_settings

    caplog.clear()
    with caplog.at_level("WARNING"):
        warn_ignored_synth_settings(synth_cfg, root_cfg)


def test_ignored_synth_settings_warn_on_an_unread_tool_overrides_key(caplog):
    cfg = _make_synth_cfg(
        tool="openroad",
        tool_overrides={"openroad": {}, "yosys": {}, "yosys_slang": {"frontend": "x"}},
    )
    _warn_ignored(caplog, cfg, None)
    assert "'yosys_slang'" in caplog.text
    assert "tool_overrides.openroad and tool_overrides.yosys" in caplog.text


def test_ignored_synth_settings_warn_on_a_yosys_strategy(caplog):
    cfg = _make_synth_cfg(
        tool="openroad", tool_overrides={"yosys": {"strategy": "TIMING"}}
    )
    _warn_ignored(caplog, cfg, None)
    assert "tool_overrides.yosys.strategy" in caplog.text


def test_ignored_synth_settings_warn_on_shadowed_openroad_opts(caplog):
    root_cfg = _FakeRootCfgTools(
        openroad={"strategy": "TIMING", "frontend": "slang", "synth_args": "-flatten"},
        yosys={"frontend": "slang"},
    )
    _warn_ignored(caplog, _make_synth_cfg(tool="openroad"), root_cfg)
    # `frontend` agrees with the yosys entry and `strategy` is the OpenROAD stage's own.
    assert "opts synth-args ignored" in caplog.text


def test_ignored_synth_settings_quiet_for_a_clean_config(caplog):
    root_cfg = _FakeRootCfgTools(openroad={"strategy": "AREA"}, yosys={})
    cfg = _make_synth_cfg(
        tool="openroad",
        tool_overrides={"openroad": {"strategy": "AREA"}, "yosys": {"abc_script": "x"}},
    )
    _warn_ignored(caplog, cfg, root_cfg)
    assert caplog.text == ""
    # Without a yosys entry the openroad entry's opts are the Yosys stage's, so nothing is shadowed.
    root_cfg = _FakeRootCfgTools(openroad={"synth_args": "-flatten"})
    _warn_ignored(caplog, cfg, root_cfg)
    assert caplog.text == ""


# `stat -json` capture cleanup (#710)


def test_clean_stat_json_strips_the_gzip_notice(tmp_path):
    import json

    from rtl_buddy.tools.synth_yosys import clean_stat_json

    obj = '{\n   "modules": {"\\\\top": {"num_cells": 2, "area": 3.5}}\n}'
    path = tmp_path / "synth_stat.json"
    path.write_text(
        "Found gzip magic in file `c.lib.gz', decompressing using zlib.\n" + obj + "\n"
    )
    clean_stat_json(str(path))
    assert path.read_text() == obj + "\n"
    assert json.loads(path.read_text())["modules"]["\\top"]["area"] == 3.5


def test_clean_stat_json_leaves_a_clean_or_unparseable_file_alone(tmp_path):
    from rtl_buddy.tools.synth_yosys import clean_stat_json

    clean = tmp_path / "clean.json"
    clean.write_text('{"modules": {}}\n')
    junk = tmp_path / "junk.json"
    junk.write_text("ERROR: no JSON here\n")
    for path in (clean, junk):
        before = path.read_text()
        clean_stat_json(str(path))
        assert path.read_text() == before
    # A missing file (Yosys failed before `stat`) is not an error.
    clean_stat_json(str(tmp_path / "absent.json"))


# Timing repair before the synthesis STA (#703)


def _effort_repair(repair=True, pre_sta_tcl=""):
    from rtl_buddy.config.synth import (
        SynthEffortConfig,
        SynthEffortConfigFile,
        SynthEffortOpenroadFile,
    )

    return SynthEffortConfig(
        SynthEffortConfigFile(
            name="repair",
            openroad=SynthEffortOpenroadFile(repair=repair, pre_sta_tcl=pre_sta_tcl),
        )
    )


class _FakePlatformCfgWithRc(_FakePlatformCfgWithLef):
    def __init__(self, path, lef_paths, layer_rc_tcl):
        super().__init__(path, lef_paths)
        self._layer_rc_tcl = layer_rc_tcl

    def get_layer_rc_tcl(self):
        return self._layer_rc_tcl


class _FakeRootCfgORWithRc(_FakeRootCfgOR):
    def __init__(self, lib, lef, layer_rc_tcl=""):
        super().__init__(lib_map={"mylib": lib}, lef_map={"mylib": [lef]})
        self._layer_rc_tcl = layer_rc_tcl

    def get_synth_platform_cfg(self, name):
        return _FakePlatformCfgWithRc(
            self._lib_map[name], self._lef_map[name], self._layer_rc_tcl
        )


def _repair_openroad(
    tmp_path, *, repair, layer_rc_tcl="", sdc=True, strategy="", pre_sta_tcl=""
):
    lib = tmp_path / "cells.lib"
    lib.write_text("")
    lef = tmp_path / "cells.lef"
    lef.write_text("")
    constraints = None
    if sdc:
        constraints = tmp_path / "c.sdc"
        constraints.write_text("create_clock -period 1.0 [get_ports clk]\n")
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(
            model_name="top",
            platform="mylib",
            tool="openroad",
            constraints=str(constraints) if constraints else None,
        ),
        tool_cfg=_make_or_tool_cfg(strategy=strategy),
        root_cfg=_FakeRootCfgORWithRc(str(lib), str(lef), layer_rc_tcl),
    )
    or_synth.effort_cfg = _effort_repair(repair, pre_sta_tcl)
    return or_synth, lib, lef


def _or_script_lines(or_synth, lib, lef):
    return (
        Path(or_synth._write_or_script([str(lef)], [str(lib)])).read_text().splitlines()
    )


def test_openroad_repair_runs_after_resynthesis_and_before_the_reports(tmp_path):
    rc = tmp_path / "setRC.tcl"
    rc.write_text("set_wire_rc -signal -layer met2\n")
    or_synth, lib, lef = _repair_openroad(
        tmp_path, repair=True, layer_rc_tcl=str(rc), strategy="TIMING"
    )
    lines = _or_script_lines(or_synth, lib, lef)
    start = lines.index("resynth_annealing")
    block = REPAIR_DESIGN_TCL.splitlines()
    assert lines[start : start + len(block) + 3] == [
        "resynth_annealing",
        *block,
        "repair_timing -setup",
        "report_design_area",
    ]
    # Wire RC right after `read_sdc`, before `pre-sta-tcl`, so a `set_wire_rc` there wins.
    sdc = lines.index(f"read_sdc {tmp_path / 'c.sdc'}")
    assert lines[sdc + 1] == f'source "{rc}"'


def test_openroad_repair_without_layer_rc_or_constraints(tmp_path):
    or_synth, lib, lef = _repair_openroad(tmp_path, repair=True, sdc=False)
    lines = _or_script_lines(or_synth, lib, lef)
    # No clock to repair setup against, and no PDK wire RC to source.
    assert "{*}$rb_repair" in lines
    assert "repair_timing -setup" not in lines
    assert not any(line.startswith("source ") for line in lines)


@pytest.mark.parametrize(
    "pre_sta_tcl",
    [
        "initialize_floorplan -utilization 50\nglobal_placement\n",
        "# global_placement is not run here\n",
    ],
)
def test_openroad_repair_picks_its_form_at_run_time(tmp_path, pre_sta_tcl):
    or_synth, lib, lef = _repair_openroad(
        tmp_path, repair=True, pre_sta_tcl=pre_sta_tcl
    )
    lines = _or_script_lines(or_synth, lib, lef)
    start = lines.index(pre_sta_tcl.splitlines()[-1])
    block = REPAIR_DESIGN_TCL.splitlines()
    assert lines[start + 1 : start + len(block) + 2] == [
        *block,
        "repair_timing -setup",
    ]
    assert or_synth._phys_options()["map"]["pre_placement"] is True


def _repair_design_case(tmp_path, *, placed=False, stub=None):
    """Run `REPAIR_DESIGN_TCL` on a one-macro design; ``stub`` replaces `repair_design` with a body."""
    from test_pnr_block_power import _BLOCK_LEF, _TECH_LEF

    (tmp_path / "tech.lef").write_text(_TECH_LEF)
    (tmp_path / "blk.lef").write_text(_BLOCK_LEF)
    (tmp_path / "top.v").write_text("module top ();\n  blk u_blk ();\nendmodule\n")
    lines = ["read_lef tech.lef", "read_lef blk.lef", "read_verilog top.v"]
    lines.append("link_design top")
    if placed:
        lines += [
            "initialize_floorplan -die_area {0 0 200 200} -core_area {10 10 190 190} -site core",
            "place_inst -name u_blk -location {60 32.64} -status FIRM",
        ]
    if stub is None:
        lines.append(
            'puts "flag [string match *-pre_placement* [info body repair_design]]"'
        )
    else:
        lines.append(f'proc repair_design {{args}} {{\n{stub}\n  puts "ran: $args"\n}}')
        lines.append(REPAIR_DESIGN_TCL)
    script = tmp_path / "run.tcl"
    script.write_text("\n".join(lines) + "\n")
    proc = subprocess.run(
        [_OPENROAD, "-exit", "-no_init", str(script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    return proc.stdout + proc.stderr


@pytest.mark.skipif(_OPENROAD is None, reason="openroad not installed")
def test_openroad_repair_design_form_follows_placement_and_the_flag(tmp_path):
    assert "flag 1" in _repair_design_case(tmp_path)
    with_flag = "  # -pre_placement"
    out = _repair_design_case(tmp_path, stub=with_flag)
    assert "rb: repair_design -pre_placement (no instance is placed)" in out
    assert "ran: -pre_placement" in out
    out = _repair_design_case(tmp_path, placed=True, stub=with_flag)
    assert "rb: repair_design (an instance is placed)" in out
    assert "ran: \n" in out
    out = _repair_design_case(tmp_path, stub="")
    assert (
        "rb: repair_design (this OpenROAD's repair_design has no -pre_placement)" in out
    )
    assert "ran: \n" in out


def test_openroad_without_repair_times_the_yosys_netlist_as_is(tmp_path):
    rc = tmp_path / "setRC.tcl"
    rc.write_text("")
    or_synth, lib, lef = _repair_openroad(tmp_path, repair=False, layer_rc_tcl=str(rc))
    lines = _or_script_lines(or_synth, lib, lef)
    assert not any(line.startswith(("repair_", "source ")) for line in lines)


@pytest.mark.parametrize(
    "repair, sdc, expected, label",
    [
        (False, True, False, "Synthesis passed (pre-repair timing)"),
        (True, True, True, "Synthesis passed (repaired timing)"),
        (False, False, None, None),
    ],
)
def test_openroad_results_say_whether_timing_was_repaired(
    tmp_path, monkeypatch, repair, sdc, expected, label
):
    from rtl_buddy.tools import synth_openroad as synth_openroad_module

    or_synth, lib, lef = _repair_openroad(tmp_path, repair=repair, sdc=sdc)
    monkeypatch.setattr(
        synth_openroad_module, "task_status", lambda *a, **kw: nullcontext()
    )

    def _openroad(cmd, stdout, **kwargs):
        stdout.write(
            "Design area 100 um^2 50% utilization.\n"
            "worst slack max -9.100\ntns max -120.000\n"
        )

        class _R:
            returncode = 0

        return _R()

    monkeypatch.setattr(synth_openroad_module.subprocess, "run", _openroad)
    monkeypatch.setattr(or_synth, "_publish_phys_model", lambda **kw: None)
    res = or_synth._run_or_stage(10, [str(lef)], [str(lib)]).results
    assert res["result"] == "PASS"
    assert res.get("timing_repaired") is expected
    assert res["desc"] == (label or "Synthesis passed")


def test_synth_pass_results_without_timing_keep_the_plain_desc():
    res = SynthPassResults(name="x/results", area_um2=1.0).results
    assert res["desc"] == "Synthesis passed"
    assert "timing_repaired" not in res


def test_openroad_repair_moves_the_digest_and_off_keeps_it(tmp_path):
    from rtl_buddy.phys.provenance import options_digest

    rc = tmp_path / "setRC.tcl"
    rc.write_text("set_wire_rc -signal -layer met2\n")

    def _digest(repair, rc_text=None):
        if rc_text is not None:
            rc.write_text(rc_text)
        or_synth, _, _ = _repair_openroad(tmp_path, repair=repair, layer_rc_tcl=str(rc))
        return options_digest(or_synth._phys_options())

    off = _digest(False)
    on = _digest(True)
    assert on != off
    # Repair off adds no key, so existing runs keep their digest.
    or_synth, _, _ = _repair_openroad(tmp_path, repair=False, layer_rc_tcl=str(rc))
    assert "repair" not in or_synth._phys_options()["map"]
    assert "pre_placement" not in or_synth._phys_options()["map"]
    or_synth, _, _ = _repair_openroad(tmp_path, repair=True, layer_rc_tcl=str(rc))
    assert or_synth._phys_options()["map"]["pre_placement"] is True
    # The wire RC the repair estimates with is part of the experiment.
    assert _digest(True, "set_wire_rc -signal -layer met3\n") != on


def test_effort_openroad_repair_loads_from_yaml():
    from serde.yaml import from_yaml

    from rtl_buddy.config.synth import SynthEffortConfig, SynthEffortConfigFile

    effort = SynthEffortConfig(
        from_yaml(SynthEffortConfigFile, "name: fix\nopenroad:\n  repair: true\n")
    )
    assert effort.get_openroad_repair() is True
    assert (
        SynthEffortConfig(
            from_yaml(SynthEffortConfigFile, "name: plain\n")
        ).get_openroad_repair()
        is False
    )


_KOGGE_STONE = "-noabc -extra-map +/choices/kogge-stone.v"


def test_delay_preset_drops_only_dch_from_the_default():
    """`&dch -f` choices let `&nf` area recovery ripple prefix adders off the critical path (#724)."""
    from rtl_buddy.tools.synth_yosys import (
        DEFAULT_MAPPED_ABC_SCRIPT,
        DELAY_MAPPED_ABC_SCRIPT,
        MAPPED_ABC_PRESETS,
    )

    assert "&dch" not in DELAY_MAPPED_ABC_SCRIPT
    assert DELAY_MAPPED_ABC_SCRIPT == DEFAULT_MAPPED_ABC_SCRIPT.replace("&dch -f; ", "")
    assert MAPPED_ABC_PRESETS == {
        "default": DEFAULT_MAPPED_ABC_SCRIPT,
        "delay": DELAY_MAPPED_ABC_SCRIPT,
    }


@pytest.mark.parametrize("preset", ["default", "delay", " delay "])
def test_abc_script_names_a_preset_on_both_backends(tmp_path, preset):
    from rtl_buddy.tools.synth_yosys import MAPPED_ABC_PRESETS

    expected = MAPPED_ABC_PRESETS[preset.strip()]
    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(tmp_path, lib, effort=_effort_cfg(abc_script=preset))
    assert _abc_line(Path(ys._write_script(str(fl))).read_text()).endswith(
        f'-script "+{expected}"'
    )
    or_synth = _mapped_openroad(
        tmp_path, lib, tool_overrides={"openroad": {"abc_script": preset}}
    )
    assert _abc_line(Path(or_synth._write_yosys_script(str(fl))).read_text()).endswith(
        f'-script "+{expected}"'
    )


@pytest.mark.parametrize("carry", ["kogge-stone", "sklansky", "han-carlson"])
def test_prefix_adder_effort_defaults_to_the_delay_preset(tmp_path, carry):
    from rtl_buddy.tools.synth_yosys import DELAY_MAPPED_ABC_SCRIPT

    effort = _effort_cfg(synth_args=f"-noabc -extra-map +/choices/{carry}.v")
    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(tmp_path, lib, effort=effort)
    assert _abc_line(Path(ys._write_script(str(fl))).read_text()).endswith(
        f'-script "+{DELAY_MAPPED_ABC_SCRIPT}"'
    )
    or_synth = _mapped_openroad(tmp_path, lib, effort=effort)
    assert _abc_line(Path(or_synth._write_yosys_script(str(fl))).read_text()).endswith(
        f'-script "+{DELAY_MAPPED_ABC_SCRIPT}"'
    )


def test_prefix_adder_tool_synth_args_select_the_delay_preset_on_yosys(tmp_path):
    """`tool: yosys` runs `synth` with the resolved `synth-args`, tool config included."""
    from rtl_buddy.tools.synth_yosys import DELAY_MAPPED_ABC_SCRIPT

    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(tmp_path, lib, tool_cfg=_tool_cfg(synth_args=_KOGGE_STONE))
    script = Path(ys._write_script(str(fl))).read_text()
    synth_line = next(line for line in script.splitlines() if line.startswith("synth "))
    assert synth_line.endswith(f" {_KOGGE_STONE}")
    assert _abc_line(script).endswith(f'-script "+{DELAY_MAPPED_ABC_SCRIPT}"')


@pytest.mark.parametrize(
    "synth_args",
    ["", "-noabc", "-noabc -extra-map my_cells.v", "-noabc -extra-map=+/choices/x.v"],
)
def test_other_synth_args_keep_the_default_preset(tmp_path, synth_args):
    from rtl_buddy.tools.synth_yosys import DEFAULT_MAPPED_ABC_SCRIPT

    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(tmp_path, lib, effort=_effort_cfg(synth_args=synth_args))
    assert _abc_line(Path(ys._write_script(str(fl))).read_text()).endswith(
        f'-script "+{DEFAULT_MAPPED_ABC_SCRIPT}"'
    )


def test_a_set_abc_script_beats_the_prefix_adder_default(tmp_path):
    from rtl_buddy.tools.synth_yosys import DEFAULT_MAPPED_ABC_SCRIPT

    fl, lib = _mapped_sources(tmp_path)
    ys = _mapped_yosys(
        tmp_path,
        lib,
        effort=_effort_cfg(synth_args=_KOGGE_STONE, abc_script="default"),
    )
    assert _abc_line(Path(ys._write_script(str(fl))).read_text()).endswith(
        f'-script "+{DEFAULT_MAPPED_ABC_SCRIPT}"'
    )
    ys = _mapped_yosys(
        tmp_path,
        lib,
        effort=_effort_cfg(synth_args=_KOGGE_STONE),
        tool_overrides={"yosys": {"abc_script": "strash; map {D}"}},
    )
    assert _abc_line(Path(ys._write_script(str(fl))).read_text()).endswith(
        '-script "+strash; map {D}"'
    )


def test_prefix_adder_tool_synth_args_select_the_delay_preset_on_openroad(
    tmp_path, caplog
):
    """Stage 1 picks the preset from the resolved synth-args (#701), tool entry included, and says so."""
    from rtl_buddy.tools.synth_yosys import DELAY_MAPPED_ABC_SCRIPT

    fl, lib = _mapped_sources(tmp_path)
    or_synth = _make_openroad(
        tmp_path,
        synth_cfg=_make_synth_cfg(model_name="top", platform="mylib"),
        tool_cfg=_or_tool_cfg_with(synth_args=_KOGGE_STONE),
        root_cfg=_FakeRootCfgOR(lib_map={"mylib": str(lib)}),
    )
    with caplog.at_level("INFO"):
        script = Path(or_synth._write_yosys_script(str(fl))).read_text()
    assert _abc_line(script).endswith(f'-script "+{DELAY_MAPPED_ABC_SCRIPT}"')
    assert or_synth._phys_options()["abc_script"] == DELAY_MAPPED_ABC_SCRIPT
    assert "delay ABC preset" in caplog.text


def test_mapped_digests_record_the_prefix_adder_preset(tmp_path):
    from rtl_buddy.tools.synth_yosys import DELAY_MAPPED_ABC_SCRIPT, YosysSynth

    effort = _effort_cfg(synth_args=_KOGGE_STONE)
    ys = YosysSynth(
        name="t/yosys",
        synth_cfg=_make_synth_cfg(lib_paths=["/pdk/slow.lib"]),
        tool_cfg=_tool_cfg(),
        suite_dir=str(tmp_path),
        effort_cfg=effort,
    )
    assert ys._phys_options(mapped=True)["abc_script"] == DELAY_MAPPED_ABC_SCRIPT
    or_synth = _mapped_openroad(tmp_path, tmp_path / "cells.lib", effort=effort)
    assert or_synth._phys_options()["abc_script"] == DELAY_MAPPED_ABC_SCRIPT
