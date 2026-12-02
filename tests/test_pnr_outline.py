"""Tests for outline floorplans: `floorplan.die-area` and `core-area` as rectilinear vertex lists, and macro footprints.

The geometry is checked in Python (`config/pnr_outline.py`) and under a bare Tcl interpreter (`pnr/outline.tcl`). The end-to-end cases build an L-shaped floorplan on OpenROAD from the generated Tcl and judge it from the database; they need `RTL_BUDDY_ASAP7_DIR`, an ORFS `platforms/asap7` directory.
"""

import os
import re
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path

import pytest
from tcl_eval import _tcl_eval
from test_pnr_floorplan_controls import _floorplan, _load, _render
from test_pnr_floorplan_pins import _platform

from rtl_buddy.config import pnr_outline
from rtl_buddy.config.pnr import (
    PnrMacro,
    PnrPdnFile,
    PnrPdnRingFile,
    PnrPdnStripeFile,
    PnrPin,
    PnrPinFile,
    with_planner_files,
)
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.tools import pnr_abstract, pnr_openroad

#: An L: a 25.92 x 10.8 um bottom arm and a 12.96 x 21.6 um left arm; the notch is (12.96, 10.8)-(25.92, 21.6).
DIE = [[0, 0], [25.92, 0], [25.92, 10.8], [12.96, 10.8], [12.96, 21.6], [0, 21.6]]
#: The die inset by 1.08 um on every edge, inner edges included.
CORE = [
    [1.08, 1.08],
    [24.84, 1.08],
    [24.84, 9.72],
    [11.88, 9.72],
    [11.88, 20.52],
    [1.08, 20.52],
]


def _outline(points) -> tuple:
    return tuple((float(x), float(y)) for x, y in points)


# --- geometry ---------------------------------------------------------------------


def test_outline_area_bbox_and_containment():
    die, core = _outline(DIE), _outline(CORE)

    assert pnr_outline.problem(die) is None
    assert pnr_outline.bbox(die) == (0.0, 0.0, 25.92, 21.6)
    assert pnr_outline.area(core) == pytest.approx(23.76 * 8.64 + 10.8 * 10.8)
    assert pnr_outline.inside(core, die)
    assert not pnr_outline.inside(die, core)
    assert pnr_outline.inside(die, die)
    assert not pnr_outline.inside(pnr_outline.from_rect((14, 12, 16, 14)), die)
    assert pnr_outline.inside(pnr_outline.from_rect((1, 1, 25, 10)), die)


def test_margin_is_the_narrowest_gap_inner_edges_included():
    die = _outline(DIE)
    core = _outline(CORE)
    assert pnr_outline.margin(core, die) == pytest.approx(1.08)
    # A core flush with the die's inner edges leaves no gap there.
    flush = _outline([[1, 1], [24, 1], [24, 10.8], [12.96, 10.8], [12.96, 20], [1, 20]])
    assert pnr_outline.margin(flush, die) == 0.0
    inner = _outline([[3, 3], [23, 3], [23, 8], [10, 8], [10, 19], [3, 19]])
    assert pnr_outline.margin(inner, die) == pytest.approx(2.6)


@pytest.mark.parametrize(
    ("points", "message"),
    [
        ([[0, 0], [10, 0], [10, 10]], "has 3 vertices"),
        ([[0, 0], [10, 0], [10, 10], [5, 12], [0, 10]], "has 5 vertices"),
        ([[0, 0], [10, 0], [10, 10], [5, 15], [0, 10], [0, 5]], "not horizontal"),
        ([[0, 0], [5, 0], [10, 0], [10, 10], [5, 10], [0, 10]], "not a corner"),
        (
            [[0, 0], [10, 0], [10, 10], [5, 10], [5, -5], [0, -5]],
            "must not cross itself",
        ),
    ],
)
def test_bad_outlines_are_named(points, message):
    assert message in pnr_outline.problem(_outline(points))


# --- config -----------------------------------------------------------------------


def test_outline_areas_load_and_report_a_polygon_floorplan(tmp_path):
    fp = _load(tmp_path, die_area=DIE, core_area=CORE).get_floorplan()

    assert fp.die_area == _outline(DIE)
    assert fp.core_area == _outline(CORE)
    assert fp.is_polygon()
    assert fp.ring_margin() == pytest.approx(1.08)


def test_a_rectangle_beside_an_outline_makes_both_outlines(tmp_path):
    fp = _load(
        tmp_path, die_area=DIE, core_area=[1.08, 1.08, 11.88, 9.72]
    ).get_floorplan()

    assert fp.is_polygon()
    assert fp.core_outline() == (
        (1.08, 1.08),
        (11.88, 1.08),
        (11.88, 9.72),
        (1.08, 9.72),
    )


def test_a_closing_vertex_is_dropped(tmp_path):
    fp = _load(tmp_path, die_area=DIE + [DIE[0]], core_area=CORE).get_floorplan()
    assert len(fp.die_area) == 6


def test_a_rectangle_floorplan_is_not_a_polygon(tmp_path):
    fp = _load(
        tmp_path, die_area=[0, 0, 10, 10], core_area=[1, 1, 9, 9]
    ).get_floorplan()
    assert not fp.is_polygon()
    assert fp.die_area == (0.0, 0.0, 10.0, 10.0)


@pytest.mark.parametrize(
    ("floorplan", "message"),
    [
        (
            {"die_area": [[0, 0], [10, 0], [10, 10]], "core_area": CORE},
            r"die-area: the outline has 3 vertices",
        ),
        (
            {"die_area": DIE, "core_area": [[1, 1], [2, 2], [3, 3], [4, 4]]},
            r"core-area: the outline edge from vertex 0 \[1.0, 1.0\] to vertex 1 "
            r"\[2.0, 2.0\] is not horizontal or vertical",
        ),
        (
            {"die_area": DIE, "core_area": [[1, 1], [2], [3, 3], [4, 4]]},
            r"core-area: vertex 1 must be \[x, y\]",
        ),
        (
            {"die_area": [[-1, 0], [10, 0], [10, 10], [-1, 10]], "core_area": CORE},
            "die coordinates, which start at 0",
        ),
        (
            {"die_area": DIE, "core_area": [1, 1, 20, 20]},
            r"core-area \[1.0, 1.0, 20.0, 20.0\] must lie inside die-area \[\[0.0, 0.0\]",
        ),
        (
            {"die_area": DIE, "core_area": [1, 2, 3]},
            r"core-area must be \[x0, y0, x1, y1\] or an outline",
        ),
        (
            {"die_area": DIE, "core_area": CORE, "core_cutouts": [[13, 12, 15, 14]]},
            r"core-cutouts\[0\] \[13.0, 12.0, 15.0, 14.0\] must lie inside core-area",
        ),
    ],
)
def test_bad_outline_floorplans_fail_at_load(tmp_path, floorplan, message):
    with pytest.raises(FatalRtlBuddyError, match=message):
        _load(tmp_path, **floorplan)


def test_a_cutout_inside_the_core_outline_loads(tmp_path):
    fp = _load(
        tmp_path, die_area=DIE, core_area=CORE, core_cutouts=[[2, 12, 6, 16]]
    ).get_floorplan()
    assert fp.core_cutouts == [(2.0, 12.0, 6.0, 16.0)]


def test_a_ring_must_fit_the_narrowest_outline_gap(tmp_path):
    from test_pnr_floorplan_core import _run

    pdn = PnrPdnFile(
        ring=PnrPdnRingFile(layers=["M6", "M5"], width=0.3, spacing=0.3, offset=0.3),
        stripes=[PnrPdnStripeFile(layer="M1", width=0.018, followpins=True)],
    )
    with pytest.raises(
        FatalRtlBuddyError, match=r"leaves 1.08 um between core and die"
    ):
        _run(tmp_path, pdn=pdn, floorplan={"die_area": DIE, "core_area": CORE})


def test_a_side_rule_is_refused_on_an_outline_die(tmp_path):
    with pytest.raises(
        FatalRtlBuddyError,
        match=r"floorplan.pins\[1\]: side left needs a rectangular die",
    ):
        _load(
            tmp_path,
            die_area=DIE,
            core_area=CORE,
            pins=[
                PnrPinFile(names="a", location=[12.96, 15]),
                PnrPinFile(names="b*", side="left"),
            ],
        )


def test_exact_pins_and_side_free_groups_load_on_an_outline_die(tmp_path):
    fp = _load(
        tmp_path,
        die_area=DIE,
        core_area=CORE,
        pins=[
            PnrPinFile(names="a", location=[12.96, 15]),
            PnrPinFile(names="b*", group=True, order=True),
        ],
    ).get_floorplan()
    assert [p.side for p in fp.pins] == [None, None]


def test_a_pins_file_side_rule_is_refused_on_an_outline_die(tmp_path):
    pins_file = tmp_path / "pins.yaml"
    pins_file.write_text("- {names: a, side: top}\n")
    fp = _load(tmp_path, die_area=DIE, core_area=CORE).get_floorplan()
    fp.pins_file = str(pins_file)
    with pytest.raises(
        FatalRtlBuddyError, match=r"pins-file .*\[0\]: side top needs a rectangular die"
    ):
        with_planner_files("fp", fp)


def test_outline_areas_enter_the_config_digest_as_written(tmp_path):
    config = pnr_abstract.abstract_config(
        _load(tmp_path, die_area=DIE, core_area=CORE), _platform(tmp_path)
    )
    assert config["floorplan"]["die_area"] == [[float(x), float(y)] for x, y in DIE]
    rect = pnr_abstract.abstract_config(
        _load(tmp_path, die_area=[0, 0, 10, 10], core_area=[1, 1, 9, 9]),
        _platform(tmp_path),
    )
    assert rect["floorplan"]["die_area"] == [0.0, 0.0, 10.0, 10.0]


# --- generated Tcl ----------------------------------------------------------------


def _outline_floorplan(**fields):
    return _floorplan(die_area=_outline(DIE), core_area=_outline(CORE), **fields)


def test_an_outline_floorplan_renders_vertex_lists_and_the_outlines(tmp_path):
    text = _render(tmp_path, _outline_floorplan())

    assert (
        "initialize_floorplan \\\n"
        "    -site      $SITE \\\n"
        "    -die_area  {0 0 25.92 0 25.92 10.8 12.96 10.8 12.96 21.6 0 21.6} \\\n"
        "    -core_area {1.08 1.08 24.84 1.08 24.84 9.72 11.88 9.72 11.88 20.52 1.08 20.52}\n"
        "# Rectilinear outlines"
    ) in text
    assert "set RB_DIE_OUTLINE [rb::outline::die [ord::get_db_block]]\n" in text
    assert (
        "set RB_CORE_OUTLINE {1.08 1.08 24.84 1.08 24.84 9.72 11.88 9.72 11.88 20.52 "
        "1.08 20.52}\n"
    ) in text
    assert text.index("proc rb::outline::die") < text.index("set RB_DIE_OUTLINE")


def test_an_outline_floorplan_checks_macros_against_the_core_outline(tmp_path):
    text = _render(tmp_path, _outline_floorplan())

    check = (
        "  rb::outline::check_macros $macros "
        "[rb::outline::to_dbu $RB_CORE_OUTLINE $block] $dbu_per_micron\n"
    )
    assert text.count(check) == 1
    assert text.index("rtl_macro_placer -report_directory") < text.index(check)


def test_an_outline_floorplan_reports_utilization_of_the_core_outline(tmp_path):
    text = _render(tmp_path, _outline_floorplan())

    assert (
        'report_design_area\nutl::report "rb: core outline area 321.926 um^2, '
        'utilization [format %.1f [expr {[rsz::design_area] * 1e12 / 321.926400 * 100}]]%"\n'
    ) in text


def test_a_rectangle_floorplan_renders_no_outline_procedures(tmp_path):
    text = _render(
        tmp_path,
        _floorplan(die_area=(0.0, 0.0, 9.0, 9.0), core_area=(1.0, 1.0, 8.0, 8.0)),
    )

    assert "rb::outline" not in text
    assert "RB_DIE_OUTLINE" not in text
    assert "report_design_area\n# The routed" in text


def test_macro_directives_bring_the_footprint_procedures(tmp_path):
    text = _render(
        tmp_path, _floorplan(macros=[PnrMacro(instance="u", location=(1.0, 1.0))])
    )

    assert text.count("proc rb::outline::footprint") == 1
    assert text.index("proc rb::outline::footprint") < text.index(
        "proc rb::macros::apply"
    )
    assert "set RB_CORE_OUTLINE" not in text


# --- outline.tcl under a bare interpreter -----------------------------------------


def _tcl(script: str) -> str:
    source = files("rtl_buddy.pnr").joinpath("outline.tcl").read_text()
    return _tcl_eval(source + "\n" + script)


_DIE_DBU = "{0 0 25920 0 25920 10800 12960 10800 12960 21600 0 21600}"


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        ("{0 0 25920 10800}", "1"),
        ("{0 0 12960 21600}", "1"),
        ("{12000 10000 14000 12000}", "0"),
        ("{14000 12000 16000 14000}", "0"),
        ("{-1 0 100 100}", "0"),
        ("{13000 1000 25920 10800}", "1"),
    ],
)
def test_holds_a_box_only_inside_the_outline(box, expected):
    assert _tcl(f"set result [rb::outline::holds {_DIE_DBU} {box}]") == expected


@pytest.mark.parametrize(
    ("point", "orientation", "expected"),
    [
        ("12960 15000", "", "vertical 12960 10800 21600 -1"),
        ("12500 16300", "", "vertical 12960 10800 21600 -1"),
        ("20000 10800", "", "horizontal 10800 12960 25920 -1"),
        ("25920 5000", "", "vertical 25920 0 10800 -1"),
        ("100 5000", "", "vertical 0 0 21600 1"),
        ("13000 11000", "horizontal", "horizontal 10800 12960 25920 -1"),
        ("13000 11000", "vertical", "vertical 12960 10800 21600 -1"),
    ],
)
def test_nearest_edge_follows_the_outline_and_points_inward(
    point, orientation, expected
):
    script = (
        f"set result [rb::outline::nearest_edge {_DIE_DBU} {point} {{{orientation}}}]"
    )
    assert _tcl(script) == expected


def test_area_of_the_outline():
    assert (
        float(_tcl(f"set result [rb::outline::area {_DIE_DBU}]"))
        == 25920 * 10800 + 12960 * 10800
    )


_MATRICES = {
    "R0": (1, 0, 0, 1),
    "R90": (0, -1, 1, 0),
    "R180": (-1, 0, 0, -1),
    "R270": (0, 1, -1, 0),
    "MY": (-1, 0, 0, 1),
    "MX": (1, 0, 0, -1),
    "MXR90": (0, 1, 1, 0),
    "MYR90": (0, -1, -1, 0),
}


def _placed(box, orient, width, height, x, y):
    """`box` of a master placed with `orient` at lower-left (x, y): OpenDB's orientation matrices, then moved so the master's box starts at (x, y)."""
    a, b, c, d = _MATRICES[orient]

    def apply(px, py):
        return a * px + b * py, c * px + d * py

    master = [apply(px, py) for px, py in ((0, 0), (width, height))]
    ox = x - min(p[0] for p in master)
    oy = y - min(p[1] for p in master)
    corners = [apply(px, py) for px, py in ((box[0], box[1]), (box[2], box[3]))]
    xs = [p[0] + ox for p in corners]
    ys = [p[1] + oy for p in corners]
    return [min(xs), min(ys), max(xs), max(ys)]


@pytest.mark.parametrize("orient", list(_MATRICES))
def test_place_box_applies_opendb_orientations(orient):
    box = (100, 200, 400, 300)
    result = _tcl(
        f"set result [rb::outline::place_box {{100 200 400 300}} {orient} 1000 600 50 70]"
    )
    assert [int(v) for v in result.split()] == _placed(box, orient, 1000, 600, 50, 70)


# --- abstract ---------------------------------------------------------------------


def test_overlap_layers_reads_uncommented_overlap_layers(tmp_path):
    lef = tmp_path / "tech.lef"
    lef.write_text(
        "#LAYER OVERLAP\n#  TYPE OVERLAP ;\n#END OVERLAP\n"
        "LAYER M1\n  TYPE ROUTING ;\nEND M1\n"
        "LAYER outline\n  TYPE OVERLAP ;\nEND outline\n"
    )
    assert pnr_abstract.overlap_layers(str(lef)) == ["outline"]
    lef.write_text("#LAYER OVERLAP\n#  TYPE OVERLAP ;\n#END OVERLAP\n")
    assert pnr_abstract.overlap_layers(str(lef)) == []


# --- end to end -------------------------------------------------------------------

_OPENROAD = shutil.which("openroad")
_ASAP7 = os.environ.get("RTL_BUDDY_ASAP7_DIR")
needs_asap7 = pytest.mark.skipif(
    _OPENROAD is None
    or not _ASAP7
    or not (Path(_ASAP7) / "lef" / "asap7_tech_1x_201209.lef").is_file(),
    reason="needs openroad and RTL_BUDDY_ASAP7_DIR (an ORFS platforms/asap7 directory)",
)

_BLOCK_LEF = """\
VERSION 5.8 ;
BUSBITCHARS "[]" ;
DIVIDERCHAR "/" ;
MACRO blk
  CLASS BLOCK ;
  ORIGIN 0 0 ;
  SIZE 2.16 BY 2.16 ;
  OBS
    LAYER M1 ;
      RECT 0 0 2.16 2.16 ;
  END
END blk
END LIBRARY
"""

_NETLIST = """\
module top (input clk, input i0, output o0, output o1, output o2);
  wire n0, n1;
  DFFHQNx1_ASAP7_75t_R r0 (.CLK(clk), .D(i0), .QN(n0));
  DFFHQNx1_ASAP7_75t_R r1 (.CLK(clk), .D(n0), .QN(n1));
  BUFx2_ASAP7_75t_R b0 (.A(n1), .Y(o0));
  BUFx2_ASAP7_75t_R b1 (.A(n0), .Y(o1));
  BUFx2_ASAP7_75t_R b2 (.A(n1), .Y(o2));
  blk u_blk ();
  blk u_notch ();
endmodule
"""

# The technology LEF of the ASAP7 platform has its OVERLAP layer commented out; the session adds it.
_READ = """\
set p $::env(RTL_BUDDY_ASAP7_DIR)
read_lef $p/lef/asap7_tech_1x_201209.lef
read_lef $p/lef/asap7sc7p5t_28_R_1x_220121a.lef
odb::dbTechLayer_create [[ord::get_db] getTech] OVERLAP OVERLAP
foreach l {INVBUF_RVT_TT_nldm_220122.lib.gz SEQ_RVT_TT_nldm_220123.lib} {
  read_liberty $p/lib/NLDM/asap7sc7p5t_$l
}
set SITE asap7sc7p5t
set PIN_LAYER_H M4
set PIN_LAYER_V M5
set MACRO_CELL_HALOS {}
"""

_DESIGN = """\
set block [ord::get_db_block]
set dbu_per_micron [expr {int([ord::microns_to_dbu 1.0])}]
set site_obj [[lindex [$block getRows] 0] getSite]
set site_grid_dbu [list [$site_obj getWidth] [$site_obj getHeight]]
"""

_PDN = """\
tapcell -distance 25 -tapcell_master TAPCELL_ASAP7_75t_R -endcap_master TAPCELL_ASAP7_75t_R
add_global_connection -net VDD -pin_pattern {^VDD$} -power
add_global_connection -net VSS -pin_pattern {^VSS$} -ground
global_connect
set_voltage_domain -power VDD -ground VSS
define_pdn_grid -name core
add_pdn_stripe -grid core -layer M1 -width 0.018 -followpins
add_pdn_stripe -grid core -layer M2 -width 0.018 -followpins
add_pdn_stripe -grid core -layer M5 -width 0.12 -spacing 0.072 -pitch 2.976 -offset 0.75
add_pdn_connect -grid core -layers {M1 M2}
add_pdn_connect -grid core -layers {M2 M5}
pdngen
"""

#: Rows, instances and supply shapes reaching into the die notch, and every exact pin's box, on RB-* lines.
_REPORT = """\
set notch {12960 10800 25920 21600}
proc rb_in_notch {x0 y0 x1 y1} {
  lassign $::notch nx0 ny0 nx1 ny1
  return [expr {$x0 < $nx1 && $nx0 < $x1 && $y0 < $ny1 && $ny0 < $y1}]
}
set rows 0
foreach row [$block getRows] {
  set b [$row getBBox]
  incr rows [rb_in_notch [$b xMin] [$b yMin] [$b xMax] [$b yMax]]
}
set insts 0
foreach inst [$block getInsts] {
  set b [$inst getBBox]
  incr insts [rb_in_notch [$b xMin] [$b yMin] [$b xMax] [$b yMax]]
}
set shapes 0
set total 0
foreach net [$block getNets] {
  if {![$net isSpecial]} { continue }
  foreach swire [$net getSWires] {
    foreach b [$swire getWires] {
      incr total
      incr shapes [rb_in_notch [$b xMin] [$b yMin] [$b xMax] [$b yMax]]
    }
  }
}
puts "RB-NOTCH rows $rows insts $insts supply $shapes of $total"
foreach name {o0 o1 o2 i0} {
  set b [lindex [[lindex [[$block findBTerm $name] getBPins] 0] getBoxes] 0]
  puts "RB-PIN $name [[$b getTechLayer] getName] [$b xMin] [$b yMin] [$b xMax] [$b yMax]"
}
report_design_area
write_abstract_lef -bloat_occupied_layers top.lef
"""


def _openroad(tmp_path: Path, script: str) -> str:
    path = tmp_path / "run.tcl"
    path.write_text(script)
    proc = subprocess.run(
        [_OPENROAD, "-exit", "-no_init", str(path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    return out


def _l_block(tmp_path: Path) -> str:
    """Floorplan the L block from rb's Tcl: macros, a power grid, exact pins on inner edges; return the log."""
    (tmp_path / "blk.lef").write_text(_BLOCK_LEF)
    (tmp_path / "top.v").write_text(_NETLIST)
    fp = _floorplan(
        die_area=_outline(DIE),
        core_area=_outline(CORE),
        pins=[
            PnrPin(names=("o0",), location=(12.96, 15.0)),
            PnrPin(names=("o1",), location=(20.0, 10.8)),
            PnrPin(names=("o2",), location=(12.5, 16.3)),
            PnrPin(names=("i0",), location=(25.92, 5.0)),
        ],
        macros=[PnrMacro(instance="u_blk", location=(3.0, 3.0))],
    )
    notch = _floorplan(
        die_area=_outline(DIE),
        core_area=_outline(CORE),
        macros=[PnrMacro(instance="u_notch", location=(18.0, 15.0))],
    )
    script = (
        _READ
        + "read_lef blk.lef\nread_verilog top.v\nlink_design top\n"
        + pnr_openroad._initialize_floorplan_tcl(fp)
        + "\nsource $p/openRoad/make_tracks.tcl\n"
        + _DESIGN
        + "set macros [list [$block findInst u_blk]]\n"
        + pnr_openroad._macro_directives_block(fp)
        + pnr_openroad._blockages_block(fp)[1]
        + "set macros [list [$block findInst u_notch]]\n"
        + "if {[catch {\n"
        + pnr_openroad._macro_directives_block(notch)
        + '} err]} { puts "RB-NOTCH-APPLY: $err" }\n'
        + "[$block findInst u_notch] setLocation 18000 15000\n"
        + "if {[catch {\n"
        + pnr_openroad._blockages_block(notch)[1]
        + '} err]} { puts "RB-NOTCH-CHECK: $err" }\n'
        + "[$block findInst u_notch] setLocation 3024 12150\n"
        + "[$block findInst u_notch] setPlacementStatus FIRM\n"
        + _PDN
        + pnr_openroad._floorplan_pins_block(fp)
        + _REPORT
        + pnr_openroad._outline_area_tcl(fp)
        + "\n"
    )
    return _openroad(tmp_path, script)


@pytest.fixture(scope="module")
def l_block(tmp_path_factory):
    if _OPENROAD is None or not _ASAP7:
        pytest.skip("needs openroad and RTL_BUDDY_ASAP7_DIR")
    tmp = tmp_path_factory.mktemp("l_block")
    return tmp, _l_block(tmp)


@needs_asap7
def test_an_l_floorplan_has_no_rows_cells_or_supply_in_the_notch(l_block):
    _, log = l_block
    assert "IFP-0106" in log, log
    match = re.search(r"RB-NOTCH rows (\d+) insts (\d+) supply (\d+) of (\d+)", log)
    assert match, log
    rows, insts, shapes, total = map(int, match.groups())
    assert (rows, insts, shapes) == (0, 0, 0), log
    assert total > 0


def _pins(log: str) -> dict:
    return {
        words[1]: (words[2], tuple(int(v) for v in words[3:7]))
        for words in (line.split() for line in log.splitlines())
        if words and words[0] == "RB-PIN"
    }


@needs_asap7
def test_exact_pins_snap_onto_the_outline_edges_inner_ones_included(l_block):
    _, log = l_block
    pins = _pins(log)
    # The inner vertical edge, x = 12.96 um, entered from the left on the horizontal pin layer.
    assert pins["o0"] == ("M4", (12876, 14976, 12960, 15000)), log
    # A request off the edge moves onto it and onto the track.
    assert pins["o2"] == ("M4", (12876, 16272, 12960, 16296)), log
    # The inner horizontal edge, y = 10.8 um, entered from below on the vertical pin layer.
    assert pins["o1"] == ("M5", (19968, 10716, 19992, 10800)), log
    # An outer edge lands where -force_to_die_boundary puts it on a rectangular die.
    assert pins["i0"] == ("M4", (25836, 4992, 25920, 5016)), log
    assert "-force_to_die_boundary" not in log


@needs_asap7
def test_a_macro_in_the_notch_fails_both_checks(l_block):
    _, log = l_block
    assert "RB-FLOORPLAN-MACRO: 3024 2970 R0 u_blk" in log, log
    assert (
        "RB-NOTCH-APPLY: floorplan.macros[0]: macro u_notch at (18, 15) um, 2.160 x "
        "2.160 um, does not fit inside the core outline floorplan.core-area"
    ) in log, log
    assert (
        "RB-NOTCH-CHECK: macro u_notch reaches outside the core outline: its "
        "footprint box (18, 15)-(20.16, 17.16) um"
    ) in log, log


@needs_asap7
def test_utilization_is_reported_against_the_core_outline(l_block):
    _, log = l_block
    match = re.search(r"Design area (\d+) um\^2 (\d+)% utilization", log)
    ours = re.search(r"rb: core outline area 321.926 um\^2, utilization ([\d.]+)%", log)
    assert match and ours, log
    bbox_util = int(match.group(2))
    assert float(ours.group(1)) > bbox_util


@needs_asap7
def test_the_abstract_carries_the_outline_on_overlap(l_block):
    tmp, _ = l_block
    lef = (tmp / "top.lef").read_text()
    assert "SIZE 25.92 BY 21.6 ;" in lef
    outline = re.search(r"LAYER OVERLAP ;\s+POLYGON\s+([\d. ]+);", lef)
    assert outline, lef
    values = [float(v) for v in outline.group(1).split()]
    assert pnr_outline.area(tuple(zip(values[::2], values[1::2]))) == pytest.approx(
        pnr_outline.area(_outline(DIE))
    )


_PARENT_NETLIST = """\
module parent ();
  top u_l ();
  blk u_r ();
endmodule
"""


def _parent(tmp: Path, orient: str, rect_at: tuple[float, float]) -> str:
    """Place the L block at (4, 4) with `orient` and the small block at `rect_at`, through `rb::macros::apply`."""
    fp = _floorplan(
        die_area=(0.0, 0.0, 60.0, 50.0),
        core_area=(1.08, 1.08, 58.86, 48.6),
        macros=[
            PnrMacro(instance="u_l", location=(4.0, 4.0), orientation=orient),
            PnrMacro(instance="u_r", location=rect_at),
        ],
    )
    (tmp / "parent.v").write_text(_PARENT_NETLIST)
    script = (
        _READ
        + "read_lef blk.lef\nread_lef top.lef\nread_verilog parent.v\nlink_design parent\n"
        + pnr_openroad._initialize_floorplan_tcl(fp)
        + "\n"
        + _DESIGN
        + "set macros [list [$block findInst u_l] [$block findInst u_r]]\n"
        + "if {[catch {\n"
        + pnr_openroad._macro_directives_block(fp)
        + '} err]} { puts "RB-PARENT: $err" } else { puts "RB-PARENT: placed" }\n'
    )
    return _openroad(tmp, script)


def _notch_and_arm(orient: str) -> tuple[tuple[float, float], tuple[float, float]]:
    """Where the small block's lower-left goes to sit in the turned L's notch, and on its arm."""
    width, height = 25.92, 21.6

    def centre(box):
        x0, y0, x1, y1 = _placed(box, orient, width, height, 4.0, 4.0)
        return (round((x0 + x1) / 2 - 1.08, 3), round((y0 + y1) / 2 - 1.08, 3))

    return centre((12.96, 10.8, 25.92, 21.6)), centre((0, 0, 25.92, 10.8))


@needs_asap7
@pytest.mark.parametrize("orient", ["R0", "MX", "R180", "MYR90"])
def test_a_parent_places_a_block_in_an_l_block_s_notch(l_block, tmp_path, orient):
    tmp, _ = l_block
    for name in ("blk.lef", "top.lef"):
        shutil.copy(tmp / name, tmp_path / name)
    notch, arm = _notch_and_arm(orient)

    log = _parent(tmp_path, orient, notch)
    assert "RB-PARENT: placed" in log, log

    log = _parent(tmp_path, orient, arm)
    assert "overlaps fixed macro u_l (floorplan.macros)" in log, log


@pytest.mark.parametrize("overlap", [False, True])
def test_hardening_an_outline_block_warns_without_an_overlap_layer(
    tmp_path, monkeypatch, caplog, overlap
):
    import logging

    from test_pnr_harden import _backend, _fake_tools

    from rtl_buddy.runner.pnr_results import PnrPassResults

    backend = _backend(
        tmp_path, monkeypatch, pnr_overrides={"floorplan": _outline_floorplan()}
    )
    _fake_tools(backend, monkeypatch)
    if overlap:
        (tmp_path / "pdk/lef/tech.lef").write_text(
            "LAYER OVERLAP\n  TYPE OVERLAP ;\nEND OVERLAP\n"
        )

    with caplog.at_level(logging.WARNING):
        res = backend.run()

    assert isinstance(res, PnrPassResults), res.results
    events = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "pnr.abstract_no_overlap_layer"
    ]
    assert len(events) == (0 if overlap else 1)
