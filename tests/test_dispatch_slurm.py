"""Slurm dispatch backend unit tests: sbatch argv shape, job-id capture, queue-drain
polling and cancellation, all against a faked subprocess layer.
"""

from __future__ import annotations

import errno
import math
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtl_buddy.config.dispatch import DispatchConfigFile, JobResources
from rtl_buddy.dispatch import base as base_module
from rtl_buddy.dispatch.base import JobHandle, TestJobSpec
from rtl_buddy.dispatch.run_manifest import (
    STATUS_CANCELLED,
    STATUS_RUNNING,
    load_run_manifest,
    write_run_manifest,
)
from rtl_buddy.dispatch.slurm import SlurmDispatchBackend
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.rtl_buddy import RtlBuddy
from rtl_buddy.seed_mode import SeedMode

from rtl_buddy.dispatch import slurm as slurm_module


@pytest.fixture(autouse=True)
def _no_tool_check(monkeypatch):
    # SlurmDispatchBackend.__init__ asserts the Slurm client is installed; these tests
    # construct it directly with no sbatch on PATH.
    monkeypatch.setattr(slurm_module, "require_tool", lambda name: None)


@pytest.fixture(autouse=True)
def _no_inherited_cluster(monkeypatch):
    # $SBATCH_CLUSTERS selects a cluster like `--clusters`, so an exported value would
    # change what every probe here asks for.
    monkeypatch.delenv("SBATCH_CLUSTERS", raising=False)


def _spec(**overrides) -> TestJobSpec:
    defaults = dict(
        test_name="basic",
        suite_dir="/proj/verif/blk",
        test_config_path="/proj/verif/blk/tests.yaml",
        result_json=Path("/proj/verif/blk/artefacts/basic/dispatch/result.json"),
        resources=JobResources(cpus=2, mem=None, time="01:00:00"),
    )
    defaults.update(overrides)
    return TestJobSpec(**defaults)


def _fake_run(calls, results, *, max_array_size=None, max_array_tasks=None):
    """subprocess.run stand-in: records argv, pops canned results.

    Any ``scontrol`` call (the MaxArraySize probe, with or without a ``-M
    <cluster>``) is answered from ``max_array_size`` and neither recorded nor
    popped, so sbatch-argv tests see sbatch calls only. ``None`` makes the probe
    fail, i.e. no chunking.
    """

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            return _scontrol_result(max_array_size, max_array_tasks)
        calls.append(list(argv))
        result = (
            results.pop(0)
            if results
            else SimpleNamespace(returncode=0, stdout="", stderr="")
        )
        return result

    return run


def _scontrol_result(max_array_size, max_array_tasks=None):
    """`scontrol show config` output, or a failure when the limit is unknown.

    ``SchedulerParameters`` is always rendered, as in a real dump, so the "not set"
    case is realistic.
    """
    if max_array_size is None:
        return SimpleNamespace(
            returncode=1, stdout="", stderr="scontrol: error: Unable to contact slurm"
        )
    params = "bf_window=2880,default_queue_depth=100"
    if max_array_tasks is not None:
        params += f",max_array_tasks={max_array_tasks}"
    return SimpleNamespace(
        returncode=0,
        stdout=(
            "Configuration data as of 2026-08-31T12:00:00\n"
            "MaxArrayJobs            = 20\n"
            f"MaxArraySize            = {max_array_size}\n"
            "MaxDBDMsgs              = 20000\n"
            f"SchedulerParameters     = {params}\n"
        ),
        stderr="",
    )


def test_submit_builds_sbatch_argv_and_parses_job_id(monkeypatch):
    calls, results = (
        [],
        [SimpleNamespace(returncode=0, stdout="123;cluster\n", stderr="")],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--partition=verif"]).initialise()
    )

    handle = backend.submit(_spec(log_path=Path("/tmp/slurm.log")))

    assert handle.job_id == "123"
    (argv,) = calls
    assert argv[0] == "sbatch"
    assert "--parsable" in argv
    assert "--job-name=rb:basic" in argv
    assert "--chdir=/proj/verif/blk" in argv
    assert "--time=01:00:00" in argv  # always explicit
    assert "--cpus-per-task=2" in argv
    assert not any(a.startswith("--mem") for a in argv)  # mem unset: no flag
    assert "--output=/tmp/slurm.log" in argv
    assert "--partition=verif" in argv  # sbatch-args passthrough

    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert wrapped[0] == sys.executable
    assert wrapped[1:4] == ["-m", "rtl_buddy", "--machine"]
    assert "_test-job" in wrapped
    assert "basic" in wrapped
    assert "--share-build" in wrapped
    assert "--result-json" in wrapped


def test_submit_mem_and_run_id_and_seed_flags(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="7\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    spec = _spec(
        resources=JobResources(cpus=1, mem="24G", time="04:00:00"),
        run_id=3,
        seed_mode=SeedMode.NEW,
    )
    handle = backend.submit(spec)

    assert handle.job_id == "7"
    (argv,) = calls
    assert "--mem=24G" in argv
    assert "--job-name=rb:basic:3" in argv
    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert wrapped[wrapped.index("--run-id") + 1] == "3"
    assert wrapped[wrapped.index("--seed-mode") + 1] == "new"


def test_submit_failure_fails_loud(monkeypatch):
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=1, stdout="", stderr="sbatch: error: no partition"
            )
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError, match="no partition"):
        backend.submit(_spec())


def test_wait_all_polls_until_queue_drains(monkeypatch):
    calls = []
    results = [
        SimpleNamespace(
            returncode=0,
            stdout="1|Resources|PENDING|0:00|rb:basic\n2|None|RUNNING|0:12|rb:basic:1\n",
            stderr="",
        ),
        SimpleNamespace(
            returncode=0, stdout="2|None|RUNNING|0:22|rb:basic:1\n", stderr=""
        ),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    handles = [JobHandle("1", _spec()), JobHandle("2", _spec(run_id=1))]
    backend.wait_all(handles)

    assert len(calls) == 3
    assert calls[0][0] == "squeue"
    assert "--jobs" in calls[0] and "1,2" in calls[0]


def test_wait_all_cancels_jobs_whose_dependency_can_never_be_satisfied(monkeypatch):
    """A failed build leaves its afterok dependents PENDING forever unless the site
    sets `kill_invalid_depend`, so the wait cancels them and stops; collection
    reports them as no-result.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout=(
                    "7_[1-3]|DependencyNeverSatisfied|PENDING|0:00|rb:basic\n"
                    "9|Resources|PENDING|0:00|rb:basic:1\n"
                ),
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # scancel
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # queue drained
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.wait_all([JobHandle("7_1", _spec()), JobHandle("9", _spec(run_id=1))])

    # The doomed array was cancelled by base id (one scancel), and the still-queued
    # job 9 kept the wait going for one more poll.
    scancels = [argv for argv in calls if argv[0] == "scancel"]
    assert scancels == [["scancel", "7"]]
    assert len([argv for argv in calls if argv[0] == "squeue"]) == 2


def test_wait_all_returns_when_only_doomed_jobs_remain(monkeypatch):
    """With nothing else queued, the head does not poll a second time."""
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout="7|DependencyNeverSatisfied|PENDING|0:00|rb:basic\n",
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # scancel
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.wait_all([JobHandle("7", _spec())])

    assert [argv[0] for argv in calls] == ["squeue", "scancel"]


def test_wait_all_asks_squeue_for_reason_state_time_and_name(monkeypatch):
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(
        [JobHandle("1", _spec())]
    )
    # Reason drives dependency reaping; state, time and name drive the progress line's
    # running/pending split and longest-running job.
    assert "--format=%i|%r|%T|%M|%j" in calls[0]


def test_wait_all_tolerates_a_short_squeue_line(monkeypatch):
    """A Slurm rendering fewer columns does not break the wait."""
    calls, results = (
        [],
        [
            SimpleNamespace(returncode=0, stdout="1|Resources\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(
        [JobHandle("1", _spec())]
    )
    assert len([argv for argv in calls if argv[0] == "squeue"]) == 2


def test_wait_all_treats_squeue_error_as_drained(monkeypatch):
    # Once every job has aged out of the queue, squeue exits nonzero with "Invalid job
    # id specified"; that is completion, not failure.
    calls, results = (
        [],
        [SimpleNamespace(returncode=1, stdout="", stderr="Invalid job id specified")],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.wait_all([JobHandle("99", _spec())])
    assert len(calls) == 1


@pytest.mark.parametrize("state", ["REQUEUE_HOLD", "SIGNALING", "STOPPED"])
def test_a_job_held_in_an_exotic_state_keeps_the_wait_going(monkeypatch, state):
    """A live job never falls out of the wait because of its state.

    The drain filter is the same non-terminal set the dedup probe uses, so a job in
    REQUEUE_HOLD, SIGNALING or STOPPED keeps the wait going.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0, stdout=f"7|None|{state}|0:10|rb:basic\n", stderr=""
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all([JobHandle("7", _spec())])
    # Two polls: the state kept the fleet outstanding for one more round, and only the
    # empty answer drained it.
    assert len([argv for argv in calls if argv[0] == "squeue"]) == 2
    assert state in slurm_module._DRAIN_FILTER.split(",")


@pytest.mark.parametrize("state", ["PREEMPTED", "REVOKED"])
def test_a_retained_result_does_not_hold_the_fleet(monkeypatch, state):
    """PREEMPTED and REVOKED are results, not jobs to wait for.

    Slurm retains such a record until purged, and waiting on it would delay
    collection and the license-queue retry, or fail a finite `max-wait` for a run
    whose jobs had ended. `retry.RESOURCE_KILL_STATES` treats PREEMPTED as an
    allocation loss to resubmit. The filter does not ask for either state, and a
    row that arrives anyway is skipped.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0, stdout=f"7|None|{state}|0:10|rb:basic\n", stderr=""
            )
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all([JobHandle("7", _spec())])

    # One poll: the row was a result, so the fleet drained on it.
    assert len([argv for argv in calls if argv[0] == "squeue"]) == 1
    # ...and the filter did not ask for it.
    assert state not in _states_of(calls[0])


def test_a_preempted_job_that_requeues_still_holds_the_fleet(monkeypatch):
    """A site that preempts with requeue moves the job on to REQUEUED and PENDING,
    which the drain filter asks for, so the job is still waited for; only a
    terminally preempted job drains.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0, stdout="7|None|REQUEUED|0:00|rb:basic\n", stderr=""
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all([JobHandle("7", _spec())])
    assert len([argv for argv in calls if argv[0] == "squeue"]) == 2


def test_the_drain_filter_excludes_what_retry_calls_an_allocation_loss():
    """The drain filter excludes the states `retry.RESOURCE_KILL_STATES` calls an
    allocation loss (TIMEOUT, NODE_FAIL, PREEMPTED).
    """
    from rtl_buddy.dispatch import retry as retry_module

    drain = set(slurm_module._DRAIN_FILTER.split(","))
    assert not drain & retry_module.RESOURCE_KILL_STATES


def test_the_dedup_filter_is_the_drain_filter_plus_the_retained_results(monkeypatch):
    """The dedup filter is the drain filter plus the retained results (PREEMPTED,
    REVOKED), derived from one base so the two cannot drift apart.
    """
    assert slurm_module._DEDUP_STATES == (
        slurm_module._LIVE_STATES + slurm_module._TERMINAL_RETAINED_STATES
    )
    assert slurm_module._DRAIN_FILTER == ",".join(slurm_module._LIVE_STATES)
    assert slurm_module._DEDUP_FILTER == ",".join(slurm_module._DEDUP_STATES)
    # No state is in both halves of the derivation.
    assert not set(slurm_module._LIVE_STATES) & set(
        slurm_module._TERMINAL_RETAINED_STATES
    )

    calls, results = ([], [SimpleNamespace(returncode=0, stdout="", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    backend.wait_all([JobHandle("1", _spec())])
    (wait_states,) = [arg for arg in calls[0] if str(arg).startswith("--states=")]
    # The wait asks with the live set, spelled as in job_state_codes(7), and never
    # asks for a retained result.
    assert wait_states == f"--states={slurm_module._DRAIN_FILTER}"
    asked = wait_states.split("=", 1)[1].split(",")
    assert asked == list(slurm_module._LIVE_STATES)
    for retained in slurm_module._TERMINAL_RETAINED_STATES:
        assert retained not in asked


def test_an_unknown_state_name_is_dropped_and_the_poll_retried(monkeypatch, caplog):
    """A Slurm older than a state name still gets the rest of the filter.

    squeue names the state it refuses, and only that name is dropped. Retrying
    unfiltered would fall back to squeue's narrower default and hide held jobs.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="squeue: error: Invalid job state specified: RESV_DEL_HOLD",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("DEBUG"):
        backend.wait_all([JobHandle("1", _spec())])

    first, second = [argv for argv in calls if argv[0] == "squeue"]
    assert "RESV_DEL_HOLD" in [
        s for arg in first if str(arg).startswith("--states=") for s in arg.split(",")
    ]
    retried = [arg for arg in second if str(arg).startswith("--states=")][0]
    assert "RESV_DEL_HOLD" not in retried
    # Every other state survived: the filter was narrowed, not abandoned.
    assert "REQUEUE_HOLD" in retried and "STOPPED" in retried
    (fields,) = _events(caplog, "dispatch.wait_states_narrowed")
    assert fields["dropped"] == "RESV_DEL_HOLD"
    # The dropped name is remembered for the rest of the run.
    assert "RESV_DEL_HOLD" not in backend._wait_states_for(None)


def test_a_rejection_naming_no_state_drops_the_filter_loudly(monkeypatch, caplog):
    """A rejection naming no state drops the filter and warns.

    squeue's default (pending, running, completing) is narrower than the wait
    needs, so this is a visible degradation.
    """
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="squeue: error: Invalid job state specified",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("DEBUG"):
        backend.wait_all([JobHandle("1", _spec())])

    _, second = [argv for argv in calls if argv[0] == "squeue"]
    assert not [arg for arg in second if str(arg).startswith("--states=")]
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.wait_states_unfiltered"
    ]
    assert record.levelno == logging.WARNING  # console-visible by default
    assert "pending, running, completing" in record.getMessage()
    assert backend._wait_states_for(None) is None


def _by_cluster_run(calls, answers):
    """subprocess.run stand-in that answers per cluster, in poll order.

    ``answers`` is ``{cluster: [result, ...]}``; the cluster is read from the `-M`
    of the argv (``None`` for an unqualified poll), and each poll pops that
    cluster's next result.
    """

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        argv = list(argv)
        calls.append(argv)
        cluster = argv[argv.index("-M") + 1] if "-M" in argv else None
        queue = answers[cluster]
        return (
            queue.pop(0)
            if queue
            else SimpleNamespace(returncode=0, stdout="", stderr="")
        )

    return run


def _states_of(argv):
    """The `--states=` value of one poll's argv, or None when unfiltered."""
    flags = [arg for arg in argv if str(arg).startswith("--states=")]
    return flags[0].split("=", 1)[1] if flags else None


def test_one_clusters_rejection_does_not_narrow_another(monkeypatch):
    """One cluster's rejection of a state name narrows only that cluster's filter.

    A newer cluster in the same federation keeps the full filter, so a job it holds
    in RESV_DEL_HOLD stays in the wait.
    """
    calls = []
    answers = {
        "old": [
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="squeue: error: Invalid job state specified: RESV_DEL_HOLD",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
        "new": [
            # The job the old cluster's rejection must not hide.
            SimpleNamespace(
                returncode=0,
                stdout="8|None|RESV_DEL_HOLD|0:10|rb:basic\n",
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    }
    monkeypatch.setattr(slurm_module.subprocess, "run", _by_cluster_run(calls, answers))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all(
        [
            JobHandle("7", _spec(run_id=1), cluster="old"),
            JobHandle("8", _spec(run_id=2), cluster="new"),
        ]
    )

    old_polls = [argv for argv in calls if "old" in argv]
    new_polls = [argv for argv in calls if "new" in argv]
    # The old cluster dropped the name it refused and was asked again.
    assert "RESV_DEL_HOLD" in _states_of(old_polls[0])
    assert "RESV_DEL_HOLD" not in _states_of(old_polls[1])
    assert "REQUEUE_HOLD" in _states_of(old_polls[1])  # narrowed, not dropped
    # Every poll of the new cluster kept the full filter, including the round after
    # the rejection.
    assert len(new_polls) == 2
    for argv in new_polls:
        assert _states_of(argv) == slurm_module._DRAIN_FILTER
    # That kept its RESV_DEL_HOLD job in the wait for a second round.
    assert len(old_polls) == 3  # the rejection, its retry, then round two
    assert backend._wait_states_for("new") == slurm_module._DRAIN_FILTER
    assert "RESV_DEL_HOLD" not in backend._wait_states_for("old")


def test_an_unfiltered_degradation_stays_on_the_refusing_cluster(monkeypatch, caplog):
    """Dropping the filter entirely is scoped to the refusing cluster too."""
    import logging

    calls = []
    answers = {
        "old": [
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="squeue: error: Invalid job state specified",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
        "new": [SimpleNamespace(returncode=0, stdout="", stderr="")],
    }
    monkeypatch.setattr(slurm_module.subprocess, "run", _by_cluster_run(calls, answers))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    with caplog.at_level("DEBUG"):
        backend.wait_all(
            [
                JobHandle("7", _spec(run_id=1), cluster="old"),
                JobHandle("8", _spec(run_id=2), cluster="new"),
            ]
        )

    old_polls = [argv for argv in calls if "old" in argv]
    new_polls = [argv for argv in calls if "new" in argv]
    assert _states_of(old_polls[1]) is None  # asked again without the filter
    assert _states_of(new_polls[0]) == slurm_module._DRAIN_FILTER
    assert backend._wait_states_for("old") is None
    assert backend._wait_states_for("new") == slurm_module._DRAIN_FILTER
    (fields,) = _events(caplog, "dispatch.wait_states_unfiltered")
    # The WARNING names the cluster it applies to.
    assert fields["cluster"] == "old"
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.wait_states_unfiltered"
    ]
    assert record.levelno == logging.WARNING


def test_a_failed_poll_is_not_a_drain(monkeypatch, caplog):
    """An errored squeue says nothing about the jobs: they stay outstanding and the
    next poll asks again.
    """
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="slurm_load_jobs error: Socket timed out on send/recv operation",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    with caplog.at_level("DEBUG"):
        backend.wait_all([JobHandle("7", _spec())])

    # It polled again rather than declaring the fleet finished on an error.
    assert len([argv for argv in calls if argv[0] == "squeue"]) == 2
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.wait_poll_failed"
    ]
    assert record.levelno == logging.WARNING
    assert "Socket timed out" in record.__dict__["rtl_fields"]["error"]
    # The drain event is the one that ended the wait, not the failure.
    assert _events(caplog, "dispatch.drained")


def test_a_repeatedly_failing_poll_warns_once_then_debugs(monkeypatch, caplog):
    """One WARNING per cluster, so a wedged squeue does not fill the console."""
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(returncode=1, stdout="", stderr="slurm_load_jobs error: x"),
            SimpleNamespace(returncode=1, stdout="", stderr="slurm_load_jobs error: x"),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    with caplog.at_level("DEBUG"):
        backend.wait_all([JobHandle("7", _spec())])

    levels = [
        r.levelno
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.wait_poll_failed"
    ]
    assert levels == [logging.WARNING, logging.DEBUG]


def test_a_failed_poll_still_honours_max_wait(monkeypatch):
    """The `max-wait` deadline is armed only while something is outstanding, so a
    failed poll keeps the jobs outstanding and a squeue that never answers ends in
    the `max-wait` failure.
    """
    clock = iter([0.0, 0.0, 0.0, 100.0, 100.0, 200.0, 200.0, 300.0, 300.0])
    monkeypatch.setattr(slurm_module.time, "monotonic", lambda: next(clock, 400.0))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    calls = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        return SimpleNamespace(
            returncode=1, stdout="", stderr="slurm_load_jobs error: unreachable"
        )

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0, max_wait=10.0))

    with pytest.raises(FatalRtlBuddyError, match="max-wait"):
        backend.wait_all([JobHandle("7", _spec())])


def _eagain():
    """What `subprocess.run` raises when fork fails on a host out of processes."""
    return BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")


def _spawn_failing_run(calls, answers):
    """`subprocess.run` stand-in that records argv and raises or returns `answers` in turn.

    An exception in `answers` is raised, as a child that never started; with
    `answers` exhausted every call fails to spawn.
    """

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        answer = answers.pop(0) if answers else _eagain()
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return run


def test_an_squeue_that_cannot_be_started_is_an_unknown_poll(monkeypatch, caplog):
    """A spawn failure is an unanswered poll, not a crash.

    A `BlockingIOError` raised before squeue starts used to escape `_poll_queue` and
    kill the head, orphaning healthy jobs.
    """
    import logging

    calls = []
    monkeypatch.setattr(
        slurm_module.subprocess, "run", _spawn_failing_run(calls, [_eagain()])
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("DEBUG"):
        answer = backend._poll_queue(["12345"], cluster=None, cwd=".", timeout_s=10)

    assert answer == ([], "unknown")
    # The spawn was attempted, and failed, exactly once.
    assert [argv[0] for argv in calls] == ["squeue"]
    assert backend.last_poll_error == (
        f"squeue could not be started: [Errno {errno.EAGAIN}] "
        "Resource temporarily unavailable"
    )
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.wait_poll_failed"
    ]
    assert record.levelno == logging.WARNING
    assert record.__dict__["rtl_fields"]["error"] == backend.last_poll_error


def test_the_drain_wait_rides_out_an_squeue_spawn_failure(monkeypatch, caplog):
    """A poll that could not start squeue keeps the jobs outstanding; the next poll
    that answers resumes the wait, and nothing is cancelled.
    """
    calls = []
    answers = [
        _eagain(),
        SimpleNamespace(
            returncode=0, stdout="7|None|RUNNING|0:30|rb:basic\n", stderr=""
        ),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
    ]
    monkeypatch.setattr(
        slurm_module.subprocess, "run", _spawn_failing_run(calls, answers)
    )
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    with caplog.at_level("DEBUG"):
        backend.wait_all([JobHandle("7", _spec())])

    # Three polls, the first of which failed to spawn: the wait ended on the empty
    # answer, not on the failure, and cancelled nothing.
    assert [argv[0] for argv in calls] == ["squeue"] * 3
    assert answers == []
    (fields,) = _events(caplog, "dispatch.wait_poll_failed")
    assert "Resource temporarily unavailable" in fields["error"]


def test_an_squeue_that_never_starts_ends_in_max_wait_and_cleanup_keeps_the_record(
    monkeypatch, tmp_path, caplog
):
    """With the host out of processes for the whole wait, `max-wait` ends it as for any
    unanswered poll. The head's cleanup cannot confirm the jobs left either, so its
    record stays `running` for `--orphans adopt`, and the error the user sees is the
    `max-wait` one, not the spawn failure.
    """
    ticks = iter(range(0, 10**9, 100))
    monkeypatch.setattr(slurm_module.time, "monotonic", lambda: float(next(ticks)))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    calls = []
    # Every squeue and scancel fails to spawn.
    monkeypatch.setattr(slurm_module.subprocess, "run", _spawn_failing_run(calls, []))
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0, max_wait=10.0))
    manifest = write_run_manifest(
        tmp_path / "run.json",
        run_token="tok",
        backend="slurm",
        started_at="2026-01-01T00:00:00Z",
        suite_config=tmp_path / "tests.yaml",
        plan=tmp_path / "plan.json",
        rows=[],
        status=STATUS_RUNNING,
    )
    state = {
        "run_manifest": manifest,
        "run_token": "tok",
        "build_handle": JobHandle("40", _spec()),
        "pending": [(0, JobHandle("41_1", _spec(run_id=1)))],
    }

    with caplog.at_level("DEBUG"):
        with pytest.raises(FatalRtlBuddyError, match="max-wait"):
            RtlBuddy(name="test_slurm_eagain")._wait_or_cancel(backend, state)

    commands = [argv[0] for argv in calls]
    # The wait polled, the cancel was attempted, and the cleanup polled again: every
    # one of them failed to spawn.
    assert commands[0] == "squeue"
    assert "scancel" in commands
    assert commands[commands.index("scancel") + 1 :].count("squeue") >= 1
    assert "could not be started" in backend.last_poll_error
    payload, _ = load_run_manifest(manifest)
    assert payload["status"] == STATUS_RUNNING
    (fields,) = _events(caplog, "dispatch.orphans_cancel_failed")
    assert fields["jobs"] == 2


def test_cleanup_confirms_the_cancel_once_squeue_starts_again(monkeypatch, tmp_path):
    """The cleanup's re-probe treats a spawn failure as "still live" and asks again;
    once squeue answers that the jobs are gone, the record is closed `cancelled`.
    """
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    calls = []
    answers = [_eagain(), SimpleNamespace(returncode=0, stdout="", stderr="")]
    monkeypatch.setattr(
        slurm_module.subprocess, "run", _spawn_failing_run(calls, answers)
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    manifest = write_run_manifest(
        tmp_path / "run.json",
        run_token="tok",
        backend="slurm",
        started_at="2026-01-01T00:00:00Z",
        suite_config=tmp_path / "tests.yaml",
        plan=tmp_path / "plan.json",
        rows=[],
        status=STATUS_RUNNING,
    )
    state = {"run_manifest": manifest, "build_handle": JobHandle("40", _spec())}

    RtlBuddy(name="test_slurm_eagain")._close_cancelled_run_manifest(backend, state)

    assert [argv[0] for argv in calls] == ["squeue", "squeue"]
    assert answers == []
    payload, _ = load_run_manifest(manifest)
    assert payload["status"] == STATUS_CANCELLED


def test_queue_readers_report_an_squeue_spawn_failure_as_unknown(monkeypatch):
    """`live_job_ids` reports the ids live and `queue_states` reports no answer; the
    next poll that starts reads the queue as usual.
    """
    calls = []
    answers = [
        _eagain(),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
        _eagain(),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
    ]
    monkeypatch.setattr(
        slurm_module.subprocess, "run", _spawn_failing_run(calls, answers)
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    handles = [JobHandle("91", _spec()), JobHandle("92_1", _spec(run_id=1))]

    assert backend.live_job_ids(handles, timeout_s=5.0) == {"91", "92_1"}
    assert backend.live_job_ids(handles, timeout_s=5.0) == set()
    assert backend.queue_states(handles, timeout_s=5.0) is None
    assert "Resource temporarily unavailable" in backend.last_poll_error
    assert backend.queue_states(handles, timeout_s=5.0) == {}
    assert answers == []
    assert [argv[0] for argv in calls] == ["squeue"] * 4


def test_wait_all_no_handles_is_a_no_op(monkeypatch):
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, []))
    SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all([])
    assert calls == []


def test_cancel_all_scancels_every_job(monkeypatch):
    calls, results = [], []
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.cancel_all([JobHandle("5", _spec()), JobHandle("6", _spec(run_id=2))])
    (argv,) = calls
    assert argv == ["scancel", "5", "6"]


def test_cancel_all_ignores_none_handles(monkeypatch):
    # cancel_all is the last defence against an orphaned fleet, so a None handle (e.g.
    # a zero-test suite's absent build handle) must not disarm it.
    calls, results = [], []
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.cancel_all([None, JobHandle("7", _spec()), None])
    (argv,) = calls
    assert argv == ["scancel", "7"]


def test_submit_array_builds_manifest_script_and_throttle(monkeypatch, tmp_path):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(sbatch_args=["--qos=fast"]))

    specs = [_spec(run_id=i) for i in (1, 2, 3)]
    array_dir = tmp_path / "array-001"
    handles = backend.submit_array(specs, array_dir=array_dir, max_parallel=2)

    assert [h.job_id for h in handles] == ["500_1", "500_2", "500_3"]
    manifest = (array_dir / "manifest.txt").read_text().splitlines()
    assert len(manifest) == 3
    assert "--run-id 1" in manifest[0] and "--run-id 3" in manifest[2]
    assert (array_dir / "array.sh").read_text().startswith("#!/bin/bash")
    # Element logs are deterministic and stamped back onto the specs.
    assert specs[0].log_path == array_dir / "slurm-1.log"

    (argv,) = calls
    assert "--array=1-3%2" in argv
    assert f"--output={array_dir}/slurm-%a.log" in argv
    assert "--qos=fast" in argv
    assert argv[-2:] == [str(array_dir / "array.sh"), str(array_dir / "manifest.txt")]


def test_submit_array_no_throttle_when_cap_exceeds_size(monkeypatch, tmp_path):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="7\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile())

    backend.submit_array(
        [_spec(run_id=1), _spec(run_id=2)], array_dir=tmp_path, max_parallel=200
    )
    (argv,) = calls
    assert "--array=1-2" in argv


def test_submit_array_single_spec_falls_back_to_submit(monkeypatch, tmp_path):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="9\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile())

    handles = backend.submit_array([_spec()], array_dir=tmp_path, max_parallel=8)
    assert [h.job_id for h in handles] == ["9"]
    (argv,) = calls
    assert not any(a.startswith("--array") for a in argv)
    assert "--wrap" in argv


def test_wait_and_cancel_use_base_array_ids(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    handles = [
        JobHandle("500_1", _spec(run_id=1)),
        JobHandle("500_2", _spec(run_id=2)),
        JobHandle("42", _spec()),
    ]
    backend.wait_all(handles)
    assert "500,42" in calls[0]

    backend.cancel_all(handles)
    assert calls[1] == ["scancel", "500", "42"]


def test_collect_telemetry_parses_allocation_and_step_rows(monkeypatch):
    sacct_out = "\n".join(
        [
            # JobID|State|ElapsedRaw|TimelimitRaw|AllocCPUS|ReqCPUS|ReqMem|TotalCPU|MaxRSS
            "500_1|COMPLETED|75|60|2|2|4G||",
            "500_1.batch|COMPLETED|75||2|2||01:02.500|2948K",
            "500_2|TIMEOUT|3600|60|2|2|4G||",
            "500_2.batch|CANCELLED|3600||2|2||59:00.000|1.5G",
            # A whole-core site: one cpu asked for, two handed out.
            "42|COMPLETED|10|1|2|1|500M||",
            "42.batch|COMPLETED|10||2|1||00:03.250|10240K",
        ]
    )
    calls, results = [], [SimpleNamespace(returncode=0, stdout=sacct_out, stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile())

    handles = [
        JobHandle("500_1", _spec(run_id=1)),
        JobHandle("500_2", _spec(run_id=2)),
        JobHandle("42", _spec()),
    ]
    telemetry = backend.collect_telemetry(handles)

    (argv,) = calls
    assert argv[0] == "sacct" and "500,42" in argv

    t1 = telemetry["500_1"]
    assert t1["state"] == "COMPLETED"
    assert t1["elapsed_s"] == 75
    assert t1["timelimit_s"] == 3600  # TimelimitRaw is minutes
    assert t1["alloc_cpus"] == 2
    assert t1["req_cpus"] == 2
    assert t1["req_mem_bytes"] == 4 * 2**30
    assert t1["max_rss_bytes"] == 2948 * 1024
    assert t1["total_cpu_s"] == 62.5

    t2 = telemetry["500_2"]
    assert t2["state"] == "TIMEOUT"
    assert t2["max_rss_bytes"] == int(1.5 * 2**30)

    assert telemetry["42"]["total_cpu_s"] == 3.25
    # The requested cpus are carried beside the allocated ones: right-sizing judges
    # efficiency against the request, which is what a tests.yaml edit can change.
    assert telemetry["42"]["alloc_cpus"] == 2
    assert telemetry["42"]["req_cpus"] == 1


def test_collect_telemetry_no_accounting_degrades_to_empty(monkeypatch):
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=1, stdout="", stderr="sacct: error: accounting disabled"
            )
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile())
    assert backend.collect_telemetry([JobHandle("5", _spec())]) == {}


def test_mem_and_cpu_time_parsers():
    assert slurm_module._parse_mem_to_bytes("2948K") == 2948 * 1024
    assert slurm_module._parse_mem_to_bytes("4Gn") == 4 * 2**30
    assert slurm_module._parse_mem_to_bytes("1.5G") == int(1.5 * 2**30)
    assert slurm_module._parse_mem_to_bytes("123") == 123
    assert slurm_module._parse_mem_to_bytes("") is None
    assert slurm_module._parse_cpu_time_to_seconds("01:02.500") == 62.5
    assert slurm_module._parse_cpu_time_to_seconds("2-01:00:00") == 2 * 86400 + 3600
    assert slurm_module._parse_cpu_time_to_seconds("") is None


def test_collect_telemetry_sums_cpu_time_across_steps(monkeypatch):
    # TotalCPU is per step, so a job's CPU time is the sum (.batch + srun step), while
    # MaxRSS stays a high-water max.
    sacct_out = "\n".join(
        [
            "9|COMPLETED|100|60|4|4|4G||",
            "9.batch|COMPLETED|100||4|4||00:10.000|500M",
            "9.0|COMPLETED|100||4|4||01:30.000|900M",
        ]
    )
    calls, results = [], [SimpleNamespace(returncode=0, stdout=sacct_out, stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile())

    t = backend.collect_telemetry([JobHandle("9", _spec())])["9"]
    assert t["total_cpu_s"] == 100.0  # 10s + 90s summed
    assert t["max_rss_bytes"] == 900 * 2**20  # max, not sum


def test_collect_telemetry_missing_sacct_binary_degrades(monkeypatch):
    # An absent sacct (FileNotFoundError) does not fail a finished run.
    def boom(*a, **k):
        raise FileNotFoundError("sacct")

    monkeypatch.setattr(slurm_module.subprocess, "run", boom)
    backend = SlurmDispatchBackend(DispatchConfigFile())
    assert backend.collect_telemetry([JobHandle("1", _spec())]) == {}


def test_collect_telemetry_timeout_degrades(monkeypatch):
    def slow(*a, **k):
        raise slurm_module.subprocess.TimeoutExpired(cmd="sacct", timeout=60)

    monkeypatch.setattr(slurm_module.subprocess, "run", slow)
    backend = SlurmDispatchBackend(DispatchConfigFile())
    assert backend.collect_telemetry([JobHandle("1", _spec())]) == {}


def test_array_script_fails_loud_on_missing_manifest_line():
    # The array runner exits non-zero, not a silent COMPLETED, when the
    # SLURM_ARRAY_TASK_ID line is absent.
    assert "set -uo pipefail" in slurm_module._ARRAY_SCRIPT
    assert "exit 2" in slurm_module._ARRAY_SCRIPT


def test_submit_build_builds_argv(monkeypatch):
    from rtl_buddy.dispatch.base import BuildJobSpec

    calls, results = (
        [],
        [
            # The dedup probe: nothing of this identity is in the queue.
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=0, stdout="900\n", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--partition=verif"]).initialise()
    )

    spec = BuildJobSpec(
        suite_dir="/proj/verif/blk",
        test_config_path="/proj/verif/blk/tests.yaml",
        resources=JobResources(cpus=8, mem="16G", time="02:00:00"),
        reg_level=1000,
        log_path=Path("/proj/verif/blk/artefacts/.dispatch/build.log"),
    )
    handle = backend.submit_build(spec)

    assert handle.job_id == "900"
    probe, argv = calls
    assert probe[0] == "squeue"
    assert argv[0] == "sbatch"
    assert f"--job-name={slurm_module.build_job_name(spec)}" in argv
    assert "--time=02:00:00" in argv and "--cpus-per-task=8" in argv
    assert "--mem=16G" in argv
    assert "--partition=verif" in argv
    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert "_build-job" in wrapped
    assert "--share-build" in wrapped
    assert wrapped[wrapped.index("-l") + 1] == "1000"
    assert "_test-job" not in wrapped  # it's a build, not a sim
    # Default concurrency leaves the reservation and the argv unchanged.
    assert "--parallel" not in wrapped


def test_submit_build_reserves_the_head_scaled_cpus(monkeypatch):
    """The backend submits what the head sized and never re-scales.

    The head folds `cfg-dispatch.compile.parallel` into `resources.cpus`, so the
    backend only emits both numbers: the reservation and the concurrency allowed on
    it.
    """
    from rtl_buddy.dispatch.base import BuildJobSpec

    calls, results = (
        [],
        [
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=0, stdout="901\n", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    spec = BuildJobSpec(
        suite_dir="/proj/verif/blk",
        test_config_path="/proj/verif/blk/tests.yaml",
        resources=JobResources(cpus=16, mem="16G", time="02:00:00"),
        parallel=4,
    )
    backend.submit_build(spec)

    _probe, argv = calls
    assert "--cpus-per-task=16" in argv
    # mem/time are not multiplied by the head, so they arrive as configured.
    assert "--mem=16G" in argv and "--time=02:00:00" in argv
    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert wrapped[wrapped.index("--parallel") + 1] == "4"


def test_build_submitted_event_records_the_concurrency(monkeypatch, caplog):
    """The event records both cpus and the concurrency, which together explain a
    16-CPU build job.
    """
    import logging

    from rtl_buddy.dispatch.base import BuildJobSpec
    from rtl_buddy.logging_utils import _human_message

    calls, results = (
        [],
        [
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=0, stdout="902\n", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.INFO):
        backend.submit_build(
            BuildJobSpec(
                suite_dir="/proj/verif/blk",
                test_config_path="/proj/verif/blk/tests.yaml",
                resources=JobResources(cpus=16),
                parallel=4,
            )
        )
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_submitted"
    ]
    fields = record.__dict__["rtl_fields"]
    assert (fields["cpus"], fields["parallel"]) == (16, 4)
    assert "4 builds at a time" in _human_message("dispatch.build_submitted", fields)
    # The default reads as it did without the knob.
    assert _human_message(
        "dispatch.build_submitted", {"job_id": "902", "suite_dir": "s", "parallel": 1}
    ) == ("Submitted shared-build job 902 for s")


def test_submit_sim_with_dependency_adds_afterok(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="12\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec(), dependency="900")
    (argv,) = calls
    assert "--dependency=afterok:900" in argv


def test_submit_sim_without_dependency_has_no_flag(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="12\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec())
    (argv,) = calls
    assert not any(a.startswith("--dependency") for a in argv)


def test_build_argv_carries_plan_and_result_json(monkeypatch):
    from rtl_buddy.dispatch.base import BuildJobSpec

    calls, results = (
        [],
        [
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=0, stdout="900\n", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    spec = BuildJobSpec(
        suite_dir="/proj/verif/blk",
        test_config_path="/proj/verif/blk/tests.yaml",
        resources=JobResources(cpus=8, mem="16G", time="02:00:00"),
        plan_path=Path("/proj/verif/blk/artefacts/.dispatch/plan-1.json"),
        result_json=Path("/proj/verif/blk/artefacts/.dispatch/build-result-1.json"),
    )
    backend.submit_build(spec)
    _probe, argv = calls
    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert wrapped[wrapped.index("--plan") + 1] == str(spec.plan_path)
    assert wrapped[wrapped.index("--result-json") + 1] == str(spec.result_json)


def test_sim_argv_carries_plan(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="12\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    plan = Path("/proj/verif/blk/artefacts/.dispatch/plan-1.json")
    backend.submit(_spec(plan_path=plan))
    (argv,) = calls
    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert wrapped[wrapped.index("--plan") + 1] == str(plan)


def test_submit_array_accepts_dependency(monkeypatch, tmp_path):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array(
        [_spec(run_id=1), _spec(run_id=2)],
        array_dir=tmp_path / "array-001",
        max_parallel=4,
        dependency="900",
    )
    (argv,) = calls
    assert "--dependency=afterok:900" in argv


def test_wait_all_matches_a_reason_rendered_with_surrounding_text(monkeypatch):
    """Substring, not equality: an exact match could regress into the poll."""
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout="7|(DependencyNeverSatisfied)|PENDING|0:00|rb:basic\n",
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # scancel
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(
        [JobHandle("7", _spec())]
    )
    assert [argv[0] for argv in calls] == ["squeue", "scancel"]


def test_wait_all_reports_a_failed_scancel(monkeypatch, caplog):
    """The jobs are already dropped from `remaining`, so a failed cancel leaves them
    queued after the run exits; that must be recoverable by hand.
    """
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout="7|DependencyNeverSatisfied|PENDING|0:00|rb:basic\n",
                stderr="",
            ),
            SimpleNamespace(
                returncode=1, stdout="", stderr="scancel: error: Invalid job id"
            ),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    with caplog.at_level(logging.WARNING):
        SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(
            [JobHandle("7", _spec())]
        )
    assert "still" in caplog.text and "queued" in caplog.text
    assert "Invalid job id" in caplog.text


def _reaping_run(calls, *, polls):
    """subprocess.run stand-in: `squeue` lists job 7 as never runnable for `polls`
    polls, then nothing; the first `scancel` times out. Records `(command, timeout)`.
    """
    state = {"polls": 0, "scancels": 0}

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append((argv[0], timeout))
        if argv[0] == "squeue":
            state["polls"] += 1
            doomed = state["polls"] <= polls
            line = "7|DependencyNeverSatisfied|PENDING|0:00|rb:basic\n"
            return SimpleNamespace(
                returncode=0, stdout=line if doomed else "", stderr=""
            )
        state["scancels"] += 1
        if state["scancels"] == 1:
            raise subprocess.TimeoutExpired(argv, timeout)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    return run


def test_queue_states_bounds_the_reaping_scancel_by_its_own_timeout(monkeypatch):
    """A scancel that times out leaves the job queued, and the next poll retries it."""
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _reaping_run(calls, polls=2))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    handle = JobHandle("7", _spec())

    assert backend.queue_states([handle], timeout_s=30.0) == {"7": "pending"}
    assert backend.queue_states([handle], timeout_s=30.0) == {}
    assert calls == [("squeue", 30.0), ("scancel", 30.0)] * 2


def test_wait_all_bounds_the_reaping_scancel(monkeypatch):
    """Its squeue waits as long as the controller takes, but the scancel is bounded."""
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _reaping_run(calls, polls=2))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)

    SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(
        [JobHandle("7", _spec())]
    )

    assert calls == [("squeue", None), ("scancel", base_module.CANCEL_TIMEOUT_S)] * 2


def test_dependent_submit_asks_slurm_to_reap_on_invalid_dependency(monkeypatch):
    """cancel_all cannot run if the head is SIGKILLed, so Slurm owns the reaping."""
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="7", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec(), dependency="42")

    (argv,) = calls
    assert "--dependency=afterok:42" in argv
    assert "--kill-on-invalid-dep=yes" in argv


def test_undependent_submit_does_not_pass_the_flag(monkeypatch):
    """The flag only means anything alongside a dependency."""
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="7", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec(), dependency=None)

    (argv,) = calls
    assert not [a for a in argv if a.startswith("--dependency")]
    assert "--kill-on-invalid-dep=yes" not in argv


def test_dependent_array_submit_asks_slurm_to_reap_too(tmp_path, monkeypatch):
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="9", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array(
        [_spec(run_id=1), _spec(run_id=2)],
        array_dir=tmp_path / "arr",
        dependency="42",
    )

    (argv,) = calls
    assert "--dependency=afterok:42" in argv
    assert "--kill-on-invalid-dep=yes" in argv


def test_undependent_array_submit_does_not_pass_the_flag(tmp_path, monkeypatch):
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="9", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array(
        [_spec(run_id=1), _spec(run_id=2)],
        array_dir=tmp_path / "arr",
        dependency=None,
    )

    (argv,) = calls
    # Both halves, so a bare `--dependency=afterok:None` cannot slip through.
    assert not [a for a in argv if a.startswith("--dependency")]
    assert "--kill-on-invalid-dep=yes" not in argv


def test_the_flag_precedes_user_sbatch_args(monkeypatch):
    """User sbatch-args come last so a site can still override the behaviour."""
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="7", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(sbatch_args=["--kill-on-invalid-dep=no"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    backend.submit(_spec(), dependency="42")

    (argv,) = calls
    assert argv.index("--kill-on-invalid-dep=yes") < argv.index(
        "--kill-on-invalid-dep=no"
    )


def test_per_second_task_accounting_is_requested_by_default(monkeypatch):
    """MaxRSS is a high-water mark over samples, and a sim job is usually shorter than
    the stock 30 s JobAcctGatherFrequency, so per-second task accounting is
    requested by default.
    """
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="7", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert backend.accounting_interval_s() == 1.0
    backend.submit(_spec())
    (argv,) = calls
    assert "--acctg-freq=task=1" in argv


def test_a_configured_acctg_freq_is_left_alone(monkeypatch):
    """A site that must not raise the sampling rate says so in sbatch-args."""
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="7", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(sbatch_args=["--acctg-freq=task=15,energy=0"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    # Right-sizing is told the rate that will really apply.
    assert backend.accounting_interval_s() == 15.0
    backend.submit(_spec())
    (argv,) = calls
    assert len([a for a in argv if a.startswith("--acctg-freq")]) == 1
    assert "--acctg-freq=task=15,energy=0" in argv


def test_a_separated_acctg_freq_value_is_recognised(monkeypatch):
    cfg = DispatchConfigFile(sbatch_args=["--acctg-freq", "30"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    assert backend.accounting_interval_s() == 30.0
    assert "--acctg-freq=task=1" not in backend.sbatch_args


def test_arrays_carry_the_accounting_frequency_too(monkeypatch, tmp_path):
    calls, results = ([], [SimpleNamespace(returncode=0, stdout="55", stderr="")])
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array([_spec(run_id=1), _spec(run_id=2)], array_dir=tmp_path / "arr")

    (argv,) = calls
    assert "--acctg-freq=task=1" in argv


def test_task_sampling_interval_parsing():
    parse = slurm_module._task_sampling_interval
    assert parse("30") == 30.0
    assert parse("task=5") == 5.0
    assert parse("energy=30,task=2") == 2.0
    # An explicit disable is a known absence of sampling, not an unknown interval:
    # every peak is distrusted.
    assert parse("task=0") == math.inf
    # These say nothing about task sampling at all.
    assert parse("energy=30") is None
    assert parse("task=nonsense") is None


def test_a_flag_that_says_nothing_about_task_sampling_does_not_disarm_the_guard(
    monkeypatch, caplog
):
    """`--acctg-freq=energy=30` is about a different datatype, so it must not disarm
    either sampling guard.
    """
    import logging

    cfg = DispatchConfigFile(sbatch_args=["--acctg-freq=energy=30"]).initialise()
    with caplog.at_level(logging.WARNING):
        backend = SlurmDispatchBackend(cfg)

    assert backend.accounting_interval_s() == 1.0
    assert "--acctg-freq=task=1" in backend.sbatch_args
    assert "says nothing about task sampling" in caplog.text
    # The user's own flag is still passed through and still wins.
    assert backend.sbatch_args.index("--acctg-freq=task=1") < backend.sbatch_args.index(
        "--acctg-freq=energy=30"
    )


def test_disabled_task_accounting_is_reported_as_never_sampled(monkeypatch):
    cfg = DispatchConfigFile(sbatch_args=["--acctg-freq=task=0"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    # inf, not None: no elapsed time can exceed it, so no peak is trusted.
    assert backend.accounting_interval_s() == math.inf
    assert "--acctg-freq=task=1" not in backend.sbatch_args


def test_expand_squeue_id_covers_every_shape_squeue_speaks():
    expand = slurm_module._expand_squeue_id
    # A non-array id is itself.
    assert expand("1235") == ["1235"]
    # One element of an array is itself.
    assert expand("1235_3") == ["1235_3"]
    # A pending range is every element it holds...
    assert expand("1235_[1-3]") == ["1235_1", "1235_2", "1235_3"]
    # ...including a mixed list...
    assert expand("1235_[1,3-5]") == ["1235_1", "1235_3", "1235_4", "1235_5"]
    # ...and the throttle suffix is not an element.
    assert expand("1235_[1-2%4]") == ["1235_1", "1235_2"]
    # A bare base id with array handles counts as all of them; otherwise a 40-element
    # array would be one outstanding job.
    assert expand("1235", ["1235_1", "1235_2", "9"]) == ["1235_1", "1235_2"]


def test_wait_all_counts_handles_not_queue_lines(monkeypatch, caplog):
    """One pending array line stands for as many jobs as it has elements."""
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout="9_[1-3]|Priority|PENDING|0:00|rb:basic\n",
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    handles = [JobHandle(f"9_{i}", _spec(run_id=i)) for i in (1, 2, 3)]

    with caplog.at_level(logging.INFO):
        SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(handles)

    progress = [
        r for r in caplog.records if r.__dict__.get("rtl_event") == "dispatch.progress"
    ]
    assert progress, "expected a progress record"
    assert progress[0].__dict__["rtl_fields"]["remaining"] == 3
    assert progress[0].__dict__["rtl_fields"]["total"] == 3
    assert progress[0].__dict__["rtl_fields"]["pending"] == 3


def test_progress_names_the_longest_running_job(monkeypatch, caplog):
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout=(
                    "9_1|None|RUNNING|8:02|rb:demo_alu\n"
                    "9_2|None|RUNNING|0:11|rb:demo_fifo\n"
                    "9_3|Priority|PENDING|0:00|rb:demo_mem\n"
                ),
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    handles = [JobHandle(f"9_{i}", _spec(run_id=i)) for i in (1, 2, 3)]

    with caplog.at_level(logging.INFO):
        SlurmDispatchBackend(DispatchConfigFile().initialise()).wait_all(handles)

    fields = [
        r.__dict__["rtl_fields"]
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.progress"
    ][0]
    assert (fields["running"], fields["pending"]) == (2, 1)
    assert fields["longest_job"] == "rb:demo_alu"
    assert fields["longest_s"] == 482.0


def test_max_wait_fails_loud_with_the_outstanding_ids(monkeypatch, caplog):
    """An unbounded wait would turn a stuck queue into a silent hang, so `max-wait`
    fails with the outstanding ids.
    """
    import logging

    never_drains = SimpleNamespace(
        returncode=0, stdout="9_[1-3]|Priority|PENDING|0:00|rb:basic\n", stderr=""
    )
    calls = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        return never_drains

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    # Every sleep advances a fake clock past the deadline.
    clock = {"now": 0.0}
    monkeypatch.setattr(
        slurm_module.time,
        "sleep",
        lambda s: clock.__setitem__("now", clock["now"] + 100),
    )
    monkeypatch.setattr(slurm_module.time, "monotonic", lambda: clock["now"])

    cfg = DispatchConfigFile(max_wait=60.0).initialise()
    handles = [JobHandle(f"9_{i}", _spec(run_id=i)) for i in (1, 2, 3)]
    with caplog.at_level(logging.WARNING):
        with pytest.raises(FatalRtlBuddyError) as excinfo:
            SlurmDispatchBackend(cfg).wait_all(handles)

    assert "9_[1-3]" in str(excinfo.value)
    assert "max-wait" in str(excinfo.value)
    warnings = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.max_wait_exceeded"
    ]
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    assert warnings[0].__dict__["rtl_fields"]["jobs"] == ["9_[1-3]"]


def test_cancelled_warning_carries_the_grouped_ids(monkeypatch, caplog):
    import logging

    calls, results = [], []
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.WARNING):
        backend.cancel_all(
            [
                JobHandle("500_1", _spec()),
                JobHandle("500_2", _spec()),
                JobHandle("42", _spec()),
            ]
        )

    (record,) = [
        r for r in caplog.records if r.__dict__.get("rtl_event") == "dispatch.cancelled"
    ]
    assert record.__dict__["rtl_fields"]["job_ids"] == ["500_[1-2]", "42"]
    assert "500_[1-2]" in record.message


def test_retry_delay_becomes_a_begin_flag(monkeypatch):
    """The scheduler serves the retry backoff via ``--begin``, so the delayed job
    stays PENDING and holds no reservation.
    """
    calls, results = [], [SimpleNamespace(returncode=0, stdout="9\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec(), delay_sec=90.0)

    (argv,) = calls
    assert "--begin=now+90" in argv


def test_no_begin_flag_without_a_delay(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="9\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec())

    (argv,) = calls
    assert not any(a.startswith("--begin") for a in argv)


@pytest.mark.parametrize(
    "delay, expected",
    [
        (0.0, None),
        (0.4, None),  # rounds to 0 s: an inert `now+0` is not emitted
        (1.6, "--begin=now+2"),
        (63.2, "--begin=now+63"),
        (600.0, "--begin=now+600"),
    ],
)
def test_begin_flag_rounds_to_whole_seconds(monkeypatch, delay, expected):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="9\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit(_spec(), delay_sec=delay)

    (argv,) = calls
    begin = [a for a in argv if a.startswith("--begin")]
    assert begin == ([expected] if expected else [])


def test_delayed_submit_still_carries_reservation_and_dependency(monkeypatch):
    """A retry is a normal submit plus a hold."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="9\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--partition=verif"]).initialise()
    )

    backend.submit(_spec(), dependency="88", delay_sec=30.0)

    (argv,) = calls
    assert "--begin=now+30" in argv
    assert "--dependency=afterok:88" in argv
    assert "--time=01:00:00" in argv
    assert "--partition=verif" in argv
    # sbatch-args stay last, so a site value still wins any duplicate.
    assert argv.index("--begin=now+30") < argv.index("--partition=verif")


def test_submitted_event_records_the_backoff(monkeypatch, caplog):
    import logging

    calls, results = [], [SimpleNamespace(returncode=0, stdout="9\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.INFO):
        backend.submit(_spec(), delay_sec=45.0)

    (record,) = [
        r for r in caplog.records if r.__dict__.get("rtl_event") == "dispatch.submitted"
    ]
    assert record.__dict__["rtl_fields"]["begin_delay_sec"] == 45.0


def test_max_wait_is_widened_by_a_backoff_the_head_asked_for(monkeypatch):
    """A job held on ``--begin`` is PENDING for the whole backoff, so `max-wait` is
    widened by the backoff the head asked for.
    """
    pending = SimpleNamespace(
        returncode=0, stdout="9|BeginTime|PENDING|0:00|rb:basic\n", stderr=""
    )
    drained = SimpleNamespace(returncode=0, stdout="", stderr="")
    clock = {"now": 0.0}

    def _install(monkeypatch):
        """Fresh squeue transcript + fake clock: pending twice, then gone."""
        clock["now"] = 0.0
        polls = iter([pending, pending, drained])
        monkeypatch.setattr(
            slurm_module.subprocess,
            "run",
            lambda argv, capture_output=True, text=True, cwd=None, timeout=None: next(
                polls
            ),
        )
        monkeypatch.setattr(
            slurm_module.time,
            "sleep",
            lambda s: clock.__setitem__("now", clock["now"] + 100),
        )
        monkeypatch.setattr(slurm_module.time, "monotonic", lambda: clock["now"])

    cfg = DispatchConfigFile(max_wait=60.0).initialise()
    handles = [JobHandle("9", _spec())]

    # 100 s of held-and-pending is past a bare 60 s budget...
    _install(monkeypatch)
    with pytest.raises(FatalRtlBuddyError, match="max-wait"):
        SlurmDispatchBackend(cfg).wait_all(handles)

    # ...but not past 60 s plus the 600 s hold the head imposed.
    _install(monkeypatch)
    SlurmDispatchBackend(cfg).wait_all(handles, extra_wait=600.0)
    assert clock["now"] == 200.0


def test_every_submit_path_states_cpus_per_task_on_the_command_line(
    monkeypatch, tmp_path
):
    """Every submit path passes the cpus-per-task flag on the command line.

    Command line beats environment in sbatch, so `SBATCH_CPUS_PER_TASK` never
    overrides it, which is why `cpu_request_overrides()` ignores that variable. All
    three paths are pinned here because a conditional flag would break that
    reasoning.
    """
    from rtl_buddy.dispatch.base import BuildJobSpec

    def _argv_of(submit):
        # Only sbatch gets a job id; the build path's squeue dedup probe is answered
        # with an empty queue and left out of the answer.
        calls = []

        def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
            calls.append(list(argv))
            stdout = "7\n" if argv[0] == "sbatch" else ""
            return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

        monkeypatch.setattr(slurm_module.subprocess, "run", run)
        backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
        submit(backend)
        (argv,) = [a for a in calls if a[0] == "sbatch"]
        return argv

    sim = _argv_of(lambda b: b.submit(_spec()))
    array = _argv_of(
        lambda b: b.submit_array(
            [_spec(run_id=i) for i in (1, 2)],
            array_dir=tmp_path / "array",
            max_parallel=2,
        )
    )
    build = _argv_of(
        lambda b: b.submit_build(
            BuildJobSpec(
                suite_dir="/proj/verif/blk",
                test_config_path="/proj/verif/blk/tests.yaml",
                resources=JobResources(cpus=8, mem="16G", time="02:00:00"),
                reg_level=0,
                log_path=None,
            )
        )
    )

    for argv in (sim, array, build):
        assert any(a.startswith("--cpus-per-task=") for a in argv), argv
        # None of them states the task or node counts, so the SBATCH_* variables for
        # those do reach sbatch and count as overrides.
        assert not any(
            a.startswith(("--ntasks", "-n", "--nodes", "-N")) for a in argv
        ), argv


def test_effective_sbatch_args_is_what_the_backend_will_append():
    """Right-sizing reads its cpu overrides from here.

    The backend is built once before the suite loop and keeps its list however
    `root_cfg` is later rebuilt, so the snapshot comes from the backend, not the
    current `cfg-dispatch`.
    """
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--partition=verif", "--ntasks=4"]).initialise()
    )
    args = backend.effective_sbatch_args
    assert "--partition=verif" in args and "--ntasks=4" in args
    # ...including the accounting rate it prepends, since that is submitted too.
    assert any(a.startswith("--acctg-freq") for a in args)
    # It is the same list every submission appends, not an early copy.
    assert args is backend.sbatch_args

    bare = SlurmDispatchBackend(DispatchConfigFile().initialise())
    assert not [a for a in bare.effective_sbatch_args if not a.startswith("--acctg")]


def _events(caplog, event):
    """The `rtl_fields` of every record logged for one rtl_event."""
    return [
        r.__dict__["rtl_fields"]
        for r in caplog.records
        if r.__dict__.get("rtl_event") == event
    ]


def _array_ranges(calls):
    """The `--array=` value of every sbatch call, in submission order."""
    return [
        arg.split("=", 1)[1]
        for argv in calls
        for arg in argv
        if arg.startswith("--array=")
    ]


def test_a_group_larger_than_max_array_size_is_split_across_arrays(
    monkeypatch, tmp_path
):
    """A group larger than MaxArraySize is chunked into several arrays instead of
    being refused by `sbatch --array=1-1128` on a MaxArraySize=1001 cluster.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    # max-array-size is Slurm's MaxArraySize: the largest task index is one below it,
    # so 5 means at most four elements per array.
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=5).initialise())

    specs = [_spec(run_id=i) for i in range(1, 11)]
    array_dir = tmp_path / "array-001"
    handles = backend.submit_array(specs, array_dir=array_dir)

    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]
    # Concatenated in spec order, so collection sees one logical group.
    assert [h.job_id for h in handles] == [
        "100_1",
        "100_2",
        "100_3",
        "100_4",
        "101_1",
        "101_2",
        "101_3",
        "101_4",
        "102_1",
        "102_2",
    ]
    assert [h.spec for h in handles] == specs

    # One manifest per slice, each covering exactly its own elements, so %a maps 1:1
    # onto a manifest line.
    for index, expected in ((1, 4), (2, 4), (3, 2)):
        slice_dir = array_dir / f"slice-{index}"
        assert len((slice_dir / "manifest.txt").read_text().splitlines()) == expected
        assert (slice_dir / "array.sh").read_text().startswith("#!/bin/bash")
        assert f"--output={slice_dir}/slurm-%a.log" in calls[index - 1]
        assert calls[index - 1][-2:] == [
            str(slice_dir / "array.sh"),
            str(slice_dir / "manifest.txt"),
        ]
    assert "--run-id 5" in (array_dir / "slice-2" / "manifest.txt").read_text()

    # Element logs never collide across slices: each is under its own slice.
    assert specs[0].log_path == array_dir / "slice-1" / "slurm-1.log"
    assert specs[4].log_path == array_dir / "slice-2" / "slurm-1.log"
    assert specs[9].log_path == array_dir / "slice-3" / "slurm-2.log"

    # The job name says which slice of the group this array is.
    names = [a for argv in calls for a in argv if a.startswith("--job-name=")]
    assert names == [
        "--job-name=rb:basic+3/1",
        "--job-name=rb:basic+3/2",
        "--job-name=rb:basic+1/3",
    ]


def test_a_group_within_the_limit_keeps_todays_single_array_layout(
    monkeypatch, tmp_path
):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=11).initialise())

    specs = [_spec(run_id=i) for i in range(1, 11)]
    array_dir = tmp_path / "array-001"
    backend.submit_array(specs, array_dir=array_dir)

    assert _array_ranges(calls) == ["1-10"]
    # No slice-N/ subdirectory: unchunked artefact paths do not move.
    assert (array_dir / "manifest.txt").exists()
    assert not (array_dir / "slice-1").exists()
    assert specs[0].log_path == array_dir / "slurm-1.log"


def test_an_unknown_limit_submits_one_array_as_before(monkeypatch, tmp_path, caplog):
    """With no `scontrol` and no config override, chunking is off, not guessed."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("INFO"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )

    assert _array_ranges(calls) == ["1-10"]
    assert len(_events(caplog, "dispatch.max_array_size_unknown")) == 1
    # The single-array event still reports itself as one slice of one.
    (fields,) = _events(caplog, "dispatch.array_submitted")
    assert (fields["slice"], fields["slices"]) == (1, 1)


def test_the_throttle_applies_per_slice(monkeypatch, tmp_path):
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=5).initialise())

    backend.submit_array(
        [_spec(run_id=i) for i in range(1, 11)],
        array_dir=tmp_path / "arr",
        max_parallel=3,
    )
    # %N caps each array, so peak concurrency is slices x N; the last slice is smaller
    # than the cap and needs no throttle.
    assert _array_ranges(calls) == ["1-4%3", "1-4%3", "1-2"]


def test_max_array_size_is_read_from_scontrol_once_per_backend(monkeypatch, tmp_path):
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102, 103)
    ]
    probes = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:2]) == ["scontrol", "show"]:
            probes.append((list(argv), cwd, timeout))
            return _scontrol_result(4)
        return _fake_run(calls, results)(
            argv, capture_output=capture_output, text=text, cwd=cwd, timeout=timeout
        )

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array(
        [_spec(run_id=i) for i in (1, 2, 3, 4)], array_dir=tmp_path / "a"
    )
    backend.submit_array(
        [_spec(run_id=i) for i in (5, 6, 7, 8)], array_dir=tmp_path / "b"
    )

    # MaxArraySize 4 means task indices 0..3, so at most three 1-based elements.
    assert _array_ranges(calls) == ["1-3", "1-1", "1-3", "1-1"]
    # Resolved once and cached: the second group re-uses the first probe.
    assert len(probes) == 1
    argv, cwd, timeout = probes[0]
    assert argv == ["scontrol", "show", "config"]
    assert cwd == "/proj/verif/blk"  # explicit, per the engineering guidelines
    assert timeout is not None  # time-boxed: a wedged scontrol must not hang


def test_the_configured_limit_wins_over_scontrol(monkeypatch, tmp_path):
    """A site whose submit host has no usable `scontrol` pins the value."""
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101)
    ]
    probed = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:2]) == ["scontrol", "show"]:
            probed.append(list(argv))
            return _scontrol_result(1001)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=3).initialise())

    backend.submit_array(
        [_spec(run_id=i) for i in (1, 2, 3, 4)], array_dir=tmp_path / "a"
    )

    assert _array_ranges(calls) == ["1-2", "1-2"]
    # The probe still runs because it is the only source of the second ceiling,
    # `max_array_tasks`, but its MaxArraySize does not win.
    assert probed == [["scontrol", "show", "config"]]


def test_both_ceilings_pinned_need_no_probe_at_all(monkeypatch, tmp_path):
    """A site with no scontrol states both ceilings, and nothing is shelled out."""
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101)
    ]
    probed = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            probed.append(list(argv))
            return _scontrol_result(1001)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    cfg = DispatchConfigFile(max_array_size=1001, max_array_tasks=2).initialise()
    backend = SlurmDispatchBackend(cfg)

    backend.submit_array(
        [_spec(run_id=i) for i in (1, 2, 3, 4)], array_dir=tmp_path / "a"
    )
    assert probed == []
    assert _array_ranges(calls) == ["1-2", "1-2"]


def test_an_unusable_scontrol_answer_disables_chunking_loudly(
    monkeypatch, tmp_path, caplog
):
    """rc=0 but no MaxArraySize line: the limit is unknown, and that is logged once."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="7\n", stderr="")]

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:2]) == ["scontrol", "show"]:
            return SimpleNamespace(
                returncode=0, stdout="SlurmVersion = 24.05\n", stderr=""
            )
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("INFO"):
        backend.submit_array(
            [_spec(run_id=i) for i in (1, 2, 3)], array_dir=tmp_path / "a"
        )

    assert _array_ranges(calls) == ["1-3"]
    # The log line matters because sbatch will otherwise refuse the groups with
    # nothing in the log to say why.
    (fields,) = _events(caplog, "dispatch.max_array_size_unknown")
    assert "no usable MaxArraySize" in fields["error"]


def test_a_wedged_scontrol_does_not_fail_the_submit(monkeypatch, tmp_path, caplog):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="7\n", stderr="")]

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:2]) == ["scontrol", "show"]:
            raise slurm_module.subprocess.TimeoutExpired(cmd=argv, timeout=timeout or 0)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("INFO"):
        backend.submit_array(
            [_spec(run_id=i) for i in (1, 2, 3)], array_dir=tmp_path / "a"
        )

    assert _array_ranges(calls) == ["1-3"]
    assert len(_events(caplog, "dispatch.max_array_size_unknown")) == 1


def test_a_refused_array_names_the_unread_limit(monkeypatch, tmp_path):
    """A refused array names the unread limit on the console.

    `Invalid job array specification` is an oversized group, and the probe only
    says so at INFO, which a default console hides. The error that fails the run
    carries the fix.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid job array specification",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    assert "Invalid job array specification" in str(excinfo.value)
    assert "cfg-dispatch.max-array-size" in str(excinfo.value)


def test_an_unrelated_submit_failure_offers_no_red_herring(monkeypatch, tmp_path):
    """An unknown limit is not blamed for every rejected submit.

    An invalid account, partition or QoS has its own recovery action, and a
    MaxArraySize hint would bury it.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid partition name specified",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    # The limit is unknown here, so the other guard alone must be what keeps the hint
    # away.
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    assert "Invalid partition name" in str(excinfo.value)
    assert "max-array-size" not in str(excinfo.value)


def test_a_refused_array_within_a_known_limit_points_at_the_override(
    monkeypatch, tmp_path
):
    """An array refused within a known limit points at the override without claiming
    the limit could not be read.

    The cluster enforces a limit it did not report, and the message still names the
    knob that fixes it.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid job array specification",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=1001).initialise())

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    message = str(excinfo.value)
    assert "Invalid job array specification" in message
    # 1000 = the pinned MaxArraySize of 1001 minus its exclusive index bound.
    assert "1000 element(s) per array" in message
    assert "read from config" in message
    assert "lower cfg-dispatch.max-array-size" in message
    # ...and not the unknown-limit sentence, which would be false here.
    assert "could not be read" not in message


def test_a_failed_slice_cancels_the_slices_already_submitted(monkeypatch, tmp_path):
    """A mid-group failure cancels its own earlier slices, because the caller only
    learns of handles the call returns.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout="100\n", stderr=""),
        SimpleNamespace(returncode=1, stdout="", stderr="Invalid job array"),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=5).initialise())

    with pytest.raises(FatalRtlBuddyError, match="sbatch array submit failed"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )

    assert calls[-1] == ["scancel", "100"]


_MAX_JOB_COUNT = (
    "sbatch: error: Slurm job queue full, sleeping and retrying.\n"
    "sbatch: error: Batch job submission failed: MaxJobCount limit reached"
)


class _FakeClock:
    """Stands in for the `time` module in slurm.py: sleeping advances the clock."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def __getattr__(self, name):
        import time

        return getattr(time, name)


@pytest.mark.parametrize(
    "refusal",
    [
        _MAX_JOB_COUNT,
        "sbatch: error: Batch job submission failed: I/O error writing script/environment to file",
    ],
)
def test_a_transiently_refused_array_is_resubmitted(
    monkeypatch, tmp_path, caplog, refusal
):
    """A rejected submission waits and retries the same array."""
    import logging

    calls = []
    results = [
        SimpleNamespace(returncode=1, stdout="", stderr=refusal),
        SimpleNamespace(returncode=1, stdout="", stderr=refusal),
        SimpleNamespace(returncode=0, stdout="100\n", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.WARNING):
        handles = backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )

    assert [h.job_id for h in handles] == ["100_1", "100_2", "100_3"]
    assert len(calls) == 3 and calls[0] == calls[2]
    assert clock.sleeps == [30, 60]
    deferred = [
        r
        for r in caplog.records
        if getattr(r, "rtl_event", None) == "dispatch.submit_deferred"
    ]
    assert [r.rtl_fields["attempt"] for r in deferred] == [1, 2]
    assert deferred[0].rtl_fields["jobs"] == 3
    assert refusal.splitlines()[-1] in deferred[0].rtl_fields["error"]


def test_a_queue_that_stays_full_fails_naming_the_refusal(monkeypatch, tmp_path):
    """The backoff is bounded; the failure carries the job count and sbatch's message."""
    calls = []
    results = [
        SimpleNamespace(returncode=1, stdout="", stderr=_MAX_JOB_COUNT)
        for _ in range(50)
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )

    assert clock.sleeps == [30, 60, 120, 240, 300, 300, 300, 300]
    assert sum(clock.sleeps) <= slurm_module.SUBMIT_RETRY_DEADLINE_SEC
    assert len(calls) == len(clock.sleeps) + 1
    message = str(excinfo.value)
    assert "sbatch array submit failed (3 jobs, rc=1)" in message
    assert "still refused after 8 retries over 1650s" in message
    assert "MaxJobCount limit reached" in message


def test_a_permanent_refusal_is_not_retried(monkeypatch, tmp_path):
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: Invalid account",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError, match="Invalid account") as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    assert clock.sleeps == []
    assert len(calls) == 1
    assert "still refused" not in str(excinfo.value)


def test_a_single_job_refused_at_max_job_count_is_resubmitted(monkeypatch):
    calls = []
    results = [
        SimpleNamespace(returncode=1, stdout="", stderr=_MAX_JOB_COUNT),
        SimpleNamespace(returncode=0, stdout="500\n", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert backend.submit(_spec()).job_id == "500"
    assert clock.sleeps == [30]


_IO_ERROR = (
    "sbatch: error: Batch job submission failed: "
    "I/O error writing script/environment to file"
)
_SOCKET_TIMEOUT = (
    "sbatch: error: Batch job submission failed: "
    "Socket timed out on send/recv operation"
)


def _squeue_time(offset_sec: float = 0.0) -> str:
    """A submit time as squeue prints it, ``offset_sec`` from now in local time."""
    import datetime
    import time

    return datetime.datetime.fromtimestamp(time.time() + offset_sec).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )


def _scripted_queue(calls, sbatch, searches=()):
    """subprocess.run stand-in answering each command from its own script.

    ``sbatch`` holds (returncode, stdout, stderr) per submission; ``searches`` the
    stdout of each search for an unanswered submission's job (``None`` makes that
    search fail). The build job's dedup probe finds nothing; ``scancel`` and the array
    limit probe succeed. Every call is recorded, and an unscripted one fails the test.
    """
    sbatch, searches = list(sbatch), list(searches)

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        argv = list(argv)
        if argv[0] == "scontrol":
            return _scontrol_result(None)
        calls.append(argv)
        if argv[0] == "sbatch":
            rc, out, err = sbatch.pop(0)
            return SimpleNamespace(returncode=rc, stdout=out, stderr=err)
        if argv[0] == "squeue" and "--format=%F|%V|%Z" in argv:
            out = searches.pop(0)
            if out is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="timed out")
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        if argv[0] == "squeue":
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if argv[0] == "scancel":
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected command {argv}")

    return run


def _submit_sim(backend, tmp_path):
    return [backend.submit(_spec())]


def _submit_elab(backend, tmp_path):
    from rtl_buddy.dispatch.base import ElabJobSpec

    spec = ElabJobSpec(
        model_name="top",
        profile_name="lint",
        suite_dir="/proj/verif/blk",
        model_config_path="/proj/verif/blk/models.yaml",
        result_json=tmp_path / "elab.json",
    )
    return [backend.submit(spec)]


def _submit_array(backend, tmp_path):
    return backend.submit_array(
        [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
    )


def _submit_build(backend, tmp_path):
    return [backend.submit_build(_build_spec())]


def _submit_verilate(backend, tmp_path):
    return [backend.submit_build(_build_spec(phase=base_module.BUILD_PHASE_VERILATE))]


def _submit_coverage(backend, tmp_path):
    from rtl_buddy.dispatch.base import CoverageJobSpec

    spec = CoverageJobSpec(
        suite_dir="/proj/verif/blk",
        spec_json=tmp_path / "cov.json",
        result_json=tmp_path / "cov-result.json",
    )
    return [backend.submit_coverage(spec)]


def _submit_pnr_stage(backend, tmp_path):
    from rtl_buddy.dispatch.base import PnrStageJobSpec

    spec = PnrStageJobSpec(
        suite_dir="/proj/pd/blk",
        run_name="blk",
        run_dir="/proj/pd/blk/artefacts/blk",
        stage="cts",
        openroad="openroad",
        pnr_log="/proj/pd/blk/artefacts/blk/pnr.log",
    )
    return [backend.submit_pnr_stage(spec)]


def _guard_through_run(monkeypatch):
    """Send the P&R stage's guarded sbatch through the faked ``subprocess.run``."""

    def guarded(self, cmd, *, spec, abandon):
        proc = slurm_module.subprocess.run(cmd, capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    monkeypatch.setattr(SlurmDispatchBackend, "_guarded_sbatch", guarded)


# (submit, what the failure names, the directory the job works in)
_SUBMIT_KINDS = {
    "sim": (_submit_sim, "sbatch failed for sim job basic (rc=1)", "/proj/verif/blk"),
    "elab": (
        _submit_elab,
        "sbatch failed for elab job top:lint (rc=1)",
        "/proj/verif/blk",
    ),
    "array": (
        _submit_array,
        "sbatch array submit failed (3 jobs, rc=1)",
        "/proj/verif/blk",
    ),
    "build": (_submit_build, "sbatch failed for build job (rc=1)", "/proj/verif/blk"),
    "verilate": (
        _submit_verilate,
        "sbatch failed for verilate job (rc=1)",
        "/proj/verif/blk",
    ),
    "coverage": (
        _submit_coverage,
        "sbatch failed for the coverage job (rc=1)",
        "/proj/verif/blk",
    ),
    "pnr-stage": (
        _submit_pnr_stage,
        "sbatch failed for pnr:blk:cts (rc=1)",
        "/proj/pd/blk",
    ),
}


def _kind_backend(monkeypatch, kind, calls, sbatch, searches=()):
    monkeypatch.setattr(
        slurm_module.subprocess, "run", _scripted_queue(calls, sbatch, searches)
    )
    if kind == "pnr-stage":
        _guard_through_run(monkeypatch)
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    monkeypatch.delenv("SBATCH_DEPENDENCY", raising=False)
    return SlurmDispatchBackend(DispatchConfigFile().initialise()), clock


def _sbatch_calls(calls):
    return [argv for argv in calls if argv[0] == "sbatch"]


def _job_name(argv):
    return slurm_module._last_long_option(argv, "--job-name")


@pytest.mark.parametrize("kind", list(_SUBMIT_KINDS))
def test_every_submit_kind_is_resubmitted_after_an_io_error_refusal(
    monkeypatch, tmp_path, kind
):
    """#1062: the controller's script-write I/O error is retried for each kind of job."""
    submit, _message, _workdir = _SUBMIT_KINDS[kind]
    calls = []
    backend, clock = _kind_backend(
        monkeypatch, kind, calls, [(1, "", _IO_ERROR), (0, "700\n", "")]
    )

    handles = submit(backend, tmp_path)

    sbatch = _sbatch_calls(calls)
    assert len(sbatch) == 2 and sbatch[0] == sbatch[1]
    assert clock.sleeps == [30]
    assert {h.job_id.partition("_")[0] for h in handles} == {"700"}
    assert not [argv for argv in calls if argv[0] == "scancel"]


@pytest.mark.parametrize("kind", list(_SUBMIT_KINDS))
def test_an_io_error_past_the_budget_names_the_job_kind_and_the_error(
    monkeypatch, tmp_path, kind
):
    """#1062: the run's cause names what was being submitted and sbatch's message."""
    submit, message, _workdir = _SUBMIT_KINDS[kind]
    calls = []
    backend, clock = _kind_backend(monkeypatch, kind, calls, [(1, "", _IO_ERROR)] * 9)

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        submit(backend, tmp_path)

    assert len(_sbatch_calls(calls)) == 9
    text = str(excinfo.value)
    assert text.startswith(message)
    assert "still refused after 8 retries over 1650s" in text
    assert "I/O error writing script/environment to file" in text
    # A refusal queued nothing, so there is nothing to look for.
    assert "not resubmitted" not in text


@pytest.mark.parametrize("kind", list(_SUBMIT_KINDS))
def test_an_unanswered_submission_found_in_the_queue_is_taken_not_resubmitted(
    monkeypatch, tmp_path, caplog, kind
):
    """#1062: after a socket timeout the job may be queued, so it is looked for, never
    submitted again; the job found is the submission's.
    """
    import logging

    submit, _message, workdir = _SUBMIT_KINDS[kind]
    calls = []
    backend, clock = _kind_backend(
        monkeypatch,
        kind,
        calls,
        [(1, "", _SOCKET_TIMEOUT)],
        # Not there yet on the first search; queued by the second, as an array is
        # listed once per task.
        ["", f"812|{_squeue_time()}|{workdir}\n812|{_squeue_time()}|{workdir}\n"],
    )

    with caplog.at_level(logging.WARNING):
        handles = submit(backend, tmp_path)

    sbatch = _sbatch_calls(calls)
    assert len(sbatch) == 1
    assert {h.job_id.partition("_")[0] for h in handles} == {"812"}
    assert clock.sleeps == [30, 60]
    searches = [a for a in calls if a[0] == "squeue" and "--states=all" in a]
    assert len(searches) == 2
    assert f"--name={_job_name(sbatch[0])}" in searches[0]
    events = [getattr(r, "rtl_event", None) for r in caplog.records]
    assert events.count("dispatch.submit_unanswered") == 2
    adopted = next(
        r for r in caplog.records if r.rtl_event == "dispatch.submit_adopted"
    )
    assert adopted.rtl_fields["job_id"] == "812"
    assert not [argv for argv in calls if argv[0] == "scancel"]


@pytest.mark.parametrize("kind", list(_SUBMIT_KINDS))
def test_an_unanswered_submission_never_found_fails_without_a_resubmit(
    monkeypatch, tmp_path, kind
):
    """#1062: with no job found by the deadline the run fails naming the kind, sbatch's
    error and how to find the job if the controller queued it late.
    """
    submit, message, _workdir = _SUBMIT_KINDS[kind]
    calls = []
    backend, clock = _kind_backend(
        monkeypatch,
        kind,
        calls,
        [(1, "", _SOCKET_TIMEOUT)],
        # A failed search is no evidence either way.
        ["", None, ""],
    )

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        submit(backend, tmp_path)

    sbatch = _sbatch_calls(calls)
    assert len(sbatch) == 1
    # 30 + 60 + 120 = 210 s; another 240 s wait would pass the 300 s deadline.
    assert clock.sleeps == [30, 60, 120]
    text = str(excinfo.value)
    name = _job_name(sbatch[0])
    assert text.startswith(message)
    assert (
        f"(not resubmitted; no job named {name} found in the queue after 3 searches "
        "over 210s, 1 of which could not read the queue)"
    ) in text
    assert "Socket timed out on send/recv operation" in text
    assert f"squeue --user=$USER --name={name}" in text


def test_jobs_that_cannot_be_the_unanswered_submission_are_not_taken(monkeypatch):
    """Only a job named like the submission, in its directory, submitted since the
    attempt and not already this run's counts.
    """
    calls = []
    backend, clock = _kind_backend(
        monkeypatch,
        "sim",
        calls,
        [(0, "500\n", ""), (1, "", _SOCKET_TIMEOUT)],
        [
            # This run's own earlier job, a job from long before, another directory.
            f"500|{_squeue_time()}|/proj/verif/blk\n"
            f"400|{_squeue_time(-3600)}|/proj/verif/blk\n"
            f"801|{_squeue_time()}|/proj/verif/other\n"
            f"802|N/A|/proj/verif/blk\n",
            f"500|{_squeue_time()}|/proj/verif/blk\n"
            f"803|{_squeue_time(-5)}|/proj/verif/blk/\n",
        ],
    )

    assert backend.submit(_spec()).job_id == "500"
    # The second search finds the submission, within the clock skew allowed.
    assert backend.submit(_spec()).job_id == "803"
    assert len(_sbatch_calls(calls)) == 2


def test_several_jobs_that_could_be_the_unanswered_submission_take_none(monkeypatch):
    calls = []
    backend, clock = _kind_backend(
        monkeypatch,
        "build",
        calls,
        [(1, "", _SOCKET_TIMEOUT)],
        [
            f"801|{_squeue_time()}|/proj/verif/blk\n802|{_squeue_time()}|/proj/verif/blk\n"
        ],
    )

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_build(_build_spec())

    assert len(_sbatch_calls(calls)) == 1
    assert clock.sleeps == [30]
    text = str(excinfo.value)
    assert "2 jobs named rb-build-" in text
    assert "(801, 802), so none was taken as this one" in text


def test_an_unanswered_submission_is_not_searched_across_several_clusters(
    monkeypatch,
):
    """No one queue holds a job Slurm routes at submit, so none is taken or resubmitted."""
    calls = []
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _scripted_queue(calls, [(1, "", _SOCKET_TIMEOUT)]),
    )
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--clusters=a,b"]).initialise()
    )

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit(_spec())
    assert [argv[0] for argv in calls] == ["sbatch"]
    assert clock.sleeps == []
    text = str(excinfo.value)
    assert text.startswith(
        "sbatch failed for sim job basic (rc=1) (not resubmitted; the queue was not "
        "searched: sbatch-args select several clusters (a,b)"
    )
    assert "`squeue -M a,b --user=$USER --name=rb:basic`" in text


def test_a_transient_refusal_then_an_unanswered_attempt_searches_from_that_attempt(
    monkeypatch,
):
    calls = []
    backend, clock = _kind_backend(
        monkeypatch,
        "sim",
        calls,
        [(1, "", _IO_ERROR), (1, "", _SOCKET_TIMEOUT)],
        [f"900|{_squeue_time()}|/proj/verif/blk\n"],
    )

    assert backend.submit(_spec()).job_id == "900"
    assert clock.sleeps == [30, 30]
    assert len(_sbatch_calls(calls)) == 2


def test_an_accepted_slice_is_reported_before_the_next_is_refused_and_waited_on(
    monkeypatch, tmp_path
):
    """The hooks see slice 1 before the backend sleeps to resubmit slice 2."""
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout="100\n", stderr=""),
        SimpleNamespace(returncode=1, stdout="", stderr=_MAX_JOB_COUNT),
        SimpleNamespace(returncode=0, stdout="200\n", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    clock = _FakeClock()
    monkeypatch.setattr(slurm_module, "time", clock)
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=3).initialise())
    events = []
    clock_sleep = clock.sleep
    clock.sleep = lambda seconds: (
        events.append(("sleep", seconds)),
        clock_sleep(seconds),
    )

    with backend.submission_hooks(
        on_accepted=lambda handles: events.append(
            ("accepted", [h.job_id for h in handles])
        ),
        before_wait=lambda: events.append(("before_wait",)),
    ):
        handles = backend.submit_array(
            [_spec(run_id=i) for i in range(1, 5)], array_dir=tmp_path / "arr"
        )

    assert [h.job_id for h in handles] == ["100_1", "100_2", "200_1", "200_2"]
    assert events == [
        ("accepted", ["100_1", "100_2"]),
        ("before_wait",),
        ("sleep", 30),
        ("accepted", ["200_1", "200_2"]),
    ]


def test_a_single_job_reports_its_acceptance_and_the_wait_before_a_resubmit(
    monkeypatch,
):
    calls = []
    results = [
        SimpleNamespace(returncode=1, stdout="", stderr=_MAX_JOB_COUNT),
        SimpleNamespace(returncode=0, stdout="500\n", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module, "time", _FakeClock())
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    events = []

    with backend.submission_hooks(
        on_accepted=lambda handles: events.append([h.job_id for h in handles]),
        before_wait=lambda: events.append("before_wait"),
    ):
        backend.submit(_spec())

    assert events == ["before_wait", ["500"]]


def test_a_slice_whose_acceptance_hook_is_interrupted_is_still_cancelled(
    monkeypatch, tmp_path
):
    """Ctrl-C inside the hook must not leak the slice it was recording."""
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout="100\n", stderr=""),
        SimpleNamespace(returncode=0, stdout="200\n", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=3).initialise())
    cancelled = []
    monkeypatch.setattr(
        backend,
        "cancel_all",
        lambda handles: cancelled.extend(h.job_id for h in handles),
    )

    def on_accepted(handles):
        if handles[0].job_id.startswith("200"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        with backend.submission_hooks(on_accepted=on_accepted):
            backend.submit_array(
                [_spec(run_id=i) for i in range(1, 5)], array_dir=tmp_path / "arr"
            )

    assert cancelled == ["100_1", "100_2", "200_1", "200_2"]


def test_a_single_job_whose_acceptance_hook_is_interrupted_is_cancelled(monkeypatch):
    calls = []
    results = [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    cancelled = []
    monkeypatch.setattr(
        backend,
        "cancel_all",
        lambda handles: cancelled.extend(h.job_id for h in handles),
    )

    def on_accepted(handles):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        with backend.submission_hooks(on_accepted=on_accepted):
            backend.submit(_spec())

    assert cancelled == ["500"]


def test_selected_cluster_reads_every_spelling_and_takes_the_last():
    """sbatch takes four forms of the cluster option and a later one overrides an
    earlier.
    """
    parse = slurm_module._selected_cluster
    assert parse([]) is None
    assert parse(["--partition=verif"]) is None
    assert parse(["-M", "remote"]) == "remote"
    assert parse(["-Mremote"]) == "remote"
    assert parse(["--clusters=remote"]) == "remote"
    assert parse(["--clusters", "remote"]) == "remote"
    assert parse(["--cluster=remote"]) == "remote"
    # A project appending an override to a shared list must win here as it wins at
    # submit.
    assert parse(["-M", "first", "--clusters=second"]) == "second"
    # A dangling option selects nothing rather than consuming the next flag.
    assert parse(["--partition=verif", "-M"]) is None


def test_selected_cluster_ignores_prefixes_sbatch_itself_refuses():
    """`--clusters` has no accepted abbreviation.

    Every prefix of `--clusters` is also a prefix of `--cluster-constraint`, so
    getopt_long rejects them. Matching them would read a selection out of a submit
    that cannot happen, and could take a `--cluster-constraint` feature list for a
    cluster name.
    """
    parse = slurm_module._selected_cluster
    for ambiguous in ("--cl", "--clus", "--clust", "--cluste"):
        assert parse([f"{ambiguous}=remote"]) is None, ambiguous
        assert parse([ambiguous, "remote"]) is None, ambiguous
    # The colliding option is a feature list and is never read as a cluster.
    assert parse(["--cluster-constraint=haswell"]) is None
    assert parse(["--cluster-constraint", "haswell"]) is None
    # A real selection alongside it is still found.
    assert parse(["--cluster-constraint=haswell", "-M", "remote"]) == "remote"
    assert parse(["--clusters=remote", "--cluster-constraint=haswell"]) == "remote"


def test_the_probe_asks_the_cluster_the_jobs_are_submitted_to(monkeypatch, tmp_path):
    """An unqualified `scontrol show config` reads the local cluster, whose
    MaxArraySize is not the one the arrays are submitted against, so the probe
    passes `-M`.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101)
    ]
    probes = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            probes.append(list(argv))
            return _scontrol_result(3)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    cfg = DispatchConfigFile(sbatch_args=["--clusters=remote"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    assert backend.cluster == "remote"
    backend.submit_array(
        [_spec(run_id=i) for i in (1, 2, 3, 4)], array_dir=tmp_path / "a"
    )

    assert probes == [["scontrol", "-M", "remote", "show", "config"]]
    # The remote cluster's answer is what chunks the group.
    assert _array_ranges(calls) == ["1-2", "1-2"]


def test_several_clusters_leave_the_limit_unknown(monkeypatch, tmp_path, caplog):
    """`--clusters=a,b` is resolved at submit, so no single limit applies."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="7\n", stderr="")]
    probed = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            probed.append(list(argv))
            return _scontrol_result(1001)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    cfg = DispatchConfigFile(sbatch_args=["-M", "alpha,beta"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    with caplog.at_level("INFO"):
        backend.submit_array(
            [_spec(run_id=i) for i in (1, 2, 3)], array_dir=tmp_path / "a"
        )

    assert _array_ranges(calls) == ["1-3"]
    # Probing either cluster would pin a limit the other may not have.
    assert probed == []
    (fields,) = _events(caplog, "dispatch.max_array_size_unknown")
    assert "alpha,beta" in fields["error"]
    assert fields["cluster"] == "alpha,beta"
    assert "cfg-dispatch.max-array-size" in fields["hint"]


def test_a_pinned_limit_needs_no_cluster_probe(monkeypatch, tmp_path):
    """The config value is the answer for whichever cluster is selected."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="7\n", stderr="")]
    probed = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            probed.append(list(argv))
            return _scontrol_result(1001)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    cfg = DispatchConfigFile(
        sbatch_args=["-M", "alpha,beta"], max_array_size=4
    ).initialise()
    backend = SlurmDispatchBackend(cfg)

    backend.submit_array([_spec(run_id=i) for i in (1, 2, 3)], array_dir=tmp_path / "a")
    assert probed == []
    assert _array_ranges(calls) == ["1-3"]


def test_an_ambiguous_cluster_still_earns_the_submit_failure_hint(
    monkeypatch, tmp_path
):
    """Unknown is unknown, however it became unknown."""
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid job array specification",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(sbatch_args=["--clusters=alpha,beta"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    assert "cfg-dispatch.max-array-size" in str(excinfo.value)


def _probe_recording_run(calls, results, *, max_array_size, probes):
    """A fake subprocess.run that records the scontrol probe argv."""

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            probes.append(list(argv))
            return _scontrol_result(max_array_size)
        return _fake_run(calls, results)(argv, cwd=cwd)

    return run


def test_the_cluster_can_come_from_the_environment(monkeypatch, tmp_path):
    """Slurm reads $SBATCH_CLUSTERS as `--clusters`, so the probe does too."""
    calls, results, probes = [], [], []
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _probe_recording_run(calls, results, max_array_size=3, probes=probes),
    )
    monkeypatch.setenv("SBATCH_CLUSTERS", "from-env")
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert backend.cluster == "from-env"
    backend._max_elements_per_array(cwd="/proj/verif/blk")
    assert probes == [["scontrol", "-M", "from-env", "show", "config"]]


def test_sbatch_args_beat_the_environment(monkeypatch, tmp_path):
    """The command line takes precedence over the environment, in the probe as in
    Slurm.
    """
    calls, results, probes = [], [], []
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _probe_recording_run(calls, results, max_array_size=3, probes=probes),
    )
    monkeypatch.setenv("SBATCH_CLUSTERS", "from-env")
    cfg = DispatchConfigFile(sbatch_args=["--clusters=from-args"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    assert backend.cluster == "from-args"
    backend._max_elements_per_array(cwd="/proj/verif/blk")
    assert probes == [["scontrol", "-M", "from-args", "show", "config"]]


def test_a_blank_environment_selection_means_the_local_cluster(monkeypatch):
    """An exported-but-empty variable selects nothing, as it does for sbatch."""
    calls, results, probes = [], [], []
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _probe_recording_run(calls, results, max_array_size=3, probes=probes),
    )
    monkeypatch.setenv("SBATCH_CLUSTERS", "   ")
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert backend.cluster is None
    backend._max_elements_per_array(cwd="/proj/verif/blk")
    assert probes == [["scontrol", "show", "config"]]


def test_several_clusters_in_the_environment_leave_the_limit_unknown(
    monkeypatch, caplog
):
    calls, results, probes = [], [], []
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _probe_recording_run(calls, results, max_array_size=1001, probes=probes),
    )
    monkeypatch.setenv("SBATCH_CLUSTERS", "alpha,beta")
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("INFO"):
        assert backend._max_elements_per_array(cwd="/proj/verif/blk") is None
    assert probes == []
    (fields,) = _events(caplog, "dispatch.max_array_size_unknown")
    assert fields["cluster"] == "alpha,beta"


def test_the_reserved_all_selection_leaves_the_limit_unknown(monkeypatch, caplog):
    """`--clusters=all` names no single cluster.

    `scontrol -M all show config` returns one config block per cluster, so a
    first-match regex would pin a limit from a cluster the array may never reach.
    """
    calls, results, probes = [], [], []
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _probe_recording_run(calls, results, max_array_size=1001, probes=probes),
    )
    cfg = DispatchConfigFile(sbatch_args=["--clusters=all"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    with caplog.at_level("INFO"):
        assert backend._max_elements_per_array(cwd="/proj/verif/blk") is None
    assert probes == []
    (fields,) = _events(caplog, "dispatch.max_array_size_unknown")
    assert fields["cluster"] == "all"
    assert "cfg-dispatch.max-array-size" in fields["hint"]


@pytest.mark.parametrize(
    "sbatch_args,env,expected",
    [
        ([], None, None),
        (["-M", "remote"], None, "remote"),
        ([], "from-env", "from-env"),
        (["--clusters=alpha,beta"], None, None),
        (["--clusters=all"], None, None),
        (["--clusters=ALL"], None, None),
        ([], "alpha,beta", None),
    ],
)
def test_cluster_property_names_one_cluster_or_nothing(
    monkeypatch, sbatch_args, env, expected
):
    """`backend.cluster` is the single cluster a `-M` may name, or None.

    Per-cluster scheduler queries (squeue, sacct, scontrol) read it, so a
    multi-cluster selection resolves to None rather than qualifying a query with
    one of several names.
    """
    if env is not None:
        monkeypatch.setenv("SBATCH_CLUSTERS", env)
    cfg = DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    assert SlurmDispatchBackend(cfg).cluster == expected


def test_max_array_tasks_caps_the_slice_below_max_array_size(monkeypatch, tmp_path):
    """A cluster may cap tasks-per-array well below MaxArraySize.

    `scontrol show config` still reports the larger MaxArraySize, so slicing from
    it alone would hand sbatch an array the cluster refuses, and the failure hint
    would be the wrong one.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _fake_run(calls, results, max_array_size=1001, max_array_tasks=4),
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array(
        [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
    )
    # max_array_tasks is an inclusive count, not an index bound: 4 means four elements
    # per array, not three.
    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]


def test_without_max_array_tasks_the_index_bound_still_governs(monkeypatch, tmp_path):
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _fake_run(calls, results, max_array_size=5),
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_array(
        [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
    )
    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]


def test_the_larger_of_the_two_ceilings_never_wins(monkeypatch, tmp_path, caplog):
    """A max_array_tasks above the index bound cannot raise the slice."""
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _fake_run(calls, results, max_array_size=5, max_array_tasks=1000),
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("DEBUG"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )
    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]
    # Both ceilings are recorded, so a reader can see which one governed.
    (fields,) = _events(caplog, "dispatch.max_array_size")
    assert (fields["max_array_size"], fields["max_array_tasks"]) == (5, 1000)
    assert fields["max_elements"] == 4


def test_max_array_tasks_is_read_from_the_scheduler_parameters_line():
    parse = slurm_module._max_array_tasks
    assert parse("MaxArraySize = 1001\n") is None
    assert parse("SchedulerParameters = bf_window=2880\n") is None
    assert parse("SchedulerParameters = max_array_tasks=64,bf_window=2880\n") == 64
    assert parse("SchedulerParameters = bf_window=2880,max_array_tasks=64\n") == 64
    # A key that merely ends in the name is a different parameter.
    assert parse("SchedulerParameters = other_max_array_tasks=64\n") is None
    # A mention outside the SchedulerParameters line is not the setting.
    assert parse("SomeOtherKey = max_array_tasks=64\n") is None


def test_a_pinned_max_array_size_still_honours_the_probed_task_cap(
    monkeypatch, tmp_path
):
    """A pinned `cfg-dispatch.max-array-size` does not suppress the `max_array_tasks`
    probe.

    Otherwise the recommended override would hand back the oversized slices it was
    meant to fix.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _fake_run(calls, results, max_array_size=9999, max_array_tasks=4),
    )
    # Config wins for MaxArraySize (1001 gives 1000 elements); the probe still
    # supplies max_array_tasks, and 4 is smaller, so 4 governs.
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=1001).initialise())

    backend.submit_array(
        [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
    )
    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]


def test_a_pinned_task_cap_needs_no_scontrol(monkeypatch, tmp_path, caplog):
    """A site without scontrol can state the second ceiling on its own."""
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    # scontrol fails: the pinned pair is the only source of either ceiling.
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(max_array_size=1001, max_array_tasks=4).initialise()
    backend = SlurmDispatchBackend(cfg)

    with caplog.at_level("DEBUG"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )
    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]
    (fields,) = _events(caplog, "dispatch.max_array_size")
    # The governing value came from config, and the event says which.
    assert fields["source"] == "config"


def test_the_config_source_event_carries_both_ceilings(monkeypatch, caplog):
    """`max_array_tasks` is reported on the config path too.

    `log_event` drops `None` fields, so the field is present whenever a cap is
    known, configured or probed, and absent only when none is.
    """
    calls, results = [], []
    # No scontrol at all, so only the config can supply a ceiling.
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))

    with caplog.at_level("DEBUG"):
        SlurmDispatchBackend(
            DispatchConfigFile(max_array_size=1001, max_array_tasks=250).initialise()
        )._max_elements_per_array(cwd="/proj/verif/blk")
    (fields,) = _events(caplog, "dispatch.max_array_size")
    assert fields["max_array_size"] == 1001
    assert fields["max_array_tasks"] == 250
    assert fields["max_elements"] == 250
    assert fields["source"] == "config"

    # With no cap known anywhere, the key is absent.
    caplog.clear()
    with caplog.at_level("DEBUG"):
        SlurmDispatchBackend(
            DispatchConfigFile(max_array_size=1001).initialise()
        )._max_elements_per_array(cwd="/proj/verif/blk")
    (fields,) = _events(caplog, "dispatch.max_array_size")
    assert "max_array_tasks" not in fields
    assert fields["max_elements"] == 1000


def test_parsable_submission_splits_the_cluster_suffix():
    parse = slurm_module._parsable_submission
    assert parse("500\n") == ("500", None)
    assert parse("500;remote\n") == ("500", "remote")
    # A trailing separator with nothing after it is not a cluster name.
    assert parse("500;\n") == ("500", None)


def test_a_submission_records_the_cluster_that_accepted_it(monkeypatch, tmp_path):
    """`sbatch --parsable` answers `jobid;cluster` for a remote submit."""
    calls, results = (
        [],
        [SimpleNamespace(returncode=0, stdout="500;remote\n", stderr="")],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    handle = backend.submit(_spec())
    # The id stays the bare number...
    assert handle.job_id == "500"
    # ...but the cluster is remembered, because an id only means something there.
    assert handle.cluster == "remote"


def test_array_handles_carry_the_cluster_and_a_failed_slice_cancels_there(
    monkeypatch, tmp_path
):
    """The slice-failure cleanup reaches the cluster it submitted to.

    Without the `-M`, `scancel 100` would hit the local cluster and the earlier
    remote slices would keep running.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout="100;remote\n", stderr=""),
        SimpleNamespace(returncode=1, stdout="", stderr="Invalid job array"),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(max_array_size=5).initialise())

    with pytest.raises(FatalRtlBuddyError, match="sbatch array submit failed"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )
    assert calls[-1] == ["scancel", "-M", "remote", "100"]


def test_a_selected_cluster_stands_in_when_sbatch_names_none(monkeypatch, tmp_path):
    """A Slurm that omits the suffix still put the job where -M pointed."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(sbatch_args=["-M", "remote"]).initialise()
    backend = SlurmDispatchBackend(cfg)

    assert backend.submit(_spec()).cluster == "remote"


def test_cancel_all_issues_one_scancel_per_cluster(monkeypatch):
    """One `--clusters=a,b` group can be spread over both clusters, so cancel_all
    issues one scancel per cluster; a purely local fleet keeps the bare command.
    """
    calls, results = [], []
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.cancel_all(
        [
            JobHandle("100_1", _spec(run_id=1), cluster="alpha"),
            JobHandle("100_2", _spec(run_id=2), cluster="alpha"),
            JobHandle("200_1", _spec(run_id=3), cluster="beta"),
            JobHandle("7", _spec(run_id=4)),
            None,
        ]
    )
    assert calls == [
        ["scancel", "-M", "alpha", "100"],
        ["scancel", "-M", "beta", "200"],
        ["scancel", "7"],
    ]


def test_reaping_a_doomed_job_cancels_it_on_its_own_cluster(monkeypatch):
    """squeue answers with bare ids, so the reap uses the submissions' record of
    clusters.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout="500_1|DependencyNeverSatisfied|PENDING|0:00|rb:basic\n",
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # scancel
            SimpleNamespace(returncode=0, stdout="", stderr=""),  # drained
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    # Raw config: initialise() rejects a 0 poll interval, and the other wait tests
    # here construct it the same way.
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all([JobHandle("500_1", _spec(), cluster="remote")])
    assert ["scancel", "-M", "remote", "500"] in calls


def test_telemetry_is_queried_once_per_cluster(monkeypatch):
    """Telemetry is queried once per cluster, because `_SACCT_FORMAT` has no cluster
    column and a combined `-M a,b` answer cannot be split.
    """
    calls, results = (
        [],
        [SimpleNamespace(returncode=0, stdout="", stderr="") for _ in range(2)],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.collect_telemetry(
        [
            JobHandle("100_1", _spec(run_id=1), cluster="beta"),
            JobHandle("200_1", _spec(run_id=2), cluster="alpha"),
        ]
    )
    assert len(calls) == 2
    for argv, cluster, job in zip(calls, ("beta", "alpha"), ("100", "200")):
        assert argv[argv.index("-M") + 1] == cluster
        assert argv[argv.index("--jobs") + 1] == job


def _sacct_row(job_id, *, elapsed, cpu):
    """One `_SACCT_FORMAT` allocation row plus its `.batch` step row."""
    return (
        f"{job_id}|COMPLETED|{elapsed}|60|2|2|4G||\n"
        f"{job_id}.batch|COMPLETED|{elapsed}|60|2|2|4G|{cpu}|1024K\n"
    )


def test_the_same_job_id_on_two_clusters_keeps_its_own_telemetry(monkeypatch):
    """`--clusters=a,b` can put slices on clusters that reuse a job number.

    Keyed by id alone the rows would merge: allocation values overwrite each other
    and step metrics are summed.
    """
    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=0,
                stdout=_sacct_row("77", elapsed=10, cpu="00:10"),
                stderr="",
            ),
            SimpleNamespace(
                returncode=0,
                stdout=_sacct_row("77", elapsed=900, cpu="15:00"),
                stderr="",
            ),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    telemetry = backend.collect_telemetry(
        [
            JobHandle("77", _spec(run_id=1), cluster="alpha"),
            JobHandle("77", _spec(run_id=2), cluster="beta"),
        ]
    )
    assert set(telemetry) == {"alpha:77", "beta:77"}
    assert telemetry["alpha:77"]["elapsed_s"] == 10
    assert telemetry["beta:77"]["elapsed_s"] == 900
    # Step metrics stay with their own job rather than summing across both.
    assert telemetry["alpha:77"]["total_cpu_s"] == 10.0
    assert telemetry["beta:77"]["total_cpu_s"] == 900.0


def test_telemetry_key_is_the_bare_job_id_off_a_cluster():
    """Off a cluster, the key is the bare job id."""
    assert base_module.telemetry_key(JobHandle("500_1", _spec())) == "500_1"
    assert (
        base_module.telemetry_key(JobHandle("500_1", _spec(), cluster="remote"))
        == "remote:500_1"
    )


def test_one_clusters_missing_accounting_does_not_discard_the_others(monkeypatch):
    calls, results = (
        [],
        [
            SimpleNamespace(returncode=1, stdout="", stderr="sacct: error: no cluster"),
            SimpleNamespace(
                returncode=0,
                stdout=_sacct_row("200", elapsed=5, cpu="00:05"),
                stderr="",
            ),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    telemetry = backend.collect_telemetry(
        [
            JobHandle("100", _spec(run_id=1), cluster="alpha"),
            JobHandle("200", _spec(run_id=2), cluster="beta"),
        ]
    )
    assert set(telemetry) == {"beta:200"}


def test_local_telemetry_argv_is_unchanged(monkeypatch):
    """The single-cluster telemetry argv is unchanged."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    telemetry = backend.collect_telemetry(
        [JobHandle("100_1", _spec(run_id=1)), JobHandle("100_2", _spec(run_id=2))]
    )
    (argv,) = calls
    assert argv == [
        "sacct",
        "--parsable2",
        "--noheader",
        f"--format={slurm_module._SACCT_FORMAT}",
        "--jobs",
        "100",
    ]
    assert telemetry == {}


def test_the_wait_polls_every_cluster_and_outlasts_the_first_to_drain(monkeypatch):
    """A remote slice absent from the local queue is not a drained slice, so the wait
    polls every cluster.

    One unqualified squeue would report those jobs as gone. Both slices here carry
    job id 77.
    """
    queued = SimpleNamespace(
        returncode=0, stdout="77_1|None|PENDING|0:00|rb:basic\n", stderr=""
    )
    empty = SimpleNamespace(returncode=0, stdout="", stderr="")
    calls, results = (
        [],
        [
            empty,  # poll 1, alpha: already drained...
            queued,  # ...poll 1, beta: still queued, so the wait must go on
            empty,  # poll 2, alpha
            empty,  # poll 2, beta
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    slept = []
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: slept.append(s))
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all(
        [
            JobHandle("77_1", _spec(run_id=1), cluster="alpha"),
            JobHandle("77_1", _spec(run_id=2), cluster="beta"),
        ]
    )
    # Two polls, each asking both clusters, not one unqualified query.
    assert [argv[argv.index("-M") + 1] for argv in calls] == [
        "alpha",
        "beta",
        "alpha",
        "beta",
    ]
    # It did not return on the first poll, when beta was queued.
    assert len(slept) == 1


def test_a_pending_slice_is_not_covered_by_its_twin_on_another_cluster(monkeypatch):
    """The outstanding set is keyed per cluster, so ids cannot stand in for each
    other.
    """
    queued = SimpleNamespace(
        returncode=0, stdout="77|None|PENDING|0:00|rb:basic\n", stderr=""
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run([], [queued, queued]))
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    handles = [
        JobHandle("77", _spec(run_id=1), cluster="alpha"),
        JobHandle("77", _spec(run_id=2), cluster="beta"),
    ]
    states = {}
    for cluster in ("alpha", "beta"):
        records = [slurm_module._parse_squeue_line("77|None|PENDING|0:00|rb:basic")]
        cluster_states, _ = backend._outstanding(records, handles, cluster=cluster)
        states.update(cluster_states)
    # Two jobs outstanding, not one collapsed entry.
    assert states == {"alpha:77": "pending", "beta:77": "pending"}


def test_a_doomed_job_is_reaped_on_the_cluster_that_reported_it(monkeypatch):
    """squeue answered for one cluster, so its ids belong to that cluster."""
    doomed = SimpleNamespace(
        returncode=0,
        stdout="77_1|DependencyNeverSatisfied|PENDING|0:00|rb:basic\n",
        stderr="",
    )
    empty = SimpleNamespace(returncode=0, stdout="", stderr="")
    calls, results = [], [empty, doomed, empty, empty, empty]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    monkeypatch.setattr(slurm_module.time, "sleep", lambda s: None)
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all(
        [
            JobHandle("77_1", _spec(run_id=1), cluster="alpha"),
            JobHandle("77_1", _spec(run_id=2), cluster="beta"),
        ]
    )
    # beta reported it, so beta is where it is cancelled, never alpha.
    assert ["scancel", "-M", "beta", "77"] in calls
    assert ["scancel", "-M", "alpha", "77"] not in calls


def test_the_local_wait_argv_is_unchanged(monkeypatch):
    """The single-cluster wait argv is unchanged."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile(poll_interval=0.0))

    backend.wait_all(
        [JobHandle("500_1", _spec(run_id=1)), JobHandle("500_2", _spec(run_id=2))]
    )
    (argv,) = calls
    assert argv == [
        "squeue",
        "--noheader",
        f"--format={slurm_module._SQUEUE_FORMAT}",
        f"--states={slurm_module._DRAIN_FILTER}",
        "--jobs",
        "500",
    ]


def test_a_task_cap_rejection_points_at_max_array_tasks(monkeypatch, tmp_path):
    """A task-cap rejection points at `max-array-tasks`, the knob that produced the
    slice.

    Blaming `max-array-size` would have the site state a MaxArraySize its cluster
    does not have.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid job array specification",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(max_array_size=1001, max_array_tasks=500).initialise()
    backend = SlurmDispatchBackend(cfg)

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    message = str(excinfo.value)
    assert "500 element(s) per array" in message
    assert "lower cfg-dispatch.max-array-tasks" in message
    assert "max-array-size" not in message


def test_a_size_governed_rejection_still_points_at_max_array_size(
    monkeypatch, tmp_path
):
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid job array specification",
        )
    ]
    monkeypatch.setattr(
        slurm_module.subprocess,
        "run",
        _fake_run(calls, results, max_array_size=101, max_array_tasks=1000),
    )
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    message = str(excinfo.value)
    # 101 - 1 = 100 elements, below the 1000-task cap, so size governed.
    assert "100 element(s) per array" in message
    assert "read from scontrol" in message
    assert "lower cfg-dispatch.max-array-size" in message
    assert "max-array-tasks" not in message


def test_an_unreadable_limit_recovery_names_both_ceilings(monkeypatch, tmp_path):
    """The unreadable-limit recovery names both `cfg-dispatch.max-array-size` and
    `SchedulerParameters=max_array_tasks`.

    Pinning MaxArraySize alone does not clear a lower task cap: the slices are
    within the index bound and still above the task count.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="sbatch: error: Batch job submission failed: "
            "Invalid job array specification",
        ),
    ]
    # No `max_array_size` or `max_array_tasks`: the scontrol probe fails, which is the
    # submit host this recovery text is written for.
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with pytest.raises(FatalRtlBuddyError) as excinfo:
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "arr"
        )
    message = str(excinfo.value)
    assert "could not be read" in message  # this IS the unknown-limit path
    assert "cfg-dispatch.max-array-size" in message
    assert "cfg-dispatch.max-array-tasks" in message
    # Each ceiling is labelled with the cluster value it stands in for, so a site can
    # write the right number.
    assert "MaxArraySize" in message
    assert "max_array_tasks" in message


def test_the_unknown_limit_run_log_line_names_both_ceilings_too(
    monkeypatch, tmp_path, caplog
):
    """The unknown-limit run log line names both ceilings too, matching its `hint`
    field.
    """
    calls = []
    results = [SimpleNamespace(returncode=0, stdout="100\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("INFO"):
        backend.submit_array(
            [_spec(run_id=i) for i in (1, 2, 3)], array_dir=tmp_path / "arr"
        )
    (fields,) = _events(caplog, "dispatch.max_array_size_unknown")
    assert "cfg-dispatch.max-array-size" in fields["hint"]
    assert "max-array-tasks" in fields["hint"]
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.max_array_size_unknown"
    ]
    message = record.getMessage()
    assert "cfg-dispatch.max-array-size" in message
    assert "max-array-tasks" in message


def test_handle_key_round_trips_through_its_split():
    key = base_module.telemetry_key(JobHandle("77_1", _spec(), cluster="alpha"))
    assert base_module.split_handle_key(key) == ("alpha", "77_1")
    # A local id has no cluster half and comes back untouched.
    assert base_module.split_handle_key("500_1") == (None, "500_1")


def test_a_configured_task_cap_governs_without_any_max_array_size(
    monkeypatch, tmp_path, caplog
):
    """A configured task cap governs without any MaxArraySize.

    Without scontrol to read MaxArraySize, the explicit ceiling must still be
    honoured instead of the group going out whole.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101, 102)
    ]
    # scontrol fails, so max_array_size stays unknown throughout.
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    cfg = DispatchConfigFile(max_array_tasks=4).initialise()
    backend = SlurmDispatchBackend(cfg)

    with caplog.at_level("DEBUG"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )
    assert _array_ranges(calls) == ["1-4", "1-4", "1-2"]
    (fields,) = _events(caplog, "dispatch.max_array_size")
    assert fields["max_array_tasks"] == 4
    assert fields["max_elements"] == 4
    assert fields["source"] == "config"
    assert fields["governed_by"] == "cfg-dispatch.max-array-tasks"
    # Nothing was learned about MaxArraySize, so nothing is claimed.
    assert "max_array_size" not in fields
    # The run is not told the limit is unknown, because it is not.
    assert not _events(caplog, "dispatch.max_array_size_unknown")


def test_a_task_cap_governs_under_a_multi_cluster_selection(monkeypatch, tmp_path):
    """A task cap governs under a multi-cluster selection, where there is nothing to
    probe.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101)
    ]
    probed = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        if list(argv[:1]) == ["scontrol"]:
            probed.append(list(argv))
            return _scontrol_result(1001)
        return _fake_run(calls, results)(argv, cwd=cwd)

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    cfg = DispatchConfigFile(
        sbatch_args=["--clusters=alpha,beta"], max_array_tasks=2
    ).initialise()
    backend = SlurmDispatchBackend(cfg)

    backend.submit_array(
        [_spec(run_id=i) for i in (1, 2, 3, 4)], array_dir=tmp_path / "arr"
    )
    assert probed == []
    assert _array_ranges(calls) == ["1-2", "1-2"]


def test_neither_ceiling_known_is_still_one_unsplit_array(
    monkeypatch, tmp_path, caplog
):
    """Nothing configured and nothing probed: one unsplit array."""
    calls, results = [], [SimpleNamespace(returncode=0, stdout="500\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level("INFO"):
        backend.submit_array(
            [_spec(run_id=i) for i in range(1, 11)], array_dir=tmp_path / "arr"
        )
    assert _array_ranges(calls) == ["1-10"]
    (fields,) = _events(caplog, "dispatch.max_array_size_unknown")
    assert "cfg-dispatch.max-array-size" in fields["hint"]
    assert "max-array-tasks" in fields["hint"]


# Build-job dedup on the queue.
#
# The head names the build job after what it builds and passes
# `--dependency=singleton`, which serialises jobs sharing a name and owner, so a
# second builder is not parked in a compute allocation behind the first (the in-job
# `flock` alone would allow that). The `squeue` probe only names the awaited jobs in
# the warning.


def _build_spec(**overrides):
    from rtl_buddy.dispatch.base import BuildJobSpec

    defaults = dict(
        suite_dir="/proj/verif/blk",
        test_config_path="/proj/verif/blk/tests.yaml",
        resources=JobResources(cpus=8, mem="16G", time="02:00:00"),
    )
    defaults.update(overrides)
    return BuildJobSpec(**defaults)


def _dedup_results(queued: str, job_id: str = "900"):
    """squeue's answer, then sbatch's, the order submit_build asks in."""
    return [
        SimpleNamespace(returncode=0, stdout=queued, stderr=""),
        SimpleNamespace(returncode=0, stdout=f"{job_id}\n", stderr=""),
    ]


def test_the_build_job_name_is_derived_from_the_suite_directory(monkeypatch):
    """The same identity gives the same name, which is what singleton serialises on."""
    name = slurm_module.build_job_name(_build_spec())
    assert name.startswith("rb-build-")
    # Deterministic across processes: no pid, no time, no run token.
    assert name == slurm_module.build_job_name(_build_spec())


def test_serialise_checkouts_names_jobs_by_the_shared_cache_directory():
    """Two checkouts of one suite get one name when they share a cache directory (#821).

    Without a serialise key each checkout's suite path names its jobs, so `singleton`
    never orders them; with one, both resolve to the cache directory's name. The two
    phases keep their own prefixes, since one name across phases deadlocks overlapping runs.
    """
    key = "/cache/verif__blk"
    a = _build_spec(suite_dir="/ci/run-1/verif/blk")
    b = _build_spec(suite_dir="/ci/run-2/verif/blk")
    assert slurm_module.build_job_name(a) != slurm_module.build_job_name(b)
    a_keyed = _build_spec(suite_dir="/ci/run-1/verif/blk", serialise_key=key)
    b_keyed = _build_spec(suite_dir="/ci/run-2/verif/blk", serialise_key=key)
    assert slurm_module.build_job_name(a_keyed) == slurm_module.build_job_name(b_keyed)
    assert slurm_module.build_job_name(a_keyed).startswith("rb-build-")
    verilate = slurm_module.build_job_name(
        _build_spec(
            suite_dir="/ci/run-2/verif/blk", serialise_key=key, phase="verilate"
        )
    )
    assert verilate.startswith("rb-verilate-")
    assert (
        verilate.split("-")[-1] == slurm_module.build_job_name(b_keyed).split("-")[-1]
    )
    # Another suite in the same cache keeps its own name.
    other = _build_spec(
        suite_dir="/ci/run-1/verif/blk2", serialise_key="/cache/verif__blk2"
    )
    assert slurm_module.build_job_name(other) != slurm_module.build_job_name(a_keyed)


def test_a_serialised_build_job_is_submitted_under_the_shared_name_with_singleton(
    monkeypatch,
):
    """The shared name is the one sbatch sees, beside `--dependency=singleton`."""
    calls = []
    monkeypatch.setattr(
        slurm_module.subprocess, "run", _fake_run(calls, _dedup_results(""))
    )
    monkeypatch.delenv("SBATCH_DEPENDENCY", raising=False)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    spec = _build_spec(
        suite_dir="/ci/run-2/verif/blk", serialise_key="/cache/verif__blk"
    )
    backend.submit_build(spec)
    sbatch = next(cmd for cmd in calls if cmd[0] == "sbatch")
    assert f"--job-name={slurm_module.build_job_name(spec)}" in sbatch
    assert any(arg.startswith("--dependency=") and "singleton" in arg for arg in sbatch)


def test_a_regression_and_a_single_test_share_one_build_job_name():
    """`rb regression` over a suite and `rb test alpha` inside it compile the same key
    into the same `obj_dir_<key>`, so they share one job name and dedup. A name
    carrying the planned tests would separate them.
    """
    assert slurm_module.build_job_name(_build_spec()) == slurm_module.build_job_name(
        _build_spec(reg_level=1000, plan_path=Path("/proj/p.json"), parallel=4)
    )


@pytest.mark.parametrize(
    "same",
    [{"builder_mode": "debug"}, {"builder_override": "vcs"}],
    ids=["other-mode", "other-builder"],
)
def test_the_builder_selection_does_not_split_the_job_name(same):
    """The builder selection does not split the job name.

    Builder modes whose `compile-time` options are identical resolve to one
    `obj_dir_<key>`, so keying on the mode would let `-M debug` and `-M reg` build
    into it at once.
    """
    assert slurm_module.build_job_name(_build_spec()) == slurm_module.build_job_name(
        _build_spec(**same)
    )


def test_another_suite_gets_a_different_job_name():
    """Another suite owns another shared-build tree, so it gets a different job name
    and does not queue behind this build.
    """
    assert slurm_module.build_job_name(_build_spec()) != slurm_module.build_job_name(
        _build_spec(suite_dir="/proj/verif/other")
    )


def test_the_job_name_is_taken_from_the_absolute_suite_path(tmp_path, monkeypatch):
    """The name comes from the absolute suite path, so two spellings of one suite
    (relative cwd, `..`) share a name.
    """
    suite = tmp_path / "verif" / "blk"
    suite.mkdir(parents=True)
    monkeypatch.chdir(suite)
    assert slurm_module.build_job_name(
        _build_spec(suite_dir=str(suite))
    ) == slurm_module.build_job_name(_build_spec(suite_dir="."))


def test_every_build_job_is_submitted_as_a_singleton(monkeypatch):
    """Every build job is submitted as a singleton, so the guarantee is Slurm's: no
    check-then-submit window and no dependence on `squeue`.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=singleton" in argv
    # Not the sim path's self-reaping flag: `singleton` waits for terminations, so it
    # can never become unsatisfiable.
    assert "--kill-on-invalid-dep=yes" not in argv


def test_an_in_flight_build_job_is_named_in_the_warning(monkeypatch, caplog):
    import logging

    calls, results = [], _dedup_results("41\n42\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    spec = _build_spec()

    with caplog.at_level(logging.WARNING):
        handle = backend.submit_build(spec)

    assert handle.job_id == "900"
    probe, argv = calls
    job_name = slurm_module.build_job_name(spec)
    # The probe lists this user's jobs of this identity that still occupy the queue,
    # ids only, the same scope `singleton` has.
    assert probe[0] == "squeue"
    assert "--noheader" in probe and "--format=%i" in probe
    assert f"--name={job_name}" in probe
    assert f"--states={slurm_module._DEDUP_FILTER}" in probe
    assert any(a.startswith("--user=") for a in probe)
    # The probe runs before the submit, or it would find this run's own job.
    assert argv[0] == "sbatch"
    assert "--dependency=singleton" in argv

    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_job_deduped"
    ]
    assert record.levelno == logging.WARNING  # console-visible by default
    fields = record.__dict__["rtl_fields"]
    assert fields["job_ids"] == ["41", "42"]
    assert fields["job_name"] == job_name
    assert fields["suite_dir"] == "/proj/verif/blk"
    assert fields["job_id"] == "900"  # the job that will do the waiting
    message = record.getMessage()
    assert "41, 42" in message and "900" in message
    # The line promises a revalidation, not a reuse: the waiting job checks the stamp
    # under the build lock, and `--rebuild`, an edit or another builder makes it
    # compile.
    assert "revalidates the shared build and reuses it if the inputs are unchanged" in (
        message
    )


def test_a_completing_build_job_still_counts_as_in_flight():
    """A COMPLETING job is still finishing, so naming it explains a wait that has not
    ended.
    """
    assert "COMPLETING" in slurm_module._DEDUP_FILTER.split(",")


def test_a_stopped_build_job_still_counts_as_in_flight():
    """A STOPPED job (SIGSTOP) retains its CPUs and does not terminate, so `singleton`
    keeps waiting and the probe must name it for the `scancel` recovery guidance.
    """
    assert "STOPPED" in slurm_module._DEDUP_FILTER.split(",")


def test_the_probe_still_names_a_preempted_predecessor(monkeypatch, caplog):
    """The probe keeps the states the drain poll drops (PREEMPTED, REVOKED).

    Over-reporting is free here: it only names ids `singleton` may be waiting for,
    and a preempted or revoked predecessor still in the queue is where the
    documented `scancel`/`squeue -j` recovery starts. The drain poll cannot afford
    that guess, so the two sets are derived, not shared.
    """
    import logging

    calls, results = [], _dedup_results("41\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.WARNING):
        backend.submit_build(_build_spec())

    probe, _argv = calls
    (asked,) = [arg for arg in probe if str(arg).startswith("--states=")]
    for retained in slurm_module._TERMINAL_RETAINED_STATES:
        assert retained in asked.split(",")
    # The id it found is reported, whatever state it was in.
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_job_deduped"
    ]
    assert record.__dict__["rtl_fields"]["job_ids"] == ["41"]


def test_the_dedup_dependency_composes_with_a_configured_one(monkeypatch):
    """The dedup dependency composes with a configured one.

    The composed flag is emitted last so Slurm's last-one-wins picks it up, and it
    carries the configured expression so neither condition is lost.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--dependency=afterok:7"]).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    composed = "--dependency=afterok:7,singleton"
    assert composed in argv
    assert argv.index(composed) > argv.index("--dependency=afterok:7")


@pytest.mark.parametrize(
    "sbatch_args",
    [["--dependency", "afterok:7"], ["-d", "afterok:7"], ["-dafterok:7"]],
    ids=["separated-long", "separated-short", "joined-short"],
)
def test_every_spelling_of_a_configured_dependency_is_composed_with(
    monkeypatch, sbatch_args
):
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=afterok:7,singleton" in argv


def test_an_any_of_dependency_is_left_alone_rather_than_made_invalid(
    monkeypatch, caplog
):
    """An any-of dependency is left alone rather than made invalid.

    Slurm takes `,` or `?` in one expression, never both, so
    `afterok:7?afterok:8,singleton` would fail the submit. The dedup stands down
    with a DEBUG line and the in-job build lock remains.
    """
    import logging

    calls = []
    # No probe here: nothing will be waited on, so there is nothing to name.
    results = [SimpleNamespace(returncode=0, stdout="900\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(
            sbatch_args=["--dependency=afterok:7?afterok:8"]
        ).initialise()
    )

    with caplog.at_level(logging.DEBUG):
        assert backend.submit_build(_build_spec()).job_id == "900"

    (argv,) = calls
    assert argv[0] == "sbatch"
    # The user's own flag is untouched; nothing of ours was appended.
    assert [a for a in argv if a.startswith("--dependency")] == [
        "--dependency=afterok:7?afterok:8"
    ]
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_dedup_unavailable"
    ]
    assert record.levelno == logging.DEBUG
    assert "?" in record.__dict__["rtl_fields"]["error"]


def test_an_empty_queue_submits_a_singleton_without_a_warning(monkeypatch, caplog):
    """An empty queue submits a singleton without a warning, since the next run is
    what the dependency protects against.
    """
    import logging

    calls, results = [], _dedup_results("\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.DEBUG):
        backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=singleton" in argv
    assert [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_job_deduped"
    ] == []


def test_a_squeue_that_errors_keeps_the_guarantee_and_loses_the_line(
    monkeypatch, caplog
):
    """The probe is the explanation, not the mechanism.

    A site with no squeue on the submit host, or one that rejects the query, still
    gets the singleton and loses only the warning. DEBUG, not a warning.
    """
    import logging

    calls, results = (
        [],
        [
            # Both attempts fail: the state-filtered one and the fallback that drops
            # `--states` for an older squeue.
            SimpleNamespace(returncode=1, stdout="", stderr="squeue: error: nope"),
            SimpleNamespace(returncode=1, stdout="", stderr="squeue: error: nope"),
            SimpleNamespace(returncode=0, stdout="900\n", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.DEBUG):
        handle = backend.submit_build(_build_spec())

    assert handle.job_id == "900"
    _probe, _fallback, argv = calls
    assert "--dependency=singleton" in argv
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_dedup_unavailable"
    ]
    assert record.levelno == logging.DEBUG
    assert "squeue: error: nope" in record.__dict__["rtl_fields"]["error"]


@pytest.mark.parametrize(
    "boom",
    [
        FileNotFoundError("squeue"),
        slurm_module.subprocess.TimeoutExpired("squeue", 20),
    ],
    ids=["absent", "wedged"],
)
def test_a_squeue_that_never_answers_still_submits_a_singleton(monkeypatch, boom):
    """An absent or wedged probe costs a DEBUG line only; it is time-boxed because it
    sits before the submission.
    """
    calls = []

    def _run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        if argv[0] == "squeue":
            assert timeout == slurm_module._DEDUP_TIMEOUT_SEC
            raise boom
        return SimpleNamespace(returncode=0, stdout="900\n", stderr="")

    monkeypatch.setattr(slurm_module.subprocess, "run", _run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert backend.submit_build(_build_spec()).job_id == "900"
    _probe, argv = calls
    assert "--dependency=singleton" in argv


def test_the_submitted_event_records_the_job_name(monkeypatch, caplog):
    """The submitted event records the job name, which ties each `rb-build-<hash>`
    queue entry back to its suite and gives `squeue --name=` / `scancel --name=` a
    value.
    """
    import logging

    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    spec = _build_spec()

    with caplog.at_level(logging.INFO):
        backend.submit_build(spec)

    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_submitted"
    ]
    assert record.__dict__["rtl_fields"]["job_name"] == slurm_module.build_job_name(
        spec
    )


def test_a_configured_singleton_is_not_repeated(monkeypatch):
    """A site that already asks for singleton gets one clause, not two."""
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--dependency=singleton"]).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert [a for a in argv if a.startswith("--dependency")] == [
        "--dependency=singleton",
        "--dependency=singleton",
    ]


def test_a_non_utf8_suite_path_still_names_a_job():
    """A suite path byte that is not valid UTF-8 arrives surrogate-escaped (PEP 383),
    so the name is taken over `os.fsencode`; `.encode("utf-8")` would raise.
    """
    odd = "/proj/verif/bl\udcffk"
    name = slurm_module.build_job_name(_build_spec(suite_dir=odd))
    assert name.startswith("rb-build-")
    assert name == slurm_module.build_job_name(_build_spec(suite_dir=odd))
    assert name != slurm_module.build_job_name(_build_spec())


@pytest.mark.parametrize(
    "sbatch_args",
    [
        ["--dependency=afterok:7", "--dependency=afterok:8"],
        ["--dependency=afterok:7", "-d", "afterok:8"],
        ["-dafterok:7", "--dependency=afterok:8"],
        ["-d", "afterok:7", "-dafterok:8"],
    ],
    ids=["long-long", "long-separated", "short-long", "separated-short"],
)
def test_the_last_configured_dependency_is_the_one_composed_with(
    monkeypatch, sbatch_args
):
    """Slurm obeys the last `--dependency` it is given, so the dedup composes onto the
    last configured one.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert argv[-3] == "--dependency=afterok:8,singleton"


@pytest.mark.parametrize(
    "sbatch_args",
    [["--job-name=custom"], ["-J", "custom"], ["-Jcustom"]],
    ids=["long", "separated-short", "joined-short"],
)
def test_a_configured_job_name_cannot_take_the_build_job_s_identity(
    monkeypatch, sbatch_args
):
    """A configured job name cannot take the build job's identity.

    `--dependency=singleton` serialises on the build job's name. A `--job-name` in
    `sbatch-args` would win and make unrelated builds serialise on each other, so
    the generated flag is emitted last.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )
    spec = _build_spec()

    backend.submit_build(spec)

    probe, argv = calls
    generated = f"--job-name={slurm_module.build_job_name(spec)}"
    assert generated in argv
    assert argv.index(generated) > max(
        index for index, arg in enumerate(argv) if arg in sbatch_args
    )
    # The probe asks about the name Slurm will really use.
    assert f"--name={slurm_module.build_job_name(spec)}" in probe


def test_a_configured_job_name_still_reaches_the_sim_jobs(monkeypatch):
    """Only the build job's name is reserved; `sbatch-args` still overrides a sim
    job's name.
    """
    calls, results = [], [SimpleNamespace(returncode=0, stdout="12\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--job-name=custom"]).initialise()
    )

    backend.submit(_spec())

    (argv,) = calls
    assert argv.index("--job-name=custom") > argv.index("--job-name=rb:basic")


def test_an_exported_dependency_is_composed_with_too(monkeypatch):
    """`SBATCH_DEPENDENCY` is sbatch's own default for `-d`.

    `--dependency=singleton` would replace an exported gate, so it is folded into
    the same composition as a configured one.
    """
    monkeypatch.setenv("SBATCH_DEPENDENCY", "afterok:9")
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=afterok:9,singleton" in argv


def test_sbatch_args_beat_the_exported_dependency(monkeypatch):
    """Command-line options override the environment in sbatch, so the composition
    uses the `sbatch-args` value and ignores the export.
    """
    monkeypatch.setenv("SBATCH_DEPENDENCY", "afterok:9")
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(
            sbatch_args=["--dependency=afterok:7", "-d", "afterok:8"]
        ).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    # The last `sbatch-args` value, and the export ignored entirely.
    assert "--dependency=afterok:8,singleton" in argv
    assert not any("afterok:9" in arg for arg in argv)


def test_an_exported_any_of_dependency_stands_the_dedup_down(monkeypatch, caplog):
    """An exported any-of dependency stands the dedup down.

    One separator per expression, so composing would make sbatch reject the
    submission. The export stays in force and the build lock keeps builders safe.
    """
    import logging

    monkeypatch.setenv("SBATCH_DEPENDENCY", "afterok:9?afterok:10")
    calls = []
    # No probe: nothing will be waited on, so there is nothing to name.
    results = [SimpleNamespace(returncode=0, stdout="900\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.DEBUG):
        assert backend.submit_build(_build_spec()).job_id == "900"

    (argv,) = calls
    assert not any(a.startswith("--dependency") for a in argv)
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_dedup_unavailable"
    ]
    assert record.levelno == logging.DEBUG
    assert "afterok:9?afterok:10" in record.__dict__["rtl_fields"]["error"]


@pytest.mark.parametrize("exported", ["", "   "], ids=["empty", "blank"])
def test_a_blank_exported_dependency_is_no_dependency(monkeypatch, exported):
    """An empty export is not an expression to append to."""
    monkeypatch.setenv("SBATCH_DEPENDENCY", exported)
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=singleton" in argv


def test_the_exported_dependency_is_read_at_submit_time(monkeypatch):
    """The environment is read at submission because the backend is built once per run
    and the environment can change.
    """
    calls, results = (
        [],
        _dedup_results("", job_id="900") + _dedup_results("", job_id="901"),
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec())
    monkeypatch.setenv("SBATCH_DEPENDENCY", "afterok:9")
    backend.submit_build(_build_spec())

    first, second = calls[1], calls[3]
    assert "--dependency=singleton" in first
    assert "--dependency=afterok:9,singleton" in second


def test_a_failed_probe_is_not_repeated_for_the_rest_of_the_run(monkeypatch, caplog):
    """A failed probe is not repeated for the rest of the run.

    A regression submits one build job per suite, so a wedged `squeue` would cost N
    timeouts. The first failure retires the probe on this backend;
    `--dependency=singleton` is unaffected.
    """
    import logging

    calls = []

    def _run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        if argv[0] == "squeue":
            raise slurm_module.subprocess.TimeoutExpired("squeue", timeout)
        return SimpleNamespace(returncode=0, stdout="900\n", stderr="")

    monkeypatch.setattr(slurm_module.subprocess, "run", _run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.DEBUG):
        backend.submit_build(_build_spec())
        backend.submit_build(_build_spec(suite_dir="/proj/verif/other"))

    assert [argv[0] for argv in calls] == ["squeue", "sbatch", "sbatch"]
    # It said so once, naming what is lost and what is not.
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_dedup_unavailable"
    ]
    assert "not asking again this run" in record.getMessage()
    assert "singleton" in record.getMessage()
    # Both jobs are still serialised; only the explanation was lost.
    assert all("--dependency=singleton" in argv for argv in calls[1:])


def test_a_probe_that_answers_keeps_being_asked(monkeypatch):
    """Retirement is for a broken probe, not for an empty queue."""
    calls, results = (
        [],
        _dedup_results("", job_id="900") + _dedup_results("41\n", job_id="901"),
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec())
    backend.submit_build(_build_spec())

    assert [argv[0] for argv in calls] == ["squeue", "sbatch", "squeue", "sbatch"]


def test_a_new_run_asks_again(monkeypatch):
    """The latch lives on the backend instance, which lives for one run."""
    calls = []

    def _run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        if argv[0] == "squeue":
            raise FileNotFoundError("squeue")
        return SimpleNamespace(returncode=0, stdout="900\n", stderr="")

    monkeypatch.setattr(slurm_module.subprocess, "run", _run)
    cfg = DispatchConfigFile().initialise()

    SlurmDispatchBackend(cfg).submit_build(_build_spec())
    SlurmDispatchBackend(cfg).submit_build(_build_spec())

    assert [argv[0] for argv in calls] == ["squeue", "sbatch", "squeue", "sbatch"]


@pytest.mark.parametrize(
    "sbatch_args",
    [["-M", "remote"], ["-Mremote"], ["--clusters=remote"], ["--cluster", "remote"]],
    ids=["separated", "joined", "long-equals", "singular-separated"],
)
def test_the_dedup_probe_follows_the_selected_cluster(monkeypatch, sbatch_args):
    """The dedup probe follows the selected cluster.

    A bare `squeue` reads the local queue and could name local job ids in a warning
    about a remote wait.
    """
    calls, results = [], _dedup_results("41\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )

    backend.submit_build(_build_spec())

    probe, argv = calls
    assert probe[0] == "squeue"
    assert probe[1:3] == ["-M", "remote"]
    assert "--dependency=singleton" in argv


def test_a_multi_cluster_selection_skips_the_probe(monkeypatch, caplog):
    """A multi-cluster selection skips the probe.

    `--clusters=a,b` lets Slurm choose the cluster at submit, so an id from either
    queue may not belong to this build job. The singleton is unaffected.
    """
    import logging

    calls = []
    results = [SimpleNamespace(returncode=0, stdout="900\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--clusters=a,b"]).initialise()
    )

    with caplog.at_level(logging.DEBUG):
        backend.submit_build(_build_spec())

    (argv,) = calls  # no probe at all
    assert argv[0] == "sbatch"
    assert "--dependency=singleton" in argv
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_dedup_unavailable"
    ]
    message = record.getMessage()
    assert "several clusters (a,b)" in message
    # The same condition bounds the guarantee: with
    # DependencyParameters=disable_remote_singleton, `singleton` is fulfilled on the
    # submitting cluster only, so builds routed to different clusters of one
    # federation rely on the shared directory's flock. The selection cannot change
    # during a run, so this is logged once.
    assert "disable_remote_singleton" in message
    assert "flock" in message


def test_the_cluster_banner_is_not_read_as_a_job_id(monkeypatch, caplog):
    """`--noheader` drops the column header, not the `CLUSTER: name` line `-M` prints
    ahead of each queue.
    """
    import logging

    calls, results = [], _dedup_results("CLUSTER: remote\n41\n42\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["-M", "remote"]).initialise()
    )

    with caplog.at_level(logging.WARNING):
        backend.submit_build(_build_spec())

    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_job_deduped"
    ]
    assert record.__dict__["rtl_fields"]["job_ids"] == ["41", "42"]


@pytest.mark.parametrize(
    "sbatch_args",
    [
        ["--dep=afterok:7"],
        ["--depe=afterok:7"],
        ["--depend=afterok:7"],
        ["--dependenc=afterok:7"],
        ["--dep", "afterok:7"],
        ["--depend", "afterok:7"],
    ],
    ids=[
        "shortest-equals",
        "depe-equals",
        "depend-equals",
        "dependenc-equals",
        "shortest-separated",
        "depend-separated",
    ],
)
def test_an_abbreviated_dependency_is_composed_with(monkeypatch, sbatch_args):
    """An abbreviated dependency option is composed with.

    sbatch accepts any unambiguous abbreviation of a long option, so
    `--depend=afterok:7` is a real gate that the generated `singleton` must not
    replace.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=afterok:7,singleton" in argv


@pytest.mark.parametrize(
    "sbatch_args",
    [
        ["--deadline=2026-01-01T00:00:00"],
        ["--delay-boot=10"],
        ["--distribution=cyclic"],
        ["--de=afterok:7"],
        ["--d=afterok:7"],
    ],
    ids=["deadline", "delay-boot", "distribution", "ambiguous-de", "ambiguous-d"],
)
def test_a_colliding_prefix_is_not_read_as_a_dependency(monkeypatch, sbatch_args):
    """`--dep` is the shortest prefix that can only mean `--dependency`; `--de` also
    matches `--deadline` and `--delay-boot`.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=singleton" in argv
    # Whatever it was, it was left alone.
    assert all(arg in argv for arg in sbatch_args)


def test_abbreviations_take_part_in_last_wins(monkeypatch):
    """The last occurrence of an option wins however it is spelled."""
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(
            sbatch_args=["--dependency=afterok:7", "--dep=afterok:8"]
        ).initialise()
    )

    backend.submit_build(_build_spec())

    _probe, argv = calls
    assert "--dependency=afterok:8,singleton" in argv


def test_an_abbreviated_any_of_dependency_stands_the_dedup_down(monkeypatch, caplog):
    """The `?` stand-down reads the same expression, so it sees the abbreviated
    spelling too; otherwise the submission would carry the mixed-separator argv
    sbatch rejects.
    """
    import logging

    calls = []
    results = [SimpleNamespace(returncode=0, stdout="900\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=["--depend=afterok:7?afterok:8"]).initialise()
    )

    with caplog.at_level(logging.DEBUG):
        backend.submit_build(_build_spec())

    (argv,) = calls
    assert [a for a in argv if a.startswith("--dep")] == [
        "--depend=afterok:7?afterok:8"
    ]
    assert [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_dedup_unavailable"
    ]


@pytest.mark.parametrize(
    "sbatch_args",
    [["--job=custom"], ["--job-nam=custom"], ["--j", "custom"], ["-J", "custom"]],
    ids=["job", "job-nam", "shortest", "short-flag"],
)
def test_an_abbreviated_job_name_cannot_take_the_identity_either(
    monkeypatch, sbatch_args
):
    """An abbreviated job name cannot take the build job's identity.

    `--j` is a valid rename since `--job-name` is sbatch's only `j` option. The
    generated flag is emitted after `sbatch-args`, which holds for every spelling.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(sbatch_args=sbatch_args).initialise()
    )
    spec = _build_spec()

    backend.submit_build(spec)

    probe, argv = calls
    generated = f"--job-name={slurm_module.build_job_name(spec)}"
    assert argv.index(generated) > max(
        index for index, arg in enumerate(argv) if arg in sbatch_args
    )
    assert f"--name={slurm_module.build_job_name(spec)}" in probe


def test_the_probe_asks_for_every_non_terminal_state():
    """The probe asks for every non-terminal state.

    `singleton` waits for earlier same-name jobs to terminate, so held states such
    as `REQUEUE_HOLD` and `SPECIAL_EXIT` must be included: those are the stuck jobs
    the `scancel` recovery is for.
    """
    states = slurm_module._DEDUP_FILTER.split(",")
    for non_terminal in (
        "PENDING",
        "RUNNING",
        "SUSPENDED",
        "CONFIGURING",
        "COMPLETING",
        "STAGE_OUT",
        "SIGNALING",
        "RESIZING",
        "REQUEUED",
        "REQUEUE_HOLD",
        "REQUEUE_FED",
        "SPECIAL_EXIT",
        "REVOKED",
        "PREEMPTED",
        # A SIGSTOPped job retains its CPUs (job_state_codes(7)), so it has not
        # terminated, and a job held because its reservation was deleted is as stuck
        # as REQUEUE_HOLD.
        "STOPPED",
        "RESV_DEL_HOLD",
    ):
        assert non_terminal in states, non_terminal
    # Nothing that has already ended is named; that would be a false alarm.
    for terminal in (
        "COMPLETED",
        "CANCELLED",
        "FAILED",
        "TIMEOUT",
        "NODE_FAIL",
        "BOOT_FAIL",
        "DEADLINE",
        "OUT_OF_MEMORY",
    ):
        assert terminal not in states, terminal


def test_a_held_predecessor_is_named(monkeypatch, caplog):
    """A job reported only because the filter asks about held states still reaches the
    warning.
    """
    import logging

    calls, results = [], _dedup_results("41\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.WARNING):
        backend.submit_build(_build_spec())

    probe, _argv = calls
    (states,) = [a for a in probe if a.startswith("--states=")]
    assert "REQUEUE_HOLD" in states and "SPECIAL_EXIT" in states
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_job_deduped"
    ]
    assert record.__dict__["rtl_fields"]["job_ids"] == ["41"]


def test_a_squeue_that_rejects_the_state_list_falls_back_once(monkeypatch, caplog):
    """A squeue that rejects the state list falls back once.

    Older Slurms predate `SIGNALING`, `STAGE_OUT` and `REQUEUE_FED` and answer
    `Invalid job state specified`. One retry without `--states` leaves squeue's
    default (pending, running, completing).
    """
    import logging

    calls, results = (
        [],
        [
            SimpleNamespace(
                returncode=1, stdout="", stderr="squeue: error: Invalid job state"
            ),
            SimpleNamespace(returncode=0, stdout="41\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="900\n", stderr=""),
        ],
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.WARNING):
        backend.submit_build(_build_spec())

    filtered, fallback, argv = calls
    assert any(a.startswith("--states=") for a in filtered)
    assert not any(a.startswith("--states=") for a in fallback)
    # The rest of the query is unchanged: this user's jobs of this name.
    assert [a for a in fallback if a.startswith(("--user=", "--name="))] == [
        a for a in filtered if a.startswith(("--user=", "--name="))
    ]
    assert argv[0] == "sbatch"
    # The probe survived, so the warning still names the job ahead.
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.build_job_deduped"
    ]
    assert record.__dict__["rtl_fields"]["job_ids"] == ["41"]


def test_a_wedged_squeue_is_not_retried(monkeypatch):
    """The fallback is for an error return, not a hang; retrying a timeout would
    double the cost the probe is bounded to.
    """
    calls = []

    def _run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(list(argv))
        if argv[0] == "squeue":
            raise slurm_module.subprocess.TimeoutExpired("squeue", timeout)
        return SimpleNamespace(returncode=0, stdout="900\n", stderr="")

    monkeypatch.setattr(slurm_module.subprocess, "run", _run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec())

    assert [argv[0] for argv in calls] == ["squeue", "sbatch"]


def _release_run(calls, results):
    """subprocess.run stand-in for ``scontrol update``: records, pops."""

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append({"argv": list(argv), "cwd": cwd, "timeout": timeout})
        result = (
            results.pop(0)
            if results
            else SimpleNamespace(returncode=0, stdout="", stderr="")
        )
        if isinstance(result, BaseException):
            raise result
        return result

    return run


def test_release_dependency_clears_each_job_id(monkeypatch):
    """One ``scontrol update`` per job, plain ids and array elements alike.

    An empty ``Dependency=`` clears the gate, so a job PENDING on the build job's
    ``afterok`` becomes runnable while its array siblings stay pending.
    """
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, []))

    outcome = slurm_module.release_dependency(
        ["1234_1", "1234_3", "999"], cwd="/proj/verif/blk"
    )
    assert outcome.released == ["1234_1", "1234_3", "999"]
    assert (outcome.failures, outcome.skipped, outcome.systemic) == ([], [], None)
    assert [call["argv"] for call in calls] == [
        ["scontrol", "update", "JobId=1234_1", "Dependency="],
        ["scontrol", "update", "JobId=1234_3", "Dependency="],
        ["scontrol", "update", "JobId=999", "Dependency="],
    ]
    # Explicit cwd per the engineering guidelines, and time-boxed so a wedged
    # slurmctld does not hold a compute allocation open.
    assert {call["cwd"] for call in calls} == {"/proj/verif/blk"}
    assert all(call["timeout"] is not None for call in calls)


def test_release_dependency_addresses_the_cluster_that_issued_the_ids(monkeypatch):
    """A job id is unique only within its cluster, so the release addresses the
    cluster that issued it.
    """
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, []))

    slurm_module.release_dependency(["77_2"], cluster="hpc", cwd="/proj")
    assert calls[0]["argv"] == [
        "scontrol",
        "-M",
        "hpc",
        "update",
        "JobId=77_2",
        "Dependency=",
    ]


def test_release_dependency_reports_failures_without_raising(monkeypatch):
    """Release failures are reported, not raised.

    The build job's exit status is the fan-out's life: a failed release is a slower
    start, an exception would cancel the suite. A refused id (unknown or finished)
    does not stop the rest.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=1, stdout="", stderr="slurm_update: Invalid job id"),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
        SimpleNamespace(returncode=1, stdout="", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, results))

    outcome = slurm_module.release_dependency(["1_1", "1_2", "1_3"])
    assert [job_id for job_id, _ in outcome.failures] == ["1_1", "1_3"]
    assert "Invalid job id" in outcome.failures[0][1]
    # An empty stderr still says which command failed and how.
    assert "rc=1" in outcome.failures[1][1]
    assert outcome.released == ["1_2"]
    # Every id was attempted; one refusal does not abandon the rest.
    assert len(calls) == 3
    assert outcome.skipped == [] and outcome.systemic is None


def test_release_dependency_survives_a_missing_or_wedged_scontrol(monkeypatch):
    def run(argv, **kwargs):
        raise OSError("No such file or directory: 'scontrol'")

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    outcome = slurm_module.release_dependency(["1_1"])
    assert [job_id for job_id, _ in outcome.failures] == ["1_1"]
    assert "scontrol" in outcome.failures[0][1]
    assert outcome.systemic is not None


def _held(spec):
    """``scontrol -o show job`` output for a pending job."""
    return SimpleNamespace(
        returncode=0, stdout=f"JobId=2000 JobState=PENDING {spec}\n", stderr=""
    )


def _updates(calls):
    return [call["argv"] for call in calls if "update" in call["argv"]]


def test_shrink_pending_job_lowers_cpus_then_memory(monkeypatch):
    """Two calls, so a site that refuses the memory change keeps the cpu change."""
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, []))

    changed, error = slurm_module.shrink_pending_job(
        "2000",
        cpus=1,
        mem="1G",
        current_cpus=16,
        current_mem="64G",
        cluster="hpc",
        cwd="/proj",
    )
    assert (changed, error) == (["cpus", "mem"], None)
    assert [call["argv"] for call in calls] == [
        ["scontrol", "-M", "hpc", "-o", "show", "job", "2000"],
        [
            "scontrol",
            "-M",
            "hpc",
            "update",
            "JobId=2000",
            "CPUsPerTask=1",
            "MinCPUsNode=1",
            "NumCPUs=1",
        ],
        ["scontrol", "-M", "hpc", "update", "JobId=2000", "MinMemoryNode=1024"],
    ]
    assert {call["cwd"] for call in calls} == {"/proj"}
    assert all(call["timeout"] is not None for call in calls)


def test_shrink_pending_job_never_raises_a_reservation(monkeypatch):
    """An owner cannot raise a pending job's reservation, so a field at or below the target is not touched."""
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, []))

    assert slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=1, current_mem="512M"
    ) == ([], None)
    assert _updates(calls) == []


def test_shrink_pending_job_lowers_a_whole_node_memory_request(monkeypatch):
    """``--mem=0`` asks for all of a node's memory, which is more than any target."""
    calls = []
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, []))

    assert slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=1, current_mem="0"
    ) == (["mem"], None)
    assert [argv[-1] for argv in _updates(calls)] == ["MinMemoryNode=1024"]


def test_shrink_pending_job_reads_the_reservation_sbatch_args_left(monkeypatch):
    """An ``sbatch-args`` override outranks the resolved reservation, so the job is
    shrunk from what the scheduler holds, not from what was resolved."""
    calls = []
    held = _held("NumCPUs=16 NumTasks=1 CPUs/Task=16 MinMemoryNode=0")
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, [held]))

    assert slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=1, current_mem="512M"
    ) == (["cpus", "mem"], None)
    assert [argv[3:] for argv in _updates(calls)] == [
        ["CPUsPerTask=1", "MinCPUsNode=1", "NumCPUs=1"],
        ["MinMemoryNode=1024"],
    ]


def test_shrink_pending_job_keeps_the_task_count_and_lowers_memory_per_cpu(
    monkeypatch,
):
    calls = []
    held = _held("NumCPUs=16 NumTasks=4 CPUs/Task=4 MinMemoryCPU=2G")
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, [held]))

    assert slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=4, current_mem="8G"
    ) == (["cpus", "mem"], None)
    assert [argv[3:] for argv in _updates(calls)] == [
        ["CPUsPerTask=1", "MinCPUsNode=1", "NumCPUs=4"],
        ["MinMemoryCPU=256"],
    ]


def test_shrink_pending_job_brings_a_multi_node_job_to_one_node(monkeypatch):
    """An ``sbatch-args`` node count is part of the reservation, so it goes to 1 first."""
    calls = []
    held = _held("NumNodes=2-2 NumCPUs=16 NumTasks=2 CPUs/Task=8 MinMemoryNode=16G")
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, [held]))

    assert slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=8, current_mem="16G"
    ) == (["nodes", "cpus", "mem"], None)
    assert [argv[3:] for argv in _updates(calls)] == [
        ["NumNodes=1"],
        ["CPUsPerTask=1", "MinCPUsNode=1", "NumCPUs=2"],
        ["MinMemoryNode=1024"],
    ]


def test_shrink_pending_job_leaves_a_multi_node_job_whose_node_change_is_refused(
    monkeypatch,
):
    calls = []
    results = [
        _held("NumNodes=2 NumCPUs=16 NumTasks=2 CPUs/Task=8 MinMemoryNode=16G"),
        SimpleNamespace(returncode=1, stdout="", stderr="Requested node config"),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, results))

    changed, error = slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=8, current_mem="16G"
    )
    assert changed == [] and "node config" in error
    assert [argv[3:] for argv in _updates(calls)] == [["NumNodes=1"]]


def test_shrink_pending_job_leaves_a_job_that_already_started(monkeypatch):
    calls = []
    running = SimpleNamespace(
        returncode=0,
        stdout="JobId=2000 JobState=RUNNING NumCPUs=16 NumTasks=1 MinMemoryNode=32G\n",
        stderr="",
    )
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, [running]))

    assert slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=16, current_mem="32G"
    ) == ([], None)
    assert _updates(calls) == []


def test_shrink_pending_job_reports_a_refusal_and_keeps_what_changed(monkeypatch):
    calls = []
    results = [
        _held("NumCPUs=8 NumTasks=1 CPUs/Task=8 MinMemoryNode=8G"),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
        SimpleNamespace(returncode=1, stdout="", stderr="Access/permission denied"),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, results))

    changed, error = slurm_module.shrink_pending_job(
        "2000", cpus=1, mem="1G", current_cpus=8, current_mem=None
    )
    assert changed == ["cpus"]
    assert "permission denied" in error

    def run(argv, **kwargs):
        raise OSError("No such file or directory: 'scontrol'")

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    changed, error = slurm_module.shrink_pending_job(
        "2000", cpus=1, mem=None, current_cpus=8, current_mem=None
    )
    assert changed == [] and "scontrol" in error


def test_a_systemic_failure_stops_the_batch_instead_of_paying_it_per_id(monkeypatch):
    """A systemic failure stops the batch.

    A wedged controller answers the same way for every id, and one 30 s timeout per
    id would hold the build job and its compile slot for hours. The first timeout
    ends the batch and names what was not attempted.
    """
    calls = []
    results = [subprocess.TimeoutExpired(cmd="scontrol", timeout=30)]
    monkeypatch.setattr(slurm_module.subprocess, "run", _release_run(calls, results))

    outcome = slurm_module.release_dependency(["1_1", "1_2", "1_3", "1_4"])
    assert len(calls) == 1, calls
    assert [job_id for job_id, _ in outcome.failures] == ["1_1"]
    assert outcome.skipped == ["1_2", "1_3", "1_4"]
    assert outcome.systemic is not None
    assert outcome.released == []


def test_a_release_batch_shares_one_budget_across_its_ids(monkeypatch):
    """A release batch shares one time budget across its ids, so its cost is bounded
    by the batch, not the fan-out.
    """
    calls = []
    clock = iter([0.0, 0.0, 0.4, 0.9, 1.4])

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(timeout)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    monkeypatch.setattr(slurm_module.time, "monotonic", lambda: next(clock))

    outcome = slurm_module.release_dependency(
        ["1_1", "1_2", "1_3", "1_4"], budget_s=1.0
    )
    # Each call is time-boxed to what is left of the batch's budget, and the batch
    # stops once there is none.
    assert calls == [pytest.approx(1.0), pytest.approx(0.6), pytest.approx(0.1)]
    assert outcome.released == ["1_1", "1_2", "1_3"]
    assert outcome.skipped == ["1_4"]
    assert "budget" in outcome.systemic
    # Nothing failed: the ids ran out of time and keep their gate.
    assert outcome.failures == []


def test_live_job_ids_asks_squeue_for_the_recorded_bases(monkeypatch):
    """Live job ids come from one squeue query per cluster, over base ids, expanded
    back to elements.

    The handles come from a run manifest, not this process's submissions, so the
    backend asks about the array bases and maps each row back onto the recorded
    elements.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=0,
            stdout="77_[2-3]|Dependency|PENDING|0:00|rb:beta\n",
            stderr="",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    live = backend.live_job_ids(
        [
            JobHandle("76", _spec()),
            JobHandle("77_1", _spec(run_id=1)),
            JobHandle("77_2", _spec(run_id=2)),
            JobHandle("77_3", _spec(run_id=3)),
        ]
    )

    (argv,) = calls
    assert argv[0] == "squeue"
    assert "--noheader" in argv
    assert f"--format={slurm_module._SQUEUE_FORMAT}" in argv
    assert argv[-2] == "--jobs"
    assert sorted(argv[-1].split(",")) == ["76", "77"]
    # 77_1 has started and left the queue; the build job 76 is gone.
    assert live == {"77_2", "77_3"}


def test_live_job_ids_reports_a_drained_fleet_as_gone(monkeypatch):
    """`Invalid job id specified` is how a fleet that aged out of the queue answers,
    and it retires a manifest as stale.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="slurm_load_jobs error: Invalid job id specified",
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert backend.live_job_ids([JobHandle("88", _spec())]) == set()


def test_live_job_ids_treats_a_failed_poll_as_still_live(monkeypatch):
    """A query that errored says nothing about the jobs.

    An unanswered probe reports the recorded ids live, so the run errs towards not
    acting instead of submitting a second fleet or skipping a requested `scancel`.
    """
    calls = []
    results = [
        SimpleNamespace(
            returncode=1, stdout="", stderr="slurm_load_jobs error: timeout"
        )
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    handles = [JobHandle("91", _spec()), JobHandle("92_1", _spec(run_id=1))]
    assert backend.live_job_ids(handles) == {"91", "92_1"}


def test_live_job_ids_queries_each_cluster_with_its_own_selection(monkeypatch):
    """Each cluster is queried with its own selection, because a job id means nothing
    on a cluster that did not issue it.
    """
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout="10|None|RUNNING|0:30|rb:a\n", stderr=""),
        SimpleNamespace(returncode=0, stdout="", stderr=""),
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    live = backend.live_job_ids(
        [
            JobHandle("10", _spec(), cluster="alpha"),
            JobHandle("11", _spec(), cluster="beta"),
        ]
    )

    assert live == {"10"}
    assert [argv[argv.index("-M") + 1] for argv in calls] == ["alpha", "beta"]


def test_live_job_ids_bounds_each_probe_and_reads_a_timeout_as_live(monkeypatch):
    """Each probe is bounded, and a timeout reads as live.

    `--orphans cancel` re-probes on a 30 s grace, so the probe carries the caller's
    remaining deadline. Running out of it says nothing about the jobs, so the ids
    come back live.
    """
    calls = []

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append((list(argv), timeout))
        if timeout is not None:
            # A controller that takes longer than the caller can wait.
            raise slurm_module.subprocess.TimeoutExpired(cmd=argv, timeout=timeout)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    handles = [JobHandle("31", _spec()), JobHandle("32_1", _spec(run_id=1))]
    assert backend.live_job_ids(handles, timeout_s=0.25) == {"31", "32_1"}
    assert [timeout for _argv, timeout in calls] == [0.25]

    # With no deadline the call is unbounded, as the drain wait issues it.
    calls.clear()
    assert backend.live_job_ids(handles) == set()
    assert [timeout for _argv, timeout in calls] == [None]


def test_the_drain_wait_still_polls_without_a_timeout(monkeypatch):
    """`wait_all` has `max-wait` above it, so its polls stay unbounded and its argv is
    unchanged.
    """
    calls = []
    results = [SimpleNamespace(returncode=0, stdout="", stderr="")]

    def run(argv, capture_output=True, text=True, cwd=None, timeout=None):
        calls.append(timeout)
        return (
            results.pop(0)
            if results
            else SimpleNamespace(returncode=0, stdout="", stderr="")
        )

    monkeypatch.setattr(slurm_module.subprocess, "run", run)
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    backend.wait_all([JobHandle("41", _spec())])
    assert calls == [None]


def test_the_verilate_job_has_its_own_name_over_the_same_digest():
    """The verilate job has its own name over the same digest.

    `singleton` serialises on the (user, name) pair, so the two halves of one
    compile cannot share a name: each phase would wait for the other's predecessor,
    which overlapping runs of one suite can satisfy only by deadlock.
    """
    verilate = slurm_module.build_job_name(_build_spec(phase="verilate"))
    build = slurm_module.build_job_name(_build_spec(phase="build"))
    assert verilate.startswith("rb-verilate-")
    assert build.startswith("rb-build-")
    # One suite, one digest: the prefix is the only difference.
    assert verilate.split("-", 2)[2] == build.split("-", 2)[2]
    # An unsplit compile keeps its name.
    assert build == slurm_module.build_job_name(_build_spec())


def test_the_verilate_job_is_submitted_like_a_build_job_with_its_own_phase(
    monkeypatch,
):
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    spec = _build_spec(
        phase="verilate", resources=JobResources(cpus=2, mem="96G", time="01:00:00")
    )
    backend.submit_build(spec)

    _probe, argv = calls
    assert f"--job-name={slurm_module.build_job_name(spec)}" in argv
    assert "--cpus-per-task=2" in argv and "--mem=96G" in argv
    assert "--dependency=singleton" in argv
    # Nothing to reap: it waits for no job of its own.
    assert "--kill-on-invalid-dep=yes" not in argv
    wrapped = shlex.split(argv[argv.index("--wrap") + 1])
    assert wrapped[wrapped.index("--phase") + 1] == "verilate"


def test_the_build_half_waits_for_the_verilate_job_and_keeps_the_dedup(monkeypatch):
    """Both conditions are ANDed: the chain, and the one-at-a-time identity."""
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    backend.submit_build(_build_spec(phase="build"), dependency="1000")

    _probe, argv = calls
    assert "--dependency=afterok:1000,singleton" in argv
    # An `afterok` can become unsatisfiable, so Slurm owns the cleanup; the head may
    # be gone when the verilate job fails.
    assert "--kill-on-invalid-dep=yes" in argv


def test_the_chained_dependency_is_appended_after_sbatch_args(monkeypatch):
    """Slurm resolves a repeated `--dependency` to the last one, so the chain is
    appended after `sbatch-args` and a site passthrough cannot drop it.
    """
    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(
            sbatch_args=["--partition=verif", "--dependency=afterok:7"]
        ).initialise()
    )

    backend.submit_build(_build_spec(phase="build"), dependency="1000")

    _probe, argv = calls
    generated = "--dependency=afterok:1000,afterok:7,singleton"
    assert argv.index(generated) > argv.index("--partition=verif")
    assert argv.index("--dependency=afterok:7") < argv.index(generated)


def test_an_any_of_dependency_loses_the_dedup_but_never_the_chain(monkeypatch):
    """An any-of dependency loses the dedup but never the chain.

    `?` cannot be composed with. The chain is the correctness condition and stays;
    the in-job build lock still makes two builders safe.
    """
    # No dedup clause means no queue probe, so sbatch is the only call.
    calls = []
    results = [SimpleNamespace(returncode=0, stdout="900\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(
        DispatchConfigFile(
            sbatch_args=["--dependency=afterok:7?afterok:8"]
        ).initialise()
    )

    backend.submit_build(_build_spec(phase="build"), dependency="1000")

    (argv,) = calls
    assert "--dependency=afterok:1000" in argv
    assert "--kill-on-invalid-dep=yes" in argv
    assert not any("singleton" in arg for arg in argv)


def test_the_verilate_job_gets_its_own_submission_event(monkeypatch, caplog):
    import logging

    calls, results = [], _dedup_results("")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())

    with caplog.at_level(logging.INFO):
        backend.submit_build(_build_spec(phase="verilate"))
    events = [r.__dict__.get("rtl_event") for r in caplog.records]
    assert "dispatch.verilate_submitted" in events
    assert "dispatch.build_submitted" not in events

    caplog.clear()
    calls[:] = []
    results[:] = _dedup_results("")
    with caplog.at_level(logging.INFO):
        backend.submit_build(_build_spec(phase="build"), dependency="1000")
    events = [r.__dict__.get("rtl_event") for r in caplog.records]
    assert "dispatch.build_submitted" in events
    assert "dispatch.verilate_submitted" not in events


# ------------------------------------------------------------ job tag (#693)

_TAG = "gha-18234567890-1"


def _tagged_backend(monkeypatch, tag=_TAG, **cfg):
    monkeypatch.setenv(slurm_module.JOB_TAG_ENV, tag)
    return SlurmDispatchBackend(DispatchConfigFile(**cfg).initialise())


def _job_names(calls):
    return [
        a.split("=", 1)[1]
        for argv in calls
        for a in argv
        if a.startswith("--job-name=")
    ]


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_no_job_tag_leaves_every_name_unchanged(monkeypatch, tmp_path, value):
    if value is not None:
        monkeypatch.setenv(slurm_module.JOB_TAG_ENV, value)
    calls = []
    results = [SimpleNamespace(returncode=0, stdout="1\n", stderr="")] + _dedup_results(
        ""
    )
    results += _dedup_results("", job_id="3")
    results += [SimpleNamespace(returncode=0, stdout="4\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = SlurmDispatchBackend(DispatchConfigFile().initialise())
    assert backend.job_tag is None

    backend.submit(_spec())
    backend.submit_build(_build_spec())
    backend.submit_build(_build_spec(phase=base_module.BUILD_PHASE_VERILATE))
    backend.submit_array(
        [_spec(), _spec(test_name="other")], array_dir=tmp_path / "array"
    )

    digest = slurm_module.build_job_name(_build_spec()).rsplit("-", 1)[1]
    assert _job_names(calls) == [
        "rb:basic",
        f"rb-build-{digest}",
        f"rb-verilate-{digest}",
        "rb:basic+1",
    ]


def test_the_job_tag_prefixes_a_simulation_job(monkeypatch):
    calls, results = [], [SimpleNamespace(returncode=0, stdout="12\n", stderr="")]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))

    _tagged_backend(monkeypatch).submit(_spec(run_id=3))

    assert _job_names(calls) == [f"{_TAG}:rb:basic:3"]


@pytest.mark.parametrize(
    "phase, prefix",
    [(None, "rb-build"), ("verilate", "rb-verilate")],
    ids=["build", "verilate"],
)
def test_the_job_tag_is_part_of_the_build_identity(monkeypatch, phase, prefix):
    calls, results = [], _dedup_results("41\n")
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    spec = _build_spec(**({} if phase is None else {"phase": phase}))

    _tagged_backend(monkeypatch).submit_build(spec)

    probe, argv = calls
    name = slurm_module.build_job_name(spec, tag=_TAG)
    untagged = slurm_module.build_job_name(spec)
    assert name == f"{_TAG}:{untagged}" and untagged.startswith(f"{prefix}-")
    # The singleton rendezvous and the probe name the same tagged job.
    assert argv[-4:-2] == [f"--job-name={name}", "--dependency=singleton"]
    assert f"--name={name}" in probe


def test_the_job_tag_prefixes_every_array_slice(monkeypatch, tmp_path):
    calls = []
    results = [
        SimpleNamespace(returncode=0, stdout=f"{base}\n", stderr="")
        for base in (100, 101)
    ]
    monkeypatch.setattr(slurm_module.subprocess, "run", _fake_run(calls, results))
    backend = _tagged_backend(monkeypatch, max_array_size=3)

    backend.submit_array(
        [_spec(run_id=i) for i in range(1, 4)], array_dir=tmp_path / "array"
    )

    assert _job_names(calls) == [f"{_TAG}:rb:basic+1/1", f"{_TAG}:rb:basic+0/2"]


@pytest.mark.parametrize(
    "value",
    ["ci run", "ci,run", "ci|run", "ci:run", "ci\trun", " ", "x" * 65, "é"],
    ids=["space", "comma", "pipe", "colon", "tab", "blank", "too-long", "non-ascii"],
)
def test_an_invalid_job_tag_is_a_fatal_error(monkeypatch, caplog, value):
    import logging

    from rtl_buddy.logging_utils import _human_message

    monkeypatch.setenv(slurm_module.JOB_TAG_ENV, value)
    with caplog.at_level(logging.ERROR), pytest.raises(FatalRtlBuddyError) as err:
        SlurmDispatchBackend(DispatchConfigFile().initialise())

    assert slurm_module.JOB_TAG_ENV in str(err.value)
    (record,) = [
        r
        for r in caplog.records
        if r.__dict__.get("rtl_event") == "dispatch.job_tag_invalid"
    ]
    assert record.levelno == logging.ERROR
    assert "A-Z a-z 0-9 . _ -" in _human_message(
        "dispatch.job_tag_invalid", record.__dict__["rtl_fields"]
    )


def test_the_longest_valid_job_tag_is_accepted(monkeypatch):
    assert _tagged_backend(monkeypatch, tag="A.z_0-" + "9" * 58).job_tag == (
        "A.z_0-" + "9" * 58
    )
