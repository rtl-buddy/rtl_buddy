"""The synth platform's latch map (`latch-map`, #1116): latches mapped before `dfflibmap`."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest
from serde.yaml import from_yaml

from rtl_buddy.config.model import ModelConfig
from rtl_buddy.config.synth import (
    SynthConfig,
    SynthPlatformConfig,
    SynthPlatformConfigFile,
    SynthToolConfig,
    SynthToolConfigFile,
)
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.tools import synth_yosys
from rtl_buddy.tools.synth_openroad import OpenRoadSynth
from rtl_buddy.tools.synth_yosys import YosysSynth

from test_abc_constr import _Pdk, _Root
from test_split_liberty import _Platform, _ns_lib

BACKENDS = ["yosys", "openroad"]

# ORFS's asap7 `cells_latch_R.v`, with generic cell names.
LATCH_MAP = """\
module $_DLATCH_P_(input E, input D, output Q);
  DHL _TECHMAP_REPLACE_ (.D(D), .CLK(E), .Q(Q));
endmodule

module $_DLATCH_N_(input E, input D, output Q);
  DLL _TECHMAP_REPLACE_ (.D(D), .CLK(E), .Q(Q));
endmodule
"""


class _LatchPlatform(_Platform):
    def __init__(self, libs, latch_map=""):
        super().__init__(libs)
        self._latch_map = latch_map

    def get_latch_map(self):
        return self._latch_map


def _synth(tmp_path, backend, *, latch_map=""):
    sv = tmp_path / "top.sv"
    if not sv.exists():
        sv.write_text("module top; endmodule\n")
    fl = tmp_path / "synth.f"
    fl.write_text(f"{sv}\n")
    lib = _ns_lib(tmp_path / "cells.lib")
    cfg = SynthConfig(
        name=f"g_{backend}",
        desc="g",
        model=ModelConfig(name="top", filelist=[], path=str(tmp_path / "models.yaml")),
        tool=backend,
        constraints=None,
        params=None,
        defines=None,
        platform="p",
        _reglvl=None,
        tool_overrides=None,
        lib_paths=[],
    )
    synth_cls = YosysSynth if backend == "yosys" else OpenRoadSynth
    synth = synth_cls(
        name=f"t/{backend}",
        synth_cfg=cfg,
        tool_cfg=SynthToolConfig(SynthToolConfigFile(name=backend, tool=backend)),
        suite_dir=str(tmp_path),
        root_cfg=_Root(_LatchPlatform([lib], latch_map)),
    )
    write = synth._write_script if backend == "yosys" else synth._write_yosys_script
    return synth, Path(write(str(fl))).read_text().splitlines()


def _options(synth, backend):
    return synth._phys_options(**({"mapped": True} if backend == "yosys" else {}))


# Platform config


def _platform_cfg(text, cfg_dir=""):
    return SynthPlatformConfig(
        from_yaml(SynthPlatformConfigFile, text), lambda _name: _Pdk(), cfg_dir
    )


def test_no_latch_map_by_default():
    assert _platform_cfg("name: p\npdk: k\n").get_latch_map() == ""


def test_a_relative_latch_map_resolves_against_the_root_config(tmp_path):
    cfg = _platform_cfg(
        "name: p\npdk: k\nlatch-map: pdk/asap7/yoSys/cells_latch_R.v\n", str(tmp_path)
    )
    assert cfg.get_latch_map() == str(tmp_path / "pdk/asap7/yoSys/cells_latch_R.v")


def test_an_absolute_latch_map_is_kept(tmp_path):
    cfg = _platform_cfg("name: p\npdk: k\nlatch-map: /maps/l.v\n", str(tmp_path))
    assert cfg.get_latch_map() == "/maps/l.v"


# Script and fingerprint


@pytest.mark.parametrize("backend", BACKENDS)
def test_no_latch_map_adds_no_techmap(tmp_path, backend):
    synth, lines = _synth(tmp_path, backend)
    assert not any(line.startswith("techmap") for line in lines)
    assert "latch_map_sha256" not in _options(synth, backend)


@pytest.mark.parametrize("backend", BACKENDS)
def test_the_latch_map_runs_after_synth_and_before_dfflibmap(tmp_path, backend):
    latch_map = tmp_path / "cells_latch.v"
    latch_map.write_text(LATCH_MAP)
    synth, lines = _synth(tmp_path, backend, latch_map=str(latch_map))
    techmap = lines.index(f"techmap -map {latch_map}")
    synth_line = next(i for i, ln in enumerate(lines) if ln.startswith("synth "))
    dfflibmap = next(i for i, ln in enumerate(lines) if ln.startswith("dfflibmap"))
    assert synth_line < techmap < dfflibmap
    assert _options(synth, backend)["latch_map_sha256"] == (
        hashlib.sha256(LATCH_MAP.encode()).hexdigest()
    )


@pytest.mark.parametrize("backend", BACKENDS)
def test_editing_the_latch_map_changes_the_fingerprint(tmp_path, backend):
    latch_map = tmp_path / "cells_latch.v"
    latch_map.write_text(LATCH_MAP)
    synth, _ = _synth(tmp_path, backend, latch_map=str(latch_map))
    before = _options(synth, backend)["latch_map_sha256"]
    latch_map.write_text(LATCH_MAP.replace("DHL", "DHLx2"))
    assert _options(synth, backend)["latch_map_sha256"] != before


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_missing_latch_map_is_a_config_error(tmp_path, backend):
    missing = tmp_path / "nope.v"
    with pytest.raises(FatalRtlBuddyError, match="latch-map .*nope.v does not exist"):
        _synth(tmp_path, backend, latch_map=str(missing))


@pytest.mark.parametrize("backend", BACKENDS)
def test_run_fails_on_a_missing_latch_map_before_yosys(tmp_path, backend):
    synth, _ = _synth(tmp_path, backend)
    synth.root_cfg = _Root(
        _LatchPlatform(
            [_ns_lib(tmp_path / "cells.lib")], latch_map=str(tmp_path / "nope.v")
        )
    )
    with pytest.raises(FatalRtlBuddyError, match="does not exist"):
        synth.run()


# Real yosys

_LIB = """\
library (c) {
  time_unit : "1ns" ;
  capacitive_load_unit (1, ff) ;
  cell (AND2) {
    area : 1 ;
    pin (A) { direction : input ; capacitance : 1 ; }
    pin (B) { direction : input ; capacitance : 1 ; }
    pin (Y) { direction : output ; function : "A&B" ; }
  }
  cell (INV) {
    area : 1 ;
    pin (A) { direction : input ; capacitance : 1 ; }
    pin (Y) { direction : output ; function : "!A" ; }
  }
  cell (BUF) {
    area : 1 ;
    pin (A) { direction : input ; capacitance : 1 ; }
    pin (Y) { direction : output ; function : "A" ; }
  }
  cell (NAND2) {
    area : 1 ;
    pin (A) { direction : input ; capacitance : 1 ; }
    pin (B) { direction : input ; capacitance : 1 ; }
    pin (Y) { direction : output ; function : "!(A&B)" ; }
  }
  cell (DFF) {
    area : 4 ;
    ff (IQ, IQN) { next_state : "D" ; clocked_on : "CLK" ; }
    pin (D) { direction : input ; capacitance : 1 ; }
    pin (CLK) { direction : input ; capacitance : 1 ; clock : true ; }
    pin (Q) { direction : output ; function : "IQ" ; }
  }
}
"""

# No latch cells: since Yosys 0.69 `dfflibmap` maps a latch to a Liberty latch cell when the
# library has one, so only a library without one leaves the latch for the map on every Yosys.

# The issue's case: an enable latch transparent while the clock is low, ANDed with the clock.
_CLOCK_GATE = """\
module top(input clk, input en, input d, output reg q);
  reg en_l;
  always_latch if (!clk) en_l = en;
  wire gclk = clk & en_l;
  always @(posedge gclk) q <= d;
endmodule
"""


def _run_yosys(tmp_path, latch_map):
    """Synthesize the clock gate; return (returncode, log, netlist text or None)."""
    lib = tmp_path / "cells.lib"
    lib.write_text(_LIB)
    (tmp_path / "t.sv").write_text(_CLOCK_GATE)
    netlist = tmp_path / "netlist.v"
    cmds = [f"read_verilog -sv {tmp_path / 't.sv'}", "synth -top top"]
    cmds += synth_yosys.latch_map_cmds(latch_map)
    cmds += [
        f"dfflibmap -liberty {lib}",
        f"abc -liberty {lib}",
        f"write_verilog -noattr {netlist}",
    ]
    out = subprocess.run(
        ["yosys", "-p", "; ".join(cmds)],
        cwd=tmp_path,
        env=synth_yosys.yosys_env(str(tmp_path)),
        capture_output=True,
        text=True,
        check=False,
    )
    text = netlist.read_text() if netlist.exists() else None
    return out.returncode, out.stdout + out.stderr, text


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not installed")
def test_yosys_cannot_map_the_latch_without_the_map(tmp_path):
    """The failure the map fixes, on a library with no latch cell `dfflibmap` can use.

    Yosys before 0.69 writes the latch as an `always @*` block, which OpenROAD's `read_verilog`
    rejects (STA-0171); 0.69 and later stop in `dfflibmap` instead.
    """
    returncode, log, netlist = _run_yosys(tmp_path, "")
    if returncode == 0:
        assert "always" in netlist
    else:
        assert "D latches are not supported" in log


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not installed")
def test_yosys_maps_the_latch_to_a_cell_with_the_map(tmp_path):
    latch_map = tmp_path / "cells_latch.v"
    latch_map.write_text(LATCH_MAP)
    returncode, log, netlist = _run_yosys(tmp_path, str(latch_map))
    assert returncode == 0, log
    assert "always" not in netlist
    assert "DLL " in netlist
    assert "DFF " in netlist
