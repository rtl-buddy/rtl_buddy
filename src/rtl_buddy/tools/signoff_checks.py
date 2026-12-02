"""The checks `rb signoff` runs on a layout, each in its own directory.

Each check writes `check.json` into its directory: its `result`, the violation `count` where the tool reports one, the per-rule counts, and the report and log paths. `result` is `PASS`, `FAIL` (the tool ran and reported violations, or an external check exited non-zero) or `ERROR` (no verdict: a missing tool or input, or a tool that ended without its report). An `ERROR` names its `stage`: `setup` or `tool`.
"""

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ..config.signoff import LVS, MAGIC_DRC, CheckPlan, SignoffInputs
from ..logging_utils import log_event
from ..process_utils import run_managed_process

logger = logging.getLogger(__name__)

CHECK_JSON = "check.json"
PASS, FAIL, ERROR = "PASS", "FAIL", "ERROR"
#: An `ERROR`'s stage: the check could not start, or its tool ended without a verdict.
STAGE_SETUP, STAGE_TOOL = "setup", "tool"

#: Per-rule counts a check keeps, most violated first.
_RULES_KEPT = 50


def check_dir(artefact_dir: str | Path, check: str) -> Path:
    return Path(artefact_dir) / check


def read_check(directory: str | Path) -> dict | None:
    """A check's `check.json`, or `None` when it has none or it is unreadable."""
    try:
        data = json.loads((Path(directory) / CHECK_JSON).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "result" in data else None


def tcl_word(text: str) -> str:
    """`text` as one braced Tcl word; refuses braces and backslashes, which would end or escape it."""
    if any(c in text for c in "{}\\") or "\n" in text:
        raise ValueError(f"{text!r} cannot be quoted for Tcl")
    return "{" + text + "}"


def tcl_list(items) -> str:
    return "{" + " ".join(tcl_word(i) for i in items) + "}"


def _write(directory: Path, result: dict) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / f".{CHECK_JSON}.tmp"
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, directory / CHECK_JSON)
    return result


def _result(plan: CheckPlan, result: str, desc: str, **fields) -> dict:
    out = {"name": plan.name, "kind": plan.kind, "result": result, "desc": desc}
    if plan.advisory:
        out["advisory"] = True
    out.update({k: v for k, v in fields.items() if v is not None})
    return out


def _error(plan: CheckPlan, stage: str, desc: str, **fields) -> dict:
    return _result(plan, ERROR, desc, stage=stage, **fields)


def crashed(plan: CheckPlan, exc: Exception) -> dict:
    """The `ERROR` result of a check that raised instead of returning a result."""
    return _error(plan, STAGE_TOOL, f"the check raised {type(exc).__name__}: {exc}")


def _verdict(plan: CheckPlan, count: int, what: str, **fields) -> dict:
    if count == 0:
        return _result(plan, PASS, f"no {what}", count=0, **fields)
    return _result(plan, FAIL, f"{count} {what}", count=count, **fields)


def _top_rules(rules: dict[str, int]) -> dict[str, int]:
    ranked = sorted(rules.items(), key=lambda kv: (-kv[1], kv[0]))
    return dict(ranked[:_RULES_KEPT])


def _missing_tool(plan: CheckPlan, tool: str) -> dict:
    return _error(
        plan,
        STAGE_SETUP,
        f"{tool} not found on PATH — run `rb tool-check --explain {tool}` "
        "for install instructions",
        tool=tool,
    )


def _run(argv: list[str], *, cwd: Path, log: Path, env: dict) -> int:
    """Run `argv` in `cwd` with its output appended to `log`; return its exit status."""
    with open(log, "a") as out:
        out.write(f"$ {subprocess.list2cmdline(argv)}\n")
        out.flush()
        proc = run_managed_process(
            argv, stdout=out, stderr=subprocess.STDOUT, cwd=str(cwd), env=env
        )
    return proc.returncode


def _env(plan: CheckPlan, cpus: int, extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.update(plan.env)
    env.update(extra or {})
    env.setdefault("OMP_NUM_THREADS", str(cpus))
    return env


def run_check(
    plan: CheckPlan, inputs: SignoffInputs, artefact_dir: str | Path, cpus: int
) -> dict:
    """Run one check into `<artefact_dir>/<check>/`, write its `check.json` and return it."""
    directory = check_dir(artefact_dir, plan.name)
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    started = time.monotonic()
    log_event(
        logger,
        logging.INFO,
        "signoff.check_start",
        check=plan.name,
        kind=plan.kind,
        gds=inputs.gds,
        cpus=cpus,
    )
    if plan.kind != "external" and not os.path.isfile(inputs.gds):
        result = _error(plan, STAGE_SETUP, _no_input(inputs, "GDS", inputs.gds))
    elif plan.kind == "klayout":
        result = _klayout(plan, inputs, directory, cpus)
    elif plan.kind == MAGIC_DRC:
        result = _magic_drc(plan, inputs, directory, cpus)
    elif plan.kind == LVS:
        result = _lvs(plan, inputs, directory, cpus)
    else:
        result = _external(plan, inputs, directory, cpus)
    result["elapsed_s"] = round(time.monotonic() - started, 1)
    result["cpus"] = cpus
    log_event(
        logger,
        logging.INFO,
        "signoff.check_done",
        check=plan.name,
        result=result["result"],
        count=result.get("count"),
        desc=result["desc"],
    )
    return _write(directory, result)


def _no_input(inputs: SignoffInputs, what: str, path: str) -> str:
    if inputs.pnr_run:
        flag = " --gds" if what == "GDS" else ""
        return (
            f"no {what} at {path}; run `rb pnr {inputs.pnr_run} -c "
            f"{inputs.pnr_suite_path}{flag}` first"
        )
    return f"no {what} at {path}"


# ── KLayout ──────────────────────────────────────────────────────────────


def lyrdb_counts(path: Path) -> dict[str, int]:
    """Violations per category in a KLayout report database (`.lyrdb`)."""
    rules: dict[str, int] = {}
    for _event, item in ET.iterparse(path):
        if item.tag != "item":
            continue
        category = (item.findtext("category") or "").strip().strip("'")
        rules[category] = rules.get(category, 0) + 1
        item.clear()
    return rules


def _klayout(plan, inputs, directory: Path, cpus: int) -> dict:
    deck = plan.deck
    exe = shutil.which("klayout")
    if exe is None:
        return _missing_tool(plan, "klayout")
    if not os.path.isfile(deck.runset):
        return _error(plan, STAGE_SETUP, f"no KLayout runset at {deck.runset}")
    report = directory / f"{plan.name}.lyrdb"
    log = directory / f"{plan.name}.log"
    argv = [
        exe,
        "-b",
        "-zz",
        "-r",
        deck.runset,
        "-rd",
        f"input={inputs.gds}",
        "-rd",
        f"topcell={inputs.top}",
        "-rd",
        f"report={report}",
    ]
    defines = dict(deck.defines)
    if deck.cpus_define:
        defines[deck.cpus_define] = str(cpus)
    for key, value in defines.items():
        argv += ["-rd", key if value is None else f"{key}={value}"]
    status = _run(argv, cwd=directory, log=log, env=_env(plan, cpus))
    fields = {"report": str(report), "log": str(log)}
    if status != 0:
        return _error(
            plan,
            STAGE_TOOL,
            f"klayout exited {status} running {os.path.basename(deck.runset)}; "
            f"see {log}",
            **fields,
        )
    if not report.is_file():
        return _error(
            plan,
            STAGE_TOOL,
            f"klayout wrote no report at {report}; see {log}",
            **fields,
        )
    try:
        rules = lyrdb_counts(report)
    except ET.ParseError as e:
        return _error(plan, STAGE_TOOL, f"unreadable report {report}: {e}", **fields)
    count = sum(rules.values())
    return _verdict(
        plan,
        count,
        "violations",
        rules=_top_rules(rules) or None,
        rule_count=len(rules) or None,
        **fields,
    )


# ── Magic ────────────────────────────────────────────────────────────────


def _magic_argv(exe: str, magic, script: Path) -> list[str]:
    argv = [exe, "-dnull", "-noconsole", "-rcfile", magic.rcfile]
    if magic.tech:
        argv += ["-T", magic.tech]
    return [*argv, str(script)]


def _magic_setup_error(plan, magic) -> dict | None:
    if not os.path.isfile(magic.rcfile):
        return _error(plan, STAGE_SETUP, f"no Magic rc file at {magic.rcfile}")
    if magic.tech and not os.path.isfile(magic.tech):
        return _error(plan, STAGE_SETUP, f"no Magic tech file at {magic.tech}")
    return None


#: Marks the line a generated Magic script prints when a command fails, so a failure is told from Magic's own error output.
_MAGIC_ERROR = "rb-signoff-error:"


def _guarded(body: str) -> str:
    return (
        "crashbackups disable\nlocking disable\n"
        f"if {{[catch {{\n{body}\n}} err]}} {{\n"
        f'    puts stderr "{_MAGIC_ERROR} $err"\n    exit 1\n}}\nexit 0\n'
    )


def magic_drc_script(magic, gds: str, top: str, report: Path, summary: Path) -> str:
    flat = (
        f"foreach pattern {tcl_list(magic.flatglob)} {{ gds flatglob $pattern }}\n"
        if magic.flatglob
        else ""
    )
    body = (
        "gds noduplicates true\n"
        "gds readonly true\n"
        "gds maskhints true\n"
        f"{flat}"
        f"gds read {tcl_word(gds)}\n"
        f"load {tcl_word(top)}\n"
        "select top cell\n"
        "drc euclidean on\n"
        f"drc style {tcl_word(magic.drc_style)}\n"
        "drc check\n"
        "drc catchup\n"
        "set oscale [cif scale out]\n"
        f"set rpt [open {tcl_word(str(report))} w]\n"
        f"set sum [open {tcl_word(str(summary))} w]\n"
        "foreach {why boxes} [drc listall why] {\n"
        "    puts $rpt $why\n"
        "    foreach box $boxes {\n"
        "        puts $rpt [format {  %.3fum %.3fum %.3fum %.3fum} "
        "[expr {$oscale * [lindex $box 0]}] [expr {$oscale * [lindex $box 1]}] "
        "[expr {$oscale * [lindex $box 2]}] [expr {$oscale * [lindex $box 3]}]]\n"
        "    }\n"
        '    puts $sum "[llength $boxes]\\t$why"\n'
        "}\n"
        "close $rpt\n"
        "close $sum"
    )
    return _guarded(body)


def read_summary(path: Path) -> dict[str, int]:
    """`<count>\\t<rule>` lines, as the generated Magic script writes them."""
    rules: dict[str, int] = {}
    for line in path.read_text(errors="replace").splitlines():
        count, _, rule = line.partition("\t")
        if count.strip().isdigit():
            rules[rule.strip()] = rules.get(rule.strip(), 0) + int(count)
    return rules


def _magic_drc(plan, inputs, directory: Path, cpus: int) -> dict:
    exe = shutil.which("magic")
    if exe is None:
        return _missing_tool(plan, "magic")
    magic = plan.magic
    bad = _magic_setup_error(plan, magic)
    if bad is not None:
        return bad
    report = directory / "magic-drc.rpt"
    summary = directory / "magic-drc.summary"
    log = directory / "magic-drc.log"
    script = directory / "magic-drc.tcl"
    try:
        script.write_text(
            magic_drc_script(magic, inputs.gds, inputs.top, report, summary)
        )
    except ValueError as e:
        return _error(plan, STAGE_SETUP, str(e))
    status = _run(
        _magic_argv(exe, magic, script), cwd=directory, log=log, env=_env(plan, cpus)
    )
    fields = {"report": str(report), "log": str(log)}
    if status != 0 or not summary.is_file():
        return _error(
            plan,
            STAGE_TOOL,
            f"magic ended without a DRC result (exit {status}){_first_error(log)}; "
            f"see {log}",
            **fields,
        )
    rules = read_summary(summary)
    return _verdict(
        plan,
        sum(rules.values()),
        "violations",
        rules=_top_rules(rules) or None,
        rule_count=len(rules) or None,
        **fields,
    )


def _first_error(log: Path) -> str:
    try:
        for line in log.read_text(errors="replace").splitlines():
            if line.startswith(_MAGIC_ERROR):
                return ": " + line[len(_MAGIC_ERROR) :].strip()
    except OSError:
        pass
    return ""


# ── LVS ──────────────────────────────────────────────────────────────────


def extract_script(
    lvs, gds: str, top: str, extdir: Path, spice: Path, feedback: Path
) -> str:
    lines = [
        "drc off",
        f"gds read {tcl_word(gds)}",
    ]
    if lvs.spice:
        lines.append(f"foreach f {tcl_list(lvs.spice)} {{ readspice $f }}")
    if lvs.abstract_cells:
        lines += [
            "set cells [cellname list allcells]",
            f"foreach rx {tcl_list(lvs.abstract_cells)} {{",
            "    foreach cell $cells {",
            "        if {[regexp $rx $cell]} { load $cell; property LEFview true }",
            "    }",
            "}",
        ]
    lines += [
        f"load {tcl_word(top)} -dereference",
        f"cd {tcl_word(str(extdir))}",
        "extract do local",
        "extract no capacitance",
        "extract no coupling",
        "extract no resistance",
        "extract no adjust",
    ]
    if lvs.extract_unique != "none":
        lines.append(f"extract unique {lvs.extract_unique}")
    lines += ["extract", "ext2spice lvs"]
    if lvs.short_resistor:
        lines.append("ext2spice short resistor")
    lines += [
        f"ext2spice -o {tcl_word(str(spice))} {tcl_word(top + '.ext')}",
        f"feedback save {tcl_word(str(feedback))}",
    ]
    return _guarded("\n".join(lines))


def netgen_setup_script(lvs) -> str:
    """The setup Netgen runs: the PDK's, then the prefixed-cell equates and the run's flatten and ignore lists."""
    lines = [f"source {tcl_word(lvs.setup)}"]
    lines += [
        "foreach cell $cells1 {",
        "    set layout $cell",
        "    while {[regexp {([A-Z][A-Z0-9]_)(.*)} $layout match prefix cellname]} {",
        "        if {([lsearch $cells2 $cell] < 0) && ([lsearch $cells2 $cellname] >= 0)} {",
        '            equate classes "-circuit2 $cellname" "-circuit1 $cell"',
        "        }",
        "        set layout $cellname",
        "    }",
        "}",
    ]
    for cells, command in (
        (lvs.flatten_cells, "flatten class"),
        (lvs.ignore_cells, "ignore class"),
    ):
        if cells:
            lines += [
                f"foreach cell {tcl_list(cells)} {{",
                f'    if {{[lsearch $cells1 $cell] >= 0}} {{ {command} "-circuit1 $cell" }}',
                f'    if {{[lsearch $cells2 $cell] >= 0}} {{ {command} "-circuit2 $cell" }}',
                "}",
            ]
    return "\n".join(lines) + "\n"


def netgen_script(
    lvs, extracted: Path, netlist: str, top: str, setup: Path, report: Path
) -> str:
    lines = [
        f"set circuit1 [readnet spice {tcl_word(str(extracted))}]",
        "set circuit2 [readnet verilog /dev/null]",
    ]
    for path in lvs.spice:
        lines.append(f"readnet spice {tcl_word(path)} $circuit2")
    lines += [
        f"readnet verilog {tcl_word(netlist)} $circuit2",
        f"lvs [list $circuit1 {tcl_word(top)}] [list $circuit2 {tcl_word(top)}] "
        f"{tcl_word(str(setup))} "
        f"{tcl_word(str(report))} -blackbox -json",
    ]
    return "\n".join(lines) + "\n"


def netgen_counts(stats) -> dict[str, int]:
    """The mismatch counts of Netgen's `-json` output, computed as LibreLane's Netgen.LVS step does."""
    if not stats:
        return {}
    top = stats[-1]

    def flat(key):
        return [item for entry in stats for item in (entry.get(key) or [])]

    nets = top.get("nets", [0, 0])
    devices = 0
    if "devices" in top:
        for left, right in zip(*top["devices"]):
            devices += abs(left[1] - right[1])
    pins = 0
    if "pins" in top:
        for left, right in zip(*top["pins"]):
            a = re.sub("!$", "", str(left).lower())
            b = re.sub("!$", "", str(right).lower())
            if a != b and "(no pin)" not in (a, b):
                pins += 1
    return {
        "device_difference": devices,
        "net_difference": abs(nets[0] - nets[1]),
        "property_fail": len(flat("properties")),
        "unmatched_device": len(top.get("badelements", [])),
        "unmatched_net": len(top.get("badnets", [])),
        "unmatched_pin": pins,
    }


def _lvs(plan, inputs, directory: Path, cpus: int) -> dict:
    magic_exe = shutil.which("magic")
    if magic_exe is None:
        return _missing_tool(plan, "magic")
    netgen_exe = shutil.which("netgen")
    if netgen_exe is None:
        return _missing_tool(plan, "netgen")
    bad = _magic_setup_error(plan, plan.magic)
    if bad is not None:
        return bad
    lvs = plan.lvs
    if not inputs.netlist or not os.path.isfile(inputs.netlist):
        what = inputs.netlist or "(none given: set netlist)"
        return _error(plan, STAGE_SETUP, _no_input(inputs, "powered netlist", what))
    for path in (lvs.setup, *lvs.spice):
        if not os.path.isfile(path):
            return _error(plan, STAGE_SETUP, f"no LVS input at {path}")
    env = _env(plan, cpus)
    extdir = directory / "extraction"
    extdir.mkdir()
    extracted = directory / f"{inputs.top}.spice"
    feedback = directory / "extraction.feedback.txt"
    log = directory / "lvs.log"
    script = directory / "extract.tcl"
    setup = directory / "netgen_setup.tcl"
    report = directory / "lvs.rpt"
    lvs_script = directory / "lvs.tcl"
    try:
        script.write_text(
            extract_script(lvs, inputs.gds, inputs.top, extdir, extracted, feedback)
        )
        setup.write_text(netgen_setup_script(lvs))
        lvs_script.write_text(
            netgen_script(lvs, extracted, inputs.netlist, inputs.top, setup, report)
        )
    except ValueError as e:
        return _error(plan, STAGE_SETUP, str(e))
    status = _run(
        _magic_argv(magic_exe, plan.magic, script), cwd=directory, log=log, env=env
    )
    if status != 0 or not extracted.is_file():
        return _error(
            plan,
            STAGE_TOOL,
            f"magic extraction ended without a netlist (exit {status})"
            f"{_first_error(log)}; see {log}",
            log=str(log),
        )
    status = _run(
        [netgen_exe, "-batch", "source", str(lvs_script)],
        cwd=directory,
        log=log,
        env=env,
    )
    stats_path = report.with_suffix(".json")
    fields = {"report": str(report), "log": str(log), "extracted": str(extracted)}
    if not stats_path.is_file():
        return _error(
            plan,
            STAGE_TOOL,
            f"netgen wrote no comparison at {stats_path} (exit {status}); see {log}",
            **fields,
        )
    try:
        counts = netgen_counts(json.loads(stats_path.read_text()))
    except (ValueError, KeyError, IndexError, TypeError) as e:
        return _error(plan, STAGE_TOOL, f"unreadable {stats_path}: {e}", **fields)
    if not counts:
        return _error(plan, STAGE_TOOL, f"{stats_path} compares no circuit", **fields)
    nonzero = {k: v for k, v in counts.items() if v}
    return _verdict(
        plan,
        sum(counts.values()),
        "LVS differences",
        rules=nonzero or None,
        **fields,
    )


# ── External ─────────────────────────────────────────────────────────────


def _external(plan, inputs, directory: Path, cpus: int) -> dict:
    ext = plan.external
    values = {
        "gds": inputs.gds,
        "netlist": inputs.netlist,
        "top": inputs.top,
        "check_dir": str(directory),
        "cpus": str(cpus),
    }
    if isinstance(ext.command, str):
        quoted = {k: shlex.quote(v) for k, v in values.items()}
        argv = ["/bin/sh", "-c", ext.command.format(**quoted)]
    else:
        argv = [a.format(**values) for a in ext.command]
    cwd = (
        Path(os.path.normpath(os.path.join(ext.config_dir, ext.cwd.format(**values))))
        if ext.cwd
        else directory
    )
    log = directory / f"{plan.name}.log"
    fields = {"log": str(log)}
    if not cwd.is_dir():
        return _error(plan, STAGE_SETUP, f"no working directory {cwd}", **fields)
    env = _env(plan, cpus, {k: v.format(**values) for k, v in ext.env.items()})
    try:
        status = _run(argv, cwd=cwd, log=log, env=env)
    except OSError as e:
        return _error(plan, STAGE_SETUP, f"could not start {argv[0]}: {e}", **fields)
    if isinstance(ext.command, str) and status in (126, 127):
        return _error(
            plan,
            STAGE_SETUP,
            f"/bin/sh could not run the command (exit {status}); see {log}",
            exit_status=status,
            **fields,
        )
    if status == 0:
        return _result(plan, PASS, "exited 0", exit_status=0, **fields)
    return _result(
        plan, FAIL, f"exited {status}; see {log}", exit_status=status, **fields
    )
