"""Pad ring configuration: the PDK entry's `pad-ring` (sites, corner, pad fill, bond terminals) and a run's `floorplan.pad-ring` (the pad instances along each side)."""

import math
import re
from dataclasses import dataclass
from typing import Any

from serde import field, serde

from ..errors import FatalRtlBuddyError
from .unknown_keys import KeySpec

#: The die edges a pad ring has, in the order the flow places them.
PAD_RING_SIDES = ("south", "east", "north", "west")

# What would end a braced Tcl word: whitespace, a brace, a quote, `$`, `;`, or a trailing backslash.
_TCL_UNSAFE = re.compile(r"[\s{}\"$;]|\\$")


@serde
class PdkPadRingFile:
    """`pad-ring:` of a `cfg-pdks` entry, as written. Typed loosely so `load_pdk_pad_ring` names a bad value."""

    io_site: Any = field(rename="io-site", default=None)
    corner_site: Any = field(rename="corner-site", default=None)
    fake_sites: Any = field(rename="fake-sites", default=None)
    corner: Any = None
    fill_cells: Any = field(rename="fill-cells", default=None)
    bond_terminals: Any = field(rename="bond-terminals", default=None)
    edge_spacing: Any = field(rename="edge-spacing", default=None)
    spacing_step: Any = field(rename="spacing-step", default=None)


PDK_PAD_RING_SPEC = KeySpec(PdkPadRingFile)


@dataclass(frozen=True)
class PdkPadRing:
    """A PDK's pad ring cells and geometry.

    `fake_sites` maps a site name to its (width, height) in microns, for pad LEFs that name sites the technology LEF lacks. `bond_terminals` maps a pad master to the pin that becomes the top-level port's terminal. `spacing_step` of `None` rounds the gaps between pads to the IO site width.
    """

    io_site: str
    corner_site: str
    corner: str
    fill_cells: tuple[str, ...] = ()
    fake_sites: tuple[tuple[str, float, float], ...] = ()
    bond_terminals: tuple[tuple[str, str], ...] = ()
    edge_spacing: float = 0.0
    spacing_step: float | None = None


def _name(where: str, key: str, value) -> str:
    if (
        not isinstance(value, str)
        or not value
        or _TCL_UNSAFE.search(value)
        or "\\" in value
    ):
        raise FatalRtlBuddyError(
            f"{where}.{key} must be a cell or site name without whitespace, "
            f"braces, quotes, '$', ';' or backslashes, got {value!r}"
        )
    return value


def _number(where: str, key: str, value, *, positive: bool) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
        or (positive and value == 0)
    ):
        bound = "a positive number" if positive else "a number >= 0"
        raise FatalRtlBuddyError(f"{where}.{key} must be {bound}, got {value!r}")
    return float(value)


def load_pdk_pad_ring(pdk: str, entry: PdkPadRingFile | None) -> PdkPadRing | None:
    """Validate a PDK entry's `pad-ring`; None when unset."""
    if entry is None:
        return None
    where = f"PDK '{pdk}': pad-ring"
    for key, value in (
        ("io-site", entry.io_site),
        ("corner-site", entry.corner_site),
        ("corner", entry.corner),
    ):
        if value is None:
            raise FatalRtlBuddyError(f"{where}.{key} is required")
    fill = entry.fill_cells if entry.fill_cells is not None else []
    if not isinstance(fill, list):
        raise FatalRtlBuddyError(
            f"{where}.fill-cells must be a list of pad fill cells, got {fill!r}"
        )
    fake_sites = []
    if entry.fake_sites is not None:
        if not isinstance(entry.fake_sites, dict):
            raise FatalRtlBuddyError(
                f"{where}.fake-sites must map a site name to [width, height] "
                f"in microns, got {entry.fake_sites!r}"
            )
        for site, size in entry.fake_sites.items():
            _name(where, "fake-sites", site)
            if not isinstance(size, list) or len(size) != 2:
                raise FatalRtlBuddyError(
                    f"{where}.fake-sites.{site} must be [width, height] in "
                    f"microns, got {size!r}"
                )
            width, height = (
                _number(where, f"fake-sites.{site}", v, positive=True) for v in size
            )
            fake_sites.append((site, width, height))
    terminals = []
    raw_terminals = entry.bond_terminals if entry.bond_terminals is not None else []
    if not isinstance(raw_terminals, list):
        raise FatalRtlBuddyError(
            f"{where}.bond-terminals must be a list of '<master>/<pin>', "
            f"got {raw_terminals!r}"
        )
    for value in raw_terminals:
        if not isinstance(value, str) or value.count("/") != 1:
            raise FatalRtlBuddyError(
                f"{where}.bond-terminals entries are '<master>/<pin>', got {value!r}"
            )
        master, pin = value.split("/")
        _name(where, "bond-terminals", master)
        _name(where, "bond-terminals", pin)
        if any(m == master for m, _ in terminals):
            raise FatalRtlBuddyError(
                f"{where}.bond-terminals names {master} twice; a pad has one "
                "bond terminal"
            )
        terminals.append((master, pin))
    return PdkPadRing(
        io_site=_name(where, "io-site", entry.io_site),
        corner_site=_name(where, "corner-site", entry.corner_site),
        corner=_name(where, "corner", entry.corner),
        fill_cells=tuple(_name(where, "fill-cells", c) for c in fill),
        fake_sites=tuple(fake_sites),
        bond_terminals=tuple(terminals),
        edge_spacing=(
            _number(where, "edge-spacing", entry.edge_spacing, positive=False)
            if entry.edge_spacing is not None
            else 0.0
        ),
        spacing_step=(
            _number(where, "spacing-step", entry.spacing_step, positive=True)
            if entry.spacing_step is not None
            else None
        ),
    )


@serde
class PnrPadRingFile:
    """`floorplan.pad-ring:` of a run, as written. Typed loosely so `load_pad_ring` names a bad value."""

    south: Any = None
    east: Any = None
    north: Any = None
    west: Any = None


PNR_PAD_RING_SPEC = KeySpec(PnrPadRingFile)


@dataclass(frozen=True)
class PnrPadRing:
    """The pad instances along each die edge, in order of increasing x (south, north) or y (east, west), named as the netlist names them."""

    south: tuple[str, ...] = ()
    east: tuple[str, ...] = ()
    north: tuple[str, ...] = ()
    west: tuple[str, ...] = ()

    def side(self, name: str) -> tuple[str, ...]:
        return getattr(self, name)

    def names(self) -> list[str]:
        """Every listed pad, side by side in placement order."""
        return [name for side in PAD_RING_SIDES for name in self.side(side)]


def load_pad_ring(run: str, entry: PnrPadRingFile | None) -> PnrPadRing | None:
    """Validate a run's `floorplan.pad-ring`; None when unset.

    Each side is a list of instance names, possibly empty. A name listed twice, on one side or two, is an error here; whether every pad of the netlist is listed is checked when the flow reads the netlist.
    """
    if entry is None:
        return None
    where = f"pnr run '{run}': floorplan.pad-ring"
    sides = {}
    seen: dict[str, str] = {}
    for side in PAD_RING_SIDES:
        value = getattr(entry, side)
        names = [] if value is None else value
        if not isinstance(names, list):
            raise FatalRtlBuddyError(
                f"{where}.{side} must be a list of pad instance names, got {names!r}"
            )
        for name in names:
            if not isinstance(name, str) or not name or _TCL_UNSAFE.search(name):
                raise FatalRtlBuddyError(
                    f"{where}.{side} entry {name!r} must be an instance name "
                    "without whitespace, braces, quotes, '$', ';' or a trailing "
                    "backslash"
                )
            if "\\" in name:
                raise FatalRtlBuddyError(
                    f"{where}.{side} entry {name!r}: write the name as the "
                    "netlist spells it, without backslashes (bidir[0].pad)"
                )
            if name in seen:
                again = "again" if seen[name] == side else f"and on {seen[name]}"
                raise FatalRtlBuddyError(
                    f"{where}.{side} lists {name} {again}; list each pad once"
                )
            seen[name] = side
        sides[side] = tuple(names)
    if not seen:
        raise FatalRtlBuddyError(f"{where} lists no pads")
    return PnrPadRing(**sides)
