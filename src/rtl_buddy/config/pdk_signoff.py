"""The `signoff-tools:` and `sim-models:` blocks of a `cfg-pdks` entry.

`signoff-tools:` names the decks and setup files `rb signoff` runs on a layout: KLayout runsets by name, Magic's rc file for DRC and extraction, and Netgen's LVS setup. `sim-models:` names the cell models and defines a gate-level test compiles a netlist with.
"""

import os
import re
from dataclasses import dataclass, field as dc_field

from serde import field, serde

from ..errors import FatalRtlBuddyError
from .model import define_value_text, validate_define_map
from .unknown_keys import KeySpec, find_unknown_keys

#: A KLayout deck name, a check name and an external check name: one path segment, no spaces.
CHECK_NAME_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")

#: `extract unique` options of Magic; `none` leaves nets with one label name joined.
EXTRACT_UNIQUE = ("all", "notopports", "noports", "none")


@serde
class KlayoutDeckFile:
    runset: str = ""
    # `-rd name=value` pairs passed to the runset; typed loosely so a bad value is named.
    defines: dict | None = None
    # The define that receives the CPU count the check runs with, as `-rd <name>=<cpus>`.
    cpus_define: str | None = field(rename="cpus-define", default=None)


@serde
class MagicSignoffFile:
    rcfile: str = ""
    # Optional tech file passed with `-T`; unset leaves the rc file to load it.
    tech: str = ""
    drc_style: str | None = field(rename="drc-style", default=None)
    # `gds flatglob` patterns applied before the DRC reads the layout.
    flatglob: list | None = None


@serde
class LvsSignoffFile:
    # Netgen setup file for the process.
    setup: str = ""
    # Cell SPICE netlists: Magic reads them for port order, Netgen for the cells' contents.
    spice: str | list[str] = ""
    extract_unique: str | None = field(rename="extract-unique", default=None)
    abstract_cells: list | None = field(rename="abstract-cells", default=None)
    flatten_cells: list | None = field(rename="flatten-cells", default=None)
    ignore_cells: list | None = field(rename="ignore-cells", default=None)
    short_resistor: bool | None = field(rename="short-resistor", default=None)


@serde
class PdkSignoffFile:
    # Environment every sign-off tool runs with, such as the variables a Magic rc file reads.
    env: dict | None = None
    # Deck name -> `KlayoutDeckFile` block; each deck is the check `klayout-<name>`.
    klayout: dict | None = None
    magic: MagicSignoffFile | None = None
    lvs: LvsSignoffFile | None = None


@serde
class PdkSimModelsFile:
    # Verilog models of the cells a netlist instantiates, compiled before it.
    files: str | list[str] = ""
    # `+define+` macros the models need; a null value defines the name alone.
    defines: dict | None = None
    # Further defines for a netlist with supply pins.
    power_defines: dict | None = field(rename="power-defines", default=None)


SIGNOFF_SPEC = KeySpec(
    PdkSignoffFile,
    {"magic": KeySpec(MagicSignoffFile), "lvs": KeySpec(LvsSignoffFile)},
)
SIM_MODELS_SPEC = KeySpec(PdkSimModelsFile)


@dataclass(frozen=True)
class KlayoutDeck:
    name: str
    runset: str
    defines: dict[str, str] = dc_field(default_factory=dict)
    cpus_define: str | None = None


@dataclass(frozen=True)
class MagicSetup:
    rcfile: str
    tech: str = ""
    drc_style: str = "drc(full)"
    flatglob: tuple[str, ...] = ()


@dataclass(frozen=True)
class LvsSetup:
    setup: str
    spice: tuple[str, ...] = ()
    extract_unique: str = "all"
    abstract_cells: tuple[str, ...] = ()
    flatten_cells: tuple[str, ...] = ()
    ignore_cells: tuple[str, ...] = ()
    short_resistor: bool = False


@dataclass(frozen=True)
class PdkSignoff:
    """A PDK's resolved `signoff-tools:` block; paths are absolute."""

    env: dict[str, str] = dc_field(default_factory=dict)
    klayout: dict[str, KlayoutDeck] = dc_field(default_factory=dict)
    magic: MagicSetup | None = None
    lvs: LvsSetup | None = None


@dataclass(frozen=True)
class SimModels:
    """A PDK's resolved `sim-models:` block; paths are absolute and defines rendered."""

    files: tuple[str, ...] = ()
    defines: tuple[tuple[str, str | None], ...] = ()
    power_defines: tuple[tuple[str, str | None], ...] = ()


def _paths(value, resolve) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value] if value else []
    return tuple(resolve(p) for p in value if p)


def _strings(value, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or any(
        not isinstance(v, str) or not v for v in value
    ):
        raise FatalRtlBuddyError(f"{where} must be a list of strings, got {value!r}")
    return tuple(value)


def define_text(value) -> str | None:
    """A define value as a tool takes it: booleans `1`/`0`, null as `None` (the name alone)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def validate_defines(value, where: str) -> dict[str, str | None]:
    """A `defines:` mapping of names to scalars, rendered as text; `None` (YAML null) stays `None`."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise FatalRtlBuddyError(f"{where} must be a mapping, got {value!r}")
    out = {}
    for key, raw in value.items():
        if not isinstance(key, str) or not key or any(c.isspace() for c in key):
            raise FatalRtlBuddyError(f"{where}: {key!r} is not a define name")
        if raw is not None and not isinstance(raw, (str, int, float, bool)):
            raise FatalRtlBuddyError(
                f"{where}.{key} must be a string, number, boolean or null, got {raw!r}"
            )
        out[key] = define_text(raw)
    return out


def _check_name(name, where: str) -> str:
    if not isinstance(name, str) or not CHECK_NAME_RE.match(name):
        raise FatalRtlBuddyError(
            f"{where}: {name!r} is not a usable name; use letters, digits, "
            "underscore, dot or hyphen"
        )
    return name


def extract_unique(value, where: str) -> str | None:
    if value is None:
        return None
    if value not in EXTRACT_UNIQUE:
        raise FatalRtlBuddyError(
            f"{where} must be one of {', '.join(EXTRACT_UNIQUE)}, got {value!r}"
        )
    return value


def read_klayout_deck(raw, where: str):
    """One `klayout.<deck>` block as written, with its keys checked."""
    from .yaml_loader import config_from_data

    if not isinstance(raw, dict):
        raise FatalRtlBuddyError(
            f"{where} must be a block of runset, defines and cpus-define, got {raw!r}"
        )
    unknown = find_unknown_keys(raw, KeySpec(KlayoutDeckFile), label=where)
    if unknown:
        raise FatalRtlBuddyError("\n".join(u.message() for u in unknown))
    return config_from_data(KlayoutDeckFile, raw)


def resolve_pdk_signoff(
    cfg: PdkSignoffFile | None, pdk: str, cfg_dir: str
) -> PdkSignoff | None:
    """Validate a PDK's `signoff-tools:` block and resolve its paths against `cfg_dir`."""
    if cfg is None:
        return None
    where = f"PDK '{pdk}': signoff-tools"

    def _resolve(p: str) -> str:
        return os.path.normpath(os.path.join(cfg_dir, p))

    env = {}
    if cfg.env is not None:
        if not isinstance(cfg.env, dict):
            raise FatalRtlBuddyError(f"{where}.env must be a mapping")
        for key, value in cfg.env.items():
            if not isinstance(key, str) or not isinstance(value, (str, int, float)):
                raise FatalRtlBuddyError(
                    f"{where}.env.{key} must be a string value, got {value!r}"
                )
            env[key] = str(value)
    decks = {}
    if cfg.klayout is not None:
        if not isinstance(cfg.klayout, dict):
            raise FatalRtlBuddyError(
                f"{where}.klayout must map deck names to runset blocks"
            )
        for name, raw in cfg.klayout.items():
            here = f"{where}.klayout.{name}"
            _check_name(name, f"{where}.klayout")
            deck = read_klayout_deck(raw, here)
            if not deck.runset:
                raise FatalRtlBuddyError(f"{here}: runset is required")
            decks[name] = KlayoutDeck(
                name=name,
                runset=_resolve(deck.runset),
                defines=validate_defines(deck.defines, f"{here}.defines"),
                cpus_define=deck.cpus_define or None,
            )
    magic = None
    if cfg.magic is not None:
        if not cfg.magic.rcfile:
            raise FatalRtlBuddyError(f"{where}.magic: rcfile is required")
        magic = MagicSetup(
            rcfile=_resolve(cfg.magic.rcfile),
            tech=_resolve(cfg.magic.tech) if cfg.magic.tech else "",
            drc_style=cfg.magic.drc_style or "drc(full)",
            flatglob=_strings(cfg.magic.flatglob, f"{where}.magic.flatglob"),
        )
    lvs = None
    if cfg.lvs is not None:
        if not cfg.lvs.setup:
            raise FatalRtlBuddyError(f"{where}.lvs: setup is required")
        lvs = LvsSetup(
            setup=_resolve(cfg.lvs.setup),
            spice=_paths(cfg.lvs.spice, _resolve),
            extract_unique=extract_unique(
                cfg.lvs.extract_unique, f"{where}.lvs.extract-unique"
            )
            or "all",
            abstract_cells=_strings(
                cfg.lvs.abstract_cells, f"{where}.lvs.abstract-cells"
            ),
            flatten_cells=_strings(cfg.lvs.flatten_cells, f"{where}.lvs.flatten-cells"),
            ignore_cells=_strings(cfg.lvs.ignore_cells, f"{where}.lvs.ignore-cells"),
            short_resistor=bool(cfg.lvs.short_resistor),
        )
    return PdkSignoff(env=env, klayout=decks, magic=magic, lvs=lvs)


def resolve_sim_models(
    cfg: PdkSimModelsFile | None, pdk: str, cfg_dir: str
) -> SimModels | None:
    """Validate a PDK's `sim-models:` block and resolve its files against `cfg_dir`."""
    if cfg is None:
        return None
    where = f"PDK '{pdk}': sim-models"

    def _resolve(p: str) -> str:
        return os.path.normpath(os.path.join(cfg_dir, p))

    files = _paths(cfg.files, _resolve)
    if not files:
        raise FatalRtlBuddyError(f"{where}: files names no model")
    return SimModels(
        files=files,
        defines=_sim_defines(cfg.defines, f"{where}.defines:"),
        power_defines=_sim_defines(cfg.power_defines, f"{where}.power-defines:"),
    )


def _sim_defines(value, prefix: str) -> tuple[tuple[str, str | None], ...]:
    """`+define+` macros, held to a model's `defines:` rules so each stays one filelist word."""
    if value is None:
        return ()
    validate_define_map(value, prefix)
    return tuple((k, define_value_text(v)) for k, v in value.items())
