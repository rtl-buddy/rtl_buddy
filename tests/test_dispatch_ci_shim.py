"""End-to-end dispatch integration test against Slurm CLI shims.

The real ``SlurmDispatchBackend`` runs through shim ``sbatch``/``squeue``/``sacct``/``scancel`` on PATH and a fake ``verilator``, so the subprocess boundary, array manifest, ``rb _test-job``, envelope collection and sacct parsing all run without a scheduler. Skipped on non-POSIX hosts."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from rtl_buddy.dispatch.argv import job_log_path

_REPO = Path(__file__).resolve().parent.parent
_SHIMS = _REPO / "tests" / "dispatch_shims"
# `scontrol` is optional and only the build job's per-key release needs it, so its shim has its own directory; other tests run with no `scontrol` on PATH.
_SCONTROL_SHIM = _SHIMS / "scontrol_shim"
_FIXTURE = _REPO / "tests" / "fixtures" / "dispatch_project"
_SWEEP_FIXTURE = _REPO / "tests" / "fixtures" / "dispatch_sweep_project"
_PARALLEL_FIXTURE = _REPO / "tests" / "fixtures" / "dispatch_parallel_project"
_BASIC_TOOLS = (
    "bash sh cat chmod mkdir rm wc seq sed basename sleep git env dirname date "
    "touch head tail awk true false cp mv grep sort cut find readlink uname"
).split()

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="dispatch shim e2e needs a POSIX shell",
)


_COLOCATED_BASES = {
    "tests-left.yaml": ["left_alpha", "left_beta"],
    "tests-right.yaml": ["right_alpha", "right_beta"],
}
_COLOCATED_EXPECTED = {
    config: [f"{name}_planned" for name in names]
    for config, names in _COLOCATED_BASES.items()
}


def _shim_environment(work_dir, extra_env, extra_path_dirs):
    bin_dir = work_dir / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name in (*_BASIC_TOOLS, "python", "python3"):
        target = sys.executable if name.startswith("python") else shutil.which(name)
        assert target is not None, f"dispatch shim requires {name}"
        link = bin_dir / name
        if not link.exists():
            link.symlink_to(target)
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("RB_SHIM_", "RB_SWEEP_", "SBATCH_", "SLURM_"))
        and name not in {"RTL_BUDDY_SHARED_BUILD_ROOT", "RTL_BUDDY_JOB_TAG"}
    }
    env["PATH"] = os.pathsep.join(
        str(path) for path in (*extra_path_dirs, _SHIMS, bin_dir)
    )
    env["RB_SHIM_DB"] = str(work_dir / "jobs.db")
    env["RB_SHIM_LOG"] = str(work_dir / "jobs.log")
    env.update(extra_env or {})
    return env


def _stop_process_tree(proc):
    groups = {proc.pid}
    try:
        snapshot = subprocess.run(
            ["ps", "-eo", "pid=,ppid=,pgid="],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        rows = [tuple(map(int, line.split())) for line in snapshot.stdout.splitlines()]
        descendants = {proc.pid}
        while True:
            children = {pid for pid, parent, _ in rows if parent in descendants}
            if children <= descendants:
                break
            descendants.update(children)
        groups.update(group for pid, _, group in rows if pid in descendants)
    except (OSError, subprocess.SubprocessError):
        pass
    groups.discard(os.getpgrp())

    def signal_groups(sig):
        for group in groups:
            try:
                os.killpg(group, sig)
            except ProcessLookupError:
                pass

    signal_groups(signal.SIGTERM)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    finally:
        # Compilers start separate sessions and can outlive the head process.
        signal_groups(signal.SIGKILL)
        proc.wait(timeout=5)


def _run_bounded(command, *, cwd, env, timeout=180):
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except BaseException as error:
        _stop_process_tree(proc)
        if isinstance(error, subprocess.TimeoutExpired):
            job_log = Path(env["RB_SHIM_LOG"])
            diagnostics = [
                stream.decode(errors="replace") if isinstance(stream, bytes) else stream
                for stream in (error.stdout, error.stderr)
                if stream
            ]
            if job_log.exists():
                diagnostics.append(job_log.read_text())
            error.add_note("\n".join(diagnostics))
        raise
    finally:
        proc.stdout.close()
        proc.stderr.close()
    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)


def _write_colocated_configs(project: Path) -> None:
    source = (project / "verif" / "blk" / "tests.yaml").read_text()
    for config_name, names in _COLOCATED_BASES.items():
        (project / "verif" / "blk" / config_name).write_text(
            source.replace("  - name: alpha\n", f"  - name: {names[0]}\n")
            .replace("  - name: beta\n", f"  - name: {names[1]}\n")
            .replace("    sweep:\n", "    sweep:\n      path: colocated-sweep.py\n")
        )
    (project / "verif" / "blk" / "colocated-sweep.py").write_text(
        "import copy\n"
        "import os\n"
        "counter = os.environ.get('RB_SWEEP_COUNTER')\n"
        "if counter:\n"
        "    with open(counter, 'a') as stream:\n"
        "        stream.write('1\\n')\n"
        "cfg = copy.deepcopy(test_cfg)\n"
        "cfg.name += '_planned'\n"
        "out_test_cfgs = [cfg]\n"
    )
    (project / "regression.yaml").write_text(
        "rtl-buddy-filetype: reg_config\n"
        "test-configs:\n"
        "  - verif/blk/tests-left.yaml\n"
        "  - verif/blk/tests-right.yaml\n"
    )


def _run_regression(
    work_dir: Path,
    extra_args=(),
    fixture=_FIXTURE,
    extra_env=None,
    prepare_project=None,
    extra_path_dirs=(),
    global_args=(),
):
    project = work_dir / "proj"
    shutil.copytree(fixture, project)
    if prepare_project is not None:
        prepare_project(project)
    return _rerun_regression(
        project,
        work_dir,
        extra_args=extra_args,
        extra_env=extra_env,
        extra_path_dirs=extra_path_dirs,
        global_args=global_args,
    )


def _rerun_regression(
    project: Path,
    work_dir: Path,
    extra_args=(),
    extra_env=None,
    extra_path_dirs=(),
    global_args=(),
):
    """A second `rb regression` over a project a previous one already ran.

    It shares the shim environment and job db, so both runs share the scheduler's id space as two invocations against one cluster do.
    """
    env = _shim_environment(work_dir, extra_env, extra_path_dirs)
    proc = _run_bounded(
        [
            sys.executable,
            "-m",
            "rtl_buddy",
            "--machine",
            *global_args,
            "regression",
            "-c",
            "regression.yaml",
            "--dispatch",
            "slurm",
            *extra_args,
        ],
        cwd=project,
        env=env,
    )
    envelope = None
    for line in proc.stdout.splitlines():
        if line.startswith('{"command"'):
            envelope = json.loads(line)
    # The shim tees each _test-job's output here, so a broken job shows in the assertion context.
    job_log = work_dir / "jobs.log"
    diag = proc.stdout + proc.stderr
    if job_log.exists():
        diag += "\n--- job log ---\n" + job_log.read_text()
    return proc, envelope, project, diag


@pytest.fixture(scope="module")
def shim_run(tmp_path_factory):
    # One real regression subprocess shared by the assertions below.
    work = tmp_path_factory.mktemp("dispatch")
    return _run_regression(
        work, extra_env={"RB_SHIM_ARGV": str(work / "sbatch_argv.txt")}
    )


def test_shim_regression_runs_real_pipeline_to_pass(shim_run):
    proc, envelope, project, diag = shim_run
    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}

    dispatch_dirs = list(project.glob("verif/blk/artefacts/*/dispatch"))
    assert dispatch_dirs, "no dispatch artefacts written"
    envelopes = list(project.glob("verif/blk/artefacts/*/dispatch/result-*.json"))
    assert len(envelopes) == 2
    one = json.loads(envelopes[0].read_text())
    assert one["result"]["results"]["result"] == "PASS"

    # Each job logs beside its own envelope, not into the head's verif/blk/rtl_buddy.log.
    for env in envelopes:
        assert job_log_path(env).exists(), f"no job log beside {env}"
    head_log = (project / "verif" / "blk" / "rtl_buddy.log").read_text()
    assert "command.test_job" not in head_log


def test_shim_regression_attaches_sacct_telemetry_and_advice(shim_run):
    proc, envelope, project, diag = shim_run
    assert proc.returncode == 0, diag

    # sacct telemetry (5s of a 60-min limit; 20M of 512M) reaches the envelope and drives over-reservation advice.
    envelopes = list(project.glob("verif/blk/artefacts/*/dispatch/result-*.json"))
    tele = json.loads(envelopes[0].read_text())["telemetry"]
    assert tele["state"] == "COMPLETED"
    assert tele["timelimit_s"] == 3600
    assert tele["max_rss_bytes"] == 20480 * 1024

    advice = envelope["payload"]["reservation_advice"]
    assert advice, "expected reservation advice from over-reserved shim jobs"
    directions = {(a["resource"], a["direction"]) for a in advice}
    assert ("time", "reduce") in directions
    assert ("mem", "reduce") in directions
    hint = advice[0]["edit_hint"]
    assert hint["path"].startswith("tests[name=")
    assert hint["path"].endswith((".time", ".mem", ".cpus"))


def test_shim_sweep_hook_runs_once_across_builds_and_arrays(tmp_path_factory):
    """The sweep hook runs exactly once, on the head, however many sim and build jobs the dispatch fans out to.

    A two-suite regression whose first suite has a `sweep` expanding to three variants runs against the shims. The hook appends its pid to ``$RB_SWEEP_COUNTER`` on every execution, so the file must hold one line.
    """
    work = tmp_path_factory.mktemp("sweep_idem")
    counter = work / "sweep_execs.txt"
    proc, envelope, project, diag = _run_regression(
        work, fixture=_SWEEP_FIXTURE, extra_env={"RB_SWEEP_COUNTER": str(counter)}
    )
    assert proc.returncode == 0, diag

    # The hook ran exactly once, on the head.
    execs = counter.read_text().split() if counter.exists() else []
    assert len(execs) == 1, (
        f"sweep hook ran {len(execs)}x, expected 1 "
        f"(pre-plan-manifest this would be 1 head + 1 build + 3 sims = 5): "
        f"{execs}\n{diag}"
    )

    # One plan manifest (one build job) per suite.
    plans = sorted(project.glob("verif/*/artefacts/.dispatch/plan-*.json"))
    assert len(plans) == 2, [str(p) for p in plans]

    # The swept suite's array manifest holds all three variants.
    manifests = list(project.glob("verif/swept/artefacts/.dispatch/*/manifest.txt"))
    assert manifests, f"no array manifest written\n{diag}"
    elements = sum(len(m.read_text().splitlines()) for m in manifests)
    assert elements == 3, f"expected a 3-element array, got {elements}\n{diag}"

    # All three variants and the second suite's test run to PASS.
    assert envelope is not None, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    for name in ("wide_v0", "wide_v1", "wide_v2", "solo"):
        assert results.get(name) == "PASS", (name, results, diag)


def test_shim_delays_colocated_suites_without_plan_or_array_collisions(
    tmp_path_factory,
):
    """Colocated suites do not collide on plan or array files, since real Slurm jobs consume both configs only after all submissions."""
    work = tmp_path_factory.mktemp("colocated_dispatch")
    deferred = work / "deferred"
    counter = work / "sweep-counter.txt"
    proc, envelope, project, diag = _run_regression(
        work,
        extra_env={
            "RB_SHIM_DEFER_DIR": str(deferred),
            "RB_SWEEP_COUNTER": str(counter),
        },
        prepare_project=_write_colocated_configs,
    )
    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    expected_names = {name for names in _COLOCATED_EXPECTED.values() for name in names}
    assert {row["name"] for row in envelope["payload"]["results"]} == expected_names
    assert all(row["result"] == "PASS" for row in envelope["payload"]["results"])
    assert counter.read_text().splitlines() == ["1"] * 4, diag

    dispatch_root = project / "verif" / "blk" / "artefacts" / ".dispatch"
    plans = list(dispatch_root.glob("*/plan-*.json"))
    assert len(plans) == 2, [str(path) for path in plans]
    for plan_path in plans:
        plan = json.loads(plan_path.read_text())
        config_name = Path(plan["suite_config"]).name
        assert [test["name"] for test in plan["tests"]] == _COLOCATED_EXPECTED[
            config_name
        ]

        namespace = plan_path.parent
        build_results = list(namespace.glob("build-result-*.json"))
        assert len(build_results) == 1, [str(path) for path in build_results]
        built = json.loads(build_results[0].read_text())
        assert {entry["test"] for entry in built["builds"]} == set(
            _COLOCATED_EXPECTED[config_name]
        )
        assert list(namespace.glob("*/manifest.txt"))
        assert list(namespace.glob("*/array.sh"))

    assert not list(deferred.glob("*.sh")), "the delayed queue did not drain"


@pytest.fixture(scope="module")
def parallel_shim_run(tmp_path_factory):
    """One regression over the two-compile-key fixture, with spans recorded.

    It has its own fixture directory so ``shim_run``'s assertions keep their meaning.
    """
    work = tmp_path_factory.mktemp("dispatch_parallel")
    spans = work / "compile_spans.txt"
    argv = work / "sbatch_argv.txt"
    proc, envelope, project, diag = _run_regression(
        work,
        fixture=_PARALLEL_FIXTURE,
        extra_env={"RB_SHIM_SPANS": str(spans), "RB_SHIM_ARGV": str(argv)},
    )
    return proc, envelope, project, diag, spans, argv


def test_shim_parallel_build_job_compiles_two_distinct_builds_at_once(
    parallel_shim_run,
):
    """The build job compiles two distinct builds at once, end to end through the real backend.

    The shim ``sbatch`` runs submissions synchronously, so only the build job's compile pool inside one ``--wrap`` can overlap. This observes config knob, scaled reservation, ``--parallel`` argv, grouping by compile key and the pool together.
    """
    proc, envelope, project, diag, spans, _argv = parallel_shim_run
    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}, diag

    rows = [line.split() for line in spans.read_text().splitlines() if line.strip()]
    # Use the first span per build dir, the build job's; a sim job that recompiled would append a later one.
    first = {}
    for tag, start, end in rows:
        first.setdefault(tag, (float(start), float(end)))
    assert len(first) == 2, f"expected two distinct builds, got {first}\n{diag}"

    (a_start, a_end), (b_start, b_end) = first.values()
    overlap = min(a_end, b_end) - max(a_start, b_start)
    assert overlap > 0, f"the two distinct builds did not overlap: {first}\n{diag}"


def test_shim_parallel_build_job_reservation_is_scaled(parallel_shim_run):
    """The build job asks for parallel x the per-build cpus, and says so.

    The fixture reserves 1 cpu per job, so a build job at ``parallel: 2`` is the one submission asking for 2.
    """
    proc, _envelope, _project, diag, _spans, argv = parallel_shim_run
    assert proc.returncode == 0, diag

    lines = [line for line in argv.read_text().splitlines() if line.strip()]
    wrapped = [line for line in lines if "--wrap" in line]
    # Two compile jobs, each scaled by `parallel` from its own per-build figure: the build job from the inherited `compile.cpus` of 1, the verilate job from the default 2.
    assert len(wrapped) == 2, f"expected two compile jobs\n{lines}\n{diag}"
    verilate = [line for line in wrapped if "--phase verilate" in line]
    build = [line for line in wrapped if "--phase verilate" not in line]
    assert len(verilate) == 1 and len(build) == 1, f"{wrapped}\n{diag}"
    assert "--cpus-per-task=2" in build[0], build[0]
    assert "--cpus-per-task=4" in verilate[0], verilate[0]
    # Each wrapped job was told its budget.
    assert "--parallel 2" in build[0], build[0]
    assert "--parallel 2" in verilate[0], verilate[0]
    # Scaling is the build job's alone; the sim array is untouched.
    arrays = [line for line in lines if "--array=" in line]
    assert arrays and all("--cpus-per-task=1" in line for line in arrays), arrays


def test_shim_build_job_envelope_gains_telemetry_and_compile_records(
    parallel_shim_run,
):
    """The build job's accounting reaches its envelope.

    The build job writes `builds`, the head attaches the build handle's sacct row, and each compile is folded back onto its sim.
    """
    proc, _envelope, project, diag, _spans, _argv = parallel_shim_run
    assert proc.returncode == 0, diag

    build_envelopes = list(
        project.glob("verif/*/artefacts/.dispatch/build-result-*.json")
    )
    assert len(build_envelopes) == 1, f"{build_envelopes}\n{diag}"
    raw = json.loads(build_envelopes[0].read_text())
    assert raw["telemetry"]["state"] == "COMPLETED"
    assert raw["telemetry"]["timelimit_s"] == 3600

    by_test = {entry["test"]: entry for entry in raw["builds"]}
    assert set(by_test) == {"alpha", "beta"}, raw["builds"]
    for entry in by_test.values():
        assert entry["builder"], entry
        assert entry["duration_sec"] is not None, entry
    # Two distinct compile keys give two distinct group dirs.
    assert len({entry["group"] for entry in by_test.values()}) == 2, raw["builds"]

    # Each sim envelope carries the compile the build job ran for it.
    sim_envelopes = list(project.glob("verif/*/artefacts/*/dispatch/result-*.json"))
    assert sim_envelopes, diag
    for path in sim_envelopes:
        compile_block = json.loads(path.read_text())["result"]["results"]["compile"]
        assert compile_block["builder"], (path, compile_block)
        assert compile_block["reused"] in (True, False), compile_block


@pytest.fixture(scope="module")
def release_shim_run(tmp_path_factory):
    """One regression over the two-compile-key fixture, with `scontrol`.

    ``RB_SHIM_DEFER_DIR`` defers the synchronous shim jobs, so the head submits everything and writes the gates manifest before the jobs run.
    """
    work = tmp_path_factory.mktemp("dispatch_release")
    scontrol_log = work / "scontrol.txt"
    argv = work / "sbatch_argv.txt"
    proc, envelope, project, diag = _run_regression(
        work,
        fixture=_PARALLEL_FIXTURE,
        extra_path_dirs=(_SCONTROL_SHIM,),
        extra_env={
            "RB_SHIM_DEFER_DIR": str(work / "deferred"),
            "RB_SHIM_SCONTROL_LOG": str(scontrol_log),
            "RB_SHIM_ARGV": str(argv),
        },
    )
    return proc, envelope, project, diag, scontrol_log, argv


def test_shim_build_job_releases_each_compile_key_it_finishes(release_shim_run):
    """Both compile keys built, so both keys' array elements were released.

    The ids are the ones ``sbatch`` handed out: head, gates manifest, build job, ``scontrol update``.
    """
    proc, envelope, project, diag, scontrol_log, argv = release_shim_run
    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}, diag

    # The array element ids the head submitted, read off the recorded argv.
    array_line = [line for line in argv.read_text().splitlines() if "--array=" in line]
    assert len(array_line) == 1, array_line
    # Both elements were submitted gated on the build job and stay gated; the release clears the dependency, it does not replace the gate.
    assert "--dependency=afterok:" in array_line[0], array_line[0]
    assert "--kill-on-invalid-dep=yes" in array_line[0], array_line[0]

    manifests = list(project.glob("verif/*/artefacts/.dispatch/gates-*.json"))
    assert len(manifests) == 1, [str(path) for path in manifests]
    manifest = json.loads(manifests[0].read_text())
    submitted = {entry["test"]: entry["job_id"] for entry in manifest["entries"]}
    assert set(submitted) == {"alpha", "beta"}, manifest

    released = [
        line.split()[-2].removeprefix("JobId=")
        for line in scontrol_log.read_text().splitlines()
        if " update " in f" {line} "
    ]
    assert sorted(released) == sorted(submitted.values()), (
        released,
        submitted,
        diag,
    )
    assert all(
        line.endswith("Dependency=") for line in scontrol_log.read_text().splitlines()
    ), scontrol_log.read_text()

    # The build job logs each release on its own log, per key.
    build_logs = list(project.glob("verif/*/artefacts/.dispatch/build-rtl_buddy-*.log"))
    assert build_logs, diag
    events = [
        json.loads(line)
        for log in build_logs
        for line in log.read_text().splitlines()
        if line.strip().startswith("{")
    ]
    keys = [e for e in events if e.get("event") == "dispatch.key_released"]
    assert len(keys) == 2, keys
    assert {name for e in keys for name in e["tests"]} == {"alpha", "beta"}
    assert sorted(job for e in keys for job in e["job_ids"]) == sorted(released)


def test_shim_regression_without_scontrol_says_so_and_still_passes(shim_run):
    """Without `scontrol` on the default shim PATH, every sim job keeps its `afterok` and the build job logs one line about why."""
    proc, _envelope, project, diag = shim_run
    assert proc.returncode == 0, diag

    build_logs = list(project.glob("verif/*/artefacts/.dispatch/build-rtl_buddy-*.log"))
    assert build_logs, diag
    events = [
        json.loads(line).get("event")
        for log in build_logs
        for line in log.read_text().splitlines()
        if line.strip().startswith("{")
    ]
    assert events.count("dispatch.release_unavailable") == 1, events
    assert "dispatch.key_released" not in events


def test_shim_adopt_collects_an_interrupted_fleet_without_resubmitting(
    tmp_path_factory,
):
    """`--orphans adopt` waits on the old fleet instead of launching one.

    The first run is a complete regression; its manifest is then rewound to `running`, the state a head killed between fan-out and collection leaves. `RB_SHIM_LIVE` makes the orphan probe see the fleet queued once, so the second run discovers it and then sees it drain. The job db must not grow: `sbatch` appends a line per submission.
    """
    work = tmp_path_factory.mktemp("dispatch_adopt")
    proc, _envelope, project, diag = _run_regression(work)
    assert proc.returncode == 0, diag

    manifests = list(project.glob("verif/blk/artefacts/.dispatch/run-*.json"))
    assert len(manifests) == 1, [str(path) for path in manifests]
    manifest = json.loads(manifests[0].read_text())
    assert manifest["status"] == "collected"
    assert manifest["backend"] == "slurm"
    job_ids = [entry["job_id"] for entry in manifest["pending"]]
    assert job_ids, manifest
    if manifest["build"] is not None:
        job_ids.append(manifest["build"]["job_id"])

    manifest["status"] = "running"
    manifests[0].write_text(json.dumps(manifest))
    submissions_before = (work / "jobs.db").read_text().splitlines()

    proc, envelope, _project, diag = _rerun_regression(
        project,
        work,
        extra_args=("--orphans", "adopt"),
        extra_env={"RB_SHIM_LIVE": ",".join(job_ids)},
    )
    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    assert (work / "jobs.db").read_text().splitlines() == submissions_before, diag

    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}, diag
    # The adopted run retires the manifest.
    assert json.loads(manifests[0].read_text())["status"] == "collected"

    events = [
        json.loads(line)
        for line in (project / "verif" / "blk" / "rtl_buddy.log")
        .read_text()
        .splitlines()
        if line.strip().startswith("{")
    ]
    adopted = [e for e in events if e.get("event") == "dispatch.orphans_adopted"]
    assert len(adopted) == 1, [e.get("event") for e in events]
    assert adopted[0]["run_token"] == manifest["run_token"]


@pytest.fixture(scope="module")
def split_shim_run(shim_run):
    """One regression whose compile went out as two chained Slurm jobs.

    The shim runs submissions synchronously in order, matching the ``afterok`` chain: the front end alone under the first, ``--no-verilate`` under the second, then a simulation on what they built.
    """
    _, _, project, _ = shim_run
    return (*shim_run, project.parent / "sbatch_argv.txt")


def test_shim_split_compile_submits_a_verilate_job_then_a_build_job(split_shim_run):
    proc, envelope, _project, diag, argv = split_shim_run
    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}, diag

    wrapped = [
        line
        for line in argv.read_text().splitlines()
        if "--wrap" in line and "_build-job" in line
    ]
    assert len(wrapped) == 2, f"expected two compile jobs\n{wrapped}\n{diag}"
    verilate, build = wrapped
    assert "--phase verilate" in verilate, verilate
    assert "--job-name=rb-verilate-" in verilate, verilate
    # The same gates manifest as the build job: the verilate job releases a key it
    # finds already built.
    gates = verilate.split("--gates ")[1].split()[0]
    assert f"--gates {gates}" in build, build
    assert "--phase build" in build, build
    assert "--job-name=rb-build-" in build, build
    # The chain, with Slurm owning cleanup if verilation fails.
    assert "--dependency=afterok:" in build, build
    assert "--kill-on-invalid-dep=yes" in build, build


def test_shim_split_compile_runs_the_front_end_once_and_then_the_build(
    split_shim_run,
):
    """The verilate job leaves the generated Makefile and no executable; the build job runs ``--no-verilate`` over it and leaves the binary."""
    proc, _envelope, project, diag, _argv = split_shim_run
    assert proc.returncode == 0, diag

    (shared,) = list(project.glob("verif/*/artefacts/.shared-builds/obj_dir_*"))
    assert (shared / "Vtop.mk").exists(), diag
    assert (shared / "simv").exists(), diag
    # The stamp is the build job's, and the marker it consumed is gone so a stale one cannot clear a later run.
    assert (shared / "rb-compile-stamp.json").exists(), diag
    assert not (shared / ".rb-verilate.json").exists(), diag

    # Read the build job's transcript whole: a reusing sim job rewrites the file as a breadcrumb, so the compile command is no longer line one.
    transcripts = list(project.glob("verif/*/artefacts/*/compile.log"))
    assert transcripts, diag
    texts = [path.read_text() for path in transcripts]
    assert any("--no-verilate" in text for text in texts), texts


def test_shim_split_compile_reports_both_halves_in_one_compile_record(
    split_shim_run,
):
    """The two jobs are one compile in the envelope: `duration_sec` covers both, with the halves beside it."""
    proc, _envelope, project, diag, _argv = split_shim_run
    assert proc.returncode == 0, diag

    (verilate_envelope,) = list(
        project.glob("verif/*/artefacts/.dispatch/verilate-result-*.json")
    )
    verilate_raw = json.loads(verilate_envelope.read_text())
    assert verilate_raw["built"], verilate_raw
    # The verilate job has its own sacct row, on its own artifact.
    assert verilate_raw["telemetry"]["state"] == "COMPLETED", verilate_raw
    # It also has its own rtl_buddy log beside it.
    assert job_log_path(verilate_envelope).exists(), diag

    (build_envelope,) = list(
        project.glob("verif/*/artefacts/.dispatch/build-result-*.json")
    )
    records = json.loads(build_envelope.read_text())["builds"]
    compiled = [entry for entry in records if entry.get("reused") is False]
    assert compiled, records
    for entry in compiled:
        assert entry["verilate_sec"] is not None, entry
        assert entry["build_sec"] is not None, entry
        assert entry["duration_sec"] == pytest.approx(
            entry["verilate_sec"] + entry["build_sec"], abs=0.02
        ), entry


def _reserve_a_wide_build_job(project: Path) -> None:
    """Give the build job more than an idle reservation, so there is something to lower."""
    root = project / "root_config.yaml"
    root.write_text(root.read_text() + "  compile:\n    cpus: 4\n    mem: 4G\n")


def test_shim_split_compile_grades_an_expected_compile_failure(tmp_path_factory):
    """A compile the verilate job fails, under `xfail_stage: compile`: the build job declines to re-verilate and records the verilate transcript's first error line, and each sim job grades its test XFAIL from it."""
    work = tmp_path_factory.mktemp("dispatch_split_xfail_stage")

    def _expect_the_failure(project):
        tests = project / "verif" / "blk" / "tests.yaml"
        tests.write_text(
            tests.read_text().replace(
                "    testbench: tb_blk\n",
                "    testbench: tb_blk\n"
                "    xfail_strict: true\n"
                "    xfail_stage: compile\n"
                "    xfail_match: 'Exiting due to 15 warning'\n",
            )
        )

    compiles = work / "compiles.txt"
    proc, envelope, project, diag = _run_regression(
        work,
        extra_env={
            "RB_SHIM_FAIL": str(compiles),
            "RB_SHIM_ARGV": str(work / "sbatch_argv.txt"),
        },
        prepare_project=_expect_the_failure,
    )

    assert proc.returncode == 0, diag
    assert envelope is not None, diag
    rows = {r["name"]: r for r in envelope["payload"]["results"]}
    assert {name: row["result"] for name, row in rows.items()} == {
        "alpha": "XFAIL",
        "beta": "XFAIL",
    }, diag
    # The front end failed once, in the verilate job; nothing re-ran it.
    assert len(compiles.read_text().splitlines()) == 1, diag
    argv = (work / "sbatch_argv.txt").read_text()
    assert "--phase verilate" in argv, argv
    (build_envelope,) = list(
        project.glob("verif/*/artefacts/.dispatch/build-result-*.json")
    )
    records = {
        entry["test"]: entry
        for entry in json.loads(build_envelope.read_text())["builds"]
    }
    for name in ("alpha", "beta"):
        assert records[name]["first_error"] == (
            "%Error: Exiting due to 15 warning(s)"
        ), records


@pytest.fixture(scope="module")
def warm_split_shim_run(tmp_path_factory):
    """A split regression run twice: cold, then warm with `scontrol` and deferred jobs.

    On the warm run the verilate job finds both keys built, so it releases their simulations and lowers the build job, which then copies its records without running a preproc.
    """
    work = tmp_path_factory.mktemp("dispatch_warm_split")
    proc, _envelope, project, diag = _run_regression(
        work, prepare_project=_reserve_a_wide_build_job
    )
    assert proc.returncode == 0, diag
    scontrol_log = work / "scontrol.txt"
    proc, envelope, project, diag = _rerun_regression(
        project,
        work,
        extra_path_dirs=(_SCONTROL_SHIM,),
        extra_env={
            "RB_SHIM_DEFER_DIR": str(work / "deferred"),
            "RB_SHIM_SCONTROL_LOG": str(scontrol_log),
        },
    )
    return proc, envelope, project, diag, scontrol_log


def _newest_job_events(project: Path, pattern: str) -> list[dict]:
    """Events of the newest job log matching ``pattern``: the warm run's, not the cold one's."""
    logs = list(project.glob(f"verif/*/artefacts/.dispatch/{pattern}"))
    assert logs, pattern
    newest = max(logs, key=lambda log: log.stat().st_mtime_ns)
    return [
        json.loads(line)
        for line in newest.read_text().splitlines()
        if line.strip().startswith("{")
    ]


def test_shim_warm_split_run_releases_from_the_verilate_job(warm_split_shim_run):
    proc, envelope, project, diag, scontrol_log = warm_split_shim_run
    assert proc.returncode == 0, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}, diag

    updates = scontrol_log.read_text().splitlines()
    cleared = [line for line in updates if line.endswith("Dependency=")]
    assert len(cleared) == 2, updates
    assert any("CPUsPerTask=1" in line for line in updates), updates

    verilate = _newest_job_events(project, "verilate-rtl_buddy-*.log")
    released = [e for e in verilate if e.get("event") == "dispatch.key_released"]
    assert {name for e in released for name in e["tests"]} == {"alpha", "beta"}
    assert {e["phase"] for e in released} == {"verilate"}
    assert [e for e in verilate if e.get("event") == "dispatch.build_job_shrunk"]


def test_shim_warm_split_build_job_runs_no_preproc(warm_split_shim_run):
    proc, _envelope, project, diag, _scontrol_log = warm_split_shim_run
    assert proc.returncode == 0, diag
    build = _newest_job_events(project, "build-rtl_buddy-*.log")
    (done,) = [e for e in build if e.get("event") == "build_job.done"]
    assert done["settled"] == 2, done
    events = {e.get("event") for e in build}
    assert "compile.start" not in events, diag


@pytest.fixture(scope="module")
def compile_only_then_full_shim_run(tmp_path_factory):
    """A split compile-only regression, then a full one over the same tree.

    Both run with `scontrol` and deferred jobs, so a compile job could release a
    queued simulation if one existed.
    """
    work = tmp_path_factory.mktemp("dispatch_compile_only")
    argv_log = work / "sbatch_argv.txt"
    scontrol_log = work / "scontrol.txt"

    def env(run):
        return {
            "RB_SHIM_ARGV": str(argv_log),
            "RB_SHIM_DEFER_DIR": str(work / f"deferred-{run}"),
            "RB_SHIM_SCONTROL_LOG": str(scontrol_log),
        }

    comp = _run_regression(
        work,
        prepare_project=_reserve_a_wide_build_job,
        extra_env=env("comp"),
        extra_path_dirs=(_SCONTROL_SHIM,),
        global_args=("-E", "comp"),
    )
    comp_submissions = [
        line for line in argv_log.read_text().splitlines() if "--parsable" in line
    ]
    comp_updates = (
        scontrol_log.read_text().splitlines() if scontrol_log.exists() else []
    )
    full = _rerun_regression(
        comp[2], work, extra_env=env("full"), extra_path_dirs=(_SCONTROL_SHIM,)
    )
    updates = scontrol_log.read_text().splitlines()[len(comp_updates) :]
    return comp, comp_submissions, comp_updates, full, updates


def test_shim_compile_only_submits_the_compile_jobs_alone(
    compile_only_then_full_shim_run,
):
    (proc, envelope, _project, diag), submissions, updates, _full, _ = (
        compile_only_then_full_shim_run
    )
    assert proc.returncode == 0, diag
    rows = {r["name"]: r for r in envelope["payload"]["results"]}
    assert set(rows) == {"alpha", "beta"}, diag
    for row in rows.values():
        assert (row["result"], row["desc"], row.get("early_stop")) == (
            "NA",
            "Stopped early at compile",
            True,
        ), diag
    # The verilate job and the build job, and no simulation array.
    assert len(submissions) == 2, submissions
    assert not [line for line in submissions if "--array" in line], submissions
    assert not [line for line in updates if line.endswith("Dependency=")], updates


def test_shim_full_run_after_compile_only_reuses_its_builds(
    compile_only_then_full_shim_run,
):
    """The warm full run finds both keys built: the verilate job releases their
    simulations and the build job compiles nothing.
    """
    (comp_proc, _, project, comp_diag), _, _, full, updates = (
        compile_only_then_full_shim_run
    )
    assert comp_proc.returncode == 0, comp_diag
    proc, envelope, project, diag = full
    assert proc.returncode == 0, diag
    results = {r["name"]: r["result"] for r in envelope["payload"]["results"]}
    assert results == {"alpha": "PASS", "beta": "PASS"}, diag

    cleared = [line for line in updates if line.endswith("Dependency=")]
    assert len(cleared) == 2, updates
    verilate = _newest_job_events(project, "verilate-rtl_buddy-*.log")
    released = [e for e in verilate if e.get("event") == "dispatch.key_released"]
    assert {name for e in released for name in e["tests"]} == {"alpha", "beta"}
    build = _newest_job_events(project, "build-rtl_buddy-*.log")
    (done,) = [e for e in build if e.get("event") == "build_job.done"]
    assert done["settled"] == 2, done
    assert "compile.start" not in {e.get("event") for e in build}, diag
