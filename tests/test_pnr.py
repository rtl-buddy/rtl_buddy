"""Tests for the P&R config schema, the OpenRoadPnr backend and `rb pnr` wiring."""

import json
import logging
import os
import re
from contextlib import nullcontext
from pathlib import Path
from textwrap import dedent
from unittest.mock import MagicMock, patch

import pytest
from pnr_events import _capture_pnr_events, _one_event

from rtl_buddy.config.pdk import PdkConfig, PdkConfigFile, PdkPinLayersFile
from rtl_buddy.config.pnr import PnrConfig, PnrSuiteConfig
from rtl_buddy.config.pnr_repair import GlobalRouteRepair, RepairDesign
from rtl_buddy.config.pnr_platform import (
    PnrPlatformConfig,
    PnrPlatformConfigFile,
    PnrRoutingLayersFile,
)
from rtl_buddy.config.synth import SynthPlatformConfig, SynthPlatformConfigFile
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.runner.pnr_results import (
    PnrFailResults,
    PnrPassResults,
    PnrSkipResults,
)

# The last line of a flow's log; a run whose log lacks it did not finish.
_FLOW_DONE = ">>> DONE\n"


def _make_pdk_cfg(tmp_path, **overrides):
    base = dict(
        name="nangate45",
        pin_layers=PdkPinLayersFile(horizontal="metal3", vertical="metal2"),
        site="FreePDK45_38x28_10R_NP_162NW_34O",
        corners={"typ": "pdk/lib/typ.lib", "slow": "pdk/lib/slow.lib"},
        tech_lef="pdk/lef/tech.lef",
        macro_lef="pdk/lef/cells.lef",
        tie_hi="LOGIC1_X1/Z",
        tie_lo="LOGIC0_X1/Z",
        fill_cells=["FILLCELL_X1", "FILLCELL_X2"],
    )
    base.update(overrides)
    return PdkConfig(PdkConfigFile(**base), str(tmp_path / "root_config.yaml"))


def _touch(*paths):
    """Materialize configured input files as empty placeholders."""
    for path in paths:
        if not path:
            continue
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()


def _make_stream_pdk(tmp_path, **overrides):
    """A PDK whose stream-out inputs all exist on disk.

    `_run_def2stream` refuses to launch KLayout when a configured input is missing.
    """
    base = dict(klayout_tech="pdk/klayout/tech.lyt", cell_gds="pdk/gds/cells.gds")
    base.update(overrides)
    pdk = _make_pdk_cfg(tmp_path, **base)
    _touch(
        pdk.get_klayout_tech(),
        pdk.get_tech_lef(),
        pdk.get_macro_lef_paths()[0],
        *pdk.get_cell_gds_paths(),
    )
    return pdk


_GDS_BYTES = b"\x00\x06\x00\x02\x00\x07"


def _fake_klayout(
    backend,
    design,
    *,
    missing=(),
    allowed_empty=(),
    orphans=(),
    gds=_GDS_BYTES,
    report=True,
    returncode=None,
):
    """A `subprocess.run` stand-in that does what `def2stream.py` does.

    It writes the GDS, then the JSON report of empty cells, and exits with the helper's
    error count. `report=False` writes no report and `report=<str>` writes that text
    verbatim.
    """
    out_gds = Path(backend.artefact_dir) / f"{design}.gds"
    report_path = Path(backend.artefact_dir) / "def2stream.report.json"

    def _run(_cmd, **_kwargs):
        errors = len(missing) + len(orphans)
        if gds is not None:
            out_gds.write_bytes(gds)
        if report is True:
            report_path.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "design": design,
                        "out_file": str(out_gds),
                        "complete": not missing,
                        "missing_cells": list(missing),
                        "allowed_empty_cells": list(allowed_empty),
                        "orphan_cells": list(orphans),
                        "other_errors": len(orphans),
                        "errors": errors,
                    }
                )
            )
        elif isinstance(report, str):
            report_path.write_text(report)
        result = MagicMock()
        result.returncode = errors if returncode is None else returncode
        result.stdout = ""
        result.stderr = ""
        return result

    return _run


def test_pdk_resolves_corner_paths(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_corner_paths("typ") == [str(tmp_path / "pdk" / "lib" / "typ.lib")]
    assert pdk.get_corner_paths("slow") == [str(tmp_path / "pdk" / "lib" / "slow.lib")]
    assert pdk.get_corners() == ["typ", "slow"]
    assert pdk.get_default_corner() == "typ"


def test_pdk_unknown_corner_raises(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    with pytest.raises(FatalRtlBuddyError, match="has no corner 'fast'"):
        pdk.get_corner_paths("fast")


def test_pdk_no_corners_raises(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, corners={})
    with pytest.raises(FatalRtlBuddyError, match="declares no corners"):
        pdk.get_default_corner()


def test_pdk_exposes_site_tie_and_fill(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_site() == "FreePDK45_38x28_10R_NP_162NW_34O"
    assert pdk.get_tie_hi() == "LOGIC1_X1/Z"
    assert pdk.get_tie_lo() == "LOGIC0_X1/Z"
    assert pdk.get_fill_cells() == ["FILLCELL_X1", "FILLCELL_X2"]
    assert pdk.get_pin_layer_horizontal() == "metal3"
    assert pdk.get_pin_layer_vertical() == "metal2"


def test_pdk_exposes_configured_pin_layers(tmp_path):
    from rtl_buddy.config.pdk import PdkPinLayersFile

    pdk = _make_pdk_cfg(
        tmp_path,
        pin_layers=PdkPinLayersFile(horizontal="met3", vertical="met2"),
    )
    assert pdk.get_pin_layer_horizontal() == "met3"
    assert pdk.get_pin_layer_vertical() == "met2"


def test_pdk_leaves_the_new_process_keys_unset_by_default(tmp_path):
    """A PDK that names none of the process keys leaves them unset."""
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_placement_density() is None
    assert pdk.get_placement_padding() is None
    assert pdk.get_placement_macro_channel() is None
    assert pdk.get_placement_macro_pin_aware_channels() is None
    assert pdk.get_dont_use_cells() == []
    assert pdk.get_pdn_config() == ""


def test_pdk_exposes_configured_placement(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(density=0.55, padding=2))
    assert pdk.get_placement_density() == 0.55
    assert pdk.get_placement_padding() == 2


@pytest.mark.parametrize(
    ("channel", "pair"),
    [
        (80, [80.0, 80.0]),
        (0, [0.0, 0.0]),
        ([44.8, 30.24], [44.8, 30.24]),
        ([20], [20.0, 20.0]),
    ],
)
def test_pdk_takes_a_macro_channel_as_one_number_or_a_pair(tmp_path, channel, pair):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_channel=channel))
    assert pdk.get_placement_macro_channel() == pair


@pytest.mark.parametrize(
    "channel", [-1.0, [10, -0.5], [1, 2, 3], [], True, "80 80", float("inf")]
)
def test_pdk_rejects_a_bad_macro_channel(tmp_path, channel):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_channel=channel))
    assert "placement.macro-channel must be a number >= 0" in str(excinfo.value)
    assert "nangate45" in str(excinfo.value)


def test_pdk_resolves_pdn_config_against_the_root_config(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, pdn_config="pdk/nangate45/pdn.tcl")
    assert pdk.get_pdn_config() == str(tmp_path / "pdk/nangate45/pdn.tcl")


@pytest.mark.parametrize("density", [0.0, -0.5, 1.5])
def test_pdk_rejects_a_placement_density_outside_zero_to_one(tmp_path, density):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, placement=PlacementFile(density=density))
    assert "placement.density" in str(excinfo.value)
    assert "nangate45" in str(excinfo.value)


@pytest.mark.parametrize("padding", [-1, True])
def test_pdk_rejects_a_placement_padding_that_is_not_a_natural_number(
    tmp_path, padding
):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, placement=PlacementFile(padding=padding))
    assert "placement.padding" in str(excinfo.value)


def test_pdk_accepts_a_density_of_one_and_a_padding_of_zero(tmp_path):
    """Density is in (0, 1]; padding may be 0."""
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(density=1.0, padding=0))
    assert pdk.get_placement_density() == 1.0
    assert pdk.get_placement_padding() == 0


def test_pdk_keeps_dont_use_cell_patterns_in_config_order(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["*_X32", "AND2_X1"])
    assert pdk.get_dont_use_cells() == ["*_X32", "AND2_X1"]


def test_new_pdk_and_platform_keys_are_spelled_in_kebab_case(tmp_path):
    """Pin the YAML spellings a `root_config.yaml` has to use."""
    from serde.yaml import from_yaml

    pdk_file = from_yaml(
        PdkConfigFile,
        dedent("""\
            name: "nangate45"
            corners:
              typ: "pdk/lib/typ.lib"
            placement:
              density: 0.55
              padding: 2
              macro-channel: [44.8, 30.24]
              macro-pin-aware-channels: false
            dont-use-cells: ["AND2_X1", "*_X32"]
            pdn-config: "pdk/nangate45/pdn.tcl"
        """),
    )
    pdk = PdkConfig(pdk_file, str(tmp_path / "root_config.yaml"))
    assert pdk.get_placement_density() == 0.55
    assert pdk.get_placement_padding() == 2
    assert pdk.get_placement_macro_channel() == [44.8, 30.24]
    assert pdk.get_placement_macro_pin_aware_channels() is False
    assert pdk.get_dont_use_cells() == ["AND2_X1", "*_X32"]
    assert pdk.get_pdn_config() == str(tmp_path / "pdk/nangate45/pdn.tcl")

    platform_file = from_yaml(
        PnrPlatformConfigFile,
        dedent("""\
            name: "nangate45_typ"
            pdk: "nangate45"
            cts-buffer: ["BUF_X4", "BUF_X8"]
            placement:
              density: 0.62
              macro-channel: 30
        """),
    )
    platform = PnrPlatformConfig(platform_file, lambda _name: pdk)
    assert platform.get_cts_buffers() == ["BUF_X4", "BUF_X8"]
    assert platform.get_placement_density() == 0.62
    assert platform.get_placement_padding() == 2
    assert platform.get_placement_macro_channel() == [30.0, 30.0]
    assert platform.get_placement_macro_pin_aware_channels() is False


@pytest.mark.parametrize("cell", ["", "   ", "AND2_X1 OR2_X1"])
def test_pdk_rejects_an_unusable_dont_use_entry(tmp_path, cell):
    """A don't-use entry carrying whitespace is rejected, since it would become two
    arguments on a Yosys command line.
    """
    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, dont_use_cells=[cell])
    assert "dont-use-cells" in str(excinfo.value)


def test_synth_platform_defaults_to_first_corner(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(name="nangate45_typ", pdk="nangate45"),
        lambda _name: pdk,
    )
    assert cfg.get_corner() == "typ"
    assert cfg.get_paths()[0].endswith("typ.lib")


def test_synth_platform_explicit_corner(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(name="nangate45_slow", pdk="nangate45", corner="slow"),
        lambda _name: pdk,
    )
    assert cfg.get_corner() == "slow"
    assert cfg.get_paths()[0].endswith("slow.lib")


def test_synth_platform_lef_paths_are_pdk_lefs_only(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(name="nangate45_typ", pdk="nangate45"),
        lambda _name: pdk,
    )
    assert cfg.get_lef_paths() == [
        str(tmp_path / "pdk" / "lef" / "tech.lef"),
        str(tmp_path / "pdk" / "lef" / "cells.lef"),
    ]


def test_pnr_platform_defaults_to_first_corner(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    cfg = PnrPlatformConfig(
        PnrPlatformConfigFile(name="nangate45_typ", pdk="nangate45"),
        lambda _name: pdk,
    )
    assert cfg.get_sta_corner() == "typ"
    assert cfg.get_sta_lib_paths()[0].endswith("typ.lib")


def test_pnr_platform_unknown_sta_corner_raises(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    with pytest.raises(FatalRtlBuddyError, match="has no corner 'fast'"):
        PnrPlatformConfig(
            PnrPlatformConfigFile(
                name="nangate45_fast", pdk="nangate45", sta_corner="fast"
            ),
            lambda _name: pdk,
        )


def _platform(pdk, **overrides):
    base = dict(name="nangate45_typ", pdk="nangate45")
    base.update(overrides)
    return PnrPlatformConfig(PnrPlatformConfigFile(**base), lambda _name: pdk)


def test_pnr_platform_placement_falls_back_to_the_flow_defaults(tmp_path):
    """With neither block set, placement uses `global_placement`'s defaults and RTL-MP's own channels."""
    cfg = _platform(_make_pdk_cfg(tmp_path))
    assert cfg.get_placement_density() == 0.7
    assert cfg.get_placement_padding() == 0
    assert cfg.get_placement_macro_channel() is None
    assert cfg.get_placement_macro_pin_aware_channels() is None
    assert cfg.get_placement_macro_cell_halo() == 0.0


def test_pnr_platform_placement_takes_the_pdk_values(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(density=0.55, padding=2))
    cfg = _platform(pdk)
    assert cfg.get_placement_density() == 0.55
    assert cfg.get_placement_padding() == 2


def test_pnr_platform_placement_overrides_the_pdk_field_by_field(tmp_path):
    """The platform wins where it sets a value, the PDK where it does not."""
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(
        tmp_path, placement=PlacementFile(density=0.55, padding=2, macro_channel=80)
    )
    cfg = _platform(
        pdk, placement=PlacementFile(density=0.6, macro_pin_aware_channels=False)
    )
    assert cfg.get_placement_density() == 0.6
    assert cfg.get_placement_padding() == 2
    assert cfg.get_placement_macro_channel() == [80.0, 80.0]
    assert cfg.get_placement_macro_pin_aware_channels() is False


@pytest.mark.parametrize("pin_aware", [True, False])
def test_pin_aware_channels_resolve_to_none_without_a_channel(tmp_path, pin_aware):
    """RTL-MP takes `-pin_aware_channels` only with `-min_channel_size`, so the flag has no value without a channel."""
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(
        tmp_path, placement=PlacementFile(macro_pin_aware_channels=pin_aware)
    )
    cfg = _platform(pdk)
    assert cfg.get_placement_macro_pin_aware_channels() is None
    with_channel = cfg.with_run_placement(PlacementFile(macro_channel=40), "r")
    assert with_channel.get_placement_macro_pin_aware_channels() is pin_aware


def test_a_null_macro_channel_clears_the_one_a_lower_level_sets(tmp_path):
    """`macro-channel: null` on a platform or run drops the PDK's or platform's channel, and with it the pin-aware flag."""
    from rtl_buddy.config.pdk import PlacementFile, validate_placement

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_channel=80))
    assert _platform(pdk).get_placement_macro_channel() == [80.0, 80.0]

    platform = _platform(pdk, placement=PlacementFile(macro_channel=None))
    assert platform.get_placement_macro_channel() is None
    assert platform.get_placement_macro_pin_aware_channels() is None

    run = _platform(pdk).with_run_placement(PlacementFile(macro_channel=None), "r")
    assert run.get_placement_macro_channel() is None

    reset = platform.with_run_placement(
        validate_placement(PlacementFile(macro_channel=20), "r"), "r"
    )
    assert reset.get_placement_macro_channel() == [20.0, 20.0]

    kept = _platform(pdk, placement=PlacementFile(density=0.5))
    assert kept.get_placement_macro_channel() == [80.0, 80.0]
    assert kept.with_run_placement(
        PlacementFile(density=0.4), "r"
    ).get_placement_macro_channel() == [80.0, 80.0]


def test_a_null_macro_channel_loads_from_yaml(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        _PNR_YAML.replace(
            "      core-margin: 3.0\n",
            "      core-margin: 3.0\n    placement:\n      macro-channel: null\n",
        )
    )
    placement = PnrSuiteConfig(str(pnr_yaml)).get_runs("demo_pnr")[0].get_placement()
    assert placement.macro_channel is None


def test_pnr_platform_rejects_its_own_out_of_range_placement(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(_make_pdk_cfg(tmp_path), placement=PlacementFile(density=1.2))
    assert "pnr platform 'nangate45_typ'" in str(excinfo.value)
    assert "placement.density" in str(excinfo.value)


def test_pnr_platform_cts_buffer_takes_a_name_or_a_list(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    single = _platform(pdk, cts_buffer="BUF_X4")
    assert single.get_cts_buffer() == "BUF_X4"
    assert single.get_cts_buffers() == ["BUF_X4"]

    listed = _platform(pdk, cts_buffer=["BUF_X4", "BUF_X8", "BUF_X16"])
    # The root buffer is the first entry; the buffer list is all of them.
    assert listed.get_cts_buffer() == "BUF_X4"
    assert listed.get_cts_buffers() == ["BUF_X4", "BUF_X8", "BUF_X16"]

    unset = _platform(pdk)
    assert unset.get_cts_buffer() == ""
    assert unset.get_cts_buffers() == []


_PNR_YAML = dedent("""\
    rtl-buddy-filetype: pnr_config

    runs:
      - name: "demo_pnr"
        desc: "Demo run"
        tool: "openroad"
        synth: "demo_synth_nangate45"
        synth-path: "../synth/synth.yaml"
        constraints: "../synth/constraints.sdc"
        platform: "nangate45_typ"
        floorplan:
          utilization: 0.6
          aspect: 1.0
          core-margin: 3.0
        reglvl: 1000
""")


def test_pnr_suite_loads_runs(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(_PNR_YAML)
    suite = PnrSuiteConfig(str(pnr_yaml))
    assert suite.get_run_names() == ["demo_pnr"]
    run = suite.get_runs("demo_pnr")[0]
    assert run.get_name() == "demo_pnr"
    assert run.get_platform() == "nangate45_typ"
    assert run.get_floorplan().utilization == pytest.approx(0.6)
    assert run.get_floorplan().core_margin == pytest.approx(3.0)
    assert run.get_reglvl("openroad") == 1000
    # synth-path and constraints resolve relative to pnr.yaml
    assert run.get_synth_suite_path() == str(tmp_path.parent / "synth" / "synth.yaml")
    assert run.get_constraints() == str(tmp_path.parent / "synth" / "constraints.sdc")


def test_pnr_suite_missing_synth_raises(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        dedent("""\
            rtl-buddy-filetype: pnr_config
            runs:
              - name: "demo_pnr"
                desc: "Demo run"
                tool: "openroad"
                synth-path: "../synth/synth.yaml"
                floorplan: {utilization: 0.55}
                constraints: "../synth/constraints.sdc"
                platform: "nangate45_typ"
        """)
    )
    with pytest.raises(FatalRtlBuddyError, match="missing 'synth'"):
        PnrSuiteConfig(str(pnr_yaml))


def test_pnr_suite_missing_platform_raises(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        dedent("""\
            rtl-buddy-filetype: pnr_config
            runs:
              - name: "demo_pnr"
                desc: "Demo run"
                tool: "openroad"
                synth: "demo_synth_nangate45"
                synth-path: "../synth/synth.yaml"
                floorplan: {utilization: 0.55}
                constraints: "../synth/constraints.sdc"
        """)
    )
    with pytest.raises(FatalRtlBuddyError, match="missing 'platform'"):
        PnrSuiteConfig(str(pnr_yaml))


def test_pnr_suite_unknown_run_raises(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(_PNR_YAML)
    suite = PnrSuiteConfig(str(pnr_yaml))
    with pytest.raises(FatalRtlBuddyError, match="not found in suite"):
        suite.get_runs("does_not_exist")


def _make_pnr_cfg(tmp_path, **overrides):
    from rtl_buddy.config.pnr import PnrFloorplan

    base = dict(
        name="demo_pnr",
        desc="demo",
        tool="openroad",
        synth_name="demo_synth",
        synth_suite_path=str(tmp_path / "synth.yaml"),
        constraints=str(tmp_path / "constraints.sdc"),
        platform="nangate45_typ",
        floorplan=PnrFloorplan(utilization=0.55, aspect=1.0, core_margin=2.0),
        _reglvl=1000,
        tool_overrides=None,
    )
    base.update(overrides)
    return PnrConfig(**base)


def test_pnr_runner_resolves_executable_from_cfg_pnr_tools(tmp_path):
    """PnrRunner resolves the executable via cfg-pnr-tools when present."""
    from rtl_buddy.config.pnr import PnrToolConfig, PnrToolConfigFile
    from rtl_buddy.runner.pnr_runner import PnrRunner

    tool_cfg = PnrToolConfig(
        PnrToolConfigFile(name="openroad", tool="/opt/openroad/bin/openroad")
    )
    root_cfg = MagicMock()
    root_cfg.get_pnr_tool_cfg.return_value = tool_cfg
    runner = PnrRunner(
        name="demo",
        root_cfg=root_cfg,
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        reglvl_filter=1000,
    )
    with patch("rtl_buddy.runner.pnr_runner.OpenRoadPnr") as mock_backend:
        mock_backend.return_value.run.return_value = PnrSkipResults(
            name="demo/results", desc="stub"
        )
        runner.run()
    _, kwargs = mock_backend.call_args
    assert kwargs["openroad_executable"] == "/opt/openroad/bin/openroad"


def test_pnr_runner_falls_back_to_bare_tool_name_when_no_cfg(tmp_path):
    """Without a matching cfg-pnr-tools entry, the bare tool name is used."""
    from rtl_buddy.runner.pnr_runner import PnrRunner

    root_cfg = MagicMock()
    root_cfg.get_pnr_tool_cfg.return_value = None
    runner = PnrRunner(
        name="demo",
        root_cfg=root_cfg,
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        reglvl_filter=1000,
    )
    with patch("rtl_buddy.runner.pnr_runner.OpenRoadPnr") as mock_backend:
        mock_backend.return_value.run.return_value = PnrSkipResults(
            name="demo/results", desc="stub"
        )
        runner.run()
    _, kwargs = mock_backend.call_args
    assert kwargs["openroad_executable"] == "openroad"


def test_openroad_pnr_skips_when_executable_missing(tmp_path):
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        openroad_executable="this-binary-does-not-exist-xyz",
    )
    with patch("shutil.which", return_value=None):
        result = backend.run()
    assert isinstance(result, PnrFailResults)
    assert "not found" in result.results["desc"]


def test_openroad_pnr_template_substitutes_all_placeholders(tmp_path):
    """Templating resolves every `{{ key }}` placeholder."""
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    pdk = _make_pdk_cfg(tmp_path)
    platform = PnrPlatformConfig(
        PnrPlatformConfigFile(
            name="nangate45_typ",
            pdk="nangate45",
            cts_buffer="BUF_X4",
        ),
        lambda _name: pdk,
    )
    # routing-layers defaults to empty strings, which still substitute.

    pnr_cfg = _make_pnr_cfg(tmp_path)
    # Stub the synth-side resolution so no synth.yaml is needed.
    resolved_synth = MagicMock()
    resolved_synth.get_top.return_value = "demo_top"
    resolved_synth.get_name.return_value = "demo_synth"
    pnr_cfg.resolve_synth_cfg = MagicMock(return_value=resolved_synth)

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=pnr_cfg,
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )
    script_path = backend._write_script(platform, pnr_cfg.get_floorplan())
    text = Path(script_path).read_text()

    assert "set DESIGN          demo_top" in text
    assert "set SITE            FreePDK45_38x28_10R_NP_162NW_34O" in text
    assert "set CORE_UTIL_PCT   55.00" in text
    assert "set TIEHI_CELL_PORT LOGIC1_X1/Z" in text
    assert "set CTS_BUF         BUF_X4" in text
    assert "-sink_clustering_enable" in text
    assert "set PIN_LAYER_H     metal3" in text
    assert "set PIN_LAYER_V     metal2" in text
    assert "place_pins -hor_layers $PIN_LAYER_H -ver_layers $PIN_LAYER_V" in text
    # No leftover placeholders
    assert "{{" not in text
    assert "}}" not in text


def test_openroad_pnr_can_disable_cts_sink_clustering(tmp_path):
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    pdk = _make_pdk_cfg(tmp_path)
    platform = PnrPlatformConfig(
        PnrPlatformConfigFile(
            name="nangate45_typ",
            pdk="nangate45",
            cts_buffer="BUF_X4",
            cts_sink_clustering=False,
        ),
        lambda _name: pdk,
    )
    pnr_cfg = _make_pnr_cfg(tmp_path)
    resolved_synth = MagicMock()
    resolved_synth.get_top.return_value = "demo_top"
    resolved_synth.get_name.return_value = "demo_synth"
    pnr_cfg.resolve_synth_cfg = MagicMock(return_value=resolved_synth)
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=pnr_cfg,
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )

    text = Path(backend._write_script(platform, pnr_cfg.get_floorplan())).read_text()

    assert "-sink_clustering_enable" not in text
    assert "{{" not in text


def _render_flow(tmp_path, platform, suite_dir=None, **overrides):
    """The `pnr.tcl` this platform renders, as text."""
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    pnr_cfg = _make_pnr_cfg(tmp_path, **overrides)
    resolved_synth = MagicMock()
    resolved_synth.get_top.return_value = "demo_top"
    resolved_synth.get_name.return_value = "demo_synth"
    pnr_cfg.resolve_synth_cfg = MagicMock(return_value=resolved_synth)
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=pnr_cfg,
        suite_dir=str(suite_dir or tmp_path),
        root_cfg=MagicMock(),
    )
    return Path(backend._write_script(platform, pnr_cfg.get_floorplan())).read_text()


def test_pin_constraints_resolve_against_suite(tmp_path):
    from rtl_buddy.config.pnr import PnrConfigFile, PnrFloorplanFile

    cfg = PnrConfigFile(
        floorplan=PnrFloorplanFile(utilization=0.55),
        name="pins",
        desc="pins",
        synth="demo",
        synth_path="synth.yaml",
        platform="pdk",
        pin_constraints="pins/plan.tcl",
    ).initialise(str(tmp_path))
    assert cfg.pin_constraints == str(tmp_path / "pins/plan.tcl")


def test_pin_constraints_follow_floorplan_and_precede_placement(tmp_path):
    path = tmp_path / 'pins $[x] "test".tcl'
    path.write_text("# constraints\n")
    pdk = _make_pdk_cfg(tmp_path)
    platform = PnrPlatformConfig(
        PnrPlatformConfigFile(name="p", pdk="p"), lambda _: pdk
    )
    text = _render_flow(tmp_path, platform, pin_constraints=str(path))
    source = text.index('source "')
    assert text.index("make_tracks") < source < text.index("place_pins -hor_layers")
    assert r"\$\[x\] \"test\".tcl" in text


def test_pin_constraints_missing_file_fails(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    platform = PnrPlatformConfig(
        PnrPlatformConfigFile(name="p", pdk="p"), lambda _: pdk
    )
    with pytest.raises(RuntimeError, match="pin-constraints file does not exist"):
        _render_flow(tmp_path, platform, pin_constraints=str(tmp_path / "missing.tcl"))


def test_pnr_flow_is_unchanged_when_no_new_key_is_set(tmp_path):
    """A config that sets none of the newer keys renders the original flow: same placement
    line and CTS invocation, none of the conditional stages.
    """
    text = _render_flow(
        tmp_path, _platform(_make_pdk_cfg(tmp_path), cts_buffer="BUF_X4")
    )

    assert "global_placement -density 0.7 -pad_left 0 -pad_right 0\n" in text
    assert "set CTS_BUF         BUF_X4\n" in text
    assert (
        "clock_tree_synthesis \\\n"
        "    -buf_list $CTS_BUF \\\n"
        "    -sink_clustering_enable\n"
    ) in text
    assert 'read_sdc $SDC_FILE\n\nputs ">>> Initializing floorplan"' in text
    assert "pdngen" not in text
    assert "set_dont_use" not in text
    assert "{{" not in text


def test_pnr_flow_substitutes_placement_density_and_padding(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(density=0.55, padding=2))
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))

    assert "global_placement -density 0.55 -pad_left 2 -pad_right 2\n" in text


def test_pnr_flow_sets_no_macro_halo_variable(tmp_path):
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))

    assert "MACRO_HALO " not in text
    assert "set_macro_base_halo" not in text
    assert "-halo_width" not in text


def test_pnr_flow_placement_honours_the_platform_override(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(density=0.55, padding=2))
    platform = _platform(
        pdk, cts_buffer="BUF_X4", placement=PlacementFile(density=0.62)
    )
    text = _render_flow(tmp_path, platform)

    assert "global_placement -density 0.62 -pad_left 2 -pad_right 2\n" in text


def test_pnr_flow_emits_dont_use_before_any_optimisation(tmp_path):
    """`set_dont_use` lands before the first pass that may pick a cell (placement, repair,
    CTS).
    """
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1", "*_X32"])
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))

    assert "set_dont_use [list AND2_X1 *_X32]\n" in text
    dont_use_at = text.index("set_dont_use")
    for later in ("global_placement", "repair_design", "clock_tree_synthesis"):
        assert dont_use_at < text.index(later)


def test_pnr_flow_sources_the_pdn_snippet_and_runs_pdngen(tmp_path):
    """The flow sources the PDN snippet and calls `pdngen` after macro placement and before
    global placement.
    """
    pdk = _make_pdk_cfg(tmp_path, pdn_config="pdk/pdn.tcl")
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))

    assert f"source {tmp_path / 'pdk/pdn.tcl'}\npdngen\n" in text
    assert text.index("Macro placement") < text.index("source ")
    assert text.index("pdngen") < text.index("global_placement")
    assert text.index("pdngen") < text.index("global_route")


def test_pnr_flow_renders_a_cts_buffer_list(tmp_path):
    """Every entry reaches `-buf_list`, and CTS picks the root buffer from them."""
    platform = _platform(
        _make_pdk_cfg(tmp_path), cts_buffer=["BUF_X4", "BUF_X8", "BUF_X16"]
    )
    text = _render_flow(tmp_path, platform)

    assert "set CTS_BUF         {BUF_X4 BUF_X8 BUF_X16}\n" in text
    assert ("clock_tree_synthesis \\\n    -buf_list $CTS_BUF \\\n") in text
    assert "-root_buf" not in text


def test_pnr_flow_renders_a_one_entry_list_exactly_like_a_name(tmp_path):
    """`cts-buffer: [BUF_X4]` and `cts-buffer: BUF_X4` are one config."""
    pdk = _make_pdk_cfg(tmp_path)
    as_name = _render_flow(
        tmp_path, _platform(pdk, cts_buffer="BUF_X4"), suite_dir=tmp_path / "a"
    )
    as_list = _render_flow(
        tmp_path, _platform(pdk, cts_buffer=["BUF_X4"]), suite_dir=tmp_path / "a"
    )
    assert as_name == as_list


def test_pnr_run_rejects_a_missing_pdn_config_before_launching_openroad(
    tmp_path, monkeypatch
):
    """A named PDN snippet missing from disk is a setup failure, not a Tcl `source` error
    mid-run.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    launched = []
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", lambda *a, **kw: launched.append(a)
    )

    pdk = _make_pdk_cfg(tmp_path, pdn_config="pdk/nangate45/pdn.tcl")
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    events = _capture_pnr_events(monkeypatch)

    res = backend.run()

    assert isinstance(res, PnrFailResults)
    assert res.results["fail_stage"] == "setup"
    assert "pdn-config not found" in res.results["desc"]
    assert not launched
    assert not Path(backend._script_path()).exists()
    _one_event(events, "pnr.pdn_config_missing")


@pytest.mark.parametrize(
    "pin_layers",
    [
        PdkPinLayersFile(),
        PdkPinLayersFile(horizontal="metal3"),
        PdkPinLayersFile(vertical="metal2"),
    ],
)
def test_pnr_run_without_both_pin_layers_fails_setup(tmp_path, monkeypatch, pin_layers):
    """`place_pins` has no default layers, so a PDK without both fails before OpenROAD."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    launched = []
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", lambda *a, **kw: launched.append(a)
    )
    pdk = _make_pdk_cfg(tmp_path, pin_layers=pin_layers)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    events = _capture_pnr_events(monkeypatch)

    res = backend.run()

    assert isinstance(res, PnrFailResults)
    assert res.results["fail_stage"] == "setup"
    assert res.results["desc"] == (
        "PDK 'nangate45' needs pin-layers.horizontal and pin-layers.vertical: "
        "place_pins has no default layers"
    )
    assert not launched
    _one_event(events, "pnr.pin_layers_missing")


def test_pnr_flow_cuts_rows_around_macros_without_a_tapcell_tcl(tmp_path):
    """As ORFS's tap-cell step: `cut_rows` with its default halo after macro placement,
    before the power grid and pin placement; a `tapcell-tcl` replaces it.
    """
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))
    cut = text.index('\nputs ">>> Cut rows around macros"\ncut_rows\n')
    assert text.index('puts ">>> Macro placement"') < cut
    assert cut < text.index('puts ">>> IO pin placement"')
    assert text.count("cut_rows") == 1

    tap = tmp_path / "tap.tcl"
    tap.write_text("tapcell\n")
    hooked = _render_flow(
        tmp_path, _platform(_make_pdk_cfg(tmp_path, tapcell_tcl=str(tap)))
    )
    assert "cut_rows" not in hooked


def test_pnr_run_accepts_a_pdn_config_that_is_on_disk(tmp_path, monkeypatch):
    """With the snippet present, the run reaches OpenROAD."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    pdk = _make_pdk_cfg(tmp_path, pdn_config="pdk/nangate45/pdn.tcl")
    _touch(pdk.get_pdn_config())
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )

    launched = []

    def _fake_run(cmd, **_kwargs):
        launched.append(cmd)
        _kwargs["stdout"].write("")
        result = MagicMock()
        result.returncode = 0
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _fake_run)

    backend.run()

    assert launched


def test_pnr_pass_result_carries_metrics():
    r = PnrPassResults(
        name="demo/results",
        area_um2=3213.0,
        cell_count=1392,
        wns_setup_ps=4350.0,
        wns_hold_ps=80.0,
        tns_ps=0.0,
        drc_count=0,
    )
    assert r.is_pass()
    assert r.results["area_um2"] == 3213.0
    assert r.results["cell_count"] == 1392
    assert r.results["wns_setup_ps"] == 4350.0
    assert r.results["drc_count"] == 0


def test_pnr_skip_is_pass():
    r = PnrSkipResults(name="demo/results", desc="reglvl above filter")
    assert r.is_pass()
    assert r.results["result"] == "SKIP"


def test_pnr_fail_is_not_pass():
    r = PnrFailResults(name="demo/results", desc="OpenROAD exited with code 1")
    assert not r.is_pass()
    assert r.results["result"] == "FAIL"


def test_parse_version_token_handles_yyqn_and_semver():
    from rtl_buddy.tools.pnr_openroad import _parse_version_token

    assert _parse_version_token("26Q2-911-g731f") == (26, 2)
    assert _parse_version_token("v2.0-1234-gabcd") == (2, 0)
    assert _parse_version_token("25Q1") == (25, 1)
    # Comparison: 26Q2 ranks above 25Q1
    assert _parse_version_token("26Q2") > _parse_version_token("25Q1")
    assert _parse_version_token("nightly-build") is None


def test_version_below_min_skips_unparseable_version():
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    runner = object.__new__(OpenRoadPnr)
    assert not runner._version_below_min("HEAD-HASH-NOTFOUND")
    assert not runner._version_below_min("26Q2-911-g731f")
    assert runner._version_below_min("24Q3")


def test_resolve_klayout_exe_uses_path_first(monkeypatch):
    from rtl_buddy.tools import pnr_openroad

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")
    assert pnr_openroad._resolve_klayout_exe() == "/opt/klayout"


def test_resolve_klayout_exe_returns_none_when_missing(monkeypatch):
    from rtl_buddy.tools import pnr_openroad

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: None)
    assert pnr_openroad._resolve_klayout_exe() is None


def test_pnr_pass_result_carries_gds_and_png_paths():
    r = PnrPassResults(
        name="demo/results",
        area_um2=100.0,
        gds_path="/tmp/demo.gds",
        png_path="/tmp/demo.png",
    )
    assert r.results["gds_path"] == "/tmp/demo.gds"
    assert r.results["png_path"] == "/tmp/demo.png"


def test_openroad_pnr_png_implies_gds():
    """`--png` without `--gds` still triggers GDS stream-out."""
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    backend = OpenRoadPnr.__new__(OpenRoadPnr)
    # Mimic __init__ for just the gds-implication knob.
    OpenRoadPnr.__init__(
        backend,
        name="demo",
        pnr_cfg=MagicMock(get_name=MagicMock(return_value="demo")),
        suite_dir=str(__import__("tempfile").mkdtemp()),
        root_cfg=MagicMock(),
        emit_gds=False,
        emit_png=True,
    )
    assert backend.emit_gds is True
    assert backend.emit_png is True


def test_def2stream_preview_keeps_an_incomplete_gds_and_names_the_cells(
    tmp_path, monkeypatch
):
    """`preview` keeps a GDS that def2stream produced with empty macro placeholders
    (non-zero exit) and reports the cells with no layout, so `--png` can still render
    it.
    """
    import logging

    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_stream_pdk(tmp_path)
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )

    design = "demo_top"
    out_gds = Path(backend.artefact_dir) / f"{design}.gds"
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, design, missing=["sram_32x64"]),
    )
    events = _capture_pnr_events(monkeypatch)

    export = backend._run_def2stream(platform, design)

    assert export.status == "incomplete"
    assert export.gds_path == str(out_gds), (
        "preview keeps a non-empty GDS even on non-zero exit"
    )
    assert out_gds.exists() and out_gds.stat().st_size > 0
    assert export.missing_cells == ["sram_32x64"]
    assert "sram_32x64" in export.desc

    level, fields = _one_event(events, "pnr.gds_incomplete")
    assert level == logging.WARNING, "preview reports, it does not fail"
    assert fields["cells"] == ["sram_32x64"]
    assert fields["count"] == 1


def test_def2stream_treats_empty_gds_as_failure(tmp_path, monkeypatch):
    """If KLayout fails before producing any GDS bytes, the export fails and the PNG render
    is skipped.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_stream_pdk(tmp_path)
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )

    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        # No GDS and no report written, exit non-zero.
        _fake_klayout(backend, "demo_top", gds=None, report=False, returncode=1),
    )

    export = backend._run_def2stream(platform, "demo_top")
    assert export.status == "failed"
    assert export.gds_path is None


def test_def2stream_ignores_a_previous_runs_gds(tmp_path, monkeypatch):
    """A failed stream-out does not return a GDS left by an earlier run."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_stream_pdk(tmp_path)
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )

    stale_gds = Path(backend.artefact_dir) / "demo_top.gds"
    stale_gds.write_bytes(_GDS_BYTES)

    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        # KLayout dies before writing anything.
        _fake_klayout(backend, "demo_top", gds=None, report=False, returncode=1),
    )

    export = backend._run_def2stream(platform, "demo_top")
    assert export.status == "failed"
    assert export.gds_path is None
    assert not stale_gds.exists()


def test_pdk_cell_gds_accepts_a_single_path(tmp_path):
    """`pdk cell-gds` accepts a single path as well as a list."""
    pdk = _make_pdk_cfg(tmp_path, cell_gds="pdk/gds/cells.gds")
    assert pdk.get_cell_gds() == str(tmp_path / "pdk" / "gds" / "cells.gds")
    assert pdk.get_cell_gds_paths() == [str(tmp_path / "pdk" / "gds" / "cells.gds")]


def test_pdk_cell_gds_unset_is_empty(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_cell_gds() == ""
    assert pdk.get_cell_gds_paths() == []


def test_pdk_cell_gds_accepts_a_list_resolved_entry_by_entry(tmp_path):
    pdk = _make_pdk_cfg(
        tmp_path,
        cell_gds=["pdk/gds/cells.gds", "../shared/sram.gds"],
    )
    assert pdk.get_cell_gds_paths() == [
        str(tmp_path / "pdk" / "gds" / "cells.gds"),
        str(tmp_path.parent / "shared" / "sram.gds"),
    ]
    # The single-valued getter returns the first entry.
    assert pdk.get_cell_gds() == str(tmp_path / "pdk" / "gds" / "cells.gds")


def test_pdk_macro_lef_accepts_one_path_or_a_list(tmp_path):
    from serde.yaml import from_yaml

    root = str(tmp_path / "root_config.yaml")
    one = from_yaml(PdkConfigFile, "name: asap7\nmacro-lef: lef/r.lef\n")
    many = from_yaml(PdkConfigFile, "name: asap7\nmacro-lef: [lef/r.lef, lef/l.lef]\n")
    unset = from_yaml(PdkConfigFile, "name: asap7\n")
    assert PdkConfig(one, root).get_macro_lef_paths() == [str(tmp_path / "lef/r.lef")]
    assert PdkConfig(many, root).get_macro_lef_paths() == [
        str(tmp_path / "lef/r.lef"),
        str(tmp_path / "lef/l.lef"),
    ]
    assert PdkConfig(unset, root).get_macro_lef_paths() == []


def test_every_macro_lef_is_read_in_order_and_is_an_input(tmp_path):
    lefs = ["pdk/lef/cells_R.lef", "pdk/lef/cells_L.lef"]
    pdk = _make_pdk_cfg(tmp_path, macro_lef=lefs)
    _touch(pdk.get_tech_lef(), *pdk.get_macro_lef_paths())
    platform = _platform(pdk, cts_buffer="BUF_X4")
    r_lef, l_lef = (str(tmp_path / p) for p in lefs)

    text = _render_flow(tmp_path, platform)
    assert f"set MACRO_LEF       {r_lef}\n" in text
    reads = [line for line in text.splitlines() if line.startswith("read_lef")]
    assert reads[:3] == [
        "read_lef     $TECH_LEF",
        "read_lef     $MACRO_LEF",
        f"read_lef     {l_lef}",
    ]

    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    pnr_cfg = _make_pnr_cfg(tmp_path)
    pnr_cfg.resolve_synth_cfg = MagicMock(
        return_value=MagicMock(get_top=lambda: "t", get_name=lambda: "s")
    )
    backend = OpenRoadPnr("demo/openroad", pnr_cfg, str(tmp_path), MagicMock())
    expected = [pdk.get_tech_lef(), r_lef, l_lef]
    assert backend.abstract_inputs(platform)["lef"] == expected
    assert [
        entry["path"] for entry in backend._checkpoint_inputs(platform, None)["lef"]
    ] == expected
    assert backend.gather_def2stream_inputs(platform).lef == expected


def test_pdk_cell_gds_path_with_spaces_is_one_path(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, cell_gds=["pdk/gds lib/std cells.gds"])
    assert pdk.get_cell_gds_paths() == [
        str(tmp_path / "pdk" / "gds lib" / "std cells.gds")
    ]


def test_pdk_cell_gds_from_yaml(tmp_path):
    """Both spellings survive deserialization, not just the ctor."""
    from serde.yaml import from_yaml

    one = from_yaml(PdkConfigFile, "name: sky130hd\ncell-gds: pdk/cells.gds\n")
    many = from_yaml(
        PdkConfigFile,
        "name: sky130hd\ncell-gds: [pdk/cells.gds, pdk/sram.gds]\n",
    )
    root = str(tmp_path / "root_config.yaml")
    assert PdkConfig(one, root).get_cell_gds_paths() == [
        str(tmp_path / "pdk/cells.gds")
    ]
    assert PdkConfig(many, root).get_cell_gds_paths() == [
        str(tmp_path / "pdk/cells.gds"),
        str(tmp_path / "pdk/sram.gds"),
    ]


def test_pnr_run_gds_paths_resolve_against_the_pnr_yaml(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        dedent("""\
            rtl-buddy-filetype: pnr_config
            runs:
              - name: "demo_pnr"
                desc: "Demo run"
                synth: "demo_synth"
                synth-path: "../synth/synth.yaml"
                floorplan: {utilization: 0.55}
                platform: "nangate45_typ"
                lef-paths: ["../../pdk/sram/sram.lef"]
                gds-paths: ["../../pdk/sram/sram.gds", "macros/an odd name.gds"]
        """)
    )
    run = PnrSuiteConfig(str(pnr_yaml)).get_runs("demo_pnr")[0]
    root = tmp_path.parent.parent
    assert run.get_lef_paths() == [str(root / "pdk" / "sram" / "sram.lef")]
    assert run.get_gds_paths() == [
        str(root / "pdk" / "sram" / "sram.gds"),
        str(tmp_path / "macros" / "an odd name.gds"),
    ]


def test_pnr_run_without_gds_paths_has_none(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(_PNR_YAML)
    assert PnrSuiteConfig(str(pnr_yaml)).get_runs("demo_pnr")[0].get_gds_paths() == []


def test_def2stream_inputs_are_ordered_and_deduplicated(tmp_path):
    """Standard cells then macros; tech LEF, PDK macro LEF, then run LEFs.

    A macro named by both the PDK and the run is one input, since handing it twice
    re-registers every master in it.
    """
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    pdk = _make_stream_pdk(tmp_path, cell_gds=["pdk/gds/cells.gds", "pdk/gds/fill.gds"])
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk

    sram_lef = str(tmp_path / "pdk" / "sram" / "sram.lef")
    sram_gds = str(tmp_path / "pdk" / "sram" / "sram.gds")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(
            tmp_path,
            # The PDK's macro LEF repeated on purpose, and one of its GDS.
            lef_paths=[sram_lef, pdk.get_macro_lef_paths()[0]],
            gds_paths=[sram_gds, str(tmp_path / "pdk" / "gds" / "fill.gds")],
        ),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )
    _touch(sram_lef, sram_gds)

    inputs = backend.gather_def2stream_inputs(platform)
    assert inputs.tech == pdk.get_klayout_tech()
    assert inputs.gds == [
        str(tmp_path / "pdk" / "gds" / "cells.gds"),
        str(tmp_path / "pdk" / "gds" / "fill.gds"),
        sram_gds,
    ]
    assert inputs.lef == [
        pdk.get_tech_lef(),
        pdk.get_macro_lef_paths()[0],
        sram_lef,
    ]
    assert inputs.missing == []


def test_def2stream_reports_every_missing_input_and_skips_klayout(
    tmp_path, monkeypatch, caplog
):
    """A configured input missing from disk stops the export up front, before KLayout
    streams a GDS with empty masters.
    """
    import logging

    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_stream_pdk(tmp_path)
    Path(pdk.get_cell_gds()).unlink()
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk

    missing_lef = str(tmp_path / "pdk" / "sram" / "sram.lef")
    missing_gds = str(tmp_path / "pdk" / "sram" / "sram.gds")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(
            tmp_path, lef_paths=[missing_lef], gds_paths=[missing_gds]
        ),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )

    def _must_not_run(cmd, **_kwargs):
        raise AssertionError(f"KLayout was launched with a missing input: {cmd}")

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _must_not_run)

    with caplog.at_level(logging.ERROR):
        assert backend._run_def2stream(platform, "demo_top").status == "failed"

    record = next(
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "pnr.gds_missing_inputs"
    )
    assert record.levelno == logging.ERROR
    assert record.rtl_fields["missing"] == [
        pdk.get_cell_gds(),
        missing_gds,
        missing_lef,
    ]
    assert record.rtl_fields["count"] == 3


def test_def2stream_hands_klayout_a_json_manifest_that_survives_spaces(
    tmp_path, monkeypatch
):
    """Paths reach the helper as a list in a JSON manifest, so spaces survive."""
    from rtl_buddy.pnr.klayout.def2stream import load_inputs
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_stream_pdk(tmp_path, cell_gds=["pdk/gds lib/std cells.gds"])
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk

    sram_lef = str(tmp_path / "macro dir" / "sram macro.lef")
    sram_gds = str(tmp_path / "macro dir" / "sram macro.gds")
    _touch(sram_lef, sram_gds)
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path, lef_paths=[sram_lef], gds_paths=[sram_gds]),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )

    out_gds = Path(backend.artefact_dir) / "demo_top.gds"
    seen = {}
    streamout = _fake_klayout(backend, "demo_top")

    def _fake_run(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        return streamout(cmd, **kwargs)

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _fake_run)

    assert backend._run_def2stream(platform, "demo_top").gds_path == str(out_gds)

    manifest = next(
        arg.split("=", 1)[1] for arg in seen["cmd"] if arg.startswith("inputs_json=")
    )
    assert not any(arg.startswith("in_files=") for arg in seen["cmd"])
    inputs = load_inputs(manifest)
    assert inputs["gds"] == [
        str(tmp_path / "pdk" / "gds lib" / "std cells.gds"),
        sram_gds,
    ]
    assert inputs["lef"] == [pdk.get_tech_lef(), pdk.get_macro_lef_paths()[0], sram_lef]


def test_merge_lef_files_appends_after_the_technologys_own(tmp_path):
    """The `.lyt`'s LEF list is kept and its entries are not re-added.

    A relative entry resolves against the `.lyt`'s directory.
    """
    from rtl_buddy.pnr.klayout.def2stream import merge_lef_files

    tech_file = str(tmp_path / "pdk" / "tech.lyt")
    _touch(tech_file, str(tmp_path / "pdk" / "lef" / "tech.lef"))

    merged = merge_lef_files(
        ["lef/tech.lef"],
        [
            str(tmp_path / "pdk" / "lef" / "tech.lef"),
            str(tmp_path / "macro dir" / "sram macro.lef"),
        ],
        tech_file,
    )
    assert merged == [
        "lef/tech.lef",
        str(tmp_path / "macro dir" / "sram macro.lef"),
    ]


def test_merge_gds_reads_every_input_and_extends_the_lef_list(tmp_path):
    """The helper takes a GDS list and hands the extra LEFs to the reader."""
    from rtl_buddy.pnr.klayout import def2stream

    read: list[str] = []

    class _FakeCell:
        def __init__(self, name):
            self.name = name

        def cell_index(self):
            return 0

        def clear(self):
            pass

        def is_empty(self):
            return False

        def parent_cells(self):
            return 0

        def copy_tree(self, _other):
            pass

    class _FakeLayout:
        dbu = 0.001

        def __init__(self):
            self.written = None

        def each_cell(self):
            return iter([_FakeCell("demo_top")])

        def read(self, path, _options=None):
            read.append(path)

        def cell(self, _name):
            return _FakeCell("demo_top")

        def create_cell(self, name):
            return _FakeCell(name)

        def top_cells(self):
            return [_FakeCell("demo_top")]

        def write(self, path):
            self.written = path

    lefdef = MagicMock()
    lefdef.lef_files = ["lef/tech.lef"]
    options = MagicMock()
    options.lefdef_config = lefdef
    tech = MagicMock()
    tech.load_layout_options = options
    pya_mod = MagicMock()
    pya_mod.Technology.return_value = tech
    pya_mod.Layout.side_effect = [_FakeLayout(), _FakeLayout()]

    tech_file = str(tmp_path / "pdk" / "tech.lyt")
    errors = def2stream.merge_gds(
        pya_mod=pya_mod,
        tech_file=tech_file,
        layer_map="",
        in_def=str(tmp_path / "demo top.def"),
        design_name="demo_top",
        in_files=[str(tmp_path / "std cells.gds"), str(tmp_path / "sram macro.gds")],
        seal_file="",
        out_file=str(tmp_path / "demo_top.gds"),
        lef_files=[str(tmp_path / "sram macro.lef")],
    )
    assert errors == 0
    assert read == [
        str(tmp_path / "demo top.def"),
        str(tmp_path / "std cells.gds"),
        str(tmp_path / "sram macro.gds"),
    ]
    assert lefdef.lef_files == [
        "lef/tech.lef",
        str(tmp_path / "sram macro.lef"),
    ]


def test_classify_empty_cells_splits_the_intentional_from_the_missing():
    """`gds-allow-empty` takes names or globs; the legacy regex still counts.

    A cell the run declared abstract is intentionally empty. Every other empty cell is a
    missing GDS and makes the export incomplete.
    """
    from rtl_buddy.pnr.klayout.def2stream import classify_empty_cells

    allowed, missing = classify_empty_cells(
        ["fakeram45_64x32", "fakeram45_256x8", "sram_32x64", "SRAM_32x64"],
        ["fakeram45_*", "sram_32x64"],
    )
    assert allowed == ["fakeram45_64x32", "fakeram45_256x8", "sram_32x64"]
    # Matched case-sensitively: GDS cell names are.
    assert missing == ["SRAM_32x64"]

    allowed, missing = classify_empty_cells(
        ["fakeram45_64x32", "sram_32x64"], (), "fakeram45_.*"
    )
    assert (allowed, missing) == (["fakeram45_64x32"], ["sram_32x64"])


def _fake_pya_for(empty_cells, design_name="demo_top"):
    """A `pya` stand-in whose final layout holds `empty_cells` as empty."""

    class _FakeCell:
        def __init__(self, name, empty=False):
            self.name = name
            self._empty = empty

        def cell_index(self):
            return 0

        def clear(self):
            pass

        def is_empty(self):
            return self._empty

        def parent_cells(self):
            return 1

        def copy_tree(self, _other):
            pass

    class _FakeLayout:
        dbu = 0.001

        def __init__(self):
            self.written = None

        def each_cell(self):
            return iter(
                [_FakeCell(design_name)]
                + [_FakeCell(name, empty=True) for name in empty_cells]
            )

        def read(self, _path, _options=None):
            pass

        def cell(self, name):
            return _FakeCell(name)

        def create_cell(self, name):
            return _FakeCell(name)

        def top_cells(self):
            return [_FakeCell(design_name)]

        def write(self, path):
            self.written = path

    lefdef = MagicMock()
    lefdef.lef_files = []
    options = MagicMock()
    options.lefdef_config = lefdef
    tech = MagicMock()
    tech.load_layout_options = options
    pya_mod = MagicMock()
    pya_mod.Technology.return_value = tech
    pya_mod.Layout.side_effect = [_FakeLayout(), _FakeLayout()]
    return pya_mod


def test_merge_gds_reports_missing_and_allowed_empty_cells(tmp_path):
    """The helper writes its verdict as a JSON report."""
    from rtl_buddy.pnr.klayout import def2stream

    report_file = tmp_path / "def2stream.report.json"
    errors = def2stream.merge_gds(
        pya_mod=_fake_pya_for(["fakeram45_64x32", "sram_32x64"]),
        tech_file=str(tmp_path / "tech.lyt"),
        layer_map="",
        in_def=str(tmp_path / "demo_top.def"),
        design_name="demo_top",
        in_files=[],
        seal_file="",
        out_file=str(tmp_path / "demo_top.gds"),
        allow_empty_patterns=["fakeram45_*"],
        report_file=str(report_file),
    )

    # One error for the cell with no layout; the declared one is not an error.
    assert errors == 1
    report = json.loads(report_file.read_text())
    assert report["schema"] == def2stream.REPORT_SCHEMA
    assert report["complete"] is False
    assert report["missing_cells"] == ["sram_32x64"]
    assert report["allowed_empty_cells"] == ["fakeram45_64x32"]
    assert report["other_errors"] == 0
    assert report["errors"] == 1


def test_merge_gds_reports_a_complete_export(tmp_path):
    from rtl_buddy.pnr.klayout import def2stream

    report_file = tmp_path / "def2stream.report.json"
    errors = def2stream.merge_gds(
        pya_mod=_fake_pya_for([]),
        tech_file=str(tmp_path / "tech.lyt"),
        layer_map="",
        in_def=str(tmp_path / "demo_top.def"),
        design_name="demo_top",
        in_files=[],
        seal_file="",
        out_file=str(tmp_path / "demo_top.gds"),
        report_file=str(report_file),
    )

    assert errors == 0
    report = json.loads(report_file.read_text())
    assert report["complete"] is True
    assert report["missing_cells"] == []


def _stream_backend(tmp_path, monkeypatch, *, run_overrides=None, **backend_kwargs):
    """An `OpenRoadPnr` whose stream-out inputs are all on disk."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")
    pdk = _make_stream_pdk(tmp_path, klayout_props="pdk/klayout/props.lyp")
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path, **(run_overrides or {})),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
        **backend_kwargs,
    )
    return backend, platform


def test_export_of_a_complete_gds_is_unqualified(tmp_path, monkeypatch):
    """A GDS with layout for every cell is unqualified in either mode."""
    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(tmp_path, monkeypatch)
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", _fake_klayout(backend, "demo_top")
    )

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "complete"
    assert export.delivered is True
    assert export.desc == ""
    assert export.missing_cells == []
    assert export.result_fields()["gds_status"] == "complete"


def test_export_reports_an_allow_listed_macro_as_intentionally_empty(
    tmp_path, monkeypatch
):
    """A macro the run declares abstract is complete-as-intended.

    The declaration travels in the input manifest, not in an environment variable.
    """
    from rtl_buddy.pnr.klayout.def2stream import load_inputs
    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(
        tmp_path, monkeypatch, run_overrides={"gds_allow_empty": ["fakeram45_*"]}
    )
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", allowed_empty=["fakeram45_64x32"]),
    )

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "complete"
    assert export.delivered is True
    assert export.allowed_empty_cells == ["fakeram45_64x32"]
    fields = export.result_fields()
    assert fields["gds_allowed_empty_cells"] == ["fakeram45_64x32"]
    assert fields["gds_missing_cell_count"] is None

    manifest = load_inputs(os.path.join(backend.artefact_dir, "def2stream.inputs.json"))
    assert manifest["allow_empty"] == ["fakeram45_*"]
    assert manifest["report"] == os.path.join(
        backend.artefact_dir, "def2stream.report.json"
    )


def test_strict_export_of_a_missing_macro_publishes_nothing(tmp_path, monkeypatch):
    """A strict export of a missing macro fails and publishes nothing."""
    import logging

    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(
        tmp_path, monkeypatch, run_overrides={"gds_mode": "strict"}, emit_png=True
    )
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", missing=["sram_32x64"]),
    )
    events = _capture_pnr_events(monkeypatch)

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "incomplete"
    assert export.delivered is False
    assert export.missing_cells == ["sram_32x64"]
    assert export.gds_path is None and export.png_path is None
    artefacts = Path(backend.artefact_dir)
    assert not (artefacts / "demo_top.gds").exists()
    assert not (artefacts / "demo_top.png").exists()
    assert not (artefacts / "def2stream.report.json").exists()

    level, fields = _one_event(events, "pnr.gds_incomplete")
    assert level == logging.ERROR
    assert fields["cells"] == ["sram_32x64"]
    assert _one_event(events, "pnr.gds_export_rejected")[1]["missing"] == ["sram_32x64"]


def test_strict_export_fails_when_klayout_is_missing(tmp_path, monkeypatch):
    import logging

    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(
        tmp_path, monkeypatch, run_overrides={"gds_mode": "strict"}
    )
    monkeypatch.setattr(pnr_openroad, "_resolve_klayout_exe", lambda: None)
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        lambda *a, **kw: pytest.fail("KLayout was launched without an executable"),
    )
    events = _capture_pnr_events(monkeypatch)

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert "KLayout not found" in export.desc
    assert _one_event(events, "pnr.no_klayout")[0] == logging.ERROR


def test_preview_export_without_klayout_only_warns(tmp_path, monkeypatch):
    """KLayout stays optional: preview reports its absence and moves on."""
    import logging

    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(tmp_path, monkeypatch)
    monkeypatch.setattr(pnr_openroad, "_resolve_klayout_exe", lambda: None)
    events = _capture_pnr_events(monkeypatch)

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert _one_event(events, "pnr.no_klayout")[0] == logging.WARNING


def test_strict_export_fails_without_a_klayout_technology(tmp_path, monkeypatch):
    import logging

    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)  # no klayout-tech
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path, gds_mode="strict"),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )
    events = _capture_pnr_events(monkeypatch)

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert "klayout-tech" in export.desc
    assert _one_event(events, "pnr.gds_no_klayout_tech")[0] == logging.ERROR


def test_export_fails_when_the_render_fails(tmp_path, monkeypatch):
    """A complete GDS whose PNG never rendered fails: strict publishes neither, preview
    keeps the GDS and says so.
    """
    from rtl_buddy.tools import pnr_openroad

    for mode, keeps_gds in (("preview", True), ("strict", False)):
        backend, platform = _stream_backend(
            tmp_path / mode,
            monkeypatch,
            run_overrides={"gds_mode": mode},
            emit_png=True,
        )
        streamout = _fake_klayout(backend, "demo_top")
        calls = {"n": 0}

        def _run(cmd, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return streamout(cmd, **kwargs)
            # The render leaves a half-written PNG and fails.
            Path(backend.artefact_dir, "demo_top.png").write_bytes(b"\x89PNG")
            result = MagicMock()
            result.returncode = 1
            result.stderr = ""
            result.stdout = result.stderr = ""
            return result

        monkeypatch.setattr(pnr_openroad.subprocess, "run", _run)

        export = backend.export_layout(platform, "demo_top")

        assert export.status == "complete"
        assert export.delivered is False, mode
        assert "PNG render failed" in export.desc
        assert export.png_path is None
        assert not Path(backend.artefact_dir, "demo_top.png").exists()
        assert (export.gds_path is not None) is keeps_gds, mode


@pytest.mark.parametrize(
    "report",
    [False, "{not json", json.dumps({"schema": 99, "missing_cells": []})],
    ids=["absent", "corrupt", "wrong-schema"],
)
def test_export_fails_when_the_report_says_nothing(tmp_path, monkeypatch, report):
    """An unreadable report fails the export in either mode, since nothing vouches for the
    layout.
    """
    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(tmp_path, monkeypatch)
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", report=report, returncode=0),
    )

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert export.gds_path is None
    assert not Path(backend.artefact_dir, "demo_top.gds").exists()


def test_export_ignores_a_previous_runs_report(tmp_path, monkeypatch):
    """A previous run's report is ignored."""
    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(tmp_path, monkeypatch)
    stale = Path(backend.artefact_dir) / "def2stream.report.json"
    stale.write_text(
        json.dumps({"schema": 1, "complete": True, "missing_cells": [], "errors": 0})
    )
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", report=False, returncode=0),
    )

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert not stale.exists()


def test_export_fails_on_errors_the_missing_cells_do_not_account_for(
    tmp_path, monkeypatch
):
    """Preview covers cells without layout only; an orphan cell fails the export in both
    modes.
    """
    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(tmp_path, monkeypatch)
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", orphans=["orphan_buf"]),
    )

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert "beyond missing cells" in export.desc
    assert not Path(backend.artefact_dir, "demo_top.gds").exists()


def test_export_fails_when_klayout_dies_after_streaming(tmp_path, monkeypatch):
    """An exit code the report does not explain is not a preview."""
    from rtl_buddy.tools import pnr_openroad

    backend, platform = _stream_backend(tmp_path, monkeypatch)
    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", returncode=139),
    )

    export = backend.export_layout(platform, "demo_top")

    assert export.status == "failed"
    assert "139" in export.desc


def test_cli_gds_mode_overrides_the_run_config(tmp_path):
    """`--gds-mode` decides for the invocation; the run key is the default."""
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    def _backend(**kwargs):
        return OpenRoadPnr(
            name="demo/openroad",
            pnr_cfg=_make_pnr_cfg(tmp_path, **kwargs.pop("run", {})),
            suite_dir=str(tmp_path),
            root_cfg=MagicMock(),
            **kwargs,
        )

    assert _backend().gds_mode == "preview"
    assert _backend(run={"gds_mode": "strict"}).gds_mode == "strict"
    assert _backend(gds_mode="strict").gds_mode == "strict"
    assert _backend(run={"gds_mode": "strict"}, gds_mode="preview").gds_mode == (
        "preview"
    )


_PNR_GDS_MODE_YAML = dedent("""\
    rtl-buddy-filetype: pnr_config

    runs:
      - name: "gds_default"
        desc: "no gds-mode"
        tool: "openroad"
        synth: "demo_synth"
        synth-path: "../synth/synth.yaml"
        floorplan: {utilization: 0.55}
        platform: "nangate45_typ"
      - name: "gds_strict"
        desc: "signoff stream-out"
        tool: "openroad"
        synth: "demo_synth"
        synth-path: "../synth/synth.yaml"
        floorplan: {utilization: 0.55}
        platform: "nangate45_typ"
        gds-mode: strict
        gds-allow-empty:
          - "fakeram45_*"
""")


def test_pnr_suite_loads_gds_mode_and_allow_empty(tmp_path):
    from rtl_buddy.config.pnr import GdsMode

    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(_PNR_GDS_MODE_YAML)
    suite = PnrSuiteConfig(path=str(pnr_yaml))

    default = suite.get_runs("gds_default")[0]
    assert default.get_gds_mode() == GdsMode.PREVIEW
    assert default.get_gds_allow_empty() == []

    strict = suite.get_runs("gds_strict")[0]
    assert strict.get_gds_mode() == GdsMode.STRICT
    assert strict.get_gds_allow_empty() == ["fakeram45_*"]


def test_pnr_suite_rejects_an_unknown_gds_mode(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        _PNR_GDS_MODE_YAML.replace("gds-mode: strict", "gds-mode: signoff")
    )
    with pytest.raises(FatalRtlBuddyError, match="gds-mode"):
        PnrSuiteConfig(path=str(pnr_yaml))


def _run_backend_with_export(tmp_path, monkeypatch, *, mode, missing=()):
    """A full `run()` over a clean OpenROAD and a fake KLayout stream-out."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "_resolve_klayout_exe", lambda: "/opt/klayout")

    # With a layer RC, so the export is the only thing that can qualify the pass.
    pdk = _make_stream_pdk(
        tmp_path, klayout_props="pdk/klayout/props.lyp", layer_rc_tcl="pdk/rc.tcl"
    )
    _touch(pdk.get_layer_rc_tcl())
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path, gds_mode=mode),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
        emit_gds=True,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    artefacts = Path(backend.artefact_dir)
    streamout = _fake_klayout(backend, "demo_top", missing=missing)

    def _run(cmd, **kwargs):
        if hasattr(kwargs.get("stdout"), "write"):
            kwargs["stdout"].write(
                "Design area 123.45 um^2 1% utilization\n"
                "Number of instances:          42\n" + _FLOW_DONE
            )
            (artefacts / "demo_top.routed.odb").write_bytes(b"\x00odb\x00")
            (artefacts / "demo_top.def").write_text("DESIGN demo_top ;\n")
            result = MagicMock()
            result.returncode = 0
            result.stderr = ""
            return result
        return streamout(cmd, **kwargs)

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _run)
    return backend, artefacts


def test_strict_export_failure_fails_the_run_but_keeps_the_routed_database(
    tmp_path, monkeypatch
):
    """A strict export failure fails the run and names the cells, but keeps the routed
    database.

    The stage is named so an `xfail:` marker on timing cannot excuse it.
    """
    backend, artefacts = _run_backend_with_export(
        tmp_path, monkeypatch, mode="strict", missing=["sram_32x64"]
    )

    res = backend.run()

    assert res.results["result"] == "FAIL"
    assert res.results["fail_stage"] == "export"
    assert "sram_32x64" in res.results["desc"]
    assert res.results["gds_status"] == "incomplete"
    assert res.results["gds_missing_cells"] == ["sram_32x64"]
    assert res.results["gds_missing_cell_count"] == 1
    assert res.results["gds_mode"] == "strict"
    # The measurements P&R made are still reported beside the failure.
    assert res.results["area_um2"] == 123.45
    assert res.results["cell_count"] == 42
    # No layout published; the routed database stays for `rb power`.
    assert not (artefacts / "demo_top.gds").exists()
    assert not (artefacts / "def2stream.report.json").exists()
    assert (artefacts / "demo_top.routed.odb").exists()


def test_preview_export_qualifies_an_otherwise_passing_run(tmp_path, monkeypatch):
    """Preview keeps the incomplete layout, and every place the result is read, including
    the `desc` a table shows, says so.
    """
    backend, artefacts = _run_backend_with_export(
        tmp_path, monkeypatch, mode="preview", missing=["sram_32x64"]
    )

    res = backend.run()

    assert res.results["result"] == "PASS"
    assert res.is_pass()
    assert res.results["desc"].startswith("P&R passed; GDS incomplete")
    assert "sram_32x64" in res.results["desc"]
    assert res.results["gds_status"] == "incomplete"
    assert res.results["gds_missing_cells"] == ["sram_32x64"]
    assert res.results["gds_path"] == str(artefacts / "demo_top.gds")
    assert (artefacts / "demo_top.gds").exists()


def test_complete_export_leaves_the_pass_unqualified(tmp_path, monkeypatch):
    backend, artefacts = _run_backend_with_export(tmp_path, monkeypatch, mode="strict")

    res = backend.run()

    assert res.results["result"] == "PASS"
    assert res.results["desc"] == "P&R passed"
    assert res.results["gds_status"] == "complete"
    assert "gds_missing_cells" not in res.results
    assert (artefacts / "demo_top.gds").exists()


def test_pnr_result_row_carries_the_export_status():
    """The machine output names the cells, not just a count."""
    from rtl_buddy.rtl_buddy import RtlBuddy

    results = PnrPassResults(
        name="demo/results",
        desc="P&R passed; GDS incomplete: no layout for 1 cell (sram_32x64)",
        area_um2=123.45,
        fields={
            "gds_path": "/a/demo_top.gds",
            "gds_mode": "preview",
            "gds_status": "incomplete",
            "gds_missing_cells": ["sram_32x64"],
            "gds_missing_cell_count": 1,
            "gds_allowed_empty_cells": [],
        },
    )
    row = RtlBuddy._pnr_result_row(None, {"pnr_name": "demo", "results": results})

    assert row["gds_status"] == "incomplete"
    assert row["gds_missing_cells"] == ["sram_32x64"]
    assert row["gds_missing_cell_count"] == 1
    assert row["gds_path"] == "/a/demo_top.gds"
    # An empty list is omitted rather than carried as a field.
    assert "gds_allowed_empty_cells" not in row
    assert "sram_32x64" in row["desc"]


def test_pnr_outputs_column_qualifies_an_incomplete_export():
    """The Outputs column of the human table qualifies an incomplete export."""
    from rtl_buddy.rtl_buddy import _pnr_outputs_cell

    complete = {"gds_path": "a.gds", "png_path": "a.png", "gds_status": "complete"}
    assert _pnr_outputs_cell(complete) == "gds+png"
    assert (
        _pnr_outputs_cell(
            {**complete, "gds_status": "incomplete", "gds_missing_cell_count": 2}
        )
        == "gds+png (incomplete: 2 missing)"
    )
    assert (
        _pnr_outputs_cell({**complete, "gds_allowed_empty_cells": ["fakeram45_64x32"]})
        == "gds+png (1 empty by design)"
    )
    assert _pnr_outputs_cell({"gds_status": "failed"}) == "export failed"
    # A strict run publishes nothing, so the note stands on its own.
    assert (
        _pnr_outputs_cell({"gds_status": "incomplete", "gds_missing_cell_count": 3})
        == "incomplete: 3 missing"
    )


_PNR_XFAIL_YAML = dedent("""\
    rtl-buddy-filetype: pnr_config

    runs:
      - name: "pnr_xfail"
        desc: "expected-fail pnr, non-strict"
        tool: "openroad"
        synth: "demo_synth"
        synth-path: "../synth/synth.yaml"
        floorplan: {utilization: 0.55}
        platform: "nangate45_typ"
        xfail: true
      - name: "pnr_xfail_strict"
        desc: "expected-fail pnr, strict"
        tool: "openroad"
        synth: "demo_synth"
        synth-path: "../synth/synth.yaml"
        floorplan: {utilization: 0.55}
        platform: "nangate45_typ"
        xfail_strict: true
      - name: "pnr_normal"
        desc: "normal"
        tool: "openroad"
        synth: "demo_synth"
        synth-path: "../synth/synth.yaml"
        floorplan: {utilization: 0.55}
        platform: "nangate45_typ"
""")


def test_pnr_suite_loads_xfail_flags(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(_PNR_XFAIL_YAML)
    suite = PnrSuiteConfig(str(pnr_yaml))
    assert suite.get_runs("pnr_xfail")[0].is_xfail() is True
    assert suite.get_runs("pnr_xfail")[0].get_xfail_strict() is False
    assert suite.get_runs("pnr_xfail_strict")[0].is_xfail() is True
    assert suite.get_runs("pnr_xfail_strict")[0].get_xfail_strict() is True
    assert suite.get_runs("pnr_normal")[0].is_xfail() is False


def test_pnr_clear_list_covers_every_non_log_template_output():
    """`run_output_paths` and `flow.tcl.template` stay in step: every non-log file the
    template writes under `$OUT_DIR` is cleared before a run.
    """
    import re
    from importlib.resources import files
    from rtl_buddy.tools import pnr_openroad

    template = files("rtl_buddy.pnr").joinpath("flow.tcl.template").read_text()
    written = set(re.findall(r"\$OUT_DIR/(\S+)", template))
    # Logs are exempt: each is worth keeping when the tool dies early.
    written = {name for name in written if not name.endswith(".log")}
    assert written, "no $OUT_DIR write targets found; did the template move?"

    # The congestion report is cleared up front only; a failed route keeps it.
    fixed = set(pnr_openroad._FIXED_OUTPUT_NAMES) | {
        pnr_openroad._CONGESTION_REPORT_NAME
    }
    suffixes = pnr_openroad._MANAGED_OUTPUT_SUFFIXES
    missed = {
        name for name in written if name not in fixed and not name.endswith(suffixes)
    }
    assert not missed, f"not cleared before a run: {sorted(missed)}"

    # `run_output_paths` documents the same set by name; keep it in step.
    named = {
        os.path.basename(p)
        for p in pnr_openroad.run_output_paths("/artefacts", "${DESIGN}")
    }
    assert written <= named, f"undocumented output: {sorted(written - named)}"


def test_pnr_template_legalizes_after_every_cell_inserting_repair():
    """Every pass that inserts or moves cells is followed by `detailed_placement` before
    `global_route`.

    Otherwise the router meets unlegalized cells and fails with DRT-0073 "no access
    point" on the inserted instances.
    """
    from importlib.resources import files

    template = files("rtl_buddy.pnr").joinpath("flow.tcl.template").read_text()
    # Stage markers render as nothing in a one-session run.
    template = re.sub(r"\{\{ @/?\w+ \}\}", "", template)
    # `{{ <stage>_dpl_options }}` adds options to `detailed_placement`, not passes.
    commands = [
        re.sub(r"\{\{ \w+_dpl_options \}\}", "", line.strip())
        for line in template.splitlines()
        if line.strip() and not line.strip().startswith(("#", "puts "))
    ]
    route_at = next(
        i for i, c in enumerate(commands) if c.startswith("{{ routing_layers }}")
    )
    pre_route = commands[:route_at]
    inserters = [
        i
        for i, cmd in enumerate(pre_route)
        if cmd.startswith(("repair_design", "repair_timing", "clock_tree_synthesis"))
    ]
    assert inserters, "no cell-inserting passes found; did the template move?"
    for i in inserters:
        tail = pre_route[i + 1 :]
        assert "detailed_placement" in tail, (
            f"`{pre_route[i]}` is not followed by a legalization pass before "
            "routing (#591)"
        )

    # The closing legalization is also checked, so a repair it cannot absorb fails there
    # with a named cell.
    last_dp = len(pre_route) - 1 - pre_route[::-1].index("detailed_placement")
    # `-verbose` is what names the cell.
    assert "check_placement -verbose" in pre_route[last_dp + 1 :]


def test_pnr_template_places_macros_with_rtl_mp(tmp_path):
    """The flow places every hard macro with RTL-MP, and carries no packer."""
    from importlib.resources import files

    template = files("rtl_buddy.pnr").joinpath("flow.tcl.template").read_text()
    assert "[[$inst getMaster] isBlock]" in template
    assert "{{ macro_place_block }}" in template
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))
    assert (
        "if {[llength $macros] > 0} {\n"
        "  file mkdir $OUT_DIR/rtlmp\n"
        "  rtl_macro_placer -report_directory $OUT_DIR/rtlmp -target_util 0.7\n"
    ) in text
    assert "macro_pack" not in text
    assert not files("rtl_buddy.pnr").joinpath("macro_pack.tcl").is_file()


def test_drc_count_counts_violations_not_report_lines(tmp_path):
    from rtl_buddy.tools import pnr_openroad

    report = tmp_path / "route.drc.rpt"
    report.write_text(
        "violation type: Short\n"
        "\tsrcs: net:a net:b\n"
        "\tbbox = (1.0, 2.0) - (1.1, 2.1) on Layer met1\n"
        "violation type: Metal Spacing\n"
        "\tsrcs: net:c PIN/VPWR\n"
        "\tbbox = (3.0, 4.0) - (3.1, 4.1) on Layer met2\n"
    )

    assert pnr_openroad.count_drc_violations(str(report)) == 2
    assert pnr_openroad.count_drc_violations(str(tmp_path / "missing.rpt")) == 0


def test_pnr_run_ignores_a_previous_runs_drc_report_and_odb(tmp_path, monkeypatch):
    """A run that reaches OpenROAD but writes nothing scores zero DRCs, not a previous
    run's count, and leaves no previous ODB for `rb power`.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    # `_make_pnr_cfg` points at `<tmp>/synth.yaml::demo_synth`; the run resolves it to
    # name the design's artefacts.
    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    artefacts = Path(backend.artefact_dir)
    stale_drc = artefacts / "route.drc.rpt"
    stale_drc.write_text("violation 1\nviolation 2\nviolation 3\n")
    stale_odb = artefacts / "demo_top.routed.odb"
    stale_odb.write_bytes(b"\x00stale odb\x00")
    stale_gds = artefacts / "demo_top.gds"
    stale_gds.write_bytes(b"\x00stale gds\x00")

    def _fake_run(cmd, **_kwargs):
        # OpenROAD exits 0 and writes only its log.
        _kwargs["stdout"].write(_FLOW_DONE)
        result = MagicMock()
        result.returncode = 0
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _fake_run)

    res = backend.run()

    assert res.results["drc_count"] == 0
    assert not stale_drc.exists()
    assert not stale_odb.exists()
    assert not stale_gds.exists()


def test_pnr_missing_openroad_still_clears_the_odb(tmp_path, monkeypatch):
    """A missing OpenROAD still clears the previous ODB.

    The DEF/ODB are fixed-path inputs `rb power` resolves, so the clear runs before the
    tool-availability check.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )
    artefacts = Path(backend.artefact_dir)
    stale_odb = artefacts / "demo_top.routed.odb"
    stale_odb.write_bytes(b"\x00stale odb\x00")
    stale_drc = artefacts / "route.drc.rpt"
    stale_drc.write_text("violation\n")
    # The generated flow script is cleared too, so a run that never reaches
    # `_write_script` does not leave the previous script beside its absent outputs.
    stale_script = Path(backend._script_path())
    stale_script.write_text("# previous run's flow\n")

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: None)

    res = backend.run()

    # The tool-missing message is unchanged...
    assert "not found" in res.results["desc"]
    # ...but nothing is left for `rb power` to pick up.
    assert not stale_odb.exists()
    assert not stale_drc.exists()
    assert not stale_script.exists()


def test_pnr_unresolvable_synth_ref_does_not_preempt_the_tool_error(
    tmp_path, monkeypatch
):
    """A broken synth back-reference does not preempt the tool-missing error."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),  # points at a synth.yaml that is absent
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )
    artefacts = Path(backend.artefact_dir)
    stale_drc = artefacts / "route.drc.rpt"
    stale_drc.write_text("violation\n")
    # Design-named outputs cannot be named without the synth reference, but `rb power`
    # accepts the ODB by existence alone, so they are removed anyway.
    design_named = {
        name: artefacts / name
        for name in (
            "old_top.routed.odb",
            "old_top.routed.v",
            "old_top.routed.pwr.v",
            "old_top.routed.sdc",
            "old_top.def",
            "old_top.gds",
            "old_top.png",
        )
    }
    for path in design_named.values():
        path.write_bytes(b"\x00stale\x00")

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: None)

    res = backend.run()

    assert "not found" in res.results["desc"]
    assert not stale_drc.exists()
    for name, path in design_named.items():
        assert not path.exists(), name


def test_pnr_openroad_writes_odb_then_fails_removes_it(tmp_path, monkeypatch):
    """If OpenROAD fails after `write_db`, the complete or partial `<top>.routed.odb` is
    removed, since `rb power` accepts an ODB by existence.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    artefacts = Path(backend.artefact_dir)
    odb = artefacts / "demo_top.routed.odb"
    routed_v = artefacts / "demo_top.routed.v"

    def _writes_then_dies(cmd, **_kwargs):
        _kwargs["stdout"].write("")
        odb.write_bytes(b"\x00partial odb\x00")
        routed_v.write_text("module demo_top(); endmodule\n")
        result = MagicMock()
        result.returncode = 1
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _writes_then_dies)

    res = backend.run()

    assert "exited with code 1" in res.results["desc"]
    assert not odb.exists()
    assert not routed_v.exists()


def test_pnr_openroad_stderr_reaches_the_log_and_the_verdict(tmp_path, monkeypatch):
    """A Tcl error (say, a `floorplan.macros` location outside the core) goes to stderr, not to
    the stdout OpenROAD writes the log on.

    The whole diagnostic reaches the log and its first line the verdict.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    diagnostic = (
        "Error: pnr.tcl, 272 3 macros do not fit the 492.660 x 489.600 um "
        "floorplan core\n"
        "  smallest core at this aspect ratio that would fit: 559.917 x 556.440 um\n"
    )

    def _dies_with_a_tcl_error(cmd, **_kwargs):
        _kwargs["stdout"].write(">>> Macro placement\n")
        result = MagicMock()
        result.returncode = 1
        result.stderr = diagnostic
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _dies_with_a_tcl_error)

    res = backend.run()

    assert (
        "3 macros do not fit the 492.660 x 489.600 um floorplan core"
        in (res.results["desc"])
    )
    log_text = Path(backend._log_path()).read_text()
    assert "smallest core at this aspect ratio that would fit" in log_text


def test_pnr_post_openroad_failure_keeps_the_flow_script(tmp_path, monkeypatch):
    """A FAIL past OpenROAD publishes no outputs but keeps `pnr.tcl`, the script OpenROAD
    ran.

    Only the up-front clear removes the script.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    script = Path(backend._script_path())

    def _fake_write_script(*_args, **_kwargs):
        script.write_text("# this run's flow\n")
        return str(script)

    monkeypatch.setattr(backend, "_write_script", _fake_write_script)
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    artefacts = Path(backend.artefact_dir)
    odb = artefacts / "demo_top.routed.odb"
    # A leftover script from the previous run is replaced, not merely kept.
    script.write_text("# previous run's flow\n")

    def _writes_then_dies(cmd, **_kwargs):
        _kwargs["stdout"].write("")
        odb.write_bytes(b"\x00partial odb\x00")
        result = MagicMock()
        result.returncode = 1
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _writes_then_dies)

    res = backend.run()

    assert "exited with code 1" in res.results["desc"]
    assert not odb.exists()
    assert script.read_text() == "# this run's flow\n"


def test_a_failed_route_keeps_its_congestion_report(tmp_path, monkeypatch):
    """`congestion.rpt` explains a global route that failed on overflow, so the failure
    path keeps it; only the next run's up-front clear removes it.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )
    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    report = Path(backend.artefact_dir) / "congestion.rpt"
    report.write_text("a previous run's congestion\n")
    seen_at_launch = []

    def _overflows(cmd, **kwargs):
        seen_at_launch.append(report.exists())
        kwargs["stdout"].write(
            "[ERROR GRT-0116] Global routing finished with congestion.\n"
        )
        report.write_text("this run's congestion\n")
        result = MagicMock()
        result.returncode = 1
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _overflows)

    res = backend.run()

    assert isinstance(res, PnrFailResults)
    assert seen_at_launch == [False]
    assert report.read_text() == "this run's congestion\n"


def test_pnr_error_line_after_writing_removes_the_odb(tmp_path, monkeypatch):
    """An `[ERROR ...]` line in the log fails the run and removes the ODB written before
    it.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    odb = Path(backend.artefact_dir) / "demo_top.routed.odb"

    def _writes_then_errors(cmd, **_kwargs):
        _kwargs["stdout"].write("[ERROR GRT-0012] detailed route failed\n" + _FLOW_DONE)
        odb.write_bytes(b"\x00partial odb\x00")
        result = MagicMock()
        result.returncode = 0
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _writes_then_errors)

    res = backend.run()

    assert "ERROR(s) in OpenROAD log" in res.results["desc"]
    assert not odb.exists()


def test_def2stream_removes_a_zero_length_gds(tmp_path, monkeypatch):
    """A zero-length GDS is removed, so the next run's `isfile` does not see a layout."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_stream_pdk(tmp_path)
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
    )
    out_gds = Path(backend.artefact_dir) / "demo_top.gds"

    monkeypatch.setattr(
        pnr_openroad.subprocess,
        "run",
        _fake_klayout(backend, "demo_top", gds=b"", report=False, returncode=1),
    )

    assert backend._run_def2stream(platform, "demo_top").status == "failed"
    assert not out_gds.exists()


def test_gds2png_removes_a_partial_png(tmp_path, monkeypatch):
    """A partial PNG left by a failed KLayout render is removed."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/opt/klayout")

    pdk = _make_pdk_cfg(tmp_path, klayout_props="pdk/klayout/props.lyp")
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = pdk
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
        emit_gds=True,
        emit_png=True,
    )
    out_png = Path(backend.artefact_dir) / "demo_top.png"
    gds = Path(backend.artefact_dir) / "demo_top.gds"
    gds.write_bytes(b"\x00\x06\x00\x02\x00\x07")

    def _writes_partial(cmd, **_kwargs):
        out_png.write_bytes(b"\x89PNG partial")
        result = MagicMock()
        result.returncode = 1
        result.stderr = ""
        result.stdout = "render aborted"
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _writes_partial)

    assert backend._run_gds2png(platform, str(gds), "demo_top") is None
    assert not out_png.exists()


def test_pnr_platform_dont_use_cells_default_to_the_pdk_list(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1", "*_X32"])
    assert _platform(pdk).get_dont_use_cells() == ["AND2_X1", "*_X32"]


def test_pnr_platform_dont_use_cells_add_to_the_pdk_list(tmp_path):
    """Platform don't-use cells add to the PDK list: PDK first, a pattern named by both
    kept once.
    """
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1", "*_X32"])
    platform = _platform(pdk, dont_use_cells=["probe*", "AND2_X1", "probe*"])
    assert platform.get_dont_use_cells() == ["AND2_X1", "*_X32", "probe*"]


def test_pnr_platform_dont_use_cells_without_a_pdk_list(tmp_path):
    platform = _platform(_make_pdk_cfg(tmp_path), dont_use_cells=["probe*"])
    assert platform.get_dont_use_cells() == ["probe*"]


@pytest.mark.parametrize("cell", ["", "   ", "AND2_X1 OR2_X1"])
def test_pnr_platform_rejects_an_unusable_dont_use_entry(tmp_path, cell):
    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(_make_pdk_cfg(tmp_path), dont_use_cells=[cell])
    assert "dont-use-cells" in str(excinfo.value)
    assert "pnr platform 'nangate45_typ'" in str(excinfo.value)


def test_synth_platform_dont_use_cells_add_to_the_pdk_list(tmp_path):
    """The synth platform takes the same key and merges it the same way, so the exclusion
    also applies to tech mapping.
    """
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1"])
    cfg = SynthPlatformConfig(
        SynthPlatformConfigFile(
            name="nangate45_typ", pdk="nangate45", dont_use_cells=["probe*"]
        ),
        lambda _name: pdk,
    )
    assert cfg.get_dont_use_cells() == ["AND2_X1", "probe*"]


def test_synth_platform_rejects_an_unusable_dont_use_entry(tmp_path):
    with pytest.raises(FatalRtlBuddyError, match="synth platform 'nangate45_typ'"):
        SynthPlatformConfig(
            SynthPlatformConfigFile(
                name="nangate45_typ", pdk="nangate45", dont_use_cells=["A B"]
            ),
            lambda _name: _make_pdk_cfg(tmp_path),
        )


def test_platform_dont_use_cells_key_is_spelled_in_kebab_case(tmp_path):
    from serde.yaml import from_yaml

    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1"])
    yaml_text = dedent("""\
        name: "p"
        pdk: "nangate45"
        dont-use-cells: ["sky130_fd_sc_hd__probe*"]
    """)
    pnr = PnrPlatformConfig(
        from_yaml(PnrPlatformConfigFile, yaml_text), lambda _name: pdk
    )
    synth = SynthPlatformConfig(
        from_yaml(SynthPlatformConfigFile, yaml_text), lambda _name: pdk
    )
    assert pnr.get_dont_use_cells() == ["AND2_X1", "sky130_fd_sc_hd__probe*"]
    assert synth.get_dont_use_cells() == ["AND2_X1", "sky130_fd_sc_hd__probe*"]


def test_pnr_flow_emits_the_platform_dont_use_cells(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1"])
    text = _render_flow(tmp_path, _platform(pdk, dont_use_cells=["probe*"]))

    assert "set_dont_use [list AND2_X1 probe*]\n" in text
    assert "foreach rb_pattern [list AND2_X1 probe*] {\n" in text


def test_pnr_flow_has_no_dont_use_check_without_dont_use_cells(tmp_path):
    """Without don't-use cells the route-to-fill seam renders without a check."""
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))

    assert "Don't-use check" not in text
    assert "RB-DONT-USE-VIOLATION" not in text
    assert (
        "check_antennas -report_file $OUT_DIR/drt_antennas.rpt\n"
        'rb::global_connect\n\nputs ">>> Fill insertion"\n'
    ) in text


def test_pnr_flow_checks_dont_use_after_routing_before_fill_and_outputs(tmp_path):
    """The check runs after routing (the last pass that can add a cell), before the PDK's
    fill cells and before anything is written.
    """
    pdk = _make_pdk_cfg(tmp_path, dont_use_cells=["AND2_X1"])
    text = _render_flow(tmp_path, _platform(pdk))

    check_at = text.index('puts ">>> Don\'t-use check"')
    assert text.index("repair_timing -hold") < check_at
    assert text.index("detailed_route") < check_at
    assert check_at < text.index("filler_placement")
    # At the start of a line: the failed global route's keeper also writes them.
    assert check_at < text.index("\nwrite_def")
    assert check_at < text.index("\nwrite_db")


_TCL_DONT_USE_STUBS = """
# Just enough of OpenROAD for the don't-use check: a two-library
# `get_lib_cells` with glob matching, and a block of named instances.
set rb_test_lib_cells {AND2_X1 AND2_X2 OR2_X1 probe_p_8 probec_p_8}
proc get_lib_cells {args} {
  set pattern [lindex $args end]
  set pattern [lindex [split $pattern /] end]
  set out {}
  foreach c $::rb_test_lib_cells {
    if {[string match $pattern $c]} { lappend out $c }
  }
  return $out
}
proc get_name {c} { return $c }
namespace eval ord { proc get_db_block {} { return rb_test_block } }
proc rb_test_block {cmd} { return [dict keys $::rb_test_insts] }
proc rb_test_inst_cmd {inst cmd} {
  switch $cmd {
    getName { return $inst }
    getMaster { return [list rb_test_master [dict get $::rb_test_insts $inst]] }
  }
}
proc rb_test_master {master cmd} { return $master }
"""


def _run_dont_use_check(cells, insts):
    """Run the rendered check against stub instances; `(stdout, error)`."""
    import subprocess
    import sys
    import shutil

    from rtl_buddy.tools.pnr_openroad import _dont_use_check_tcl

    # Each fake instance is its own command, as an odb object is.
    inst_cmds = "".join(
        f"proc {name} {{cmd}} {{ return [rb_test_inst_cmd {name} $cmd] }}\n"
        for name in insts
    )
    master_fix = (
        # `[[$inst getMaster] getName]` calls the returned word as a command.
        "proc rb_test_inst_cmd {inst cmd} {\n"
        "  switch $cmd {\n"
        "    getName { return $inst }\n"
        "    getMaster { return rb_test_master_[dict get $::rb_test_insts $inst] }\n"
        "  }\n"
        "}\n"
        + "".join(
            f"proc rb_test_master_{m} {{cmd}} {{ return {m} }}\n"
            for m in set(insts.values())
        )
    )
    insts_tcl = " ".join(f"{k} {v}" for k, v in insts.items())
    script = (
        _TCL_DONT_USE_STUBS
        + master_fix
        + inst_cmds
        + f"set rb_test_insts [dict create {insts_tcl}]\n"
        + "if {[catch {\n"
        + _dont_use_check_tcl(cells)
        + '} err]} { puts "TCL-ERROR: $err" }\n'
    )
    driver = (
        "import sys\n"
        "try:\n"
        "    import tkinter\n"
        "    interp = tkinter.Tcl()\n"
        "except Exception:\n"
        "    raise SystemExit(9)\n"
        "interp.eval(sys.stdin.read())\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", driver],
        input=script,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 9:
        tclsh = shutil.which("tclsh")
        if tclsh is None:  # pragma: no cover - depends on the machine
            pytest.skip("no Tcl interpreter (tkinter or tclsh) available")
        proc = subprocess.run(
            [tclsh], input=script, capture_output=True, text=True, check=False
        )
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    errors = [ln for ln in lines if ln.startswith("TCL-ERROR: ")]
    return lines, errors[0] if errors else None


def test_dont_use_check_passes_a_clean_design():
    lines, error = _run_dont_use_check(["probe*"], {"u1": "AND2_X1", "u2": "OR2_X1"})
    assert error is None
    assert not [ln for ln in lines if ln.startswith("RB-DONT-USE-VIOLATION:")]


def test_dont_use_check_names_every_offender_and_fails():
    """Each placed don't-use instance is named with its master and the excluding pattern,
    and the script stops with a Tcl error.
    """
    lines, error = _run_dont_use_check(
        ["AND2_X2", "*/probe*"],
        {"u1": "AND2_X1", "repair_buffer": "probec_p_8", "u3": "AND2_X2"},
    )
    violations = sorted(ln for ln in lines if ln.startswith("RB-DONT-USE-VIOLATION:"))
    assert violations == [
        "RB-DONT-USE-VIOLATION: repair_buffer probec_p_8 */probe*",
        "RB-DONT-USE-VIOLATION: u3 AND2_X2 AND2_X2",
    ]
    assert error == "TCL-ERROR: 2 instance(s) of dont-use-cells in the routed design"


def _dont_use_backend(
    tmp_path, monkeypatch, *, log, returncode, dont_use_cells, cts_dont_use_cells=()
):
    """An `OpenRoadPnr` whose OpenROAD writes `log` and exits `returncode`."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )
    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())

    platform = MagicMock()

    platform.get_global_route_repair.return_value = None

    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    platform.get_dont_use_cells.return_value = list(dont_use_cells)
    platform.get_cts_dont_use_cells.return_value = list(cts_dont_use_cells)
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform

    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    odb = Path(backend.artefact_dir) / "demo_top.routed.odb"

    def _fake_openroad(cmd, **_kwargs):
        _kwargs["stdout"].write(log + _FLOW_DONE)
        odb.write_bytes(b"\x00odb\x00")
        result = MagicMock()
        result.returncode = returncode
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _fake_openroad)
    return backend, odb


def test_pnr_warns_when_the_pdk_has_no_layer_rc(tmp_path, monkeypatch):
    """No `layer-rc-tcl`: the pass is qualified with `pnr.no_wire_rc`, naming the cause and the docs."""
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path, monkeypatch, log="", returncode=0, dont_use_cells=[]
    )

    res = backend.run()

    assert isinstance(res, PnrPassResults)
    desc = res.results["desc"]
    assert desc.startswith("P&R passed; pnr.no_wire_rc: ")
    assert "(no layer-rc-tcl)" in desc
    assert desc.endswith("; see rb docs show concepts/pnr#set-wire-rc")
    level, fields = _one_event(events, "pnr.no_wire_rc")
    assert level == logging.WARNING
    assert fields["layer_rc_tcl"] is False
    assert fields["codes"] == []
    from rtl_buddy.logging_utils import _human_message

    message = _human_message("pnr.no_wire_rc", fields)
    assert "saw no wire RC (no layer-rc-tcl)" in message
    assert message.endswith("see rb docs show concepts/pnr#set-wire-rc")


def test_pnr_warns_on_zero_wire_rc_in_the_log_despite_a_layer_rc(tmp_path, monkeypatch):
    """A `layer-rc-tcl` that leaves the RC zero still warns, naming OpenROAD's codes."""
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path,
        monkeypatch,
        log=(
            "[WARNING EST-0018] wire capacitance for corner default is zero. "
            "Use the set_wire_rc command to set wire resistance and capacitance.\n"
            "[WARNING CTS-0104] Clock wire resistance/capacitance values are zero.\n"
        ),
        returncode=0,
        dont_use_cells=[],
    )
    pdk = _make_pdk_cfg(tmp_path, layer_rc_tcl="pdk/rc.tcl")
    _touch(pdk.get_layer_rc_tcl())
    backend.root_cfg.get_pnr_platform_cfg.return_value.get_pdk.return_value = pdk

    res = backend.run()

    assert isinstance(res, PnrPassResults)
    assert "(EST-0018, CTS-0104)" in res.results["desc"]
    _level, fields = _one_event(events, "pnr.no_wire_rc")
    assert fields["layer_rc_tcl"] is True
    assert fields["codes"] == ["EST-0018", "CTS-0104"]


def test_pnr_with_wire_rc_does_not_warn(tmp_path, monkeypatch):
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path, monkeypatch, log="", returncode=0, dont_use_cells=[]
    )
    pdk = _make_pdk_cfg(tmp_path, layer_rc_tcl="pdk/rc.tcl")
    _touch(pdk.get_layer_rc_tcl())
    backend.root_cfg.get_pnr_platform_cfg.return_value.get_pdk.return_value = pdk

    res = backend.run()

    assert res.results["desc"] == "P&R passed"
    assert not [e for e in events if e[1] == "pnr.no_wire_rc"]


_EST_0018 = (
    "[WARNING EST-0018] wire capacitance for corner default is zero. "
    "Use the set_wire_rc command to set wire resistance and capacitance.\n"
)


@pytest.mark.parametrize(
    ("log", "cause"),
    [
        ("RB-WIRE-RC: 1\n", None),
        ("RB-WIRE-RC: 1\nRB-WIRE-RC: 1\n", None),
        ("RB-WIRE-RC: 1\n" + _EST_0018, "(EST-0018)"),
        ("RB-WIRE-RC: 0\n", "(no layer-rc-tcl)"),
        ("RB-WIRE-RC: 1\nRB-WIRE-RC: 0\n", "(no layer-rc-tcl)"),
        ("RB-WIRE-RC: unknown\n", "(no layer-rc-tcl)"),
        ("", "(no layer-rc-tcl)"),
    ],
)
def test_a_session_hook_without_a_layer_rc_warns_unless_every_session_s_probe_saw_wire_rc(
    tmp_path, monkeypatch, log, cause
):
    """A `session` hook may set the wire RC, so the missing `layer-rc-tcl` is a cause only when a session's probe found zero or could not tell; OpenROAD's warning still is."""
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path, monkeypatch, log=log, returncode=0, dont_use_cells=[]
    )
    hook = tmp_path / "wire_rc.tcl"
    hook.write_text("set_wire_rc -signal -layer metal3\n")
    backend.pnr_cfg.hooks = {"session": (str(hook),)}

    res = backend.run()

    assert isinstance(res, PnrPassResults)
    found = [e for e in events if e[1] == "pnr.no_wire_rc"]
    if cause is None:
        assert res.results["desc"] == "P&R passed"
        assert not found
    else:
        assert cause in res.results["desc"]
        assert found[0][2]["layer_rc_tcl"] is False


def test_the_wire_rc_probe_follows_the_session_hooks_only_without_a_layer_rc(tmp_path):
    from rtl_buddy.tools.pnr_openroad import _session_hook_block

    hook = tmp_path / "wire_rc.tcl"
    platform = MagicMock()
    platform.get_pdk.return_value.get_layer_rc_tcl.return_value = ""
    hooks = {"session": (str(hook),)}

    block = _session_hook_block(platform, hooks)
    assert block.index(f'rb::hook::run session "{hook}"') < block.index("RB-WIRE-RC:")
    assert "est::wire_signal_capacitance $rb_scene" in block
    assert "est::wire_clk_capacitance $rb_scene" in block
    assert _session_hook_block(platform, {}) == ""
    platform.get_pdk.return_value.get_layer_rc_tcl.return_value = "rc.tcl"
    assert "RB-WIRE-RC" not in _session_hook_block(platform, hooks)


def test_pnr_fails_naming_a_placed_dont_use_cell(tmp_path, monkeypatch):
    """The check's Tcl error exits OpenROAD non-zero; the verdict names the offender, not
    the exit code, and nothing is published.
    """
    events = _capture_pnr_events(monkeypatch)
    backend, odb = _dont_use_backend(
        tmp_path,
        monkeypatch,
        log=(
            ">>> Don't-use check\n"
            "RB-DONT-USE-VIOLATION: repair_buffer1 sky130_fd_sc_hd__probec_p_8 "
            "sky130_fd_sc_hd__probe*\n"
            "RB-DONT-USE-VIOLATION: repair_buffer2 sky130_fd_sc_hd__probec_p_8 "
            "sky130_fd_sc_hd__probe*\n"
            "Error: pnr.tcl, 210 2 instance(s) of dont-use-cells in the routed design\n"
        ),
        returncode=1,
        dont_use_cells=["sky130_fd_sc_hd__probe*"],
    )

    res = backend.run()

    assert isinstance(res, PnrFailResults)
    assert res.results["desc"] == (
        "2 instance(s) of dont-use-cells in the routed design: repair_buffer1 "
        "is sky130_fd_sc_hd__probec_p_8 (pattern 'sky130_fd_sc_hd__probe*') "
        "(+1 more)"
    )
    level, fields = _one_event(events, "pnr.dont_use_instantiated")
    assert level == logging.ERROR
    assert fields["count"] == 2
    assert fields["instances"][0] == (
        "repair_buffer1",
        "sky130_fd_sc_hd__probec_p_8",
        "sky130_fd_sc_hd__probe*",
    )
    assert not odb.exists()


def test_pnr_never_passes_with_a_dont_use_violation_in_the_log(tmp_path, monkeypatch):
    """A violation line in the log is a FAIL even with a clean exit."""
    backend, _odb = _dont_use_backend(
        tmp_path,
        monkeypatch,
        log="RB-DONT-USE-VIOLATION: u1 AND2_X1 AND2_X1\n",
        returncode=0,
        dont_use_cells=["AND2_X1"],
    )

    res = backend.run()

    assert isinstance(res, PnrFailResults)
    assert "u1 is AND2_X1" in res.results["desc"]


def test_pnr_warns_about_a_dont_use_pattern_that_matched_nothing(tmp_path, monkeypatch):
    """OpenROAD only warns (STA-0122) for an unmatched pattern and excludes nothing; rb
    names the pattern. STA prints the cell part of a `lib/cell` pattern.
    """
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path,
        monkeypatch,
        log=(
            "[WARNING STA-0122] cell 'no_such_*' not found.\n"
            "[WARNING STA-0122] cell 'gone_X1' not found.\n"
            "[WARNING STA-0122] cell 'unrelated' not found.\n"
        ),
        returncode=0,
        dont_use_cells=["AND2_X1", "no_such_*", "mylib/gone_X1"],
    )

    res = backend.run()

    assert isinstance(res, PnrPassResults)
    level, fields = _one_event(events, "pnr.dont_use_unmatched")
    assert level == logging.WARNING
    assert fields["patterns"] == ["no_such_*", "mylib/gone_X1"]


def test_pnr_warns_about_a_cts_dont_use_pattern_that_matched_nothing(
    tmp_path, monkeypatch
):
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path,
        monkeypatch,
        log="[WARNING STA-0122] cell '*_LVTX' not found.\n",
        returncode=0,
        dont_use_cells=["AND2_X1"],
        cts_dont_use_cells=["*_LVTX", "AND2_X1"],
    )

    backend.run()

    _level, fields = _one_event(events, "pnr.dont_use_unmatched")
    assert fields["patterns"] == ["*_LVTX"]


def test_pnr_is_quiet_when_every_dont_use_pattern_matched(tmp_path, monkeypatch):
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path, monkeypatch, log="", returncode=0, dont_use_cells=["AND2_X1"]
    )

    backend.run()

    assert not [e for e in events if e[1].startswith("pnr.dont_use")]


def test_dont_use_events_have_readable_messages():
    """Both events are WARNING or above, so each has a dedicated message naming what to act
    on.
    """
    from rtl_buddy.logging_utils import _human_message, _machine_field_value

    unmatched = _human_message(
        "pnr.dont_use_unmatched",
        {"pnr": "blk", "patterns": _machine_field_value(["no_such_*"])},
    )
    assert "no_such_*" in unmatched and "matched no Liberty cell" in unmatched

    placed = _human_message(
        "pnr.dont_use_instantiated",
        {
            "pnr": "blk",
            "count": 5,
            "instances": _machine_field_value(
                [(f"u{i}", "probec_p_8", "probe*") for i in range(5)]
            ),
            "log": "pnr.log",
        },
    )
    assert "5 instance(s)" in placed
    assert "u0 (probec_p_8), u1 (probec_p_8), u2 (probec_p_8) and 2 more" in placed


def test_pnr_warns_about_a_lib_cell_pattern_whose_library_is_missing(
    tmp_path, monkeypatch
):
    """A `lib/cell` pattern naming no library draws STA-0121 only, and is still reported."""
    events = _capture_pnr_events(monkeypatch)
    backend, _odb = _dont_use_backend(
        tmp_path,
        monkeypatch,
        log="[WARNING STA-0121] library 'badlib' not found.\n",
        returncode=0,
        dont_use_cells=["AND2_X1", "badlib/foo*", "goodlib/bar*"],
    )

    backend.run()

    _level, fields = _one_event(events, "pnr.dont_use_unmatched")
    assert fields["patterns"] == ["badlib/foo*"]


def test_pnr_does_not_read_a_previous_runs_log(tmp_path, monkeypatch):
    """A run that dies before OpenROAD truncates `pnr.log` does not have the previous run's
    violation lines read as its own.
    """
    from rtl_buddy.tools import pnr_openroad

    backend, _odb = _dont_use_backend(
        tmp_path, monkeypatch, log="", returncode=0, dont_use_cells=["AND2_X1"]
    )
    log = Path(backend._log_path())
    log.write_text("RB-DONT-USE-VIOLATION: u1 AND2_X1 AND2_X1\n")

    def _dies_before_main(cmd, **_kwargs):
        result = MagicMock()
        result.returncode = 134
        result.stderr = "dyld: Library not loaded"
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _dies_before_main)

    res = backend.run()

    assert "dont-use" not in res.results["desc"]
    assert "exited with code 134" in res.results["desc"]
    assert "RB-DONT-USE-VIOLATION" not in log.read_text()


@pytest.mark.parametrize("cell", ["probe[c]_p_8", "a$b", "x{y}", 'q"', "a\\b", "a;b"])
def test_dont_use_cells_reject_tcl_metacharacters(tmp_path, cell):
    """Don't-use entries are spliced unquoted into a Tcl list, so metacharacters are
    rejected.
    """
    with pytest.raises(FatalRtlBuddyError, match=r"only the `\*` and `\?`"):
        _make_pdk_cfg(tmp_path, dont_use_cells=[cell])


def test_pdk_leaves_rcx_rules_unset_by_default(tmp_path):
    assert _make_pdk_cfg(tmp_path).get_rcx_rules() == ""


def test_pdk_resolves_rcx_rules_against_the_root_config(tmp_path):
    """Spelled `rcx-rules`, and resolved like every other PDK path."""
    from serde.yaml import from_yaml

    pdk_file = from_yaml(
        PdkConfigFile,
        dedent("""\
            name: "sky130hd"
            corners:
              tt: "pdk/lib/tt.lib"
            rcx-rules: "pdk/sky130hd/rcx_patterns.rules"
        """),
    )
    pdk = PdkConfig(pdk_file, str(tmp_path / "root_config.yaml"))
    assert pdk.get_rcx_rules() == str(tmp_path / "pdk/sky130hd/rcx_patterns.rules")


def test_pnr_flow_without_rcx_rules_keeps_the_estimated_final_reports(tmp_path):
    """Without rcx rules there is no extraction, and the final reports are timed on the
    global-route estimate, byte for byte across the fill/report seam.
    """
    text = _render_flow(
        tmp_path, _platform(_make_pdk_cfg(tmp_path), cts_buffer="BUF_X4")
    )

    assert (
        'filler_placement $FILL_CELLS\n}\nrb::global_connect\n\nputs ">>> Supply ports"\n'
    ) in text
    assert (
        "rb::supply_ports::reassert\n"
        "\n"
        'puts ">>> Final reports"\n'
        "estimate_parasitics -global_routing\n"
        "report_design_area\n"
    ) in text
    # The "Note on SPEF" comment names them; no command does.
    commands = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )
    for absent in (
        "rb::rcx_wires",
        "define_process_corner",
        "extract_parasitics",
        "write_spef",
        "read_spef",
        ".routed.spef",
    ):
        assert absent not in commands, absent


def test_pnr_flow_extracts_writes_and_times_on_the_routed_spef(tmp_path):
    """With rules: extract after fill, write the SPEF, and read it back for the final
    reports in place of the estimate.
    """
    pdk = _make_pdk_cfg(tmp_path, rcx_rules="pdk/rcx.rules")
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))

    rules = tmp_path / "pdk/rcx.rules"
    block = (
        "rb::rcx_wires::keep\n"
        "define_process_corner -ext_model_index 0 X\n"
        f"extract_parasitics -ext_model_file {rules}\n"
        "write_spef $OUT_DIR/${DESIGN}.routed.spef\n"
        "rb::rcx_wires::restore\n"
    )
    assert block in text
    assert "proc rb::rcx_wires::keep" in text
    order = [
        "detailed_route",
        "filler_placement",
        'puts ">>> Parasitic extraction (OpenRCX)"',
        "rb::rcx_wires::keep\n",
        "\nextract_parasitics",
        "\nwrite_spef",
        "rb::rcx_wires::restore\n",
        'puts ">>> Final reports"',
        "read_spef $OUT_DIR/${DESIGN}.routed.spef",
        "report_worst_slack -max",
        # At the start of a line: the failed global route's keeper also writes one.
        "\nwrite_db",
    ]
    positions = [text.index(marker) for marker in order]
    assert positions == sorted(positions), order
    # The final reports' estimate is gone, not layered under.
    assert "estimate_parasitics -global_routing" not in text[text.index(">>> Fill") :]
    assert "{{" not in text


_FAKE_WIRES = """
namespace eval odb {}
namespace eval ord {}
# Nets a, b and c: a is routed, b is routed and already has a global wire, c has no wire.
array set ::wire {a wa b wb c NULL}
array set ::global {a NULL b gb c NULL}
array set ::shapes {wa {patch path} wb {path} gb {guide}}
set ::n 0
proc ord::get_db_block {} { return block }
proc block {cmd} { return {a b c} }
foreach net {a b c} {
    proc $net {cmd} "
        switch \\$cmd {
            getName { return $net }
            getWire { return \\$::wire($net) }
            getGlobalWire { return \\$::global($net) }
        }
    "
}
proc odb::dbWire_create {net global} {
    set w w[incr ::n]
    set ::shapes($w) {}
    if {$global} { set ::global($net) $w } else { set ::wire($net) $w }
    proc ::$w {cmd src} "lappend ::shapes($w) {*}\\$::shapes(\\$src)"
    return $w
}
proc odb::dbWire_destroy {w} {
    foreach net {a b c} {
        if {$::wire($net) eq $w} { set ::wire($net) NULL }
        if {$::global($net) eq $w} { set ::global($net) NULL }
    }
}
"""


def test_extraction_keeps_each_routed_wire_and_restores_it():
    """`keep` copies a routed net's wire into its global wire; `restore` swaps it back.

    Extraction stands in as a rewrite that drops the patch; a net that already had a
    global wire, and one without a wire, are left alone.
    """
    from importlib.resources import files

    from tcl_eval import _tcl_eval

    script = (
        files("rtl_buddy.pnr").joinpath("rcx_wires.tcl").read_text()
        + _FAKE_WIRES
        + """
rb::rcx_wires::keep
set kept [list $::global(a) $::global(b) $::global(c)]
set ::shapes(wa) {path}
rb::rcx_wires::restore
set result [list $kept $::shapes($::wire(a)) $::global(a) $::wire(b) $::global(b) $::wire(c)]
"""
    )
    assert _tcl_eval(script) == "{w1 gb NULL} {patch path} NULL wb gb NULL"


def test_rtl_mp_reports_are_cleared_up_front_only(tmp_path):
    """A run that skips RTL-MP (a hook, or every macro located) leaves no older reports."""
    from rtl_buddy.tools import pnr_openroad

    reports = tmp_path / "rtlmp"
    reports.mkdir()
    (reports / "macro_placement.cfg").write_text("old\n")

    pnr_openroad.clear_run_outputs(str(tmp_path), owner="r", design="top")
    assert reports.is_dir()
    stale = pnr_openroad.clear_run_outputs(
        str(tmp_path), owner="r", design="top", include_script=True
    )
    assert not reports.exists()
    assert str(reports) in stale


def test_pnr_clear_list_covers_the_rendered_spef_target(tmp_path):
    """The SPEF write is not in the template text the static coverage test scans, so check
    the rendered script: every `$OUT_DIR` target it writes is cleared before a run.
    """
    import re
    from rtl_buddy.tools import pnr_openroad

    pdk = _make_pdk_cfg(tmp_path, rcx_rules="pdk/rcx.rules")
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))
    written = {
        name
        for name in re.findall(r"\$OUT_DIR/(\S+)", text)
        if not name.endswith(".log")
    }
    assert "${DESIGN}.routed.spef" in written

    # RTL-MP's report directory is cleared up front only, as the congestion report.
    fixed = set(pnr_openroad._FIXED_OUTPUT_NAMES) | {
        pnr_openroad._CONGESTION_REPORT_NAME,
        pnr_openroad._RTL_MP_REPORT_DIR,
    }
    suffixes = pnr_openroad._MANAGED_OUTPUT_SUFFIXES
    missed = {
        name for name in written if name not in fixed and not name.endswith(suffixes)
    }
    assert not missed, f"not cleared before a run: {sorted(missed)}"
    named = {
        os.path.basename(p)
        for p in pnr_openroad.run_output_paths("/artefacts", "${DESIGN}")
    }
    assert written <= named, f"undocumented output: {sorted(written - named)}"


def test_pnr_run_rejects_missing_rcx_rules_before_launching_openroad(
    tmp_path, monkeypatch
):
    """Rules are read only after detailed route, so a path typo is a setup failure, not a
    Tcl error at the end of a long run.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    launched = []
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", lambda *a, **kw: launched.append(a)
    )

    pdk = _make_pdk_cfg(tmp_path, rcx_rules="pdk/sky130hd/rcx_patterns.rules")
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    events = _capture_pnr_events(monkeypatch)

    res = backend.run()

    assert isinstance(res, PnrFailResults)
    assert res.results["fail_stage"] == "setup"
    assert "rcx-rules not found" in res.results["desc"]
    assert not launched
    assert not Path(backend._script_path()).exists()
    level, fields = _one_event(events, "pnr.rcx_rules_missing")
    assert fields["path"] == pdk.get_rcx_rules()


def _pnr_backend_over_a_real_synth(tmp_path, monkeypatch, pdk):
    """A backend whose synth back-reference resolves, with OpenROAD faked."""
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )
    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    return backend


def test_a_rerun_without_rcx_rules_clears_the_previous_spef(tmp_path, monkeypatch):
    """A run that writes no SPEF removes the previous one, so `rb power` does not read it
    as this run's parasitics.
    """
    from rtl_buddy.tools import pnr_openroad

    backend = _pnr_backend_over_a_real_synth(
        tmp_path, monkeypatch, _make_pdk_cfg(tmp_path)
    )
    artefacts = Path(backend.artefact_dir)
    stale_spef = artefacts / "demo_top.routed.spef"
    stale_spef.write_text("*SPEF stale\n")

    def _fake_run(cmd, **_kwargs):
        _kwargs["stdout"].write(_FLOW_DONE)
        (artefacts / "demo_top.routed.odb").write_bytes(b"\x00fresh odb\x00")
        result = MagicMock()
        result.returncode = 0
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _fake_run)

    res = backend.run()

    assert res.is_pass()
    assert (artefacts / "demo_top.routed.odb").exists()
    assert not stale_spef.exists()


def test_a_run_that_dies_after_write_spef_publishes_no_spef(tmp_path, monkeypatch):
    """A run that dies after `write_spef` publishes no SPEF; `_fail_after_openroad` removes
    it with the ODB.
    """
    from rtl_buddy.tools import pnr_openroad

    rules = tmp_path / "pdk/rcx.rules"
    _touch(str(rules))
    backend = _pnr_backend_over_a_real_synth(
        tmp_path, monkeypatch, _make_pdk_cfg(tmp_path, rcx_rules=str(rules))
    )
    artefacts = Path(backend.artefact_dir)
    spef = artefacts / "demo_top.routed.spef"

    def _writes_then_dies(cmd, **_kwargs):
        _kwargs["stdout"].write("")
        spef.write_text("*SPEF partial\n")
        result = MagicMock()
        result.returncode = 1
        result.stderr = ""
        return result

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _writes_then_dies)

    res = backend.run()

    assert "exited with code 1" in res.results["desc"]
    assert not spef.exists()


def test_missing_rcx_rules_leaves_no_checkpoint_run_behind(tmp_path, monkeypatch):
    """The rules check precedes checkpoint allocation, so a path typo leaves no empty
    `checkpoints/<run-id>/`.
    """
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad.subprocess, "run", lambda *a, **kw: None)
    pdk = _make_pdk_cfg(tmp_path, rcx_rules="pdk/missing.rules")
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    pnr_cfg = _make_pnr_cfg(tmp_path)
    pnr_cfg.checkpoints = ("cts",)
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=pnr_cfg,
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)

    res = backend.run()

    assert res.results["fail_stage"] == "setup"
    assert not (Path(backend.artefact_dir) / "checkpoints").exists() or not any(
        p.is_dir() for p in (Path(backend.artefact_dir) / "checkpoints").iterdir()
    )


def test_the_macro_cell_halo_defaults_to_no_blockage(tmp_path):
    """Neither OpenROAD nor ORFS blocks cells around a macro; without a `tapcell-tcl` the
    rows `cut_rows` cuts keep them off its edges.
    """
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_placement_macro_cell_halo() is None
    assert _platform(pdk).get_placement_macro_cell_halo() == 0.0
    assert "set MACRO_CELL_HALO 0\n" in _render_flow(tmp_path, _platform(pdk))


def test_the_platform_macro_cell_halo_overrides_the_pdk(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_cell_halo=2.0))
    assert _platform(pdk).get_placement_macro_cell_halo() == 2.0
    assert (
        _platform(
            pdk, placement=PlacementFile(macro_cell_halo=0.0)
        ).get_placement_macro_cell_halo()
        == 0.0
    )


@pytest.mark.parametrize("halo", [-1.0, float("inf"), float("nan")])
def test_pdk_rejects_an_unusable_macro_cell_halo(tmp_path, halo):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_cell_halo=halo))
    assert "placement.macro-cell-halo" in str(excinfo.value)


def test_pnr_flow_blocks_cells_around_each_macro_after_placing_it(tmp_path):
    """A hard blockage per macro, once RTL-MP has placed it and before the tap-cell
    step, the PDN and any standard-cell placement. It leaves the rows whole.
    """
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_cell_halo=1.0))
    text = _render_flow(tmp_path, _platform(pdk))

    assert "set MACRO_CELL_HALO 1\n" in text
    blockage = text.index("odb::dbBlockage_create $block")
    assert text.index("rtl_macro_placer -report_directory") < blockage
    assert blockage < text.index('puts ">>> Cut rows around macros"')
    assert blockage < text.index('puts ">>> IO pin placement"')
    assert blockage < text.index("global_placement -density")
    macro_branch = text[text.index('puts ">>> Macro placement"') : blockage]
    assert "cut_rows" not in macro_branch


def test_pnr_flow_renders_a_configured_macro_cell_halo(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(macro_cell_halo=2.5))
    text = _render_flow(tmp_path, _platform(pdk))

    assert "set MACRO_CELL_HALO 2.5\n" in text


def test_pnr_flow_repairs_tie_fanout_between_global_placement_and_repair_design(
    tmp_path,
):
    """Each configured tie port gets `repair_tie_fanout` after global placement and
    before the first `repair_design`, so every constant load has its own tie cell.
    """
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))

    assert "set TIEHI_CELL_PORT LOGIC1_X1/Z\n" in text
    assert "set TIELO_CELL_PORT LOGIC0_X1/Z\n" in text
    hi = text.index("repair_tie_fanout -separation 0 $TIEHI_CELL_PORT\n")
    lo = text.index("repair_tie_fanout -separation 0 $TIELO_CELL_PORT\n")
    assert text.count("repair_tie_fanout") == 2
    assert text.index("global_placement -density") < hi < lo
    assert lo < text.index("estimate_parasitics -placement\nrepair_design")
    assert text.index("insert_tiecells $TIEHI_CELL_PORT\n") < text.index(
        "global_placement -density"
    )
    assert "insert_tiecells $TIELO_CELL_PORT\n" in text


def test_pnr_flow_without_tie_ports_inserts_and_repairs_no_tie_cells(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, tie_hi="", tie_lo="")
    text = _render_flow(tmp_path, _platform(pdk))

    assert "insert_tiecells" not in text
    assert "repair_tie_fanout" not in text
    assert "set TIEHI_CELL_PORT {}\n" in text
    assert "set TIELO_CELL_PORT {}\n" in text


def test_pnr_flow_repairs_only_the_configured_tie_port(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, tie_hi="")
    text = _render_flow(tmp_path, _platform(pdk))

    assert "repair_tie_fanout -separation 0 $TIELO_CELL_PORT\n" in text
    assert "$TIEHI_CELL_PORT" not in text


def test_pnr_flow_renders_a_configured_tie_separation(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(tie_separation=5.0))
    assert _platform(pdk).get_placement_tie_separation() == 5.0
    platform = _platform(pdk, placement=PlacementFile(tie_separation=2.5))
    text = _render_flow(tmp_path, platform)

    assert "repair_tie_fanout -separation 2.5 $TIEHI_CELL_PORT\n" in text


def test_the_tie_separation_defaults_to_zero(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_placement_tie_separation() is None
    assert _platform(pdk).get_placement_tie_separation() == 0.0


@pytest.mark.parametrize("separation", [-1.0, float("inf"), float("nan")])
def test_pdk_rejects_an_unusable_tie_separation(tmp_path, separation):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, placement=PlacementFile(tie_separation=separation))
    assert "placement.tie-separation" in str(excinfo.value)


def test_global_placement_keeps_the_placer_reference_hpwl_by_default(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_placement_reference_hpwl() is None
    platform = _platform(pdk)
    assert platform.get_placement_reference_hpwl() is None
    text = _render_flow(tmp_path, platform)
    assert "global_placement -density 0.7 -pad_left 0 -pad_right 0\n" in text
    assert "-reference_hpwl" not in text


def test_global_placement_takes_the_reference_hpwl_platform_over_pdk(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(reference_hpwl=1000.0))
    assert _platform(pdk).get_placement_reference_hpwl() == 1000.0
    platform = _platform(pdk, placement=PlacementFile(reference_hpwl=4.46e8))
    assert platform.get_placement_reference_hpwl() == 446000000.0
    text = _render_flow(tmp_path, platform)
    assert (
        "global_placement -density 0.7 -pad_left 0 -pad_right 0 "
        "-reference_hpwl 446000000\n"
    ) in text
    assert text.count("-reference_hpwl") == 1


def test_a_yaml_reference_hpwl_loads_as_a_number(tmp_path):
    from serde.yaml import from_yaml

    platform_file = from_yaml(
        PnrPlatformConfigFile,
        'name: "p"\npdk: "p"\nplacement: {reference-hpwl: 446000000}\n',
    )
    platform = PnrPlatformConfig(platform_file, lambda _n: _make_pdk_cfg(tmp_path))
    assert platform.get_placement_reference_hpwl() == 446000000.0


@pytest.mark.parametrize("hpwl", [0.0, -1.0, float("inf"), float("nan")])
def test_a_platform_rejects_a_reference_hpwl_that_is_not_positive(tmp_path, hpwl):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(_make_pdk_cfg(tmp_path), placement=PlacementFile(reference_hpwl=hpwl))
    assert "pnr platform 'nangate45_typ': placement.reference-hpwl must be" in str(
        excinfo.value
    )


def test_a_pdk_rejects_a_reference_hpwl_that_is_not_positive(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _make_pdk_cfg(tmp_path, placement=PlacementFile(reference_hpwl=0.0))
    assert "placement.reference-hpwl" in str(excinfo.value)


def test_global_placement_is_not_routability_driven_by_default(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_placement_routability_driven() is None
    assert pdk.get_placement_routability_use_grt() is None
    platform = _platform(pdk)
    assert platform.get_placement_routability_driven() is False
    assert platform.get_placement_routability_use_grt() is False
    text = _render_flow(tmp_path, platform)
    assert "global_placement -density 0.7 -pad_left 0 -pad_right 0\n" in text
    assert "-routability" not in text


def test_global_placement_emits_both_routability_flags(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    platform = _platform(
        _make_pdk_cfg(tmp_path),
        placement=PlacementFile(
            reference_hpwl=4.46e8, routability_driven=True, routability_use_grt=True
        ),
    )
    text = _render_flow(tmp_path, platform)
    assert (
        "global_placement -density 0.7 -pad_left 0 -pad_right 0 "
        "-reference_hpwl 446000000 -routability_driven -routability_use_grt\n"
    ) in text


def test_global_placement_emits_routability_driven_alone(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(routability_driven=True))
    text = _render_flow(tmp_path, _platform(pdk))
    assert (
        "global_placement -density 0.7 -pad_left 0 -pad_right 0 -routability_driven\n"
    ) in text
    assert "-routability_use_grt" not in text


def test_routability_settings_take_the_platform_over_the_pdk(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(
        tmp_path,
        placement=PlacementFile(routability_driven=True, routability_use_grt=True),
    )
    inherited = _platform(pdk)
    assert inherited.get_placement_routability_driven() is True
    assert inherited.get_placement_routability_use_grt() is True

    # The platform can opt out of GRT-based analysis but keep the PDK's routability mode.
    rudy = _platform(pdk, placement=PlacementFile(routability_use_grt=False))
    assert rudy.get_placement_routability_driven() is True
    assert rudy.get_placement_routability_use_grt() is False

    # Or turn both off.
    off = _platform(
        pdk,
        placement=PlacementFile(routability_driven=False, routability_use_grt=False),
    )
    assert "-routability" not in _render_flow(tmp_path, off)


def test_routability_use_grt_from_the_pdk_composes_with_platform_driven(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(routability_use_grt=True))
    platform = _platform(pdk, placement=PlacementFile(routability_driven=True))
    assert platform.get_placement_routability_driven() is True
    assert platform.get_placement_routability_use_grt() is True


def test_routability_use_grt_without_routability_driven_is_an_error(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(
            _make_pdk_cfg(tmp_path),
            placement=PlacementFile(routability_use_grt=True),
        )
    assert (
        "pnr platform 'nangate45_typ': placement.routability-use-grt needs "
        "placement.routability-driven: true"
    ) in str(excinfo.value)

    # Also when the platform turns off a mode the PDK enabled.
    pdk = _make_pdk_cfg(
        tmp_path,
        placement=PlacementFile(routability_driven=True, routability_use_grt=True),
    )
    with pytest.raises(FatalRtlBuddyError):
        _platform(pdk, placement=PlacementFile(routability_driven=False))


def test_yaml_routability_keys_load_as_booleans(tmp_path):
    from serde.yaml import from_yaml

    platform_file = from_yaml(
        PnrPlatformConfigFile,
        'name: "p"\npdk: "p"\n'
        "placement: {routability-driven: true, routability-use-grt: true}\n",
    )
    platform = PnrPlatformConfig(platform_file, lambda _n: _make_pdk_cfg(tmp_path))
    assert platform.get_placement_routability_driven() is True
    assert platform.get_placement_routability_use_grt() is True


def test_a_yaml_routability_key_rejects_a_non_boolean():
    from serde import SerdeError
    from serde.yaml import from_yaml

    with pytest.raises(SerdeError):
        from_yaml(
            PnrPlatformConfigFile,
            'name: "p"\npdk: "p"\nplacement: {routability-driven: "on"}\n',
        )


def test_global_placement_is_not_timing_driven_by_default(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_placement_timing_driven() is None
    platform = _platform(pdk)
    assert platform.get_placement_timing_driven() is False
    text = _render_flow(tmp_path, platform)
    assert "global_placement -density 0.7 -pad_left 0 -pad_right 0\n" in text
    assert "timing_driven" not in text


def test_an_unset_or_false_timing_driven_renders_the_same_script(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    plain = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))
    for placement in (
        PlacementFile(timing_driven=False),
        PlacementFile(timing_driven=None),
    ):
        platform = _platform(_make_pdk_cfg(tmp_path), placement=placement)
        assert _render_flow(tmp_path, platform) == plain


def test_global_placement_emits_timing_driven(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    platform = _platform(
        _make_pdk_cfg(tmp_path), placement=PlacementFile(timing_driven=True)
    )
    text = _render_flow(tmp_path, platform)
    assert (
        "global_placement -density 0.7 -pad_left 0 -pad_right 0 -timing_driven\n"
    ) in text
    assert text.count("-timing_driven") == 1


def test_timing_driven_follows_the_other_global_placement_options(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    platform = _platform(
        _make_pdk_cfg(tmp_path),
        placement=PlacementFile(
            reference_hpwl=4.46e8, routability_driven=True, timing_driven=True
        ),
    )
    assert (
        "global_placement -density 0.7 -pad_left 0 -pad_right 0 "
        "-reference_hpwl 446000000 -routability_driven -timing_driven\n"
    ) in _render_flow(tmp_path, platform)


def test_timing_driven_resolves_run_over_platform_over_pdk(tmp_path):
    from rtl_buddy.config.pdk import PlacementFile

    pdk = _make_pdk_cfg(tmp_path, placement=PlacementFile(timing_driven=True))
    inherited = _platform(pdk)
    assert inherited.get_placement_timing_driven() is True

    # The platform opts out of the PDK's setting; a run opts back in.
    off = _platform(pdk, placement=PlacementFile(timing_driven=False))
    assert off.get_placement_timing_driven() is False
    assert "-timing_driven" not in _render_flow(tmp_path, off)
    on = off.with_run_placement(PlacementFile(timing_driven=True), "r")
    assert on.get_placement_timing_driven() is True
    assert "-timing_driven" in _render_flow(tmp_path, on)

    # A run that leaves it unset keeps the platform's value.
    kept = off.with_run_placement(PlacementFile(density=0.5), "r")
    assert kept.get_placement_timing_driven() is False

    # A run turns it on over a platform and PDK that leave it unset.
    plain = _platform(_make_pdk_cfg(tmp_path))
    run_on = plain.with_run_placement(PlacementFile(timing_driven=True), "r")
    assert run_on.get_placement_timing_driven() is True
    assert plain.get_placement_timing_driven() is False


def test_yaml_timing_driven_loads_on_a_pdk_a_platform_and_a_run(tmp_path):
    from serde.yaml import from_yaml

    from rtl_buddy.config.pdk import PlacementFile
    from rtl_buddy.config.pnr import PnrConfigFile

    platform_file = from_yaml(
        PnrPlatformConfigFile,
        'name: "p"\npdk: "p"\nplacement: {timing-driven: true}\n',
    )
    platform = PnrPlatformConfig(platform_file, lambda _n: _make_pdk_cfg(tmp_path))
    assert platform.get_placement_timing_driven() is True

    pdk = _make_pdk_cfg(
        tmp_path, placement=from_yaml(PlacementFile, "timing-driven: true\n")
    )
    assert pdk.get_placement_timing_driven() is True

    run = from_yaml(
        PnrConfigFile,
        'name: "r"\ndesc: "r"\nsynth: "s"\nsynth-path: "synth.yaml"\n'
        'platform: "p"\nplacement: {timing-driven: true}\n',
    )
    assert run.placement.timing_driven is True


def test_a_yaml_timing_driven_key_rejects_a_non_boolean():
    from serde import SerdeError
    from serde.yaml import from_yaml

    with pytest.raises(SerdeError):
        from_yaml(
            PnrPlatformConfigFile,
            'name: "p"\npdk: "p"\nplacement: {timing-driven: "on"}\n',
        )


def _rtl_mp_yaml(tmp_path, floorplan_extra):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        _PNR_YAML.replace(
            "      core-margin: 3.0\n",
            "      core-margin: 3.0\n" + floorplan_extra,
        )
    )
    return pnr_yaml


@pytest.mark.parametrize(
    ("key", "message"),
    [
        (
            "macro-placement: rtl-mp",
            "'macro-placement' is not a key: rb places macros with RTL-MP; "
            "remove the key, or use a 'macro-placement' hook for another placement",
        ),
        (
            "macro-anchor: upper-right",
            "'macro-anchor' is not a key: fix macros with floorplan.macros "
            "locations, or place them with a 'macro-placement' hook",
        ),
    ],
)
def test_the_removed_macro_placement_keys_fail_to_load_saying_what_to_do(
    tmp_path, key, message
):
    pnr_yaml = _rtl_mp_yaml(tmp_path, f"      {key}\n")

    with pytest.raises(FatalRtlBuddyError) as err:
        PnrSuiteConfig(str(pnr_yaml))
    assert f"pnr run 'demo_pnr': floorplan: {message}" in str(err.value)


def test_rtl_mp_without_a_macro_channel_keeps_its_own_channels(tmp_path):
    """As ORFS runs it without RTLMP_MIN_CHANNEL_SIZE: the density as -target_util, no channel options."""
    from rtl_buddy.config.pdk import PlacementFile
    from rtl_buddy.config.pnr import PnrFloorplan
    from rtl_buddy.tools.pnr_openroad import _macro_place_block

    fp = PnrFloorplan(utilization=0.5, aspect=1, core_margin=2)
    platform = _platform(_make_pdk_cfg(tmp_path, placement=PlacementFile(density=0.6)))
    block = _macro_place_block(fp, platform)

    assert block.startswith(
        "  file mkdir $OUT_DIR/rtlmp\n"
        "  rtl_macro_placer -report_directory $OUT_DIR/rtlmp -target_util 0.6\n"
    )
    assert "channel" not in block
    assert "halo" not in block.replace("(rtl-mp)", "")


@pytest.mark.parametrize(
    ("placement", "options"),
    [
        ({"macro_channel": 80}, "-min_channel_size {80 80} -pin_aware_channels"),
        (
            {"macro_channel": [44.8, 30.24]},
            "-min_channel_size {44.8 30.24} -pin_aware_channels",
        ),
        (
            {"macro_channel": [20, 20], "macro_pin_aware_channels": False},
            "-min_channel_size {20 20}",
        ),
    ],
)
def test_rtl_mp_gets_the_macro_channel_as_orfs_passes_it(tmp_path, placement, options):
    from rtl_buddy.config.pdk import PlacementFile

    pnr_cfg = PnrSuiteConfig(str(_rtl_mp_yaml(tmp_path, ""))).get_runs("demo_pnr")[0]
    text = _render_flow(
        tmp_path,
        _platform(_make_pdk_cfg(tmp_path), placement=PlacementFile(**placement)),
        floorplan=pnr_cfg.get_floorplan(),
    )

    assert (
        "  file mkdir $OUT_DIR/rtlmp\n"
        "  if {[catch {info body rtl_macro_placer} rb_mp_body]} {\n"
        "    set rb_mp_body -min_channel_size\n"
        "  }\n"
        "  if {[string first -min_channel_size $rb_mp_body] < 0} {\n"
        "    error {placement.macro-channel needs rtl_macro_placer -min_channel_size "
        "(OpenROAD 26Q4 or newer)}\n"
        "  }\n"
        "  rtl_macro_placer -report_directory $OUT_DIR/rtlmp -target_util 0.7 \\\n"
        f"      {options}\n"
    ) in text
    assert "halo" not in text.split(">>> Macro placement")[1].split("MACRO_CELL")[0]


@pytest.mark.parametrize(
    ("definition", "outcome"),
    [
        ("proc rtl_macro_placer {args} { # -min_channel_size\n }", "0 "),
        ("proc rtl_macro_placer {args} { return }", "1 placement.macro-channel needs"),
        # A command that is not a Tcl proc cannot be probed: the option is assumed.
        ("", "0 "),
    ],
)
def test_the_channel_probe_assumes_the_option_when_the_placer_is_not_a_proc(
    definition, outcome
):
    from tcl_eval import _tcl_eval

    from rtl_buddy.tools.pnr_openroad import _RTL_MP_CHANNEL_PROBE

    result = _tcl_eval(
        f"{definition}\n"
        f"set result [catch {{{_RTL_MP_CHANNEL_PROBE}}} message]\n"
        'set result "$result $message"'
    )
    assert result.startswith(outcome)


def test_rtl_mp_target_util_follows_the_run_density(tmp_path):
    """ORFS passes `place_density_with_lb_addon`, which is PLACE_DENSITY without an addon."""
    from rtl_buddy.config.pdk import PlacementFile

    platform = _platform(
        _make_pdk_cfg(tmp_path, placement=PlacementFile(density=0.55))
    ).with_run_placement(PlacementFile(density=0.42), "r")
    text = _render_flow(tmp_path, platform)

    assert (
        "rtl_macro_placer -report_directory $OUT_DIR/rtlmp -target_util 0.42\n" in text
    )
    assert "global_placement -density 0.42 " in text


def test_the_removed_macro_halo_key_fails_to_load_saying_what_to_do(tmp_path):
    pnr_yaml = tmp_path / "pnr.yaml"
    pnr_yaml.write_text(
        _PNR_YAML.replace(
            "      core-margin: 3.0\n",
            "      core-margin: 3.0\n    placement:\n      macro-halo: 20\n",
        )
    )

    with pytest.raises(FatalRtlBuddyError) as err:
        PnrSuiteConfig(str(pnr_yaml))
    assert (
        "pnr run 'demo_pnr': placement: 'macro-halo' is not a key: set "
        "placement.macro-channel to twice the halo (macro-halo: 20 is "
        "macro-channel: 40), RTL-MP's minimum channel between macros and from the "
        "core edge"
    ) in str(err.value)


def test_the_abstract_digest_takes_the_macro_channel_and_pin_awareness(tmp_path):
    """RTL-MP places differently with the channel unset, set, or set without pin-aware trimming; `-target_util` is the digested density."""
    from rtl_buddy.config.pdk import PlacementFile
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _make_pnr_cfg(tmp_path)

    def placement(**fields):
        platform = _platform(_make_pdk_cfg(tmp_path), placement=PlacementFile(**fields))
        return pnr_abstract.abstract_config(pnr_cfg, platform)["placement"]

    unset = placement()
    assert "macro_channel" not in unset
    assert "macro_pin_aware_channels" not in unset
    assert "macro_channel" not in placement(macro_pin_aware_channels=False)
    assert "macro_pin_aware_channels" not in placement(macro_pin_aware_channels=False)
    assert placement(macro_channel=80)["macro_channel"] == [80.0, 80.0]
    assert placement(macro_channel=80)["macro_pin_aware_channels"] is True
    assert (
        placement(macro_channel=80, macro_pin_aware_channels=False)[
            "macro_pin_aware_channels"
        ]
        is False
    )
    assert placement(density=0.5)["density"] == 0.5


_HOOK_FILES = {
    "platform_tcl": "pdk/asap7/liberty_suppressions.tcl",
    "layer_rc_tcl": "pdk/asap7/setRC.tcl",
    "tracks_tcl": "pdk/asap7/make_tracks.tcl",
    "tapcell_tcl": "pdk/asap7/tapcell.tcl",
}


def test_pdk_leaves_the_tcl_hooks_unset_by_default(tmp_path):
    pdk = _make_pdk_cfg(tmp_path)
    assert pdk.get_tracks_tcl() == ""
    assert pdk.get_layer_rc_tcl() == ""
    assert pdk.get_tapcell_tcl() == ""
    assert pdk.get_platform_tcl() == ""
    assert pdk.get_tcl_hooks() == {}


def test_pdk_tcl_hooks_are_kebab_case_and_resolve_against_the_root_config(tmp_path):
    from serde.yaml import from_yaml

    pdk_file = from_yaml(
        PdkConfigFile,
        dedent("""\
            name: "asap7"
            corners:
              tt: "pdk/lib/tt.lib"
            tracks-tcl: "pdk/asap7/make_tracks.tcl"
            layer-rc-tcl: "pdk/asap7/setRC.tcl"
            tapcell-tcl: "pdk/asap7/tapcell.tcl"
            platform-tcl: "pdk/asap7/liberty_suppressions.tcl"
        """),
    )
    pdk = PdkConfig(pdk_file, str(tmp_path / "root_config.yaml"))
    assert pdk.get_tracks_tcl() == str(tmp_path / "pdk/asap7/make_tracks.tcl")
    assert pdk.get_layer_rc_tcl() == str(tmp_path / "pdk/asap7/setRC.tcl")
    assert pdk.get_tapcell_tcl() == str(tmp_path / "pdk/asap7/tapcell.tcl")
    assert pdk.get_platform_tcl() == str(
        tmp_path / "pdk/asap7/liberty_suppressions.tcl"
    )
    # Flow order, keyed by the YAML spelling the setup error names.
    assert list(pdk.get_tcl_hooks()) == [
        "platform-tcl",
        "layer-rc-tcl",
        "tracks-tcl",
        "tapcell-tcl",
    ]


def _hook_blocks(tmp_path):
    """The exact text each hook adds to `pnr.tcl`, keyed like `_HOOK_FILES`."""
    path = {k: tmp_path / v for k, v in _HOOK_FILES.items()}
    return {
        "platform_tcl": (
            '\nputs ">>> Platform Tcl (platform-tcl)"\n'
            f'source "{path["platform_tcl"]}"\n'
        ),
        "layer_rc_tcl": (
            f'\nputs ">>> Layer RC (layer-rc-tcl)"\nsource "{path["layer_rc_tcl"]}"\n'
        ),
        "tapcell_tcl": (
            '\nputs ">>> Tap and endcap cells (tapcell-tcl)"\n'
            f'source "{path["tapcell_tcl"]}"\n'
        ),
    }


def test_pnr_flow_without_tcl_hooks_is_unchanged(tmp_path):
    """Unset hooks render the bare `make_tracks`, `cut_rows` in the tap-cell step and
    nothing else. Setting all four adds only their blocks, `tapcell-tcl`'s in place of
    `cut_rows`.
    """
    pdk = _make_pdk_cfg(tmp_path)
    unset = _render_flow(
        tmp_path, _platform(pdk, cts_buffer="BUF_X4"), suite_dir=tmp_path / "a"
    )
    hooked = _render_flow(
        tmp_path,
        _platform(_make_pdk_cfg(tmp_path, **_HOOK_FILES), cts_buffer="BUF_X4"),
        suite_dir=tmp_path / "a",
    )

    assert "\nmake_tracks\n" in unset
    assert 'source "' not in unset
    stripped = hooked
    for block in _hook_blocks(tmp_path).values():
        assert hooked.count(block) == 1
        stripped = stripped.replace(block, "")
    tracks = (
        'puts ">>> Routing tracks (tracks-tcl)"\n'
        f'source "{tmp_path / _HOOK_FILES["tracks_tcl"]}"'
    )
    assert hooked.count(tracks) == 1
    cut_rows = '\nputs ">>> Cut rows around macros"\ncut_rows\n'
    assert unset.count(cut_rows) == 1
    assert "cut_rows" not in hooked
    assert stripped.replace(tracks, "make_tracks") == unset.replace(cut_rows, "")


def test_pnr_flow_sources_each_tcl_hook_where_orfs_does(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, **_HOOK_FILES)
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))
    at = {k: text.index(str(tmp_path / v)) for k, v in _HOOK_FILES.items()}

    # ORFS `PLATFORM_TCL` precedes the Liberty reads, so its suppressions cover them.
    assert at["platform_tcl"] < text.index("read_liberty")
    # ORFS `SET_RC_TCL` follows `read_sdc`, ahead of every parasitics estimate and CTS.
    assert text.index("read_sdc $SDC_FILE") < at["layer_rc_tcl"]
    assert at["layer_rc_tcl"] < text.index("initialize_floorplan")
    # The tracks script replaces `make_tracks` right after the floorplan.
    assert "\nmake_tracks\n" not in text
    assert text.index("initialize_floorplan") < at["tracks_tcl"]
    assert at["tracks_tcl"] < text.index(">>> Tie cells")
    # Taps go in after macro placement, before the power grid and pins.
    assert text.index(">>> Macro placement") < at["tapcell_tcl"]
    assert at["tapcell_tcl"] < text.index(">>> IO pin placement")
    assert at["tapcell_tcl"] < text.index("global_placement")


def test_pnr_flow_tapcell_precedes_the_power_grid(tmp_path):
    pdk = _make_pdk_cfg(
        tmp_path, pdn_config="pdk/pdn.tcl", tapcell_tcl=_HOOK_FILES["tapcell_tcl"]
    )
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))
    assert text.index(_HOOK_FILES["tapcell_tcl"]) < text.index("pdngen")


def test_pnr_flow_quotes_a_tcl_hook_path(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, layer_rc_tcl='pdk/set $[rc] "x".tcl')
    text = _render_flow(tmp_path, _platform(pdk, cts_buffer="BUF_X4"))
    assert r'pdk/set \$\[rc\] \"x\".tcl"' in text


@pytest.mark.parametrize("field", sorted(_HOOK_FILES))
def test_pnr_run_rejects_a_missing_tcl_hook_before_launching_openroad(
    tmp_path, monkeypatch, field
):
    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    launched = []
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", lambda *a, **kw: launched.append(a)
    )
    pdk = _make_pdk_cfg(tmp_path, **_HOOK_FILES)
    for other, path in _HOOK_FILES.items():
        if other != field:
            _touch(str(tmp_path / path))
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, cts_buffer="BUF_X4")
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path, checkpoints=("floorplan",)),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    events = _capture_pnr_events(monkeypatch)

    res = backend.run()

    key = field.replace("_", "-")
    assert isinstance(res, PnrFailResults)
    assert res.results["fail_stage"] == "setup"
    assert res.results["desc"] == f"{key} not found: {tmp_path / _HOOK_FILES[field]}"
    assert not launched
    assert not Path(backend._script_path()).exists()
    # Refused before a checkpoint run directory is allocated.
    assert not (tmp_path / "artefacts" / "demo_pnr" / "checkpoints").exists()
    level, fields = _one_event(events, "pnr.tcl_hook_missing")
    assert fields["key"] == key


def test_tcl_hooks_are_checkpoint_and_abstract_inputs(tmp_path):
    """A hook changes the layout, so checkpoint manifests fingerprint it and a hardened
    abstract records it as an input and in its config digest.
    """
    from rtl_buddy.tools import pnr_abstract
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    plain = _platform(_make_pdk_cfg(tmp_path), cts_buffer="BUF_X4")
    hooked = _platform(
        _make_pdk_cfg(tmp_path, tapcell_tcl=_HOOK_FILES["tapcell_tcl"]),
        cts_buffer="BUF_X4",
    )
    tap = str(tmp_path / _HOOK_FILES["tapcell_tcl"])
    _touch(tap)
    pnr_cfg = _make_pnr_cfg(tmp_path)
    pnr_cfg.resolve_synth_cfg = MagicMock(
        return_value=MagicMock(get_top=lambda: "t", get_name=lambda: "s")
    )
    backend = OpenRoadPnr("demo/openroad", pnr_cfg, str(tmp_path), MagicMock())

    assert "tapcell_tcl" not in backend._checkpoint_inputs(plain, tap)
    assert backend._checkpoint_inputs(hooked, tap)["tapcell_tcl"]["path"] == tap
    assert "tapcell_tcl" not in backend.abstract_inputs(plain)
    assert backend.abstract_inputs(hooked)["tapcell_tcl"] == tap

    assert "tcl_hooks" not in pnr_abstract.abstract_config(pnr_cfg, plain)
    hooked_cfg = pnr_abstract.abstract_config(pnr_cfg, hooked)
    assert list(hooked_cfg["tcl_hooks"]) == ["tapcell-tcl"]


def test_pnr_platform_flow_knobs_default_to_the_tool_or_orfs(tmp_path):
    platform = _platform(_make_pdk_cfg(tmp_path))
    # ORFS repairs setup and hold after CTS.
    assert platform.get_post_cts_setup_repair() is True
    # ORFS repairs again after global route.
    assert platform.get_global_route_repair() == GlobalRouteRepair(
        repair_design=RepairDesign(), setup_margin=0.0, hold_margin=0.0
    )
    assert platform.get_floorplan_setup_repair() is True
    assert platform.get_cts_repair_clock_inverters() is True
    assert platform.get_global_route_antenna_repair() is True
    assert platform.get_detailed_route_antenna_repair() is True
    assert platform.get_placement_improve_placement() is True
    assert platform.get_placement_optimize_mirroring() is True
    assert platform.get_post_route_repair() is None
    assert platform.get_routing_layer_adjustment() is None
    assert platform.get_cts_apply_ndr() is None
    assert platform.get_max_fanout() is None


def test_pnr_flow_knobs_are_kebab_case(tmp_path):
    from serde.yaml import from_yaml

    platform_file = from_yaml(
        PnrPlatformConfigFile,
        dedent("""\
            name: "asap7_tt"
            pdk: "asap7"
            post-cts-setup-repair: true
            global-route-hold-repair: true
            routing-layer-adjustment: 0.25
            cts-apply-ndr: none
            max-fanout: 100000
        """),
    )
    platform = PnrPlatformConfig(platform_file, lambda _n: _make_pdk_cfg(tmp_path))
    assert platform.get_post_cts_setup_repair() is True
    assert platform.get_global_route_repair() == GlobalRouteRepair(hold_margin=0.0)
    assert platform.get_routing_layer_adjustment() == 0.25
    # YAML `none` is the string OpenROAD takes, not an unset key.
    assert platform.get_cts_apply_ndr() == "none"
    assert platform.get_max_fanout() == 100000


@pytest.mark.parametrize("value", ["none", "root_only", "half", "full"])
def test_pnr_platform_accepts_each_cts_apply_ndr_value(tmp_path, value):
    platform = _platform(_make_pdk_cfg(tmp_path), cts_apply_ndr=value)
    assert platform.get_cts_apply_ndr() == value


@pytest.mark.parametrize("value", ["", "None", "quarter", "root-only"])
def test_pnr_platform_rejects_an_unknown_cts_apply_ndr(tmp_path, value):
    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(_make_pdk_cfg(tmp_path), cts_apply_ndr=value)
    assert "cts-apply-ndr" in str(excinfo.value)
    assert "nangate45_typ" in str(excinfo.value)
    assert "root_only" in str(excinfo.value)


@pytest.mark.parametrize("value", [0, -1, 2.5, 100.0, True])
def test_pnr_platform_rejects_a_max_fanout_that_is_not_a_positive_integer(
    tmp_path, value
):
    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(_make_pdk_cfg(tmp_path), max_fanout=value)
    assert "max-fanout must be a positive integer" in str(excinfo.value)
    assert "nangate45_typ" in str(excinfo.value)


@pytest.mark.parametrize("text", ["2.5", "true", "0"])
def test_a_yaml_max_fanout_that_is_not_a_positive_integer_names_the_platform(
    tmp_path, text
):
    from serde.yaml import from_yaml

    platform_file = from_yaml(
        PnrPlatformConfigFile, f'name: "p1"\npdk: "p"\nmax-fanout: {text}\n'
    )
    with pytest.raises(FatalRtlBuddyError) as excinfo:
        PnrPlatformConfig(platform_file, lambda _n: _make_pdk_cfg(tmp_path))
    assert "pnr platform 'p1': max-fanout" in str(excinfo.value)


@pytest.mark.parametrize("value", [-0.1, 1.5, float("nan")])
def test_pnr_platform_rejects_a_layer_adjustment_outside_zero_to_one(tmp_path, value):
    with pytest.raises(FatalRtlBuddyError) as excinfo:
        _platform(_make_pdk_cfg(tmp_path), routing_layer_adjustment=value)
    assert "routing-layer-adjustment" in str(excinfo.value)
    assert "nangate45_typ" in str(excinfo.value)


@pytest.mark.parametrize("value", [0.0, 1.0])
def test_pnr_platform_accepts_a_layer_adjustment_at_either_bound(tmp_path, value):
    platform = _platform(_make_pdk_cfg(tmp_path), routing_layer_adjustment=value)
    assert platform.get_routing_layer_adjustment() == value


#: The post-CTS repair without margins: setup, repeated by `rb::setup::repair`, then hold.
_POST_CTS_SETUP_HOLD = (
    "estimate_parasitics -placement\n"
    "rb::setup::repair {cts} {} 3 0 {  } {repair_timing -setup}\n"
    "repair_timing -hold\n"
)


def test_pnr_flow_without_the_knobs_repairs_as_orfs_does_and_keeps_the_router_default(
    tmp_path,
):
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))
    assert _POST_CTS_SETUP_HOLD in text
    assert "set_global_routing_layer_adjustment" not in text
    assert "set_routing_layers" not in text
    assert (
        "\nglobal_route -congestion_iterations 30 "
        "-congestion_report_file $CONGESTION_RPT -verbose\n"
    ) in text
    # Post-CTS and on global-route parasitics.
    assert text.count("\nrepair_timing -hold\n") == 2
    assert "global_route -start_incremental" in text


def test_pnr_flow_repairs_hold_again_on_global_route_parasitics(tmp_path):
    """Hold is repaired on the global-route estimate, then the new cells are legalized and rerouted before detail route."""
    platform = _platform(_make_pdk_cfg(tmp_path), global_route_hold_repair=True)
    text = _render_flow(tmp_path, platform)
    assert (
        "global_route -congestion_iterations 30 "
        "-congestion_report_file $CONGESTION_RPT -verbose\n"
        "if {[rb::has_rows]} {\n"
        'puts ">>> Post-global-route hold repair"\n'
        "estimate_parasitics -global_routing\n"
        "repair_timing -hold\n"
        "global_route -start_incremental\n"
        "detailed_placement\n"
        "global_route -end_incremental -congestion_report_file $CONGESTION_RPT "
        "-verbose\n"
        "check_placement -verbose\n"
        "}\n"
    ) in text
    assert text.index("global_route -end_incremental") < text.index(">>> Detail route")
    # The post-CTS repair still runs, on placement parasitics.
    assert _POST_CTS_SETUP_HOLD in text


def test_pnr_flow_repairs_hold_only_after_cts_without_setup_repair(tmp_path):
    platform = _platform(_make_pdk_cfg(tmp_path), post_cts_setup_repair=False)
    text = _render_flow(tmp_path, platform)
    assert (
        'puts ">>> Post-CTS timing repair"\n'
        "estimate_parasitics -placement\nrepair_timing -hold\n"
    ) in text


def test_pnr_flow_repairs_setup_before_hold_after_cts(tmp_path):
    platform = _platform(_make_pdk_cfg(tmp_path), post_cts_setup_repair=True)
    text = _render_flow(tmp_path, platform)
    assert _POST_CTS_SETUP_HOLD in text
    post_cts = text.index("{repair_timing -setup}\nrepair_timing -hold")
    assert text.index("clock_tree_synthesis") < post_cts
    # The repair buffers are legalized by the pass after it.
    assert post_cts < text.index(">>> Detail placement (legalize repair cells)")


def test_pnr_flow_without_ndr_or_fanout_keeps_the_tool_defaults(tmp_path):
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))
    assert "-apply_ndr" not in text
    assert "set_max_fanout" not in text


@pytest.mark.parametrize("clustering", [True, False])
def test_pnr_flow_passes_the_cts_apply_ndr(tmp_path, clustering):
    platform = _platform(
        _make_pdk_cfg(tmp_path),
        cts_buffer="BUF_X4",
        cts_apply_ndr="none",
        cts_sink_clustering=clustering,
    )
    text = _render_flow(tmp_path, platform)
    options = "-sink_clustering_enable" if clustering else ""
    assert (
        "    -buf_list $CTS_BUF \\\n"
        f"    {options} -apply_ndr none\n}}\n"
        "if {[rb::has_rows]} {\n"
        'puts ">>> Detail placement (post-CTS)"'
    ) in text
    assert text.count("-apply_ndr") == 1


def test_pnr_flow_sets_the_max_fanout_right_after_read_sdc(tmp_path):
    pdk = _make_pdk_cfg(tmp_path, layer_rc_tcl=_HOOK_FILES["layer_rc_tcl"])
    text = _render_flow(tmp_path, _platform(pdk, max_fanout=100000))
    assert "read_sdc $SDC_FILE\nset_max_fanout 100000 [current_design]\n" in text
    assert text.count("set_max_fanout") == 1
    # Ahead of every repair that reads it.
    assert text.index("set_max_fanout") < text.index("repair_design")
    assert text.index("set_max_fanout") < text.index(
        str(tmp_path / _HOOK_FILES["layer_rc_tcl"])
    )


def test_pnr_flow_adjusts_the_signal_layers_before_global_route(tmp_path):
    platform = _platform(
        _make_pdk_cfg(tmp_path),
        routing_layer_adjustment=0.25,
        routing_layers=PnrRoutingLayersFile(signal="M2-M7", clock="M4-M7"),
    )
    text = _render_flow(tmp_path, platform)
    assert (
        "set_routing_layers -signal $SIGNAL_LAYERS -clock $CLOCK_LAYERS\n"
        "set_global_routing_layer_adjustment $SIGNAL_LAYERS 0.25\n"
        "global_route"
    ) in text


@pytest.mark.parametrize("text", ["0", "1"])
def test_integer_valued_float_keys_load_from_yaml(tmp_path, text):
    """YAML `0` and `1` are ints; the float keys still load and validate as floats."""
    from serde.yaml import from_yaml

    platform = PnrPlatformConfig(
        from_yaml(
            PnrPlatformConfigFile,
            dedent(f"""\
                name: "p"
                pdk: "p"
                routing-layer-adjustment: {text}
                placement: {{macro-cell-halo: {text}, tie-separation: {text}}}
            """),
        ),
        lambda _n: _make_pdk_cfg(tmp_path),
    )
    assert platform.get_routing_layer_adjustment() == float(text)
    assert isinstance(platform.get_routing_layer_adjustment(), float)
    assert platform.get_placement_macro_cell_halo() == float(text)
    assert platform.get_placement_tie_separation() == float(text)


def test_flow_knobs_enter_the_abstract_config_only_when_set(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _make_pnr_cfg(tmp_path)
    plain = pnr_abstract.abstract_config(pnr_cfg, _platform(_make_pdk_cfg(tmp_path)))
    assert "post_cts_setup_repair" not in plain
    hold_only = pnr_abstract.abstract_config(
        pnr_cfg, _platform(_make_pdk_cfg(tmp_path), post_cts_setup_repair=False)
    )
    assert hold_only["post_cts_setup_repair"] is False
    assert "global_route_hold_repair" not in plain
    assert "layer_adjustment" not in plain["routing"]

    tuned = pnr_abstract.abstract_config(
        pnr_cfg,
        _platform(
            _make_pdk_cfg(tmp_path),
            post_cts_setup_repair=True,
            global_route_hold_repair=True,
            routing_layer_adjustment=0.25,
        ),
    )
    assert "post_cts_setup_repair" not in tuned
    assert tuned["global_route_hold_repair"] is True
    assert tuned["routing"]["layer_adjustment"] == 0.25

    assert "cts_apply_ndr" not in plain
    assert "max_fanout" not in plain
    ndr = pnr_abstract.abstract_config(
        pnr_cfg,
        _platform(_make_pdk_cfg(tmp_path), cts_apply_ndr="none", max_fanout=5000),
    )
    assert ndr["cts_apply_ndr"] == "none"
    assert ndr["max_fanout"] == 5000

    from rtl_buddy.config.pdk import PlacementFile

    assert "reference_hpwl" not in plain["placement"]
    spread = pnr_abstract.abstract_config(
        pnr_cfg,
        _platform(
            _make_pdk_cfg(tmp_path), placement=PlacementFile(reference_hpwl=4.46e8)
        ),
    )
    assert spread["placement"]["reference_hpwl"] == 4.46e8
    assert pnr_abstract.config_digest(spread) != pnr_abstract.config_digest(plain)

    assert "routability_driven" not in plain["placement"]
    assert "routability_use_grt" not in plain["placement"]
    routable = pnr_abstract.abstract_config(
        pnr_cfg,
        _platform(
            _make_pdk_cfg(tmp_path),
            placement=PlacementFile(routability_driven=True, routability_use_grt=True),
        ),
    )
    assert routable["placement"]["routability_driven"] is True
    assert routable["placement"]["routability_use_grt"] is True
    assert pnr_abstract.config_digest(routable) != pnr_abstract.config_digest(plain)


def test_pnr_flow_counts_the_routed_design_after_fill(tmp_path):
    """The tagged count runs in the final reports, after every cell the flow adds."""
    text = _render_flow(tmp_path, _platform(_make_pdk_cfg(tmp_path)))
    tag = text.index('puts "RB-CELL-COUNT: routed $rb_routed physical $rb_physical"')
    assert text.index("filler_placement $FILL_CELLS") < tag
    assert text.index(">>> Final reports") < tag < text.index(">>> Write outputs")
    # fill-cells entries are patterns, matched as `filler_placement` matches them.
    assert "if {[string match $rb_fill [$master getName]]}" in text
    assert "lsearch -exact $FILL_CELLS" not in text
    # A failure loses the count, not the routed database.
    assert 'puts "rb: routed cell count unavailable: $rb_err"' in text


def test_pnr_row_carries_the_routed_cell_counts():
    from rtl_buddy.rtl_buddy import RtlBuddy
    from rtl_buddy.runner.pnr_results import PnrPassResults

    results = PnrPassResults(
        name="demo/results",
        cell_count=330,
        fields={"routed_cell_count": 412, "physical_cell_count": 1638},
    )
    row = RtlBuddy._pnr_result_row(None, {"pnr_name": "demo", "results": results})
    assert (
        row["cell_count"],
        row["routed_cell_count"],
        row["physical_cell_count"],
    ) == (
        330,
        412,
        1638,
    )


def _pnr_yaml_with(tmp_path, line):
    path = tmp_path / "pnr.yaml"
    path.write_text(
        dedent(
            f"""\
            rtl-buddy-filetype: pnr_config
            runs:
              - name: demo_pnr
                desc: demo
                synth: demo_synth
                synth-path: synth.yaml
                floorplan: {{utilization: 0.55}}
                constraints: c.sdc
                platform: nangate45_typ
            {line}
            """
        )
    )
    return path


def test_detailed_route_verbose_defaults_to_one(tmp_path):
    run = PnrSuiteConfig(str(_pnr_yaml_with(tmp_path, ""))).get_runs("demo_pnr")[0]
    assert run.get_detailed_route_verbose() == 1


@pytest.mark.parametrize("raw, expected", [("0", 0), ("2", 2)])
def test_detailed_route_verbose_round_trips(tmp_path, raw, expected):
    path = _pnr_yaml_with(tmp_path, f"    detailed-route-verbose: {raw}")
    run = PnrSuiteConfig(str(path)).get_runs("demo_pnr")[0]
    assert run.get_detailed_route_verbose() == expected


@pytest.mark.parametrize("raw", ["-1", "true", "1.5", "loud", '"2"'])
def test_detailed_route_verbose_rejects_anything_but_a_natural_number(tmp_path, raw):
    path = _pnr_yaml_with(tmp_path, f"    detailed-route-verbose: {raw}")
    with pytest.raises(
        FatalRtlBuddyError,
        match="pnr run 'demo_pnr': 'detailed-route-verbose' must be a non-negative integer",
    ):
        PnrSuiteConfig(str(path))


def test_pnr_flow_routes_in_detail_at_the_configured_verbosity(tmp_path):
    platform = _platform(_make_pdk_cfg(tmp_path))
    assert "    -verbose 1\n" in _render_flow(tmp_path, platform)
    text = _render_flow(tmp_path, platform, detailed_route_verbose=3)
    assert ("    -output_maze $OUT_DIR/route.maze.log \\\n    -verbose 3\n") in text


def test_every_global_route_reports_congestion(tmp_path):
    """Each full or closing global route logs the usage table and names the congestion
    report, through the variable that keeps the file name alive.
    """
    platform = _platform(_make_pdk_cfg(tmp_path), global_route_hold_repair=True)
    text = _render_flow(tmp_path, platform)
    assert "set CONGESTION_RPT  $OUT_DIR/congestion.rpt\n" in text
    assert text.index("set CONGESTION_RPT") < text.index("\nglobal_route ")
    routes = [line for line in text.splitlines() if line.startswith("global_route ")]
    assert len(routes) == 3
    for line in routes:
        if "-start_incremental" in line:
            continue
        assert line.endswith(" -congestion_report_file $CONGESTION_RPT -verbose"), line


def test_the_detailed_route_verbosity_leaves_the_config_digest_alone(tmp_path):
    """Verbosity changes the log, not the routed result, so a hardened abstract stays
    current.
    """
    from rtl_buddy.tools import pnr_abstract

    platform = _platform(_make_pdk_cfg(tmp_path))
    quiet = _make_pnr_cfg(tmp_path, detailed_route_verbose=0)
    loud = _make_pnr_cfg(tmp_path, detailed_route_verbose=2)
    assert pnr_abstract.config_digest(
        pnr_abstract.abstract_config(quiet, platform)
    ) == pnr_abstract.config_digest(pnr_abstract.abstract_config(loud, platform))


def test_pnr_log_shows_openroad_output_while_it_runs(tmp_path, monkeypatch):
    """OpenROAD's stdout goes straight to `pnr.log` (no `-log`, which OpenROAD
    block-buffers), so a line is in the log before the tool exits.
    """
    import subprocess

    from rtl_buddy.tools import pnr_openroad
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    (tmp_path / "models.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: model_config
        models:
          - name: "demo_top"
            filelist: []
        """)
    )
    (tmp_path / "synth.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: synth_config
        syntheses:
          - name: "demo_synth"
            desc: "demo"
            model: "demo_top"
            model_path: "models.yaml"
            tool: "openroad"
            reglvl: 0
        """)
    )
    monkeypatch.setattr(pnr_openroad.shutil, "which", lambda _name: "/usr/bin/openroad")
    monkeypatch.setattr(pnr_openroad, "task_status", lambda *a, **kw: nullcontext())
    platform = MagicMock()
    platform.get_global_route_repair.return_value = None
    platform.get_post_route_repair.return_value = None
    platform.with_run_repairs.return_value = platform
    platform.get_pdk.return_value = _make_pdk_cfg(tmp_path)
    platform.get_dont_use_cells.return_value = []
    root_cfg = MagicMock()
    root_cfg.get_pnr_platform_cfg.return_value = platform
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=_make_pnr_cfg(tmp_path),
        suite_dir=str(tmp_path),
        root_cfg=root_cfg,
    )
    monkeypatch.setattr(
        backend, "_write_script", lambda *a, **kw: backend._script_path()
    )
    monkeypatch.setattr(backend, "_probe_openroad_version", lambda: None)
    monkeypatch.setattr(backend, "_probe_sta_modes", lambda: True)
    log_path = backend._log_path()
    Path(log_path).write_text("[ERROR GRT-0000] a previous run\n")

    real_run = subprocess.run
    launched = []

    def _openroad_stand_in(cmd, **kwargs):
        launched.append(cmd)
        # Prints a progress line, then reports whether the log already holds it.
        script = (
            'echo "[INFO DRT-0195] Start 0th optimization iteration."; '
            'if grep -q DRT-0195 "$1"; then echo RB-LIVE; else echo RB-LAGGING; fi'
        )
        return real_run(["sh", "-c", script, "sh", log_path], **kwargs)

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _openroad_stand_in)

    backend.run()

    assert "-log" not in launched[0]
    log_text = Path(log_path).read_text()
    assert "RB-LIVE" in log_text
    assert "a previous run" not in log_text
