"""Tests for the pad ring (`floorplan.pad-ring` and the PDK's `pad-ring`) and the seal ring and metal fill stream-out steps (rtl_buddy#1130)."""

import subprocess
from importlib.resources import files
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from tcl_eval import _tcl_eval
from test_pnr_export import (
    _GDS_BYTES,
    _export_backend,
    _fake_klayout,
    _make_stream_pdk,
    _touch,
)

from rtl_buddy.config.pdk import (
    GdsScriptFile,
    PdkConfig,
    PdkConfigFile,
    PdkPinLayersFile,
)
from rtl_buddy.config.pnr import (
    PnrConfig,
    PnrConfigFile,
    PnrFloorplan,
    PnrFloorplanFile,
    PnrPinFile,
)
from rtl_buddy.config.pnr_pad_ring import (
    PdkPadRingFile,
    PnrPadRing,
    PnrPadRingFile,
    load_pad_ring,
    load_pdk_pad_ring,
)
from rtl_buddy.config.pnr_platform import PnrPlatformConfig, PnrPlatformConfigFile
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.process_utils import ManagedProcessResult
from rtl_buddy.tools import pnr_openroad, pnr_placement_check

_PAD_RING_TCL = files("rtl_buddy.pnr").joinpath("pad_ring.tcl").read_text()


def _tcl(body: str) -> str:
    return _tcl_eval(_PAD_RING_TCL + "\n" + body)


# --- pad positions and list checks (bare Tcl) ------------------------------


def test_offsets_spread_the_pads_evenly_with_whole_step_gaps():
    # A 1936 um wide die, 26 um to the pad row, 355 um corners: 1174 um for
    # eleven 75 um pads. The gaps round down to 29 um and the ends take 29.5 um.
    result = _tcl(
        "set result [rb::pad_ring::offsets side 1174 [lrepeat 11 75] 1 0.1]"
    ).split()
    assert [float(v) for v in result] == [29.5 + 104 * i for i in range(11)]


def test_offsets_of_an_empty_side_is_empty():
    assert _tcl("set result [rb::pad_ring::offsets side 100 {} 1 0.1]") == ""


def test_offsets_reject_pads_wider_than_the_side():
    result = _tcl(
        "if {[catch {rb::pad_ring::offsets floorplan.pad-ring.north 100 {60 60} 1 0.1} e]} "
        "{set result $e} else {set result ok}"
    )
    assert "floorplan.pad-ring.north" in result
    assert "120 um wide in all, more than the 100 um" in result


def test_offsets_reject_ends_that_are_not_whole_sites():
    result = _tcl(
        "if {[catch {rb::pad_ring::offsets side 1174 [lrepeat 11 75] 1 1} e]} "
        "{set result $e} else {set result ok}"
    )
    assert "29.5 um left at each end" in result
    assert "whole number of 1 um IO sites" in result


def test_check_lists_accepts_every_pad_listed_once():
    assert _tcl("set result [rb::pad_ring::check_lists {a b c} {c b a}]") == ""


def test_check_lists_names_repeats_strangers_and_unlisted_pads():
    result = _tcl(
        "set result [join [rb::pad_ring::check_lists {a a ghost} {a b}] |]"
    ).split("|")
    assert result == [
        "a is listed 2 times",
        "ghost is not a pad instance of the netlist",
        "pad b is not listed",
    ]


# --- configuration ----------------------------------------------------------


def _pdk_ring(**fields) -> PdkPadRingFile:
    base = dict(io_site="IO", corner_site="COR", corner="cor")
    base.update(fields)
    return PdkPadRingFile(**base)


def test_pdk_pad_ring_loads_with_defaults():
    ring = load_pdk_pad_ring(
        "p",
        _pdk_ring(
            fake_sites={"IO": [0.1, 355], "COR": [355, 355]},
            fill_cells=["fill10", "fill1"],
            bond_terminals=["bi/PAD", "dvdd/DVDD"],
        ),
    )
    assert ring.fake_sites == (("IO", 0.1, 355.0), ("COR", 355.0, 355.0))
    assert ring.fill_cells == ("fill10", "fill1")
    assert ring.bond_terminals == (("bi", "PAD"), ("dvdd", "DVDD"))
    assert ring.edge_spacing == 0.0
    assert ring.spacing_step is None


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"io_site": None}, "io-site is required"),
        ({"corner": "a b"}, "corner must be a cell or site name"),
        ({"corner": "a\\b"}, "without .* backslashes"),
        ({"bond_terminals": ["bi/P\\AD"]}, "bond-terminals must be a cell"),
        ({"fake_sites": {"IO": [1]}}, r"fake-sites.IO must be \[width, height\]"),
        ({"fake_sites": {"IO": [0, 1]}}, "must be a positive number"),
        ({"bond_terminals": ["bi"]}, "'<master>/<pin>'"),
        ({"bond_terminals": ["bi/A", "bi/B"]}, "names bi twice"),
        ({"edge_spacing": -1}, "edge-spacing must be a number >= 0"),
        ({"spacing_step": 0}, "spacing-step must be a positive number"),
        ({"fill_cells": "fill1"}, "fill-cells must be a list"),
    ],
)
def test_pdk_pad_ring_rejects_bad_values(fields, message):
    with pytest.raises(FatalRtlBuddyError, match=message):
        load_pdk_pad_ring("p", _pdk_ring(**fields))


def test_run_pad_ring_loads_in_side_order():
    ring = load_pad_ring(
        "r", PnrPadRingFile(south=["a", "b"], north=["bidir[0].pad"], west=[])
    )
    assert ring == PnrPadRing(south=("a", "b"), north=("bidir[0].pad",))
    assert ring.names() == ["a", "b", "bidir[0].pad"]


@pytest.mark.parametrize(
    ("sides", "message"),
    [
        ({"south": ["a"], "east": ["a"]}, "lists a and on south"),
        ({"south": ["a", "a"]}, "lists a again"),
        ({"south": [r"bidir\[0\].pad"]}, "without backslashes"),
        ({"south": ["a b"]}, "must be an instance name"),
        ({"south": "a"}, "must be a list of pad instance names"),
        ({}, "lists no pads"),
    ],
)
def test_run_pad_ring_rejects_bad_lists(sides, message):
    with pytest.raises(FatalRtlBuddyError, match=message):
        load_pad_ring("r", PnrPadRingFile(**sides))


def _run(tmp_path, *, floorplan=None, **fields) -> PnrConfig:
    fp = dict(
        die_area=[0, 0, 1000, 1000],
        core_area=[400, 400, 600, 600],
        pad_ring=PnrPadRingFile(south=["p0"], north=["p1"]),
    )
    fp.update(floorplan or {})
    return PnrConfigFile(
        name="chip",
        desc="chip",
        synth="s",
        synth_path="synth.yaml",
        platform="p",
        floorplan=PnrFloorplanFile(**fp),
        **fields,
    ).initialise(str(tmp_path))


def test_a_run_pad_ring_and_stream_out_steps_load(tmp_path):
    cfg = _run(tmp_path, seal_ring=True, metal_fill=True)
    assert cfg.get_pad_ring() == PnrPadRing(south=("p0",), north=("p1",))
    assert cfg.get_seal_ring() and cfg.get_metal_fill()
    assert not cfg.get_buffer_ports()


@pytest.mark.parametrize(
    ("fields", "floorplan", "message"),
    [
        ({"harden": True}, None, "cannot also set harden"),
        ({"buffer_ports": True}, None, "cannot also set buffer-ports"),
        ({"pin_constraints": "pins.tcl"}, None, "cannot also set pin-constraints"),
        ({}, {"pins": [PnrPinFile(names="a", side="left")]}, "floorplan.pins"),
        ({}, {"pins_complete": True}, "floorplan.pins-complete"),
        (
            {},
            {"die_area": None, "core_area": None, "utilization": 0.5},
            "needs floorplan.die-area",
        ),
        (
            {},
            {
                "core_area": [
                    [400, 400],
                    [600, 400],
                    [600, 500],
                    [500, 500],
                    [500, 600],
                    [400, 600],
                ]
            },
            "needs a rectangular die-area and core-area",
        ),
    ],
)
def test_a_pad_ring_rejects_what_it_replaces(tmp_path, fields, floorplan, message):
    with pytest.raises(FatalRtlBuddyError, match=message):
        _run(tmp_path, floorplan=floorplan, **fields)


@pytest.mark.parametrize("key", ["seal_ring", "metal_fill"])
def test_stream_out_steps_must_be_booleans(tmp_path, key):
    with pytest.raises(FatalRtlBuddyError, match="must be true or false"):
        _run(tmp_path, **{key: "yes"})


def test_pdk_stream_out_scripts_resolve_and_render_defines(tmp_path):
    pdk = PdkConfig(
        PdkConfigFile(
            name="p",
            seal_ring=GdsScriptFile(script="scripts/seal.py"),
            metal_fill=GdsScriptFile(
                script="scripts/fill.rb", defines={"Metal2_ignore_active": True, "n": 4}
            ),
            klayout_layer_map="tech/layers.map",
        ),
        str(tmp_path / "root_config.yaml"),
    )
    assert pdk.get_seal_ring().script == str(tmp_path / "scripts/seal.py")
    assert pdk.get_metal_fill().defines == (
        ("Metal2_ignore_active", "true"),
        ("n", "4"),
    )
    assert pdk.get_klayout_layer_map() == str(tmp_path / "tech/layers.map")


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (GdsScriptFile(), "script must name a KLayout script"),
        (GdsScriptFile(script="s.py", defines={"output": "x"}), "sets output"),
        (GdsScriptFile(script="s.py", defines={"a-b": 1}), "script variable name"),
        (GdsScriptFile(script="s.py", defines={"a": [1]}), "string, number or"),
    ],
)
def test_pdk_stream_out_scripts_reject_bad_entries(tmp_path, entry, message):
    with pytest.raises(FatalRtlBuddyError, match=message):
        PdkConfig(
            PdkConfigFile(name="p", seal_ring=entry), str(tmp_path / "root_config.yaml")
        )


# --- flow script ------------------------------------------------------------


def _pad_pdk(tmp_path, **fields) -> PdkConfig:
    base = dict(
        pin_layers=PdkPinLayersFile(horizontal="M3", vertical="M2"),
        name="chip_pdk",
        site="core",
        corners={"tt": "pdk/tt.lib"},
        tech_lef="pdk/tech.lef",
        macro_lef=["pdk/cells.lef", "pdk/pads.lef"],
        tie_hi="TIEH/Z",
        tie_lo="TIEL/ZN",
        pad_ring=_pdk_ring(
            fake_sites={"IO": [0.1, 355], "COR": [355, 355]},
            fill_cells=["fill10", "fill1"],
            bond_terminals=["bi/PAD", "dvdd/DVDD"],
            edge_spacing=26,
            spacing_step=1,
        ),
    )
    base.update(fields)
    return PdkConfig(PdkConfigFile(**base), str(tmp_path / "root_config.yaml"))


def _render(tmp_path, pdk) -> str:
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    platform = PnrPlatformConfig(
        PnrPlatformConfigFile(name="chip_tt", pdk="chip_pdk"), lambda _: pdk
    )
    pnr_cfg = PnrConfig(
        name="chip",
        desc="chip",
        tool="openroad",
        synth_name="s",
        synth_suite_path=str(tmp_path / "synth.yaml"),
        constraints=str(tmp_path / "chip.sdc"),
        platform="chip_tt",
        floorplan=PnrFloorplan(
            utilization=None,
            aspect=1.0,
            core_margin=1.0,
            die_area=(0, 0, 1000, 1000),
            core_area=(400, 400, 600, 600),
            pad_ring=PnrPadRing(south=("p0", "bidir[0].pad"), north=("p1",)),
        ),
        _reglvl=1000,
        tool_overrides=None,
    )
    synth = MagicMock()
    synth.get_top.return_value = "chip_top"
    pnr_cfg.resolve_synth_cfg = MagicMock(return_value=synth)
    backend = OpenRoadPnr(
        name="chip/openroad",
        pnr_cfg=pnr_cfg,
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )
    return Path(backend._write_script(platform, pnr_cfg.get_floorplan())).read_text()


def test_fake_sites_follow_the_technology_lef_and_precede_the_pad_lefs(tmp_path):
    text = _render(tmp_path, _pad_pdk(tmp_path))
    sites = text.index("make_fake_io_site -name {IO} -width 0.1 -height 355")
    assert "make_fake_io_site -name {COR} -width 355 -height 355" in text
    assert text.index("read_lef     $TECH_LEF") < sites
    assert sites < text.index("read_lef     $MACRO_LEF")
    assert sites < text.index("pdk/pads.lef")


def test_the_pad_ring_is_placed_after_the_floorplan_and_before_tie_cells(tmp_path):
    text = _render(tmp_path, _pad_pdk(tmp_path))
    place = text.index("rb::pad_ring::place [dict create south {p0 bidir[0].pad}")
    assert text.index("initialize_floorplan") < place
    assert place < text.index('puts ">>> Tie cells"')
    assert (
        "[dict create io_site {IO} corner_site {COR} corner {cor} fill {fill10 fill1} "
        "edge 26 step 1]"
    ) in text


def test_without_a_grid_bond_terminals_replace_place_pins(tmp_path):
    text = _render(tmp_path, _pad_pdk(tmp_path))
    assert "place_pins -hor_layers" not in text
    terminals = text.index("rb::pad_ring::terminals [dict create south")
    assert "[dict create {bi} {PAD} {dvdd} {DVDD}]" in text
    assert text.rindex("rb::global_connect\n", 0, terminals) > text.index(
        "rb::pad_ring::place"
    )
    assert text.index('puts ">>> IO pin placement"') < terminals
    assert terminals < text.index("global_placement -density")


def test_with_a_grid_bond_terminals_follow_its_rules_and_precede_pdngen(tmp_path):
    (tmp_path / "pdn.tcl").write_text("")
    text = _render(tmp_path, _pad_pdk(tmp_path, pdn_config="pdn.tcl"))
    assert "place_pins -hor_layers" not in text
    assert text.count("rb::pad_ring::terminals [dict create south") == 1
    terminals = text.index("rb::pad_ring::terminals [dict create south")
    assert text.index(f"source {tmp_path / 'pdn.tcl'}") < terminals
    assert terminals < text.index("pdngen\n")
    assert text.rindex("rb::global_connect\n", 0, terminals) > text.index(
        "rb::pad_ring::place"
    )


def test_pdk_pad_ring_names_with_brackets_stay_literal_in_tcl(tmp_path):
    pdk = _pad_pdk(
        tmp_path,
        pad_ring=_pdk_ring(
            io_site="IO[0]", corner="cor[x]", bond_terminals=["bi[1]/PAD[0]"]
        ),
    )
    ring = pdk.get_pad_ring()
    fp = MagicMock(pad_ring=PnrPadRing(south=("p0",)))
    place = pnr_openroad._pad_ring_block(fp, pdk).splitlines()[-1]
    config = place[place.index("[dict create io_site") :]
    assert _tcl(f"set result [dict get {config} io_site]") == ring.io_site
    assert _tcl(f"set result [dict get {config} corner]") == ring.corner
    terminals = pnr_openroad._pad_ring_terminals_block(fp, pdk).splitlines()[-1]
    terminals = terminals[terminals.rindex("[dict create") :]
    assert _tcl(f"set result [dict get {terminals} bi\\[1\\]]") == "PAD[0]"


def test_an_unset_spacing_step_is_the_io_site_width(tmp_path):
    pdk = _pad_pdk(tmp_path, pad_ring=_pdk_ring())
    assert "edge 0 step {}]" in _render(tmp_path, pdk)


def test_a_pdk_without_a_pad_ring_renders_no_pad_tcl(tmp_path):
    from test_pnr_floorplan_controls import _render as render_plain

    text = render_plain(tmp_path)
    assert "make_fake_io_site" not in text
    assert "rb::pad_ring" not in text
    assert "place_pins -hor_layers" in text


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"seal_ring": True}, "seal-ring needs the PDK's seal-ring entry"),
        ({"metal_fill": True}, "metal-fill needs the PDK's metal-fill entry"),
        ({}, "floorplan.pad-ring needs the PDK's pad-ring entry"),
    ],
)
def test_setup_names_a_missing_pdk_entry(tmp_path, fields, message):
    cfg = _run(tmp_path, **fields)
    pdk = _pad_pdk(tmp_path) if fields else _pad_pdk(tmp_path, pad_ring=None)
    assert message in pnr_openroad._pad_ring_setup_problem(cfg, pdk)


# --- routed check -----------------------------------------------------------


def test_the_routed_check_compares_pads_with_the_def(tmp_path):
    log = (
        "RB-FLOORPLAN-DBU: 2000\n"
        "RB-FLOORPLAN-PAD: 821000 52000 MY bidir\\[0\\].pad\n"
        "RB-FLOORPLAN-PAD: 52000 1000 R90 p1\n"
    )
    tags = pnr_placement_check.parse_tags(log)
    assert tags.pads == {
        "bidir\\[0\\].pad": (821000, 52000, "MY"),
        "p1": (52000, 1000, "R90"),
    }
    def_path = tmp_path / "chip_top.def"
    def_path.write_text(
        "UNITS DISTANCE MICRONS 2000 ;\n"
        "COMPONENTS 2 ;\n"
        "    - bidir\\[0\\].pad bi + FIXED ( 821000 52000 ) FN ;\n"
        "    - p1 bi + FIXED ( 52000 2000 ) W ;\n"
        "END COMPONENTS\n"
    )
    problems = pnr_placement_check.check_routed_def(tags, str(def_path))
    assert problems == [
        "pad p1 is at (52000, 2000) W in the routed DEF, not (52000, 1000) W "
        "as the floorplan placed it (DEF units)"
    ]


# --- stream-out -------------------------------------------------------------

_DEF_WITH_DIE = (
    "VERSION 5.8 ;\nDESIGN chip_top ;\nUNITS DISTANCE MICRONS 2000 ;\n"
    "DIEAREA ( 0 0 ) ( 3872000 5062000 ) ;\nEND DESIGN\n"
)


def test_the_die_size_comes_from_the_def(tmp_path):
    path = tmp_path / "a.def"
    path.write_text(_DEF_WITH_DIE)
    assert pnr_openroad.read_def_die_size(str(path)) == (1936.0, 2531.0)
    path.write_text("DESIGN a ;\n")
    assert pnr_openroad.read_def_die_size(str(path)) is None


def _steps_backend(tmp_path, monkeypatch, *, mode="strict", fail=None):
    scripts = tmp_path / "scripts"
    _touch(scripts / "seal.py", scripts / "fill.rb", tmp_path / "pdk/layers.map")
    pdk = _make_stream_pdk(
        tmp_path,
        seal_ring=GdsScriptFile(script="scripts/seal.py"),
        metal_fill=GdsScriptFile(script="scripts/fill.rb", defines={"threads": 2}),
        klayout_layer_map="pdk/layers.map",
    )
    backend, artefacts = _export_backend(tmp_path, monkeypatch, mode=mode, pdk=pdk)
    backend.pnr_cfg.seal_ring = True
    backend.pnr_cfg.metal_fill = True
    (artefacts / "chip_top.def").write_text(_DEF_WITH_DIE)
    stream = _fake_klayout(backend, "chip_top")
    seen: list[list[str]] = []

    def _stream(cmd, **kwargs):
        seen.append(list(cmd))
        return stream(cmd, **kwargs)

    def _step(cmd, *, stdout, stderr, cwd):
        cmd = list(cmd)
        seen.append(cmd)
        assert cwd == str(artefacts) and stderr == subprocess.STDOUT
        script = cmd[cmd.index("-r") + 1]
        rd = dict(a.split("=", 1) for a in cmd if "=" in a)
        stdout.write(f"ran {Path(script).name}\n")
        if fail is not None and script.endswith(fail):
            return ManagedProcessResult(returncode=1)
        data = Path(rd["input"]).read_bytes()
        Path(rd["output"]).write_bytes(data + Path(script).name.encode())
        return ManagedProcessResult(returncode=0)

    monkeypatch.setattr(pnr_openroad.subprocess, "run", _stream)
    monkeypatch.setattr(pnr_openroad, "run_managed_process", _step)
    platform = MagicMock()
    platform.get_pdk.return_value = pdk
    return backend, artefacts, platform, seen, pdk


def rd_output(cmd: list[str]) -> str:
    return next(a.split("=", 1)[1] for a in cmd if a.startswith("output="))


def test_seal_ring_then_metal_fill_rewrite_the_streamed_gds(tmp_path, monkeypatch):
    backend, artefacts, platform, seen, pdk = _steps_backend(tmp_path, monkeypatch)

    export = backend.export_layout(platform, "chip_top")

    assert export.status == "complete" and export.delivered
    assert export.gds_steps == {"seal-ring": "added", "metal-fill": "added"}
    assert export.result_fields()["gds_seal_ring"] == "added"
    gds = artefacts / "chip_top.gds"
    assert gds.read_bytes() == _GDS_BYTES + b"seal.py" + b"fill.rb"
    stream, seal, fill = seen
    assert f"layer_map={pdk.get_klayout_layer_map()}" in stream
    assert seal[:4] == [seal[0], "-b", "-r", str(tmp_path / "scripts/seal.py")]
    assert "die_width=1936" in seal and "die_height=2531" in seal
    assert f"input={gds}" in seal
    assert "threads=2" in fill and "threads=2" not in seal
    assert rd_output(seal) == str(artefacts / "chip_top.seal-ring.tmp.gds")
    assert (artefacts / "klayout.metal-fill.log").read_text() == "ran fill.rb\n"
    assert not list(artefacts.glob("*.tmp.gds"))


def test_a_failed_step_keeps_the_gds_incomplete_in_preview(tmp_path, monkeypatch):
    backend, artefacts, platform, seen, _pdk = _steps_backend(
        tmp_path, monkeypatch, mode="preview", fail="fill.rb"
    )

    export = backend.export_layout(platform, "chip_top")

    assert export.status == "incomplete"
    assert export.gds_steps == {"seal-ring": "added", "metal-fill": "failed"}
    assert "metal-fill failed: KLayout exited 1" in export.desc
    assert (artefacts / "chip_top.gds").read_bytes() == _GDS_BYTES + b"seal.py"


def test_a_failed_step_removes_the_gds_in_strict(tmp_path, monkeypatch):
    backend, artefacts, platform, seen, _pdk = _steps_backend(
        tmp_path, monkeypatch, fail="seal.py"
    )

    export = backend.export_layout(platform, "chip_top")

    assert not export.delivered and export.gds_path is None
    assert export.gds_steps == {"seal-ring": "failed"}
    assert len(seen) == 2
    assert not (artefacts / "chip_top.gds").exists()


def test_no_steps_run_unless_the_run_asks(tmp_path, monkeypatch):
    backend, artefacts, platform, seen, _pdk = _steps_backend(tmp_path, monkeypatch)
    backend.pnr_cfg.seal_ring = False
    backend.pnr_cfg.metal_fill = False

    export = backend.export_layout(platform, "chip_top")

    assert export.gds_steps == {} and len(seen) == 1
    assert export.result_fields()["gds_metal_fill"] is None


@pytest.mark.parametrize("key", ["seal_ring", "metal_fill"])
def test_an_export_names_a_missing_pdk_step_as_a_setup_failure(
    tmp_path, monkeypatch, key
):
    backend, artefacts = _export_backend(tmp_path, monkeypatch, mode="strict")
    setattr(backend.pnr_cfg, key, True)
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", _fake_klayout(backend, "demo_top")
    )

    res = backend.export_only().results

    assert res["result"] == "FAIL"
    assert res["fail_stage"] == "setup"
    step = key.replace("_", "-")
    assert f"{step} needs the PDK's {step} entry" in res["desc"]
    assert not (artefacts / "demo_top.gds").exists()


def test_a_step_without_a_pdk_script_fails_the_step(tmp_path, monkeypatch):
    backend, artefacts, platform, seen, pdk = _steps_backend(
        tmp_path, monkeypatch, mode="preview"
    )
    pdk._seal_ring = None

    export = backend.export_layout(platform, "chip_top")

    assert export.status == "incomplete"
    assert export.gds_steps == {"seal-ring": "failed"}
    assert "seal-ring failed: PDK 'nangate45' has no seal-ring entry" in export.desc
    assert len(seen) == 1
