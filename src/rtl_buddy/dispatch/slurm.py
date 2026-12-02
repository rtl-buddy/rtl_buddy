# rtl-buddy
#
# Copyright 2024 rtl_buddy contributors
#
"""Slurm dispatch backend.

The head submits one build job per suite (``rb _build-job``) and one ``sbatch --wrap``
sim job per (test, run_id) (``rb _test-job``), each sim gated on the build with
``--dependency=afterok``. Waiting polls ``squeue`` until the queue drains; loading
result envelopes is the caller's job. Slurm client calls use plain ``subprocess.run``
with an explicit ``cwd``, since the head cwd is re-anchored per suite.
"""

import getpass
import hashlib
import logging
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from ..config.dispatch import mem_to_bytes
from ..errors import FatalRtlBuddyError
from ..logging_utils import log_event
from ..process_utils import signals_blocked
from ..tool_manifest import require as require_tool
from .argv import (
    build_job_argv,
    coverage_job_argv,
    elab_job_argv,
    pnr_stage_job_argv,
    signoff_check_job_argv,
    test_job_argv,
)
from .base import (
    BUILD_PHASE_VERILATE,
    CANCEL_TIMEOUT_S,
    SUBMIT_TIMEOUT_S,
    BuildJobSpec,
    CoverageJobSpec,
    DispatchBackend,
    JobHandle,
    PnrStageJobSpec,
    RunnableJobSpec,
    SignoffCheckJobSpec,
    SubmissionAbandoned,
    TestJobSpec,
    telemetry_key,
)
from .progress import DispatchProgress, group_job_ids

logger = logging.getLogger(__name__)

#: Runs a P&R stage job's `sbatch` in a session of its own, so the terminal's Ctrl-C never kills it halfway, and leaves its answer in `$1` (stderr in `$1.err`); until then `$1.tmp` holds it. When the head has given the submission up, which it marks by creating `$2`, the script cancels the job sbatch accepted. The head marks before it looks for the answer, and the script writes the answer before it looks for the mark, so one of them always sees the other.
_GUARDED_SBATCH = r"""
answer=$1 marker=$2 cluster=$3
shift 3
"$@" >"$answer.tmp" 2>"$answer.err"
rc=$?
mv -f "$answer.tmp" "$answer"
if [ -e "$marker" ]; then
    line=
    IFS= read -r line <"$answer" || true
    line=$(printf '%s' "$line" | tr -d '[:space:]')
    id=${line%%;*}
    case $line in *";"*) cluster=${line#*;} ;; esac
    if [ -n "$id" ]; then
        if [ -n "$cluster" ]; then scancel -M "$cluster" "$id"; else scancel "$id"; fi
    fi
fi
exit $rc
"""

#: How often a waiting P&R submission checks whether it has been given up.
_SUBMIT_POLL_S = 0.2

#: How long after `SUBMIT_TIMEOUT_S` a P&R stage's `sbatch` that outlives SIGTERM is killed.
_SUBMIT_KILL_S = 10

#: The exit code of `timeout` when it stopped the command.
_TIMED_OUT = 124


def _runnable_job_argv(spec: RunnableJobSpec) -> list[str]:
    if isinstance(spec, TestJobSpec):
        return test_job_argv(spec)
    if isinstance(spec, SignoffCheckJobSpec):
        return signoff_check_job_argv(spec)
    return elab_job_argv(spec)


# Job states in which Slurm still holds a submitted job alive (job_state_codes(7)),
# minus the retained results in `_TERMINAL_RETAINED_STATES`. `wait_all` waits on this
# set: a missing state hides a live job from the wait, an extra one holds the wait on a
# finished record.
#
# Spelled out because `squeue` without `--states` lists only pending, running and
# completing jobs, and `--states=all` also names finished ones. Long names because
# several states have no short code.
_LIVE_STATES = (
    "PENDING",
    "RUNNING",
    "SUSPENDED",
    # A stopped job retains its CPUs; it has not terminated.
    "STOPPED",
    "CONFIGURING",
    "COMPLETING",
    "STAGE_OUT",
    "SIGNALING",
    "RESIZING",
    "REQUEUED",
    "REQUEUE_HOLD",
    "RESV_DEL_HOLD",
    "REQUEUE_FED",
    "SPECIAL_EXIT",
)

# Results Slurm keeps after the job is over. The drain poll must not wait on them: retry
# treats PREEMPTED as a finished resource kill (`RESOURCE_KILL_STATES`), and REVOKED is
# a federation sibling that will never progress. The dedup probe includes both, since
# naming a predecessor whose record is still queued is harmless there.
_TERMINAL_RETAINED_STATES = ("PREEMPTED", "REVOKED")

# Both filters derive from `_LIVE_STATES` so they cannot drift apart.
_DEDUP_STATES = _LIVE_STATES + _TERMINAL_RETAINED_STATES
_DRAIN_FILTER = ",".join(_LIVE_STATES)
_DEDUP_FILTER = ",".join(_DEDUP_STATES)

# Explicit controller refusals that may clear on a later submission. A timeout
# is ambiguous because the controller may already have accepted the job.
_TRANSIENT_SUBMIT_ERRORS = (
    "batch job submission failed: i/o error writing script/environment to file",
    "maxjobcount",
    "job queue full",
    "temporarily unable to accept job",
    "unable to create job record, try again",
)
# A transiently refused submission waits SUBMIT_RETRY_BACKOFF_SEC, doubling up to
# SUBMIT_RETRY_BACKOFF_MAX_SEC, and gives up once the next wait would pass
# SUBMIT_RETRY_DEADLINE_SEC since the first attempt.
SUBMIT_RETRY_BACKOFF_SEC = 30
SUBMIT_RETRY_BACKOFF_MAX_SEC = 300
SUBMIT_RETRY_DEADLINE_SEC = 1800


def _is_transient_refusal(stderr: str | None) -> bool:
    text = (stderr or "").lower()
    return any(marker in text for marker in _TRANSIENT_SUBMIT_ERRORS)


# sbatch gave up waiting for the controller's answer. The controller may have accepted
# the job all the same, so the submission is never repeated: the queue is searched for
# the job instead (see `SlurmDispatchBackend._await_unanswered`). sbatch itself does
# not retry this error, for the same reason.
_UNANSWERED_SUBMIT_ERRORS = ("socket timed out on send/recv operation",)
# An unanswered submission's queue is searched after the same doubling waits as a
# retry, until the next wait would pass SUBMIT_ADOPT_DEADLINE_SEC since the answer
# failed. Past that, the run fails without resubmitting. Five minutes is MUNGE's
# default credential lifetime, after which a request the controller had not yet read
# is refused rather than queued.
SUBMIT_ADOPT_DEADLINE_SEC = 300
# Seconds a job's submit time may precede the attempt, for clock differences between
# the head and the controller.
_ADOPT_CLOCK_SKEW_SEC = 10


def _is_unanswered(stderr: str | None) -> bool:
    text = (stderr or "").lower()
    return any(marker in text for marker in _UNANSWERED_SUBMIT_ERRORS)


def _last_line(stderr: str | None) -> str:
    text = (stderr or "").strip()
    return text.splitlines()[-1] if text else ""


def _last_long_option(argv: Sequence[str], option: str) -> str | None:
    """The value of the last ``--option=value`` in ``argv``, the one sbatch obeys."""
    found = None
    for arg in argv:
        if arg.startswith(f"{option}="):
            found = arg.partition("=")[2]
    return found


class _SbatchOutcome(NamedTuple):
    proc: subprocess.CompletedProcess
    # Resubmissions after the first attempt, and seconds from it to this outcome.
    retries: int
    waited_sec: float
    # Set when the last attempt went unanswered (`_UNANSWERED_SUBMIT_ERRORS`) and no
    # job of it was taken over: the job name searched for, the searches made and how
    # many of them could not read the queue, the jobs found when more than one could be
    # it, and why the queue was not searched at all.
    unanswered: bool = False
    job_name: str | None = None
    searches: int = 0
    failed_searches: int = 0
    candidates: tuple[str, ...] = ()
    unsearched: str = ""
    # The cluster selection, for the `squeue -M` the advice prints.
    clusters: str | None = None

    def retry_note(self) -> str:
        """A parenthetical on the retries and searches made, or empty."""
        notes = []
        if self.retries:
            # The searches' note gives the time when there is one.
            over = "" if self.searches else f" over {round(self.waited_sec)}s"
            notes.append(
                f"still refused after {self.retries} "
                f"{'retry' if self.retries == 1 else 'retries'}{over}"
            )
        if self.unanswered:
            notes.append("not resubmitted")
            if self.candidates:
                notes.append(
                    f"{len(self.candidates)} jobs named {self.job_name} found "
                    f"({', '.join(self.candidates)}), so none was taken as this one"
                )
            elif self.searches:
                failed = (
                    f", {self.failed_searches} of which could not read the queue"
                    if self.failed_searches
                    else ""
                )
                notes.append(
                    f"no job named {self.job_name} found in the queue after "
                    f"{self.searches} "
                    f"{'search' if self.searches == 1 else 'searches'} over "
                    f"{round(self.waited_sec)}s{failed}"
                )
            elif self.unsearched:
                notes.append(f"the queue was not searched: {self.unsearched}")
        if not notes:
            return ""
        return f" ({'; '.join(notes)})"

    def advice(self) -> str:
        """What to do about an unanswered submission, appended after sbatch's message."""
        if not self.unanswered:
            return ""
        where = f" -M {self.clusters}" if self.clusters else ""
        look = (
            f"; look for it with `squeue{where} --user=$USER --name={self.job_name}` "
            "and cancel it"
            if self.job_name
            else "; look for it with squeue and cancel it"
        )
        return (
            "; the controller did not answer, so it may still have queued the job, "
            f"and rb never submits it twice{look} before rerunning"
        )


# squeue answers a state name its Slurm predates with `Invalid job state specified:
# <NAME>`. Dropping only that name keeps every state the cluster knows; dropping
# `--states` would fall back to squeue's narrower default and hide held jobs. An empty
# capture names nothing.
_INVALID_STATE_RE = re.compile(
    r"invalid job state[s]?(?: specified)?\s*:?\s*([A-Za-z_,]*)", re.I
)
# squeue's answer once none of the ids are queued any more: the jobs aged out, which is
# completion.
_GONE_FROM_QUEUE = "invalid job id"


def _rejected_states(stderr: str) -> tuple[str, ...] | None:
    """State names squeue refused, or ``None`` when it refused none.

    An empty tuple means it rejected the filter without naming a name, which
    the caller can only answer by dropping the filter rather than one entry.
    """
    match = _INVALID_STATE_RE.search(stderr or "")
    if match is None:
        return None
    named = (match.group(1) or "").replace(",", " ").split()
    return tuple(name.upper() for name in named)


# squeue reason for a job whose `afterok` dependency failed: PENDING but never runnable.
# Slurm reaps our jobs itself through `--kill-on-invalid-dep` (see `_dependency_argv`);
# `wait_all` sweeps this reason as the fallback for sites or Slurms that ignore the
# flag.
_NEVER_SATISFIED = "DependencyNeverSatisfied"

# Columns per poll: id | reason | state | time-used | name. Parsing tolerates short
# lines.
_SQUEUE_FORMAT = "%i|%r|%T|%M|%j"
_SQUEUE_RUNNING_STATE = "RUNNING"

# One element per manifest line, indexed by SLURM_ARRAY_TASK_ID; lines are shlex-quoted,
# so eval rebuilds the argv. A missing line fails the element loudly instead of exiting
# 0 with no envelope.
_ARRAY_SCRIPT = """#!/bin/bash
set -uo pipefail
cmd=$(sed -n "${SLURM_ARRAY_TASK_ID}p" "$1")
if [ -z "$cmd" ]; then
  echo "rb: no manifest line ${SLURM_ARRAY_TASK_ID} in $1" >&2
  exit 2
fi
eval "$cmd"
"""

_SACCT_FORMAT = (
    "JobID,State,ElapsedRaw,TimelimitRaw,AllocCPUS,ReqCPUS,ReqMem,TotalCPU,MaxRSS"
)

# `AllocCPUS` can exceed the request: whole-core allocation with `ThreadsPerCore=2`
# turns `--cpus-per-task=1` into 2, which would cap a single-threaded job's cpu
# efficiency at 0.5. `ReqCPUS` is what the project YAML controls, so right-sizing ratios
# against it.

# `scontrol show config` prints padded `Key = Value` lines.
_MAX_ARRAY_SIZE_RE = re.compile(r"^MaxArraySize\s*=\s*(\d+)\s*$", re.MULTILINE)
# `SchedulerParameters=max_array_tasks=N` is a second ceiling: a task count, inclusive,
# where MaxArraySize bounds the task index exclusively. `scontrol show config` keeps
# reporting the larger MaxArraySize, so slices sized from it alone can be refused.
_SCHEDULER_PARAMS_RE = re.compile(r"^SchedulerParameters\s*=\s*(.*)$", re.MULTILINE)
_MAX_ARRAY_TASKS_RE = re.compile(r"\bmax_array_tasks\s*=\s*(\d+)\b")


def _max_array_tasks(config_text: str) -> int | None:
    """``max_array_tasks`` from a ``scontrol show config`` dump, or ``None``.

    Read from the ``SchedulerParameters`` line only.
    """
    params = _SCHEDULER_PARAMS_RE.search(config_text)
    if params is None:
        return None
    match = _MAX_ARRAY_TASKS_RE.search(params.group(1))
    return int(match.group(1)) if match is not None else None


# The probe is optional: a slow or unreachable slurmctld costs a bounded wait and leaves
# chunking off, never a hang.
_SCONTROL_TIMEOUT_S = 30
# Options by which `sbatch-args` sends jobs to another cluster; the probe must follow
# them, since `scontrol show config` alone reads the local slurmctld.
#
# Only exact spellings are matched. sbatch accepts any unambiguous long-option prefix,
# but every proper prefix of `--clusters` is also a prefix of `--cluster-constraint` (a
# feature list), so sbatch rejects them as ambiguous. `--cluster` is kept as a tolerated
# alias.
_CLUSTER_OPTS = ("-M", "--clusters", "--cluster")
# Equivalent of `--clusters`, with the command line winning.
_CLUSTER_ENV = "SBATCH_CLUSTERS"
# Reserved value selecting every registered cluster.
_CLUSTER_ALL = "all"


def _is_multi_cluster(value: str) -> bool:
    """Whether this cluster selection names more than one cluster (``a,b`` or ``all``).

    No single ``MaxArraySize`` applies then, and ``scontrol -M all show config`` returns
    one config block per cluster.
    """
    return "," in value or value.strip().lower() == _CLUSTER_ALL


def _selected_cluster(sbatch_args: Sequence[str]) -> str | None:
    """The cluster ``sbatch-args`` submits to, or ``None`` for the local one.

    Accepts ``-M name``, ``-Mname``, ``--clusters=name``, ``--clusters name`` and the
    ``--cluster`` alias (see :data:`_CLUSTER_OPTS`); the last occurrence wins, as in
    sbatch. The value is returned verbatim, including multi-cluster lists.
    """
    selected = None
    for index, arg in enumerate(sbatch_args):
        if arg in _CLUSTER_OPTS:
            following = sbatch_args[index + 1 :]
            if following:
                selected = following[0]
        elif arg.startswith(("--clusters=", "--cluster=")):
            selected = arg.split("=", 1)[1]
        elif arg.startswith("-M") and len(arg) > 2:
            selected = arg[2:]
    return selected or None


# Time budget for releasing one compile key's jobs, across all clusters. The build job
# holds one deadline per key and passes the remainder as `budget_s`, so an unreachable
# controller cannot hold it for hours.
RELEASE_BUDGET_S = 60


class ReleaseOutcome(NamedTuple):
    """Result of one :func:`release_dependency` batch.

    ``systemic`` is set when the batch stopped early (timeout, or ``scontrol`` not
    executable); ``skipped`` holds the ids never attempted, and the caller should stop
    releasing for the run. A per-id refusal is an ordinary entry in ``failures`` and the
    batch continues.
    """

    released: list[str]
    failures: list[tuple[str, str]]
    skipped: list[str]
    systemic: str | None


def release_dependency(
    job_ids: Sequence[str],
    *,
    cluster: str | None = None,
    cwd: str | None = None,
    budget_s: float | None = None,
) -> ReleaseOutcome:
    """Clear these jobs' scheduler dependency and report what happened.

    Runs ``scontrol update JobId=<id> Dependency=`` per id. Plain and array-element ids
    (``1234``, ``1234_3``) both work, and siblings stay pending. ``cluster`` is the
    cluster that issued the ids, since job ids are unique only within a cluster. Called
    from the build job against ids from the gates manifest.

    The batch shares ``budget_s`` (default :data:`RELEASE_BUDGET_S`) and each call is
    time-boxed to what is left. Never raises: an unreleased job keeps its ``afterok``
    gate and only loses the early start.
    """
    cluster_argv = [] if cluster is None else ["-M", cluster]
    released: list[str] = []
    failures: list[tuple[str, str]] = []
    systemic: str | None = None
    deadline = time.monotonic() + (RELEASE_BUDGET_S if budget_s is None else budget_s)
    pending = list(job_ids)
    while pending:
        job_id = pending.pop(0)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            systemic = "release budget exhausted"
            pending.insert(0, job_id)
            break
        try:
            proc = subprocess.run(
                [
                    "scontrol",
                    *cluster_argv,
                    "update",
                    f"JobId={job_id}",
                    "Dependency=",
                ],
                capture_output=True,
                text=True,
                cwd=cwd,
                timeout=min(_SCONTROL_TIMEOUT_S, remaining),
            )
        except (OSError, subprocess.SubprocessError) as e:
            # Systemic: every remaining id would fail the same way. Stop the batch.
            systemic = str(e)[:200]
            failures.append((job_id, systemic))
            break
        if proc.returncode != 0:
            failures.append(
                (
                    job_id,
                    (
                        proc.stderr.strip()
                        or f"`scontrol update` failed (rc={proc.returncode})"
                    )[:200],
                )
            )
            continue
        released.append(job_id)
    return ReleaseOutcome(released, failures, pending, systemic)


# What a build job keeps once its verilate job has built every key: it starts, copies
# the verilate job's records and exits, which needs one core and the head's footprint.
IDLE_BUILD_JOB_CPUS = 1
IDLE_BUILD_JOB_MEM = "1G"


def pending_reservation(
    job_id: str, *, cluster: str | None = None, cwd: str | None = None
) -> dict | None:
    """What the scheduler holds for ``job_id`` now, or ``None`` if it cannot say.

    Read with ``scontrol -o show job``, so ``sbatch-args`` overrides and anything the
    site applied are included. Returns ``{"state", "num_nodes", "num_cpus",
    "num_tasks", "mem_node", "mem_cpu"}``; ``num_nodes`` is the low end of the held
    node range, and memory is in bytes and is ``None`` where the job does not request
    it that way. Never raises.
    """
    cluster_argv = [] if cluster is None else ["-M", cluster]
    try:
        proc = subprocess.run(
            ["scontrol", *cluster_argv, "-o", "show", "job", str(job_id)],
            capture_output=True,
            text=True,
            cwd=cwd,
            timeout=_SCONTROL_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    fields = dict(token.split("=", 1) for token in proc.stdout.split() if "=" in token)
    try:
        num_cpus = int(fields["NumCPUs"])
        num_tasks = int(fields.get("NumTasks") or 1)
        num_nodes = int((fields.get("NumNodes") or "1").split("-")[0])
    except (KeyError, ValueError):
        return None
    return {
        "state": fields.get("JobState"),
        "num_nodes": max(1, num_nodes),
        "num_cpus": num_cpus,
        "num_tasks": max(1, num_tasks),
        "mem_node": mem_to_bytes(fields.get("MinMemoryNode")),
        "mem_cpu": mem_to_bytes(fields.get("MinMemoryCPU")),
    }


def shrink_pending_job(
    job_id: str,
    *,
    cpus: int,
    mem: str | None,
    current_cpus: int,
    current_mem: str | None,
    cluster: str | None = None,
    cwd: str | None = None,
) -> tuple[list[str], str | None]:
    """Lower a pending job's reservation; return ``(fields changed, error)``.

    ``cpus`` is per task and ``mem`` per node. The current reservation is read back
    from the scheduler (:func:`pending_reservation`), so an ``sbatch-args`` override
    of what was submitted counts; ``current_cpus`` and ``current_mem`` are used only
    when that read fails. A job that is no longer pending is left alone.

    Runs ``scontrol update JobId=<id>`` with ``NumNodes=1`` for a job held on several
    nodes, then ``CPUsPerTask``, ``MinCPUsNode`` and ``NumCPUs``, then the memory, one
    call each, so a site that refuses a later change keeps the earlier ones. A refused
    node change stops there and leaves the job as it was. Memory requested per CPU is lowered per CPU.
    Only lowers: a field already at or below its target is left alone, since Slurm
    refuses an owner's increase. A reserved memory of 0 is a whole node's, above any
    target. Never raises; a job left as it was only starts later.
    """
    cluster_argv = [] if cluster is None else ["-M", cluster]
    held = pending_reservation(job_id, cluster=cluster, cwd=cwd)
    if held is not None and held["state"] not in (None, "PENDING"):
        return [], None
    num_tasks = held["num_tasks"] if held is not None else 1
    reserved_cpus = held["num_cpus"] if held is not None else current_cpus
    target_cpus = cpus * num_tasks
    updates = []
    if held is not None and held["num_nodes"] > 1:
        updates.append(("nodes", ["NumNodes=1"]))
    if reserved_cpus > target_cpus:
        updates.append(
            (
                "cpus",
                [
                    f"CPUsPerTask={cpus}",
                    f"MinCPUsNode={cpus}",
                    f"NumCPUs={target_cpus}",
                ],
            )
        )
    target_mem = mem_to_bytes(mem)
    if held is not None and held["mem_cpu"] is not None:
        if target_mem is not None:
            per_cpu = math.ceil(target_mem / target_cpus)
            if held["mem_cpu"] == 0 or held["mem_cpu"] > per_cpu:
                updates.append(("mem", [f"MinMemoryCPU={math.ceil(per_cpu / 2**20)}"]))
    else:
        reserved_mem = (
            held["mem_node"] if held is not None else mem_to_bytes(current_mem)
        )
        if target_mem is not None and (
            reserved_mem is None or reserved_mem == 0 or reserved_mem > target_mem
        ):
            updates.append(("mem", [f"MinMemoryNode={math.ceil(target_mem / 2**20)}"]))
    changed: list[str] = []
    for field, assignments in updates:
        try:
            proc = subprocess.run(
                ["scontrol", *cluster_argv, "update", f"JobId={job_id}", *assignments],
                capture_output=True,
                text=True,
                cwd=cwd,
                timeout=_SCONTROL_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError) as e:
            return changed, str(e)[:200]
        if proc.returncode != 0:
            return changed, (
                proc.stderr.strip()
                or f"`scontrol update` failed (rc={proc.returncode})"
            )[:200]
        changed.append(field)
    return changed, None


# `MaxRSS` is a peak over samples, so a job shorter than the sampling interval reports a
# near-zero peak. Request per-second task sampling instead of the site default (30 s).
_ACCT_FREQ_OPT = "--acctg-freq"
_ACCT_FREQ_DEFAULT = f"{_ACCT_FREQ_OPT}=task=1"
_DEFAULT_ACCT_INTERVAL_S = 1.0

# ------------------------------------------------ build-job dedup
#
# Build jobs are named per suite and submitted with `--dependency=singleton`, so Slurm
# runs one build job per (user, name) at a time and a second run of the suite queues
# behind the first. The in-job `flock` also keeps concurrent builds safe, but parks the
# second builder in a compute allocation, and is process-local on NFS mounts with
# `nolock`.
_BUILD_JOB_NAME_PREFIX = "rb-build"
# The verilate half of a split compile has its own name over the same digest.
# `singleton` serialises per name, so a shared name would make each phase wait on the
# other's predecessor and deadlock overlapping runs.
_VERILATE_JOB_NAME_PREFIX = "rb-verilate"
# Names no job ids, so it has no check-then-submit race and works where `squeue` is
# unavailable.
_DEDUP_DEPENDENCY = "singleton"
# sbatch's default for `-d/--dependency`; a command-line option overrides it, so the
# generated dependency composes with it.
_SBATCH_DEPENDENCY_ENV = "SBATCH_DEPENDENCY"
# One expression may use `,` (all) or `?` (any), not both, so an expression using `?`
# cannot be composed with.
_DEPENDENCY_OR_SEPARATOR = "?"
# sbatch accepts any unambiguous long-option prefix. `--dep` is the shortest that cannot
# mean `--deadline`, `--delay-boot` or `--distribution`.
_DEPENDENCY_OPT = "--dependency"
_DEPENDENCY_MIN_ABBREV = "--dep"
# The informational probe counts jobs in `_DEDUP_FILTER` as in flight. It is time-boxed
# because it only feeds a log line; the guarantee is the dependency.
_DEDUP_TIMEOUT_SEC = 20.0


def _is_dependency_opt(arg: str) -> bool:
    """Whether ``arg`` is the long ``--dependency`` option, abbreviated or not.

    Prefixes shorter than :data:`_DEPENDENCY_MIN_ABBREV` are not claimed. The caller
    splits ``=value`` first and passes the flag half.
    """
    return arg.startswith(_DEPENDENCY_MIN_ABBREV) and _DEPENDENCY_OPT.startswith(arg)


#: Environment variable whose value prefixes every job name.
JOB_TAG_ENV = "RTL_BUDDY_JOB_TAG"
# The separator is outside the tag alphabet, so the first `:` ends the tag. The alphabet
# excludes `,` (squeue/sacct/scancel `--name` lists) and `|` (the drain poll's delimiter).
_JOB_TAG_SEPARATOR = ":"
_JOB_TAG_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


def resolve_job_tag(raw: str | None) -> str | None:
    """The job tag ``raw`` names, or ``None`` when unset or empty.

    Raises :class:`FatalRtlBuddyError` for a value outside ``[A-Za-z0-9._-]{1,64}``.
    """
    if not raw:
        return None
    if _JOB_TAG_RE.fullmatch(raw) is None:
        log_event(
            logger,
            logging.ERROR,
            "dispatch.job_tag_invalid",
            env=JOB_TAG_ENV,
            value=raw,
        )
        raise FatalRtlBuddyError(
            f"{JOB_TAG_ENV}={raw!r} is not a valid job tag: use 1-64 of "
            "A-Z a-z 0-9 . _ -"
        )
    return raw


def tagged_job_name(name: str, tag: str | None) -> str:
    """``name`` behind ``tag`` and the separator, or ``name`` untagged."""
    return name if tag is None else f"{tag}{_JOB_TAG_SEPARATOR}{name}"


def build_job_name(spec: BuildJobSpec, *, tag: str | None = None) -> str:
    """The Slurm job name for ``spec``: one name per suite directory and job tag.

    Deterministic across runs and processes, because ``--dependency=singleton``
    serialises jobs sharing a name and owner. The identity is the suite directory, which
    owns ``artefacts/.shared-builds/``. Finer keys are wrong: different tests or builder
    modes of one suite can compile the same key into the same ``obj_dir``. The compile
    key itself is unavailable, since it is only known after the config's ``pre()`` hook
    runs inside the job. Over-matching costs queue latency, never a wrong build.

    The verilate and build halves of a split compile use ``rb-verilate-<hash>`` and
    ``rb-build-<hash>`` over one digest.

    Under ``serialise-checkouts`` (``spec.serialise_key``) the identity is the suite's
    shared-build cache directory instead, which every checkout sharing the cache root
    resolves alike. Their jobs then share names, so a later checkout's verilate and build
    jobs pend behind an earlier checkout's and reuse its stamp (#821).
    """
    identity = spec.serialise_key or os.path.abspath(spec.suite_dir)
    # os.fsencode, not .encode("utf-8"): a non-UTF-8 path byte arrives surrogate-escaped
    # and would raise UnicodeEncodeError.
    digest = hashlib.sha256(os.fsencode(identity)).hexdigest()[:12]
    prefix = (
        _VERILATE_JOB_NAME_PREFIX
        if getattr(spec, "phase", None) == BUILD_PHASE_VERILATE
        else _BUILD_JOB_NAME_PREFIX
    )
    return tagged_job_name(f"{prefix}-{digest}", tag)


def _parse_mem_to_bytes(text: str) -> int | None:
    """Parse sacct memory strings like ``2948K`` / ``1.5G`` / ``4Gn``."""
    text = text.strip().rstrip("nc")  # legacy per-node/per-cpu suffixes
    if not text:
        return None
    scale = {"K": 2**10, "M": 2**20, "G": 2**30, "T": 2**40}
    unit = text[-1].upper()
    if unit in scale:
        try:
            return int(float(text[:-1]) * scale[unit])
        except ValueError:
            return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _parse_cpu_time_to_seconds(text: str) -> float | None:
    """Parse sacct TotalCPU ``[DD-]HH:MM:SS[.ms]`` / ``MM:SS[.ms]``."""
    text = text.strip()
    if not text:
        return None
    days = 0
    if "-" in text:
        day_part, text = text.split("-", 1)
        try:
            days = int(day_part)
        except ValueError:
            return None
    parts = text.split(":")
    try:
        parts = [float(p) for p in parts]
    except ValueError:
        return None
    if not 1 <= len(parts) <= 3:
        return None
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + part
    return days * 86400 + seconds


def _parse_squeue_line(line: str) -> dict | None:
    """One ``_SQUEUE_FORMAT`` line as a record, or ``None`` when it has no id.

    Tolerates short lines: only the id and reason drive decisions.
    """
    job_id, _, rest = line.partition("|")
    job_id = job_id.strip()
    if not job_id:
        return None
    fields = rest.split("|")

    def at(index: int) -> str:
        return fields[index].strip() if len(fields) > index else ""

    return {
        "id": job_id,
        "reason": at(0),
        "state": at(1),
        "time": at(2),
        "name": at(3),
    }


def _expand_squeue_id(
    job_id: str, handle_ids: Sequence[str] | None = None
) -> list[str]:
    """Handle ids one squeue id stands for.

    Handles ``1235``, ``1235_3``, ``1235_[1-40]``, ``1235_[1,3-5]`` and
    ``1235_[1-40%4]``. A bare base id is expanded to every handle sharing it, so a whole
    array is not counted as one job.
    """
    base, sep, element = job_id.partition("_")
    if not sep:
        if handle_ids is None:
            return [job_id]
        matches = [h for h in handle_ids if h == base or h.startswith(f"{base}_")]
        return matches or [job_id]
    if not element.startswith("["):
        return [job_id]
    body = element.strip("[]")
    body = body.split("%", 1)[0]  # drop the --array=%N throttle suffix
    expanded = []
    for part in body.split(","):
        part = part.strip()
        if not part:
            continue
        low, dash, high = part.partition("-")
        if dash and low.isdigit() and high.isdigit():
            expanded.extend(str(i) for i in range(int(low), int(high) + 1))
        else:
            expanded.append(part)
    return [f"{base}_{index}" for index in expanded] or [job_id]


# The cfg-dispatch fields an array ceiling can come from. A rejected slice is reported
# against the field that governed it.
_FIELD_MAX_ARRAY_SIZE = "cfg-dispatch.max-array-size"
_FIELD_MAX_ARRAY_TASKS = "cfg-dispatch.max-array-tasks"


class _ArrayLimit(NamedTuple):
    """The resolved slice size and its provenance.

    ``elements`` is ``None`` when no limit is known; ``source`` is ``config`` or
    ``scontrol``; ``governed_by`` is the ceiling that set it.
    """

    elements: int | None
    source: str | None = None
    governed_by: str | None = None


def _parsable_submission(stdout: str) -> tuple[str, str | None]:
    """``(job id, cluster)`` from ``sbatch --parsable`` output.

    The output is ``jobid`` or ``jobid;cluster``. The cluster is kept because ids are
    unique per cluster, and ``scancel`` needs it.
    """
    job_id, _, cluster = stdout.strip().partition(";")
    return job_id.strip(), (cluster.strip() or None)


def _task_sampling_interval(value: str) -> float | None:
    """Seconds between task samples in an ``--acctg-freq`` value.

    Accepts a bare interval (``30``) and the typed form (``task=5,energy=0``); only the
    ``task`` datatype counts. Returns ``None`` when the value says nothing about task
    sampling and ``math.inf`` when it disables it (``task=0``). The two differ: unknown
    leaves the peak trusted, disabled distrusts it.
    """
    intervals = []
    for part in value.split(","):
        datatype, _, interval = part.rpartition("=")
        if datatype not in ("", "task"):
            continue
        try:
            intervals.append(float(interval))
        except ValueError:
            return None
    if not intervals:
        return None
    if min(intervals) <= 0:
        return math.inf
    return min(intervals)


class SlurmDispatchBackend(DispatchBackend):
    name = "slurm"
    dispatches_coverage_tail = True

    def __init__(self, dispatch_cfg):
        # Raises with the manifest's install hint when the Slurm client is absent.
        require_tool("slurm")
        self.sbatch_args = list(dispatch_cfg.sbatch_args)
        self.poll_interval = dispatch_cfg.poll_interval
        self.progress_interval = getattr(dispatch_cfg, "progress_interval", 60.0)
        self.max_wait = getattr(dispatch_cfg, "max_wait", None)
        # Resolved on the first array submit, so constructing a backend never shells
        # out.
        self.max_array_size = getattr(dispatch_cfg, "max_array_size", None)
        # `SchedulerParameters=max_array_tasks` caps tasks per array independently of
        # MaxArraySize, so it has its own field.
        self.max_array_tasks = getattr(dispatch_cfg, "max_array_tasks", None)
        # Cached per cluster selection. The selection is read on demand because
        # $SBATCH_CLUSTERS is part of it.
        self._elements_per_array_by_cluster: dict[str | None, _ArrayLimit] = {}
        self._acct_interval_s = self._resolve_accounting_frequency()
        # Retired after the first failure, so a hung `squeue` costs its timeout once per
        # run.
        self._dedup_probe_available = True
        # Base ids of every job this backend was given, so the search for an unanswered
        # submission's job never takes one of them.
        self._accepted_base_ids: set[str] = set()
        # Drain-poll state filter per cluster; a missing entry means the full
        # `_DRAIN_FILTER`. Per cluster because federated clusters can run different
        # Slurm versions, and narrowing to the oldest would hide held jobs on newer
        # ones.
        self._wait_states_by_cluster: dict = {}
        # Clusters whose poll already failed: the first failure warns, the rest log at
        # DEBUG.
        self._wait_poll_failed: set = set()
        #: Why the last queue poll that could not be read failed.
        self.last_poll_error: str | None = None
        self.job_tag = resolve_job_tag(os.environ.get(JOB_TAG_ENV))

    def _resolve_accounting_frequency(self) -> float | None:
        """Request per-second task sampling unless the user asked for a rate.

        Prepended, so user ``sbatch-args`` come later and win. Returns the interval that
        applies to submitted jobs; right-sizing uses it to decide whether a job ran long
        enough to be sampled. A user value with no usable task interval (for example
        ``--acctg-freq=energy=30``) is logged at WARNING and the default is still
        requested.
        """
        for index, arg in enumerate(self.sbatch_args):
            if arg == _ACCT_FREQ_OPT:
                following = self.sbatch_args[index + 1 :]
                value = following[0] if following else ""
            elif arg.startswith(f"{_ACCT_FREQ_OPT}="):
                value = arg.split("=", 1)[1]
            else:
                continue
            interval = _task_sampling_interval(value)
            if interval is not None:
                return interval
            log_event(
                logger,
                logging.WARNING,
                "dispatch.accounting_frequency_unusable",
                backend=self.name,
                sbatch_arg=f"{_ACCT_FREQ_OPT} {value}".strip(),
                default=_ACCT_FREQ_DEFAULT,
            )
            break
        self.sbatch_args.insert(0, _ACCT_FREQ_DEFAULT)
        log_event(
            logger,
            logging.DEBUG,
            "dispatch.accounting_frequency_requested",
            backend=self.name,
            sbatch_arg=_ACCT_FREQ_DEFAULT,
        )
        return _DEFAULT_ACCT_INTERVAL_S

    @property
    def effective_sbatch_args(self) -> list:
        """The ``sbatch-args`` as submitted, including the prepended ``--acctg-freq``.

        Right-sizing judges a job's cpu request by it.
        """
        return self.sbatch_args

    def accounting_interval_s(self) -> float | None:
        return self._acct_interval_s

    @staticmethod
    def _cwd_of(handles: Sequence[JobHandle | None]) -> str | None:
        # Skips None handles so cancel_all is not disarmed by a bad caller.
        for h in handles:
            if h is not None:
                return h.spec.suite_dir
        return None

    def _reservation_argv(self, resources, *, job_name, chdir, log_path) -> list[str]:
        """Common sbatch reservation flags for build and sim jobs.

        ``job_name`` may be ``None`` for a caller that appends its own after
        ``sbatch_args``.
        """
        cmd = [
            "sbatch",
            "--parsable",
            *([] if job_name is None else [f"--job-name={job_name}"]),
            f"--chdir={chdir}",
            # Explicit: right-sizing needs a defined limit, and partitions may default
            # to UNLIMITED.
            f"--time={resources.time}",
            f"--cpus-per-task={resources.cpus}",
        ]
        if resources.mem is not None:
            cmd.append(f"--mem={resources.mem}")
        if log_path is not None:
            # stderr merges into --output when --error is not given.
            cmd.append(f"--output={log_path}")
        return cmd

    @staticmethod
    def _dependency_argv(dependency: str | None) -> list[str]:
        """The ``afterok`` gate, plus ``--kill-on-invalid-dep=yes``.

        Slurm then removes the job if the dependency can never be met. Slurm owning the
        cleanup is the only form that survives a SIGKILLed head.
        """
        if dependency is None:
            return []
        return [f"--dependency=afterok:{dependency}", "--kill-on-invalid-dep=yes"]

    def _retire_dedup_probe(self, error: str, **fields) -> list[str]:
        """Log that the probe failed, stop asking, and return no ids.

        Failures are properties of the submit host, not the suite, so retrying would
        repeat the cost. The guarantee (``--dependency=singleton``) is unaffected.
        """
        self._dedup_probe_available = False
        log_event(
            logger,
            logging.DEBUG,
            "dispatch.build_dedup_unavailable",
            **fields,
            error=(
                f"{error}; not asking again this run — the build job is still "
                "serialised by --dependency=singleton, only the warning naming "
                "the job it waits for is lost"
            ),
        )
        return []

    def _queued_build_ids(self, job_name: str, *, cwd: str) -> list[str]:
        """This user's build jobs still in flight under ``job_name``.

        Informational only: the serialisation is ``--dependency=singleton``; this probe
        lets the warning name the jobs being waited on. The filter is
        :data:`_DEDUP_FILTER`, which includes held states. Every failure returns no ids,
        logs at DEBUG and disables the probe for the run (see
        :meth:`_retire_dedup_probe`). Scoped to this user and to the cluster
        ``sbatch-args`` selects.
        """
        if not self._dedup_probe_available:
            return []
        fields = {"job_name": job_name, "suite_dir": cwd}
        # The raw selection, not `self.cluster`, which collapses multi-cluster
        # selections to None.
        selection = self._cluster_selection()
        if selection is not None and _is_multi_cluster(selection):
            # Slurm picks the cluster at submit, so a job id from one queue would be
            # ambiguous. With `DependencyParameters=disable_remote_singleton`,
            # `singleton` is fulfilled per cluster only; the message below says so, once
            # per run.
            return self._retire_dedup_probe(
                f"sbatch-args select several clusters ({selection}), so a job "
                "id from any one of them would be ambiguous; note that with "
                "DependencyParameters=disable_remote_singleton the build job's "
                "singleton is fulfilled on its own cluster only, so builds "
                "routed to different clusters are serialised by the shared "
                "build directory's flock alone",
                **fields,
            )
        try:
            user = getpass.getuser()
        except Exception as e:  # noqa: BLE001 - no login name, no probe
            return self._retire_dedup_probe(str(e), **fields)
        # Follow `sbatch-args` to the submit cluster; a bare `squeue` reads the local
        # queue.
        cluster_argv = [] if self.cluster is None else ["-M", self.cluster]

        def _argv(states: str | None) -> list[str]:
            return [
                "squeue",
                *cluster_argv,
                "--noheader",
                "--format=%i",
                f"--user={user}",
                f"--name={job_name}",
                *([] if states is None else [f"--states={states}"]),
            ]

        try:
            proc = subprocess.run(
                _argv(_DEDUP_FILTER),
                capture_output=True,
                text=True,
                cwd=cwd,
                timeout=_DEDUP_TIMEOUT_SEC,
            )
            if proc.returncode != 0:
                # The state list is the one thing squeue can reject: newer names
                # postdate older Slurms. Retry without it, which falls back to squeue's
                # narrower default. Only on an error return; a timeout or missing binary
                # stays a single cost.
                proc = subprocess.run(
                    _argv(None),
                    capture_output=True,
                    text=True,
                    cwd=cwd,
                    timeout=_DEDUP_TIMEOUT_SEC,
                )
        except (OSError, subprocess.SubprocessError) as e:
            return self._retire_dedup_probe(str(e), **fields)
        if proc.returncode != 0:
            return self._retire_dedup_probe(
                proc.stderr.strip() or f"squeue exited {proc.returncode}", **fields
            )
        # `--noheader` keeps the `CLUSTER: name` banner `-M` prints; take the lines that
        # start like an id (`123`, `123_4`, `123_[1-4]`).
        return [
            line.strip()
            for line in proc.stdout.splitlines()
            if line.strip() and line.strip()[0].isdigit()
        ]

    def _configured_dependency(self) -> str | None:
        """The dependency expression already in force for this submission, raw.

        Composed with rather than overwritten, since a site may gate every job behind a
        reservation or staging job. Sources, in sbatch's precedence: the last matching
        option in ``sbatch-args`` (abbreviations included, see
        :func:`_is_dependency_opt`), then :data:`_SBATCH_DEPENDENCY_ENV`. The
        environment is read at submit time. :meth:`_sbatch_args_dependency` reads the
        first source alone, for callers that need what actually holds the job, since a
        command-line option beats the environment.
        """
        found = self._sbatch_args_dependency()
        if found is not None:
            return found
        # A blank export is no gate.
        return os.environ.get(_SBATCH_DEPENDENCY_ENV, "").strip() or None

    def _sbatch_args_dependency(self) -> str | None:
        """The dependency ``sbatch-args`` supplies, or ``None``.

        It outranks the generated ``afterok``, because ``sbatch-args`` come later in
        :meth:`_sbatch_argv` and Slurm takes the last copy. The per-key release reads it
        so as not to clear an expression the site meant. Matches every abbreviation (see
        :func:`_is_dependency_opt`) and takes the last occurrence.
        """
        args = self.sbatch_args
        found = None
        skip = -1
        for index, arg in enumerate(args):
            if index == skip:
                # A value consumed by the separated spelling above.
                continue
            flag, equals, value = arg.partition("=")
            if equals and _is_dependency_opt(flag):
                found = value
            elif arg == "-d" or _is_dependency_opt(arg):
                if index + 1 < len(args):
                    found = args[index + 1]
                    skip = index + 1
            elif arg.startswith("-d") and arg[1] != "-":
                # `-dafterok:7`, the joined short spelling.
                found = arg[2:]
        return found

    def _dedup_dependency(self, *, suite_dir: str) -> str | None:
        """The ``--dependency`` value that serialises this build job.

        ``singleton``, ANDed onto any dependency already in force (from ``sbatch-args``
        or ``SBATCH_DEPENDENCY``). ``None`` when that expression uses ``?``, because
        Slurm rejects mixed separators; the in-job build lock still keeps concurrent
        builders safe, and the user's own gate is left as it was.
        """
        configured = self._configured_dependency()
        if configured is None:
            return _DEDUP_DEPENDENCY
        if _DEPENDENCY_OR_SEPARATOR in configured:
            log_event(
                logger,
                logging.DEBUG,
                "dispatch.build_dedup_unavailable",
                suite_dir=suite_dir,
                error=(
                    f"the dependency already in force ({configured}) uses the "
                    f"{_DEPENDENCY_OR_SEPARATOR!r} (any-of) separator, which "
                    "Slurm will not let a second clause be added to"
                ),
            )
            return None
        if _DEDUP_DEPENDENCY in configured.split(","):
            # Already requested by the user.
            return configured
        return f"{configured},{_DEDUP_DEPENDENCY}"

    def submit_build(
        self, spec: BuildJobSpec, *, dependency: str | None = None
    ) -> JobHandle:
        """Submit one build job, optionally chained behind another.

        ``dependency`` is the verilate job's id for the build half of a split compile.
        It is ANDed onto :meth:`_dedup_dependency` and adds
        ``--kill-on-invalid-dep=yes``, so a failed verilate job reaps the build job.
        """
        job_name = build_job_name(spec, tag=self.job_tag)
        cmd = self._reservation_argv(
            spec.resources,
            job_name=None,
            chdir=spec.suite_dir,
            log_path=spec.log_path,
        )
        cmd += self.sbatch_args
        # The name goes after `sbatch_args`: `--dependency=singleton` serialises on it,
        # and a `--job-name` in `sbatch_args` would win and collapse every suite onto
        # one singleton. `sbatch-args` therefore cannot rename the build job.
        cmd.append(f"--job-name={job_name}")
        # Also after `sbatch_args`, because Slurm takes the last `--dependency`; it
        # carries the user's expression too. `singleton` cannot become unsatisfiable, so
        # only the chained `afterok` adds `--kill-on-invalid-dep`.
        dedup = self._dedup_dependency(suite_dir=spec.suite_dir)
        # The chained `afterok` comes first, in phase order, and is kept even when dedup
        # is refused.
        clauses = [f"afterok:{dependency}"] if dependency is not None else []
        if dedup is not None:
            clauses.append(dedup)
        expression = ",".join(clauses) or None
        if expression is not None:
            cmd.append(f"--dependency={expression}")
        if dependency is not None:
            cmd.append("--kill-on-invalid-dep=yes")
        # Probed before the submit so it cannot see this run's own job.
        inflight = (
            self._queued_build_ids(job_name, cwd=spec.suite_dir)
            if dedup is not None
            else []
        )
        cmd += ["--wrap", shlex.join(build_job_argv(spec))]
        what = "verilate job" if spec.phase == BUILD_PHASE_VERILATE else "build job"
        outcome = self._run_sbatch(cmd, cwd=spec.suite_dir, what=what)
        proc = outcome.proc
        if proc.returncode != 0:
            raise FatalRtlBuddyError(
                f"sbatch failed for {what} (rc={proc.returncode})"
                f"{outcome.retry_note()}: {proc.stderr.strip()}{outcome.advice()}"
            )
        job_id, cluster = self._accepted_on(proc.stdout)
        if not job_id:
            raise FatalRtlBuddyError(f"sbatch returned no job id for {what}")
        if inflight:
            # WARNING so the console shows why this build waits, with ids to inspect.
            # Cancel only a held or abandoned predecessor; cancelling a healthy one
            # discards the build this run will reuse.
            log_event(
                logger,
                logging.WARNING,
                "dispatch.build_job_deduped",
                backend=self.name,
                job_id=job_id,
                suite_dir=spec.suite_dir,
                job_name=job_name,
                job_ids=inflight,
                dependency=expression,
            )
        log_event(
            logger,
            logging.INFO,
            # One event per phase, with identical fields.
            "dispatch.verilate_submitted"
            if spec.phase == BUILD_PHASE_VERILATE
            else "dispatch.build_submitted",
            backend=self.name,
            job_id=job_id,
            # The name `--dependency=singleton` serialises on. Slurm-only: the
            # local-parallel backend omits the field.
            job_name=job_name,
            suite_dir=spec.suite_dir,
            time=spec.resources.time,
            cpus=spec.resources.cpus,
            mem=spec.resources.mem,
            # `cpus` is already scaled by this.
            parallel=spec.parallel,
            cluster=cluster,
        )
        return JobHandle(job_id=job_id, spec=spec, cluster=cluster)

    def _run_sbatch(
        self,
        cmd: list[str],
        *,
        cwd,
        what: str,
        jobs: int = 1,
        run=None,
        abandon=None,
    ):
        """Run ``sbatch``, resubmitting a transient refusal with bounded backoff.

        Returns an :class:`_SbatchOutcome`; the caller reports a final failure. Only
        refusals matching :data:`_TRANSIENT_SUBMIT_ERRORS` are retried, so nothing was
        queued by the attempt being repeated; a submission stopped by its timeout is
        not, whatever sbatch printed. One sbatch reports unanswered
        (:data:`_UNANSWERED_SUBMIT_ERRORS`) is never repeated either: the queue is
        searched for its job instead (:meth:`_await_unanswered`). ``run`` makes one
        attempt and returns a :class:`subprocess.CompletedProcess`, by default running
        ``cmd`` directly. ``abandon`` is polled through each wait as
        :meth:`_guarded_sbatch` polls it.
        """
        if run is None:

            def run():
                return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)

        started = time.monotonic()
        retries = 0
        while True:
            # Wall-clock, to compare with the submit time squeue reports.
            attempted_at = time.time()
            proc = run()
            waited = time.monotonic() - started
            if proc.returncode == 0:
                self._record_accepted(proc.stdout)
                return _SbatchOutcome(proc, retries, waited)
            if proc.returncode != _TIMED_OUT and _is_unanswered(proc.stderr):
                return self._await_unanswered(
                    cmd,
                    proc,
                    cwd=cwd,
                    what=what,
                    jobs=jobs,
                    attempted_at=attempted_at,
                    started=started,
                    retries=retries,
                    abandon=abandon,
                )
            if proc.returncode == _TIMED_OUT or not _is_transient_refusal(proc.stderr):
                return _SbatchOutcome(proc, retries, waited)
            delay = min(
                SUBMIT_RETRY_BACKOFF_MAX_SEC,
                SUBMIT_RETRY_BACKOFF_SEC * 2**retries,
            )
            if waited + delay > SUBMIT_RETRY_DEADLINE_SEC:
                return _SbatchOutcome(proc, retries, waited)
            retries += 1
            log_event(
                logger,
                logging.WARNING,
                "dispatch.submit_deferred",
                backend=self.name,
                what=what,
                jobs=jobs,
                attempt=retries,
                delay_sec=delay,
                waited_sec=round(waited),
                deadline_sec=SUBMIT_RETRY_DEADLINE_SEC,
                error=_last_line(proc.stderr),
            )
            self._wait_to_submit(delay, what=what, abandon=abandon)

    def _wait_to_submit(self, delay: float, *, what: str, abandon) -> None:
        """Sleep ``delay`` seconds before the next attempt or search.

        The hooks hear of the wait first. ``abandon`` is polled through it, and raises
        :class:`SubmissionAbandoned` once it returns true.
        """
        self._notify_before_wait()
        if abandon is None:
            time.sleep(delay)
            return
        until = time.monotonic() + delay
        while (left := until - time.monotonic()) > 0:
            if abandon():
                raise SubmissionAbandoned(f"submission of {what} given up")
            time.sleep(min(_SUBMIT_POLL_S, left))

    def _record_accepted(self, stdout: str) -> None:
        job_id, _cluster = _parsable_submission(stdout)
        if job_id:
            self._accepted_base_ids.add(job_id)

    def _await_unanswered(
        self,
        cmd: list[str],
        proc: subprocess.CompletedProcess,
        *,
        cwd,
        what: str,
        jobs: int,
        attempted_at: float,
        started: float,
        retries: int,
        abandon,
    ) -> _SbatchOutcome:
        """Take over the job of a submission sbatch reports unanswered, or fail.

        The controller may have accepted the job without answering, and may still accept
        a request it has not yet read, so resubmitting could run the job twice: two
        builds writing one build directory, or a duplicated sim array. The queue is
        searched instead (:meth:`_submitted_since`), after the doubling waits a retry
        uses, until the next wait would pass :data:`SUBMIT_ADOPT_DEADLINE_SEC`. A job
        found is answered as sbatch would have answered it. Otherwise the outcome fails,
        and its :meth:`_SbatchOutcome.advice` says the job may still be queued.
        """
        job_name = _last_long_option(cmd, "--job-name")
        chdir = _last_long_option(cmd, "--chdir")
        selection = self._cluster_selection()
        unsearched = ""
        if job_name is None:
            unsearched = "the submission names no job"
        elif selection is not None and _is_multi_cluster(selection):
            unsearched = (
                f"sbatch-args select several clusters ({selection}), and Slurm "
                "picks one at submit, so no one queue holds the job"
            )
        unanswered_at = time.monotonic()
        searches = 0
        failed_searches = 0
        candidates: tuple[str, ...] = ()
        while not unsearched:
            delay = min(
                SUBMIT_RETRY_BACKOFF_MAX_SEC,
                SUBMIT_RETRY_BACKOFF_SEC * 2**searches,
            )
            if time.monotonic() - unanswered_at + delay > SUBMIT_ADOPT_DEADLINE_SEC:
                break
            log_event(
                logger,
                logging.WARNING,
                "dispatch.submit_unanswered",
                backend=self.name,
                what=what,
                jobs=jobs,
                job_name=job_name,
                search=searches + 1,
                delay_sec=delay,
                deadline_sec=SUBMIT_ADOPT_DEADLINE_SEC,
                error=_last_line(proc.stderr),
            )
            self._wait_to_submit(delay, what=what, abandon=abandon)
            searches += 1
            found = self._submitted_since(
                job_name, chdir=chdir, since=attempted_at, cwd=cwd
            )
            if found is None:
                failed_searches += 1
                continue
            if not found:
                continue
            if len(found) > 1:
                candidates = tuple(found)
                break
            job_id = found[0]
            self._accepted_base_ids.add(job_id)
            log_event(
                logger,
                logging.WARNING,
                "dispatch.submit_adopted",
                backend=self.name,
                what=what,
                jobs=jobs,
                job_name=job_name,
                job_id=job_id,
                cluster=self.cluster,
            )
            # Answered as `sbatch --parsable` would have; the cluster is the selected
            # one, which `_accepted_on` falls back to.
            accepted = subprocess.CompletedProcess(cmd, 0, f"{job_id}\n", "")
            return _SbatchOutcome(
                accepted, retries, time.monotonic() - started, searches=searches
            )
        return _SbatchOutcome(
            proc,
            retries,
            time.monotonic() - started,
            unanswered=True,
            job_name=job_name,
            searches=searches,
            failed_searches=failed_searches,
            candidates=candidates,
            unsearched=unsearched,
            clusters=selection,
        )

    def _submitted_since(
        self, job_name: str, *, chdir: str | None, since: float, cwd
    ) -> list[str] | None:
        """Base ids of this user's jobs that an unanswered submission may have made.

        A job qualifies when its name is ``job_name``, it works in ``chdir``, it was
        submitted no earlier than ``since`` (less :data:`_ADOPT_CLOCK_SKEW_SEC`), and
        this backend was not already given it. Finished jobs count, since a short one
        may be over before the search. ``None`` when the queue cannot be read. The
        queue is the selected cluster's; the caller rules out a multi-cluster selection.
        """
        try:
            user = getpass.getuser()
        except Exception:  # noqa: BLE001 - no login name, no search
            return None
        argv = [
            "squeue",
            *([] if self.cluster is None else ["-M", self.cluster]),
            "--noheader",
            # %F is an array's base id, so every task line names the same job.
            "--format=%F|%V|%Z",
            f"--user={user}",
            f"--name={job_name}",
            "--states=all",
        ]
        try:
            result = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                cwd=cwd,
                timeout=_DEDUP_TIMEOUT_SEC,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        found = []
        for line in result.stdout.splitlines():
            job_id, _, rest = line.strip().partition("|")
            submitted, _, workdir = rest.partition("|")
            # `-M` adds a `CLUSTER: name` banner.
            if not job_id[:1].isdigit() or job_id in self._accepted_base_ids:
                continue
            try:
                # squeue prints the submit time in the head's local time.
                submitted_at = datetime.fromisoformat(submitted.strip()).timestamp()
            except ValueError:
                continue
            if submitted_at < math.floor(since) - _ADOPT_CLOCK_SKEW_SEC:
                continue
            if chdir is not None and os.path.normpath(
                workdir.strip()
            ) != os.path.normpath(chdir):
                continue
            if job_id not in found:
                found.append(job_id)
        return found

    def _accepted_on(self, stdout: str) -> tuple[str, str | None]:
        """``(job id, cluster)`` for a submission just made.

        Falls back to the selected cluster when sbatch names none. The selection is
        ``None`` for multi-cluster values, where sbatch's own answer is the only source.
        """
        job_id, cluster = _parsable_submission(stdout)
        return job_id, cluster or self.cluster

    @staticmethod
    def _begin_argv(delay_sec: float) -> list[str]:
        """The retry backoff as ``--begin=now+<n>`` seconds, served by Slurm.

        The job pends with reason ``BeginTime`` and holds no allocation. Delays round to
        whole seconds; one that rounds to 0 emits no flag.
        """
        seconds = int(round(delay_sec)) if delay_sec and delay_sec > 0 else 0
        return [f"--begin=now+{seconds}"] if seconds > 0 else []

    def _sbatch_argv(
        self, spec: RunnableJobSpec, dependency: str | None, delay_sec: float = 0.0
    ) -> list[str]:
        cmd = self._reservation_argv(
            spec.resources,
            job_name=tagged_job_name(f"rb:{spec.display_name()}", self.job_tag),
            chdir=spec.suite_dir,
            log_path=spec.log_path,
        )
        cmd += self._dependency_argv(dependency)
        cmd += self._begin_argv(delay_sec)
        cmd += self.sbatch_args
        cmd += ["--wrap", shlex.join(_runnable_job_argv(spec))]
        return cmd

    def submit(
        self,
        spec: RunnableJobSpec,
        *,
        dependency: str | None = None,
        delay_sec: float = 0.0,
    ) -> JobHandle:
        argv = self._sbatch_argv(spec, dependency, delay_sec)
        kind = (
            "sim job"
            if isinstance(spec, TestJobSpec)
            else "signoff check job"
            if isinstance(spec, SignoffCheckJobSpec)
            else "elab job"
        )
        what = f"{kind} {spec.display_name()}"
        outcome = self._run_sbatch(argv, cwd=spec.suite_dir, what=what)
        proc = outcome.proc
        if proc.returncode != 0:
            raise FatalRtlBuddyError(
                f"sbatch failed for {what} (rc={proc.returncode})"
                f"{outcome.retry_note()}: {proc.stderr.strip()}{outcome.advice()}"
            )
        job_id, cluster = self._accepted_on(proc.stdout)
        if not job_id:
            raise FatalRtlBuddyError(f"sbatch returned no job id for {what}")
        fields = {
            "backend": self.name,
            "job_id": job_id,
            "dependency": dependency,
            "begin_delay_sec": delay_sec or None,
            "time": spec.resources.time,
            "cpus": spec.resources.cpus,
            "mem": spec.resources.mem,
            "cluster": cluster,
        }
        if isinstance(spec, TestJobSpec):
            fields.update(test=spec.test_name, run_id=spec.run_id)
        elif isinstance(spec, SignoffCheckJobSpec):
            fields.update(signoff=spec.run_name, check=spec.check)
        else:
            fields.update(model=spec.model_name, profile=spec.profile_name)
        log_event(logger, logging.INFO, "dispatch.submitted", **fields)
        handle = JobHandle(job_id=job_id, spec=spec, cluster=cluster)
        try:
            self._notify_accepted([handle])
        except BaseException:
            # The caller never learns of this handle, so it cannot cancel it.
            self.cancel_all([handle])
            raise
        return handle

    def submit_coverage(self, spec: CoverageJobSpec) -> JobHandle:
        """Submit the coverage tail as one job, with the ``cfg-dispatch.coverage`` reservation.

        No dependency: the head submits it after collecting the fleet, because the job
        reads the collected per-test results from its spec.
        """
        cmd = self._reservation_argv(
            spec.resources,
            job_name=tagged_job_name(f"rb:{spec.display_name()}", self.job_tag),
            chdir=spec.suite_dir,
            log_path=spec.log_path,
        )
        cmd += self.sbatch_args
        cmd += ["--wrap", shlex.join(coverage_job_argv(spec))]
        outcome = self._run_sbatch(cmd, cwd=spec.suite_dir, what="coverage job")
        proc = outcome.proc
        if proc.returncode != 0:
            raise FatalRtlBuddyError(
                f"sbatch failed for the coverage job (rc={proc.returncode})"
                f"{outcome.retry_note()}: {proc.stderr.strip()}{outcome.advice()}"
            )
        job_id, cluster = self._accepted_on(proc.stdout)
        if not job_id:
            raise FatalRtlBuddyError("sbatch returned no job id for the coverage job")
        log_event(
            logger,
            logging.INFO,
            "dispatch.coverage_submitted",
            backend=self.name,
            job_id=job_id,
            suite_dir=spec.suite_dir,
            time=spec.resources.time,
            cpus=spec.resources.cpus,
            mem=spec.resources.mem,
            cluster=cluster,
        )
        return JobHandle(job_id=job_id, spec=spec, cluster=cluster)

    def submit_pnr_stage(
        self,
        spec: PnrStageJobSpec,
        *,
        dependency: str | None = None,
        abandon=None,
    ) -> JobHandle:
        """Submit one P&R stage job, chained behind the previous stage's job.

        ``sbatch`` runs through ``_GUARDED_SBATCH`` (see :meth:`_guarded_sbatch`), so an
        interrupt, or ``abandon`` returning true, gives the submission up at once, and
        a job sbatch has accepted or accepts later is cancelled. A transient refusal is
        resubmitted as :meth:`_run_sbatch` describes, and ``abandon`` also ends the
        wait before a resubmission.

        The chain's ``afterok`` goes after ``sbatch-args``, because Slurm takes the last
        ``--dependency``: a dependency there or in ``SBATCH_DEPENDENCY`` holds the first
        stage, and every later stage waits on it through the chain. As for every other
        job, ``--kill-on-invalid-dep=yes`` goes before them, so a site can override it,
        and so does ``--ntasks=1``: the job runs one rtl_buddy, whose OpenROAD takes
        every CPU of the task.
        """
        cmd = self._reservation_argv(
            spec.resources,
            job_name=tagged_job_name(f"rb:{spec.display_name()}", self.job_tag),
            chdir=spec.suite_dir,
            log_path=spec.log_path,
        )
        cmd.append("--ntasks=1")
        gate, *reap = self._dependency_argv(dependency) or [None]
        cmd += reap
        cmd += self.sbatch_args
        if gate is not None:
            cmd.append(gate)
        cmd += ["--wrap", shlex.join(pnr_stage_job_argv(spec))]

        def guarded():
            returncode, stdout, stderr = self._guarded_sbatch(
                cmd, spec=spec, abandon=abandon
            )
            return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

        outcome = self._run_sbatch(
            cmd,
            cwd=spec.suite_dir,
            what=spec.display_name(),
            run=guarded,
            abandon=abandon,
        )
        returncode, stdout = outcome.proc.returncode, outcome.proc.stdout
        if returncode != 0:
            detail = outcome.proc.stderr.strip()
            if returncode == _TIMED_OUT:
                detail = f"sbatch did not answer within {SUBMIT_TIMEOUT_S:g}s" + (
                    f"; {detail}" if detail else ""
                )
            raise FatalRtlBuddyError(
                f"sbatch failed for {spec.display_name()} (rc={returncode})"
                f"{outcome.retry_note()}: {detail}{outcome.advice()}"
            )
        job_id, cluster = self._accepted_on(stdout)
        if not job_id:
            raise FatalRtlBuddyError(
                f"sbatch returned no job id for {spec.display_name()}"
            )
        log_event(
            logger,
            logging.INFO,
            "dispatch.pnr_stage_submitted",
            backend=self.name,
            job_id=job_id,
            pnr=spec.run_name,
            stage=spec.stage,
            dependency=dependency,
            time=spec.resources.time,
            cpus=spec.resources.cpus,
            mem=spec.resources.mem,
            cluster=cluster,
        )
        return JobHandle(job_id=job_id, spec=spec, cluster=cluster)

    def _guarded_sbatch(
        self, cmd: list[str], *, spec: PnrStageJobSpec, abandon
    ) -> tuple[int, str, str]:
        """Run ``cmd`` (an sbatch argv) through ``_GUARDED_SBATCH`` and return its exit code, stdout and stderr.

        The answer goes to ``spec.submission_path``, or a temporary directory. sbatch
        runs under ``timeout``, so the script files an answer, empty when sbatch is
        stopped, within :data:`SUBMIT_TIMEOUT_S` plus ``_SUBMIT_KILL_S``. While
        sbatch runs, ``abandon`` is polled; once it returns true, or an exception
        reaches this call, the submission is marked given up: a job sbatch already
        accepted is cancelled here and one it accepts later by the script, and
        :class:`SubmissionAbandoned` (or the exception) is raised. The mark needs no
        process handle, so an exception that lands while the script starts still
        reaches the job.
        """
        scratch = None
        if spec.submission_path is None:
            scratch = tempfile.mkdtemp(prefix="rb-sbatch-")
            answer = Path(scratch, "sbatch")
        else:
            answer = Path(spec.submission_path)
        marker = Path(f"{answer}.cancel")
        error = Path(f"{answer}.err")
        for stale in (answer, marker, error, Path(f"{answer}.tmp")):
            stale.unlink(missing_ok=True)
        guard = [
            "/bin/sh",
            "-c",
            _GUARDED_SBATCH,
            "rb-sbatch",
            str(answer),
            str(marker),
            self.cluster or "",
            "timeout",
            "-k",
            f"{_SUBMIT_KILL_S:g}",
            f"{SUBMIT_TIMEOUT_S:g}",
            *cmd,
        ]
        try:
            proc = subprocess.Popen(
                guard,
                cwd=spec.suite_dir,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            while True:
                try:
                    returncode = proc.wait(timeout=_SUBMIT_POLL_S)
                    break
                except subprocess.TimeoutExpired:
                    if abandon is not None and abandon():
                        raise SubmissionAbandoned(
                            f"submission of {spec.display_name()} given up"
                        ) from None
        except BaseException:
            self._abandon_submission(spec, answer, marker)
            raise
        stdout = answer.read_text(errors="replace") if answer.exists() else ""
        stderr = error.read_text(errors="replace") if error.exists() else ""
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
        elif not stderr.strip():
            error.unlink(missing_ok=True)
        return returncode, stdout, stderr

    def _abandon_submission(
        self, spec: PnrStageJobSpec, answer: Path, marker: Path
    ) -> None:
        """Mark a submission given up and cancel the job sbatch already accepted, if any; `_GUARDED_SBATCH` cancels one it accepts later."""
        with signals_blocked():
            try:
                marker.touch()
                job_id, cluster = (
                    self._accepted_on(answer.read_text(errors="replace"))
                    if answer.exists()
                    else ("", None)
                )
                cancelled = bool(job_id) and self.cancel_all(
                    [JobHandle(job_id=job_id, spec=spec, cluster=cluster)],
                    timeout_s=CANCEL_TIMEOUT_S,
                )
                log_event(
                    logger,
                    logging.WARNING,
                    "dispatch.pnr_stage_submission_abandoned",
                    backend=self.name,
                    pnr=spec.run_name,
                    stage=spec.stage,
                    job_id=job_id or None,
                    cluster=cluster,
                    cancelled=cancelled,
                    answer=str(answer),
                )
            except OSError as e:
                log_event(
                    logger,
                    logging.WARNING,
                    "dispatch.pnr_stage_submission_abandoned",
                    backend=self.name,
                    pnr=spec.run_name,
                    stage=spec.stage,
                    answer=str(answer),
                    error=str(e),
                )

    def _cluster_selection(self) -> str | None:
        """Cluster selection as written, or ``None`` for the local cluster.

        ``sbatch-args`` first, then ``$SBATCH_CLUSTERS`` (blank selects nothing),
        matching sbatch's precedence. Read at probe time, not at construction.
        Multi-cluster values (``a,b``, ``all``) are returned verbatim.
        """
        selected = _selected_cluster(self.sbatch_args)
        if selected is not None:
            return selected
        return (os.environ.get(_CLUSTER_ENV) or "").strip() or None

    @property
    def cluster(self) -> str | None:
        """The one cluster this backend addresses, or ``None``.

        ``None`` for no selection (local cluster), a list, or ``all``: Slurm picks the
        cluster at submit, so no query can be qualified with ``-M``. See
        :meth:`_cluster_selection` for the raw value.
        """
        selection = self._cluster_selection()
        if selection is None or _is_multi_cluster(selection):
            return None
        return selection

    def _max_elements_per_array(self, *, cwd: str | None) -> int | None:
        """Elements one array may hold, resolved once per cluster selection.

        ``MaxArraySize`` bounds the task index exclusively and manifests are 1-based, so
        the largest array is ``MaxArraySize - 1`` elements.
        ``cfg-dispatch.max-array-size`` wins where set; otherwise ``scontrol show
        config`` is read. ``None`` means unknown and the group is submitted whole.
        """
        selection = self._cluster_selection()
        if selection not in self._elements_per_array_by_cluster:
            self._elements_per_array_by_cluster[selection] = self._probe_max_elements(
                cwd=cwd
            )
        return self._elements_per_array_by_cluster[selection].elements

    def _probe_max_elements(self, *, cwd: str | None) -> "_ArrayLimit":
        """Effective elements-per-array, layering config over the probe.

        ``cfg-dispatch.max-array-size`` overrides the probed ``MaxArraySize`` and
        ``cfg-dispatch.max-array-tasks`` overrides the probed ``max_array_tasks``,
        independently; the slice is the smaller result. The probe is skipped when both
        are pinned or the selection names several clusters. Returns an
        :class:`_ArrayLimit` recording which ceiling governed.
        """
        selection = self._cluster_selection()
        ambiguous = selection is not None and _is_multi_cluster(selection)
        probed_size = probed_tasks = None
        reason = None
        if self.max_array_size is None or self.max_array_tasks is None:
            if ambiguous:
                # Slurm picks the cluster at submit and `-M all` returns several config
                # blocks, so the limit is unknown unless pinned.
                reason = (
                    f"the cluster selection ({selection}) names several "
                    "clusters; which one runs the array is decided at "
                    "submit, so no single MaxArraySize applies"
                )
            else:
                probed_size, probed_tasks, reason = self._scontrol_ceilings(
                    cwd=cwd, selection=selection
                )

        size = self.max_array_size if self.max_array_size is not None else probed_size
        tasks = (
            self.max_array_tasks if self.max_array_tasks is not None else probed_tasks
        )
        # A cap below 1 cannot be submitted under; drop it (only a probed value can be
        # one).
        if tasks is not None and tasks < 1:
            tasks = None
        if size is None and tasks is None:
            self._log_unknown(reason or "no array ceiling available")
            return _ArrayLimit(None)

        # MaxArraySize bounds the index exclusively, max_array_tasks counts tasks. The
        # smaller known value applies, and either alone is a ceiling.
        limit = source = governed_by = None
        if size is not None:
            limit = size - 1
            source = "config" if self.max_array_size is not None else "scontrol"
            governed_by = _FIELD_MAX_ARRAY_SIZE
        if tasks is not None and (limit is None or tasks < limit):
            limit = tasks
            source = "config" if self.max_array_tasks is not None else "scontrol"
            governed_by = _FIELD_MAX_ARRAY_TASKS
        log_event(
            logger,
            logging.DEBUG,
            "dispatch.max_array_size",
            backend=self.name,
            max_array_size=size,
            # Absent only when no task cap is known, since `log_event` drops `None`
            # fields.
            max_array_tasks=tasks,
            max_elements=limit,
            source=source,
            # The ceiling that produced `max_elements`.
            governed_by=governed_by,
            cluster=selection,
        )
        return _ArrayLimit(limit, source, governed_by)

    def _scontrol_ceilings(
        self, *, cwd: str | None, selection: str | None
    ) -> tuple[int | None, int | None, str | None]:
        """``(MaxArraySize, max_array_tasks, why not)`` from one scontrol call.

        Never raises: a limit that cannot be read only disables chunking.
        """
        cluster_argv = [] if selection is None else ["-M", selection]
        try:
            proc = subprocess.run(
                ["scontrol", *cluster_argv, "show", "config"],
                capture_output=True,
                text=True,
                cwd=cwd,
                timeout=_SCONTROL_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError) as e:
            return None, None, str(e)[:200]
        if proc.returncode != 0:
            return (
                None,
                None,
                (
                    proc.stderr.strip()
                    or f"`scontrol show config` failed (rc={proc.returncode})"
                )[:200],
            )
        match = _MAX_ARRAY_SIZE_RE.search(proc.stdout)
        value = int(match.group(1)) if match is not None else 0
        tasks = _max_array_tasks(proc.stdout)
        if value < 2:
            # MaxArraySize < 2 means arrays are disabled; treat as unknown and let
            # sbatch refuse.
            return (
                None,
                tasks,
                (
                    proc.stderr.strip()
                    or "no usable MaxArraySize in `scontrol show config` (rc=0)"
                )[:200],
            )
        return value, tasks, None

    def _log_unknown(self, reason: str) -> None:
        log_event(
            logger,
            logging.INFO,
            "dispatch.max_array_size_unknown",
            backend=self.name,
            error=reason,
            # As written: a multi-cluster selection resolves to None, and naming it
            # is the diagnosis.
            cluster=self._cluster_selection(),
            # How to restore chunking when the cluster cannot be asked.
            hint=(
                "set cfg-dispatch.max-array-size (and max-array-tasks, where "
                "the cluster caps tasks per array) to split oversized groups"
            ),
        )

    def _array_limit_hint(self, stderr: str) -> str:
        """Recovery advice appended to a failed array submit, or ``""``.

        Added only when stderr mentions "job array" (case-insensitive), so unrelated
        rejections such as an invalid account get no hint. With the limit unknown, the
        hint names both ``cfg-dispatch`` fields. With it known, the cluster is enforcing
        something it did not report, and the hint names the governing field and where
        the limit came from.
        """
        if "job array" not in stderr.lower():
            return ""
        resolved = self._elements_per_array_by_cluster.get(
            self._cluster_selection(), _ArrayLimit(None)
        )
        if resolved.elements is None:
            # Names both ceilings: either can be binding, and fixing one alone would
            # recur.
            return (
                "; the cluster's array limits could not be read, so this group "
                "was submitted as one array — set cfg-dispatch.max-array-size "
                "(the cluster's MaxArraySize) and cfg-dispatch.max-array-tasks "
                "(its SchedulerParameters=max_array_tasks, where it caps tasks "
                "per array below that) to let rb split a group larger than "
                "either limit; each is layered on its own and either one alone "
                "is enough to split"
            )
        # Names the ceiling that produced the slice.
        return (
            f"; rb sliced this group at {resolved.elements} element(s) per "
            f"array, the {resolved.governed_by} limit it read from "
            f"{resolved.source}, and the cluster refused it anyway — lower "
            f"{resolved.governed_by} to pin a smaller one"
        )

    def submit_array(
        self,
        specs: list[RunnableJobSpec],
        *,
        array_dir: Path,
        max_parallel: int | None = None,
        dependency: str | None = None,
    ) -> list[JobHandle]:
        """Submit one resource group, split across arrays if it exceeds the limit.

        Each array has its own manifest. Handles are returned concatenated in spec
        order. Slices already submitted are cancelled if a later one fails.
        """
        if len(specs) <= 1:
            return [self.submit(spec, dependency=dependency) for spec in specs]

        array_dir = Path(array_dir)
        limit = self._max_elements_per_array(cwd=specs[0].suite_dir)
        if limit is None or len(specs) <= limit:
            slices = [specs]
        else:
            slices = [specs[i : i + limit] for i in range(0, len(specs), limit)]

        handles: list[JobHandle] = []
        for index, slice_specs in enumerate(slices, start=1):
            # One subdirectory per slice when chunked; a single array keeps the unsliced
            # layout.
            slice_dir = array_dir if len(slices) == 1 else array_dir / f"slice-{index}"
            try:
                accepted = self._submit_one_array(
                    slice_specs,
                    array_dir=slice_dir,
                    max_parallel=max_parallel,
                    dependency=dependency,
                    slice_index=index,
                    slice_count=len(slices),
                )
                # Owned for cancellation before the hook's I/O can be interrupted.
                handles += accepted
                self._notify_accepted(accepted)
            except BaseException:
                # The caller only learns of returned handles, so cancelling earlier
                # slices is this method's job.
                if handles:
                    self.cancel_all(handles)
                raise
        return handles

    def _submit_one_array(
        self,
        specs: list[RunnableJobSpec],
        *,
        array_dir: Path,
        max_parallel: int | None,
        dependency: str | None,
        slice_index: int,
        slice_count: int,
    ) -> list[JobHandle]:
        array_dir.mkdir(parents=True, exist_ok=True)
        manifest = array_dir / "manifest.txt"
        manifest.write_text(
            "".join(shlex.join(_runnable_job_argv(spec)) + "\n" for spec in specs)
        )
        script = array_dir / "array.sh"
        script.write_text(_ARRAY_SCRIPT)
        script.chmod(0o755)
        # `%a` is the 1-based manifest line, so element logs are deterministic.
        for i, spec in enumerate(specs, start=1):
            spec.log_path = array_dir / f"slurm-{i}.log"

        array_range = f"1-{len(specs)}"
        # The throttle applies per array, so a chunked group's peak concurrency is
        # slices x max_parallel.
        if max_parallel is not None and max_parallel < len(specs):
            array_range += f"%{max_parallel}"
        # The `/k` suffix names the slice in squeue.
        first_name = (
            specs[0].test_name
            if isinstance(specs[0], TestJobSpec)
            else specs[0].display_name()
        )
        job_name = f"rb:{first_name}+{len(specs) - 1}"
        if slice_count > 1:
            job_name += f"/{slice_index}"
        job_name = tagged_job_name(job_name, self.job_tag)
        resources = specs[0].resources
        cmd = [
            "sbatch",
            "--parsable",
            f"--array={array_range}",
            f"--job-name={job_name}",
            f"--chdir={specs[0].suite_dir}",
            f"--time={resources.time}",
            f"--cpus-per-task={resources.cpus}",
        ]
        if resources.mem is not None:
            cmd.append(f"--mem={resources.mem}")
        cmd.append(f"--output={array_dir}/slurm-%a.log")
        cmd += self._dependency_argv(dependency)
        cmd += self.sbatch_args
        cmd += [str(script), str(manifest)]

        where = f" (slice {slice_index}/{slice_count})" if slice_count > 1 else ""
        outcome = self._run_sbatch(
            cmd,
            cwd=specs[0].suite_dir,
            what=(
                f"{'sim' if isinstance(specs[0], TestJobSpec) else 'elab'} array "
                f"{job_name}{where}"
            ),
            jobs=len(specs),
        )
        proc = outcome.proc
        if proc.returncode != 0:
            raise FatalRtlBuddyError(
                f"sbatch array submit failed{where} ({len(specs)} jobs, "
                f"rc={proc.returncode}){outcome.retry_note()}: {proc.stderr.strip()}"
                f"{outcome.advice()}{self._array_limit_hint(proc.stderr)}"
            )
        base_id, cluster = self._accepted_on(proc.stdout)
        if not base_id:
            raise FatalRtlBuddyError(
                f"sbatch returned no job id for array submit{where}"
            )
        log_event(
            logger,
            logging.INFO,
            "dispatch.array_submitted",
            backend=self.name,
            job_id=base_id,
            jobs=len(specs),
            array=array_range,
            time=resources.time,
            cpus=resources.cpus,
            mem=resources.mem,
            # 1/1 for a group that fits in one array.
            slice=slice_index,
            slices=slice_count,
            cluster=cluster,
        )
        return [
            JobHandle(job_id=f"{base_id}_{i}", spec=spec, cluster=cluster)
            for i, spec in enumerate(specs, start=1)
        ]

    @staticmethod
    def _base_ids(handles: Sequence[JobHandle | None]) -> list[str]:
        """Unique base job ids, one per array.

        Skips ``None`` handles so ``cancel_all`` is not disarmed by an absent build
        handle.
        """
        seen: dict[str, None] = {}
        for h in handles:
            if h is None:
                continue
            seen.setdefault(h.job_id.split("_")[0], None)
        return list(seen)

    @staticmethod
    def _base_ids_by_cluster(
        handles: Sequence[JobHandle | None],
    ) -> dict[str | None, list[str]]:
        """Unique base ids grouped by the cluster that accepted them.

        One group can span clusters under ``--clusters=a,b``, so cancellation is one
        command per cluster.
        """
        grouped: dict[str | None, dict[str, None]] = {}
        for h in handles:
            if h is None:
                continue
            base = h.job_id.split("_")[0]
            grouped.setdefault(getattr(h, "cluster", None), {}).setdefault(base, None)
        return {cluster: list(ids) for cluster, ids in grouped.items()}

    def _scancel(
        self, ids_by_cluster: dict[str | None, list[str]], *, cwd, timeout_s=None
    ) -> list[tuple[str | None, list[str], subprocess.CompletedProcess, bool]]:
        """One ``scancel`` per cluster; returns ``(cluster, ids, result, timed out)``
        for the caller to report.

        Ids accepted on another cluster need the matching ``-M``. ``timeout_s`` bounds
        each ``scancel``; one that times out or cannot be run has a non-zero
        ``returncode`` and the reason in ``stderr``.
        """
        results = []
        for cluster, ids in ids_by_cluster.items():
            argv = ["scancel", *(["-M", cluster] if cluster else []), *ids]
            timed_out = False
            try:
                proc = subprocess.run(
                    argv, capture_output=True, text=True, cwd=cwd, timeout=timeout_s
                )
            except subprocess.TimeoutExpired:
                timed_out = True
                proc = subprocess.CompletedProcess(
                    argv, -1, "", f"scancel did not answer within {timeout_s:g}s"
                )
            except OSError as e:
                proc = subprocess.CompletedProcess(argv, -1, "", str(e))
            results.append((cluster, ids, proc, timed_out))
        return results

    def _reap_never_satisfied(
        self, lines, *, cwd, cluster=None, timeout_s=None
    ) -> list[dict]:
        """Split queued jobs into those still coming and those already dead.

        Jobs pending with reason ``DependencyNeverSatisfied`` are cancelled. This is the
        fallback for sites that disabled ``--kill-on-invalid-dep`` or Slurms that ignore
        it (see :meth:`_dependency_argv`). Returns the surviving squeue records (see
        :func:`_parse_squeue_line`), not ids, because the progress line needs their
        state and elapsed time.

        ``timeout_s`` bounds the ``scancel``, :data:`CANCEL_TIMEOUT_S` when ``None``.
        Jobs whose ``scancel`` timed out stay among the survivors, so a later poll
        cancels them again.
        """
        remaining, doomed = [], []
        for line in lines:
            record = _parse_squeue_line(line)
            if record is None:
                continue
            # Substring match on the reason column alone, so a job named after the
            # reason is not reaped.
            if _NEVER_SATISFIED in record["reason"]:
                doomed.append(record)
            else:
                remaining.append(record)
        if doomed:
            log_event(
                logger,
                logging.WARNING,
                "dispatch.dependency_never_satisfied",
                backend=self.name,
                jobs=[r["id"] for r in doomed],
                cluster=cluster,
            )
            # Cancel by base id, on the cluster the ids came from.
            base_ids = list(dict.fromkeys(r["id"].split("_")[0] for r in doomed))
            for cluster, ids, proc, timed_out in self._scancel(
                {cluster: base_ids},
                cwd=cwd,
                timeout_s=CANCEL_TIMEOUT_S if timeout_s is None else timeout_s,
            ):
                if proc.returncode == 0:
                    continue
                if timed_out:
                    remaining.extend(doomed)
                # Jobs whose cancel was refused are out of `remaining`, so they stay
                # queued after the run.
                log_event(
                    logger,
                    logging.WARNING,
                    "dispatch.cancel_failed",
                    backend=self.name,
                    jobs=ids,
                    cluster=cluster,
                    returncode=proc.returncode,
                    error=proc.stderr.strip()[:200],
                )
        return remaining

    def _outstanding(self, records, handles, *, cluster=None):
        """Queue records to ``({outstanding key: state}, longest running)``.

        Each record is expanded to the handle ids it covers (``9_[1-3]`` is three jobs);
        a record matching no handle counts as itself. Keys come from
        :func:`telemetry_key` and match only handles of ``cluster``, so ``records`` must
        come from a squeue that named ``cluster``.
        """
        keys = {
            h.job_id: telemetry_key(h)
            for h in handles
            if h is not None and getattr(h, "cluster", None) == cluster
        }
        handle_ids = list(keys)
        outstanding: dict[str, str] = {}
        longest = None
        for record in records:
            if record["state"] in _TERMINAL_RETAINED_STATES:
                # A retained result, not a job to wait for; a fallback poll can still
                # return one.
                continue
            running = record["state"] == _SQUEUE_RUNNING_STATE
            expanded = [
                keys[job_id]
                for job_id in _expand_squeue_id(record["id"], handle_ids)
                if job_id in keys
            ] or [f"{cluster}:{record['id']}" if cluster else record["id"]]
            for key in expanded:
                outstanding[key] = "running" if running else "pending"
            if running:
                # %M is the same [DD-]HH:MM:SS shape sacct's TotalCPU uses.
                elapsed = _parse_cpu_time_to_seconds(record["time"])
                if elapsed is not None and (longest is None or elapsed > longest[1]):
                    longest = (record["name"] or record["id"], elapsed)
        return outstanding, longest

    def _wait_argv(self, base_ids, *, cluster, states, user=None) -> list[str]:
        """One drain poll's argv. ``states`` of ``None`` omits the filter; ``user`` limits it to that user's jobs."""
        return [
            "squeue",
            "--noheader",
            f"--format={_SQUEUE_FORMAT}",
            *([] if states is None else [f"--states={states}"]),
            *(["-M", cluster] if cluster else []),
            *([] if user is None else [f"--user={user}"]),
            "--jobs",
            ",".join(base_ids),
        ]

    def _poll_queue(
        self, base_ids, *, cluster, cwd, timeout_s=None, user=None
    ) -> tuple[list[str], str]:
        """One cluster's live jobs: ``(squeue lines, status)``.

        ``status`` is ``"ok"`` (squeue answered; an empty list means drained),
        ``"drained"`` (squeue holds none of the ids: ``Invalid job id specified``) or
        ``"unknown"`` (the poll failed). ``"unknown"`` must never be read as a drain. A
        rejected state name is recovered from, see :func:`_rejected_states`.

        ``timeout_s`` bounds each ``squeue`` call. ``None`` waits as long as the
        controller takes; a timeout returns ``"unknown"``, as does an ``squeue`` that
        could not be started. ``user`` limits the poll to that user's jobs. Why the
        last ``"unknown"`` poll failed is kept in ``last_poll_error``.
        """
        # Each rejection drops one name, so the loop is bounded by the list length.
        for _ in range(len(_LIVE_STATES) + 1):
            states = self._wait_states_for(cluster)
            try:
                proc = subprocess.run(
                    self._wait_argv(
                        base_ids, cluster=cluster, states=states, user=user
                    ),
                    capture_output=True,
                    text=True,
                    cwd=cwd,
                    timeout=timeout_s,
                )
            except subprocess.TimeoutExpired:
                # Wedged controller: report no answer, never a drain.
                self.last_poll_error = f"squeue did not answer within {timeout_s:g}s"
                log_event(
                    logger,
                    logging.DEBUG,
                    "dispatch.wait_poll_timeout",
                    backend=self.name,
                    cluster=cluster,
                    jobs=len(base_ids),
                    timeout_sec=timeout_s,
                )
                return [], "unknown"
            except OSError as e:
                # The child never started (fork's EAGAIN on a host out of processes,
                # ENOMEM, a vanished binary): no answer, never a drain.
                return self._poll_failed(
                    base_ids, cluster=cluster, error=f"squeue could not be started: {e}"
                )
            if proc.returncode == 0:
                return proc.stdout.splitlines(), "ok"
            if states is None:
                break
            rejected = _rejected_states(proc.stderr)
            if rejected is None:
                break
            self._narrow_wait_states(rejected, cluster=cluster)
        if _GONE_FROM_QUEUE in (proc.stderr or "").lower():
            return [], "drained"
        # Other failures are usually transient, so keep polling and conclude nothing
        # about the jobs.
        return self._poll_failed(
            base_ids,
            cluster=cluster,
            error=(proc.stderr or "").strip() or f"squeue exited {proc.returncode}",
        )

    def _poll_failed(self, base_ids, *, cluster, error: str) -> tuple[list[str], str]:
        """Record a poll that got no answer and return ``([], "unknown")``.

        The first failure per cluster warns; later ones log at DEBUG.
        """
        level = logging.DEBUG if cluster in self._wait_poll_failed else logging.WARNING
        self._wait_poll_failed.add(cluster)
        self.last_poll_error = error[:200]
        log_event(
            logger,
            level,
            "dispatch.wait_poll_failed",
            backend=self.name,
            cluster=cluster,
            jobs=len(base_ids),
            error=self.last_poll_error,
        )
        return [], "unknown"

    def _wait_states_for(self, cluster) -> str | None:
        """The state filter for ``cluster``: the full set until it rejects a name.

        ``None`` means no ``--states`` at all (see :meth:`_narrow_wait_states`).
        """
        return self._wait_states_by_cluster.get(cluster, _DRAIN_FILTER)

    def _narrow_wait_states(self, rejected: tuple, *, cluster) -> None:
        """Drop the state names this cluster rejected, for the rest of the run.

        When squeue named none, the filter is dropped instead, leaving squeue's narrower
        default; that logs a WARNING. Recorded per cluster because a rejection describes
        one Slurm.
        """
        current = self._wait_states_for(cluster)
        kept = [
            state
            for state in ([] if current is None else current.split(","))
            if state not in rejected
        ]
        if rejected and kept:
            self._wait_states_by_cluster[cluster] = ",".join(kept)
            log_event(
                logger,
                logging.DEBUG,
                "dispatch.wait_states_narrowed",
                backend=self.name,
                cluster=cluster,
                dropped=",".join(rejected),
                states=self._wait_states_by_cluster[cluster],
            )
            return
        self._wait_states_by_cluster[cluster] = None
        log_event(
            logger,
            logging.WARNING,
            "dispatch.wait_states_unfiltered",
            backend=self.name,
            cluster=cluster,
            dropped=",".join(rejected) or None,
        )

    def _assumed_outstanding(self, handles, *, cluster) -> dict:
        """Every handle of ``cluster`` as still outstanding.

        A failed poll must not read as a drain, and this keeps ``max-wait`` armed.
        """
        return {
            telemetry_key(h): "pending"
            for h in handles
            if h is not None and getattr(h, "cluster", None) == cluster
        }

    def wait_all(self, handles: list[JobHandle], *, extra_wait: float = 0.0) -> None:
        if not handles:
            return
        cwd = self._cwd_of(handles)
        # One poll per cluster: an unqualified squeue would report a remote slice as
        # absent, which reads as drained.
        by_cluster = self._base_ids_by_cluster(handles)
        progress = DispatchProgress(
            handles,
            backend=self.name,
            interval=self.progress_interval,
            # A job held on `--begin` stays PENDING for the whole backoff, so the
            # deadline allows for it.
            max_wait=(
                None if self.max_wait is None else self.max_wait + max(0.0, extra_wait)
            ),
            clock=time.monotonic,
        )
        while True:
            states: dict[str, str] = {}
            longest = None
            for cluster, base_ids in by_cluster.items():
                # Three answers: still queued, aged out, or poll failed. Only aged-out
                # is a drain.
                lines, status = self._poll_queue(base_ids, cluster=cluster, cwd=cwd)
                if status == "drained":
                    continue
                if status == "unknown":
                    states.update(self._assumed_outstanding(handles, cluster=cluster))
                    continue
                records = self._reap_never_satisfied(lines, cwd=cwd, cluster=cluster)
                cluster_states, cluster_longest = self._outstanding(
                    records, handles, cluster=cluster
                )
                states.update(cluster_states)
                if cluster_longest is not None and (
                    longest is None or cluster_longest[1] > longest[1]
                ):
                    longest = cluster_longest
            if not states:
                progress.finish()
                log_event(
                    logger,
                    logging.INFO,
                    "dispatch.drained",
                    backend=self.name,
                    jobs=len(handles),
                )
                return
            progress.observe(states.keys(), states=states, longest=longest)
            time.sleep(self.poll_interval)

    def live_job_ids(
        self, handles: Sequence[JobHandle | None], *, timeout_s=None
    ) -> set[str]:
        """The subset of these ids ``squeue`` still holds.

        Handles are rebuilt from an interrupted run's manifest and queried per cluster.
        A failed poll reports its ids live, never gone: reading "unknown" as gone would
        submit a second fleet beside a running one or skip a requested ``scancel``.
        ``timeout_s`` bounds each query for a caller on a deadline; a timeout counts as
        unknown.
        """
        live: set[str] = set()
        cwd = self._cwd_of(handles)
        for cluster, base_ids in self._base_ids_by_cluster(handles).items():
            if not base_ids:
                continue
            # Expands a squeue row naming a whole array back into the manifest's
            # elements.
            ids_here = [
                h.job_id
                for h in handles
                if h is not None and getattr(h, "cluster", None) == cluster
            ]
            lines, status = self._poll_queue(
                base_ids, cluster=cluster, cwd=cwd, timeout_s=timeout_s
            )
            if status == "unknown":
                live.update(ids_here)
                continue
            for line in lines:
                record = _parse_squeue_line(line)
                if record is None:
                    continue
                live.update(_expand_squeue_id(record["id"], ids_here))
        return live

    def queue_states(
        self,
        handles: Sequence[JobHandle | None],
        *,
        timeout_s: float | None = None,
        mine: bool = False,
    ) -> dict[str, str] | None:
        """One poll of these jobs, as ``wait_all`` makes it: ``{telemetry key: "pending"
        or "running"}`` for each job still queued, or ``None`` when a cluster's poll
        failed (``last_poll_error`` says why). Jobs pending on a dependency that can
        never be met are cancelled. ``timeout_s`` bounds each ``squeue``; ``mine``
        counts only this user's jobs, for ids read back from files.
        """
        if not any(h is not None for h in handles):
            return {}
        cwd = self._cwd_of(handles)
        user = str(os.getuid()) if mine and hasattr(os, "getuid") else None
        states: dict[str, str] = {}
        for cluster, base_ids in self._base_ids_by_cluster(handles).items():
            lines, status = self._poll_queue(
                base_ids, cluster=cluster, cwd=cwd, timeout_s=timeout_s, user=user
            )
            if status == "drained":
                continue
            if status == "unknown":
                return None
            records = self._reap_never_satisfied(
                lines, cwd=cwd, cluster=cluster, timeout_s=timeout_s
            )
            cluster_states, _ = self._outstanding(records, handles, cluster=cluster)
            states.update(cluster_states)
        return states

    def cancel_all(
        self, handles: Sequence[JobHandle | None], *, timeout_s: float | None = None
    ) -> bool:
        """``scancel`` these jobs; return whether every ``scancel`` exited 0.

        ``scancel`` exits 0 for a job that has already ended, so ``False`` means the
        controller refused or could not be reached. ``timeout_s`` bounds each
        ``scancel``; one that times out counts as refused.
        """
        if not handles:
            return True
        # Base ids: cancelling an array id cancels every element. One command per
        # cluster, since an id means something only on the cluster that issued it.
        by_cluster = self._base_ids_by_cluster(handles)
        results = self._scancel(
            by_cluster, cwd=self._cwd_of(handles), timeout_s=timeout_s
        )
        refused = {
            cluster
            for cluster, _ids, proc, _timed_out in results
            if proc.returncode != 0
        }
        for cluster, ids, proc, _timed_out in results:
            if cluster in refused:
                log_event(
                    logger,
                    logging.WARNING,
                    "dispatch.cancel_failed",
                    backend=self.name,
                    jobs=ids,
                    cluster=cluster,
                    returncode=proc.returncode,
                    error=(proc.stderr or "").strip()[:200],
                )
        taken = [
            h
            for h in handles
            if h is not None and getattr(h, "cluster", None) not in refused
        ]
        if taken:
            log_event(
                logger,
                logging.WARNING,
                "dispatch.cancelled",
                backend=self.name,
                jobs=len(taken),
                # Absent on a single-cluster site.
                clusters=sorted(c for c in by_cluster if c and c not in refused)
                or None,
                # Leaves the ids on the console; they are the only route to
                # squeue/sacct afterwards.
                job_ids=group_job_ids(h.job_id for h in taken),
            )
        return not refused

    def build_outcome(self, handle: JobHandle) -> str | None:
        """The build job's scheduler state, or ``None`` without accounting.

        The state is verbatim (``COMPLETED``, ``TIMEOUT``, ``CANCELLED``...). The head
        prefers the sacct row it already fetched and calls this only when that row is
        missing.
        """
        return (self.collect_telemetry([handle]).get(telemetry_key(handle)) or {}).get(
            "state"
        )

    def collect_telemetry(self, handles: list[JobHandle]) -> dict[str, dict]:
        """Reserved-vs-used per job from ``sacct``, keyed by :func:`telemetry_key`.

        The key is the bare job id for a local or single-cluster run and
        ``<cluster>:<job id>`` otherwise. One sacct runs per cluster, because
        ``_SACCT_FORMAT`` has no cluster column and rows from a combined query could not
        be told apart. Queries omit ``-X``, since ``MaxRSS`` and ``TotalCPU`` appear
        only on step rows.

        Per job: ``state``, ``elapsed_s``, ``timelimit_s`` (converted from minutes),
        ``alloc_cpus``, ``req_cpus``, ``req_mem_bytes``, ``total_cpu_s``,
        ``max_rss_bytes``. ``alloc_cpus`` is what ``squeue`` shows; ``req_cpus`` is what
        a ``resources.cpus`` edit moves, and right-sizing uses it. Missing accounting
        returns ``{}``.
        """
        if not handles:
            return {}
        telemetry: dict[str, dict] = {}
        for cluster, base_ids in self._base_ids_by_cluster(handles).items():
            # One cluster's failure must not discard the others' rows.
            telemetry.update(
                self._telemetry_on(handles, cluster=cluster, base_ids=base_ids)
            )
        return telemetry

    def _telemetry_on(
        self,
        handles: Sequence[JobHandle | None],
        *,
        cluster: str | None,
        base_ids: list[str],
    ) -> dict[str, dict]:
        """One cluster's ``sacct`` rows, keyed by :func:`telemetry_key`."""
        # Only this cluster's handles match, so a shared job number cannot cross over.
        wanted = {
            h.job_id: telemetry_key(h)
            for h in handles
            if h is not None and getattr(h, "cluster", None) == cluster
        }
        # Telemetry is additive: sacct may be absent or hang, and neither may fail a run
        # whose jobs completed.
        try:
            proc = subprocess.run(
                [
                    "sacct",
                    "--parsable2",
                    "--noheader",
                    f"--format={_SACCT_FORMAT}",
                    # Job ids repeat across clusters, so qualify the query.
                    *(["-M", cluster] if cluster else []),
                    "--jobs",
                    ",".join(base_ids),
                ],
                capture_output=True,
                text=True,
                cwd=self._cwd_of(handles),
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError) as e:
            log_event(
                logger,
                logging.INFO,
                "dispatch.telemetry_unavailable",
                backend=self.name,
                cluster=cluster,
                error=str(e)[:200],
            )
            return {}
        if proc.returncode != 0:
            log_event(
                logger,
                logging.INFO,
                "dispatch.telemetry_unavailable",
                backend=self.name,
                cluster=cluster,
                error=proc.stderr.strip()[:200],
            )
            return {}

        telemetry: dict[str, dict] = {}
        for line in proc.stdout.splitlines():
            fields = line.split("|")
            if len(fields) != len(_SACCT_FORMAT.split(",")):
                continue
            (
                job_id,
                state,
                elapsed,
                limit,
                cpus,
                req_cpus,
                req_mem,
                total_cpu,
                max_rss,
            ) = fields
            base = job_id.split(".")[0]
            key = wanted.get(base)
            if key is None:
                continue
            entry = telemetry.setdefault(key, {})
            if "." not in job_id:
                # Allocation row: state + reservation-side numbers.
                entry["state"] = state
                try:
                    entry["elapsed_s"] = int(elapsed)
                except ValueError:
                    pass
                try:
                    # sacct's TimelimitRaw is minutes, unlike ElapsedRaw.
                    entry["timelimit_s"] = int(limit) * 60
                except ValueError:
                    pass
                try:
                    entry["alloc_cpus"] = int(cpus)
                except ValueError:
                    pass
                try:
                    entry["req_cpus"] = int(req_cpus)
                except ValueError:
                    pass
                if (req_mem_bytes := _parse_mem_to_bytes(req_mem)) is not None:
                    entry["req_mem_bytes"] = req_mem_bytes
            else:
                # Step rows: CPU time sums over steps (.batch, .extern, srun steps);
                # MaxRSS is a peak and folds with max.
                if (cpu_s := _parse_cpu_time_to_seconds(total_cpu)) is not None:
                    entry["total_cpu_s"] = entry.get("total_cpu_s", 0.0) + cpu_s
                if (rss := _parse_mem_to_bytes(max_rss)) is not None:
                    entry["max_rss_bytes"] = max(entry.get("max_rss_bytes", 0), rss)
        return telemetry
