"""Tests for `global-route-repair`, `post-route-repair` and `mode: probe`.

Configuration is read through the platform and run readers; flows are rendered by the
OpenROAD backend; post-route rounds and probes run under the stub OpenROAD harness of
`test_pnr_checkpoints`, extended to report a slack per round.
"""

import json
import logging
import os
import re
from dataclasses import replace
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from tcl_eval import _tcl_eval
from test_pnr_checkpoints import (
    _HARNESS,
    _backend,
    _events,
    _pdk,
    _pnr_cfg,
    _runs,
)

from rtl_buddy.config.pdk import PdkConfig, PdkConfigFile, PdkPinLayersFile
from rtl_buddy.config.pnr import (
    CHECKPOINT_STAGES,
    PNR_STAGES,
    PnrConfigFile,
    PnrFloorplanFile,
)
from rtl_buddy.config.pnr_global_route import GlobalRoute
from rtl_buddy.config.pnr_platform import (
    PnrPlatformConfig,
    PnrPlatformConfigFile,
    PnrRoutingLayersFile,
)
from rtl_buddy.config.pnr_repair import (
    HOLD_REPAIR_DROPPED,
    UNSET,
    GlobalRouteRepair,
    PnrMode,
    PostCtsRepair,
    PostRouteRepair,
    PostRouteReroute,
    RepairDesign,
    Reroute,
    WireRc,
    read_global_route_repair,
    read_post_cts_repair,
    read_post_route_repair,
    resolve_global_route_repair,
)
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.logging_utils import _human_message
from rtl_buddy.rtl_buddy import RtlBuddy
from rtl_buddy.tools import pnr_checkpoints, pnr_openroad
from rtl_buddy.tools.pnr_openroad import (
    _DETAILED_ROUTE_CMD,
    _END_INCREMENTAL_CMD,
    _GLOBAL_ROUTE_CMD,
    _global_route_cmd,
    OpenRoadPnr,
)

# -- configuration ---------------------------------------------------------------


def _platform(pdk=None, **kw):
    base = dict(
        name="pl",
        pdk="p",
        cts_buffer="BUF",
        routing_layers=PnrRoutingLayersFile(signal="metal2-metal6", clock="metal4"),
    )
    base.update(kw)
    pdk = pdk or _pdk(Path("/project"))
    return PnrPlatformConfig(PnrPlatformConfigFile(**base), lambda _name: pdk)


def test_no_repair_block_runs_only_the_default_global_route_repair():
    platform = _platform()
    assert platform.get_global_route_repair() == GlobalRouteRepair(
        repair_design=RepairDesign(),
        setup_margin=0.0,
        hold_margin=0.0,
        reroute=Reroute.INCREMENTAL,
    )
    assert platform.get_post_route_repair() is None


def test_a_null_global_route_repair_turns_it_off():
    assert _platform(global_route_repair=None).get_global_route_repair() is None


def test_a_run_without_hold_repair_drops_it_from_the_default():
    assert resolve_global_route_repair(
        "run", [UNSET, HOLD_REPAIR_DROPPED]
    ) == GlobalRouteRepair(
        repair_design=RepairDesign(), setup_margin=0.0, reroute=Reroute.INCREMENTAL
    )


def test_a_platform_block_resolves_with_its_defaults():
    platform = _platform(
        global_route_repair={"setup-margin": 0.1},
        post_route_repair={"repair-design": {}, "hold-margin": 0.02},
    )
    assert platform.get_global_route_repair() == GlobalRouteRepair(
        setup_margin=0.1, reroute=Reroute.INCREMENTAL
    )
    assert platform.get_post_route_repair() == PostRouteRepair(
        repair_design=RepairDesign(),
        hold_margin=0.02,
        rounds=1,
        margin_step=0.0,
        reroute=PostRouteReroute.ECO,
    )


def test_a_run_overrides_the_platform_field_by_field():
    platform = _platform(
        global_route_repair={
            "repair-design": {"slew-margin": 20, "cap-margin": 10},
            "setup-margin": 0.1,
            "hold-margin": 0.05,
        },
        post_route_repair={
            "setup-margin": 0.1,
            "rounds": 2,
            "margin-step": 0.05,
            "reroute": "full",
        },
    )
    run_gr = read_global_route_repair(
        "run",
        {"repair-design": {"cap-margin": 30}, "hold-margin": None, "reroute": "full"},
    )
    run_pr = read_post_route_repair("run", {"rounds": 4, "reroute": "eco"})

    resolved = platform.with_run_repairs(run_gr, run_pr, UNSET, "r")

    assert resolved.get_global_route_repair() == GlobalRouteRepair(
        repair_design=RepairDesign(slew_margin=20.0, cap_margin=30.0),
        setup_margin=0.1,
        hold_margin=None,
        reroute=Reroute.FULL,
    )
    assert resolved.get_post_route_repair() == PostRouteRepair(
        setup_margin=0.1, rounds=4, margin_step=0.05, reroute=PostRouteReroute.ECO
    )
    # The platform keeps its own.
    assert platform.get_global_route_repair().hold_margin == 0.05
    assert platform.get_post_route_repair().rounds == 2


def test_a_run_turns_a_platform_repair_off_with_null_and_on_without_one():
    platform = _platform(global_route_repair={"hold-margin": 0.0})
    off = platform.with_run_repairs(
        None, read_post_route_repair("run", {"setup-margin": 0.0}), UNSET, "r"
    )
    assert off.get_global_route_repair() is None
    assert off.get_post_route_repair() == PostRouteRepair(setup_margin=0.0)
    alone = platform.with_run_repairs(UNSET, UNSET, UNSET, "r")
    assert alone.get_global_route_repair() == platform.get_global_route_repair()


def test_the_hold_repair_shorthand_is_a_hold_only_global_route_repair():
    platform = _platform(global_route_hold_repair=True)
    assert platform.get_global_route_repair() == GlobalRouteRepair(hold_margin=0.0)


def test_the_shorthand_and_the_block_together_are_refused():
    with pytest.raises(FatalRtlBuddyError) as exc:
        _platform(global_route_hold_repair=True, global_route_repair={"hold-margin": 0})
    assert "global-route-hold-repair" in str(exc.value)
    assert "global-route-repair" in str(exc.value)
    assert "'pl'" in str(exc.value)


def test_a_block_that_repairs_nothing_is_refused_where_a_run_uses_it():
    platform = _platform(post_route_repair={"rounds": 1})
    with pytest.raises(
        FatalRtlBuddyError,
        match="pnr run 'r' on platform 'pl': post-route-repair repairs nothing",
    ):
        platform.with_run_repairs(UNSET, UNSET, UNSET, "r")
    with pytest.raises(FatalRtlBuddyError, match="pnr platform 'pl': post-route"):
        platform.get_post_route_repair()
    platform = _platform(global_route_repair={"setup-margin": 0.1})
    with pytest.raises(FatalRtlBuddyError, match="global-route-repair repairs nothing"):
        platform.with_run_repairs(
            read_global_route_repair("run", {"setup-margin": None}), UNSET, UNSET, "r"
        )


def test_a_partial_platform_block_loads_and_a_run_completes_it():
    platform = _platform(
        global_route_repair={"reroute": "full"},
        post_route_repair={"rounds": 3, "margin-step": 0.05},
    )
    resolved = platform.with_run_repairs(
        read_global_route_repair("run", {"hold-margin": 0.01}),
        read_post_route_repair("run", {"setup-margin": 0.1}),
        UNSET,
        "r",
    )
    assert resolved.get_global_route_repair() == GlobalRouteRepair(
        hold_margin=0.01, reroute=Reroute.FULL
    )
    assert resolved.get_post_route_repair() == PostRouteRepair(
        setup_margin=0.1, rounds=3, margin_step=0.05
    )


def test_a_root_config_with_a_partial_platform_block_loads(minimal_project):
    from test_config_pnr_unknown_keys import PDK_ALL, _with_root_blocks

    from rtl_buddy.config.root import RootConfig

    _with_root_blocks(
        minimal_project,
        [PDK_ALL],
        [
            {
                "name": "pl1",
                "pdk": "pdk1",
                "corner": "typ",
                "cts-buffer": "b",
                "routing-layers": {"signal": "m2-m6", "clock": "m4"},
                "global-route-repair": {"reroute": "full"},
                "post-route-repair": {"rounds": 3, "margin-step": 0.05},
            }
        ],
    )

    cfg = RootConfig(name="partial")

    assert sorted(cfg.pnr_platform_cfgs) == ["pl1"]


def test_several_rounds_need_a_margin():
    platform = _platform(post_route_repair={"repair-design": {}, "rounds": 2})
    with pytest.raises(
        FatalRtlBuddyError,
        match="post-route-repair.rounds is 2, but the block sets no setup-margin",
    ):
        platform.with_run_repairs(UNSET, UNSET, UNSET, "r")
    one = _platform(post_route_repair={"repair-design": {}})
    assert one.get_post_route_repair().sides() == ()
    both = _platform(post_route_repair={"hold-margin": 0, "rounds": 2})
    assert both.get_post_route_repair().sides() == ("hold",)


@pytest.mark.parametrize(
    "block, words",
    [
        ({"setup-margin": -0.1}, "setup-margin must be a number >= 0"),
        ({"hold-margin": "x"}, "hold-margin must be a number"),
        ({"hold-margin": True}, "hold-margin must be a number"),
        (
            {"repair-design": {"slew-margin": 150}},
            "slew-margin must be a number from 0",
        ),
        (
            {"repair-design": {"max-wire-length": 0}},
            "max-wire-length must be a positive",
        ),
        ({"repair-design": 3}, "repair-design must be a mapping"),
        ({"setup-margin": 0, "rounds": 0}, "rounds must be a positive integer"),
        ({"setup-margin": 0, "rounds": 1.5}, "rounds must be a positive integer"),
        ({"setup-margin": 0, "margin-step": None}, "margin-step must be a number"),
        (
            {"setup-margin": 0, "margin-step": -1},
            r"margin-step must be a number >= 0, got -1$",
        ),
    ],
)
def test_a_bad_post_route_value_is_refused_naming_the_key(block, words):
    with pytest.raises(FatalRtlBuddyError, match=words):
        _platform(post_route_repair=block)


def test_a_bad_reroute_is_refused():
    with pytest.raises(
        FatalRtlBuddyError, match="reroute must be one of incremental, full"
    ):
        _platform(global_route_repair={"hold-margin": 0, "reroute": "partial"})
    with pytest.raises(
        FatalRtlBuddyError,
        match="post-route-repair.reroute must be one of eco, full, got 'incremental'",
    ):
        _platform(post_route_repair={"hold-margin": 0, "reroute": "incremental"})
    with pytest.raises(FatalRtlBuddyError, match="got None"):
        _platform(post_route_repair={"hold-margin": 0, "reroute": None})


def test_post_route_margins_step_each_round_after_the_first():
    repair = PostRouteRepair(
        setup_margin=0.1, hold_margin=None, rounds=3, margin_step=0.05
    )
    assert [repair.margins(r) for r in (1, 2, 3)] == [
        (0.1, None),
        (0.15, None),
        (0.2, None),
    ]


def test_mode_defaults_to_closure_and_rejects_others(tmp_path):
    def _run(**kw):
        return PnrConfigFile(
            floorplan=PnrFloorplanFile(utilization=0.55),
            name="r",
            desc="r",
            synth="s",
            synth_path="synth.yaml",
            platform="p",
            **kw,
        ).initialise(str(tmp_path))

    assert _run().get_mode() is PnrMode.CLOSURE
    assert _run(mode="probe").get_mode() is PnrMode.PROBE
    with pytest.raises(FatalRtlBuddyError, match="mode must be one of closure, probe"):
        _run(mode="explore")
    with pytest.raises(FatalRtlBuddyError, match="cannot be harden: true"):
        _run(mode="probe", harden=True)


@pytest.mark.parametrize(
    "checkpoints",
    [
        ["floorplan", "place", "cts", "global_route", "detailed_route"],
        list(CHECKPOINT_STAGES),
        True,
    ],
)
def test_stages_accept_every_checkpoint_with_or_without_post_route_repair(
    tmp_path, checkpoints
):
    run = PnrConfigFile(
        floorplan=PnrFloorplanFile(utilization=0.55),
        name="r",
        desc="r",
        synth="s",
        synth_path="synth.yaml",
        platform="p",
        stages=True,
        checkpoints=checkpoints,
    ).initialise(str(tmp_path))
    assert run.get_checkpoints() == CHECKPOINT_STAGES


def test_stages_refuse_a_partial_checkpoint_list(tmp_path):
    with pytest.raises(FatalRtlBuddyError, match="writes every stage checkpoint"):
        PnrConfigFile(
            floorplan=PnrFloorplanFile(utilization=0.55),
            name="r",
            desc="r",
            synth="s",
            synth_path="synth.yaml",
            platform="p",
            stages=True,
            checkpoints=["cts", "global_route"],
        ).initialise(str(tmp_path))


# -- rendering -------------------------------------------------------------------


def _render(tmp_path, platform, *, ps_per_unit=1.0, **overrides) -> str:
    """The one-session `pnr.tcl` `platform` and the run's `overrides` render, with checkpoints armed (`checkpoints: []`)."""
    pnr_cfg = replace(_pnr_cfg(tmp_path, ()), **overrides)
    pnr_cfg.resolve_synth_cfg = MagicMock(
        return_value=MagicMock(get_top=lambda: "demo_top", get_name=lambda: "s")
    )
    backend = OpenRoadPnr("demo/openroad", pnr_cfg, str(tmp_path), MagicMock())
    backend._ps_per_unit = ps_per_unit
    backend._ckpt_run_dir = str(tmp_path / "ck" / "run")
    os.makedirs(backend._ckpt_run_dir, exist_ok=True)
    return Path(backend._write_script(platform, pnr_cfg.get_floorplan())).read_text()


def _real_platform(tmp_path, **kw):
    return _platform(_pdk(tmp_path), **kw)


#: The flow template's post-CTS repair before `post_cts_repair` replaced it.
_BASE_POST_CTS = (
    "\n"
    'puts ">>> Post-CTS timing repair"\n'
    "estimate_parasitics -placement\n"
    "{{ setup_repair }}repair_timing -hold\n"
    "\n"
)


def _base_template(template: str) -> str:
    """The flow template as it was before the repair knobs: the post-CTS repair written out, and the global-route hold repair's placeholder."""
    assert template.count("{{ post_cts_repair }}\n") == 1
    assert template.count("{{ global_route_repair }}") == 1
    return template.replace("{{ post_cts_repair }}\n", _BASE_POST_CTS).replace(
        "{{ global_route_repair }}", "{{ global_route_hold_repair }}"
    )


#: What `global-route-hold-repair: true` filled the global-route hold repair's placeholder with.
_BASE_HOLD_REPAIR = (
    'puts ">>> Post-global-route hold repair"\n'
    "estimate_parasitics -global_routing\n"
    "repair_timing -hold\n"
    "global_route -start_incremental\n"
    "detailed_placement\n"
    "global_route -end_incremental -congestion_report_file $CONGESTION_RPT -verbose\n"
    "check_placement -verbose\n"
)


@pytest.mark.parametrize("hold_shorthand", [False, True])
@pytest.mark.parametrize("setup_repair", [False, True])
@pytest.mark.parametrize("kind", ["one session", "checkpoints", "stages"])
def test_a_flow_without_repair_knobs_is_the_template_as_before(
    tmp_path, monkeypatch, kind, setup_repair, hold_shorthand
):
    """Without the new knobs (the default global-route repair turned off unless `global-route-hold-repair: true` replaces it, and one setup repair call), every script a run writes is the earlier template's render, whole."""
    platform = _real_platform(
        tmp_path,
        setup_repair_calls=1,
        post_cts_setup_repair=setup_repair,
        global_route_hold_repair=hold_shorthand,
        **({} if hold_shorthand else {"global_route_repair": None}),
    )

    def _write(base: bool) -> dict[str, str]:
        pnr_cfg = _pnr_cfg(
            tmp_path,
            CHECKPOINT_STAGES if kind == "checkpoints" else None,
            stages=kind == "stages",
        )
        pnr_cfg.resolve_synth_cfg = MagicMock(
            return_value=MagicMock(get_top=lambda: "demo_top", get_name=lambda: "s")
        )
        backend = OpenRoadPnr("demo/openroad", pnr_cfg, str(tmp_path), MagicMock())
        backend._ps_per_unit = 1.0
        if kind != "one session":
            backend._ckpt_run_dir = str(tmp_path / "ck" / "run")
            os.makedirs(backend._ckpt_run_dir, exist_ok=True)
        if base:
            template = _base_template(backend._load_template())
            monkeypatch.setattr(backend, "_load_template", lambda: template)
            render = backend._render
            # The repair starts with the stage's timing event wherever checkpoints are armed.
            timing = "rb::ckpt::stage_timing global_route before_repair\n"
            filled = {
                "setup_repair": "repair_timing -setup\n" if setup_repair else "",
                # The repair runs only where the core has rows.
                "global_route_hold_repair": (
                    "if {[rb::has_rows]} {\n"
                    + (timing if kind != "one session" else "")
                    + _BASE_HOLD_REPAIR
                    + "}\n"
                    if hold_shorthand
                    else ""
                ),
            }
            monkeypatch.setattr(
                backend, "_render", lambda text, subs: render(text, {**subs, **filled})
            )
        script = Path(backend._write_script(platform, pnr_cfg.get_floorplan()))
        written = {"pnr.tcl": script.read_text()}
        if backend._ckpt_run_dir:
            for path in sorted(Path(backend._ckpt_run_dir).glob("*.tcl")):
                written[path.name] = path.read_text()
        return written

    now = _write(base=False)
    before = _write(base=True)

    assert now == before
    assert len(now) == (7 if kind == "stages" else 1)


def test_the_template_runs_the_commands_a_repair_runs_again():
    template = files("rtl_buddy.pnr").joinpath("flow.tcl.template").read_text()
    assert "{{ global_route_cmd }}" in template
    assert _global_route_cmd(GlobalRoute()) == _GLOBAL_ROUTE_CMD
    assert _DETAILED_ROUTE_CMD in template


@pytest.mark.parametrize(
    "ps_per_unit, setup, hold, unit",
    [(1.0, "200", "50", "1ps"), (1000.0, "0.2", "0.05", "1ns")],
)
def test_global_route_repair_passes_margins_in_the_liberty_unit(
    tmp_path, ps_per_unit, setup, hold, unit
):
    platform = _real_platform(
        tmp_path,
        global_route_repair={
            "repair-design": {"slew-margin": 20, "max-wire-length": 500},
            "setup-margin": 0.2,
            "hold-margin": 0.05,
        },
    )
    text = _render(tmp_path, platform, ps_per_unit=ps_per_unit)
    assert (
        _GLOBAL_ROUTE_CMD
        + "if {[rb::has_rows]} {\n"
        + files("rtl_buddy.pnr").joinpath("setup_repair.tcl").read_text()
        + "rb::ckpt::stage_timing global_route before_repair\n"
        'puts ">>> Global-route repair (reroute incremental)"\n'
        "estimate_parasitics -global_routing\n"
        'puts ">>> Global-route repair: repair_design -slew_margin 20 '
        '-max_wire_length 500"\n'
        "repair_design -slew_margin 20 -max_wire_length 500\n"
        'puts ">>> Global-route repair: legalize after repair_design"\n'
        "global_route -start_incremental\n"
        "detailed_placement\n" + _END_INCREMENTAL_CMD + "check_placement -verbose\n"
        f'puts ">>> Global-route repair: repair_timing -setup -setup_margin {setup} '
        f'(setup margin 0.2 ns in Liberty time unit {unit})"\n'
        f"rb::setup::repair {{global_route}} {{}} 3 {setup} {{Global-route repair: }} "
        f"{{repair_timing -setup -setup_margin {setup}}}\n"
        f'puts ">>> Global-route repair: repair_timing -hold -hold_margin {hold} '
        f"-setup_margin {setup} (hold margin 0.05 ns, setup margin 0.2 ns in Liberty "
        f'time unit {unit})"\n'
        f"repair_timing -hold -hold_margin {hold} -setup_margin {setup}\n"
        "global_route -start_incremental\n"
        "detailed_placement\n" + _END_INCREMENTAL_CMD + "check_placement -verbose\n"
        "}\n"
    ) in text
    # The global-route checkpoint is taken after the repair.
    assert text.index(
        "check_placement -verbose\n", text.index("Global-route repair")
    ) < (text.index(">>> Detail route"))


@pytest.mark.parametrize(
    "block, hold_line",
    [
        (
            {"setup-margin": 0.2, "hold-margin": 0},
            "repair_timing -hold -setup_margin 200 (hold margin 0 ns, setup margin "
            "0.2 ns in Liberty time unit 1ps)",
        ),
        (
            {"setup-margin": 0, "hold-margin": 0.05},
            "repair_timing -hold -hold_margin 50 (hold margin 0.05 ns, setup margin "
            "0 ns in Liberty time unit 1ps)",
        ),
        (
            {"setup-margin": 0, "hold-margin": 0},
            "repair_timing -hold (hold margin 0 ns, setup margin 0 ns)",
        ),
        (
            {"hold-margin": 0.05},
            "repair_timing -hold -hold_margin 50 (hold margin "
            "0.05 ns in Liberty time unit 1ps)",
        ),
    ],
)
def test_the_hold_repair_keeps_a_set_setup_margin(tmp_path, block, hold_line):
    text = _render(tmp_path, _real_platform(tmp_path, global_route_repair=block))
    command = hold_line.split(" (")[0]
    assert f'puts ">>> Global-route repair: {hold_line}"\n{command}\n' in text


def test_a_hold_only_block_without_a_margin_renders_as_the_shorthand(tmp_path):
    shorthand = _render(
        tmp_path, _real_platform(tmp_path, global_route_hold_repair=True)
    )
    block = _render(
        tmp_path, _real_platform(tmp_path, global_route_repair={"hold-margin": 0})
    )
    assert block == shorthand
    assert _BASE_HOLD_REPAIR in shorthand
    assert "Global-route repair" not in shorthand


def test_a_full_reroute_routes_again_after_legalizing(tmp_path):
    platform = _real_platform(
        tmp_path, global_route_repair={"setup-margin": 0, "reroute": "full"}
    )
    text = _render(tmp_path, platform)
    assert (
        'puts ">>> Global-route repair: repair_timing -setup (setup margin 0 ns)"\n'
        "rb::setup::repair {global_route} {} 3 0 {Global-route repair: } "
        "{repair_timing -setup}\n"
        "detailed_placement\n"
        "check_placement -verbose\n"
        'puts ">>> Global-route repair: global route"\n' + _GLOBAL_ROUTE_CMD
    ) in text
    assert "-start_incremental" not in text


def test_a_run_repair_overrides_the_platform_in_the_flow(tmp_path):
    platform = _real_platform(tmp_path, global_route_hold_repair=True)
    gr = read_global_route_repair("run", {"setup-margin": 0.1})
    text = _render(tmp_path, platform.with_run_repairs(gr, UNSET, UNSET, "r"))
    setup = text.index("{repair_timing -setup -setup_margin 100}\n")
    assert setup < text.index("repair_timing -hold -setup_margin 100\n", setup)


def test_a_probe_skips_timing_repair_and_stops_after_global_route(tmp_path):
    platform = _real_platform(
        tmp_path,
        post_cts_setup_repair=True,
        global_route_repair={"hold-margin": 0.1},
        post_route_repair={"setup-margin": 0.1},
    )
    text = _render(tmp_path, platform, mode=PnrMode.PROBE)
    assert not re.search(r"^repair_timing", text, re.MULTILINE)
    assert 'puts ">>> Post-CTS timing repair: skipped (mode: probe)"' in text
    assert 'puts ">>> Global-route repair: skipped (mode: probe)"' in text
    # Electrical repair and legalization still run.
    assert "\nrepair_design\n" in text
    assert "repair_tie_fanout" in text
    assert text.count("detailed_placement") >= 2
    assert "rb::ckpt::stage_end global_route stop" in text
    assert (
        "detailed_route" not in text.split("rb::ckpt::stage_end global_route stop")[1]
    )
    assert pnr_openroad.STOPPED_MARKER + "global_route" in text


# -- runs under the stub harness -------------------------------------------------

# Round k's extraction session reports round k's setup and hold worst slack
# (round 0 is the detailed route) from `RB_STUB_SETUP` and `RB_STUB_HOLD` (one
# value per round from round 0, in the Liberty unit; hold defaults to 0, a
# missing setup value is not reported), and each corner's from
# `RB_STUB_SETUP_<corner>` and `RB_STUB_HOLD_<corner>`; their total negative
# slack likewise from `RB_STUB_TNS` (default -1.5) and `RB_STUB_TNS_HOLD`
# (default 0), and `RB_STUB_TNS_<corner>`, `RB_STUB_TNS_HOLD_<corner>`. `RB_STUB_DRC` lists the
# rounds whose detailed route reports a violation (0: the flow's detailed
# route); `RB_STUB_RSZ0074=<round>` makes that round's `repair_timing` fail as
# OpenROAD's does without usable routes; `RB_STUB_REPAIR_FAIL=<round>` makes
# that round's `remove_fillers` fail; `RB_STUB_ERROR=<round>` prints an
# `[ERROR` line in that round's extraction. `repair_timing` and
# `detailed_route` log what `design_is_routed` answers them. `RB_STUB_SLEW` and
# `RB_STUB_CAP` give each round's max-slew and max-capacitance violators over
# every corner (one count per round from round 0; unset, the count fails), and
# `RB_STUB_SLEW_<corner>` and `RB_STUB_CAP_<corner>` the `report_check_types`
# violators of that corner. A round's `write_spef` writes its SPEF.
# `RB_STUB_EXTRACTED` is the report of a `report_check_types -verbose`
# without `-net`; with it set, `RB_STUB_ESTIMATED` lists `{check pin scene
# limit value}` rows that one with `-net` reports for the net's pins at its
# `-corner` (every scene without one), `RB_STUB_NETS` maps a pin to its net
# (default `net_<pin>`), a name without `/` is a port, and `RB_STUB_CLOCK`,
# `RB_STUB_CONSTANT` and `RB_STUB_DONT_TOUCH` list clock pins, constant-driven
# nets and dont_touch nets.
_ROUND_STUBS = r"""
proc design_is_routed {args} { return 1 }
proc rb_round {} {
    global argv
    if {[regexp {\.r(\d+)\.(extract|repair)\.tcl$} [lindex $argv 0] -> round]} {
        return $round
    }
    return ""
}
proc rb_slack {var {default ""}} {
    global env
    if {![info exists env($var)]} { return $default }
    return [lindex $env($var) [rb_round]]
}
proc rb_stub_round {var} {
    global env
    return [expr {[info exists env($var)] && $env($var) eq [rb_round]}]
}
proc report_worst_slack {args} {
    global env
    if {[rb_round] eq "" || ![info exists env(RB_STUB_SETUP)]} { return }
    if {[lsearch $args -max] >= 0} {
        puts "worst slack max [rb_slack RB_STUB_SETUP]"
    } else {
        puts "worst slack min [rb_slack RB_STUB_HOLD 0.0]"
    }
}
namespace eval sta {}
set sta_report_default_digits 2
proc sta::find_scene {name} { return $name }
proc sta::format_time {value digits} { return $value }
proc sta::worst_slack_scene {scene min_max} {
    set kind [expr {$min_max eq "max" ? "SETUP" : "HOLD"}]
    return [rb_slack RB_STUB_${kind}_$scene 0.0]
}
proc sta::total_negative_slack_scene_cmd {scene min_max} {
    set kind [expr {$min_max eq "max" ? "" : "_HOLD"}]
    return [rb_slack RB_STUB_TNS${kind}_$scene 0.0]
}
proc report_tns {args} {
    if {[rb_round] eq ""} { return }
    if {[rb_stub_round RB_STUB_ERROR]} {
        puts "\[ERROR STA-0001\] stub"
    }
    if {[lsearch $args -min] >= 0} {
        puts "tns min [rb_slack RB_STUB_TNS_HOLD 0.0]"
    } else {
        puts "tns max [rb_slack RB_STUB_TNS -1.5]"
    }
}
proc write_spef {path} {
    if {[rb_round] ne ""} { rb_write $path "spef r[rb_round]" }
}
proc rb_violators {var} {
    global env
    if {[rb_round] eq "" || ![info exists env($var)]} { error "stub: no $var" }
    return [rb_slack $var]
}
proc sta::max_slew_violation_count {} { rb_violators RB_STUB_SLEW }
proc sta::max_capacitance_violation_count {} { rb_violators RB_STUB_CAP }
proc sta::redirect_string_begin {} { set ::rb_redirect "" }
proc sta::redirect_string_end {} { return $::rb_redirect }
if {[info exists env(RB_STUB_EXTRACTED)]} {
    proc rb_list {var} {
        return [expr {[info exists ::env($var)] ? $::env($var) : {}}]
    }
    proc get_pins {args} {
        set name [lindex $args end]
        return [expr {[string first / $name] < 0 ? "" : $name}]
    }
    proc get_nets {args} {
        set pin [lindex $args end]
        set nets [rb_list RB_STUB_NETS]
        return [expr {[dict exists $nets $pin] ? [dict get $nets $pin] : "net_$pin"}]
    }
    proc get_full_name {object} { return $object }
    proc sta::net_driver_pins {net} { return [list drv_$net] }
    proc sta::pin_sim_logic_value {pin} {
        return [expr {[string range $pin 4 end] in [rb_list RB_STUB_CONSTANT] ? 1 : "X"}]
    }
    proc sta::is_clock {pin} { return [expr {$pin in [rb_list RB_STUB_CLOCK]}] }
    proc sta::sta_to_db_net {net} {
        puts "stub: db net $net"
        return [list rb_db_net $net]
    }
    proc rb_db_net {net method} {
        return [expr {$method eq "isDoNotTouch" && $net in [rb_list RB_STUB_DONT_TOUCH]}]
    }
}
proc report_check_types {args} {
    global env
    if {[rb_round] eq ""} { return }
    if {[info exists env(RB_STUB_EXTRACTED)] && [lsearch $args -verbose] >= 0} {
        set i [lsearch $args -net]
        if {$i < 0} {
            append ::rb_redirect $env(RB_STUB_EXTRACTED)
            return
        }
        set net [lindex $args [expr {$i + 1}]]
        set i [lsearch $args -corner]
        set corner [expr {$i < 0 ? "" : [lindex $args [expr {$i + 1}]]}]
        puts "stub: estimate $net $corner"
        foreach check {slew capacitance} {
            append ::rb_redirect "max $check\n\n"
            foreach row [rb_list RB_STUB_ESTIMATED] {
                lassign $row kind pin scene limit value
                if {$kind eq $check && [get_nets $pin] eq $net
                    && ($corner eq "" || $corner eq $scene)} {
                    append ::rb_redirect "$pin $limit $value 0.0 (MET)\n"
                }
            }
        }
        return
    }
    set check [expr {[lsearch $args -max_slew] >= 0 ? "SLEW" : "CAP"}]
    set corner [lindex $args [expr {[lsearch $args -corner] + 1}]]
    for {set i 0} {$i < [rb_slack RB_STUB_${check}_$corner 0]} {incr i} {
        append ::rb_redirect "u$i/A 1.00 2.00 -1.00 (VIOLATED)\n"
    }
}
proc remove_fillers {args} {
    if {[rb_stub_round RB_STUB_REPAIR_FAIL]} {
        puts "\[ERROR STUB-0003\] remove_fillers failed in round [rb_round]"
        error "STUB-0003"
    }
    rb_stub remove_fillers
}
proc repair_timing {args} {
    puts "stub: repair_timing routed [design_is_routed]"
    if {[rb_stub_round RB_STUB_RSZ0074]} {
        puts "\[ERROR RSZ-0074\] Failed to build tree from global routes"
        error "RSZ-0074"
    }
    rb_stub repair_timing
}
proc detailed_route {args} {
    global env
    puts "stub: detailed_route routed [design_is_routed]"
    rb_stub detailed_route
    set round [expr {[rb_round] eq "" ? 0 : [rb_round]}]
    set i [lsearch $args -output_drc]
    if {$i >= 0} {
        set count 0
        if {[info exists env(RB_STUB_DRC)]} {
            foreach item $env(RB_STUB_DRC) {
                lassign [split $item :] at n
                if {$at == $round} { set count [expr {$n eq "" ? 1 : $n}] }
            }
        }
        set text ""
        for {set v 0} {$v < $count} {incr v} {
            append text "violation type: Short\n\tsrcs: net:a net:b\n\tbbox = ($v.0, 2.0) - ($v.1, 2.1) on Layer met1 r$round\n"
        }
        rb_write [lindex $args [expr {$i + 1}]] [string trimright $text]
    }
    set i [lsearch $args -output_maze]
    if {$i >= 0} { rb_write [lindex $args [expr {$i + 1}]] "maze r$round" }
}
rename write_db rb_harness_write_db
proc write_db {path} {
    if {[rb_stub_round RB_STUB_NO_ODB]} { return }
    rb_harness_write_db $path
}
"""


def _rcx_pdk(tmp_path, corners=None) -> PdkConfig:
    (tmp_path / "pdk").mkdir(exist_ok=True)
    (tmp_path / "pdk" / "rcx.rules").write_text("rules\n")
    base = _pdk(tmp_path)
    return PdkConfig(
        PdkConfigFile(
            pin_layers=PdkPinLayersFile(horizontal="metal3", vertical="metal2"),
            name="nangate45",
            site=base.get_site(),
            corners=corners or {"typ": "pdk/lib/typ.lib"},
            tech_lef="pdk/lef/tech.lef",
            macro_lef="pdk/lef/cells.lef",
            tie_hi="LOGIC1_X1/Z",
            tie_lo="LOGIC0_X1/Z",
            fill_cells=["FILLCELL_X1"],
            klayout_tech="pdk/klayout/tech.lyt",
            cell_gds="pdk/gds/cells.gds",
            rcx_rules="pdk/rcx.rules",
        ),
        str(tmp_path / "root_config.yaml"),
    )


def _with_repair(
    backend, tmp_path, *, post_route=None, rcx=True, corners=None, platform=None
) -> None:
    """Give a stub-harness backend a platform whose `post-route-repair` is `post_route`, and the round stubs. `corners` makes it a multi-corner platform; `platform` holds further platform fields."""
    pdk_corners = {c: "pdk/lib/typ.lib" for c in corners} if corners else None
    pdk = _rcx_pdk(tmp_path, pdk_corners) if rcx else _pdk(tmp_path)
    extra = dict(platform or {})
    if post_route is not None:
        extra["post_route_repair"] = post_route
    if corners:
        extra["sta_corners"] = list(corners)
    backend.root_cfg.get_pnr_platform_cfg.return_value = _platform(pdk, **extra)
    (tmp_path / "harness.tcl").write_text(
        _HARNESS.replace(
            "source [lindex $argv 0]", _ROUND_STUBS + "source [lindex $argv 0]"
        )
    )


def _repair_backend(
    tmp_path,
    monkeypatch,
    *,
    post_route=None,
    mode=PnrMode.CLOSURE,
    rcx=True,
    stages=False,
    env=None,
    corners=None,
    gate=False,
    platform=None,
    **options,
):
    """A stub-harness backend whose platform sets `post_route` as its `post-route-repair` and the fields in `platform`; `gate` sets `fail-on-electrical`."""
    pnr_cfg = replace(
        _pnr_cfg(tmp_path, stages=stages), mode=mode, fail_on_electrical=gate
    )
    backend, artefacts = _backend(
        tmp_path, monkeypatch, pnr_cfg=pnr_cfg, env=env, stages=stages, **options
    )
    _with_repair(
        backend,
        tmp_path,
        post_route=post_route,
        rcx=rcx,
        corners=corners,
        platform=platform,
    )
    return backend, artefacts


def _rounds(run_dir) -> list[dict]:
    return [e for e in _events(run_dir) if e["event"] == "post_route_round"]


def _done(run_dir) -> dict:
    (event,) = [e for e in _events(run_dir) if e["event"] == "post_route_repair_done"]
    return event


def _logged(monkeypatch) -> list[tuple[int, str, dict]]:
    """Record every event the backend logs, as (level, event, fields)."""
    logged = []
    real_log_event = pnr_openroad.log_event

    def _log_event(logger, level, event, /, **fields):
        logged.append((level, event, fields))
        return real_log_event(logger, level, event, **fields)

    monkeypatch.setattr(pnr_openroad, "log_event", _log_event)
    return logged


_PR = {"setup-margin": 0.1, "rounds": 3, "margin-step": 0.05}


@pytest.mark.parametrize("stages", [False, True])
def test_rounds_repair_until_timing_is_met(tmp_path, monkeypatch, stages):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=stages,
        env={"RB_STUB_SETUP": "-0.2 -0.1 0.01"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["routed"] is True
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    # Round 0 is the detailed route; each later round is timed after its repair.
    assert [r["round"] for r in rounds] == [0, 1, 2]
    # The default Liberty unit is 1ns; the margin steps each round.
    assert [r["setup_margin_ns"] for r in rounds] == [None, 0.1, 0.15]
    assert [r["wns_setup_ps"] for r in rounds] == [-200.0, -100.0, 10.0]
    assert [r["drc_count"] for r in rounds] == [0, 0, 0]
    assert [r["best_round"] for r in rounds] == [0, 1, 2]
    assert _done(run_dir) | {
        "kept_round": 2,
        "repaired_rounds": 2,
        "rounds": 3,
        "stop": "timing_met",
        "reason": "timing met",
    } == _done(run_dir)
    assert res.results["post_route_repair"] == {
        "kept_round": 2,
        "repaired_rounds": 2,
        "rounds": 3,
        "stop": "timing_met",
        "reason": "timing met",
        "passed_over_round": None,
    }
    row = RtlBuddy._pnr_result_row(None, {"pnr_name": "demo", "results": res})
    assert row["post_route_repair"] == res.results["post_route_repair"]
    assert res.results["desc"] is None or "post-route" not in res.results["desc"]
    assert (run_dir / "06_post_route_repair.r2.repair.log").is_file()
    assert not (run_dir / "06_post_route_repair.r3.repair.log").exists()
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert (
        "rb::setup::repair {post_route_repair} {2} 3 0.15 {Post-route repair round 2: } "
        "{repair_timing -setup -setup_margin 0.15}\n"
    ) in r2
    assert "remove_fillers\n" in r2
    assert "read_db [file join $RB_RUN_DIR 06_post_route_repair.r1.odb]" in r2
    assert re.search(r"^read_spef .*\.r1\.spef\]$", r2, re.MULTILINE)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "read_db [file join $RB_PRED_DIR 05_detailed_route.odb]" in r1
    assert re.search(r"^read_spef .*\.r0\.spef\]$", r1, re.MULTILINE)
    e2 = (run_dir / "06_post_route_repair.r2.extract.tcl").read_text()
    assert "read_db [file join $RB_RUN_DIR 06_post_route_repair.r2.odb]" in e2
    assert "write_spef [file join $RB_RUN_DIR 06_post_route_repair.r2.spef]" in e2
    assert "\nset ::sta_report_default_digits 4\nreport_worst_slack -max\n" in e2
    e0 = (run_dir / "06_post_route_repair.r0.extract.tcl").read_text()
    assert "read_db [file join $RB_PRED_DIR 05_detailed_route.odb]" in e0
    # Each round's checkpoint is set aside; the stage's is the kept round's.
    for round_ in (1, 2):
        assert (run_dir / f"06_post_route_repair.r{round_}.odb").is_file()
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r2.odb"
    )
    log = (artefacts / "pnr.log").read_text()
    assert ">>> rb: begin 06_post_route_repair round 0 extraction\n" in log
    assert ">>> rb: begin 06_post_route_repair round 2 repair\n" in log
    # `reroute: eco` keeps the detailed route: no unrouting, no full global route,
    # and the repairs on placement parasitics under the SPEF, inside one
    # incremental global route that legalization closes.
    assert "(reroute eco)" in r1
    assert "destroyNetWires" not in r1
    assert "global_route -congestion_iterations" not in r1
    assert "\nestimate_parasitics -global_routing" not in r1
    order = [
        "\nremove_fillers\n",
        "\nestimate_parasitics -placement\n",
        "\nread_spef ",
        "\nglobal_route -start_incremental\n",
        "\nrb::eco::repair 1 {\n",
        "\nrb::setup::repair ",
        "\n}\n",
        "\ndetailed_placement",
        "\ncheck_placement -verbose\n",
        "\nglobal_route -end_incremental",
        "\ndetailed_route \\",
    ]
    at = r1.index("(reroute eco)")
    for text in order:
        at = r1.index(text, at)
    assert r1.count("global_route -start_incremental") == 1
    # So no filler a round removes leaves invalid parasitics behind.
    assert len(re.findall(r"^estimate_parasitics ", r1, re.MULTILINE)) == 1
    assert len(re.findall(r"^remove_fillers$", r1, re.MULTILINE)) == 1
    # The repairs saw an unrouted design; the detailed route the original answer.
    r1_log = (run_dir / "06_post_route_repair.r1.repair.log").read_text()
    assert "stub: repair_timing routed 0" in r1_log
    assert "stub: repair_timing routed 1" not in r1_log
    assert "stub: detailed_route routed 1" in r1_log
    assert "stub: detailed_route routed 0" not in r1_log
    assert "post_route_eco_unguarded" not in {e["event"] for e in _events(run_dir)}
    assert (
        ">>> Post-route repair round 2: repair_timing -setup -setup_margin 0.15 " in log
    )
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert "post_route_repair" in manifest["checkpoints"]
    assert "post_route_repair" in manifest["resources"]
    ended = [e["stage"] for e in _events(run_dir) if e["event"] == "stage_end"]
    assert ended[-2:] == ["post_route_repair", "finish"]
    # Finish starts from the kept round.
    finish = (run_dir / "07_finish.tcl").read_text()
    assert "read_db [file join $RB_PRED_DIR 06_post_route_repair.odb]" in finish


@pytest.mark.parametrize("stages", [False, True])
def test_each_round_repairs_antennas_after_its_detailed_route(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=stages,
        env={"RB_STUB_SETUP": "-0.2 -0.1 0.01", "RB_STUB_ANTENNAS": "1"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    for round_ in (1, 2):
        script = (run_dir / f"06_post_route_repair.r{round_}.repair.tcl").read_text()
        order = [
            f">>> Post-route repair round {round_}: detailed route",
            ">>> Detailed-route antenna repair",
            "check_antennas -report_file $OUT_DIR/drt_antennas.rpt\nrb::global_connect\n",
            "rb::ckpt::stage_end post_route_repair",
        ]
        positions = [script.index(text) for text in order]
        assert positions == sorted(positions), round_
        log = (run_dir / f"06_post_route_repair.r{round_}.repair.log").read_text()
        repair = log.split(">>> Detailed-route antenna repair")[1]
        assert repair.count("stub: repair_antennas") == 1
        report = run_dir / f"06_post_route_repair.r{round_}.drt_antennas.rpt"
        assert report.read_text().split() == [
            "antennas",
            "0",
            f"06_post_route_repair.r{round_}.repair.tcl",
        ]
    # The kept round's report is the run's.
    assert (artefacts / "drt_antennas.rpt").read_bytes() == (
        run_dir / "06_post_route_repair.r2.drt_antennas.rpt"
    ).read_bytes()


def test_without_antenna_repair_the_rounds_render_as_before(tmp_path, monkeypatch):
    scripts = {}
    seen = set()
    for on in (False, True):
        backend, artefacts = _repair_backend(
            tmp_path,
            monkeypatch,
            post_route=_PR,
            platform={"detailed_route_antenna_repair": on},
            env={"RB_STUB_SETUP": "-0.2 -0.1 0.01"},
        )
        assert backend.run().results["result"] == "PASS"
        run_dir = next(r for r in _runs(artefacts) if r.name not in seen)
        seen.add(run_dir.name)
        scripts[on] = {
            p.name: pnr_checkpoints.RUN_BINDING_RE.sub("", p.read_text())
            for p in sorted(run_dir.glob("06_post_route_repair.r*.tcl"))
        }
        if not on:
            assert not (artefacts / "drt_antennas.rpt").exists()
    platform = backend.root_cfg.get_pnr_platform_cfg.return_value
    block = (
        pnr_openroad._detailed_route_antenna_repair_tcl(platform, 1)
        + "rb::global_connect\n"
    )
    assert scripts[True].keys() == scripts[False].keys()
    assert "06_post_route_repair.r2.repair.tcl" in scripts[True]
    for name, text in scripts[True].items():
        assert "Detailed-route antenna repair" not in scripts[False][name]
        assert text.count(block) == (1 if name.endswith(".repair.tcl") else 0)
        assert text.replace(block, "") == scripts[False][name]


def test_a_full_reroute_round_routes_the_unrouted_design_first(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": 1, "reroute": "full"},
        env={"RB_STUB_SETUP": "-0.2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "(reroute full)" in r1
    repair = r1.index("\nrb::setup::repair ")
    # The repair's buffer trees come from a global route of the unrouted design.
    unroute = r1.index("\n[ord::get_db_block] destroyNetWires\n")
    route = r1.index("\nglobal_route -congestion_iterations")
    assert r1.index("\nremove_fillers\n") < unroute < route
    assert route < r1.index("\nestimate_parasitics -global_routing\n")
    assert r1.index("\nestimate_parasitics -global_routing\n") < r1.index("read_spef")
    assert r1.index("read_spef") < repair < r1.index("global_route -start_incremental")
    assert r1.index("global_route -end_incremental") < r1.index("\ndetailed_route \\")


def test_a_full_round_legalizes_after_repair_design_before_repair_timing(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={
            "repair-design": {"slew-margin": 50},
            "setup-margin": 0.1,
            "reroute": "full",
        },
        env={"RB_STUB_SETUP": "-0.2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    design = r1.index("\nrepair_design -slew_margin 50\n")
    timing = r1.index("\nrb::setup::repair ")
    between = r1[design:timing]
    assert "legalize after repair_design" in between
    assert between.index("global_route -start_incremental") < between.index(
        "\ndetailed_placement"
    )
    assert "global_route -end_incremental" in between
    # And again after the timing repair, before the detailed route.
    after = r1[timing:]
    assert after.index("global_route -end_incremental") < after.index(
        "\ndetailed_route \\"
    )


@pytest.mark.parametrize("reroute, named", [("eco", True), ("full", False)])
def test_an_eco_round_that_cannot_rebuffer_names_reroute_full(
    tmp_path, monkeypatch, reroute, named
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": 1, "reroute": reroute},
        env={"RB_STUB_SETUP": "-0.2", "RB_STUB_RSZ0074": "1"},
    )

    logged = _logged(monkeypatch)

    res = backend.run()

    # The detailed route stands; the warning and the result name the fix.
    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"]["kept_round"] == 0
    assert res.results["post_route_repair"]["stop"] == "session_failed"
    assert "post-route repair round 1's repair session failed" in res.results["desc"]
    assert ("set post-route-repair.reroute: full" in res.results["desc"]) is named
    (warning,) = [f for _l, e, f in logged if e == "pnr.post_route_round_failed"]
    assert ("set post-route-repair.reroute: full" in warning["error"]) is named


def test_a_dispatched_eco_round_that_cannot_rebuffer_names_reroute_full(
    tmp_path, monkeypatch
):
    from test_pnr_dispatch import _dispatched

    monkeypatch.setenv("RB_STUB_SETUP", "-0.2")
    monkeypatch.setenv("RB_STUB_RSZ0074", "1")
    backend, _artefacts, _slurm = _dispatched(tmp_path, monkeypatch)
    _with_repair(backend, tmp_path, post_route={**_PR, "rounds": 1})

    logged = _logged(monkeypatch)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"]["kept_round"] == 0
    assert "set post-route-repair.reroute: full" in res.results["desc"]
    # The head logs the stage job's warning from the progress events; this job
    # runs in the test's process, so its own warning is logged too.
    warnings = [
        (level, fields)
        for level, event, fields in logged
        if event == "pnr.post_route_round_failed"
    ]
    assert len(warnings) == 2 and warnings[0] == warnings[1]
    warning = warnings[-1]
    assert warning[0] == logging.WARNING
    assert warning[1]["round"] == 1 and warning[1]["kept_round"] == 0
    message = _human_message("pnr.post_route_round_failed", warning[1])
    assert "round 1's repair session failed" in message
    assert "post-route-repair.reroute: full" in message


def test_an_eco_round_that_ends_early_after_rsz_0074_names_reroute_full(
    tmp_path, monkeypatch
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": 1},
        env={"RB_STUB_SETUP": "-0.2", "RB_STUB_RSZ0074": "1"},
    )
    # The round logs the error and exits 0, before its end.
    harness = tmp_path / "harness.tcl"
    text = harness.read_text()
    assert text.count('error "RSZ-0074"') == 1
    harness.write_text(text.replace('error "RSZ-0074"', "exit 0"))

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert (
        "OpenROAD exited with code 0 before the end of round 1 repair"
        in res.results["desc"]
    )
    assert "set post-route-repair.reroute: full" in res.results["desc"]


@pytest.mark.parametrize("code", [0, 3])
def test_a_failed_stage_report_after_a_set_aside_eco_round_does_not_name_reroute_full(
    tmp_path, monkeypatch, code
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": 1},
        env={"RB_STUB_SETUP": "-0.2", "RB_STUB_RSZ0074": "1"},
        stop_after="post_route_repair",
    )
    # The stage report session fails after round 1's repair, set aside for RSZ-0074.
    harness = tmp_path / "harness.tcl"
    text = harness.read_text()
    source = "source [lindex $argv 0]"
    assert text.count(source) == 1
    harness.write_text(
        text.replace(
            source,
            f"if {{[string match *.report.tcl [lindex $argv 0]]}} {{ exit {code} }}\n"
            + source,
        )
    )

    res = backend.run()

    assert res.results["result"] == "FAIL", res.results
    assert "stage 06_post_route_repair:" in res.results["desc"]
    assert "reroute: full" not in res.results["desc"]


@pytest.mark.parametrize(
    "log, hint",
    [
        # The failing session is a repair session that failed RSZ-0074.
        (
            ">>> rb: begin 06_post_route_repair round 1 repair\n"
            "[ERROR RSZ-0074] Failed to build tree from global routes\n",
            True,
        ),
        # An earlier round's set-aside repair is not the failing session.
        (
            ">>> rb: begin 06_post_route_repair round 1 repair\n"
            "[ERROR RSZ-0074] Failed to build tree from global routes\n"
            ">>> rb: set aside 06_post_route_repair round 1 repair: x\n"
            ">>> rb: begin 06_post_route_repair stage report\n",
            False,
        ),
        (
            ">>> rb: begin 06_post_route_repair round 1 repair\n"
            "[ERROR RSZ-0074] Failed to build tree from global routes\n"
            ">>> rb: begin 06_post_route_repair round 1 extraction\n",
            False,
        ),
        # A repair session that failed otherwise.
        (">>> rb: begin 06_post_route_repair round 1 repair\n[ERROR X-1] y\n", False),
        ("[ERROR RSZ-0074] outside any post-route repair session\n", False),
    ],
    ids=[
        "failing-repair",
        "set-aside-then-report",
        "repair-then-extraction",
        "other-error",
        "no-session",
    ],
)
def test_the_eco_hint_follows_the_failing_post_route_repair_session(log, hint):
    backend = SimpleNamespace(
        _post_route=SimpleNamespace(reroute=PostRouteReroute.ECO),
        _failed_stage="06_post_route_repair",
    )

    named = OpenRoadPnr._eco_hint(backend, log) != ""

    assert named is hint


def test_an_eco_round_overrides_design_is_routed_around_its_repairs_only(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={
            "repair-design": {"slew-margin": 50},
            "setup-margin": 0.1,
            "hold-margin": 0.05,
        },
        env={"RB_STUB_SETUP": "-0.2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    body = r1.split("\nrb::eco::repair 1 {\n", 1)[1].split("\n}\n", 1)[0]
    commands = [
        line.split()[0]
        for line in body.splitlines()
        if not line.startswith('puts ">>> Post-route repair round 1: ')
    ]
    # No legalize between the repairs: they build buffer trees from Steiner trees.
    assert commands == [
        "repair_design",
        "rb::setup::repair",
        "rb::rc::ideal",
        "repair_timing",
    ]
    assert r1.count("rb::eco::repair 1 ") == 1


@pytest.mark.parametrize("how", ["one session", "staged", "dispatched"])
def test_an_eco_round_without_the_override_warns_and_repairs_as_routed(
    tmp_path, monkeypatch, how
):
    post_route = {**_PR, "rounds": 2}
    if how == "dispatched":
        from test_pnr_dispatch import _dispatched

        monkeypatch.setenv("RB_STUB_SETUP", "-0.2 -0.1")
        backend, artefacts, _slurm = _dispatched(tmp_path, monkeypatch)
        _with_repair(backend, tmp_path, post_route=post_route)
    else:
        backend, artefacts = _repair_backend(
            tmp_path,
            monkeypatch,
            post_route=post_route,
            stages=how == "staged",
            env={"RB_STUB_SETUP": "-0.2 -0.1"},
        )
    # A `repair_timing` that does not call `design_is_routed` itself.
    harness = tmp_path / "harness.tcl"
    text = harness.read_text()
    stub = 'puts "stub: repair_timing routed [design_is_routed]"'
    assert stub in text
    harness.write_text(
        "proc rb_routed {} { return [design_is_routed] }\n"
        + text.replace(stub, stub.replace("design_is_routed", "rb_routed"))
    )

    logged = []
    real_log_event = pnr_openroad.log_event

    def _log_event(logger, level, event, /, **fields):
        logged.append((level, event, fields))
        return real_log_event(logger, level, event, **fields)

    monkeypatch.setattr(pnr_openroad, "log_event", _log_event)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    r1_log = (run_dir / "06_post_route_repair.r1.repair.log").read_text()
    assert "stub: repair_timing routed 1" in r1_log
    assert "repair_timing does not call design_is_routed" in r1_log
    unguarded = [
        e for e in _events(run_dir) if e["event"] == "post_route_eco_unguarded"
    ]
    assert [e["round"] for e in unguarded] == [1, 2]
    (warning,) = [
        (level, fields)
        for level, event, fields in logged
        if event == "pnr.post_route_eco_unguarded"
    ]
    assert warning == (logging.WARNING, {"pnr": "demo_pnr", "rounds": [1, 2]})
    message = _human_message("pnr.post_route_eco_unguarded", warning[1])
    assert "RSZ-0074" in message
    assert "post-route-repair.reroute: full" in message


# `rb::eco::repair` under a bare interpreter: `design_is_routed` answers 1, and
# `repair_timing` asks it unless `RB_UNGUARDED` is set.
_ECO_STUBS = """
set ::events {}
namespace eval rb::ckpt {}
proc rb::ckpt::emit {event fields} { lappend ::events [list $event {*}$fields] }
proc design_is_routed {args} { return 1 }
if {[info exists ::RB_UNGUARDED]} {
    proc repair_timing {args} { return [rb_routed] }
} else {
    proc repair_timing {args} { return [design_is_routed] }
}
proc rb_routed {} { return [design_is_routed] }
"""


def _eco_tcl(script: str, unguarded: bool = False) -> str:
    return _tcl_eval(
        ("set ::RB_UNGUARDED 1\n" if unguarded else "")
        + _ECO_STUBS
        + files("rtl_buddy.pnr").joinpath("eco_repair.tcl").read_text()
        + script
    )


def test_eco_repair_overrides_design_is_routed_inside_and_restores_it():
    result = _eco_tcl(
        "set inside [rb::eco::repair 1 {list [repair_timing] [design_is_routed]}]\n"
        "set result [list $inside [design_is_routed] [repair_timing] $::events]\n"
    )
    assert result == "{0 0} 1 1 {}"


def test_eco_repair_restores_design_is_routed_and_rethrows_a_failed_repair():
    result = _eco_tcl(
        """
proc failing_repair {} {
    error "RSZ-0074 no tree" "repair_timing traceback" {RSZ 74}
}
set code [catch {rb::eco::repair 1 {failing_repair}} message options]
set result [list $code $message [dict get $options -errorcode] \\
    [string match "repair_timing traceback*" [dict get $options -errorinfo]] \\
    [design_is_routed] [llength [info commands ::rb::eco::design_is_routed]]]
"""
    )
    assert result == "1 {RSZ-0074 no tree} {RSZ 74} 1 1 0"


def test_eco_repair_runs_unchanged_and_records_it_when_repair_timing_does_not_ask():
    result = _eco_tcl(
        "set inside [rb::eco::repair 2 {repair_timing}]\n"
        "set result [list $inside [design_is_routed] $::events]\n",
        unguarded=True,
    )
    printed, answer = result.rstrip("\n").rsplit("\n", 1)
    assert printed == (
        ">>> Post-route repair round 2: repair_timing does not call "
        "design_is_routed; repairing on the routed parasitics source"
    )
    assert answer == "1 1 {{post_route_eco_unguarded round 2}}"


def test_a_one_session_run_s_routed_spef_is_vouched_for_for_rb_power(
    tmp_path, monkeypatch
):
    from rtl_buddy.tools.power_openroad import routed_spef_rejection

    backend, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR, env={"RB_STUB_SETUP": "0.1"}
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    script = artefacts / "pnr.tcl"
    text = script.read_text()
    # The first session ends before the record of the later ones.
    first, record = text.split("\nexit 0\n", 1)
    assert "write_spef" not in first
    assert "# ---- 06_post_route_repair.tcl ----" in record
    assert "# ---- 07_finish.tcl ----" in record
    finish = (run_dir / "07_finish.tcl").read_text()
    assert "write_spef $OUT_DIR/${DESIGN}.routed.spef\n" in finish
    assert f"# ---- 07_finish.tcl ----\n{finish}" in record
    spef = artefacts / "demo_top.routed.spef"
    spef.write_text("*SPEF\n")
    assert routed_spef_rejection(str(spef), str(script)) is None


def _hook(tmp_path, point, text) -> tuple[str]:
    path = tmp_path / "hooks" / f"{point}.tcl"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    return (str(path),)


def _hooked_backend(tmp_path, monkeypatch, hooks, *, stages=False):
    pnr_cfg = replace(_pnr_cfg(tmp_path, stages=stages), hooks=hooks)
    backend, artefacts = _backend(
        tmp_path,
        monkeypatch,
        pnr_cfg=pnr_cfg,
        env={"RB_STUB_SETUP": "-0.2 -0.1 0.01"},
        stages=stages,
    )
    _with_repair(backend, tmp_path, post_route=_PR)
    return backend, artefacts


@pytest.mark.parametrize("stages", [False, True])
def test_each_round_runs_the_before_detailed_route_hooks(tmp_path, monkeypatch, stages):
    hooks = {
        "after-global-route": _hook(tmp_path, "agr", "puts rb_test_agr\n"),
        "before-detailed-route": _hook(tmp_path, "bdr", "puts rb_test_bdr\n"),
    }
    backend, artefacts = _hooked_backend(tmp_path, monkeypatch, hooks, stages=stages)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    for round_ in (1, 2):
        text = (run_dir / f"06_post_route_repair.r{round_}.repair.tcl").read_text()
        hook = text.index("\nrb::hook::run before-detailed-route ")
        assert text.index("\ncheck_placement -verbose\n") < hook
        assert hook < text.index("\ndetailed_route \\")
        assert "rb::hook::run after-global-route" not in text
    log = (artefacts / "pnr.log").read_text()
    # The detailed route, then the two repairing rounds.
    assert log.count("\nrb_test_bdr\n") == 3
    assert log.count("\nrb_test_agr\n") == 1


def test_a_one_session_run_with_rounds_logs_commands_hooks_leave_behind(
    tmp_path, monkeypatch, caplog
):
    hooks = {
        "after-cts": _hook(
            tmp_path,
            "after-cts",
            "proc rb_test_helper {} {}\nrename check_placement rb_test_check\n",
        ),
        "before-detailed-route": _hook(tmp_path, "bdr", "proc rb_test_route {} {}\n"),
    }
    backend, artefacts = _hooked_backend(tmp_path, monkeypatch, hooks)

    with caplog.at_level("INFO"):
        res = backend.run()

    assert res.results["result"] == "PASS", res.results

    def _logged(event):
        return [
            (r.levelname, r.rtl_fields)
            for r in caplog.records
            if getattr(r, "rtl_event", None) == event
        ]

    def _at(point):
        return {"pnr": "demo_pnr", "point": point, "path": hooks[point][0]}

    assert _logged("pnr.hook_commands_not_kept") == [
        ("WARNING", {**_at("after-cts"), "commands": ["check_placement"]})
    ]
    # The before-detailed-route hook runs in the first session and each round, logged once.
    assert _logged("pnr.hook_commands_added") == [
        ("INFO", {**_at("after-cts"), "commands": ["rb_test_check", "rb_test_helper"]}),
        ("INFO", {**_at("before-detailed-route"), "commands": ["rb_test_route"]}),
    ]


def test_a_dispatched_run_runs_every_round_in_the_stage_job(tmp_path, monkeypatch):
    from test_pnr_dispatch import _dispatched

    monkeypatch.setenv("RB_STUB_SETUP", "-0.2 0.01")
    backend, artefacts, slurm = _dispatched(tmp_path, monkeypatch)
    _with_repair(backend, tmp_path, post_route=_PR)

    logged = []
    real_log_event = pnr_openroad.log_event

    def _log_event(logger, level, event, /, **fields):
        if event.startswith("pnr.post_route_r"):
            logged.append((event, fields.get("round")))
        return real_log_event(logger, level, event, **fields)

    monkeypatch.setattr(pnr_openroad, "log_event", _log_event)

    res = backend.run()

    once = [
        ("pnr.post_route_round", 0),
        ("pnr.post_route_round", 1),
        ("pnr.post_route_repair_done", None),
    ]
    # The fake Slurm runs the stage job in this process, then the head logs the rounds again from the run's progress events.
    assert logged == once + once

    assert res.results["result"] == "PASS", res.results
    stages = [job["stage"] for job in slurm.submitted()]
    assert stages == list(PNR_STAGES)
    (run_dir,) = _runs(artefacts)
    assert [r["best_round"] for r in _rounds(run_dir)] == [0, 1]
    assert res.results["post_route_repair"]["kept_round"] == 1
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert "post_route_repair" in manifest["dispatch"]["stages"]
    assert "post_route_repair" in manifest["resources"]


def test_a_dispatched_round_runs_on_the_cpus_its_job_received(tmp_path, monkeypatch):
    from test_pnr_dispatch import _dispatched, _FakeSlurm

    from rtl_buddy.config.dispatch import DispatchResourcesFile
    from rtl_buddy.config.pnr import PnrResources

    monkeypatch.setenv("RB_STUB_SETUP", "-0.2 0.01")
    # sbatch-args come after the reservation, so the job gets 3 CPUs, not 4.
    slurm = _FakeSlurm(monkeypatch, sbatch_args=["--cpus-per-task=3"])
    backend, artefacts, _ = _dispatched(
        tmp_path,
        monkeypatch,
        slurm=slurm,
        cfg=replace(_pnr_cfg(tmp_path, stages=True), threads="auto"),
        resources=PnrResources(base=DispatchResourcesFile(cpus=4)),
    )
    _with_repair(backend, tmp_path, post_route=_PR)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    sessions = pnr_openroad.stage_scripts(str(run_dir), "post_route_repair")
    # The record, round 0's extraction, then each round's repair and extraction.
    assert len(sessions) == 2 + 2 * _PR["rounds"]
    # The job ran a copy of each session's script; the recorded ones keep the head's count.
    for path in sessions:
        recorded = Path(path).read_text()
        assert "\nset_thread_count 4\n" in recorded, path
        ran = (run_dir / "dispatch" / Path(path).name).read_text()
        assert ran == recorded.replace(
            "\nset_thread_count 4\n", "\nset_thread_count 3\n"
        ), path
    manifest = json.loads((run_dir / "manifest.json").read_text())
    (chained,) = [
        e["script"] for e in manifest["chain"] if e["stage"] == "post_route_repair"
    ]
    fingerprint = pnr_openroad._file_fingerprint(sessions[0])
    assert (fingerprint["sha256"], fingerprint["size"]) == (
        chained["sha256"],
        chained["size"],
    )
    (ended,) = [
        e
        for e in _events(run_dir)
        if e["event"] == "stage_end" and e["stage"] == "post_route_repair"
    ]
    assert ended["threads"] == 3


def test_rounds_stop_after_the_last_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": 2},
        env={"RB_STUB_SETUP": "-0.2 -0.1 -0.05"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    assert [r["best_round"] for r in _rounds(run_dir)] == [0, 1, 2]
    assert res.results["post_route_repair"] == {
        "kept_round": 2,
        "repaired_rounds": 2,
        "rounds": 2,
        "stop": "last_round",
        "reason": "all 2 round(s) ran",
        "passed_over_round": None,
    }


# -- the round the stage keeps ----------------------------------------------------

_SETUP = {"setup": ["setup"], "hold": ["hold"], "both": ["setup", "hold"], "none": []}


def _timing(setup=None, hold=None, unconstrained=()):
    return {
        "wns_setup_ps": setup,
        "wns_hold_ps": hold,
        "unconstrained": list(unconstrained),
    }


@pytest.mark.parametrize(
    "new, best, sides, better",
    [
        # Worse, better, tied.
        (_timing(-190.0), _timing(-110.0), "setup", False),
        (_timing(-100.0), _timing(-110.0), "setup", True),
        (_timing(-110.0), _timing(-110.0), "setup", False),
        # Met slack counts as 0: more of it is no better, less of it no worse.
        (_timing(50.0), _timing(10.0), "setup", False),
        (_timing(10.0), _timing(-10.0), "setup", True),
        # Setup better while hold, which met, breaks.
        (_timing(-100.0, -5.0), _timing(-200.0, 10.0), "both", False),
        # Hold that still meets with less slack does not count against it.
        (_timing(-100.0, 1.0), _timing(-200.0, 50.0), "both", True),
        # A side the rounds do not repair does not count.
        (_timing(-100.0, -50.0), _timing(-200.0, 10.0), "setup", True),
        (_timing(-300.0, -5.0), _timing(-200.0, -10.0), "hold", True),
        # Both sides must hold their ground.
        (_timing(-100.0, -20.0), _timing(-200.0, -10.0), "both", False),
        (_timing(-200.0, -5.0), _timing(-200.0, -10.0), "both", True),
        # Unconstrained counts as met.
        (_timing(-100.0, unconstrained=["hold"]), _timing(-200.0, -1.0), "both", True),
        # A repair-design-only block judges no timing.
        (_timing(-300.0), _timing(-100.0), "none", True),
    ],
)
def test_a_round_is_better_only_when_no_repaired_side_loses_slack(
    new, best, sides, better
):
    assert pnr_openroad._improves(new, best, _SETUP[sides]) is better


@pytest.mark.parametrize("reroute", ["eco", "full"])
@pytest.mark.parametrize("rounds", [1, 2])
def test_a_round_that_worsens_timing_keeps_the_detailed_route(
    tmp_path, monkeypatch, reroute, rounds
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": rounds, "reroute": reroute},
        env={"RB_STUB_SETUP": "-0.11 -0.19 -0.05"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds_ = _rounds(run_dir)
    assert [r["wns_setup_ps"] for r in rounds_] == [-110.0, -190.0]
    assert [r["best_round"] for r in rounds_] == [0, 0]
    assert res.results["post_route_repair"] == {
        "kept_round": 0,
        "repaired_rounds": 1,
        "rounds": rounds,
        "stop": "no_improvement",
        "reason": "round 1 did not improve timing",
        "passed_over_round": None,
    }
    # The rounds stop: round 2 never repairs.
    assert not (run_dir / "06_post_route_repair.r2.repair.log").exists()
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "05_detailed_route.odb"
    )
    assert (artefacts / "route.maze.log").read_text().strip() == "maze r0"
    assert (artefacts / "drt_antennas.rpt").read_bytes() == (
        run_dir / "05_detailed_route.drt_antennas.rpt"
    ).read_bytes()
    (checkpoint,) = [
        e
        for e in _events(run_dir)
        if e["event"] == "checkpoint"
        and e["stage"] == "post_route_repair"
        and e.get("source")
    ]
    assert checkpoint["source"] == "05_detailed_route"
    manifest = json.loads((run_dir / "manifest.json").read_text())
    odb = manifest["checkpoints"]["post_route_repair"]["files"]["odb"]
    assert (
        odb["sha256"]
        == pnr_openroad._file_fingerprint(str(run_dir / "05_detailed_route.odb"))[
            "sha256"
        ]
    )


def test_a_better_round_then_a_worse_one_keeps_the_better(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={"RB_STUB_SETUP": "-0.2 -0.1 -0.15 0.5"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    assert [r["best_round"] for r in _rounds(run_dir)] == [0, 1, 1]
    assert res.results["post_route_repair"] == {
        "kept_round": 1,
        "repaired_rounds": 2,
        "rounds": 3,
        "stop": "no_improvement",
        "reason": "round 2 did not improve timing",
        "passed_over_round": None,
    }
    assert not (run_dir / "06_post_route_repair.r3.repair.log").exists()
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r1.odb"
    )
    assert (run_dir / "06_post_route_repair.route.maze.log").read_text().strip() == (
        "maze r1"
    )
    assert (artefacts / "route.maze.log").read_text().strip() == "maze r1"
    assert (artefacts / "drt_antennas.rpt").read_text().split()[-1] == (
        "06_post_route_repair.r1.repair.tcl"
    )
    # Round 2 started from round 1's database and SPEF.
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert "read_db [file join $RB_RUN_DIR 06_post_route_repair.r1.odb]" in r2
    assert "read_sdc [file join $RB_RUN_DIR 06_post_route_repair.r1.sdc]" in r2


def test_a_tie_keeps_the_earlier_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR, env={"RB_STUB_SETUP": "-0.2 -0.2"}
    )

    res = backend.run()

    assert res.results["post_route_repair"]["kept_round"] == 0
    assert res.results["post_route_repair"]["stop"] == "no_improvement"


@pytest.mark.parametrize(
    "setup, hold, kept, decided_by",
    [
        # Hold still met with less slack: setup's gain counts.
        ("-0.2 -0.1", "0.05 0.001", 1, "timing"),
        # Hold met before and breaks by less than setup's worst violation shrinks.
        ("-0.2 -0.1", "0.01 -0.005", 1, "worst_violation"),
        # Hold breaks by more than setup missed.
        ("-0.02 -0.01", "0.01 -0.05", 0, "worst_violation"),
    ],
)
def test_a_round_that_breaks_hold_to_gain_setup_is_kept_on_the_worst_violation(
    tmp_path, monkeypatch, setup, hold, kept, decided_by
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1, "hold-margin": 0.0, "rounds": 1},
        env={"RB_STUB_SETUP": setup, "RB_STUB_HOLD": hold},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"]["kept_round"] == kept
    (run_dir,) = _runs(artefacts)
    assert [r["decided_by"] for r in _rounds(run_dir)] == [None, decided_by]


def _round(setup=None, hold=None, drcs=0, slew=None):
    timing = _timing(setup, hold)
    if slew is not None:
        timing |= {
            "max_slew_violation_count": slew,
            "max_capacitance_violation_count": 0,
        }
    return {"timing": timing, "drcs": drcs}


@pytest.mark.parametrize(
    "new, best, outcome",
    [
        # Each is better on one side: the smaller worst violation wins.
        (_round(-3.0, 3.0), _round(10.0, -32.0), (True, "worst_violation")),
        (_round(-32.0, 3.0), _round(10.0, -3.0), (False, "worst_violation")),
        # Equal worst violations: the best stays.
        (_round(-5.0, 3.0), _round(10.0, -5.0), (False, "tie")),
        # Not with more DRC violations, but with fewer.
        (_round(-3.0, 3.0, 1), _round(10.0, -32.0), (False, "drc_violations")),
        (_round(-3.0, 3.0, 1), _round(10.0, -32.0, 2), (True, "worst_violation")),
        # Better timing, worse timing, and a tie.
        (_round(-3.0, 3.0), _round(-5.0, 1.0), (True, "timing")),
        (_round(-5.0, -1.0), _round(-3.0, 1.0), (False, "timing")),
        (_round(-5.0, 1.0), _round(-5.0, 2.0), (False, "tie")),
        # A clean route beats one with violations, and fewer at timing as good win.
        (_round(-50.0, -50.0), _round(1.0, 1.0, 1), (True, "drc_violations")),
        (_round(-5.0, 1.0, 1), _round(-5.0, 1.0, 2), (True, "drc_violations")),
        # A tie on both goes to fewer electrical violators.
        (
            _round(-5.0, 1.0, slew=1),
            _round(-5.0, 1.0, slew=2),
            (True, "electrical_violators"),
        ),
    ],
)
def test_rounds_compare_on_drcs_then_timing_then_the_worst_violation(
    new, best, outcome
):
    assert pnr_openroad._compare_rounds(new, best, _SETUP["both"]) == outcome


@pytest.mark.parametrize("stages", [False, True])
def test_a_round_that_trades_a_large_hold_miss_for_a_small_setup_miss_is_kept(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 1},
        stages=stages,
        env={"RB_STUB_SETUP": "0.01 -0.003", "RB_STUB_HOLD": "-0.032 0.003"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"] == {
        "kept_round": 1,
        "repaired_rounds": 1,
        "rounds": 1,
        "stop": "last_round",
        "reason": "all 1 round(s) ran; round 1 times better on hold and worse on "
        "setup than round 0; its total negative slack, -1.5000 ns, is equal to "
        "round 0's, -1.5000 ns; its worst violation, setup WNS -0.0030 ns, is "
        "smaller than round 0's, hold WNS -0.0320 ns",
        "passed_over_round": None,
    }
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["best_round"] for r in rounds] == [0, 1]
    assert [r["decided_by"] for r in rounds] == [None, "worst_violation"]
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r1.odb"
    )


@pytest.mark.parametrize("stages", [False, True])
def test_the_round_after_one_kept_on_the_worst_violation_starts_from_it(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 2},
        stages=stages,
        env={
            "RB_STUB_SETUP": "0.01 -0.003 0.002",
            "RB_STUB_HOLD": "-0.032 0.003 0.001",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    post_route = res.results["post_route_repair"]
    assert (post_route["kept_round"], post_route["stop"]) == (2, "timing_met")
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["best_round"] for r in rounds] == [0, 1, 2]
    assert [r["decided_by"] for r in rounds] == [None, "worst_violation", "timing"]
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert "read_db [file join $RB_RUN_DIR 06_post_route_repair.r1.odb]" in r2
    assert re.search(r"^read_spef .*\.r1\.spef\]$", r2, re.MULTILINE)
    log = (artefacts / "pnr.log").read_text()
    assert ">>> rb: begin 06_post_route_repair round 2 repair\n" in log
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r2.odb"
    )


@pytest.mark.parametrize(
    "hold, worst, decided_by",
    [
        # Round 2 trades setup back for hold with a larger worst violation.
        ("-0.004", "hold WNS -0.0040 ns, is larger than", "worst_violation"),
        # With an equal one, the best stays.
        ("-0.003", "hold WNS -0.0030 ns, is equal to", "tie"),
    ],
)
def test_a_round_that_trades_back_for_no_smaller_violation_stops_the_rounds(
    tmp_path, monkeypatch, hold, worst, decided_by
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 3},
        env={
            "RB_STUB_SETUP": "0.01 -0.003 0.002",
            "RB_STUB_HOLD": f"-0.032 0.003 {hold}",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"] == {
        "kept_round": 1,
        "repaired_rounds": 2,
        "rounds": 3,
        "stop": "no_improvement",
        "reason": "round 2 did not improve timing: round 2 times better on setup "
        "and worse on hold than round 1; its total negative slack, -1.5000 ns, is "
        f"equal to round 1's, -1.5000 ns; its worst violation, {worst} round "
        "1's, setup WNS -0.0030 ns; round 1 times better on hold and worse on setup "
        "than round 0; its total negative slack, -1.5000 ns, is equal to round 0's, "
        "-1.5000 ns; its worst violation, setup WNS -0.0030 ns, is smaller "
        "than round 0's, hold WNS -0.0320 ns",
        "passed_over_round": None,
    }
    (run_dir,) = _runs(artefacts)
    assert [r["decided_by"] for r in _rounds(run_dir)] == [
        None,
        "worst_violation",
        decided_by,
    ]
    assert not (run_dir / "06_post_route_repair.r3.repair.log").exists()


def test_hold_the_block_does_not_repair_does_not_judge_a_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR, "rounds": 1},
        env={"RB_STUB_SETUP": "-0.2 -0.1", "RB_STUB_HOLD": "0.01 -0.05"},
    )

    res = backend.run()

    assert res.results["post_route_repair"]["kept_round"] == 1
    assert res.results["post_route_repair"]["stop"] == "last_round"


def test_a_later_round_s_unreported_timing_keeps_the_best_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR, env={"RB_STUB_SETUP": "-0.2 -0.1"}
    )

    res = backend.run()

    assert res.results["post_route_repair"] == {
        "kept_round": 1,
        "repaired_rounds": 2,
        "rounds": 3,
        "stop": "timing_not_reported",
        "reason": "round 2's timing was not reported",
        "passed_over_round": None,
    }


def test_a_failed_later_stage_still_names_the_kept_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=True,
        env={"RB_STUB_SETUP": "-0.2 -0.3", "RB_STUB_FAIL": "filler_placement"},
    )

    res = backend.run()

    assert res.results["result"] == "FAIL", res.results
    assert "07_finish" in res.results["desc"]
    assert res.results["post_route_repair"]["kept_round"] == 0


def test_round_messages_name_the_round_its_timing_and_the_best_round():
    measured = {
        "pnr": "blk",
        "round": 1,
        "rounds": 3,
        "setup_margin_ns": 0.1,
        "hold_margin_ns": None,
        "drc_count": 0,
        "wns_setup_ps": -190.0,
        "wns_hold_ps": 12.0,
        "tns_ps": -1500.0,
        "tns_hold_ps": 0.0,
        "unconstrained": [],
        "best_round": 0,
    }
    assert _human_message("pnr.post_route_round", measured) == (
        'P&R "blk" post-route repair round 1/3 (repaired with setup margin 0.1 ns): '
        "setup WNS -0.1900 ns TNS -1.5000 ns, hold WNS 0.0120 ns TNS 0.0000 ns, "
        "0 DRC violation(s); best round 0"
    )
    traded = {**measured, "best_round": 1, "decided_by": "worst_violation"}
    assert _human_message("pnr.post_route_round", traded).endswith(
        "0 DRC violation(s); best round 1, decided on the worst violation"
    )
    drc = {"pnr": "blk", "round": 0, "rounds": 3, "drc_count": 4, "best_round": 0}
    assert _human_message("pnr.post_route_round", drc) == (
        'P&R "blk" post-route repair round 0/3 (the detailed route): not timed, '
        "4 DRC violation(s); best round 0"
    )
    done = {
        "pnr": "blk",
        "kept_round": 0,
        "repaired_rounds": 1,
        "rounds": 3,
        "stop": "no_improvement",
        "reason": "round 1 did not improve timing",
    }
    assert _human_message("pnr.post_route_repair_done", done) == (
        'P&R "blk" post-route repair: kept round 0 (the detailed route); 1 of 3 '
        "round(s) repaired; stopped: round 1 did not improve timing"
    )


def test_met_timing_keeps_the_detailed_route_as_the_stage_checkpoint(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR, env={"RB_STUB_SETUP": "0.0"}
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    assert [r["round"] for r in _rounds(run_dir)] == [0]
    assert _done(run_dir) | {
        "kept_round": 0,
        "repaired_rounds": 0,
        "stop": "timing_met",
    } == _done(run_dir)
    assert (run_dir / "06_post_route_repair.r0.extract.log").is_file()
    assert not (run_dir / "06_post_route_repair.r1.repair.log").exists()
    odb = run_dir / "06_post_route_repair.odb"
    assert odb.samefile(run_dir / "05_detailed_route.odb")
    # The detailed route's report copies come along.
    maze = run_dir / "06_post_route_repair.route.maze.log"
    assert maze.read_text().strip() == "maze r0"
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert "post_route_repair" in manifest["checkpoints"]


def test_unreadable_timing_stops_the_rounds(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(tmp_path, monkeypatch, post_route=_PR)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    (only,) = _rounds(run_dir)
    assert only["round"] == 0 and only["wns_setup_ps"] is None
    assert _done(run_dir) | {
        "kept_round": 0,
        "stop": "timing_not_reported",
        "reason": "timing was not reported",
    } == _done(run_dir)
    assert not (run_dir / "06_post_route_repair.r1.repair.log").exists()


def test_negative_hold_repairs_when_the_block_repairs_hold(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"hold-margin": 0.01, "rounds": 3, "margin-step": 0.01},
        env={"RB_STUB_SETUP": "-0.5 -0.5 -0.5", "RB_STUB_HOLD": "-0.02 -0.01 0.0"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    # Setup is not repaired, so its violation neither keeps the rounds going
    # nor makes a round worse.
    assert [r["best_round"] for r in rounds] == [0, 1, 2]
    assert [r["wns_hold_ps"] for r in rounds] == [-20.0, -10.0, 0.0]
    assert [r["hold_margin_ns"] for r in rounds] == [None, 0.01, 0.02]
    assert [r["setup_margin_ns"] for r in rounds] == [None, None, None]
    assert _done(run_dir)["reason"] == "timing met"
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "\nrepair_timing -hold -hold_margin 0.01\n" in r1
    assert "repair_timing -setup" not in r1


def test_a_side_the_block_does_not_repair_does_not_start_a_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={"RB_STUB_SETUP": "0.01 0.01 0.01", "RB_STUB_HOLD": "-0.2 -0.2 -0.2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    (only,) = _rounds(run_dir)
    assert only["round"] == 0 and only["wns_hold_ps"] == -200.0
    assert _done(run_dir) | {"reason": "timing met", "repaired_rounds": 0} == _done(
        run_dir
    )


def test_an_unconstrained_side_counts_as_met(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0, "hold-margin": 0, "rounds": 2},
        env={"RB_STUB_SETUP": "-0.1 0.0", "RB_STUB_HOLD": "INF INF"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["best_round"] for r in rounds] == [0, 1]
    assert [r["unconstrained"] for r in rounds] == [["hold"], ["hold"]]
    assert [r["wns_hold_ps"] for r in rounds] == [None, None]
    assert _done(run_dir)["reason"] == "timing met"


def test_a_repair_design_only_block_repairs_once(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"repair-design": {"slew-margin": 10}},
        env={"RB_STUB_SETUP": "0.5"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    # With no timing side to judge, the clean round is kept.
    assert [r["best_round"] for r in _rounds(run_dir)] == [0, 1]
    assert _done(run_dir) | {
        "kept_round": 1,
        "repaired_rounds": 1,
        "stop": "last_round",
    } == _done(run_dir)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "\nrepair_design -slew_margin 10\n" in r1
    assert not re.search(r"^repair_timing", r1, re.MULTILINE)


def test_a_block_that_repairs_no_side_passes_over_no_round():
    clean = {"timing": _timing(-100.0, 0.0), "drcs": 0}
    dirty = {"timing": _timing(-100.0, 0.0), "drcs": 2}
    timed = {0: clean, 1: dirty}
    assert pnr_openroad._passed_over(timed, 0, []) is None
    # A side the rounds repair that the dirty round times better on is passed over.
    better = {"timing": _timing(-50.0, 0.0), "drcs": 2}
    assert pnr_openroad._passed_over({0: clean, 1: better}, 0, ["setup"]) == 1


def test_a_round_with_violations_and_a_smaller_worst_violation_is_passed_over():
    clean = {"timing": _timing(10.0, -32.0), "drcs": 0}
    traded = {"timing": _timing(-3.0, 3.0), "drcs": 1}
    worse = {"timing": _timing(-40.0, 3.0), "drcs": 1}
    assert pnr_openroad._passed_over({0: clean, 1: traded}, 0, _SETUP["both"]) == 1
    assert pnr_openroad._passed_over({0: clean, 1: worse}, 0, _SETUP["both"]) is None


def test_a_repair_design_only_round_with_violations_is_not_called_better(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"repair-design": {"slew-margin": 10}},
        env={"RB_STUB_SETUP": "0.5", "RB_STUB_DRC": "1"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"] == {
        "kept_round": 0,
        "repaired_rounds": 1,
        "rounds": 1,
        "stop": "last_round",
        "reason": "all 1 round(s) ran",
        "passed_over_round": None,
    }
    assert "post-route repair" not in (res.results["desc"] or "")
    assert res.results["drc_count"] == 0


def test_a_partial_platform_block_fails_only_the_run_that_leaves_it_partial(
    tmp_path, monkeypatch
):
    backend, _artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route={"rounds": 3, "margin-step": 0.05}
    )

    res = backend.run()

    assert res.results["result"] == "FAIL"
    assert res.results["fail_stage"] == "setup"
    assert (
        "pnr run 'demo_pnr' on platform 'pl': post-route-repair repairs nothing"
        in res.results["desc"]
    )
    assert "in the run's post-route-repair or the platform's" in res.results["desc"]


def test_multi_corner_rounds_time_each_corner_on_its_own_spef_read(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0, "hold-margin": 0, "rounds": 3},
        corners=["ss", "ff"],
        env={
            "RB_STUB_SETUP": "-0.01 0.1",
            "RB_STUB_HOLD": "0.05 -0.02",
            "RB_STUB_SETUP_ss": "-0.01 0.1",
            "RB_STUB_SETUP_ff": "0.4 0.5",
            "RB_STUB_HOLD_ss": "0.2 0.2",
            "RB_STUB_HOLD_ff": "0.05 -0.02",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert rounds[0]["corners"]["ss"]["wns_setup_ps"] == -10.0
    # Round 1 meets setup on every corner, but breaks hold at ff, which met, by more.
    assert rounds[1]["corners"]["ff"]["wns_hold_ps"] == -20.0
    assert [r["best_round"] for r in rounds] == [0, 0]
    assert rounds[1]["decided_by"] == "worst_violation"
    assert _done(run_dir)["stop"] == "no_improvement"
    for script in ("r0.extract", "r1.repair"):
        text = (run_dir / f"06_post_route_repair.{script}.tcl").read_text()
        assert re.search(r"^read_spef -corner ss .*\.r0\.spef\]$", text, re.MULTILINE)
        assert re.search(r"^read_spef -corner ff .*\.r0\.spef\]$", text, re.MULTILINE)
        assert not re.search(r"^read_spef \[", text, re.MULTILINE)


@pytest.mark.parametrize(
    "new, best, improves",
    [
        # Better timing without more violations.
        ((-100.0, 0), (-200.0, 0), True),
        ((-100.0, 1), (-200.0, 1), True),
        ((-100.0, 0), (-200.0, 2), True),
        ((-100.0, 1), (-200.0, 0), False),
        # Timing as good with fewer violations.
        ((-200.0, 0), (-200.0, 1), True),
        ((50.0, 1), (10.0, 3), True),
        ((-200.0, 1), (-200.0, 1), False),
        ((-300.0, 0), (-200.0, 1), False),
    ],
)
def test_a_round_improves_on_timing_without_more_violations_or_on_violations(
    new, best, improves
):
    def _round(setup, drcs):
        return {"timing": _timing(setup), "drcs": drcs}

    assert (
        pnr_openroad._round_improves(_round(*new), _round(*best), _SETUP["setup"])
        is improves
    )


_BOTH = {"setup-margin": 0.0, "hold-margin": 0.0}


def test_a_better_round_with_a_short_is_not_kept_over_a_clean_one(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 1},
        stages=True,
        env={
            "RB_STUB_SETUP": "0.01 0.175",
            "RB_STUB_HOLD": "-0.12 0.044",
            "RB_STUB_DRC": "1",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    reason = (
        "all 1 round(s) ran; round 1 times better (setup WNS 0.1750 ns, hold WNS "
        "0.0440 ns, 1 DRC violation(s)), but the stage keeps round 0, whose route is "
        "clean (setup WNS 0.0100 ns, hold WNS -0.1200 ns, 0 DRC violation(s)); more "
        "`rounds` give the detailed router more passes at the violations"
    )
    assert res.results["post_route_repair"] == {
        "kept_round": 0,
        "repaired_rounds": 1,
        "rounds": 1,
        "stop": "last_round",
        "reason": reason,
        "passed_over_round": 1,
    }
    assert res.results["desc"].endswith(f"; post-route repair {reason}")
    assert res.results["drc_count"] == 0
    (run_dir,) = _runs(artefacts)
    assert [
        (r["round"], r["drc_count"], r["best_round"]) for r in _rounds(run_dir)
    ] == [
        (0, 0, 0),
        (1, 1, 0),
    ]
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "05_detailed_route.odb"
    )
    assert (artefacts / "route.drc.rpt").read_text().strip() == ""
    dirty = (run_dir / "06_post_route_repair.r1.route.drc.rpt").read_text()
    assert dirty.startswith("violation type: Short")


@pytest.mark.parametrize("stages", [False, True])
def test_a_round_with_a_short_gets_another_round_on_its_database(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 2},
        stages=stages,
        env={
            "RB_STUB_SETUP": "0.01 0.175 0.17",
            "RB_STUB_HOLD": "-0.12 0.044 0.04",
            "RB_STUB_DRC": "1",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"] == {
        "kept_round": 2,
        "repaired_rounds": 2,
        "rounds": 2,
        "stop": "timing_met",
        "reason": "timing met",
        "passed_over_round": None,
    }
    assert res.results["drc_count"] == 0
    (run_dir,) = _runs(artefacts)
    assert [
        (r["round"], r["drc_count"], r["best_round"]) for r in _rounds(run_dir)
    ] == [
        (0, 0, 0),
        (1, 1, 0),
        (2, 0, 2),
    ]
    # Round 1 met timing, but its short gets round 2's detailed route.
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert "06_post_route_repair.r1.odb]" in r2
    assert "06_post_route_repair.r1.spef" in r2
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r2.odb"
    )


@pytest.mark.parametrize(
    "setup, stop, kept, passed",
    [
        ("-0.1 -0.2 -0.3", "no_improvement", 1, 0),
        ("-0.1 -0.2 0.01", "timing_met", 2, None),
    ],
)
def test_a_clean_round_kept_over_a_detailed_route_with_violations_gets_a_next_round(
    tmp_path, monkeypatch, setup, stop, kept, passed
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={"RB_STUB_SETUP": setup, "RB_STUB_DRC": "0:2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    # The detailed route is timed and gets a round in spite of its violations;
    # round 1 is clean and becomes the best without improving on its timing, and
    # round 2 repairs it and is compared with it.
    assert [
        (r["round"], r["drc_count"], r["best_round"]) for r in _rounds(run_dir)
    ] == [(0, 2, 0), (1, 0, 1), (2, 0, kept)]
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert "06_post_route_repair.r1.odb]" in r2
    post_route = res.results["post_route_repair"]
    assert post_route["kept_round"] == kept
    assert post_route["repaired_rounds"] == 2
    assert post_route["stop"] == stop
    assert post_route["passed_over_round"] == passed
    if passed is None:
        assert post_route["reason"] == "timing met"
    else:
        assert post_route["reason"] == (
            "round 2 did not improve timing; round 0 times better (setup WNS "
            "-0.1000 ns, hold WNS 0.0000 ns, 2 DRC violation(s)), but the stage keeps "
            "round 1, whose route is clean (setup WNS -0.2000 ns, hold WNS 0.0000 ns, 0 "
            "DRC violation(s))"
        )
    assert res.results["drc_count"] == 0
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / f"06_post_route_repair.r{kept}.odb"
    )


def test_rounds_with_violations_keep_the_one_that_improves(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={
            "RB_STUB_SETUP": "-0.2 -0.1 -0.1 -0.05",
            "RB_STUB_DRC": "0:2 1:3 2:1 3:2",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    # Round 1 is better but has more violations; round 2 times as round 1 with
    # fewer than round 0; round 3 is better with more than round 2.
    assert [
        (r["round"], r["drc_count"], r["best_round"]) for r in _rounds(run_dir)
    ] == [
        (0, 2, 0),
        (1, 3, 0),
        (2, 1, 2),
        (3, 2, 2),
    ]
    assert res.results["post_route_repair"] == {
        "kept_round": 2,
        "repaired_rounds": 3,
        "rounds": 3,
        "stop": "last_round",
        "reason": "all 3 round(s) ran",
        "passed_over_round": None,
    }
    assert res.results["drc_count"] == 1
    assert (artefacts / "route.drc.rpt").read_text().rstrip().endswith("r2")
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r2.odb"
    )


def test_an_error_line_in_round_0_s_extraction_fails_the_stage(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=True,
        env={"RB_STUB_SETUP": "-0.2 -0.1", "RB_STUB_ERROR": "0"},
    )

    res = backend.run()

    assert res.results["result"] == "FAIL", res.results
    assert "06_post_route_repair" in res.results["desc"]
    assert "ERROR" in res.results["desc"]
    assert "post_route_repair" not in res.results
    (run_dir,) = _runs(artefacts)
    assert _rounds(run_dir) == []
    assert not (run_dir / "06_post_route_repair.r1.repair.log").exists()
    assert not (run_dir / "07_finish.log").exists()


@pytest.mark.parametrize("stages", [False, True])
def test_an_error_line_in_a_later_extraction_sets_the_round_aside(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=stages,
        env={"RB_STUB_SETUP": "-0.2 -0.1 -0.05", "RB_STUB_ERROR": "2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"]["kept_round"] == 1
    assert res.results["post_route_repair"]["stop"] == "session_failed"
    assert res.results["post_route_repair"]["reason"].startswith(
        "round 2's extraction session failed: 2 ERROR(s) in its log, the first: "
        "[ERROR STA-0001] stub"
    )
    # The error stays in the logs, after the session's begin line and before
    # the line that sets it aside.
    (run_dir,) = _runs(artefacts)
    log = (artefacts / "pnr.log").read_text()
    begin = log.index(">>> rb: begin 06_post_route_repair round 2 extraction\n")
    error = log.index("[ERROR STA-0001] stub", begin)
    aside = log.index(
        ">>> rb: set aside 06_post_route_repair round 2 extraction: ", error
    )
    assert "the stage keeps round 1\n" in log[aside:]
    stage_log = (run_dir / "06_post_route_repair.log").read_text()
    assert stage_log.index("[ERROR STA-0001]") < stage_log.index(">>> rb: set aside")
    assert (run_dir / "07_finish.log").is_file()


def test_a_resume_from_finish_restores_the_last_round_s_reports(tmp_path, monkeypatch):
    first, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=True,
        env={"RB_STUB_SETUP": "-0.2 0.01"},
    )
    assert first.run().results["result"] == "PASS"
    (first_dir,) = _runs(artefacts)
    for name in ("route.maze.log", "grt_antennas.rpt", "drt_antennas.rpt"):
        (artefacts / name).unlink()

    again, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=True,
        resume=str(first_dir),
        resume_from="finish",
        env={"RB_STUB_SETUP": "-0.2 0.01"},
    )
    res = again.run()

    assert res.results["result"] == "PASS", res.results
    assert (artefacts / "route.maze.log").read_text().strip() == "maze r1"
    assert (artefacts / "drt_antennas.rpt").read_text().split()[-1] == (
        "06_post_route_repair.r1.repair.tcl"
    )
    assert (artefacts / "grt_antennas.rpt").read_text().split()[-1] == (
        "04_global_route.tcl"
    )


@pytest.mark.parametrize("rcx", [True, False])
def test_a_hardened_block_records_the_rcx_rules_it_was_extracted_with(
    tmp_path, monkeypatch, rcx
):
    backend, _artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR if rcx else None, rcx=rcx
    )
    monkeypatch.setattr(
        backend.pnr_cfg,
        "resolve_synth_cfg",
        lambda: MagicMock(get_top=lambda: "t", get_name=lambda: "s"),
    )
    platform = backend.root_cfg.get_pnr_platform_cfg.return_value

    inputs = backend.abstract_inputs(platform)

    if rcx:
        assert inputs["rcx_rules"].endswith("rcx.rules")
    else:
        assert "rcx_rules" not in inputs


@pytest.mark.parametrize("post_route", [_PR, None], ids=["repaired", "unrepaired"])
def test_a_resume_from_finish_refuses_changed_rcx_rules_only_after_repair_rounds(
    tmp_path, monkeypatch, post_route
):
    """The rounds extract with `rcx-rules`; without them only `finish`, which a resume from finish reruns, reads the file."""
    first, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=post_route,
        stages=True,
        env={"RB_STUB_SETUP": "-0.2 0.01"},
    )
    assert first.run().results["result"] == "PASS"
    (first_dir,) = _runs(artefacts)
    again, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=post_route,
        stages=True,
        resume=str(first_dir),
        resume_from="finish",
        env={"RB_STUB_SETUP": "-0.2 0.01"},
    )
    (tmp_path / "pdk" / "rcx.rules").write_text("recalibrated rules\n")

    res = again.run()

    if post_route is None:
        assert res.results["result"] == "PASS", res.results
    else:
        assert res.results["fail_stage"] == "resume", res.results
        assert "input rcx_rules differs" in res.results["desc"]


@pytest.mark.parametrize("how", ["one session", "staged", "dispatched"])
@pytest.mark.parametrize("round_", [1, 2])
def test_a_failed_repair_session_keeps_the_best_round(
    tmp_path, monkeypatch, how, round_
):
    env = {"RB_STUB_SETUP": "-0.2 -0.1 -0.05", "RB_STUB_REPAIR_FAIL": str(round_)}
    if how == "dispatched":
        from test_pnr_dispatch import _dispatched

        for key, value in env.items():
            monkeypatch.setenv(key, value)
        backend, artefacts, _slurm = _dispatched(tmp_path, monkeypatch)
        _with_repair(backend, tmp_path, post_route=_PR)
    else:
        backend, artefacts = _repair_backend(
            tmp_path, monkeypatch, post_route=_PR, stages=how == "staged", env=env
        )
    logged = _logged(monkeypatch)

    res = backend.run()

    # Post-route repair is an optimisation: the routed design stands.
    assert res.results["result"] == "PASS", res.results
    kept = round_ - 1
    assert res.results["post_route_repair"] == {
        "kept_round": kept,
        "repaired_rounds": kept,
        "rounds": 3,
        "stop": "session_failed",
        "reason": f"round {round_}'s repair session failed: OpenROAD exited with "
        "code 1: STUB-0003",
        "passed_over_round": None,
    }
    assert res.results["desc"].endswith(
        f"; post-route repair round {round_}'s repair session failed: "
        f"OpenROAD exited with code 1: STUB-0003; kept round {kept}"
    )
    (run_dir,) = _runs(artefacts)
    assert [r["round"] for r in _rounds(run_dir)] == list(range(round_))
    (failed,) = [e for e in _events(run_dir) if e["event"] == "post_route_round_failed"]
    assert failed | {"round": round_, "session": "repair", "kept_round": kept} == failed
    warnings = [
        (level, fields)
        for level, event, fields in logged
        if event == "pnr.post_route_round_failed"
    ]
    assert warnings and all(level == logging.WARNING for level, _f in warnings)
    ended = [e for e in _events(run_dir) if e["event"] == "stage_end"]
    assert [e["stage"] for e in ended][-2:] == ["post_route_repair", "finish"]
    assert all(e["status"] == "ok" for e in ended)
    assert "[ERROR STUB-0003]" in (artefacts / "pnr.log").read_text()
    source = "05_detailed_route" if kept == 0 else "06_post_route_repair.r1"
    assert (run_dir / "06_post_route_repair.odb").samefile(run_dir / f"{source}.odb")
    (checkpoint,) = [
        e
        for e in _events(run_dir)
        if e["event"] == "checkpoint"
        and e["stage"] == "post_route_repair"
        and e.get("source")
    ]
    assert checkpoint["source"] == source


@pytest.mark.parametrize("stages", [False, True])
def test_a_repair_session_that_writes_no_database_is_set_aside(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=stages,
        env={"RB_STUB_SETUP": "-0.2 -0.1 -0.05", "RB_STUB_NO_ODB": "2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"] == {
        "kept_round": 1,
        "repaired_rounds": 1,
        "rounds": 3,
        "stop": "session_failed",
        "reason": "round 2's repair session failed: it wrote no checkpoint",
        "passed_over_round": None,
    }
    (run_dir,) = _runs(artefacts)
    assert [r["round"] for r in _rounds(run_dir)] == [0, 1]
    assert not (run_dir / "06_post_route_repair.r2.extract.log").exists()
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r1.odb"
    )


@pytest.mark.parametrize("stages", [False, True])
def test_an_error_after_a_set_aside_round_still_fails_the_run(
    tmp_path, monkeypatch, stages
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=stages,
        env={
            "RB_STUB_SETUP": "-0.2 -0.1 -0.05",
            "RB_STUB_REPAIR_FAIL": "1",
            "RB_STUB_ERRLINE": "filler_placement",
        },
    )

    res = backend.run()

    # Round 1's error is set aside; finish's is counted, and only it.
    assert res.results["result"] == "FAIL", res.results
    assert "stage 07_finish: 1 ERROR(s)" in res.results["desc"]
    assert res.results["post_route_repair"]["stop"] == "session_failed"
    log = (artefacts / "pnr.log").read_text()
    assert log.index("[ERROR STUB-0003]") < log.index(">>> rb: set aside ")
    assert log.index(">>> rb: set aside ") < log.index("[ERROR STUB-0002]")


def test_error_lines_leave_out_only_the_sessions_set_aside():
    log = "\n".join(
        [
            "[ERROR A-1] before any session",
            ">>> rb: begin 06_post_route_repair round 1 repair",
            "[ERROR B-2] in a session set aside",
            ">>> rb: set aside 06_post_route_repair round 1 repair: failed",
            "[ERROR C-3] after the session set aside",
            ">>> rb: begin 06_post_route_repair round 2 extraction",
            "[ERROR D-4] in a session that was not set aside",
            ">>> rb: begin 06_post_route_repair round 2 repair",
            "[ERROR E-5] in a session without an end",
        ]
    )

    assert pnr_openroad._error_lines(log) == [
        "[ERROR A-1] before any session",
        "[ERROR C-3] after the session set aside",
        "[ERROR D-4] in a session that was not set aside",
        "[ERROR E-5] in a session without an end",
    ]


@pytest.mark.parametrize("has_report", [False, True])
def test_a_kept_round_without_a_drc_report_removes_a_stale_one(tmp_path, has_report):
    run_dir, out_dir = tmp_path / "run", tmp_path / "out"
    run_dir.mkdir()
    out_dir.mkdir()
    files = {"odb": "06_post_route_repair.r1.odb"}
    (run_dir / files["odb"]).write_text("odb")
    if has_report:
        files["drc"] = "06_post_route_repair.r1.route.drc.rpt"
        (run_dir / files["drc"]).write_text("kept")
    (out_dir / "route.drc.rpt").write_text("stale")
    (out_dir / "route.maze.log").write_text("stale")
    plan = {
        "out_dir": str(out_dir),
        "carry": {
            "dir": str(run_dir),
            "stage": "detailed_route",
            "name": "05_detailed_route",
            "design": "top",
        },
    }

    pnr_openroad._keep_round(str(run_dir), plan, 1, files)

    assert (out_dir / "route.drc.rpt").is_file() is has_report
    if has_report:
        assert (out_dir / "route.drc.rpt").read_text() == "kept"
    assert not (out_dir / "route.maze.log").exists()


@pytest.mark.parametrize("setup, kept", [("-0.2 0.0", 1), ("-0.2 -0.3", 0)])
def test_stop_after_post_route_repair_reports_on_extracted_parasitics(
    tmp_path, monkeypatch, setup, kept
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={"RB_STUB_SETUP": setup},
        stop_after="post_route_repair",
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["routed"] is False
    assert res.results["stopped_after"] == "post_route_repair"
    assert res.results["post_route_repair"]["kept_round"] == kept
    (run_dir,) = _runs(artefacts)
    report = (run_dir / "06_post_route_repair.report.tcl").read_text()
    assert "extract_parasitics" in report
    assert "read_db [file join $RB_RUN_DIR 06_post_route_repair.odb]" in report
    # The report times the round the stage kept.
    kept_odb = "05_detailed_route.odb" if kept == 0 else "06_post_route_repair.r1.odb"
    assert (run_dir / "06_post_route_repair.odb").samefile(run_dir / kept_odb)
    assert (run_dir / "06_post_route_repair.report.log").is_file()
    assert not (run_dir / "07_finish.tcl").exists()


def test_stop_after_post_route_repair_qualifies_a_set_aside_round(
    tmp_path, monkeypatch
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={"RB_STUB_SETUP": "-0.2 -0.1 -0.05", "RB_STUB_REPAIR_FAIL": "2"},
        stop_after="post_route_repair",
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["stopped_after"] == "post_route_repair"
    assert res.results["post_route_repair"]["kept_round"] == 1
    assert res.results["desc"] == (
        "P&R stopped after post_route_repair (not routed); post-route repair "
        "round 2's repair session failed: OpenROAD exited with code 1: STUB-0003; "
        "kept round 1"
    )


def test_stop_after_post_route_repair_qualifies_a_passed_over_round(
    tmp_path, monkeypatch
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 1},
        env={
            "RB_STUB_SETUP": "0.01 0.175",
            "RB_STUB_HOLD": "-0.12 0.044",
            "RB_STUB_DRC": "1",
        },
        stop_after="post_route_repair",
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    reason = res.results["post_route_repair"]["reason"]
    assert res.results["post_route_repair"]["passed_over_round"] == 1
    assert res.results["desc"] == (
        f"P&R stopped after post_route_repair (not routed); post-route repair {reason}"
    )


def test_stop_after_post_route_repair_without_a_set_aside_has_no_qualifier(
    tmp_path, monkeypatch
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        env={"RB_STUB_SETUP": "-0.2 0.0"},
        stop_after="post_route_repair",
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["desc"] == "P&R stopped after post_route_repair (not routed)"


def test_post_route_repair_without_rcx_rules_is_a_setup_error(tmp_path, monkeypatch):
    backend, _artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR, rcx=False
    )

    res = backend.run()

    assert res.results["result"] == "FAIL"
    assert res.results["fail_stage"] == "setup"
    assert "rcx-rules" in res.results["desc"]


@pytest.mark.parametrize("stages", [False, True])
def test_a_run_that_stops_before_the_rounds_needs_no_rcx_rules(
    tmp_path, monkeypatch, stages
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        rcx=False,
        stages=stages,
        stop_after="detailed_route",
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["stopped_after"] == "detailed_route"


def test_stop_after_post_route_repair_needs_the_stage(tmp_path, monkeypatch):
    backend, _artefacts = _repair_backend(
        tmp_path, monkeypatch, stop_after="post_route_repair"
    )

    res = backend.run()

    assert res.results["fail_stage"] == "setup"
    assert "post_route_repair" in res.results["desc"]


def test_a_probe_passes_unrouted_with_its_global_route_checkpoint(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR, mode=PnrMode.PROBE
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["routed"] is False
    assert res.results["mode"] == "probe"
    assert res.results["stopped_after"] == "global_route"
    assert res.results["desc"].startswith("P&R probe stopped after global_route")
    assert not (artefacts / "demo_top.def").exists()
    assert not (artefacts / "demo_top.routed.odb").exists()
    (run_dir,) = _runs(artefacts)
    assert (run_dir / "04_global_route.odb").is_file()
    assert not (run_dir / "05_detailed_route.odb").exists()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["mode"] == "probe"
    flow = Path(backend._script_path()).read_text()
    assert not re.search(r"^repair_timing", flow, re.MULTILINE)


@pytest.mark.parametrize("stage", ["detailed_route", "post_route_repair"])
def test_a_probe_cannot_stop_after_a_stage_past_global_route(
    tmp_path, monkeypatch, stage
):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        mode=PnrMode.PROBE,
        stop_after=stage,
        post_route={"setup-margin": 0.1},
    )

    res = backend.run()

    assert res.results["fail_stage"] == "setup"
    assert res.results["desc"] == (
        f"--stop-after {stage}: a probe (mode: probe) ends after global_route"
    )


def test_a_probe_cannot_be_resumed_into_a_closure_run(tmp_path, monkeypatch):
    probe, artefacts = _repair_backend(
        tmp_path, monkeypatch, mode=PnrMode.PROBE, stages=True
    )
    assert probe.run().results["result"] == "PASS"
    (probe_dir,) = _runs(artefacts)

    closure, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        stages=True,
        resume=str(probe_dir),
        resume_from="detailed_route",
    )
    res = closure.run()

    assert res.results["result"] == "FAIL"
    assert "probe" in res.results["desc"]
    assert "closure" in res.results["desc"]
    assert len(_runs(artefacts)) == 1


@pytest.mark.parametrize("setup, kept", [("-0.2 0.01", 1), ("-0.2 -0.3", 0)])
def test_a_staged_run_without_repair_resumes_into_post_route_repair(
    tmp_path, monkeypatch, setup, kept
):
    plain, artefacts = _repair_backend(tmp_path, monkeypatch, stages=True)
    assert plain.run().results["result"] == "PASS"
    (plain_dir,) = _runs(artefacts)

    repair, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR,
        stages=True,
        resume=str(plain_dir),
        resume_from="post_route_repair",
        env={"RB_STUB_SETUP": setup},
    )
    res = repair.run()

    assert res.results["result"] == "PASS", res.results
    assert res.results["post_route_repair"]["kept_round"] == kept
    resumed = next(p for p in _runs(artefacts) if p != plain_dir)
    assert [r["round"] for r in _rounds(resumed)] == [0, 1]
    r1 = (resumed / "06_post_route_repair.r1.repair.tcl").read_text()
    assert f'set RB_PRED_DIR "{plain_dir}"' in r1
    # Round 0 is the inherited detailed route, which the stage then keeps.
    source = plain_dir / "05_detailed_route.odb" if kept == 0 else None
    source = source or resumed / "06_post_route_repair.r1.odb"
    assert (resumed / "06_post_route_repair.odb").samefile(source)
    assert (artefacts / "route.maze.log").read_text().strip() == f"maze r{kept}"


def test_the_abstract_digest_keeps_the_shorthand_and_names_other_repairs(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _pnr_cfg(tmp_path, ())
    shorthand = pnr_abstract.abstract_config(
        pnr_cfg, _real_platform(tmp_path, global_route_hold_repair=True)
    )
    assert shorthand["global_route_hold_repair"] is True
    assert "global_route_repair" not in shorthand
    plain = pnr_abstract.abstract_config(pnr_cfg, _real_platform(tmp_path))
    assert "global_route_hold_repair" not in plain
    assert "post_route_repair" not in plain
    both = pnr_abstract.abstract_config(
        pnr_cfg,
        _real_platform(
            tmp_path,
            global_route_repair={"setup-margin": 0.1, "reroute": "full"},
            post_route_repair={"hold-margin": 0},
        ),
    )
    assert both["global_route_repair"]["reroute"] == "full"
    assert both["post_route_repair"]["hold_margin"] == 0.0
    json.dumps(both)


# -- repair-design wire-rc and after-timing ------------------------------------------

_WIRE_RC = {"resistance": 0.06, "capacitance": 0.17}


@pytest.mark.parametrize(
    "wire_rc, expected",
    [
        (_WIRE_RC, WireRc(resistance=0.06, capacitance=0.17)),
        ({"resistance": "0.06", "capacitance": 1}, WireRc(0.06, 1.0)),
        ({"layer": "M5"}, WireRc(layer="M5")),
        (None, None),
    ],
)
def test_post_route_repair_design_takes_a_wire_rc(wire_rc, expected):
    platform = _platform(
        post_route_repair={
            "repair-design": {"wire-rc": wire_rc, "after-timing": True},
            "setup-margin": 0,
        }
    )
    assert platform.get_post_route_repair().repair_design == RepairDesign(
        wire_rc=expected, after_timing=True
    )


def test_wire_rc_and_after_timing_default_off_and_a_run_overrides_them():
    platform = _platform(
        post_route_repair={
            "repair-design": {"slew-margin": 20, "wire-rc": {"layer": "M5"}},
            "hold-margin": 0,
        }
    )
    assert platform.get_post_route_repair().repair_design == RepairDesign(
        slew_margin=20.0, wire_rc=WireRc(layer="M5")
    )
    run = read_post_route_repair(
        "run", {"repair-design": {"wire-rc": None, "after-timing": None}}
    )
    resolved = platform.with_run_repairs(UNSET, run, UNSET, "r").get_post_route_repair()
    assert resolved.repair_design == RepairDesign(slew_margin=20.0)
    plain = _platform(post_route_repair={"repair-design": {}, "hold-margin": 0})
    design = plain.get_post_route_repair().repair_design
    assert design.wire_rc is None and design.after_timing is False


@pytest.mark.parametrize(
    "design, words",
    [
        ({"wire-rc": 0.06}, r"wire-rc must be a mapping of resistance, capacitance"),
        ({"wire-rc": {}}, "wire-rc must set resistance .kohm/um. and capacitance"),
        ({"wire-rc": {"resistance": 0.06}}, "wire-rc must set resistance"),
        (
            {"wire-rc": {**_WIRE_RC, "layer": "M5"}},
            "wire-rc must set resistance .* or layer alone",
        ),
        (
            {"wire-rc": {"resistance": 0, "capacitance": 0.17}},
            "wire-rc.resistance must be a positive number, got 0",
        ),
        (
            {"wire-rc": {"resistance": 0.06, "capacitance": -1}},
            "wire-rc.capacitance must be a number >= 0, got -1",
        ),
        (
            {"wire-rc": {"resistance": 0.06, "capacitance": None}},
            "wire-rc.capacitance must be a number",
        ),
        ({"wire-rc": {"layer": ""}}, "wire-rc.layer must be a routing layer name"),
        ({"wire-rc": {"layer": 5}}, "wire-rc.layer must be a routing layer name"),
        ({"after-timing": "yes"}, "after-timing must be true, false or null"),
        ({"after-timing": 1}, "after-timing must be true, false or null"),
    ],
)
def test_a_bad_wire_rc_or_after_timing_is_refused_naming_the_key(design, words):
    with pytest.raises(FatalRtlBuddyError, match=words):
        _platform(post_route_repair={"repair-design": design, "setup-margin": 0})


def test_timing_wire_rc_is_read_merged_and_cleared_like_the_other_fields():
    platform = _platform(
        post_route_repair={"setup-margin": 0, "timing-wire-rc": _WIRE_RC}
    )
    assert platform.get_post_route_repair().timing_wire_rc == WireRc(0.06, 0.17)
    assert platform.get_post_route_repair().repair_design is None

    def resolved(run):
        layer = read_post_route_repair("run", run)
        return platform.with_run_repairs(UNSET, layer, UNSET, "r")

    layered = resolved({"timing-wire-rc": {"layer": "M5"}}).get_post_route_repair()
    assert layered.timing_wire_rc == WireRc(layer="M5")
    assert resolved({"timing-wire-rc": None}).get_post_route_repair() == (
        PostRouteRepair(setup_margin=0.0)
    )
    assert resolved({"hold-margin": 0.01}).get_post_route_repair().timing_wire_rc == (
        WireRc(0.06, 0.17)
    )


@pytest.mark.parametrize(
    "block, words",
    [
        (
            {"setup-margin": 0, "timing-wire-rc": {"resistance": 0.06}},
            "post-route-repair.timing-wire-rc must set resistance",
        ),
        (
            {"setup-margin": 0, "timing-wire-rc": {"layer": ""}},
            "post-route-repair.timing-wire-rc.layer must be a routing layer name",
        ),
        (
            {"repair-design": {}, "timing-wire-rc": _WIRE_RC},
            "post-route-repair.timing-wire-rc sets the wire RC of the timing repair, "
            "but the block sets no setup-margin or hold-margin",
        ),
    ],
)
def test_a_bad_or_unused_timing_wire_rc_is_refused_naming_the_key(block, words):
    with pytest.raises(FatalRtlBuddyError, match=words):
        _platform(post_route_repair=block).with_run_repairs(UNSET, UNSET, UNSET, "r")


def test_after_timing_without_timing_repair_is_refused_where_a_run_uses_it():
    platform = _platform(post_route_repair={"repair-design": {"after-timing": True}})
    with pytest.raises(
        FatalRtlBuddyError,
        match="pnr run 'r' on platform 'pl': post-route-repair.repair-design."
        "after-timing runs repair_design again after timing repair, but the block "
        "sets no setup-margin or hold-margin",
    ):
        platform.with_run_repairs(UNSET, UNSET, UNSET, "r")
    completed = platform.with_run_repairs(
        UNSET, read_post_route_repair("run", {"hold-margin": 0.0}), UNSET, "r"
    )
    assert completed.get_post_route_repair().repair_design.after_timing is True


def test_global_route_repair_design_takes_no_wire_rc_or_after_timing(tmp_path):
    from test_config_pnr_unknown_keys import _write_pnr

    from rtl_buddy.config.pnr import PnrSuiteConfig

    run = {
        "name": "a",
        "desc": "a",
        "synth": "s",
        "synth-path": "synth.yaml",
        "platform": "p",
        "floorplan": {"utilization": 0.5},
        "global-route-repair": {
            "repair-design": {"wire-rc": _WIRE_RC, "after-timing": True}
        },
    }
    with pytest.raises(FatalRtlBuddyError) as exc:
        PnrSuiteConfig(_write_pnr(tmp_path, run))
    assert "global-route-repair.repair-design: unknown key 'wire-rc'" in str(exc.value)
    assert "unknown key 'after-timing'" in str(exc.value)


def test_repair_steps_without_wire_rc_or_after_timing_render_as_before():
    steps = pnr_openroad._repair_steps_tcl(
        "T", RepairDesign(slew_margin=20.0), 0.1, 0.0, 1000.0, "legalize\n"
    )
    assert steps == (
        'puts ">>> T: repair_design -slew_margin 20"\n'
        "repair_design -slew_margin 20\n"
        'puts ">>> T: legalize after repair_design"\n'
        "legalize\n"
        'puts ">>> T: repair_timing -setup -setup_margin 0.1 (setup margin 0.1 ns '
        'in Liberty time unit 1ns)"\n'
        "repair_timing -setup -setup_margin 0.1\n"
        'puts ">>> T: repair_timing -hold -setup_margin 0.1 (hold margin 0 ns, '
        'setup margin 0.1 ns in Liberty time unit 1ns)"\n'
        "repair_timing -hold -setup_margin 0.1\n"
    )


def test_repair_steps_set_the_wire_rc_around_all_their_repairs():
    steps = pnr_openroad._repair_steps_tcl(
        "T",
        RepairDesign(slew_margin=20.0, wire_rc=WireRc(layer="M5"), after_timing=True),
        None,
        0.0,
        1.0,
        None,
    ).splitlines()
    commands = [line for line in steps if not line.startswith("puts")]
    assert commands == [
        "rb::rc::save",
        "rb::rc::apply {layer {M5}}",
        "repair_design -slew_margin 20",
        "repair_timing -hold",
        "repair_design -slew_margin 20",
        "rb::rc::restore",
    ]
    logged = [line for line in steps if line.startswith("puts")]
    assert logged == [
        'puts ">>> T: repair_design -slew_margin 20 (wire-rc: signal wire RC '
        '[rb::rc::describe])"',
        'puts ">>> T: repair_timing -hold (hold margin 0 ns, signal wire RC '
        '[rb::rc::describe] for the nets it changes)"',
        'puts ">>> T: repair_design -slew_margin 20 after timing repair (wire-rc: '
        'signal wire RC [rb::rc::describe])"',
    ]


#: OpenROAD's signal and clock wire RC per scene, horizontal and vertical apart, as `est` keeps them: two scenes whose session RC differs, a layer `M5` with RC set for scene `ss` only. The signal RC setters check their arguments as SWIG does, the count and then each value, before they set anything, and take `::est_arity` of them: 4 (a technology, NULL here, then scene, res, cap) by default, 3 (no technology) for an OpenROAD built before July 2026 such as 26Q2. A scene is an object unless `::scene_objects` is 0, as on 26Q2, where it is its name: `sta::get_name` gives an object's name (`slow` for `ss`, `fast` for `ff`, so a describe that skips it names the handle) and raises on a name.
_EST_STUBS = r"""
namespace eval sta {}
namespace eval est {}
namespace eval ord {}
if {![info exists ::est_arity]} { set ::est_arity 4 }
if {![info exists ::scene_objects]} { set ::scene_objects 1 }
set ::est_rejected 0
proc sta::scenes {} { return {ss ff} }
proc sta::is_object {object} { return $::scene_objects }
proc sta::get_name {scene} {
    if {!$::scene_objects} { error "get_property $scene is not an object." }
    return [dict get {ss slow ff fast} $scene]
}
proc est_set_signal {dir args} {
    if {[llength $args] != $::est_arity} {
        incr ::est_rejected
        error "Wrong # args.:est::set_${dir}_wire_signal_rc_cmd"
    }
    lassign [lrange $args end-2 end] scene res cap
    if {![string is double -strict $res] || ![string is double -strict $cap]
        || ($::est_arity == 4 && [lindex $args 0] ne "NULL")} {
        incr ::est_rejected
        error "TypeError in method 'set_${dir}_wire_signal_rc_cmd'"
    }
    set ::rc($scene,signal,$dir) [list $res $cap]
}
array set ::rc {
    ss,signal,h {2e6 1e-10} ss,signal,v {4e6 3e-10}
    ff,signal,h {1e6 1e-10} ff,signal,v {1e6 1e-10}
    ss,clock,h {5e6 5e-10} ss,clock,v {5e6 5e-10}
    ff,clock,h {5e6 5e-10} ff,clock,v {5e6 5e-10}
}
proc est::set_h_wire_signal_rc_cmd {args} { est_set_signal h {*}$args }
proc est::set_v_wire_signal_rc_cmd {args} { est_set_signal v {*}$args }
proc rc_mean {scene index} {
    expr {([lindex $::rc($scene,signal,h) $index]
           + [lindex $::rc($scene,signal,v) $index]) / 2.0}
}
proc est::wire_signal_resistance {scene} { rc_mean $scene 0 }
proc est::wire_signal_capacitance {scene} { rc_mean $scene 1 }
proc ord::get_db_tech {} { return tech }
proc tech {method name} { expr {$name eq "M5" ? "layer_M5" : "NULL"} }
proc est::layer_resistance {layer scene} { expr {$scene eq "ss" ? 9e6 : 0} }
proc est::layer_capacitance {layer scene} { expr {$scene eq "ss" ? 9e-10 : 0} }
proc est::dblayer_wire_rc {layer} { return {7e6 7e-10} }
proc state {} {
    set out {}
    foreach scene {ss ff} {
        foreach kind {signal clock} {
            foreach d {h v} {
                lassign $::rc($scene,$kind,$d) res cap
                lappend out [format "%s %s %s %g %g" $scene $kind $d $res $cap]
            }
        }
    }
    return [join $out ", "]
}
set ::seen {}
proc repair_design {args} { lappend ::seen "repair_design: [state]" }
proc repair_timing {args} { lappend ::seen "repair_timing: [state]" }
"""


#: The `est::` signal RC setters and scenes of OpenROAD 26Q2, and of a build from July 2026 on.
_BUILDS = {"26Q2": "set ::est_arity 3\nset ::scene_objects 0\n", "later": ""}


def _wire_rc_tcl(script: str, build: str = "later") -> str:
    return _tcl_eval(
        _BUILDS[build]
        + _EST_STUBS
        + files("rtl_buddy.pnr").joinpath("wire_rc.tcl").read_text()
        + "set before [state]\n"
        + script
    )


def _rc_state(**signal) -> str:
    """The stub's RC, as `state` prints it, with each scene's signal RC replaced by `signal` (scene -> h and v)."""
    rc = {
        "ss signal h": "2e+06 1e-10",
        "ss signal v": "4e+06 3e-10",
        "ss clock h": "5e+06 5e-10",
        "ss clock v": "5e+06 5e-10",
        "ff signal h": "1e+06 1e-10",
        "ff signal v": "1e+06 1e-10",
        "ff clock h": "5e+06 5e-10",
        "ff clock v": "5e+06 5e-10",
    }
    for scene, value in signal.items():
        rc[f"{scene} signal h"] = rc[f"{scene} signal v"] = value
    return ", ".join(f"{k} {v}" for k, v in rc.items())


@pytest.mark.parametrize(
    "wire_rc, signal",
    [
        (
            WireRc(resistance=0.06, capacitance=0.17),
            {"ss": "6e+07 1.7e-10", "ff": "6e+07 1.7e-10"},
        ),
        (WireRc(layer="M5"), {"ss": "9e+06 9e-10", "ff": "7e+06 7e-10"}),
    ],
    ids=["rc", "layer"],
)
@pytest.mark.parametrize("build", list(_BUILDS))
def test_every_repair_of_the_steps_runs_at_the_wire_rc(wire_rc, signal, build):
    """Each `repair_design` and `repair_timing` sees the `wire-rc` signal RC in every scene (a layer's RC for the scene, else its LEF RC); the session after gets back the RC it had, horizontal and vertical apart. Clock RC never changes."""
    steps = pnr_openroad._repair_steps_tcl(
        "T", RepairDesign(wire_rc=wire_rc, after_timing=True), 0.0, 0.0, 1.0, None
    )
    result = _wire_rc_tcl(
        steps + "set result [join [concat $::seen [list [state]]] \\n]\n", build
    )
    *_printed, design, setup, hold, again, after = result.split("\n")
    assert design == again == f"repair_design: {_rc_state(**signal)}"
    assert setup == hold == f"repair_timing: {_rc_state(**signal)}"
    assert after == _rc_state()


@pytest.mark.parametrize("build", list(_BUILDS))
def test_the_log_names_the_signal_wire_rc_of_each_repair_step(build):
    steps = pnr_openroad._repair_steps_tcl(
        "T",
        RepairDesign(wire_rc=WireRc(resistance=0.06, capacitance=0.17)),
        0.0,
        None,
        1.0,
        None,
    )
    printed = _wire_rc_tcl(steps + "set result {}\n", build).strip().splitlines()
    assert printed == [
        ">>> T: repair_design (wire-rc: signal wire RC 0.06 kohm/um, 0.17 fF/um)",
        ">>> T: repair_timing -setup (setup margin 0 ns, signal wire RC "
        "0.06 kohm/um, 0.17 fF/um for the nets it changes)",
    ]


@pytest.mark.parametrize(
    "hold_ns, sides",
    [(0.0, None), (None, ("hold",))],
    ids=["zero margin", "no margin"],
)
def test_an_ideal_hold_repair_without_a_margin_is_one_call(hold_ns, sides):
    steps = pnr_openroad._repair_steps_tcl(
        "T", None, 0.1, hold_ns, 1000.0, None, sides=sides, ideal_hold=True
    ).splitlines()
    assert [line for line in steps if not line.startswith("puts")][-1:] == [
        "rb::rc::ideal { repair_timing -hold -setup_margin 0.1 }"
    ]
    assert sum("repair_timing -hold" in line for line in steps) == 2
    assert steps[-2].endswith(', no signal wire RC for the nets it changes)"')


def test_an_ideal_hold_repair_clears_failing_endpoints_before_it_adds_the_margin():
    """The first hold call passes no hold margin and runs in `rb::rc::ideal`; the call with the margin follows outside it. The setup repair and a hold repair without `ideal_hold` are as before."""
    args = ("T", None, 0.1, 0.05, 1000.0, None)
    plain = pnr_openroad._repair_steps_tcl(*args, max_buffer_percent=5.0)
    steps = pnr_openroad._repair_steps_tcl(
        *args, max_buffer_percent=5.0, ideal_hold=True
    )
    assert "rb::rc" not in plain
    setup, hold = (
        plain[: plain.index('puts ">>> T: repair_timing -hold')],
        (plain[plain.index('puts ">>> T: repair_timing -hold') :]),
    )
    assert steps == (
        setup
        + 'puts ">>> T: repair_timing -hold -setup_margin 0.1 -max_buffer_percent 5 '
        "(hold margin 0 ns, setup margin 0.1 ns in Liberty time unit 1ns, "
        'no signal wire RC for the nets it changes)"\n'
        "rb::rc::ideal { repair_timing -hold -setup_margin 0.1 "
        "-max_buffer_percent 5 }\n" + hold
    )
    assert hold.endswith(
        "\nrepair_timing -hold -hold_margin 0.05 -setup_margin 0.1 "
        "-max_buffer_percent 5\n"
    )


@pytest.mark.parametrize(
    "design, around",
    [
        (None, _rc_state()),
        (
            RepairDesign(wire_rc=WireRc(resistance=0.06, capacitance=0.17)),
            _rc_state(ss="6e+07 1.7e-10", ff="6e+07 1.7e-10"),
        ),
    ],
    ids=["session rc", "wire-rc"],
)
@pytest.mark.parametrize("build", list(_BUILDS))
def test_the_ideal_hold_repair_sees_no_signal_wire_rc_and_the_next_gets_it_back(
    design, around, build
):
    """Inside `rb::rc::ideal` every scene's signal RC is zero and the clock RC is untouched; the hold call with the margin sees the RC the steps had (the session's, or `wire-rc`), horizontal and vertical apart, and the session after them its own."""
    steps = pnr_openroad._repair_steps_tcl(
        "T", design, None, 0.05, 1.0, None, ideal_hold=True
    )
    result = _wire_rc_tcl(
        steps + "set result [join [concat $::seen [list [state]]] \\n]\n", build
    )
    *_printed, first, second, after = result.split("\n")
    if design is not None:
        _repair_design, first, second, after = result.split("\n")[-4:]
    assert first == f"repair_timing: {_rc_state(ss='0 0', ff='0 0')}"
    assert second == f"repair_timing: {around}"
    assert after == _rc_state()


@pytest.mark.parametrize("build", list(_BUILDS))
def test_the_signal_rc_setters_are_probed_once_and_the_probe_sets_nothing(build):
    """`rb::rc::set_signal` finds the setters' form with one call they reject before setting anything, then calls every setter in that form."""
    result = _wire_rc_tcl(
        "rb::rc::save\n"
        "rb::rc::apply {resistance 0.06 capacitance 0.17}\n"
        "rb::rc::ideal { repair_timing -hold }\n"
        "rb::rc::restore\n"
        "set result [list $::est_rejected [array names ::rc NULL,*]"
        " [expr {[state] eq $before}] $rb::rc::lead]\n",
        build,
    )
    assert result == ("1 {} 1 {}" if build == "26Q2" else "1 {} 1 NULL")


@pytest.mark.parametrize("build", list(_BUILDS))
def test_the_signal_wire_rc_is_described_per_scene_by_name(build):
    """Scenes whose RC differs are named, by `sta::get_name` from the scene object or, on 26Q2, by the name `sta::scenes` gives."""
    result = _wire_rc_tcl("set result [rb::rc::describe]\n", build)
    slow, fast = ("ss", "ff") if build == "26Q2" else ("slow", "fast")
    assert result == f"{slow} 0.003 kohm/um, 0.2 fF/um; {fast} 0.001 kohm/um, 0.1 fF/um"


def test_a_failed_ideal_hold_repair_puts_the_signal_wire_rc_back():
    result = _wire_rc_tcl(
        "proc repair_timing {args} { error {RSZ-0060 Max buffer count reached.} }\n"
        "set code [catch {rb::rc::ideal { repair_timing -hold }} message]\n"
        "set result [list $code $message [expr {[state] eq $before}]]\n"
    )
    assert result == "1 {RSZ-0060 Max buffer count reached.} 1"


@pytest.mark.parametrize(
    "missing", ["sta::scenes", "est::set_h_wire_signal_rc_cmd"], ids=["scenes", "est"]
)
def test_an_ideal_hold_repair_runs_at_the_session_rc_without_scenes_or_est(missing):
    """An OpenROAD before 26Q2 has no way to read and set the RC per scene: the hold repair still runs, and the log says at which RC."""
    result = _wire_rc_tcl(
        f"rename {missing} {{}}\n"
        "set result [list [rb::rc::ideal { repair_timing -hold; expr {6 * 7} }]]\n"
        "lappend result $::seen [expr {[state] eq $before}]\n"
    )
    printed, _, result = result.rpartition("\n")
    assert "the hold repair estimates at the session's signal wire RC" in " ".join(
        printed.split()
    )
    assert result == f"42 {{{{repair_timing: {_rc_state()}}}}} 1"


def test_an_ideal_hold_repair_says_so_when_the_session_shadows_the_wire_rc():
    """A session that sets signal wire RC per technology keeps it whatever the per-scene setters are given: the hold repair runs, at that RC, and the log says so."""
    result = _wire_rc_tcl(
        "proc est::set_h_wire_signal_rc_cmd {args} {}\n"
        "proc est::set_v_wire_signal_rc_cmd {args} {}\n"
        "set result [list [rb::rc::ideal { repair_timing -hold; expr {6 * 7} }]]\n"
        "lappend result $::seen [expr {[state] eq $before}]\n"
    )
    printed, _, result = result.rpartition("\n")
    assert " ".join(printed.split()) == (
        "rb: the session sets signal wire RC per technology; the hold repair "
        "estimates at the session's signal wire RC"
    )
    assert result == f"42 {{{{repair_timing: {_rc_state()}}}}} 1"


@pytest.mark.parametrize("reroute", ["eco", "full"])
def test_only_an_eco_round_repairs_hold_on_ideal_wires_first(
    tmp_path, monkeypatch, reroute
):
    """An `eco` round times on the SPEF read over a placement estimate, so its hold repair runs twice and its script carries `wire_rc.tcl`; a `full` round estimates from global routes and repairs hold once."""
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1, "hold-margin": 0.05, "reroute": reroute},
        env={"RB_STUB_SETUP": "-0.2"},
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    hold = "repair_timing -hold -hold_margin 0.05 -setup_margin 0.1\n"
    ideal = "\nrb::rc::ideal { repair_timing -hold -setup_margin 0.1 }\n"
    wire_rc = files("rtl_buddy.pnr").joinpath("wire_rc.tcl").read_text()
    if reroute == "eco":
        assert r1.index(wire_rc) < r1.index("\nrb::eco::repair 1 {\n")
        assert r1.index(ideal) < r1.index("\n" + hold)
        # The stub has no scenes or `est::` setters.
        log = (artefacts / "pnr.log").read_text()
        assert "estimates at the session's signal wire RC" in " ".join(log.split())
    else:
        assert "rb::rc" not in r1
        assert r1.count("repair_timing -hold") == 2  # the log line and the call
        assert "\n" + hold in r1


def test_an_eco_round_without_a_hold_repair_carries_no_wire_rc_commands(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1},
        env={"RB_STUB_SETUP": "-0.2"},
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "rb::eco::repair 1 {" in r1
    assert "rb::rc" not in r1


_TIMING_RC = WireRc(resistance=0.03, capacitance=0.15)


@pytest.mark.parametrize(
    "design_rc, design_state",
    [
        (WireRc(resistance=0.06, capacitance=0.17), {"ss": "6e+07 1.7e-10"}),
        (None, {}),
    ],
    ids=["with wire-rc", "alone"],
)
def test_timing_wire_rc_is_the_rc_of_the_timing_repairs_alone(design_rc, design_state):
    """`repair_design`, before and after the timing repair, sees `wire-rc`, or the session's RC without one; each `repair_timing` sees `timing-wire-rc`, the first hold call none; the session gets its own back."""
    if design_state:
        design_state["ff"] = design_state["ss"]
    steps = pnr_openroad._repair_steps_tcl(
        "T",
        RepairDesign(wire_rc=design_rc, after_timing=True),
        0.0,
        0.05,
        1000.0,
        None,
        ideal_hold=True,
        timing_wire_rc=_TIMING_RC,
    )
    commands = [line.split()[0] for line in steps.splitlines() if "puts" not in line]
    assert commands == [
        "rb::rc::save",
        *(["rb::rc::apply"] if design_rc else []),
        "repair_design",
        "rb::rc::apply",
        "repair_timing",
        "rb::rc::ideal",
        "repair_timing",
        "rb::rc::apply" if design_rc else "rb::rc::restore",
        "repair_design",
        "rb::rc::restore",
    ]
    assert "rb::rc::apply {resistance 0.03 capacitance 0.15} timing-wire-rc\n" in steps
    result = _wire_rc_tcl(
        steps + "set result [join [concat $::seen [list [state]]] \\n]\n"
    )
    design, setup, ideal, hold, again, after = result.split("\n")[-6:]
    timing = _rc_state(ss="3e+07 1.5e-10", ff="3e+07 1.5e-10")
    assert design == again == f"repair_design: {_rc_state(**design_state)}"
    assert setup == hold == f"repair_timing: {timing}"
    assert ideal == f"repair_timing: {_rc_state(ss='0 0', ff='0 0')}"
    assert after == _rc_state()
    printed = result.split("\n")[:-6]
    assert sum("signal wire RC 0.03 kohm/um, 0.15 fF/um" in p for p in printed) == 2


def test_a_timing_wire_rc_failure_names_its_key():
    result = _wire_rc_tcl(
        "set result [list [catch {rb::rc::apply {layer M9} timing-wire-rc} m] $m]\n"
    )
    assert result == "1 {post-route-repair.timing-wire-rc: no layer M9}"


@pytest.mark.parametrize("reroute", ["eco", "full"])
def test_a_round_applies_the_timing_wire_rc_before_its_timing_repairs(
    tmp_path, monkeypatch, reroute
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={
            "repair-design": {"slew-margin": 20},
            "setup-margin": 0.1,
            "timing-wire-rc": {"layer": "M5"},
            "reroute": reroute,
        },
        env={"RB_STUB_SETUP": "-0.2"},
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    order = [
        files("rtl_buddy.pnr").joinpath("wire_rc.tcl").read_text(),
        "\nrb::rc::save\n",
        "\nrepair_design -slew_margin 20\n",
        "\nrb::rc::apply {layer {M5}} timing-wire-rc\n",
        " {repair_timing -setup -setup_margin 0.1}\nrb::rc::restore\n",
    ]
    at = 0
    for text in order:
        at = r1.index(text, at) + len(text) - 1


def test_timing_wire_rc_alone_fails_at_setup_without_scenes(tmp_path, monkeypatch):
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"hold-margin": 0.0, "timing-wire-rc": {"layer": "M5"}},
    )
    monkeypatch.setattr(backend, "_has_tcl_command", lambda cmd: cmd != "sta::scenes")
    monkeypatch.setattr(pnr_openroad.subprocess, "run", lambda *a, **k: None)

    res = backend.run()

    assert res.results["fail_stage"] == "setup"
    assert res.results["desc"].startswith(
        "post-route-repair.timing-wire-rc needs OpenROAD's sta::scenes"
    )
    message = _human_message(
        "pnr.wire_rc_unsupported",
        {"pnr": "demo", "exe": "openroad", "key": "timing-wire-rc"},
    )
    assert "post-route-repair.timing-wire-rc needs" in message
    assert message.endswith("upgrade OpenROAD or drop timing-wire-rc")


def test_an_unknown_wire_rc_layer_fails_the_session():
    result = _wire_rc_tcl(
        "set result [list [catch {rb::rc::apply {layer M9}} message] $message]\n"
    )
    assert result == ("1 {post-route-repair.repair-design.wire-rc: no layer M9}")


def test_a_wire_rc_the_session_shadows_fails_the_session():
    result = _wire_rc_tcl(
        "proc est::set_h_wire_signal_rc_cmd {args} {}\n"
        "proc est::set_v_wire_signal_rc_cmd {args} {}\n"
        "set result [catch {rb::rc::apply {resistance 0.06 capacitance 0.17}} m]\n"
        "append result { } [string match {*did not take effect*} $m]\n"
    )
    assert result == "1 1"


@pytest.mark.parametrize("where", ["platform", "run"])
@pytest.mark.parametrize(
    "missing", ["sta::scenes", "est::set_h_wire_signal_rc_cmd"], ids=["scenes", "est"]
)
def test_wire_rc_fails_at_setup_without_scenes_or_est_rc_commands(
    tmp_path, monkeypatch, missing, where
):
    """An OpenROAD whose OpenSTA has corners rather than scenes, or no `est::` wire RC commands (before 26Q2), is refused at setup, whether the platform or the run sets `wire-rc`."""
    design = {"repair-design": {"wire-rc": {"layer": "M5"}}}
    backend, _artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**design, "hold-margin": 0.0}
        if where == "platform"
        else {"hold-margin": 0.0},
    )
    if where == "run":
        backend.pnr_cfg = replace(
            backend.pnr_cfg, post_route_repair=read_post_route_repair("run", design)
        )
    monkeypatch.setattr(backend, "_has_tcl_command", lambda cmd: cmd != missing)
    launched = []
    monkeypatch.setattr(
        pnr_openroad.subprocess, "run", lambda *a, **k: launched.append(a)
    )

    res = backend.run()

    assert res.results["fail_stage"] == "setup"
    assert "sta::scenes and est:: wire RC commands" in res.results["desc"]
    assert launched == []
    assert "upgrade OpenROAD or drop wire-rc" in _human_message(
        "pnr.wire_rc_unsupported", {"pnr": "demo", "exe": "openroad"}
    )


_PR_RC = {
    "repair-design": {"slew-margin": 20, "wire-rc": _WIRE_RC, "after-timing": True},
    "setup-margin": 0.1,
    "hold-margin": 0.0,
}


@pytest.mark.parametrize("reroute", ["eco", "full"])
def test_a_round_repairs_at_the_wire_rc_and_designs_again_before_legalizing(
    tmp_path, monkeypatch, reroute
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR_RC, "reroute": reroute},
        env={"RB_STUB_SETUP": "-0.2"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert files("rtl_buddy.pnr").joinpath("wire_rc.tcl").read_text() in r1
    apply = "rb::rc::apply {resistance 0.06 capacitance 0.17}\n"
    hold = "repair_timing -hold -setup_margin 0.1"
    order = [
        "\nrb::rc::save\n" + apply,
        "repair_design -slew_margin 20\n",
        " {repair_timing -setup -setup_margin 0.1}\n",
        f"\nrb::rc::ideal {{ {hold} }}\n" if reroute == "eco" else f"\n{hold}\n",
        "after timing repair (wire-rc",
        "repair_design -slew_margin 20\nrb::rc::restore\n",
    ]
    at = 0
    for text in order:
        at = r1.index(text, at) + len(text)
    # Legalized after the second repair_design, then routed.
    tail = r1[at:]
    assert tail.index("\ndetailed_placement") < tail.index("\ndetailed_route \\")
    log = (artefacts / "pnr.log").read_text()
    assert "after timing repair (wire-rc: signal wire RC" in log


def test_a_round_without_wire_rc_or_after_timing_sets_no_wire_rc(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"repair-design": {"slew-margin": 20}, "setup-margin": 0.1},
        env={"RB_STUB_SETUP": "-0.2"},
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "rb::rc" not in r1
    assert r1.count("\nrepair_design") == 1


@pytest.mark.parametrize(
    "changed",
    [
        {"wire-rc": {"layer": "M5"}},
        {"wire-rc": None},
        {"after-timing": False},
    ],
)
def test_a_resume_after_post_route_repair_refuses_a_changed_wire_rc_or_after_timing(
    tmp_path, monkeypatch, changed
):
    first, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_RC,
        stages=True,
        env={"RB_STUB_SETUP": "-0.2 0.01"},
    )
    assert first.run().results["result"] == "PASS"
    (first_dir,) = _runs(artefacts)
    design = {**_PR_RC["repair-design"], **changed}

    def _again(post_route):
        backend, _artefacts = _repair_backend(
            tmp_path,
            monkeypatch,
            post_route=post_route,
            stages=True,
            resume=str(first_dir),
            resume_from="finish",
            env={"RB_STUB_SETUP": "-0.2 0.01"},
        )
        return backend.run().results

    refused = _again({**_PR_RC, "repair-design": design})
    assert refused["fail_stage"] == "resume", refused
    assert "06_post_route_repair.tcl script generated now differs" in refused["desc"]
    assert _again(_PR_RC)["result"] == "PASS"


def test_the_abstract_digest_names_wire_rc_and_after_timing_only_when_set(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _pnr_cfg(tmp_path, ())

    def _digest(design):
        platform = _real_platform(
            tmp_path,
            post_route_repair={"repair-design": design, "setup-margin": 0.1},
        )
        return pnr_abstract.abstract_config(pnr_cfg, platform)["post_route_repair"]

    assert _digest({"slew-margin": 20})["repair_design"] == {
        "slew_margin": 20.0,
        "cap_margin": None,
        "max_wire_length": None,
    }
    assert _digest({"wire-rc": _WIRE_RC})["repair_design"]["wire_rc"] == {
        "resistance": 0.06,
        "capacitance": 0.17,
    }
    assert _digest({"wire-rc": {"layer": "M5"}})["repair_design"]["wire_rc"] == {
        "layer": "M5"
    }
    assert _digest({"after-timing": True})["repair_design"]["after_timing"] is True
    assert "after_timing" not in _digest({"after-timing": False})["repair_design"]


# -- electrical violators and the electrical round ----------------------------------


def test_electrical_repair_takes_margins_a_run_overrides_field_by_field():
    platform = _platform(
        post_route_repair={"setup-margin": 0, "electrical-repair": {"slew-margin": 20}}
    )
    assert platform.get_post_route_repair().electrical_repair == RepairDesign(
        slew_margin=20.0
    )
    run = read_post_route_repair("run", {"electrical-repair": {"cap-margin": 10}})
    resolved = platform.with_run_repairs(UNSET, run, UNSET, "r").get_post_route_repair()
    assert resolved.electrical_repair == RepairDesign(slew_margin=20.0, cap_margin=10.0)
    off = read_post_route_repair("run", {"electrical-repair": None})
    resolved = platform.with_run_repairs(UNSET, off, UNSET, "r").get_post_route_repair()
    assert resolved.electrical_repair is None
    unset = _platform(post_route_repair={"setup-margin": 0})
    assert unset.get_post_route_repair().electrical_repair is None
    defaults = _platform(post_route_repair={"setup-margin": 0, "electrical-repair": {}})
    assert defaults.get_post_route_repair().electrical_repair == RepairDesign()


@pytest.mark.parametrize(
    "value, words",
    [
        ({"slew-margin": 150}, "electrical-repair.slew-margin must be a number from 0"),
        ({"cap-margin": "x"}, "electrical-repair.cap-margin must be a number"),
        (5, "electrical-repair must be a mapping of slew-margin, cap-margin"),
    ],
)
def test_a_bad_electrical_repair_is_refused_naming_the_key(value, words):
    with pytest.raises(FatalRtlBuddyError, match=re.escape(words)):
        read_post_route_repair("run", {"electrical-repair": value})


def test_the_electrical_round_repairs_at_its_margins_and_the_repair_design_wire_rc():
    repair = PostRouteRepair(
        repair_design=RepairDesign(
            slew_margin=20.0,
            max_wire_length=100.0,
            wire_rc=WireRc(layer="M5"),
            after_timing=True,
        ),
        setup_margin=0.0,
        electrical_repair=RepairDesign(slew_margin=10.0, cap_margin=5.0),
    )
    assert repair.electrical_design() == RepairDesign(
        slew_margin=10.0, cap_margin=5.0, wire_rc=WireRc(layer="M5"), after_timing=True
    )
    assert replace(repair, repair_design=None).electrical_design() == RepairDesign(
        slew_margin=10.0, cap_margin=5.0, after_timing=True
    )
    # Without a timing side there is no timing repair to follow.
    assert replace(repair, setup_margin=None).electrical_design() == RepairDesign(
        slew_margin=10.0, cap_margin=5.0, wire_rc=WireRc(layer="M5")
    )
    assert replace(repair, electrical_repair=None).electrical_design() is None


def _electrical(setup, slew, cap=0, drcs=0):
    timing = _timing(setup)
    if slew is not None:
        timing |= {
            "max_slew_violation_count": slew,
            "max_capacitance_violation_count": cap,
        }
    return {"timing": timing, "drcs": drcs}


@pytest.mark.parametrize(
    "new, best, breaks",
    [
        # Fewer violators at the same timing and DRCs.
        (_electrical(-100.0, 0), _electrical(-100.0, 3), True),
        (_electrical(-100.0, 0), _electrical(-100.0, 0, cap=2), True),
        (_electrical(-100.0, 25), _electrical(-100.0, 26), True),
        (_electrical(-100.0, 0, drcs=1), _electrical(-100.0, 3, drcs=1), True),
        # Met timing ties whatever the positive slack.
        (_electrical(20.0, 0), _electrical(10.0, 9), True),
        (_electrical(-100.0, 3), _electrical(-100.0, 3), False),
        (_electrical(-100.0, 3), _electrical(-100.0, 0), False),
        # Not a tie: other timing or other DRCs.
        (_electrical(-150.0, 0), _electrical(-100.0, 3), False),
        (_electrical(-50.0, 0), _electrical(-100.0, 3), False),
        (_electrical(-100.0, 0), _electrical(-100.0, 3, drcs=1), False),
        (_electrical(-100.0, 0, drcs=1), _electrical(-100.0, 3), False),
        # Counts the extraction did not report decide nothing.
        (_electrical(-100.0, None), _electrical(-100.0, 3), False),
        (_electrical(-100.0, 0), _electrical(-100.0, None), False),
    ],
)
def test_fewer_electrical_violators_break_a_tie_on_timing_and_drcs(new, best, breaks):
    assert pnr_openroad._electrically_cleaner(new, best, ["setup"]) is breaks


def test_electrical_violators_do_not_outrank_timing_or_drcs():
    assert pnr_openroad._round_improves(
        _electrical(-50.0, 3), _electrical(-100.0, 0), ["setup"]
    )
    assert pnr_openroad._round_improves(
        _electrical(-100.0, 3), _electrical(-100.0, 0, drcs=1), ["setup"]
    )
    assert not pnr_openroad._round_improves(
        _electrical(-100.0, 0), _electrical(-100.0, 3), ["setup"]
    )


_PR_E = {
    "repair-design": {"slew-margin": 20},
    "setup-margin": 0.1,
    "rounds": 1,
    "electrical-repair": {"slew-margin": 10, "cap-margin": 5},
}


@pytest.mark.parametrize("reroute", ["eco", "full"])
def test_the_electrical_round_repairs_the_best_round_s_violators(
    tmp_path, monkeypatch, reroute
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR_E, "reroute": reroute},
        gate=True,
        env={
            "RB_STUB_SETUP": "-0.1 -0.05 -0.05",
            "RB_STUB_SLEW": "0 2 0",
            "RB_STUB_CAP": "0 1 0",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["round"] for r in rounds] == [0, 1, 2]
    assert [r.get("electrical_round") for r in rounds] == [None, None, True]
    assert [r["max_slew_violation_count"] for r in rounds] == [0, 2, 0]
    assert [r["max_capacitance_violation_count"] for r in rounds] == [0, 1, 0]
    assert [r["best_round"] for r in rounds] == [0, 1, 2]
    done = _done(run_dir)
    assert done["kept_round"] == 2
    assert done["repaired_rounds"] == 1
    assert done["stop"] == "last_round"
    assert done["electrical_round"] == {
        "round": 2,
        "source_round": 1,
        "status": "kept",
        "reason": (
            "round 1 has 2 max-slew, 1 max-capacitance violator(s); round 2 has no "
            "violators (setup WNS -0.0500 ns, hold WNS 0.0000 ns, 0 DRC "
            "violation(s)) and is kept"
        ),
    }
    assert (
        res.results["post_route_repair"]["electrical_round"]
        == (done["electrical_round"])
    )
    assert "post-route electrical round 2 kept" in res.results["desc"]
    # The round repairs the best round's database on its SPEF, then timing at the block's margins.
    assert (run_dir / "06_post_route_repair.best.odb").samefile(
        run_dir / "06_post_route_repair.r1.odb"
    )
    assert (run_dir / "06_post_route_repair.best.spef").samefile(
        run_dir / "06_post_route_repair.r1.spef"
    )
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r2.odb"
    )
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert "read_db [file join $RB_RUN_DIR 06_post_route_repair.best.odb]" in r2
    assert re.search(r"^read_spef .*06_post_route_repair\.best\.spef\]$", r2, re.M)
    commands = [
        line
        for line in r2.splitlines()
        if line.startswith(("repair_design", "repair_timing", "rb::setup::repair"))
    ]
    assert commands == [
        "repair_design -slew_margin 10 -cap_margin 5",
        "rb::setup::repair {post_route_repair} {2} 3 0.1 "
        "{Post-route repair round 2 (electrical): } "
        "{repair_timing -setup -setup_margin 0.1}",
        "repair_design -slew_margin 10 -cap_margin 5",
    ]
    assert "\ndetailed_placement" in r2 and "\ndetailed_route \\" in r2
    if reroute == "full":
        assert "destroyNetWires" in r2
    else:
        assert "\nrb::eco::repair 2 {\n" in r2
    log = (artefacts / "pnr.log").read_text()
    assert ">>> rb: begin 06_post_route_repair round 2 electrical repair\n" in log
    assert (
        ">>> Post-route repair round 2 (electrical): repair_design -slew_margin 10 "
        "-cap_margin 5\n" in log
    )
    assert (
        "06_post_route_repair.r2.repair.tcl"
        in pnr_openroad.stage_scripts(str(run_dir), "post_route_repair")[-2]
    )


def test_the_electrical_round_inherits_the_repair_design_wire_rc(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR_E, "repair-design": {"wire-rc": {"layer": "M5"}}},
        env={
            "RB_STUB_SETUP": "-0.1 -0.05",
            "RB_STUB_SLEW": "0 2",
            "RB_STUB_CAP": "0 0",
        },
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r2 = (run_dir / "06_post_route_repair.r2.repair.tcl").read_text()
    assert "rb::rc::apply {layer {M5}}\n" in r2
    assert "\nrepair_design -slew_margin 10 -cap_margin 5\nrb::rc::restore\n" in r2


def _verbose(check: str, pin: str, scene: str, limit: str, value: str) -> str:
    """One check as `report_check_types -verbose` prints it; `scene` is empty on a design with one scene."""
    corner = f" (corner {scene})" if scene else ""
    return (
        f"Pin {pin} ^{corner}\nmax {check} {limit}\n{check}     {value}\n"
        f"----------------\nSlack    -0.100000 (VIOLATED)\n\n"
    )


#: The electrical round's violators on the extracted parasitics, as `report_check_types -verbose` prints them: each pin's worst scene, and a capacitance row without one.
_EXTRACTED = (
    "max slew\n\n"
    + _verbose("slew", "u_a/A", "ss", "1.500000", "1.600000")
    + _verbose("slew", "u_b/A", "ss", "1.500000", "1.700000")
    + _verbose("slew", "u_f/A", "ss", "1.500000", "1.650000")
    + _verbose("slew", "u_k/CK", "ss", "1.500000", "1.600000")
    + _verbose("slew", "u_t/A", "ss", "1.500000", "1.600000")
    + _verbose("slew", "u_z/A", "ss", "1.500000", "1.600000")
    + _verbose("slew", "out1", "ss", "1.500000", "1.600000")
    + "max capacitance\n\n"
    + _verbose("capacitance", "u_c/X", "", "0.200000", "0.250000")
    + "max fanout\n\n"
    + "Pin u_d/X\nmax fanout 10\nfanout     12\n----\nSlack -2 (VIOLATED)\n"
)
#: Their estimates, {check pin scene limit value}: u_a/A is within its limit at its row's scene, ss, though over the margin at tt; u_a/A and u_f/A share a net; u_k/CK is a clock pin, u_t/A on a dont_touch net and u_z/A on a constant one.
_ESTIMATED = (
    "{slew u_a/A ss 1.5 0.98} {slew u_a/A tt 1.5 1.45} {slew u_b/A ss 1.5 1.4} "
    "{slew u_f/A ss 1.5 1.0} {slew u_k/CK ss 1.5 0.5} {slew u_t/A ss 1.5 0.5} "
    "{slew u_z/A ss 1.5 0.5} {capacitance u_c/X ss 0.2 0.15}"
)
_UNSEEN_ENV = {
    "RB_STUB_EXTRACTED": _EXTRACTED,
    "RB_STUB_ESTIMATED": _ESTIMATED,
    "RB_STUB_NETS": "u_a/A n_a u_f/A n_a",
    "RB_STUB_CLOCK": "u_k/CK",
    "RB_STUB_CONSTANT": "net_u_z/A",
    "RB_STUB_DONT_TOUCH": "net_u_t/A",
}


@pytest.mark.parametrize("wire_rc", [False, True])
def test_the_electrical_round_names_the_violators_its_repair_did_not_see(
    tmp_path, monkeypatch, wire_rc
):
    """Its `repair_design` buffers on the placement estimate, so a violator within its limit less the round's margin there is left; the kept round's extraction names each such violator, leaving out those `repair_design` skips whatever the parasitics, and the run warns with the knobs."""
    design = {"wire-rc": {"layer": "M5"}} if wire_rc else {"slew-margin": 20}
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR_E, "repair-design": design},
        env={
            "RB_STUB_SETUP": "-0.1 -0.05 -0.04",
            "RB_STUB_SLEW": "0 2 2",
            "RB_STUB_CAP": "0 1 1",
            **_UNSEEN_ENV,
        },
    )
    logged = _logged(monkeypatch)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    assert _done(run_dir)["electrical_round"]["status"] == "kept"
    unseen = [
        {
            "check": "slew",
            "pin": "u_a/A",
            "limit": 1.5,
            "extracted": 1.6,
            "estimated": 0.98,
        },
        {
            "check": "slew",
            "pin": "u_f/A",
            "limit": 1.5,
            "extracted": 1.65,
            "estimated": 1.0,
        },
        {
            "check": "capacitance",
            "pin": "u_c/X",
            "limit": 0.2,
            "extracted": 0.25,
            "estimated": 0.15,
        },
    ]
    assert _done(run_dir)["electrical_round"]["unseen"] == unseen
    assert res.results["post_route_repair"]["electrical_round"]["unseen"] == unseen
    (warning,) = [f for lvl, e, f in logged if e == "pnr.electrical_round_unseen"]
    assert (warning["round"], warning["count"], warning["violators"]) == (
        2,
        3,
        unseen,
    )
    message = _human_message("pnr.electrical_round_unseen", warning)
    assert "u_a/A (slew 1.6 extracted, 0.98 estimated, limit 1.5)" in message
    assert "post-route-repair.repair-design.wire-rc" in message
    assert "placement.repair-design.max-wire-length" in message
    # Each net is looked up once, and estimated once at each scene a row names
    # (every scene for a row without one).
    log = (artefacts / "pnr.log").read_text()
    assert log.count("stub: db net n_a\n") == 1
    assert log.count("stub: estimate n_a ss\n") == 1
    assert log.count("stub: estimate net_u_c/X \n") == 1
    assert "stub: estimate net_u_z/A" not in log
    # Only the electrical round's extraction lists them, last, at its margins.
    r2 = (run_dir / "06_post_route_repair.r2.extract.tcl").read_text()
    assert r2.count("rb::unseen::report RB-ELECTRICAL-UNSEEN: 10 5\n") == 1
    assert r2.index("rb::unseen::report RB-") < r2.index(
        "End of post-route repair round"
    )
    assert ("rb::rc::apply {layer {M5}}\n" in r2) is wire_rc
    r1 = (run_dir / "06_post_route_repair.r1.extract.tcl").read_text()
    assert "rb::unseen" not in r1


@pytest.mark.parametrize(
    ("setup", "estimated", "status"),
    [
        ("-0.1 -0.05 -0.04", "seen", "kept"),
        ("-0.1 -0.05 -0.06", "unseen", "not_kept"),
    ],
)
def test_an_electrical_round_warns_only_when_kept_with_unseen_violators(
    tmp_path, monkeypatch, setup, estimated, status
):
    env = dict(_UNSEEN_ENV)
    if estimated == "seen":
        env["RB_STUB_ESTIMATED"] = (
            "{slew u_a/A ss 1.5 1.6} {slew u_b/A ss 1.5 1.7} {slew u_f/A ss 1.5 1.65} "
            "{capacitance u_c/X ss 0.2 0.25}"
        )
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_E,
        env={
            "RB_STUB_SETUP": setup,
            "RB_STUB_SLEW": "0 2 2",
            "RB_STUB_CAP": "0 1 1",
            **env,
        },
    )
    logged = _logged(monkeypatch)

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    assert _done(run_dir)["electrical_round"]["status"] == status
    assert "unseen" not in _done(run_dir)["electrical_round"]
    assert not [e for _lvl, e, _f in logged if e == "pnr.electrical_round_unseen"]


def test_the_electrical_round_is_skipped_when_the_best_round_has_no_violators(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_E,
        gate=True,
        env={
            "RB_STUB_SETUP": "-0.1 -0.05",
            "RB_STUB_SLEW": "3 0",
            "RB_STUB_CAP": "0 0",
        },
    )
    logged = _logged(monkeypatch)

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    assert [r["round"] for r in _rounds(run_dir)] == [0, 1]
    why = "round 1 has no max-slew or max-capacitance violators"
    assert _done(run_dir)["electrical_round"] == {
        "round": 2,
        "source_round": 1,
        "status": "skipped",
        "reason": why,
    }
    assert _done(run_dir)["kept_round"] == 1
    assert not (run_dir / "06_post_route_repair.r2.repair.log").exists()
    assert not (run_dir / "06_post_route_repair.best.odb").exists()
    log = (artefacts / "pnr.log").read_text()
    assert f">>> rb: skip 06_post_route_repair round 2 (electrical): {why}\n" in log
    assert "electrical round" not in (res.results["desc"] or "")
    (done,) = [f for _l, e, f in logged if e == "pnr.post_route_repair_done"]
    assert _human_message("pnr.post_route_repair_done", done).endswith(
        f"; electrical round 2 skipped: {why}"
    )


def test_the_electrical_round_is_skipped_when_violators_were_not_counted(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR_E, env={"RB_STUB_SETUP": "-0.1 -0.05"}
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    assert "max_slew_violation_count" not in _rounds(run_dir)[1]
    assert _done(run_dir)["electrical_round"]["status"] == "skipped"
    assert _done(run_dir)["electrical_round"]["reason"] == (
        "round 1's max-slew and max-capacitance violators were not counted"
    )


def test_an_electrical_round_with_worse_timing_is_not_kept(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_E,
        gate=True,
        env={
            "RB_STUB_SETUP": "-0.1 -0.05 -0.08",
            "RB_STUB_SLEW": "0 2 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    res = backend.run()

    (run_dir,) = _runs(artefacts)
    done = _done(run_dir)
    assert done["kept_round"] == 1
    assert done["electrical_round"]["status"] == "not_kept"
    assert done["electrical_round"]["reason"].endswith(
        "and does not improve on round 1"
    )
    # The gated run names the kept round's violators.
    assert done["reason"] == (
        "all 1 round(s) ran; the kept round 1 has 2 max-slew violator(s)"
    )
    assert "post-route electrical round 2 not kept" in res.results["desc"]
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r1.odb"
    )


def test_an_ungated_run_keeps_an_electrical_round_that_ties_with_fewer_violators(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_E,
        env={
            "RB_STUB_SETUP": "-0.1 0.01 0.02",
            "RB_STUB_SLEW": "0 9 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    done = _done(run_dir)
    assert done["kept_round"] == 2
    assert done["stop"] == "timing_met"
    assert done["reason"] == (
        "timing met; round 2 ties round 1 on timing and DRC violations and has "
        "fewer electrical violators: no violators against 9 max-slew violator(s)"
    )
    assert done["electrical_round"]["status"] == "kept"
    assert "post-route electrical round 2 kept" in res.results["desc"]
    assert (run_dir / "06_post_route_repair.odb").samefile(
        run_dir / "06_post_route_repair.r2.odb"
    )


def test_a_failed_electrical_round_keeps_the_best_round(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_E,
        gate=True,
        env={
            "RB_STUB_SETUP": "-0.1 -0.05",
            "RB_STUB_SLEW": "0 2",
            "RB_STUB_CAP": "0 0",
            "RB_STUB_REPAIR_FAIL": "2",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    done = _done(run_dir)
    assert done["kept_round"] == 1
    assert done["stop"] == "last_round"
    assert done["electrical_round"]["status"] == "failed"
    assert "round 2's repair session failed" in done["electrical_round"]["reason"]
    assert "post-route electrical round 2 failed" in res.results["desc"]


def test_a_gated_run_keeps_a_round_that_clears_electrical_violators_and_says_so(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1, "rounds": 3},
        gate=True,
        env={
            "RB_STUB_SETUP": "-0.1 -0.1 -0.1",
            "RB_STUB_SLEW": "3 0 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    assert [r["best_round"] for r in _rounds(run_dir)] == [0, 1, 1]
    done = _done(run_dir)
    assert done["kept_round"] == 1
    assert done["stop"] == "no_improvement"
    assert done["reason"] == (
        "round 2 did not improve timing; round 1 ties round 0 on timing and DRC "
        "violations and has fewer electrical violators: no violators against 3 "
        "max-slew violator(s)"
    )
    assert "electrical_round" not in done
    assert "electrical_round" not in res.results["post_route_repair"]


def test_a_gated_run_keeps_a_tied_round_that_only_reduces_electrical_violators(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1, "rounds": 3},
        gate=True,
        env={
            "RB_STUB_SETUP": "-0.1 -0.1 -0.1",
            "RB_STUB_SLEW": "26 25 25",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    backend.run()

    (run_dir,) = _runs(artefacts)
    assert [r["best_round"] for r in _rounds(run_dir)] == [0, 1, 1]
    done = _done(run_dir)
    assert done["kept_round"] == 1
    # The tie-break names the kept round's violators once.
    assert done["reason"] == (
        "round 2 did not improve timing; round 1 ties round 0 on timing and DRC "
        "violations and has fewer electrical violators: 25 max-slew violator(s) "
        "against 26 max-slew violator(s)"
    )


def test_an_ungated_run_compares_rounds_without_electrical_violators(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1, "rounds": 3},
        env={
            "RB_STUB_SETUP": "-0.1 -0.1 -0.1",
            "RB_STUB_SLEW": "3 0 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    # Not counted at all: the round scripts are those of a run without the feature.
    assert all("max_slew_violation_count" not in r for r in rounds)
    assert [r["best_round"] for r in rounds] == [0, 0]
    assert _done(run_dir)["reason"] == "round 1 did not improve timing"
    plan = json.loads((run_dir / "06_post_route_repair.plan.json").read_text())
    assert "electrical" not in plan and "gate_electrical" not in plan
    for name in os.listdir(run_dir):
        if name.endswith(".tcl"):
            text = (run_dir / name).read_text()
            assert "RB-ELECTRICAL" not in text.split(">>> Final reports")[0], name
            assert ".best." not in text and "(electrical)" not in text, name
    assert not (run_dir / "06_post_route_repair.r4.repair.tcl").exists()
    script = (artefacts / "pnr.tcl").read_text()
    assert "RB-ELECTRICAL-CORNER" not in script
    assert script.count("RB-ELECTRICAL:") == 1


def test_a_gated_run_counts_each_corner_s_violators_in_each_round(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0, "rounds": 1},
        gate=True,
        corners=["ss", "ff"],
        env={
            "RB_STUB_SETUP": "-0.3 0.1",
            "RB_STUB_SETUP_ss": "-0.3 0.1",
            "RB_STUB_SETUP_ff": "0.4 0.5",
            "RB_STUB_SLEW": "4 1",
            "RB_STUB_CAP": "2 0",
            "RB_STUB_SLEW_ss": "4 1",
            "RB_STUB_SLEW_ff": "1 0",
            "RB_STUB_CAP_ss": "0 0",
            "RB_STUB_CAP_ff": "2 0",
        },
    )
    logged = _logged(monkeypatch)

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    counts = [
        {
            corner: (
                values["max_slew_violation_count"],
                values["max_capacitance_violation_count"],
            )
            for corner, values in r["corners"].items()
        }
        for r in rounds
    ]
    assert counts == [{"ss": (4, 0), "ff": (1, 2)}, {"ss": (1, 0), "ff": (0, 0)}]
    assert [r["max_slew_violation_count"] for r in rounds] == [4, 1]
    e1 = (run_dir / "06_post_route_repair.r1.extract.tcl").read_text()
    assert "foreach rb_corner {ss ff} {\n" in e1
    first = [f for _l, e, f in logged if e == "pnr.post_route_round"][0]
    assert _human_message("pnr.post_route_round", first).endswith(
        ", 0 DRC violation(s), 4 max-slew and 2 max-capacitance violator(s); "
        "best round 0"
    )


def test_the_electrical_round_message_names_it():
    fields = {
        "pnr": "demo",
        "round": 3,
        "rounds": 2,
        "electrical_round": True,
        "setup_margin_ns": None,
        "hold_margin_ns": None,
        "drc_count": 0,
        "wns_setup_ps": -50.0,
        "wns_hold_ps": 0.0,
        "tns_ps": -100.0,
        "tns_hold_ps": 0.0,
        "unconstrained": [],
        "max_slew_violation_count": 0,
        "max_capacitance_violation_count": 0,
        "best_round": 3,
    }
    assert _human_message("pnr.post_route_round", fields).startswith(
        'P&R "demo" post-route repair round 3 (electrical, repair_design only): '
        "setup WNS -0.0500 ns"
    )


def test_a_resume_after_post_route_repair_refuses_a_changed_electrical_repair(
    tmp_path, monkeypatch
):
    env = {"RB_STUB_SETUP": "-0.2 0.01", "RB_STUB_SLEW": "0 0", "RB_STUB_CAP": "0 0"}
    first, artefacts = _repair_backend(
        tmp_path, monkeypatch, post_route=_PR_E, stages=True, env=env
    )
    assert first.run().results["result"] == "PASS"
    (first_dir,) = _runs(artefacts)

    def _again(post_route):
        backend, _artefacts = _repair_backend(
            tmp_path,
            monkeypatch,
            post_route=post_route,
            stages=True,
            resume=str(first_dir),
            resume_from="finish",
            env=env,
        )
        return backend.run().results

    for changed in (
        {**_PR_E, "electrical-repair": {"slew-margin": 5}},
        {k: v for k, v in _PR_E.items() if k != "electrical-repair"},
    ):
        refused = _again(changed)
        assert refused["fail_stage"] == "resume", refused
        assert (
            "06_post_route_repair.tcl script generated now differs" in (refused["desc"])
        )
    assert _again(_PR_E)["result"] == "PASS"


def test_the_abstract_digest_names_electrical_repair_only_when_set(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _pnr_cfg(tmp_path, ())

    def _digest(**block):
        platform = _real_platform(
            tmp_path, post_route_repair={"setup-margin": 0.1, **block}
        )
        return pnr_abstract.abstract_config(pnr_cfg, platform)["post_route_repair"]

    assert "electrical_repair" not in _digest()
    assert _digest(**{"electrical-repair": {"slew-margin": 10}})[
        "electrical_repair"
    ] == {"slew_margin": 10.0, "cap_margin": None}


# -- post-CTS repair margins -----------------------------------------------------


def test_the_abstract_digest_names_timing_wire_rc_only_when_set(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _pnr_cfg(tmp_path, ())

    def _digest(**block):
        platform = _real_platform(
            tmp_path, post_route_repair={"setup-margin": 0.1, **block}
        )
        return pnr_abstract.abstract_config(pnr_cfg, platform)["post_route_repair"]

    assert "timing_wire_rc" not in _digest()
    assert _digest(**{"timing-wire-rc": _WIRE_RC})["timing_wire_rc"] == {
        "resistance": 0.06,
        "capacitance": 0.17,
    }
    assert _digest(**{"timing-wire-rc": {"layer": "M5"}})["timing_wire_rc"] == {
        "layer": "M5"
    }


def test_post_cts_repair_sets_no_margin_by_default():
    assert _platform().get_post_cts_repair() == PostCtsRepair()


def test_a_run_overrides_the_post_cts_margins_field_by_field():
    platform = _platform(post_cts_repair={"setup-margin": 0.05, "hold-margin": 0.01})
    assert platform.get_post_cts_repair() == PostCtsRepair(0.05, 0.01)
    run = read_post_cts_repair("run", {"hold-margin": 0.02})
    assert platform.with_run_repairs(
        UNSET, UNSET, run, "r"
    ).get_post_cts_repair() == PostCtsRepair(0.05, 0.02)
    cleared = read_post_cts_repair("run", {"setup-margin": None})
    assert platform.with_run_repairs(
        UNSET, UNSET, cleared, "r"
    ).get_post_cts_repair() == PostCtsRepair(None, 0.01)
    zero = read_post_cts_repair("run", {"hold-margin": 0})
    assert platform.with_run_repairs(
        UNSET, UNSET, zero, "r"
    ).get_post_cts_repair() == PostCtsRepair(0.05, None)
    off = read_post_cts_repair("run", None)
    assert (
        platform.with_run_repairs(UNSET, UNSET, off, "r").get_post_cts_repair()
        == PostCtsRepair()
    )


def test_a_run_reads_its_post_cts_repair(tmp_path):
    cfg = PnrConfigFile(
        floorplan=PnrFloorplanFile(utilization=0.55),
        name="r",
        desc="r",
        synth="s",
        synth_path="synth.yaml",
        platform="p",
        post_cts_repair={"setup-margin": 0.1},
    ).initialise(str(tmp_path))
    assert cfg.post_cts_repair == {"setup_margin": 0.1}
    platform = _platform().with_run_repairs(
        cfg.global_route_repair, cfg.post_route_repair, cfg.post_cts_repair, cfg.name
    )
    assert platform.get_post_cts_repair() == PostCtsRepair(setup_margin=0.1)


@pytest.mark.parametrize(
    "block, words",
    [
        ({"setup-margin": -0.1}, r"post-cts-repair.setup-margin must be a number >= 0"),
        ({"hold-margin": "x"}, r"post-cts-repair.hold-margin must be a number >= 0"),
        ({"hold-margin": True}, r"post-cts-repair.hold-margin must be a number"),
        (0.1, r"post-cts-repair must be a mapping of setup-margin, hold-margin"),
    ],
)
def test_a_bad_post_cts_repair_is_refused_naming_the_key(block, words):
    with pytest.raises(FatalRtlBuddyError, match=words):
        _platform(post_cts_repair=block)
    with pytest.raises(FatalRtlBuddyError, match=f"pnr run 'r': {words}"):
        read_post_cts_repair("pnr run 'r'", block)


def _post_cts(text: str) -> str:
    """The post-CTS repair block of a rendered flow."""
    start = text.index('puts ">>> Post-CTS timing repair"')
    return text[start : text.index('puts ">>> Detail placement (legalize', start)]


@pytest.mark.parametrize(
    "block",
    [
        {},
        {"setup-margin": None, "hold-margin": None},
        {"setup-margin": 0, "hold-margin": 0},
        {"hold-margin": 0},
        None,
    ],
)
def test_post_cts_repair_without_a_margin_renders_as_unset(tmp_path, block):
    """A zero margin passes no option, so it renders as no margin, and the stage script and its checkpoints compare equal."""
    unset = _render(tmp_path, _real_platform(tmp_path))
    assert _render(tmp_path, _real_platform(tmp_path, post_cts_repair=block)) == unset
    assert _post_cts(unset) == (
        'puts ">>> Post-CTS timing repair"\n'
        "estimate_parasitics -placement\n"
        "rb::setup::repair {cts} {} 3 0 {  } {repair_timing -setup}\n"
        "repair_timing -hold\n"
        "\n"
        "# repair_timing inserts unlegalized buffers; without this pass the\n"
        "# detailed router fails with DRT-0073.\n"
    )


@pytest.mark.parametrize(
    "ps_per_unit, setup, hold, unit",
    [(1.0, "50", "10", "1ps"), (1000.0, "0.05", "0.01", "1ns")],
)
def test_post_cts_repair_passes_margins_in_the_liberty_unit(
    tmp_path, ps_per_unit, setup, hold, unit
):
    platform = _real_platform(
        tmp_path, post_cts_repair={"setup-margin": 0.05, "hold-margin": 0.01}
    )
    text = _render(tmp_path, platform, ps_per_unit=ps_per_unit)
    assert _post_cts(text) == (
        'puts ">>> Post-CTS timing repair"\n'
        "estimate_parasitics -placement\n"
        f'puts ">>>   repair_timing -setup -setup_margin {setup} '
        f'(setup margin 0.05 ns in Liberty time unit {unit})"\n'
        f"rb::setup::repair {{cts}} {{}} 3 {setup} {{  }} "
        f"{{repair_timing -setup -setup_margin {setup}}}\n"
        f'puts ">>>   repair_timing -hold -hold_margin {hold} '
        f"-setup_margin {setup} (hold margin 0.01 ns, setup margin 0.05 ns in "
        f'Liberty time unit {unit})"\n'
        f"repair_timing -hold -hold_margin {hold} -setup_margin {setup}\n"
        "\n"
        "# repair_timing inserts unlegalized buffers; without this pass the\n"
        "# detailed router fails with DRT-0073.\n"
    )


def test_without_post_cts_setup_repair_the_hold_repair_keeps_the_setup_margin(
    tmp_path,
):
    platform = _real_platform(
        tmp_path,
        post_cts_setup_repair=False,
        post_cts_repair={"setup-margin": 0.05},
    )
    block = _post_cts(_render(tmp_path, platform))
    assert "repair_timing -setup" not in block
    assert (
        'puts ">>>   repair_timing -hold -setup_margin 50 '
        '(setup margin 0.05 ns in Liberty time unit 1ps)"\n'
        "repair_timing -hold -setup_margin 50\n"
    ) in block


def test_a_hold_margin_alone_repairs_setup_without_a_margin(tmp_path):
    platform = _real_platform(tmp_path, post_cts_repair={"hold-margin": 0.01})
    block = _post_cts(_render(tmp_path, platform))
    assert (
        'puts ">>>   repair_timing -setup"\n'
        "rb::setup::repair {cts} {} 3 0 {  } {repair_timing -setup}\n"
    ) in block
    assert (
        'puts ">>>   repair_timing -hold -hold_margin 10 (hold margin 0.01 ns in '
        'Liberty time unit 1ps)"\nrepair_timing -hold -hold_margin 10\n'
    ) in block


def test_post_cts_margins_take_the_repair_options(tmp_path):
    platform = _real_platform(
        tmp_path, post_cts_repair={"setup-margin": 0.05}, match_cell_footprint=True
    )
    block = _post_cts(_render(tmp_path, platform))
    assert " {repair_timing -setup -setup_margin 50 -match_cell_footprint}\n" in block
    assert "\nrepair_timing -hold -setup_margin 50 -match_cell_footprint\n" in block


def test_a_probe_skips_the_post_cts_repair_with_margins(tmp_path):
    platform = _real_platform(
        tmp_path, post_cts_repair={"setup-margin": 0.05, "hold-margin": 0.01}
    )
    text = _render(tmp_path, platform, mode=PnrMode.PROBE)
    assert 'puts ">>> Post-CTS timing repair: skipped (mode: probe)"' in text
    assert "-setup_margin" not in text and "-hold_margin" not in text


def test_post_cts_margins_change_only_the_post_cts_block(tmp_path):
    plain = _render(tmp_path, _real_platform(tmp_path))
    margins = _render(
        tmp_path,
        _real_platform(
            tmp_path, post_cts_repair={"setup-margin": 0.05, "hold-margin": 0.01}
        ),
    )
    assert plain.replace(_post_cts(plain), _post_cts(margins)) == margins


def test_the_abstract_digest_names_post_cts_margins_only_when_set(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _pnr_cfg(tmp_path, ())
    plain = pnr_abstract.abstract_config(pnr_cfg, _real_platform(tmp_path))
    assert "post_cts_repair" not in plain
    for block in ({}, {"setup-margin": 0, "hold-margin": 0}, {"hold-margin": 0}):
        emptied = pnr_abstract.abstract_config(
            pnr_cfg, _real_platform(tmp_path, post_cts_repair=block)
        )
        assert emptied == plain
    hold = pnr_abstract.abstract_config(
        replace(pnr_cfg, post_cts_repair={"setup_margin": 0.05}),
        _real_platform(tmp_path, post_cts_repair={"hold-margin": 0.01}),
    )
    assert hold["post_cts_repair"] == {"setup_margin": 0.05, "hold_margin": 0.01}


# -- hold-repair buffer budget ------------------------------------------------------


def test_max_buffer_percent_merges_field_by_field():
    platform = _platform(
        post_cts_repair={"hold-margin": 0.01, "max-buffer-percent": 40},
        global_route_repair={"hold-margin": 0, "max-buffer-percent": 30},
    )
    assert platform.get_post_cts_repair() == PostCtsRepair(
        hold_margin=0.01, max_buffer_percent=40.0
    )
    run = read_post_cts_repair("run", {"max-buffer-percent": 50})
    gr_run = read_global_route_repair("run", {"max-buffer-percent": None})
    merged = platform.with_run_repairs(gr_run, UNSET, run, "r")
    assert merged.get_post_cts_repair().max_buffer_percent == 50.0
    assert merged.get_global_route_repair() == GlobalRouteRepair(hold_margin=0.0)


@pytest.mark.parametrize("value", [-1, 101, "x", True])
def test_a_bad_max_buffer_percent_is_refused_naming_the_key(value):
    for block, reader in (
        ("post-cts-repair", read_post_cts_repair),
        ("global-route-repair", read_global_route_repair),
        ("post-route-repair", read_post_route_repair),
    ):
        with pytest.raises(
            FatalRtlBuddyError, match=rf"{block}.max-buffer-percent must be a number"
        ):
            reader("run", {"hold-margin": 0, "max-buffer-percent": value})


def test_max_buffer_percent_goes_to_each_hold_repair_only(tmp_path):
    plain = _render(tmp_path, _real_platform(tmp_path))
    assert "-max_buffer_percent" not in plain
    text = _render(
        tmp_path,
        _real_platform(
            tmp_path,
            post_cts_repair={"max-buffer-percent": 40},
            global_route_repair={
                "setup-margin": 0.2,
                "hold-margin": 0,
                "max-buffer-percent": 35.5,
            },
        ),
    )
    assert " {repair_timing -setup}\nrepair_timing -hold -max_buffer_percent 40\n" in (
        _post_cts(text)
    )
    assert " {repair_timing -setup -setup_margin 200}\n" in text
    assert "\nrepair_timing -hold -setup_margin 200 -max_buffer_percent 35.5\n" in text
    shorthand = _render(
        tmp_path,
        _real_platform(
            tmp_path,
            global_route_repair={"hold-margin": 0, "max-buffer-percent": 30},
        ),
    )
    assert (
        'puts ">>> Post-global-route hold repair"\n'
        "estimate_parasitics -global_routing\n"
        "repair_timing -hold -max_buffer_percent 30\n"
    ) in shorthand


def test_max_buffer_percent_goes_to_the_post_route_hold_repair(tmp_path, monkeypatch):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"hold-margin": 0.01, "max-buffer-percent": 45},
        env={"RB_STUB_SETUP": "0.1 0.1", "RB_STUB_HOLD": "-0.02 0.0"},
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    assert "\nrepair_timing -hold -hold_margin 0.01 -max_buffer_percent 45\n" in r1


def test_the_abstract_digest_names_max_buffer_percent_only_when_set(tmp_path):
    from rtl_buddy.tools import pnr_abstract

    pnr_cfg = _pnr_cfg(tmp_path, ())
    gr = {"setup-margin": 0.1}
    plain = pnr_abstract.abstract_config(
        pnr_cfg, _real_platform(tmp_path, global_route_repair=gr)
    )
    assert "max_buffer_percent" not in plain["global_route_repair"]
    budget = pnr_abstract.abstract_config(
        pnr_cfg,
        _real_platform(tmp_path, global_route_repair={**gr, "max-buffer-percent": 40}),
    )
    assert budget["global_route_repair"]["max_buffer_percent"] == 40.0


# -- trades on total negative slack, electrical violators keep the rounds going -----


@pytest.mark.parametrize(
    "tns, kept",
    [
        # Round 1 closes hold and cuts setup TNS, one setup path 16 ps worse.
        ("-49.9 -31.7", 1),
        # The same trade with more setup TNS than round 0 lost on hold.
        ("-49.9 -51.5", 0),
    ],
)
def test_a_trade_of_sides_goes_to_the_smaller_total_negative_slack(
    tmp_path, monkeypatch, tns, kept
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 1},
        env={
            "RB_STUB_SETUP": "-0.1898 -0.206",
            "RB_STUB_HOLD": "-0.0257 0.0",
            "RB_STUB_TNS": tns,
            "RB_STUB_TNS_HOLD": "-1.2 0.0",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["decided_by"] for r in rounds] == [None, "total_negative_slack"]
    post_route = res.results["post_route_repair"]
    assert post_route["kept_round"] == kept
    if kept:
        assert post_route["reason"] == (
            "all 1 round(s) ran; round 1 times better on hold and worse on setup "
            "than round 0; its total negative slack, -31.7000 ns, is smaller than "
            "round 0's, -51.1000 ns; its worst violation, setup WNS -0.2060 ns, is "
            "larger than round 0's, setup WNS -0.1898 ns"
        )


def test_a_round_kept_on_total_negative_slack_gets_the_next_round(
    tmp_path, monkeypatch
):
    """Round 2 trades a 7.5 ps worse setup path for hold met and a ninth of round 1's setup TNS: it becomes the best and round 3 runs from it."""
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_BOTH, "rounds": 3},
        env={
            "RB_STUB_SETUP": "-0.1424 -0.0148 -0.0223 0.001",
            "RB_STUB_HOLD": "-0.0315 -0.0003 0.010 0.010",
            "RB_STUB_TNS": "-15.452 -0.197 -0.0223 0.0",
            "RB_STUB_TNS_HOLD": "-0.5 -0.0003 0.0 0.0",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["best_round"] for r in rounds] == [0, 1, 2, 3]
    assert [r["decided_by"] for r in rounds] == [
        None,
        "timing",
        "total_negative_slack",
        "timing",
    ]
    assert res.results["post_route_repair"]["stop"] == "timing_met"


_PR_SLEW = {
    "repair-design": {"slew-margin": 20},
    "setup-margin": 0.0,
    "hold-margin": 0.0,
    "rounds": 2,
}


@pytest.mark.parametrize("gate", [True, False], ids=["gate", "electrical-repair"])
def test_met_timing_with_electrical_violators_runs_the_next_round(
    tmp_path, monkeypatch, gate
):
    post_route = dict(_PR_SLEW)
    if not gate:
        post_route["electrical-repair"] = {"slew-margin": 10}
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=post_route,
        gate=gate,
        env={
            "RB_STUB_SETUP": "0.04 0.04 0.04",
            "RB_STUB_HOLD": "0.01 0.01 0.01",
            "RB_STUB_SLEW": "27 0 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert [r["round"] for r in rounds] == [0, 1]
    assert [r["decided_by"] for r in rounds] == [None, "electrical_violators"]
    done = _done(run_dir)
    assert (done["kept_round"], done["stop"]) == (1, "timing_met")


def test_a_round_that_keeps_the_violators_of_a_met_round_stops_the_rounds(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_SLEW,
        gate=True,
        env={
            "RB_STUB_SETUP": "0.04 0.04 0.04",
            "RB_STUB_HOLD": "0.01 0.01 0.01",
            "RB_STUB_SLEW": "27 27 27",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    backend.run()
    (run_dir,) = _runs(artefacts)
    assert [r["round"] for r in _rounds(run_dir)] == [0, 1]
    done = _done(run_dir)
    assert (done["kept_round"], done["stop"]) == (0, "no_improvement")
    assert done["reason"] == (
        "round 1 did not improve on round 0, which meets timing; the kept "
        "round 0 has 27 max-slew violator(s)"
    )


def test_met_timing_with_violators_stops_when_the_rounds_run_no_repair_design(
    tmp_path, monkeypatch
):
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={**_PR_SLEW, "repair-design": None},
        gate=True,
        env={
            "RB_STUB_SETUP": "0.04 0.04 0.04",
            "RB_STUB_HOLD": "0.01 0.01 0.01",
            "RB_STUB_SLEW": "27 0 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    assert [r["round"] for r in _rounds(run_dir)] == [0]
    assert _done(run_dir)["stop"] == "timing_met"


@pytest.mark.parametrize("gate, rounds_run", [(True, 3), (False, 2)])
def test_a_round_with_fewer_violators_keeps_the_rounds_going_on_an_electrical_run(
    tmp_path, monkeypatch, gate, rounds_run
):
    """Round 1 clears the slew violators at 1.7 ps of hold: it is not the best, but on a run that counts electrical violators round 2 still runs from it."""
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route=_PR_SLEW,
        gate=gate,
        env={
            "RB_STUB_SETUP": "0.04 0.04 0.04",
            "RB_STUB_HOLD": "-0.0002 -0.0019 0.001",
            "RB_STUB_SLEW": "3 0 0",
            "RB_STUB_CAP": "0 0 0",
        },
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    rounds = _rounds(run_dir)
    assert len(rounds) == rounds_run
    if gate:
        assert [r["best_round"] for r in rounds] == [0, 0, 2]
        assert _done(run_dir)["stop"] == "timing_met"
    else:
        assert _done(run_dir)["stop"] == "no_improvement"
