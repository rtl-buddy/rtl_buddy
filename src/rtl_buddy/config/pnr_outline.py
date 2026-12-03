"""Rectilinear outlines for `floorplan.die-area` and `floorplan.core-area`.

An outline is a simple polygon whose edges are all horizontal or vertical, given as its vertices in microns. The checks here are exact: they cut both outlines along every vertex coordinate into a grid of cells and compare the cells, which is enough for axis-aligned shapes.
"""

from __future__ import annotations

from itertools import pairwise

Point = tuple[float, float]
Outline = tuple[Point, ...]

# Coordinates are written to the nanometre, so closer values are the same point.
_EPS = 1e-6


def same(a: float, b: float) -> bool:
    return abs(a - b) <= _EPS


def edges(outline: Outline) -> list[tuple[Point, Point]]:
    """The outline's edges, each `(start, end)`, closing back to the first vertex."""
    return list(pairwise(outline + outline[:1]))


def problem(outline: Outline) -> str | None:
    """Why `outline` is not a simple rectilinear polygon, or None when it is."""
    n = len(outline)
    if n < 4:
        return f"has {n} vertices; an outline needs at least 4"
    if n % 2:
        return f"has {n} vertices; a rectilinear outline has an even number"
    for i, ((x0, y0), (x1, y1)) in enumerate(edges(outline)):
        j = (i + 1) % n
        if same(x0, x1) and same(y0, y1):
            return f"repeats vertex {i} as vertex {j}"
        if not (same(x0, x1) or same(y0, y1)):
            return (
                f"edge from vertex {i} {[x0, y0]} to vertex {j} {[x1, y1]} is "
                "not horizontal or vertical"
            )
    sides = edges(outline)
    for i in range(n):
        if _vertical(sides[i]) == _vertical(sides[(i + 1) % n]):
            return f"vertex {(i + 1) % n} is not a corner: its two edges are in line"
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _touch(sides[i], sides[j]):
                return f"edges {i} and {j} cross or touch; the outline must not cross itself"
    return None


def _vertical(edge: tuple[Point, Point]) -> bool:
    return same(edge[0][0], edge[1][0])


def _touch(a: tuple[Point, Point], b: tuple[Point, Point]) -> bool:
    """Whether two axis-aligned segments share a point."""
    ax0, ax1 = sorted((a[0][0], a[1][0]))
    ay0, ay1 = sorted((a[0][1], a[1][1]))
    bx0, bx1 = sorted((b[0][0], b[1][0]))
    by0, by1 = sorted((b[0][1], b[1][1]))
    return (
        ax0 <= bx1 + _EPS
        and bx0 <= ax1 + _EPS
        and ay0 <= by1 + _EPS
        and by0 <= ay1 + _EPS
    )


def from_rect(rect: tuple[float, float, float, float]) -> Outline:
    """A rectangle `(x0, y0, x1, y1)` as its four corners, counter-clockwise from the lower left."""
    x0, y0, x1, y1 = rect
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def bbox(outline: Outline) -> tuple[float, float, float, float]:
    xs = [x for x, _ in outline]
    ys = [y for _, y in outline]
    return min(xs), min(ys), max(xs), max(ys)


def area(outline: Outline) -> float:
    """The enclosed area, in square microns."""
    twice = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in edges(outline))
    return abs(twice) / 2


def contains_point(outline: Outline, x: float, y: float) -> bool:
    """Whether (x, y), which must not lie on the outline, is inside it (even-odd)."""
    inside = False
    for (x0, y0), (x1, y1) in edges(outline):
        if same(x0, x1) and x0 > x and min(y0, y1) <= y < max(y0, y1):
            inside = not inside
    return inside


def _cuts(values) -> list[float]:
    ordered = sorted(values)
    kept = [ordered[0]]
    for v in ordered[1:]:
        if not same(v, kept[-1]):
            kept.append(v)
    return kept


def _cells(*outlines: Outline):
    """The centres of the grid cells every vertex coordinate of `outlines` cuts the plane into."""
    xs = _cuts(x for o in outlines for x, _ in o)
    ys = _cuts(y for o in outlines for _, y in o)
    for xa, xb in pairwise(xs):
        for ya, yb in pairwise(ys):
            yield xa, ya, xb, yb


def inside(inner: Outline, outer: Outline) -> bool:
    """Whether `inner` lies within `outer`; shared edges count as inside."""
    for xa, ya, xb, yb in _cells(inner, outer):
        cx, cy = (xa + xb) / 2, (ya + yb) / 2
        if contains_point(inner, cx, cy) and not contains_point(outer, cx, cy):
            return False
    return True


def grown_inside(inner: Outline, outer: Outline, margin: float) -> bool:
    """Whether `inner` grown by `margin` on every side still lies within `outer`."""
    for xa, ya, xb, yb in _cells(inner):
        if not contains_point(inner, (xa + xb) / 2, (ya + yb) / 2):
            continue
        grown = from_rect((xa - margin, ya - margin, xb + margin, yb + margin))
        if not inside(grown, outer):
            return False
    return True


def margin(inner: Outline, outer: Outline) -> float:
    """The widest band around `inner` that stays within `outer`: the narrowest core-to-die gap."""
    xs = {x for x, _ in inner}
    ys = {y for _, y in inner}
    candidates = sorted(
        {abs(a - b) for a in xs for b, _ in outer}
        | {abs(a - b) for a in ys for _, b in outer}
    )
    best = 0.0
    lo, hi = 0, len(candidates) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if grown_inside(inner, outer, candidates[mid] - _EPS):
            best = candidates[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best
