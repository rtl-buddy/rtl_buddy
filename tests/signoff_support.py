"""A project with a routed P&R run and stand-in KLayout, Magic and Netgen executables, for `rb signoff` tests.

Each stand-in records its argv in `<bin>/<tool>.calls` and answers as the real tool's report would, with counts taken from environment variables: `FAKE_KLAYOUT_ITEMS` (items per report), `FAKE_MAGIC_DRC` (`<count>\\t<rule>` lines), `FAKE_LVS_NETS` (unmatched nets), and `FAKE_<TOOL>_EXIT` (exit status, before any report is written).
"""

import os
import stat
import sys
from pathlib import Path
from textwrap import dedent

FIXTURES = Path(__file__).parent / "fixtures"

_KLAYOUT = r"""
import os, sys
open(os.path.join(os.path.dirname(__file__), "klayout.calls"), "a").write(repr(sys.argv[1:]) + "\n")
status = int(os.environ.get("FAKE_KLAYOUT_EXIT", "0"))
if status:
    sys.exit(status)
args = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
items = int(os.environ.get("FAKE_KLAYOUT_ITEMS", "0"))
body = "".join(
    f"<item><category>'rule_{i % 2}'</category><cell>top</cell></item>" for i in range(items)
)
open(args["report"], "w").write(f"<report-database><items>{body}</items></report-database>")
"""

_MAGIC = r"""
import os, re, sys
here = os.path.dirname(__file__)
open(os.path.join(here, "magic.calls"), "a").write(repr(sys.argv[1:]) + "\n")
status = int(os.environ.get("FAKE_MAGIC_EXIT", "0"))
if status:
    print("rb-signoff-error: something broke")
    sys.exit(status)
script = open(sys.argv[-1]).read()
summary = re.search(r"set sum \[open \{([^}]*)\} w\]", script)
if summary:
    open(summary.group(1), "w").write(os.environ.get("FAKE_MAGIC_DRC", "").replace("\\t", "\t"))
spice = re.search(r"ext2spice -o \{([^}]*)\}", script)
if spice:
    open(spice.group(1), "w").write(".subckt top a b\n.ends\n")
"""

_NETGEN = r"""
import json, os, re, sys
here = os.path.dirname(__file__)
open(os.path.join(here, "netgen.calls"), "a").write(repr(sys.argv[1:]) + "\n")
status = int(os.environ.get("FAKE_NETGEN_EXIT", "0"))
if status:
    sys.exit(status)
script = open(sys.argv[-1]).read()
report = re.search(r"lvs .* \{[^}]*\} \{([^}]*)\} -blackbox -json", script).group(1)
nets = int(os.environ.get("FAKE_LVS_NETS", "0"))
stats = [{"nets": [10, 10 + nets], "badnets": [{}] * nets, "pins": [["a", "b"], ["a", "b"]]}]
json.dump(stats, open(os.path.splitext(report)[0] + ".json", "w"))
open(report, "w").write("Final result: done\n")
"""

ROOT_CONFIG = dedent("""\
    cfg-pdks:
      - name: "fakepdk"
        site: "core"
        corners:
          typ: "pdk/typ.lib"
        tech-lef: "pdk/tech.lef"
        macro-lef: "pdk/cells.lef"
        signoff-tools:
          env: {FAKE_PDK_ROOT: "/pdk/root"}
          klayout:
            drc:
              runset: "pdk/drc.drc"
              defines: {variant: "D", decks: "all,-density"}
              cpus-define: workers
            density:
              runset: "pdk/drc.drc"
              defines: {variant: "D", decks: "density"}
          magic:
            rcfile: "pdk/magicrc"
            flatglob: ["*_CDNS_*", "*$$*"]
          lvs:
            setup: "pdk/netgen_setup.tcl"
            spice: ["pdk/cells.spice"]
        sim-models:
          files: ["pdk/cells.v", "pdk/primitives.v"]
          defines: {FUNCTIONAL: null}
          power-defines: {USE_POWER_PINS: null}

    cfg-pnr-platforms:
      - name: "fake_typ"
        pdk: "fakepdk"
        corner: "typ"
        cts-buffer: "BUF"
        routing-layers:
          signal: "m2-m4"
          clock: "m3-m4"

    cfg-synth-platforms:
      - name: "fake_synth"
        pdk: "fakepdk"
""")

SYNTH_YAML = dedent("""\
    rtl-buddy-filetype: synth_config
    syntheses:
      - name: "demo_synth"
        desc: "demo"
        model: "demo"
        model_path: "models.yaml"
        tool: "openroad"
        platform: "fake_synth"
        reglvl: 0
""")

MODELS_YAML = dedent("""\
    rtl-buddy-filetype: model_config
    models:
      - name: demo
        top: demo_top
        filelist: ["demo_top.sv"]
""")

PNR_YAML = dedent("""\
    rtl-buddy-filetype: pnr_config
    runs:
      - name: "demo_pnr"
        desc: "demo"
        tool: "openroad"
        synth: "demo_synth"
        synth-path: "synth.yaml"
        floorplan: {utilization: 0.5}
        constraints: "constraints.sdc"
        platform: "fake_typ"
        reglvl: 0
""")


def write_tools(bin_dir: Path) -> Path:
    """Write the stand-in tools into `bin_dir` and return it."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name, body in (("klayout", _KLAYOUT), ("magic", _MAGIC), ("netgen", _NETGEN)):
        path = bin_dir / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def calls(bin_dir: Path, tool: str) -> list[list[str]]:
    path = bin_dir / f"{tool}.calls"
    if not path.exists():
        return []
    import ast

    return [ast.literal_eval(line) for line in path.read_text().splitlines()]


def make_project(root: Path, signoff_yaml: str, *, routed: bool = True) -> Path:
    """A project at `root` with a P&R run `demo_pnr` whose GDS and powered netlist exist when `routed`."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "root_config.yaml").write_text(
        (FIXTURES / "minimal_project" / "root_config.yaml").read_text()
        + "\n"
        + ROOT_CONFIG
    )
    (root / "regression.yaml").write_text(
        (FIXTURES / "minimal_project" / "regression.yaml").read_text()
    )
    pdk = root / "pdk"
    pdk.mkdir(exist_ok=True)
    for name in (
        "typ.lib",
        "tech.lef",
        "cells.lef",
        "drc.drc",
        "magicrc",
        "netgen_setup.tcl",
        "cells.spice",
        "cells.v",
        "primitives.v",
    ):
        (pdk / name).write_text(f"// {name}\n")
    (root / "models.yaml").write_text(MODELS_YAML)
    (root / "demo_top.sv").write_text("module demo_top; endmodule\n")
    (root / "constraints.sdc").write_text("")
    (root / "synth.yaml").write_text(SYNTH_YAML)
    (root / "pnr.yaml").write_text(PNR_YAML)
    (root / "signoff.yaml").write_text(signoff_yaml)
    if routed:
        out = root / "artefacts" / "demo_pnr"
        out.mkdir(parents=True, exist_ok=True)
        (out / "demo_top.gds").write_bytes(b"GDS")
        (out / "demo_top.routed.pwr.v").write_text("module demo_top(); endmodule\n")
        (out / "demo_top.routed.v").write_text("module demo_top(); endmodule\n")
    synth_out = root / "artefacts" / "demo_synth"
    synth_out.mkdir(parents=True, exist_ok=True)
    (synth_out / "synth_netlist.v").write_text("module demo_top(); endmodule\n")
    return root


def tool_env(monkeypatch, bin_dir: Path) -> None:
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for name in (
        "FAKE_KLAYOUT_ITEMS",
        "FAKE_MAGIC_DRC",
        "FAKE_LVS_NETS",
        "FAKE_KLAYOUT_EXIT",
        "FAKE_MAGIC_EXIT",
        "FAKE_NETGEN_EXIT",
    ):
        monkeypatch.delenv(name, raising=False)
