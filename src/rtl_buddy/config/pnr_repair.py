"""Timing-repair knobs of `rb pnr`: `post-cts-repair`, `global-route-repair` and `post-route-repair`, set on a P&R platform and overridden by a run field by field, and the run's `mode`.

A block is read in two steps. :func:`read_post_cts_repair`, :func:`read_global_route_repair` and :func:`read_post_route_repair` turn one level's YAML into a layer: the keys it writes, validated, with `null` kept as a value (skip that repair, or for `post-cts-repair` no margin), or `None` for a block written as `null` (off). :func:`resolve_post_cts_repair`, :func:`resolve_global_route_repair` and :func:`resolve_post_route_repair` merge the platform's layer and the run's into the repair the flow runs. When neither level writes a global-route repair, it is :data:`DEFAULT_GLOBAL_ROUTE_REPAIR`, the repair ORFS runs after global route. Rules about the whole block (it must repair something; several rounds need a margin) apply only there, to the merged block a run uses, so a platform may set part of a block that its runs complete.
"""

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from serde import field, serde

from ..errors import FatalRtlBuddyError
from .unknown_keys import KeySpec


class _Unset:
    """A key the YAML does not write, as opposed to one written as `null`."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _Unset()


class PnrMode(StrEnum):
    """A run's `mode`: `closure` runs the whole flow; `probe` skips timing repair and stops after global route."""

    CLOSURE = "closure"
    PROBE = "probe"


class Reroute(StrEnum):
    """How `global-route-repair` reroutes after repair: the changed nets only, or a fresh global route."""

    INCREMENTAL = "incremental"
    FULL = "full"


class PostRouteReroute(StrEnum):
    """How a `post-route-repair` round routes after repair: `eco` keeps the routed database and reroutes the nets the repair changed; `full` removes the detailed route and routes every net again."""

    ECO = "eco"
    FULL = "full"


# Every field is typed loosely with an `UNSET` default, so a key written as `null` differs from an absent one and the readers below name a bad value.
@serde
class RepairDesignFile:
    slew_margin: Any = field(rename="slew-margin", default=UNSET)
    cap_margin: Any = field(rename="cap-margin", default=UNSET)
    max_wire_length: Any = field(rename="max-wire-length", default=UNSET)


@serde
class WireRcFile:
    resistance: Any = UNSET
    capacitance: Any = UNSET
    layer: Any = UNSET


@serde
class PostRouteRepairDesignFile:
    slew_margin: Any = field(rename="slew-margin", default=UNSET)
    cap_margin: Any = field(rename="cap-margin", default=UNSET)
    max_wire_length: Any = field(rename="max-wire-length", default=UNSET)
    wire_rc: Any = field(rename="wire-rc", default=UNSET)
    after_timing: Any = field(rename="after-timing", default=UNSET)


@serde
class ElectricalRepairFile:
    slew_margin: Any = field(rename="slew-margin", default=UNSET)
    cap_margin: Any = field(rename="cap-margin", default=UNSET)


@serde
class PostCtsRepairFile:
    setup_margin: Any = field(rename="setup-margin", default=UNSET)
    hold_margin: Any = field(rename="hold-margin", default=UNSET)
    max_buffer_percent: Any = field(rename="max-buffer-percent", default=UNSET)


@serde
class GlobalRouteRepairFile:
    repair_design: Any = field(rename="repair-design", default=UNSET)
    setup_margin: Any = field(rename="setup-margin", default=UNSET)
    hold_margin: Any = field(rename="hold-margin", default=UNSET)
    max_buffer_percent: Any = field(rename="max-buffer-percent", default=UNSET)
    reroute: Any = UNSET


@serde
class PostRouteRepairFile:
    repair_design: Any = field(rename="repair-design", default=UNSET)
    setup_margin: Any = field(rename="setup-margin", default=UNSET)
    hold_margin: Any = field(rename="hold-margin", default=UNSET)
    max_buffer_percent: Any = field(rename="max-buffer-percent", default=UNSET)
    timing_wire_rc: Any = field(rename="timing-wire-rc", default=UNSET)
    rounds: Any = UNSET
    margin_step: Any = field(rename="margin-step", default=UNSET)
    reroute: Any = UNSET
    electrical_repair: Any = field(rename="electrical-repair", default=UNSET)


#: The keys of each block, for the unknown-key check.
POST_CTS_REPAIR_SPEC = KeySpec(PostCtsRepairFile)
GLOBAL_ROUTE_REPAIR_SPEC = KeySpec(
    GlobalRouteRepairFile, {"repair-design": KeySpec(RepairDesignFile)}
)
POST_ROUTE_REPAIR_SPEC = KeySpec(
    PostRouteRepairFile,
    {
        "repair-design": KeySpec(
            PostRouteRepairDesignFile, {"wire-rc": KeySpec(WireRcFile)}
        ),
        "electrical-repair": KeySpec(ElectricalRepairFile),
        "timing-wire-rc": KeySpec(WireRcFile),
    },
)


@dataclass(frozen=True)
class WireRc:
    """The signal wire RC a post-route repair estimates the nets it changes at: `resistance` (kohm/um) and `capacitance` (fF/um), or the RC `set_wire_rc -signal -layer` gives `layer`."""

    resistance: float | None = None
    capacitance: float | None = None
    layer: str | None = None


@dataclass(frozen=True)
class RepairDesign:
    """`repair_design` options; `None` leaves OpenROAD's default. `wire_rc` and `after_timing` are `post-route-repair`'s only."""

    slew_margin: float | None = None
    cap_margin: float | None = None
    max_wire_length: float | None = None
    wire_rc: WireRc | None = None
    after_timing: bool = False

    def option_values(self) -> dict[str, float]:
        """The `repair_design` options that are set, by option name."""
        return {
            name: value
            for name, value in (
                ("slew_margin", self.slew_margin),
                ("cap_margin", self.cap_margin),
                ("max_wire_length", self.max_wire_length),
            )
            if value is not None
        }

    def options(self) -> str:
        """The `repair_design` options, each with a leading space."""
        return "".join(
            f" -{name} {_fmt(value)}" for name, value in self.option_values().items()
        )


@dataclass(frozen=True)
class PostCtsRepair:
    """The margins of the post-CTS repair on placement parasitics, in ns; `None` (also for a zero margin) passes none. Which sides it repairs is `post-cts-setup-repair`'s. `max_buffer_percent` is the hold repair's `-max_buffer_percent`; `None` passes none."""

    setup_margin: float | None = None
    hold_margin: float | None = None
    max_buffer_percent: float | None = None


@dataclass(frozen=True)
class GlobalRouteRepair:
    """The repair after global route, on global-route parasitics. Margins are in ns; `None` skips that repair. `max_buffer_percent` is the hold repair's `-max_buffer_percent`; `None` passes none."""

    repair_design: RepairDesign | None = None
    setup_margin: float | None = None
    hold_margin: float | None = None
    max_buffer_percent: float | None = None
    reroute: Reroute = Reroute.INCREMENTAL


@dataclass(frozen=True)
class PostRouteRepair:
    """The repair rounds after detailed route, on extracted parasitics. Margins are in ns; `None` skips that repair. `electrical_repair` holds the `slew-margin` and `cap-margin` of the electrical round, or None when it does not run. `max_buffer_percent` is the hold repair's `-max_buffer_percent`; `None` passes none. `timing_wire_rc` is the signal wire RC of the `repair_timing` calls; `None` leaves them at `repair_design.wire_rc`, else the session's."""

    repair_design: RepairDesign | None = None
    setup_margin: float | None = None
    hold_margin: float | None = None
    max_buffer_percent: float | None = None
    timing_wire_rc: WireRc | None = None
    rounds: int = 1
    margin_step: float = 0.0
    reroute: PostRouteReroute = PostRouteReroute.ECO
    electrical_repair: RepairDesign | None = None

    def sides(self) -> tuple[str, ...]:
        """The timing sides the rounds repair, `setup` and `hold`, in that order: each whose margin is set."""
        return tuple(
            side
            for side, margin in (
                ("setup", self.setup_margin),
                ("hold", self.hold_margin),
            )
            if margin is not None
        )

    def electrical_design(self) -> RepairDesign | None:
        """The electrical round's `repair_design`: its margins, at `repair-design.wire-rc` when that is set, and again after timing repair when the block repairs a timing side."""
        if self.electrical_repair is None:
            return None
        wire_rc = self.repair_design.wire_rc if self.repair_design else None
        return RepairDesign(
            slew_margin=self.electrical_repair.slew_margin,
            cap_margin=self.electrical_repair.cap_margin,
            wire_rc=wire_rc,
            after_timing=bool(self.sides()),
        )

    def margins(self, round_: int) -> tuple[float | None, float | None]:
        """The setup and hold margins of round `round_` (from 1): each set margin plus `margin-step` for every earlier round."""
        step = self.margin_step * (round_ - 1)
        return tuple(
            None if m is None else round(m + step, 12)
            for m in (self.setup_margin, self.hold_margin)
        )


def _fmt(value: float) -> str:
    """A number as Tcl reads it, without float noise."""
    return f"{value:.10g}"


def _number(
    where: str,
    key: str,
    value,
    *,
    low: float,
    high: float | None = None,
    nullable: bool = True,
):
    """Return `value` as a float in [low, high], or raise naming `key` and, when `nullable`, that `null` is accepted too."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            pass
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < low
        or (high is not None and value > high)
    ):
        bound = f"from {low:g} to {high:g}" if high is not None else f">= {low:g}"
        alternative = " or null" if nullable else ""
        raise FatalRtlBuddyError(
            f"{where}.{key} must be a number {bound}{alternative}, got {value!r}"
        )
    return float(value)


def _block(where: str, raw, keys: dict):
    """Read one mapping into `{attr: value}`, `UNSET` for a key it does not write; `None` for `null`. Unknown keys were refused at load."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise FatalRtlBuddyError(
            f"{where} must be a mapping of {', '.join(keys)} or null, got {raw!r}"
        )
    return {attr: raw.get(key, UNSET) for key, attr in keys.items()}


_REPAIR_DESIGN_KEYS = {
    "slew-margin": "slew_margin",
    "cap-margin": "cap_margin",
    "max-wire-length": "max_wire_length",
}


_ELECTRICAL_REPAIR_KEYS = {
    "slew-margin": "slew_margin",
    "cap-margin": "cap_margin",
}


_POST_ROUTE_REPAIR_DESIGN_KEYS = {
    **_REPAIR_DESIGN_KEYS,
    "wire-rc": "wire_rc",
    "after-timing": "after_timing",
}


def _read_wire_rc(where: str, raw) -> WireRc:
    """Return a `wire-rc` mapping: `resistance` and `capacitance`, both positive, or `layer` alone."""
    block = _block(
        where,
        raw,
        {"resistance": "resistance", "capacitance": "capacitance", "layer": "layer"},
    )
    written = {k for k, v in block.items() if v is not UNSET}
    if written == {"layer"}:
        name = block["layer"]
        if not isinstance(name, str) or not name.strip():
            raise FatalRtlBuddyError(
                f"{where}.layer must be a routing layer name, got {name!r}"
            )
        return WireRc(layer=name.strip())
    if written == {"resistance", "capacitance"}:
        values = {}
        for key in ("resistance", "capacitance"):
            values[key] = _number(where, key, block[key], low=0.0, nullable=False)
            if values[key] == 0.0:
                raise FatalRtlBuddyError(
                    f"{where}.{key} must be a positive number, got {block[key]!r}"
                )
        return WireRc(**values)
    raise FatalRtlBuddyError(
        f"{where} must set resistance (kohm/um) and capacitance (fF/um), or layer "
        f"alone, got {raw!r}"
    )


def _read_repair_design(where: str, raw, keys: dict = _REPAIR_DESIGN_KEYS):
    block = _block(where, raw, keys)
    if block is None:
        return None
    layer = {}
    for key, attr in keys.items():
        value = block[attr]
        if value is UNSET:
            continue
        if value is None:
            layer[attr] = None
        elif attr == "wire_rc":
            layer[attr] = _read_wire_rc(f"{where}.wire-rc", value)
        elif attr == "after_timing":
            if not isinstance(value, bool):
                raise FatalRtlBuddyError(
                    f"{where}.after-timing must be true, false or null, got {value!r}"
                )
            layer[attr] = value
        elif attr == "max_wire_length":
            layer[attr] = _number(where, key, value, low=0.0)
            if layer[attr] == 0.0:
                raise FatalRtlBuddyError(
                    f"{where}.max-wire-length must be a positive length in microns "
                    "or null, got 0"
                )
        else:
            layer[attr] = _number(where, key, value, low=0.0, high=100.0)
    return layer


def read_placement_repair_design(where: str, raw):
    """Return one level's `placement.repair-design` as a layer: `UNSET` when absent, `None` when `null` (clears a lower level's), else the keys it writes, validated as the other `repair-design` blocks are."""
    if raw is UNSET:
        return UNSET
    return _read_repair_design(f"{where}: placement.repair-design", raw)


def resolve_placement_repair_design(layers) -> RepairDesign:
    """The place stage's `repair_design` options from `placement.repair-design` layers, lowest first: a later layer's keys win field by field and `None` drops the layers below it."""
    merged: dict = {}
    for layer in layers:
        if layer is UNSET:
            continue
        merged = {} if layer is None else {**merged, **layer}
    return RepairDesign(**merged)


def _read_margins(
    where: str, block: dict, design_keys: dict = _REPAIR_DESIGN_KEYS
) -> dict:
    layer = {}
    if block.get("repair_design", UNSET) is not UNSET:
        layer["repair_design"] = _read_repair_design(
            f"{where}.repair-design", block["repair_design"], design_keys
        )
    for key, attr in (("setup-margin", "setup_margin"), ("hold-margin", "hold_margin")):
        value = block[attr]
        if value is UNSET:
            continue
        layer[attr] = None if value is None else _number(where, key, value, low=0.0)
    value = block["max_buffer_percent"]
    if value is not UNSET:
        layer["max_buffer_percent"] = (
            None
            if value is None
            else _number(where, "max-buffer-percent", value, low=0.0, high=100.0)
        )
    return layer


_POST_CTS_KEYS = {
    "setup-margin": "setup_margin",
    "hold-margin": "hold_margin",
    "max-buffer-percent": "max_buffer_percent",
}
_GLOBAL_ROUTE_KEYS = {
    "repair-design": "repair_design",
    "setup-margin": "setup_margin",
    "hold-margin": "hold_margin",
    "max-buffer-percent": "max_buffer_percent",
    "reroute": "reroute",
}
_POST_ROUTE_KEYS = {
    "repair-design": "repair_design",
    "setup-margin": "setup_margin",
    "hold-margin": "hold_margin",
    "max-buffer-percent": "max_buffer_percent",
    "timing-wire-rc": "timing_wire_rc",
    "rounds": "rounds",
    "margin-step": "margin_step",
    "reroute": "reroute",
    "electrical-repair": "electrical_repair",
}


def read_post_cts_repair(where: str, raw):
    """Return one level's `post-cts-repair` as a layer: `UNSET` when absent, `None` when `null`, else the margins it writes, validated."""
    where = f"{where}: post-cts-repair"
    if raw is UNSET:
        return UNSET
    block = _block(where, raw, _POST_CTS_KEYS)
    if block is None:
        return None
    return _read_margins(where, block)


def read_global_route_repair(where: str, raw):
    """Return one level's `global-route-repair` as a layer: `UNSET` when absent, `None` when `null`, else the keys it writes, validated."""
    where = f"{where}: global-route-repair"
    if raw is UNSET:
        return UNSET
    block = _block(where, raw, _GLOBAL_ROUTE_KEYS)
    if block is None:
        return None
    layer = _read_margins(where, block)
    _read_reroute(where, block, layer, Reroute)
    return layer


def _read_reroute(where: str, block: dict, layer: dict, kind) -> None:
    """Add the block's `reroute`, one of `kind`'s values, to `layer` when written."""
    reroute = block["reroute"]
    if reroute is UNSET:
        return
    try:
        layer["reroute"] = kind(reroute)
    except ValueError:
        raise FatalRtlBuddyError(
            f"{where}.reroute must be one of "
            f"{', '.join(r.value for r in kind)}, got {reroute!r}"
        ) from None


def read_post_route_repair(where: str, raw):
    """Return one level's `post-route-repair` as a layer: `UNSET` when absent, `None` when `null`, else the keys it writes, validated."""
    where = f"{where}: post-route-repair"
    if raw is UNSET:
        return UNSET
    block = _block(where, raw, _POST_ROUTE_KEYS)
    if block is None:
        return None
    layer = _read_margins(where, block, _POST_ROUTE_REPAIR_DESIGN_KEYS)
    timing_rc = block["timing_wire_rc"]
    if timing_rc is not UNSET:
        layer["timing_wire_rc"] = (
            None
            if timing_rc is None
            else _read_wire_rc(f"{where}.timing-wire-rc", timing_rc)
        )
    rounds = block["rounds"]
    if rounds is not UNSET:
        if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
            raise FatalRtlBuddyError(
                f"{where}.rounds must be a positive integer, got {rounds!r}"
            )
        layer["rounds"] = rounds
    step = block["margin_step"]
    if step is not UNSET:
        if step is None:
            raise FatalRtlBuddyError(
                f"{where}.margin-step must be a number >= 0, got null"
            )
        layer["margin_step"] = _number(
            where, "margin-step", step, low=0.0, nullable=False
        )
    _read_reroute(where, block, layer, PostRouteReroute)
    if block["electrical_repair"] is not UNSET:
        layer["electrical_repair"] = _read_repair_design(
            f"{where}.electrical-repair",
            block["electrical_repair"],
            _ELECTRICAL_REPAIR_KEYS,
        )
    return layer


def _merge(layers) -> dict | None:
    """Merge layers, lowest first: a `None` layer turns the block off, a later layer's keys win field by field, `repair_design` and `electrical_repair` merging the same way. `HOLD_REPAIR_DROPPED` skips the hold repair, and turns the block off when that leaves nothing to repair."""
    merged = None
    for layer in layers:
        if layer is UNSET:
            continue
        if layer is HOLD_REPAIR_DROPPED:
            if merged is not None:
                merged = {**merged, "hold_margin": None}
                if (
                    merged.get("repair_design") is None
                    and merged.get("setup_margin") is None
                ):
                    merged = None
            continue
        if layer is None:
            merged = None
            continue
        merged = dict(merged or {})
        for attr, value in layer.items():
            if attr in ("repair_design", "electrical_repair") and value is not None:
                value = {**(merged.get(attr) or {}), **value}
            merged[attr] = value
    return merged


def _repairs(where: str, block: str, merged: dict) -> RepairDesign | None:
    design = merged.get("repair_design")
    if (
        design is None
        and merged.get("setup_margin") is None
        and merged.get("hold_margin") is None
    ):
        raise FatalRtlBuddyError(
            f"{where}: {block} repairs nothing: set repair-design, setup-margin or "
            f"hold-margin in the run's {block} or the platform's, or write "
            f"{block}: null to turn it off"
        )
    if design is None:
        return None
    # `after-timing: null` is off.
    return RepairDesign(
        **{k: v for k, v in design.items() if not (k == "after_timing" and v is None)}
    )


#: The global-route repair when neither the platform nor the run writes one: `repair_design`, then setup and hold `repair_timing` with no margin, as ORFS repairs after global route unless `SKIP_INCREMENTAL_REPAIR`.
DEFAULT_GLOBAL_ROUTE_REPAIR = {
    "repair_design": {},
    "setup_margin": 0.0,
    "hold_margin": 0.0,
}


def resolve_global_route_repair(where: str, layers) -> GlobalRouteRepair | None:
    """The global-route repair `layers` (platform first, then run) configure, or None when off; :data:`DEFAULT_GLOBAL_ROUTE_REPAIR`, less a run's dropped hold repair, when neither writes one."""
    if all(layer is UNSET or layer is HOLD_REPAIR_DROPPED for layer in layers):
        layers = [DEFAULT_GLOBAL_ROUTE_REPAIR, *layers]
    merged = _merge(layers)
    if merged is None:
        return None
    return GlobalRouteRepair(
        repair_design=_repairs(where, "global-route-repair", merged),
        setup_margin=merged.get("setup_margin"),
        hold_margin=merged.get("hold_margin"),
        max_buffer_percent=merged.get("max_buffer_percent"),
        reroute=merged.get("reroute", Reroute.INCREMENTAL),
    )


def resolve_post_cts_repair(layers) -> PostCtsRepair:
    """The post-CTS repair's margins `layers` (platform first, then run) set; a block turned off sets none. A zero margin is none: it passes no option, so the repair renders as without the block."""
    merged = _merge(layers) or {}
    return PostCtsRepair(
        setup_margin=merged.get("setup_margin") or None,
        hold_margin=merged.get("hold_margin") or None,
        max_buffer_percent=merged.get("max_buffer_percent"),
    )


def resolve_post_route_repair(where: str, layers) -> PostRouteRepair | None:
    """The post-route repair `layers` (platform first, then run) configure, or None when off.

    More than one round needs a setup or hold margin: the rounds stop when the sides they repair are met, and a block without either has no such side.
    """
    merged = _merge(layers)
    if merged is None:
        return None
    repair = PostRouteRepair(
        repair_design=_repairs(where, "post-route-repair", merged),
        setup_margin=merged.get("setup_margin"),
        hold_margin=merged.get("hold_margin"),
        max_buffer_percent=merged.get("max_buffer_percent"),
        timing_wire_rc=merged.get("timing_wire_rc"),
        rounds=merged.get("rounds", 1),
        margin_step=merged.get("margin_step", 0.0),
        reroute=merged.get("reroute", PostRouteReroute.ECO),
        electrical_repair=(
            None
            if merged.get("electrical_repair") is None
            else RepairDesign(**merged["electrical_repair"])
        ),
    )
    design = repair.repair_design
    if design is not None and design.after_timing and not repair.sides():
        raise FatalRtlBuddyError(
            f"{where}: post-route-repair.repair-design.after-timing runs "
            "repair_design again after timing repair, but the block sets no "
            "setup-margin or hold-margin"
        )
    if repair.timing_wire_rc is not None and not repair.sides():
        raise FatalRtlBuddyError(
            f"{where}: post-route-repair.timing-wire-rc sets the wire RC of the "
            "timing repair, but the block sets no setup-margin or hold-margin"
        )
    if repair.rounds > 1 and not repair.sides():
        raise FatalRtlBuddyError(
            f"{where}: post-route-repair.rounds is {repair.rounds}, but the block "
            "sets no setup-margin or hold-margin: the rounds stop once the sides "
            "they repair meet timing, so a repair-design-only block runs one round"
        )
    return repair


#: The layer `global-route-hold-repair: true` stands for: a hold-only repair with no margin.
HOLD_REPAIR_SHORTHAND = {"hold_margin": 0.0}


class _HoldRepairDropped:
    def __repr__(self) -> str:
        return "HOLD_REPAIR_DROPPED"


#: The layer a run's `global-route-hold-repair: false` stands for: no hold repair after global route.
HOLD_REPAIR_DROPPED: Any = _HoldRepairDropped()


def read_hold_repair_shorthand(where: str, shorthand: bool | None, block):
    """Return a run's global-route repair layer from its `global-route-hold-repair` and `global-route-repair` (already read); refuse both together."""
    if shorthand is None:
        return block
    if block is not UNSET:
        raise FatalRtlBuddyError(
            f"{where}: set either global-route-hold-repair or "
            "global-route-repair, not both (global-route-hold-repair: true "
            "is global-route-repair: {hold-margin: 0})"
        )
    return dict(HOLD_REPAIR_SHORTHAND) if shorthand else HOLD_REPAIR_DROPPED


#: The most `repair_timing -setup` calls a setup repair makes when neither the platform nor the run sets `setup-repair-calls`.
DEFAULT_SETUP_REPAIR_CALLS = 3


def read_setup_repair_calls(where: str, value) -> int | None:
    """Return a level's `setup-repair-calls`, a positive integer, or None when unset."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise FatalRtlBuddyError(
            f"{where}: setup-repair-calls must be a positive integer, got {value!r}"
        )
    return value


def read_mode(where: str, value) -> PnrMode:
    """Return a run's `mode`, default `closure`."""
    if value is None:
        return PnrMode.CLOSURE
    try:
        return PnrMode(value)
    except ValueError:
        raise FatalRtlBuddyError(
            f"{where}: mode must be one of {', '.join(m.value for m in PnrMode)}, "
            f"got {value!r}"
        ) from None
