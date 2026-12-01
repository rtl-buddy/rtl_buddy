"""How `rb power` reports what OpenSTA did with a trace's activity.

`read_saif` / `read_power_activities` store each annotated pin in OpenSTA's user activity map, and
`report_activity_annotation` counts that map. `report_power` uses a different map: the effective
activities `Power::ensureActivities` derives by seeding from the annotation and propagating. A pin
can be annotated and still not take its annotated value:

- a pin of the clock network takes the SDC clock's rate (origin ``clock``);
- a pin the activity search never visits keeps no activity at all (origin ``unknown``, density 0).
  The search does not cross a register clock-to-output arc, and only a cell with an ``ff`` or
  ``latch`` group gets its outputs seeded, so a macro whose Liberty has a clock-to-output arc but no
  such group leaves its outputs, and the pins they drive, unvisited.

This module generates the Tcl that records both maps and audits one against the other:

- :func:`annotation_tcl` writes `report_activity_annotation` to a file: the counts, and with
  ``list_pins`` the shorter of the annotated and the unannotated pin listings;
- :func:`census_tcl` walks every pin once and writes a per-origin count of the effective
  activities, plus one line per pin whose effective activity came neither from the trace nor from
  propagation;
- :func:`audit_activity` joins the two: an annotated pin whose effective origin is ``clock`` is
  counted in ``clock``, any other non-trace origin in ``unused``;
- :func:`clock_rate_audit` compares each annotated ``clock`` pin's effective activity, the SDC
  clock's rate, with the SAIF's own record for that pin. OpenSTA does not seed clock roots from the
  annotation (`Power::seedActivities`), and `Power::findActivity` falls back to the clock period
  for a clock-network pin the propagation never set, so a stopped clock is costed as running.

Both Tcl blocks are by-products: they sit inside a ``catch`` and write under staging names renamed
on success, like the per-instance block, so a missing command in an older OpenSTA costs only the
report.
"""

from __future__ import annotations

import gzip
import hashlib
import heapq
import math
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .saif_names import _HashingReader

#: The effective-activity origin OpenSTA gives a pin whose activity came from each trace source.
TRACE_ORIGINS = {"saif": "saif", "vcd": "vcd"}

#: First line of the census file; the parser refuses any other.
CENSUS_HEADER = "# rtl_buddy activity census v1"

#: Pin names quoted in a result and in the warning; the counts cover every pin.
EXAMPLE_PINS = 5

#: Default `activity.clock-rate-tolerance`: the relative difference between the SAIF's and the
#: used transition density above which an annotated clock pin disagrees.
CLOCK_RATE_TOLERANCE = 0.1

#: `activity.clock-rate-check` values -> the directions of disagreement that fail the run. A SAIF
#: rate above the used one means the watts understate the workload, below that they overstate it.
CLOCK_RATE_FAILS = {
    "fail-above": frozenset({"above"}),
    "fail": frozenset({"above", "below"}),
    "warn": frozenset(),
    "off": frozenset(),
}
#: `activity.clock-rate-check` when a run does not set it.
CLOCK_RATE_CHECK_DEFAULT = "fail-above"

# Relative slack when naming the SDC clocks of a used density: the census prints 6 digits.
_CLOCK_MATCH = 1e-4
# Relative slack added to the tolerance, for the same 6 digits.
_CENSUS_PRECISION = 1e-5

# `report_activity_annotation` count rows, e.g. `saif           16` / `unannotated     0`.
_COUNT_RE = re.compile(r"^\s*([A-Za-z_]+)\s+(\d+)\s*$")
_ANNOTATED_HEADER = "Annotated pins:"
_UNANNOTATED_HEADER = "Unannotated pins:"


def _tcl_word(path: str) -> str:
    """Brace-quote ``path`` for Tcl so a space or ``$`` in it is taken literally."""
    return "{" + path + "}"


def annotation_tcl(
    path: str, staging: str, *, list_pins: bool, trace_origin: str = "saif"
) -> list[str]:
    """Tcl that writes `report_activity_annotation` to ``path``, via ``staging``.

    Without ``list_pins`` the file holds the counts only. With it, the counts are written first and
    read back, and the report is rewritten with whichever listing is shorter: ``-report_unannotated``
    when fewer pins are unannotated than annotated (a gate-level trace dumped to cell-pin depth),
    else ``-report_annotated``. :func:`audit_activity` reads either. Sorting and printing the
    listing costs several microseconds a pin, so the shorter one keeps a well-annotated design's
    audit cheap.

    The unannotated listing is the complement of every annotation, so it is used only when every
    annotated pin is ``trace_origin``'s. A pin annotated another way, such as by
    ``set_power_activity -pins`` in the SDC or a session hook, would otherwise be taken for a
    trace annotation; with one present the annotated listing, which names each pin's source, is
    written instead.
    """
    out = _tcl_word(staging)
    lines = [
        "catch {",
        f"  report_activity_annotation > {out}",
    ]
    if list_pins:
        lines += [
            f"  set rb_fh [open {out} r]",
            "  set rb_text [read $rb_fh]",
            "  close $rb_fh",
            "  set rb_ann 0",
            "  set rb_trace 0",
            "  set rb_unann -1",
            "  foreach {rb_m rb_k rb_n} [regexp -all -inline -line "
            "{^\\s*([A-Za-z_]+)\\s+([0-9]+)\\s*$} $rb_text] {",
            '    if {$rb_k eq "unannotated"} {set rb_unann $rb_n} '
            "else {incr rb_ann $rb_n}",
            f'    if {{$rb_k eq "{trace_origin}"}} {{set rb_trace $rb_n}}',
            "  }",
            "  if {$rb_unann >= 0 && $rb_unann < $rb_ann && $rb_trace == $rb_ann} {",
            f"    report_activity_annotation -report_unannotated > {out}",
            "  } else {",
            f"    report_activity_annotation -report_annotated > {out}",
            "  }",
        ]
    lines += [
        f"  file rename -force {out} {_tcl_word(path)}",
        "}",
        f"catch {{file delete -force {out}}}",
    ]
    return lines


def census_tcl(
    path: str, staging: str, trace_origin: str, *, corner_var: str | None = None
) -> list[str]:
    """Tcl that writes the census of effective pin activities to ``path``, via ``staging``.

    One pass over the pins `report_activity_annotation` counts: every pin of the top instance and
    every non-power, non-internal pin of each leaf instance. Each pin costs one ``get_property
    <pin> activity``, which returns ``{density duty origin}`` from the activities `report_power`
    used. A pin is written out only when its origin is neither ``trace_origin`` nor
    ``propagated``; the per-origin counts come last.

    The power/internal filter runs only on ``unknown`` pins, the only origin such a pin can take,
    so a well-annotated design pays nothing for it.

    A ``clock <period in s> <name>`` line follows for each SDC clock.

    ``get_property`` reads the command corner's activities, and OpenSTA rebuilds them when the
    corner changes. ``corner_var`` names the Tcl variable holding the corner `report_power`
    reported (a multi-corner run's worst corner); the census makes it the command corner first,
    so it describes the activities behind the reported watts. Needs `rb_find_corner`.
    """
    out = _tcl_word(staging)
    select = []
    if corner_var:
        # In its own `catch`: an OpenSTA without either command still gets a census, of the
        # command corner, which shares the one SDC mode's activities.
        select = [
            f'  catch {{if {{[info exists {corner_var}] && ${corner_var} ne ""}} {{',
            f"    set rb_scene [rb_find_corner ${corner_var}]",
            '    if {[info commands ::sta::set_cmd_scene] ne ""} {',
            "      sta::set_cmd_scene $rb_scene",
            "    } else {",
            "      sta::set_cmd_corner $rb_scene",
            "    }",
            "  }}",
        ]
    return [
        "catch {",
        *select,
        f"  set rb_fh [open {out} w]",
        f'  puts $rb_fh "{CENSUS_HEADER}"',
        "  array unset rb_origin",
        "  foreach rb_inst [concat [list [sta::top_instance]] "
        "[sta::network_leaf_instances]] {",
        "    set rb_leaf [$rb_inst is_leaf]",
        "    set rb_it [$rb_inst pin_iterator]",
        "    while {[$rb_it has_next]} {",
        "      set rb_pin [$rb_it next]",
        "      set rb_act [get_property $rb_pin activity]",
        "      set rb_org [lindex $rb_act 2]",
        '      if {$rb_leaf && $rb_org eq "unknown" && ([$rb_pin is_pwr_gnd] || '
        "[lsearch -exact {internal power ground} [sta::pin_direction $rb_pin]] >= 0)} "
        "continue",
        "      incr rb_origin($rb_org)",
        f'      if {{$rb_org ne "{trace_origin}" && $rb_org ne "propagated"}} {{',
        '        puts $rb_fh "pin $rb_org [lindex $rb_act 0] [lindex $rb_act 1] '
        '[get_full_name $rb_pin]"',
        "      }",
        "    }",
        "    $rb_it finish",
        "  }",
        "  foreach {rb_o rb_n} [array get rb_origin] {",
        '    puts $rb_fh "origin $rb_o $rb_n"',
        "  }",
        # Each SDC clock's period in seconds, to name the clock of a `clock` pin's density. In its
        # own `catch`: without it the comparison names no clock, and the census stands.
        "  catch {foreach rb_clk [all_clocks] {",
        '    puts $rb_fh "clock [$rb_clk period] [get_name $rb_clk]"',
        "  }}",
        "  close $rb_fh",
        f"  file rename -force {out} {_tcl_word(path)}",
        "}",
        "catch {close $rb_fh}",
        f"catch {{file delete -force {out}}}",
    ]


def parse_annotation_counts(text: str) -> dict[str, int] | None:
    """Return the count rows of a `report_activity_annotation` output, e.g. ``{"saif": 16, "unannotated": 0}``.

    Reads up to the pin listing. ``None`` when there is no ``unannotated`` row, which every
    OpenSTA that has the command prints.
    """
    counts: dict[str, int] = {}
    for line in text.splitlines():
        if line.strip() in (_ANNOTATED_HEADER, _UNANNOTATED_HEADER):
            break
        m = _COUNT_RE.match(line)
        if m:
            counts[m.group(1)] = int(m.group(2))
    return counts if "unannotated" in counts else None


@dataclass
class Census:
    """A parsed census file."""

    #: Effective origin -> pin count, over the pins `report_activity_annotation` counts.
    origins: dict[str, int] = field(default_factory=dict)
    #: Pin -> effective origin, for the pins whose activity is neither the trace's nor propagated.
    #: Other origins' density and duty stay in the file, so a large census costs one string per pin.
    pins: dict[str, str] = field(default_factory=dict)
    #: Pin -> ``(density, duty)`` used, for the pins whose origin is ``clock``.
    clock_activity: dict[str, tuple[float, float]] = field(default_factory=dict)
    #: ``(name, period in s)`` of each SDC clock; empty from an OpenSTA that could not list them.
    clocks: list[tuple[str, float]] = field(default_factory=list)


def parse_census(path: str) -> Census | None:
    """Parse a file :func:`census_tcl` wrote; ``None`` if it is absent or not one.

    A pin line is ``pin <origin> <density> <duty> <name>``, the name taking the rest of the line; an
    origin line is ``origin <origin> <count>``; a clock line is ``clock <period> <name>``. An empty
    origin (an OpenSTA whose ``activity`` property has no origin field) makes the census unusable,
    so it returns ``None``. A malformed clock line is skipped: it only names a clock.
    """
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return None
    census = Census()
    with fh:
        if fh.readline().rstrip("\n") != CENSUS_HEADER:
            return None
        for line in fh:
            parts = line.rstrip("\n").split(" ", 4)
            if parts[0] == "pin" and len(parts) == 5 and parts[1] and parts[4]:
                try:
                    density, duty = float(parts[2]), float(parts[3])
                except ValueError:
                    return None
                census.pins[parts[4]] = parts[1]
                if parts[1] == "clock":
                    census.clock_activity[parts[4]] = (density, duty)
            elif parts[0] == "clock":
                clock = line.rstrip("\n").split(" ", 2)
                try:
                    period = float(clock[1]) if len(clock) == 3 else 0.0
                except ValueError:
                    period = 0.0
                if period > 0 and math.isfinite(period) and clock[2]:
                    census.clocks.append((clock[2], period))
            elif parts[0] == "origin" and len(parts) == 3 and parts[1]:
                try:
                    census.origins[parts[1]] = int(parts[2])
                except ValueError:
                    return None
            elif parts[0] in ("pin", "origin"):
                return None
    return census if census.origins else None


def audit_activity(
    annotation_path: str,
    census_path: str | None,
    trace_origin: str,
    *,
    examples: int = EXAMPLE_PINS,
    clock_check: ClockCheck | None = None,
) -> dict:
    """Join the annotation report and the census into the run's result fields.

    :returns: a dict with any of

        - ``activity_annotation``: the `report_activity_annotation` counts;
        - ``activity_origins``: effective origin -> pin count;
        - ``activity_unused``: ``{"count", "annotated", "by_origin", "examples"}`` for the
          trace-annotated pins whose effective origin is neither the trace nor ``clock``;
        - ``activity_annotated_clock``: ``{"count", "examples"}`` for the trace-annotated pins that
          take the SDC clock's activity instead;
        - ``activity_clock_rate``: with ``clock_check``, :func:`clock_rate_audit` of those pins.

      A key is absent when its input is: no annotation report, or no census (opted out, or an
      OpenSTA without the commands it uses). ``examples`` are the first pins by name.
    """
    fields: dict = {}
    try:
        text_head = _read_head(annotation_path)
    except OSError:
        return fields
    counts = parse_annotation_counts(text_head)
    if counts is not None:
        fields["activity_annotation"] = counts
    census = parse_census(census_path) if census_path else None
    if census is None:
        return fields
    fields["activity_origins"] = dict(sorted(census.origins.items()))
    # The unannotated listing's complement is every annotation, not the trace's alone.
    mixed = any(
        k not in ("unannotated", trace_origin) and n for k, n in (counts or {}).items()
    )
    annotated_fallback = _annotated_fallback_pins(
        annotation_path, census, trace_origin, complement_ok=not mixed
    )
    annotated = (counts or {}).get(trace_origin, 0)
    if annotated_fallback is None or not annotated:
        # No listing (an OpenSTA without the flags) or nothing annotated: nothing to join.
        return fields
    clock = {pin for pin, origin in annotated_fallback.items() if origin == "clock"}
    unused = {
        pin: origin for pin, origin in annotated_fallback.items() if origin != "clock"
    }
    by_origin: dict[str, int] = {}
    for origin in unused.values():
        by_origin[origin] = by_origin.get(origin, 0) + 1
    fields["activity_unused"] = {
        "count": len(unused),
        "annotated": annotated,
        "by_origin": dict(sorted(by_origin.items())),
        "examples": heapq.nsmallest(examples, unused),
    }
    fields["activity_annotated_clock"] = {
        "count": len(clock),
        "examples": heapq.nsmallest(examples, clock),
    }
    if clock_check is not None:
        fields["activity_clock_rate"] = clock_rate_audit(
            census, clock, clock_check, examples=examples
        )
    return fields


def _annotated_fallback_pins(
    annotation_path: str,
    census: Census,
    trace_origin: str,
    *,
    complement_ok: bool = True,
) -> dict[str, str] | None:
    """The census pins (effective origin neither the trace nor propagated) the trace annotated.

    One streaming pass over the report's listing, which on a large design is one line per pin.
    From an annotated listing: the census pins it names with ``trace_origin``. From an unannotated
    listing: the census pins it does not name, and ``None`` if ``complement_ok`` is false
    because another source annotated pins too. ``None`` when the report has no listing.
    """
    kind = None
    found: dict[str, str] = {}
    with open(annotation_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped == _ANNOTATED_HEADER:
                kind = "annotated"
            elif stripped == _UNANNOTATED_HEADER:
                if not complement_ok:
                    return None
                kind = "unannotated"
                found = dict(census.pins)
            elif kind == "annotated":
                parts = stripped.split(None, 1)
                if len(parts) == 2 and parts[0] == trace_origin:
                    origin = census.pins.get(parts[1])
                    if origin is not None:
                        found[parts[1]] = origin
            elif kind == "unannotated" and stripped:
                found.pop(stripped, None)
    return found if kind is not None else None


# --- clock rates: the SAIF against the SDC clock -------------------------------------------


@dataclass(frozen=True)
class ClockCheck:
    """What :func:`clock_rate_audit` compares the census's ``clock`` pins with."""

    #: The SAIF OpenROAD read (the instance-mapped copy when there is one).
    saif: str
    #: `activity.scope`, as `read_saif -scope` took it.
    scope: str | None
    #: Relative density difference above which a pin disagrees.
    tolerance: float = CLOCK_RATE_TOLERANCE
    #: sha256 of ``saif`` as OpenROAD was launched on it; a file that no longer has it is not read.
    sha256: str | None = None


def clock_rate_audit(
    census: Census,
    clock_pins: set[str],
    check: ClockCheck,
    *,
    examples: int = EXAMPLE_PINS,
) -> dict:
    """Compare each trace-annotated ``clock`` pin's used activity with the SAIF's record for it.

    ``clock_pins`` are the pins the SAIF annotated whose effective origin is ``clock``; the census
    holds the density and duty `report_power` used for each. The SAIF's own density (``TC`` over
    the duration, in transitions per second) and duty (``T1`` over the duration) are read back by
    :func:`read_saif_activity`, for just those pins. A pin disagrees when the two densities differ
    by more than ``check.tolerance`` of the used one: ``above`` when the SAIF's is higher (the
    watts understate the workload), ``below`` when it is lower (they overstate it).

    A pin whose record cannot be found, or that two records with different values could name, is
    ``unmatched``: it is not compared, so it never counts as agreeing.

    :returns: ``{"tolerance", "compared", "mismatched", "mismatched_above",
        "mismatched_below", "unmatched", "groups"}``, plus ``unmatched_examples`` when some were
        unmatched and ``error`` when the SAIF could not be read. ``groups`` has one entry per
        used rate (an SDC clock, or several of one period): ``clocks`` names them,
        ``used_density`` and ``used_duty`` are the rate `report_power` used, the four counts are
        its pins', ``trace_density_min`` and ``trace_density_max`` span the SAIF's densities over
        the compared pins, and ``examples`` are the first mismatched pins by name in each
        direction, with the SAIF's ``density`` and ``duty`` and the ``direction``.
    """
    result: dict = {
        "tolerance": check.tolerance,
        "compared": 0,
        "mismatched": 0,
        "mismatched_above": 0,
        "mismatched_below": 0,
        "unmatched": 0,
        "groups": [],
    }
    if not clock_pins:
        return result
    by_key: dict[str, str | None] = {}
    for pin in clock_pins:
        key = _plain(pin)
        # Two pins one SAIF name could annotate: neither can be told from the other.
        by_key[key] = None if key in by_key else pin
    unmatched = [pin for pin in clock_pins if by_key.get(_plain(pin)) != pin]
    try:
        traced = read_saif_activity(
            check.saif,
            check.scope,
            {k for k, p in by_key.items() if p is not None},
            sha256=check.sha256,
        )
    except (OSError, EOFError, ValueError, zlib.error) as e:
        result["error"] = f"could not read {check.saif}: {e}"
        return _with_unmatched(result, list(clock_pins), examples)

    groups: dict[tuple[float, float], dict] = {}
    for key, pin in by_key.items():
        if pin is None:
            continue
        trace = traced.get(key)
        if trace is None:
            unmatched.append(pin)
            continue
        used_density, used_duty = census.clock_activity[pin]
        group = groups.setdefault(
            (_round(used_density), round(used_duty, 3)),
            {
                "used_density": used_density,
                "used_duty": used_duty,
                "compared": 0,
                "trace_min": math.inf,
                "trace_max": -math.inf,
                "above": [],
                "below": [],
            },
        )
        density, duty = trace
        group["compared"] += 1
        group["trace_min"] = min(group["trace_min"], density)
        group["trace_max"] = max(group["trace_max"], density)
        slack = (check.tolerance + _CENSUS_PRECISION) * used_density
        if density > used_density + slack:
            group["above"].append((pin, density, duty))
        elif density < used_density - slack:
            group["below"].append((pin, density, duty))

    out_groups = []
    for group in groups.values():
        above, below = group["above"], group["below"]
        out_groups.append(
            {
                "clocks": _clocks_of(census.clocks, group["used_density"]),
                "used_density": group["used_density"],
                "used_duty": group["used_duty"],
                "compared": group["compared"],
                "mismatched": len(above) + len(below),
                "mismatched_above": len(above),
                "mismatched_below": len(below),
                "trace_density_min": group["trace_min"],
                "trace_density_max": group["trace_max"],
                "examples": [
                    {"pin": pin, "density": density, "duty": duty, "direction": way}
                    for way, pins in (("above", above), ("below", below))
                    for pin, density, duty in heapq.nsmallest(examples, pins)
                ],
            }
        )
    out_groups.sort(key=lambda g: (-g["mismatched"], -g["used_density"]))
    result["groups"] = out_groups
    for count in ("compared", "mismatched", "mismatched_above", "mismatched_below"):
        result[count] = sum(g[count] for g in out_groups)
    return _with_unmatched(result, unmatched, examples)


def _with_unmatched(result: dict, unmatched: list[str], examples: int) -> dict:
    result["unmatched"] = len(unmatched)
    if unmatched:
        result["unmatched_examples"] = heapq.nsmallest(examples, unmatched)
    return result


def _round(value: float) -> float:
    """``value`` to the 6 significant digits the census prints."""
    return float(f"{value:.5e}")


def _clocks_of(clocks: list[tuple[str, float]], density: float) -> list[str]:
    """The SDC clocks whose rate, two transitions a period, is ``density``."""
    return sorted(
        name
        for name, period in clocks
        if abs(2.0 / period - density) <= _CLOCK_MATCH * density
    )


def clock_rate_failing(clock_rate: dict | None, check: str) -> list[str]:
    """The directions, ``above`` then ``below``, whose mismatched pins fail a run under ``check``."""
    if not clock_rate:
        return []
    fails = CLOCK_RATE_FAILS.get(check, frozenset())
    return [
        way
        for way in ("above", "below")
        if way in fails and clock_rate.get(f"mismatched_{way}")
    ]


def clock_rate_qualifier(clock_rate: dict | None) -> str:
    """Text added to a passing run's description when annotated clock pins disagree; else ``""``."""
    if not clock_rate or not clock_rate.get("mismatched"):
        return ""
    parts = [
        f"{clock_rate[f'mismatched_{way}']} SAIF-annotated clock pin(s) "
        f"{_WAY_TEXT[way]} ({_describe_groups(clock_rate, way)})"
        for way in ("above", "below")
        if clock_rate.get(f"mismatched_{way}")
    ]
    return "; " + "; ".join(parts)


def clock_rate_fail_desc(clock_rate: dict, check: str) -> str:
    """The description of a run `activity.clock-rate-check` failed: its failing directions only."""
    ways = clock_rate_failing(clock_rate, check)
    count = sum(clock_rate[f"mismatched_{way}"] for way in ways)
    relation, effect = {
        ("above",): ("exceeds", ", so the watts understate the workload"),
        ("below",): ("is below", ", so the watts overstate the workload"),
    }.get(tuple(ways), ("differs from", ""))
    described = "; ".join(_describe_groups(clock_rate, way) for way in ways)
    return (
        f"the SAIF's clock rate {relation} the SDC rate report_power used by more "
        f"than {clock_rate['tolerance'] * 100:g}% on {count} SAIF-annotated clock "
        f"pin(s){effect} ({described}); activity.clock-rate-check: {check}"
    )


_WAY_TEXT = {
    "above": "switch faster in the SAIF than the SDC clock rate report_power used, "
    "so the watts understate the workload",
    "below": "switch slower in the SAIF than the SDC clock rate report_power used, "
    "so the watts overstate the workload",
}


def _describe_groups(clock_rate: dict, way: str) -> str:
    """``clk: SAIF 0/s, used 2e+08/s; ...`` for each rate group with pins mismatched ``way``.

    The SAIF's highest density is an above-pin's and its lowest a below-pin's, so the range
    shown is the direction's own.
    """
    parts = []
    for group in clock_rate["groups"]:
        if not group.get(f"mismatched_{way}"):
            continue
        name = ", ".join(group["clocks"]) or "clock"
        low, high = group["trace_density_min"], group["trace_density_max"]
        if low == high:
            trace = f"{low:.3g}/s"
        elif way == "above":
            trace = f"up to {high:.3g}/s"
        else:
            trace = f"as little as {low:.3g}/s"
        parts.append(f"{name}: SAIF {trace}, used {group['used_density']:.3g}/s")
    return "; ".join(parts)


# The SAIF tokens `read_saif_activity` acts on. A NET or PORT record is matched whole, so a file
# costs a few matches per instance and one per record. Names follow OpenSTA's SAIF lexer. Each
# alternative is one outer group, which `Match.lastgroup` names.
_SAIF_ID = r"[A-Za-z_][A-Za-z0-9_$\[\]\\.]*"
_SAIF_RE = re.compile(
    r"""
    (?P<comment>/\*.*?\*/|//[^\n]*(?:\n|\Z))
    |(?P<quote>"(?:\\.|[^"\\])*")
    |(?P<partial>/\*|")
    |(?P<head>\(\s*(?P<key>TIMESCALE|DURATION)\s+(?P<num>\d+)\s*(?P<unit>[A-Za-z]*)\s*\))
    |(?P<inst>\(\s*INSTANCE\s+(?:"(?:\\.|[^"\\])*"\s+)?(?P<name>ID))
    |(?P<section>\(\s*(?P<keyword>NET|PORT)(?![A-Za-z0-9_$\[\]\\.]))
    |(?P<net>\(\s*(?P<pin>ID)\s*(?P<states>(?:\(\s*(?:T0|T1|TX|TZ|TB|TC|IG)\s+\d+\s*\)\s*)+)\))
    |(?P<open>\()
    |(?P<close>\))
    """.replace("ID", _SAIF_ID),
    re.S | re.X,
)
_SAIF_STATE_RE = re.compile(r"(T1|TC)\s+(\d+)")
_ESCAPE_RE = re.compile(r"\\(.)", re.S)
# Units per second, as integers so a density is one correctly rounded division.
_SAIF_TIMESCALE = {"us": 10**6, "ns": 10**9, "ps": 10**12, "fs": 10**15}
_SAIF_CHUNK = 1 << 20
# Text kept unread at a chunk's end, so a record that straddles chunks is matched whole.
_SAIF_MARGIN = 1 << 16


def read_saif_activity(
    path: str, scope: str | None, wanted: set[str], *, sha256: str | None = None
) -> dict[str, tuple[float, float]]:
    """Read the ``(density, duty)`` OpenSTA's `read_saif -scope` takes for each pin in ``wanted``.

    One streaming pass. It follows `SaifReader`: a ``NET`` record (not ``PORT``) of an instance
    within ``scope`` names the pin ``<instance path below scope>/<net>``, or the top port at the
    scope itself; the scope is matched against the instance names as written; density is ``TC``
    over ``DURATION`` times ``TIMESCALE`` and duty ``T1`` over ``DURATION``. A pin is looked up by
    its name with every escape removed (``\\x`` read as ``x``), the instance path's and the net's
    alike, as is each key of ``wanted``.

    A pin two records give different values is left out, so it cannot be taken for the one
    OpenSTA used. A gzip-compressed file is read too. Raises ``ValueError`` for a file OpenSTA
    would not read (no ``DURATION``, a bad ``TIMESCALE``, an unterminated comment or string)
    or whose bytes do not hash to ``sha256`` (the file changed after OpenROAD read it), and
    ``OSError``, ``EOFError`` or ``zlib.error`` when the file itself fails.
    """
    found: dict[str, tuple[int, int]] = {}
    ambiguous: set[str] = set()
    header: dict[str, tuple[int, str]] = {}
    # The SaifReader state: instance names outside the scope, the depth at which the scope
    # matched (0 outside it), and below it one ``<plain instance path>/`` prefix per instance.
    outside: list[str] = []
    in_scope = 0
    below: list[str] = []
    # One frame per open parenthesis: "i" an INSTANCE, "n" a NET section, "o" anything else.
    frames: list[str] = []
    scope = scope or ""

    # One loop with no per-match call: a gate-level SAIF is a million matches or more.
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        compressed = source.peek(2)[:2] == b"\x1f\x8b"
        raw = _HashingReader(source, digest)
        fh = gzip.GzipFile(fileobj=raw) if compressed else raw
        buf = ""
        final = False
        while not final:
            chunk = fh.read(_SAIF_CHUNK)
            final = not chunk
            # latin-1 round-trips every byte; SAIF keywords and names are ASCII.
            buf += chunk.decode("latin-1")
            limit = len(buf) if final else len(buf) - _SAIF_MARGIN
            pos = max(limit, 0)
            for m in _SAIF_RE.finditer(buf):
                kind = m.lastgroup
                if kind == "partial":
                    if final:
                        raise ValueError("unterminated comment or string")
                    pos = m.start()
                    break
                if m.end() > limit:
                    pos = m.start()
                    break
                pos = m.end()
                if kind == "net":
                    if in_scope and frames and frames[-1] == "n":
                        key = (below[-1] if below else "") + _plain(m.group("pin"))
                        if key in wanted:
                            states = dict(_SAIF_STATE_RE.findall(m.group("states")))
                            value = (int(states.get("T1", 0)), int(states.get("TC", 0)))
                            if found.setdefault(key, value) != value:
                                ambiguous.add(key)
                elif kind == "close":
                    if frames and frames.pop() == "i":
                        if in_scope == 0 and outside:
                            outside.pop()
                        if below:
                            below.pop()
                        if len(outside) < in_scope:
                            in_scope = 0
                elif kind == "inst":
                    frames.append("i")
                    name = m.group("name")
                    if in_scope == 0:
                        outside.append(name)
                        if "/".join(outside) == scope:
                            in_scope = len(outside)
                    else:
                        below.append((below[-1] if below else "") + _plain(name) + "/")
                elif kind == "section":
                    frames.append("n" if m.group("keyword") == "NET" else "o")
                elif kind == "open":
                    frames.append("o")
                elif kind == "head":
                    header[m.group("key")] = (int(m.group("num")), m.group("unit"))
            buf = buf[pos:]
        # Bytes after a gzip stream are part of the file the hash identifies.
        while raw.read(_SAIF_CHUNK):
            pass
    if sha256 is not None and digest.hexdigest() != sha256:
        raise ValueError("it changed after OpenROAD read it")

    timescale, duration = header.get("TIMESCALE"), header.get("DURATION")
    if not duration or not duration[0]:
        raise ValueError("no DURATION, or DURATION 0")
    if (
        timescale is None
        or timescale[0] not in (1, 10, 100)
        or timescale[1] not in _SAIF_TIMESCALE
    ):
        raise ValueError("TIMESCALE is not 1, 10 or 100 us, ns, ps or fs")
    per_second = _SAIF_TIMESCALE[timescale[1]]
    span = duration[0] * timescale[0]
    return {
        key: (tc * per_second / span, t1 / duration[0])
        for key, (t1, tc) in found.items()
        if key not in ambiguous
    }


def _plain(name: str) -> str:
    """``name`` with every escape removed, ``\\x`` read as ``x``: one spelling for the census's
    pin names and the SAIF's."""
    return _ESCAPE_RE.sub(r"\1", name) if "\\" in name else name


def _read_head(path: str, limit: int = 64 * 1024) -> str:
    """The start of ``path``: the count rows precede a listing that can be one line per pin."""
    with Path(path).open(encoding="utf-8", errors="replace") as fh:
        return fh.read(limit)
