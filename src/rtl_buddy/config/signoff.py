"""`signoff.yaml`: the sign-off runs of `rb signoff`.

A run reads a layout and its powered netlist, either from a finished `rb pnr` run (`pnr` and `pnr-path`) or given directly (`gds`, `netlist`, `top`, `pdk`), and runs checks on them. The PDK entry's `signoff-tools:` block configures the KLayout decks, Magic and Netgen; the run picks the checks, adjusts their options and adds external acceptance commands.
"""

import logging
import os
import pprint
from dataclasses import dataclass, field as dc_field
from typing import Any, Literal, NoReturn

from serde import field, serde

from ..errors import FatalRtlBuddyError
from ..logging_utils import log_event
from ..runner.xfail import compile_xfail_match
from .dispatch import JobResources, apply_resource_layers, validate_resources_block
from .pdk_signoff import (
    CHECK_NAME_RE,
    KlayoutDeck,
    LvsSetup,
    MagicSetup,
    PdkSignoff,
    extract_unique,
    validate_defines,
)
from .pnr import PnrSuiteConfig
from .unknown_keys import (
    KeySpec,
    find_unknown_entry_keys,
    find_unknown_keys,
    reject_unknown_keys,
)
from .yaml_loader import config_from_data, load_yaml

logger = logging.getLogger(__name__)

#: Check names that are not a KLayout deck or an external check.
MAGIC_DRC = "magic-drc"
LVS = "lvs"
#: Prefix of the check that runs a PDK's KLayout deck.
KLAYOUT_PREFIX = "klayout-"

#: What a run's artefact directory holds beside one directory per check.
DISPATCH_DIRNAME = "dispatch"
RESULT_FILENAME = "result.json"

#: Placeholders an external check's command, cwd and env may use.
EXTERNAL_PLACEHOLDERS = ("gds", "netlist", "top", "check_dir", "cpus")


@serde
class RunKlayoutFile:
    # Merged over the PDK deck's defines, key by key.
    defines: dict | None = None
    cpus_define: str | None = field(rename="cpus-define", default=None)


@serde
class RunMagicFile:
    # Appended to the PDK's `gds flatglob` patterns.
    flatglob: list | None = None


@serde
class RunLvsFile:
    extract_unique: str | None = field(rename="extract-unique", default=None)
    abstract_cells: list | None = field(rename="abstract-cells", default=None)
    flatten_cells: list | None = field(rename="flatten-cells", default=None)
    ignore_cells: list | None = field(rename="ignore-cells", default=None)
    short_resistor: bool | None = field(rename="short-resistor", default=None)


@serde
class ExternalCheckFile:
    # An argv list, or one string run by `/bin/sh -c`.
    command: Any = None
    cwd: str | None = None
    env: dict | None = None


@serde
class CheckResourcesFile:
    cpus: int | None = None
    mem: str | int | None = None
    time: str | int | None = None


@serde
class SignoffResourcesFile:
    cpus: int | None = None
    mem: str | int | None = None
    time: str | int | None = None
    # Check name -> a `CheckResourcesFile` block; typed loosely so a bad entry is named.
    checks: dict | None = None


@serde
class SignoffConfigFile:
    name: str
    desc: str = ""
    pnr: str = ""
    pnr_path: str = field(rename="pnr-path", default="")
    gds: str = ""
    netlist: str = ""
    top: str = ""
    pdk: str = ""
    checks: list | None = None
    advisory: list | None = None
    # Deck name -> `RunKlayoutFile` block; typed loosely so a bad entry is named.
    klayout: dict | None = None
    magic: RunMagicFile | None = None
    lvs: RunLvsFile | None = None
    # Check name -> `ExternalCheckFile` block; typed loosely so a bad entry is named.
    external: dict | None = None
    resources: SignoffResourcesFile | None = None
    reglvl: int | None = None
    xfail: bool = False
    xfail_strict: bool = field(rename="xfail_strict", default=False)
    xfail_match: str | None = None


SIGNOFF_RUN_SPEC = KeySpec(
    SignoffConfigFile,
    {
        "magic": KeySpec(RunMagicFile),
        "lvs": KeySpec(RunLvsFile),
        "resources": KeySpec(SignoffResourcesFile),
    },
)


@dataclass(frozen=True)
class ExternalCheck:
    name: str
    command: tuple[str, ...] | str
    #: As written; a relative path, after its placeholders are filled, is under `config_dir`.
    cwd: str | None = None
    env: dict[str, str] = dc_field(default_factory=dict)
    config_dir: str = ""


@dataclass(frozen=True)
class SignoffInputs:
    """What a run checks: the layout, its powered netlist (empty when none), its top cell and the PDK, with the P&R run they came from."""

    gds: str
    netlist: str
    top: str
    pdk: Any
    pnr_run: str | None = None
    pnr_suite_path: str | None = None


@dataclass(frozen=True)
class CheckPlan:
    """One check of a run, resolved: its kind (`klayout`, `magic-drc`, `lvs` or `external`) and the setup it runs with."""

    name: str
    kind: str
    advisory: bool = False
    deck: KlayoutDeck | None = None
    magic: MagicSetup | None = None
    lvs: LvsSetup | None = None
    external: ExternalCheck | None = None
    env: dict[str, str] = dc_field(default_factory=dict)


def _fail(where: str, message: str) -> NoReturn:
    raise FatalRtlBuddyError(f"{where}: {message}")


def _names(value, where: str) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or any(
        not isinstance(v, str) or not CHECK_NAME_RE.match(v) for v in value
    ):
        _fail(where, f"must be a list of check names, got {value!r}")
    repeated = sorted({v for v in value if value.count(v) > 1})
    if repeated:
        _fail(where, f"lists {', '.join(repeated)} twice")
    return tuple(value)


def _strings(value, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or any(
        not isinstance(v, str) or not v for v in value
    ):
        _fail(where, f"must be a list of strings, got {value!r}")
    return tuple(value)


def _read_block(cls, raw, where: str):
    if not isinstance(raw, dict):
        _fail(where, f"must be a block, got {raw!r}")
    unknown = find_unknown_keys(raw, KeySpec(cls), label=where)
    if unknown:
        raise FatalRtlBuddyError("\n".join(u.message() for u in unknown))
    return config_from_data(cls, raw)


def _resources_block(block, where: str):
    valid = validate_resources_block(block, where=where)
    cpus = valid.cpus
    if cpus is not None and (
        not isinstance(cpus, int) or isinstance(cpus, bool) or cpus < 1
    ):
        _fail(where.rstrip(". "), f"cpus must be a positive integer, got {cpus!r}")
    return valid


@dataclass
class SignoffConfig:
    name: str
    desc: str
    config_dir: str
    pnr_name: str | None
    pnr_suite_path: str | None
    gds: str | None
    netlist: str | None
    top: str | None
    pdk_name: str | None
    checks: tuple[str, ...] | None
    advisory: tuple[str, ...]
    klayout: dict[str, RunKlayoutFile]
    magic_flatglob: tuple[str, ...]
    lvs: RunLvsFile | None
    external: dict[str, ExternalCheck]
    resources_base: Any = None
    resources_checks: dict = dc_field(default_factory=dict)
    reglvl: int = 0
    xfail: bool = False
    xfail_strict: bool = False
    xfail_match: str | None = None

    def get_name(self) -> str:
        return self.name

    def get_desc(self) -> str:
        return self.desc

    def get_reglvl(self) -> int:
        return self.reglvl

    def is_xfail(self) -> bool:
        return self.xfail or self.xfail_strict

    def get_xfail_strict(self) -> bool:
        return self.xfail_strict

    def get_xfail_match(self) -> str | None:
        return self.xfail_match

    def get_pnr_name(self) -> str | None:
        return self.pnr_name

    def get_pnr_suite_path(self) -> str | None:
        return self.pnr_suite_path

    def check_resources(self, dispatch_cfg, check: str) -> JobResources:
        """The reservation of `check`'s job: built-in defaults, `cfg-dispatch.resources`, the run's `resources:` and its `resources.checks.<check>`, field by field."""
        return apply_resource_layers(
            [
                dispatch_cfg.resources if dispatch_cfg is not None else None,
                self.resources_base,
                self.resources_checks.get(check),
            ]
        )

    def has_resources(self) -> bool:
        return self.resources_base is not None or bool(self.resources_checks)

    def resolve_inputs(self, root_cfg) -> SignoffInputs:
        """The layout, netlist, top cell and PDK this run checks; raises `FatalRtlBuddyError` naming what is missing."""
        where = f"signoff run '{self.name}'"
        if self.pnr_name:
            assert self.pnr_suite_path is not None
            pnr_cfg = PnrSuiteConfig(self.pnr_suite_path).get_runs(self.pnr_name)[0]
            top = pnr_cfg.resolve_synth_cfg().get_top()
            platform = root_cfg.get_pnr_platform_cfg(pnr_cfg.get_platform())
            pnr_dir = os.path.join(
                os.path.dirname(self.pnr_suite_path), "artefacts", self.pnr_name
            )
            return SignoffInputs(
                gds=os.path.join(pnr_dir, f"{top}.gds"),
                netlist=os.path.join(pnr_dir, f"{top}.routed.pwr.v"),
                top=top,
                pdk=platform.get_pdk(),
                pnr_run=self.pnr_name,
                pnr_suite_path=self.pnr_suite_path,
            )
        assert self.gds is not None and self.pdk_name is not None
        top = self.top or os.path.splitext(os.path.basename(self.gds))[0]
        try:
            pdk = root_cfg.get_pdk_cfg(self.pdk_name)
        except FatalRtlBuddyError as e:
            _fail(where, str(e))
        return SignoffInputs(gds=self.gds, netlist=self.netlist or "", top=top, pdk=pdk)

    def plan_checks(self, tools: PdkSignoff | None, pdk_name: str) -> list[CheckPlan]:
        """The checks this run runs, in order, each with its resolved setup.

        Unset `checks:` runs every check the PDK's `signoff-tools:` block configures and every external check the run defines. A listed check the PDK cannot run is a configuration error.
        """
        where = f"signoff run '{self.name}'"
        tools = tools or PdkSignoff()
        available = [f"{KLAYOUT_PREFIX}{d}" for d in tools.klayout]
        if tools.magic is not None:
            available.append(MAGIC_DRC)
        if tools.lvs is not None:
            available.append(LVS)
        for name in self.external:
            if name in available:
                _fail(
                    where,
                    f"external check {name!r} has the name of a PDK check; rename it",
                )
            available.append(name)
        for deck in self.klayout:
            if deck not in tools.klayout:
                _fail(
                    where,
                    f"klayout.{deck} adjusts a deck PDK '{pdk_name}' does not "
                    f"configure (signoff-tools.klayout has: "
                    f"{', '.join(tools.klayout) or 'none'})",
                )
        for name in self.resources_checks:
            if name not in available:
                _fail(
                    where,
                    f"resources.checks.{name} sizes a check the run does not have; "
                    f"PDK '{pdk_name}' and the run configure: "
                    f"{', '.join(available) or 'none'}",
                )
        names = list(self.checks) if self.checks is not None else available
        if not names:
            _fail(
                where,
                f"no checks to run: PDK '{pdk_name}' configures no signoff-tools checks "
                "and the run defines no external check",
            )
        for name in [*names, *self.advisory]:
            if name not in available:
                _fail(
                    where,
                    f"check {name!r} is not available; PDK '{pdk_name}' and the "
                    f"run configure: {', '.join(available) or 'none'}",
                )
        plans = []
        for name in names:
            advisory = name in self.advisory
            if (
                name.startswith(KLAYOUT_PREFIX)
                and name[len(KLAYOUT_PREFIX) :] in tools.klayout
            ):
                deck = tools.klayout[name[len(KLAYOUT_PREFIX) :]]
                own = self.klayout.get(deck.name)
                if own is not None:
                    deck = KlayoutDeck(
                        name=deck.name,
                        runset=deck.runset,
                        defines={
                            **deck.defines,
                            **validate_defines(
                                own.defines, f"{where}: klayout.{deck.name}.defines"
                            ),
                        },
                        cpus_define=own.cpus_define or deck.cpus_define,
                    )
                plans.append(
                    CheckPlan(name, "klayout", advisory, deck=deck, env=dict(tools.env))
                )
            elif name == MAGIC_DRC:
                magic = tools.magic
                assert magic is not None
                if self.magic_flatglob:
                    magic = MagicSetup(
                        rcfile=magic.rcfile,
                        tech=magic.tech,
                        drc_style=magic.drc_style,
                        flatglob=(*magic.flatglob, *self.magic_flatglob),
                    )
                plans.append(
                    CheckPlan(
                        name, MAGIC_DRC, advisory, magic=magic, env=dict(tools.env)
                    )
                )
            elif name == LVS:
                if tools.magic is None:
                    _fail(
                        where,
                        f"lvs extracts the layout with Magic, and PDK '{pdk_name}' "
                        "configures no signoff-tools.magic rc file",
                    )
                plans.append(
                    CheckPlan(
                        name,
                        LVS,
                        advisory,
                        magic=tools.magic,
                        lvs=self._lvs(tools.lvs),
                        env=dict(tools.env),
                    )
                )
            else:
                plans.append(
                    CheckPlan(
                        name,
                        "external",
                        advisory,
                        external=self.external[name],
                        env=dict(tools.env),
                    )
                )
        return plans

    def _lvs(self, pdk: LvsSetup | None) -> LvsSetup:
        assert pdk is not None
        own = self.lvs
        if own is None:
            return pdk
        return LvsSetup(
            setup=pdk.setup,
            spice=pdk.spice,
            extract_unique=own.extract_unique or pdk.extract_unique,
            abstract_cells=pdk.abstract_cells
            if own.abstract_cells is None
            else tuple(own.abstract_cells),
            flatten_cells=pdk.flatten_cells
            if own.flatten_cells is None
            else tuple(own.flatten_cells),
            ignore_cells=pdk.ignore_cells
            if own.ignore_cells is None
            else tuple(own.ignore_cells),
            short_resistor=pdk.short_resistor
            if own.short_resistor is None
            else own.short_resistor,
        )

    def __str__(self):
        return pprint.pformat(self)


def _external(name: str, raw, where: str, config_dir: str) -> ExternalCheck:
    entry = _read_block(ExternalCheckFile, raw, where)
    command = entry.command
    if isinstance(command, str):
        if not command.strip():
            _fail(where, "command is empty")
        parsed: tuple[str, ...] | str = command
    elif (
        isinstance(command, list)
        and command
        and all(isinstance(a, (str, int, float)) for a in command)
    ):
        parsed = tuple(str(a) for a in command)
    else:
        _fail(
            where,
            "command must be an argument list, or one string run by /bin/sh, "
            f"got {command!r}",
        )
    env = {}
    for key, value in (entry.env or {}).items():
        if not isinstance(key, str) or not isinstance(value, (str, int, float)):
            _fail(where, f"env.{key} must be a string value, got {value!r}")
        env[key] = str(value)
    texts = [*(parsed if isinstance(parsed, tuple) else [parsed]), *env.values()]
    if entry.cwd:
        texts.append(entry.cwd)
    for text in texts:
        try:
            text.format(**dict.fromkeys(EXTERNAL_PLACEHOLDERS, ""))
        except (KeyError, IndexError, ValueError) as e:
            _fail(
                where,
                f"{text!r} uses an unknown placeholder {e}; the placeholders are "
                + ", ".join("{" + p + "}" for p in EXTERNAL_PLACEHOLDERS)
                + " (write {{ and }} for literal braces)",
            )
    return ExternalCheck(
        name=name,
        command=parsed,
        cwd=entry.cwd or None,
        env=env,
        config_dir=config_dir,
    )


def _initialise(entry: SignoffConfigFile, config_dir: str) -> SignoffConfig:
    where = f"signoff run '{entry.name}'"
    compile_xfail_match(
        entry.xfail_match, xfail=entry.xfail or entry.xfail_strict, where=where
    )
    if not CHECK_NAME_RE.match(entry.name or ""):
        _fail(where, "the name must be one path segment of letters, digits, _ . -")

    def _resolve(p: str) -> str:
        return os.path.normpath(os.path.join(config_dir, p)) if p else ""

    direct = [k for k in ("gds", "netlist", "top", "pdk") if getattr(entry, k)]
    if entry.pnr or entry.pnr_path:
        if not (entry.pnr and entry.pnr_path):
            _fail(
                where,
                "pnr and pnr-path go together: the P&R run's name and the "
                "pnr.yaml that defines it",
            )
        if direct:
            _fail(
                where,
                f"reads the P&R run '{entry.pnr}', so it cannot also set "
                f"{', '.join(direct)}",
            )
    elif not entry.gds or not entry.pdk:
        _fail(
            where,
            "set pnr and pnr-path to check a P&R run's layout, or gds and pdk "
            "(with netlist and top as needed) to check a given layout",
        )
    if entry.reglvl is not None and (
        not isinstance(entry.reglvl, int) or isinstance(entry.reglvl, bool)
    ):
        _fail(where, f"reglvl must be an integer, got {entry.reglvl!r}")

    klayout = {}
    if entry.klayout is not None:
        if not isinstance(entry.klayout, dict):
            _fail(where, "klayout must map deck names to blocks")
        for deck, raw in entry.klayout.items():
            klayout[deck] = _read_block(RunKlayoutFile, raw, f"{where}: klayout.{deck}")
            validate_defines(klayout[deck].defines, f"{where}: klayout.{deck}.defines")
    external = {}
    if entry.external is not None:
        if not isinstance(entry.external, dict):
            _fail(where, "external must map check names to blocks")
        for name, raw in entry.external.items():
            if not isinstance(name, str) or not CHECK_NAME_RE.match(name):
                _fail(where, f"external check name {name!r} is not usable")
            if name in (MAGIC_DRC, LVS) or name.startswith(KLAYOUT_PREFIX):
                _fail(
                    where,
                    f"external check name {name!r} is reserved for a PDK check",
                )
            if name == DISPATCH_DIRNAME or name.startswith(RESULT_FILENAME):
                _fail(
                    where,
                    f"external check name {name!r} is reserved for the run's "
                    f"{name if name == DISPATCH_DIRNAME else RESULT_FILENAME} "
                    "in its artefact directory",
                )
            external[name] = _external(
                name, raw, f"{where}: external.{name}", config_dir
            )

    if entry.lvs is not None:
        here = f"{where}: lvs"
        extract_unique(entry.lvs.extract_unique, f"{here}.extract-unique")
        for key in ("abstract_cells", "flatten_cells", "ignore_cells"):
            value = getattr(entry.lvs, key)
            if value is not None:
                _strings(value, f"{here}.{key.replace('_', '-')}")
        if entry.lvs.short_resistor is not None and not isinstance(
            entry.lvs.short_resistor, bool
        ):
            _fail(here, "short-resistor must be true or false")

    resources_base = None
    resources_checks = {}
    if entry.resources is not None:
        here = f"{where}: resources."
        base = _resources_block(entry.resources, here)
        if any(v is not None for v in (base.cpus, base.mem, base.time)):
            resources_base = base
        if entry.resources.checks is not None:
            if not isinstance(entry.resources.checks, dict):
                _fail(where, "resources.checks must map check names to blocks")
            for name, raw in entry.resources.checks.items():
                block = _read_block(
                    CheckResourcesFile, raw, f"{where}: resources.checks.{name}"
                )
                resources_checks[name] = _resources_block(
                    block, f"{here}checks.{name}."
                )

    return SignoffConfig(
        name=entry.name,
        desc=entry.desc,
        config_dir=config_dir,
        pnr_name=entry.pnr or None,
        pnr_suite_path=_resolve(entry.pnr_path) or None,
        gds=_resolve(entry.gds) or None,
        netlist=_resolve(entry.netlist) or None,
        top=entry.top or None,
        pdk_name=entry.pdk or None,
        checks=_names(entry.checks, f"{where}: checks"),
        advisory=_names(entry.advisory, f"{where}: advisory") or (),
        klayout=klayout,
        magic_flatglob=_strings(
            entry.magic.flatglob if entry.magic else None, f"{where}: magic.flatglob"
        ),
        lvs=entry.lvs,
        external=external,
        resources_base=resources_base,
        resources_checks=resources_checks,
        reglvl=entry.reglvl or 0,
        xfail=entry.xfail,
        xfail_strict=entry.xfail_strict,
        xfail_match=entry.xfail_match,
    )


@serde
class SignoffSuiteConfigFile:
    filetype: Literal["signoff_config"] = field(rename="rtl-buddy-filetype")
    runs: list[SignoffConfigFile]


class SignoffSuiteConfig:
    def __init__(self, path: str):
        self.path = path
        try:
            with open(path, "r") as f:
                raw = load_yaml(f.read(), path)
        except Exception as e:
            self._load_failed(e)
        reject_unknown_keys(
            find_unknown_entry_keys(
                raw.get("runs") if isinstance(raw, dict) else None,
                SIGNOFF_RUN_SPEC,
                kind="signoff run",
            ),
            path=path,
        )
        try:
            data = config_from_data(SignoffSuiteConfigFile, raw)
        except Exception as e:
            self._load_failed(e)
        config_dir = os.path.dirname(os.path.abspath(path))
        self.runs: dict[str, SignoffConfig] = {}
        for entry in data.runs:
            if entry.name in self.runs:
                raise FatalRtlBuddyError(
                    f"{path}: signoff run '{entry.name}' is defined twice"
                )
            self.runs[entry.name] = _initialise(entry, config_dir)

    def _load_failed(self, error: Exception) -> NoReturn:
        log_event(
            logger,
            logging.ERROR,
            "signoff_suite_config.load_failed",
            path=self.path,
            error=error,
        )
        raise FatalRtlBuddyError(f'failed to load "{self.path}"') from error

    def get_runs(self, name: str | None = None) -> list[SignoffConfig]:
        if name is not None:
            if name not in self.runs:
                raise FatalRtlBuddyError(
                    f"signoff run '{name}' not found in suite {self.path}; "
                    f"available: {', '.join(self.runs) or 'none'}"
                )
            return [self.runs[name]]
        return list(self.runs.values())

    def get_run_names(self) -> list[str]:
        return list(self.runs)

    def get_path(self) -> str:
        return self.path
