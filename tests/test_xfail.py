"""Tests for the shared xfail helper (runner/xfail.py) and the suite grading that applies it."""

import json

import pytest

from rtl_buddy import rtl_buddy as rtl_buddy_mod
from rtl_buddy.config.suite import SuiteConfig
from rtl_buddy.config.test import TestConfig as TC
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.logging_utils import setup_logging
from rtl_buddy.rtl_buddy import RtlBuddy
from rtl_buddy.runner.result_io import first_compile_error
from rtl_buddy.runner.test_results import (
    CompileFailResults,
    EarlyStopResults,
    SimTimeoutResults,
    TestPassResults,
    TestResults,
    is_run_failure,
)
from rtl_buddy.runner.xfail import (
    FAIL_STAGE_KEY,
    FAIL_STAGE_REASONS,
    FIRST_ERROR_KEY,
    apply_xfail,
    compile_xfail_match,
    compile_xfail_stage,
    is_pass_with_xfail,
    xfail_mismatch,
    xfail_refusal,
)
from rtl_buddy.tools.vlog_post import UvmVlogPost, VlogPost


class _Result:
    """Stand-in for a results object."""

    def __init__(self, status, desc="d", **extra):
        self.results = {"result": status, "desc": desc, **extra}


# ---------------------------------------------------------------------------
# is_pass_with_xfail
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["PASS", "SKIP", "XFAIL"])
def test_is_pass_true_statuses(status):
    assert is_pass_with_xfail({"result": status}) is True


@pytest.mark.parametrize("status", ["FAIL", "NA", "WHATEVER"])
def test_is_pass_false_statuses(status):
    assert is_pass_with_xfail({"result": status}) is False


def test_is_pass_xpass_nonstrict_passes():
    assert is_pass_with_xfail({"result": "XPASS", "xfail_strict": False}) is True
    # An absent flag means non-strict.
    assert is_pass_with_xfail({"result": "XPASS"}) is True


def test_is_pass_xpass_strict_fails():
    assert is_pass_with_xfail({"result": "XPASS", "xfail_strict": True}) is False


# ---------------------------------------------------------------------------
# apply_xfail
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict", [False, True])
def test_apply_xfail_fail_to_xfail_passes_either_strictness(strict):
    res = _Result("FAIL", desc="boom")
    apply_xfail(res, strict=strict)
    assert res.results["result"] == "XFAIL"
    assert is_pass_with_xfail(res.results) is True
    assert res.results["desc"].startswith("xfail (expected fail): ")
    assert res.results["desc"].endswith("boom")


def test_apply_xfail_pass_nonstrict_to_xpass_still_passes():
    res = _Result("PASS")
    apply_xfail(res, strict=False)
    assert res.results["result"] == "XPASS"
    assert res.results["xfail_strict"] is False
    assert is_pass_with_xfail(res.results) is True
    assert res.results["desc"].startswith("XPASS (expected fail but passed): ")


def test_apply_xfail_pass_strict_to_xpass_fails():
    res = _Result("PASS")
    apply_xfail(res, strict=True)
    assert res.results["result"] == "XPASS"
    assert res.results["xfail_strict"] is True
    assert is_pass_with_xfail(res.results) is False
    assert res.results["desc"].startswith(
        "XPASS (expected fail but passed — strict, failing): "
    )


@pytest.mark.parametrize("status", ["SKIP", "NA"])
def test_apply_xfail_skip_and_na_pass_through(status):
    res = _Result(status, desc="kept")
    apply_xfail(res, strict=True)
    assert res.results["result"] == status
    assert res.results["desc"] == "kept"


def test_apply_xfail_default_strict_is_false():
    res = _Result("PASS")
    apply_xfail(res)
    assert is_pass_with_xfail(res.results) is True


# ---------------------------------------------------------------------------
# xfail_refusal / the stage rule
#
# The marker excuses only a verdict the flow's tool reported. A failure that
# carries FAIL_STAGE_KEY happened instead of a verdict and stays FAIL.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "stage,reason",
    sorted(FAIL_STAGE_REASONS.items()),
)
@pytest.mark.parametrize("strict", [False, True])
def test_apply_xfail_refuses_every_known_stage(stage, reason, strict):
    res = _Result("FAIL", desc="boom", **{FAIL_STAGE_KEY: stage})
    apply_xfail(res, strict=strict)
    assert res.results["result"] == "FAIL"
    assert is_pass_with_xfail(res.results) is False
    # A stage an `xfail_stage` marker can name says so.
    hint = "; set xfail_stage: compile to expect one" if stage == "compile" else ""
    assert res.results["desc"] == f"xfail not applied ({reason}{hint}): boom"
    # Strictness concerns an unexpected pass, so a refusal does not record it.
    assert "xfail_strict" not in res.results


def test_xfail_refusal_is_none_for_a_tool_verdict():
    assert xfail_refusal({"result": "FAIL", "desc": "mismatch at 120ns"}) is None
    # A falsy stage (an explicit null) does not refuse the marker.
    assert xfail_refusal({"result": "FAIL", FAIL_STAGE_KEY: None}) is None


def test_xfail_refusal_reports_an_unknown_stage_verbatim():
    # An unknown stage still refuses the marker.
    assert xfail_refusal({"result": "FAIL", FAIL_STAGE_KEY: "future"}) == "future"


def test_apply_xfail_still_excuses_a_pass_under_a_stage_key():
    # A stage key applies only to failures; a PASS is still an XPASS.
    res = _Result("PASS", **{FAIL_STAGE_KEY: "compile"})
    apply_xfail(res, strict=True)
    assert res.results["result"] == "XPASS"
    assert is_pass_with_xfail(res.results) is False


# ---------------------------------------------------------------------------
# Suite grading as `rb test` sees it
# ---------------------------------------------------------------------------


class _StubBuilderCfg:
    def get_name(self):
        return "verilator"


class _StubRootCfg:
    """Duck-typed root_cfg; `_do_test_suite` only resolves a builder."""

    def resolve_rtl_builder_cfg(self, _test_builder_name=None):
        return _StubBuilderCfg()


def _suite_with_marker(tmp_path, marker: str):
    (tmp_path / "models.yaml").write_text(
        "rtl-buddy-filetype: model_config\n"
        "models:\n  - name: m\n    filelist: [top.sv]\n"
    )
    (tmp_path / "tests.yaml").write_text(
        "rtl-buddy-filetype: test_config\n"
        "testbenches:\n"
        "  - name: tb1\n"
        "    filelist: [tb.sv]\n"
        "tests:\n"
        "  - name: neg_control\n"
        "    desc: a negative control\n"
        "    model: m\n"
        "    model_path: models.yaml\n"
        "    testbench: tb1\n"
        f"    {marker}\n"
    )
    return SuiteConfig(str(tmp_path / "tests.yaml"))


def _run_suite(tmp_path, monkeypatch, marker: str, result_factory):
    # Machine mode exposes the event's structured fields.
    setup_logging(color=False, machine=True, log_path=tmp_path / "rtl_buddy.log")
    suite_cfg = _suite_with_marker(tmp_path, marker)

    class _StubRunner:
        def __init__(self, **_kwargs):
            self.last_compile = None
            self.last_build_stamp = None

        def run(self):
            return result_factory()

    monkeypatch.setattr(rtl_buddy_mod, "TestRunner", _StubRunner)

    rb = RtlBuddy(name="rtl_buddy")
    rb.builder = "verilator"
    rb.root_cfg = _StubRootCfg()
    rb.rtl_builder_mode = "debug"
    return rb, rb._do_test_suite(suite_cfg, run_ids=[None])


def _read_event(tmp_path, name: str) -> dict:
    """Return the last ``name`` event in the machine-mode JSONL log."""
    records = [
        json.loads(line)
        for line in (tmp_path / "rtl_buddy.log").read_text().splitlines()
        if line.strip()
    ]
    matching = [r for r in records if r.get("event") == name]
    assert matching, f"no {name} event in {records}"
    return matching[-1]


@pytest.mark.parametrize("marker", ["xfail: true", "xfail_strict: true"])
def test_suite_grades_a_sim_timeout_as_fail_under_a_marker(
    tmp_path, monkeypatch, marker
):
    """A marked test killed at the sim timeout stays FAIL."""
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        marker,
        lambda: SimTimeoutResults(name="neg_control/results"),
    )

    assert len(suite_results) == 1
    res = suite_results[0]["results"]
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == "xfail not applied (sim timeout): Sim hit timeout"
    assert rb._exit_code_from_results(suite_results) != 0
    # Check the event as well as the table cell.
    event = _read_event(tmp_path, "suite.xfail")
    assert event["excused"] is False
    assert event["reason"] == "sim timeout"
    assert event["reported"] == "FAIL"


def test_suite_grades_a_compile_failure_as_fail_under_a_marker(tmp_path, monkeypatch):
    """A marked test that stopped compiling stays FAIL."""
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        "xfail_strict: true",
        lambda: CompileFailResults(name="neg_control/results"),
    )

    res = suite_results[0]["results"]
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == (
        "xfail not applied (compile failure; set xfail_stage: compile to expect "
        "one): Compile failed"
    )
    assert rb._exit_code_from_results(suite_results) != 0
    event = _read_event(tmp_path, "suite.xfail")
    assert event["excused"] is False
    assert event["reason"] == (
        "compile failure; set xfail_stage: compile to expect one"
    )


def test_suite_still_excuses_a_sim_verdict_under_a_marker(tmp_path, monkeypatch):
    """A marked sim that ran and failed is excused."""
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        "xfail_strict: true",
        lambda: TestResults(
            name="neg_control/results",
            results={"result": "FAIL", "desc": "mismatch at 120ns"},
        ),
    )

    res = suite_results[0]["results"]
    assert res.results["result"] == "XFAIL"
    assert rb._exit_code_from_results(suite_results) == 0
    event = _read_event(tmp_path, "suite.xfail")
    assert event["excused"] is True
    assert "reason" not in event


def test_suite_still_fails_a_strict_xpass(tmp_path, monkeypatch):
    """A strict marker over a passing test is a failure."""
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        "xfail_strict: true",
        lambda: TestPassResults(name="neg_control/results"),
    )

    res = suite_results[0]["results"]
    assert res.results["result"] == "XPASS"
    assert rb._exit_code_from_results(suite_results) != 0


# ---------------------------------------------------------------------------
# xfail_match: the marker names the failure it expects (#832)
# ---------------------------------------------------------------------------


def test_apply_xfail_match_hits_the_desc():
    res = _Result("FAIL", desc="ECP-1017 loader refused the deadlock")
    apply_xfail(res, strict=True, match=r"ECP-10\d\d")
    assert res.results["result"] == "XFAIL"
    assert is_pass_with_xfail(res.results) is True


def test_apply_xfail_match_hits_the_first_error_line():
    # The desc may be generic (UVM counts, a hook's text); the grader's first error line still names the check.
    res = _Result(
        "FAIL",
        desc="1 uvm error detected",
        **{FIRST_ERROR_KEY: "UVM_ERROR tb.sv(42) @ 100: chk [ECP-1017] refused"},
    )
    apply_xfail(res, strict=True, match="ECP-1017")
    assert res.results["result"] == "XFAIL"


@pytest.mark.parametrize("strict", [False, True])
def test_apply_xfail_match_miss_stays_fail_with_the_reason(strict):
    res = _Result(
        "FAIL",
        desc="watchdog fired at 1ms",
        **{FIRST_ERROR_KEY: "ERR: watchdog fired at 1ms"},
    )
    apply_xfail(res, strict=strict, match="ECP-1017")
    assert res.results["result"] == "FAIL"
    assert is_pass_with_xfail(res.results) is False
    assert res.results["desc"] == (
        "xfail: failed for a different reason (expected /ECP-1017/): "
        "watchdog fired at 1ms"
    )
    assert "xfail_strict" not in res.results


def test_apply_xfail_match_is_searched_not_anchored():
    res = _Result("FAIL", desc="prefix ECP-1017 suffix")
    apply_xfail(res, match="^ECP")
    assert res.results["result"] == "FAIL"
    res = _Result("FAIL", desc="prefix ECP-1017 suffix")
    apply_xfail(res, match="ECP-1017")
    assert res.results["result"] == "XFAIL"


@pytest.mark.parametrize("strict", [False, True])
def test_apply_xfail_match_leaves_a_pass_graded_as_before(strict):
    res = _Result("PASS")
    apply_xfail(res, strict=strict, match="ECP-1017")
    assert res.results["result"] == "XPASS"
    assert is_pass_with_xfail(res.results) is (not strict)


def test_apply_xfail_stage_refusal_wins_over_match():
    # A failure instead of a verdict is reported as such even when the regex would match.
    res = _Result("FAIL", desc="ECP-1017", **{FAIL_STAGE_KEY: "compile"})
    apply_xfail(res, strict=True, match="ECP-1017")
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == (
        "xfail not applied (compile failure; set xfail_stage: compile to expect "
        "one): ECP-1017"
    )


def test_xfail_mismatch_none_without_a_pattern():
    assert xfail_mismatch({"result": "FAIL", "desc": "x"}, None) is None


def test_compile_xfail_match_unset_is_none():
    assert compile_xfail_match(None, xfail=False, where="test 't'") is None


def test_compile_xfail_match_requires_a_marker():
    with pytest.raises(FatalRtlBuddyError, match="requires xfail"):
        compile_xfail_match("ECP", xfail=False, where="test 't'")


@pytest.mark.parametrize("bad", ["", 42])
def test_compile_xfail_match_rejects_a_non_regex_value(bad):
    with pytest.raises(FatalRtlBuddyError, match="non-empty regex"):
        compile_xfail_match(bad, xfail=True, where="test 't'")


def test_compile_xfail_match_rejects_an_invalid_regex():
    with pytest.raises(FatalRtlBuddyError, match=r"test 't'.*not a valid regex"):
        compile_xfail_match("ECP-(1017", xfail=True, where="test 't'")


def test_suite_config_loads_xfail_match(tmp_path):
    cfg = _suite_with_marker(
        tmp_path, 'xfail_strict: true\n    xfail_match: "ECP-1017"'
    )
    test = cfg.tests["neg_control"]
    assert test.get_xfail_match() == "ECP-1017"
    assert TC.from_plan_dict(test.to_plan_dict()).get_xfail_match() == ("ECP-1017")


def test_suite_config_rejects_xfail_match_without_a_marker(tmp_path):
    with pytest.raises(FatalRtlBuddyError, match="neg_control.*requires xfail"):
        _suite_with_marker(tmp_path, 'xfail_match: "ECP-1017"')


def test_suite_config_rejects_an_invalid_xfail_match(tmp_path):
    with pytest.raises(FatalRtlBuddyError, match="neg_control.*not a valid regex"):
        _suite_with_marker(tmp_path, 'xfail: true\n    xfail_match: "ECP-(1017"')


_MATCH_MARKER = 'xfail_strict: true\n    xfail_match: "ECP-1017"'


def test_suite_excuses_the_named_failure(tmp_path, monkeypatch):
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        _MATCH_MARKER,
        lambda: TestResults(
            name="neg_control/results",
            results={
                "result": "FAIL",
                "desc": "loader check fired",
                FIRST_ERROR_KEY: "ERR: ECP-1017 deadlock refused",
            },
        ),
    )
    res = suite_results[0]["results"]
    assert res.results["result"] == "XFAIL"
    assert rb._exit_code_from_results(suite_results) == 0
    assert _read_event(tmp_path, "suite.xfail")["excused"] is True


def test_suite_fails_a_different_failure(tmp_path, monkeypatch):
    """The check under test went silent and the watchdog fired instead."""
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        _MATCH_MARKER,
        lambda: TestResults(
            name="neg_control/results",
            results={
                "result": "FAIL",
                "desc": "watchdog expired",
                FIRST_ERROR_KEY: "ERR: watchdog expired",
            },
        ),
    )
    res = suite_results[0]["results"]
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == (
        "xfail: failed for a different reason (expected /ECP-1017/): watchdog expired"
    )
    assert rb._exit_code_from_results(suite_results) != 0
    event = _read_event(tmp_path, "suite.xfail")
    assert event["excused"] is False
    assert event["reason"] == "failed for a different reason (expected /ECP-1017/)"


def test_suite_with_match_still_fails_a_strict_xpass(tmp_path, monkeypatch):
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        _MATCH_MARKER,
        lambda: TestPassResults(name="neg_control/results"),
    )
    assert suite_results[0]["results"].results["result"] == "XPASS"
    assert rb._exit_code_from_results(suite_results) != 0


# ---------------------------------------------------------------------------
# The sim graders record the first error line xfail_match searches
# ---------------------------------------------------------------------------


def test_vlog_post_records_the_first_err_line(tmp_path):
    log = tmp_path / "test.log"
    log.write_text("starting\nERR: ECP-1017 refused\nFAT: later\nFAIL check\n")
    res = VlogPost(name="t", path=str(log)).get_results()
    assert res.results["result"] == "FAIL"
    assert res.results[FIRST_ERROR_KEY] == "ERR: ECP-1017 refused"


def test_vlog_post_pass_has_no_first_error(tmp_path):
    log = tmp_path / "test.log"
    log.write_text("PASS all good\n")
    res = VlogPost(name="t", path=str(log)).get_results()
    assert FIRST_ERROR_KEY not in res.results


def test_uvm_vlog_post_records_the_first_uvm_error(tmp_path):
    log = tmp_path / "test.log"
    log.write_text(
        "UVM_INFO tb.sv(10) @ 0: reporter [START] go\n"
        "# UVM_ERROR tb.sv(42) @ 100: chk [ECP-1017] refused\n"
        "UVM_FATAL tb.sv(50) @ 200: wd [WDOG] expired\n"
        "--- UVM Report Summary ---\n"
        "** Report counts by severity\n"
        "UVM_INFO :    1\n"
        "UVM_WARNING :    0\n"
        "UVM_ERROR :    1\n"
        "UVM_FATAL :    1\n"
    )
    res = UvmVlogPost(name="t", path=str(log), max_warns=0, max_errors=0).get_results()
    assert res.results["result"] == "FAIL"
    assert res.results[FIRST_ERROR_KEY] == (
        "# UVM_ERROR tb.sv(42) @ 100: chk [ECP-1017] refused"
    )


# ---------------------------------------------------------------------------
# xfail_stage: compile — a negative control that must fail to compile (#1066)
# ---------------------------------------------------------------------------

_USERFATAL = "%Warning-USERFATAL: tb.sv:3:5: leaf: VARIANT Z is not listed"


def _compile_fail(first_error=_USERFATAL, desc="Compile failed"):
    return _Result(
        "FAIL",
        desc=desc,
        **{FAIL_STAGE_KEY: "compile"},
        **({FIRST_ERROR_KEY: first_error} if first_error else {}),
    )


@pytest.mark.parametrize("strict", [False, True])
def test_xfail_stage_excuses_a_compile_failure_whose_first_error_matches(strict):
    res = _compile_fail()
    apply_xfail(res, strict=strict, match="is not listed", stage="compile")
    assert res.results["result"] == "XFAIL"
    assert is_pass_with_xfail(res.results) is True
    # The row shows the line that matched.
    assert res.results["desc"] == f"xfail (expected fail): Compile failed: {_USERFATAL}"


def test_xfail_stage_does_not_repeat_a_first_error_the_desc_has():
    desc = f"compile failed in build job 7 (exit 1): {_USERFATAL}"
    res = _compile_fail(desc=desc)
    apply_xfail(res, match="is not listed", stage="compile")
    assert res.results["desc"] == f"xfail (expected fail): {desc}"


def test_xfail_stage_fails_a_compile_failure_that_does_not_match():
    res = _compile_fail(first_error="%Error: tb.sv:9:1: syntax error")
    apply_xfail(res, strict=True, match="is not listed", stage="compile")
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == (
        "xfail: failed for a different reason (expected /is not listed/): "
        "Compile failed: %Error: tb.sv:9:1: syntax error"
    )


def test_xfail_stage_matches_the_first_error_line_not_the_desc():
    """Without a compiler error line, a desc that happens to match is not evidence."""
    res = _compile_fail(first_error=None, desc="Compile failed: is not listed")
    apply_xfail(res, strict=True, match="is not listed", stage="compile")
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == (
        "xfail: no compile error line found to match /is not listed/: "
        "Compile failed: is not listed"
    )


@pytest.mark.parametrize("strict", [False, True])
def test_xfail_stage_does_not_excuse_a_sim_verdict(strict):
    """The compile succeeded, so the failure the marker names did not happen; a matching sim failure is not it."""
    res = _Result(
        "FAIL", desc="is not listed", **{FIRST_ERROR_KEY: "ERR: is not listed"}
    )
    apply_xfail(res, strict=strict, match="is not listed", stage="compile")
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == (
        "xfail not applied (expected a compile failure): is not listed"
    )


def test_xfail_stage_still_refuses_other_stages_without_the_hint():
    res = _Result("FAIL", desc="Sim hit timeout", **{FAIL_STAGE_KEY: "sim_timeout"})
    apply_xfail(res, match="is not listed", stage="compile")
    assert res.results["result"] == "FAIL"
    assert res.results["desc"] == "xfail not applied (sim timeout): Sim hit timeout"


@pytest.mark.parametrize("strict", [False, True])
def test_xfail_stage_grades_a_clean_compile_and_sim_as_xpass(strict):
    res = _Result("PASS")
    apply_xfail(res, strict=strict, match="is not listed", stage="compile")
    assert res.results["result"] == "XPASS"
    assert is_pass_with_xfail(res.results) is (not strict)


@pytest.mark.parametrize("strict", [False, True])
def test_xfail_stage_grades_an_early_stop_after_the_compile_as_xpass(strict):
    """`-E comp` stops after a compile that succeeded: the verdict the marker is about."""
    res = EarlyStopResults(name="t", desc="Stopped early at compile", compiled=True)
    apply_xfail(res, strict=strict, match="is not listed", stage="compile")
    assert res.results["result"] == "XPASS"
    assert res.results["desc"].endswith("Stopped early at compile")
    assert is_run_failure(res) is strict


def test_an_early_stop_before_the_compile_stays_na_under_xfail_stage():
    res = EarlyStopResults(name="t", desc="Stopped early at preproc")
    apply_xfail(res, strict=True, match="is not listed", stage="compile")
    assert res.results["result"] == "NA"
    assert is_run_failure(res) is False


def test_a_compiled_early_stop_stays_na_without_xfail_stage():
    res = EarlyStopResults(name="t", desc="Stopped early at compile", compiled=True)
    apply_xfail(res, strict=True)
    assert res.results["result"] == "NA"
    assert is_run_failure(res) is False


def test_compile_fail_results_records_the_first_error():
    res = CompileFailResults(name="t", first_error=_USERFATAL)
    assert res.results[FIRST_ERROR_KEY] == _USERFATAL
    assert FIRST_ERROR_KEY not in CompileFailResults(name="t").results


def test_compile_xfail_stage_unset_is_none():
    assert compile_xfail_stage(None, xfail=False, match=None, where="test 't'") is None


def test_compile_xfail_stage_accepts_compile():
    assert (
        compile_xfail_stage("compile", xfail=True, match="x", where="test 't'")
        == "compile"
    )


@pytest.mark.parametrize("bad", ["sim", "Compile", 1])
def test_compile_xfail_stage_rejects_another_value(bad):
    with pytest.raises(
        FatalRtlBuddyError, match=r"test 't': xfail_stage must be one of: compile"
    ):
        compile_xfail_stage(bad, xfail=True, match="x", where="test 't'")


def test_compile_xfail_stage_requires_a_marker():
    with pytest.raises(FatalRtlBuddyError, match="xfail_stage requires xfail"):
        compile_xfail_stage("compile", xfail=False, match="x", where="test 't'")


def test_compile_xfail_stage_requires_xfail_match():
    with pytest.raises(FatalRtlBuddyError, match="xfail_stage requires xfail_match"):
        compile_xfail_stage("compile", xfail=True, match=None, where="test 't'")


_STAGE_MARKER = (
    'xfail_strict: true\n    xfail_stage: compile\n    xfail_match: "is not listed"'
)


def test_suite_config_loads_xfail_stage(tmp_path):
    test = _suite_with_marker(tmp_path, _STAGE_MARKER).tests["neg_control"]
    assert test.get_xfail_stage() == "compile"
    # The dispatch plan carries it to the build and sim jobs.
    assert TC.from_plan_dict(test.to_plan_dict()).get_xfail_stage() == "compile"


def test_suite_config_without_xfail_stage_has_none(tmp_path):
    test = _suite_with_marker(tmp_path, "xfail: true").tests["neg_control"]
    assert test.get_xfail_stage() is None
    # A plan written before the key existed still loads.
    plan = test.to_plan_dict()
    del plan["xfail_stage"]
    assert TC.from_plan_dict(plan).get_xfail_stage() is None


@pytest.mark.parametrize(
    "marker,error",
    [
        ("xfail_strict: true\n    xfail_stage: compile", "requires xfail_match"),
        (
            'xfail_stage: compile\n    xfail_match: "x"',
            # xfail_match is checked first and says the same.
            "requires xfail",
        ),
        (
            'xfail: true\n    xfail_stage: sim\n    xfail_match: "x"',
            "xfail_stage must be one of: compile",
        ),
    ],
    ids=["no-match", "no-marker", "unknown-stage"],
)
def test_suite_config_rejects_an_invalid_xfail_stage(tmp_path, marker, error):
    with pytest.raises(FatalRtlBuddyError, match=f"neg_control.*{error}"):
        _suite_with_marker(tmp_path, marker)


def test_suite_excuses_the_named_compile_failure(tmp_path, monkeypatch):
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        _STAGE_MARKER,
        lambda: CompileFailResults(name="neg_control/results", first_error=_USERFATAL),
    )
    res = suite_results[0]["results"]
    assert res.results["result"] == "XFAIL"
    assert rb._exit_code_from_results(suite_results) == 0
    event = _read_event(tmp_path, "suite.xfail")
    assert (event["observed"], event["reported"], event["excused"]) == (
        "FAIL",
        "XFAIL",
        True,
    )


def test_suite_fails_a_different_compile_failure(tmp_path, monkeypatch):
    rb, suite_results = _run_suite(
        tmp_path,
        monkeypatch,
        _STAGE_MARKER,
        lambda: CompileFailResults(
            name="neg_control/results",
            first_error="%Error: tb.sv:9:1: syntax error",
        ),
    )
    assert suite_results[0]["results"].results["result"] == "FAIL"
    assert rb._exit_code_from_results(suite_results) != 0
    event = _read_event(tmp_path, "suite.xfail")
    assert event["excused"] is False
    assert event["reason"] == "failed for a different reason (expected /is not listed/)"


# ---------------------------------------------------------------------------
# first_compile_error: the line xfail_stage: compile matches, per simulator family
# ---------------------------------------------------------------------------

# Verilator 5.050 on the #1066 reproducer, as rb's compile.log records it.
_VERILATOR_TRANSCRIPT = (
    "Command: verilator --binary --error-limit 50 -f run.f\n\n"
    "=== stderr ===\n"
    "%Warning-WIDTHEXPAND: tb.sv:12:9: Operator ASSIGN expects 8 bits\n"
    f"{_USERFATAL}\n"
    "                             : ... note: In instance 'tb.u'\n"
    '    3 |     $fatal(1, "leaf: VARIANT %s is not listed", VARIANT);\n'
    "%Error: Exiting due to 2 warning(s)\n"
    "\n=== stdout ===\n"
)


@pytest.mark.parametrize(
    "family,transcript,expected",
    [
        pytest.param(
            "verilator", _VERILATOR_TRANSCRIPT, _USERFATAL, id="verilator-userfatal"
        ),
        pytest.param(
            "verilator",
            "%Warning-USERERROR: tb.sv:3:5: too deep\n%Error: Exiting due to 1 warning(s)\n",
            "%Warning-USERERROR: tb.sv:3:5: too deep",
            id="verilator-usererror",
        ),
        pytest.param(
            "verilator",
            "%Warning-UNDRIVEN: src.sv:3:7: Signal is not driven: 'q'\n"
            "%Error: Exiting due to 15 warning(s)\n",
            "%Error: Exiting due to 15 warning(s)",
            id="verilator-lint-warnings",
        ),
        pytest.param(
            "icarus",
            "Command: iverilog -o simv.vvp -f run.f\n\n=== stderr ===\n"
            "FATAL: tb.sv:3: leaf: VARIANT is not listed\n"
            "       During elaboration  Scope: gen_chk\n"
            "1 error(s) during elaboration.\n",
            "FATAL: tb.sv:3: leaf: VARIANT is not listed",
            id="icarus-fatal",
        ),
        pytest.param(
            "icarus",
            "Command: iverilog -o simv.vvp -f run.f\n\n=== stderr ===\n"
            "tb.sv:1: error: Unknown module type: foo\n2 error(s) during elaboration.\n",
            "tb.sv:1: error: Unknown module type: foo",
            id="icarus-error",
        ),
        pytest.param(
            "vcs",
            "Command: vcs -f run.f\n\n=== stderr ===\n\n=== stdout ===\n"
            "Warning-[LCA_FEATURES_ENABLED] Usage warning\n  LCA features enabled\n\n"
            "Error-[SE] Syntax error\n"
            "  Following verilog source has syntax error :\n"
            "  \"tb.sv\", 5: token is 'endmodule'\n"
            "\n"
            "Error-[XYZ] Second\n",
            "Error-[SE] Syntax error Following verilog source has syntax error : "
            "\"tb.sv\", 5: token is 'endmodule'",
            id="vcs-report-with-detail",
        ),
        # No identifiable line: an xfail_stage marker fails closed.
        pytest.param("xezim", "** Error: tb.sv:3: is not listed\n", None, id="xezim"),
        pytest.param("mysim", "%Error: is not listed\n", None, id="custom-family"),
        pytest.param(
            "verilator",
            "Command: verilator --error-limit 5\n\n=== stderr ===\nc++: error: boom\n",
            None,
            id="verilator-no-error-line",
        ),
    ],
)
def test_first_compile_error(tmp_path, family, transcript, expected):
    log = tmp_path / "compile.log"
    log.write_text(transcript)
    assert first_compile_error(str(log), family) == expected


def test_first_compile_error_without_a_transcript_is_none(tmp_path):
    assert first_compile_error(str(tmp_path / "missing.log"), "verilator") is None
    assert first_compile_error(None, "verilator") is None
