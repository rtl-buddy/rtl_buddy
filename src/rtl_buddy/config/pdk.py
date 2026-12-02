import logging
import os
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from serde import serde, field

from ..errors import FatalRtlBuddyError
from .pdk_signoff import (
    SIGNOFF_SPEC,
    SIM_MODELS_SPEC,
    PdkSignoff,
    PdkSignoffFile,
    PdkSimModelsFile,
    SimModels,
    resolve_pdk_signoff,
    resolve_sim_models,
)
from .pnr_pad_ring import (
    PDK_PAD_RING_SPEC,
    PdkPadRing,
    PdkPadRingFile,
    load_pdk_pad_ring,
)
from .pnr_repair import UNSET, RepairDesignFile, read_placement_repair_design
from .unknown_keys import KeySpec

logger = logging.getLogger(__name__)


def _as_path_list(value: str | list[str]) -> list[str]:
    """A path-valued key as a list, given a string or a list.

    Paths are never split on whitespace. Empty entries are dropped, since the default `""` means not configured.
    """
    if isinstance(value, str):
        return [value] if value else []
    return [p for p in value if p]


@serde
class PdkPinLayersFile:
    # `place_pins` has no default layers, so `rb pnr` needs both.
    horizontal: str | None = None
    vertical: str | None = None


#: Placement defaults used when neither the PDK nor the P&R platform sets a value: `global_placement`'s own.
DEFAULT_PLACEMENT_DENSITY = 0.7
DEFAULT_PLACEMENT_PADDING = 0

#: Standard-cell keep-out in microns around each placed macro; 0 places no blockage.
#: Without a keep-out, cells abut the macro and the detailed router reports Metal Spacing violations at the shared edge;
#: the rows `cut_rows` cuts around each macro when no `tapcell-tcl` is set are one.
DEFAULT_PLACEMENT_MACRO_CELL_HALO = 0.0

#: Distance in microns from each constant-driven load to the tie cell `repair_tie_fanout` gives it.
DEFAULT_PLACEMENT_TIE_SEPARATION = 0.0


class RotatedMacroFootprint(StrEnum):
    """How the flow keeps OpenROAD's default legalizer from evicting cells around a macro rotated by 90 degrees (OpenROAD#11735).

    The legalizer reserves such a macro's unrotated footprint. ``BLOCK`` keeps global placement out of that footprint with a global-placement-only hard blockage; ``DIAMOND_LEGALIZER`` passes `-use_diamond_legalizer` to every `detailed_placement`; ``NONE`` does neither.
    """

    BLOCK = "block"
    DIAMOND_LEGALIZER = "diamond-legalizer"
    NONE = "none"


DEFAULT_ROTATED_MACRO_FOOTPRINT = RotatedMacroFootprint.BLOCK


class Legalizer(StrEnum):
    """The engine `detailed_placement` legalizes with: OpenROAD 26Q4's default negotiation, or diamond search (`-use_diamond_legalizer`)."""

    NEGOTIATION = "negotiation"
    DIAMOND = "diamond"


#: The flow stages whose rb steps run `detailed_placement`, which `placement.legalizer` can name.
LEGALIZER_STAGES = ("place", "cts", "global_route", "post_route_repair")


#: Fraction of a macro pin's limit `placement.macro-pin-limits` keeps in hand when `margin` is unset.
DEFAULT_MACRO_PIN_LIMIT_MARGIN = 0.05


@serde
class MacroPinLimitsFile:
    """`placement.macro-pin-limits`: buffer macro pins over their Liberty max-slew or max-capacitance limit.

    `buffers` are the candidate buffer cells, weakest first; `margin` is the fraction of each limit kept in hand, and `capacitance-margin`, when set, replaces it for max-capacitance checks. Typed loosely so `validate_placement` names a bad value.
    """

    buffers: str | list | None = None
    margin: float | int | str | None = None
    capacitance_margin: float | int | str | None = field(
        rename="capacitance-margin", default=None
    )


@serde
class PlacementFile:
    """Global-placement and macro-placement tuning as written in YAML.

    Unset fields are `None`, so a P&R platform can override one and inherit the rest from the PDK.
    """

    density: float | None = None
    padding: int | None = None
    # RTL-MP `-min_channel_size`: one number or [width, height] in microns, typed loosely so `validate_placement` names a bad value. `UNSET` inherits; `null` clears a channel a lower level sets.
    macro_channel: Any = field(rename="macro-channel", default=UNSET)
    # RTL-MP `-pin_aware_channels` with a channel; `None` inherits, unset means on.
    macro_pin_aware_channels: bool | None = field(
        rename="macro-pin-aware-channels", default=None
    )
    macro_cell_halo: float | None = field(rename="macro-cell-halo", default=None)
    tie_separation: float | None = field(rename="tie-separation", default=None)
    # `global_placement -reference_hpwl`; `None` leaves the placer's own reference.
    reference_hpwl: float | None = field(rename="reference-hpwl", default=None)
    # `global_placement -routability_driven` / `-routability_use_grt`; `None` inherits, unset means off.
    routability_driven: bool | None = field(rename="routability-driven", default=None)
    routability_use_grt: bool | None = field(rename="routability-use-grt", default=None)
    # `global_placement -timing_driven`; `None` inherits, unset means off.
    timing_driven: bool | None = field(rename="timing-driven", default=None)
    # `block`, `diamond-legalizer` or `none`; `None` inherits, unset means `block`.
    rotated_macro_footprint: str | None = field(
        rename="rotated-macro-footprint", default=None
    )
    # One `Legalizer` for every stage or a mapping from stage to one, read by `_legalizer`; `None` inherits, and a level's value replaces a lower one's whole.
    legalizer: Any = None
    # Opt-in macro pin repair on the legalized post-`repair_design` placement; `None` inherits, unset means off. A block replaces a lower level's whole.
    macro_pin_limits: MacroPinLimitsFile | None = field(
        rename="macro-pin-limits", default=None
    )
    # `improve_placement` and `optimize_mirroring` after the placement stage's legalization, as ORFS runs them; `None` inherits, unset means on.
    improve_placement: bool | None = field(rename="improve-placement", default=None)
    optimize_mirroring: bool | None = field(rename="optimize-mirroring", default=None)
    # The place stage's `repair_design` options, read by `read_placement_repair_design`: `UNSET` inherits, `null` clears a lower level's, and a mapping overrides it field by field.
    repair_design: Any = field(rename="repair-design", default=UNSET)


PLACEMENT_SPEC = KeySpec(
    PlacementFile,
    {
        "macro-pin-limits": KeySpec(MacroPinLimitsFile),
        "repair-design": KeySpec(RepairDesignFile),
    },
    removed={
        "macro-halo": "set placement.macro-channel to twice the halo "
        "(macro-halo: 20 is macro-channel: 40), RTL-MP's minimum channel "
        "between macros and from the core edge",
    },
)


def _validate_macro_pin_limits(
    limits: MacroPinLimitsFile | None, where: str
) -> MacroPinLimitsFile | None:
    """Check `placement.macro-pin-limits`; the result has a list of cell names and float margins, `capacitance-margin` defaulting to `margin`."""
    if limits is None:
        return None
    key = f"{where}: placement.macro-pin-limits"
    buffers = limits.buffers
    if not isinstance(buffers, list) or not buffers:
        raise FatalRtlBuddyError(
            f"{key}.buffers must be a non-empty list of buffer cell names, "
            f"weakest first, got {buffers!r}"
        )
    for cell in buffers:
        if not isinstance(cell, str) or len(cell.split()) != 1:
            raise FatalRtlBuddyError(
                f"{key}.buffers entries must be single cell names, got {cell!r}"
            )
        # Spliced unquoted into a Tcl list.
        bad = sorted(set(cell) & _TCL_METACHARACTERS)
        if bad:
            raise FatalRtlBuddyError(
                f"{key}.buffers entry {cell!r} contains {' '.join(bad)}"
            )
    if len(set(buffers)) != len(buffers):
        raise FatalRtlBuddyError(f"{key}.buffers repeats a cell")
    margin = _margin(
        f"{key}.margin",
        DEFAULT_MACRO_PIN_LIMIT_MARGIN if limits.margin is None else limits.margin,
    )
    capacitance_margin = (
        margin
        if limits.capacitance_margin is None
        else _margin(f"{key}.capacitance-margin", limits.capacitance_margin)
    )
    return MacroPinLimitsFile(
        buffers=list(buffers), margin=margin, capacitance_margin=capacitance_margin
    )


def _margin(key: str, value) -> float:
    """A fraction of a limit: a number from 0 up to but not including 1."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FatalRtlBuddyError(
            f"{key} must be a number from 0 up to but not including 1, got {value!r}"
        )
    if not 0.0 <= float(value) < 1.0:
        raise FatalRtlBuddyError(f"{key} must be >= 0 and < 1, got {value}")
    return float(value)


def validate_placement(placement: PlacementFile, where: str) -> PlacementFile:
    """Range-check a `placement:` block; ``where`` names it in errors.

    The `bool` guard exists because pyserde's `int` accepts `padding: true`.
    """
    density = placement.density
    if density is not None:
        density = float(density)
        if not 0.0 < density <= 1.0:
            raise FatalRtlBuddyError(
                f"{where}: placement.density must be > 0 and <= 1, got {density}"
            )
    padding = placement.padding
    if padding is not None:
        if isinstance(padding, bool):
            raise FatalRtlBuddyError(
                f"{where}: placement.padding must be a non-negative integer, "
                f"got {padding!r}"
            )
        if padding < 0:
            raise FatalRtlBuddyError(
                f"{where}: placement.padding must be >= 0, got {padding}"
            )
    macro_channel = _macro_channel(placement.macro_channel, where)
    macro_cell_halo = placement.macro_cell_halo
    if macro_cell_halo is not None:
        macro_cell_halo = float(macro_cell_halo)
        if not 0.0 <= macro_cell_halo < float("inf"):
            raise FatalRtlBuddyError(
                f"{where}: placement.macro-cell-halo must be >= 0, "
                f"got {macro_cell_halo}"
            )
    tie_separation = placement.tie_separation
    if tie_separation is not None:
        tie_separation = float(tie_separation)
        if not 0.0 <= tie_separation < float("inf"):
            raise FatalRtlBuddyError(
                f"{where}: placement.tie-separation must be >= 0, got {tie_separation}"
            )
    reference_hpwl = placement.reference_hpwl
    if reference_hpwl is not None:
        if not 0.0 < float(reference_hpwl) < float("inf"):
            raise FatalRtlBuddyError(
                f"{where}: placement.reference-hpwl must be a positive number, "
                f"got {reference_hpwl!r}"
            )
        reference_hpwl = float(reference_hpwl)
    rotated = placement.rotated_macro_footprint
    if rotated is not None:
        try:
            rotated = RotatedMacroFootprint(rotated).value
        except ValueError:
            raise FatalRtlBuddyError(
                f"{where}: placement.rotated-macro-footprint must be one of "
                f"{', '.join(r.value for r in RotatedMacroFootprint)}, got {rotated!r}"
            ) from None
    return PlacementFile(
        density=density,
        padding=padding,
        macro_channel=macro_channel,
        macro_pin_aware_channels=_optional_bool(
            placement.macro_pin_aware_channels,
            f"{where}: placement.macro-pin-aware-channels",
        ),
        macro_cell_halo=macro_cell_halo,
        tie_separation=tie_separation,
        reference_hpwl=reference_hpwl,
        routability_driven=placement.routability_driven,
        routability_use_grt=placement.routability_use_grt,
        timing_driven=placement.timing_driven,
        rotated_macro_footprint=rotated,
        legalizer=_legalizer(placement.legalizer, where),
        macro_pin_limits=_validate_macro_pin_limits(placement.macro_pin_limits, where),
        improve_placement=_optional_bool(
            placement.improve_placement, f"{where}: placement.improve-placement"
        ),
        optimize_mirroring=_optional_bool(
            placement.optimize_mirroring, f"{where}: placement.optimize-mirroring"
        ),
        repair_design=read_placement_repair_design(where, placement.repair_design),
    )


def _legalizer(value, where: str) -> dict[str, str] | None:
    """`placement.legalizer` as a mapping from stage to engine: one engine stands for every stage in `LEGALIZER_STAGES`, and a stage a mapping leaves out has none. `None` passes through."""
    if value is None:
        return None
    key = f"{where}: placement.legalizer"
    engines = ", ".join(e.value for e in Legalizer)
    if isinstance(value, str):
        value = dict.fromkeys(LEGALIZER_STAGES, value)
    if not isinstance(value, dict):
        raise FatalRtlBuddyError(
            f"{key} must be one of {engines}, or a mapping from stage to one, "
            f"got {value!r}"
        )
    for stage, engine in value.items():
        if stage not in LEGALIZER_STAGES:
            raise FatalRtlBuddyError(
                f"{key} names {stage!r}, not a stage that runs detailed_placement: "
                f"{', '.join(LEGALIZER_STAGES)}"
            )
        if engine not in tuple(Legalizer):
            raise FatalRtlBuddyError(
                f"{key}.{stage} must be one of {engines}, got {engine!r}"
            )
    return {stage: value[stage] for stage in LEGALIZER_STAGES if stage in value}


def _macro_channel(value, where: str) -> Any:
    """`placement.macro-channel` as [width, height] in microns, one number being both; `UNSET` and `None` (written `null`) pass through."""
    if value is None or value is UNSET:
        return value
    pair = value if isinstance(value, list) else [value]
    if len(pair) == 1:
        pair = pair * 2
    if len(pair) != 2 or not all(
        not isinstance(v, bool)
        and isinstance(v, (int, float))
        and 0.0 <= v < float("inf")
        for v in pair
    ):
        raise FatalRtlBuddyError(
            f"{where}: placement.macro-channel must be a number >= 0 or a "
            f"[width, height] pair of them in microns, got {value!r}"
        )
    return [float(v) for v in pair]


def _optional_bool(value, where: str) -> bool | None:
    if value is not None and not isinstance(value, bool):
        raise FatalRtlBuddyError(f"{where} must be true or false, got {value!r}")
    return value


_TCL_METACHARACTERS = frozenset('[]{}$"\\;')


def _validate_dont_use_cells(
    cells: list[str], where: str, key: str = "dont-use-cells"
) -> list[str]:
    """Check a `dont-use-cells:` list, or another list of cell patterns named `key`; ``where`` names it in errors.

    Each entry becomes one Tcl list element and one Yosys `-dont_use` argument, so whitespace would split it into two patterns.
    """
    validated = []
    for cell in cells:
        if not isinstance(cell, str) or not cell.strip():
            raise FatalRtlBuddyError(
                f"{where}: {key} entries must be non-empty cell-name "
                f"patterns, got {cell!r}"
            )
        if len(cell.split()) > 1:
            raise FatalRtlBuddyError(
                f"{where}: {key} entry {cell!r} contains whitespace; "
                "write one pattern per list entry"
            )
        # Spliced unquoted into a Tcl `[list ...]`: a metacharacter would be executed, not matched.
        bad = sorted(set(cell) & _TCL_METACHARACTERS)
        if bad:
            raise FatalRtlBuddyError(
                f"{where}: {key} entry {cell!r} contains "
                f"{' '.join(bad)}; patterns support only the `*` and `?` "
                "wildcards"
            )
        validated.append(cell)
    return validated


@serde
class GdsScriptFile:
    """`seal-ring:` or `metal-fill:` of a `cfg-pdks` entry: a KLayout script that rewrites the streamed GDS, and the `-rd` defines it takes. Typed loosely so `_load_gds_script` names a bad value."""

    script: Any = None
    defines: Any = None


@dataclass(frozen=True)
class GdsScript:
    """A KLayout script that reads the GDS `input` and writes `output`, given the die size and `defines`."""

    script: str
    defines: tuple[tuple[str, str], ...] = ()


#: The `-rd` defines `rb pnr` gives every `seal-ring` and `metal-fill` script.
GDS_SCRIPT_RESERVED_DEFINES = ("input", "output", "die_width", "die_height")


def _load_gds_script(
    pdk: str, key: str, entry: GdsScriptFile | None, resolve
) -> GdsScript | None:
    if entry is None:
        return None
    where = f"PDK '{pdk}': {key}"
    if not isinstance(entry.script, str) or not entry.script:
        raise FatalRtlBuddyError(f"{where}.script must name a KLayout script")
    defines = entry.defines if entry.defines is not None else {}
    if not isinstance(defines, dict):
        raise FatalRtlBuddyError(
            f"{where}.defines must map a name to a value, got {defines!r}"
        )
    pairs = []
    for name, value in defines.items():
        if not isinstance(name, str) or not name.isidentifier():
            raise FatalRtlBuddyError(
                f"{where}.defines key {name!r} must be a script variable name"
            )
        if name in GDS_SCRIPT_RESERVED_DEFINES:
            raise FatalRtlBuddyError(
                f"{where}.defines sets {name}, which rb pnr sets itself"
            )
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif isinstance(value, (int, float, str)):
            value = str(value)
        else:
            raise FatalRtlBuddyError(
                f"{where}.defines.{name} must be a string, number or boolean, "
                f"got {value!r}"
            )
        pairs.append((name, value))
    return GdsScript(script=resolve(entry.script), defines=tuple(pairs))


def merge_dont_use_cells(pdk_cells: list[str], platform_cells: list[str]) -> list[str]:
    """A platform's `dont-use-cells` appended to its PDK's, duplicates removed.

    A platform can only add exclusions. The PDK's entries come first.
    """
    return list(dict.fromkeys([*pdk_cells, *platform_cells]))


@serde
class PdkConfigFile:
    name: str
    site: str = ""
    # Each corner is one Liberty path or a list of them (cell libraries split across files).
    corners: dict[str, str | list[str]] = field(default_factory=dict)
    tech_lef: str = field(rename="tech-lef", default="")
    # Each is one path or a list of paths, read in order.
    macro_lef: str | list[str] = field(rename="macro-lef", default="")
    cell_gds: str | list[str] = field(rename="cell-gds", default="")
    klayout_tech: str = field(rename="klayout-tech", default="")
    klayout_props: str = field(rename="klayout-props", default="")
    tie_hi: str = field(rename="tie-hi", default="")
    tie_lo: str = field(rename="tie-lo", default="")
    fill_cells: list[str] = field(rename="fill-cells", default_factory=list)
    pin_layers: PdkPinLayersFile = field(
        rename="pin-layers", default_factory=PdkPinLayersFile
    )
    placement: PlacementFile = field(default_factory=PlacementFile)
    # Cell patterns that `rb synth` and `rb pnr` must not map to or repair with.
    dont_use_cells: list[str] = field(rename="dont-use-cells", default_factory=list)
    # `-match_cell_footprint` on every `repair_design` and `repair_timing` of `rb pnr`, as ORFS's `MATCH_CELL_FOOTPRINT`; `None` leaves it to the platform, unset means off.
    match_cell_footprint: bool | None = field(
        rename="match-cell-footprint", default=None
    )
    # Tcl snippet defining the power grid; the flow sources it and calls `pdngen`.
    pdn_config: str = field(rename="pdn-config", default="")
    # OpenRCX rules file. When set, `rb pnr` writes `<top>.routed.spef`, which `rb power` with `netlist-source: pnr` reads.
    rcx_rules: str = field(rename="rcx-rules", default="")
    # Platform Tcl hooks (ORFS `MAKE_TRACKS`, `SET_RC_TCL`, `TAPCELL_TCL`, `PLATFORM_TCL`); `rb pnr` sources each where ORFS does.
    tracks_tcl: str = field(rename="tracks-tcl", default="")
    layer_rc_tcl: str = field(rename="layer-rc-tcl", default="")
    tapcell_tcl: str = field(rename="tapcell-tcl", default="")
    platform_tcl: str = field(rename="platform-tcl", default="")
    # Decks and setup files `rb signoff` runs; see `pdk_signoff`.
    signoff_tools: PdkSignoffFile | None = field(rename="signoff-tools", default=None)
    # Cell models a gate-level test compiles a netlist with.
    sim_models: PdkSimModelsFile | None = field(rename="sim-models", default=None)
    # Pad ring cells and geometry, for runs with `floorplan.pad-ring`.
    pad_ring: PdkPadRingFile | None = field(rename="pad-ring", default=None)
    # KLayout scripts run on the streamed GDS when a run sets `seal-ring` or `metal-fill`.
    seal_ring: GdsScriptFile | None = field(rename="seal-ring", default=None)
    metal_fill: GdsScriptFile | None = field(rename="metal-fill", default=None)
    # KLayout LEF/DEF layer map for stream-out, for a technology file that names none.
    klayout_layer_map: str = field(rename="klayout-layer-map", default="")


#: The keys of one `cfg-pdks` entry, for the unknown-key check.
PDK_SPEC = KeySpec(
    PdkConfigFile,
    {
        "pin-layers": KeySpec(PdkPinLayersFile),
        "placement": PLACEMENT_SPEC,
        "signoff-tools": SIGNOFF_SPEC,
        "sim-models": SIM_MODELS_SPEC,
        "pad-ring": PDK_PAD_RING_SPEC,
        "seal-ring": KeySpec(GdsScriptFile),
        "metal-fill": KeySpec(GdsScriptFile),
    },
)


class PdkConfig:
    def __init__(self, cfg: PdkConfigFile, root_cfg_path: str):
        cfg_dir = os.path.dirname(root_cfg_path)

        def _resolve(p: str) -> str:
            return os.path.normpath(os.path.join(cfg_dir, p)) if p else ""

        self._name = cfg.name
        self._site = cfg.site
        self._corners = {
            k: [_resolve(p) for p in _as_path_list(v)]
            for k, v in (cfg.corners or {}).items()
        }
        for corner, paths in self._corners.items():
            if not paths:
                raise FatalRtlBuddyError(
                    f"PDK '{cfg.name}': corner '{corner}' names no Liberty file"
                )
        self._tech_lef = _resolve(cfg.tech_lef)
        self._macro_lefs = [_resolve(p) for p in _as_path_list(cfg.macro_lef)]
        self._cell_gds = [_resolve(p) for p in _as_path_list(cfg.cell_gds)]
        self._klayout_tech = _resolve(cfg.klayout_tech)
        self._klayout_props = _resolve(cfg.klayout_props)
        self._tie_hi = cfg.tie_hi
        self._tie_lo = cfg.tie_lo
        self._fill_cells = list(cfg.fill_cells)
        self._pin_layer_horizontal = cfg.pin_layers.horizontal
        self._pin_layer_vertical = cfg.pin_layers.vertical
        self._placement = validate_placement(cfg.placement, f"PDK '{cfg.name}'")
        self._dont_use_cells = _validate_dont_use_cells(
            cfg.dont_use_cells, f"PDK '{cfg.name}'"
        )
        self._match_cell_footprint = cfg.match_cell_footprint
        self._pdn_config = _resolve(cfg.pdn_config)
        self._rcx_rules = _resolve(cfg.rcx_rules)
        self._tcl_hooks = {
            "platform-tcl": _resolve(cfg.platform_tcl),
            "layer-rc-tcl": _resolve(cfg.layer_rc_tcl),
            "tracks-tcl": _resolve(cfg.tracks_tcl),
            "tapcell-tcl": _resolve(cfg.tapcell_tcl),
        }
        self._signoff_tools = resolve_pdk_signoff(cfg.signoff_tools, cfg.name, cfg_dir)
        self._sim_models = resolve_sim_models(cfg.sim_models, cfg.name, cfg_dir)
        self._pad_ring = load_pdk_pad_ring(cfg.name, cfg.pad_ring)
        self._seal_ring = _load_gds_script(
            cfg.name, "seal-ring", cfg.seal_ring, _resolve
        )
        self._metal_fill = _load_gds_script(
            cfg.name, "metal-fill", cfg.metal_fill, _resolve
        )
        self._klayout_layer_map = _resolve(cfg.klayout_layer_map)

    def get_name(self) -> str:
        return self._name

    def get_site(self) -> str:
        return self._site

    def get_corners(self) -> list[str]:
        return list(self._corners.keys())

    def get_corner_paths(self, corner: str) -> list[str]:
        """The corner's standard-cell Liberty files, in config order."""
        paths = self._corners.get(corner)
        if paths is None:
            raise FatalRtlBuddyError(
                f"PDK '{self._name}' has no corner '{corner}'; "
                f"available: {sorted(self._corners)}"
            )
        return list(paths)

    def get_default_corner(self) -> str:
        if not self._corners:
            raise FatalRtlBuddyError(f"PDK '{self._name}' declares no corners")
        return next(iter(self._corners))

    def get_tech_lef(self) -> str:
        return self._tech_lef

    def get_macro_lef_paths(self) -> list[str]:
        """Every configured cell LEF, resolved, in config order."""
        return list(self._macro_lefs)

    def get_cell_gds(self) -> str:
        """The first configured cell GDS, or `""`; use :meth:`get_cell_gds_paths` to stream layout."""
        return self._cell_gds[0] if self._cell_gds else ""

    def get_cell_gds_paths(self) -> list[str]:
        """Every configured cell GDS, resolved, in config order."""
        return list(self._cell_gds)

    def get_klayout_tech(self) -> str:
        return self._klayout_tech

    def get_klayout_props(self) -> str:
        return self._klayout_props

    def get_tie_hi(self) -> str:
        return self._tie_hi

    def get_tie_lo(self) -> str:
        return self._tie_lo

    def get_fill_cells(self) -> list[str]:
        return list(self._fill_cells)

    def get_pin_layer_horizontal(self) -> str | None:
        return self._pin_layer_horizontal

    def get_pin_layer_vertical(self) -> str | None:
        return self._pin_layer_vertical

    def get_placement_density(self) -> float | None:
        """Configured global-placement density, or `None` when unset."""
        return self._placement.density

    def get_placement_padding(self) -> int | None:
        """Configured global-placement cell padding, or `None` when unset."""
        return self._placement.padding

    def get_placement_macro_channel(self) -> list[float] | None:
        """Configured RTL-MP minimum channel as [width, height] in microns, or `None` when unset."""
        channel = self._placement.macro_channel
        return None if channel is UNSET else channel

    def get_placement_macro_pin_aware_channels(self) -> bool | None:
        """Configured RTL-MP `-pin_aware_channels`, or `None` when unset."""
        return self._placement.macro_pin_aware_channels

    def get_placement_macro_cell_halo(self) -> float | None:
        """Configured macro row keep-out in microns, or `None` when unset."""
        return self._placement.macro_cell_halo

    def get_placement_tie_separation(self) -> float | None:
        """Configured tie-cell separation in microns, or `None` when unset."""
        return self._placement.tie_separation

    def get_placement_reference_hpwl(self) -> float | None:
        """Configured global-placement reference HPWL, or `None` when unset."""
        return self._placement.reference_hpwl

    def get_placement_routability_driven(self) -> bool | None:
        """Configured `global_placement -routability_driven`, or `None` when unset."""
        return self._placement.routability_driven

    def get_placement_routability_use_grt(self) -> bool | None:
        """Configured `global_placement -routability_use_grt`, or `None` when unset."""
        return self._placement.routability_use_grt

    def get_placement_timing_driven(self) -> bool | None:
        """Configured `global_placement -timing_driven`, or `None` when unset."""
        return self._placement.timing_driven

    def get_placement_rotated_macro_footprint(self) -> str | None:
        """Configured `placement.rotated-macro-footprint`, or `None` when unset."""
        return self._placement.rotated_macro_footprint

    def get_placement_legalizer(self) -> dict[str, str] | None:
        """Configured `placement.legalizer` as stage -> engine, or `None` when unset."""
        return self._placement.legalizer

    def get_placement_macro_pin_limits(self) -> MacroPinLimitsFile | None:
        """Configured `placement.macro-pin-limits`, validated, or `None` when unset."""
        return self._placement.macro_pin_limits

    def get_placement_improve_placement(self) -> bool | None:
        """Configured `placement.improve-placement`, or `None` when unset."""
        return self._placement.improve_placement

    def get_placement_optimize_mirroring(self) -> bool | None:
        """Configured `placement.optimize-mirroring`, or `None` when unset."""
        return self._placement.optimize_mirroring

    def get_placement_repair_design(self) -> Any:
        """Configured `placement.repair-design` as a layer (see `read_placement_repair_design`), or `UNSET`."""
        return self._placement.repair_design

    def get_dont_use_cells(self) -> list[str]:
        return list(self._dont_use_cells)

    def get_match_cell_footprint(self) -> bool | None:
        """Configured `match-cell-footprint`, or `None` when unset."""
        return self._match_cell_footprint

    def get_pdn_config(self) -> str:
        """Resolved path to the PDN Tcl snippet, or `""` when unset."""
        return self._pdn_config

    def get_rcx_rules(self) -> str:
        """Resolved path to the OpenRCX rules file, or `""` when unset."""
        return self._rcx_rules

    def get_tracks_tcl(self) -> str:
        """Resolved path to the routing-track Tcl that replaces `make_tracks`, or `""` when unset."""
        return self._tcl_hooks["tracks-tcl"]

    def get_layer_rc_tcl(self) -> str:
        """Resolved path to the layer-RC Tcl (`set_layer_rc` / `set_wire_rc`), or `""` when unset."""
        return self._tcl_hooks["layer-rc-tcl"]

    def get_tapcell_tcl(self) -> str:
        """Resolved path to the tap/endcap insertion Tcl, or `""` when unset."""
        return self._tcl_hooks["tapcell-tcl"]

    def get_platform_tcl(self) -> str:
        """Resolved path to the Tcl sourced before Liberty is read, or `""` when unset."""
        return self._tcl_hooks["platform-tcl"]

    def get_tcl_hooks(self) -> dict[str, str]:
        """The configured Tcl hooks as `{yaml-key: resolved path}`, unset ones omitted, in flow order."""
        return {k: v for k, v in self._tcl_hooks.items() if v}

    def get_signoff_tools(self) -> PdkSignoff | None:
        """The resolved `signoff-tools:` block, or `None` when unset."""
        return self._signoff_tools

    def get_sim_models(self) -> SimModels | None:
        """The resolved `sim-models:` block, or `None` when unset."""
        return self._sim_models

    def get_pad_ring(self) -> PdkPadRing | None:
        """The validated `pad-ring` entry, or `None` when unset."""
        return self._pad_ring

    def get_seal_ring(self) -> GdsScript | None:
        """The seal ring script with its defines, or `None` when unset."""
        return self._seal_ring

    def get_metal_fill(self) -> GdsScript | None:
        """The metal fill script with its defines, or `None` when unset."""
        return self._metal_fill

    def get_klayout_layer_map(self) -> str:
        """Resolved path to the stream-out layer map, or `""` when unset."""
        return self._klayout_layer_map
