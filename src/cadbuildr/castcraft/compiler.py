"""Foundation DAG -> SolidCraft command script.

SolidCraft drives its UI, CLI, MCP server and plugins through one JSON command
catalog. A script is ``{"commands": [{"command", "params"}]}``;
``solidcraft-cli run``, the desktop control channel's ``engine.batch`` and the
MCP ``batch`` tool all take that shape. Compiling to it means a CADbuildr build
lands as native sketches and features in SolidCraft's History bar, not as an
imported solid.

Per foundation operation the script makes one SolidCraft sketch holding just
that operation's profile, and one feature built on it. One sketch per operation
is deliberate: a foundation sketch can hold shapes that several operations use,
and in SolidCraft a region drawn inside another becomes a hole, so sharing the
sketch would change the geometry.

Each foundation part becomes one named body. Its first solid makes the body;
later operations name it as their only target, so a part never joins or cuts a
neighbour it touches in an assembly.

Fillets, chamfers and shells pick edges or faces with foundation's finder
rules, which only the built body can answer. Their commands carry a
``"select"`` entry instead of the edges; ``staged.resolve`` builds the part up
to that step, asks SolidCraft for the body's edges or faces, applies the rule
(``selection``) and fills the command in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .geometry import Quat, Vec3, clean, clean_vec, compose, rotate

#: Closed shapes drawn as a chain of Line / Arc segments, and the dep listing them.
_SEGMENT_DEP = {
    "Rectangle": "lines",
    "Square": "lines",
    "Polygon": "lines",
    "Hexagon": "lines",
    "CustomClosedShape": "primitives",
}

#: Finder rules castcraft evaluates (see ``selection``), by foundation node type.
_RULES = {
    "AndFinderRule": "and",
    "EitherFinderRule": "either",
    "InBoxFinderRule": "inBox",
    "InDirectionFinderRule": "inDirection",
    "InPlaneFinderRule": "inPlane",
    "AtAngleFinderRule": "atAngle",
    "AtDistanceFinderRule": "atDistance",
    "ContainsPointFinderRule": "containsPoint",
    "IsCircleRule": "isCircle",
    "OfTypeRule": "ofType",
    "ParallelToAxisRule": "parallelToAxis",
    "LengthRangeRule": "lengthRange",
    "RadiusRangeRule": "radiusRange",
    "SortByRule": "sortBy",
}

#: Operations that add or remove material from a profile.
_SOLID_OPS = ("Extrusion", "Lathe")

#: Every foundation node type this compiler reads.
SUPPORTED_NODE_TYPES = frozenset(
    {
        "FloatParameter",
        "IntParameter",
        "BoolParameter",
        "StringParameter",
        "Point",
        "SketchOrigin",
        "Line",
        "Arc",
        "Circle",
        "Ellipse",
        *_SEGMENT_DEP,
        "Frame",
        "Plane",
        "Sketch",
        "Axis",
        "Extrusion",
        "Lathe",
        "Fillet",
        "Chamfer",
        "Shell",
        "LinearPattern",
        "PolarPattern",
        "Point3D",
        "EdgeFinder",
        "FaceFinder",
        *_RULES,
        "PartRoot",
        "AssemblyRoot",
    }
)

#: Operations on the body built so far.
_MODIFIERS = ("Fillet", "Chamfer", "Shell", "LinearPattern", "PolarPattern")

#: The id the revolve axis gets inside its sketch.
LATHE_AXIS_ID = "cadbuildr_axis"


@dataclass
class Problem:
    """Something in the DAG the script does not carry."""

    node_id: str
    node_type: str
    message: str

    def __str__(self) -> str:
        return f"{self.node_type} {self.node_id[:8]}: {self.message}"


@dataclass
class FeatureRef:
    """A named timeline step the script creates, tied back to its DAG node."""

    name: str
    command: str
    node_id: str
    node_type: str
    part: str


@dataclass
class Script:
    """A compiled build: the command script and what it maps to."""

    commands: list[dict[str, Any]] = field(default_factory=list)
    features: list[FeatureRef] = field(default_factory=list)
    #: Operations and shapes left out. Not empty means the script is incomplete.
    unsupported: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)

    @property
    def needs_topology(self) -> bool:
        """Some step picks edges or faces with a rule: build it with ``staged``."""
        return any("select" in c for c in self.commands)

    def to_json(self) -> dict[str, Any]:
        """The shape ``solidcraft-cli run`` and ``engine.batch`` accept.

        Only for a script with no rule-picked step: run one that has them
        through ``engine.build`` or ``App.push``, which fill the picks in.
        """
        if self.needs_topology:
            raise ValueError(
                "this script picks edges or faces by rule; build it with engine.build or App.push"
            )
        return {"commands": self.commands}

    @property
    def sketch_names(self) -> list[str]:
        return [f.name for f in self.features if f.command == "sketch.create"]

    @property
    def feature_names(self) -> list[str]:
        return [f.name for f in self.features]


class UnsupportedError(Exception):
    """Raised by ``compile_dag(strict=True)`` when the script would be incomplete."""

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("; ".join(str(p) for p in problems))


class _NodeError(Exception):
    def __init__(self, node_id: str, node_type: str, message: str):
        super().__init__(message)
        self.problem = Problem(node_id, node_type, message)


@dataclass
class _Node:
    id: str
    type: str
    params: dict[str, Any]
    deps: dict[str, Any]


def _ids(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [i for item in value for i in _ids(item)]
    return []


class _Resolver:
    """Reads DAG nodes into plain values, memoised per node id."""

    def __init__(self, dag: dict[str, Any]):
        names = {type_id: name for name, type_id in dag["serializableNodes"].items()}
        self.nodes: dict[str, _Node] = {}
        for node_id, raw in dag["DAG"].items():
            self.nodes[node_id] = _Node(
                id=node_id,
                type=names.get(raw["type"], f"unknown:{raw['type']}"),
                params=raw.get("params") or {},
                deps=raw.get("deps") or {},
            )
        self._frames: dict[str, tuple[Vec3, Quat]] = {}

    def node(self, node_id: str, *expected: str) -> _Node:
        node = self.nodes.get(node_id)
        if node is None:
            raise _NodeError(node_id, "unknown", "referenced but not in the DAG")
        if expected and node.type not in expected:
            raise _NodeError(
                node_id,
                node.type,
                f"expected {' | '.join(expected)}, found {node.type}",
            )
        return node

    def dep(self, node: _Node, key: str) -> str:
        value = node.deps.get(key)
        if not isinstance(value, str):
            raise _NodeError(node.id, node.type, f"missing its '{key}' dependency")
        return value

    def number(self, node_id: str) -> float:
        node = self.node(node_id, "FloatParameter", "IntParameter")
        value = node.params.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _NodeError(node_id, node.type, "has no numeric value")
        return float(value)

    def boolean(self, node_id: str) -> bool:
        return self.node(node_id, "BoolParameter").params.get("value") is True

    def string(self, node_id: str) -> str:
        value = self.node(node_id, "StringParameter").params.get("value")
        return value if isinstance(value, str) else ""

    def point(self, node_id: str) -> tuple[float, float]:
        node = self.node(node_id, "Point", "SketchOrigin")
        if node.type == "SketchOrigin":
            return (0.0, 0.0)
        return (self.number(self.dep(node, "x")), self.number(self.dep(node, "y")))

    def segment(self, node_id: str, owner: _Node) -> dict[str, Any]:
        node = self.node(node_id)
        if node.type == "Line":
            return {
                "kind": "line",
                "p1": self.point(self.dep(node, "p1")),
                "p2": self.point(self.dep(node, "p2")),
            }
        if node.type == "Arc":
            # Foundation Arc: p1 and p3 are the ends, p2 a point the arc passes through.
            return {
                "kind": "arc",
                "p1": self.point(self.dep(node, "p1")),
                "p2": self.point(self.dep(node, "p2")),
                "p3": self.point(self.dep(node, "p3")),
            }
        raise _NodeError(
            node_id,
            node.type,
            f"{owner.type} segment of type {node.type} is not supported (lines and three-point arcs are)",
        )

    def shape(self, node_id: str) -> dict[str, Any]:
        node = self.node(node_id)
        if node.type == "Circle":
            return {
                "kind": "circle",
                "center": self.point(self.dep(node, "center")),
                "radius": self.number(self.dep(node, "radius")),
            }
        if node.type == "Ellipse":
            return {
                "kind": "ellipse",
                "center": self.point(self.dep(node, "center")),
                "a": self.number(self.dep(node, "a")),
                "b": self.number(self.dep(node, "b")),
            }
        segment_dep = _SEGMENT_DEP.get(node.type)
        if segment_dep:
            segments = [self.segment(i, node) for i in _ids(node.deps.get(segment_dep))]
            if not segments:
                raise _NodeError(node_id, node.type, "has no segments")
            return {"kind": "closed", "segments": segments}
        raise _NodeError(
            node_id,
            node.type,
            f"{node.type} is not a profile shape this compiler can draw",
        )

    def frame(self, node_id: str) -> tuple[Vec3, Quat]:
        """World pose of a frame: its local pose composed up the top_frame chain."""
        cached = self._frames.get(node_id)
        if cached:
            return cached
        node = self.node(node_id, "Frame")
        position = node.params.get("position")
        quaternion = node.params.get("quaternion")
        if not (
            isinstance(position, list)
            and len(position) == 3
            and isinstance(quaternion, list)
            and len(quaternion) == 4
        ):
            raise _NodeError(
                node_id,
                node.type,
                "needs position [x, y, z] and quaternion [w, x, y, z]",
            )
        pose: tuple[Vec3, Quat] = (tuple(map(float, position)), tuple(map(float, quaternion)))  # type: ignore[assignment]
        parent = node.deps.get("top_frame")
        if isinstance(parent, str):
            pose = compose(self.frame(parent), pose)
        self._frames[node_id] = pose
        return pose

    def point3d(self, node_id: str) -> list[float]:
        node = self.node(node_id, "Point3D")
        return [self.number(self.dep(node, k)) for k in ("x", "y", "z")]

    def optional_number(self, node: _Node, key: str) -> float | None:
        value = node.deps.get(key)
        return self.number(value) if isinstance(value, str) else None

    def rule(self, node_id: str) -> dict[str, Any]:
        """A finder rule (or an EdgeFinder / FaceFinder) as ``selection`` reads it."""
        node = self.node(node_id)
        if node.type in ("EdgeFinder", "FaceFinder"):
            return self.rule(self.dep(node, "rule"))
        kind = _RULES.get(node.type)
        if kind is None:
            raise _NodeError(
                node_id,
                node.type,
                f"finder rule {node.type} has no SolidCraft translation yet",
            )
        if kind in ("and", "either"):
            return {
                "kind": kind,
                "rules": [self.rule(i) for i in _ids(node.deps.get("rules"))],
            }
        if kind == "inBox":
            return {
                "kind": kind,
                "corner1": self.point3d(self.dep(node, "corner1")),
                "corner2": self.point3d(self.dep(node, "corner2")),
            }
        if kind == "inDirection":
            return {
                "kind": kind,
                "direction": self.point3d(self.dep(node, "direction")),
            }
        if kind == "parallelToAxis":
            axis = self.string(self.dep(node, "axis")).upper()
            direction = {"X": [1, 0, 0], "Y": [0, 1, 0], "Z": [0, 0, 1]}.get(axis)
            if direction is None:
                raise _NodeError(node_id, node.type, f"axis {axis!r} is not X, Y or Z")
            return {"kind": kind, "direction": direction}
        if kind == "inPlane":
            plane = self.node(self.dep(node, "plane"), "Plane")
            position, quaternion = self.frame(self.dep(plane, "frame"))
            return {
                "kind": kind,
                "origin": list(position),
                "normal": list(rotate(quaternion, (0.0, 0.0, 1.0))),
                "distance": self.optional_number(node, "distance") or 0.0,
            }
        if kind == "atAngle":
            return {
                "kind": kind,
                "direction": self.point3d(self.dep(node, "direction")),
                "angle": self.number(self.dep(node, "angle")),
            }
        if kind == "atDistance":
            return {
                "kind": kind,
                "point": self.point3d(self.dep(node, "point")),
                "distance": self.number(self.dep(node, "distance")),
            }
        if kind == "containsPoint":
            return {"kind": kind, "point": self.point3d(self.dep(node, "point"))}
        if kind == "isCircle":
            return {"kind": kind}
        if kind == "ofType":
            return {"kind": kind, "type": self.string(self.dep(node, "type_name"))}
        if kind in ("lengthRange", "radiusRange"):
            return {
                "kind": kind,
                "min": self.number(self.dep(node, "min")),
                "max": self.number(self.dep(node, "max")),
            }
        # sortBy
        n_id = node.deps.get("n")
        return {
            "kind": kind,
            "rule": self.rule(self.dep(node, "rule")),
            "by": self.string(self.dep(node, "by")).upper(),
            "take": self.string(self.dep(node, "take")).upper(),
            "n": int(self.number(n_id)) if isinstance(n_id, str) else 1,
        }

    def optional_rule(self, node: _Node, key: str) -> dict[str, Any] | None:
        value = node.deps.get(key)
        return self.rule(value) if isinstance(value, str) else None

    def modifier(self, node: _Node) -> dict[str, Any]:
        """A fillet, chamfer, shell or pattern: an operation on the body so far."""
        op: dict[str, Any] = {"node_id": node.id, "type": node.type, "cut": False}
        if node.type == "Fillet":
            if node.deps.get("radius_points"):
                raise _NodeError(
                    node.id,
                    node.type,
                    "a fillet with radius_points has no SolidCraft translation yet",
                )
            op["radius"] = self.number(self.dep(node, "radius"))
            op["radius_end"] = self.optional_number(node, "radius_end")
            op["rule"] = self.optional_rule(node, "edge_finder")
        elif node.type == "Chamfer":
            op["distance"] = self.number(self.dep(node, "radius"))
            op["distance2"] = self.optional_number(node, "distance2")
            op["angle"] = self.optional_number(node, "angle_deg")
            op["rule"] = self.optional_rule(node, "edge_finder")
        elif node.type == "Shell":
            op["thickness"] = self.number(self.dep(node, "thickness"))
            op["rule"] = self.optional_rule(node, "face_finder")
        elif node.type == "LinearPattern":
            shape = node.deps.get("shape")
            op["shape"] = shape if isinstance(shape, str) else None
            op["direction"] = self.point3d(self.dep(node, "direction"))
            op["count"] = int(self.number(self.dep(node, "count")))
            op["spacing"] = self.number(self.dep(node, "spacing"))
            direction2 = node.deps.get("direction2")
            count2 = node.deps.get("count2")
            op["count2"] = int(self.number(count2)) if isinstance(count2, str) else 1
            if isinstance(direction2, str) and op["count2"] > 1:
                op["direction2"] = self.point3d(direction2)
                op["spacing2"] = self.number(self.dep(node, "spacing2"))
        else:  # PolarPattern
            shape = node.deps.get("shape")
            op["shape"] = shape if isinstance(shape, str) else None
            op["count"] = int(self.number(self.dep(node, "count")))
            op["angle"] = self.optional_number(node, "angle")
            origin = node.deps.get("axis_origin")
            direction = node.deps.get("axis_direction")
            op["axis_origin"] = (
                self.point3d(origin) if isinstance(origin, str) else [0.0, 0.0, 0.0]
            )
            op["axis_direction"] = (
                self.point3d(direction)
                if isinstance(direction, str)
                else [0.0, 0.0, 1.0]
            )
        return op

    def sketch_pose(self, sketch_id: str) -> tuple[Vec3, Quat]:
        sketch = self.node(sketch_id, "Sketch")
        plane = self.node(self.dep(sketch, "plane"), "Plane")
        return self.frame(self.dep(plane, "frame"))

    def operation(self, node_id: str) -> dict[str, Any]:
        node = self.node(node_id)
        if node.type in _MODIFIERS:
            return self.modifier(node)
        if node.type not in _SOLID_OPS:
            raise _NodeError(
                node_id,
                node.type,
                f"operation {node.type} has no SolidCraft translation yet",
            )
        shapes = [self.shape(i) for i in _ids(node.deps.get("shape"))]
        if not shapes:
            raise _NodeError(node_id, node.type, "has no profile shape")
        sketch_id = self.dep(node, "sketch")
        cut_id = node.deps.get("cut")
        op: dict[str, Any] = {
            "node_id": node_id,
            "type": node.type,
            "sketch_id": sketch_id,
            "pose": self.sketch_pose(sketch_id),
            "shapes": shapes,
            "cut": self.boolean(cut_id) if isinstance(cut_id, str) else False,
        }
        if node.type == "Extrusion":
            start_id = node.deps.get("start")
            taper_id = node.deps.get("taper")
            op["start"] = self.number(start_id) if isinstance(start_id, str) else 0.0
            op["end"] = self.number(self.dep(node, "end"))
            op["taper"] = self.number(taper_id) if isinstance(taper_id, str) else 0.0
        else:
            axis = self.node(self.dep(node, "axis"), "Axis")
            line = self.node(self.dep(axis, "line"), "Line")
            op["axis"] = (
                self.point(self.dep(line, "p1")),
                self.point(self.dep(line, "p2")),
            )
        return op


# ---------------------------------------------------------------------------
# Emission
# ---------------------------------------------------------------------------


def plane_param(pose: tuple[Vec3, Quat]) -> Any:
    """The sketch plane SolidCraft should use.

    The world XY plane goes by name: it reads best in the History bar, and its
    sketch x / y are world +X / +Y as foundation's are. Every other plane is
    explicit, because SolidCraft's named XZ plane runs its sketch y along world
    -Z, which is not foundation's convention.
    """
    position, quaternion = pose
    w, x, y, z = quaternion
    identity = (
        all(abs(c) < 1e-9 for c in position)
        and abs(abs(w) - 1) < 1e-9
        and all(abs(c) < 1e-9 for c in (x, y, z))
    )
    if identity:
        return "XY"
    return {
        "origin": clean_vec(position),
        "x_dir": clean_vec(rotate(quaternion, (1.0, 0.0, 0.0))),
        "y_dir": clean_vec(rotate(quaternion, (0.0, 1.0, 0.0))),
    }


def _pt(p: tuple[float, float]) -> list[float]:
    return [clean(p[0]), clean(p[1])]


def _same(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9


def _is_line_polygon(segments: list[dict[str, Any]]) -> bool:
    """A closed chain made only of lines, each starting where the last ended."""
    if len(segments) < 3 or any(s["kind"] != "line" for s in segments):
        return False
    return all(
        _same(s["p2"], segments[(i + 1) % len(segments)]["p1"])
        for i, s in enumerate(segments)
    )


def shape_commands(shape: dict[str, Any]) -> list[dict[str, Any]]:
    if shape["kind"] == "circle":
        return [
            {
                "command": "sketch.circle.center",
                "params": {
                    "center": _pt(shape["center"]),
                    "radius": clean(shape["radius"]),
                },
            }
        ]
    if shape["kind"] == "ellipse":
        # Foundation's `a` runs along the sketch x axis and `b` along y;
        # SolidCraft wants the end of the major axis and the minor radius.
        cx, cy = shape["center"]
        along_x = shape["a"] >= shape["b"]
        major = (cx + shape["a"], cy) if along_x else (cx, cy + shape["b"])
        return [
            {
                "command": "sketch.ellipse",
                "params": {
                    "center": _pt(shape["center"]),
                    "major": _pt(major),
                    "minor_radius": clean(shape["b"] if along_x else shape["a"]),
                    "axes": False,
                },
            }
        ]
    segments = shape["segments"]
    if _is_line_polygon(segments):
        return [
            {
                "command": "sketch.line",
                "params": {"points": [_pt(s["p1"]) for s in segments], "closed": True},
            }
        ]
    commands = []
    for s in segments:
        if s["kind"] == "line":
            commands.append(
                {
                    "command": "sketch.line",
                    "params": {"points": [_pt(s["p1"]), _pt(s["p2"])]},
                }
            )
        else:
            commands.append(
                {
                    "command": "sketch.arc.three_point",
                    "params": {
                        "start": _pt(s["p1"]),
                        "through": _pt(s["p2"]),
                        "end": _pt(s["p3"]),
                    },
                }
            )
    return commands


def extrude_extent(start: float, end: float) -> dict[str, Any]:
    """Foundation extrudes from `start` to `end` along the sketch normal.

    SolidCraft takes a distance, a direction and an offset of the start plane.
    """
    lo, hi = min(start, end), max(start, end)
    distance = clean(hi - lo)
    if abs(lo) < 1e-9:
        return {"distance": distance}
    if abs(hi) < 1e-9:
        return {"distance": distance, "direction": "negative"}
    if abs(lo + hi) < 1e-9:
        return {"distance": distance, "direction": "symmetric"}
    return {"distance": distance, "start_offset": clean(lo)}


class _Emitter:
    def __init__(self, script: Script):
        self.script = script
        self._names: set[str] = set()
        self._cuts: set[str] = set()
        self._patterns: dict[str, dict[str, Any]] = {}

    def name(self, wanted: str) -> str:
        name, n = wanted, 2
        while name in self._names:
            name, n = f"{wanted} ({n})", n + 1
        self._names.add(name)
        return name

    def add(self, command: str, **params: Any) -> None:
        self.script.commands.append({"command": command, "params": params})

    def part(self, label: str, operations: list[dict[str, Any]]) -> None:
        has_body = False
        features: dict[str, str] = {}  # DAG node id -> the feature it became
        for index, op in enumerate(operations, start=1):
            if op["type"] in _MODIFIERS:
                if not has_body:
                    self._problem(
                        op,
                        f"{label}: operation {index} ({op['type']}) comes before the part has a body",
                    )
                    continue
                self.modifier(label, index, op, features)
                continue
            if op["cut"] and not has_body:
                self.script.unsupported.append(
                    Problem(
                        op["node_id"],
                        op["type"],
                        f"{label}: operation {index} is a cut but the part has no body yet",
                    )
                )
                continue
            sketch_name = self.name(f"{label} Sketch {index}")
            self.add("sketch.create", plane=plane_param(op["pose"]), name=sketch_name)
            self.script.features.append(
                FeatureRef(
                    sketch_name, "sketch.create", op["sketch_id"], "Sketch", label
                )
            )
            for shape in op["shapes"]:
                self.script.commands.extend(shape_commands(shape))
            if op["type"] == "Lathe":
                p1, p2 = op["axis"]
                self.add(
                    "sketch.line",
                    points=[_pt(p1), _pt(p2)],
                    construction=True,
                    ids=[LATHE_AXIS_ID],
                )
            self.add("sketch.finish")

            if op["cut"]:
                combine: dict[str, Any] = {"operation": "cut", "targets": [label]}
            elif has_body:
                combine = {"operation": "join", "targets": [label]}
            else:
                combine = {"operation": "new", "body_name": label}

            hole = _hole(op)
            if hole is not None:
                feature_name = self.name(f"{label} Hole {index}")
                self.add(
                    "solid.hole",
                    sketch=sketch_name,
                    diameter=hole["diameter"],
                    depth=hole["depth"],
                    targets=[label],
                    name=feature_name,
                )
                command = "solid.hole"
            elif op["type"] == "Extrusion":
                feature_name = self.name(
                    f"{label} {'Cut' if op['cut'] else 'Extrude'} {index}"
                )
                params = {
                    "sketch": sketch_name,
                    **extrude_extent(op["start"], op["end"]),
                    **combine,
                    "name": feature_name,
                }
                if abs(op["taper"]) > 1e-9:
                    params["taper"] = clean(op["taper"])
                    self.script.warnings.append(
                        Problem(
                            op["node_id"],
                            "Extrusion",
                            f"{feature_name}: taper {op['taper']} is passed as SolidCraft's draft angle; check its direction",
                        )
                    )
                self.add("solid.extrude", **params)
                command = "solid.extrude"
            else:
                feature_name = self.name(
                    f"{label} {'Revolve Cut' if op['cut'] else 'Revolve'} {index}"
                )
                self.add(
                    "solid.revolve",
                    sketch=sketch_name,
                    axis=LATHE_AXIS_ID,
                    **combine,
                    name=feature_name,
                )
                command = "solid.revolve"
            features[op["node_id"]] = feature_name
            if op["cut"]:
                self._cuts.add(op["node_id"])
            self.script.features.append(
                FeatureRef(feature_name, command, op["node_id"], op["type"], label)
            )
            if not op["cut"]:
                has_body = True

    def _problem(self, op: dict[str, Any], message: str) -> None:
        self.script.unsupported.append(Problem(op["node_id"], op["type"], message))

    def modifier(
        self, label: str, index: int, op: dict[str, Any], features: dict[str, str]
    ) -> None:
        kind = op["type"]
        if kind == "Fillet":
            name = self.name(f"{label} Fillet {index}")
            params: dict[str, Any] = {
                "radius": clean(op["radius"]),
                "body": label,
                "name": name,
            }
            if op["radius_end"] is not None:
                params.update(type="variable", radius2=clean(op["radius_end"]))
            step = {
                "command": "solid.fillet",
                "params": params,
                "select": {"kind": "edges", "body": label, "rule": op["rule"]},
            }
        elif kind == "Chamfer":
            name = self.name(f"{label} Chamfer {index}")
            params = {"distance": clean(op["distance"]), "body": label, "name": name}
            if op["distance2"] is not None:
                params["distance2"] = clean(op["distance2"])
            elif op["angle"] is not None:
                params["angle"] = clean(op["angle"])
            step = {
                "command": "solid.chamfer",
                "params": params,
                "select": {"kind": "edges", "body": label, "rule": op["rule"]},
            }
        elif kind == "Shell":
            name = self.name(f"{label} Shell {index}")
            params = {"thickness": clean(op["thickness"]), "body": label, "name": name}
            if op["rule"] is None:
                step = {"command": "solid.shell", "params": {**params, "faces": []}}
            else:
                step = {
                    "command": "solid.shell",
                    "params": params,
                    "select": {"kind": "faces", "body": label, "rule": op["rule"]},
                }
        else:
            inner = self._patterns.get(op["shape"])
            if inner is not None:
                # SolidCraft repeats only the seed of a patterned pattern. A
                # linear pattern of a one-direction linear pattern is the
                # inner one's second direction.
                if (
                    kind == "LinearPattern"
                    and inner["command"] == "solid.pattern.rectangular"
                    and "dir2" not in inner["params"]
                    and "direction2" not in op
                ):
                    inner["params"].update(
                        dir2=clean_vec(op["direction"]),
                        count2=op["count"],
                        spacing2=clean(op["spacing"]),
                    )
                    features[op["node_id"]] = inner["params"]["name"]
                    self._patterns[op["node_id"]] = inner
                    if op["shape"] in self._cuts:
                        self._cuts.add(op["node_id"])
                    return
                self._problem(
                    op,
                    f"{label}: a {kind} of a pattern has no SolidCraft translation yet; pattern the feature once, in two directions",
                )
                return
            name = self.name(f"{label} Pattern {index}")
            if op["shape"] is None:
                what: dict[str, Any] = {"bodies": [label], "join": True}
            elif op["shape"] in features:
                what = {"features": [features[op["shape"]]]}
            else:
                self._problem(
                    op,
                    f"{label}: {kind} repeats an operation castcraft did not build as a feature",
                )
                return
            if kind == "LinearPattern":
                params = {
                    **what,
                    "dir1": clean_vec(op["direction"]),
                    "count1": op["count"],
                    "spacing1": clean(op["spacing"]),
                }
                if "direction2" in op:
                    params.update(
                        dir2=clean_vec(op["direction2"]),
                        count2=op["count2"],
                        spacing2=clean(op["spacing2"]),
                    )
                command = "solid.pattern.rectangular"
            else:
                params = {
                    **what,
                    "axis": {
                        "origin": clean_vec(op["axis_origin"]),
                        "dir": clean_vec(op["axis_direction"]),
                    },
                    "count": op["count"],
                }
                if op["angle"] is not None and abs(op["angle"] - 360.0) > 1e-9:
                    params["angle"] = clean(op["angle"])
                command = "solid.pattern.circular"
            params["name"] = name
            step = {"command": command, "params": params}
            self._patterns[op["node_id"]] = step
            if op["shape"] in self._cuts:
                self._cuts.add(op["node_id"])
            if op["shape"] is not None and op["shape"] not in self._cuts:
                self.script.warnings.append(
                    Problem(
                        op["node_id"],
                        kind,
                        f"{name}: SolidCraft makes each copy of a feature that adds material a body of its own",
                    )
                )
        self.script.commands.append(step)
        self.script.features.append(
            FeatureRef(name, step["command"], op["node_id"], kind, label)
        )


def _hole(op: dict[str, Any]) -> dict[str, float] | None:
    """A cut extrusion that is a drilled hole: SolidCraft's Hole feature makes it.

    That is circles of one size, cut straight from the sketch plane (start 0,
    no taper). ``solid.hole`` drills from the sketch into the material on its
    side, as deep as the cut.
    """
    if op["type"] != "Extrusion" or not op["cut"] or abs(op["start"]) > 1e-9:
        return None
    if abs(op["taper"]) > 1e-9 or not op["shapes"]:
        return None
    radii = {s.get("radius") for s in op["shapes"] if s["kind"] == "circle"}
    if len(radii) != 1 or any(s["kind"] != "circle" for s in op["shapes"]):
        return None
    return {"diameter": clean(2 * radii.pop()), "depth": clean(abs(op["end"]))}


def _collect_parts(
    resolver: _Resolver, root_id: str, script: Script
) -> list[tuple[str, list[dict[str, Any]]]]:
    root = resolver.node(root_id, "PartRoot", "AssemblyRoot")
    if root.type == "AssemblyRoot":
        return [
            part
            for i in _ids(root.deps.get("components"))
            for part in _collect_parts(resolver, i, script)
        ]
    name_id = root.deps.get("name")
    name = (
        resolver.string(name_id) if isinstance(name_id, str) else ""
    ).strip() or "Part"
    operations = []
    for op_id in _ids(root.deps.get("operations")):
        try:
            operations.append(resolver.operation(op_id))
        except _NodeError as error:
            script.unsupported.append(error.problem)
    return [(name, operations)]


def compile_dag(dag: dict[str, Any], *, strict: bool = False) -> Script:
    """Compile a foundation DAG (``show_dag`` output) into a SolidCraft script.

    Operations the compiler cannot express are left out and listed in
    ``Script.unsupported``; with ``strict=True`` they raise instead.
    """
    script = Script()
    resolver = _Resolver(dag)
    emitter = _Emitter(script)
    used: set[str] = set()
    for name, operations in _collect_parts(resolver, dag["rootNodeId"], script):
        label, n = name, 2
        while label in used:
            label, n = f"{name} {n}", n + 1
        used.add(label)
        script.parts.append(label)
        emitter.part(label, operations)
    if strict and script.unsupported:
        raise UnsupportedError(script.unsupported)
    return script
