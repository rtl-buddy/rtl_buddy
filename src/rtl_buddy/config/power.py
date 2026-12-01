import logging
import math
import os
import pprint
from dataclasses import dataclass, field as dc_field, replace
from typing import Literal

from serde import field, serde
from .yaml_loader import config_from_yaml

from ..errors import FatalRtlBuddyError
from ..runner.xfail import compile_xfail_match
from ..tools.power_activity import CLOCK_RATE_CHECK_DEFAULT, CLOCK_RATE_TOLERANCE
from .lib_paths import LibPath, lib_files, load_lib_paths
from .openroad_threads import validate_threads
from ..logging_utils import log_event
from .pnr import PnrSuiteConfig
from .synth import SynthSuiteConfig
from .toolpath import resolve_tool_path

logger = logging.getLogger(__name__)


@serde
class PowerToolConfigFile:
    name: str
    tool: str | list[str]


class PowerToolConfig:
    def __init__(self, cfg: PowerToolConfigFile, base_dir: str | None = None):
        self._cfg = cfg
        # Anchor for relative `tool:` candidates: the root_config.yaml directory, not the cwd.
        self._base_dir = base_dir

    def get_name(self) -> str:
        return self._cfg.name

    def get_executable(self) -> str:
        """Return the effective tool executable (see :mod:`rtl_buddy.config.toolpath`)."""
        return resolve_tool_path(
            self._cfg.tool,
            base_dir=self._base_dir,
            block="cfg-power-tools",
            name=self._cfg.name,
            field="tool",
        )


ClockRateCheck = Literal["fail-above", "fail", "warn", "off"]


@serde
class PowerActivityFile:
    saif: str | None = None
    vcd: str | None = None
    scope: str | None = None
    # File of `<trace name> <database name>` instance pairs applied to `saif` before OpenROAD reads it.
    instance_map: str | None = field(rename="instance-map", default=None)
    default_toggle_rate: float = field(rename="default-toggle-rate", default=0.1)
    default_static_prob: float = field(rename="default-static-prob", default=0.5)
    # With a trace: walk every pin once after `report_power` for the effective-activity census and the unused-annotation check. `false` keeps only the annotation counts.
    origin_census: bool = field(rename="origin-census", default=True)
    # With a SAIF: compare each annotated pin that takes the SDC clock's rate with the SAIF's own rate. Unset is `fail-above` (fail when the SAIF's is higher, warn when lower); `fail` fails either way, `warn` never, `off` skips it. Kept unset here so only a written failing mode can make a run that cannot check a setup error.
    clock_rate_check: ClockRateCheck | None = field(
        rename="clock-rate-check", default=None
    )
    # Relative transition-density difference above which a clock pin disagrees.
    clock_rate_tolerance: float = field(
        rename="clock-rate-tolerance", default=CLOCK_RATE_TOLERANCE
    )


@dataclass
class PowerActivity:
    saif: str | None
    vcd: str | None
    scope: str | None
    default_toggle_rate: float
    default_static_prob: float
    # Resolved `activity.instance-map`; only with `saif`.
    instance_map: str | None = None
    # `activity.origin-census`; read only with a trace.
    origin_census: bool = True
    # `activity.clock-rate-check` (resolved: unset is `fail-above`) and `activity.clock-rate-tolerance`; read only with a SAIF.
    clock_rate_check: str = CLOCK_RATE_CHECK_DEFAULT
    clock_rate_tolerance: float = CLOCK_RATE_TOLERANCE

    def has_trace(self) -> bool:
        return bool(self.saif) or bool(self.vcd)


PowerMode = Literal["static", "dynamic"]
NetlistSource = Literal["synth", "pnr"]


@serde
class PowerConfigFile:
    name: str
    desc: str
    tool: str = "openroad"
    mode: PowerMode = "static"
    netlist_source: NetlistSource = field(rename="netlist-source", default="synth")
    synth: str = ""
    synth_path: str = field(rename="synth-path", default="")
    pnr: str = ""
    pnr_path: str = field(rename="pnr-path", default="")
    # Synthesis run in the `synth-path` suite whose artefact directory receives this run's half of the physical model. Empty publishes into the run's own directory. See `PowerConfig.get_phys_run`.
    phys_run: str = field(rename="phys-run", default="")
    constraints: str | None = None
    platform: str = ""
    # Macro Liberty appended after the synth or pnr run's own list. A macro with no Liberty here reports zero power. Each a path or a mapping of corner to path; typed loosely so `initialise` names a bad entry.
    lib_paths: list[str | dict] = field(rename="lib-paths", default_factory=list)
    activity: PowerActivityFile = field(default_factory=PowerActivityFile)
    reglvl: int | dict | None = field(rename="reglvl", default=None)
    tool_overrides: dict | None = None
    # OpenROAD threads: a positive integer or `auto`; unset means single-threaded.
    threads: int | str | None = None
    # Either flag marks the run expected-to-fail; `xfail_strict` fails on an unexpected pass. See docs/concepts/expected-failures.md.
    xfail: bool = False
    xfail_strict: bool = field(rename="xfail_strict", default=False)
    # Regex the failure must match to count as expected; needs `xfail`/`xfail_strict`. See docs/concepts/expected-failures.md.
    xfail_match: str | None = None

    def initialise(self, config_dir: str) -> "PowerConfig":
        compile_xfail_match(
            self.xfail_match,
            xfail=self.xfail or self.xfail_strict,
            where=f"power {self.name!r}",
        )
        if self.netlist_source == "synth":
            if not self.synth:
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': missing 'synth' "
                    "(name of upstream rb synth entry)"
                )
            if not self.synth_path:
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': missing 'synth-path' "
                    "(path to the synth.yaml that defines the synth entry)"
                )
        elif self.netlist_source == "pnr":
            if not self.pnr:
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': netlist-source 'pnr' requires "
                    "'pnr' (name of upstream rb pnr entry)"
                )
            if not self.pnr_path:
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': netlist-source 'pnr' requires "
                    "'pnr-path' (path to the pnr.yaml that defines the entry)"
                )

        if self.phys_run:
            if self.netlist_source != "synth":
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': 'phys-run' publishes this "
                    "run's half of the physical model beside a synthesis "
                    "run's, and only a 'netlist-source: synth' run measures "
                    "the netlist that pairing is gated on — this one reads "
                    f"'{self.netlist_source}', whose half can never merge "
                    "with a synthesis' and would replace it instead"
                )
            if any(sep and sep in self.phys_run for sep in (os.sep, os.altsep, "/")):
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': 'phys-run' names a run in "
                    f"'{self.synth_path}', not a path — got '{self.phys_run}'"
                )
            if self.phys_run in (os.curdir, os.pardir):
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': 'phys-run' names a run in "
                    f"'{self.synth_path}', not a directory — got "
                    f"'{self.phys_run}'"
                )

        if not self.platform:
            raise FatalRtlBuddyError(
                f"power run '{self.name}': missing 'platform' "
                "(name of a cfg-pnr-platforms entry)"
            )
        threads = validate_threads(self.threads, where=f"power run '{self.name}'")

        if self.activity.saif and self.activity.vcd:
            raise FatalRtlBuddyError(
                f"power run '{self.name}': activity.saif and activity.vcd "
                "are mutually exclusive; pick one"
            )
        if self.activity.scope and not (self.activity.saif or self.activity.vcd):
            raise FatalRtlBuddyError(
                f"power run '{self.name}': activity.scope is set but no "
                "activity.saif or activity.vcd was provided; scope only "
                "applies when reading a trace file"
            )
        if self.activity.instance_map and not self.activity.saif:
            raise FatalRtlBuddyError(
                f"power run '{self.name}': activity.instance-map renames the "
                "instances of a SAIF, and no activity.saif was provided"
            )

        tolerance = self.activity.clock_rate_tolerance
        if (
            isinstance(tolerance, bool)
            or not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance)
            or tolerance < 0
        ):
            raise FatalRtlBuddyError(
                f"power run '{self.name}': activity.clock-rate-tolerance must be "
                f"a number of 0 or more, got {tolerance!r}"
            )
        check = self.activity.clock_rate_check
        if check in ("fail", "fail-above"):
            # A written gate that cannot run must not read as one that passed. Unset, the
            # default mode skips such a run, as before the check existed.
            if not self.activity.saif:
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': activity.clock-rate-check: {check} "
                    "compares clock rates with a SAIF, and no activity.saif was "
                    "provided (a VCD's are not read; convert it with `rb saif`)"
                )
            if not self.activity.origin_census:
                raise FatalRtlBuddyError(
                    f"power run '{self.name}': activity.clock-rate-check: {check} "
                    "reads the clock pins from the census that "
                    "activity.origin-census: false turns off"
                )

        def _resolve(p: str | None) -> str | None:
            return os.path.normpath(os.path.join(config_dir, p)) if p else None

        constraints = _resolve(self.constraints)
        activity = PowerActivity(
            saif=_resolve(self.activity.saif),
            vcd=_resolve(self.activity.vcd),
            scope=self.activity.scope,
            default_toggle_rate=self.activity.default_toggle_rate,
            default_static_prob=self.activity.default_static_prob,
            instance_map=_resolve(self.activity.instance_map),
            origin_census=self.activity.origin_census,
            clock_rate_check=check or CLOCK_RATE_CHECK_DEFAULT,
            clock_rate_tolerance=float(tolerance),
        )

        return PowerConfig(
            name=self.name,
            desc=self.desc,
            tool=self.tool,
            mode=self.mode,
            netlist_source=self.netlist_source,
            synth_name=self.synth or None,
            synth_suite_path=_resolve(self.synth_path) if self.synth_path else None,
            pnr_name=self.pnr or None,
            pnr_suite_path=_resolve(self.pnr_path) if self.pnr_path else None,
            constraints=constraints,
            platform=self.platform,
            lib_paths=load_lib_paths(
                f"power run '{self.name}'", self.lib_paths, config_dir
            ),
            activity=activity,
            _reglvl=self.reglvl,
            tool_overrides=self.tool_overrides,
            phys_run=self.phys_run or None,
            threads=threads,
            xfail=self.xfail,
            xfail_strict=self.xfail_strict,
            xfail_match=self.xfail_match,
        )


@dataclass
class PowerConfig:
    name: str
    desc: str
    tool: str
    mode: PowerMode
    netlist_source: NetlistSource
    synth_name: str | None
    synth_suite_path: str | None
    pnr_name: str | None
    pnr_suite_path: str | None
    constraints: str | None
    platform: str
    activity: PowerActivity
    _reglvl: int | dict | None
    tool_overrides: dict | None
    # Macro Liberty added to the referenced run's list, resolved against the `power.yaml` directory: each a path, or corner name -> path.
    lib_paths: list[LibPath] = dc_field(default_factory=list)
    phys_run: str | None = None
    threads: int | str | None = None
    xfail: bool = False
    xfail_strict: bool = False
    xfail_match: str | None = None

    def is_xfail(self) -> bool:
        """Whether this run is expected to fail."""
        return self.xfail or self.xfail_strict

    def get_xfail_strict(self) -> bool:
        return self.xfail_strict

    def get_xfail_match(self) -> str | None:
        """The `xfail_match` regex a FAIL must match to count as expected, or None."""
        return self.xfail_match

    def get_name(self) -> str:
        return self.name

    def get_desc(self) -> str:
        return self.desc

    def get_tool_name(self) -> str:
        return self.tool

    def get_mode(self) -> PowerMode:
        return self.mode

    def get_threads(self) -> int | str | None:
        """Validated `threads:`: a positive int, `auto`, or None."""
        return self.threads

    def get_netlist_source(self) -> NetlistSource:
        return self.netlist_source

    def get_synth_name(self) -> str | None:
        return self.synth_name

    def get_synth_suite_path(self) -> str | None:
        return self.synth_suite_path

    def get_pnr_name(self) -> str | None:
        return self.pnr_name

    def get_pnr_suite_path(self) -> str | None:
        return self.pnr_suite_path

    def with_real_pnr_path(self) -> "PowerConfig":
        """This run with `pnr-path` resolved through symlinks, as `rb pnr` resolves its `pnr.yaml`.

        For `--run-tag`: a tagged P&R run is under the tree beside the real file, and the P&R
        run's own paths resolve from there as `rb pnr` resolved them.
        """
        if not self.pnr_suite_path:
            return self
        return replace(self, pnr_suite_path=os.path.realpath(self.pnr_suite_path))

    def get_phys_run(self) -> str | None:
        """Return the synthesis run whose artefact directory receives this run's model half.

        ``None`` publishes into the run's own ``artefacts/<name>/``. The netlist sha256 still decides whether the two halves merge.
        """
        return self.phys_run

    def get_constraints(self) -> str | None:
        return self.constraints

    def get_platform(self) -> str:
        return self.platform

    def get_lib_paths(self) -> list[str]:
        """Every file of this run's own macro Liberty, a per-corner mapping's included."""
        return lib_files(self.lib_paths)

    def get_lib_path_entries(self) -> list[LibPath]:
        """This run's own `lib-paths` entries, added to the inherited list: a path read into every corner, or corner name -> path."""
        return list(self.lib_paths)

    def get_activity(self) -> PowerActivity:
        return self.activity

    def get_activity_source(self) -> str:
        """Return the activity strategy, also reported as ``PowerPassResults.activity_source``.

        - "default": static mode; no activity commands emitted
        - "saif" or "vcd": dynamic mode with that trace
        - "synthetic": dynamic mode without a trace; default toggle rate and static probability
        """
        if self.mode == "static":
            return "default"
        if self.activity.saif:
            return "saif"
        if self.activity.vcd:
            return "vcd"
        return "synthetic"

    def get_reglvl(self, tool_name: str) -> int:
        match self._reglvl:
            case int() as lvl:
                return lvl
            case dict() if tool_name in self._reglvl:
                return self._reglvl[tool_name]
            case dict() if "default" in self._reglvl:
                return self._reglvl["default"]
            case None:
                return 0
            case _:
                log_event(
                    logger,
                    logging.ERROR,
                    "power_config.reglvl_malformed",
                    power=self.name,
                    tool=tool_name,
                )
                raise FatalRtlBuddyError(
                    f"Malformed power.yaml, specify reglvl for {self.name} "
                    f"with {tool_name} or default"
                )

    def get_tool_overrides(self) -> dict | None:
        return self.tool_overrides

    def resolve_synth_cfg(self):
        """Load the upstream synth.yaml and return the referenced entry; needs `netlist_source == "synth"`."""
        if not self.synth_suite_path or not self.synth_name:
            raise FatalRtlBuddyError(
                f"power run '{self.name}': resolve_synth_cfg() called but "
                "synth/synth-path are not configured"
            )
        suite = SynthSuiteConfig(self.synth_suite_path)
        return suite.get_syntheses(self.synth_name)[0]

    def resolve_phys_run_cfg(self):
        """Return the ``synth-path`` suite entry ``phys-run`` names; raises FatalRtlBuddyError if none matches."""
        if not self.synth_suite_path or not self.phys_run:
            raise FatalRtlBuddyError(
                f"power run '{self.name}': resolve_phys_run_cfg() called but "
                "phys-run/synth-path are not configured"
            )
        suite = SynthSuiteConfig(self.synth_suite_path)
        return suite.get_syntheses(self.phys_run)[0]

    def resolve_pnr_cfg(self):
        """Load the upstream pnr.yaml and return the referenced entry; needs `netlist_source == "pnr"`."""
        if not self.pnr_suite_path or not self.pnr_name:
            raise FatalRtlBuddyError(
                f"power run '{self.name}': resolve_pnr_cfg() called but "
                "pnr/pnr-path are not configured"
            )
        suite = PnrSuiteConfig(self.pnr_suite_path)
        return suite.get_runs(self.pnr_name)[0]

    def get_top(self) -> str:
        """Return the design top module name regardless of netlist source."""
        if self.netlist_source == "pnr":
            return self.resolve_pnr_cfg().resolve_synth_cfg().get_top()
        return self.resolve_synth_cfg().get_top()

    def __str__(self):
        return pprint.pformat(self)


@serde
class PowerSuiteConfigFile:
    filetype: Literal["power_config"] = field(rename="rtl-buddy-filetype")
    runs: list[PowerConfigFile]


class PowerSuiteConfig:
    def __init__(self, path: str):
        self.path = path
        self.runs: dict[str, PowerConfig] = {}
        try:
            with open(path, "r") as f:
                data = config_from_yaml(PowerSuiteConfigFile, f.read(), path)
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "power_suite_config.load_failed",
                path=path,
                error=e,
            )
            raise FatalRtlBuddyError(f'failed to load "{path}"') from e

        config_dir = os.path.dirname(os.path.abspath(path))
        try:
            self.runs = {r.name: r.initialise(config_dir) for r in data.runs}
        except FatalRtlBuddyError:
            raise
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "power_suite_config.runs_malformed",
                path=path,
                error=e,
            )
            raise FatalRtlBuddyError(f"{path}: runs section malformed") from e

    def get_runs(self, name: str | None = None) -> list[PowerConfig]:
        if name is not None:
            if name not in self.runs:
                log_event(
                    logger,
                    logging.ERROR,
                    "power_suite_config.run_missing",
                    path=self.path,
                    run=name,
                )
                raise FatalRtlBuddyError(
                    f"power run '{name}' not found in suite {self.path}"
                )
            return [self.runs[name]]
        return list(self.runs.values())

    def get_run_names(self) -> list[str]:
        return list(self.runs.keys())

    def get_path(self) -> str:
        return self.path

    def __str__(self):
        return pprint.pformat(self)


@serde
class PowerRegConfigFile:
    filetype: Literal["power_reg_config"] = field(rename="rtl-buddy-filetype")
    power_configs: list[str] = field(rename="power-configs", default_factory=list)


class PowerRegConfig:
    def __init__(self, name: str, path: str):
        self.name = name
        self.path = path
        self.suite_configs: list[PowerSuiteConfig] = []
        try:
            with open(path, "r") as f:
                data = config_from_yaml(PowerRegConfigFile, f.read(), path)
            self.suite_configs = [
                PowerSuiteConfig(os.path.join(os.path.dirname(path), p))
                for p in data.power_configs
            ]
        except FatalRtlBuddyError:
            raise
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "power_reg_config.load_failed",
                name=name,
                path=path,
                error=e,
            )
            raise FatalRtlBuddyError(f'{name}: failed to load "{path}"') from e

    def get_name(self) -> str:
        return self.name

    def get_path(self) -> str:
        return self.path

    def get_suite_configs(self) -> list[PowerSuiteConfig]:
        return self.suite_configs

    def __str__(self):
        return pprint.pformat(self)
