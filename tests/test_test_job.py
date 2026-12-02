"""CLI tests for the hidden ``rb _test-job`` and ``rb _build-job`` re-entry commands.

``_test-job`` runs one (test, run_id) and writes a ``result.json`` envelope for the collecting head process. ``TestRunner`` is stubbed so no simulator is needed; the ``minimal_project`` fixture provides the config surface.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

import rtl_buddy.rtl_buddy as rtl_buddy_module
from rtl_buddy.dispatch import gates as gates_module
from rtl_buddy.dispatch import slurm as slurm_module
from rtl_buddy.dispatch.argv import job_log_path
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.config import SuiteConfig
from rtl_buddy.rtl_buddy import RtlBuddy
from rtl_buddy.runner.result_io import load_build_result_json, load_result_json
from rtl_buddy.runner.test_results import (
    CompileFailResults,
    EarlyStopResults,
    TestPassResults,
    # Aliased: a bare ``TestResults`` here is collected as a test class.
    TestResults as RtlBuddyTestResults,
)
from rtl_buddy.seed_mode import SeedMode


class _StubTestRunner:
    """Stand in for TestRunner: record constructor args and return a canned result.

    Implements ``prepare``, ``compile_group_dir``, ``compile_prepared``, ``run`` and ``run_multiple``, so one stub serves both job commands. ``inits`` is append-only under a lock because the compile phase is threaded; ``last_init`` serves assertions that only need to know a runner was built.
    """

    canned = None
    last_init = None
    inits: list = []
    init_threads: list = []
    lock = threading.Lock()
    # test name -> group dir. Default: every test is its own group.
    group_of = None
    # test name -> Results (or raise). Default: the canned result.
    compile_hook = None
    # test name -> SetupFailResults / None (or raise). Default: PRE passes.
    prepare_hook = None
    # test name -> Results / None: a probe failure, before any group dir.
    group_fail = None
    # test name -> compile record dict / None, as VlogSim stamps on itself. Default: a plausible record.
    compile_record_of = None
    # test name -> {returncode, transcript} / None, the failure record VlogSim stamps on itself. Default: none.
    compile_failure_of = None

    def __init__(self, **kwargs):
        type(self).last_init = kwargs
        self.test_name = kwargs["test_cfg"].get_name()
        with type(self).lock:
            type(self).inits.append(kwargs)
            type(self).init_threads.append(threading.current_thread().name)

    def run(self):
        return type(self).canned

    def run_multiple(self, run_ids):
        return [type(self).canned for _ in run_ids]

    # The build job's phases

    def prepare(self, **_kwargs):
        hook = type(self).prepare_hook
        return None if hook is None else hook(self.test_name)

    def compile_group_dir(self):
        group_fail = type(self).group_fail
        if group_fail is not None:
            results = group_fail(self.test_name)
            if results is not None:
                return None, results
        group_of = type(self).group_of
        return (self.test_name if group_of is None else group_of(self.test_name)), None

    def compile_prepared(self, run_ids=None):
        hook = type(self).compile_hook
        if hook is None:
            return type(self).canned
        return hook(self.test_name)

    @property
    def last_compile(self):
        record_of = type(self).compile_record_of
        if record_of is None:
            return {
                "duration_sec": 1.5,
                "builder": "stub-builder",
                "reused": False,
            }
        return record_of(self.test_name)

    @property
    def last_compile_failure(self):
        failure_of = type(self).compile_failure_of
        return None if failure_of is None else failure_of(self.test_name)

    @property
    def builder_name(self):
        # Known once the sim exists, before any compile plan; the fallback for a config whose PRE failed.
        return "stub-builder"


@pytest.fixture
def stub_runner(monkeypatch: pytest.MonkeyPatch) -> type[_StubTestRunner]:
    _StubTestRunner.canned = None
    _StubTestRunner.last_init = None
    _StubTestRunner.inits = []
    _StubTestRunner.init_threads = []
    _StubTestRunner.group_of = None
    _StubTestRunner.compile_hook = None
    _StubTestRunner.prepare_hook = None
    _StubTestRunner.group_fail = None
    _StubTestRunner.compile_record_of = None
    _StubTestRunner.compile_failure_of = None
    monkeypatch.setattr(rtl_buddy_module, "TestRunner", _StubTestRunner)
    return _StubTestRunner


def _runner() -> tuple[CliRunner, RtlBuddy]:
    return CliRunner(), RtlBuddy(name="test_test_job")


def test_test_job_writes_pass_result_and_exits_0(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["_test-job", "basic", "--result-json", "res.json"])
    assert result.exit_code == 0, result.output

    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["test"] == "basic"
    assert envelope["run_id"] is None
    assert envelope["result"].is_pass()


def test_test_job_failing_result_still_writes_json_and_exits_1(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    stub_runner.canned = CompileFailResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["_test-job", "basic", "--result-json", "res.json"])
    assert result.exit_code == 1, result.output

    envelope = load_result_json(minimal_project / "res.json")
    assert not envelope["result"].is_pass()
    assert envelope["result"].results["result"] == "FAIL"


def test_test_job_token_read_failure_still_writes_result(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A failing run_token read after the sim ran still writes the result.

    The read is non-fatal: the envelope is written with a null token, so the head rejects it as stale instead of losing a completed test's result.
    """
    from rtl_buddy.dispatch.plan import write_plan

    suite_cfg = SuiteConfig(path="tests.yaml")
    plan = write_plan(
        minimal_project / "plan.json", "tests.yaml", suite_cfg.get_tests(), "tok"
    )

    # The plan resolves the config, but the token read fails (for example an unreadable manifest).
    def boom(_path):
        raise FatalRtlBuddyError("plan vanished mid-run")

    monkeypatch.setattr(rtl_buddy_module, "read_plan_token", boom)

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["_test-job", "basic", "--result-json", "res.json", "--plan", str(plan)],
    )
    assert result.exit_code == 0, result.output

    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["result"].is_pass()
    assert envelope["run_token"] is None


def test_test_job_unknown_test_exits_nonzero_without_json(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["_test-job", "nope", "--result-json", "res.json"])
    assert result.exit_code != 0
    assert not (minimal_project / "res.json").exists()


def test_test_job_passes_run_id_and_seed_mode_through(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--run-id",
            "3",
            "--seed-mode",
            "new",
        ],
    )
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["run_id"] == 3
    assert stub_runner.last_init["seed_mode"] == SeedMode.NEW
    # Regression parity: job output stays out of the collector's stdout.
    assert stub_runner.last_init["test_runner_mode"] == {"sim_to_stdout": False}

    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["run_id"] == 3


def test_test_job_replay_defaults_replay_run_id_to_run_id(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--run-id",
            "2",
            "--seed-mode",
            "replay",
        ],
    )
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["replay_run_id"] == 2


def test_test_job_preserves_master_and_resolved_seed_from_plan(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.dispatch.plan import write_plan

    suite_cfg = SuiteConfig(path="tests.yaml")
    cfg = suite_cfg.get_tests("basic")[0]
    cfg.sim_rand_seed_plusarg = "stimulus_seed"
    resolution = cfg.resolve_runtime_seed(
        master_seed=20260914, suite_identity="tests.yaml", run_id=None
    )
    plan = write_plan(
        minimal_project / "plan.json",
        "tests.yaml",
        [cfg],
        "tok",
        master_seed=20260914,
    )

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()

    def reject_worker_derivation(*args, **kwargs):
        raise AssertionError("dispatch worker must use the serialized seed")

    rb._resolve_test_seed = reject_worker_derivation
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--plan",
            str(plan),
            "--seed-mode",
            "master",
            "--master-seed",
            "20260914",
            "--resolved-seed",
            str(resolution.seed),
        ],
    )
    assert result.exit_code == 0, result.output
    run_cfg = stub_runner.last_init["test_cfg"]
    assert run_cfg.get_resolved_seed() == resolution.seed
    assert run_cfg.get_plusarg("stimulus_seed") == resolution.seed
    assert stub_runner.last_init["seed_mode"] == SeedMode.MASTER

    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["result"].results["seed"] == {
        "master_seed": 20260914,
        "resolved_seed": resolution.seed,
        "source": "master",
        "identity": "tests.yaml::basic::single",
    }


@pytest.mark.parametrize("seed", [0, -1, 2**31])
@pytest.mark.parametrize("with_plan", [False, True])
def test_test_job_preserves_legacy_builder_default(
    minimal_project: Path, stub_runner: type[_StubTestRunner], seed, with_plan
):
    from rtl_buddy.dispatch.plan import write_plan
    from rtl_buddy.seeding import SeedResolution

    root_path = minimal_project / "root_config.yaml"
    root_path.write_text(
        root_path.read_text().replace("sim-rand-seed: 1", f"sim-rand-seed: {seed}")
    )
    suite_path = minimal_project / "tests.yaml"
    suite_path.write_text(
        suite_path.read_text().replace(
            "    sim_timeout:\n",
            "    sim_timeout:\n    sim-rand-seed-plusarg: stimulus_seed\n",
        )
    )
    args = [
        "_test-job",
        "basic",
        "--result-json",
        "res.json",
        "--resolved-seed",
        str(seed),
    ]
    if with_plan:
        cfg = SuiteConfig(path="tests.yaml").get_tests("basic")[0]
        cfg.set_resolved_seed(
            SeedResolution(seed, "default", "tests.yaml::basic::single")
        )
        plan = write_plan(minimal_project / "plan.json", "tests.yaml", [cfg], "tok")
        args.extend(["--plan", str(plan)])
    stub_runner.canned = TestPassResults(name="basic/results")
    cli, rb = _runner()
    result = cli.invoke(rb.app, args)
    assert result.exit_code == 0, result.output
    cfg = stub_runner.last_init["test_cfg"]
    assert cfg.get_resolved_seed() == cfg.get_plusarg("stimulus_seed") == seed
    assert (
        load_result_json(minimal_project / "res.json")["result"].results["seed"][
            "resolved_seed"
        ]
        == seed
    )


def test_build_job_preprocessor_cannot_change_planned_seed(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.dispatch.plan import write_plan
    from rtl_buddy.runner.test_results import EarlyStopResults

    cfg = SuiteConfig(path="tests.yaml").get_tests("basic")[0]
    cfg.sim_rand_seed_plusarg = "stimulus_seed"
    resolved = cfg.resolve_runtime_seed(
        master_seed=123, suite_identity="tests.yaml", run_id=None
    )
    plan = write_plan(
        minimal_project / "plan.json", "tests.yaml", [cfg], "tok", master_seed=123
    )
    seen = []

    def pre(name):
        restored = stub_runner.last_init["test_cfg"]
        restored.resolved_seed = 999
        seen.append(
            (restored.get_resolved_seed(), restored.get_plusarg("stimulus_seed"))
        )

    stub_runner.prepare_hook = pre
    stub_runner.canned = EarlyStopResults(
        name="basic/results", desc="Stopped at compile"
    )
    cli, rb = _runner()
    result = cli.invoke(rb.app, ["_build-job", "--plan", str(plan)])
    assert result.exit_code == 0, result.output
    assert seen == [(resolved.seed, resolved.seed)]


def test_test_job_rejects_resolved_seed_transport_corruption(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.dispatch.plan import write_plan

    suite_cfg = SuiteConfig(path="tests.yaml")
    cfg = suite_cfg.get_tests("basic")[0]
    resolution = cfg.resolve_runtime_seed(
        master_seed=20260914, suite_identity="tests.yaml", run_id=None
    )
    plan = write_plan(
        minimal_project / "plan.json",
        "tests.yaml",
        [cfg],
        "tok",
        master_seed=20260914,
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--plan",
            str(plan),
            "--seed-mode",
            "master",
            "--master-seed",
            "20260914",
            "--resolved-seed",
            str(resolution.seed + 1),
        ],
    )

    assert result.exit_code == 1
    assert "does not match dispatch plan seed" in str(result.exception)


def test_test_job_unknown_na_result_exits_1(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """An aborted simulation (NA, no verdict, not asked to stop) exits the job nonzero."""
    stub_runner.canned = RtlBuddyTestResults(
        "basic/results", {"result": "NA", "desc": "test result unknown"}
    )
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["_test-job", "basic", "--result-json", "res.json"])
    assert result.exit_code == 1, result.output

    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["result"].results["result"] == "NA"
    assert "early_stop" not in envelope["result"].results


def test_test_job_early_stop_result_exits_0(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A dispatched ``-E comp`` run that stopped on request exits 0."""
    stub_runner.canned = EarlyStopResults(
        name="basic/results", desc="Stopped early at compile"
    )
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["_test-job", "basic", "--result-json", "res.json"])
    assert result.exit_code == 0, result.output

    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["result"].results["result"] == "NA"
    assert envelope["result"].results["early_stop"] is True


def test_test_job_machine_envelope(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_test-job", "basic", "--result-json", "res.json"]
    )
    assert result.exit_code == 0, result.output

    payload_line = [
        line for line in result.output.splitlines() if line.startswith("{")
    ][-1]
    envelope = json.loads(payload_line)
    assert envelope["command"] == "_test-job"
    assert envelope["exit_code"] == 0
    assert envelope["payload"]["result"]["name"] == "basic"
    assert envelope["payload"]["result"]["result"] == "PASS"
    assert envelope["payload"]["result_json"].endswith("res.json")


def test_test_job_hidden_from_help(minimal_project: Path):
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["--help"])
    assert result.exit_code == 0
    assert "_test-job" not in result.output


class _NamedCfg:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


def test_resolve_job_test_cfg_expansion_paths(
    minimal_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """Sweep-aware name resolution covers base names, expanded names and ambiguity."""
    rb = RtlBuddy(name="resolve_test")
    suite_cfg = SuiteConfig(path="tests.yaml")

    def fake_expand(test_cfg, suite_dir):
        # "basic" sweep-expands into two variants; "extra" is untouched.
        if test_cfg.name == "basic":
            return [_NamedCfg("basic_small"), _NamedCfg("basic_big")], None
        return [test_cfg], None

    monkeypatch.setattr(rb, "_expand_tests_with_sweep", fake_expand)

    cfg, err = rb._resolve_job_test_cfg(suite_cfg, "basic_big", ".")
    assert err is None and cfg.name == "basic_big"

    cfg, err = rb._resolve_job_test_cfg(suite_cfg, "extra", ".")
    assert err is None and cfg.name == "extra"

    with pytest.raises(FatalRtlBuddyError, match="expands to multiple"):
        rb._resolve_job_test_cfg(suite_cfg, "basic", ".")

    with pytest.raises(FatalRtlBuddyError, match="not found"):
        rb._resolve_job_test_cfg(suite_cfg, "nope", ".")


def test_resolve_job_test_cfg_from_plan_skips_hook(
    minimal_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """With --plan, a sim job reads its config from the manifest and never runs the sweep hook."""
    from rtl_buddy.dispatch.plan import write_plan

    rb = RtlBuddy(name="resolve_test")
    suite_cfg = SuiteConfig(path="tests.yaml")
    plan = write_plan(
        minimal_project / "plan.json", "tests.yaml", suite_cfg.get_tests(), "tok"
    )

    def boom(test_cfg, suite_dir):  # must not be called
        raise AssertionError("sweep hook must not run when --plan resolves the name")

    monkeypatch.setattr(rb, "_expand_tests_with_sweep", boom)

    cfg, err = rb._resolve_job_test_cfg(suite_cfg, "extra", ".", plan_path=str(plan))
    assert err is None and cfg.get_name() == "extra"


def test_resolve_job_test_cfg_plan_miss_falls_back_to_hook(
    minimal_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """A name absent from the plan still resolves through expansion."""
    from rtl_buddy.dispatch.plan import write_plan

    rb = RtlBuddy(name="resolve_test")
    suite_cfg = SuiteConfig(path="tests.yaml")
    # The plan holds only "basic"; "extra" falls through to the hook path.
    plan = write_plan(
        minimal_project / "plan.json",
        "tests.yaml",
        [t for t in suite_cfg.get_tests() if t.get_name() == "basic"],
        "tok",
    )

    cfg, err = rb._resolve_job_test_cfg(suite_cfg, "extra", ".", plan_path=str(plan))
    assert err is None and cfg.get_name() == "extra"


def test_resolve_job_test_cfg_sweep_failure_becomes_setup_error(
    minimal_project: Path, monkeypatch: pytest.MonkeyPatch
):
    rb = RtlBuddy(name="resolve_test")
    suite_cfg = SuiteConfig(path="tests.yaml")

    def broken_expand(test_cfg, suite_dir):
        return [], f"Setup failed in sweep: boom ({test_cfg.name})"

    monkeypatch.setattr(rb, "_expand_tests_with_sweep", broken_expand)

    cfg, err = rb._resolve_job_test_cfg(suite_cfg, "basic", ".")
    assert cfg is None and "Setup failed in sweep" in err

    # An unknown name with broken sweeps reports the sweep failure instead of raising.
    cfg, err = rb._resolve_job_test_cfg(suite_cfg, "mystery", ".")
    assert cfg is None and "Setup failed in sweep" in err


# rb _build-job


def test_build_job_compiles_runnable_tests(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.runner.test_results import EarlyStopResults

    # A COMP early-stop means "compiled OK" for the build job.
    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    # run_depth=COMP + share_build on the build TestRunner.
    assert stub_runner.last_init["run_depth"].value == "comp"
    assert stub_runner.last_init["share_build"] is True

    payload_line = [
        line for line in result.output.splitlines() if line.startswith("{")
    ][-1]
    envelope = json.loads(payload_line)
    assert envelope["command"] == "_build-job"
    # basic and extra are both at or under -l 5.
    assert set(envelope["payload"]["built"]) == {"basic", "extra"}
    assert envelope["payload"]["failed"] == []


def test_build_job_accepts_parallel_and_still_builds_every_config(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``--parallel N`` is the head's concurrency budget, not a filter: the same configs compile and the same envelope is written."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload_line = [
        line for line in result.output.splitlines() if line.startswith("{")
    ][-1]
    envelope = json.loads(payload_line)
    assert set(envelope["payload"]["built"]) == {"basic", "extra"}
    assert envelope["payload"]["failed"] == []
    # The budget is on the job's command record; a build job's wall clock is unreadable without it.
    build_job = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "command.build_job"
    ]
    assert [record.get("parallel") for record in build_job] == [2]


@pytest.mark.parametrize("value", ["0", "-1"])
def test_build_job_rejects_parallel_below_one(
    minimal_project: Path, stub_runner: type[_StubTestRunner], value: str
):
    """A parallel budget below one is a fatal setup error.

    It is checked before the command context is entered, so the exit-0 contract is not in play.
    """
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "--parallel", value]
    )
    assert isinstance(result.exception, FatalRtlBuddyError), result.output
    assert "--parallel must be >= 1" in str(result.exception)


def _build_payload(output: str) -> dict:
    payload_line = [line for line in output.splitlines() if line.startswith("{")][-1]
    return json.loads(payload_line)["payload"]


def _add_third_test(project: Path, name: str = "gamma") -> None:
    """Append a third runnable test to the tmp copy of the fixture suite.

    Three configs distinguish plan order from group order; two cannot.
    """
    tests_yaml = project / "tests.yaml"
    tests_yaml.write_text(
        tests_yaml.read_text()
        + f"""  - name: {name}
    desc: third test entry, so plan order and group order can disagree
    model: example
    model_path: models.yaml
    reglvl: 0
    plusargs:
    plusdefines:
    uvm:
    preproc:
    postproc:
    sweep:
    testbench: tb_basic
    sim_timeout:
"""
    )


def test_build_job_compiles_distinct_groups_at_the_same_time(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """Two distinct compile keys compile concurrently.

    Each stub compile blocks on a 2-party barrier, so a serial job would deadlock and both configs would fail.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    barrier = threading.Barrier(2, timeout=15)

    def rendezvous(name):
        barrier.wait()
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.compile_hook = rendezvous  # group_of default: one group each
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload = _build_payload(result.output)
    assert payload["built"] == ["basic", "extra"], payload
    assert payload["failed"] == []

    # One TestRunner per plan config, built on the main thread: PRE is process-global-serial by contract.
    assert [init["test_cfg"].get_name() for init in stub_runner.inits] == [
        "basic",
        "extra",
    ]
    assert set(stub_runner.init_threads) == {threading.main_thread().name}

    done = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.done"
    ]
    assert [(r["parallel"], r["groups"]) for r in done] == [(2, 2)]


def test_build_job_never_runs_two_builders_in_one_directory(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """The same compile key means the same group, and a group's members never run together.

    Grouping is on the directory the compile writes, since two writers in one build directory corrupt it.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    state = {"live": 0, "peak": 0}
    lock = threading.Lock()

    def occupy(name):
        with lock:
            state["live"] += 1
            state["peak"] = max(state["peak"], state["live"])
        time.sleep(0.05)
        with lock:
            state["live"] -= 1
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.group_of = lambda _name: "one-shared-build-dir"
    stub_runner.compile_hook = occupy
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "4"],
    )
    assert result.exit_code == 0, result.output
    assert state["peak"] == 1, "two same-key builds overlapped"
    payload = _build_payload(result.output)
    assert payload["built"] == ["basic", "extra"]

    # One group caps the pool. `parallel` is what the job used and `parallel_requested` is what the head reserved CPUs for; the gap explains an over-provisioned reservation.
    done = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.done"
    ]
    assert [(r["parallel"], r["parallel_requested"], r["groups"]) for r in done] == [
        (1, 4, 1)
    ]

    # The mismatch is announced in the job log.
    (pool,) = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.pool_configured"
    ]
    assert (pool["groups"], pool["parallel"], pool["parallel_requested"]) == (1, 1, 4)
    # No `compile.parallel` in the suite's tests.yaml, so the unspent budget belongs to cfg-dispatch.
    assert pool["parallel_origin"] == "cfg-dispatch.compile.parallel"


def test_the_pool_line_names_a_suite_that_owns_the_parallel_key(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """The pool line names the layer that governs the parallel key.

    When the suite's own `compile:` block sets `parallel`, editing the root config has no effect, so the line must not name the root key.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    tests_yaml = minimal_project / "tests.yaml"
    marker = "rtl-buddy-filetype: test_config\n"
    body = tests_yaml.read_text()
    assert body.startswith(marker)
    tests_yaml.write_text(marker + "compile:\n  parallel: 4\n" + body[len(marker) :])

    stub_runner.group_of = lambda _name: "one-shared-build-dir"
    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "4"],
    )
    assert result.exit_code == 0, result.output

    records = _records(minimal_project / "rtl_buddy.log")
    (pool,) = [r for r in records if r.get("event") == "build_job.pool_configured"]
    assert pool["parallel_origin"] == "tests.yaml compile.parallel"
    (done,) = [r for r in records if r.get("event") == "build_job.done"]
    assert done["parallel_origin"] == "tests.yaml compile.parallel"


def test_a_plan_capped_pool_line_reports_the_configured_parallel(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``--parallel-configured`` carries the pre-cap value into the job.

    The head passes a two-config plan ``--parallel 2`` regardless of ``compile.parallel``; the line must report the file's value.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    tests_yaml = minimal_project / "tests.yaml"
    marker = "rtl-buddy-filetype: test_config\n"
    body = tests_yaml.read_text()
    assert body.startswith(marker)
    tests_yaml.write_text(marker + "compile:\n  parallel: 4\n" + body[len(marker) :])

    stub_runner.group_of = lambda _name: "one-shared-build-dir"
    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            "2",
            "--parallel-configured",
            "4",
        ],
    )
    assert result.exit_code == 0, result.output

    records = _records(minimal_project / "rtl_buddy.log")
    (pool,) = [r for r in records if r.get("event") == "build_job.pool_configured"]
    assert (pool["parallel"], pool["parallel_requested"]) == (1, 2)
    assert pool["parallel_configured"] == 4
    assert pool["parallel_origin"] == "tests.yaml compile.parallel"
    (done,) = [r for r in records if r.get("event") == "build_job.done"]
    assert done["parallel_configured"] == 4


def test_a_build_job_without_the_configured_flag_reads_it_as_the_parallel(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A missing ``--parallel-configured``, or one below ``--parallel``, means the configured value is ``--parallel``.

    A value that fits no run is dropped, not raised, because a fatal here would cancel the afterok fan-out.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.group_of = lambda _name: "one-shared-build-dir"
    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            "4",
            "--parallel-configured",
            "1",
        ],
    )
    assert result.exit_code == 0, result.output

    records = _records(minimal_project / "rtl_buddy.log")
    (pool,) = [r for r in records if r.get("event") == "build_job.pool_configured"]
    assert (pool["parallel_requested"], pool["parallel_configured"]) == (4, 4)


def test_the_pool_line_names_the_suite_file_that_owns_the_parallel_key(
    minimal_project, stub_runner
):
    """A suite file with a custom name is named as itself in the pool line, not as ``tests.yaml``."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    tests_yaml = minimal_project / "tests.yaml"
    marker = "rtl-buddy-filetype: test_config\n"
    body = tests_yaml.read_text()
    assert body.startswith(marker)
    custom = minimal_project / "blk_suite.yaml"
    custom.write_text(marker + "compile:\n  parallel: 4\n" + body[len(marker) :])

    stub_runner.group_of = lambda _name: "one-shared-build-dir"
    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "blk_suite.yaml",
            "-l",
            "5",
            "--parallel",
            "4",
        ],
    )
    assert result.exit_code == 0, result.output

    records = _records(minimal_project / "rtl_buddy.log")
    (pool,) = [r for r in records if r.get("event") == "build_job.pool_configured"]
    assert pool["parallel_origin"] == "blk_suite.yaml compile.parallel"


def test_the_default_build_job_announces_no_pool(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """At ``parallel: 1`` the build job prints no pool line."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    assert [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.pool_configured"
    ] == []


def test_the_default_build_job_streams_pre_into_compile_per_config(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """At ``parallel: 1`` config B's hook does not run before A compiles.

    Each config runs PRE then COMPILE in order, so a preproc hook that regenerates a suite-level input cannot overwrite what an earlier builder is about to consume. A phased job would produce pre/pre/compile/compile.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    events: list[str] = []

    def note_pre(name):
        events.append(f"pre:{name}")
        return None

    def note_compile(name):
        events.append(f"compile:{name}")
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.prepare_hook = note_pre
    stub_runner.compile_hook = note_compile
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    assert events == ["pre:basic", "compile:basic", "pre:extra", "compile:extra"]
    assert _build_payload(result.output)["built"] == ["basic", "extra"]


def test_a_parallel_build_job_compiles_a_key_while_later_configs_run_pre(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``parallel > 1`` starts a key's compile once its first config is through PRE.

    The second config's PRE waits until the first config's compile has started; a job that ran every PRE before any compile would time that wait out.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    events: list[str] = []
    compiling = threading.Event()

    def note_pre(name):
        if name == "extra":
            assert compiling.wait(timeout=10), "basic did not compile during PRE"
        events.append(f"pre:{name}")
        return None

    def note_compile(name):
        events.append(f"compile:{name}")
        compiling.set()
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.prepare_hook = note_pre
    stub_runner.compile_hook = note_compile
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    assert events.index("compile:basic") < events.index("pre:extra"), events
    assert sorted(_build_payload(result.output)["built"]) == ["basic", "extra"]


def test_a_parallel_build_job_owns_the_interrupt_signals_while_it_compiles(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A parallel build job holds the interrupt signals while it compiles and can take its compilers down.

    Cancellation sends SIGTERM to the job's process group only; compilers started by worker threads are in their own sessions, and ``signal.signal`` is main-thread-only. The main thread therefore holds the two signals for the pool phase and restores them afterwards.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    before = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
    during: list[tuple] = []

    def note_compile(name):
        during.append(
            (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
        )
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.compile_hook = note_compile  # group_of default: two groups
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    assert len(during) == 2
    for handlers in during:
        for installed, previous in zip(handlers, before):
            assert callable(installed)
            assert installed is not previous
            assert installed not in (signal.SIG_DFL, signal.SIG_IGN)
    # The handlers are restored so the envelope-writing tail is not left with one that sweeps processes it does not own.
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == before


def test_a_cancelled_build_job_stops_compiling_the_rest_of_a_group(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """Once cancellation has started, no further member of a group is compiled.

    A sweep of live compilers is a snapshot, so a not-yet-started member would launch a compiler behind it. Three configs in one group; the first latches cancellation as the sweeper does.
    """
    from rtl_buddy import process_utils
    from rtl_buddy.runner.test_results import EarlyStopResults

    _add_third_test(minimal_project)
    compiled: list[str] = []

    def cancel_after_the_first(name):
        compiled.append(name)
        process_utils.terminate_live_managed_processes()  # what the handler does
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.group_of = lambda _name: "one-shared-build-dir"
    stub_runner.compile_hook = cancel_after_the_first
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    # Cancellation does not change the exit-0 contract.
    assert result.exit_code == 0, result.output
    assert compiled == ["basic"], compiled
    payload = _build_payload(result.output)
    assert payload["built"] == ["basic"], payload
    # Failed: they never reached a builder, and the envelope has one row per planned config. A real cancellation re-raises and writes no envelope.
    assert payload["failed"] == ["extra", "gamma"], payload


def test_a_cancelled_build_job_never_starts_a_queued_group(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A cancelled build job never starts a queued group.

    Three groups, two pool slots. Cancellation begins in group 1's compile on a worker thread, and group 3 is queued only after that (its PRE waits for the latch); only the worker's own latch check stops it.
    """
    from rtl_buddy import process_utils
    from rtl_buddy.runner.test_results import EarlyStopResults

    _add_third_test(minimal_project)
    compiled: list[str] = []
    latched = threading.Event()

    def cancel_on_basic(name):
        compiled.append(name)
        if name == "basic":  # plan 0, the first group handed to the pool
            process_utils.terminate_live_managed_processes()
            latched.set()
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    def pre_after_the_latch(name):
        if name == "gamma":
            assert latched.wait(timeout=10)
        return None

    stub_runner.compile_hook = cancel_on_basic  # group_of default: one each
    stub_runner.prepare_hook = pre_after_the_latch
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    # "extra" may or may not get in before the latch; "gamma" is queued behind both and never can.
    assert "gamma" not in compiled, compiled
    assert "gamma" in _build_payload(result.output)["failed"]


def test_the_streaming_build_job_leaves_the_interrupt_signals_alone(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """The streaming build job leaves the interrupt signals alone.

    It compiles on the main thread, where ``run_managed_process`` installs its own forwarding handlers for each compile.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    before = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
    during: list[tuple] = []

    def note_compile(name):
        during.append(
            (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
        )
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.compile_hook = note_compile
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    assert during == [before, before]
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == before


@pytest.mark.parametrize(
    "signum, expected",
    [(signal.SIGINT, KeyboardInterrupt), (signal.SIGTERM, SystemExit)],
)
def test_the_pool_handler_sweeps_live_compilers_then_re_raises(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
    signum: int,
    expected: type[BaseException],
):
    """The pool handler sweeps live compilers, then re-raises.

    The workers' ``communicate()`` calls return only once their compiler groups are dead. The re-raise follows ``run_managed_process``: KeyboardInterrupt for SIGINT, ``SystemExit(128 + signum)`` otherwise.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    swept: list[int] = []
    monkeypatch.setattr(
        rtl_buddy_module,
        "terminate_live_managed_processes",
        lambda: swept.append(1),
    )
    captured: list = []

    def note_compile(name):
        captured.append(signal.getsignal(signum))
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.compile_hook = note_compile
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output

    handler = captured[0]
    with pytest.raises(expected) as excinfo:
        handler(signum, None)
    assert swept == [1]
    if expected is SystemExit:
        assert excinfo.value.code == 128 + signum


def test_a_one_config_plan_streams_however_wide_the_budget_is(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """The effective pool size, not the flag, picks the shape.

    One config is one build, so ``--parallel 4`` still streams and still logs the over-reservation line.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    events: list[str] = []
    stub_runner.prepare_hook = lambda name: events.append(f"pre:{name}")
    stub_runner.compile_hook = lambda name: (
        events.append(f"compile:{name}")
        or EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")
    )
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        # -l 0 keeps only `basic`: one runnable config in the plan.
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "0", "--parallel", "4"],
    )
    assert result.exit_code == 0, result.output
    assert events == ["pre:basic", "compile:basic"]
    (pool,) = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.pool_configured"
    ]
    assert (pool["groups"], pool["parallel"], pool["parallel_requested"]) == (1, 1, 4)


def test_build_job_reports_in_plan_order_when_a_member_fails(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """The envelope is plan-ordered, not group-ordered.

    basic (plan 0) and gamma (plan 2) share a compile key and extra (plan 1) has its own, so the pool yields basic, gamma, extra. Only the sort restores basic, extra, gamma. basic also fails, which pins ``failed`` against the same reordering.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    _add_third_test(minimal_project)

    def first_fails(name):
        if name == "basic":
            # Slow and failing: completion order would put it last.
            time.sleep(0.1)
            return CompileFailResults(name="basic/results")
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.group_of = lambda name: "solo" if name == "extra" else "shared"
    stub_runner.compile_hook = first_fails
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload = _build_payload(result.output)
    assert payload["built"] == ["extra", "gamma"], payload
    assert payload["failed"] == ["basic"]

    done = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.done"
    ]
    assert [r["groups"] for r in done] == [2]


def test_build_job_setup_failure_is_a_failed_test_not_a_failed_job(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A PRE failure in the serial phase fails that config only.

    It is reported as failed with one ``build_job.compile_failed``, the job exits 0 and the remaining configs still compile.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults, SetupFailResults

    stub_runner.prepare_hook = lambda name: (
        SetupFailResults(name="basic/results", desc="preproc raised")
        if name == "basic"
        else None
    )
    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload = _build_payload(result.output)
    assert payload["built"] == ["extra"]
    assert payload["failed"] == ["basic"]

    records = _records(minimal_project / "rtl_buddy.log")
    assert [
        r["test"] for r in records if r.get("event") == "build_job.compile_failed"
    ] == ["basic"]
    # A setup failure is not a worker crash and is not reported as one.
    assert not [
        r for r in records if r.get("event") == "build_job.compile_worker_error"
    ]


def test_build_job_filelist_failure_in_the_probe_is_a_failed_test(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A filelist failure in the probe fails that config like a compile failure.

    The config has no group dir and never joins the pool; the job still exits 0.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults, FilelistFailResults

    stub_runner.group_fail = lambda name: (
        FilelistFailResults(name="extra/results", desc="no such source")
        if name == "extra"
        else None
    )
    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload = _build_payload(result.output)
    assert payload["built"] == ["basic"]
    assert payload["failed"] == ["extra"]
    assert [
        r["test"]
        for r in _records(minimal_project / "rtl_buddy.log")
        if r.get("event") == "build_job.compile_failed"
    ] == ["extra"]


def test_build_job_serial_phase_exception_is_a_failed_test_not_a_failed_job(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """An exception in the serial phase fails that config and the job still exits 0.

    Fatals such as SystemCSim's missing ``cfg-systemc`` occur on the main thread and must not cancel the afterok fan-out.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    def boom_for_basic(name):
        if name == "basic":
            raise FatalRtlBuddyError("cfg-systemc missing")
        return None

    stub_runner.prepare_hook = boom_for_basic
    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload = _build_payload(result.output)
    assert payload["built"] == ["extra"]
    assert payload["failed"] == ["basic"]
    assert [
        (r["test"], r["error"])
        for r in _records(minimal_project / "rtl_buddy.log")
        if r.get("event") == "build_job.compile_worker_error"
    ] == [("basic", "cfg-systemc missing")]


def test_build_job_worker_exception_is_a_failed_test_not_a_failed_job(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """An exception inside a compile worker does not escape the job.

    A non-zero exit makes Slurm cancel every afterok sim job. The other configs still compile.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    def boom_for_basic(name):
        if name == "basic":
            raise RuntimeError("builder vanished")
        return EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")

    stub_runner.compile_hook = boom_for_basic
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "2"],
    )
    assert result.exit_code == 0, result.output
    payload = _build_payload(result.output)
    assert payload["built"] == ["extra"]
    assert payload["failed"] == ["basic"]

    errors = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.compile_worker_error"
    ]
    assert [(r["test"], r["error"]) for r in errors] == [("basic", "builder vanished")]


def test_worker_error_warning_has_a_dedicated_human_message():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "build_job.compile_worker_error", {"test": "basic", "error": "builder vanished"}
    )
    assert "basic" in msg and "builder vanished" in msg
    assert "exits 0" in msg
    assert "build_job compile_worker_error" not in msg


def test_pool_configured_has_a_dedicated_human_message():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message("build_job.pool_configured", {"groups": 8, "parallel": 4})
    assert "8 distinct build(s)" in msg
    assert "4 at a time" in msg
    # A budget the suite cannot spend is deliberate over-provisioning: one INFO line on the same event states the effective parallelism.
    over = _human_message(
        "build_job.pool_configured",
        {"groups": 1, "parallel": 1, "parallel_requested": 4},
    )
    assert "cfg-dispatch.compile.parallel is 4" in over
    assert "effective parallelism here is 1" in over
    # ...naming the layer that governs the key, and falling back to the root spelling for older job logs (the `over` case above).
    suite_owned = _human_message(
        "build_job.pool_configured",
        {
            "groups": 1,
            "parallel": 1,
            "parallel_requested": 4,
            "parallel_origin": "tests.yaml compile.parallel",
        },
    )
    assert "tests.yaml compile.parallel is 4" in suite_owned
    assert "cfg-dispatch" not in suite_owned
    # The head caps the configured value by the suite's planned configs, so the line quotes what the file says and then explains the cap.
    capped = _human_message(
        "build_job.pool_configured",
        {
            "groups": 1,
            "parallel": 1,
            "parallel_requested": 2,
            "parallel_configured": 4,
            "parallel_origin": "tests.yaml compile.parallel",
        },
    )
    assert "tests.yaml compile.parallel is 4" in capped
    assert "capped to 2 by the 2 planned configs" in capped
    assert "reservation is sized for 2" in capped
    assert "effective parallelism here is 1" in capped
    # An uncapped job has no cap to explain, and the configured value is the requested one.
    uncapped = _human_message(
        "build_job.pool_configured",
        {
            "groups": 1,
            "parallel": 1,
            "parallel_requested": 4,
            "parallel_configured": 4,
            "parallel_origin": "tests.yaml compile.parallel",
        },
    )
    assert uncapped == suite_owned
    assert "capped" not in uncapped
    # No surplus, no explanation.
    assert "effective parallelism" not in _human_message(
        "build_job.pool_configured",
        {"groups": 4, "parallel": 4, "parallel_requested": 4},
    )


def test_pool_configured_says_why_there_are_fewer_builds_than_configs():
    """Fewer distinct builds than configs is the healthy shape.

    A 20-config suite over 3 compile keys compiles 3 times; the line must not read as if 17 configs went missing.
    """
    from rtl_buddy.logging_utils import _human_message

    shared = _human_message(
        "build_job.pool_configured",
        {"groups": 3, "configs": 20, "parallel": 3, "parallel_requested": 8},
    )
    assert "3 distinct build(s)" in shared
    assert "20 configs share 3 keys; siblings adopt the leader's build" in shared
    # One config per key: nothing is shared, so nothing to explain.
    assert "share" not in _human_message(
        "build_job.pool_configured", {"groups": 4, "configs": 4, "parallel": 4}
    )
    # An older event with no `configs` renders unchanged.
    assert "share" not in _human_message(
        "build_job.pool_configured", {"groups": 4, "parallel": 4}
    )
    # A config whose PRE or filelist probe failed reached no compile key and shares none. Three prepared over three keys share nothing; the fourth is reported separately.
    setup_failure = _human_message(
        "build_job.pool_configured",
        {
            "groups": 3,
            "configs": 3,
            "unprepared": 1,
            "parallel": 3,
            "parallel_requested": 8,
        },
    )
    assert "share" not in setup_failure
    assert "(1 failed preparation)" in setup_failure
    # Nothing prepared: no sharing clause, rather than "0 configs share 0 keys".
    nothing = _human_message(
        "build_job.pool_configured",
        {"groups": 0, "configs": 0, "unprepared": 4, "parallel": 1},
    )
    assert "share" not in nothing
    assert "(4 failed preparation)" in nothing
    # Both at once: sharing among the prepared configs, and the rest named.
    both = _human_message(
        "build_job.pool_configured",
        {"groups": 2, "configs": 5, "unprepared": 2, "parallel": 2},
    )
    assert "5 configs share 2 keys; siblings adopt the leader's build" in both
    assert "2 failed preparation" in both


def test_pool_configured_counts_only_the_configs_that_reached_the_pool(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A config that never got a compile key is not counted as sharing one.

    `configs` is the membership of the groups the pool was built from, not the plan's length.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults, FilelistFailResults

    _add_third_test(minimal_project)
    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    # One key each: nothing shares, so no clause.
    stub_runner.group_fail = lambda name: (
        FilelistFailResults(name="gamma/results", desc="no such source")
        if name == "gamma"
        else None
    )
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--parallel", "4"],
    )
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}

    (pool,) = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.pool_configured"
    ]
    assert (pool["groups"], pool["configs"], pool["unprepared"]) == (2, 2, 1)


class _StampedStubRunner(_StubTestRunner):
    """Stub that reports a build stamp and can adopt a sibling's build.

    Separate from :class:`_StubTestRunner` so a runner that reports neither keeps the base leader rule.
    """

    # test name -> stamp dict / None ("compiled, but left no stamp").
    build_stamp_of = None
    # test name -> bool: the compile succeeded, the stamp write did not.
    stamp_write_failed_of = None
    # test name -> (verdict, detail), the adopt_group_build contract.
    adopt_of = None
    adopt_calls: list = []
    # test name -> (verdict, detail), the adopt_group_failure contract.
    adopt_failure_of = None
    adopt_failure_calls: list = []

    @property
    def last_build_stamp(self):
        hook = type(self).build_stamp_of
        if hook is None:
            return {"build_dir": "/b", "fingerprint_sha": "sha", "simv": None}
        return hook(self.test_name)

    @property
    def stamp_write_failed(self):
        hook = type(self).stamp_write_failed_of
        return False if hook is None else hook(self.test_name)

    def adopt_group_build(self):
        type(self).adopt_calls.append(self.test_name)
        hook = type(self).adopt_of
        return (None, "no stamp") if hook is None else hook(self.test_name)

    def adopt_group_failure(self, failure, *, leader):
        type(self).adopt_failure_calls.append((self.test_name, leader, failure))
        hook = type(self).adopt_failure_of
        return (None, "no hook") if hook is None else hook(self.test_name)


@pytest.fixture
def stamped_runner(monkeypatch: pytest.MonkeyPatch) -> type[_StampedStubRunner]:
    _StampedStubRunner.canned = None
    _StampedStubRunner.last_init = None
    _StampedStubRunner.inits = []
    _StampedStubRunner.init_threads = []
    _StampedStubRunner.group_of = None
    _StampedStubRunner.compile_hook = None
    _StampedStubRunner.prepare_hook = None
    _StampedStubRunner.group_fail = None
    _StampedStubRunner.compile_record_of = None
    _StampedStubRunner.compile_failure_of = None
    _StampedStubRunner.build_stamp_of = None
    _StampedStubRunner.stamp_write_failed_of = None
    _StampedStubRunner.adopt_of = None
    _StampedStubRunner.adopt_calls = []
    _StampedStubRunner.adopt_failure_of = None
    _StampedStubRunner.adopt_failure_calls = []
    monkeypatch.setattr(rtl_buddy_module, "TestRunner", _StampedStubRunner)
    return _StampedStubRunner


def test_a_build_job_records_a_compile_it_could_not_stamp(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """``stamp_written: false`` is recorded beside a config that is still BUILT.

    The binary exists, so failing the config would cancel the afterok fan-out. The missing stamp makes gated simulation jobs decline instead of recompiling under their own reservation.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stamped_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    stamped_runner.stamp_write_failed_of = lambda name: name == "basic"
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--result-json",
            "build-result-1.json",
        ],
    )
    assert result.exit_code == 0, result.output

    payload = _build_payload(result.output)
    assert set(payload["built"]) == {"basic", "extra"}
    assert payload["failed"] == []
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    records = {record["test"]: record for record in envelope["builds"]}
    assert records["basic"]["stamp_written"] is False
    # Absent, not `true`: an envelope without the field means "stamped".
    assert "stamp_written" not in records["extra"]


def test_a_leader_that_left_no_stamp_is_never_adopted_from(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """An unstamped leader is never adopted from.

    It is warned about once at WARNING, and siblings take the normal compile path.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stamped_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    stamped_runner.group_of = lambda _name: "one-shared-build-dir"
    stamped_runner.build_stamp_of = lambda name: None if name == "basic" else {}
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}

    unstamped = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.group_leader_unstamped"
    ]
    assert [record["test"] for record in unstamped] == ["basic"]
    assert stamped_runner.adopt_calls == [], "adopted from a leader with no stamp"


def test_a_declined_adoption_says_which_config_and_why(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A declined adoption is logged with the config and the reason.

    A decline is a second full compile of one key.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stamped_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    stamped_runner.group_of = lambda _name: "one-shared-build-dir"
    stamped_runner.adopt_of = lambda _name: (None, "simv changed")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}

    declined = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.group_adoption_declined"
    ]
    assert [(r["test"], r["leader"], r["reason"]) for r in declined] == [
        ("extra", "basic", "simv changed")
    ]


def _failing_leader_group(stamped_runner, *, leader_result=None):
    """Put both fixture tests on one key whose first compile fails; return the compile log."""
    from rtl_buddy.runner.test_results import CompileFailResults

    compiled = []
    failure = {"returncode": 1, "transcript": "/t/compile.log", "fingerprint_sha": "s"}

    def _compile(name):
        compiled.append(name)
        if leader_result is not None:
            return leader_result
        return CompileFailResults(name=f"{name}/results")

    stamped_runner.group_of = lambda _name: "one-shared-build-dir"
    stamped_runner.compile_hook = _compile
    stamped_runner.compile_failure_of = lambda _name: dict(failure)
    return compiled, failure


@pytest.mark.parametrize("parallel", ["1", "2"])
def test_a_failed_leader_compile_is_adopted_not_repeated(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner], parallel
):
    """Siblings on a key whose leader failed take the failure instead of compiling it again, in both loop shapes."""
    compiled, failure = _failing_leader_group(stamped_runner)
    stamped_runner.adopt_failure_of = lambda _name: ("adopted", None)
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            parallel,
            "--result-json",
            "build-result-1.json",
        ],
    )
    assert result.exit_code == 0, result.output

    assert compiled == ["basic"]
    assert stamped_runner.adopt_failure_calls == [("extra", "basic", failure)]
    payload = _build_payload(result.output)
    assert payload["built"] == []
    assert set(payload["failed"]) == {"basic", "extra"}
    # The sibling's record is a compile failure, so its gated sim job reports it rather than recompiling.
    records = {
        record["test"]: record
        for record in load_build_result_json(minimal_project / "build-result-1.json")[
            "builds"
        ]
    }
    assert records["extra"]["returncode"] == 1
    assert records["extra"]["fingerprint_sha"] == "s"


def test_a_declined_failure_adoption_compiles_and_says_why(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A sibling that cannot adopt the failure compiles, and the decline is logged with the reason."""
    compiled, _failure = _failing_leader_group(stamped_runner)
    stamped_runner.adopt_failure_of = lambda _name: (None, "compile inputs differ")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output

    assert compiled == ["basic", "extra"]
    declined = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.group_failure_adoption_declined"
    ]
    assert [(r["test"], r["leader"], r["reason"]) for r in declined] == [
        ("extra", "basic", "compile inputs differ")
    ]


_OOM_LINE = "g++: fatal error: Killed signal terminated program cc1plus"
_LINK_LINE = "ld: final link failed: relocation truncated to fit"


def _add_same_key_tests(project: Path, names) -> None:
    """Append tests that copy ``extra``; the stub's ``group_of`` puts them on one key."""
    tests_yaml = project / "tests.yaml"
    body = tests_yaml.read_text()
    block = body[body.index("  - name: extra\n") :]
    tests_yaml.write_text(
        body
        + "".join(block.replace("name: extra", f"name: {name}", 1) for name in names)
    )


def _retrying_key(project, stamped_runner, outcome_of_attempt, *, solo=False):
    """One compile key whose compiles fail as ``outcome_of_attempt(n)`` says (n from 1).

    The fake compiler writes each attempt's transcript; the stub's failure adoption
    follows ``VlogSim``'s rule (transient iff the transcript shows an out-of-memory
    signature), so the decision under test is only which failure the build job hands
    it. ``solo`` adds a test on a second key, which builds, so ``--parallel 2`` runs
    the thread pool.
    """
    from rtl_buddy.runner.test_results import CompileFailResults, EarlyStopResults
    from rtl_buddy.tools.vlog_sim import VlogSim

    names = ["t3", "t4", "t5"] + (["solo"] if solo else [])
    _add_same_key_tests(project, names)
    attempts = []
    failures = {}

    def _compile(name):
        if name == "solo":
            return EarlyStopResults(name="solo/results", desc="compiled")
        attempts.append(name)
        returncode, line = outcome_of_attempt(len(attempts))
        transcript = project / f"{name}-compile.log"
        transcript.write_text(f"building...\n{line}\n")
        failures[name] = {
            "returncode": returncode,
            "transcript": str(transcript),
            "fingerprint_sha": "s",
        }
        return CompileFailResults(name=f"{name}/results")

    def _adopt(name):
        _test, leader, failure = stamped_runner.adopt_failure_calls[-1]
        transient = VlogSim._transient_failure_reason(failure)
        if transient is not None:
            return None, transient
        failures[name] = {**failure, "adopted_from": leader}
        return "adopted", None

    stamped_runner.group_of = lambda name: name if name == "solo" else "one-key"
    stamped_runner.compile_hook = _compile
    stamped_runner.compile_failure_of = failures.get
    stamped_runner.adopt_failure_of = _adopt
    return attempts, failures


def _run_build_job(project, parallel):
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            parallel,
            "--result-json",
            "build-result-1.json",
        ],
    )
    assert result.exit_code == 0, result.output
    records = {
        record["test"]: record
        for record in load_build_result_json(project / "build-result-1.json")["builds"]
    }
    declined = [
        (record["test"], record["leader"])
        for record in _records(job_log_path(project / "build-result-1.json"))
        if record.get("event") == "build_job.group_failure_adoption_declined"
    ]
    return records, declined


@pytest.mark.parametrize("parallel", ["1", "2"])
def test_siblings_adopt_a_deterministic_failure_that_follows_an_out_of_memory_one(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner], parallel
):
    """#827: once a retry after an out-of-memory failure fails deterministically, the
    remaining siblings adopt the retry's failure, not keep reading the leader's.
    """
    attempts, failures = _retrying_key(
        minimal_project,
        stamped_runner,
        lambda n: (137, _OOM_LINE) if n == 1 else (1, _LINK_LINE),
        solo=parallel != "1",
    )
    records, declined = _run_build_job(minimal_project, parallel)

    # One out-of-memory compile, one deterministic compile, the rest adopt.
    assert attempts == ["basic", "extra"]
    assert declined == [("extra", "basic")]
    assert [
        (test, leader) for test, leader, _ in stamped_runner.adopt_failure_calls
    ] == [
        ("extra", "basic"),
        ("t3", "extra"),
        ("t4", "extra"),
        ("t5", "extra"),
    ]
    for name in ("t3", "t4", "t5"):
        assert failures[name]["adopted_from"] == "extra"
        assert failures[name]["transcript"].endswith("extra-compile.log")
        assert records[name]["returncode"] == 1
    assert records["basic"]["returncode"] == 137
    if parallel != "1":
        envelope = load_build_result_json(minimal_project / "build-result-1.json")
        assert "solo" in envelope["built"]


def test_siblings_keep_retrying_a_key_whose_every_compile_runs_out_of_memory(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """Every attempt that may be transient is retried by the next sibling, and each
    decline names the attempt just before it.
    """
    attempts, _failures = _retrying_key(
        minimal_project, stamped_runner, lambda _n: (137, _OOM_LINE)
    )
    _records_, declined = _run_build_job(minimal_project, "1")

    assert attempts == ["basic", "extra", "t3", "t4", "t5"]
    assert declined == [
        ("extra", "basic"),
        ("t3", "extra"),
        ("t4", "t3"),
        ("t5", "t4"),
    ]


def test_siblings_adopt_a_deterministic_leader_failure(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A leader that fails deterministically is compiled once and adopted by all."""
    attempts, failures = _retrying_key(
        minimal_project, stamped_runner, lambda _n: (1, _LINK_LINE)
    )
    records, declined = _run_build_job(minimal_project, "1")

    assert attempts == ["basic"]
    assert declined == []
    for name in ("extra", "t3", "t4", "t5"):
        assert failures[name]["adopted_from"] == "basic"
        assert records[name]["returncode"] == 1


def test_an_out_of_memory_retry_does_not_displace_a_deterministic_failure(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A sibling that declines a deterministic failure (its inputs differ) and then runs
    out of memory does not replace it: the next sibling with the leader's inputs still
    adopts the leader's failure instead of retrying on an unrelated out-of-memory kill.
    """
    from rtl_buddy.tools.vlog_sim import VlogSim

    attempts, failures = _retrying_key(
        minimal_project,
        stamped_runner,
        lambda n: (1, _LINK_LINE) if n == 1 else (137, _OOM_LINE),
    )

    def _adopt(name):
        _test, leader, failure = stamped_runner.adopt_failure_calls[-1]
        if name == "extra":
            return None, "its compile inputs differ"
        transient = VlogSim._transient_failure_reason(failure)
        if transient is not None:
            return None, transient
        failures[name] = {**failure, "adopted_from": leader}
        return "adopted", None

    stamped_runner.adopt_failure_of = _adopt
    records, declined = _run_build_job(minimal_project, "1")

    assert attempts == ["basic", "extra"]
    assert declined == [("extra", "basic")]
    for name in ("t3", "t4", "t5"):
        assert failures[name]["adopted_from"] == "basic"
        assert records[name]["returncode"] == 1
    assert records["extra"]["returncode"] == 137


def test_a_leader_that_never_reached_a_builder_is_not_adopted_from(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """Only a builder failure is adopted: a filelist failure has no compile to share."""
    from rtl_buddy.runner.test_results import FilelistFailResults

    compiled, _failure = _failing_leader_group(
        stamped_runner,
        leader_result=FilelistFailResults(name="b/results", desc="missing file"),
    )
    stamped_runner.adopt_failure_of = lambda _name: ("adopted", None)
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output

    assert compiled == ["basic", "extra"]
    assert stamped_runner.adopt_failure_calls == []


def test_an_adopted_failure_after_a_built_leader_is_not_tried(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A key whose first compile succeeded has no failure to adopt; siblings take the build path."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    stamped_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    stamped_runner.group_of = lambda _name: "one-shared-build-dir"
    stamped_runner.adopt_of = lambda _name: ("adopted", None)
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output

    assert stamped_runner.adopt_calls == ["extra"]
    assert stamped_runner.adopt_failure_calls == []


def _set_builder(cfg):
    cfg.builder_name = "other-builder"


def _set_model(cfg):
    import dataclasses

    cfg.model = dataclasses.replace(cfg.model, name="other_model")


def _set_assertions(cfg):
    cfg.assertions = not cfg.assertions


@pytest.mark.parametrize(
    ("hook", "changed"),
    [
        (lambda cfg: cfg.set_plusdefine("WIDTH", 64), ["plusdefines"]),
        (_set_builder, ["builder"]),
        (_set_model, ["model"]),
        (_set_assertions, ["assertions"]),
        (None, None),
    ],
    ids=["plusdefines", "builder", "model", "assertions", "unchanged"],
)
@pytest.mark.parametrize("phase", ["full", "verilate"])
def test_a_build_job_flags_a_hook_that_broke_its_compile_key_declaration(
    minimal_project: Path, stub_runner: type[_StubTestRunner], hook, changed, phase
):
    """`preproc-sets-plusdefines: false` sized the reservation; a hook that changes any part of the compile key anyway is warned about.

    A split compile's verilate job runs every config's PRE, so it is the job that warns.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    (minimal_project / "pre.py").write_text("pass\n")
    tests_yaml = minimal_project / "tests.yaml"
    tests_yaml.write_text(
        tests_yaml.read_text().replace(
            "    preproc:\n    postproc:\n",
            "    preproc:\n      path: pre.py\n"
            "    preproc-sets-plusdefines: false\n    postproc:\n",
            1,
        )
    )

    def _prepare(name):
        if hook is not None and name == "basic":
            cfg = next(
                init["test_cfg"]
                for init in stub_runner.inits
                if init["test_cfg"].get_name() == name
            )
            hook(cfg)
        return None

    stub_runner.prepare_hook = _prepare
    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5", "--phase", phase],
    )
    assert result.exit_code == 0, result.output

    warned = [
        (record["test"], record["changed"])
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "build_job.preproc_changed_compile_key"
    ]
    assert warned == ([("basic", changed)] if changed else [])


def test_the_new_build_job_events_have_dedicated_human_messages():
    from rtl_buddy.logging_utils import _human_message

    unstamped = _human_message(
        "build_job.group_leader_unstamped", {"test": "basic", "group": "obj_dir_ab"}
    )
    assert "basic" in unstamped and "obj_dir_ab" in unstamped
    assert "compile.stamp_write_failed" in unstamped
    assert "build_job group_leader_unstamped" not in unstamped

    broke = _human_message(
        "build_job.preproc_changed_compile_key",
        {"test": "basic", "changed": ["plusdefines", "builder"]},
    )
    assert "basic" in broke and "preproc-sets-plusdefines" in broke
    assert "plusdefines, builder" in broke

    failure_declined = _human_message(
        "build_job.group_failure_adoption_declined",
        {"test": "extra", "leader": "basic", "reason": "compile inputs differ"},
    )
    assert "extra" in failure_declined and "basic" in failure_declined
    assert "compile inputs differ" in failure_declined
    adopted = _human_message(
        "compile.group_failure_adopted",
        {"test": "extra", "leader": "basic", "returncode": 1, "transcript": "c.log"},
    )
    assert "exit 1" in adopted and "c.log" in adopted and "basic" in adopted

    declined = _human_message(
        "build_job.group_adoption_declined",
        {"test": "extra", "leader": "basic", "reason": "simv changed"},
    )
    assert "extra" in declined and "basic" in declined and "simv changed" in declined
    assert "build_job group_adoption_declined" not in declined

    write_failed = _human_message(
        "compile.stamp_write_failed",
        {
            "test": "basic",
            "build_dir": "obj_dir_ab",
            "stamp": "obj_dir_ab/rb-compile-stamp.json",
            "error": "[Errno 30] Read-only file system",
        },
    )
    assert "Read-only file system" in write_failed
    assert "the compile succeeded" in write_failed
    assert "compile stamp_write_failed" not in write_failed


def test_build_job_compile_failure_is_best_effort_exit_0(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    # A per-test compile failure does not fail the build job: afterok dependents still run and the failing test recompiles in its own sim job.
    stub_runner.canned = CompileFailResults(name="b/results")
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["--machine", "_build-job", "-c", "tests.yaml"])
    assert result.exit_code == 0, result.output
    payload_line = [
        line for line in result.output.splitlines() if line.startswith("{")
    ][-1]
    envelope = json.loads(payload_line)
    assert "basic" in envelope["payload"]["failed"]
    assert envelope["payload"]["built"] == []


def test_build_job_exits_0_when_git_is_missing(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A node without a ``git`` binary must not fail the build job.

    The machine-result envelope shells out to git; a FileNotFoundError would exit non-zero and Slurm would cancel every afterok sim job behind it.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")

    real_run = subprocess.run

    def git_is_not_installed(argv, *args, **kwargs):
        if argv and argv[0] == "git":
            raise FileNotFoundError(2, "No such file or directory", "git")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(rtl_buddy_module.subprocess, "run", git_is_not_installed)

    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output

    payload_line = [
        line for line in result.output.splitlines() if line.startswith("{")
    ][-1]
    envelope = json.loads(payload_line)
    # The envelope still parses; the git block degrades to null.
    assert envelope["meta"]["git"] is None
    assert set(envelope["payload"]["built"]) == {"basic", "extra"}


def test_build_job_exits_0_when_the_envelope_cannot_be_emitted(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """Reporting never decides the build job's exit status."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")

    def boom(self, *args, **kwargs):
        raise RuntimeError("no envelope for you")

    monkeypatch.setattr(RtlBuddy, "_emit_machine_result", boom)

    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output


def test_envelope_failure_warning_has_a_dedicated_human_message():
    """The WARNING has a dedicated human message, not the generic event-name fallback."""
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "build_job.machine_result_failed", {"error": "no envelope for you"}
    )
    assert "machine-result envelope" in msg
    assert "no envelope for you" in msg
    assert "exits 0" in msg
    assert "build_job machine_result_failed" not in msg


def test_build_job_plan_compiles_plan_configs_without_hook(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """--plan makes the build job compile the head's configs without the suite's sweep expansion."""
    from rtl_buddy.dispatch.plan import write_plan
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    plan = write_plan(
        minimal_project / "plan.json",
        "tests.yaml",
        SuiteConfig(path="tests.yaml").get_tests(),
        "tok",
    )

    def boom(*a, **k):  # the expansion path must not be taken under --plan
        raise AssertionError("build job must not expand sweeps when --plan is given")

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    runner, rb = _runner()
    monkeypatch.setattr(rb, "_iter_suite_runnables", boom)

    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "--plan",
            str(plan),
            "--result-json",
            "br.json",
        ],
    )
    assert result.exit_code == 0, result.output
    # The build result file the head reads for compile-fail parity.
    br = load_build_result_json(minimal_project / "br.json")
    assert set(br["built"]) == {"basic", "extra"}
    assert br["failed"] == []


# Build telemetry


def test_build_envelope_carries_per_compile_records(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``builds`` records each config's compile cost.

    One row per planned config in plan order, with the duration, builder and reused triple and the group directory, so configs sharing a build are identifiable.
    """
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    shared = minimal_project.resolve() / "artefacts" / ".shared-builds" / "obj_dir_cafe"
    stub_runner.group_of = lambda name: str(shared)
    stub_runner.compile_record_of = lambda name: {
        "duration_sec": 12.5 if name == "basic" else 0.0,
        "builder": "stub-builder",
        "reused": name != "basic",
    }
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    assert [entry["test"] for entry in br["builds"]] == ["basic", "extra"]
    assert br["builds"][0] == {
        "test": "basic",
        "builder": "stub-builder",
        "duration_sec": 12.5,
        "reused": False,
        # Suite-relative: never the compute node's absolute path, and not a basename (`simv` for every unshared build).
        "group": os.path.join("artefacts", ".shared-builds", "obj_dir_cafe"),
    }
    assert br["builds"][1]["reused"] is True
    assert br["builds"][1]["duration_sec"] == 0.0


def test_build_records_name_the_builder_even_when_the_compile_never_ran(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A failed config still gets a row, with unknown fields null.

    The builder is known once the sim exists, before the failing PRE, so the row names it.
    """
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults, SetupFailResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    stub_runner.prepare_hook = lambda name: (
        SetupFailResults(name=name, desc="preproc blew up") if name == "basic" else None
    )
    stub_runner.compile_record_of = lambda name: (
        None
        if name == "basic"
        else {"duration_sec": 3.0, "builder": "stub-builder", "reused": False}
    )
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    assert br["failed"] == ["basic"]
    by_test = {entry["test"]: entry for entry in br["builds"]}
    assert by_test["basic"]["duration_sec"] is None
    assert by_test["basic"]["reused"] is None
    assert by_test["basic"]["builder"] == "stub-builder"
    assert by_test["extra"]["duration_sec"] == 3.0


def test_build_records_that_cannot_be_serialised_do_not_cost_the_envelope(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """Telemetry that cannot be serialised is dropped and the envelope keeps ``built``/``failed``.

    The job still exits 0 so afterok dependents run.
    """
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    stub_runner.compile_record_of = lambda name: {
        "duration_sec": object(),  # not JSON
        "builder": "stub-builder",
        "reused": False,
    }
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    assert set(br["built"]) == {"basic", "extra"}
    assert br["builds"] == []


# Build failure detail


def test_build_envelope_records_why_a_compile_failed(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A failed build carries its returncode, transcript and error tail.

    Without them the gated sim job recompiles under a smaller reservation and may overwrite the transcript with an OOM.
    """
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    transcript = minimal_project / "artefacts" / "basic" / "compile.log"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text(
        "Command: verilator -f run.f\n\n"
        "=== stderr ===\n"
        "%Error: src/top.sv:3:7: Signal is not driven: 'q'\n"
        "%Error: Exiting due to 1 error(s)\n"
        "\n=== stdout ===\n"
    )

    stub_runner.compile_hook = lambda name: (
        CompileFailResults(name=f"{name}/results")
        if name == "basic"
        else EarlyStopResults(name=f"{name}/results", desc="compiled")
    )
    stub_runner.compile_failure_of = lambda name: (
        {
            "returncode": 1,
            "transcript": str(transcript),
            # What VlogSim records beside a real failure: the identity of the inputs the builder failed on, which a gated sim job compares with its own before declining a retry.
            "fingerprint_sha": "ab" * 32,
        }
        if name == "basic"
        else None
    )
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    assert br["failed"] == ["basic"]
    by_test = {entry["test"]: entry for entry in br["builds"]}
    assert by_test["basic"]["returncode"] == 1
    assert by_test["basic"]["fingerprint_sha"] == "ab" * 32
    # Suite-relative, like `group`: an absolute path would pin the compute node's mount.
    assert by_test["basic"]["transcript"] == os.path.join(
        "artefacts", "basic", "compile.log"
    )
    # Non-blank lines from the whole transcript, so stderr-only output is not tailed down to a banner.
    assert by_test["basic"]["error_tail"] == [
        "Command: verilator -f run.f",
        "=== stderr ===",
        "%Error: src/top.sv:3:7: Signal is not driven: 'q'",
        "%Error: Exiting due to 1 error(s)",
        "=== stdout ===",
    ]
    # A config that BUILT gets none of these keys.
    assert "returncode" not in by_test["extra"]
    assert "error_tail" not in by_test["extra"]
    assert "fingerprint_sha" not in by_test["extra"]


def test_a_worker_exception_becomes_the_error_tail_when_no_builder_ran(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """With no builder run, the worker exception is the error tail."""
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    def boom_for_basic(name):
        if name == "basic":
            raise RuntimeError("builder vanished")
        return EarlyStopResults(name=f"{name}/results", desc="compiled")

    stub_runner.compile_hook = boom_for_basic
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    by_test = {entry["test"]: entry for entry in br["builds"]}
    assert by_test["basic"]["error_tail"] == ["builder vanished"]
    assert "returncode" not in by_test["basic"]
    assert "transcript" not in by_test["basic"]


def test_a_multi_line_worker_exception_is_recorded_as_physical_lines(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A multi-line worker exception is recorded as physical lines.

    An `error_tail` element is one physical line because `build_compile_fail_desc` picks one for a one-line summary cell.
    """
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    def boom_for_basic(name):
        if name == "basic":
            raise RuntimeError(
                "serde error:\n  field 'cpus'\n\n  expected int, got str"
            )
        return EarlyStopResults(name=f"{name}/results", desc="compiled")

    stub_runner.compile_hook = boom_for_basic
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    by_test = {entry["test"]: entry for entry in br["builds"]}
    assert by_test["basic"]["error_tail"] == [
        "serde error:",
        "field 'cpus'",
        "expected int, got str",
    ]
    assert all("\n" not in line for line in by_test["basic"]["error_tail"])


def test_an_unreadable_transcript_does_not_cost_the_build_job_its_envelope(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """An unreadable transcript does not cost the build job its envelope.

    The verdict survives; only the error text is missing.
    """
    from rtl_buddy.runner.result_io import load_build_result_json
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.compile_hook = lambda name: (
        CompileFailResults(name=f"{name}/results")
        if name == "basic"
        else EarlyStopResults(name=f"{name}/results", desc="compiled")
    )
    stub_runner.compile_failure_of = lambda name: (
        # A missing path: compile_error_tail declines rather than raising, and the returncode still lands.
        {"returncode": 3, "transcript": str(minimal_project / "gone" / "compile.log")}
        if name == "basic"
        else None
    )
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output

    br = load_build_result_json(minimal_project / "b.json")
    assert br["failed"] == ["basic"]
    by_test = {entry["test"]: entry for entry in br["builds"]}
    assert by_test["basic"]["returncode"] == 3
    assert "error_tail" not in by_test["basic"]


def test_the_envelope_loader_tolerates_records_without_the_failure_keys():
    """The envelope loader tolerates records without the failure keys.

    The keys are additive and consumers read them with `.get()`, so an older envelope is still valid schema 1.
    """
    import json as _json

    from rtl_buddy.runner.result_io import (
        BUILD_RESULT_FILETYPE,
        BUILD_RESULT_SCHEMA_VERSION,
        load_build_result_json,
        write_build_result_json,
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = write_build_result_json(
            Path(tmp) / "b.json",
            built=["extra"],
            failed=["basic"],
            builds=[{"test": "basic", "builder": "verilator", "group": "obj"}],
        )
        raw = _json.loads(Path(path).read_text())
        # An additive field does not move the schema version.
        assert raw["schema_version"] == BUILD_RESULT_SCHEMA_VERSION == 1
        assert raw["rtl-buddy-filetype"] == BUILD_RESULT_FILETYPE

        br = load_build_result_json(path)
        assert br["failed"] == ["basic"]
        assert br["builds"][0].get("returncode") is None
        assert br["builds"][0].get("error_tail") is None


def test_compile_error_tail_reads_the_whole_transcript_not_its_last_lines():
    """A Verilator error in the stderr half is found although stdout is empty.

    The tail is taken over the non-blank lines of the whole file, not the last lines.
    """
    from rtl_buddy.runner.result_io import compile_error_tail

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "compile.log"
        path.write_text(
            "Command: verilator -f run.f\n\n"
            "=== stderr ===\n"
            "%Error: src/top.sv:3:7: Signal is not driven: 'q'\n"
            "\n=== stdout ===\n"
        )
        assert compile_error_tail(path) == [
            "Command: verilator -f run.f",
            "=== stderr ===",
            "%Error: src/top.sv:3:7: Signal is not driven: 'q'",
            "=== stdout ===",
        ]
        assert compile_error_tail(path, limit=2)[-1] == "=== stdout ==="
        # Never raises: an unreadable transcript still yields an envelope and exit 0.
        assert compile_error_tail(Path(tmp) / "gone.log") == []


def test_the_build_fail_desc_stays_one_line_for_a_multi_line_tail_element():
    """The one-line desc contract holds for a legacy envelope with a multi-line `error_tail` element.

    The selector flattens each element to physical lines before choosing one.
    """
    from rtl_buddy.runner.result_io import build_compile_fail_desc

    desc = build_compile_fail_desc(
        job_id="4242",
        returncode=1,
        error_tail=["%Error: bad thing\n  detail one\n  detail two"],
        logs="build-4242.log",
    )
    assert "\n" not in desc
    assert "%Error: bad thing" in desc
    assert "detail one" not in desc


def test_the_echoed_compile_command_is_never_the_chosen_diagnostic():
    """The echoed compile command is never chosen as the diagnostic.

    A command containing `error` (`--error-limit`, an `ERROR_*` define, a path named `errors`) must not displace the compiler's message.
    """
    from rtl_buddy.runner.result_io import build_compile_fail_desc

    desc = build_compile_fail_desc(
        job_id="4242",
        returncode=1,
        error_tail=[
            "Command: verilator --error-limit 5 +define+ERROR_INJECT tb.sv",
            "=== stderr ===",
            "%Error: tb.sv:3:7: Signal is not driven: 'q'",
        ],
        logs="build-4242.log",
    )
    assert "Signal is not driven" in desc
    assert "--error-limit" not in desc


def test_failure_detail_warning_has_a_dedicated_human_message():
    """The WARNING has a dedicated human message, not the generic event-name fallback."""
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "build_job.failure_detail_failed", {"test": "basic", "error": "bad path"}
    )
    assert "basic" in msg and "bad path" in msg
    assert "still reported" in msg
    assert "build_job failure_detail_failed" not in msg


def test_build_job_failed_error_has_a_dedicated_human_message():
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "compile.build_job_failed",
        {
            "test": "basic",
            "run_id": 3,
            "returncode": 1,
            "transcript": "artefacts/basic/compile.log",
        },
    )
    assert "basic (run 3)" in msg
    assert "exit 1" in msg
    assert "artefacts/basic/compile.log" in msg
    assert "compile build_job_failed" not in msg


def test_build_records_failure_warning_has_a_dedicated_human_message():
    """The WARNING has a dedicated human message, not the generic event-name fallback."""
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "build_job.build_records_failed", {"error": "duration_sec is not JSON"}
    )
    assert "duration_sec is not JSON" in msg
    assert "compile failures still" in msg
    assert "build_job build_records_failed" not in msg


def test_an_envelope_that_cannot_be_written_at_all_still_exits_0(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """An envelope that cannot be written at all still exits 0.

    The fallback write follows a failed first write, and a filesystem error fails both; an exception from the second would exit non-zero and cancel the afterok fan-out.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")

    def no_disk(*args, **kwargs):
        raise OSError("[Errno 28] No space left on device")

    monkeypatch.setattr(rtl_buddy_module, "write_build_result_json", no_disk)

    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_build-job", "-c", "tests.yaml", "-l", "5", "--result-json", "b.json"]
    )
    assert result.exit_code == 0, result.output
    assert not (minimal_project / "b.json").exists()


def test_result_json_failure_warning_has_a_dedicated_human_message():
    """The WARNING has a dedicated human message, not the generic event-name fallback."""
    from rtl_buddy.logging_utils import _human_message

    msg = _human_message(
        "build_job.result_json_failed", {"path": "b.json", "error": "no space"}
    )
    assert "b.json" in msg
    assert "no space" in msg
    assert "exits 0" in msg
    assert "build_job result_json_failed" not in msg


# Job log paths


def _records(log_path: Path) -> list[dict]:
    """Every record in a machine-mode rtl_buddy log, with ``log_event`` fields flattened beside ``event``."""
    return [
        json.loads(line) for line in log_path.read_text().splitlines() if line.strip()
    ]


def _events(log_path: Path) -> list[str]:
    """Event names in a machine-mode rtl_buddy log."""
    return [record.get("event") for record in _records(log_path)]


def test_test_job_logs_beside_its_envelope_and_never_the_suite_log(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A job logs beside its envelope and never opens the head's ``<suite>/rtl_buddy.log``.

    ``attach_file_log`` truncates on a process's first open of a path, so the head's sentinel content must come back byte-identical.
    """
    stub_runner.canned = TestPassResults(name="basic/results")
    suite_log = minimal_project / "rtl_buddy.log"
    suite_log.write_bytes(b"head-only record\n")
    before = suite_log.read_bytes()

    result_json = (
        minimal_project / "artefacts" / "basic" / "dispatch" / "result-0001.json"
    )
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_test-job",
            "basic",
            "--result-json",
            str(result_json),
            "--run-id",
            "1",
        ],
    )
    assert result.exit_code == 0, result.output

    job_log = job_log_path(result_json)
    assert job_log == result_json.parent / "rtl_buddy-0001.log"
    assert "command.test_job" in _events(job_log)
    assert suite_log.read_bytes() == before, (
        "the job rewrote the head's suite log — this is the #437 bug"
    )


def test_build_job_logs_beside_its_envelope_and_never_the_suite_log(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    suite_log = minimal_project / "rtl_buddy.log"
    suite_log.write_bytes(b"head-only record\n")
    before = suite_log.read_bytes()

    result_json = minimal_project / "artefacts" / ".dispatch" / "build-result-4711.json"
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "--result-json",
            str(result_json),
        ],
    )
    assert result.exit_code == 0, result.output

    job_log = job_log_path(result_json)
    assert job_log == result_json.parent / "build-rtl_buddy-4711.log"
    assert "command.build_job" in _events(job_log)
    assert suite_log.read_bytes() == before


def test_build_job_without_result_json_falls_back_to_the_suite_log(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """Run by hand there is no envelope or head, so the build job logs to the suite log."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="compiled")
    suite_log = minimal_project / "rtl_buddy.log"
    assert not suite_log.exists()

    runner, rb = _runner()
    result = runner.invoke(rb.app, ["--machine", "_build-job", "-c", "tests.yaml"])
    assert result.exit_code == 0, result.output
    assert "command.build_job" in _events(suite_log)


# --rebuild


def test_rebuild_reaches_the_build_jobs_test_runner(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``--rebuild`` reaches the build job's TestRunner."""
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "--rebuild"]
    )
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["rebuild"] is True


def test_rebuild_reaches_a_sim_jobs_test_runner(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.runner.test_results import TestPassResults

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["_test-job", "basic", "--result-json", "res.json", "--rebuild"]
    )
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["rebuild"] is True


def test_rebuild_defaults_off_on_both_jobs(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``--rebuild`` defaults off on both jobs."""
    from rtl_buddy.runner.test_results import EarlyStopResults, TestPassResults

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    assert (
        runner.invoke(
            rb.app, ["_test-job", "basic", "--result-json", "res.json"]
        ).exit_code
        == 0
    )
    assert stub_runner.last_init["rebuild"] is False

    stub_runner.canned = EarlyStopResults(name="b/results", desc="Stopped at compile")
    runner, rb = _runner()
    assert (
        runner.invoke(rb.app, ["--machine", "_build-job", "-c", "tests.yaml"]).exit_code
        == 0
    )
    assert stub_runner.last_init["rebuild"] is False


def test_rebuild_reaches_the_test_runner_of_an_undispatched_rb_test(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """``--rebuild`` reaches the TestRunner of an undispatched ``rb test``."""
    from rtl_buddy.runner.test_results import TestPassResults

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["test", "basic", "-c", "tests.yaml", "--rebuild"])
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["rebuild"] is True


def test_a_plusarg_override_reaches_a_sim_jobs_test_runner(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A ``--plusarg`` override forwarded in the job's argv reaches the sim job's TestRunner."""
    from rtl_buddy.runner.test_results import TestPassResults

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--plusarg",
            "mutate=1",
            "--plusarg",
            "trace",
        ],
    )
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["test_cfg"].get_plusargs() == {
        "mutate": "1",
        "trace": None,
    }
    # The job is the only writer of a dispatched run's envelope, so it records the overrides.
    envelope = load_result_json(minimal_project / "res.json")
    assert envelope["result"].results["plusarg_overrides"] == {
        "mutate": "1",
        "trace": None,
    }


def test_a_plan_merged_plusarg_survives_the_jobs_own_merge(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A plusarg merged into the plan and also forwarded applies to the same run."""
    from rtl_buddy.dispatch.plan import write_plan
    from rtl_buddy.runner.test_results import TestPassResults

    suite_cfg = SuiteConfig(path="tests.yaml")
    merged = [
        cfg.with_plusarg_overrides({"mutate": "1"}) for cfg in suite_cfg.get_tests()
    ]
    plan = write_plan(minimal_project / "plan.json", "tests.yaml", merged, "tok")

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--plan",
            str(plan),
            "--plusarg",
            "mutate=1",
        ],
    )
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["test_cfg"].get_plusargs() == {"mutate": "1"}


def test_a_plusarg_override_does_not_disturb_a_planned_seed(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    """A plusarg override keeps the plan's resolved seed."""
    from rtl_buddy.dispatch.plan import write_plan
    from rtl_buddy.runner.test_results import TestPassResults

    suite_cfg = SuiteConfig(path="tests.yaml")
    cfg = suite_cfg.get_tests("basic")[0]
    cfg.sim_rand_seed_plusarg = "stimulus_seed"
    resolution = cfg.resolve_runtime_seed(
        master_seed=20260918, suite_identity="tests.yaml", run_id=None
    )
    plan = write_plan(
        minimal_project / "plan.json",
        "tests.yaml",
        [cfg.with_plusarg_overrides({"mutate": "1"})],
        "tok",
        master_seed=20260918,
    )

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "_test-job",
            "basic",
            "--result-json",
            "res.json",
            "--plan",
            str(plan),
            "--seed-mode",
            "master",
            "--master-seed",
            "20260918",
            "--resolved-seed",
            str(resolution.seed),
            "--plusarg",
            "mutate=1",
        ],
    )
    assert result.exit_code == 0, result.output
    run_cfg = stub_runner.last_init["test_cfg"]
    assert run_cfg.get_resolved_seed() == resolution.seed
    assert run_cfg.get_plusarg("stimulus_seed") == resolution.seed
    assert run_cfg.get_plusarg("mutate") == "1"


def test_a_sim_job_without_the_flag_keeps_the_configured_plusargs(
    minimal_project: Path, stub_runner: type[_StubTestRunner]
):
    from rtl_buddy.runner.test_results import TestPassResults

    stub_runner.canned = TestPassResults(name="basic/results")
    runner, rb = _runner()
    result = runner.invoke(rb.app, ["_test-job", "basic", "--result-json", "res.json"])
    assert result.exit_code == 0, result.output
    assert stub_runner.last_init["test_cfg"].get_plusargs() is None
    envelope = load_result_json(minimal_project / "res.json")
    assert "plusarg_overrides" not in envelope["result"].results


# Per-key release from the build job


def _two_key_build_job(
    stub_runner: type[_StubTestRunner], *, failing: str | None = "extra"
):
    """Arrange the fixture suite as two compile keys, one of which fails.

    ``basic`` is the fast key and ``extra`` the slow one.
    """
    from rtl_buddy.runner.test_results import EarlyStopResults

    stub_runner.group_of = lambda name: f"obj_dir_{name}"
    stub_runner.compile_hook = lambda name: (
        CompileFailResults(name=f"{name}/results")
        if name == failing
        else EarlyStopResults(name=f"{name}/results", desc="Stopped at compile")
    )


def _fake_release(monkeypatch: pytest.MonkeyPatch, *, refuses=None, systemic=None):
    """Record ``release_dependency`` calls instead of shelling out.

    ``refuses`` maps a job id to the error Slurm gave for it. ``systemic`` maps a job id to an error that ends the whole batch there, leaving the rest unattempted.
    """
    calls = []
    refuses, systemic = refuses or {}, systemic or {}

    def release(job_ids, *, cluster=None, cwd=None, budget_s=None):
        job_ids = list(job_ids)
        calls.append(
            {
                "job_ids": job_ids,
                "cluster": cluster,
                "cwd": cwd,
                "budget_s": budget_s,
            }
        )
        released, failures = [], []
        for position, job_id in enumerate(job_ids):
            if job_id in systemic:
                failures.append((job_id, systemic[job_id]))
                return slurm_module.ReleaseOutcome(
                    released, failures, job_ids[position + 1 :], systemic[job_id]
                )
            if job_id in refuses:
                failures.append((job_id, refuses[job_id]))
            else:
                released.append(job_id)
        return slurm_module.ReleaseOutcome(released, failures, [], None)

    monkeypatch.setattr(rtl_buddy_module, "release_dependency", release)
    monkeypatch.setattr(
        rtl_buddy_module.shutil, "which", lambda name: f"/usr/bin/{name}"
    )
    return calls


def _gates(path: Path, entries) -> Path:
    from rtl_buddy.dispatch.gates import write_gates

    return write_gates(
        path,
        run_token=None,
        entries=[entry if len(entry) == 4 else (*entry, "hpc") for entry in entries],
    )


def test_build_job_releases_a_key_that_built_and_not_one_that_failed(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """The build job releases a key that built and not one that failed.

    ``extra``'s jobs keep their ``afterok``, then run after this job, read the build envelope and decline the recompile.
    """
    _two_key_build_job(stub_runner)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert _build_payload(result.output)["built"] == ["basic"]

    assert [call["job_ids"] for call in calls] == [["1000_1"]]
    # Issued against the cluster the head recorded, from the suite dir.
    assert calls[0]["cluster"] == "hpc"
    assert calls[0]["cwd"] == str(minimal_project)

    released = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "dispatch.key_released"
    ]
    assert len(released) == 1, released
    assert released[0]["tests"] == ["basic"]
    assert released[0]["job_ids"] == ["1000_1"]
    assert released[0]["group"] == "obj_dir_basic"


def test_build_job_releases_every_run_of_a_released_config(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """Every run of a released config is released: one plan index, N fanned-out runs, N job ids."""
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (0, "basic", "1000_2"), (1, "extra", "1000_3")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert [call["job_ids"] for call in calls] == [["1000_1", "1000_2"], ["1000_3"]]


def test_build_job_waits_for_a_gates_manifest_the_head_has_not_written_yet(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """The build job is submitted before the sims it releases, so it waits for the gates manifest."""
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    gates_path = minimal_project / "gates-1.json"
    monkeypatch.setattr(gates_module, "GATES_WAIT_S", 10.0)
    monkeypatch.setattr(gates_module, "GATES_POLL_S", 0.02)

    def _write_later():
        time.sleep(0.15)
        _gates(gates_path, [(0, "basic", "1000_1"), (1, "extra", "1000_2")])

    writer = threading.Thread(target=_write_later)
    writer.start()
    try:
        runner, rb = _runner()
        result = runner.invoke(
            rb.app,
            [
                "--machine",
                "_build-job",
                "-c",
                "tests.yaml",
                "-l",
                "5",
                "--gates",
                str(gates_path),
            ],
        )
    finally:
        writer.join()
    assert result.exit_code == 0, result.output
    assert [call["job_ids"] for call in calls] == [["1000_1"], ["1000_2"]]


def test_build_job_builds_on_when_the_gates_manifest_never_arrives(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A gates manifest that never arrives costs the run its early start only; the job still exits 0."""
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    monkeypatch.setattr(gates_module, "GATES_WAIT_S", 0.05)
    monkeypatch.setattr(gates_module, "GATES_POLL_S", 0.01)

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(minimal_project / "never.json"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}
    assert calls == []

    events = _events(minimal_project / "rtl_buddy.log")
    # Said once for the whole job, not once per compile key.
    assert events.count("dispatch.gates_unavailable") == 1
    assert "dispatch.key_released" not in events


def test_build_job_says_so_once_when_scontrol_is_missing(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A missing ``scontrol`` is reported once, and every sim job stays gated on the build job."""
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    monkeypatch.setattr(rtl_buddy_module.shutil, "which", lambda name: None)
    gates = _gates(minimal_project / "gates-1.json", [(0, "basic", "1000_1")])

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert calls == []

    events = _events(minimal_project / "rtl_buddy.log")
    assert events.count("dispatch.release_unavailable") == 1
    assert "dispatch.key_released" not in events


def test_build_job_reports_a_refused_release_without_failing(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A job id Slurm refuses to clear is a slower start, not a failure."""
    _two_key_build_job(stub_runner, failing=None)
    _fake_release(monkeypatch, refuses={"1000_1": "slurm_update: Invalid job id"})
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}

    records = _records(minimal_project / "rtl_buddy.log")
    failed = [r for r in records if r.get("event") == "dispatch.release_failed"]
    assert [r["job_id"] for r in failed] == ["1000_1"]
    assert "Invalid job id" in failed[0]["error"]
    # Every id of that key was refused, so nothing is claimed released for it; the other key is unaffected.
    released = [r for r in records if r.get("event") == "dispatch.key_released"]
    assert [r["job_ids"] for r in released] == [["1000_2"]]


def test_build_job_without_gates_never_touches_scontrol(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """Without ``--gates`` nothing is polled, released or logged."""
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)

    runner, rb = _runner()
    result = runner.invoke(
        rb.app, ["--machine", "_build-job", "-c", "tests.yaml", "-l", "5"]
    )
    assert result.exit_code == 0, result.output
    assert calls == []
    events = _events(minimal_project / "rtl_buddy.log")
    assert not [event for event in events if str(event).startswith("dispatch.")]


def test_build_job_releases_each_cluster_in_its_own_batch(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """``--clusters=a,b`` can place one key's jobs on two controllers, and a job id only means something to its own.

    Release issues one `scontrol -M <cluster>` per cluster.
    """
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [
            (0, "basic", "1000_1", "east"),
            (0, "basic", "2000_1", "west"),
            (1, "extra", "1000_2", "east"),
        ],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert [(call["cluster"], call["job_ids"]) for call in calls] == [
        ("east", ["1000_1"]),
        ("west", ["2000_1"]),
        ("east", ["1000_2"]),
    ]
    released = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "dispatch.key_released"
    ]
    # Both clusters' ids are reported as one key's release.
    assert released[0]["job_ids"] == ["1000_1", "2000_1"]


def test_a_systemic_release_failure_is_paid_once_for_the_whole_build_job(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A systemic release failure is paid once for the whole build job.

    A wedged controller is a property of the node, so later compile keys do not retry.
    """
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(
        monkeypatch, systemic={"1000_1": "Command 'scontrol' timed out after 30s"}
    )
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (0, "basic", "1000_9"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}
    # One attempt, for the first key; the second key does not try again.
    assert [call["job_ids"] for call in calls] == [["1000_1", "1000_9"]]

    records = _records(minimal_project / "rtl_buddy.log")
    failed = [r for r in records if r.get("event") == "dispatch.release_failed"]
    assert [r["job_id"] for r in failed] == ["1000_1"]
    # The give-up cost the ids behind it in this batch plus the other key's, all of which keep their afterok gate.
    assert failed[0]["skipped"] == 1
    assert "timed out" in failed[0]["error"]
    assert [r for r in records if r.get("event") == "dispatch.key_released"] == []


def test_the_release_events_have_dedicated_human_messages():
    """Every release event logged at WARNING or printed on the console has a dedicated human message, not the `dispatch key_released` fallback."""
    from rtl_buddy.logging_utils import _human_message

    released = _human_message(
        "dispatch.key_released",
        {
            "group": "obj_dir_ab",
            "tests": ["basic", "extra"],
            "job_ids": ["1000_1", "1000_2"],
        },
    )
    assert "obj_dir_ab" in released
    assert "basic" in released and "extra" in released
    assert "1000_1" in released and "1000_2" in released
    assert "dispatch key_released" not in released

    unavailable = _human_message(
        "dispatch.gates_unavailable",
        {"path": "/w/.dispatch/gates-7.json", "reason": "not written yet"},
    )
    assert "gates-7.json" in unavailable and "not written yet" in unavailable
    assert "dispatch gates_unavailable" not in unavailable

    write_failed = _human_message(
        "dispatch.gates_write_failed",
        {
            "suite_dir": "/w/verif/blk",
            "path": "/w/.dispatch/gates-7.json",
            "error": "[Errno 30] Read-only file system",
        },
    )
    assert "Read-only file system" in write_failed and "/w/verif/blk" in write_failed
    assert "dispatch gates_write_failed" not in write_failed

    no_scontrol = _human_message(
        "dispatch.release_unavailable",
        {"reason": "no `scontrol` on PATH; simulation jobs stay gated"},
    )
    assert "scontrol" in no_scontrol
    # The half a submit-host tool-check cannot answer.
    assert "compute node" in no_scontrol
    assert "dispatch release_unavailable" not in no_scontrol

    refused = _human_message(
        "dispatch.release_failed",
        {"group": "obj_dir_ab", "job_id": "1000_1", "error": "Invalid job id"},
    )
    assert "1000_1" in refused and "Invalid job id" in refused
    assert "not attempted" not in refused
    assert "dispatch release_failed" not in refused

    gave_up = _human_message(
        "dispatch.release_failed",
        {"group": "obj_dir_ab", "job_id": "1000_1", "error": "timed out", "skipped": 7},
    )
    assert "7 further job" in gave_up
    assert "afterok" in gave_up


def test_a_release_that_ran_out_of_budget_is_reported_against_the_key(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A release that ran out of budget is reported against the key.

    The budget can expire between calls, so no single id failed.
    """
    _two_key_build_job(stub_runner, failing=None)
    calls = []

    def release(job_ids, *, cluster=None, cwd=None, budget_s=None):
        calls.append(list(job_ids))
        return slurm_module.ReleaseOutcome([], [], list(job_ids), "budget exhausted")

    monkeypatch.setattr(rtl_buddy_module, "release_dependency", release)
    monkeypatch.setattr(
        rtl_buddy_module.shutil, "which", lambda name: f"/usr/bin/{name}"
    )
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert calls == [["1000_1"]]  # the second key does not try again

    records = _records(minimal_project / "rtl_buddy.log")
    failed = [r for r in records if r.get("event") == "dispatch.release_failed"]
    assert len(failed) == 1, failed
    # `skipped` counts this key's own unattempted ids; the message says later keys will not try either.
    assert failed[0]["skipped"] == 1 and "job_id" not in failed[0]
    assert failed[0]["group"] == "obj_dir_basic"


def test_the_build_verdict_is_on_disk_before_the_key_is_released(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """The build verdict is on disk before the key is released.

    A released simulation whose stamp fails to validate reads the build envelope; a missing envelope is `inconclusive`, which recompiles under the simulation reservation. The envelope must name the key before its dependency is cleared.
    """
    _two_key_build_job(stub_runner, failing=None)
    envelope_path = minimal_project / "build-result-1.json"
    seen = []

    def release(job_ids, *, cluster=None, cwd=None, budget_s=None):
        # What a released sim would read, at the moment of release.
        seen.append(load_build_result_json(envelope_path))
        return slurm_module.ReleaseOutcome(list(job_ids), [], [], None)

    monkeypatch.setattr(rtl_buddy_module, "release_dependency", release)
    monkeypatch.setattr(
        rtl_buddy_module.shutil, "which", lambda name: f"/usr/bin/{name}"
    )
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--result-json",
            str(envelope_path),
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output

    # The first key's release has only its own verdict.
    assert seen[0] is not None, "no envelope existed when the first key released"
    assert seen[0]["built"] == ["basic"]
    assert seen[0]["partial"] is True
    assert [entry["test"] for entry in seen[0]["builds"]] == ["basic"]
    # The second key's release sees both, still marked partial.
    assert seen[1]["built"] == ["basic", "extra"]
    assert seen[1]["partial"] is True

    # The envelope the head finally reads is complete.
    final = load_build_result_json(envelope_path)
    assert final["partial"] is False
    assert final["built"] == ["basic", "extra"]
    # One record per config, each built once; partial writes must not duplicate what the tail writes.
    assert [entry["test"] for entry in final["builds"]] == ["basic", "extra"]


def test_a_failed_key_is_named_in_the_partial_envelope_too(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A failed key is named in the partial envelope too.

    It is not released, but its failure detail is what a later sibling on the same key and the head's summary row read.
    """
    _two_key_build_job(stub_runner, failing="extra")
    envelope_path = minimal_project / "build-result-1.json"
    _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--result-json",
            str(envelope_path),
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    final = load_build_result_json(envelope_path)
    assert final["built"] == ["basic"] and final["failed"] == ["extra"]
    assert final["partial"] is False


def test_a_build_job_without_result_json_still_releases(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A build job without ``--result-json`` still releases.

    There is nowhere to persist a verdict, and a sim job that cannot read one behaves as it does without release.
    """
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    gates = _gates(minimal_project / "gates-1.json", [(0, "basic", "1000_1")])

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    assert [call["job_ids"] for call in calls] == [["1000_1"]]


def test_one_release_budget_covers_a_key_that_spans_clusters(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """One release budget covers a key that spans clusters.

    The budget bounds the release cost to the build job, so it belongs to the key, not to each cluster batch.
    """
    _two_key_build_job(stub_runner, failing=None)
    calls = []
    # A clock that moves only when a release is made, immune to incidental `time.monotonic()` calls. 40 s per batch: two fit in the key's 60 s and the third finds it spent.
    now = [0.0]
    monkeypatch.setattr(rtl_buddy_module.time, "monotonic", lambda: now[0])

    def release(job_ids, *, cluster=None, cwd=None, budget_s=None):
        calls.append({"cluster": cluster, "budget_s": budget_s})
        now[0] += 40.0
        return slurm_module.ReleaseOutcome(list(job_ids), [], [], None)

    monkeypatch.setattr(rtl_buddy_module, "release_dependency", release)
    monkeypatch.setattr(
        rtl_buddy_module.shutil, "which", lambda name: f"/usr/bin/{name}"
    )
    gates = _gates(
        minimal_project / "gates-1.json",
        [
            (0, "basic", "1_1", "east"),
            (0, "basic", "2_1", "west"),
            (0, "basic", "3_1", "north"),
        ],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            "1",
            "--gates",
            str(gates),
        ],
    )
    assert result.exit_code == 0, result.output
    # Each batch gets what is left of the key's budget; the third is never attempted.
    assert [(call["cluster"], call["budget_s"]) for call in calls] == [
        ("east", pytest.approx(60.0)),
        ("west", pytest.approx(20.0)),
    ]
    failed = [
        record
        for record in _records(minimal_project / "rtl_buddy.log")
        if record.get("event") == "dispatch.release_failed"
    ]
    assert len(failed) == 1 and failed[0]["skipped"] == 1
    assert "budget" in failed[0]["error"]


def test_a_key_whose_verdict_did_not_reach_disk_is_not_released(
    minimal_project: Path,
    stub_runner: type[_StubTestRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A key whose verdict did not reach disk is not released.

    A released job that cannot read the build record may recompile under the simulation reservation. The key keeps its gate and the next key, whose write lands, still releases.
    """
    _two_key_build_job(stub_runner, failing=None)
    calls = _fake_release(monkeypatch)
    envelope_path = minimal_project / "build-result-1.json"
    writes = []
    real_write = rtl_buddy_module.write_build_result_json

    def _write(path, *, built, failed, builds=None, partial=False):
        writes.append(list(built))
        if partial and len(writes) == 1:
            # The first key's record is the one that cannot be written.
            raise OSError("[Errno 30] Read-only file system")
        return real_write(
            path, built=built, failed=failed, builds=builds, partial=partial
        )

    monkeypatch.setattr(rtl_buddy_module, "write_build_result_json", _write)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            "1",
            "--result-json",
            str(envelope_path),
            "--gates",
            str(gates),
        ],
    )
    # Still exit 0: a lost early start must not cancel the fan-out.
    assert result.exit_code == 0, result.output
    assert set(_build_payload(result.output)["built"]) == {"basic", "extra"}

    # The failed key was not released; the next one, whose record landed, was.
    assert [call["job_ids"] for call in calls] == [["1000_2"]]

    # With --result-json the job logs beside its envelope, not into the head's suite log.
    records = _records(job_log_path(envelope_path))
    skipped = [r for r in records if r.get("event") == "dispatch.release_skipped"]
    assert len(skipped) == 1, skipped
    assert skipped[0]["tests"] == ["basic"]
    assert "Read-only file system" in skipped[0]["error"]
    assert [
        r["tests"] for r in records if r.get("event") == "dispatch.key_released"
    ] == [["extra"]]


def test_the_release_skipped_event_has_a_dedicated_human_message():
    from rtl_buddy.logging_utils import _human_message

    message = _human_message(
        "dispatch.release_skipped",
        {
            "group": "obj_dir_ab",
            "tests": ["basic", "extra"],
            "error": "[Errno 28] No space left on device",
        },
    )
    assert "obj_dir_ab" in message and "No space left" in message
    assert "2 simulation job(s)" in message
    # The jobs were not released: they keep the gate and start when the build job ends.
    assert "NOT released" in message
    assert "start when it ends" in message
    assert "would recompile" not in message
    assert "dispatch release_skipped" not in message


# The verilate job's share of a split compile: early release, idle build job, no
# second PRE


def _fake_shrink(monkeypatch: pytest.MonkeyPatch, *, error=None):
    """Record ``shrink_pending_job`` calls instead of shelling out."""
    calls = []

    def shrink(job_id, **kwargs):
        calls.append({"job_id": job_id, **kwargs})
        return (["cpus", "mem"], None) if error is None else ([], error)

    monkeypatch.setattr(rtl_buddy_module, "shrink_pending_job", shrink)
    return calls


def _gates_with_build_job(path: Path, entries) -> Path:
    from rtl_buddy.dispatch.gates import write_gates

    return write_gates(
        path,
        run_token=None,
        entries=[(*entry, "hpc") for entry in entries],
        build_job=("2000", "hpc", 16, "64G"),
    )


def _verilate_job(rb_args, gates: Path) -> list[str]:
    return [
        "--machine",
        "_build-job",
        "-c",
        "tests.yaml",
        "-l",
        "5",
        "--phase",
        "verilate",
        "--result-json",
        "verilate-result-1.json",
        "--gates",
        str(gates),
        *rb_args,
    ]


@pytest.mark.parametrize("parallel", ["1", "2"])
def test_a_verilate_job_releases_every_reused_key_and_shrinks_the_build_job(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
    parallel: str,
):
    """A warm suite's sims start from the verilate job, and the build job goes idle.

    Every key validated its stamp in the verilate phase, so each key's sims are released there, and the build job, which has nothing left to compile, is lowered to an idle reservation. Every config still ran PRE in this job.
    """
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    stamped_runner.compile_record_of = lambda _name: {
        "duration_sec": 0.0,
        "builder": "stub-builder",
        "reused": True,
    }
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)
    calls = _fake_release(monkeypatch)
    shrinks = _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job(["--parallel", parallel], gates))
    assert result.exit_code == 0, result.output

    assert sorted(pre) == ["basic", "extra"]
    assert sorted(job for call in calls for job in call["job_ids"]) == [
        "1000_1",
        "1000_2",
    ]
    records = _records(job_log_path(minimal_project / "verilate-result-1.json"))
    released = [r for r in records if r.get("event") == "dispatch.key_released"]
    assert {r["phase"] for r in released} == {"verilate"}
    assert len(shrinks) == 1, shrinks
    assert shrinks[0]["job_id"] == "2000"
    assert shrinks[0]["cluster"] == "hpc"
    assert (shrinks[0]["current_cpus"], shrinks[0]["current_mem"]) == (16, "64G")
    assert shrinks[0]["cpus"] == slurm_module.IDLE_BUILD_JOB_CPUS
    assert [r for r in records if r.get("event") == "dispatch.build_job_shrunk"]

    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    assert not envelope["partial"]
    assert {entry["fingerprint_sha"] for entry in envelope["builds"]} == {"sha"}
    # The build half re-releases only what is not marked.
    assert {entry["released"] for entry in envelope["builds"]} == {True}


def test_a_verilate_job_releases_a_reused_key_while_another_still_builds(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """Mixed warm and cold keys: the reused key is released, the verilated one waits.

    ``extra`` was only verilated (no stamp), so its sims wait for the build job, and that job keeps its reservation.
    """
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="done")
    stamped_runner.build_stamp_of = lambda name: (
        {"build_dir": "/b", "fingerprint_sha": "sha", "simv": None}
        if name == "basic"
        else None
    )
    calls = _fake_release(monkeypatch)
    shrinks = _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job([], gates))
    assert result.exit_code == 0, result.output

    assert [call["job_ids"] for call in calls] == [["1000_1"]]
    assert shrinks == []
    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    assert {e["test"]: e.get("released") for e in envelope["builds"]} == {
        "basic": True,
        "extra": None,
    }
    records = _records(job_log_path(minimal_project / "verilate-result-1.json"))
    # The verilate half writes no stamp by design, so no warning for `extra`.
    assert "build_job.group_leader_unstamped" not in {r.get("event") for r in records}


def test_a_verilate_job_whose_shrink_is_refused_warns_and_exits_0(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    _fake_release(monkeypatch)
    _fake_shrink(monkeypatch, error="Access/permission denied")
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job([], gates))
    assert result.exit_code == 0, result.output
    records = _records(job_log_path(minimal_project / "verilate-result-1.json"))
    (failed,) = [
        r for r in records if r.get("event") == "dispatch.build_job_shrink_failed"
    ]
    assert failed["job_id"] == "2000"
    assert "permission denied" in failed["error"]


def test_a_verilate_job_leaves_a_release_it_could_not_make_unmarked(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    _fake_release(monkeypatch, refuses={"1000_2": "Invalid job id specified"})
    _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job([], gates))
    assert result.exit_code == 0, result.output
    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    assert {e["test"]: e.get("released") for e in envelope["builds"]} == {
        "basic": True,
        "extra": None,
    }


def test_a_verilate_job_writes_the_released_mark_before_it_releases(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """rtl-buddy/rtl_buddy#1125: a crash after `scontrol` must not hide the release.

    The envelope on disk already carries the mark when the release runs, so the build half holds the key whichever side of the call the verilate job dies on.
    """
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    _fake_release(monkeypatch)
    _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )
    result_path = minimal_project / "verilate-result-1.json"
    seen = {}

    def release(job_ids, *, cluster=None, cwd=None, budget_s=None):
        envelope = load_build_result_json(result_path)
        marks = {e["test"]: e.get("released") for e in envelope["builds"]}
        for job_id in job_ids:
            seen[job_id] = (envelope["partial"], marks)
        return slurm_module.ReleaseOutcome(list(job_ids), [], [], None)

    monkeypatch.setattr(rtl_buddy_module, "release_dependency", release)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job([], gates))
    assert result.exit_code == 0, result.output
    assert set(seen) == {"1000_1", "1000_2"}
    assert seen["1000_1"][0] is True and seen["1000_1"][1]["basic"] is True
    assert seen["1000_2"][0] is True and seen["1000_2"][1]["extra"] is True


def test_a_verilate_job_that_cannot_write_the_mark_does_not_release(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A mark that cannot reach disk would make the release an unmarked one."""
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    calls = _fake_release(monkeypatch)
    _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1")],
    )
    real_write = rtl_buddy_module.write_build_result_json

    def write(path, *, builds, **kwargs):
        if any(entry.get("released") for entry in builds):
            raise OSError("disk full")
        return real_write(path, builds=builds, **kwargs)

    monkeypatch.setattr(rtl_buddy_module, "write_build_result_json", write)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job([], gates))
    assert result.exit_code == 0, result.output
    assert calls == []
    records = _records(job_log_path(minimal_project / "verilate-result-1.json"))
    (skipped,) = [r for r in records if r.get("event") == "dispatch.release_skipped"]
    assert "disk full" in skipped["error"]
    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    assert all("released" not in e for e in envelope["builds"])


def test_a_verilate_job_whose_records_did_not_reach_disk_keeps_the_build_job(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """With only a bare envelope on disk the build job cannot copy the records, so it
    keeps the reservation it needs to compile."""
    from rtl_buddy.runner.result_io import write_build_result_json

    def flaky_write(path, *, built, failed, builds=None, partial=False):
        if builds is not None and not partial:
            raise TypeError("not JSON serializable")
        return write_build_result_json(
            path, built=built, failed=failed, builds=builds, partial=partial
        )

    monkeypatch.setattr(rtl_buddy_module, "write_build_result_json", flaky_write)
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    _fake_release(monkeypatch)
    shrinks = _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job([], gates))
    assert result.exit_code == 0, result.output
    assert shrinks == []
    events = _events(job_log_path(minimal_project / "verilate-result-1.json"))
    assert "build_job.build_records_failed" in events


@pytest.mark.parametrize("parallel", ["1", "2"])
def test_a_verilate_job_puts_each_release_on_disk_before_its_final_write(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
    parallel: str,
):
    """A job that dies after releasing a key leaves a partial envelope that says so,
    which is what keeps that key's gate open at collection.

    The released key is the last one, so no later group's write carries the mark.
    """
    from rtl_buddy.runner.result_io import write_build_result_json

    def no_final_write(path, *, built, failed, builds=None, partial=False):
        if not partial:
            raise OSError("node lost")
        return write_build_result_json(
            path, built=built, failed=failed, builds=builds, partial=partial
        )

    monkeypatch.setattr(rtl_buddy_module, "write_build_result_json", no_final_write)
    stamped_runner.group_of = lambda name: f"obj_dir_{name}"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    stamped_runner.build_stamp_of = lambda name: (
        {"build_dir": "/b", "fingerprint_sha": "sha", "simv": None}
        if name == "extra"
        else None
    )
    _fake_release(monkeypatch)
    _fake_shrink(monkeypatch)
    gates = _gates_with_build_job(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _verilate_job(["--parallel", parallel], gates))
    assert result.exit_code == 0, result.output
    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    assert envelope["partial"]
    assert {e["test"]: e.get("released") for e in envelope["builds"]} == {
        "basic": None,
        "extra": True,
    }


def _stamp(project: Path, name: str) -> tuple[str, str]:
    """Write a stamp for ``name``; return its suite-relative dir and its digest."""
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME, stamp_fingerprint_sha

    stamp_dir = project / f"obj_dir_{name}"
    stamp_dir.mkdir(exist_ok=True)
    simv = stamp_dir / "simv"
    simv.write_text("binary")
    stat = simv.stat()
    (stamp_dir / SHARED_BUILD_STAMP_NAME).write_text(
        json.dumps(
            {
                "sources": [name],
                "simv": [str(simv), stat.st_size, stat.st_mtime_ns],
                "deps": None,
            }
        )
    )
    return stamp_dir.name, stamp_fingerprint_sha(stamp_dir)


def _settled_record(project: Path, name: str, **fields) -> dict:
    stamp_dir, sha = _stamp(project, name)
    return {
        "test": name,
        "builder": "stub-builder",
        "duration_sec": 30.0,
        "reused": name == "basic",
        "group": stamp_dir,
        "stamp_dir": stamp_dir,
        "fingerprint_sha": sha,
        "inputs_sha": sha,
        **fields,
    }


def _verilate_envelope(project: Path, builds) -> Path:
    from rtl_buddy.runner.result_io import write_build_result_json

    return write_build_result_json(
        project / "verilate-result-1.json",
        built=[entry["test"] for entry in builds if entry.pop("ok", True)],
        failed=[],
        builds=builds,
    )


def _build_half(*extra) -> list[str]:
    return [
        "--machine",
        "_build-job",
        "-c",
        "tests.yaml",
        "-l",
        "5",
        "--phase",
        "build",
        "--result-json",
        "build-result-1.json",
        "--verilate-result-json",
        "verilate-result-1.json",
        *extra,
    ]


@pytest.mark.parametrize("parallel", ["1", "2"])
def test_the_build_half_runs_no_pre_for_a_key_the_verilate_job_built(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    parallel: str,
):
    """A config the verilate job left built and stamped is copied, not prepared."""
    builds = [
        _settled_record(minimal_project, name, released=True)
        for name in ("basic", "extra")
    ]
    shas = {entry["test"]: entry["fingerprint_sha"] for entry in builds}
    _verilate_envelope(minimal_project, builds)
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half("--parallel", parallel))
    assert result.exit_code == 0, result.output

    assert pre == []
    assert stamped_runner.inits == []
    assert _build_payload(result.output)["built"] == ["basic", "extra"]
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    assert {e["test"]: e["fingerprint_sha"] for e in envelope["builds"]} == shas
    assert all("released" not in e for e in envelope["builds"])
    # Recorded as a reuse: the build job's own work is what right-sizing reads.
    assert {(e["reused"], e["duration_sec"]) for e in envelope["builds"]} == {
        (True, 0.0)
    }
    (done,) = [
        r
        for r in _records(job_log_path(minimal_project / "build-result-1.json"))
        if r.get("event") == "build_job.done"
    ]
    assert (done["settled"], done["followed"]) == (2, 0)


def _three_configs_on_one_verilated_key(project: Path, *, gamma_sha="sha"):
    _add_third_test(project)
    _verilate_envelope(
        project,
        [
            {
                "test": name,
                "builder": "stub-builder",
                "duration_sec": 5.0,
                "reused": name != "basic",
                "group": "obj_dir_one",
                "inputs_sha": gamma_sha if name == "gamma" else "sha",
            }
            for name in ("basic", "extra", "gamma")
        ],
    )


@pytest.mark.parametrize("parallel", ["1", "2"])
def test_the_build_half_runs_pre_once_per_verilated_key(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
    parallel: str,
):
    """One config per key runs PRE and the make; the others take its build with no PRE, and are released with it."""
    _three_configs_on_one_verilated_key(minimal_project)
    stamped_runner.group_of = lambda _name: "obj_dir_one"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="built")
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2"), (2, "gamma", "1000_3")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app, _build_half("--parallel", parallel, "--gates", str(gates))
    )
    assert result.exit_code == 0, result.output

    assert pre == ["basic"]
    assert stamped_runner.adopt_calls == []
    assert _build_payload(result.output)["built"] == ["basic", "extra", "gamma"]
    assert sorted(job for call in calls for job in call["job_ids"]) == [
        "1000_1",
        "1000_2",
        "1000_3",
    ]
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    by_test = {entry["test"]: entry for entry in envelope["builds"]}
    assert by_test["basic"]["reused"] is False
    for name in ("extra", "gamma"):
        assert by_test[name]["reused"] is True
        assert by_test[name]["duration_sec"] == 0.0
        assert by_test[name]["fingerprint_sha"] == "sha"
        assert by_test[name]["group"] == by_test["basic"]["group"]


def test_a_follower_whose_inputs_moved_runs_pre_and_compiles(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A follower whose recorded inputs differ from the leader's build goes the full way.

    It runs PRE here and meets the leader's build through adoption, which is where drift between same-key configs is reported.
    """
    _three_configs_on_one_verilated_key(minimal_project, gamma_sha="other")
    stamped_runner.group_of = lambda _name: "obj_dir_one"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="built")
    stamped_runner.adopt_of = lambda name: ("drift", "inc/defs.svh")
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half())
    assert result.exit_code == 0, result.output

    assert pre == ["basic", "gamma"]
    assert stamped_runner.adopt_calls == ["gamma"]
    payload = _build_payload(result.output)
    assert payload["built"] == ["basic", "extra"]
    assert payload["failed"] == ["gamma"]
    drift = [
        r
        for r in _records(job_log_path(minimal_project / "build-result-1.json"))
        if r.get("event") == "build_job.group_input_drift"
    ]
    assert [r["test"] for r in drift] == ["gamma"]


def test_followers_of_a_failed_leader_run_pre_and_take_the_failure_path(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A leader that failed leaves its followers nothing to follow; each runs PRE here."""
    _three_configs_on_one_verilated_key(minimal_project)
    stamped_runner.group_of = lambda _name: "obj_dir_one"
    stamped_runner.compile_hook = lambda name: CompileFailResults(
        name=f"{name}/results"
    )
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half("--parallel", "2"))
    assert result.exit_code == 0, result.output

    assert pre == ["basic", "extra", "gamma"]
    assert _build_payload(result.output)["failed"] == ["basic", "extra", "gamma"]
    records = _records(job_log_path(minimal_project / "build-result-1.json"))
    (pool,) = [r for r in records if r.get("event") == "build_job.pool_configured"]
    # Each config counted once, though the followers joined the group twice.
    assert pool["configs"] + pool["unprepared"] == 3


def test_a_build_half_without_a_verilate_record_runs_every_pre(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="built")
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half())
    assert result.exit_code == 0, result.output
    assert pre == ["basic", "extra"]
    events = _events(job_log_path(minimal_project / "build-result-1.json"))
    assert "build_job.verilate_result_unusable" in events


def test_the_build_half_releases_a_settled_key_the_verilate_job_did_not(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A key the verilate job built but could not release is released here, before
    anything compiles; one it did release is not released twice."""
    _verilate_envelope(
        minimal_project,
        [
            _settled_record(minimal_project, "basic", released=True),
            _settled_record(minimal_project, "extra"),
        ],
    )
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half("--gates", str(gates)))
    assert result.exit_code == 0, result.output
    assert [call["job_ids"] for call in calls] == [["1000_2"]]
    released = [
        r
        for r in _records(job_log_path(minimal_project / "build-result-1.json"))
        if r.get("event") == "dispatch.key_released"
    ]
    assert [r["tests"] for r in released] == [["extra"]]


@pytest.mark.parametrize(
    "change", ["evicted", "rebuilt", "simv-removed", "simv-rewritten"]
)
def test_the_build_half_compiles_a_settled_key_whose_stamp_changed(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    change: str,
):
    """A stamp that no longer vouches for the recorded build sends its config the
    full way, with a warning that it compiles under this job's reservation."""
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME

    builds = [_settled_record(minimal_project, name) for name in ("basic", "extra")]
    _verilate_envelope(minimal_project, builds)
    stamp = minimal_project / "obj_dir_extra" / SHARED_BUILD_STAMP_NAME
    simv = minimal_project / "obj_dir_extra" / "simv"
    if change == "evicted":
        stamp.unlink()
    elif change == "rebuilt":
        stamp.write_text(json.dumps({"sources": ["other"], "simv": "simv"}))
    elif change == "simv-removed":
        simv.unlink()
    else:
        simv.write_text("another binary")
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="built")
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half())
    assert result.exit_code == 0, result.output
    assert pre == ["extra"]
    assert _build_payload(result.output)["built"] == ["basic", "extra"]
    records = _records(job_log_path(minimal_project / "build-result-1.json"))
    (changed,) = [
        r for r in records if r.get("event") == "build_job.settled_build_changed"
    ]
    assert (changed["test"], changed["level"]) == ("extra", "WARNING")
    if change.startswith("simv"):
        assert "executable" in changed["reason"]


@pytest.mark.parametrize("change", ["evicted", "rebuilt"])
def test_the_build_half_leaves_a_released_config_whose_stamp_changed(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
    change: str,
):
    """A config whose simulations the verilate job released is never prepared here,
    since PRE would clear the outputs in the artefact dir those simulations write.
    The change is reported and the config recorded as the verilate job left it."""
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME

    builds = [
        _settled_record(minimal_project, "basic"),
        _settled_record(minimal_project, "extra", released=True),
    ]
    sha = builds[1]["fingerprint_sha"]
    _verilate_envelope(minimal_project, builds)
    stamp = minimal_project / "obj_dir_extra" / SHARED_BUILD_STAMP_NAME
    if change == "evicted":
        stamp.unlink()
    else:
        stamp.write_text(json.dumps({"sources": ["other"], "simv": "simv"}))
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half("--gates", str(gates)))
    assert result.exit_code == 0, result.output

    assert pre == []
    assert stamped_runner.inits == []
    assert _build_payload(result.output)["built"] == ["basic", "extra"]
    assert [call["job_ids"] for call in calls] == [["1000_1"]]
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    extra = next(e for e in envelope["builds"] if e["test"] == "extra")
    assert (extra["fingerprint_sha"], extra["reused"]) == (sha, True)
    records = _records(job_log_path(minimal_project / "build-result-1.json"))
    (changed,) = [
        r for r in records if r.get("event") == "build_job.released_build_changed"
    ]
    assert (changed["test"], changed["level"]) == ("extra", "WARNING")
    reason = (
        "no readable stamp"
        if change == "evicted"
        else "the stamp now vouches for other inputs"
    )
    assert changed["reason"] == reason
    # What its gated jobs report if the build does not validate for them.
    assert extra["released_build_changed"] == reason
    assert not [
        r for r in records if r.get("event") == "build_job.settled_build_changed"
    ]


def test_the_build_half_holds_every_config_of_a_key_with_a_released_sim(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """One config of a key was released; its unreleased siblings, built or only
    verilated, are not prepared or rebuilt into the directory the released
    simulation runs from. They keep their gate and carry the reason."""
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME

    _add_third_test(minimal_project)
    stamp_dir, sha = _stamp(minimal_project, "key")
    shared = {"builder": "stub-builder", "group": stamp_dir}
    stamped = {**shared, "stamp_dir": stamp_dir, "fingerprint_sha": sha}
    _verilate_envelope(
        minimal_project,
        [
            {"test": "basic", **stamped, "released": True},
            {"test": "extra", **stamped},
            {"test": "gamma", **shared, "inputs_sha": "in"},
        ],
    )
    (minimal_project / stamp_dir / SHARED_BUILD_STAMP_NAME).unlink()
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2"), (2, "gamma", "1000_3")],
    )

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half("--gates", str(gates)))
    assert result.exit_code == 0, result.output

    assert pre == []
    assert stamped_runner.inits == []
    assert calls == []
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    held = {e["test"]: e["released_build_changed"] for e in envelope["builds"]}
    assert held == {
        "basic": "no readable stamp",
        "extra": "no readable stamp",
        "gamma": "the verilate job verilated it but left no build",
    }
    records = _records(job_log_path(minimal_project / "build-result-1.json"))
    changed = [
        r["test"]
        for r in records
        if r.get("event") == "build_job.released_build_changed"
    ]
    assert changed == ["basic", "extra", "gamma"]
    events = [r.get("event") for r in records]
    assert "build_job.settled_build_changed" not in events


def test_the_build_half_holds_a_failed_sibling_of_a_released_key(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A config the verilate job failed on a key whose other config it released is
    not prepared or compiled here either; it would rebuild under the running sim."""
    from rtl_buddy.runner.result_io import write_build_result_json

    stamp_dir, sha = _stamp(minimal_project, "key")
    write_build_result_json(
        minimal_project / "verilate-result-1.json",
        built=["basic"],
        failed=["extra"],
        builds=[
            {
                "test": "basic",
                "group": stamp_dir,
                "stamp_dir": stamp_dir,
                "fingerprint_sha": sha,
                "released": True,
            },
            {"test": "extra", "group": stamp_dir, "returncode": 1},
        ],
    )
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half())
    assert result.exit_code == 0, result.output

    assert pre == []
    assert stamped_runner.inits == []
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    by_test = {e["test"]: e for e in envelope["builds"]}
    assert "released_build_changed" not in by_test["basic"]
    assert by_test["extra"]["released_build_changed"] == "the verilate job failed it"


@pytest.mark.parametrize("parallel", ["1", "2"])
@pytest.mark.parametrize("unrecorded", ["preproc-failed", "absent"])
@pytest.mark.parametrize("key", ["released", "unreleased"])
def test_the_build_half_holds_an_unrecorded_config_whose_preproc_finds_a_released_key(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
    parallel: str,
    unrecorded: str,
    key: str,
):
    """#1052: the verilate job released ``basic`` on one key and left ``extra`` no
    build (its PRE failed there, or the record is missing). ``extra`` learns its key
    only from its PRE here. A key with a released simulation is then held as for a
    recorded config: not compiled, its shared directory untouched, its jobs gated,
    the reason recorded. Any other key compiles and releases as before."""
    from rtl_buddy.logging_utils import _human_message
    from rtl_buddy.runner.result_io import write_build_result_json
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME

    stamp_dir, sha = _stamp(minimal_project, "key")
    stamp = minimal_project / stamp_dir / SHARED_BUILD_STAMP_NAME
    before = {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in (minimal_project / stamp_dir).iterdir()
    }
    builds = [
        {
            "test": "basic",
            "builder": "stub-builder",
            "group": stamp_dir,
            "stamp_dir": stamp_dir,
            "fingerprint_sha": sha,
            "released": True,
        }
    ]
    if unrecorded == "preproc-failed":
        builds.append(
            {
                "test": "extra",
                "builder": "stub-builder",
                "group": None,
                "setup_failure": {"kind": "preproc", "desc": "preproc failed"},
            }
        )
    write_build_result_json(
        minimal_project / "verilate-result-1.json",
        built=["basic"],
        failed=["extra"] if unrecorded == "preproc-failed" else [],
        builds=builds,
    )
    target = stamp_dir if key == "released" else "obj_dir_other"
    stamped_runner.group_of = lambda _name: str(minimal_project.resolve() / target)
    compiled: list[str] = []
    stamps: dict[str, dict] = {}

    def _compile(name):
        compiled.append(name)
        stamps[name] = {
            "build_dir": str(minimal_project / target),
            "fingerprint_sha": "other-sha",
            "simv": None,
        }
        return EarlyStopResults(name=f"{name}/results", desc="built")

    stamped_runner.compile_hook = _compile
    # Honest about a config that never compiled: no stamp of its own.
    stamped_runner.build_stamp_of = stamps.get
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)
    calls = _fake_release(monkeypatch)
    gates = _gates(
        minimal_project / "gates-1.json",
        [(0, "basic", "1000_1"), (1, "extra", "1000_2")],
    )

    runner, rb = _runner()
    result = runner.invoke(
        rb.app, _build_half("--parallel", parallel, "--gates", str(gates))
    )
    assert result.exit_code == 0, result.output

    assert pre == ["extra"]
    assert _build_payload(result.output)["built"] == ["basic", "extra"]
    envelope = load_build_result_json(minimal_project / "build-result-1.json")
    extra = next(e for e in envelope["builds"] if e["test"] == "extra")
    assert extra["group"] == target
    records = _records(job_log_path(minimal_project / "build-result-1.json"))
    held = [r for r in records if r.get("event") == "build_job.released_build_changed"]
    if key == "unreleased":
        assert compiled == ["extra"]
        assert [call["job_ids"] for call in calls] == [["1000_2"]]
        assert "released_build_changed" not in extra
        assert held == []
        return
    assert compiled == []
    assert calls == []
    after = {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in (minimal_project / stamp_dir).iterdir()
    }
    assert stamp.name in after and after == before
    reason = (
        "the verilate job left no usable build of it, and its preproc here put it "
        "in this build"
    )
    # The field its gated jobs name when the build does not validate for them.
    assert extra["released_build_changed"] == reason
    assert "fingerprint_sha" not in extra
    (event,) = held
    assert (event["test"], event["level"]) == ("extra", "WARNING")
    assert (event["stamp_dir"], event["reason"], event["preproc_ran"]) == (
        stamp_dir,
        reason,
        True,
    )
    events = [r.get("event") for r in records]
    assert "build_job.settled_build_changed" not in events
    human = _human_message("build_job.released_build_changed", event)
    assert "extra" in human and stamp_dir in human
    assert "ran its preproc here" in human and "does not compile" in human


def test_a_partial_verilate_record_still_holds_its_released_keys(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A verilate job that died before its final write leaves release marks that
    reached disk before each release; their keys are not prepared here, while
    everything else in the partial record goes the full way."""
    from rtl_buddy.runner.result_io import write_build_result_json

    _add_third_test(minimal_project)
    key_dir, key_sha = _stamp(minimal_project, "key")
    other_dir, other_sha = _stamp(minimal_project, "other")

    def _record(name, stamp_dir, sha, **fields):
        return {
            "test": name,
            "group": stamp_dir,
            "stamp_dir": stamp_dir,
            "fingerprint_sha": sha,
            **fields,
        }

    write_build_result_json(
        minimal_project / "verilate-result-1.json",
        built=["basic", "extra", "gamma"],
        failed=[],
        builds=[
            _record("basic", key_dir, key_sha, released=True),
            _record("extra", other_dir, other_sha),
            _record("gamma", key_dir, key_sha),
        ],
        partial=True,
    )
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="built")
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half())
    assert result.exit_code == 0, result.output

    assert pre == ["extra"]
    assert _build_payload(result.output)["built"] == ["basic", "extra", "gamma"]
    events = _events(job_log_path(minimal_project / "build-result-1.json"))
    assert "build_job.verilate_result_unusable" in events


def test_the_verilate_job_records_the_build_digest_of_its_stamp(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """``build_sha`` comes from the stamp the record's ``fingerprint_sha`` describes,
    and is left out when the stamp moved between the two reads."""
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME, _stamp_build_sha

    stamp_dir, sha = _stamp(minimal_project, "key")
    stored = json.loads(
        (minimal_project / stamp_dir / SHARED_BUILD_STAMP_NAME).read_text()
    )
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="reused")
    stamped_runner.build_stamp_of = lambda name: {
        "build_dir": str(minimal_project / stamp_dir),
        "fingerprint_sha": sha if name == "basic" else "moved",
        "simv": None,
    }

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--phase",
            "verilate",
            "--result-json",
            "verilate-result-1.json",
        ],
    )
    assert result.exit_code == 0, result.output
    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    by_test = {e["test"]: e for e in envelope["builds"]}
    assert by_test["basic"]["build_sha"] == _stamp_build_sha(stored)
    assert by_test["extra"]["fingerprint_sha"] == "moved"
    assert "build_sha" not in by_test["extra"]


def test_the_build_half_settles_a_build_whose_listing_a_sibling_refreshed(
    minimal_project: Path, stamped_runner: type[_StampedStubRunner]
):
    """A same-key adoption rewrites only the stamp's listing. The record's build
    digest still matches, so the config is settled with no PRE and no warning."""
    from rtl_buddy.tools.vlog_sim import SHARED_BUILD_STAMP_NAME, _stamp_build_sha

    builds = [_settled_record(minimal_project, name) for name in ("basic", "extra")]
    stamp = minimal_project / "obj_dir_extra" / SHARED_BUILD_STAMP_NAME
    stored = json.loads(stamp.read_text())
    builds[1]["build_sha"] = _stamp_build_sha(stored)
    stamp.write_text(json.dumps({**stored, "sources": ["extra", "refreshed"]}))
    _verilate_envelope(minimal_project, builds)
    pre: list[str] = []
    stamped_runner.prepare_hook = lambda name: pre.append(name)

    runner, rb = _runner()
    result = runner.invoke(rb.app, _build_half())
    assert result.exit_code == 0, result.output

    assert pre == []
    assert _build_payload(result.output)["built"] == ["basic", "extra"]
    events = _events(job_log_path(minimal_project / "build-result-1.json"))
    assert "build_job.settled_build_changed" not in events
    assert "build_job.released_build_changed" not in events


def test_a_compile_that_raced_a_preproc_is_rebuilt_after_pre(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """A leader whose inputs were rewritten during its compile drops that build and
    compiles again once PRE is done, before any sibling adopts it."""
    stamped_runner.group_of = lambda _name: "obj_dir_one"
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="built")
    stamped_runner.adopt_of = lambda _name: ("adopted", None)
    snapshot_taken = threading.Event()
    compiles: list[str] = []
    discarded: list[str] = []
    moved_once = []

    def snapshot(self):
        snapshot_taken.set()
        return {"test": self.test_name}

    def moved(self, snap):
        if snap["test"] == "basic" and not moved_once:
            moved_once.append(True)
            return True
        return False

    def compile_hook(name):
        compiles.append(name)
        return EarlyStopResults(name=f"{name}/results", desc="built")

    def prepare_hook(name):
        if name == "extra":
            # The leader's compile overlaps this PRE.
            assert snapshot_taken.wait(10)

    monkeypatch.setattr(
        _StampedStubRunner, "compile_input_snapshot", snapshot, raising=False
    )
    monkeypatch.setattr(
        _StampedStubRunner, "compile_inputs_moved", moved, raising=False
    )
    monkeypatch.setattr(
        _StampedStubRunner,
        "discard_build",
        lambda self, snap: discarded.append(self.test_name),
        raising=False,
    )
    stamped_runner.compile_hook = compile_hook
    stamped_runner.prepare_hook = prepare_hook

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--parallel",
            "2",
            "--result-json",
            "build-result-1.json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert compiles == ["basic", "basic"]
    assert discarded == ["basic"]
    assert stamped_runner.adopt_calls == ["extra"]
    assert _build_payload(result.output)["built"] == ["basic", "extra"]
    events = _events(job_log_path(minimal_project / "build-result-1.json"))
    assert events.count("build_job.compile_inputs_moved") == 1


def test_the_verilate_job_records_each_config_s_compile_inputs(
    minimal_project: Path,
    stamped_runner: type[_StampedStubRunner],
    monkeypatch: pytest.MonkeyPatch,
):
    """``inputs_sha`` is on every record whose key was probed, stamped or not."""
    monkeypatch.setattr(
        _StampedStubRunner,
        "compile_inputs_sha",
        lambda self: f"in-{self.test_name}",
        raising=False,
    )
    stamped_runner.canned = EarlyStopResults(name="b/results", desc="verilated")
    stamped_runner.build_stamp_of = lambda _name: None

    runner, rb = _runner()
    result = runner.invoke(
        rb.app,
        [
            "--machine",
            "_build-job",
            "-c",
            "tests.yaml",
            "-l",
            "5",
            "--phase",
            "verilate",
            "--result-json",
            "verilate-result-1.json",
        ],
    )
    assert result.exit_code == 0, result.output
    envelope = load_build_result_json(minimal_project / "verilate-result-1.json")
    assert {e["test"]: e["inputs_sha"] for e in envelope["builds"]} == {
        "basic": "in-basic",
        "extra": "in-extra",
    }
    assert all("fingerprint_sha" not in e for e in envelope["builds"])


def test_the_shrink_and_follow_events_have_dedicated_human_messages():
    from rtl_buddy.logging_utils import _human_message

    shrunk = _human_message(
        "dispatch.build_job_shrunk", {"job_id": "2000", "cpus": 1, "mem": "1G"}
    )
    assert "2000" in shrunk and "cpus=1" in shrunk and "mem=1G" in shrunk
    assert "nodes" not in shrunk
    assert "nodes=1" in _human_message(
        "dispatch.build_job_shrunk", {"job_id": "2000", "nodes": 1, "cpus": 1}
    )
    refused = _human_message(
        "dispatch.build_job_shrink_failed", {"job_id": "2000", "error": "denied"}
    )
    assert "2000" in refused and "denied" in refused
    released = _human_message(
        "dispatch.key_released",
        {"group": "g", "tests": ["t"], "job_ids": ["1"], "phase": "verilate"},
    )
    assert released.endswith("waiting for the build job")
    unusable = _human_message("build_job.verilate_result_unusable", {"path": "p"})
    assert "dispatch build_job" not in unusable and "p" in unusable
    changed = _human_message(
        "build_job.settled_build_changed",
        {"test": "t", "stamp_dir": "obj_dir_k", "reason": "the executable changed"},
    )
    assert "obj_dir_k" in changed and "1 CPU" in changed
    assert "the executable changed" in changed
    left = _human_message(
        "build_job.released_build_changed",
        {"test": "t", "stamp_dir": "obj_dir_k", "reason": "no readable stamp"},
    )
    assert "obj_dir_k" in left and "no readable stamp" in left
    assert "released" in left and "compiles here" not in left
    assert "no simulation of that build was released" in changed
    moved = _human_message("build_job.compile_inputs_moved", {"test": "t"})
    assert "t was rewritten" in moved and "preproc" in moved
