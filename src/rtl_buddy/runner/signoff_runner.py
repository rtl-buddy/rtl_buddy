"""Run one `signoff.yaml` run: plan its checks, run them here or as scheduler jobs, and fold their `check.json` files into one verdict."""

import json
import logging
import os
import pprint
import shutil
from importlib.metadata import version
from pathlib import Path

from ..config.signoff import CheckPlan, SignoffConfig, SignoffInputs
from ..dispatch.base import SignoffCheckJobSpec, telemetry_key
from ..errors import FatalRtlBuddyError
from ..logging_utils import log_console_event, log_event
from ..tools import signoff_checks
from ..tools.artifact_paths import atomic_tmp_name, run_artifact_root
from .xfail import FAIL_STAGE_KEY, is_pass_with_xfail

logger = logging.getLogger(__name__)

RESULT_FILETYPE = "signoff_result"
#: Where the dispatched jobs' scheduler logs go, under the run's artefact directory.
DISPATCH_DIRNAME = "dispatch"


class SignoffResults:
    def __init__(self, name, results):
        self.name = name
        self.results = results

    def is_pass(self):
        return is_pass_with_xfail(self.results)

    def __str__(self):
        return "signoff_results: " + pprint.pformat(self.results)


def skip_results(name: str, desc: str) -> SignoffResults:
    return SignoffResults(name, {"result": "SKIP", "name": name, "desc": desc})


def setup_failure(name: str, desc: str, **fields) -> SignoffResults:
    results = {"result": "FAIL", "name": name, "desc": desc, FAIL_STAGE_KEY: "setup"}
    results.update({k: v for k, v in fields.items() if v is not None})
    return SignoffResults(name, results)


def available_cpus() -> int:
    """The CPUs this process may run on: a job's allocation, or the host's."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def artefact_dir(suite_dir: str | Path, run: str) -> Path:
    return run_artifact_root(suite_dir) / run


def _summary(checks: dict[str, dict]) -> tuple[str, str | None]:
    """The run's verdict and `fail_stage` from its checks' results."""
    errors = [c for c in checks.values() if c["result"] == signoff_checks.ERROR]
    failed = [
        c
        for c in checks.values()
        if c["result"] == signoff_checks.FAIL and not c.get("advisory")
    ]
    if errors:
        stages = {c.get("stage") for c in errors}
        stage = next((s for s in ("dispatch", "tool", "setup") if s in stages), "tool")
        return "FAIL", stage
    if failed:
        return "FAIL", None
    return "PASS", None


def _describe(checks: dict[str, dict]) -> str:
    bad = [
        f"{c['name']}: {c['desc']}"
        for c in checks.values()
        if c["result"] == signoff_checks.ERROR
        or (c["result"] == signoff_checks.FAIL and not c.get("advisory"))
    ]
    if bad:
        return "; ".join(bad)
    advisory = [
        f"{c['name']} (advisory): {c['desc']}"
        for c in checks.values()
        if c["result"] == signoff_checks.FAIL
    ]
    passed = f"{len(checks)} check{'s' if len(checks) != 1 else ''} passed"
    return "; ".join([passed, *advisory])


def fold(name: str, inputs: SignoffInputs, checks: dict[str, dict]) -> SignoffResults:
    verdict, stage = _summary(checks)
    results = {
        "result": verdict,
        "name": name,
        "desc": _describe(checks),
        "checks": checks,
        "gds_path": inputs.gds,
        "netlist_path": inputs.netlist or None,
        "top": inputs.top,
        "pdk": inputs.pdk.get_name(),
        "failed_checks": [
            c["name"]
            for c in checks.values()
            if c["result"] == signoff_checks.FAIL and not c.get("advisory")
        ],
        "error_checks": [
            c["name"] for c in checks.values() if c["result"] == signoff_checks.ERROR
        ],
        "advisory_failed_checks": [
            c["name"]
            for c in checks.values()
            if c["result"] == signoff_checks.FAIL and c.get("advisory")
        ],
    }
    if inputs.pnr_run:
        results["pnr"] = inputs.pnr_run
    if stage is not None:
        results[FAIL_STAGE_KEY] = stage
    return SignoffResults(name, {k: v for k, v in results.items() if v is not None})


def write_result(directory: Path, results: SignoffResults) -> None:
    """Write the run's `result.json`; best effort, as a failed write must not change the verdict."""
    envelope = {
        "rtl-buddy-filetype": RESULT_FILETYPE,
        "rtl_buddy_version": version("rtl-buddy"),
        "run": results.name,
        "result": results.results,
    }
    path = directory / "result.json"
    tmp = path.with_name(atomic_tmp_name(path.name))
    try:
        directory.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(envelope, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError) as e:
        log_event(
            logger,
            logging.WARNING,
            "signoff.result_unwritten",
            path=str(path),
            error=str(e),
        )


class SignoffRunner:
    """One sign-off run's checks, run here (`backend` None) or one job per check."""

    def __init__(
        self,
        cfg: SignoffConfig,
        *,
        root_cfg,
        suite_dir: str,
        suite_path: str,
        backend=None,
        only: tuple[str, ...] = (),
        skip_unplanned: bool = False,
    ):
        """`only` narrows the run to those checks. A check in `only` the run does not plan is a setup error, or, with `skip_unplanned`, left out; a run left with no check is skipped."""
        self.cfg = cfg
        self.root_cfg = root_cfg
        self.suite_dir = suite_dir
        self.suite_path = suite_path
        self.backend = backend
        self.only = only
        self.skip_unplanned = skip_unplanned
        self.artefact_dir = artefact_dir(suite_dir, cfg.get_name())

    def plan(self) -> tuple[SignoffInputs, list[CheckPlan]]:
        inputs = self.cfg.resolve_inputs(self.root_cfg)
        plans = self.cfg.plan_checks(
            inputs.pdk.get_signoff_tools(), inputs.pdk.get_name()
        )
        if self.only:
            planned = [p.name for p in plans]
            unknown = [c for c in self.only if c not in planned]
            if unknown and not self.skip_unplanned:
                raise FatalRtlBuddyError(
                    f"signoff run '{self.cfg.get_name()}' does not run "
                    f"{', '.join(unknown)}; its checks: {', '.join(planned)}"
                )
            plans = [p for p in plans if p.name in self.only]
        return inputs, plans

    def run(self) -> SignoffResults:
        name = self.cfg.get_name()
        try:
            inputs, plans = self.plan()
        except FatalRtlBuddyError as e:
            return setup_failure(name, str(e))
        if not plans:
            return skip_results(
                name, f"runs none of the selected checks ({', '.join(self.only)})"
            )
        self.artefact_dir.mkdir(parents=True, exist_ok=True)
        (self.artefact_dir / "result.json").unlink(missing_ok=True)
        log_event(
            logger,
            logging.INFO,
            "signoff.start",
            signoff=name,
            gds=inputs.gds,
            checks=[p.name for p in plans],
            dispatch=self.backend.name if self.backend else None,
        )
        if self.backend is None:
            checks = {}
            cpus = available_cpus()
            for plan in plans:
                log_console_event(
                    logger,
                    logging.INFO,
                    "signoff.check_running",
                    signoff=name,
                    check=plan.name,
                )
                try:
                    checks[plan.name] = signoff_checks.run_check(
                        plan, inputs, self.artefact_dir, cpus
                    )
                except Exception as e:
                    log_event(
                        logger,
                        logging.ERROR,
                        "signoff.check_crashed",
                        signoff=name,
                        check=plan.name,
                        error=f"{type(e).__name__}: {e}",
                    )
                    checks[plan.name] = signoff_checks.crashed(plan, e)
        else:
            try:
                checks = self._dispatch(plans)
            except FatalRtlBuddyError as e:
                checks = {
                    p.name: {
                        "name": p.name,
                        "kind": p.kind,
                        "result": signoff_checks.ERROR,
                        "stage": "dispatch",
                        "desc": f"dispatch: {e}",
                    }
                    for p in plans
                }
        results = fold(name, inputs, checks)
        if self.only:
            results.results["partial"] = True
            results.results["selected_checks"] = [p.name for p in plans]
        return results

    def _dispatch(self, plans: list[CheckPlan]) -> dict[str, dict]:
        """Run each check as one job, wait for all of them, and read their results."""
        name = self.cfg.get_name()
        dispatch_cfg = self.root_cfg.get_dispatch_cfg()
        if not self.cfg.has_resources():
            log_event(
                logger,
                logging.WARNING,
                "signoff.dispatch_resources_default",
                signoff=name,
            )
        jobs_dir = self.artefact_dir / DISPATCH_DIRNAME
        jobs_dir.mkdir(parents=True, exist_ok=True)
        handles = []
        try:
            for plan in plans:
                directory = signoff_checks.check_dir(self.artefact_dir, plan.name)
                if directory.exists():
                    shutil.rmtree(directory)
                spec = SignoffCheckJobSpec(
                    suite_dir=self.suite_dir,
                    signoff_config_path=self.suite_path,
                    run_name=name,
                    check=plan.name,
                    resources=self.cfg.check_resources(dispatch_cfg, plan.name),
                    log_path=jobs_dir / f"{plan.name}.slurm.log",
                )
                handle = self.backend.submit(spec)
                handles.append(handle)
                log_console_event(
                    logger,
                    logging.INFO,
                    "signoff.check_submitted",
                    signoff=name,
                    check=plan.name,
                    job_id=handle.job_id,
                    cpus=spec.resources.cpus,
                    mem=spec.resources.mem,
                    time=spec.resources.time,
                )
            self.backend.wait_all(handles)
        except BaseException:
            self.backend.cancel_all(handles)
            raise
        telemetry = self.backend.collect_telemetry(handles)
        checks = {}
        for plan, handle in zip(plans, handles, strict=True):
            directory = signoff_checks.check_dir(self.artefact_dir, plan.name)
            # Opening the directory revalidates NFS's view of files a node wrote.
            try:
                os.listdir(directory)
            except OSError:
                pass
            result = signoff_checks.read_check(directory)
            record = telemetry.get(telemetry_key(handle)) or {}
            if result is None:
                state = record.get("state") or "unknown"
                result = {
                    "name": plan.name,
                    "kind": plan.kind,
                    "result": signoff_checks.ERROR,
                    "stage": "dispatch",
                    "desc": (
                        f"job {handle.job_id} ended ({state}) without a check "
                        f"result; see {handle.spec.log_path}"
                    ),
                }
                if plan.advisory:
                    result["advisory"] = True
            result["job_id"] = handle.job_id
            if record:
                result["telemetry"] = record
            checks[plan.name] = result
        return checks
