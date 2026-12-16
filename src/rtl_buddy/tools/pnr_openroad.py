import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field as dc_field, replace
from datetime import datetime
from decimal import Decimal
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

logger = logging.getLogger(__name__)

from ..config.dispatch import JobResources
from ..config.lib_paths import corner_lib_file, fit_lib_paths, lib_paths_overlap
from ..config.openroad_threads import ThreadPlan, parse_reported_threads, plan_threads
from ..config.pdk import MacroPinLimitsFile
from ..config.pdk import LEGALIZER_STAGES, Legalizer, RotatedMacroFootprint
from ..config.pnr import (
    FORWARDED_CLOCKS_ARC,
    CHECKPOINT_STAGES,
    PNR_STAGES,
    POST_ROUTE_REPAIR_STAGE,
    ROTATED_ORIENTATIONS,
    BlockageLifetime,
    BlockageType,
    GdsMode,
    PnrBlockage,
    PnrConfig,
    PnrFloorplan,
    PortBuffers,
    with_planner_files,
)
from ..config.pnr_cts import CtsRepairClockNets, CtsSinkClustering
from ..config.pnr_global_route import GlobalRoute
from ..config.pnr_pad_ring import PAD_RING_SIDES
from ..config.pnr_signoff import Signoff, effective_gates
from ..config.pnr_repair import (
    GlobalRouteRepair,
    PnrMode,
    PostRouteRepair,
    PostRouteReroute,
    RepairDesign,
    Reroute,
    WireRc,
)
from ..dispatch.base import PnrStageJobSpec
from ..errors import FatalRtlBuddyError
from ..logging_utils import log_event, task_status
from ..pnr.klayout.def2stream import REPORT_SCHEMA
from ..process_utils import run_managed_process
from ..runner.pnr_results import PnrFailResults, PnrPassResults, PnrResults
from . import openroad_corners
from .artifact_paths import (
    clear_managed_outputs,
    clear_stale_artefacts,
    project_relative,
    project_root_or_none,
    run_artifact_root,
)
from . import (
    block_params,
    pnr_abstract,
    pnr_checkpoints,
    pnr_dispatch,
    pnr_forwarded_clocks,
    pnr_latch_borrow,
    pnr_path_report,
    pnr_placement_check,
    pnr_stages,
    pnr_supply_order,
    pnr_tag_inputs,
)
from .synth_yosys import probe_block_parameters
from .liberty_units import (
    LibertyTimeUnitError,
    format_time_unit,
    liberty_time_unit_ps,
)


_TEMPLATE_PACKAGE = "rtl_buddy.pnr"
_TEMPLATE_FILE = "flow.tcl.template"
# The macro pin-limit procedures, substituted only when `placement.macro-pin-limits` is set.
_MACRO_PIN_LIMITS_FILE = "macro_pin_limits.tcl"
# Reads the timer's max-slew and max-capacitance checks; sourced before the macro pin-limit and unseen-violator procedures.
_CHECK_REPORTS_FILE = "check_reports.tcl"
# Cuts the rows under hard placement blockages before tap insertion; see `_blockages_block`.
_CUT_ROWS_FILE = "cut_rows.tcl"
# `rb::keepouts::check`, run after macro placement when the floorplan has hard blockages or cut-outs.
_KEEPOUTS_FILE = "keepouts.tcl"
# Replaces the pdn-config's core grid with a run's `pdn:` block; see `_pdn_block`.
_PDN_GRID_FILE = "pdn_grid.tcl"
# Outlines and macro footprints for the floorplan checks; see `_initialize_floorplan_tcl`.
_OUTLINE_FILE = "outline.tcl"
# `floorplan.macros` directives; see `_macro_directives_block`.
_MACROS_FILE = "macros.tcl"
# `floorplan.pins` checks and commands; see `_floorplan_pins_block`.
_PINS_FILE = "pins.tcl"
# Skips `place_pins` when every signal port already has a fixed pin; see `_place_pins_block`.
_PLACE_PINS_FILE = "place_pins.tcl"
# The pad ring procedures, substituted only when the run has `floorplan.pad-ring`.
_PAD_RING_FILE = "pad_ring.tcl"
# The OpenROAD#11735 workaround for macros turned by 90 degrees; see `_global_placement_blocks`.
_ROTATED_MACROS_FILE = "rotated_macros.tcl"
# Makes the supply ports power and ground ports before the final reports; see `_supply_ports_block`.
_SUPPLY_PORTS_FILE = "supply_ports.tcl"
# Keeps the routing, router patches included, through OpenRCX; see `_rcx_wires_tcl`.
_RCX_WIRES_FILE = "rcx_wires.tcl"
# Ties `blocks:` supply pins and joins top-layer ones to the parent's straps; see `_block_power_tcl`.
_BLOCK_POWER_FILE = "block_power.tcl"
# Sources the run's `hooks:` files; see `_hook_procs_block`.
_HOOKS_FILE = "hooks.tcl"
# Wraps `rb::hook::run` in a session a later session follows, to record the commands a hook changes.
_HOOK_COMMANDS_FILE = "hook_commands.tcl"
# Runs a `stage-end` hook file with its stage; see `_hook_procs_block`.
_STAGE_END_HOOK_FILE = "stage_end_hook.tcl"
# Runs an `eco` post-route repair round's repairs on Steiner trees; see `_post_route_repair_script`.
_ECO_REPAIR_FILE = "eco_repair.tcl"
# Sets the signal wire RC of a post-route round's repairs: `repair-design.wire-rc`, `timing-wire-rc`, and none for an `eco` round's first hold repair; see `_repair_steps_tcl`.
_WIRE_RC_FILE = "wire_rc.tcl"
# Repeats a setup repair while it leaves endpoints under its margin and makes progress; see `_repair_steps_tcl`.
_SETUP_REPAIR_FILE = "setup_repair.tcl"
_ECO_HOLD_FILE = "eco_hold.tcl"
#: The most `repair_timing -hold` calls the hold repair of an `eco` post-route round makes (`eco_hold.tcl`).
ECO_HOLD_REPAIR_CALLS = 3
# Names the electrical round's violators its `repair_design` judged within limits on the placement estimate; see `_unseen_tcl`.
_ELECTRICAL_UNSEEN_FILE = "electrical_unseen.tcl"
# `buffer_ports -outputs` with `skip-clock-outputs` or `hold-outputs-at-pins`; see `_buffer_ports_tcl`.
_PORT_BUFFERS_FILE = "port_buffers.tcl"
# Finds the instances a run key names, as `floorplan.macros` names them; sourced before the procedures that use it.
_INSTS_FILE = "insts.tcl"
# Marks the `dont-touch:` instances and keeps their supplies connected; see `_dont_touch_blocks`.
_DONT_TOUCH_FILE = "dont_touch.tcl"
# Takes the `cts-root-taps:` pins off their nets around CTS; see `_cts_root_taps_tcl`.
_CTS_ROOT_TAPS_FILE = "cts_root_taps.tcl"
# Measures the `clock-latency:` groups' clock arrival in the final reports; see `_clock_latency_tcl`.
_CLOCK_LATENCY_FILE = "clock_latency.tcl"

# Non-log files the flow writes under `$OUT_DIR`; `test_pnr.py` checks this covers every one.
_FLOW_OUTPUT_NAMES = (
    "route.drc.rpt",
    "timing.rpt",
    "electrical.rpt",
    # Written by rb from the final reports; see `pnr_path_report`.
    pnr_path_report.WORST_PATHS_REPORT,
    pnr_path_report.FANOUT_REPORT,
    # Written by the final reports on a design with latches; see `pnr_latch_borrow`.
    pnr_latch_borrow.REPORT,
    "grt_antennas.rpt",
    "drt_antennas.rpt",
    "{design}.def",
    "{design}.routed.v",
    "{design}.routed.pwr.v",
    "{design}.routed.sdc",
    "{design}.routed.odb",
    # Written only when the PDK declares `rcx-rules`, but cleared on every run so `rb power` never reads a stale SPEF.
    "{design}.routed.spef",
)

# Cleared with the OpenROAD outputs so a rerun that never reaches KLayout leaves no old layout.
_KLAYOUT_OUTPUT_NAMES = ("{design}.gds", "{design}.png")

# Cleared by suffix so no `{design}` is needed and no previous design's files survive. Logs, `.py` and `.json` files must stay unmatched.
_MANAGED_OUTPUT_SUFFIXES = (
    ".def",
    ".routed.v",
    ".routed.pwr.v",
    ".routed.sdc",
    ".routed.odb",
    ".routed.spef",
    ".gds",
    ".png",
)

# Suffix of the OpenRCX SPEF written when the PDK declares `rcx-rules`; `rb power` resolves it by this.
ROUTED_SPEF_SUFFIX = ".routed.spef"

# Suffix of the routed SDC: `<top>.routed.sdc`, the primary corner's mode, and on a multi-corner platform `<top>.<corner>.routed.sdc` for each corner, which the suffix clears too.
ROUTED_SDC_SUFFIX = ".routed.sdc"

_FIXED_OUTPUT_NAMES = tuple(
    name for name in _FLOW_OUTPUT_NAMES if "{design}" not in name
)

# An input, not an output: cleared up front only (see `_clear_stale_outputs`).
_SCRIPT_NAME = "pnr.tcl"

# Written by global routing only when it overflows, with a `congestion-<i>.rpt` per reported iteration (`congestion-report-iter-step`). They explain a failed route, so like the script they are cleared up front only.
_CONGESTION_REPORT_NAME = "congestion.rpt"

# Where `harden: true` elaborates the top to record its parameter values; see `_record_block_parameters`.
_PARAM_PROBE_DIR = "param_probe"
# RTL-MP's `-report_directory` (`_RTL_MP_PLACEMENT`). A run that places no macro with RTL-MP writes none, so like the script it is cleared up front only.
_RTL_MP_REPORT_DIR = "rtlmp"
# The synth netlist with `blocks:` parameter overrides stripped, read in its place; an input like the script.
_BLOCK_NETLIST_NAME = "pnr_netlist.v"
# Public: `rb power` uses it to check the SPEF and ODB came from the same run.
PNR_SCRIPT_NAME = _SCRIPT_NAME

# Printed by `block_power.tcl` for each block supply pin it cannot tie or join, and for each stray pin shape off the parent's straps.
_BLOCK_POWER_ERROR_TAG = "RB-BLOCK-POWER-ERROR:"
_BLOCK_POWER_WARNING_TAG = "RB-BLOCK-POWER-WARNING:"

# Judged by presence, so it is cleared with the GDS and PNG.
_DEF2STREAM_REPORT_NAME = "def2stream.report.json"

# Only `rb pnr-export` writes it; a P&R run clears it because it replaces the DEF it describes.
_EXPORT_PROVENANCE_NAME = "export.provenance.json"

#: Bumped on an incompatible change to the export provenance document.
EXPORT_PROVENANCE_SCHEMA = 1

#: Default render size; `--png-width` and `--png-height` override it.
DEFAULT_PNG_WIDTH = 2048
DEFAULT_PNG_HEIGHT = 2048


_DONT_USE_VIOLATION_TAG = "RB-DONT-USE-VIOLATION:"

# Printed once by the final reports: the routed design's logical and physical-only instance counts.
_CELL_COUNT_TAG = "RB-CELL-COUNT:"
#: Printed at the end of the floorplan of a top left with no rows and no standard cell to place (`rb::check_rows` in the flow template): the steps that need rows are skipped.
_NO_ROWS_TAG = "RB-NO-ROWS:"
#: The total row of global routing's usage table (GRT-0096); the last number is the total overflow.
_GR_TOTAL_RE = re.compile(
    r"^Total\s+\d+\s+\d+\s+[\d.]+%\s+\d+\s*/\s*\d+\s*/\s*(\d+)\s*$", re.MULTILINE
)

_CELL_COUNT_RE = re.compile(
    rf"^{re.escape(_CELL_COUNT_TAG)} routed (\d+) physical (\d+)\s*$", re.MULTILINE
)

# Printed once per check by the final reports: the routed design's max-slew, max-capacitance and max-fanout violator counts.
_ELECTRICAL_TAG = "RB-ELECTRICAL:"
_ELECTRICAL_RE = re.compile(
    rf"^{re.escape(_ELECTRICAL_TAG)} max_(slew|capacitance|fanout) (\d+)\s*$",
    re.MULTILINE,
)
# Printed by a post-route repair round's extraction on a multi-corner platform: one corner's max-slew or max-capacitance violator count.
_ELECTRICAL_CORNER_TAG = "RB-ELECTRICAL-CORNER:"
_ELECTRICAL_CORNER_RE = re.compile(
    rf"^{re.escape(_ELECTRICAL_CORNER_TAG)} (\S+) max_(slew|capacitance) (\d+)\s*$",
    re.MULTILINE,
)

# Printed by the post-route electrical round's extraction for each violator left on the extracted parasitics that is within its limit less the round's margin on the placement estimate: check, pin, limit, extracted and estimated value.
_UNSEEN_TAG = "RB-ELECTRICAL-UNSEEN:"
_UNSEEN_RE = re.compile(
    rf"^{re.escape(_UNSEEN_TAG)} (slew|capacitance) (\S+) (\S+) (\S+) (\S+)\s*$",
    re.MULTILINE,
)


def _parse_unseen(text: str) -> list[dict]:
    """The violators `_unseen_tcl` printed in `text`, in order."""
    return [
        {
            "check": check,
            "pin": pin,
            "limit": float(limit),
            "extracted": float(extracted),
            "estimated": float(estimated),
        }
        for check, pin, limit, extracted, estimated in _UNSEEN_RE.findall(text)
    ]


#: Where the docs explain the violators `_unseen_tcl` lists.
_UNSEEN_DOCS = "rb docs show known-issues#post-route-repair_design-sizes-its-buffering-on-the-placement-estimate"


# Printed by `cts-root-taps` for each tap put back on its net after CTS: the pin, then the net.
_CTS_ROOT_TAP_TAG = "RB-CTS-ROOT-TAP:"
_CTS_ROOT_TAP_RE = re.compile(
    rf"^{re.escape(_CTS_ROOT_TAP_TAG)} (\S+) (\S+)\s*$", re.MULTILINE
)


# Printed by the final reports for each `clock-latency` group at each corner: the group, the corner, its sinks, those a clock reaches, then the late clock arrival's min, max and mean in the timer's unit (`-` without timed sinks).
_CLOCK_LATENCY_TAG = "RB-CLOCK-LATENCY:"
_CLOCK_LATENCY_RE = re.compile(
    rf"^{re.escape(_CLOCK_LATENCY_TAG)} (\S+) (\S+) (\d+) (\d+) (\S+) (\S+) (\S+)\s*$",
    re.MULTILINE,
)


# Printed once by the macro pin-limit step: the macro pins it buffered and those still over their limit less the margin.
_MACRO_PIN_LIMITS_TAG = "RB-MACRO-PIN-LIMITS:"
_MACRO_PIN_LIMITS_RE = re.compile(
    rf"^{re.escape(_MACRO_PIN_LIMITS_TAG)} buffered (\d+) unmet (\d+)\s*$",
    re.MULTILINE,
)

# Result field per check, and the word a description uses for it.
_ELECTRICAL_FIELDS = {
    "slew": ("max_slew_violation_count", "max-slew"),
    "capacitance": ("max_capacitance_violation_count", "max-capacitance"),
    "fanout": ("max_fanout_violation_count", "max-fanout"),
}

#: The electrical checks a post-route repair round counts, by result field.
_ROUND_ELECTRICAL_FIELDS = tuple(
    _ELECTRICAL_FIELDS[check][0] for check in ("slew", "capacitance")
)


def _electrical_desc(fields: dict) -> str:
    """`"N max-slew, M max-capacitance violator(s)"` for the nonzero counts in `fields`, or `""` when there are none."""
    parts = [
        f"{fields[key]} {word}"
        for key, word in _ELECTRICAL_FIELDS.values()
        if fields.get(key)
    ]
    return f"{', '.join(parts)} violator(s)" if parts else ""


def _legacy_electrical_desc(violators: str) -> str:
    """The description of a run failed by `fail-on-electrical`, for the `violators` phrase of `_electrical_desc`."""
    return (
        f"electrical violators in the routed design: {violators} "
        "(fail-on-electrical; see electrical.rpt)"
    )


def _round_electrical_tcl(corners: list[str]) -> str:
    """Tcl that prints a post-route repair round's max-slew and max-capacitance violator counts over every corner, as the final reports do, and on a multi-corner platform each corner's, counted from `report_check_types -violators` of that corner. A count that cannot be read is not printed."""
    lines = [
        "foreach rb_check {slew capacitance} {",
        "  if {[catch {",
        f'    puts "{_ELECTRICAL_TAG} max_$rb_check [sta::max_${{rb_check}}_violation_count]"',
        '  } rb_err]} { puts "rb: max $rb_check violator count unavailable: $rb_err" }',
        "}",
    ]
    if corners:
        lines += [
            "proc rb_corner_violators {check corner} {",
            "  sta::redirect_string_begin",
            "  set code [catch {",
            "    report_check_types -max_$check -violators -corner $corner",
            "  } rb_err]",
            "  set text [sta::redirect_string_end]",
            "  if {$code} { error $rb_err }",
            "  return [regexp -all -line {\\(VIOLATED\\)\\s*$} $text]",
            "}",
            f"foreach rb_corner {{{' '.join(corners)}}} {{",
            "  foreach rb_check {slew capacitance} {",
            "    if {[catch {",
            f'      puts "{_ELECTRICAL_CORNER_TAG} $rb_corner max_$rb_check '
            '[rb_corner_violators $rb_check $rb_corner]"',
            "    } rb_err]} {",
            '      puts "rb: $rb_corner max $rb_check violator count unavailable: $rb_err"',
            "    }",
            "  }",
            "}",
        ]
    return "".join(f"{line}\n" for line in lines)


# OpenROAD's warnings that a pre-route step saw zero wire R/C: EST-0018 from `estimate_parasitics -placement`, CTS-0104 from clock-tree latency balancing.
_NO_WIRE_RC_CODES = ("EST-0018", "CTS-0104")

# Where the `pnr.no_wire_rc` warning sends the reader.
_NO_WIRE_RC_DOCS = "rb docs show concepts/pnr#set-wire-rc"

#: OpenROAD's error when a setup repair finds no signal wire resistance at any corner.
_NO_WIRE_RC_ERROR = "[ERROR RSZ-0089]"


def _no_wire_rc_hint(log_text: str) -> str:
    """The cause and the fix of a run that failed `RSZ-0089`, or `""`: each setup repair needs a wire RC, which a PDK without `layer-rc-tcl` gets only from its technology LEF, so turning one off moves the failure to the next."""
    if _NO_WIRE_RC_ERROR not in log_text:
        return ""
    return (
        "; setup repair found no wire RC (RSZ-0089): set the PDK's layer-rc-tcl "
        f"(see {_NO_WIRE_RC_DOCS}), or turn every setup repair off with "
        "floorplan-setup-repair: false, post-cts-setup-repair: false and a "
        "global-route-repair without setup-margin, such as {hold-margin: 0}"
    )


_STA_CELL_NOT_FOUND = re.compile(
    r"^\[WARNING STA-0122\] cell '(.+)' not found\.$", re.M
)
# Warning for a `lib/cell` pattern whose library does not exist; no STA-0122 follows.
_STA_LIBRARY_NOT_FOUND = re.compile(
    r"^\[WARNING STA-0121\] library '(.+)' not found\.$", re.M
)


def _dont_use_check_tcl(cells: list[str]) -> str:
    """Return Tcl that fails the run if a don't-use cell is in the placed design, naming each offender.

    `set_dont_use` only stops the resizer and CTS from choosing a cell, so cells already in the netlist need this check. It runs before fill insertion and before any output is written. The result is empty when no cell is excluded.
    """
    if not cells:
        return ""
    return (
        '\nputs ">>> Don\'t-use check"\n'
        "set rb_dont_use_masters [dict create]\n"
        f"foreach rb_pattern [list {' '.join(cells)}] {{\n"
        "  foreach rb_cell [get_lib_cells -quiet $rb_pattern] {\n"
        "    dict set rb_dont_use_masters [get_name $rb_cell] $rb_pattern\n"
        "  }\n"
        "}\n"
        "set rb_dont_use_hits 0\n"
        "foreach inst [[ord::get_db_block] getInsts] {\n"
        "  set master [[$inst getMaster] getName]\n"
        "  if {[dict exists $rb_dont_use_masters $master]} {\n"
        f'    puts "{_DONT_USE_VIOLATION_TAG} [$inst getName] $master '
        '[dict get $rb_dont_use_masters $master]"\n'
        "    incr rb_dont_use_hits\n"
        "  }\n"
        "}\n"
        "if {$rb_dont_use_hits > 0} {\n"
        '  error "$rb_dont_use_hits instance(s) of dont-use-cells in the '
        'routed design"\n'
        "}\n"
    )


def tcl_source(path: str) -> str:
    """Return a Tcl `source` of `path`, double-quoted with substitutions suppressed."""
    return f"source {pnr_checkpoints._tcl_quote(path)}"


def _hook_block(title: str, path: str) -> str:
    """Return a flow block sourcing a PDK Tcl hook, or `""` when the hook is unset.

    The block carries its own leading newline so an unset hook renders the template byte-identically.
    """
    if not path:
        return ""
    return f'\nputs ">>> {title}"\n{tcl_source(path)}\n'


def _tapcell_block(title: str, path: str) -> str:
    """Return the tap-cell step: the `tapcell-tcl` hook, or without one `cut_rows` with its default halo around each placed macro, as ORFS runs it."""
    if path:
        return _hook_block(title, path)
    return '\nputs ">>> Cut rows around macros"\ncut_rows\n'


def _run_hook_lines(point: str, paths, indent: str = "") -> str:
    """Return one announce-and-source pair per hook file of `point`, each line ending in a newline."""
    return "".join(
        f"{indent}puts {pnr_checkpoints._tcl_quote(f'>>> Hook {point}: {path}')}\n"
        f"{indent}rb::hook::run {point} {pnr_checkpoints._tcl_quote(path)}\n"
        for path in paths
    )


#: Printed after a run's `session` hooks when the PDK has no `layer-rc-tcl`: whether every scene ended up with non-zero signal and clock wire capacitance (1 or 0), or `unknown`; see `_wire_rc_probe_tcl`.
_WIRE_RC_TAG = "RB-WIRE-RC:"


def _wire_rc_probe_tcl() -> str:
    """Tcl that prints `_WIRE_RC_TAG` with 1 when every scene has non-zero signal and clock wire capacitance, 0 when one does not, and `unknown` on an OpenROAD without `sta::scenes` and `est::`."""
    return (
        "if {[catch {\n"
        "  set rb_wire_c {}\n"
        "  foreach rb_scene [sta::scenes] {\n"
        "    lappend rb_wire_c [est::wire_signal_capacitance $rb_scene] "
        "[est::wire_clk_capacitance $rb_scene]\n"
        "  }\n"
        f'  puts "{_WIRE_RC_TAG} [expr {{[llength $rb_wire_c] > 0 '
        '&& [::tcl::mathfunc::min {*}$rb_wire_c] > 0}]"\n'
        f'}}]}} {{ puts "{_WIRE_RC_TAG} unknown" }}\n'
    )


def _session_hook_block(platform, hooks: dict) -> str:
    """Return the `session` hook lines of every session, or `""` without them. On a PDK without `layer-rc-tcl` they end with `_wire_rc_probe_tcl`, so the `pnr.no_wire_rc` qualifier knows whether the hooks set wire RC."""
    block = _run_hook_block("session", hooks)
    if block and not platform.get_pdk().get_layer_rc_tcl():
        block += _wire_rc_probe_tcl()
    return block


def _dont_use_block(platform) -> str:
    """Return `set_dont_use` of the platform's `dont-use-cells`, or `""` without them."""
    cells = platform.get_dont_use_cells()
    if not cells:
        return ""
    return f'\nputs ">>> Don\'t-use cells"\nset_dont_use [list {" ".join(cells)}]\n'


def _header_substitutions(pnr_cfg, platform, netlist: str, out_dir: str) -> dict:
    """The substitutions of the flow's header variables (`FlowTemplate.variables`), which every session sets and a hook can read."""
    pdk = platform.get_pdk()
    fp = pnr_cfg.get_floorplan()
    corners = platform.get_sta_corners()
    sdc = pnr_cfg.constraints_by_corner(corners)[corners[0]]
    cts_buffers = platform.get_cts_buffers()
    cts_buf = (
        cts_buffers[0] if len(cts_buffers) == 1 else "{" + " ".join(cts_buffers) + "}"
    )
    return {
        "design": pnr_cfg.resolve_synth_cfg().get_top(),
        "netlist": netlist,
        "sdc": _tcl_path_word(sdc),
        "liberty": platform.get_sta_lib_paths()[0],
        "tech_lef": pdk.get_tech_lef(),
        # The template reads the first; `extra_libs_lefs` reads the rest, in order.
        "macro_lef": next(iter(pdk.get_macro_lef_paths()), ""),
        "site": pdk.get_site(),
        "util_pct": (
            f"{fp.utilization * 100:.2f}" if fp.utilization is not None else "{}"
        ),
        "aspect": f"{fp.aspect:.2f}",
        "core_margin": f"{fp.core_margin:.2f}",
        "tie_hi": pdk.get_tie_hi() or "{}",
        "tie_lo": pdk.get_tie_lo() or "{}",
        "cts_buf": cts_buf,
        "macro_cell_halo": f"{platform.get_placement_macro_cell_halo():g}",
        "signal_layers": platform.get_signal_layers() or "{}",
        "clock_layers": platform.get_clock_layers() or "{}",
        "pin_layer_horizontal": pdk.get_pin_layer_horizontal(),
        "pin_layer_vertical": pdk.get_pin_layer_vertical(),
        "fill_cells": " ".join(pdk.get_fill_cells()),
        "out_dir": out_dir,
    }


def synth_netlist_path(pnr_cfg) -> str:
    """Return the path of a P&R run's upstream synth netlist."""
    synth_cfg = pnr_cfg.resolve_synth_cfg()
    suite_dir = os.path.dirname(pnr_cfg.get_synth_suite_path())
    return os.path.join(suite_dir, "artefacts", synth_cfg.get_name(), "synth_netlist.v")


def run_platform(pnr_cfg, root_cfg):
    """Return a P&R run's platform with the run's `placement:`, repair blocks and overrides applied, as `rb pnr` resolves it."""
    platform = root_cfg.get_pnr_platform_cfg(pnr_cfg.get_platform())
    platform = platform.with_run_placement(pnr_cfg.get_placement(), pnr_cfg.get_name())
    platform = platform.with_run_repairs(
        pnr_cfg.global_route_repair,
        pnr_cfg.post_route_repair,
        pnr_cfg.post_cts_repair,
        pnr_cfg.get_name(),
    )
    return platform.with_run_overrides(pnr_cfg.get_overrides())


def session_hooks_prelude(pnr_cfg, platform, pnr_dir: str, out_dir: str) -> str:
    """Return what a P&R session sets up before and around its `session` hooks, for another session that opens the run's database, or `""` when the run has none.

    That is the flow's header variables with `$OUT_DIR` set to `out_dir`, the hook procedures, then the flow's `session` piece without its max fanout and layer RC, which the caller sets itself: don't-use cells, `keep-sizing-vt` and the hooks. `platform` is the run's (`run_platform`). The hooks run in `pnr_dir`, the P&R run's directory, as in P&R; the session returns to its own directory after them.
    """
    hooks = pnr_cfg.get_hooks()
    if not hooks.get("session"):
        return ""
    flow = pnr_stages.FlowTemplate(
        files(_TEMPLATE_PACKAGE).joinpath(_TEMPLATE_FILE).read_text()
    )
    substitutions = {
        **_header_substitutions(
            pnr_cfg, platform, synth_netlist_path(pnr_cfg), out_dir
        ),
        "hook_procs_block": _hook_procs_block(hooks, pnr_cfg.get_mode()),
        "max_fanout_block": "",
        "layer_rc_block": "",
        "dont_use_block": _dont_use_block(platform),
        "keep_sizing_vt_block": _keep_sizing_vt_tcl(platform),
        "hook_session_block": (
            "\nset rb_session_cwd [pwd]\n"
            f"cd {pnr_checkpoints._tcl_quote(os.path.abspath(pnr_dir))}"
            + _session_hook_block(platform, hooks)
            + "cd $rb_session_cwd\n"
        ),
    }
    text = flow.variables() + "{{ hook_procs_block }}\n" + flow.piece("session")
    for key, value in substitutions.items():
        text = text.replace("{{ " + key + " }}", str(value))
    leftover = re.findall(r"\{\{\s*@?/?[\w]+\s*\}\}", text)
    if leftover:
        raise RuntimeError(
            f"session prelude has unsubstituted placeholders: {leftover}"
        )
    return text


def _run_hook_block(point: str, hooks: dict) -> str:
    """Return the flow block sourcing a run's hook files at `point`, or `""` when it has none.

    The block carries its own leading newline so a run without hooks renders the template byte-identically.
    """
    paths = hooks.get(point)
    return f"\n{_run_hook_lines(point, paths)}" if paths else ""


def _stage_end_block(stage: str, hooks: dict) -> str:
    """Return the `stage-end` hook lines that end `stage`, or `""` when the run has none.

    The block carries its own leading newline so a run without them renders the template byte-identically.
    """
    paths = hooks.get("stage-end")
    if not paths:
        return ""
    return "\n" + "".join(
        f"puts {pnr_checkpoints._tcl_quote(f'>>> Hook stage-end ({stage}): {path}')}\n"
        f"rb::hook::stage_end {stage} {pnr_checkpoints._tcl_quote(path)}\n"
        for path in paths
    )


def _before_cts_block(hooks: dict, *, checkpoints: bool, steps: str = "") -> str:
    """Return the `before-cts` hook lines, then the flow's `steps` before CTS, or `""` when there are neither.

    With `checkpoints` (a one-session run that writes them), the `place` stage ends before them; it otherwise ends on entering `clock_tree_synthesis`, and its checkpoint would hold what they changed.
    """
    block = _run_hook_block("before-cts", hooks) + steps
    if block and checkpoints:
        return "\nrb::ckpt::checkpoint_for clock_tree_synthesis enter" + block
    return block


def _with_rows(block: str) -> str:
    """`block` run only where the core has rows (`rb::has_rows` in the flow template), or `""` for an empty one: it places, legalizes or buffers cells."""
    if not block:
        return ""
    return "if {[rb::has_rows]} {\n" + block + "}\n"


def _no_rows_skip_tcl(what: str, anchor: str, *, checkpoints: bool) -> str:
    """Return the line that logs `what` skipped on a top without rows (`rb::skip` in the flow template), then, with `checkpoints` (a one-session run that writes them), the end of the stage that the skipped step's command `anchor` would have ended on entering it (`STAGE_ANCHORS`)."""
    line = f'  rb::skip "{what}"\n'
    if checkpoints:
        line += f"  rb::ckpt::checkpoint_for {anchor} enter\n"
    return line


def _after_extraction_block(spef: str, hooks: dict) -> str:
    """Return the `after-extraction` hook lines for the SPEF the Tcl word `spef` names, with that path in `$rb_spef`, or `""` when the run has none."""
    paths = hooks.get("after-extraction")
    if not paths:
        return ""
    return f"\nset rb_spef {spef}\n{_run_hook_lines('after-extraction', paths)}"


def _macro_hook_block(fp: PnrFloorplan, paths) -> str:
    """Return the macro branch's `macro-placement` hook lines, which replace rb's placement.

    Without `floorplan.macros`, `$rb_movable_macros` is set to every macro so a hook can read it either way.
    """
    movable = "" if fp.macros else "  set rb_movable_macros $macros\n"
    return movable + _run_hook_lines("macro-placement", paths, "  ")


#: Printed after the final reports when `after-reports` or `stage-end` hooks follow them, so their output is not read as the result.
_FINAL_REPORTS_END = ">>> End of final reports"


def _final_reports(log_text: str) -> str:
    """Return `pnr.log` from its last `>>> Final reports` line on, up to the first `>>> End of final reports` line, or all of it without them.

    A report a hook or an earlier step prints never reads as the result.
    """
    end = re.search(rf"^{_FINAL_REPORTS_END}$", log_text, re.M)
    head = log_text[: end.start()] if end else log_text
    starts = [m.start() for m in re.finditer(r"^>>> Final reports$", head, re.M)]
    return head[starts[-1] :] if starts else head


def _after_reports_block(hooks: dict) -> str:
    """Return the `after-reports` hook lines, after the line that ends the final reports when hooks follow them, or `""` when none do."""
    if not hooks.get("after-reports") and not hooks.get("stage-end"):
        return ""
    return f"\nputs {pnr_checkpoints._tcl_quote(_FINAL_REPORTS_END)}" + _run_hook_block(
        "after-reports", hooks
    )


def _hook_role(point: str) -> str:
    """Return the manifest input role for a run hook point, such as `hook_after_cts`."""
    return "hook_" + point.replace("-", "_")


def _supply_ports_block() -> str:
    """Return the Tcl that re-asserts the top's supply bterms in the `finish` session, before the final reports.

    Without it the session that ran `pdngen` writes VDD and VSS into `<top>.routed.v`, and as `inout` pins into a hardened block's timing model, and a session that read the database does not (#885).
    """
    return (
        '\nputs ">>> Supply ports"\n'
        + files(_TEMPLATE_PACKAGE).joinpath(_SUPPLY_PORTS_FILE).read_text()
        + "rb::supply_ports::reassert\n"
    )


def _rcx_wires_tcl() -> str:
    """Return the procs that keep each net's routing, router patches included, through OpenRCX, which rewrites the wires without them."""
    return files(_TEMPLATE_PACKAGE).joinpath(_RCX_WIRES_FILE).read_text()


def _hook_procs_block(hooks: dict, mode: PnrMode) -> str:
    """Return the Tcl that defines `rb::hook::run`, or `""` when the run has no hooks. With `stage-end` hooks it also defines `rb::hook::stage_end` and sets `$rb_mode` to the run's `mode`."""
    if not hooks:
        return ""
    text = files(_TEMPLATE_PACKAGE).joinpath(_HOOKS_FILE).read_text()
    if "stage-end" in hooks:
        text += (
            "\n"
            + files(_TEMPLATE_PACKAGE).joinpath(_STAGE_END_HOOK_FILE).read_text()
            + f"set rb_mode {mode.value}\n"
        )
    return f"\n{text}"


def _with_hook_tracer(substitutions: dict) -> dict:
    """`substitutions` with the hook-command tracer after `rb::hook::run`, for a session a later session follows; unchanged for a run without hooks."""
    if not substitutions["hook_procs_block"]:
        return substitutions
    return {
        **substitutions,
        "hook_procs_block": substitutions["hook_procs_block"]
        + files(_TEMPLATE_PACKAGE).joinpath(_HOOK_COMMANDS_FILE).read_text(),
    }


def _buffer_ports_tcl(ports: PortBuffers | None, buffer_cell: str | None) -> str:
    """Return the port-buffering step, or `""` when the run leaves ports unbuffered.

    As ORFS `global_place.tcl` does by default: `buffer_ports` after IO placement and before global placement, which places the new buffers, and `repair_design` then sizes them. A port's internal loads then hang off a buffer, so the port sees one buffer input and a hardened block's Liberty pin capacitance stops depending on its fanout. OpenROAD skips clock inputs and constant and special nets. Without the platform's `port-buffer` it picks its own buffer, which on sky130hd is the delay cell `clkdlybuf4s50_1`.

    `skip-clock-outputs` and `hold-outputs-at-pins` buffer the outputs through `port_buffers.tcl`, after the inputs, as one `buffer_ports -inputs -outputs` does.
    """
    if ports is None:
        return ""
    cell = f" -buffer_cell {buffer_cell}" if buffer_cell else ""
    if not (ports.skip_clock_outputs or ports.hold_outputs_at_pins):
        flags = "".join(
            flag
            for flag, on in ((" -inputs", ports.inputs), (" -outputs", ports.outputs))
            if on
        )
        return f'\nputs ">>> Port buffers"\nbuffer_ports{flags}{cell}\n'
    procs = files(_TEMPLATE_PACKAGE).joinpath(_PORT_BUFFERS_FILE).read_text()
    inputs = f"buffer_ports -inputs{cell}\n" if ports.inputs else ""
    return (
        f'\nputs ">>> Port buffers"\n{procs}{inputs}'
        f"rb::port_buffers::outputs {int(ports.skip_clock_outputs)} "
        f"{int(ports.hold_outputs_at_pins)}{cell}\n"
    )


#: Frees the output port buffers `hold-outputs-at-pins` fixed at their pins: each driver of an output port's net that `port_buffers.tcl` marked `rb_held_port_buffer`.
_FREE_PORT_BUFFERS_TCL = """\
puts ">>> Output port buffers free to move"
set rb_freed 0
foreach rb_bterm [[ord::get_db_block] getBTerms] {
  set rb_net [$rb_bterm getNet]
  if {[$rb_bterm getIoType] ne "OUTPUT" || $rb_net eq "NULL"} {
    continue
  }
  foreach rb_iterm [$rb_net getITerms] {
    set rb_inst [$rb_iterm getInst]
    set rb_mark [odb::dbBoolProperty_find $rb_inst rb_held_port_buffer]
    if {$rb_mark eq "NULL"} {
      continue
    }
    odb::dbProperty_destroy $rb_mark
    if {[$rb_inst getPlacementStatus] eq "FIRM"} {
      $rb_inst setPlacementStatus PLACED
      incr rb_freed
    }
  }
}
puts ">>>   $rb_freed output port buffer(s) freed"
"""


def _dont_touch_blocks(patterns: tuple[str, ...]) -> dict[str, str]:
    """Return the `dont-touch:` substitutions, each `""` without the key.

    `dont_touch_block` opens the floorplan stage: the procedures, then the instances marked dont-touch. `dont_touch_lift_block` and `dont_touch_restore_block` go around the tap cells and the power grid, whose global connections skip a dont-touch instance (ODB-0383): the mark is cleared before them, and after them the supplies are connected and the mark set again.
    """
    if not patterns:
        return {
            "dont_touch_block": "",
            "dont_touch_lift_block": "",
            "dont_touch_restore_block": "",
        }
    entries = " ".join(
        f"[list {{dont-touch[{i}]}} {{{pattern}}}]"
        for i, pattern in enumerate(patterns)
    )
    return {
        "dont_touch_block": (
            'puts ">>> Dont-touch instances (dont-touch)"\n'
            + files(_TEMPLATE_PACKAGE).joinpath(_INSTS_FILE).read_text()
            + files(_TEMPLATE_PACKAGE).joinpath(_DONT_TOUCH_FILE).read_text()
            + f"rb::dont_touch::apply [list {entries}]\n"
        ),
        "dont_touch_lift_block": "rb::dont_touch::lift\n",
        "dont_touch_restore_block": "rb::dont_touch::restore\n",
    }


def _cts_root_taps_tcl(pins: tuple[str, ...]) -> tuple[str, str]:
    """Return the `cts-root-taps:` steps: the one that takes the pins off their nets just before CTS, after the `before-cts` hooks and `repair_clock_inverters`, and the one that puts them back after `repair_clock_nets`, before the `after-cts` hooks; both `""` without the key.

    The first carries its own leading newline, as the `before-cts` block does. Neither runs on a top without rows, where CTS does not.
    """
    if not pins:
        return "", ""
    entries = " ".join(
        f"[list {{cts-root-taps[{i}]}} {{{pin}}}]" for i, pin in enumerate(pins)
    )
    return (
        '\nputs ">>> CTS root taps (cts-root-taps)"\n'
        + files(_TEMPLATE_PACKAGE).joinpath(_INSTS_FILE).read_text()
        + files(_TEMPLATE_PACKAGE).joinpath(_CTS_ROOT_TAPS_FILE).read_text()
        + f"if {{[rb::has_rows]}} {{ rb::cts_root_taps::detach [list {entries}] }}\n",
        f"rb::cts_root_taps::reattach {_CTS_ROOT_TAP_TAG}\n",
    )


def _clock_latency_tcl(
    groups, corners: list[str], primary: str, modes: bool = False
) -> str:
    """Return the final reports' `clock-latency` step, or `""` without groups: each group's late clock arrival per corner, on `_CLOCK_LATENCY_TAG` lines.

    `corners` are a multi-corner platform's corners, each measured in its own scene; a single-corner platform's one corner is `primary`, measured in the default one. With `modes`, each corner's scene times its own SDC mode, named after the corner, and the step makes that mode current while it measures the corner, since which clocks reach a pin is read in the current mode. The step carries its own leading newline and no trailing one, as `corner_reports` does.
    """
    if not groups:
        return ""
    group_list = " ".join(
        f"[list {g.name} [list {' '.join('{' + s + '}' for s in g.sinks)}]]"
        for g in groups
    )
    corner_list = (
        " ".join(
            f"[list {c} [rb::clock_latency::corner_args {c}]"
            + (f" {c}]" if modes else "]")
            for c in corners
        )
        if corners
        else f"[list {primary} {{}}]"
    )
    return (
        '\nputs ">>> Clock latency (clock-latency)"\n'
        + files(_TEMPLATE_PACKAGE).joinpath(_INSTS_FILE).read_text()
        + files(_TEMPLATE_PACKAGE).joinpath(_CLOCK_LATENCY_FILE).read_text()
        + f"rb::clock_latency::report {_CLOCK_LATENCY_TAG} [list {group_list}] "
        f"[list {corner_list}]"
    )


def _free_port_buffers_tcl(ports: PortBuffers | None) -> str:
    """Return the step right after `global_placement` that frees the output port buffers `hold-outputs-at-pins` fixed at their pins, so `repair_design` repairs each driver net up to its buffer and legalization places the buffer; `""` without it."""
    if ports is None or not ports.hold_outputs_at_pins:
        return ""
    return _FREE_PORT_BUFFERS_TCL


def _macro_pin_limits_tcl(platform, dpl_options: str = "") -> str:
    """Return the macro pin-limit step, run after `repair_design`, the `after-repair-design` hook and the legalization that follows them, before CTS, or `""` when `placement.macro-pin-limits` is unset.

    `repair_design` sizes its repeaters for the library-wide target slew, so a macro input whose Liberty `max_transition` is far below it stays over its limit. The step buffers each macro pin over its limit less the margin with a cell fixed on the nearest free row site, sizes it, and marks it dont_touch; see `macro_pin_limits.tcl`. It reads the checks on the legal placement because legalization moves a macro output's loads. It belongs to the `place` stage, so its cells and their dont_touch marks are in that stage's checkpoint. `dpl_options` follows its `detailed_placement`, as it does the flow's others.
    """
    limits = platform.get_placement_macro_pin_limits()
    if not isinstance(limits, MacroPinLimitsFile):
        return ""
    procs = "".join(
        files(_TEMPLATE_PACKAGE).joinpath(name).read_text()
        for name in (_CHECK_REPORTS_FILE, _MACRO_PIN_LIMITS_FILE)
    )
    return (
        'puts ">>> Macro pin limits"\n'
        f"{procs}"
        f"rb::macro_pins::repair {{{' '.join(limits.buffers)}}} {limits.margin:g} "
        f"{limits.capacitance_margin:g} "
        f"{platform.get_placement_padding()} {_MACRO_PIN_LIMITS_TAG} "
        f"[list{dpl_options}]\n"
    )


#: Closes an incremental global route around a repair without `global-route:` options; it logs the usage table again.
_END_INCREMENTAL_CMD = (
    "global_route -end_incremental -congestion_report_file $CONGESTION_RPT -verbose\n"
)


def _global_route_cmd(gr: GlobalRoute) -> str:
    """A full global route with the `global-route:` options."""
    return (
        f"global_route{gr.full_options()} "
        "-congestion_report_file $CONGESTION_RPT -verbose\n"
    )


#: The flow's global route without `global-route:` options; a `reroute: full` global-route repair runs it again.
_GLOBAL_ROUTE_CMD = _global_route_cmd(GlobalRoute())


def _start_incremental_cmd(gr: GlobalRoute) -> str:
    return f"global_route -start_incremental{gr.every_call_options()}\n"


def _end_incremental_cmd(gr: GlobalRoute) -> str:
    return (
        f"global_route -end_incremental{gr.every_call_options()} "
        "-congestion_report_file $CONGESTION_RPT -verbose\n"
    )


def _grid_origin_guides_tcl(gr: GlobalRoute) -> str:
    """Rebuild the GCell grid from the guides before detailed route, `""` without a grid origin.

    Every `global_route`, full or incremental, writes the GCell grid at the die origin while `-grid_origin` offsets only the guides; detailed route then fails (DRT-0155). `read_guides` rebuilds the grid from the guides. The flow does this at the start of the detailed-route stage, after the `global_route` checkpoint: the segments OpenROAD writes after `read_guides` hold single-point segments that `read_global_route_segments` refuses (GRT-0265), and a staged session that read the guides again would rewrite them in another order and route differently.
    """
    if gr.grid_origin is None:
        return ""
    return (
        'puts ">>> Global route: rebuild the GCell grid at the grid origin"\n'
        "write_guides $OUT_DIR/grid_origin.guide\n"
        "read_guides $OUT_DIR/grid_origin.guide\n"
        "file delete $OUT_DIR/grid_origin.guide\n"
    )


def _fmt_number(value: float) -> str:
    """A number as Tcl reads it, without float noise."""
    return f"{value:.10g}"


def _legalize_tcl(dpl_options: str, gr: GlobalRoute = GlobalRoute()) -> str:
    """Legalize the cells a repair added or moved inside an incremental global route, which reroutes their nets, as ORFS does after each repair."""
    return (
        _start_incremental_cmd(gr)
        + f"detailed_placement{dpl_options}\n"
        + _end_incremental_cmd(gr)
        + "check_placement -verbose\n"
    )


def _wire_rc_spec(wire_rc: WireRc) -> str:
    """`wire_rc` as the Tcl dict `rb::rc::apply` takes."""
    if wire_rc.layer is not None:
        return f"layer {{{wire_rc.layer}}}"
    return (
        f"resistance {_fmt_number(wire_rc.resistance)} "
        f"capacitance {_fmt_number(wire_rc.capacitance)}"
    )


def _repair_command(command: str, platform) -> str:
    """Return `command`, a `repair_design` or `repair_timing` with its own options, followed by the options every repair of `platform` takes: `-match_cell_footprint` with `match-cell-footprint`, as ORFS passes it for `MATCH_CELL_FOOTPRINT`. `None` adds none."""
    if platform is not None and platform.get_match_cell_footprint() is True:
        return f"{command} -match_cell_footprint"
    return command


def _repair_design_tcl(
    title: str, design: RepairDesign, when: str = "", platform=None
) -> list[str]:
    """`repair_design` after a log line naming it, which names the signal wire RC when `wire-rc` is set (the caller applies it). `when` follows the command in the log line; `platform` adds its repair options (`_repair_command`)."""
    command = _repair_command(f"repair_design{design.options()}", platform)
    if design.wire_rc is None:
        return [f'puts ">>> {title}: {command}{when}"', command]
    return [
        f'puts ">>> {title}: {command}{when} (wire-rc: signal wire RC '
        '[rb::rc::describe])"',
        command,
    ]


def _repair_steps_tcl(
    title: str,
    design: RepairDesign | None,
    setup_ns: float | None,
    hold_ns: float | None,
    ps_per_unit: float | None,
    legalize: str | None,
    platform=None,
    *,
    sides: tuple[str, ...] | None = None,
    log_prefix: str | None = None,
    after_timing: str = "",
    max_buffer_percent: float | None = None,
    restore_hold: bool = False,
    timing_wire_rc: WireRc | None = None,
    setup_calls: int = 1,
    stage: str = "",
    round_: int | None = None,
) -> str:
    """Return `repair_design`, then setup and hold `repair_timing`, each after a log line naming it, each with `platform`'s repair options (`_repair_command`), then `after_timing` (the `after-timing-repair` hooks, `_after_timing_repair_block`) when a `repair_timing` ran.

    With `setup_calls` above 1 the setup repair runs in `rb::setup::repair` (`setup_repair.tcl`, which the caller includes with `_setup_repair_procs`): it counts the endpoints under the setup margin before and after each call and calls again while some remain and the call before made progress, up to `setup_calls` calls. Its count lines are indented under the step, and its `setup_repair` events name `stage` and, in a post-route round, `round_`. The hold repair follows the last setup call.

    `sides` are the `repair_timing` sides that run, by default each whose margin is set; a side that runs without a margin passes no margin option, and a set `setup_ns` is still passed to the hold repair when the setup side does not run. Each log line starts with `log_prefix`, by default `title` and a colon, and names only the margins that are set.

    `max_buffer_percent` goes to the hold repair as `-max_buffer_percent`; `None` passes none.

    Margins are given in ns and passed in the Liberty time unit (`ps_per_unit` picoseconds), which is what `repair_timing` reads; the log line gives both. A zero margin is the tool's default and passes no option. The hold repair also passes a set setup margin, as ORFS's `repair_timing_helper` does, so it keeps that much setup slack on the paths it delays.

    Between `repair_design` and `repair_timing` runs `legalize` (`_legalize_tcl`), as in ORFS: `repair_timing` on global-route parasitics builds buffer trees from the global routes, and the nets `repair_design` split have none until they are rerouted (RSZ-0074). `None` runs nothing there, for repairs that build them from Steiner trees. The caller legalizes after the timing repair.

    A post-route `repair-design` may set `wire-rc`: the session's signal wire RC is saved and set to it before the first repair and restored after the last, so every `repair_design` and `repair_timing` of the steps, and the `after-timing-repair` hooks, estimate the nets they change at it (`wire_rc.tcl`); the log lines name it. The RC setters do not invalidate parasitics, so the changed nets keep that estimate until OpenROAD estimates them again. With `after-timing`, `repair_design` runs again after the timing repair.

    `timing_wire_rc` (`post-route-repair.timing-wire-rc`) is the signal wire RC of the `repair_timing` calls and the `after-timing-repair` hooks alone: it is applied before the first of them, and a `repair_design` after them runs at `wire-rc` again, or at the session's RC without one.

    `restore_hold` is for repairs that time on extracted parasitics read over an estimate (an `eco` post-route round, which records the nets' pins with `rb::eco::hold::snapshot` after it reads the SPEF). A hold buffer `repair_timing` tries at a driver and rolls back leaves that net on an estimate; where the estimate is slower than the extraction, the endpoint reads as met. So the hold repair runs in `rb::eco::hold::repair` (`eco_hold.tcl`, which the caller includes): after each call it reads the SPEF again and estimates only the nets whose pins changed, then calls again while the call added instances and endpoints remain under the hold margin, up to `ECO_HOLD_REPAIR_CALLS` calls. Its count lines are indented under the step, and its `hold_repair` events name `stage` and `round_`.
    """
    wire_rc = design.wire_rc if design is not None else None
    sets_rc = wire_rc is not None or timing_wire_rc is not None
    design_rc = (
        "rb::rc::restore"
        if wire_rc is None
        else f"rb::rc::apply {{{_wire_rc_spec(wire_rc)}}}"
    )
    lines = ["rb::rc::save"] if sets_rc else []
    if wire_rc is not None:
        lines.append(design_rc)
    if design is not None:
        lines += _repair_design_tcl(title, design, platform=platform)
        if legalize is not None and (setup_ns is not None or hold_ns is not None):
            lines += [
                f'puts ">>> {title}: legalize after repair_design"',
                legalize.rstrip("\n"),
            ]

    def _option(kind: str, margin: float) -> tuple[str, str]:
        """`margin`'s option (empty for 0) and its log note."""
        if margin == 0:
            return "", f"{kind} margin 0 ns"
        if ps_per_unit is None:
            raise RuntimeError("the Liberty time unit is unknown; cannot set a margin")
        value = _fmt_number(margin * 1000.0 / ps_per_unit)
        return f" -{kind}_margin {value}", f"{kind} margin {_fmt_number(margin)} ns"

    if sides is None:
        sides = tuple(
            kind
            for kind, margin in (("setup", setup_ns), ("hold", hold_ns))
            if margin is not None
        )
    prefix = f"{title}: " if log_prefix is None else log_prefix

    def _value(margin: float | None) -> str:
        """`margin` in the Liberty time unit, `0` for none."""
        if not margin:
            return "0"
        return _fmt_number(margin * 1000.0 / ps_per_unit)

    timed = False
    for kind, margin in (("setup", setup_ns), ("hold", hold_ns)):
        if kind not in sides:
            continue
        if not timed and timing_wire_rc is not None:
            lines.append(
                f"rb::rc::apply {{{_wire_rc_spec(timing_wire_rc)}}} timing-wire-rc"
            )
        timed = True
        options = [] if margin is None else [_option(kind, margin)]
        if kind == "hold" and setup_ns is not None:
            options.append(_option("setup", setup_ns))

        def _call(options: list[tuple[str, str]]) -> list[str]:
            """The log line and the `repair_timing` of this side with `options`."""
            command = _repair_command(
                f"repair_timing -{kind}"
                + "".join(opt for opt, _ in options)
                + (_max_buffer_option(max_buffer_percent) if kind == "hold" else ""),
                platform,
            )
            note = ", ".join(n for _, n in options)
            if any(opt for opt, _ in options):
                note += f" in Liberty time unit {format_time_unit(ps_per_unit)}"
            if sets_rc:
                note += ", signal wire RC [rb::rc::describe] for the nets it changes"
            note = f" ({note.removeprefix(', ')})" if note else ""
            if kind == "hold" and restore_hold:
                run = (
                    f"rb::eco::hold::repair {{{stage}}} {{{'' if round_ is None else round_}}} "
                    f"{ECO_HOLD_REPAIR_CALLS} {_value(margin)} {{{prefix}}} {{{command}}}"
                )
            elif kind == "setup" and setup_calls > 1:
                run = (
                    f"rb::setup::repair {{{stage}}} {{{'' if round_ is None else round_}}} "
                    f"{setup_calls} {_value(margin)} {{{prefix}}} {{{command}}}"
                )
            else:
                run = command
            return [f'puts ">>> {prefix}{command}{note}"', run]

        lines += _call(options)
    if timed and after_timing:
        held = hold_ns if "hold" in sides else None
        block = _with_margins(after_timing, _value(setup_ns), _value(held))
        lines.append(block.rstrip("\n"))
    if design is not None and design.after_timing:
        if timed and timing_wire_rc is not None:
            lines.append(design_rc)
        lines += _repair_design_tcl(title, design, " after timing repair", platform)
    if sets_rc:
        lines.append("rb::rc::restore")
    return "".join(f"{line}\n" for line in lines)


def _setup_repair_procs(text: str) -> str:
    """The `rb::setup` procedures (`setup_repair.tcl`) when `text` runs `rb::setup::repair`, else `""`."""
    if "rb::setup::repair " not in text:
        return ""
    return files(_TEMPLATE_PACKAGE).joinpath(_SETUP_REPAIR_FILE).read_text()


def _eco_hold_procs(text: str) -> str:
    """The `rb::eco::hold` procedures (`eco_hold.tcl`) when `text` runs `rb::eco::hold::repair`, else `""`."""
    if "rb::eco::hold::repair " not in text:
        return ""
    return files(_TEMPLATE_PACKAGE).joinpath(_ECO_HOLD_FILE).read_text()


def _with_setup_repair_procs(text: str) -> str:
    """`text` after the procedures it needs from `_setup_repair_procs`."""
    return _setup_repair_procs(text) + text


def _after_timing_repair_block(
    hooks: dict, repair: str, round_: int | None = None
) -> str:
    """Return the `after-timing-repair` hook lines that follow the `repair_timing` calls of `repair` (`post_cts`, `global_route` or `post_route`), with `$rb_repair` naming it and, in post-route round `round_`, `$rb_repair_round` its number, both unset after them; `""` when the run has none. The caller sets the margins around it (`_with_margins`)."""
    paths = hooks.get("after-timing-repair")
    if not paths:
        return ""
    names = "rb_repair" if round_ is None else "rb_repair rb_repair_round"
    round_line = f"set rb_repair_round {round_}\n" if round_ is not None else ""
    return (
        f"set rb_repair {repair}\n{round_line}"
        + _run_hook_lines("after-timing-repair", paths)
        + f"unset -nocomplain {names}\n"
    )


def _max_buffer_option(max_buffer_percent: float | None) -> str:
    """The hold repair's `-max_buffer_percent` option, with a leading space; `""` for `None`."""
    if max_buffer_percent is None:
        return ""
    return f" -max_buffer_percent {_fmt_number(max_buffer_percent)}"


def _with_margins(after_timing: str, setup: str = "0", hold: str = "0") -> str:
    """`after_timing` (`_after_timing_repair_block`) with `$rb_setup_margin` and `$rb_hold_margin` holding the margins the `repair_timing` calls before it passed, in the Liberty time unit (`0` for none), unset after it; `""` when it is."""
    if not after_timing:
        return ""
    return (
        f"set rb_setup_margin {setup}\nset rb_hold_margin {hold}\n"
        + after_timing
        + "unset -nocomplain rb_setup_margin rb_hold_margin\n"
    )


def _post_cts_repair_tcl(
    platform,
    mode: PnrMode,
    ps_per_unit: float | None = None,
    after_timing: str = "",
) -> str:
    """Return the post-CTS timing repair on placement parasitics: setup unless `post-cts-setup-repair` is false, then hold, then `after_timing` (`_after_timing_repair_block`). A probe skips it.

    Without `post-cts-repair` margins (a zero margin is none) the commands are bare; with them the repair runs as `_repair_steps_tcl` renders it under the block's own log line, and the hold repair also passes a set setup margin, `post-cts-setup-repair: false` or not. Either way the setup repair makes up to `setup-repair-calls` calls (`rb::setup::repair`).

    The block carries its own leading newline, as the template once held the text itself.
    """
    if mode is PnrMode.PROBE:
        return '\nputs ">>> Post-CTS timing repair: skipped (mode: probe)"\n'
    head = '\nputs ">>> Post-CTS timing repair"\nestimate_parasitics -placement\n'
    margins = platform.get_post_cts_repair()
    calls = platform.get_setup_repair_calls()
    if margins.setup_margin is not None or margins.hold_margin is not None:
        return _with_setup_repair_procs(
            head
            + _repair_steps_tcl(
                "Post-CTS timing repair",
                None,
                margins.setup_margin,
                margins.hold_margin,
                ps_per_unit,
                None,
                platform,
                sides=("setup", "hold")
                if platform.get_post_cts_setup_repair()
                else ("hold",),
                log_prefix="  ",
                after_timing=after_timing,
                max_buffer_percent=margins.max_buffer_percent,
                setup_calls=calls,
                stage="cts",
            )
        )
    setup = ""
    if platform.get_post_cts_setup_repair():
        setup = _repair_command("repair_timing -setup", platform)
        if calls > 1:
            setup = f"rb::setup::repair {{cts}} {{}} {calls} 0 {{  }} {{{setup}}}"
        setup += "\n"
    return _with_setup_repair_procs(
        head
        + setup
        + _repair_command(
            "repair_timing -hold" + _max_buffer_option(margins.max_buffer_percent),
            platform,
        )
        + "\n"
        + _with_margins(after_timing)
    )


def _floorplan_setup_repair_tcl(platform, mode: PnrMode) -> str:
    """Return ORFS's setup repair at the end of the floorplan, before placement: sizing and buffer removal only, without last-gasp moves. `""` when `floorplan-setup-repair` is false; a probe skips it."""
    if not platform.get_floorplan_setup_repair():
        return ""
    if mode is PnrMode.PROBE:
        return 'puts ">>> Floorplan setup repair: skipped (mode: probe)"\n'
    return (
        'puts ">>> Floorplan setup repair"\n'
        + _repair_command(
            'repair_timing -setup -sequence "unbuffer,sizeup,swap,vt_swap" '
            "-skip_last_gasp",
            platform,
        )
        + "\n"
    )


def _detailed_placement_optimization_tcl(platform) -> str:
    """Return `improve_placement` and `optimize_mirroring` after the placement stage's legalization, each as its `placement:` key sets, or `""` when both are off."""
    commands = [
        command
        for command, on in (
            ("improve_placement", platform.get_placement_improve_placement()),
            ("optimize_mirroring", platform.get_placement_optimize_mirroring()),
        )
        if on
    ]
    if not commands:
        return ""
    return 'puts ">>> Detail placement optimization"\n' + "".join(
        f"{command}\n" for command in commands
    )


def _cts_repair_clock_inverters_tcl(platform) -> str:
    """Return `repair_clock_inverters` before CTS, which clones each clock-tree inverter next to its register loads so CTS does not buffer the inverted clocks, or `""` when `cts-repair-clock-inverters` is false. The block carries its own leading newline, as the `before-cts` hook block does."""
    if not platform.get_cts_repair_clock_inverters():
        return ""
    # Its clones need rows (`rb::has_rows` in the flow template).
    return "\nif {[rb::has_rows]} { repair_clock_inverters }\n"


#: Antenna repair rounds after global route (`repair_antennas -iterations`) and the most detailed routes after detailed route, as ORFS's `MAX_REPAIR_ANTENNAS_ITER_GRT` and `_DRT`.
_ANTENNA_REPAIR_ITERATIONS = 5


def _global_route_antenna_repair_tcl(
    platform, mode: PnrMode, gr: GlobalRoute = GlobalRoute()
) -> str:
    """Return `repair_antennas` after global route, which inserts diodes and legalizes them, then `check_antennas` into `grt_antennas.rpt`, as ORFS runs them; `""` when `global-route-antenna-repair` is false. A probe skips it. `allow-congestion` passes on, as to every incremental route."""
    if not platform.get_global_route_antenna_repair():
        return ""
    if mode is PnrMode.PROBE:
        return 'puts ">>> Global-route antenna repair: skipped (mode: probe)"\n'
    congestion = " -allow_congestion" if gr.allow_congestion else ""
    # Diodes need rows (`rb::has_rows` in the flow template); the report is written either way.
    return (
        'puts ">>> Global-route antenna repair"\n'
        "if {[rb::has_rows]} {\n"
        f"repair_antennas -iterations {_ANTENNA_REPAIR_ITERATIONS}{congestion}\n"
        "check_placement -verbose\n"
        '} else { rb::skip "global-route antenna repair" }\n'
        "check_antennas -report_file $OUT_DIR/grt_antennas.rpt\n"
    )


def _detailed_route_antenna_repair_tcl(platform, verbose: int) -> str:
    """Return the antenna repair after detailed route, as ORFS runs it, or `""` when `detailed-route-antenna-repair` is false: `repair_antennas` and a detailed route while violations remain, at most five more detailed routes, then `check_antennas` into `drt_antennas.rpt`. Each detailed route writes `route.drc.rpt` again, so the report is the last one's."""
    if not platform.get_detailed_route_antenna_repair():
        return ""
    route = (
        "detailed_route \\\n"
        "      -output_drc  $OUT_DIR/route.drc.rpt \\\n"
        "      -output_maze $OUT_DIR/route.maze.log \\\n"
        f"      -verbose {verbose}\n"
    )
    # Diodes need rows (`rb::has_rows` in the flow template); the report is written either way.
    return (
        'puts ">>> Detailed-route antenna repair"\n'
        "if {[rb::has_rows]} {\n"
        "set rb_antenna_rounds 1\n"
        "if {[repair_antennas]} {\n"
        f"  {route}"
        "}\n"
        "while {[check_antennas] && "
        f"$rb_antenna_rounds < {_ANTENNA_REPAIR_ITERATIONS}}} {{\n"
        "  repair_antennas\n"
        f"  {route}"
        "  incr rb_antenna_rounds\n"
        "}\n"
        '} else { rb::skip "detailed-route antenna repair" }\n'
        "check_antennas -report_file $OUT_DIR/drt_antennas.rpt\n"
    )


def _global_route_repair_tcl(
    repair: GlobalRouteRepair | None,
    mode: PnrMode,
    ps_per_unit: float | None,
    dpl_options: str = "",
    gr: GlobalRoute = GlobalRoute(),
    timing: bool = False,
    platform=None,
    after_timing: str = "",
) -> str:
    """Return the repair on global-route parasitics, as ORFS runs it, or `""` when the platform and run leave it off. Each repair command takes `platform`'s repair options (`_repair_command`). A probe skips it. With `timing` (checkpoints armed) the repair starts by timing the router's result, the stage's `before_repair` event. `after_timing` (`_after_timing_repair_block`) follows its `repair_timing` calls, before legalization. The setup repair makes up to `platform`'s `setup-repair-calls` calls (`rb::setup::repair`).

    The global-route estimate includes the wires that post-CTS repair (on placement parasitics) could not see. The resizer reroutes the nets it changes; the cells it adds are legalized, then `reroute: incremental` reroutes their nets incrementally and `full` runs the flow's global route again. The closing route is `-verbose`, so the log repeats the congestion table after the repair. `dpl_options` follows its `detailed_placement`, as it does the flow's others.

    A hold-only repair with no margin is what `global-route-hold-repair: true` stands for, and renders as that key always has, so its scripts and checkpoints compare equal.

    `gr` holds the `global-route:` options: a full reroute takes them all, the incremental calls the grid origin and `allow-congestion`.
    """
    if repair is None:
        return ""
    if mode is PnrMode.PROBE:
        return 'puts ">>> Global-route repair: skipped (mode: probe)"\n'
    before = "rb::ckpt::stage_timing global_route before_repair\n" if timing else ""
    if replace(repair, max_buffer_percent=None) == GlobalRouteRepair(hold_margin=0.0):
        return (
            before + 'puts ">>> Post-global-route hold repair"\n'
            "estimate_parasitics -global_routing\n"
            + _repair_command(
                "repair_timing -hold" + _max_buffer_option(repair.max_buffer_percent),
                platform,
            )
            + "\n"
            + _with_margins(after_timing)
            + _start_incremental_cmd(gr)
            + f"detailed_placement{dpl_options}\n"
            + _end_incremental_cmd(gr)
            + "check_placement -verbose\n"
        )
    title = "Global-route repair"
    legalize = _legalize_tcl(dpl_options, gr)
    steps = _repair_steps_tcl(
        title,
        repair.repair_design,
        repair.setup_margin,
        repair.hold_margin,
        ps_per_unit,
        legalize,
        platform,
        after_timing=after_timing,
        max_buffer_percent=repair.max_buffer_percent,
        setup_calls=1 if platform is None else platform.get_setup_repair_calls(),
        stage="global_route",
    )
    head = (
        before + f'puts ">>> {title} (reroute {repair.reroute.value})"\n'
        "estimate_parasitics -global_routing\n"
    )
    if repair.reroute is Reroute.FULL:
        return _with_setup_repair_procs(
            head
            + steps
            + f"detailed_placement{dpl_options}\n"
            + "check_placement -verbose\n"
            + f'puts ">>> {title}: global route"\n'
            + _global_route_cmd(gr)
        )
    return _with_setup_repair_procs(head + steps + legalize)


def _routing_layers_tcl(platform) -> str:
    """Return `set_routing_layers` with the layer ranges `routing-layers` sets, or `""` when it sets neither, which leaves the router the block's own range."""
    options = "".join(
        f" -{kind} ${var}"
        for kind, var, layers in (
            ("signal", "SIGNAL_LAYERS", platform.get_signal_layers()),
            ("clock", "CLOCK_LAYERS", platform.get_clock_layers()),
        )
        if layers
    )
    return f"set_routing_layers{options}\n" if options else ""


def _layer_adjustment_tcl(platform) -> str:
    """Return the `set_global_routing_layer_adjustment` line over the signal layers, as ORFS does, or over every layer without them, then one per `global-route.layer-adjustment` entry, or `""` when neither is set."""
    adjustment = platform.get_routing_layer_adjustment()
    over = "$SIGNAL_LAYERS" if platform.get_signal_layers() else "*"
    lines = (
        f"set_global_routing_layer_adjustment {over} {adjustment:g}\n"
        if adjustment is not None
        else ""
    )
    for layer, value in platform.get_global_route().layer_adjustment or ():
        lines += f"set_global_routing_layer_adjustment {layer} {value:g}\n"
    return lines


def _reference_hpwl_option(platform) -> str:
    """Return ` -reference_hpwl <n>` for global placement, or `""` for the placer's own reference."""
    hpwl = platform.get_placement_reference_hpwl()
    return f" -reference_hpwl {hpwl:.15g}" if hpwl is not None else ""


def _routability_options(platform) -> str:
    """Return ` -routability_driven` and ` -routability_use_grt` for global placement when set, else `""`."""
    options = ""
    if platform.get_placement_routability_driven():
        options += " -routability_driven"
    if platform.get_placement_routability_use_grt():
        options += " -routability_use_grt"
    return options


def _timing_driven_option(platform) -> str:
    """Return ` -timing_driven` for global placement when set, else `""`."""
    return " -timing_driven" if platform.get_placement_timing_driven() else ""


def _cts_apply_ndr_option(platform) -> str:
    """Return ` -apply_ndr <value>` for the CTS invocation, or `""` for the tool's default."""
    ndr = platform.get_cts_apply_ndr()
    return f" -apply_ndr {ndr}" if ndr is not None else ""


def _cts_clock_nets_option(platform) -> str:
    """Return ` -clk_nets {<nets>}` for the CTS invocation, or `""` to let CTS find every clock."""
    nets = platform.get_cts_clock_nets()
    return f" -clk_nets {{{' '.join(nets)}}}" if nets else ""


def _cts_clustering_option(platform) -> str:
    """Return the sink-clustering options of the CTS invocation, without a leading space, or `""` when `cts-sink-clustering` is off."""
    return CtsSinkClustering(
        platform.get_cts_sink_clustering(),
        platform.get_cts_sink_clustering_size(),
        platform.get_cts_sink_clustering_max_diameter(),
    ).options()


def _cts_obstruction_option(platform, has_no_obstruction_aware: bool) -> str:
    """Return the obstruction-awareness option of the CTS invocation, or `""` for the tool's default.

    `has_no_obstruction_aware` says the OpenROAD's CTS is obstruction-aware by default and takes `-no_obstruction_aware`. One that is not has it off by default, and `-obstruction_aware` turns it on.
    """
    aware = platform.get_cts_obstruction_aware()
    if aware is False:
        return " -no_obstruction_aware"
    if aware is True and not has_no_obstruction_aware:
        return " -obstruction_aware"
    return ""


def _cts_repair_clock_nets_tcl(platform) -> str:
    """Return `repair_clock_nets` on placement parasitics, as ORFS runs it right after CTS, or `""` when `cts-repair-clock-nets` is off."""
    if not platform.get_cts_repair_clock_nets():
        return ""
    command = CtsRepairClockNets(
        True, platform.get_cts_repair_max_wire_length()
    ).command()
    return f'puts ">>> Repair clock nets"\nestimate_parasitics -placement\n{command}\n'


def _keep_sizing_vt_tcl(platform) -> str:
    """Return `set_opt_config -keep_sizing_vt true` when `keep-sizing-vt` is set, or `""`; false is OpenROAD's default."""
    if platform.get_keep_sizing_vt() is not True:
        return ""
    return "set_opt_config -keep_sizing_vt true\n"


def _cts_dont_use_tcl(platform) -> tuple[str, str]:
    """Return the `cts-dont-use-cells` exclusion that precedes `clock_tree_synthesis`, and its undoing after `repair_clock_nets`; both `""` when the list is empty.

    The exclusion records which matching cells are not yet dont-use, from `report_dont_use`, and the undoing frees only those. A blanket `unset_dont_use` would also free cells that Liberty, the platform or a hook had made dont-use.
    """
    cells = list(platform.get_cts_dont_use_cells())
    if not cells:
        return "", ""
    patterns = f"[list {' '.join(cells)}]"
    return (
        f'puts ">>> CTS don\'t-use cells"\n'
        "with_output_to_variable rb_cts_du_report { report_dont_use }\n"
        "set rb_cts_du_before [dict create]\n"
        'foreach rb_line [lrange [split $rb_cts_du_report "\\n"] 1 end] {\n'
        "  dict set rb_cts_du_before [string trim $rb_line] 1\n"
        "}\n"
        "set rb_cts_du_added [list]\n"
        f"foreach rb_cell [get_lib_cells -quiet {patterns}] {{\n"
        "  if {![dict exists $rb_cts_du_before [get_name $rb_cell]]} {\n"
        "    lappend rb_cts_du_added $rb_cell\n"
        "  }\n"
        "}\n"
        f"set_dont_use {patterns}\n",
        'puts ">>> Don\'t-use cells after CTS"\n'
        "if {[llength $rb_cts_du_added] > 0} {\n"
        "  unset_dont_use $rb_cts_du_added\n"
        "}\n",
    )


def max_fanout_cmd(platform) -> str:
    """Return the `set_max_fanout` command that follows each `read_sdc`, or `""` when the platform sets no max fanout."""
    fanout = platform.get_max_fanout()
    return f"set_max_fanout {fanout} [current_design]" if fanout is not None else ""


def run_output_paths(artefact_dir: str, design: str) -> list[str]:
    """Return the absolute paths of every non-log artefact one pnr run produces."""
    return [
        os.path.join(artefact_dir, name.format(design=design))
        for name in _FLOW_OUTPUT_NAMES + _KLAYOUT_OUTPUT_NAMES
    ] + [
        os.path.join(artefact_dir, _DEF2STREAM_REPORT_NAME),
        os.path.join(artefact_dir, _EXPORT_PROVENANCE_NAME),
        os.path.join(artefact_dir, _CONGESTION_REPORT_NAME),
        os.path.join(artefact_dir, _RTL_MP_REPORT_DIR),
    ]


def clear_run_outputs(
    artefact_dir: str,
    *,
    owner: str,
    design: str | None,
    include_script: bool = False,
    keep_failed_global_route: bool = False,
) -> list[str]:
    """Remove a P&R run's outputs from `artefact_dir` and return the paths removed (see `OpenRoadPnr._clear_stale_outputs`).

    `owner` names the run in errors. `design` is the run's top, whose outputs are removed even when their names match a protected pattern; None removes by suffix only. `keep_failed_global_route` leaves a failed global route's database that could not be filed. A stage job whose run was given up while its stage ran removes the same set (`pnr_dispatch.run_stage_job`).
    """
    stale = clear_stale_artefacts(
        [
            os.path.join(artefact_dir, name)
            for name in (
                *_FIXED_OUTPUT_NAMES,
                _DEF2STREAM_REPORT_NAME,
                _EXPORT_PROVENANCE_NAME,
                *(
                    (
                        _SCRIPT_NAME,
                        _DEF2STREAM_INPUTS_NAME,
                        _BLOCK_NETLIST_NAME,
                        pnr_tag_inputs.CONSUMED_BLOCKS_NAME,
                        *(
                            name
                            for _kind, name in pnr_checkpoints.congestion_reports(
                                artefact_dir
                            )
                        ),
                    )
                    if include_script
                    else ()
                ),
            )
        ]
        + ([pnr_checkpoints.latest_pointer(artefact_dir)] if include_script else []),
        owner=owner,
    )
    # `own` lets a design colliding with a sibling's protected name still clear its own files.
    own = [f"{design}{suffix}" for suffix in _MANAGED_OUTPUT_SUFFIXES] if design else []
    stale += clear_managed_outputs(
        artefact_dir,
        _MANAGED_OUTPUT_SUFFIXES,
        owner=owner,
        own=own,
        own_flow="pnr-openroad",
    )
    # The abstract is cut from the result being replaced, whether or not this run hardens.
    stale += pnr_abstract.clear_abstract(artefact_dir)
    # Filed as a checkpoint when the run fails (`_keep_failed_global_route`); anything left is stale.
    failed_gr = os.path.join(artefact_dir, pnr_checkpoints.FAILED_GLOBAL_ROUTE_DIRNAME)
    if os.path.isdir(failed_gr) and not keep_failed_global_route:
        shutil.rmtree(failed_gr, ignore_errors=True)
        stale.append(failed_gr)
    # The parameter probe's scratch files belong to the abstract.
    for name in (_PARAM_PROBE_DIR, _RTL_MP_REPORT_DIR):
        scratch = os.path.join(artefact_dir, name)
        if include_script and os.path.isdir(scratch):
            shutil.rmtree(scratch, ignore_errors=True)
            stale.append(scratch)
    return stale


_KLAYOUT_PACKAGE = "rtl_buddy.pnr.klayout"

_DEF2STREAM_INPUTS_NAME = "def2stream.inputs.json"


@dataclass(frozen=True)
class Def2StreamInputs:
    """Every file KLayout stream-out reads, resolved and in reader order.

    `missing` is the subset that is configured but not on disk.
    """

    tech: str
    gds: list[str] = dc_field(default_factory=list)
    lef: list[str] = dc_field(default_factory=list)
    missing: list[str] = dc_field(default_factory=list)


# `complete`: every cell has layout, allow-listed empties included. `incomplete`: a GDS with layout-less cells. `failed`: no usable layout.
GDS_COMPLETE = "complete"
GDS_INCOMPLETE = "incomplete"
GDS_FAILED = "failed"

_DESC_CELL_LIMIT = 3


@dataclass(frozen=True)
class GdsExport:
    """What a requested KLayout export delivered, returned by `OpenRoadPnr.export_layout`.

    `desc` is the one-line qualifier for summary rows; it is empty when the export delivered everything asked for.
    """

    mode: str
    status: str
    png_requested: bool = False
    gds_path: str | None = None
    png_path: str | None = None
    missing_cells: list[str] = dc_field(default_factory=list)
    allowed_empty_cells: list[str] = dc_field(default_factory=list)
    desc: str = ""
    # `seal-ring` and `metal-fill` -> `added` or `failed`, for each the run asked for.
    gds_steps: dict[str, str] = dc_field(default_factory=dict)

    @property
    def delivered(self) -> bool:
        """Return whether the export produced everything asked for, complete.

        A `strict` run that answers False publishes nothing and fails; a `preview` run keeps what it has.
        """
        return self.status == GDS_COMPLETE and (
            self.png_path is not None or not self.png_requested
        )

    def result_fields(self) -> dict:
        """Return the export as result-dict keys for the machine output."""
        return {
            "gds_path": self.gds_path,
            "png_path": self.png_path,
            "gds_mode": str(self.mode),
            "gds_status": self.status,
            "gds_missing_cells": list(self.missing_cells),
            "gds_missing_cell_count": len(self.missing_cells) or None,
            "gds_allowed_empty_cells": list(self.allowed_empty_cells),
            "gds_seal_ring": self.gds_steps.get("seal-ring"),
            "gds_metal_fill": self.gds_steps.get("metal-fill"),
        }


#: `seal-ring` and `metal-fill`, in the order they run on the streamed GDS.
GDS_STEPS = ("seal-ring", "metal-fill")
GDS_STEP_ADDED = "added"
GDS_STEP_FAILED = "failed"

_DEF_DIEAREA_RE = re.compile(r"^\s*DIEAREA\s+((?:\(\s*-?\d+\s+-?\d+\s*\)\s*)+);", re.M)
_DEF_UNITS_RE = re.compile(r"^\s*UNITS\s+DISTANCE\s+MICRONS\s+(\d+)\s*;", re.M)


def read_def_die_size(path: str) -> tuple[float, float] | None:
    """Return the width and height in microns of the DEF's `DIEAREA`, or None without one."""
    try:
        with open(path, "rb") as f:
            head = f.read(_DEF_HEADER_BYTES).decode("utf-8", "replace")
    except OSError:
        return None
    units = _DEF_UNITS_RE.search(head)
    area = _DEF_DIEAREA_RE.search(head)
    if units is None or area is None:
        return None
    values = [int(v) for v in re.findall(r"-?\d+", area.group(1))]
    xs, ys = values[0::2], values[1::2]
    scale = int(units.group(1))
    return (max(xs) - min(xs)) / scale, (max(ys) - min(ys)) / scale


def describe_missing_cells(cells: list[str]) -> str:
    """Return the missing-cell count with names, such as `2 cells (a, b)`."""
    shown = ", ".join(cells[:_DESC_CELL_LIMIT])
    if len(cells) > _DESC_CELL_LIMIT:
        shown += f", +{len(cells) - _DESC_CELL_LIMIT} more"
    return f"{len(cells)} cell{'s' if len(cells) != 1 else ''} ({shown})"


_DEF_DESIGN_RE = re.compile(r"^\s*DESIGN\s+(\S+)\s*;", re.MULTILINE)

_DEF_HEADER_BYTES = 64 * 1024


def read_def_design_name(path: str) -> str | None:
    """Return the design named by the DEF's `DESIGN <name> ;` header, or None.

    This is the staleness check for an export over a saved result. It deliberately does not compare mtimes, which a checkout or copy rewrites.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(_DEF_HEADER_BYTES)
    except OSError:
        return None
    match = _DEF_DESIGN_RE.search(head.decode("utf-8", "replace"))
    return match.group(1) if match else None


def count_drc_violations(path: str) -> int:
    """The violations a detailed-route DRC report lists, each a `violation type:` line and its detail lines; 0 without the report."""
    try:
        with open(path) as f:
            return sum(1 for line in f if line.startswith("violation type:"))
    except OSError:
        return 0


def _file_fingerprint(path: str | None) -> dict | None:
    """Return `{path, size, sha256}` for a file, or None without a path; an unreadable file gets a null size and digest."""
    if not path:
        return None
    digest = hashlib.sha256()
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return {"path": path, "size": None, "sha256": None}
    return {"path": path, "size": size, "sha256": digest.hexdigest()}


def _dedup_paths(paths) -> list[str]:
    """Return the paths in order with empties dropped and duplicates removed by resolved path.

    KLayout re-registers every master in a LEF passed twice.
    """
    out: list[str] = []
    seen: set[str] = set()
    for path in paths:
        if not path:
            continue
        key = os.path.normcase(os.path.realpath(path))
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


MIN_OPENROAD_VERSION = "25Q1"


def _parse_version_token(version: str) -> tuple[int, int] | None:
    """Return a comparable tuple from an OpenROAD version such as `26Q2-911-g...` or `v2.0`, or None for unknown formats such as `HEAD-HASH-NOTFOUND`."""
    m = re.match(r"^v?(\d+)(?:[.Qq](\d+))?", version.strip())
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2)) if m.group(2) else 0
    return (major, minor)


def _resolve_klayout_exe() -> str | None:
    return shutil.which("klayout")


def _tcl_microns(value: float) -> str:
    """Format a micron coordinate as a Tcl number, to the nanometre."""
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _tcl_exact(value: float) -> str:
    """Format a micron coordinate as a Tcl number at full precision, without an exponent, so OpenROAD rounds it once, to the DBU."""
    text = f"{Decimal(repr(float(value))):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _blockage_command(blockage: PnrBlockage) -> str:
    """The `create_blockage` command for one `floorplan.blockages` entry."""
    region = "{" + " ".join(_tcl_microns(v) for v in blockage.rect) + "}"
    command = f"create_blockage -region {region}"
    if blockage.type is BlockageType.SOFT:
        return f"{command} -soft"
    if blockage.type is BlockageType.PARTIAL:
        return f"{command} -max_density {blockage.max_density * 100:.6g}"
    return command


def _blockages_block(fp: PnrFloorplan) -> tuple[str, str]:
    """Return the Tcl for `floorplan.core-cutouts` and `floorplan.blockages`, and the check that no macro overlaps a hard one; each is "" when the floorplan sets neither.

    Blockages with `lifetime: global-placement` are left to `_global_placement_blocks`. The block runs right after the floorplan, so RTL-MP weighs every blockage it creates. The rows under hard blockages (`HARD_BLOCKAGES`) are cut, so the later tap insertion leaves them empty (rtl_buddy#773); soft and partial ones only thin standard cells. Hard blockages and cut-outs are labelled in `HARD_BLOCKAGE_LABELS`, and the returned check, run after macro placement, fails when a macro overlaps one. On an outline floorplan the check also fails when a macro reaches outside the core outline.
    """
    lines = []
    has_hard = False
    for index, cutout in enumerate(fp.core_cutouts):
        # A cut-out is a hard blockage that must overlap the core; OpenROAD's site
        # snapping may move the core edges a little inside the requested ones.
        has_hard = True
        region = "{" + " ".join(_tcl_microns(v) for v in cutout) + "}"
        lines.append(f"set blockage_box [[create_blockage -region {region}] getBBox]")
        lines.append(
            "set rb_core [[ord::get_db_block] getCoreArea]\n"
            "if {[$blockage_box xMin] >= [$rb_core xMax] || [$blockage_box yMin] >= [$rb_core yMax]"
            " || [$blockage_box xMax] <= [$rb_core xMin] || [$blockage_box yMax] <= [$rb_core yMin]} "
            f"{{ error {{floorplan.core-cutouts[{index}] {region} um does not overlap "
            "the core; a cut-out is carved out of the core} }"
        )
        lines.append(
            "lappend HARD_BLOCKAGES "
            "[list [$blockage_box xMin] [$blockage_box yMin] [$blockage_box xMax] [$blockage_box yMax]]"
        )
        lines.append(f"lappend HARD_BLOCKAGE_LABELS floorplan.core-cutouts[{index}]")
    flow_blockages = [
        (index, blockage)
        for index, blockage in enumerate(fp.blockages)
        if blockage.lifetime is BlockageLifetime.FLOW
    ]
    for index, blockage in flow_blockages:
        command = _blockage_command(blockage)
        if blockage.type is BlockageType.HARD:
            has_hard = True
            lines.append(f"set blockage_box [[{command}] getBBox]")
            lines.append(
                "lappend HARD_BLOCKAGES "
                "[list [$blockage_box xMin] [$blockage_box yMin] [$blockage_box xMax] [$blockage_box yMax]]"
            )
            lines.append(f"lappend HARD_BLOCKAGE_LABELS floorplan.blockages[{index}]")
        else:
            lines.append(command)
    blockages_block = ""
    keepout_check = ""
    if lines:
        header = [
            'puts ">>> Placement blockages"'
            if flow_blockages
            else 'puts ">>> Core cut-outs"'
        ]
        if has_hard:
            header.append("set HARD_BLOCKAGES {}")
            header.append("set HARD_BLOCKAGE_LABELS {}")
            package = files(_TEMPLATE_PACKAGE)
            procs = package.joinpath(_CUT_ROWS_FILE).read_text()
            keepouts = package.joinpath(_KEEPOUTS_FILE).read_text()
            lines += [
                procs.rstrip("\n"),
                keepouts.rstrip("\n"),
                'puts ">>>   cut [rb::rows::cut_under [ord::get_db_block] $HARD_BLOCKAGES]'
                ' row(s) under hard placement blockages"',
            ]
            keepout_check = (
                "  rb::keepouts::check $macros $HARD_BLOCKAGES "
                "$HARD_BLOCKAGE_LABELS $dbu_per_micron\n"
            )
        blockages_block = "\n" + "\n".join(header + lines) + "\n"
    if fp.is_polygon():
        keepout_check += (
            "  rb::outline::check_macros $macros $RB_CORE_OUTLINE $dbu_per_micron\n"
        )
    return blockages_block, keepout_check


def _keepout_recheck_block(keepout_check: str, hooks: dict) -> str:
    """Return the keep-out check again at the end of the floorplan, when a later hook may move a macro."""
    if not keepout_check or not any(
        hooks.get(point) for point in ("after-pdn", "after-pins", "stage-end")
    ):
        return ""
    return f"if {{[llength $macros] > 0}} {{\n{keepout_check}}}\n"


def _has_hard_blockages(fp: PnrFloorplan) -> bool:
    return bool(fp.core_cutouts) or any(
        b.type is BlockageType.HARD and b.lifetime is BlockageLifetime.FLOW
        for b in fp.blockages
    )


def _outline_tcl(outline) -> str:
    """An outline's vertices as one flat braced Tcl list in microns."""
    return "{" + " ".join(_tcl_microns(v) for point in outline for v in point) + "}"


def _initialize_floorplan_tcl(
    fp: PnrFloorplan, outline_masters=(), ring_extent: float | None = None
) -> str:
    """Return the `initialize_floorplan` command: explicit die and core areas, or utilization sizing.

    An outline die or core makes OpenROAD build a polygon floorplan, which needs both as vertex lists. The outline procedures follow it when a later floorplan check needs them: on an outline floorplan, which also records the core outline OpenROAD built (`RB_CORE_OUTLINE`) and, on an outline die, the die outline (`RB_DIE_OUTLINE`), both in DBU; and for macro directives and hard blockages, which compare macro footprints. `outline_masters` names the `blocks:` hardened on an outline die (`RB_OUTLINE_MASTERS`), the only macros whose footprint is not their bounding box. `ring_extent` is the µm a `pdn.ring` needs outside the core; on an outline floorplan the built core is checked against it.
    """
    procs = ""
    if fp.is_polygon() or fp.macros or _has_hard_blockages(fp):
        procs = "\n" + files(_TEMPLATE_PACKAGE).joinpath(_OUTLINE_FILE).read_text()
        if outline_masters:
            procs += f"set RB_OUTLINE_MASTERS {{{' '.join(sorted(outline_masters))}}}\n"
    if fp.is_polygon():
        die_outline = (
            "set RB_DIE_OUTLINE [rb::outline::die [ord::get_db_block]]\n"
            if fp.is_outline_die()
            else ""
        )
        ring_check = (
            "\nrb::outline::check_ring $RB_CORE_OUTLINE "
            "[rb::outline::die [ord::get_db_block]] "
            f"[expr {{round([ord::microns_to_dbu {_tcl_microns(ring_extent)}])}}] "
            "[ord::microns_to_dbu 1.0]"
            if ring_extent is not None
            else ""
        )
        return (
            "initialize_floorplan \\\n"
            "    -site      $SITE \\\n"
            f"    -die_area  {_outline_tcl(fp.die_outline())} \\\n"
            f"    -core_area {_outline_tcl(fp.core_outline())}"
            f"{procs}"
            f"{die_outline}"
            "set RB_CORE_OUTLINE [rb::outline::core [ord::get_db_block]]"
            f"{ring_check}"
        )
    if fp.die_area is not None and fp.core_area is not None:
        die = " ".join(_tcl_microns(v) for v in fp.die_area)
        core = " ".join(_tcl_microns(v) for v in fp.core_area)
        return (
            "initialize_floorplan \\\n"
            "    -site      $SITE \\\n"
            f"    -die_area  {{{die}}} \\\n"
            f"    -core_area {{{core}}}"
            f"{procs.rstrip(chr(10))}"
        )
    return (
        "initialize_floorplan \\\n"
        "    -site         $SITE \\\n"
        "    -utilization  $CORE_UTIL_PCT \\\n"
        "    -aspect_ratio $CORE_ASPECT \\\n"
        "    -core_space   $CORE_MARGIN"
        f"{procs.rstrip(chr(10))}"
    )


#: Utilization against the area of the core outline OpenROAD built, which the database keeps whatever happens to the rows; self-contained, since a staged report runs without rb's procedures.
_OUTLINE_AREA_REPORT = """
set rb_points [[[ord::get_db_block] getCoreAreaPolygon] getPoints]
set rb_twice 0.0
for {set rb_i 0} {$rb_i < [$rb_points size]} {incr rb_i} {
    set rb_a [$rb_points get $rb_i]
    set rb_b [$rb_points get [expr {($rb_i + 1) % [$rb_points size]}]]
    set rb_twice [expr {$rb_twice + double([$rb_a x]) * [$rb_b y] - double([$rb_b x]) * [$rb_a y]}]
}
if {$rb_twice != 0} {
    set rb_core_um2 [expr {abs($rb_twice) / 2 / pow([[ord::get_db_block] getDbUnitsPerMicron], 2)}]
    utl::report "rb: core outline area [format %.3f $rb_core_um2] um^2, utilization [format %.1f [expr {[rsz::design_area] * 1e12 / $rb_core_um2 * 100}]]%"
}"""


def _outline_area_tcl(fp: PnrFloorplan) -> str:
    """Return the Tcl reporting utilization against the core outline's area, or "" on a rectangular floorplan, where `report_design_area` is already right: it divides by the core's bounding box."""
    return _OUTLINE_AREA_REPORT if fp.is_polygon() else ""


def _pdn_grid_tcl(pdn) -> str:
    """Return the Tcl that defines a run's `pdn:` core grid, after its pdn-config is sourced without one."""
    ring = pdn.ring
    lines = [
        files(_TEMPLATE_PACKAGE).joinpath(_PDN_GRID_FILE).read_text().rstrip("\n"),
        "rb::pdn::source_base $PDN_CONFIG",
        "set rb_pdn_grid [rb::pdn::define_core_grid]",
    ]
    extend = " -extend_to_core_ring" if ring is not None else ""
    if ring is not None:
        lines.append(
            f"add_pdn_ring -grid $rb_pdn_grid -layers {_tcl_list(ring.layers)} "
            f"-widths {_tcl_microns(ring.width)} "
            f"-spacings {_tcl_microns(ring.spacing)} "
            f"-core_offsets {_tcl_microns(ring.offset)}"
        )
    for stripe in pdn.stripes:
        command = (
            f"add_pdn_stripe -grid $rb_pdn_grid -layer {{{stripe.layer}}} "
            f"-width {_tcl_microns(stripe.width)}"
        )
        if stripe.followpins:
            command += " -followpins"
        else:
            command += f" -pitch {_tcl_microns(stripe.pitch)}"
            if stripe.offset is not None:
                command += f" -offset {_tcl_microns(stripe.offset)}"
            if stripe.spacing is not None:
                command += f" -spacing {_tcl_microns(stripe.spacing)}"
        lines.append(command + extend)
    for lower, upper in pdn.connect:
        lines.append(f"add_pdn_connect -grid $rb_pdn_grid -layers {{{lower} {upper}}}")
    return "\n".join(lines) + "\n"


def _tcl_quoted_path(path: str) -> str:
    """A file path as a double-quoted Tcl word, with substitutions suppressed."""
    escaped = path.replace("\\", "\\\\")
    for char in ("$", "[", "]", '"'):
        escaped = escaped.replace(char, "\\" + char)
    return f'"{escaped}"'


def _tcl_path_word(path: str) -> str:
    """A file path as a Tcl word: bare when it needs no quoting, so ordinary paths render as before."""
    if any(c.isspace() or c in '$[]"\\{};' for c in path):
        return _tcl_quoted_path(path)
    return path


def _pad_ring_setup_problem(
    pnr_cfg, pdk, *, gds_steps_only: bool = False
) -> str | None:
    """Why the run's pad ring, seal ring or metal fill needs PDK keys the PDK lacks, or None.

    `gds_steps_only` checks only the seal ring and metal fill, which are all a stream-out of a saved run needs.
    """
    wanted = [
        (
            not gds_steps_only and pnr_cfg.get_pad_ring() is not None,
            "floorplan.pad-ring",
            "pad-ring",
        ),
        (pnr_cfg.get_seal_ring(), "seal-ring", "seal-ring"),
        (pnr_cfg.get_metal_fill(), "metal-fill", "metal-fill"),
    ]
    getters = {
        "pad-ring": pdk.get_pad_ring,
        "seal-ring": pdk.get_seal_ring,
        "metal-fill": pdk.get_metal_fill,
    }
    for on, run_key, pdk_key in wanted:
        if on and getters[pdk_key]() is None:
            return (
                f"{run_key} needs the PDK's {pdk_key} entry; PDK "
                f"'{pdk.get_name()}' has none"
            )
    return None


def _tcl_list(items) -> str:
    """A braced Tcl list of names `config.pnr` has already checked for Tcl-unsafe characters."""
    return "{" + " ".join(items) + "}"


def _tcl_name(name: str) -> str:
    """One name `config.pnr` has already checked for Tcl-unsafe characters, braced so `[` stays literal."""
    return "{" + name + "}"


def _floorplan_pins_block(fp: PnrFloorplan) -> str:
    """Return the `floorplan.pins` and pins-file Tcl run just before `place_pins`, or "" without entries or `pins-complete`.

    Exact pins go first, inline entries before the file's, so a side constraint that also matches one leaves it where it is: `place_pins` keeps a FIRM pin. Under `pins-complete` the block records which entries cover each port and ends with the coverage check.
    """
    if not fp.pins and not fp.pins_complete:
        return ""
    lines = [
        'puts ">>> Pin constraints (floorplan.pins)"',
        files(_TEMPLATE_PACKAGE).joinpath(_PINS_FILE).read_text().rstrip("\n"),
    ]
    if fp.pins_complete:
        lines.append("set rb::pins::track 1")
    if any(pin.location is not None for pin in fp.pins):
        lines.append(
            f'puts "{pnr_placement_check.DBU_TAG} '
            '[[ord::get_db_block] getDbUnitsPerMicron]"'
        )
    snap = "" if fp.pin_snap else " 0"
    ordered = sorted(enumerate(fp.pins), key=lambda item: item[1].location is None)
    for index, pin in ordered:
        where = f"{{{pin.label or f'floorplan.pins[{index}]'}}}"
        number = _tcl_exact if pin.exact else _tcl_microns
        if pin.location is not None:
            x, y = (number(v) for v in pin.location)
            size = (
                _tcl_list(number(v) for v in pin.size) if pin.size is not None else "{}"
            )
            lines.append(
                f"rb::pins::place {where} {{{pin.names[0]}}} {x} {y} "
                f"{{{pin.layer or ''}}} {size}{snap}"
            )
            continue
        region = ""
        if pin.side is not None:
            start = number(pin.start) if pin.start is not None else "*"
            end = number(pin.end) if pin.end is not None else "*"
            interval = "*" if start == end == "*" else f"{start}-{end}"
            region = f"{pin.side.value}:{interval}"
        lines.append(
            f"rb::pins::constrain {where} {_tcl_list(pin.names)} {{{region}}} "
            f"{int(pin.group)} {int(pin.order)}"
        )
    if fp.pins_complete:
        lines.append("rb::pins::check_complete")
    return "\n".join(lines) + "\n"


_PLACE_PINS = "place_pins -hor_layers $PIN_LAYER_H -ver_layers $PIN_LAYER_V"


def _place_pins_block(fp: PnrFloorplan) -> str:
    """Return the `place_pins` command, guarded by a run-time check when the run has an exact pin entry.

    The guard skips `place_pins` when every signal port already has a fixed pin at that point, so pins a hook placed count too. Without an exact pin entry the command is bare and the script is unchanged.
    """
    if not any(pin.location is not None for pin in fp.pins):
        return _PLACE_PINS
    helper = files(_TEMPLATE_PACKAGE).joinpath(_PLACE_PINS_FILE).read_text()
    return (
        helper.rstrip("\n") + "\nif {[rb::pins::all_placed]} {\n"
        '    puts ">>>   floorplan.pins: every signal port has a placed pin; skipping place_pins"\n'
        "} else {\n"
        f"    {_PLACE_PINS}\n"
        "}"
    )


def _pad_ring_sites_block(pdk) -> str:
    """Return the PDK's `pad-ring.fake-sites` as `make_fake_io_site` commands, which must follow the technology LEF and precede the pad LEFs that name the sites; "" without any."""
    ring = pdk.get_pad_ring()
    if ring is None or not ring.fake_sites:
        return ""
    return "".join(
        f"make_fake_io_site -name {_tcl_name(name)} -width {_tcl_exact(width)} "
        f"-height {_tcl_exact(height)}\n"
        for name, width, height in ring.fake_sites
    )


def _pad_ring_sides_tcl(fp: PnrFloorplan) -> str:
    sides = " ".join(
        f"{side} {_tcl_list(fp.pad_ring.side(side))}" for side in PAD_RING_SIDES
    )
    return f"[dict create {sides}]"


def _pad_ring_block(fp: PnrFloorplan, pdk) -> str:
    """Return the Tcl that places the pad ring after the floorplan, or "" without `floorplan.pad-ring`."""
    if fp.pad_ring is None:
        return ""
    ring = pdk.get_pad_ring()
    step = "{}" if ring.spacing_step is None else _tcl_exact(ring.spacing_step)
    config = (
        f"[dict create io_site {_tcl_name(ring.io_site)} "
        f"corner_site {_tcl_name(ring.corner_site)} "
        f"corner {_tcl_name(ring.corner)} fill {_tcl_list(ring.fill_cells)} "
        f"edge {_tcl_exact(ring.edge_spacing)} step {step}]"
    )
    helper = files(_TEMPLATE_PACKAGE).joinpath(_PAD_RING_FILE).read_text()
    return (
        f'puts ">>> Pad ring (floorplan.pad-ring)"\n{helper.rstrip()}\n'
        f"rb::pad_ring::place {_pad_ring_sides_tcl(fp)} {config}\n"
    )


def _pad_ring_terminals_block(fp: PnrFloorplan, pdk) -> str:
    """Return the Tcl that makes each pad's bond pin its net's port terminal, in place of `place_pins`.

    It runs after the power grid's rules are read and before `pdngen`, or where `place_pins` would without a grid. The global connections are applied first, so a pad's supply pins are on their nets before the ring is connected by abutment and the supply pads get terminals.
    """
    terminals = " ".join(
        f"{_tcl_name(master)} {_tcl_name(pin)}"
        for master, pin in pdk.get_pad_ring().bond_terminals
    )
    return (
        'puts ">>> Pad ring bond terminals"\n'
        "rb::global_connect\n"
        f"rb::pad_ring::terminals {_pad_ring_sides_tcl(fp)} "
        f"[dict create {terminals}]"
    )


def _macro_directives_block(fp: PnrFloorplan) -> str:
    """Return the `floorplan.macros` and macros-file Tcl that opens the macro branch, or "" without directives.

    Inline entries come first. It leaves the macros still to place in `rb_movable_macros`; located ones are LOCKED, so RTL-MP places around them.
    """
    if not fp.macros:
        return ""
    lines = [
        '  puts ">>> Macro directives (floorplan.macros)"',
        files(_TEMPLATE_PACKAGE).joinpath(_MACROS_FILE).read_text().rstrip("\n"),
        "  set MACRO_DIRECTIVES {}",
    ]
    for index, macro in enumerate(fp.macros):
        number = _tcl_exact if macro.exact else _tcl_microns
        fields = [
            f"{{{macro.label or f'floorplan.macros[{index}]'}}}",
            f"{{{macro.instance}}}",
            _tcl_list(number(v) for v in macro.location)
            if macro.location is not None
            else "{}",
            macro.orientation or "{}",
            _tcl_list(number(v) for v in macro.halo)
            if macro.halo is not None
            else "{}",
        ]
        lines.append(f"  lappend MACRO_DIRECTIVES [list {' '.join(fields)}]")
    snap = "" if fp.macro_snap else " 0"
    lines.append(
        "  set rb_movable_macros [rb::macros::apply $block $macros $MACRO_DIRECTIVES "
        f"$site_grid_dbu $dbu_per_micron{snap}]"
    )
    return "\n".join(lines) + "\n"


def _no_macros_block(fp: PnrFloorplan) -> str:
    """Return the `else` of the macro branch that fails the run when entries locate macros but the netlist has none, or "" when no entry has a location.

    It names up to three located entries.
    """
    located = [
        f"{macro.label or f'floorplan.macros[{index}]'} ({macro.instance})"
        for index, macro in enumerate(fp.macros)
        if macro.location is not None
    ]
    if not located:
        return ""
    more = f", +{len(located) - 3} more" if len(located) > 3 else ""
    entries = "1 entry gives" if len(located) == 1 else f"{len(located)} entries give"
    message = (
        f"floorplan.macros: the netlist has no hard macros, but {entries} a macro "
        f"location: {', '.join(located[:3])}{more}"
    )
    return f" else {{\n  error {{{message}}}\n}}"


_RTL_MP_REPORT = """\
  foreach inst {placed} {{
    lassign [$inst getLocation] x y
    puts ">>>   placed [$inst getName] at ($x, $y) DBU [$inst getOrient] (rtl-mp)"
  }}
"""
# RTL-MP with a minimum channel needs `-min_channel_size`, which older OpenROAD lacks. A `rtl_macro_placer` that is not a Tcl proc cannot be probed, so the option is assumed.
_RTL_MP_CHANNEL_PROBE = """\
  if {[catch {info body rtl_macro_placer} rb_mp_body]} {
    set rb_mp_body -min_channel_size
  }
  if {[string first -min_channel_size $rb_mp_body] < 0} {
    error {placement.macro-channel needs rtl_macro_placer -min_channel_size (OpenROAD 26Q4 or newer)}
  }
"""


def _rtl_mp_tcl(platform) -> str:
    """Return the `rtl_macro_placer` call with the arguments ORFS passes: `-target_util` from the placement density, and `-min_channel_size` and `-pin_aware_channels` only with `placement.macro-channel`."""
    call = (
        "  rtl_macro_placer -report_directory $OUT_DIR/rtlmp"
        f" -target_util {platform.get_placement_density():g}"
    )
    channel = platform.get_placement_macro_channel()
    if channel is None:
        return f"  file mkdir $OUT_DIR/rtlmp\n{call}\n"
    call += f" \\\n      -min_channel_size {_tcl_list(f'{v:g}' for v in channel)}"
    if platform.get_placement_macro_pin_aware_channels():
        call += " -pin_aware_channels"
    return f"  file mkdir $OUT_DIR/rtlmp\n{_RTL_MP_CHANNEL_PROBE}{call}\n"


def _macro_place_block(fp: PnrFloorplan, platform) -> str:
    """Return the RTL-MP Tcl for the flow's macro branch.

    With `floorplan.macros`, RTL-MP places around the located macros, reports only the macros it placed, and is skipped when every macro is located.
    """
    block = _rtl_mp_tcl(platform)
    if not fp.macros:
        return block + _RTL_MP_REPORT.format(placed="$macros")
    block += _RTL_MP_REPORT.format(placed="$rb_movable_macros")
    body = "".join(f"  {line}\n" if line else "\n" for line in block.splitlines())
    return f"  if {{[llength $rb_movable_macros] > 0}} {{\n{body}  }}\n"


@dataclass(frozen=True)
class GlobalPlacementBlocks:
    """The Tcl around `global_placement`: `create` before it, `destroy` right after it, and `dpl_options` after every `detailed_placement`.

    All are empty when the run has no global-placement-only blockage and no macro can end up rotated, so the template renders byte-identically. `session` sets `dpl_options`' variable again in a staged session after the place stage.
    """

    create: str = ""
    destroy: str = ""
    dpl_options: str = ""
    session: str = ""


#: Run hook points before global placement, where a hook may turn a macro.
_HOOKS_BEFORE_GLOBAL_PLACEMENT = (
    "session",
    "after-floorplan",
    "macro-placement",
    "after-pdn",
    "after-pins",
    "stage-end",
)


def _may_rotate(fp: PnrFloorplan, hooks: dict) -> bool:
    """Whether a macro may be turned by 90 degrees before global placement: by a `floorplan.macros` or macros-file entry, or by a run hook; RTL-MP only flips macros."""
    return any(macro.orientation in ROTATED_ORIENTATIONS for macro in fp.macros) or any(
        point in hooks for point in _HOOKS_BEFORE_GLOBAL_PLACEMENT
    )


def _global_placement_blocks(
    fp: PnrFloorplan, footprint: str, hooks: dict, *, checkpoints: bool
) -> GlobalPlacementBlocks:
    """Return the Tcl for `lifetime: global-placement` blockages and `placement.rotated-macro-footprint`.

    The blockages are created immediately before `global_placement` and destroyed immediately after by the handles the flow created, so no checkpoint, row cut or RTL-MP run sees them. With checkpoints, the floorplan checkpoint is written before they exist. `footprint` acts only when a macro is rotated at run time: `block` adds a hard blockage over each rotated macro's unrotated footprint (see `rotated_macros.tcl`), `diamond-legalizer` passes `-use_diamond_legalizer` to every `detailed_placement`.
    """
    blockages = fp.global_placement_blockages()
    rotated = _may_rotate(fp, hooks) and footprint != RotatedMacroFootprint.NONE
    block_rotated = rotated and footprint == RotatedMacroFootprint.BLOCK
    diamond = rotated and footprint == RotatedMacroFootprint.DIAMOND_LEGALIZER
    if not blockages and not rotated:
        return GlobalPlacementBlocks()
    lines = []
    if checkpoints and (blockages or block_rotated):
        lines.append("rb::ckpt::checkpoint_for global_placement enter")
    rotated_lines = [
        files(_TEMPLATE_PACKAGE)
        .joinpath(_ROTATED_MACROS_FILE)
        .read_text()
        .rstrip("\n"),
        "set rb_rotated_macros [rb::rotated::macros $macros]",
    ]
    if rotated:
        lines += rotated_lines
    destroy = ""
    if blockages or block_rotated:
        lines.append("set RB_GP_BLOCKAGES {}")
        if blockages:
            lines.append('puts ">>> Global-placement-only blockages"')
        for blockage in blockages:
            lines.append(f"lappend RB_GP_BLOCKAGES [{_blockage_command(blockage)}]")
        if block_rotated:
            lines.append(
                "lappend RB_GP_BLOCKAGES "
                "{*}[rb::rotated::block_footprints $block $rb_rotated_macros $site_grid_dbu]"
            )
        destroy = (
            "foreach rb_blockage $RB_GP_BLOCKAGES { odb::dbBlockage_destroy $rb_blockage }\n"
            "if {[llength $RB_GP_BLOCKAGES] > 0} {\n"
            '  puts ">>>   removed [llength $RB_GP_BLOCKAGES] global-placement-only '
            'blockage(s)"\n'
            "}\n"
        )
    dpl_options = ""
    session = ""
    if diamond:
        options = [
            "set RB_DPL_OPTIONS {}",
            "if {[llength $rb_rotated_macros] > 0} {",
            "  set RB_DPL_OPTIONS -use_diamond_legalizer",
            '  puts ">>>   [llength $rb_rotated_macros] rotated macro(s): '
            'detailed_placement -use_diamond_legalizer"',
            "}",
        ]
        lines += options
        dpl_options = " {*}$RB_DPL_OPTIONS"
        session = "\n".join(rotated_lines + options) + "\n"
    return GlobalPlacementBlocks(
        create="\n".join(lines) + "\n",
        destroy=destroy,
        dpl_options=dpl_options,
        session=session,
    )


def _stage_dpl_options(footprint: str, legalizer: dict[str, str]) -> dict[str, str]:
    """The options of each stage's `detailed_placement` calls, by stage in `LEGALIZER_STAGES`: `-use_diamond_legalizer` where `placement.legalizer` chooses diamond, else `footprint` (`GlobalPlacementBlocks.dpl_options`), which `rotated-macro-footprint: diamond-legalizer` sets to diamond when a macro turned. Negotiation is OpenROAD's default and passes nothing."""
    return {
        stage: " -use_diamond_legalizer"
        if legalizer.get(stage) == Legalizer.DIAMOND
        else footprint
        for stage in LEGALIZER_STAGES
    }


#: Printed by a run that `--stop-after` ended, after its stage report; with the requested stage it tells a stopped run from one that ended early by accident.
STOPPED_MARKER = ">>> STOPPED after "
_STAGE_DONE_MARKER = pnr_stages.STAGE_DONE_MARKER
_FLOW_DONE_MARKER = pnr_stages.FLOW_DONE_MARKER
#: `fail_stage` of a run whose OpenROAD session exited 0 before the end marker its flow prints.
INCOMPLETE_FAIL_STAGE = "incomplete"
#: `fail_stage` of a run that did not write a stage checkpoint it had to write.
CHECKPOINT_FAIL_STAGE = "checkpoint"
#: `fail_stage` of a run whose output rb rewrites after OpenROAD could not be read or written.
OUTPUTS_FAIL_STAGE = "outputs"
#: Heads a stopped run's stage report, which its result is parsed from.
_STAGE_REPORT_MARKER = ">>> Stage report "
#: Heads the timing of a post-route repair round's database, which rb compares with the best round's.
_ROUND_TIMING_MARKER = ">>> Post-route repair timing, round "
#: Ends each post-route repair session, followed by `<round> extraction` or `<round> repair`.
_ROUND_DONE_MARKER = ">>> End of post-route repair round "
#: Begins each post-route repair session's part of `pnr.log`, followed by its label.
_SESSION_BEGIN_MARKER = ">>> rb: begin "
#: Follows a post-route repair session the stage set aside, followed by its label and why; its `[ERROR` lines do not fail the run.
_SESSION_SET_ASIDE_MARKER = ">>> rb: set aside "
#: Precedes each hook file's part of the log (`rb::hook::run` in `hooks.tcl`), followed by its point and path.
_HOOK_BEGIN_MARKER = ">>> rb: hook begin "
#: Follows each hook file's part of the log, followed by its point and `ok` when the hook returned, else `error`.
_HOOK_END_MARKER = ">>> rb: hook end "
#: What `_HOOK_BEGIN_MARKER` and `_HOOK_END_MARKER` start with.
_HOOK_MARKER = ">>> rb: hook "
#: What to change when an `eco` post-route repair round's repair failed RSZ-0074.
_ECO_HINT = (
    "the eco round's repair could not use the routes rebuilt from the "
    "routed database: set post-route-repair.reroute: full"
)
#: The flow's detailed route, which each post-route repair round runs again.
_DETAILED_ROUTE_CMD = (
    "detailed_route \\\n"
    "    -output_drc  $OUT_DIR/route.drc.rpt \\\n"
    "    -output_maze $OUT_DIR/route.maze.log \\\n"
    "    -verbose {{ detailed_route_verbose }}\n"
)

#: The parasitics a stopped run's stage report times on, the ones the stage's end is timed on (`pnr_checkpoints.STAGE_TIMING`): none before placement, the placement estimate until global routing, then the global-route estimate. After post-route repair the report session extracts them instead (see `_post_route_report_script`).
_STAGE_PARASITICS = {
    **{
        stage: f"{command}\n" if command else ""
        for stage, (_source, command) in pnr_checkpoints.STAGE_TIMING.items()
    },
    "post_route_repair": "",
}


def _stage_report_tcl(stage: str, corner_reports: str, area_report: str = "") -> str:
    """Return the report a `--stop-after` run prints after its last checkpoint, ending the flow.

    Area, setup and hold worst slack and TNS (per corner on a multi-corner platform), on `stage`'s parasitics. The global-route overflow is in the router's own table above it.
    """
    return (
        f'puts "{_STAGE_REPORT_MARKER}{stage}"\n'
        f"{_STAGE_PARASITICS[stage]}"
        f"report_design_area{area_report}\n"
        "report_worst_slack -max\n"
        "report_worst_slack -min\n"
        "report_tns\n"
        f"report_tns -min{corner_reports}\n"
        f'puts "{STOPPED_MARKER}{stage}"\n'
        "exit 0\n"
    )


def _checkpoint_name(stage: str) -> str:
    return f"{pnr_checkpoints.STAGE_INDEX[stage]}_{stage}"


_LOGGED_STEP_RE = re.compile(r"^>>> (?! )(?!rb[: ])(.+)$", re.MULTILINE)


def _last_logged_step(log_text: str) -> str | None:
    """The last step the flow announced in `log_text`, from its last `>>> ` line; indented detail lines and rb's own notices do not count."""
    steps = _LOGGED_STEP_RE.findall(log_text)
    return steps[-1].strip() if steps else None


def _flow_done(log_text: str) -> bool:
    """Whether `log_text` ends its flow: `>>> DONE` is a line of it and the last step it announces."""
    if _FLOW_DONE_MARKER not in log_text.splitlines():
        return False
    return _last_logged_step(log_text) == _FLOW_DONE_MARKER.removeprefix(">>> ")


def _session_events(run_dir: str | None, since: int | None = None) -> list[dict]:
    """The progress events in `run_dir` of the session that ran last: those from index `since`, else those after the last `stage_begin`, or all of them without one."""
    if run_dir is None:
        return []
    events = pnr_checkpoints.read_progress(run_dir)
    if since is not None:
        return events[since:]
    begins = [i for i, e in enumerate(events) if e.get("event") == "stage_begin"]
    return events[begins[-1] :] if begins else events


def _round_hook_failed(run_dir: str, since: int) -> bool:
    """Whether a `stage-end` or `after-timing-repair` hook failed in the session whose progress events start at index `since` of `run_dir`'s."""
    return any(
        e.get("event") == "hook_end"
        and e.get("point") in ("stage-end", "after-timing-repair")
        and e.get("status") == "error"
        for e in _session_events(run_dir, since)
    )


def _incomplete_desc(
    run_dir: str | None,
    until: str,
    marker: str,
    session_log: str,
    since: int | None = None,
) -> str:
    """Return the failure description of a session that exited 0 without printing `marker`.

    `until` names where the session was to end. The last step comes from the session's log, which every run has, and, with checkpoints in `run_dir`, the last command from its progress events (`_session_events`).
    """
    step = _last_logged_step(session_log)
    reached = f"the last step in the log is '{step}'" if step else "no step is logged"
    missing = (
        f"'{marker}' is not in the log"
        if marker not in session_log.splitlines()
        else f"'{marker}' is not the last step in the log"
    )
    command = pnr_checkpoints.last_step(_session_events(run_dir, since))
    if command:
        reached += f" (last command: {command['step']}, {command['status']})"
    return (
        f"the flow did not finish: OpenROAD exited with code 0 before {until} "
        f"({missing}); {reached}"
    )


def _read_checkpoint_tcl(
    stage: str, where: str = "RB_PRED_DIR", name: str | None = None
) -> str:
    """Return the prelude lines that open `stage`'s checkpoint, or the checkpoint files named `name`, from the directory in `$<where>`: its database, its SDC and the flow globals saved with it."""
    name = name or _checkpoint_name(stage)
    return (
        f'puts ">>> Reading checkpoint {name}"\n'
        f"read_db [file join ${where} {name}.odb]\n"
        f"read_sdc [file join ${where} {name}.sdc]\n"
        f"source [file join ${where} {name}.state.tcl]\n"
    )


def _read_global_route_tcl(stage: str) -> str:
    """Return the prelude lines that restore `stage`'s global route for `estimate_parasitics -global_routing`: its segments.

    The detailed router reads the guides the database keeps; `read_guides` would rewrite them without their via layers, and the route would differ from a one-session run's. With a grid origin the stage itself then rebuilds them, as a one-session run does (`_grid_origin_guides_tcl`).
    """
    name = _checkpoint_name(stage)
    return (
        f'puts ">>> Reading global route {name}"\n'
        f"read_global_route_segments [file join $RB_PRED_DIR {name}.segments]\n"
    )


#: How long the SDC mode probe may take (`OpenRoadPnr._probe_sta_modes`).
_MODES_PROBE_TIMEOUT_S = 15

#: Every clock propagates after CTS; in each corner's mode on a platform with one.
_PROPAGATED_CLOCKS = "set_propagated_clock [all_clocks]"


def _mode_checkpoint_sdc_tcl(corners: list[str]) -> str:
    """Tcl defining `rb::ckpt::write_sdc`, which `write_checkpoint` (checkpoints.tcl) calls in place of OpenSTA's `write_sdc` when each corner has an SDC mode.

    Given `<name>.sdc`, it writes each corner's mode alone to `<name>.<corner>.sdc`, a plain SDC, and every mode into `<name>.sdc`, each after its `set_mode` and the primary's last, so the next session's `read_sdc` of that file restores every mode and leaves the primary current. It returns to the mode it was called in.
    """
    primary = corners[0]
    return (
        "namespace eval rb::ckpt {}\n"
        "proc rb::ckpt::write_sdc {args} {\n"
        "  set path [lindex $args end]\n"
        "  set root [file rootname $path]\n"
        "  set was [sta::cmd_mode_name]\n"
        "  set out [open $path w]\n"
        "  try {\n"
        f"    foreach mode {{{' '.join(corners)}}} {{\n"
        "      set_mode $mode\n"
        "      ::write_sdc {*}[lrange $args 0 end-1] $root.$mode.sdc\n"
        "      set in [open $root.$mode.sdc]\n"
        '      puts $out "set_mode $mode"\n'
        '      puts $out [string trimright [read $in] "\\n"]\n'
        "      close $in\n"
        "    }\n"
        f'    puts $out "set_mode {primary}"\n'
        "  } finally {\n"
        "    close $out\n"
        "    set_mode $was\n"
        "  }\n"
        "}"
    )


#: OpenROAD 26Q4 crashes in `sta::max_fanout_violation_count`, which the final reports call, until a fanout check has run in the session; a one-session run's repairs have run one.
_FANOUT_CHECK_TCL = "catch {sta::max_fanout_min_slack}\n"


def _threads_block(plan: ThreadPlan) -> str:
    """The flow's thread-count block for `plan`, or "" when it sets none."""
    tcl = plan.tcl()
    return f'\nputs ">>> Threads"\n{tcl}\n' if tcl else ""


def _maxrss_kb(maxrss: int) -> int:
    """`ru_maxrss` in kB; macOS reports bytes."""
    return maxrss // 1024 if sys.platform == "darwin" else maxrss


def _run_session(cmd: list[str], *, stdout, env, cwd: str) -> tuple[int, str, dict]:
    """Run one OpenROAD session in `cwd` and return its exit code, stderr and the resources it used: wall time, CPU time (user + system) and peak RSS of the process.

    The session is a managed process, so terminating rb terminates it.
    """
    begin = time.monotonic()
    result = run_managed_process(
        cmd,
        stdout=stdout,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
        env=env,
        rusage=True,
    )
    usage = result.rusage
    return (
        result.returncode,
        result.stderr or "",
        {
            "wall_s": round(time.monotonic() - begin, 3),
            "cpu_s": round(usage.ru_utime + usage.ru_stime, 2) if usage else None,
            "peak_rss_kb": _maxrss_kb(usage.ru_maxrss) if usage else None,
            "measured_by": "process",
        },
    )


def _worst_slack(log_text: str, kind: str) -> float | None:
    """The `report_worst_slack -max` (`kind="max"`) or `-min` value in `log_text`, in the Liberty time unit."""
    m = re.search(rf"^worst slack {kind}\s+([-\d.]+)", log_text, re.MULTILINE)
    return float(m.group(1)) if m else None


def _unconstrained(log_text: str, kind: str) -> bool:
    """Whether `report_worst_slack -max` (`kind="max"`) or `-min` in `log_text` is INF: no path of that kind is constrained."""
    return bool(re.search(rf"^worst slack {kind}\s+INF\s*$", log_text, re.MULTILINE))


def _total_negative_slack(log_text: str, kind: str = "max") -> float | None:
    """Parse `report_tns` (`kind="max"`, setup) or `report_tns -min` (`"min"`, hold).

    A setup line may omit `max`; a hold line must say `min`.
    """
    qualifier = r"(?:max\s+)?" if kind == "max" else r"min\s+"
    m = re.search(rf"^tns\s+{qualifier}([-\d.]+)", log_text, re.MULTILINE)
    return float(m.group(1)) if m else None


def _post_route_file(suffix: str) -> str:
    """A file of the post-route repair stage in the checkpoint run directory, `06_post_route_repair<suffix>`."""
    return f"{_checkpoint_name(POST_ROUTE_REPAIR_STAGE)}{suffix}"


#: What the post-route repair stage reads from the checkpoint run directory besides its scripts (see `run_post_route_repair`).
POST_ROUTE_PLAN = _post_route_file(".plan.json")
#: The checkpoint files and SPEF of the round the electrical round repairs, linked there before it runs.
POST_ROUTE_ELECTRICAL_SOURCE = _post_route_file(".best")


def stage_scripts(run_dir: str, stage: str) -> list[str]:
    """The script files of `stage` in the staged run in `run_dir`: `NN_<stage>.tcl` and, for post-route repair, which runs other sessions and keeps that file as their record, every session in its plan."""
    files = [f"{_checkpoint_name(stage)}.tcl"]
    if stage == POST_ROUTE_REPAIR_STAGE:
        plan = json.loads(Path(run_dir, POST_ROUTE_PLAN).read_text())
        files.append(plan["extract"])
        for entry in plan["rounds"]:
            files += [entry["repair"], entry["extract"]]
        if plan.get("electrical"):
            files += [plan["electrical"]["repair"], plan["electrical"]["extract"]]
        if plan.get("report"):
            files.append(plan["report"])
    return [os.path.join(run_dir, name) for name in files]


@dataclass
class PostRouteOutcome:
    """How the post-route repair stage's sessions ended: the last session's exit code and stderr, why the stage failed if a session exited 0 without ending its step, the resources of all its sessions, and its log."""

    returncode: int
    stderr: str
    problem: str | None
    resources: dict
    log: bytes


def _round_timing(text: str, round_: int, plan: dict) -> dict:
    """Round `round_`'s worst slack and TNS, setup and hold, in ps, with each corner's on a multi-corner platform; a value the log lacks is None. `unconstrained` names each side whose worst slack is INF.

    When the round's extraction counted them (`_round_electrical_tcl`), the max-slew and max-capacitance violator counts over every corner join it, and each corner's join that corner's; a count the log lacks is left out.
    """
    text = text[text.rfind(f"{_ROUND_TIMING_MARKER}{round_}") :]
    ps = plan["ps_per_unit"]

    def _ps(value):
        return value * ps if value is not None else None

    timing = {
        "wns_setup_ps": _ps(_worst_slack(text, "max")),
        "wns_hold_ps": _ps(_worst_slack(text, "min")),
        "tns_ps": _ps(_total_negative_slack(text)),
        "tns_hold_ps": _ps(_total_negative_slack(text, "min")),
        "unconstrained": [
            side
            for side, kind in (("setup", "max"), ("hold", "min"))
            if _unconstrained(text, kind)
        ],
    }
    if plan["corners"]:
        timing["corners"] = openroad_corners.parse_corner_timing(
            text, plan["corners"], ps
        )
    for m in _ELECTRICAL_RE.finditer(text):
        if m.group(1) in ("slew", "capacitance"):
            timing[_ELECTRICAL_FIELDS[m.group(1)][0]] = int(m.group(2))
    for m in _ELECTRICAL_CORNER_RE.finditer(text):
        corner, check, count = m.groups()
        if corner in timing.get("corners", {}):
            timing["corners"][corner][_ELECTRICAL_FIELDS[check][0]] = int(count)
    return timing


def _timing_met(timing: dict, sides) -> bool | None:
    """Whether the worst slack of each of `sides` (`setup`, `hold`: the ones the rounds repair) is non-negative on every corner (the worst over corners is reported); None when one is missing.

    An unconstrained side is met. With no side (a repair-design-only block) timing never stops the round.
    """
    if not sides:
        return False
    slacks = [
        timing[f"wns_{side}_ps"]
        for side in sides
        if side not in timing["unconstrained"]
    ]
    if any(slack is None for slack in slacks):
        return None
    return all(slack >= 0 for slack in slacks)


def _side_over_corners(
    side: str,
    corners,
    per_corner: dict | None,
    inf: dict,
    overall: float | None,
    unconstrained: bool,
) -> dict:
    """`side`'s (`setup` or `hold`) worst slack over `corners`, in ps, as `{"wns_ps", "worst_corner", "unconstrained"}`.

    `per_corner` is each corner's timing (`openroad_corners.parse_corner_timing`), None on a single-corner platform, where the one corner's is `overall`; `inf` names each corner's sides printed as INF (`openroad_corners.parse_corner_unconstrained`); `unconstrained` says the design's worst slack of that side is INF. A side INF at every one of `corners` is unconstrained. `wns_ps` is None when the side is unconstrained or a corner's value is missing. A slack of `-0.0`, which the two-digit final reports print for a slack in (-5 ps, 0), is below `0.0`.
    """
    if unconstrained:
        return {"wns_ps": None, "worst_corner": None, "unconstrained": True}
    if per_corner is None:
        return {
            "wns_ps": overall,
            "worst_corner": corners[0] if overall is not None else None,
            "unconstrained": False,
        }
    key = f"wns_{side}_ps"
    values = {c: per_corner[c][key] for c in corners if key in per_corner.get(c, {})}
    if any(c not in values and side not in inf.get(c, ()) for c in corners):
        return {"wns_ps": None, "worst_corner": None, "unconstrained": False}
    if not values:
        return {"wns_ps": None, "worst_corner": None, "unconstrained": True}
    worst = min(values, key=lambda c: (values[c], math.copysign(1.0, values[c])))
    return {"wns_ps": values[worst], "worst_corner": worst, "unconstrained": False}


def _judged_timing(timing: dict, text: str, judged: dict) -> dict:
    """A round's `timing` with each side's worst slack taken over the corners `judged` names for it (`signoff:`), and `unconstrained` to match. The other fields are the round's own."""
    view = dict(timing)
    inf = openroad_corners.parse_corner_unconstrained(
        text, list(timing.get("corners", {}))
    )
    unconstrained = []
    for side, corners in judged.items():
        entry = _side_over_corners(
            side,
            corners,
            timing.get("corners", {}),
            inf,
            None,
            side in timing["unconstrained"],
        )
        view[f"wns_{side}_ps"] = entry["wns_ps"]
        if entry["unconstrained"]:
            unconstrained.append(side)
        per_corner = timing.get("corners")
        if per_corner:
            key = _TNS_KEYS[side]
            values = [per_corner.get(c, {}).get(key) for c in corners]
            view[key] = None if None in values else min(values, default=None)
    view["unconstrained"] = unconstrained
    return view


#: Each side's total negative slack in a round's timing.
_TNS_KEYS = {"setup": "tns_ps", "hold": "tns_hold_ps"}


def _tns_over_sides(timing: dict, sides) -> float | None:
    """`timing`'s total negative slack summed over the repaired `sides`, in ps (0 or below), with an unconstrained side at 0; None when a side's is missing. With judged corners (`_judged_timing`) a side's is that of its worst judged corner."""
    total = 0.0
    for side in sides:
        if side in timing["unconstrained"]:
            continue
        tns = timing.get(_TNS_KEYS[side])
        if tns is None:
            return None
        total += min(tns, 0.0)
    return total


def _tns_gain(timing: dict, other: dict, sides) -> float:
    """How much less negative `timing`'s total negative slack over the repaired sides is than `other`'s (`_tns_over_sides`), in ps; 0 when either is missing."""
    new, old = _tns_over_sides(timing, sides), _tns_over_sides(other, sides)
    if new is None or old is None:
        return 0.0
    return new - old


def _trade_gain(timing: dict, other: dict, sides) -> tuple[float, str]:
    """How a trade (`_trades`) between `timing` and `other` is decided: the gain in total negative slack over the repaired sides (`_tns_gain`), or, when that ties or is missing, in worst violation (`_worst_violation_gain`), with the comparison's name."""
    gain = _tns_gain(timing, other, sides)
    if gain:
        return gain, "total_negative_slack"
    return _worst_violation_gain(timing, other, sides), "worst_violation"


def _side_slack(timing: dict, side: str) -> float:
    """`side`'s worst slack over the corners in `timing`, in ps, with a met or unconstrained side at 0."""
    if side in timing["unconstrained"]:
        return 0.0
    return min(timing[f"wns_{side}_ps"], 0.0)


def _improves(timing: dict, best: dict, sides) -> bool:
    """Whether `timing` is better than `best`: on the sides the rounds repair, no worst slack below zero is lower and one is higher, so a tie is not better. With no side (a repair-design-only block) a round's timing is better than the one it started from."""
    if not sides:
        return True
    new = [_side_slack(timing, side) for side in sides]
    old = [_side_slack(best, side) for side in sides]
    return new != old and all(n >= o for n, o in zip(new, old))


def _timing_as_good(new: dict, best: dict, sides) -> bool:
    """Whether round `new`'s worst slack is at least round `best`'s on every repaired side."""
    return all(
        _side_slack(new["timing"], side) >= _side_slack(best["timing"], side)
        for side in sides
    )


def _electrical_violators(round_: dict) -> int | None:
    """A round's max-slew plus max-capacitance violators over every corner, or None when its extraction did not count both."""
    counts = [round_["timing"].get(key) for key in _ROUND_ELECTRICAL_FIELDS]
    if any(count is None for count in counts):
        return None
    return sum(counts)


def _electrically_cleaner(new: dict, best: dict, sides) -> bool:
    """Whether round `new` ties round `best` on DRC violations and on worst slack on every repaired side, and has fewer electrical violators; a count its extraction did not report decides nothing."""
    counts = (_electrical_violators(new), _electrical_violators(best))
    return (
        None not in counts
        and counts[0] < counts[1]
        and new["drcs"] == best["drcs"]
        and _timing_as_good(new, best, sides)
        and _timing_as_good(best, new, sides)
    )


def _fewer_violators(new: dict, best: dict) -> bool:
    """Whether round `new` has fewer electrical violators than round `best`; a count its extraction did not report decides nothing."""
    counts = (_electrical_violators(new), _electrical_violators(best))
    return None not in counts and counts[0] < counts[1]


def _round_improves(new: dict, best: dict, sides) -> bool:
    """Whether round `new` improves on the best round `best`, each `{"timing": ..., "drcs": n}`: better timing (`_improves`) without more DRC violations, or timing as good on every repaired side with fewer."""
    if new["drcs"] <= best["drcs"] and _improves(new["timing"], best["timing"], sides):
        return True
    return new["drcs"] < best["drcs"] and _timing_as_good(new, best, sides)


def _trades(timing: dict, other: dict, sides) -> bool:
    """Whether `timing`'s worst slack is higher than `other`'s on one repaired side and lower on another, so neither is better (`_improves`)."""
    gains = [_side_slack(timing, side) - _side_slack(other, side) for side in sides]
    return any(gain > 0 for gain in gains) and any(gain < 0 for gain in gains)


def _worst_side(timing: dict, sides) -> str:
    """The repaired side with `timing`'s lowest worst slack (`_side_slack`), its worst violation; the first of `sides` on a tie."""
    return min(sides, key=lambda side: _side_slack(timing, side))


def _worst_violation_gain(timing: dict, other: dict, sides) -> float:
    """How much smaller `timing`'s worst violation over the repaired sides is than `other`'s, in ps."""
    return _side_slack(timing, _worst_side(timing, sides)) - _side_slack(
        other, _worst_side(other, sides)
    )


def _times_better(timing: dict, other: dict, sides) -> bool:
    """Whether `timing` is better than `other`: better on the repaired sides (`_improves`), or, when each is better on one of them (`_trades`), with the smaller total negative slack, or worst violation on a tie (`_trade_gain`)."""
    if _improves(timing, other, sides):
        return True
    return _trades(timing, other, sides) and _trade_gain(timing, other, sides)[0] > 0


def _compare_rounds(new: dict, best: dict, sides) -> tuple[bool, str]:
    """Whether round `new` becomes the best over round `best`, each `{"timing": ..., "drcs": n}`, and the comparison that decided it, the first of:

    - `drc_violations`: a clean route beats one with violations, and a round with more violations never wins;
    - `timing` or `drc_violations`: the round improves (`_round_improves`), with better timing or with timing as good and fewer violations;
    - `total_negative_slack`: each round is better on one repaired side (`_trades`), and the one with the smaller total negative slack over the repaired sides wins, so a round that closes one side at a small cost on the other is not lost to a few picoseconds on one path;
    - `worst_violation`: such a trade with equal or unreported total negative slack goes to the smaller worst violation;
    - `timing`: the best's timing is better;
    - `electrical_violators`: a tie on timing and DRC violations goes to fewer electrical violators (`_electrically_cleaner`);
    - `tie`: nothing separates them, including equal worst violations, and the best stays.
    """
    if not new["drcs"] and best["drcs"]:
        return True, "drc_violations"
    if new["drcs"] > best["drcs"]:
        return False, "drc_violations"
    if _round_improves(new, best, sides):
        better = _improves(new["timing"], best["timing"], sides)
        return True, "timing" if better else "drc_violations"
    if _trades(new["timing"], best["timing"], sides):
        gain, how = _trade_gain(new["timing"], best["timing"], sides)
        return (gain > 0, how) if gain else (False, "tie")
    if _improves(best["timing"], new["timing"], sides):
        return False, "timing"
    if _electrically_cleaner(new, best, sides):
        return True, "electrical_violators"
    return False, "tie"


#: The comparisons (`_compare_rounds`) that decide between rounds trading sides.
_TRADE_DECISIONS = ("total_negative_slack", "worst_violation", "tie")


def _slack_desc(timing: dict, side: str) -> str:
    return f"{side} WNS {timing[f'wns_{side}_ps'] / 1000:.4f} ns"


def _trade_desc(round_: int, timing: dict, other_round: int, other: dict, sides) -> str:
    """How round `round_`'s timing trades with round `other_round`'s (`_trades`): the sides each is better on, and how their total negative slack over the repaired sides and their worst violations compare."""
    better = [s for s in sides if _side_slack(timing, s) > _side_slack(other, s)]
    worse = [s for s in sides if _side_slack(timing, s) < _side_slack(other, s)]

    def _relation(gain: float) -> str:
        return "smaller than" if gain > 0 else "larger than" if gain < 0 else "equal to"

    desc = (
        f"round {round_} times better on {' and '.join(better)} and worse on "
        f"{' and '.join(worse)} than round {other_round}"
    )
    tns, other_tns = _tns_over_sides(timing, sides), _tns_over_sides(other, sides)
    if tns is not None and other_tns is not None:
        desc += (
            f"; its total negative slack, {tns / 1000:.4f} ns, is "
            f"{_relation(tns - other_tns)} round {other_round}'s, "
            f"{other_tns / 1000:.4f} ns"
        )
    return desc + (
        f"; its worst violation, {_slack_desc(timing, _worst_side(timing, sides))}, "
        f"is {_relation(_worst_violation_gain(timing, other, sides))} round "
        f"{other_round}'s, {_slack_desc(other, _worst_side(other, sides))}"
    )


def _round_summary(round_: dict) -> str:
    """A round's setup and hold WNS, in ns, and its DRC violation count, for a stop reason."""

    def _wns(side: str) -> str:
        value = round_["timing"].get(f"wns_{side}_ps")
        if side in round_["timing"]["unconstrained"] or value is None:
            return f"{side} unconstrained"
        return f"{side} WNS {value / 1000:.4f} ns"

    return f"{_wns('setup')}, {_wns('hold')}, {round_['drcs']} DRC violation(s)"


def _passed_over(timed: dict, kept: int, sides) -> int | None:
    """The round with the best timing among those whose timing is better than the kept round's (`_times_better`) but whose route has DRC violations, when the kept round's is clean; else None. With no repaired side (`sides` empty) timing decides nothing, so None."""
    if not sides or kept not in timed or timed[kept]["drcs"]:
        return None
    passed = None
    for round_, entry in timed.items():
        reference = timed[kept if passed is None else passed]["timing"]
        if entry["drcs"] and _times_better(entry["timing"], reference, sides):
            passed = round_
    return passed


def _round_files(run_dir: str, round_: int) -> dict | None:
    """Rename the stage checkpoint that round `round_`'s repair session wrote to `06_post_route_repair.r<k>.*`, where the next round and the end of the stage read it, and return its `{kind: file name}`; None when the session wrote none."""
    stage = _checkpoint_name(POST_ROUTE_REPAIR_STAGE)
    written = pnr_checkpoints.written_checkpoint(run_dir, POST_ROUTE_REPAIR_STAGE) or {}
    # An earlier round's files are renamed already, so a missing database is a checkpoint this session did not write.
    odb = written.get("odb")
    if odb is None or not os.path.isfile(os.path.join(run_dir, str(odb))):
        return None
    files = {}
    for kind, name in written.items():
        source = os.path.join(run_dir, str(name))
        if not os.path.isfile(source):
            continue
        kept = f"{stage}.r{round_}{str(name).removeprefix(stage)}"
        os.replace(source, os.path.join(run_dir, kept))
        files[kind] = kept
    return files


def _link(src: str, dst: str) -> None:
    """Make `dst` a hard link to `src` where the filesystem allows, else a copy."""
    if os.path.lexists(dst):
        os.remove(dst)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _link_round(
    run_dir: str, plan: dict, round_: int, files: dict | None, target: str
) -> tuple[dict, str]:
    """Link round `round_`'s checkpoint files into `run_dir` as `<target>.*` (`_link`) and return their `{kind: file name}` and the name they had there.

    Round 0 is the detailed route's checkpoint; a later round's `files` are those `_round_files` returned.
    """
    if round_ == 0:
        carry = plan["carry"]
        source_dir, source = carry["dir"], carry["name"]
        files = pnr_checkpoints.written_checkpoint(source_dir, carry["stage"])
    else:
        source_dir = run_dir
        source = f"{_checkpoint_name(POST_ROUTE_REPAIR_STAGE)}.r{round_}"
    linked = {}
    for kind, name in (files or {}).items():
        src = os.path.join(source_dir, str(name))
        if not os.path.isfile(src):
            continue
        dst_name = target + str(name).removeprefix(source)
        _link(src, os.path.join(run_dir, dst_name))
        linked[kind] = dst_name
    return linked, source


def _keep_round(run_dir: str, plan: dict, round_: int, files: dict | None) -> None:
    """Make round `round_`'s database, with the router reports it keeps, the stage's checkpoint (`_link_round`), and put those reports back in the artefact directory, where the run's DRC count reads them."""
    target = _checkpoint_name(POST_ROUTE_REPAIR_STAGE)
    kept, source = _link_round(run_dir, plan, round_, files, target)
    for kind, name in pnr_checkpoints.STAGE_REPORTS[POST_ROUTE_REPAIR_STAGE].items():
        report = os.path.join(plan["out_dir"], name)
        if kind in kept:
            shutil.copyfile(os.path.join(run_dir, kept[kind]), report)
        elif os.path.lexists(report):
            os.unlink(report)
    pnr_checkpoints.record_checkpoint(
        run_dir,
        POST_ROUTE_REPAIR_STAGE,
        kept,
        design=plan["carry"]["design"],
        source=source,
    )


def run_post_route_repair(
    run_dir: str, session, *, run_name: str, note
) -> PostRouteOutcome:
    """Run the post-route repair stage's sessions from the scripts and plan in `run_dir`.

    `session(path, label)` runs OpenROAD on one script and returns its exit code, stderr, resources and log; `note(line)` appends a line of rb's own to the log and returns it. Each session's part of the log begins with `_SESSION_BEGIN_MARKER`.

    Round 0 is the detailed route: its extraction session extracts it and times every corner. Round k from 1 repairs round k-1's database on that round's SPEF, routes, and writes the stage's checkpoint, which rb renames `06_post_route_repair.r<k>.*` (`_round_files`); its extraction session then times the result. Each round's DRC violations are counted from its router's report. A round becomes the best when it beats the best (`_compare_rounds`): its route is clean and the best's is not; it improves on the best (`_round_improves`); each is better on one repaired side and its total negative slack over the repaired sides is smaller, or on a tie its worst violation; or it ties the best on timing and DRC violations with fewer max-slew and max-capacitance violators (`_electrically_cleaner`). Each round's event names the comparison that decided (`decided_by`). The stop reason names the total negative slack and worst violations or the electrical violators when they made the kept round the best, and the same of both rounds when a clean round that trades sides with the best stopped the rounds. A round whose route has violations never stops the rounds, so the next one gets another detailed route on its database. The rounds stop when a clean round is the best and meets timing on every side they repair (setup with `setup-margin` set, hold with `hold-margin` set), when a clean round does not become the best (on a run that counts electrical violators, unless more rounds remain and the best meets timing with violators and the rounds run `repair_design`, or the round that did not become the best has fewer violators), when a round's timing is not reported, when a session of a later round fails, or after the last round. The stage keeps the best round's database as its checkpoint (`_keep_round`); a round from 1 whose timing was not reported or whose session failed is never kept. When a round with violations has better timing than the clean round kept, the stop reason names both (`_passed_over`).

    With `judged` in the plan (a multi-corner run that sets `signoff:`), the rounds judge each side's worst slack only over the corners it names for that side (`_judged_timing`): which sides are met, which round is the best and when they stop. Each round's event keeps every corner's timing and adds each side's judged worst and total negative slack as `signoff_timing`.

    Rounds count those violators only on a run that gates on electrical violators (`gate_electrical` in the plan) or sets `electrical-repair`; a gated run's stop reason also names the kept round's violators. With `electrical-repair` (`electrical` in the plan) one more round runs after the others when the best round has such violators: rb links the best round's checkpoint and SPEF as `POST_ROUTE_ELECTRICAL_SOURCE`, and the round's `repair_design` runs on them. It is timed and compared as any round; `electrical_round` in the done event says whether it was kept, not kept, skipped or failed, and why. When the round is kept, `unseen` lists the violators its extraction found within limits on the placement estimate (`_unseen_tcl`), which rb also warns about.

    A failed session of round k from 1 is set aside: rb warns, notes it after the session's part of the log, whose `[ERROR` lines then do not fail the run (`_error_lines`), and the stage keeps the best round. A repair session whose `stage-end` or `after-timing-repair` hook failed fails the stage instead. Round 0's extraction failing fails the stage, as does a failed stage report: a `--stop-after post_route_repair` run ends with a session that reports timing on the extracted checkpoint the stage kept.
    """
    plan = json.loads(Path(run_dir, POST_ROUTE_PLAN).read_text())
    stage = _checkpoint_name(POST_ROUTE_REPAIR_STAGE)
    drc_report = os.path.join(
        plan["out_dir"], pnr_checkpoints.STAGE_REPORTS[POST_ROUTE_REPAIR_STAGE]["drc"]
    )
    sections: list[bytes] = []
    used = {"wall_s": 0.0, "cpu_s": 0.0, "peak_rss_kb": 0, "threads": 0}

    def _run(file: str, label: str, done: str):
        """Run one session; return its exit code, stderr, why the stage fails if it exited 0 before `done`, why it failed (None if it did not), and its log."""
        since = len(pnr_checkpoints.read_progress(run_dir))
        sections.append(note(f"{_SESSION_BEGIN_MARKER}{stage} {label}"))
        returncode, stderr, resources, section = session(
            os.path.join(run_dir, file), label
        )
        sections.append(section)
        Path(run_dir, file.removesuffix(".tcl") + ".log").write_bytes(section)
        used["wall_s"] += resources.get("wall_s") or 0.0
        used["cpu_s"] += resources.get("cpu_s") or 0.0
        used["peak_rss_kb"] = max(
            used["peak_rss_kb"], resources.get("peak_rss_kb") or 0
        )
        threads = resources.get("threads")
        # One session of unknown count makes the stage's unknown.
        if used["threads"] is not None:
            used["threads"] = None if threads is None else max(used["threads"], threads)
        problem = failure = None
        text = section.decode(errors="replace")
        errors = _error_lines(text)
        if returncode != 0:
            first = next((ln.strip() for ln in stderr.splitlines() if ln.strip()), "")
            failure = f"OpenROAD exited with code {returncode}" + (
                f": {first}" if first else ""
            )
        elif done not in text.splitlines():
            failure = _incomplete_desc(
                run_dir, f"the end of {label}", done, text, since
            )
            problem = f"stage {stage}: {failure}"
        elif errors:
            failure = f"{len(errors)} ERROR(s) in its log, the first: {errors[0]}"
        return returncode, stderr, problem, failure, section

    def _outcome(returncode: int, stderr: str, problem: str | None):
        return PostRouteOutcome(
            returncode,
            stderr,
            problem,
            {
                "wall_s": round(used["wall_s"], 3),
                "cpu_s": round(used["cpu_s"], 2),
                "peak_rss_kb": used["peak_rss_kb"],
                "measured_by": "process",
                "threads": used["threads"],
            },
            b"".join(sections),
        )

    rounds = plan["rounds"]
    sides = plan["sides"]
    gate = plan.get("gate_electrical", False)
    electrical = plan.get("electrical")
    judged = plan.get("judged")
    # Electrical violators keep the rounds going on a run that repairs or gates on them.
    electrical_kept = electrical is not None or gate

    def _view(timing: dict, text: str) -> dict:
        return _judged_timing(timing, text, judged) if judged else timing

    best = 0
    repaired = 0
    files: dict[int, dict | None] = {}
    timed: dict[int, dict] = {}
    # Each compared round's deciding comparison (`_compare_rounds`) and the best round it was compared with.
    decided: dict[int, tuple[str, int]] = {}

    def _record(round_: int, drcs: int, timing: dict, view: dict) -> None:
        if electrical is not None and round_ == electrical["round"]:
            entry = {
                "electrical_round": True,
                "setup_margin_ns": electrical.get("setup_margin_ns"),
                "hold_margin_ns": electrical.get("hold_margin_ns"),
            }
        else:
            entry = rounds[round_ - 1] if round_ else {}
        fields = {
            "round": round_,
            "rounds": len(rounds),
            "setup_margin_ns": entry.get("setup_margin_ns"),
            "hold_margin_ns": entry.get("hold_margin_ns"),
            **({"electrical_round": True} if entry.get("electrical_round") else {}),
            "drc_count": drcs,
            **timing,
            **(
                {
                    "signoff_timing": {
                        key: view[key]
                        for side in judged
                        for key in (f"wns_{side}_ps", _TNS_KEYS[side])
                    }
                }
                if judged
                else {}
            ),
            "best_round": best,
            "decided_by": decided[round_][0] if round_ in decided else None,
        }
        log_event(logger, logging.INFO, "pnr.post_route_round", pnr=run_name, **fields)
        pnr_checkpoints.record_event(run_dir, "post_route_round", **fields)

    def _set_aside(round_: int, kind: str, failure: str, section: bytes):
        if (
            kind == "repair"
            and plan["reroute"] == PostRouteReroute.ECO.value
            and b"[ERROR RSZ-0074]" in section
        ):
            failure = f"{failure}; {_ECO_HINT}"
        sections.append(
            note(
                f"{_SESSION_SET_ASIDE_MARKER}{stage} round {round_} {kind}: "
                f"{failure}; the stage keeps round {best}"
            )
        )
        fields = {
            "round": round_,
            "session": kind,
            "error": failure,
            "kept_round": best,
        }
        log_event(
            logger,
            logging.WARNING,
            "pnr.post_route_round_failed",
            pnr=run_name,
            **fields,
        )
        pnr_checkpoints.record_event(run_dir, "post_route_round_failed", **fields)
        return "session_failed", f"round {round_}'s {kind} session failed: {failure}"

    # A failed `stage-end` or `after-timing-repair` hook fails the stage instead of setting its round aside.
    hook_failed: list[PostRouteOutcome] = []

    def _repair(round_: int, script: str, label: str):
        """Run round `round_`'s repair session; return its checkpoint files, or None after setting it aside, and the stop a set-aside round gives. A session whose `stage-end` or `after-timing-repair` hook failed returns None twice and leaves the stage's outcome in `hook_failed`."""
        since = len(pnr_checkpoints.read_progress(run_dir))
        code, stderr, problem, failure, section = _run(
            script, label, f"{_ROUND_DONE_MARKER}{round_} repair"
        )
        if failure is not None and _round_hook_failed(run_dir, since):
            hook_failed.append(_outcome(code, stderr, problem))
            return None, None
        if failure is None:
            files[round_] = _round_files(run_dir, round_)
            if files[round_] is None:
                failure = "it wrote no checkpoint"
        if failure is not None:
            return None, _set_aside(round_, "repair", failure, section)
        return files[round_], None

    def _becomes_best(round_: int, current: dict) -> bool:
        wins, how = _compare_rounds(current, timed[best], sides)
        decided[round_] = how, best
        return wins

    def _traded(round_: int) -> str:
        """How round `round_` trades sides with the round it was compared with, when the worst violation or a tie of them decided; else ""."""
        how, other = decided.get(round_, ("", 0))
        if how not in _TRADE_DECISIONS or not _trades(
            timed[round_]["timing"], timed[other]["timing"], sides
        ):
            return ""
        return _trade_desc(
            round_, timed[round_]["timing"], other, timed[other]["timing"], sides
        )

    for round_ in range(len(rounds) + 1):
        if round_:
            entry = rounds[round_ - 1]
            written, stop = _repair(round_, entry["repair"], f"round {round_} repair")
            if written is None:
                break
            repaired = round_
        drcs = count_drc_violations(drc_report)
        returncode, stderr, problem, failure, section = _run(
            rounds[round_ - 1]["extract"] if round_ else plan["extract"],
            f"round {round_} extraction",
            f"{_ROUND_DONE_MARKER}{round_} extraction",
        )
        if failure is not None:
            if round_ == 0:
                return _outcome(returncode, stderr, problem)
            stop = _set_aside(round_, "extraction", failure, section)
            break
        text = section.decode(errors="replace")
        timing = _round_timing(text, round_, plan)
        view = _view(timing, text)
        met = _timing_met(view, sides)
        if met is None:
            _record(round_, drcs, timing, view)
            stop = (
                "timing_not_reported",
                (
                    f"round {round_}'s timing was not reported"
                    if round_
                    else "timing was not reported"
                ),
            )
            break
        current = {"timing": view, "drcs": drcs}
        if round_ and _becomes_best(round_, current):
            best = round_
        timed[round_] = current
        _record(round_, drcs, timing, view)
        if drcs:
            continue
        more = round_ < len(rounds)
        if best != round_:
            if more and electrical_kept and _fewer_violators(current, timed[best]):
                continue
            traded = _traded(round_)
            if _timing_met(timed[best]["timing"], sides):
                reason = (
                    f"round {round_} did not improve on round {best}, which meets "
                    "timing"
                )
            else:
                reason = f"round {round_} did not improve timing"
            stop = "no_improvement", reason + (f": {traded}" if traded else "")
            break
        if met:
            if (
                more
                and electrical_kept
                and plan.get("repairs_design")
                and _electrical_violators(current)
            ):
                continue
            stop = "timing_met", "timing met"
            break
    else:
        stop = "last_round", f"all {len(rounds)} round(s) ran"
    if hook_failed:
        return hook_failed[0]
    electrical_round = None
    unseen: list[dict] = []
    if electrical is not None:
        e = electrical["round"]
        source = best
        violators = _electrical_violators(timed[best]) if best in timed else None
        if not violators:
            status = "skipped"
            why = (
                f"round {best} has no max-slew or max-capacitance violators"
                if violators == 0
                else f"round {best}'s max-slew and max-capacitance violators were "
                "not counted"
            )
            sections.append(note(f">>> rb: skip {stage} round {e} (electrical): {why}"))
        else:
            name = POST_ROUTE_ELECTRICAL_SOURCE
            _link_round(run_dir, plan, best, files.get(best), name)
            spef = os.path.join(run_dir, _post_route_file(f".r{best}.spef"))
            if os.path.isfile(spef):
                _link(spef, os.path.join(run_dir, f"{name}.spef"))
            had = f"round {best} has {_electrical_desc(timed[best]['timing'])}"
            written, failed = _repair(
                e, electrical["repair"], f"round {e} electrical repair"
            )
            if hook_failed:
                return hook_failed[0]
            if written is None:
                status, why = "failed", f"{had}; {failed[1]}"
            else:
                drcs = count_drc_violations(drc_report)
                _code, _stderr, _problem, failure, section = _run(
                    electrical["extract"],
                    f"round {e} electrical extraction",
                    f"{_ROUND_DONE_MARKER}{e} extraction",
                )
                if failure is not None:
                    failed = _set_aside(e, "extraction", failure, section)
                    status, why = "failed", f"{had}; {failed[1]}"
                else:
                    text = section.decode(errors="replace")
                    unseen = _parse_unseen(text)
                    timing = _round_timing(text, e, plan)
                    view = _view(timing, text)
                    current = {"timing": view, "drcs": drcs}
                    if _timing_met(view, sides) is None:
                        status = "not_kept"
                        why = f"{had}; round {e}'s timing was not reported"
                    else:
                        status = "kept" if _becomes_best(e, current) else "not_kept"
                        if status == "kept":
                            best = e
                        timed[e] = current
                        left = _electrical_desc(timing) or "no violators"
                        why = f"{had}; round {e} has {left} ({_round_summary(current)})"
                        if status == "kept":
                            why += " and is kept"
                        else:
                            why += f" and does not improve on round {source}"
                    _record(e, drcs, timing, view)
        if status != "kept":
            unseen = []
        electrical_round = {
            "round": e,
            "source_round": source,
            "status": status,
            "reason": why,
            **({"unseen": unseen} if unseen else {}),
        }
        if unseen:
            log_event(
                logger,
                logging.WARNING,
                "pnr.electrical_round_unseen",
                pnr=run_name,
                round=e,
                count=len(unseen),
                violators=unseen,
                docs=_UNSEEN_DOCS,
            )
    reason = stop[1]
    kept_by, replaced = decided.get(best, ("", 0))
    if kept_by == "electrical_violators":
        reason += (
            f"; round {best} ties round {replaced} on timing and DRC "
            f"violations and has fewer electrical violators: "
            f"{_electrical_desc(timed[best]['timing']) or 'no violators'} against "
            f"{_electrical_desc(timed[replaced]['timing'])}"
        )
    elif kept_by in ("total_negative_slack", "worst_violation"):
        reason += f"; {_traded(best)}"
    passed = _passed_over(timed, best, sides)
    if passed is not None:
        reason += (
            f"; round {passed} times better ({_round_summary(timed[passed])}), "
            f"but the stage keeps round {best}, whose route is clean "
            f"({_round_summary(timed[best])})"
        )
        if stop[0] == "last_round":
            reason += (
                "; more `rounds` give the detailed router more passes at the violations"
            )
    if (
        gate
        and kept_by != "electrical_violators"
        and best in timed
        and _electrical_violators(timed[best])
    ):
        reason += (
            f"; the kept round {best} has {_electrical_desc(timed[best]['timing'])}"
        )
    _keep_round(run_dir, plan, best, files.get(best))
    pnr_checkpoints.record_kept_round_timing(run_dir, POST_ROUTE_REPAIR_STAGE, best)
    fields = {
        "kept_round": best,
        "repaired_rounds": repaired,
        "rounds": len(rounds),
        "stop": stop[0],
        "reason": reason,
        "passed_over_round": passed,
        **({"electrical_round": electrical_round} if electrical_round else {}),
        **({"judged_corners": judged} if judged else {}),
    }
    log_event(
        logger, logging.INFO, "pnr.post_route_repair_done", pnr=run_name, **fields
    )
    pnr_checkpoints.record_event(run_dir, "post_route_repair_done", **fields)
    if plan["report"] is not None:
        returncode, stderr, problem, _failure, _section = _run(
            plan["report"],
            "stage report",
            f"{STOPPED_MARKER}{POST_ROUTE_REPAIR_STAGE}",
        )
        return _outcome(returncode, stderr, problem)
    return _outcome(0, "", None)


@dataclass
class StageOutcome:
    """How one stage of a staged run ended: its session's exit code and stderr, why the stage failed when the session exited 0, the `fail_stage` that failure carries, and whether its log has an `[ERROR` line."""

    returncode: int
    stderr: str
    problem: str | None = None
    fail_stage: str | None = None
    errors: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and self.problem is None and not self.errors


def stage_checkpoint(run_dir: str, stage: str) -> dict | None:
    """Fingerprints of the checkpoint files a staged session wrote for `stage`, or None if it wrote none."""
    names = pnr_checkpoints.written_checkpoint(run_dir, stage)
    if not names:
        return None
    return {
        kind: _file_fingerprint(os.path.join(run_dir, str(name)))
        for kind, name in names.items()
    }


def checkpoint_error(run_dir: str | None, stage: str) -> str | None:
    """The error of the failed attempt to write `stage`'s checkpoint in `run_dir`, or None."""
    if run_dir is None:
        return None
    for event in pnr_checkpoints.read_progress(run_dir):
        if (
            event.get("event") == "checkpoint"
            and event.get("stage") == stage
            and event.get("status") == "error"
        ):
            return str(event.get("error"))
    return None


_SET_THREAD_COUNT_RE = re.compile(r"^set_thread_count (\d+)$", re.MULTILINE)


def _session_threads(script: str, log_text: str) -> int | None:
    """The threads a stage session ran on: the count OpenROAD reported, else the one its script set; None when the script set none, since OpenROAD then picks a count it does not log."""
    match = _SET_THREAD_COUNT_RE.search(script)
    if match is None:
        return None
    reported = parse_reported_threads(log_text)
    return reported if reported is not None else int(match.group(1))


@dataclass(frozen=True)
class HookErrorLines:
    """The `[ERROR` lines OpenROAD printed while one hook file ran, in a hook that returned."""

    point: str
    path: str
    lines: tuple[str, ...]


def _hook_marker_lines(text: str):
    """The lines of a log, each hook marker (`_HOOK_MARKER`) split from the output before it on its line."""
    for line in text.splitlines():
        while (at := line.find(_HOOK_MARKER, 1)) > 0:
            yield line[:at]
            line = line[at:]
        yield line


def _scan_error_lines(text: str) -> tuple[list[str], list[HookErrorLines]]:
    """The `[ERROR` lines of a log that fail the run (`_error_lines`), and those it leaves out because a hook that returned printed them, per hook file.

    A post-route repair session the stage set aside, from its `_SESSION_BEGIN_MARKER` line to the `_SESSION_SET_ASIDE_MARKER` line after it, has neither. A hook's lines are those between its `_HOOK_BEGIN_MARKER` line and its `_HOOK_END_MARKER` line, less those of a hook it ran, which go by that hook's end line; they count when that line says `error`, or when there is none, as after a crash in the hook. A hook marker starts a line of its own even where a hook's output before it did not end its line (`puts -nonewline`).
    """
    counted: list[str] = []
    excused: list[HookErrorLines] = []
    pending: list[str] = []
    pending_excused: list[HookErrorLines] = []
    # The hooks running at a line, innermost last: point, path and `[ERROR` lines.
    running: list[tuple[str, str, list[str]]] = []

    def _unended() -> None:
        for _point, _path, lines in running:
            pending.extend(lines)
        running.clear()

    for line in _hook_marker_lines(text):
        if line.startswith(_SESSION_BEGIN_MARKER):
            _unended()
            counted += pending
            excused += pending_excused
            pending = []
            pending_excused = []
        elif line.startswith(_SESSION_SET_ASIDE_MARKER):
            running.clear()
            pending = []
            pending_excused = []
        elif line.startswith(_HOOK_BEGIN_MARKER):
            point, _, path = line.removeprefix(_HOOK_BEGIN_MARKER).partition(" ")
            running.append((point, path, []))
        elif line.startswith(_HOOK_END_MARKER) and running:
            point, path, lines = running.pop()
            if line.rpartition(" ")[2] != "ok":
                pending.extend(lines)
            elif lines:
                pending_excused.append(HookErrorLines(point, path, tuple(lines)))
        elif line.startswith("[ERROR "):
            (running[-1][2] if running else pending).append(line)
    _unended()
    return counted + pending, excused + pending_excused


def _error_lines(text: str) -> list[str]:
    """The `[ERROR` lines of a log that fail the run: all but those of each post-route repair session the stage set aside and those a hook that returned printed (`_scan_error_lines`)."""
    return _scan_error_lines(text)[0]


def _last_session(text: str) -> tuple[str, str]:
    """The `_SESSION_BEGIN_MARKER` line of the last post-route repair session in a log and the log after it, or two empty strings when it has none."""
    lines = text.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].startswith(_SESSION_BEGIN_MARKER):
            return lines[index], "\n".join(lines[index + 1 :])
    return "", ""


def _has_errors(section: bytes) -> bool:
    """Whether a session's log has an `[ERROR` line that fails the run (see `_error_lines`)."""
    return bool(_error_lines(section.decode(errors="replace")))


def _stage_session(
    script: str,
    label: str,
    *,
    openroad: str,
    log,
    log_path: str,
    cwd: str,
    env: dict,
    run_name: str,
) -> tuple[int, str, dict, bytes]:
    """Run OpenROAD on `script`, a script the run recorded (inside `pnr_dispatch.job_scripts`, the job's copy of it), in `cwd`, appending its output to `log` (the open `log_path`); return its exit code, stderr, resources (with the threads it ran on) and its part of the log."""
    script = pnr_dispatch.session_script(script)
    cmd = [openroad, "-no_init", "-exit", script]
    log_event(
        logger,
        logging.DEBUG,
        "pnr.run_cmd",
        pnr=run_name,
        cmd=" ".join(cmd),
        log=log_path,
    )
    log.flush()
    start = os.path.getsize(log_path)
    try:
        with task_status(f"pnr {run_name} [openroad {label}]"):
            returncode, stderr, resources = _run_session(
                cmd, stdout=log, env=env, cwd=cwd
            )
    except OSError as e:
        returncode, stderr = 127, f"cannot run {openroad}: {e}"
        resources = {
            "wall_s": 0.0,
            "cpu_s": 0.0,
            "peak_rss_kb": 0,
            "measured_by": "process",
        }
    stderr = (stderr or "").strip()
    if stderr:
        log.write((stderr + "\n").encode())
    log.flush()
    with open(log_path, "rb") as f:
        f.seek(start)
        section = f.read()
    try:
        text = Path(script).read_text()
    except OSError:
        text = ""
    resources["threads"] = _session_threads(text, section.decode(errors="replace"))
    return returncode, stderr, resources, section


def run_stage(
    run_dir: str,
    stage: str,
    *,
    openroad: str,
    log,
    log_path: str,
    cwd: str,
    env: dict,
    run_name: str,
    fields: dict | None = None,
) -> StageOutcome:
    """Run stage `stage` of the staged run in `run_dir` and return how it ended.

    A local staged run calls this for each stage in turn, and a dispatched run's job (`rb _pnr-stage-job`) calls it for its one stage, so a stage is run and checked the same way either way. Everything the stage needs is in `run_dir`, which the head wrote before the first stage ran. The session runs in `cwd`, the run's artefact directory. Its output is appended to `log` (the open `log_path`, the run's `pnr.log`) as it runs and copied to `NN_<stage>.log` when it exits. `post_route_repair` runs its rounds' sessions (see `run_post_route_repair`), measured and logged as one. `stage_begin` records where the stage's part of `pnr.log` starts; `stage_end` records the exit, the wall time, CPU time, peak RSS and threads measured here and, for a clean stage, the checkpoint's fingerprints. `fields` are added to both events.

    The stage fails when a session exits non-zero, exits 0 before its end marker (`fail_stage: incomplete`) or without its checkpoint (`fail_stage: checkpoint`), or logs an `[ERROR` line. The end marker is `>>> End of stage NN_<stage>`, `>>> DONE` as the last step `finish` announces, or each post-route repair session's own (see `run_post_route_repair`).
    """
    name = _checkpoint_name(stage)
    log.flush()
    pnr_checkpoints.stage_begin(
        run_dir, stage, log_offset=os.path.getsize(log_path), **(fields or {})
    )

    def _session(script: str, label: str):
        return _stage_session(
            script,
            label,
            openroad=openroad,
            log=log,
            log_path=log_path,
            cwd=cwd,
            env=env,
            run_name=run_name,
        )

    def _note(line: str) -> bytes:
        data = f"{line}\n".encode()
        log.write(data)
        log.flush()
        return data

    problem = None
    fail_stage = None
    # Only round 0's extraction and the report session stop the stage on an `[ERROR` line, before its checkpoint.
    stopped_on_error = False
    if stage == POST_ROUTE_REPAIR_STAGE:
        post = run_post_route_repair(
            run_dir,
            lambda script, label: _session(script, f"{name} {label}"),
            run_name=run_name,
            note=_note,
        )
        returncode, stderr, problem = post.returncode, post.stderr, post.problem
        resources, section = post.resources, post.log
        stopped_on_error = _has_errors(section)
    else:
        returncode, stderr, resources, section = _session(
            os.path.join(run_dir, f"{name}.tcl"), name
        )
        text = section.decode(errors="replace")
        marker = f"{_STAGE_DONE_MARKER}{name}"
        if returncode == 0 and stage == "finish":
            if not _flow_done(text):
                problem = f"stage {name}: " + _incomplete_desc(
                    run_dir, "the end of the flow", _FLOW_DONE_MARKER, text
                )
        elif returncode == 0 and marker not in text.splitlines():
            problem = f"stage {name}: " + _incomplete_desc(
                run_dir, "the end of the stage", marker, text
            )
    if problem is not None:
        fail_stage = INCOMPLETE_FAIL_STAGE
    Path(run_dir, f"{name}.log").write_bytes(section)
    checkpoint = None
    if returncode == 0 and stage != "finish":
        checkpoint = stage_checkpoint(run_dir, stage)
        if problem is None and checkpoint is None and not stopped_on_error:
            problem = f"stage {name}: its checkpoint was not written"
            fail_stage = CHECKPOINT_FAIL_STAGE
    elif returncode != 0 and checkpoint_error(run_dir, stage):
        fail_stage = CHECKPOINT_FAIL_STAGE
    # An `[ERROR` line fails the run, as in one session, once this stage ends.
    outcome = StageOutcome(
        returncode=returncode,
        stderr=stderr,
        problem=problem,
        fail_stage=fail_stage,
        errors=_has_errors(section),
    )
    pnr_checkpoints.stage_end(
        run_dir,
        stage,
        returncode=returncode,
        resources=resources,
        status="ok" if outcome.ok else "error",
        checkpoint=checkpoint if outcome.ok else None,
        **(fields or {}),
    )
    return outcome


class OpenRoadPnr:
    """OpenROAD P&R backend.

    Reads the upstream `rb synth` netlist, runs floorplan, place, CTS, route and fill through a templated Tcl flow, and reports area, WNS setup/hold, TNS and DRC count.
    """

    def __init__(
        self,
        name: str,
        pnr_cfg: PnrConfig,
        suite_dir: str,
        root_cfg,
        openroad_executable: str = "openroad",
        emit_gds: bool = False,
        emit_png: bool = False,
        klayout_executable: str = "klayout",
        png_width: int = DEFAULT_PNG_WIDTH,
        png_height: int = DEFAULT_PNG_HEIGHT,
        gds_mode: str | None = None,
        klayout_props: str | None = None,
        accept_stale: bool = False,
        stop_after: str | None = None,
        resume: str | None = None,
        resume_from: str | None = None,
        accept_changes: tuple[str, ...] = (),
        invocation_dir: str | None = None,
        dispatch=None,
        run_tag: str | None = None,
        tag_inputs: pnr_tag_inputs.TagInputs | None = None,
    ):
        self.name = name
        self.suite_dir = suite_dir
        # `--run-tag`: the run writes under `artefacts/.runs/<tag>/` and reads its block abstracts and synthesis netlist from copies `tag_inputs` takes.
        self.run_tag = run_tag
        if tag_inputs is None and run_tag is not None:
            tag_inputs = pnr_tag_inputs.TagInputs.for_suite(suite_dir, run_tag)
        self.tag_inputs = tag_inputs
        self.accept_stale = accept_stale
        self._mode = pnr_cfg.get_mode()
        # `--stop-after` as given; a probe without one stops after global route.
        self._requested_stop_after = stop_after
        # The stage after whose checkpoint the run ends.
        self.stop_after = (
            "global_route"
            if stop_after is None and self._mode is PnrMode.PROBE
            else stop_after
        )
        # `--resume` and `--from`: the run to resume (a run id or directory) and the first stage to run.
        self.resume = resume
        self.resume_from = resume_from
        # `--accept-change`: the differences from a fresh run the resume accepts, input files named relative to `invocation_dir`.
        self.accept_changes = tuple(accept_changes)
        self.invocation_dir = invocation_dir or os.getcwd()
        # `--dispatch`: the backend that runs each stage as a job, or None to run here.
        self._dispatch = dispatch
        # Why submitting or waiting on the stage jobs failed; the scheduler's account of a failed stage job.
        self._dispatch_failure: str | None = None
        # The run's FAIL once rb gave the stage jobs up (an interrupt, `max-wait`, a failed submission).
        self._dispatch_results: PnrFailResults | None = None
        self._dispatch_reason: str | None = None
        # The failed stage job's first stderr line, which the job keeps whole.
        self._dispatch_first_line: str | None = None
        # A dispatched stage's thread plan, resolved against its job's CPUs.
        self._stage_thread_plans: dict[str, ThreadPlan] = {}
        # A resumed or dispatched run is staged whatever its config says.
        self._staged = (
            pnr_cfg.get_stages() or resume is not None or dispatch is not None
        )
        self._resume_source: pnr_stages.ResumeSource | None = None
        # The staged session that failed, for the result description, and the `fail_stage` its failure carries.
        self._failed_stage: str | None = None
        self._chain_fail_stage: str | None = None
        # Set from the resolved platform by `_configure_stages`: the run's stages, its post-route repair, and whether a one-session run continues in sessions after detailed route.
        self._stages: tuple[str, ...] = pnr_stages.TEMPLATE_STAGES
        self._post_route: PostRouteRepair | None = None
        # The platform's `signoff:` under the run's, or None when neither sets it.
        self._signoff: Signoff | None = None
        self._split = False
        # Whether a multi-corner platform gets an SDC mode per corner; `run` asks OpenROAD.
        self._sta_modes = True
        # Whether CTS is obstruction-aware by default and takes `-no_obstruction_aware`; `run` asks OpenROAD when `cts-obstruction-aware` is set.
        self._cts_has_no_obstruction_aware = True
        # The corners whose SDC modes each checkpoint also writes alone; empty without modes.
        self._mode_corners: tuple[str, ...] = ()
        self.pnr_cfg = pnr_cfg
        self._configured_cfg = pnr_cfg
        self.root_cfg = root_cfg
        self.openroad_executable = openroad_executable
        self.emit_gds = emit_gds or emit_png
        self.emit_png = emit_png
        self.klayout_executable = klayout_executable
        self.png_width = png_width
        self.png_height = png_height
        self.gds_mode = gds_mode or pnr_cfg.get_gds_mode()
        if pnr_cfg.get_harden() and pnr_cfg.get_abstract().gds:
            # A hardened block is streamed into a parent, so its layout must be complete.
            self.emit_gds = True
            self.gds_mode = GdsMode.STRICT
        self.klayout_props = klayout_props
        self._thread_plan: ThreadPlan | None = None
        self._blocks: list[pnr_abstract.ResolvedBlock] = []

        artefact_root = run_artifact_root(suite_dir, run_tag) / pnr_cfg.get_name()
        artefact_root.mkdir(parents=True, exist_ok=True)
        self.artefact_dir = str(artefact_root)
        self._ckpt_run_dir: str | None = None
        self._openroad_returncode: int | None = None
        # Picoseconds per Liberty `time_unit`; set by `run()` once the blocks' Liberty is known.
        self._ps_per_unit: float | None = None
        # The netlist the script reads, when not the synth netlist itself; set by `_prepare_netlist`.
        self._openroad_netlist: str | None = None
        # The fingerprint that netlist will have, while a resume is checked before writing it.
        self._planned_netlist: dict | None = None

    def _script_path(self) -> str:
        return os.path.join(self.artefact_dir, _SCRIPT_NAME)

    def _log_path(self) -> str:
        return os.path.join(self.artefact_dir, "pnr.log")

    def _resolve_netlist_path(self) -> str:
        """Return the path of the upstream synth run's tech-mapped netlist, or of its `--run-tag` copy.

        A tagged run never reads the synthesis's own netlist: with no copy this is a path that does not exist, and `run` fails at setup.
        """
        if self.tag_inputs is None:
            return synth_netlist_path(self.pnr_cfg)
        return os.path.join(self._synth_dir(), "synth_netlist.v")

    def _missing_netlist_desc(self) -> str:
        return (
            f"no synthesis netlist at {synth_netlist_path(self.pnr_cfg)} to copy "
            f"for --run-tag {self.run_tag} — run `rb synth "
            f"{self.pnr_cfg.resolve_synth_cfg().get_name()} -c "
            f"{self.pnr_cfg.get_synth_suite_path()}` first, or pass --synth"
        )

    def _tagged_netlist_failure(self) -> PnrFailResults | None:
        """A tagged run's setup FAIL when its synthesis had no netlist to copy or its copy has changed, else None."""
        if self.tag_inputs is None:
            return None
        failure = self._changed_synth_copy_failure()
        if failure is not None or self._synth_copy() is not None:
            return failure
        desc = self._missing_netlist_desc()
        log_event(
            logger,
            logging.ERROR,
            "pnr.no_netlist",
            pnr=self.pnr_cfg.get_name(),
            desc=desc,
        )
        return PnrFailResults(
            name=self.name + "/results", desc=desc, fail_stage="setup"
        )

    def _changed_synth_copy_failure(self) -> PnrFailResults | None:
        """A setup FAIL when the `--run-tag` copy of the synthesis exists but its files have changed, else None."""
        try:
            self._synth_copy()
        except pnr_tag_inputs.SynthCopyChanged as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr.synth_copy_changed",
                pnr=self.pnr_cfg.get_name(),
                desc=str(e),
            )
            return PnrFailResults(
                name=self.name + "/results", desc=str(e), fail_stage="setup"
            )
        return None

    def _synth_copy(self) -> str | None:
        """The `--run-tag` copy of the upstream synthesis's netlist and filelist, or None without a netlist.

        Raises `SynthCopyChanged` when that copy's files have changed.
        """
        if self.tag_inputs is None:
            return None
        return self.tag_inputs.synth_dir(
            self.pnr_cfg.get_synth_suite_path(),
            self.pnr_cfg.resolve_synth_cfg().get_name(),
        )

    def _synth_dir(self) -> str:
        """The directory the synthesis netlist and filelist are read from: the synthesis's own, or its `--run-tag` copy."""
        name = self.pnr_cfg.resolve_synth_cfg().get_name()
        if self.tag_inputs is None:
            return os.path.join(
                os.path.dirname(self.pnr_cfg.get_synth_suite_path()), "artefacts", name
            )
        return self._synth_copy() or os.path.join(
            self.tag_inputs.root,
            pnr_tag_inputs.SYNTH_COPIES_DIRNAME,
            f"{name}-missing",
        )

    def _threads(self) -> ThreadPlan:
        """Return this run's OpenROAD thread plan, resolved once against the current allocation.

        A dispatched run's is the plan of the last stage it runs, whose session's thread count `pnr.log` reports last.
        """
        if self._thread_plan is None:
            if self._dispatch is not None:
                self._thread_plan = self._stage_threads(self._run_stages()[-1])
            else:
                self._thread_plan = plan_threads(
                    self.pnr_cfg.get_threads(),
                    flow="pnr",
                    run=self.pnr_cfg.get_name(),
                )
        return self._thread_plan

    def _stage_job_resources(self, stage: str) -> JobResources:
        """The reservation of a dispatched stage's job."""
        return self.pnr_cfg.stage_resources(self.root_cfg.get_dispatch_cfg(), stage)

    def _stage_threads(self, stage: str) -> ThreadPlan:
        """A dispatched stage's thread plan: `threads:` resolved against its job's CPUs, so `auto` takes that count."""
        plan = self._stage_thread_plans.get(stage)
        if plan is None:
            plan = plan_threads(
                self.pnr_cfg.get_threads(),
                flow="pnr",
                run=f"{self.pnr_cfg.get_name()} {stage}",
                allocation=(
                    self._stage_job_resources(stage).cpus,
                    pnr_dispatch.JOB_CPUS_SOURCE,
                ),
            )
            self._stage_thread_plans[stage] = plan
        return plan

    def _threads_fields(self) -> dict:
        """Return the `openroad_threads` result field with OpenROAD's reported count.

        A dispatched run's is the plan its last stage job resolved. Empty if no plan was resolved, meaning OpenROAD never launched.
        """
        if self._thread_plan is None:
            return {}
        try:
            reported = parse_reported_threads(Path(self._log_path()).read_text())
        except OSError:
            reported = None
        fields = self._thread_plan.fields(reported)
        job = self._last_job_threads()
        if job is not None:
            fields = {
                **job,
                "effective": reported if reported is not None else job.get("effective"),
            }
        return {"openroad_threads": fields}

    def _last_job_threads(self) -> dict | None:
        """The thread plan the last stage job that ran resolved against its own CPUs, or None."""
        if self._dispatch is None or self._ckpt_run_dir is None:
            return None
        for stage in reversed(self._run_stages()):
            result = pnr_dispatch.read_result(self._ckpt_run_dir, stage) or {}
            if isinstance(result.get("thread_plan"), dict):
                return result["thread_plan"]
        return None

    def _load_template(self) -> str:
        return files(_TEMPLATE_PACKAGE).joinpath(_TEMPLATE_FILE).read_text()

    def _pdn_config(self, pdk) -> str:
        """The PDN Tcl this run sources: its own `pdn-config`, else the PDK's, else ""."""
        return self.pnr_cfg.get_pdn_config() or pdk.get_pdn_config()

    def _ring_extent(self) -> float | None:
        """The µm the run's `pdn.ring` takes outside the core, or None without one."""
        pdn = self.pnr_cfg.get_pdn()
        return pdn.ring.extent if pdn is not None and pdn.ring is not None else None

    def _block_power_tcl(self, step: str) -> str:
        """Return the Tcl that runs one `block_power.tcl` step on the `blocks:` instances, or "" without blocks.

        `tie_supplies` goes before `pdngen` and carries the procs; `join_straps` goes after it.
        """
        if not self._blocks:
            return ""
        masters = " ".join(sorted({b.ref.name for b in self._blocks}))
        procs = (
            files(_TEMPLATE_PACKAGE).joinpath(_BLOCK_POWER_FILE).read_text()
            if step == "tie_supplies"
            else ""
        )
        return f"{procs}rb::block_power::{step} {{{masters}}}\n"

    def _write_script(self, platform, fp) -> str:
        """Generate the flow and write the scripts OpenROAD runs; return the path of `pnr.tcl`.

        A one-session run's `pnr.tcl` is the script itself. A staged run writes one script per stage into its checkpoint directory, and `pnr.tcl` records them in order.
        """
        self._prepare_flow(platform, fp)
        return self._emit_scripts()

    def _configure_stages(self, platform) -> None:
        """Set the run's stages from its post-route repair, which a probe never reaches, and whether a one-session run continues in separate sessions after detailed route."""
        self._post_route = (
            platform.get_post_route_repair() if self._mode is PnrMode.CLOSURE else None
        )
        self._signoff = platform.get_signoff()
        self._stages = pnr_stages.run_stages(self._post_route is not None)
        self._split = (
            self._post_route is not None
            and not self._staged
            and self.stop_after in (None, POST_ROUTE_REPAIR_STAGE)
        )

    def _prepare_flow(self, platform, fp) -> None:
        """Split the flow template and compute its substitutions."""
        self._configure_stages(platform)
        self._platform = platform
        pdk = platform.get_pdk()
        netlist = self._openroad_netlist or self._resolve_netlist_path()
        if not self.pnr_cfg.get_constraints():
            raise RuntimeError(
                f"pnr run '{self.pnr_cfg.get_name()}': "
                "constraints (SDC path) is required"
            )
        corners = platform.get_sta_corners()
        sdc_by_corner = self.pnr_cfg.constraints_by_corner(corners)

        multi_corner = platform.is_multi_corner()
        modes = multi_corner and self._sta_modes
        if multi_corner:
            corner_libs = platform.get_sta_corner_lib_paths()
            read_liberty = "\n".join(
                openroad_corners.mode_liberty_tcl(corner_libs)
                if modes
                else openroad_corners.liberty_tcl(corner_libs, [])
            )
            corner_reports = openroad_corners.timing_report_tcl(list(corner_libs))
        else:
            corner_libs = {}
            sta_libs = platform.get_sta_lib_paths()
            read_liberty = "\n".join(
                ["read_liberty $LIBERTY"]
                + [f"read_liberty {lib}" for lib in sta_libs[1:]]
            )
            corner_reports = ""

        macro_libs = self.pnr_cfg.get_lib_path_entries()
        if multi_corner and not modes:
            extra_lines = openroad_corners.macro_corner_liberty_tcl(
                list(corner_libs), macro_libs
            )
        elif multi_corner:
            extra_lines = openroad_corners.macro_mode_liberty_tcl(macro_libs)
        else:
            extra_lines = [
                f"read_liberty {corner_lib_file(lib, corners[0])}" for lib in macro_libs
            ]
        for lef in [
            *pdk.get_macro_lef_paths()[1:],
            *self.pnr_cfg.get_lef_paths(),
        ]:
            extra_lines.append(f"read_lef     {lef}")
        extra_libs_lefs = "\n".join(extra_lines)
        if modes:
            scenes_block = (
                '\nputs ">>> An SDC mode and a scene per corner"\n'
                + "\n".join(openroad_corners.scenes_tcl(corner_libs, macro_libs))
                + "\n"
                + _mode_checkpoint_sdc_tcl(corners)
            )
            per_corner_sdc = isinstance(self.pnr_cfg.get_constraints(), dict)
            # `read_sdc -mode` returns to a mode named `default` only by this `set_mode`.
            read_sdc = (
                "".join(
                    f"read_sdc -mode {c} "
                    f"{_tcl_quoted_path(path) if per_corner_sdc else '$SDC_FILE'}\n"
                    for c, path in sdc_by_corner.items()
                )
                + f"set_mode {corners[0]}\n"
            )
        else:
            scenes_block = ""
            read_sdc = "read_sdc $SDC_FILE\n"
        self._mode_corners = tuple(corners) if modes else ()

        cts_buffers = platform.get_cts_buffers()
        # Unset, CTS infers them: the root from the buffer list, the list from the libraries.
        root_buffer = platform.get_cts_root_buffer()
        cts_buffer_options = (
            f"    -root_buf {root_buffer} \\\n" if isinstance(root_buffer, str) else ""
        ) + ("    -buf_list $CTS_BUF \\\n" if cts_buffers else "")

        dont_use_cells = platform.get_dont_use_cells()
        dont_use_block = _dont_use_block(platform)
        dont_use_check_block = _dont_use_check_tcl(dont_use_cells)
        cts_dont_use_block, cts_dont_use_restore_block = _cts_dont_use_tcl(platform)

        pdn_config = self._pdn_config(pdk)
        pdn = self.pnr_cfg.get_pdn()
        if pdn is not None:
            grid = f"set PDN_CONFIG {{{pdn_config}}}\n" + _pdn_grid_tcl(pdn)
        else:
            grid = f"source {pdn_config}\n"
        # Bond terminals go in before `pdngen`, which otherwise makes supply ports of its own that the terminals then duplicate in the netlists.
        terminals_before_grid = fp.pad_ring is not None and bool(pdn_config)
        pdn_block = (
            f'\nputs ">>> Power distribution network"\n{grid}'
            + (
                _pad_ring_terminals_block(fp, pdk) + "\n"
                if terminals_before_grid
                else ""
            )
            + f"{self._block_power_tcl('tie_supplies')}pdngen\n"
            f"{self._block_power_tcl('join_straps')}"
            if pdn_config
            else ""
        )

        # PDK Tcl hooks, each at the step where ORFS sources its counterpart.
        tracks_tcl = pdk.get_tracks_tcl()
        make_tracks = (
            f'puts ">>> Routing tracks (tracks-tcl)"\n{tcl_source(tracks_tcl)}'
            if tracks_tcl
            else "make_tracks"
        )

        # Must precede the first `read_liberty`.
        threads_block = _threads_block(self._threads())

        blockages_block, keepout_check_block = _blockages_block(fp)
        gp_blocks = _global_placement_blocks(
            fp,
            platform.get_placement_rotated_macro_footprint(),
            self.pnr_cfg.get_hooks(),
            checkpoints=self._arms_checkpoints() and not self._staged,
        )
        dpl_options = _stage_dpl_options(
            gp_blocks.dpl_options, platform.get_placement_legalizer()
        )
        # With `rcx-rules`, extract after fill and time the final reports on the SPEF; otherwise they use the global-route estimate.
        rcx_rules = pdk.get_rcx_rules()
        self._rcx_rules = rcx_rules
        self._corners = list(corner_libs)
        # A stage end is timed on every corner; a single-corner platform's is one default scene.
        self._timing_corners = tuple(corner_libs) or (platform.get_sta_corner(),)
        if rcx_rules:
            rcx_block = (
                '\nputs ">>> Parasitic extraction (OpenRCX)"\n'
                + _rcx_wires_tcl()
                + "rb::rcx_wires::keep\n"
                "define_process_corner -ext_model_index 0 X\n"
                f"extract_parasitics -ext_model_file {rcx_rules}\n"
                f"write_spef $OUT_DIR/${{DESIGN}}{ROUTED_SPEF_SUFFIX}\n"
                "rb::rcx_wires::restore\n"
            )
            final_parasitics = self._read_spef_tcl(
                f"$OUT_DIR/${{DESIGN}}{ROUTED_SPEF_SUFFIX}"
            ).rstrip("\n")
        else:
            rcx_block = ""
            final_parasitics = "estimate_parasitics -global_routing"
        final_timing = (
            "rb::ckpt::timing_event finish stage_end "
            f"{'extracted' if rcx_rules else 'global_route'}\n"
            if self._arms_checkpoints()
            else ""
        )

        tie_ports = [
            ("TIEHI_CELL_PORT", pdk.get_tie_hi()),
            ("TIELO_CELL_PORT", pdk.get_tie_lo()),
        ]
        tie_vars = [var for var, port in tie_ports if port]
        tie_cells_block = "".join(f"insert_tiecells ${var}\n" for var in tie_vars)
        separation = f"{platform.get_placement_tie_separation():g}"
        tie_fanout_block = (
            '\nputs ">>> Repair tie fanout"\n'
            + "".join(
                f"repair_tie_fanout -separation {separation} ${var}\n"
                for var in tie_vars
            )
            if tie_vars
            else ""
        )

        pin_script = self.pnr_cfg.pin_constraints
        pin_constraints_tcl = ""
        if pin_script is not None:
            if not os.path.isfile(pin_script):
                raise RuntimeError(f"pin-constraints file does not exist: {pin_script}")
            pin_constraints_tcl = f"source {_tcl_quoted_path(pin_script)}"
        max_fanout = max_fanout_cmd(platform)
        if modes:
            max_fanout_block = (
                openroad_corners.in_each_mode(corners, max_fanout) if max_fanout else ""
            )
            propagated_clocks = openroad_corners.in_each_mode(
                corners, _PROPAGATED_CLOCKS
            )
        else:
            max_fanout_block = f"{max_fanout}\n" if max_fanout else ""
            propagated_clocks = f"{_PROPAGATED_CLOCKS}\n"
        # Each corner's own SDC beside the primary's `<top>.routed.sdc`; without modes every corner's is the one shared mode.
        routed_corner_sdcs = ""
        for c in corners if multi_corner else []:
            if modes:
                routed_corner_sdcs += f"set_mode {c}\n"
            routed_corner_sdcs += (
                f"write_sdc     $OUT_DIR/${{DESIGN}}.{c}{ROUTED_SDC_SUFFIX}\n"
            )
        if modes:
            routed_corner_sdcs += f"set_mode {corners[0]}\n"
        hooks = self.pnr_cfg.get_hooks()
        root_taps_detach, root_taps_reattach = _cts_root_taps_tcl(
            self.pnr_cfg.get_cts_root_taps()
        )
        substitutions = {
            "pin_constraints_tcl": pin_constraints_tcl,
            "floorplan_pins_block": _floorplan_pins_block(fp),
            "place_pins_block": (
                _place_pins_block(fp)
                if fp.pad_ring is None
                else ""
                if terminals_before_grid
                else _pad_ring_terminals_block(fp, pdk)
            ),
            "pad_ring_block": _pad_ring_block(fp, pdk),
            "pad_ring_sites": _pad_ring_sites_block(pdk),
            **_header_substitutions(self.pnr_cfg, platform, netlist, self.artefact_dir),
            "read_liberty": read_liberty,
            "scenes_block": scenes_block,
            "read_sdc": read_sdc,
            "propagated_clocks": propagated_clocks,
            "routed_corner_sdcs": routed_corner_sdcs,
            "corner_reports": corner_reports,
            "clock_latency_reports": _clock_latency_tcl(
                self.pnr_cfg.get_clock_latency(),
                list(corner_libs),
                platform.get_sta_corner(),
                modes,
            ),
            "latch_borrow_reports": pnr_latch_borrow.report_tcl(
                list(corner_libs), modes
            ),
            "tie_cells_block": tie_cells_block,
            "tie_fanout_block": tie_fanout_block,
            "cts_buffer_options": cts_buffer_options,
            "place_density": f"{platform.get_placement_density():g}",
            "place_padding": str(platform.get_placement_padding()),
            "reference_hpwl_option": _reference_hpwl_option(platform),
            "routability_options": _routability_options(platform),
            "timing_driven_option": _timing_driven_option(platform),
            "macro_directives_block": _macro_directives_block(fp),
            "initialize_floorplan": _initialize_floorplan_tcl(
                fp,
                [b.ref.name for b in self._blocks if b.outline_die],
                self._ring_extent(),
            ),
            "outline_area_report": _outline_area_tcl(fp),
            # A `macro-placement` hook replaces RTL-MP inside the macro branch.
            "macro_place_block": (
                _macro_hook_block(fp, hooks["macro-placement"])
                if "macro-placement" in hooks
                else _macro_place_block(fp, platform)
            ),
            "keepout_check_block": keepout_check_block,
            "keepout_recheck_block": _keepout_recheck_block(keepout_check_block, hooks),
            "no_macros_block": _no_macros_block(fp),
            "blockages_block": blockages_block,
            "dont_use_block": dont_use_block,
            "dont_use_check_block": dont_use_check_block,
            # In the `session` piece, so every staged session's prelude sets it too.
            "keep_sizing_vt_block": _keep_sizing_vt_tcl(platform),
            "cts_dont_use_block": cts_dont_use_block,
            "cts_dont_use_restore_block": cts_dont_use_restore_block,
            "pdn_block": pdn_block,
            # Before the first `read_liberty`, as ORFS `PLATFORM_TCL`, so its `suppress_message` covers the Liberty reads.
            "platform_tcl_block": _hook_block(
                "Platform Tcl (platform-tcl)", pdk.get_platform_tcl()
            ),
            # After `read_sdc`, as ORFS `SET_RC_TCL`; every later parasitics estimate and CTS use it.
            "layer_rc_block": _hook_block(
                "Layer RC (layer-rc-tcl)", pdk.get_layer_rc_tcl()
            ),
            "make_tracks": make_tracks,
            # After macro placement and before the power grid, as ORFS `TAPCELL_TCL` or its `cut_rows`, so endcaps see the placed macros.
            "tapcell_block": _tapcell_block(
                "Tap and endcap cells (tapcell-tcl)", platform.get_tapcell_tcl()
            ),
            "threads_block": threads_block,
            "hook_procs_block": _hook_procs_block(hooks, self._mode),
            "hook_session_block": _session_hook_block(platform, hooks),
            "hook_after_floorplan_block": _run_hook_block("after-floorplan", hooks),
            "hook_after_pdn_block": _run_hook_block("after-pdn", hooks),
            "hook_after_pins_block": _run_hook_block("after-pins", hooks),
            "hook_after_global_placement_block": _run_hook_block(
                "after-global-placement", hooks
            ),
            "hook_after_repair_design_block": _run_hook_block(
                "after-repair-design", hooks
            ),
            "hook_before_cts_block": _before_cts_block(
                hooks,
                checkpoints=self._arms_checkpoints() and not self._staged,
                steps=_cts_repair_clock_inverters_tcl(platform) + root_taps_detach,
            ),
            "cts_root_taps_reattach_block": root_taps_reattach,
            "hook_before_repair_clock_nets_block": _run_hook_block(
                "before-repair-clock-nets", hooks
            ),
            "hook_after_cts_block": _run_hook_block("after-cts", hooks),
            "hook_after_cts_repair_block": _run_hook_block("after-cts-repair", hooks),
            "hook_after_global_route_block": _run_hook_block(
                "after-global-route", hooks
            ),
            "hook_after_global_route_repair_block": _run_hook_block(
                "after-global-route-repair", hooks
            ),
            "hook_before_detailed_route_block": _run_hook_block(
                "before-detailed-route", hooks
            ),
            "hook_after_extraction_block": (
                _after_extraction_block(
                    f"$OUT_DIR/${{DESIGN}}{ROUTED_SPEF_SUFFIX}", hooks
                )
                if rcx_rules
                else ""
            ),
            "hook_before_reports_block": _run_hook_block("before-reports", hooks),
            "hook_after_reports_block": _after_reports_block(hooks),
            **{
                f"hook_stage_end_{stage}_block": _stage_end_block(stage, hooks)
                for stage in PNR_STAGES
            },
            "rcx_block": rcx_block,
            "supply_ports_block": _supply_ports_block(),
            "final_parasitics": final_parasitics,
            "final_timing_block": final_timing,
            "harden_block": (
                pnr_abstract.harden_tcl(self.pnr_cfg.get_abstract())
                if self.pnr_cfg.get_harden()
                else ""
            ),
            "post_cts_repair": _post_cts_repair_tcl(
                platform,
                self._mode,
                self._ps_per_unit,
                _after_timing_repair_block(hooks, "post_cts"),
            ),
            "floorplan_setup_repair": _floorplan_setup_repair_tcl(platform, self._mode),
            "place_repair_design_options": (
                platform.get_placement_repair_design().options()
            ),
            "match_cell_footprint": _repair_command("", platform),
            "detailed_placement_optimization": _detailed_placement_optimization_tcl(
                platform
            ),
            "global_route_antenna_repair": _global_route_antenna_repair_tcl(
                platform, self._mode, platform.get_global_route()
            ),
            "detailed_route_antenna_repair": _detailed_route_antenna_repair_tcl(
                platform, self.pnr_cfg.get_detailed_route_verbose()
            ),
            "layer_adjustment": _layer_adjustment_tcl(platform),
            "global_route_cmd": _global_route_cmd(platform.get_global_route()),
            "grid_origin_guides": _grid_origin_guides_tcl(platform.get_global_route()),
            # `_mode_checkpoint_sdc_tcl` defines it with an SDC mode per corner.
            "failed_global_route_write_sdc": (
                "rb::ckpt::write_sdc" if self._mode_corners else "write_sdc"
            ),
            "global_route_repair": _with_rows(
                _global_route_repair_tcl(
                    platform.get_global_route_repair(),
                    self._mode,
                    self._ps_per_unit,
                    dpl_options["global_route"],
                    platform.get_global_route(),
                    timing=self._arms_checkpoints(),
                    platform=platform,
                    after_timing=_after_timing_repair_block(hooks, "global_route"),
                )
            ),
            "gp_blockages_create": gp_blocks.create,
            "gp_blockages_destroy": gp_blocks.destroy,
            **{
                f"{stage}_dpl_options": options
                for stage, options in dpl_options.items()
            },
            "macro_pin_limits_block": _macro_pin_limits_tcl(
                platform, dpl_options["place"]
            ),
            "detailed_route_verbose": str(self.pnr_cfg.get_detailed_route_verbose()),
            "cell_count_tag": _CELL_COUNT_TAG,
            "no_rows_tag": _NO_ROWS_TAG,
            "skip_global_placement": _no_rows_skip_tcl(
                "global placement, resize and legalization",
                "global_placement",
                checkpoints=self._arms_checkpoints() and not self._staged,
            ),
            "skip_cts": _no_rows_skip_tcl(
                "clock tree synthesis, its repairs and post-CTS timing repair",
                "clock_tree_synthesis",
                checkpoints=self._arms_checkpoints() and not self._staged,
            ),
            "electrical_tag": _ELECTRICAL_TAG,
            "path_fanout_reports": pnr_path_report.report_tcl(
                list(corner_libs),
                self.pnr_cfg.get_report_fanout_nets(),
                modes=bool(self._mode_corners),
            ),
            "buffer_ports_block": _buffer_ports_tcl(
                self.pnr_cfg.get_port_buffers(), platform.get_port_buffer()
            ),
            "free_port_buffers_block": _free_port_buffers_tcl(
                self.pnr_cfg.get_port_buffers()
            ),
            **_dont_touch_blocks(self.pnr_cfg.get_dont_touch()),
            "cts_clustering_option": _cts_clustering_option(platform),
            "cts_ndr_option": _cts_apply_ndr_option(platform),
            "cts_clock_nets_option": _cts_clock_nets_option(platform),
            "cts_insertion_delay_option": (
                "" if platform.get_cts_latency_balancing() else " -no_insertion_delay"
            ),
            "cts_obstruction_option": _cts_obstruction_option(
                platform, self._cts_has_no_obstruction_aware
            ),
            "cts_repair_clock_nets": _with_rows(_cts_repair_clock_nets_tcl(platform)),
            "max_fanout_block": max_fanout_block,
            "routing_layers": _routing_layers_tcl(platform),
            "extra_libs_lefs": extra_libs_lefs,
        }
        self._flow = pnr_stages.FlowTemplate(self._load_template())
        self._substitutions = substitutions
        self._gp_blocks = gp_blocks

    def _arms_checkpoints(self) -> bool:
        """Whether the run writes checkpoints, and so whether its scripts call the `rb::ckpt` procs.

        Decided by the config and options alone, never by the checkpoint run directory, which is allocated after a `--resume` check renders the scripts it compares.
        """
        return (
            self.pnr_cfg.get_checkpoints() is not None
            or self._staged
            or self.stop_after is not None
            or self._split
        )

    def _unbroken_checkpoint_block(self) -> str:
        """A one-session run's checkpoint block, bound to its checkpoint run directory, or "" when it writes no checkpoints. A run that continues in sessions after detailed route stops there, with the state the next session reads. With `stage-end` hooks the flow ends the detailed route itself, after them (see `_unbroken_marker`)."""
        if not self._arms_checkpoints():
            return ""
        return pnr_checkpoints.render_tcl_block(
            self._ckpt_run_dir,
            self.pnr_cfg.get_checkpoints() or (),
            order=self._stages,
            stop_after="detailed_route" if self._split else self.stop_after,
            state=pnr_checkpoints.SESSION_STATE if self._split else (),
            corners=self._timing_corners,
            scenes=bool(self._corners),
            modes=self._mode_corners,
            flow_ended=("detailed_route",) if self._flow_ends_detailed_route() else (),
        )

    def _render(self, text: str, substitutions: dict) -> str:
        for key, value in substitutions.items():
            text = text.replace("{{ " + key + " }}", str(value))
        leftover = re.findall(r"\{\{\s*@?/?[\w]+\s*\}\}", text)
        if leftover:
            raise RuntimeError(
                f"pnr flow template has unsubstituted placeholders: {leftover}"
            )
        return text

    def _unbroken_marker(self, marker: str) -> str:
        """A one-session run's text for a template marker: nothing, except that with checkpoints armed the global-route stage ends after any global-route repair, before the `before-detailed-route` hooks, and `place` is timed before the clocks are propagated, as a staged `place` session and its report time it (its checkpoint is written before the `before-cts` hooks and `repair_clock_inverters`, or on entering clock-tree synthesis without them). With `stage-end` hooks or detailed-route antenna repair the detailed route ends after them rather than on leaving `detailed_route`."""
        if not self._arms_checkpoints():
            return ""
        if marker == "cts":
            return "rb::ckpt::stage_timing place stage_end\n"
        if marker == "detailed_route":
            return "rb::ckpt::stage_end global_route\n"
        if marker == "finish" and self._flow_ends_detailed_route():
            return "rb::ckpt::stage_end detailed_route\n"
        return ""

    def _flow_ends_detailed_route(self) -> bool:
        """Whether a one-session run ends its detailed route itself, where the `finish` stage begins, rather than on leaving `detailed_route`: after its `stage-end` hooks, or after the antenna repair's detailed routes."""
        return (
            "stage-end" in self.pnr_cfg.get_hooks()
            or self._platform.get_detailed_route_antenna_repair()
        )

    def _run_stages(self) -> tuple[str, ...]:
        """The stages this run executes: from `--from` (or the start) through `--stop-after` (or `finish`)."""
        stages = self._stages
        first = stages.index(self.resume_from) if self.resume_from else 0
        last = stages.index(self.stop_after) if self.stop_after else len(stages) - 1
        return stages[first : last + 1]

    def _session_stages(self) -> tuple[str, ...]:
        """The stages rb runs as sessions of their own: every stage of a staged run, and the stages after detailed route of a one-session run with post-route repair."""
        stages = self._run_stages()
        if self._staged:
            return stages
        if self._split:
            return stages[stages.index("detailed_route") + 1 :]
        return ()

    def _sticky_legalizer_problem(self, platform, legalizer: dict) -> str | None:
        """Why `placement.legalizer` cannot be honoured in this run, or None: a stage set to negotiation after a stage set to diamond in the same session. `detailed_placement -use_diamond_legalizer` keeps diamond search for the rest of its session. Only a one-session run has such stages, and its post-route rounds are sessions of their own; its global-route stage legalizes only with a global-route repair."""
        if self._staged:
            return None
        legalizes = {"place", "cts"}
        if (
            platform.get_global_route_repair() is not None
            and self._mode is not PnrMode.PROBE
        ):
            legalizes.add("global_route")
        diamond = None
        for stage in self._run_stages():
            if stage not in legalizes:
                continue
            engine = legalizer.get(stage)
            if engine == Legalizer.DIAMOND and diamond is None:
                diamond = stage
            elif engine == Legalizer.NEGOTIATION and diamond is not None:
                return (
                    f"placement.legalizer sets {stage} to negotiation after "
                    f"{diamond} to diamond, but they run in one OpenROAD session, "
                    "where detailed_placement keeps diamond search once "
                    "-use_diamond_legalizer is passed; set stages: true to run "
                    "each stage in its own session"
                )
        return None

    def _predecessor(self, stage: str) -> str | None:
        return pnr_stages.predecessor(stage, self._stages)

    def _pred_dir(self, stage: str, run_dir: str) -> str | None:
        """The directory a staged session reads its predecessor's checkpoint from."""
        if stage == "floorplan":
            return None
        source = self._resume_source
        if source is not None and stage == source.from_stage:
            return source.pred_dir
        return run_dir

    def _session_substitutions(
        self, stage: str, run_dir: str, session: str = "staged run"
    ) -> dict:
        """The template substitutions of a session of `stage` bound to `run_dir`: the flow's, with that session's checkpoint block, in a dispatched run its stage job's threads, and before `finish` the hook-command tracer."""
        substitutions = {
            **self._substitutions,
            "checkpoint_block": pnr_checkpoints.render_staged_block(
                stage,
                run_dir,
                self._pred_dir(stage, run_dir),
                session=session,
                corners=self._timing_corners,
                scenes=bool(self._corners),
                modes=self._mode_corners,
            ),
        }
        if self._dispatch is not None:
            substitutions["threads_block"] = _threads_block(self._stage_threads(stage))
        return _with_hook_tracer(substitutions) if stage != "finish" else substitutions

    def _prelude(self, stage: str, read_tcl: str) -> list[str]:
        """The start of a session of `stage` after `floorplan`: the template head, `read_tcl` opening the database it starts from, and what a database does not keep.

        That is the header variables, threads, `platform-tcl`, Liberty and LEF, then the database, SDC and saved globals, max fanout, layer RC, don't-use cells, `keep-sizing-vt` and `session` hooks; the flow's design variables; the detailed-placement options; propagated clocks after CTS; the routing layers after global routing; for detailed routing, the global route's segments; and, for `finish`, a fanout check.
        """
        flow = self._flow
        parts = [
            flow.head(),
            read_tcl,
            flow.piece("session"),
            flow.piece("design"),
        ]
        if pnr_stages.after(stage, "place"):
            parts.append(self._gp_blocks.session)
        if pnr_stages.after(stage, "cts"):
            parts.append(flow.piece("clocks"))
        if pnr_stages.after(stage, "global_route"):
            parts.append(flow.piece("layers"))
        if stage == "detailed_route":
            parts.append(_read_global_route_tcl(self._predecessor(stage)))
        if stage == "finish":
            parts.append(_FANOUT_CHECK_TCL)
        return parts

    def _stage_script(self, stage: str, run_dir: str | None = None) -> str:
        """Return one staged session's script: rb's prelude (see `_prelude`), then the stage's part of the flow, then its checkpoint. Every session takes its guides from its database, and `finish` its global route too. `run_dir` is the run directory the script binds, this run's by default.

        For `post_route_repair` it is the record of the stage's sessions (see `_post_route_record`).
        """
        if run_dir is None:
            run_dir = self._ckpt_run_dir
        if stage == POST_ROUTE_REPAIR_STAGE:
            return self._post_route_record(run_dir)
        flow = self._flow
        substitutions = self._session_substitutions(stage, run_dir)
        if stage == "floorplan":
            parts = [flow.head(), flow.piece("load"), flow.piece("session")]
        else:
            parts = self._prelude(stage, _read_checkpoint_tcl(self._predecessor(stage)))
        parts.append(flow.body(stage))
        if stage != "finish":
            parts.append(
                f"\nrb::ckpt::stage_end {stage}\n"
                f'puts "{_STAGE_DONE_MARKER}{_checkpoint_name(stage)}"\n'
            )
            parts.append(
                _stage_report_tcl(
                    stage,
                    substitutions["corner_reports"],
                    substitutions["outline_area_report"],
                )
                if stage == self.stop_after
                else "exit 0\n"
            )
        return self._render("".join(parts), substitutions)

    def _round_source(self, round_: int) -> str:
        """The prelude lines that open round `round_`'s database: the detailed route's checkpoint for round 0, the files `run_post_route_repair` renamed round `round_`'s checkpoint to after it."""
        if round_ == 0:
            return _read_checkpoint_tcl(self._predecessor(POST_ROUTE_REPAIR_STAGE))
        return _read_checkpoint_tcl(
            POST_ROUTE_REPAIR_STAGE,
            "RB_RUN_DIR",
            _post_route_file(f".r{round_}"),
        )

    def _extract_tcl(self, spef: str) -> str:
        """OpenRCX extraction into `spef` in the run directory, then the `after-extraction` hooks, then the SPEF read back once per corner: in-session extraction does not annotate timing, and one SPEF read shared by several corners keeps the first corner's reduced parasitics for all."""
        path = f"[file join $RB_RUN_DIR {spef}]"
        return (
            _rcx_wires_tcl() + "rb::rcx_wires::keep\n"
            "define_process_corner -ext_model_index 0 X\n"
            f"extract_parasitics -ext_model_file {self._rcx_rules}\n"
            f"write_spef {path}\n"
            "rb::rcx_wires::restore\n"
            + _after_extraction_block(path, self.pnr_cfg.get_hooks())
            + self._read_spef_tcl(path)
        )

    def _read_spef_tcl(self, path: str) -> str:
        if self._corners:
            return "".join(f"read_spef -corner {c} {path}\n" for c in self._corners)
        return f"read_spef {path}\n"

    def _eco_hold_snapshot_tcl(self, path: str) -> str:
        """`rb::eco::hold::snapshot` with the reads `_read_spef_tcl` makes of `path`: each corner's parasitics name and the file, or `""` and the file without corners."""
        names = self._corners or [""]
        reads = " ".join(f"{{{name}}} {path}" for name in names)
        return f"rb::eco::hold::snapshot [list {reads}]\n"

    def _gates(self) -> tuple[str, ...]:
        """The gates that fail a routed run, in `SIGNOFF_GATES` order: `signoff.fail-on`, with `electrical` for `fail-on-electrical: true`."""
        return effective_gates(self._signoff, self.pnr_cfg.get_fail_on_electrical())

    def _gates_electrical(self) -> bool:
        """Whether the run fails on electrical violators in its routed design (`fail-on-electrical`, or `electrical` in `signoff.fail-on`)."""
        return "electrical" in self._gates()

    def _judged_corners(self) -> dict | None:
        """The corners the post-route rounds judge each side at, `{"setup": [...], "hold": [...]}`, on a multi-corner run that sets `signoff:`; else None, and they judge every corner."""
        if self._signoff is None or not self._corners:
            return None
        return {
            "setup": list(self._signoff.setup_corners),
            "hold": list(self._signoff.hold_corners),
        }

    def _counts_electrical(self) -> bool:
        """Whether each post-route repair round counts its electrical violators: when the run gates on them or sets `electrical-repair`."""
        return (
            self._gates_electrical() or self._post_route.electrical_repair is not None
        )

    def _electrical_round(self) -> int | None:
        """The number of the post-route electrical round, after the last of `rounds`, or None without `electrical-repair`."""
        if self._post_route.electrical_repair is None:
            return None
        return self._post_route.rounds + 1

    def _round_title(self, round_: int) -> str:
        title = f"Post-route repair round {round_}"
        if round_ == self._electrical_round():
            title += " (electrical)"
        return title

    def _post_route_extract_script(self, round_: int, run_dir: str) -> str:
        """Round `round_`'s extraction session, bound to `run_dir`: extract round `round_`'s database (the detailed route's for round 0) and time every corner on the result, to a tenth of a picosecond on a nanosecond library. When the run counts electrical violators (`_counts_electrical`), it counts them too (`_round_electrical_tcl`)."""
        title = self._round_title(round_)
        parts = self._prelude(POST_ROUTE_REPAIR_STAGE, self._round_source(round_))
        parts += [
            f'\nputs ">>> {title}: extraction"\n',
            self._extract_tcl(_post_route_file(f".r{round_}.spef")),
            f"rb::ckpt::timing_event {POST_ROUTE_REPAIR_STAGE} round extracted {round_}\n",
            self._judged_note() if round_ == 0 else "",
            f'puts "{_ROUND_TIMING_MARKER}{round_}"\n',
            "set ::sta_report_default_digits 4\n",
            "report_worst_slack -max\n",
            "report_worst_slack -min\n",
            "report_tns\n",
            f"report_tns -min{self._substitutions['corner_reports']}\n",
            _round_electrical_tcl(self._corners) if self._counts_electrical() else "",
            self._unseen_tcl() if round_ == self._electrical_round() else "",
            f'puts "{_ROUND_DONE_MARKER}{round_} extraction"\n',
            "exit 0\n",
        ]
        return self._render(
            "".join(parts),
            self._session_substitutions(
                POST_ROUTE_REPAIR_STAGE, run_dir, f"round {round_}: extraction"
            ),
        )

    def _unseen_tcl(self) -> str:
        """The end of the electrical round's extraction: print each max-slew and max-capacitance violator left on the extracted parasitics that is within its limit less the round's margin on the placement estimate at the round's signal wire RC (`electrical_unseen.tcl`). Each is judged by the same check at the scene where its extracted violation is worst. It leaves out the violators `repair_design` skips whatever the parasitics: ports, and pins on constant-driven, clock, dont_touch, special or abutment nets.

        `repair_design` finds violators on the SPEF but sizes its buffering on Steiner trees at that RC, so it leaves such a net as it is. Moving the round to detailed-routing parasitics instead would build buffer trees from global routes rebuilt from the guides (RSZ-0074). It runs last, since it replaces the session's parasitics with the estimate, and a failure only prints a line.
        """
        design = self._post_route.electrical_design()
        margins = " ".join(
            _fmt_number(m or 0.0) for m in (design.slew_margin, design.cap_margin)
        )
        parts = [
            files(_TEMPLATE_PACKAGE).joinpath(name).read_text()
            for name in (_CHECK_REPORTS_FILE, _ELECTRICAL_UNSEEN_FILE)
        ]
        apply = ""
        if design.wire_rc is not None:
            parts.append(files(_TEMPLATE_PACKAGE).joinpath(_WIRE_RC_FILE).read_text())
            apply = f"  rb::rc::apply {{{_wire_rc_spec(design.wire_rc)}}}\n"
        parts.append(
            "if {[catch {\n"
            f"{apply}"
            f"  rb::unseen::report {_UNSEEN_TAG} {margins}\n"
            '} rb_err]} { puts "rb: unseen electrical violators not listed: $rb_err" }\n'
        )
        return "".join(parts)

    def _judged_note(self) -> str:
        """The line round 0's extraction prints naming the corners the rounds judge each side at, when `_judged_corners` restricts them; else "". It makes those corners part of the stage's script identity for `--resume`."""
        judged = self._judged_corners()
        if judged is None:
            return ""
        return (
            'puts ">>> Post-route repair: the rounds judge setup at '
            f'{" ".join(judged["setup"])}, hold at {" ".join(judged["hold"])}"\n'
        )

    def _post_route_repair_script(self, round_: int, run_dir: str) -> str:
        """Round `round_`'s repair session, bound to `run_dir`: repair round `round_ - 1`'s database on its SPEF, with the `after-timing-repair` hooks after its `repair_timing` calls, legalize inside an incremental global route, connect the supply pins of the cells the repair added, run the `before-detailed-route` hooks and connect again, route in detail, repair antennas as the flow does after its detailed route (`_round_antenna_repair_tcl`), run the `stage-end` hooks and write the stage's checkpoint, which keeps the round's `drt_antennas.rpt`.

        The rounds work on the unfilled database; `finish` fills after the last. Each round starts with `remove_fillers`, which removes every CORE_SPACER instance that is not LOCKED, spacers a hook placed included. A repair in the session that routed fails detailed routing (DRT-0218), so each round is a fresh session that reads the routed database.

        With `reroute: eco` the session keeps the routed database's wires. It removes the fillers first, since each instance `remove_fillers` destroys disconnects its pins and leaves their nets' parasitics invalid (EST-0104 in the first repair), then estimates placement parasitics and reads the SPEF over them, opens an incremental global route and runs the repairs in `rb::eco::repair` (`eco_repair.tcl`), which makes `design_is_routed` answer 0 for them alone: `repair_timing` then keeps the placement source instead of switching to detailed-routing parasitics, times the nets it does not change on the SPEF and the nets it changes on Steiner trees, and opens no incremental route of its own, so the session's one sees each netlist change once. After the SPEF read `rb::eco::hold::snapshot` records each net's pins, and after each hold repair call `rb::eco::hold::restore` puts every net whose pins are unchanged back on the SPEF (`restore_hold` of `_repair_steps_tcl`). Legalizing closes that route, which reroutes only the changed nets, and the detailed route keeps every other net's wires. On detailed-routing parasitics the repairs would build buffer trees from the global routes a fresh session rebuilds from the guides, which can miss pins (RSZ-0074), and a second incremental route open around them delivers each change twice (GRT-0229 on a later rip-up).

        With `reroute: full` it removes the detailed route and routes globally first, then reads the SPEF over the global-route estimate; the repairs run before `global_route -start_incremental`, in ORFS order, since `repair_timing` on global-route parasitics opens its own incremental route. Its detailed route routes every net again.

        The electrical round (`electrical-repair`) runs `repair_design` at its margins and `repair-design.wire-rc` on the database and SPEF `run_post_route_repair` links as `POST_ROUTE_ELECTRICAL_SOURCE`, the best round's; when the block repairs a timing side, setup and hold repair follow at the block's margins and `timing-wire-rc`, then `repair_design` again, so clearing the violators does not hand back a timing failure.
        """
        repair = self._post_route
        design = repair.repair_design
        setup, hold = repair.margins(round_)
        title = self._round_title(round_)
        gr = self._platform.get_global_route()
        after_timing = _after_timing_repair_block(
            self.pnr_cfg.get_hooks(), "post_route", round_
        )
        if round_ == self._electrical_round():
            # On the best round's database (`run_post_route_repair`), at the block's own margins.
            design = repair.electrical_design()
            setup, hold = repair.margins(1)
            source = _read_checkpoint_tcl(
                POST_ROUTE_REPAIR_STAGE, "RB_RUN_DIR", POST_ROUTE_ELECTRICAL_SOURCE
            )
            spef_name = f"{POST_ROUTE_ELECTRICAL_SOURCE}.spef"
            heading = f"{title}: repair on the best round's extracted parasitics"
        else:
            source = self._round_source(round_ - 1)
            spef_name = _post_route_file(f".r{round_ - 1}.spef")
            heading = f"{title} of {repair.rounds}: repair on extracted parasitics"
        spef_path = f"[file join $RB_RUN_DIR {spef_name}]"
        spef = self._read_spef_tcl(spef_path)
        parts = self._prelude(POST_ROUTE_REPAIR_STAGE, source)
        parts.append(f'\nputs ">>> {heading} (reroute {repair.reroute.value})"\n')
        eco = repair.reroute is PostRouteReroute.ECO
        legalize = (
            None if eco else _legalize_tcl("{{ post_route_repair_dpl_options }}", gr)
        )
        steps = _repair_steps_tcl(
            title,
            design,
            setup,
            hold,
            self._ps_per_unit,
            legalize,
            self._platform,
            after_timing=after_timing,
            max_buffer_percent=repair.max_buffer_percent,
            restore_hold=eco,
            timing_wire_rc=repair.timing_wire_rc,
            setup_calls=self._platform.get_setup_repair_calls(),
            stage=POST_ROUTE_REPAIR_STAGE,
            round_=round_,
        )
        if "rb::rc::" in steps:
            parts.append(files(_TEMPLATE_PACKAGE).joinpath(_WIRE_RC_FILE).read_text())
        parts.append(_setup_repair_procs(steps))
        if not eco:
            parts += [
                "remove_fillers\n",
                "[ord::get_db_block] destroyNetWires\n",
                f'puts ">>> {title}: global route"\n',
                _global_route_cmd(gr),
                "estimate_parasitics -global_routing\n",
                spef,
                steps,
                legalize,
            ]
        else:
            hold_procs = _eco_hold_procs(steps)
            parts += [
                files(_TEMPLATE_PACKAGE).joinpath(_ECO_REPAIR_FILE).read_text(),
                hold_procs,
                "remove_fillers\n",
                "estimate_parasitics -placement\n",
                spef,
                self._eco_hold_snapshot_tcl(spef_path) if hold_procs else "",
                _start_incremental_cmd(gr),
                f"rb::eco::repair {round_} {{\n{steps}}}\n",
                "detailed_placement{{ post_route_repair_dpl_options }}\n",
                "check_placement -verbose\n",
                _end_incremental_cmd(gr),
            ]
        parts += [
            _grid_origin_guides_tcl(gr),
            "rb::global_connect\n",
            "{{ hook_before_detailed_route_block }}",
            "# Again for cells a before-detailed-route hook added.\n",
            "rb::global_connect\n",
            f'puts ">>> {title}: detailed route"\n',
            # So the round's DRC count is its own route's.
            "file delete -force $OUT_DIR/route.drc.rpt\n",
            _DETAILED_ROUTE_CMD,
            self._round_antenna_repair_tcl(),
            "{{ hook_stage_end_post_route_repair_block }}",
            f"\nrb::ckpt::stage_end {POST_ROUTE_REPAIR_STAGE}\n",
            f'puts "{_ROUND_DONE_MARKER}{round_} repair"\n',
            "exit 0\n",
        ]
        return self._render(
            "".join(parts),
            self._session_substitutions(
                POST_ROUTE_REPAIR_STAGE,
                run_dir,
                f"round {round_}: "
                + ("electrical " if round_ == self._electrical_round() else "")
                + "repair",
            ),
        )

    def _round_antenna_repair_tcl(self) -> str:
        """A repair round's antenna repair after its detailed route, as the flow's after its own (`_detailed_route_antenna_repair_tcl`), then the supply connections of the diodes it added; `""` when `detailed-route-antenna-repair` is false."""
        repair = _detailed_route_antenna_repair_tcl(
            self._platform, self.pnr_cfg.get_detailed_route_verbose()
        )
        return repair + "rb::global_connect\n" if repair else ""

    def _hints(self, log_text: str) -> str:
        """What to change, appended to a failed run's description: the `eco` hint (`_eco_hint`) and the wire-RC hint (`_no_wire_rc_hint`), each `""` when it does not apply."""
        return self._eco_hint(log_text) + _no_wire_rc_hint(log_text)

    def _eco_hint(self, log_text: str) -> str:
        """What to change when the post-route repair session that failed the run, the last one in `log_text`, is an `eco` round's repair that failed RSZ-0074, else "".

        An eco round's repairs build buffer trees from Steiner trees while `rb::eco::repair` can override `design_is_routed`; where it cannot (`pnr.post_route_eco_unguarded`), they build them from the global routes a fresh session rebuilds from the routed database's guides, which can miss pins.
        """
        repair = self._post_route
        if (
            repair is None
            or repair.reroute is not PostRouteReroute.ECO
            or self._failed_stage != _checkpoint_name(POST_ROUTE_REPAIR_STAGE)
        ):
            return ""
        label, session = _last_session(log_text)
        if not label.endswith(" repair") or "[ERROR RSZ-0074]" not in session:
            return ""
        return f"; {_ECO_HINT}"

    def _post_route_report_script(self, run_dir: str) -> str:
        """The session a `--stop-after post_route_repair` run ends with: the stage report, timed on the extracted stage checkpoint."""
        parts = self._prelude(
            POST_ROUTE_REPAIR_STAGE,
            _read_checkpoint_tcl(POST_ROUTE_REPAIR_STAGE, "RB_RUN_DIR"),
        )
        parts += [
            "\n",
            self._extract_tcl(_post_route_file(".spef")),
            _stage_report_tcl(
                POST_ROUTE_REPAIR_STAGE,
                self._substitutions["corner_reports"],
                self._substitutions["outline_area_report"],
            ),
        ]
        return self._render(
            "".join(parts),
            self._session_substitutions(
                POST_ROUTE_REPAIR_STAGE, run_dir, "stage report"
            ),
        )

    def _post_route_scripts(self, run_dir: str) -> list[tuple[str, str]]:
        """Every session the post-route repair may run, bound to `run_dir`, as (file name, script) in order: round 0's extraction, then each round's repair and extraction, the electrical round's last."""
        scripts = [
            (
                _post_route_file(".r0.extract.tcl"),
                self._post_route_extract_script(0, run_dir),
            )
        ]
        last = self._electrical_round() or self._post_route.rounds
        for round_ in range(1, last + 1):
            scripts += [
                (
                    _post_route_file(f".r{round_}.repair.tcl"),
                    self._post_route_repair_script(round_, run_dir),
                ),
                (
                    _post_route_file(f".r{round_}.extract.tcl"),
                    self._post_route_extract_script(round_, run_dir),
                ),
            ]
        return scripts

    def _post_route_record(self, run_dir: str) -> str:
        """The post-route repair stage's record, bound to `run_dir`: every session it may run, the sessions after the first without the header and threads they share with it. Its identity is the stage's script identity for `--resume`."""
        scripts = self._post_route_scripts(run_dir)
        return (
            "# rb pnr post-route repair: rb runs these sessions in order and stops "
            "once a clean round meets timing or does not improve on the best; each "
            "starts with the first one's header and threads.\n"
            + "".join(
                f"\n# ---- {name} ----\n"
                + (text if index == 0 else pnr_stages.session_body(text))
                for index, (name, text) in enumerate(scripts)
            )
        )

    def _write_stage_scripts(self, stage: str) -> str:
        """Write `stage`'s session scripts into the checkpoint run directory and return its text for the `pnr.tcl` record."""
        name = f"{_checkpoint_name(stage)}.tcl"
        text = self._stage_script(stage)
        Path(self._ckpt_run_dir, name).write_text(text)
        record = f"\n# ---- {name} ----\n{text}"
        if stage == POST_ROUTE_REPAIR_STAGE:
            for session, script in self._post_route_scripts(self._ckpt_run_dir):
                Path(self._ckpt_run_dir, session).write_text(script)
            report = None
            if self.stop_after == POST_ROUTE_REPAIR_STAGE:
                report = _post_route_file(".report.tcl")
                script = self._post_route_report_script(self._ckpt_run_dir)
                Path(self._ckpt_run_dir, report).write_text(script)
                record += f"\n# ---- {report} ----\n{script}"
            Path(self._ckpt_run_dir, POST_ROUTE_PLAN).write_text(
                json.dumps(self._post_route_plan(report), indent=2) + "\n"
            )
        return record

    def _post_route_plan(self, report: str | None) -> dict:
        """What `run_post_route_repair` reads besides the scripts: round 0's extraction, each later round's scripts and margins, the electrical round's scripts, whether the run gates on electrical violators, the report session, how to read timing, the artefact directory with the router reports, the reroute, and the detailed route's checkpoint, which is round 0's database."""
        repair = self._post_route
        rounds = []
        for round_ in range(1, repair.rounds + 1):
            setup, hold = repair.margins(round_)
            rounds.append(
                {
                    "round": round_,
                    "repair": _post_route_file(f".r{round_}.repair.tcl"),
                    "extract": _post_route_file(f".r{round_}.extract.tcl"),
                    "setup_margin_ns": setup,
                    "hold_margin_ns": hold,
                }
            )
        source = self._predecessor(POST_ROUTE_REPAIR_STAGE)
        electrical = self._electrical_round()
        return {
            "extract": _post_route_file(".r0.extract.tcl"),
            "rounds": rounds,
            # Each only when set, so a plan without them is as before.
            **(
                {
                    "electrical": {
                        "round": electrical,
                        "repair": _post_route_file(f".r{electrical}.repair.tcl"),
                        "extract": _post_route_file(f".r{electrical}.extract.tcl"),
                        "setup_margin_ns": repair.margins(1)[0],
                        "hold_margin_ns": repair.margins(1)[1],
                    }
                }
                if electrical is not None
                else {}
            ),
            **({"gate_electrical": True} if self._gates_electrical() else {}),
            **({"repairs_design": True} if repair.repair_design is not None else {}),
            **(
                {"judged": judged}
                if (judged := self._judged_corners()) is not None
                else {}
            ),
            "sides": list(repair.sides()),
            "report": report,
            "ps_per_unit": self._ps_per_unit,
            "corners": list(self._corners),
            "out_dir": self.artefact_dir,
            "reroute": repair.reroute.value,
            "carry": {
                "dir": self._pred_dir(POST_ROUTE_REPAIR_STAGE, self._ckpt_run_dir),
                "stage": source,
                "name": _checkpoint_name(source),
                "design": self.pnr_cfg.resolve_synth_cfg().get_top(),
            },
        }

    def _emit_scripts(self) -> str:
        """Write the scripts OpenROAD runs (see `_write_script`) and return the path of `pnr.tcl`.

        A one-session run with post-route repair runs `pnr.tcl` through detailed route, then the later stages' scripts from the checkpoint run directory. Its `pnr.tcl` records those after the `exit` that ends the first session, so it holds the whole flow, as a staged run's does (`rb power` reads it for the `write_spef` that vouches for the routed SPEF).
        """
        script_path = self._script_path()
        if not self._staged:
            stop = self.stop_after
            if self._split:
                text = (
                    self._flow.through("detailed_route", self._unbroken_marker)
                    + "\nrb::ckpt::stage_end detailed_route stop\n"
                    + f'puts "{_STAGE_DONE_MARKER}{_checkpoint_name("detailed_route")}"\n'
                    + "exit 0\n"
                )
            elif stop is None:
                text = self._flow.whole(self._unbroken_marker)
            else:
                text = (
                    self._flow.through(stop, self._unbroken_marker)
                    + f"\nrb::ckpt::stage_end {stop} stop\n"
                    + _stage_report_tcl(
                        stop,
                        self._substitutions["corner_reports"],
                        self._substitutions["outline_area_report"],
                    )
                )
            substitutions = {
                **self._substitutions,
                "checkpoint_block": self._unbroken_checkpoint_block(),
            }
            text = self._render(
                text,
                _with_hook_tracer(substitutions) if self._split else substitutions,
            )
            records = [self._write_stage_scripts(s) for s in self._session_stages()]
            if records:
                text += (
                    "\n# rb pnr: after the session above exits, rb runs each session "
                    "below as its own OpenROAD session.\n" + "".join(records)
                )
            Path(script_path).write_text(text)
            return script_path
        record = [
            "# rb pnr staged run: each stage below ran as its own OpenROAD session.\n"
        ]
        for entry in self._resume_source.chain if self._resume_source else []:
            path = (entry.get("script") or {}).get("path")
            try:
                text = Path(path).read_text()
            except (OSError, TypeError):
                text = f"# not readable: {path}\n"
            record.append(
                f"\n# ---- {os.path.basename(str(path))} (inherited) ----\n{text}"
            )
        for stage in self._run_stages():
            record.append(self._write_stage_scripts(stage))
        Path(script_path).write_text("".join(record))
        return script_path

    def _chain_records(self) -> list[dict]:
        """The sessions rb runs, in order, for the manifest: script (with its identity) and log of each, inherited ones first."""
        records = list(self._resume_source.chain) if self._resume_source else []
        run_id = os.path.basename(self._ckpt_run_dir)
        for stage in self._session_stages():
            name = _checkpoint_name(stage)
            script = os.path.join(self._ckpt_run_dir, f"{name}.tcl")
            fingerprint = _file_fingerprint(script) or {}
            fingerprint["identity"] = pnr_stages.script_identity(
                Path(script).read_text()
            )
            records.append(
                {
                    "stage": stage,
                    "index": pnr_checkpoints.STAGE_INDEX[stage],
                    "run_id": run_id,
                    "script": fingerprint,
                    "log": {"path": os.path.join(self._ckpt_run_dir, f"{name}.log")},
                }
            )
        return records

    def _parse_area_um2(self, log_text: str) -> float | None:
        m = re.search(r"^Design area\s+([\d.]+)\s+um\^2", log_text, re.MULTILINE)
        return float(m.group(1)) if m else None

    def _parse_cell_count(self, log_text: str) -> int | None:
        """The input netlist's instance count: the floorplan's first `Number of instances:` line, before any cell the flow adds."""
        m = re.search(r"Number of instances:\s+(\d+)", log_text)
        return int(m.group(1)) if m else None

    def _parse_routed_cell_counts(self, log_text: str) -> tuple[int | None, int | None]:
        """Return `(routed, physical)` from the final reports' tagged count, or `(None, None)` when absent."""
        m = _CELL_COUNT_RE.search(log_text)
        if not m:
            return None, None
        return int(m.group(1)), int(m.group(2))

    def _parse_electrical(self, log_text: str) -> dict:
        """Return the final reports' max-slew, max-capacitance and max-fanout violator counts as result fields.

        A check whose count was not printed, as on an OpenROAD without the `sta::` counter, is left out.
        """
        fields = {}
        for m in _ELECTRICAL_RE.finditer(log_text):
            fields[_ELECTRICAL_FIELDS[m.group(1)][0]] = int(m.group(2))
        return fields

    def _path_fanout_fields(self, final: str) -> dict:
        """Write `worst_paths.rpt` and `fanout.rpt` from the final reports and return their result fields; see `pnr_path_report`.

        The reports never change a verdict: when they cannot be written, `pnr.path_report_failed` warns and their fields are left out.
        """
        try:
            return pnr_path_report.write_reports(
                self.artefact_dir,
                pnr_path_report.parse(final),
                self._openroad_netlist or self._resolve_netlist_path(),
                self.pnr_cfg.resolve_synth_cfg().get_top(),
                self.pnr_cfg.get_report_fanout_nets(),
            )
        except Exception as e:  # noqa: BLE001 - a report must not fail a routed run
            log_event(
                logger,
                logging.WARNING,
                "pnr.path_report_failed",
                pnr=self.pnr_cfg.get_name(),
                error=f"{type(e).__name__}: {e}",
            )
            return {}

    def _macro_pin_limits_fields(self, log_text: str) -> dict:
        """Return the macro pin-limit step's counts as result fields, or `{}` when the step did not run; warn `pnr.macro_pin_limits_unmet` when a pin is unmet.

        `macro_pin_buffered_count` is the macro pins the step buffered; `macro_pin_unmet_count` those it left over their limit less the margin, judged on placement parasitics. A staged run's `pnr.log` holds the `place` stage's log, inherited or not, so a resumed run reports them too.
        """
        m = _MACRO_PIN_LIMITS_RE.search(log_text)
        if not m:
            return {}
        buffered, unmet = int(m.group(1)), int(m.group(2))
        if unmet:
            log_event(
                logger,
                logging.WARNING,
                "pnr.macro_pin_limits_unmet",
                pnr=self.pnr_cfg.get_name(),
                unmet=unmet,
                buffered=buffered,
                log=self._log_path(),
            )
        return {"macro_pin_buffered_count": buffered, "macro_pin_unmet_count": unmet}

    def _cts_root_taps_fields(self, log_text: str) -> dict:
        """Return `cts_root_taps`, each tap the run put back on its root net after CTS with that net, or `{}` when none was. A staged run's `pnr.log` holds the `cts` stage's log, inherited or not."""
        taps = {pin: net for pin, net in _CTS_ROOT_TAP_RE.findall(log_text)}
        if not taps:
            return {}
        return {"cts_root_taps": [{"pin": p, "net": n} for p, n in taps.items()]}

    def _clock_latency_fields(self, platform, final: str) -> dict:
        """Return `clock_latency`, each group's late clock arrival at its sinks from the final reports, or `{}` without groups.

        A group's `min_ps`, `max_ps` and `mean_ps` are those at the platform's primary corner, and `corners` has each corner's. With `tolerance-ps`, `within_tolerance` says whether every sink is within it of `target-ps` at the primary corner. Warns `pnr.clock_latency_unclocked` for a group with a sink no clock reaches, or no sink, and `pnr.clock_latency_off_target` for one outside its tolerance.
        """
        groups = self.pnr_cfg.get_clock_latency()
        if not groups:
            return {}
        ps = self._ps_per_unit

        def _ps(value: str) -> float | None:
            try:
                return float(value) * ps
            except ValueError:
                return None

        rows: dict[str, dict[str, tuple]] = {}
        for name, corner, sinks, timed, low, high, mean in _CLOCK_LATENCY_RE.findall(
            final
        ):
            rows.setdefault(name, {})[corner] = (
                int(sinks),
                int(timed),
                _ps(low),
                _ps(high),
                _ps(mean),
            )
        primary = platform.get_sta_corner()
        out = {}
        for group in groups:
            measured = rows.get(group.name)
            if not measured:
                continue
            first = measured.get(primary) or next(iter(measured.values()))
            sinks, timed, low, high, mean = first
            record = {
                "sinks": sinks,
                "timed_sinks": timed,
                "min_ps": low,
                "max_ps": high,
                "mean_ps": mean,
                "target_ps": group.target_ps,
                "tolerance_ps": group.tolerance_ps,
                "corners": {
                    corner: {"min_ps": c_low, "max_ps": c_high, "mean_ps": c_mean}
                    for corner, (_s, _t, c_low, c_high, c_mean) in measured.items()
                },
            }
            if timed < sinks or not sinks:
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.clock_latency_unclocked",
                    pnr=self.pnr_cfg.get_name(),
                    group=group.name,
                    sinks=sinks,
                    timed=timed,
                )
            if group.tolerance_ps is not None and low is not None:
                within = (
                    abs(low - group.target_ps) <= group.tolerance_ps
                    and abs(high - group.target_ps) <= group.tolerance_ps
                )
                record["within_tolerance"] = within
                if not within:
                    log_event(
                        logger,
                        logging.WARNING,
                        "pnr.clock_latency_off_target",
                        pnr=self.pnr_cfg.get_name(),
                        group=group.name,
                        corner=primary,
                        min_ps=low,
                        max_ps=high,
                        target_ps=group.target_ps,
                        tolerance_ps=group.tolerance_ps,
                    )
            out[group.name] = record
        return {"clock_latency": out} if out else {}

    def _latch_borrow_fields(self, platform, final: str) -> dict:
        """Return `latch_borrow_margin_ps` and `latch_borrow` from the latch borrow report, or `{}` for a design without latches.

        `latch_borrow_margin_ps` is the smallest margin over every latch data pin and corner, in ps: how much later the data could arrive before the latch's setup check fails, which a borrowing latch's slack of 0 does not show. `latch_borrow` has that `margin_ps`, its `endpoint` and `corner`, that corner's `pins` (latch data pins), `endpoints` (the pins whose setup checks were read; fewer when a pin is unconstrained) and `borrowing` (those with a check that borrows), `complete`, false when a corner was not reported, and `corners` with each corner's. Warns `pnr.latch_borrow_unavailable` when the design has latches and the report cannot be read.
        """
        primary = platform.get_sta_corner()
        reported = {
            primary if corner == pnr_latch_borrow.SINGLE_CORNER else corner: pins
            for corner, pins in pnr_latch_borrow.reported_corners(final).items()
        }
        failed = pnr_latch_borrow.unavailable(final)
        if not reported and not failed:
            return {}
        path = os.path.join(self.artefact_dir, pnr_latch_borrow.REPORT)
        checks: dict = {}
        if reported:
            try:
                with open(path) as f:
                    checks = {
                        primary
                        if corner == pnr_latch_borrow.SINGLE_CORNER
                        else corner: c
                        for corner, c in pnr_latch_borrow.parse(f.read()).items()
                    }
            except OSError as exc:
                # Without the file no corner's count is known.
                reported = {}
                failed = [str(exc), *failed]
        corners = {
            corner: {
                "pins": pins,
                **pnr_latch_borrow.summarize(checks.get(corner, []), self._ps_per_unit),
            }
            for corner, pins in reported.items()
        }
        if failed or not corners:
            log_event(
                logger,
                logging.WARNING,
                "pnr.latch_borrow_unavailable",
                pnr=self.pnr_cfg.get_name(),
                reason=failed[0] if failed else "no corner was reported",
                report=path,
            )
        if not corners:
            return {}
        timed = [c for c, s in corners.items() if s["margin_ps"] is not None]
        worst = (
            min(timed, key=lambda c: corners[c]["margin_ps"])
            if timed
            else (primary if primary in corners else next(iter(corners)))
        )
        expected = (
            platform.get_sta_corners() if platform.is_multi_corner() else [primary]
        )
        record = {
            **corners[worst],
            "corner": worst,
            "complete": all(c in corners for c in expected),
            "corners": corners,
        }
        fields = {"latch_borrow": record}
        if record["margin_ps"] is not None:
            fields["latch_borrow_margin_ps"] = record["margin_ps"]
        return fields

    def _describe_electrical(self, fields: dict) -> str:
        """Return `"N max-slew, M max-capacitance violator(s)"` for the nonzero counts, or `""` when there are none."""
        return _electrical_desc(fields)

    def _parse_wns(self, log_text: str, kind: str) -> float | None:
        return _worst_slack(log_text, kind)

    def _parse_tns(self, log_text: str, kind: str = "max") -> float | None:
        return _total_negative_slack(log_text, kind)

    def _corner_fields(self, platform, log_text: str) -> dict:
        """Return per-corner timing result fields for a multi-corner run.

        `corners` maps each corner, in config order, to its `wns_setup_ps`, `wns_hold_ps`, `tns_ps` and `tns_hold_ps`; `worst_setup_corner` and `worst_hold_corner` name the corner behind the scalar WNS fields. Empty for a single-corner platform.
        """
        if not platform.is_multi_corner():
            return {}
        per_corner = openroad_corners.parse_corner_timing(
            log_text, platform.get_sta_corners(), self._ps_per_unit
        )
        return {
            "corners": per_corner,
            "worst_setup_corner": openroad_corners.worst_corner(
                per_corner, "wns_setup_ps"
            ),
            "worst_hold_corner": openroad_corners.worst_corner(
                per_corner, "wns_hold_ps"
            ),
        }

    def _signoff_fields(
        self, platform, text: str, metrics: dict, corner_fields: dict, *, gate: bool
    ) -> tuple[dict, list[str]]:
        """Return the `signoff` result field of a run that sets `signoff:`, and a phrase for each failure of a gate; `({}, [])` without the block.

        Each gate has its values and a `verdict`: `pass`, `fail`, or `not_gated` when `signoff.fail-on` (or `fail-on-electrical`) does not name it or `gate` is false, as on a stopped run. `timing` holds `setup` and `hold`, each its worst slack over its signoff corners in ps (`wns_ps`), the corner it is at (`worst_corner`) and whether no path of that side is constrained there (`unconstrained`). A gate fails on a value that is out of bounds and on one it needs and does not have:

        - `timing`: a side's worst slack is negative (`-0.0` is), or was not reported, or setup is unconstrained at every signoff corner. An unconstrained hold side passes.
        - `drc`: the detailed route has violations, or wrote no DRC report (`count` is then None).
        - `electrical`: a max-slew, max-capacitance or max-fanout violator remains, or a count was not reported. With `fail-on-electrical: true` the violators' phrase is the one of a run without the block (`_electrical_phrases`).
        """
        signoff = self._signoff
        if signoff is None:
            return {}, []
        gates = self._gates() if gate else ()
        per_corner = corner_fields.get("corners")
        inf = (
            openroad_corners.parse_corner_unconstrained(text, list(per_corner))
            if per_corner is not None
            else {}
        )
        failures = []

        def _verdict(name: str, phrases: list[str]) -> str:
            if name not in gates:
                return "not_gated"
            failures.extend(phrases)
            return "fail" if phrases else "pass"

        timing: dict = {}
        problems = []
        for side, kind in (("setup", "max"), ("hold", "min")):
            corners = signoff.corners(side)
            entry = _side_over_corners(
                side,
                corners,
                per_corner,
                inf,
                metrics.get(f"wns_{side}_ps"),
                _unconstrained(text, kind),
            )
            timing[side] = {"corners": list(corners), **entry}
            if entry["unconstrained"]:
                if side == "setup":
                    problems.append(f"setup unconstrained at {', '.join(corners)}")
            elif entry["wns_ps"] is None:
                problems.append(f"{side} WNS not reported")
            elif math.copysign(1.0, entry["wns_ps"]) < 0:
                problems.append(
                    f"{side} WNS {entry['wns_ps'] / 1000:.4f} ns at "
                    f"{entry['worst_corner']}"
                )
        timing["verdict"] = _verdict(
            "timing", [f"timing ({', '.join(problems)})"] if problems else []
        )
        reported = os.path.isfile(self._drc_report_path())
        drcs = metrics.get("drc_count") if reported else None
        phrases = []
        if drcs:
            phrases.append(f"drc ({drcs} violation(s))")
        elif drcs is None:
            phrases.append("drc (no DRC report written)")
        drc = {"count": drcs, "verdict": _verdict("drc", phrases)}
        electrical = {
            **{key: metrics.get(key) for key, _word in _ELECTRICAL_FIELDS.values()},
            "verdict": _verdict("electrical", self._electrical_phrases(metrics)),
        }
        return {
            "signoff": {"timing": timing, "drc": drc, "electrical": electrical}
        }, failures

    def _electrical_phrases(self, metrics: dict) -> list[str]:
        """The failure phrases of the electrical gate: one for the violators and one for the counts not reported.

        With `fail-on-electrical: true` the violators' phrase is the description of a run without `signoff:`, so an `xfail_match` written against it still matches.
        """
        phrases = []
        violators = _electrical_desc(metrics)
        if violators and self.pnr_cfg.get_fail_on_electrical():
            phrases.append(_legacy_electrical_desc(violators))
        elif violators:
            phrases.append(f"electrical ({violators}; see electrical.rpt)")
        unreported = [
            word
            for key, word in _ELECTRICAL_FIELDS.values()
            if metrics.get(key) is None
        ]
        if unreported:
            phrases.append(f"electrical ({', '.join(unreported)} count not reported)")
        return phrases

    def _check_corner_constraints(self, platform, version: str | None):
        """Check `constraints:` and `lib-paths` against the platform's corners and, on a multi-corner platform, whether OpenROAD can give each corner an SDC mode; return the setup failure, or None.

        A per-corner mapping must name each corner and no other; on a single-corner platform it is the one path from here on, and on several a `lib-paths` mapping is in `corners:` order. Without modes every corner shares one SDC mode, with a warning, and a per-corner `constraints:` mapping fails. A probe that gives no answer is tried once more, then fails setup.
        """
        name = self.pnr_cfg.get_name()
        constraints = self.pnr_cfg.get_constraints()
        corners = platform.get_sta_corners()
        lib_problem = self.pnr_cfg.lib_paths_problem(corners)
        if lib_problem is not None:
            log_event(
                logger,
                logging.ERROR,
                "pnr.lib_paths_corners",
                pnr=name,
                platform=self.pnr_cfg.get_platform(),
                problem=lib_problem,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=lib_problem,
                fail_stage="setup",
            )
        entries = self.pnr_cfg.get_lib_path_entries()
        if any(isinstance(entry, dict) for entry in entries):
            self.pnr_cfg = replace(
                self.pnr_cfg, lib_paths=fit_lib_paths(entries, corners)
            )
            overlap = lib_paths_overlap(self.pnr_cfg.get_lib_path_entries())
            if overlap is not None:
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.lib_paths_duplicate",
                    pnr=name,
                    problem=overlap,
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=overlap,
                    fail_stage="setup",
                )
        problem = self.pnr_cfg.constraints_problem(corners)
        if problem is not None:
            log_event(
                logger,
                logging.ERROR,
                "pnr.constraints_corners",
                pnr=name,
                platform=self.pnr_cfg.get_platform(),
                problem=problem,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"constraints: {problem}",
                fail_stage="setup",
            )
        if not platform.is_multi_corner():
            if isinstance(constraints, dict):
                self.pnr_cfg = replace(
                    self.pnr_cfg, constraints=constraints[corners[0]]
                )
            return None
        answer = self._probe_sta_modes()
        if isinstance(answer, str):
            answer = self._probe_sta_modes()
        if isinstance(answer, str):
            log_event(
                logger,
                logging.ERROR,
                "pnr.corner_modes_probe_failed",
                pnr=name,
                exe=self.openroad_executable,
                problem=answer,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    f"could not tell whether {self.openroad_executable} gives "
                    f"each corner an SDC mode: {answer}"
                ),
                fail_stage="setup",
            )
        self._sta_modes = answer
        if self._sta_modes:
            return None
        if isinstance(constraints, dict):
            log_event(
                logger,
                logging.ERROR,
                "pnr.corner_constraints_unsupported",
                pnr=name,
                exe=self.openroad_executable,
                version=version,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    "constraints: a per-corner SDC needs an SDC mode per corner, "
                    "which this OpenROAD cannot switch between"
                ),
                fail_stage="setup",
            )
        log_event(
            logger,
            logging.WARNING,
            "pnr.corner_modes_unsupported",
            pnr=name,
            platform=self.pnr_cfg.get_platform(),
            exe=self.openroad_executable,
            version=version,
        )
        return None

    def _probe_openroad_version(self) -> str | None:
        try:
            r = subprocess.run(
                [self.openroad_executable, "-version"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        out = (r.stdout or r.stderr).strip()
        return out.splitlines()[0] if out else None

    def _version_below_min(self, version: str) -> bool:
        actual = _parse_version_token(version)
        minimum = _parse_version_token(MIN_OPENROAD_VERSION)
        if actual is None or minimum is None:
            return False
        return actual < minimum

    def _has_tcl_command(self, command: str) -> bool:
        """Return whether the OpenROAD build has a Tcl command, such as `write_gds`; False if it cannot be determined."""
        probe = (
            f'if {{[info commands {command}] eq ""}} '
            f'{{ puts "RB_HAS_CMD:{command}:no" }} '
            f'else {{ puts "RB_HAS_CMD:{command}:yes" }}\nexit\n'
        )
        try:
            r = subprocess.run(
                [self.openroad_executable, "-no_init", "-exit"],
                input=probe,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return f"RB_HAS_CMD:{command}:yes" in (r.stdout or "")

    def _has_command_option(self, command: str, option: str) -> bool:
        """Return whether OpenROAD's `help <command>` lists `option`, such as `-no_obstruction_aware`; False if it cannot be determined."""
        os.makedirs(self.artefact_dir, exist_ok=True)
        try:
            r = subprocess.run(
                [self.openroad_executable, "-no_init", "-exit"],
                input=f"help {command}\nexit\n",
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                cwd=self.artefact_dir,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        out = r.stdout or ""
        return (
            command in out
            and re.search(rf"(?<![\w-]){re.escape(option)}\b", out) is not None
        )

    def _probe_sta_modes(self) -> bool | str:
        """Return whether this OpenROAD's OpenSTA can give each corner an SDC mode of its own (see `openroad_corners.MODES_PROBE_TCL`), or, when it gave no answer, what went wrong."""
        os.makedirs(self.artefact_dir, exist_ok=True)
        try:
            r = subprocess.run(
                [self.openroad_executable, "-no_init", "-exit"],
                input=openroad_corners.MODES_PROBE_TCL,
                capture_output=True,
                text=True,
                timeout=_MODES_PROBE_TIMEOUT_S,
                check=False,
                cwd=self.artefact_dir,
            )
        except subprocess.TimeoutExpired:
            return f"it did not finish in {_MODES_PROBE_TIMEOUT_S} s"
        except (OSError, subprocess.SubprocessError) as exc:
            return f"it could not be started: {exc}"
        out = r.stdout or ""
        if openroad_corners.MODES_PROBE_YES in out:
            return True
        if openroad_corners.MODES_PROBE_NO in out:
            return False
        last = (r.stderr or out).strip().splitlines()[-1:]
        return f"it exited with code {r.returncode} without an answer" + (
            f" ({last[0].strip()})" if last else ""
        )

    def _drc_report_path(self) -> str:
        return os.path.join(self.artefact_dir, "route.drc.rpt")

    def _count_drcs(self) -> int:
        return count_drc_violations(self._drc_report_path())

    def _klayout_script_path(self, name: str) -> str:
        """Copy a bundled KLayout helper into the artefact directory and return its path.

        KLayout's `-r` needs a real file; the package may be loaded from a zip.
        """
        target = Path(self.artefact_dir) / name
        target.write_text(files(_KLAYOUT_PACKAGE).joinpath(name).read_text())
        return str(target)

    def gather_def2stream_inputs(self, platform) -> Def2StreamInputs:
        """Resolve every file KLayout stream-out reads and record which are missing on disk.

        GDS inputs are the PDK's `cell-gds` followed by the run's `gds-paths`. LEF inputs are the technology LEF, the PDK macro LEF, then the run's `lef-paths`, in the order OpenROAD read them. Both lists are de-duplicated.
        """
        pdk = platform.get_pdk()
        tech = pdk.get_klayout_tech()
        gds = _dedup_paths([*pdk.get_cell_gds_paths(), *self.pnr_cfg.get_gds_paths()])
        lef = _dedup_paths(
            [
                pdk.get_tech_lef(),
                *pdk.get_macro_lef_paths(),
                *self.pnr_cfg.get_lef_paths(),
            ]
        )
        missing = [
            path
            for path in ([tech] if tech else []) + gds + lef
            if not os.path.isfile(path)
        ]
        return Def2StreamInputs(tech=tech, gds=gds, lef=lef, missing=missing)

    def _write_def2stream_inputs(self, inputs: Def2StreamInputs) -> str:
        """Write the JSON manifest of GDS and LEF lists, allow-empty cells and report path that the helper reads.

        KLayout's `-rd` carries only scalars, so lists travel in a file.
        """
        path = os.path.join(self.artefact_dir, _DEF2STREAM_INPUTS_NAME)
        Path(path).write_text(
            json.dumps(
                {
                    "gds": inputs.gds,
                    "lef": inputs.lef,
                    "allow_empty": self.pnr_cfg.get_gds_allow_empty(),
                    "report": self._def2stream_report_path(),
                },
                indent=2,
            )
            + "\n"
        )
        return path

    def _def2stream_report_path(self) -> str:
        return os.path.join(self.artefact_dir, _DEF2STREAM_REPORT_NAME)

    def _strict(self) -> bool:
        return self.gds_mode == GdsMode.STRICT

    def _gds_log_level(self) -> int:
        """Return ERROR in `strict` mode, where a failed export fails the run, else WARNING."""
        return logging.ERROR if self._strict() else logging.WARNING

    def _export_failed(self, desc: str) -> GdsExport:
        return GdsExport(
            mode=self.gds_mode,
            status=GDS_FAILED,
            png_requested=self.emit_png,
            desc=f"GDS export failed: {desc}",
        )

    def _read_def2stream_report(self) -> dict | None:
        """Return the helper's stream-out report, or None if it is missing, truncated or of an unknown schema.

        None means nothing vouches for the layout, so callers treat it as a failed export.
        """
        try:
            data = json.loads(Path(self._def2stream_report_path()).read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("schema") != REPORT_SCHEMA:
            return None
        return data

    def export_layout(
        self, platform, design: str, *, in_def: str | None = None
    ) -> GdsExport:
        """Stream the routed DEF out to GDS and, if requested, render a PNG.

        Covers gather, validate, stream out, read the report and render, and needs no OpenROAD. `in_def` streams another DEF than `<design>.def`; every other input still comes from the run's configuration.
        """
        in_def = in_def or os.path.join(self.artefact_dir, f"{design}.def")
        export = self._run_def2stream(platform, design, in_def=in_def)
        return self._render_and_gate(
            platform, self._run_gds_steps(platform, export, in_def), design
        )

    def _run_gds_steps(self, platform, export: GdsExport, in_def: str) -> GdsExport:
        """Run the PDK's seal ring and metal fill scripts on the streamed GDS, as the run asks.

        Each script reads the GDS and writes a new one, which replaces it only when the script succeeds. The first failure stops the steps and leaves the GDS as the previous step wrote it, reported incomplete: `preview` keeps it, `strict` removes it.
        """
        wanted = {
            "seal-ring": self.pnr_cfg.get_seal_ring(),
            "metal-fill": self.pnr_cfg.get_metal_fill(),
        }
        steps = [key for key in GDS_STEPS if wanted[key]]
        if export.gds_path is None or not steps:
            return export
        pdk = platform.get_pdk()
        scripts = {"seal-ring": pdk.get_seal_ring(), "metal-fill": pdk.get_metal_fill()}
        die = read_def_die_size(in_def)
        done: dict[str, str] = {}
        for key in steps:
            if scripts[key] is None:
                problem = f"PDK '{pdk.get_name()}' has no {key} entry"
            elif die is None:
                problem = "the routed DEF has no DIEAREA"
            else:
                problem = self._run_gds_script(key, scripts[key], export.gds_path, die)
            if problem is not None:
                done[key] = GDS_STEP_FAILED
                note = f"{key} failed: {problem}"
                return replace(
                    export,
                    status=GDS_INCOMPLETE
                    if export.status == GDS_COMPLETE
                    else export.status,
                    desc=f"{export.desc}; {note}" if export.desc else note,
                    gds_steps=done,
                )
            done[key] = GDS_STEP_ADDED
        return replace(export, gds_steps=done)

    def _run_gds_script(
        self, key: str, script, gds_path: str, die: tuple[float, float]
    ) -> str | None:
        """Run one `seal-ring` or `metal-fill` script on `gds_path`; return why it failed, or None when it replaced the GDS.

        The script gets `input`, `output`, `die_width` and `die_height` (microns) and the PDK's defines as `-rd` variables; its log is `klayout.<key>.log`.
        """
        klayout = _resolve_klayout_exe()
        if not klayout:
            return "KLayout not found on PATH"
        script_path = os.path.abspath(script.script)
        if not os.path.isfile(script_path):
            return f"script {script_path} not on disk"
        gds_path = os.path.abspath(gds_path)
        artefact_dir = os.path.abspath(self.artefact_dir)
        # KLayout picks the output format from the extension.
        stem, ext = os.path.splitext(gds_path)
        out = f"{stem}.{key}.tmp{ext}"
        width, height = die
        cmd = [klayout, "-b", "-r", script_path]
        for name, value in (
            ("input", gds_path),
            ("output", out),
            ("die_width", f"{width:g}"),
            ("die_height", f"{height:g}"),
            *script.defines,
        ):
            cmd += ["-rd", f"{name}={value}"]
        log_path = os.path.join(artefact_dir, f"klayout.{key}.log")
        clear_stale_artefacts([out], owner=self.pnr_cfg.get_name())
        with task_status(f"pnr {self.pnr_cfg.get_name()} [klayout {key}]"):
            with open(log_path, "w") as log_f:
                r = run_managed_process(
                    cmd, stdout=log_f, stderr=subprocess.STDOUT, cwd=artefact_dir
                )
        if r.returncode != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
            clear_stale_artefacts([out], owner=self.pnr_cfg.get_name())
            log_event(
                logger,
                self._gds_log_level(),
                "pnr.gds_step_failed",
                pnr=self.pnr_cfg.get_name(),
                step=key,
                returncode=r.returncode,
                log=log_path,
            )
            return f"KLayout exited {r.returncode}; see {log_path}"
        os.replace(out, gds_path)
        log_event(
            logger,
            logging.INFO,
            "pnr.gds_step_done",
            pnr=self.pnr_cfg.get_name(),
            step=key,
            log=log_path,
        )
        return None

    def rerender_layout(self, platform, design: str) -> GdsExport:
        """Render the PNG again from the GDS already in the artefact directory.

        The stream-out is skipped and the GDS is never cleared or rewritten. Missing cells are carried over from `def2stream.report.json`; a GDS with no readable report is reported incomplete, which `preview` renders and `strict` refuses.
        """
        gds_path = os.path.join(self.artefact_dir, f"{design}.gds")
        if not os.path.isfile(gds_path) or os.path.getsize(gds_path) == 0:
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.no_gds",
                pnr=self.pnr_cfg.get_name(),
                path=gds_path,
            )
            return self._export_failed(f"no GDS to re-render at {gds_path}")
        report = self._read_def2stream_report()
        missing = [str(c) for c in (report or {}).get("missing_cells", [])]
        allowed_empty = [str(c) for c in (report or {}).get("allowed_empty_cells", [])]
        if report is None:
            log_event(
                logger,
                self._gds_log_level(),
                "pnr_export.rerender_unverified",
                pnr=self.pnr_cfg.get_name(),
                gds=gds_path,
                report=self._def2stream_report_path(),
            )
            desc = "no stream-out report beside the GDS; completeness unknown"
        elif missing:
            log_event(
                logger,
                self._gds_log_level(),
                "pnr_export.rerender_incomplete",
                pnr=self.pnr_cfg.get_name(),
                mode=str(self.gds_mode),
                count=len(missing),
                cells=missing,
            )
            desc = f"GDS incomplete: no layout for {describe_missing_cells(missing)}"
        else:
            desc = ""
        export = GdsExport(
            mode=self.gds_mode,
            status=GDS_COMPLETE
            if report is not None and not missing
            else GDS_INCOMPLETE,
            png_requested=True,
            gds_path=gds_path,
            missing_cells=missing,
            allowed_empty_cells=allowed_empty,
            desc=desc,
        )
        return self._render_and_gate(platform, export, design, own_gds=False)

    def _render_and_gate(
        self, platform, export: GdsExport, design: str, *, own_gds: bool = True
    ) -> GdsExport:
        """Render the requested PNG, then apply the GDS mode to the result.

        In `strict` mode an export that did not deliver everything is removed. `preview` keeps what it produced with a qualifier. `own_gds` is true when this invocation wrote the GDS: a rejected stream-out then removes the GDS and report, a rejected re-render only its own image.
        """
        if export.gds_path is not None and self.emit_png:
            png_path = self._run_gds2png(platform, export.gds_path, design)
            if png_path is None:
                note = "PNG render failed"
                export = replace(
                    export, desc=f"{export.desc}; {note}" if export.desc else note
                )
            else:
                export = replace(export, png_path=png_path)
        if self._strict() and not export.delivered:
            log_event(
                logger,
                logging.ERROR,
                "pnr.gds_export_rejected",
                pnr=self.pnr_cfg.get_name(),
                mode=str(self.gds_mode),
                status=export.status,
                missing=export.missing_cells,
                desc=export.desc,
            )
            clear_stale_artefacts(
                [
                    export.gds_path if own_gds else None,
                    export.png_path,
                    self._def2stream_report_path() if own_gds else None,
                ],
                owner=self.pnr_cfg.get_name(),
            )
            export = replace(
                export,
                gds_path=None if own_gds else export.gds_path,
                png_path=None,
            )
        return export

    def _run_def2stream(
        self, platform, design: str, *, in_def: str | None = None
    ) -> GdsExport:
        pdk = platform.get_pdk()
        in_def = in_def or os.path.join(self.artefact_dir, f"{design}.def")
        inputs = self.gather_def2stream_inputs(platform)
        if not inputs.tech:
            log_event(
                logger,
                self._gds_log_level(),
                "pnr.gds_no_klayout_tech",
                pnr=self.pnr_cfg.get_name(),
                pdk=pdk.get_name(),
            )
            return self._export_failed(
                f"PDK '{pdk.get_name()}' configures no klayout-tech"
            )
        klayout = _resolve_klayout_exe()
        if not klayout:
            log_event(
                logger,
                self._gds_log_level(),
                "pnr.no_klayout",
                pnr=self.pnr_cfg.get_name(),
            )
            return self._export_failed("KLayout not found on PATH")
        if inputs.missing:
            # Stop before KLayout: with a missing input it still writes a GDS that looks complete.
            log_event(
                logger,
                logging.ERROR,
                "pnr.gds_missing_inputs",
                pnr=self.pnr_cfg.get_name(),
                pdk=pdk.get_name(),
                count=len(inputs.missing),
                missing=inputs.missing,
            )
            return self._export_failed(
                f"{len(inputs.missing)} configured input(s) not on disk"
            )
        out_gds = os.path.join(self.artefact_dir, f"{design}.gds")
        report_path = self._def2stream_report_path()
        inputs_json = self._write_def2stream_inputs(inputs)
        script = self._klayout_script_path("def2stream.py")
        cmd = [
            klayout,
            "-zz",
            "-nc",
            "-rd",
            f"tech_file={inputs.tech}",
            "-rd",
            f"layer_map={pdk.get_klayout_layer_map()}",
            "-rd",
            f"in_def={in_def}",
            "-rd",
            f"design_name={design}",
            "-rd",
            f"inputs_json={inputs_json}",
            "-rd",
            "seal_file=",
            "-rd",
            f"out_file={out_gds}",
            "-r",
            script,
        ]
        log_path = os.path.join(self.artefact_dir, "klayout.def2stream.log")
        # Both outputs are judged by presence, so old ones must not survive.
        clear_stale_artefacts([out_gds, report_path], owner=self.pnr_cfg.get_name())
        with task_status(f"pnr {self.pnr_cfg.get_name()} [klayout gds]"):
            r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        Path(log_path).write_text((r.stdout or "") + (r.stderr or ""))
        if not os.path.isfile(out_gds) or os.path.getsize(out_gds) == 0:
            log_event(
                logger,
                self._gds_log_level(),
                "pnr.gds_failed",
                pnr=self.pnr_cfg.get_name(),
                returncode=r.returncode,
                log=log_path,
            )
            # Also removes a zero-length GDS, which `isfile` would take as a layout.
            clear_stale_artefacts([out_gds, report_path], owner=self.pnr_cfg.get_name())
            return self._export_failed(f"KLayout wrote no GDS (exit {r.returncode})")

        report = self._read_def2stream_report()
        if report is None:
            log_event(
                logger,
                logging.ERROR,
                "pnr.gds_report_unreadable",
                pnr=self.pnr_cfg.get_name(),
                report=report_path,
                returncode=r.returncode,
                log=log_path,
            )
            clear_stale_artefacts([out_gds, report_path], owner=self.pnr_cfg.get_name())
            return self._export_failed("stream-out wrote no readable report")
        missing = [str(c) for c in report.get("missing_cells", [])]
        allowed_empty = [str(c) for c in report.get("allowed_empty_cells", [])]
        other_errors = int(report.get("other_errors") or 0)
        # Exit code is the helper's error count, mod 256. Missing-cell errors are what `preview` tolerates; any other error fails both modes.
        if other_errors or r.returncode % 256 != report.get("errors", 0) % 256:
            log_event(
                logger,
                logging.ERROR,
                "pnr.gds_failed",
                pnr=self.pnr_cfg.get_name(),
                returncode=r.returncode,
                other_errors=other_errors,
                orphan_cells=[str(c) for c in report.get("orphan_cells", [])],
                log=log_path,
            )
            clear_stale_artefacts([out_gds, report_path], owner=self.pnr_cfg.get_name())
            return self._export_failed(
                f"stream-out reported {other_errors} error(s) beyond missing cells"
                if other_errors
                else f"KLayout exited {r.returncode} after streaming"
            )

        if allowed_empty:
            log_event(
                logger,
                logging.INFO,
                "pnr.gds_allowed_empty_cells",
                pnr=self.pnr_cfg.get_name(),
                count=len(allowed_empty),
                cells=allowed_empty,
            )
        if missing:
            log_event(
                logger,
                self._gds_log_level(),
                "pnr.gds_incomplete",
                pnr=self.pnr_cfg.get_name(),
                mode=str(self.gds_mode),
                count=len(missing),
                cells=missing,
                log=log_path,
            )
        return GdsExport(
            mode=self.gds_mode,
            status=GDS_INCOMPLETE if missing else GDS_COMPLETE,
            png_requested=self.emit_png,
            gds_path=out_gds,
            missing_cells=missing,
            allowed_empty_cells=allowed_empty,
            desc=(
                f"GDS incomplete: no layout for {describe_missing_cells(missing)}"
                if missing
                else ""
            ),
        )

    def _run_gds2png(self, platform, gds_path: str, design: str) -> str | None:
        klayout = _resolve_klayout_exe()
        if not klayout:
            return None
        lyp = self.klayout_props or platform.get_pdk().get_klayout_props()
        out_png = os.path.join(self.artefact_dir, f"{design}.png")
        script = self._klayout_script_path("gds2png.py")
        cmd = [
            klayout,
            "-zz",
            "-nc",
            "-rd",
            f"in_gds={gds_path}",
            "-rd",
            f"lyp_file={lyp}",
            "-rd",
            f"out_png={out_png}",
            "-rd",
            f"width={self.png_width}",
            "-rd",
            f"height={self.png_height}",
            "-r",
            script,
        ]
        log_path = os.path.join(self.artefact_dir, "klayout.gds2png.log")
        clear_stale_artefacts([out_png], owner=self.pnr_cfg.get_name())
        with task_status(f"pnr {self.pnr_cfg.get_name()} [klayout png]"):
            r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        Path(log_path).write_text((r.stdout or "") + (r.stderr or ""))
        if r.returncode != 0 or not os.path.isfile(out_png):
            log_event(
                logger,
                self._gds_log_level(),
                "pnr.png_failed",
                pnr=self.pnr_cfg.get_name(),
                returncode=r.returncode,
                log=log_path,
            )
            clear_stale_artefacts([out_png], owner=self.pnr_cfg.get_name())
            return None
        return out_png

    def _export_provenance_path(self) -> str:
        return os.path.join(self.artefact_dir, _EXPORT_PROVENANCE_NAME)

    def _clear_export_outputs(self, design: str, *, keep_gds: bool = False) -> None:
        """Clear the export's own outputs: GDS, PNG, stream-out report, input manifest and provenance.

        It must not touch anything OpenROAD wrote, since the export reads the routed DEF and `rb power` reads the ODB. It runs before validation so an export that fails early leaves no previous layout behind. `keep_gds` keeps the GDS and its report, which a PNG-only re-render takes as inputs.
        """
        cleared = clear_stale_artefacts(
            [
                None if keep_gds else os.path.join(self.artefact_dir, f"{design}.gds"),
                os.path.join(self.artefact_dir, f"{design}.png"),
                None if keep_gds else self._def2stream_report_path(),
                None
                if keep_gds
                else os.path.join(self.artefact_dir, _DEF2STREAM_INPUTS_NAME),
                self._export_provenance_path(),
            ],
            owner=self.pnr_cfg.get_name(),
        )
        if cleared:
            log_event(
                logger,
                logging.DEBUG,
                "pnr_export.stale_artefacts_removed",
                pnr=self.pnr_cfg.get_name(),
                paths=cleared,
            )

    def _check_routed_def(self, in_def: str, design: str) -> str | None:
        """Return why this DEF cannot be exported (absent, empty, not a DEF, or another design's), or None.

        It runs before KLayout, which would otherwise write a layout that looks produced.
        """
        if not os.path.isfile(in_def):
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.no_def",
                pnr=self.pnr_cfg.get_name(),
                design=design,
                path=in_def,
            )
            return f"no routed DEF at {in_def} — run rb pnr first"
        if os.path.getsize(in_def) == 0:
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.empty_def",
                pnr=self.pnr_cfg.get_name(),
                design=design,
                path=in_def,
            )
            return f"routed DEF is empty: {in_def}"
        found = read_def_design_name(in_def)
        if found is None:
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.def_unreadable",
                pnr=self.pnr_cfg.get_name(),
                design=design,
                path=in_def,
            )
            return f"{in_def} has no DESIGN statement — not a DEF"
        if found != design:
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.def_stale",
                pnr=self.pnr_cfg.get_name(),
                path=in_def,
                expected=design,
                found=found,
            )
            return (
                f"{in_def} holds design '{found}', not '{design}' — "
                "the saved result does not belong to this run"
            )
        return None

    def _probe_klayout_version(self, klayout: str) -> str | None:
        """Return KLayout's version banner, or None if the probe fails.

        A failed probe is recorded as an unknown version, not raised; `_run_def2stream` rejects a missing KLayout.
        """
        try:
            r = subprocess.run(
                [klayout, "-v"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        out = (r.stdout or r.stderr or "").strip()
        return out.splitlines()[0] if out else None

    def _write_export_provenance(
        self,
        platform,
        design: str,
        *,
        export: GdsExport,
        in_def: str | None,
        png_only: bool,
        klayout: str | None,
        klayout_version: str | None,
        checkpoint: "pnr_checkpoints.CheckpointRef | None" = None,
    ) -> str:
        """Write `export.provenance.json` recording what this export read and produced, and return its path.

        Only `rb pnr-export` writes it, whatever the outcome. It holds a schema version, generator, timestamp and project-relative POSIX paths. The source DEF (or, for a re-render, GDS) also carries its size and SHA-256.
        """
        root = project_root_or_none(self.artefact_dir)

        def _rel(path):
            return project_relative(path, root) if root and path else path

        def _fingerprint(path):
            record = _file_fingerprint(path)
            if record is not None:
                record["path"] = _rel(record["path"])
            return record

        inputs = self.gather_def2stream_inputs(platform)
        source_gds = export.gds_path if png_only else None
        document = {
            "schema_version": EXPORT_PROVENANCE_SCHEMA,
            "generator": f"rtl-buddy {version('rtl-buddy')}",
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "command": "pnr-export",
            "run": self.pnr_cfg.get_name(),
            "top": design,
            "gds_mode": str(self.gds_mode),
            "png_only": png_only,
            "checkpoint": checkpoint.provenance(root) if checkpoint else None,
            "tool": {"name": "klayout", "path": klayout, "version": klayout_version},
            "inputs": {
                "def": _fingerprint(in_def),
                "gds": _fingerprint(source_gds),
                "tech": _rel(inputs.tech) or None,
                "cell_gds": [_rel(p) for p in inputs.gds],
                "lef": [_rel(p) for p in inputs.lef],
                "missing": [_rel(p) for p in inputs.missing],
                "allow_empty": self.pnr_cfg.get_gds_allow_empty(),
            },
            "render": {
                "requested": self.emit_png,
                "lyp": _rel(
                    self.klayout_props or platform.get_pdk().get_klayout_props()
                )
                or None,
                "width": self.png_width,
                "height": self.png_height,
            },
            "outputs": {
                "gds": _rel(export.gds_path),
                "png": _rel(export.png_path),
            },
            "outcome": {
                "status": export.status,
                "delivered": export.delivered,
                "missing_cells": list(export.missing_cells),
                "allowed_empty_cells": list(export.allowed_empty_cells),
                "gds_steps": dict(export.gds_steps),
                "desc": export.desc,
            },
        }
        path = self._export_provenance_path()
        Path(path).write_text(json.dumps(document, indent=2) + "\n")
        return path

    def export_only(
        self,
        *,
        def_path: str | None = None,
        png_only: bool = False,
        checkpoint: str | None = None,
    ) -> PnrResults:
        """Export a saved P&R result's layout (DEF to GDS to PNG) without running OpenROAD or synthesis.

        The design name comes from the synth entry in `synth.yaml`, so no synthesis artefacts are needed. Unlike `rb pnr`, the export is the job: anything short of the requested artefacts is a FAIL in both modes, except that `preview` passes a layout with cells that have no GDS, qualified.

        `checkpoint` exports a stage checkpoint instead. Its DEF is the input and all outputs go to the checkpoint's `export/<stage>` directory; the provenance and result name the stage and mark it not final.
        """
        if png_only:
            self.emit_png = True
        log_event(
            logger,
            logging.INFO,
            "pnr_export.start",
            pnr=self.pnr_cfg.get_name(),
            mode=str(self.gds_mode),
            png_only=png_only,
            png=self.emit_png,
        )
        try:
            platform = self.root_cfg.get_pnr_platform_cfg(self.pnr_cfg.get_platform())
        except Exception as e:
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"platform lookup failed: {e}",
                fail_stage="setup",
            )
        try:
            design = self.pnr_cfg.resolve_synth_cfg().get_top()
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.no_design",
                pnr=self.pnr_cfg.get_name(),
                synth=self.pnr_cfg.get_synth_name(),
                error=str(e),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"cannot resolve the design name from the synth entry: {e}",
                fail_stage="setup",
            )
        ckpt = None
        if checkpoint is not None:
            ckpt = pnr_checkpoints.resolve_checkpoint(self.artefact_dir, checkpoint)
            if isinstance(ckpt, str):
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr_export.no_checkpoint",
                    pnr=self.pnr_cfg.get_name(),
                    checkpoint=checkpoint,
                    reason=ckpt,
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=f"checkpoint unusable: {ckpt}",
                    fail_stage="setup",
                )
        if self.run_tag is not None:
            # The block copies the saved run consumed, not the abstracts current now; a checkpoint keeps those of the invocation that wrote it.
            try:
                pinned = (
                    pnr_tag_inputs.read_consumed_blocks(
                        ckpt.run_dir if ckpt is not None else self.artefact_dir,
                        project_root_or_none(self.suite_dir),
                    )
                    or {}
                )
            except pnr_abstract.BlockResolutionError as e:
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.block_unresolved",
                    pnr=self.pnr_cfg.get_name(),
                    reason=str(e),
                )
                return PnrFailResults(
                    name=self.name + "/results", desc=str(e), fail_stage="setup"
                )
            dropped = self._dropped_blocks(pinned)
            if dropped:
                desc = (
                    f"the saved run under --run-tag {self.run_tag} consumed "
                    f"block(s) {', '.join(dropped)} that pnr.yaml's blocks: no longer "
                    f"lists, so its layout would be streamed without them — restore "
                    f"them in blocks:, or re-run the P&R run under --run-tag {self.run_tag}"
                )
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr_export.blocks_dropped",
                    pnr=self.pnr_cfg.get_name(),
                    desc=desc,
                )
                return PnrFailResults(
                    name=self.name + "/results", desc=desc, fail_stage="setup"
                )
            self.tag_inputs = pnr_tag_inputs.TagInputs.for_suite(
                self.suite_dir, self.run_tag, pinned=pinned
            )
            synth_failure = self._changed_synth_copy_failure()
            if synth_failure is not None:
                return synth_failure
        blocks_failure = self._resolve_blocks(
            platform,
            "the gds-mode: strict stream-out"
            if self._strict() and not png_only
            else None,
        )
        if blocks_failure is not None:
            return blocks_failure
        if ckpt is not None:
            self.artefact_dir = ckpt.export_dir()
            os.makedirs(self.artefact_dir, exist_ok=True)
            def_path = ckpt.def_path
        # Before validation, so a failing export leaves no previous layout behind.
        self._clear_export_outputs(design, keep_gds=png_only)
        problem = (
            None
            if png_only
            else _pad_ring_setup_problem(
                self.pnr_cfg, platform.get_pdk(), gds_steps_only=True
            )
        )
        if problem is not None:
            log_event(
                logger,
                logging.ERROR,
                "pnr.setup_invalid",
                pnr=self.pnr_cfg.get_name(),
                error=problem,
            )
            return PnrFailResults(
                name=self.name + "/results", desc=problem, fail_stage="setup"
            )
        if self.klayout_props and not os.path.isfile(self.klayout_props):
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.no_lyp",
                pnr=self.pnr_cfg.get_name(),
                path=self.klayout_props,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"layer properties file not found: {self.klayout_props}",
                fail_stage="setup",
            )
        # Probed up front so the version is recorded even when the export fails.
        klayout = _resolve_klayout_exe()
        klayout_version = self._probe_klayout_version(klayout) if klayout else None

        in_def = None
        if png_only:
            export = self.rerender_layout(platform, design)
        else:
            in_def = def_path or os.path.join(self.artefact_dir, f"{design}.def")
            problem = self._check_routed_def(in_def, design)
            export = (
                self._export_failed(problem)
                if problem is not None
                else self.export_layout(platform, design, in_def=in_def)
            )

        provenance = self._write_export_provenance(
            platform,
            design,
            export=export,
            in_def=in_def,
            png_only=png_only,
            klayout=klayout,
            klayout_version=klayout_version,
            checkpoint=ckpt,
        )
        fields = {**export.result_fields(), "export_provenance": provenance}
        qualifier = ""
        if ckpt is not None:
            fields.update(
                checkpoint_stage=ckpt.name,
                checkpoint_run_id=ckpt.run_id,
                checkpoint_final=False,
            )
            qualifier = f"checkpoint {ckpt.name} of run {ckpt.run_id} (not final)"
        produced = export.gds_path is not None and (
            export.png_path is not None or not export.png_requested
        )
        if not produced:
            log_event(
                logger,
                logging.ERROR,
                "pnr_export.failed",
                pnr=self.pnr_cfg.get_name(),
                mode=str(self.gds_mode),
                status=export.status,
                desc=export.desc,
            )
            desc = export.desc or "export not delivered"
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"{qualifier}: {desc}" if qualifier else desc,
                fail_stage="export",
                fields=fields,
            )
        log_event(
            logger,
            logging.INFO,
            "pnr_export.done",
            pnr=self.pnr_cfg.get_name(),
            status=export.status,
            gds=export.gds_path,
            png=export.png_path,
            provenance=provenance,
        )
        return PnrPassResults(
            name=self.name + "/results",
            desc="; ".join(
                part
                for part in (
                    qualifier,
                    export.desc or ("PNG re-rendered" if png_only else "GDS exported"),
                )
                if part
            ),
            fields=fields,
        )

    def _clear_stale_outputs(
        self, *, include_script: bool = False, keep_failed_global_route: bool = False
    ) -> None:
        """Remove the previous run's outputs; the first thing `run` does.

        Every exit from `run` must leave them absent: the DRC count, `rb power` and the GDS/PNG checks all trust presence. The one exception is a `--resume` run that ends before it is accepted, which leaves the previous run's outputs and `latest` as they were. Design-named outputs are matched by suffix so this needs no synth back-reference and strands nothing from a previous design. The stream-out report and any `rb pnr-export` record go too. `pnr.log` is truncated when OpenROAD launches.

        `include_script` also clears `pnr.tcl`, the stream-out input manifest and the congestion reports so a rerun that dies before `_write_script` leaves no stale script. Only `run` sets it; `_fail_after_openroad` keeps them because they are what the tools read and why a route failed. `keep_failed_global_route` leaves a failed global route's database that could not be filed.
        """
        try:
            design = self.pnr_cfg.resolve_synth_cfg().get_top()
        except Exception:
            design = None
        stale = clear_run_outputs(
            self.artefact_dir,
            owner=self.pnr_cfg.get_name(),
            design=design,
            include_script=include_script,
            keep_failed_global_route=keep_failed_global_route,
        )
        if stale:
            log_event(
                logger,
                logging.DEBUG,
                "pnr.stale_artefacts_removed",
                pnr=self.pnr_cfg.get_name(),
                paths=stale,
            )

    def _dont_use_violations(self, log_text: str) -> list[tuple[str, str, str]]:
        """Return `(instance, master, pattern)` for each placed don't-use cell, in log order."""
        hits = []
        for line in log_text.splitlines():
            if line.startswith(_DONT_USE_VIOLATION_TAG):
                # rsplit: only the instance name can contain whitespace.
                fields = line[len(_DONT_USE_VIOLATION_TAG) :].strip().rsplit(None, 2)
                if len(fields) == 3:
                    hits.append(tuple(fields))
        return hits

    def _warn_unmatched_dont_use(self, log_text: str, cells: list[str]) -> None:
        """Log a warning naming every `dont-use-cells` or `cts-dont-use-cells` pattern that matched no Liberty cell.

        OpenROAD only warns (`STA-0122`, or `STA-0121` for a missing library), so a misspelt pattern would otherwise exclude nothing silently. STA prints only the cell part of a `lib/cell` pattern, so both spellings are compared.
        """
        if not cells:
            return
        missed = set(_STA_CELL_NOT_FOUND.findall(log_text))
        missed_libs = set(_STA_LIBRARY_NOT_FOUND.findall(log_text))
        unmatched = [
            c
            for c in cells
            if c in missed
            or c.rsplit("/", 1)[-1] in missed
            or ("/" in c and c.rsplit("/", 1)[0] in missed_libs)
        ]
        if unmatched:
            log_event(
                logger,
                logging.WARNING,
                "pnr.dont_use_unmatched",
                pnr=self.pnr_cfg.get_name(),
                patterns=unmatched,
                log=self._log_path(),
            )

    def _no_wire_rc_qualifier(self, platform, log_text: str) -> str:
        """Warn when CTS, placement parasitics and hold repair ran with zero wire R/C, and return the result qualifier, or `""`.

        Without a PDK `layer-rc-tcl` the technology LEF's layer RC is all the pre-route steps see, which is zero on most open PDKs. The run still passes, but CTS balances and hold repair fixes paths whose wires are not there yet, so the final extracted timing can fail hold that repair never saw. Either cause is enough: no `layer-rc-tcl`, or OpenROAD's own warning that the RC it has is zero. Without `layer-rc-tcl`, `session` hooks may set the wire RC instead: the first cause holds unless every session's `_wire_rc_probe_tcl` found non-zero wire capacitance after them.
        """
        layer_rc = bool(platform.get_pdk().get_layer_rc_tcl())
        probes = re.findall(
            rf"^{re.escape(_WIRE_RC_TAG)} (\S+)$", log_text, re.MULTILINE
        )
        hooks_set_rc = bool(probes) and all(probe == "1" for probe in probes)
        no_layer_rc = not layer_rc and not hooks_set_rc
        codes = [code for code in _NO_WIRE_RC_CODES if f"[WARNING {code}]" in log_text]
        if not codes and not no_layer_rc:
            return ""
        causes = (["no layer-rc-tcl"] if no_layer_rc else []) + codes
        log_event(
            logger,
            logging.WARNING,
            "pnr.no_wire_rc",
            pnr=self.pnr_cfg.get_name(),
            layer_rc_tcl=layer_rc,
            codes=codes,
            docs=_NO_WIRE_RC_DOCS,
            log=self._log_path(),
        )
        return (
            f"pnr.no_wire_rc: pre-route steps saw no wire RC "
            f"({', '.join(causes)}); see {_NO_WIRE_RC_DOCS}"
        )

    def _no_rows_qualifier(self, log_text: str) -> str:
        """Warn that the top had no rows and nothing to place, so placement, CTS, the post-CTS and global-route repairs, antenna diode insertion and fill did not run (the floorplan's setup repair and any post-route repair rounds still run), and return the result qualifier, or `""` when it had rows (`_NO_ROWS_TAG`)."""
        if not re.search(rf"^{re.escape(_NO_ROWS_TAG)}", log_text, re.MULTILINE):
            return ""
        log_event(
            logger,
            logging.WARNING,
            "pnr.no_rows_skip_placement",
            pnr=self.pnr_cfg.get_name(),
            log=self._log_path(),
        )
        return (
            "pnr.no_rows_skip_placement: no rows and no standard cell to place; "
            "placement, CTS, the post-CTS and global-route repairs, antenna diode "
            "insertion and fill did not run"
        )

    def _allow_congestion_qualifier(self, platform, log_text: str) -> str:
        """Warn that `global-route.allow-congestion` let global route keep its overflow, and return the result qualifier, or `""` when it is off.

        A diagnosis run: it is never reported as a clean pass, whatever the overflow.
        """
        if platform.get_global_route().allow_congestion is not True:
            return ""
        overflow = self._parse_gr_overflow(log_text)
        log_event(
            logger,
            logging.WARNING,
            "pnr.allow_congestion",
            pnr=self.pnr_cfg.get_name(),
            global_route_overflow=overflow,
            log=self._log_path(),
        )
        return (
            "global-route.allow-congestion (diagnosis only): global route overflow "
            f"{overflow if overflow is not None else 'unknown'}"
        )

    def _allow_congestion_fields(self, platform, log_text: str) -> dict:
        """`allow_congestion` and the final `global_route_overflow` of a run with `global-route.allow-congestion`, else nothing."""
        if platform.get_global_route().allow_congestion is not True:
            return {}
        return {
            "allow_congestion": True,
            "global_route_overflow": self._parse_gr_overflow(log_text),
        }

    def _fail_after_openroad(
        self, desc: str, fail_stage: str | None = None
    ) -> PnrFailResults:
        """Return a FAIL for a run that already invoked OpenROAD, after removing its outputs.

        OpenROAD may leave a partial `<top>.routed.odb`, which `rb power` would accept by existence. Every post-OpenROAD failure return must go through here. `fail_stage` marks a failure that is not a verdict on the design, so `xfail:` does not excuse it.

        A database a failed global route left is filed as a checkpoint first; `failed_global_route` names it. One that could not be filed stays where the flow wrote it.
        """
        kept, unfiled = self._keep_failed_global_route()
        self._clear_stale_outputs(keep_failed_global_route=unfiled)
        return PnrFailResults(
            name=self.name + "/results",
            desc=desc,
            fail_stage=fail_stage,
            fields={
                **({"failed_global_route": kept} if kept else {}),
                **self._blocks_fields(),
                **self._post_route_fields(),
                **self._threads_fields(),
                **(self._close_checkpoints("FAIL", desc, announce=True) or {}),
            },
        )

    def _keep_failed_global_route(self) -> tuple[str, bool]:
        """File the database a failed global route wrote as this run's `global_route` checkpoint, marked failed. Return its `<run-id>/global_route`, or `""` when nothing was filed, and whether a database that could not be filed is left in place.

        Only a run OpenROAD failed in its global route files one: the flow drops the database when a later route passes or the stage ends. An incomplete database (no `done` marker) or one that cannot be filed stays where the flow wrote it, and a warning names it. A run without checkpoints gets a checkpoint directory for it, and `latest` points there.
        """
        source = os.path.join(
            self.artefact_dir, pnr_checkpoints.FAILED_GLOBAL_ROUTE_DIRNAME
        )
        if not os.path.isdir(source) or self._openroad_returncode == 0:
            return "", False
        if not pnr_checkpoints.failed_global_route_complete(self.artefact_dir):
            self._warn_failed_global_route_not_kept(
                source, "the flow did not finish writing it"
            )
            return "", True
        try:
            design = self.pnr_cfg.resolve_synth_cfg().get_top()
        except Exception:
            design = None
        run_dir = self._ckpt_run_dir
        allocated = run_dir is None
        try:
            if allocated:
                run_dir = pnr_checkpoints.allocate_run_dir(self.artefact_dir)
                self._record_consumed_blocks(run_dir)
            files = pnr_checkpoints.keep_failed_global_route(
                self.artefact_dir, run_dir, design=design
            )
        except (OSError, RuntimeError) as e:
            if allocated and run_dir is not None:
                shutil.rmtree(run_dir, ignore_errors=True)
            self._warn_failed_global_route_not_kept(source, str(e))
            return "", True
        if not files:
            if allocated:
                shutil.rmtree(run_dir, ignore_errors=True)
            return "", False
        if allocated:
            pnr_checkpoints.point_latest(
                self.artefact_dir, run_dir, run=self.pnr_cfg.get_name()
            )
            self._ckpt_run_dir = run_dir
        spec = f"{os.path.basename(run_dir)}/global_route"
        log_event(
            logger,
            logging.WARNING,
            "pnr.failed_global_route_kept",
            pnr=self.pnr_cfg.get_name(),
            checkpoint=os.path.join(run_dir, _checkpoint_name("global_route")),
            spec=spec,
            files=sorted(files),
        )
        return spec, False

    def _warn_failed_global_route_not_kept(self, source: str, error: str) -> None:
        log_event(
            logger,
            logging.WARNING,
            "pnr.failed_global_route_not_kept",
            pnr=self.pnr_cfg.get_name(),
            dir=source,
            error=error,
        )

    def _check_routed_placement(self, log_text: str) -> str | None:
        """Compare the routed DEF with the macros, pads and pins the floorplan fixed; return the failure description, or None when they agree.

        The flow tags each located macro, pad and exact pin as placed (see `pnr_placement_check`); a run without any has nothing to compare.
        """
        fp = self.pnr_cfg.get_floorplan()
        located = sum(1 for m in fp.macros if m.location is not None)
        exact = any(p.location is not None for p in fp.pins)
        pads = len(fp.pad_ring.names()) if fp.pad_ring is not None else 0
        if not located and not exact and not pads:
            return None
        tags = pnr_placement_check.parse_tags(log_text)
        design = self.pnr_cfg.resolve_synth_cfg().get_top()
        def_path = os.path.join(self.artefact_dir, f"{design}.def")
        if (
            len(tags.macros) != located
            or (exact and not tags.pins)
            or len(tags.pads) != pads
        ):
            problems = [
                f"pnr.log reports {len(tags.macros)} of {located} located macro(s), "
                f"{len(tags.pads)} of {pads} pad(s) and {len(tags.pins)} exact "
                "pin(s); expected every one"
            ]
        else:
            try:
                problems = pnr_placement_check.check_routed_def(tags, def_path)
            except (OSError, ValueError, IndexError) as e:
                problems = [f"cannot read {def_path}: {e}"]
        if not problems:
            log_event(
                logger,
                logging.INFO,
                "pnr.routed_check_passed",
                pnr=self.pnr_cfg.get_name(),
                macros=len(tags.macros),
                pads=len(tags.pads),
                pins=len(tags.pins),
                def_path=def_path,
            )
            return None
        desc = pnr_placement_check.describe(problems)
        log_event(
            logger,
            logging.ERROR,
            "pnr.routed_check_failed",
            pnr=self.pnr_cfg.get_name(),
            count=len(problems),
            problems=problems,
            desc=desc,
            def_path=def_path,
        )
        return desc

    def _checkpoint_inputs(self, platform, script_path: str | None) -> dict:
        """Return fingerprints of the files the generated script reads, for the checkpoint manifest.

        Files those files source themselves are not followed unless the run lists them under `inputs:`, recorded as `extra_inputs`. `netlist` is the file OpenROAD reads; when that is the `blocks:`-stripped copy, `synth_netlist` records the synth netlist it was made from. `script` is left out without `script_path`.
        """
        pdk = platform.get_pdk()
        stripped = (
            {"synth_netlist": _file_fingerprint(self._resolve_netlist_path())}
            if self._openroad_netlist
            else {}
        )
        return {
            "netlist": _file_fingerprint(
                self._openroad_netlist or self._resolve_netlist_path()
            ),
            **stripped,
            # A per-corner mapping's, each corner in `corners:` order.
            "sdc": (
                [
                    _file_fingerprint(path)
                    for path in self.pnr_cfg.constraints_by_corner(
                        platform.get_sta_corners()
                    ).values()
                ]
                if isinstance(self.pnr_cfg.get_constraints(), dict)
                else _file_fingerprint(self.pnr_cfg.get_constraints())
            ),
            # Every corner's, each corner in `corners:` order.
            "liberty": [
                _file_fingerprint(p)
                for p in [
                    *(
                        lib
                        for libs in platform.get_sta_corner_lib_paths().values()
                        for lib in libs
                    ),
                    *self.pnr_cfg.get_lib_paths(),
                ]
            ],
            "lef": [
                _file_fingerprint(p)
                for p in _dedup_paths(
                    [
                        pdk.get_tech_lef(),
                        *pdk.get_macro_lef_paths(),
                        *self.pnr_cfg.get_lef_paths(),
                    ]
                )
            ],
            "pin_constraints": _file_fingerprint(self.pnr_cfg.pin_constraints),
            **self._planner_files(_file_fingerprint),
            "pdn_config": _file_fingerprint(self._pdn_config(pdk)),
            "rcx_rules": _file_fingerprint(pdk.get_rcx_rules()),
            **{
                key.replace("-", "_"): _file_fingerprint(path)
                for key, path in platform.get_tcl_hooks().items()
            },
            **{
                _hook_role(point): [_file_fingerprint(p) for p in paths]
                for point, paths in self.pnr_cfg.get_hooks().items()
            },
            **(
                {"extra_inputs": [_file_fingerprint(p) for p in extra]}
                if (extra := self.pnr_cfg.get_inputs())
                else {}
            ),
            **({"script": _file_fingerprint(script_path)} if script_path else {}),
        }

    def _close_checkpoints(
        self, result: str, desc: str | None, *, announce: bool = False
    ) -> dict | None:
        """Complete this run's checkpoint manifest and return its result fields, or None without checkpoints.

        `announce` logs the step the run stopped in and the last stage saved; it is set for failures inside OpenROAD.
        """
        if self._ckpt_run_dir is None:
            return None
        try:
            summary = pnr_checkpoints.finish_run(
                self._ckpt_run_dir,
                returncode=self._openroad_returncode,
                result=result,
                desc=desc or "",
                fingerprint=_file_fingerprint,
            )
        except OSError as e:
            log_event(
                logger,
                logging.WARNING,
                "pnr.checkpoint_manifest_failed",
                pnr=self.pnr_cfg.get_name(),
                dir=self._ckpt_run_dir,
                error=str(e),
            )
            return {"checkpoint_dir": self._ckpt_run_dir}
        if announce:
            log_event(
                logger,
                logging.WARNING,
                "pnr.checkpoints_retained",
                pnr=self.pnr_cfg.get_name(),
                dir=summary["checkpoint_dir"],
                stages=summary["checkpoint_stages"],
                step=(summary["last_step"] or {}).get("step"),
                step_status=(summary["last_step"] or {}).get("status"),
            )
        resumed_from = self._resumed_from()
        if resumed_from is None:
            return summary
        accepted = self._accepted_changes()
        return {
            **summary,
            "resumed_from": resumed_from,
            **({"accepted_changes": accepted} if accepted else {}),
        }

    def _resolve_blocks(
        self, platform, gds_needed_by: str | None = None
    ) -> PnrFailResults | None:
        """Resolve `blocks:` to published abstracts and append their views to the run's path lists.

        Each block's LEF, Liberty and GDS are appended to `lef-paths`, `lib-paths` and `gds-paths`, so blocks are treated like hand-wired macros. Returns a FAIL before OpenROAD when an abstract is missing, stale or built for another technology or corner, or has no GDS while `gds_needed_by` names what needs it; blocks are never re-run. A `preview` stream-out does not need a block's GDS: the block is a cell without one.
        """
        refs = self.pnr_cfg.get_blocks()
        if not refs:
            return None
        try:
            if platform.is_multi_corner():
                raise pnr_abstract.BlockResolutionError(
                    f"blocks: needs a single-corner platform; "
                    f"'{self.pnr_cfg.get_platform()}' declares corners, and an "
                    "abstract carries one corner's timing model"
                )
            resolved = pnr_abstract.resolve_blocks(refs, source=self.tag_inputs)
            for block in resolved:
                if gds_needed_by and block.gds is None:
                    raise pnr_abstract.BlockResolutionError(
                        f"block {block.ref.name!r} has no GDS: pnr run "
                        f"{block.ref.pnr_run!r} in {block.ref.pnr_suite_path} hardens "
                        f"it with abstract: {{gds: false}}, and {gds_needed_by} "
                        "needs its GDS"
                    )
                pnr_abstract.check_technology(
                    block,
                    liberty=platform.get_sta_lib_paths(),
                    tech_lef=platform.get_pdk().get_tech_lef(),
                )
            resolved = pnr_abstract.assess_blocks(
                resolved, self.root_cfg, accept_stale=self.accept_stale
            )
        except pnr_abstract.BlockResolutionError as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr.block_unresolved",
                pnr=self.pnr_cfg.get_name(),
                reason=str(e),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=str(e),
                fail_stage="setup",
            )
        self._blocks = resolved
        for block in resolved:
            if block.stale:
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.block_stale_accepted",
                    pnr=self.pnr_cfg.get_name(),
                    block=block.ref.name,
                    changes=list(block.changes),
                )
        self.pnr_cfg = replace(
            self.pnr_cfg,
            lef_paths=[*self.pnr_cfg.get_lef_paths(), *(b.lef for b in resolved)],
            lib_paths=[
                *self.pnr_cfg.get_lib_path_entries(),
                *(b.lib for b in resolved),
            ],
            gds_paths=[
                *self.pnr_cfg.get_gds_paths(),
                *(b.gds for b in resolved if b.gds),
            ],
        )
        log_event(
            logger,
            logging.INFO,
            "pnr.blocks_resolved",
            pnr=self.pnr_cfg.get_name(),
            blocks=[b.ref.name for b in resolved],
        )
        return None

    def _prepare_netlist(self, *, write: bool = True) -> PnrFailResults | None:
        """Point the script at a copy of the synth netlist with the `blocks:` instances' parameter overrides stripped.

        OpenROAD's reader rejects the `#(...)` Yosys leaves on a parameterised block's instances. Since `rb synth` with `blocks:` already strips them, this matters for a netlist from a synthesis without `blocks:`. Returns a FAIL when an override differs from the block's synthesis `params:` or between instances; see :mod:`.block_params`.

        Without `write` the copy is only planned: nothing is written or removed, and `_planned_netlist` holds the fingerprint the copy will have.
        """
        self._openroad_netlist = None
        self._planned_netlist = None
        if not self._blocks:
            return None
        source = self._resolve_netlist_path()
        if not os.path.isfile(source):
            return None
        destination = os.path.join(self.artefact_dir, _BLOCK_NETLIST_NAME)
        try:
            if write:
                path, instances = block_params.clean_netlist(
                    source, destination, self._blocks
                )
            else:
                path, instances = self._plan_netlist(source, destination)
        except (block_params.BlockParamError, OSError) as e:
            mismatch = isinstance(e, block_params.BlockParamError)
            desc = (
                str(e)
                if mismatch
                else f"could not strip block parameter overrides from {source}: {e}"
            )
            log_event(
                logger,
                logging.ERROR,
                "pnr.block_params_mismatch" if mismatch else "pnr.block_netlist_failed",
                pnr=self.pnr_cfg.get_name(),
                error=desc,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=desc,
                fail_stage="setup",
                fields=self._blocks_fields(),
            )
        if instances:
            self._openroad_netlist = path
        if instances and write:
            log_event(
                logger,
                logging.INFO,
                "pnr.block_params_stripped",
                pnr=self.pnr_cfg.get_name(),
                instances=[f"{i.module}:{i.instance}" for i in instances],
                netlist=path,
            )
        return None

    def _plan_netlist(self, source: str, destination: str):
        """`block_params.clean_netlist` without writing: the path OpenROAD will read and the rewritten instances; sets `_planned_netlist` when a copy is needed."""
        with open(source) as f:
            text = f.read()
        cleaned, instances = block_params.clean_text(text, self._blocks, source)
        if cleaned == text:
            return source, []
        data = cleaned.encode()
        self._planned_netlist = {
            "path": destination,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        return destination, instances

    def _dropped_blocks(self, pinned: dict) -> list[str]:
        """The blocks a saved tagged run consumed that `blocks:` no longer lists, by name."""
        current = {
            (os.path.realpath(ref.pnr_suite_path), ref.pnr_run)
            for ref in self.pnr_cfg.get_blocks()
        }
        return sorted(
            f"{record.get('name')!r} (pnr run {record.get('pnr')!r})"
            for key, record in pinned.items()
            if key not in current
        )

    def _record_consumed_blocks(self, directory: str | None = None) -> None:
        """Under `--run-tag`, record the block copies this run reads in its directory, once its previous outputs are cleared, or in its checkpoint run `directory`."""
        if self.run_tag is not None and self._blocks:
            pnr_tag_inputs.write_consumed_blocks(
                directory or self.artefact_dir,
                self.run_tag,
                self._blocks,
                project_root_or_none(self.suite_dir),
                self.tag_inputs.root,
            )

    def _blocks_fields(self) -> dict:
        """Return the `blocks` result field listing the abstracts this run consumed."""
        if not self._blocks:
            return {}
        return {"blocks": [b.result_row() for b in self._blocks]}

    def _post_route_fields(self) -> dict:
        """Return the `post_route_repair` result field when this run ran that stage: the round whose database it kept, how many rounds repaired, the rounds configured, why the rounds stopped (`stop` and `reason`), the round with better timing whose DRC violations kept it from being kept (`passed_over_round`, else None) and, with `electrical-repair`, the electrical round's number, the round it repaired, its `status` (`kept`, `not_kept`, `skipped` or `failed`), `reason` and, when kept, any `unseen` violators (`electrical_round`)."""
        if self._ckpt_run_dir is None:
            return {}
        done = [
            event
            for event in pnr_checkpoints.read_progress(self._ckpt_run_dir)
            if event.get("event") == "post_route_repair_done"
        ]
        if not done:
            return {}
        fields = {
            key: done[-1].get(key)
            for key in (
                "kept_round",
                "repaired_rounds",
                "rounds",
                "stop",
                "reason",
                "passed_over_round",
            )
        }
        if "electrical_round" in done[-1]:
            fields["electrical_round"] = done[-1]["electrical_round"]
        return {"post_route_repair": fields}

    def _post_route_note(self) -> str:
        """The qualifier of a pass whose post-route repair set a round aside, passed over a round with better timing or ran its electrical round, else `""`."""
        post_route = self._post_route_fields().get("post_route_repair") or {}
        notes = []
        if post_route.get("passed_over_round") is not None:
            notes.append(f"post-route repair {post_route['reason']}")
        elif post_route.get("stop") == "session_failed":
            notes.append(
                f"post-route repair {post_route['reason']}; kept round "
                f"{post_route['kept_round']}"
            )
        electrical = post_route.get("electrical_round") or {}
        if electrical.get("status") in ("kept", "not_kept", "failed"):
            words = {"kept": "kept", "not_kept": "not kept", "failed": "failed"}
            notes.append(
                f"post-route electrical round {electrical['round']} "
                f"{words[electrical['status']]}"
            )
        return "; ".join(notes)

    def _planner_files(self, record) -> dict:
        """`macros_file` and `pins_file`, each through `record`, only when set, so other runs' records keep their roles."""
        fp = self.pnr_cfg.get_floorplan()
        return {
            role: record(path)
            for role, path in (
                ("macros_file", fp.macros_file),
                ("pins_file", fp.pins_file),
            )
            if path is not None
        }

    def abstract_inputs(self, platform) -> dict:
        """Return every input file a hardened result was made from, by role.

        `rtl` lists the synthesis filelist's sources so an RTL edit is detected before re-synthesis.
        """
        pdk = platform.get_pdk()
        netlist = self._resolve_netlist_path()
        if self._synth_copy() is not None:
            # Recorded at the synthesis's own path, so a later re-synthesis makes the block stale.
            root = project_root_or_none(self.artefact_dir)
            netlist = {
                **pnr_abstract.file_fingerprint(netlist, root),
                "path": pnr_abstract.file_fingerprint(
                    synth_netlist_path(self.pnr_cfg), root
                )["path"],
            }
        return {
            "rtl": pnr_abstract.filelist_sources(
                os.path.join(self._synth_dir(), "synth.f")
            ),
            "netlist": netlist,
            "sdc": self.pnr_cfg.get_constraints(),
            "liberty": [*platform.get_sta_lib_paths(), *self.pnr_cfg.get_lib_paths()],
            "lef": _dedup_paths(
                [
                    pdk.get_tech_lef(),
                    *pdk.get_macro_lef_paths(),
                    *self.pnr_cfg.get_lef_paths(),
                ]
            ),
            "pin_constraints": self.pnr_cfg.pin_constraints,
            **self._planner_files(lambda path: path),
            "pdn_config": self._pdn_config(pdk) or None,
            # Extraction times the final reports, the timing model and any post-route repair.
            **({"rcx_rules": pdk.get_rcx_rules()} if pdk.get_rcx_rules() else {}),
            # Only the configured hooks, so an abstract hardened without any records no extra roles.
            **{
                key.replace("-", "_"): path
                for key, path in platform.get_tcl_hooks().items()
            },
            **{
                _hook_role(point): list(paths)
                for point, paths in self.pnr_cfg.get_hooks().items()
            },
            **(
                {"extra_inputs": list(extra)}
                if (extra := self.pnr_cfg.get_inputs())
                else {}
            ),
        }

    def _record_block_parameters(self, staging: str, design: str) -> None:
        """Write `<top>.params.json`, the parameter values the hardened top was elaborated with, into the staging abstract.

        A parent's instance overrides are checked against it (see `block_params`). A probe that cannot run leaves no record and a warning: the abstract is still usable, and its consumers fall back to the synthesis's `params:`.
        """
        synth_cfg = self.pnr_cfg.resolve_synth_cfg()
        try:
            record = probe_block_parameters(
                synth_cfg,
                self.root_cfg,
                self._synth_dir(),
                os.path.join(self.artefact_dir, _PARAM_PROBE_DIR),
                tag_inputs=self.tag_inputs,
            )
            Path(pnr_abstract.view_path(staging, design, "params.json")).write_text(
                record.to_json()
            )
        except Exception as e:  # never fails the harden; consumers fall back
            log_event(
                logger,
                logging.WARNING,
                "pnr.block_params_unrecorded",
                pnr=self.pnr_cfg.get_name(),
                error=str(e),
            )
            return
        log_event(
            logger,
            logging.INFO,
            "pnr.block_params_recorded",
            pnr=self.pnr_cfg.get_name(),
            frontend=record.frontend,
            complete=record.complete,
            parameters=record.parameters,
        )

    def _publish_abstract(
        self, platform, openroad_version: str | None, export: GdsExport | None
    ) -> dict | str:
        """Copy the GDS into staging, write the manifest and publish the abstract.

        Returns the result fields, or the reason the abstract could not be produced after removing every trace of the attempt.
        """
        design = self.pnr_cfg.resolve_synth_cfg().get_top()
        staging = pnr_abstract.staging_dir(self.artefact_dir)
        missing = [
            os.path.basename(pnr_abstract.view_path(staging, design, view))
            for view in ("lef", "lib")
            if not os.path.isfile(pnr_abstract.view_path(staging, design, view))
            or os.path.getsize(pnr_abstract.view_path(staging, design, view)) == 0
        ]
        with_gds = self.pnr_cfg.get_abstract().gds
        gds = export.gds_path if export is not None else None
        if with_gds and (not gds or not os.path.isfile(gds)):
            missing.append(f"{design}.gds")
        problem = (
            f"abstract view(s) not produced: {', '.join(missing)}" if missing else None
        )
        feedthrough = self.pnr_cfg.get_abstract().feedthrough_layers
        feedthrough_lef = pnr_abstract.view_path(
            staging, design, pnr_abstract.FEEDTHROUGH_VIEW
        )
        if problem is None and feedthrough and not os.path.isfile(feedthrough_lef):
            problem = (
                f"abstract view(s) not produced: {os.path.basename(feedthrough_lef)}"
            )
        if problem is None:
            self._record_block_parameters(staging, design)
            forwarded = self._forward_clocks(staging, design)
            if isinstance(forwarded, str):
                problem = forwarded
        if problem is None and self.pnr_cfg.get_floorplan().is_outline_die():
            tech_lef = platform.get_pdk().get_tech_lef()
            if not pnr_abstract.overlap_layers(tech_lef):
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.abstract_no_overlap_layer",
                    pnr=self.pnr_cfg.get_name(),
                    tech_lef=tech_lef,
                )
        if problem is None:
            try:
                if feedthrough:
                    unused = pnr_abstract.splice_feedthrough_obs(
                        pnr_abstract.view_path(staging, design, "lef"),
                        feedthrough_lef,
                        feedthrough,
                    )
                    if unused:
                        log_event(
                            logger,
                            logging.WARNING,
                            "pnr.abstract_feedthrough_layers_unused",
                            pnr=self.pnr_cfg.get_name(),
                            layers=unused,
                        )
                if with_gds:
                    shutil.copyfile(gds, pnr_abstract.view_path(staging, design, "gds"))
                pnr_abstract.write_manifest(
                    staging,
                    artefact_dir=self.artefact_dir,
                    design=design,
                    run=self.pnr_cfg.get_name(),
                    platform=self.pnr_cfg.get_platform(),
                    pdk=platform.get_pdk().get_name(),
                    openroad={
                        "path": shutil.which(self.openroad_executable),
                        "version": openroad_version,
                    },
                    technology={
                        "tech_lef": platform.get_pdk().get_tech_lef(),
                        "liberty": pnr_abstract.one_or_many(
                            platform.get_sta_lib_paths()
                        ),
                    },
                    inputs=self.abstract_inputs(platform),
                    config=pnr_abstract.abstract_config(self._configured_cfg, platform),
                    gds=with_gds,
                    blocks=self._blocks,
                    accepted_changes=self._accepted_changes(),
                    forwarded_clocks=forwarded,
                )
                published = pnr_abstract.publish(self.artefact_dir)
            except OSError as e:
                problem = f"abstract could not be written: {e}"
        if problem is not None:
            pnr_abstract.clear_abstract(self.artefact_dir)
            log_event(
                logger,
                logging.ERROR,
                "pnr.abstract_failed",
                pnr=self.pnr_cfg.get_name(),
                reason=problem,
                log=self._log_path(),
            )
            return problem
        manifest = os.path.join(published, pnr_abstract.ABSTRACT_MANIFEST_NAME)
        log_event(
            logger,
            logging.INFO,
            "pnr.abstract_published",
            pnr=self.pnr_cfg.get_name(),
            dir=published,
            manifest=manifest,
        )
        return {"abstract_dir": published, "abstract_manifest": manifest}

    def _forward_clocks(self, staging: str, design: str) -> list[dict] | str | None:
        """With `abstract.forwarded-clocks: arc`, give each clock the block forwards from an input port to an output port one combinational arc in the staged `<top>.lib` (see `pnr_forwarded_clocks`); return the arcs written for the manifest, the failure description, or None without the key.

        The second timing model the harden step wrote is removed either way, so it is never published. A generated clock on an output port that does not qualify warns `pnr.abstract_forwarded_clock_skipped`, and an abstract with no forwarded clock warns `pnr.abstract_no_forwarded_clocks`.
        """
        second = pnr_abstract.view_path(
            staging, design, pnr_forwarded_clocks.FORWARDED_VIEW
        )
        try:
            if self.pnr_cfg.get_abstract().forwarded_clocks != FORWARDED_CLOCKS_ARC:
                return None
            lib = pnr_abstract.view_path(staging, design, "lib")
            if not os.path.isfile(second):
                return (
                    "abstract view(s) not produced: "
                    f"{design}.{pnr_forwarded_clocks.FORWARDED_VIEW}"
                )
            sdc = Path(self.artefact_dir, f"{design}{ROUTED_SDC_SUFFIX}").read_text(
                encoding="utf-8"
            )
            inputs, outputs = pnr_forwarded_clocks.port_names(lib)
            clocks, skipped = pnr_forwarded_clocks.forwarded_clocks(
                sdc, inputs, outputs
            )
            for name, reason in skipped:
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.abstract_forwarded_clock_skipped",
                    pnr=self.pnr_cfg.get_name(),
                    clock=name,
                    reason=reason,
                )
            if not clocks:
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.abstract_no_forwarded_clocks",
                    pnr=self.pnr_cfg.get_name(),
                )
                return []
            pnr_forwarded_clocks.rewrite(lib, second, clocks)
            for clock in clocks:
                log_event(
                    logger,
                    logging.INFO,
                    "pnr.abstract_forwarded_clock",
                    pnr=self.pnr_cfg.get_name(),
                    clock=clock.name,
                    source=clock.source,
                    target=clock.target,
                    sense=clock.sense(),
                )
            return [clock.record() for clock in clocks]
        except pnr_forwarded_clocks.ForwardedClockError as e:
            return f"abstract forwarded clock: {e}"
        except (OSError, UnicodeDecodeError, ValueError) as e:
            return f"abstract forwarded clock: {e}"
        finally:
            if os.path.lexists(second):
                os.unlink(second)

    def _order_supply_ports(self) -> str | None:
        """Put the supply ports last in `<top>.routed.pwr.v` and a hardened block's staged `<top>.lib` (see `pnr_supply_order`); return the failure description, or None.

        A file left out of order is a warning. A file that cannot be read, decoded or written fails the run.
        """
        design = self.pnr_cfg.resolve_synth_cfg().get_top()
        out = Path(self.artefact_dir)
        try:
            order = pnr_supply_order.canonicalise(
                str(out / f"{design}.routed.v"),
                str(out / f"{design}.routed.pwr.v"),
                design,
                pnr_abstract.view_path(
                    pnr_abstract.staging_dir(self.artefact_dir), design, "lib"
                )
                if self.pnr_cfg.get_harden()
                else None,
            )
        except (OSError, UnicodeDecodeError) as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr.supply_order_failed",
                pnr=self.pnr_cfg.get_name(),
                error=str(e),
            )
            return f"cannot put the supply ports last: {e}"
        for path, reason in order.unverified:
            log_event(
                logger,
                logging.WARNING,
                "pnr.supply_order_unverified",
                pnr=self.pnr_cfg.get_name(),
                file=path,
                reason=reason,
            )
        return None

    def _stage_option_error(self) -> str | None:
        return pnr_stages.option_error(
            self._requested_stop_after,
            self.resume,
            self.resume_from,
            self.accept_changes,
        )

    def _ckpt_stages(self) -> tuple[str, ...]:
        """The stages whose checkpoint this run writes."""
        stages = self._run_stages()
        if self._staged:
            return tuple(s for s in stages if s in CHECKPOINT_STAGES)
        wanted = set(self.pnr_cfg.get_checkpoints() or ())
        if self.stop_after is not None:
            wanted.add(self.stop_after)
        if self._split:
            wanted.update(self._session_stages())
            wanted.add("detailed_route")
        return tuple(s for s in CHECKPOINT_STAGES if s in wanted and s in stages)

    def _check_resume(
        self, platform, version: str | None, run_dir: str | None
    ) -> str | None:
        """Check the run `--resume` names and keep what this run inherits from it; return why it is refused, or None.

        Runs before this run clears or writes anything: the stage scripts are rendered for a placeholder run directory, which script identity ignores, and a `blocks:` netlist is compared as `_prepare_netlist` would write it.
        """
        if run_dir is None:
            return (
                f"no checkpoint run {self.resume!r}: name a run directory, a run id "
                f"under {pnr_checkpoints.checkpoints_root(self.artefact_dir)}, or latest"
            )
        if version is not None and _parse_version_token(version) is None:
            return (
                f"OpenROAD reports {version!r}, which does not identify a build; "
                "resume needs a release version such as 26Q2-911-g731f"
            )
        inherited = self._stages[: self._stages.index(self.resume_from)]
        inputs = self._checkpoint_inputs(platform, None)
        if self._planned_netlist is not None:
            inputs["netlist"] = self._planned_netlist
        checked = pnr_stages.check_resume(
            run_dir,
            self.resume_from,
            stages=self._stages,
            mode=self._mode,
            openroad_version=version,
            scripts={
                stage: self._stage_script(stage, run_dir="<run>") for stage in inherited
            },
            inputs=inputs,
            fingerprint=_file_fingerprint,
            accept=self.accept_changes,
            base_dir=self.invocation_dir,
        )
        if isinstance(checked, str):
            return checked
        self._resume_source = checked
        for change in checked.accepted:
            log_event(
                logger,
                logging.WARNING,
                "pnr.resume_accepted_change",
                pnr=self.pnr_cfg.get_name(),
                **change,
            )
        return None

    def _restore_inherited_reports(self) -> None:
        """Put back the reports an inherited stage's checkpoint keeps (`pnr_checkpoints.STAGE_REPORTS`), so a run resumed after detailed routing reports that route's DRC count."""
        for stage, kinds in pnr_checkpoints.STAGE_REPORTS.items():
            entry = self._resume_source.checkpoints.get(stage)
            if entry is None:
                continue
            files = entry.get("files") or {}
            for kind, name in kinds.items():
                kept = (files.get(kind) or {}).get("path")
                target = os.path.join(self.artefact_dir, name)
                if kept and os.path.isfile(kept):
                    shutil.copyfile(kept, target)
                elif os.path.lexists(target):
                    os.unlink(target)

    def _resumed_from(self) -> dict | None:
        source = self._resume_source
        if source is None:
            return None
        return {
            "run_id": source.run_id,
            "path": source.run_dir,
            "from": source.from_stage,
            "checkpoint": _checkpoint_name(self._predecessor(source.from_stage)),
        }

    def _accepted_changes(self) -> list[dict] | None:
        """The differences from a fresh run this resumed run accepted, or None when there are none."""
        source = self._resume_source
        return list(source.accepted) if source and source.accepted else None

    def _manifest_staging(self) -> dict:
        """The manifest's staged-run entries (see `pnr_checkpoints.begin_run`)."""
        if not self._staged:
            return {
                "staged": False,
                "stop_after": self.stop_after,
                **({"chain": self._chain_records()} if self._split else {}),
            }
        source = self._resume_source
        return {
            "staged": True,
            "stop_after": self.stop_after,
            "resumed_from": self._resumed_from(),
            "accepted_changes": self._accepted_changes(),
            "chain": self._chain_records(),
            "inherited_checkpoints": source.checkpoints if source else None,
            "dispatch": self._dispatch_record(),
        }

    def _dispatch_record(self) -> dict | None:
        """The manifest's `dispatch` entry: the backend, and each stage job's reservation, the run's `threads:` and the OpenROAD threads that reservation gives (the job sets them again from the CPUs it receives)."""
        if self._dispatch is None:
            return None
        stages = {}
        for stage in self._run_stages():
            resources = self._stage_job_resources(stage)
            plan = self._stage_threads(stage)
            stages[stage] = {
                "cpus": resources.cpus,
                "mem": resources.mem,
                "time": resources.time,
                "threads_requested": plan.requested,
                "threads": plan.count if plan.emit else None,
            }
        return {"backend": self._dispatch.name, "stages": stages}

    def _start_chain_log(self, log_path: str) -> None:
        """Start a staged run's `pnr.log`: empty, or for a resumed run the logs of the stages it inherits."""
        Path(log_path).write_bytes(b"")
        with open(log_path, "ab") as log:
            for entry in self._resume_source.chain if self._resume_source else []:
                path = (entry.get("log") or {}).get("path")
                try:
                    log.write(Path(path).read_bytes())
                except (OSError, TypeError):
                    log.write(
                        f">>> rb: log of inherited stage {entry.get('stage')} "
                        f"not readable: {path}\n".encode()
                    )

    def _run_chain(self, env) -> tuple[int, str, str | None]:
        """Run the stages of `_session_stages` in order (`run_stage`) and return the last session's exit code and stderr, and why the chain stopped if a session exited 0 without ending its stage.

        A staged run's `pnr.log` starts afresh (see `_start_chain_log`); a one-session run's continues after its first session. The chain stops at the first stage that fails, including one whose log has an `[ERROR` line; `_failed_stage` and `_chain_fail_stage` then name it and its `fail_stage`.
        """
        log_path = self._log_path()
        returncode, stderr = 0, ""
        if self._staged:
            self._start_chain_log(log_path)
        with open(log_path, "ab") as log:
            for stage in self._session_stages():
                outcome = run_stage(
                    self._ckpt_run_dir,
                    stage,
                    openroad=self.openroad_executable,
                    log=log,
                    log_path=log_path,
                    cwd=self.artefact_dir,
                    env=env,
                    run_name=self.pnr_cfg.get_name(),
                )
                returncode, stderr = outcome.returncode, outcome.stderr
                if not outcome.ok:
                    self._failed_stage = _checkpoint_name(stage)
                    self._chain_fail_stage = outcome.fail_stage
                    return returncode, stderr, outcome.problem
        return returncode, stderr, None

    def _dispatch_chain(self) -> tuple[int | None, str, str | None]:
        """Run a staged run's stages as one chained job each and return what `_run_chain` returns.

        Every stage script is already written, so the jobs run the configuration as it was at submission. The head blocks until the chain has left the queue, then reads how it ended with signals deferred. When rb gives the jobs up (an interrupt, `max-wait`, a failed submission or wait, or any other exception before the chain's end is read), they are cancelled and the run is finished here (`_dispatch_results`); an exception other than a dispatch failure is then raised again.
        """
        run_dir = self._ckpt_run_dir
        log_path = self._log_path()
        self._start_chain_log(log_path)
        os.makedirs(pnr_dispatch.jobs_dir(run_dir), exist_ok=True)
        self._warn_default_resources()
        openroad = shutil.which(self.openroad_executable) or self.openroad_executable
        chain = pnr_dispatch.StageChain(self._dispatch, run=self.pnr_cfg.get_name())
        try:
            with chain:
                for stage in self._run_stages():
                    chain.submit(
                        PnrStageJobSpec(
                            suite_dir=self.suite_dir,
                            run_name=self.pnr_cfg.get_name(),
                            run_dir=run_dir,
                            stage=stage,
                            openroad=openroad,
                            pnr_log=log_path,
                            resources=self._stage_job_resources(stage),
                            log_path=Path(
                                pnr_dispatch.job_file(run_dir, stage, "slurm.log")
                            ),
                            submission_path=Path(
                                pnr_dispatch.job_file(run_dir, stage, "sbatch")
                            ),
                        )
                    )
                    pnr_dispatch.record_jobs(run_dir, chain)
                chain.wait()
            # A signal here is raised once the chain's end is read, and then finishes the run below.
            with pnr_dispatch.signals_deferred(block=False):
                pnr_dispatch.record_jobs(run_dir, chain, drained=True)
                outcome = pnr_dispatch.chain_outcome(run_dir, chain, log_path=log_path)
        except BaseException as e:
            # A repeated signal ends the wait for the cancelled jobs early, and is raised once the run is finished.
            with pnr_dispatch.signals_deferred(block=False):
                self._dispatch_failure = pnr_dispatch.settle_cancelled_chain(
                    run_dir, chain, log_path=log_path, error=e
                )
                self._openroad_returncode = None
                self._dispatch_results = self._fail_after_openroad(
                    self._dispatch_failure,
                    fail_stage=pnr_dispatch.DISPATCH_FAIL_STAGE,
                )
            if not isinstance(e, FatalRtlBuddyError):
                raise
            return None, "", None
        if outcome.failed_stage is not None:
            self._failed_stage = _checkpoint_name(outcome.failed_stage)
            self._chain_fail_stage = outcome.fail_stage
            self._dispatch_reason = outcome.reason
            self._dispatch_first_line = outcome.stderr_first_line
        return outcome.returncode, outcome.stderr, outcome.problem

    def _continue_in_sessions(self, env) -> tuple[int, str, str | None]:
        """Run the stages after detailed route of a one-session run with post-route repair, once its first session ended with the detailed route's checkpoint and without an `[ERROR` line."""
        name = _checkpoint_name("detailed_route")
        try:
            log_text = Path(self._log_path()).read_text()
        except OSError:
            log_text = ""
        lines = log_text.splitlines()
        marker = f"{_STAGE_DONE_MARKER}{name}"
        if marker not in lines:
            self._failed_stage = name
            self._chain_fail_stage = INCOMPLETE_FAIL_STAGE
            return (
                0,
                "",
                f"stage {name}: "
                + _incomplete_desc(
                    self._ckpt_run_dir, "the end of the stage", marker, log_text
                ),
            )
        if _error_lines(log_text):
            self._failed_stage = name
            return 0, "", None
        return self._run_chain(env)

    def _log_dispatched_rounds(self) -> None:
        """Log the post-route repair rounds of a dispatched run from its progress events: the stage job logged them only to its own log."""
        codes = {
            "post_route_round": ("pnr.post_route_round", logging.INFO),
            "post_route_round_failed": ("pnr.post_route_round_failed", logging.WARNING),
            "post_route_repair_done": ("pnr.post_route_repair_done", logging.INFO),
        }
        for event in pnr_checkpoints.read_progress(self._ckpt_run_dir):
            code = codes.get(event.get("event"))
            if code is not None:
                fields = {k: v for k, v in event.items() if k not in ("event", "t")}
                log_event(
                    logger, code[1], code[0], pnr=self.pnr_cfg.get_name(), **fields
                )

    def _warn_default_resources(self) -> None:
        """Warn when a dispatched run has no `resources:` block, so every stage job gets `cfg-dispatch.resources` or the built-in defaults."""
        if self.pnr_cfg.get_resources() is not None:
            return
        resources = self._stage_job_resources(self._run_stages()[0])
        log_event(
            logger,
            logging.WARNING,
            "pnr.dispatch_resources_default",
            pnr=self.pnr_cfg.get_name(),
            cpus=resources.cpus,
            mem=resources.mem,
            time=resources.time,
        )

    def _queue_backend(self):
        """The backend that looks up an earlier dispatched run's jobs: this run's, or Slurm's; `NoSchedulerClient` on a host without `squeue`."""
        if self._dispatch is not None:
            return self._dispatch
        if shutil.which("squeue") is None:
            raise pnr_dispatch.NoSchedulerClient(
                "this host has no Slurm client to look them up (squeue not found)"
            )
        from ..dispatch.slurm import SlurmDispatchBackend

        return SlurmDispatchBackend(self.root_cfg.get_dispatch_cfg())

    def _warn_hook_commands(self) -> None:
        """Log each hook of this run's sessions that changed global Tcl commands, once per hook and change: a warning for commands that existed before it, which later sessions have in their original form, and info for new ones, whose later use fails as an unknown command."""
        seen = set()
        for event in pnr_checkpoints.read_progress(self._ckpt_run_dir):
            if event.get("event") != "hook_commands":
                continue
            for key, level, code in (
                ("changed", logging.WARNING, "pnr.hook_commands_not_kept"),
                ("added", logging.INFO, "pnr.hook_commands_added"),
            ):
                once = (key, event.get("point"), event.get("path"), str(event.get(key)))
                if event.get(key) and once not in seen:
                    seen.add(once)
                    log_event(
                        logger,
                        level,
                        code,
                        pnr=self.pnr_cfg.get_name(),
                        point=event.get("point"),
                        path=event.get("path"),
                        commands=event.get(key),
                    )

    def _warn_eco_unguarded(self) -> None:
        """Warn once when `eco` post-route repair rounds ran their repairs without the `design_is_routed` override (`eco_repair.tcl`), because this OpenROAD's `repair_timing` does not call it."""
        rounds = [
            event.get("round")
            for event in pnr_checkpoints.read_progress(self._ckpt_run_dir)
            if event.get("event") == "post_route_eco_unguarded"
        ]
        if rounds:
            log_event(
                logger,
                logging.WARNING,
                "pnr.post_route_eco_unguarded",
                pnr=self.pnr_cfg.get_name(),
                rounds=rounds,
            )

    def _unwritten_checkpoint(self, log_text: str) -> str | None:
        """Why a one-session run that reached its end left a requested checkpoint unwritten, or None.

        Such a stage ends where its anchor command runs (`STAGE_ANCHORS`); a hook that wraps that command with `rename` hides it from the tracer.
        """
        if self._staged or self._ckpt_run_dir is None:
            return None
        end = (
            _FLOW_DONE_MARKER
            if self.stop_after is None
            else f"{STOPPED_MARKER}{self.stop_after}"
        )
        if end not in log_text.splitlines():
            return None
        written = {
            e.get("stage")
            for e in pnr_checkpoints.read_progress(self._ckpt_run_dir)
            if e.get("event") == "checkpoint" and e.get("status") == "ok"
        }
        for stage in self._ckpt_stages():
            if stage in written or stage == self.stop_after:
                continue
            error = checkpoint_error(self._ckpt_run_dir, stage)
            if error is not None:
                return f"checkpoint {_checkpoint_name(stage)} was not written: {error}"
            anchor = pnr_checkpoints.STAGE_ANCHORS.get(stage)
            if anchor is None:
                continue
            command, edge = anchor
            return (
                f"checkpoint {_checkpoint_name(stage)} was not written: the {stage} "
                f"stage ends on {'entering' if edge == 'enter' else 'leaving'} "
                f"{command}, which the run never did under that name; wrapping "
                f"{command} with rename is not supported in a one-session run"
            )
        return None

    def _parse_gr_overflow(self, log_text: str) -> int | None:
        """The total overflow in global routing's last usage table, or None without one."""
        totals = _GR_TOTAL_RE.findall(log_text)
        return int(totals[-1]) if totals else None

    def _unfinished_flow(
        self, returncode: int, log_text: str, chain_problem: str | None
    ) -> PnrFailResults | None:
        """Return the FAIL of a run whose OpenROAD exited 0 without ending its flow, or None.

        A chain of stage sessions reports its own session's problem. Otherwise the run must end on its marker: `>>> DONE` as the last step the log announces, or `>>> STOPPED after <stage>` under `--stop-after`. The failure carries `fail_stage: incomplete`, so no `xfail:` excuses it, and it comes before every check of the design the run built.
        """
        if returncode != 0:
            return None
        fail_stage = INCOMPLETE_FAIL_STAGE
        if chain_problem is not None:
            desc = chain_problem + self._hints(log_text)
            fail_stage = self._chain_fail_stage
        elif self._failed_stage is not None:
            return None
        elif self.stop_after is not None:
            marker = f"{STOPPED_MARKER}{self.stop_after}"
            if marker in log_text.splitlines():
                return None
            desc = _incomplete_desc(
                self._ckpt_run_dir,
                f"--stop-after {self.stop_after} finished",
                marker,
                log_text,
            )
        elif not self._staged and not _flow_done(log_text):
            desc = _incomplete_desc(
                self._ckpt_run_dir, "the end of the flow", _FLOW_DONE_MARKER, log_text
            )
        else:
            return None
        log_event(
            logger,
            logging.WARNING,
            "pnr.failed",
            pnr=self.pnr_cfg.get_name(),
            returncode=returncode,
            stage=self._failed_stage,
            log=self._log_path(),
        )
        return self._fail_after_openroad(desc, fail_stage=fail_stage)

    def _stopped_result(self, platform, log_text: str) -> PnrResults:
        """Return the PASS of a run `--stop-after` ended, with the numbers of its stage report."""
        stage = self.stop_after
        report = log_text[log_text.rfind(f"{_STAGE_REPORT_MARKER}{stage}") :]
        ps_per_unit = self._ps_per_unit

        def _ps(value):
            return value * ps_per_unit if value is not None else None

        metrics = {
            "routed": False,
            "mode": self._mode.value,
            "stopped_after": stage,
            "area_um2": self._parse_area_um2(report),
            "cell_count": self._parse_cell_count(log_text),
            "wns_setup_ps": _ps(self._parse_wns(report, "max")),
            "wns_hold_ps": _ps(self._parse_wns(report, "min")),
            "tns_ps": _ps(self._parse_tns(report)),
            "tns_hold_ps": _ps(self._parse_tns(report, "min")),
            **self._macro_pin_limits_fields(log_text),
            **self._cts_root_taps_fields(log_text),
        }
        if stage in pnr_checkpoints.GLOBAL_ROUTED:
            metrics["global_route_overflow"] = self._parse_gr_overflow(
                log_text[: log_text.rfind(f"{_STAGE_REPORT_MARKER}{stage}")]
            )
        if stage in pnr_checkpoints.DETAIL_ROUTED:
            metrics["drc_count"] = self._count_drcs()
        corner_fields = self._corner_fields(platform, report)
        signoff_fields, _failures = self._signoff_fields(
            platform, report, metrics, corner_fields, gate=False
        )
        checkpoint = os.path.join(self._ckpt_run_dir, _checkpoint_name(stage))
        log_event(
            logger,
            logging.INFO,
            "pnr.stopped",
            pnr=self.pnr_cfg.get_name(),
            stage=stage,
            checkpoint=checkpoint,
            **{
                k: v for k, v in metrics.items() if k not in ("routed", "stopped_after")
            },
        )
        probe = "probe " if self._mode is PnrMode.PROBE else ""
        desc = f"P&R {probe}stopped after {stage} (not routed)"
        if stage in pnr_checkpoints.GLOBAL_ROUTED and (
            congested := self._allow_congestion_qualifier(
                platform,
                log_text[: log_text.rfind(f"{_STAGE_REPORT_MARKER}{stage}")],
            )
        ):
            desc += f"; {congested}"
            metrics["allow_congestion"] = True
        if note := self._post_route_note():
            desc += f"; {note}"
        return PnrPassResults(
            name=self.name + "/results",
            desc=desc,
            fields={
                **metrics,
                **corner_fields,
                **signoff_fields,
                **self._blocks_fields(),
                **self._post_route_fields(),
                **self._threads_fields(),
                **(self._close_checkpoints("PASS", None) or {}),
            },
        )

    def run(self) -> PnrResults:
        log_event(
            logger,
            logging.INFO,
            "pnr.start",
            pnr=self.pnr_cfg.get_name(),
            tool=self.openroad_executable,
        )
        if self.run_tag is not None:
            pnr_tag_inputs.mark_attempt(self.artefact_dir)

        option_error = self._stage_option_error()
        # Before the clear removes `latest`.
        resume_dir = (
            pnr_stages.locate_run(self.artefact_dir, self.resume)
            if self.resume is not None and option_error is None
            else None
        )

        if option_error is None:
            # Before anything is cleared: a job of an earlier run would write into this one.
            orphans = pnr_dispatch.live_orphans(self.artefact_dir, self._queue_backend)
            if orphans is not None:
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=orphans.desc(),
                    fail_stage=pnr_dispatch.DISPATCH_FAIL_STAGE,
                )

        # A resume clears only once it is accepted, so a refused one leaves the previous run as it was.
        if self.resume is None:
            self._clear_stale_outputs(include_script=True)

        if option_error is not None:
            return PnrFailResults(
                name=self.name + "/results", desc=option_error, fail_stage="setup"
            )

        if not shutil.which(self.openroad_executable):
            log_event(
                logger,
                logging.WARNING,
                "pnr.no_openroad",
                pnr=self.pnr_cfg.get_name(),
                exe=self.openroad_executable,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"{self.openroad_executable!r} not found",
                fail_stage="setup",
            )

        version = self._probe_openroad_version()
        if version:
            log_event(
                logger,
                logging.INFO,
                "pnr.openroad_version",
                pnr=self.pnr_cfg.get_name(),
                version=version,
                min_version=MIN_OPENROAD_VERSION,
            )
            if self._version_below_min(version):
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.openroad_version_below_min",
                    pnr=self.pnr_cfg.get_name(),
                    version=version,
                    min_version=MIN_OPENROAD_VERSION,
                )

        try:
            platform = self.root_cfg.get_pnr_platform_cfg(self.pnr_cfg.get_platform())
        except Exception as e:
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"platform lookup failed: {e}",
                fail_stage="setup",
            )
        try:
            if not self.pnr_cfg.get_overrides().is_empty():
                platform = platform.with_run_overrides(self.pnr_cfg.get_overrides())
        except FatalRtlBuddyError as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr.setup_invalid",
                pnr=self.pnr_cfg.get_name(),
                error=str(e),
            )
            return PnrFailResults(
                name=self.name + "/results", desc=str(e), fail_stage="setup"
            )
        pdk = platform.get_pdk()
        problem = _pad_ring_setup_problem(self.pnr_cfg, pdk)
        if problem is not None:
            log_event(
                logger,
                logging.ERROR,
                "pnr.setup_invalid",
                pnr=self.pnr_cfg.get_name(),
                error=problem,
            )
            return PnrFailResults(
                name=self.name + "/results", desc=problem, fail_stage="setup"
            )
        if self.pnr_cfg.get_pad_ring() is None and not (
            pdk.get_pin_layer_horizontal() and pdk.get_pin_layer_vertical()
        ):
            log_event(
                logger,
                logging.ERROR,
                "pnr.pin_layers_missing",
                pnr=self.pnr_cfg.get_name(),
                pdk=pdk.get_name(),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    f"PDK '{pdk.get_name()}' needs pin-layers.horizontal and "
                    "pin-layers.vertical: place_pins has no default layers"
                ),
                fail_stage="setup",
            )
        if (
            platform.get_global_route().allow_congestion is True
            and self.pnr_cfg.get_harden()
        ):
            log_event(
                logger,
                logging.ERROR,
                "pnr.allow_congestion_harden",
                pnr=self.pnr_cfg.get_name(),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    "global-route.allow-congestion is for diagnosis and publishes "
                    "no abstract, so the run cannot be harden: true"
                ),
                fail_stage="setup",
            )

        # Check before OpenROAD starts; a missing snippet would otherwise fail minutes in.
        pdn_config = self._pdn_config(platform.get_pdk())
        if self.pnr_cfg.get_pdn() is not None and not pdn_config:
            log_event(
                logger,
                logging.ERROR,
                "pnr.pdn_without_config",
                pnr=self.pnr_cfg.get_name(),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    "pdn: needs a pdn-config (the PDK's or the run's) for the "
                    "global connections and voltage domain"
                ),
                fail_stage="setup",
            )
        if pdn_config and not os.path.isfile(pdn_config):
            log_event(
                logger,
                logging.ERROR,
                "pnr.pdn_config_missing",
                pnr=self.pnr_cfg.get_name(),
                path=pdn_config,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"pdn-config not found: {pdn_config}",
                fail_stage="setup",
            )

        for key, path in platform.get_tcl_hooks().items():
            if not os.path.isfile(path):
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.tcl_hook_missing",
                    pnr=self.pnr_cfg.get_name(),
                    key=key,
                    path=path,
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=f"{key} not found: {path}",
                    fail_stage="setup",
                )

        for point, paths in self.pnr_cfg.get_hooks().items():
            for index, path in enumerate(paths):
                if not os.path.isfile(path):
                    log_event(
                        logger,
                        logging.ERROR,
                        "pnr.run_hook_missing",
                        pnr=self.pnr_cfg.get_name(),
                        point=point,
                        index=index,
                        path=path,
                    )
                    return PnrFailResults(
                        name=self.name + "/results",
                        desc=f"hooks.{point}[{index}] not found: {path}",
                        fail_stage="setup",
                    )

        # Read only after detailed route, so check now, before the checkpoint directory is allocated.
        rcx_rules = platform.get_pdk().get_rcx_rules()
        if rcx_rules and not os.path.isfile(rcx_rules):
            log_event(
                logger,
                logging.ERROR,
                "pnr.rcx_rules_missing",
                pnr=self.pnr_cfg.get_name(),
                path=rcx_rules,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"rcx-rules not found: {rcx_rules}",
                fail_stage="setup",
            )

        # `create_blockage` needs OpenROAD 26Q1, above the general minimum.
        if self.pnr_cfg.get_floorplan().blockages and not self._has_tcl_command(
            "create_blockage"
        ):
            log_event(
                logger,
                logging.ERROR,
                "pnr.blockages_unsupported",
                pnr=self.pnr_cfg.get_name(),
                exe=self.openroad_executable,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    "floorplan.blockages needs OpenROAD's create_blockage "
                    "(26Q1 or newer); this OpenROAD has none"
                ),
                fail_stage="setup",
            )

        # `-no_obstruction_aware` exists on the OpenROAD builds whose CTS is obstruction-aware by default.
        if isinstance(platform.get_cts_obstruction_aware(), bool):
            self._cts_has_no_obstruction_aware = self._has_command_option(
                "clock_tree_synthesis", "-no_obstruction_aware"
            )
            if (
                platform.get_cts_obstruction_aware() is False
                and not self._cts_has_no_obstruction_aware
            ):
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.cts_obstruction_aware_unsupported",
                    pnr=self.pnr_cfg.get_name(),
                    exe=self.openroad_executable,
                    version=version,
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=(
                        "cts-obstruction-aware: false needs a clock_tree_synthesis "
                        "with -no_obstruction_aware; OpenROAD "
                        f"{version or self.openroad_executable} has none"
                    ),
                    fail_stage="setup",
                )

        if platform.get_match_cell_footprint() is True:
            missing = [
                command
                for command in ("repair_design", "repair_timing")
                if not self._has_command_option(command, "-match_cell_footprint")
            ]
            if missing:
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.match_cell_footprint_unsupported",
                    pnr=self.pnr_cfg.get_name(),
                    exe=self.openroad_executable,
                    version=version,
                    commands=missing,
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=(
                        "match-cell-footprint: true needs repair_design and "
                        "repair_timing with -match_cell_footprint; OpenROAD "
                        f"{version or self.openroad_executable} has none on "
                        + " and ".join(missing)
                    ),
                    fail_stage="setup",
                )

        # An abstract carries one corner's Liberty model, which a parent would read as the whole block.
        if self.pnr_cfg.get_harden() and platform.is_multi_corner():
            log_event(
                logger,
                logging.ERROR,
                "pnr.harden_multi_corner",
                pnr=self.pnr_cfg.get_name(),
                platform=self.pnr_cfg.get_platform(),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    f"harden: needs a single-corner platform; "
                    f"'{self.pnr_cfg.get_platform()}' declares corners"
                ),
                fail_stage="setup",
            )

        failed = self._check_corner_constraints(platform, version)
        if failed is not None:
            return failed

        # Before OpenROAD, so a bad planner file or placement override fails in seconds.
        try:
            if self.pnr_cfg.get_placement() is not None:
                platform = platform.with_run_placement(
                    self.pnr_cfg.get_placement(), self.pnr_cfg.get_name()
                )
            # Resolved here, so an incomplete repair block fails as a setup error that names the run.
            platform = platform.with_run_repairs(
                self.pnr_cfg.global_route_repair,
                self.pnr_cfg.post_route_repair,
                self.pnr_cfg.post_cts_repair,
                self.pnr_cfg.get_name(),
            )
            platform.get_global_route_repair()
            platform.get_post_route_repair()
            fp = self.pnr_cfg.get_floorplan()
            if fp.macros_file is not None or fp.pins_file is not None:
                self.pnr_cfg = replace(
                    self.pnr_cfg,
                    floorplan=with_planner_files(self.pnr_cfg.get_name(), fp),
                )
        except FatalRtlBuddyError as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr.setup_invalid",
                pnr=self.pnr_cfg.get_name(),
                error=str(e),
            )
            return PnrFailResults(
                name=self.name + "/results", desc=str(e), fail_stage="setup"
            )

        self._configure_stages(platform)
        stage_problem = pnr_stages.run_option_error(
            self._stages, self._mode, self._requested_stop_after, self.resume_from
        )
        if stage_problem is not None:
            return PnrFailResults(
                name=self.name + "/results", desc=stage_problem, fail_stage="setup"
            )
        legalizer = platform.get_placement_legalizer()
        sticky = self._sticky_legalizer_problem(platform, legalizer)
        if sticky is not None:
            log_event(
                logger,
                logging.ERROR,
                "pnr.setup_invalid",
                pnr=self.pnr_cfg.get_name(),
                error=sticky,
            )
            return PnrFailResults(
                name=self.name + "/results", desc=sticky, fail_stage="setup"
            )
        # OpenROAD 26Q4 made negotiation the default and diamond search `-use_diamond_legalizer`.
        if (
            isinstance(legalizer, dict)
            and legalizer
            and not self._has_command_option(
                "detailed_placement", "-use_diamond_legalizer"
            )
        ):
            log_event(
                logger,
                logging.ERROR,
                "pnr.legalizer_unsupported",
                pnr=self.pnr_cfg.get_name(),
                exe=self.openroad_executable,
                version=version,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    "placement.legalizer needs detailed_placement "
                    "-use_diamond_legalizer, with negotiation the default engine "
                    "(OpenROAD 26Q4 or newer); OpenROAD "
                    f"{version or self.openroad_executable} does not take it"
                ),
                fail_stage="setup",
            )
        # Each round times extracted parasitics.
        if POST_ROUTE_REPAIR_STAGE in self._run_stages() and not rcx_rules:
            log_event(
                logger,
                logging.ERROR,
                "pnr.post_route_repair_without_rcx",
                pnr=self.pnr_cfg.get_name(),
                pdk=platform.get_pdk_name(),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    f"post-route-repair needs rcx-rules on PDK "
                    f"'{platform.get_pdk_name()}': each round times the route on "
                    "extracted parasitics, and the PDK sets no rcx-rules"
                ),
                fail_stage="setup",
            )

        # The finish session writes a SPEF only with `rcx-rules`; a post-route repair without them failed above.
        if (
            "after-extraction" in self.pnr_cfg.get_hooks()
            and "finish" in self._run_stages()
            and not rcx_rules
        ):
            log_event(
                logger,
                logging.ERROR,
                "pnr.after_extraction_without_rcx",
                pnr=self.pnr_cfg.get_name(),
                pdk=platform.get_pdk_name(),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    f"hooks.after-extraction needs rcx-rules on PDK "
                    f"'{platform.get_pdk_name()}': the hooks run on the SPEF that "
                    "extraction writes, and the PDK sets no rcx-rules"
                ),
                fail_stage="setup",
            )

        # A post-route wire RC key reads and sets RC per scene, which needs OpenSTA's scenes and `est::`.
        design = self._post_route.repair_design if self._post_route else None
        rc_key = (
            "repair-design.wire-rc"
            if design is not None and design.wire_rc is not None
            else "timing-wire-rc"
            if self._post_route and self._post_route.timing_wire_rc is not None
            else None
        )
        if rc_key is not None and not all(
            self._has_tcl_command(command)
            for command in ("sta::scenes", "est::set_h_wire_signal_rc_cmd")
        ):
            log_event(
                logger,
                logging.ERROR,
                "pnr.wire_rc_unsupported",
                pnr=self.pnr_cfg.get_name(),
                exe=self.openroad_executable,
                key=rc_key,
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=(
                    f"post-route-repair.{rc_key} needs OpenROAD's "
                    "sta::scenes and est:: wire RC commands (26Q2 or newer); "
                    "this OpenROAD has none"
                ),
                fail_stage="setup",
            )

        netlist_failure = self._tagged_netlist_failure()
        if netlist_failure is not None:
            return netlist_failure
        blocks_failure = self._resolve_blocks(
            platform,
            "this run's gds-mode: strict stream-out"
            if self.emit_gds and self._strict()
            else None,
        )
        if blocks_failure is not None:
            return blocks_failure
        if self.resume is None:
            self._record_consumed_blocks()
        netlist_failure = self._prepare_netlist(write=self.resume is None)
        if netlist_failure is not None:
            return netlist_failure

        try:
            self._ps_per_unit = liberty_time_unit_ps(
                [
                    *(
                        lib
                        for libs in platform.get_sta_corner_lib_paths().values()
                        for lib in libs
                    ),
                    *self.pnr_cfg.get_lib_paths(),
                ]
            )
        except LibertyTimeUnitError as e:
            log_event(
                logger,
                logging.ERROR,
                "pnr.liberty_time_unit_error",
                pnr=self.pnr_cfg.get_name(),
                error=str(e),
                units=e.units,
            )
            return PnrFailResults(
                name=self.name + "/results", desc=str(e), fail_stage="setup"
            )

        # Before the script, so a clamped thread count is reported before OpenROAD starts.
        self._threads()
        if self.resume is not None:
            refused = None
            try:
                # The stages before `--from` are regenerated and checked before anything is cleared or written.
                self._prepare_flow(platform, self.pnr_cfg.get_floorplan())
                refused = self._check_resume(platform, version, resume_dir)
            except Exception as e:
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.template_failed",
                    pnr=self.pnr_cfg.get_name(),
                    error=str(e),
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=f"template error: {e}",
                    fail_stage="setup",
                )
            if refused:
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.resume_refused",
                    pnr=self.pnr_cfg.get_name(),
                    resume=self.resume,
                    from_stage=self.resume_from,
                    reason=refused,
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=f"resume refused: {refused}",
                    fail_stage="resume",
                )
            self._clear_stale_outputs(include_script=True)
            self._record_consumed_blocks()
            self._restore_inherited_reports()
            netlist_failure = self._prepare_netlist()
            if netlist_failure is not None:
                return netlist_failure
        if self._arms_checkpoints():
            try:
                self._ckpt_run_dir = pnr_checkpoints.allocate_run_dir(self.artefact_dir)
                self._record_consumed_blocks(self._ckpt_run_dir)
            except (OSError, RuntimeError) as e:
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.checkpoint_setup_failed",
                    pnr=self.pnr_cfg.get_name(),
                    error=str(e),
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=f"checkpoint setup failed: {e}",
                    fail_stage="setup",
                )
        try:
            if self.resume is None:
                script_path = self._write_script(platform, self.pnr_cfg.get_floorplan())
            else:
                script_path = self._emit_scripts()
        except Exception as e:
            if self._ckpt_run_dir is not None:
                shutil.rmtree(self._ckpt_run_dir, ignore_errors=True)
                self._ckpt_run_dir = None
            log_event(
                logger,
                logging.ERROR,
                "pnr.template_failed",
                pnr=self.pnr_cfg.get_name(),
                error=str(e),
            )
            return PnrFailResults(
                name=self.name + "/results",
                desc=f"template error: {e}",
                fail_stage="setup",
            )

        if self._ckpt_run_dir is not None:
            try:
                manifest = pnr_checkpoints.begin_run(
                    self._ckpt_run_dir,
                    artefact_dir=self.artefact_dir,
                    run=self.pnr_cfg.get_name(),
                    design=self.pnr_cfg.resolve_synth_cfg().get_top(),
                    stages=self._ckpt_stages(),
                    openroad={
                        "path": shutil.which(self.openroad_executable),
                        "version": version,
                    },
                    inputs=self._checkpoint_inputs(platform, script_path),
                    staged=self._manifest_staging(),
                    mode=self._mode.value,
                )
            except Exception as e:
                # Stop before OpenROAD: unrecorded checkpoints would be unidentifiable.
                shutil.rmtree(self._ckpt_run_dir, ignore_errors=True)
                self._ckpt_run_dir = None
                log_event(
                    logger,
                    logging.ERROR,
                    "pnr.checkpoint_setup_failed",
                    pnr=self.pnr_cfg.get_name(),
                    error=str(e),
                )
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=f"checkpoint setup failed: {e}",
                    fail_stage="setup",
                )
            log_event(
                logger,
                logging.INFO,
                "pnr.checkpoints_armed",
                pnr=self.pnr_cfg.get_name(),
                dir=self._ckpt_run_dir,
                stages=list(self._ckpt_stages()),
                staged=self._staged,
                stop_after=self.stop_after,
                resumed_from=(self._resumed_from() or {}).get("run_id"),
                manifest=manifest,
            )

        log_path = self._log_path()
        env = os.environ.copy()
        env.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

        chain_problem = None
        if self._dispatch is not None:
            returncode, stderr_text, chain_problem = self._dispatch_chain()
            self._log_dispatched_rounds()
            self._warn_hook_commands()
            self._warn_eco_unguarded()
        elif self._staged:
            returncode, stderr_text, chain_problem = self._run_chain(env)
            self._warn_hook_commands()
            self._warn_eco_unguarded()
        else:
            # No `-log`: OpenROAD block-buffers that file, so a long route showed nothing for minutes.
            # Its stdout is flushed per message, so it goes to the log directly instead.
            cmd = [
                self.openroad_executable,
                "-no_init",
                "-exit",
                script_path,
            ]
            log_event(
                logger,
                logging.DEBUG,
                "pnr.run_cmd",
                pnr=self.pnr_cfg.get_name(),
                cmd=" ".join(cmd),
                log=log_path,
            )
            # Opened before launch, so a failed launch leaves an empty log, not an old run's violation lines.
            with (
                task_status(f"pnr {self.pnr_cfg.get_name()} [openroad]"),
                open(log_path, "w") as log_file,
            ):
                returncode, stderr_text, _ = _run_session(
                    cmd, stdout=log_file, env=env, cwd=self.artefact_dir
                )

            # Tcl errors go to stderr; append them so the diagnostic survives.
            stderr_text = stderr_text.strip()
            if stderr_text:
                try:
                    with open(log_path, "a") as log_file:
                        log_file.write(stderr_text + "\n")
                except OSError:
                    pass
            if self._split:
                if returncode == 0:
                    returncode, stderr_text, chain_problem = self._continue_in_sessions(
                        env
                    )
                self._warn_hook_commands()
                self._warn_eco_unguarded()
        if self._dispatch_results is not None:
            return self._dispatch_results
        self._openroad_returncode = returncode

        try:
            log_text = Path(log_path).read_text()
        except OSError:
            log_text = ""

        unfinished = self._unfinished_flow(returncode, log_text, chain_problem)
        if unfinished is not None:
            return unfinished

        # Before the exit-code check: the violating instances are the diagnostic.
        self._warn_unmatched_dont_use(
            log_text,
            list(
                dict.fromkeys(
                    [*platform.get_dont_use_cells(), *platform.get_cts_dont_use_cells()]
                )
            ),
        )
        dont_use_hits = self._dont_use_violations(log_text)
        if dont_use_hits:
            log_event(
                logger,
                logging.ERROR,
                "pnr.dont_use_instantiated",
                pnr=self.pnr_cfg.get_name(),
                count=len(dont_use_hits),
                instances=dont_use_hits,
                log=log_path,
            )
            inst, master, pattern = dont_use_hits[0]
            more = (
                f" (+{len(dont_use_hits) - 1} more)" if len(dont_use_hits) > 1 else ""
            )
            return self._fail_after_openroad(
                f"{len(dont_use_hits)} instance(s) of dont-use-cells in the "
                f"routed design: {inst} is {master} (pattern {pattern!r}){more}"
            )

        block_power_errors = [
            line[len(_BLOCK_POWER_ERROR_TAG) :].strip()
            for line in log_text.splitlines()
            if line.startswith(_BLOCK_POWER_ERROR_TAG)
        ]
        for line in log_text.splitlines():
            if line.startswith(_BLOCK_POWER_WARNING_TAG):
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.block_power_warning",
                    pnr=self.pnr_cfg.get_name(),
                    detail=line[len(_BLOCK_POWER_WARNING_TAG) :].strip(),
                )
        if block_power_errors:
            log_event(
                logger,
                logging.ERROR,
                "pnr.block_power_failed",
                pnr=self.pnr_cfg.get_name(),
                count=len(block_power_errors),
                errors=block_power_errors,
                log=log_path,
            )
            more = (
                f" (+{len(block_power_errors) - 1} more)"
                if len(block_power_errors) > 1
                else ""
            )
            return self._fail_after_openroad(
                f"block power: {block_power_errors[0]}{more}"
            )

        incomplete = pnr_placement_check.parse_pins_complete(log_text)
        if incomplete:
            desc = pnr_placement_check.describe_pins_complete(incomplete)
            log_event(
                logger,
                logging.ERROR,
                "pnr.pins_incomplete",
                pnr=self.pnr_cfg.get_name(),
                classes={cls: count for cls, count, _ in incomplete},
                desc=desc,
                log=log_path,
            )
            # `fail_stage` keeps an `xfail:` from excusing pin entries that do not cover the ports.
            return self._fail_after_openroad(desc, fail_stage="pins_complete")

        stage_prefix = f"stage {self._failed_stage}: " if self._failed_stage else ""
        # `_unfinished_flow` reported every chain problem with exit code 0; what is left is a dispatched stage job the scheduler ended, with no exit code.
        if chain_problem is not None:
            log_event(
                logger,
                logging.WARNING,
                "pnr.failed",
                pnr=self.pnr_cfg.get_name(),
                returncode=returncode,
                stage=self._failed_stage,
                log=log_path,
            )
            return self._fail_after_openroad(
                chain_problem + self._hints(log_text),
                fail_stage=self._chain_fail_stage,
            )
        if returncode != 0:
            log_event(
                logger,
                logging.WARNING,
                "pnr.failed",
                pnr=self.pnr_cfg.get_name(),
                returncode=returncode,
                stage=self._failed_stage,
                log=log_path,
            )
            first_line = next((ln for ln in stderr_text.splitlines() if ln.strip()), "")
            if self._dispatch_first_line is not None:
                first_line = self._dispatch_first_line
            desc = f"{stage_prefix}OpenROAD exited with code {returncode}"
            if first_line:
                desc = f"{desc}: {first_line.strip()}"
            if self._dispatch_reason:
                desc = f"{desc} ({self._dispatch_reason})"
            desc += self._hints(log_text)
            if not self._staged and self.stop_after is not None:
                stop_unwritten = checkpoint_error(self._ckpt_run_dir, self.stop_after)
            else:
                stop_unwritten = None
            return self._fail_after_openroad(
                desc,
                fail_stage=CHECKPOINT_FAIL_STAGE
                if stop_unwritten
                else self._chain_fail_stage,
            )

        error_lines, excused = _scan_error_lines(log_text)
        for hook in excused:
            log_event(
                logger,
                logging.WARNING,
                "pnr.hook_error_lines",
                pnr=self.pnr_cfg.get_name(),
                point=hook.point,
                path=hook.path,
                count=len(hook.lines),
                first=hook.lines[0],
                log=log_path,
            )
        if error_lines:
            desc = f"{stage_prefix}{len(error_lines)} ERROR(s) in OpenROAD log"
            if self._dispatch_reason:
                desc = f"{desc} ({self._dispatch_reason})"
            desc += self._hints(log_text)
            return self._fail_after_openroad(desc, fail_stage=self._chain_fail_stage)

        unwritten = self._unwritten_checkpoint(log_text)
        if unwritten is not None:
            return self._fail_after_openroad(
                unwritten, fail_stage=CHECKPOINT_FAIL_STAGE
            )

        if self.stop_after is not None:
            return self._stopped_result(platform, log_text)

        supply_order_failure = self._order_supply_ports()
        if supply_order_failure is not None:
            return self._fail_after_openroad(
                supply_order_failure, fail_stage=OUTPUTS_FAIL_STAGE
            )

        # Logged for every run that got this far; only a pass carries it in the result description.
        no_wire_rc = self._no_wire_rc_qualifier(platform, log_text)
        congested = self._allow_congestion_qualifier(platform, log_text)
        no_rows = self._no_rows_qualifier(log_text)

        final = _final_reports(log_text)
        area = self._parse_area_um2(final)
        cells = self._parse_cell_count(log_text)
        routed_cells, physical_cells = self._parse_routed_cell_counts(log_text)
        wns_setup = self._parse_wns(final, "max")
        wns_hold = self._parse_wns(final, "min")
        tns = self._parse_tns(final)
        tns_hold = self._parse_tns(final, "min")
        drcs = self._count_drcs()

        ps_per_unit = self._ps_per_unit
        metrics = {
            "routed": True,
            "mode": self._mode.value,
            "area_um2": area,
            "cell_count": cells,
            "routed_cell_count": routed_cells,
            "physical_cell_count": physical_cells,
            "wns_setup_ps": wns_setup * ps_per_unit if wns_setup is not None else None,
            "wns_hold_ps": wns_hold * ps_per_unit if wns_hold is not None else None,
            "tns_ps": tns * ps_per_unit if tns is not None else None,
            "tns_hold_ps": tns_hold * ps_per_unit if tns_hold is not None else None,
            "drc_count": drcs,
            **self._parse_electrical(final),
            **self._path_fanout_fields(final),
            **self._clock_latency_fields(platform, final),
            **self._latch_borrow_fields(platform, final),
            **self._allow_congestion_fields(platform, log_text),
            **self._macro_pin_limits_fields(log_text),
            **self._cts_root_taps_fields(log_text),
        }
        corner_fields = self._corner_fields(platform, final)
        signoff_fields, signoff_failures = self._signoff_fields(
            platform, final, metrics, corner_fields, gate=True
        )

        mismatch = self._check_routed_placement(log_text)
        if mismatch is not None:
            # `fail_stage` keeps an `xfail:` from excusing a floorplan the flow did not keep. The routed outputs stay for inspection.
            pnr_abstract.clear_abstract(self.artefact_dir)
            return PnrFailResults(
                name=self.name + "/results",
                desc=mismatch,
                fail_stage="routed_check",
                fields={
                    **metrics,
                    **corner_fields,
                    **signoff_fields,
                    **self._blocks_fields(),
                    **self._post_route_fields(),
                    **self._threads_fields(),
                    **(self._close_checkpoints("FAIL", mismatch) or {}),
                },
            )
        # Logged whether or not it fails the run, so a pass with violators never reads as clean.
        electrical = self._describe_electrical(metrics)
        if electrical:
            log_event(
                logger,
                logging.WARNING,
                "pnr.electrical_violators",
                pnr=self.pnr_cfg.get_name(),
                **{
                    key: metrics.get(key, 0)
                    for key, _word in _ELECTRICAL_FIELDS.values()
                },
                fail_on_electrical=self._gates_electrical(),
                report=os.path.join(self.artefact_dir, "electrical.rpt"),
            )

        export: GdsExport | None = None
        if self.emit_gds:
            design = self.pnr_cfg.resolve_synth_cfg().get_top()
            export = self.export_layout(platform, design)

        if export is not None and self._strict() and not export.delivered:
            # `fail_stage="export"` keeps a timing `xfail:` from excusing this. The routed DEF and ODB stay; staged abstract views go.
            pnr_abstract.clear_abstract(self.artefact_dir)
            return PnrFailResults(
                name=self.name + "/results",
                desc=export.desc,
                fail_stage="export",
                fields={
                    **metrics,
                    **corner_fields,
                    **signoff_fields,
                    **export.result_fields(),
                    **self._blocks_fields(),
                    **self._post_route_fields(),
                    **self._threads_fields(),
                    **(self._close_checkpoints("FAIL", export.desc) or {}),
                },
            )

        legacy_gate = (
            self._signoff is None and bool(electrical) and self._gates_electrical()
        )
        if signoff_failures or legacy_gate:
            # A verdict on the design, so no `fail_stage`: an `xfail:` may excuse it. The routed outputs stay for inspection; no abstract is published.
            pnr_abstract.clear_abstract(self.artefact_dir)
            if legacy_gate:
                desc = _legacy_electrical_desc(electrical)
            else:
                desc = f"signoff failed: {'; '.join(signoff_failures)}"
                log_event(
                    logger,
                    logging.WARNING,
                    "pnr.signoff_failed",
                    pnr=self.pnr_cfg.get_name(),
                    desc=desc,
                    **signoff_fields,
                )
            return PnrFailResults(
                name=self.name + "/results",
                desc=desc,
                fields={
                    **metrics,
                    **corner_fields,
                    **signoff_fields,
                    **(export.result_fields() if export else {}),
                    **self._blocks_fields(),
                    **self._post_route_fields(),
                    **self._threads_fields(),
                    **(self._close_checkpoints("FAIL", desc) or {}),
                },
            )

        abstract_fields: dict = {}
        if self.pnr_cfg.get_harden():
            published = self._publish_abstract(platform, version, export)
            if isinstance(published, str):
                return PnrFailResults(
                    name=self.name + "/results",
                    desc=published,
                    fail_stage="abstract",
                    fields={
                        **metrics,
                        **corner_fields,
                        **signoff_fields,
                        **(export.result_fields() if export else {}),
                        **self._blocks_fields(),
                        **self._post_route_fields(),
                        **self._threads_fields(),
                        **(self._close_checkpoints("FAIL", published) or {}),
                    },
                )
            abstract_fields = published

        log_event(
            logger,
            logging.INFO,
            "pnr.passed",
            pnr=self.pnr_cfg.get_name(),
            **metrics,
            worst_setup_corner=corner_fields.get("worst_setup_corner"),
            worst_hold_corner=corner_fields.get("worst_hold_corner"),
            **signoff_fields,
            gds_status=export.status if export is not None else None,
            log=log_path,
        )
        qualifiers = [
            q
            for q in (
                export.desc if export else "",
                pnr_abstract.stale_qualifier(self._blocks),
                no_wire_rc,
                congested,
                no_rows,
                f"electrical {electrical}" if electrical else "",
                self._post_route_note(),
            )
            if q
        ]
        return PnrPassResults(
            name=self.name + "/results",
            desc=f"P&R passed; {'; '.join(qualifiers)}" if qualifiers else None,
            fields={
                **metrics,
                **corner_fields,
                **signoff_fields,
                **(export.result_fields() if export else {}),
                **abstract_fields,
                **self._blocks_fields(),
                **self._post_route_fields(),
                **self._threads_fields(),
                **(self._close_checkpoints("PASS", None) or {}),
            },
        )
