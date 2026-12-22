"""Foundation edge / face finder rules, applied to SolidCraft's topology.

Foundation picks the edges a fillet rounds (and the faces a shell opens) with
rules: ``InDirectionFinderRule``, ``InBoxFinderRule``, ``AndFinderRule`` and so
on. SolidCraft picks them by point or by ``{body, index}``. So castcraft builds
the part up to the fillet, asks SolidCraft for the body's edges
(``model.edges``) or faces (``model.faces``), and keeps the ones the rule
matches, with the meaning CADbuildr's kernel gives each rule (replicad's
finders: a direction matches either way along it, ``inBox`` keeps the edges
whose midpoint is in the box).

SolidCraft reports an edge's start, end, midpoint and length, not its curve.
That is exact for straight edges and for circles and arcs (three points fix a
circle). A full circle's start and end coincide, so its plane is unknown: a
direction rule (``inDirection``, ``atAngle``, ``inPlane``) never matches one.
"""

from __future__ import annotations

import math
from typing import Any, Callable

Vec = tuple[float, float, float]

#: Edges a fillet or chamfer may pick. A seam (both sides the same face, as on
#: a cylinder) has no ``|`` in its name and is never rounded.
TOL = 1e-6
POINT_TOL = 1e-3


class SelectionError(Exception):
    """A rule castcraft cannot evaluate against SolidCraft's topology."""


def _v(p: Any) -> Vec:
    return (float(p[0]), float(p[1]), float(p[2]))


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a: Vec, k: float) -> Vec:
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec, b: Vec) -> Vec:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Vec) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Vec) -> Vec | None:
    n = _norm(a)
    return None if n < 1e-12 else _mul(a, 1.0 / n)


class Edge:
    """One edge as ``model.edges`` reports it, with what can be derived."""

    def __init__(self, raw: dict[str, Any]):
        self.raw = raw
        self.index = int(raw["index"])
        self.name = str(raw.get("name", ""))
        self.start = _v(raw["start"])
        self.end = _v(raw["end"])
        self.mid = _v(raw["mid"])
        self.length = float(raw["length"])
        chord = _norm(_sub(self.end, self.start))
        self.closed = chord < POINT_TOL
        self.straight = (not self.closed) and abs(chord - self.length) < max(
            1e-6, 1e-6 * self.length
        )
        self.center: Vec | None = None
        self.radius: float | None = None
        self.normal: Vec | None = None  # of a circle's plane
        if self.closed:
            # start and mid are opposite ends of a diameter.
            diameter = _norm(_sub(self.mid, self.start))
            if abs(math.pi * diameter - self.length) < 1e-3 * max(1.0, self.length):
                self.radius = diameter / 2
                self.center = _mul(_add(self.start, self.mid), 0.5)
        elif not self.straight:
            self._circle_through(self.start, self.mid, self.end)

    @property
    def seam(self) -> bool:
        return "|" not in self.name if self.name else False

    def _circle_through(self, a: Vec, b: Vec, c: Vec) -> None:
        ab, ac = _sub(b, a), _sub(c, a)
        n = _cross(ab, ac)
        nn = _dot(n, n)
        if nn < 1e-18:
            return
        center = _add(
            a,
            _mul(
                _add(
                    _mul(_cross(n, ab), _dot(ac, ac)),
                    _mul(_cross(ac, n), _dot(ab, ab)),
                ),
                1.0 / (2 * nn),
            ),
        )
        radius = _norm(_sub(a, center))
        # Only call it a circle when an arc of that radius has the reported length.
        u, w = _unit(_sub(a, center)), _unit(_sub(c, center))
        if u is None or w is None:
            return
        angle = math.acos(max(-1.0, min(1.0, _dot(u, w))))
        mid_side = _dot(_cross(_sub(a, center), _sub(b, center)), n)
        if mid_side < 0:
            angle = 2 * math.pi - angle
        if abs(radius * angle - self.length) < 1e-3 * max(1.0, self.length):
            self.center, self.radius, self.normal = center, radius, _unit(n)

    @property
    def curve_type(self) -> str:
        if self.straight:
            return "LINE"
        if self.radius is not None:
            return "CIRCLE"
        return "BSPLINE"

    def tangent(self) -> Vec | None:
        """The direction at the start, as replicad's ``tangentAt()`` gives it."""
        if self.straight:
            return _unit(_sub(self.end, self.start))
        if self.center is not None and self.normal is not None:
            return _unit(_cross(self.normal, _sub(self.start, self.center)))
        return None

    def distance_to(self, p: Vec) -> float:
        if self.straight:
            d = _sub(self.end, self.start)
            t = max(0.0, min(1.0, _dot(_sub(p, self.start), d) / _dot(d, d)))
            return _norm(_sub(p, _add(self.start, _mul(d, t))))
        if self.center is not None and self.normal is not None:
            # Distance to the full circle; close enough for an arc's own points.
            rel = _sub(p, self.center)
            h = _dot(rel, self.normal)
            radial = _norm(_sub(rel, _mul(self.normal, h)))
            return math.hypot(h, radial - (self.radius or 0.0))
        return min(_norm(_sub(p, q)) for q in (self.start, self.mid, self.end))

    def points(self) -> tuple[Vec, ...]:
        return (self.start, self.mid, self.end)


class Face:
    """One face as ``model.faces`` reports it."""

    def __init__(self, raw: dict[str, Any]):
        self.raw = raw
        self.index = int(raw["index"])
        self.name = str(raw.get("name", ""))
        self.point = _v(raw["point"])
        self.centroid = _v(raw.get("centroid") or raw["point"])
        normal = raw.get("plane_normal")
        self.normal: Vec | None = _v(normal) if normal else None
        #: A cylinder's axis and radius, when that is what the face is.
        self.cylinder: dict[str, Any] | None = raw.get("cylinder")
        self.area = float(raw.get("area") or 0.0)
        self.surface_type = str(raw.get("surface_type", ""))

    def distance_to(self, p: Vec) -> float:
        if self.normal is not None:
            return abs(_dot(_sub(p, self.point), self.normal))
        if self.cylinder:
            axis = _unit(_v(self.cylinder["axis"])) or (0.0, 0.0, 1.0)
            rel = _sub(p, _v(self.cylinder["origin"]))
            radial = _norm(_sub(rel, _mul(axis, _dot(rel, axis))))
            return abs(radial - float(self.cylinder["radius"]))
        return _norm(_sub(p, self.point))

    def points(self) -> tuple[Vec, ...]:
        return (self.point, self.centroid)


def _angle_ok(direction: Vec | None, axis: Vec, angle_deg: float) -> bool:
    """replicad's ``atAngleWith``: the angle of |direction . axis|."""
    u = _unit(axis)
    if direction is None or u is None:
        return False
    a = math.acos(max(-1.0, min(1.0, abs(_dot(direction, u)))))
    return abs(a - math.radians(angle_deg)) < 1e-4


def _in_box(p: Vec, c1: Vec, c2: Vec) -> bool:
    return all(
        min(c1[i], c2[i]) - TOL <= p[i] <= max(c1[i], c2[i]) + TOL for i in range(3)
    )


def _direction(item: Edge | Face) -> Vec | None:
    return item.tangent() if isinstance(item, Edge) else item.normal


def _sort_key(item: Edge | Face, by: str) -> float:
    if by == "LENGTH":
        return item.length if isinstance(item, Edge) else 0.0
    if by == "RADIUS":
        return (item.radius or 0.0) if isinstance(item, Edge) else 0.0
    if by == "AREA":
        return item.area if isinstance(item, Face) else 0.0
    if by == "DISTANCE":
        p = item.start if isinstance(item, Edge) else item.point
        return _norm(p)
    return 0.0


def needs_faces(rule: dict[str, Any] | None) -> bool:
    """An edge rule that also has to look at the body's faces."""
    if rule is None:
        return False
    if rule["kind"] == "onFace":
        return True
    inner = [*rule.get("rules", []), *([rule["rule"]] if "rule" in rule else [])]
    return any(needs_faces(r) for r in inner)


def matches(
    items: list[Any], rule: dict[str, Any], faces: list[Face] | None = None
) -> list[Any]:
    """The items (``Edge`` or ``Face``) ``rule`` keeps, in their order.

    ``faces`` are the body's faces, for an ``onFace`` rule on edges.
    """
    kind = rule["kind"]
    one: Callable[[Any], bool] | None = None
    if kind == "and":
        out = items
        for sub in rule["rules"]:
            out = matches(out, sub, faces)
        return out
    if kind == "either":
        keep: set[int] = set()
        for sub in rule["rules"]:
            keep.update(id(i) for i in matches(items, sub, faces))
        return [i for i in items if id(i) in keep]
    if kind == "inBox":
        c1, c2 = _v(rule["corner1"]), _v(rule["corner2"])
        inside = [
            i
            for i in items
            if _in_box(i.mid if isinstance(i, Edge) else i.point, c1, c2)
        ]
        if inside:
            return inside
        return [i for i in items if any(_in_box(p, c1, c2) for p in i.points())]
    if kind == "onFace":
        # An edge is named after the two faces it bounds: ``left|right``.
        names = {f.name for f in matches(faces or [], rule["rule"])}
        return [
            i for i in items if isinstance(i, Edge) and names & set(i.name.split("|"))
        ]
    if kind == "sideFaces":
        # What a draft tilts: every wall that is not square to the pull.
        pull = _unit(_v(rule["pull"])) or (0.0, 0.0, 1.0)
        return [
            i
            for i in items
            if isinstance(i, Face)
            and (i.normal is None or abs(_dot(i.normal, pull)) < 0.25)
        ]
    if kind == "top":
        # The face furthest along a direction, and any level with it.
        way = _v(rule["direction"])
        flat = [
            i for i in items if isinstance(i, Face) and _angle_ok(i.normal, way, 0.0)
        ]
        height = max((_dot(i.point, way) for i in flat), default=0.0)
        return [i for i in flat if _dot(i.point, way) > height - POINT_TOL]
    if kind == "sortBy":
        inner = sorted(
            matches(items, rule["rule"], faces), key=lambda i: _sort_key(i, rule["by"])
        )
        take = rule.get("take")
        if take == "FIRST":
            return inner[:1]
        if take == "LAST":
            return inner[-1:]
        if take == "N":
            return inner[: max(1, int(rule.get("n") or 1))]
        return inner
    if kind in ("inDirection", "parallelToAxis"):
        axis = _v(rule["direction"])
        one = lambda i: _angle_ok(_direction(i), axis, 0.0)  # noqa: E731
    elif kind == "atAngle":
        axis, angle = _v(rule["direction"]), float(rule["angle"])
        one = lambda i: _angle_ok(_direction(i), axis, angle)  # noqa: E731
    elif kind == "inPlane":
        origin, normal = _v(rule["origin"]), _v(rule["normal"])
        origin = _add(origin, _mul(normal, float(rule.get("distance") or 0.0)))

        def one(i: Any) -> bool:
            if isinstance(i, Edge):
                on = abs(_dot(_sub(i.start, origin), normal)) < 1e-6
                if i.closed and i.normal is None:
                    # A closed edge reports no tangent; its middle tells.
                    return on and abs(_dot(_sub(i.mid, origin), normal)) < 1e-6
                return _angle_ok(i.tangent(), normal, 90.0) and on
            return _angle_ok(i.normal, normal, 0.0) and i.distance_to(origin) < 1e-6

    elif kind == "atDistance":
        p, d = _v(rule["point"]), float(rule["distance"])
        one = lambda i: abs(i.distance_to(p) - d) < 1e-4  # noqa: E731
    elif kind == "containsPoint":
        p = _v(rule["point"])
        one = lambda i: i.distance_to(p) < POINT_TOL  # noqa: E731
    elif kind in ("isCircle", "ofType"):
        wanted = "CIRCLE" if kind == "isCircle" else str(rule["type"]).upper()
        one = lambda i: isinstance(i, Edge) and i.curve_type == wanted  # noqa: E731
    elif kind == "lengthRange":
        lo, hi = float(rule["min"]), float(rule["max"])
        one = lambda i: isinstance(i, Edge) and lo <= i.length <= hi  # noqa: E731
    elif kind == "radiusRange":
        lo, hi = float(rule["min"]), float(rule["max"])
        one = lambda i: (  # noqa: E731
            isinstance(i, Edge) and i.radius is not None and lo <= i.radius <= hi
        )
    else:
        raise SelectionError(f"finder rule {kind!r} has no SolidCraft translation yet")
    return [i for i in items if one(i)]


def select_edges(
    raw: list[dict[str, Any]],
    rule: dict[str, Any] | None,
    faces: list[dict[str, Any]] | None = None,
    *,
    seams: bool = False,
) -> list[Edge]:
    """The edges a fillet or chamfer takes: all of them (seams left out) or the rule's.

    ``seams`` keeps the edges with one face, which on a surface are its rims.
    """
    edges = [e for e in (Edge(r) for r in raw) if seams or not e.seam]
    if rule is None:
        return edges
    return matches(edges, rule, [Face(f) for f in faces or []])


def select_faces(raw: list[dict[str, Any]], rule: dict[str, Any] | None) -> list[Face]:
    faces = [Face(r) for r in raw]
    return faces if rule is None else matches(faces, rule)


#: How far a rip's slot runs past each end of its edge, mm.
RIP_OVERSHOOT = 0.1


def corner_slot(
    edge: Edge, walls: list[Face], faces: list[Face]
) -> tuple[list[float], list[float], list[float], float, float]:
    """Where to cut along the corner ``edge`` of two flat walls.

    Returns the cut's sketch origin, its x and y directions (across the slot,
    and into the corner), the length along the edge and the depth.
    """
    n1, n2 = (w.normal for w in walls)
    along = _unit(_sub(edge.end, edge.start))
    out = _unit(_add(n1, n2))  # type: ignore[arg-type]
    if along is None or out is None:
        raise SelectionError("the two walls of a rip are parallel")
    # The wall's other side: the nearest face behind it that faces away.
    behind = [
        -_dot(_sub(f.point, edge.mid), n1)  # type: ignore[arg-type]
        for f in faces
        if f.normal is not None and _dot(f.normal, n1) < -1 + 1e-6  # type: ignore[arg-type]
    ]
    thickness = min((d for d in behind if d > TOL), default=0.0)
    if not thickness:
        raise SelectionError("a rip needs a thin-walled body")
    inward = _mul(out, -1.0)
    # Sketch normal = x cross y must run along the edge.
    across = _cross(inward, along)
    origin = _sub(edge.start, _mul(along, RIP_OVERSHOOT))
    length = edge.length + 2 * RIP_OVERSHOOT
    return list(origin), list(across), list(inward), length, 2 * thickness
