"""`rb signoff`: configuration, the checks' verdicts and failure classes, machine output, and dispatch."""

import json
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace

import pytest

from cli_helpers import run_cli
from signoff_support import calls, make_project, tool_env, write_tools
from tcl_eval import _tcl_eval

from rtl_buddy.config.signoff import SignoffSuiteConfig
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.tools import signoff_checks

_RUN = dedent("""\
    rtl-buddy-filetype: signoff_config
    runs:
      - name: chip
        desc: demo
        pnr: demo_pnr
        pnr-path: pnr.yaml
        advisory: [magic-drc]
        klayout:
          drc: {defines: {threads: 1}}
        external:
          accept:
            command: ["sh", "-c", "echo {top} {gds} > seen.txt; exit $ACCEPT_EXIT"]
            env: {ACCEPT_EXIT: "0"}
        resources:
          cpus: 2
          time: "00:10:00"
          checks:
            klayout-drc: {cpus: 8, mem: 16G, time: "02:00:00"}
    """)


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin_dir = write_tools(tmp_path / "bin")
    tool_env(monkeypatch, bin_dir)
    root = make_project(tmp_path / "repo", _RUN)
    monkeypatch.chdir(root)
    return root, bin_dir


def _payload(result) -> dict:
    line = next(
        line for line in result.stdout.splitlines() if line.startswith('{"command"')
    )
    return json.loads(line)


def _signoff(*args):
    return run_cli("--machine", "signoff", "-c", "signoff.yaml", *args)


def test_a_clean_run_passes_and_records_every_check(project):
    root, bin_dir = project

    result = _signoff("chip")

    assert result.returncode == 0, result.stdout + result.stderr
    row = _payload(result)["payload"]["results"][0]
    assert row["result"] == "PASS"
    assert row["pnr"] == "demo_pnr" and row["top"] == "demo_top"
    assert list(row["checks"]) == [
        "klayout-drc",
        "klayout-density",
        "magic-drc",
        "lvs",
        "accept",
    ]
    assert {c["result"] for c in row["checks"].values()} == {"PASS"}
    assert row["checks"]["klayout-drc"]["count"] == 0
    assert "count" not in row["checks"]["accept"]
    envelope = json.loads((root / "artefacts/chip/result.json").read_text())
    assert envelope["rtl-buddy-filetype"] == "signoff_result"
    assert envelope["result"]["result"] == "PASS"
    gds = str(root / "artefacts/demo_pnr/demo_top.gds")
    assert (root / "artefacts/chip/accept/seen.txt").read_text().split() == [
        "demo_top",
        gds,
    ]


def test_klayout_runs_the_deck_with_pdk_defines_run_overrides_and_the_cpu_count(
    project,
):
    root, bin_dir = project

    _signoff("chip", "--check", "klayout-drc")

    (argv,) = calls(bin_dir, "klayout")
    assert argv[:4] == ["-b", "-zz", "-r", str(root / "pdk/drc.drc")]
    pairs = [argv[i + 1] for i, a in enumerate(argv) if a == "-rd"]
    assert f"input={root / 'artefacts/demo_pnr/demo_top.gds'}" in pairs
    assert "topcell=demo_top" in pairs
    assert "variant=D" in pairs and "decks=all,-density" in pairs
    assert "threads=1" in pairs
    assert any(p.startswith("workers=") and p[8:].isdigit() for p in pairs)


def test_violations_fail_the_run_with_counts_and_rules(project, monkeypatch):
    monkeypatch.setenv("FAKE_KLAYOUT_ITEMS", "3")
    monkeypatch.setenv("FAKE_LVS_NETS", "2")

    result = _signoff("chip")

    assert result.returncode == 1
    row = _payload(result)["payload"]["results"][0]
    assert row["result"] == "FAIL"
    assert "fail_stage" not in row
    assert row["failed_checks"] == ["klayout-drc", "klayout-density", "lvs"]
    drc = row["checks"]["klayout-drc"]
    assert drc["result"] == "FAIL" and drc["count"] == 3
    assert drc["rules"] == {"rule_0": 2, "rule_1": 1}
    assert Path(drc["report"]).name == "klayout-drc.lyrdb"
    lvs = row["checks"]["lvs"]
    assert lvs["count"] == 4
    assert lvs["rules"] == {"net_difference": 2, "unmatched_net": 2}


def test_an_advisory_check_reports_violations_without_failing_the_run(
    project, monkeypatch
):
    monkeypatch.setenv("FAKE_MAGIC_DRC", "4\\tspacing < 0.28um\n1\\twidth")

    result = _signoff("chip")

    assert result.returncode == 0
    row = _payload(result)["payload"]["results"][0]
    magic = row["checks"]["magic-drc"]
    assert magic["result"] == "FAIL" and magic["advisory"] is True
    assert magic["count"] == 5
    assert magic["rules"] == {"spacing < 0.28um": 4, "width": 1}
    assert row["advisory_failed_checks"] == ["magic-drc"]
    assert "magic-drc (advisory): 5 violations" in row["desc"]


def test_magic_drc_flattens_the_configured_cells_before_reading_the_layout(project):
    root, bin_dir = project

    _signoff("chip", "--check", "magic-drc")

    (argv,) = calls(bin_dir, "magic")
    assert argv[:4] == ["-dnull", "-noconsole", "-rcfile", str(root / "pdk/magicrc")]
    script = Path(argv[-1]).read_text()
    assert "foreach pattern {{*_CDNS_*} {*$$*}} { gds flatglob $pattern }" in script
    assert script.index("gds flatglob") < script.index("\ngds read {")
    assert "drc style {drc(full)}" in script


def test_a_tool_that_ends_without_its_report_is_a_tool_error_xfail_never_excuses(
    project, monkeypatch
):
    root, _ = project
    text = (
        (root / "signoff.yaml")
        .read_text()
        .replace("desc: demo", "desc: demo\n    xfail: true")
    )
    (root / "signoff.yaml").write_text(text)
    monkeypatch.setenv("FAKE_MAGIC_EXIT", "3")

    result = _signoff("chip", "--check", "magic-drc", "--check", "lvs")

    assert result.returncode == 1
    row = _payload(result)["payload"]["results"][0]
    assert row["result"] == "FAIL"
    assert row["fail_stage"] == "tool"
    assert row["error_checks"] == ["magic-drc", "lvs"]
    magic = row["checks"]["magic-drc"]
    assert magic["result"] == "ERROR" and magic["stage"] == "tool"
    assert "something broke" in magic["desc"]


def test_a_missing_tool_is_a_setup_error_naming_tool_check(project, monkeypatch):
    _, bin_dir = project
    (bin_dir / "netgen").unlink()

    result = _signoff("chip", "--check", "lvs")

    row = _payload(result)["payload"]["results"][0]
    assert row["fail_stage"] == "setup"
    assert "rb tool-check --explain netgen" in row["checks"]["lvs"]["desc"]


def test_a_missing_gds_names_the_pnr_command_that_writes_it(tmp_path, monkeypatch):
    bin_dir = write_tools(tmp_path / "bin")
    tool_env(monkeypatch, bin_dir)
    root = make_project(tmp_path / "repo", _RUN, routed=False)
    monkeypatch.chdir(root)

    result = _signoff("chip", "--check", "klayout-drc")

    row = _payload(result)["payload"]["results"][0]
    assert row["fail_stage"] == "setup"
    desc = row["checks"]["klayout-drc"]["desc"]
    assert f"rb pnr demo_pnr -c {root / 'pnr.yaml'} --gds" in desc
    assert calls(bin_dir, "klayout") == []


def test_an_external_check_fails_on_a_nonzero_exit(project, monkeypatch):
    root, _ = project
    text = (
        (root / "signoff.yaml")
        .read_text()
        .replace('ACCEPT_EXIT: "0"', 'ACCEPT_EXIT: "5"')
    )
    (root / "signoff.yaml").write_text(text)

    result = _signoff("chip", "--check", "accept")

    row = _payload(result)["payload"]["results"][0]
    assert row["result"] == "FAIL" and "fail_stage" not in row
    accept = row["checks"]["accept"]
    assert accept["exit_status"] == 5
    assert Path(accept["log"]).is_file()


def test_a_given_layout_runs_without_a_pnr_run(project):
    root, bin_dir = project
    (root / "chip.gds").write_bytes(b"GDS")
    (root / "signoff.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: signoff_config
        runs:
          - name: given
            gds: chip.gds
            pdk: fakepdk
            checks: [klayout-drc]
        """)
    )

    result = _signoff("given")

    row = _payload(result)["payload"]["results"][0]
    assert row["result"] == "PASS"
    assert row["top"] == "chip" and "pnr" not in row
    (argv,) = calls(bin_dir, "klayout")
    assert f"input={root / 'chip.gds'}" in argv


def test_the_summary_lists_each_check_and_marks_advisory_failures(project, monkeypatch):
    import rtl_buddy.rtl_buddy as rbmod

    tables = {}
    monkeypatch.setattr(
        rbmod, "render_summary", lambda **kw: tables.update({kw["title"]: kw["rows"]})
    )
    monkeypatch.setenv("FAKE_MAGIC_DRC", "2\\twidth")

    result = run_cli(
        "signoff",
        "-c",
        "signoff.yaml",
        "chip",
        "--check",
        "klayout-drc",
        "--check",
        "magic-drc",
    )

    assert result.returncode == 0
    checks = {r["check"]: r for r in tables["Sign-off Checks"]}
    assert checks["klayout-drc"]["result"] == "PASS"
    assert checks["magic-drc"]["result"] == "FAIL (advisory)"
    assert checks["magic-drc"]["count"] == 2
    assert tables["Sign-off Results Summary"][0]["result"] == "PASS"


def test_list_names_the_runs(project):
    result = run_cli("--machine", "signoff", "-c", "signoff.yaml", "--list")

    assert _payload(result)["payload"]["names"] == ["chip"]


def _suite(tmp_path, body: str) -> Path:
    path = tmp_path / "signoff.yaml"
    path.write_text("rtl-buddy-filetype: signoff_config\nruns:\n" + dedent(body))
    return path


@pytest.mark.parametrize(
    ("body", "message"),
    [
        pytest.param(
            "  - name: a\n    pnr: x\n    pnr-path: p.yaml\n    gds: a.gds\n",
            "cannot also set gds",
            id="pnr-and-gds",
        ),
        pytest.param(
            "  - name: a\n    pnr: x\n", "pnr and pnr-path go together", id="pnr-alone"
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n", "or gds and pdk", id="gds-without-pdk"
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    chekcs: [lvs]\n",
            "unknown key 'chekcs', did you mean 'checks'",
            id="misspelt-key",
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    external:\n"
            "      x: {command: [run, '{layout}']}\n",
            "unknown placeholder 'layout'",
            id="unknown-placeholder",
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    external:\n"
            "      lvs: {command: [true]}\n",
            "reserved for a PDK check",
            id="reserved-external-name",
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    external:\n"
            "      dispatch: {command: [true]}\n",
            "'dispatch' is reserved for the run's dispatch",
            id="external-name-dispatch",
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    external:\n"
            "      result.json: {command: [true]}\n",
            "'result.json' is reserved for the run's result.json",
            id="external-name-result",
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    lvs: {extract-unique: some}\n",
            "extract-unique must be one of",
            id="bad-extract-unique",
        ),
        pytest.param(
            "  - name: a\n    gds: a.gds\n    pdk: p\n    resources:\n"
            "      checks: {lvs: {cpu: 2}}\n",
            "unknown key 'cpu'",
            id="bad-check-resources",
        ),
    ],
)
def test_config_errors_name_the_problem(tmp_path, body, message):
    path = _suite(tmp_path, body)

    with pytest.raises(FatalRtlBuddyError) as error:
        SignoffSuiteConfig(str(path))

    assert message in str(error.value)


def test_a_check_the_pdk_does_not_configure_is_refused(project):
    root, _ = project
    (root / "signoff.yaml").write_text(
        _RUN.replace("advisory: [magic-drc]", "checks: [klayout-antenna]")
    )

    result = _signoff("chip")

    row = _payload(result)["payload"]["results"][0]
    assert row["fail_stage"] == "setup"
    assert "check 'klayout-antenna' is not available" in row["desc"]
    assert "klayout-drc, klayout-density, magic-drc, lvs, accept" in row["desc"]


def test_resources_for_a_check_the_run_does_not_have_are_refused(project):
    root, _ = project
    (root / "signoff.yaml").write_text(
        _RUN.replace("klayout-drc: {cpus: 8", "klayout-dcr: {cpus: 8")
    )

    result = _signoff("chip")

    row = _payload(result)["payload"]["results"][0]
    assert row["fail_stage"] == "setup"
    assert (
        "resources.checks.klayout-dcr sizes a check the run does not have"
        in (row["desc"])
    )


def test_check_option_must_name_a_planned_check(project):
    result = _signoff("chip", "--check", "nope")

    row = _payload(result)["payload"]["results"][0]
    assert (
        "does not run nope; its checks: klayout-drc, klayout-density, magic-drc, "
        "lvs, accept"
    ) in row["desc"]


def test_lyrdb_counts_items_per_category(tmp_path):
    report = tmp_path / "r.lyrdb"
    report.write_text(
        "<report-database><categories><category><name>M1.1</name></category>"
        "</categories><items>"
        "<item><category>'M1.1'</category></item>"
        "<item><category>'M1.1'</category></item>"
        "<item><category>'V1.2'</category></item>"
        "</items></report-database>"
    )

    assert signoff_checks.lyrdb_counts(report) == {"M1.1": 2, "V1.2": 1}


def test_netgen_counts_follow_the_comparison_json():
    stats = [
        {"properties": [{}, {}]},
        {
            "nets": [10, 12],
            "devices": [[["nfet", 4], ["pfet", 4]], [["nfet", 5], ["pfet", 4]]],
            "pins": [["A", "vdd!"], ["B", "VDD"]],
            "badnets": [{}],
            "badelements": [],
        },
    ]

    assert signoff_checks.netgen_counts(stats) == {
        "device_difference": 1,
        "net_difference": 2,
        "property_fail": 2,
        "unmatched_device": 0,
        "unmatched_net": 1,
        "unmatched_pin": 1,
    }


def test_netgen_counts_pair_the_rows_netgen_aligns_by_class():
    # Netgen pairs each class with its equivalent, which may be named
    # differently, and pads a one-sided class with "(no matching element)".
    stats = [
        {
            "devices": [
                [["XX_inv", 2], ["nfet", 3], ["(no matching element)", 0]],
                [["inv", 2], ["(no matching element)", 0], ["pfet", 1]],
            ],
        },
    ]

    assert signoff_checks.netgen_counts(stats)["device_difference"] == 4


def test_netgen_script_passes_the_top_literally():
    top = "chip[0]$x"
    script = signoff_checks.netgen_script(
        SimpleNamespace(spice=[]),
        Path("/e.spice"),
        "/n.v",
        top,
        Path("/setup.tcl"),
        Path("/lvs.rpt"),
    )
    stubs = (
        "proc readnet args { return 7 }\n"
        "proc lvs {a b args} { global result; set result [join [concat $a $b] |] }\n"
    )

    assert _tcl_eval(stubs + script) == f"7|{top}|7|{top}"


def test_tcl_word_refuses_braces():
    assert signoff_checks.tcl_word("/a b/c") == "{/a b/c}"
    with pytest.raises(ValueError):
        signoff_checks.tcl_word("/a}b")


class _Backend:
    """A dispatch backend that runs each check job in-process when waited on, or loses `lose`."""

    name = "fake"

    def __init__(self, lose=()):
        self.specs = []
        self.lose = set(lose)
        self.cancelled = []

    def submit(self, spec, **_):
        from rtl_buddy.dispatch.base import JobHandle

        self.specs.append(spec)
        return JobHandle(job_id=str(len(self.specs)), spec=spec)

    def wait_all(self, handles, **_):
        for handle in handles:
            if handle.spec.check in self.lose:
                continue
            result = run_cli(
                "--machine",
                "_signoff-check-job",
                handle.spec.run_name,
                "-c",
                handle.spec.signoff_config_path,
                "--check",
                handle.spec.check,
            )
            assert result.returncode == 0, result.stdout + result.stderr

    def cancel_all(self, handles, **_):
        self.cancelled += handles

    def collect_telemetry(self, handles):
        return {
            h.job_id: {"state": "FAILED"} for h in handles if h.spec.check in self.lose
        }


def test_dispatch_runs_one_job_per_check_sized_per_check(project, monkeypatch):
    root, _ = project
    backend = _Backend(lose={"lvs"})
    from rtl_buddy.rtl_buddy import RtlBuddy

    monkeypatch.setattr(
        RtlBuddy, "_signoff_dispatch_backend", lambda self, name: backend
    )

    result = _signoff("chip", "--dispatch", "slurm")

    sizes = {
        s.check: (s.resources.cpus, s.resources.mem, s.resources.time)
        for s in backend.specs
    }
    assert sizes["klayout-drc"] == (8, "16G", "02:00:00")
    assert sizes["lvs"][0] == 2 and sizes["lvs"][2] == "00:10:00"
    from rtl_buddy.dispatch.argv import job_argv

    argv = job_argv(backend.specs[0])
    assert argv[argv.index("_signoff-check-job") :] == [
        "_signoff-check-job",
        "chip",
        "-c",
        str(root / "signoff.yaml"),
        "--check",
        "klayout-drc",
    ]
    row = _payload(result)["payload"]["results"][0]
    assert row["checks"]["klayout-drc"]["result"] == "PASS"
    lvs = row["checks"]["lvs"]
    assert lvs["result"] == "ERROR" and lvs["stage"] == "dispatch"
    assert "FAILED" in lvs["desc"]
    assert row["fail_stage"] == "dispatch"
    assert (root / "artefacts/chip/dispatch/klayout-drc.rtl_buddy.log").is_file()


def test_suite_loads_named_runs(tmp_path):
    path = _suite(tmp_path, "  - name: a\n    gds: a.gds\n    pdk: p\n")
    suite = SignoffSuiteConfig(str(path))
    assert suite.get_run_names() == ["a"]
    with pytest.raises(FatalRtlBuddyError, match="signoff run 'b' not found"):
        suite.get_runs("b")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        pytest.param(
            'runset: "pdk/drc.drc"\n          defines: {variant: "D", decks: "all,-density"}',
            'defines: {variant: "D"}',
            "signoff-tools.klayout.drc: runset is required",
            id="deck-without-runset",
        ),
        pytest.param(
            "signoff-tools:",
            "signoff:",
            "unknown key 'signoff'",
            id="timing-gate-block-name",
        ),
        pytest.param(
            "cpus-define: workers",
            "cpu-define: workers",
            "unknown key 'cpu-define'",
            id="misspelt-deck-key",
        ),
        pytest.param(
            'variant: "D", decks: "density"',
            "variant: [D]",
            "variant",
            id="define-not-a-scalar",
        ),
        pytest.param(
            'rcfile: "pdk/magicrc"',
            'tech: "gf"',
            "signoff-tools.magic: rcfile is required",
            id="magic-without-rcfile",
        ),
        pytest.param(
            'files: ["pdk/cells.v", "pdk/primitives.v"]',
            "files: []",
            "files names no model",
            id="sim-models-without-files",
        ),
    ],
)
def test_pdk_signoff_errors_name_the_problem(tmp_path, old, new, message):
    from rtl_buddy.config.root import RootConfig

    root = make_project(tmp_path / "repo", _RUN)
    text = (root / "root_config.yaml").read_text()
    assert old in text
    (root / "root_config.yaml").write_text(text.replace(old, new, 1))

    with pytest.raises(FatalRtlBuddyError) as error:
        RootConfig(name="t", start_dir=str(root))

    assert message in f"{error.value} {error.value.__cause__}"


def test_lvs_without_the_pdk_magic_block_is_refused(project):
    root, _ = project
    text = (root / "root_config.yaml").read_text()
    start = text.index("      magic:")
    end = text.index("      lvs:")
    (root / "root_config.yaml").write_text(text[:start] + text[end:])
    (root / "signoff.yaml").write_text(
        _RUN.replace("advisory: [magic-drc]", "checks: [lvs]")
    )

    result = _signoff("chip")

    row = _payload(result)["payload"]["results"][0]
    assert row["fail_stage"] == "setup"
    assert "configures no signoff-tools.magic rc file" in row["desc"]


def test_an_lvs_netlist_path_tcl_cannot_quote_is_a_setup_error(project):
    root, bin_dir = project
    (root / "chip.gds").write_bytes(b"GDS")
    (root / "net{1}.v").write_text("module chip(); endmodule\n")
    (root / "signoff.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: signoff_config
        runs:
          - name: given
            gds: chip.gds
            netlist: "net{1}.v"
            pdk: fakepdk
            checks: [lvs]
        """)
    )

    result = _signoff("given")

    row = _payload(result)["payload"]["results"][0]
    lvs = row["checks"]["lvs"]
    assert lvs["result"] == "ERROR" and lvs["stage"] == "setup"
    assert "cannot be quoted for Tcl" in lvs["desc"]
    assert calls(bin_dir, "magic") == []


def test_a_check_that_raises_is_its_error_and_the_others_still_run(
    project, monkeypatch
):
    def _boom(*_args):
        raise RuntimeError("deck exploded")

    monkeypatch.setattr(signoff_checks, "_magic_drc", _boom)

    result = _signoff("chip")

    assert result.returncode == 1
    row = _payload(result)["payload"]["results"][0]
    magic = row["checks"]["magic-drc"]
    assert magic["result"] == "ERROR" and magic["stage"] == "tool"
    assert "RuntimeError: deck exploded" in magic["desc"]
    assert magic["advisory"] is True
    assert row["error_checks"] == ["magic-drc"]
    assert row["checks"]["lvs"]["result"] == "PASS"
    assert row["checks"]["accept"]["result"] == "PASS"


def test_a_string_command_gets_shell_quoted_values_and_cwd_follows_the_config(
    project,
):
    root, _ = project
    suite = root / "so"
    (suite / "chip_work").mkdir(parents=True)
    (suite / "signoff.yaml").write_text(
        dedent("""\
        rtl-buddy-filetype: signoff_config
        runs:
          - name: given
            gds: ../chip.gds
            netlist: "../odd dir/$HOME;x.v"
            top: chip
            pdk: fakepdk
            checks: [accept, inside]
            external:
              accept:
                command: "printf '%s\\\\n' {netlist} > seen.txt"
              inside:
                command: ["sh", "-c", "pwd > {check_dir}/cwd.txt"]
                cwd: "{top}_work"
        """)
    )

    result = run_cli("--machine", "signoff", "-c", "so/signoff.yaml", "given")

    row = _payload(result)["payload"]["results"][0]
    assert row["result"] == "PASS", row
    accept = Path(row["checks"]["accept"]["log"]).parent
    assert (accept / "seen.txt").read_text() == f"{root / 'odd dir/$HOME;x.v'}\n"
    inside = Path(row["checks"]["inside"]["log"]).parent
    assert (inside / "cwd.txt").read_text().strip() == str(suite / "chip_work")


def test_a_check_subset_marks_the_result_partial(project):
    root, _ = project

    result = _signoff("chip", "--check", "lvs", "--check", "klayout-drc")

    row = _payload(result)["payload"]["results"][0]
    assert row["partial"] is True
    assert row["selected_checks"] == ["klayout-drc", "lvs"]
    saved = json.loads((root / "artefacts/chip/result.json").read_text())["result"]
    assert saved["partial"] is True and list(saved["checks"]) == ["klayout-drc", "lvs"]

    full = _payload(_signoff("chip"))["payload"]["results"][0]
    assert "partial" not in full and "selected_checks" not in full


def test_a_suite_wide_check_skips_runs_without_it(project):
    root, _ = project
    (root / "signoff.yaml").write_text(
        _RUN
        + "  - name: other\n    desc: other\n    pnr: demo_pnr\n    pnr-path: pnr.yaml\n"
        + "    checks: [klayout-drc]\n"
    )
    (root / "artefacts/other").mkdir(parents=True)
    (root / "artefacts/other/result.json").write_text("{}")

    result = run_cli("--machine", "signoff", "-c", "signoff.yaml", "--check", "accept")

    assert result.returncode == 0, result.stdout + result.stderr
    rows = {r["name"]: r for r in _payload(result)["payload"]["results"]}
    assert rows["chip"]["result"] == "PASS"
    assert rows["chip"]["selected_checks"] == ["accept"]
    assert rows["other"]["result"] == "SKIP"
    assert "runs none of the selected checks (accept)" in rows["other"]["desc"]
    assert (root / "artefacts/other/result.json").read_text() == "{}"

    named = _signoff("other", "--check", "accept")
    desc = _payload(named)["payload"]["results"][0]["desc"]
    assert "does not run accept; its checks: klayout-drc" in desc
