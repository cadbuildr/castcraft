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
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .geometry import Quat, Vec3, clean, clean_vec, compose, quat_multiply, rotate

#: Closed shapes drawn as a chain of Line / Arc segments, and the dep listing them.
_SEGMENT_DEP = {
    "Rectangle": "lines",
    "Square": "lines",
    "Polygon": "lines",
    "Hexagon": "lines",
    "CustomClosedShape": "primitives",
}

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
        "Bezier",
        "BSpline",
        "Spline",
        "EllipseArc",
        "Circle",
        "Ellipse",
        "Offset2D",
        "Trace",
        "SVGShape",
        "Text",
        "TextOnPath",
        "Point3D",
        "Spline3D",
        "Line3D",
        "Helix3D",
        "CompositeCurve",
        "ProjectedCurve",
        "IntersectionCurve",
        "IsoparametricCurve",
        "ProjectedEdges",
        "CustomOpenShape",
        *_SEGMENT_DEP,
        "Frame",
        "Plane",
        "Sketch",
        "Axis",
        "Extrusion",
        "Lathe",
        "Sphere",
        "Wedge",
        "Loft",
        "Sweep",
        "MultiSectionSweep",
        "BooleanOperation",
        "MoveBody",
        "DeleteBodies",
        "KeepBodies",
        "LinearPattern",
        "PolarPattern",
        "CurvePattern",
        "Mirror",
        "Scale",
        "BoundingBox",
        "Shell",
        "Split",
        "Fillet",
        "Chamfer",
        "VertexChamfer",
        "FullRound",
        "Draft",
        "PartingLineDraft",
        "OffsetFace",
        "MoveFace",
        "DeleteFace",
        "Emboss",
        "Wrap",
        "Rip",
        "Section",
        "Project",
        "ImportStep",
        "FillSurface",
        "SheetMetalFromSolid",
        "SheetMetalFormTool",
        "EdgeFinder",
        "FaceFinder",
        "ParallelToAxisRule",
        "InDirectionFinderRule",
        "InPlaneFinderRule",
        "AtAngleFinderRule",
        "InBoxFinderRule",
        "AtDistanceFinderRule",
        "ContainsPointFinderRule",
        "IsCircleRule",
        "LengthRangeRule",
        "RadiusRangeRule",
        "OfTypeRule",
        "OnFaceRule",
        "AndFinderRule",
        "EitherFinderRule",
        "SortByRule",
        "PlanarSurface",
        "ExtrudedSurface",
        "RevolvedSurface",
        "RuledSurface",
        "SurfaceLoft",
        "BoundarySurface",
        "OffsetSurface",
        "ExtendSurface",
        "Stitch",
        "Thicken",
        "Enclose",
        "EdgeRef",
        "SheetMetalToSolid",
        "SheetMetalBaseFlange",
        "SheetMetalEdgeFlange",
        "SheetMetalHem",
        "SheetMetalJog",
        "SheetMetalSketchedBend",
        "SheetMetalFold",
        "Unfold",
        "SheetMetalTab",
        "SheetMetalCut",
        "SheetMetalContourFlange",
        "SheetMetalLoftedBend",
        "SheetMetalMiterFlange",
        "SheetMetalBead",
        "SheetMetalDimple",
        "SheetMetalExtrudedHole",
        "SheetMetalCornerBreak",
        "SheetMetalCornerRelief",
        "SheetMetalClosedCorner",
        "PartRoot",
        "AssemblyRoot",
    }
)

#: Foundation sizes text by its em, SolidCraft by its capitals: Roboto's ratio.
_CAP_HEIGHT = 0.711

#: Finder rules, and the name ``selection`` knows each by.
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
    "OnFaceRule": "onFace",
}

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
        """Some step can only be finished once the body is built (see ``staged``)."""
        return any("select" in c or "open" in c for c in self.commands)

    def to_json(self) -> dict[str, Any]:
        """``{"commands": [...]}``, which ``engine.run_script`` runs.

        That is also the shape ``solidcraft-cli run`` and ``engine.batch`` take,
        as long as ``needs_topology`` is false: a step with ``"select"`` or
        ``"open"`` has to be filled in first, which ``engine.build``,
        ``engine.run_script`` and ``App.push`` do.
        """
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


class _NodeError(ValueError):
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
        if node.type == "Bezier":
            pts = [self.point(i) for i in _ids(node.deps.get("points"))]
            if len(pts) < 2:
                raise _NodeError(
                    node_id, node.type, "Bezier needs at least 2 control points"
                )
            return {"kind": "bezier", "points": pts}
        if node.type in ("BSpline", "Spline"):
            raw_pts = [self.point(i) for i in _ids(node.deps.get("points"))]
            # Deduplicate consecutive identical points (e.g. NACA airfoil LE/TE duplicates)
            pts: list[tuple[float, float]] = []
            for p in raw_pts:
                if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-6:
                    pts.append(p)
            if len(pts) < 2:
                raise _NodeError(
                    node_id, node.type, f"{node.type} needs at least 2 distinct points"
                )
            deg_id = node.deps.get("degree")
            deg = int(self.number(deg_id)) if isinstance(deg_id, str) else 3
            return {"kind": "bspline", "points": pts, "degree": deg}
        if node.type == "EllipseArc":
            return {
                "kind": "ellipse_arc",
                "center": self.point(self.dep(node, "center")),
                "a": self.number(self.dep(node, "a")),
                "b": self.number(self.dep(node, "b")),
                "start_angle": self.number(self.dep(node, "start_angle")),
                "end_angle": self.number(self.dep(node, "end_angle")),
            }
        raise _NodeError(
            node_id,
            node.type,
            f"{owner.type} segment of type {node.type} is not supported",
        )

    def _path_curve(self, node_id: str) -> dict[str, Any]:
        node = self.node(node_id)
        if node.type == "Circle":
            return {
                "kind": "circle",
                "center": self.point(self.dep(node, "center")),
                "radius": self.number(self.dep(node, "radius")),
            }
        return self.segment(node_id, node)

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
        if node.type == "Offset2D":
            return {
                "kind": "offset2d",
                "inner": self.shape(self.dep(node, "shape")),
                "distance": self.number(self.dep(node, "distance")),
            }
        if node.type == "Trace":
            pts = [self.point(i) for i in _ids(node.deps.get("path_points"))]
            if len(pts) < 2:
                raise _NodeError(
                    node_id, node.type, "Trace needs at least 2 path points"
                )
            return {
                "kind": "trace",
                "points": pts,
                "width": self.number(self.dep(node, "width")),
            }
        if node.type == "SVGShape":
            xs_id = node.deps.get("xshift")
            ys_id = node.deps.get("yshift")
            ang_id = node.deps.get("angle")
            sc_id = node.deps.get("scale")
            return {
                "kind": "svg",
                "svg": self.string(self.dep(node, "svg")),
                "xshift": self.number(xs_id) if isinstance(xs_id, str) else 0.0,
                "yshift": self.number(ys_id) if isinstance(ys_id, str) else 0.0,
                "angle": self.number(ang_id) if isinstance(ang_id, str) else 0.0,
                "scale": self.number(sc_id) if isinstance(sc_id, str) else 1.0,
            }
        if node.type == "Text":
            xs_id = node.deps.get("xshift")
            ys_id = node.deps.get("yshift")
            return {
                "kind": "text",
                "text": self.string(self.dep(node, "text")),
                "size": self.number(self.dep(node, "size")),
                "xshift": self.number(xs_id) if isinstance(xs_id, str) else 0.0,
                "yshift": self.number(ys_id) if isinstance(ys_id, str) else 0.0,
            }
        if node.type == "TextOnPath":
            raw_align = str(node.params.get("align", "START"))
            align = raw_align.split(".")[-1].split(":")[-1].strip(" '>\"").lower()
            align = {"start": "left", "end": "right"}.get(align, align)
            if align not in ("left", "center", "right"):
                align = "center"
            return {
                "kind": "text_on_path",
                "text": self.string(self.dep(node, "text")),
                "size": self.number(self.dep(node, "size")),
                "path": self._path_curve(self.dep(node, "path")),
                "align": align,
            }
        if node.type == "ProjectedEdges":
            return {
                "kind": "projected_edges",
                "body_id": self.dep(node, "body"),
            }
        if node.type == "CustomOpenShape":
            segments = [
                self.segment(i, node) for i in _ids(node.deps.get("primitives"))
            ]
            if not segments:
                raise _NodeError(node_id, node.type, "has no segments")
            return {"kind": "open", "segments": segments}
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

    def sketch_pose(self, sketch_id: str) -> tuple[Vec3, Quat]:
        sketch = self.node(sketch_id, "Sketch")
        plane = self.node(self.dep(sketch, "plane"), "Plane")
        return self.frame(self.dep(plane, "frame"))

    def point3d(self, node_id: str) -> Vec3:
        node = self.node(node_id, "Point3D")
        return (
            self.number(self.dep(node, "x")),
            self.number(self.dep(node, "y")),
            self.number(self.dep(node, "z")),
        )

    def curve3d(self, node_id: str) -> list[dict[str, Any]]:
        """Resolve a 3D curve (Spline3D, Line3D, Helix3D, CompositeCurve) into world-space segments."""
        node = self.node(node_id)
        if node.type == "Spline3D":
            pts = [self.point3d(i) for i in _ids(node.deps.get("points"))]
            if len(pts) == 2:
                return [{"kind": "line3d", "points": pts}]
            return [{"kind": "spline3d", "points": pts}]
        if node.type == "Line3D":
            p1 = self.point3d(self.dep(node, "p1"))
            p2 = self.point3d(self.dep(node, "p2"))
            return [{"kind": "line3d", "points": [p1, p2]}]
        if node.type == "Helix3D":
            pitch = self.number(self.dep(node, "pitch"))
            height = self.number(self.dep(node, "height"))
            radius = self.number(self.dep(node, "radius"))
            center = self.point3d(self.dep(node, "center"))
            axis_d = self.point3d(self.dep(node, "dir"))
            lh_id = node.deps.get("lefthand")
            lefthand = self.boolean(lh_id) if isinstance(lh_id, str) else False
            ln = math.sqrt(axis_d[0] ** 2 + axis_d[1] ** 2 + axis_d[2] ** 2) or 1.0
            uz = (axis_d[0] / ln, axis_d[1] / ln, axis_d[2] / ln)
            ref = (1.0, 0.0, 0.0) if abs(uz[0]) < 0.9 else (0.0, 1.0, 0.0)
            ux = (
                uz[1] * ref[2] - uz[2] * ref[1],
                uz[2] * ref[0] - uz[0] * ref[2],
                uz[0] * ref[1] - uz[1] * ref[0],
            )
            uln = math.sqrt(ux[0] ** 2 + ux[1] ** 2 + ux[2] ** 2) or 1.0
            ux = (ux[0] / uln, ux[1] / uln, ux[2] / uln)
            uy = (
                uz[1] * ux[2] - uz[2] * ux[1],
                uz[2] * ux[0] - uz[0] * ux[2],
                uz[0] * ux[1] - uz[1] * ux[0],
            )
            turns = height / pitch if abs(pitch) > 1e-9 else 1.0
            n_pts = max(12, int(abs(turns) * 8) + 1)
            sign = -1.0 if lefthand else 1.0
            pts: list[Vec3] = []
            for i in range(n_pts):
                frac = i / (n_pts - 1)
                theta = sign * 2.0 * math.pi * turns * frac
                z_off = height * frac
                c, s = math.cos(theta), math.sin(theta)
                pts.append(
                    (
                        center[0] + radius * (c * ux[0] + s * uy[0]) + z_off * uz[0],
                        center[1] + radius * (c * ux[1] + s * uy[1]) + z_off * uz[1],
                        center[2] + radius * (c * ux[2] + s * uy[2]) + z_off * uz[2],
                    )
                )
            return [
                {
                    "kind": "helix3d",
                    "points": pts,
                    "pitch": pitch,
                    "height": height,
                    "radius": radius,
                    "center": center,
                    "dir": axis_d,
                }
            ]
        if node.type == "IntersectionCurve":
            f_id = self.dep(node, "first")
            s_id = self.dep(node, "second")
            f_node = self.node(f_id)
            s_node = self.node(s_id)
            surf_types = {
                "PlanarSurface",
                "ExtrudedSurface",
                "RevolvedSurface",
                "RuledSurface",
                "SurfaceLoft",
                "BoundarySurface",
                "FillSurface",
                "OffsetSurface",
                "ExtendSurface",
            }
            return [
                {
                    "kind": "intersection_curve",
                    "first_id": f_id,
                    "first_is_surface": f_node.type in surf_types,
                    "first_op": (
                        self.surface(f_id)
                        if f_node.type in surf_types
                        else self.operation(f_id)
                    ),
                    "second_id": s_id,
                    "second_is_surface": s_node.type in surf_types,
                    "second_op": (
                        self.surface(s_id)
                        if s_node.type in surf_types
                        else self.operation(s_id)
                    ),
                }
            ]
        if node.type == "IsoparametricCurve":
            raw_dir = (
                str(node.params.get("direction", "V"))
                .split(".")[-1]
                .split(":")[-1]
                .strip(" '>\"")
                .lower()
            )
            return [
                {
                    "kind": "iso_curve",
                    "surface": self.surface(self.dep(node, "surface")),
                    "direction": "u" if raw_dir == "u" else "v",
                }
            ]
        if node.type == "CompositeCurve":
            segs: list[dict[str, Any]] = []
            for cid in _ids(node.deps.get("curves")):
                segs.extend(self.curve3d(cid))
            return segs
        if node.type == "ProjectedCurve":
            inner_segs = self.curve3d(self.dep(node, "curve"))
            plane_node = self.node(self.dep(node, "plane"), "Plane")
            p_orig, p_quat = self.frame(self.dep(plane_node, "frame"))
            normal = rotate(p_quat, (0.0, 0.0, 1.0))
            out_segs = []
            for seg in inner_segs:
                proj_pts = []
                for pt in seg["points"]:
                    dx, dy, dz = pt[0] - p_orig[0], pt[1] - p_orig[1], pt[2] - p_orig[2]
                    d = dx * normal[0] + dy * normal[1] + dz * normal[2]
                    proj_pts.append(
                        (
                            pt[0] - d * normal[0],
                            pt[1] - d * normal[1],
                            pt[2] - d * normal[2],
                        )
                    )
                out_segs.append({"kind": seg["kind"], "points": proj_pts})
            return out_segs
        raise _NodeError(
            node_id, node.type, f"3D curve type {node.type} is not supported yet"
        )

    def surface(self, node_id: str) -> dict[str, Any]:
        node = self.node(node_id)
        if node.type == "PlanarSurface":
            sk_id = self.dep(node, "sketch")
            return {
                "node_id": node_id,
                "type": "PlanarSurface",
                "pose": self.sketch_pose(sk_id),
                "shape": self.shape(self.dep(node, "shape")),
            }
        if node.type == "ExtrudedSurface":
            sk_id = self.dep(node, "sketch")
            return {
                "node_id": node_id,
                "type": "ExtrudedSurface",
                "pose": self.sketch_pose(sk_id),
                "shape": self.shape(self.dep(node, "shape")),
                "distance": self.number(self.dep(node, "distance")),
            }
        if node.type == "RevolvedSurface":
            sk_id = self.dep(node, "sketch")
            axis = self.node(self.dep(node, "axis"), "Axis")
            line = self.node(self.dep(axis, "line"), "Line")
            ang_id = node.deps.get("angle")
            return {
                "node_id": node_id,
                "type": "RevolvedSurface",
                "pose": self.sketch_pose(sk_id),
                "shape": self.shape(self.dep(node, "shape")),
                "axis": (
                    self.point(self.dep(line, "p1")),
                    self.point(self.dep(line, "p2")),
                ),
                "angle": self.number(ang_id) if isinstance(ang_id, str) else 360.0,
            }
        if node.type == "RuledSurface":
            s1 = self.dep(node, "start_sketch")
            s2 = self.dep(node, "end_sketch")
            return {
                "node_id": node_id,
                "type": "SurfaceLoft",
                "sections": [
                    {
                        "shape": self.shape(self.dep(node, "start")),
                        "pose": self.sketch_pose(s1),
                    },
                    {
                        "shape": self.shape(self.dep(node, "end")),
                        "pose": self.sketch_pose(s2),
                    },
                ],
                "ruled": True,
            }
        if node.type == "SurfaceLoft":
            shape_ids = _ids(node.deps.get("shapes"))
            sketch_ids = _ids(node.deps.get("sketchs") or node.deps.get("sketches"))
            ruled_id = node.deps.get("ruled")
            return {
                "node_id": node_id,
                "type": "SurfaceLoft",
                "sections": [
                    {"shape": self.shape(sh), "pose": self.sketch_pose(sk)}
                    for sh, sk in zip(shape_ids, sketch_ids)
                ],
                "ruled": self.boolean(ruled_id) if isinstance(ruled_id, str) else False,
            }
        if node.type == "BoundarySurface":
            curves = [self.curve3d(c) for c in _ids(node.deps.get("curves"))]
            return {"node_id": node_id, "type": "BoundarySurface", "curves": curves}
        if node.type == "OffsetSurface":
            return {
                "node_id": node_id,
                "type": "OffsetSurface",
                "surface": self.surface(self.dep(node, "surface")),
                "distance": self.number(self.dep(node, "distance")),
            }
        if node.type == "ExtendSurface":
            return {
                "node_id": node_id,
                "type": "ExtendSurface",
                "surface": self.surface(self.dep(node, "surface")),
                "distance": self.number(self.dep(node, "distance")),
            }
        if node.type == "FillSurface":
            sup_id = self.dep(node, "support")
            ef_id = node.deps.get("edge_finder")
            return {
                "node_id": node_id,
                "type": "FillSurface",
                "support": self.surface(sup_id),
                "rule": self.optional_rule(ef_id),
            }
        raise _NodeError(
            node_id,
            node.type,
            f"surface type {node.type} has no SolidCraft translation yet",
        )

    def _edge_ref_line(
        self, edge_ref_id: str
    ) -> tuple[tuple[float, float], tuple[float, float]] | None:
        line_id = self.node(edge_ref_id).deps.get("line")
        if not isinstance(line_id, str):
            return None
        line = self.node(line_id, "Line")
        return self.point(self.dep(line, "p1")), self.point(self.dep(line, "p2"))

    def _edge_ref_rule(self, edge_ref_id: str) -> dict[str, Any] | None:
        """The finder of an ``EdgeRef`` that picks its edge by rule."""
        node = self.node(edge_ref_id)
        return self.optional_rule(node.deps.get("finder"))

    def _edge_ref_point(
        self, edge_ref_id: str, base_pose: tuple[Vec3, Quat]
    ) -> tuple[float, float] | None:
        ref = self.node(edge_ref_id)
        line_id = ref.deps.get("line")
        if isinstance(line_id, str):
            line = self.node(line_id, "Line")
            p1 = self.point(self.dep(line, "p1"))
            p2 = self.point(self.dep(line, "p2"))
            return ((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5)
        return None

    def _sheet_chain(
        self, node_id: str
    ) -> tuple[list[dict[str, Any]], tuple[Vec3, Quat]]:
        """Unwind a SheetMetal* dependency chain from base flange to tip, returning (steps, base_pose)."""
        node = self.node(node_id)
        if node.type == "SheetMetalBaseFlange":
            sk_id = self.dep(node, "sketch")
            pose = self.sketch_pose(sk_id)
            t = self.number(self.dep(node, "thickness"))
            r_id = node.deps.get("default_bend_radius")
            k_id = node.deps.get("default_k_factor")
            r = self.number(r_id) if isinstance(r_id, str) else t
            k = self.number(k_id) if isinstance(k_id, str) else 0.44
            raw_dir = (
                str(node.params.get("direction", "POSITIVE"))
                .split(".")[-1]
                .split(":")[-1]
                .strip(" '>\"")
                .upper()
            )
            return (
                [
                    {
                        "node_id": node_id,
                        "type": "SheetMetalBaseFlange",
                        "pose": pose,
                        "shape": self.shape(self.dep(node, "profile")),
                        "thickness": t,
                        "bend_radius": r,
                        "k_factor": k,
                        "flip": raw_dir == "NEGATIVE",
                    }
                ],
                pose,
            )
        if node.type == "SheetMetalContourFlange":
            sk_id = self.dep(node, "sketch")
            pose = self.sketch_pose(sk_id)
            pts = [self.point(i) for i in _ids(node.deps.get("points"))]
            t = self.number(self.dep(node, "thickness"))
            r_id = node.deps.get("default_bend_radius")
            k_id = node.deps.get("default_k_factor")
            return (
                [
                    {
                        "node_id": node_id,
                        "type": "SheetMetalContourFlange",
                        "pose": pose,
                        "side": str(node.params.get("direction", "POSITIVE"))
                        .split(".")[-1]
                        .upper(),
                        "points": pts,
                        "extent": self.number(self.dep(node, "extent")),
                        "thickness": t,
                        "bend_radius": (
                            self.number(r_id) if isinstance(r_id, str) else t
                        ),
                        "k_factor": (
                            self.number(k_id) if isinstance(k_id, str) else 0.44
                        ),
                    }
                ],
                pose,
            )
        if node.type == "SheetMetalFromSolid":
            solid_id = self.dep(node, "solid")
            bf_id = node.deps.get("base_face")
            t = self.number(self.dep(node, "thickness"))
            r_id = node.deps.get("default_bend_radius")
            k_id = node.deps.get("default_k_factor")
            return (
                [
                    {
                        "node_id": node_id,
                        "type": "SheetMetalFromSolid",
                        "solid_op": self.operation(solid_id),
                        "face_rule": self.optional_rule(bf_id),
                        "thickness": t,
                        "bend_radius": (
                            self.number(r_id) if isinstance(r_id, str) else t
                        ),
                        "k_factor": (
                            self.number(k_id) if isinstance(k_id, str) else 0.44
                        ),
                    }
                ],
                ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0)),
            )
        if node.type == "SheetMetalLoftedBend":
            s1 = self.dep(node, "start_sketch")
            s2 = self.dep(node, "end_sketch")
            pose = self.sketch_pose(s1)
            return (
                [
                    {
                        "node_id": node_id,
                        "type": "SheetMetalLoftedBend",
                        "sections": [
                            {
                                "shape": self.shape(self.dep(node, "profile_start")),
                                "pose": pose,
                            },
                            {
                                "shape": self.shape(self.dep(node, "profile_end")),
                                "pose": self.sketch_pose(s2),
                            },
                        ],
                        "thickness": self.number(self.dep(node, "thickness")),
                    }
                ],
                pose,
            )
        # All other sheet metal ops wrap a `body` dep
        body_id = node.deps.get("body")
        if not isinstance(body_id, str):
            raise _NodeError(
                node_id,
                node.type,
                f"sheet metal node {node.type} has no SolidCraft translation yet",
            )
        steps, base_pose = self._sheet_chain(body_id)
        if node.type == "SheetMetalEdgeFlange":
            edge = self.dep(node, "edge")
            mid2 = self._edge_ref_point(edge, base_pose)
            raw_pos = (
                str(node.params.get("flange_position", "MATERIAL_INSIDE"))
                .split(".")[-1]
                .split(":")[-1]
                .strip(" '>\"")
                .upper()
            )
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalEdgeFlange",
                    "mid2": mid2,
                    "line2": self._edge_ref_line(edge),
                    "pose": base_pose,
                    "length": self.number(self.dep(node, "length")),
                    "bend_angle": self.number(self.dep(node, "bend_angle")),
                    "position": raw_pos,
                    "rule": self._edge_ref_rule(edge),
                    "flange": self.node(edge).deps.get("flange"),
                    "radius": self.optional_number(node, "bend_radius"),
                }
            )
        elif node.type == "SheetMetalHem":
            edge = self.dep(node, "edge")
            mid2 = self._edge_ref_point(edge, base_pose)
            gap_id = node.deps.get("gap_or_radius")
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalHem",
                    "mid2": mid2,
                    "line2": self._edge_ref_line(edge),
                    "pose": base_pose,
                    "length": self.number(self.dep(node, "length")),
                    "gap": self.number(gap_id) if isinstance(gap_id, str) else 0.0,
                    "rule": self._edge_ref_rule(edge),
                    "flange": self.node(edge).deps.get("flange"),
                    "hem_type": str(node.params.get("hem_type", "CLOSED"))
                    .split(".")[-1]
                    .upper(),
                }
            )
        elif node.type == "SheetMetalJog":
            line = self.node(self.dep(node, "line"), "Line")
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalJog",
                    "p1": self.point(self.dep(line, "p1")),
                    "p2": self.point(self.dep(line, "p2")),
                    "pose": base_pose,
                    "offset": self.number(self.dep(node, "offset")),
                    "jog_angle": self.number(self.dep(node, "jog_angle")),
                }
            )
        elif node.type == "SheetMetalSketchedBend":
            line = self.node(self.dep(node, "fold_line"), "Line")
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalSketchedBend",
                    "p1": self.point(self.dep(line, "p1")),
                    "p2": self.point(self.dep(line, "p2")),
                    "pose": base_pose,
                    "angle": self.number(self.dep(node, "angle")),
                }
            )
        elif node.type == "Unfold":
            steps.append({"node_id": node_id, "type": "Unfold"})
        elif node.type == "SheetMetalFold":
            steps.append({"node_id": node_id, "type": "SheetMetalFold"})
        elif node.type == "SheetMetalTab":
            sk_id = self.dep(node, "sketch")
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalTab",
                    "pose": self.sketch_pose(sk_id),
                    "shape": self.shape(self.dep(node, "profile")),
                }
            )
        elif node.type == "SheetMetalCut":
            sk_id = self.dep(node, "sketch")
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalCut",
                    "pose": self.sketch_pose(sk_id),
                    "shape": self.shape(self.dep(node, "profile")),
                }
            )
        elif node.type == "SheetMetalMiterFlange":
            sk_id = self.dep(node, "sketch")
            edges = [
                self._edge_ref_point(e, base_pose) for e in _ids(node.deps.get("edges"))
            ]
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalMiterFlange",
                    "edges": [e for e in edges if e is not None],
                    "base_pose": base_pose,
                    "pose": self.sketch_pose(sk_id),
                    "shape": self.shape(self.dep(node, "profile")),
                }
            )
        elif node.type == "SheetMetalFormTool":
            steps.append(
                {
                    "node_id": node_id,
                    "type": "SheetMetalFormTool",
                    "tool_op": self.operation(self.dep(node, "tool")),
                }
            )
        elif node.type in (
            "SheetMetalCornerBreak",
            "SheetMetalCornerRelief",
            "SheetMetalClosedCorner",
            "SheetMetalBead",
            "SheetMetalDimple",
            "SheetMetalExtrudedHole",
        ):
            steps.append({"node_id": node_id, "type": node.type})
        else:
            raise _NodeError(
                node_id,
                node.type,
                f"sheet metal op {node.type} has no SolidCraft translation yet",
            )
        return steps, base_pose

    def optional_id(self, node: _Node, key: str) -> str | None:
        value = node.deps.get(key)
        return value if isinstance(value, str) else None

    def optional_number(self, node: _Node, key: str) -> float | None:
        value = node.deps.get(key)
        return self.number(value) if isinstance(value, str) else None

    def optional_rule(self, node_id: Any) -> dict[str, Any] | None:
        """The rule of an optional finder; ``None`` picks everything."""
        return self.finder_rule(node_id) if isinstance(node_id, str) else None

    def axis_direction(self, axis: _Node) -> list[float]:
        """The world direction of a sketch axis."""
        line = self.node(self.dep(axis, "line"), "Line")
        p1, p2 = self.point(self.dep(line, "p1")), self.point(self.dep(line, "p2"))
        local = (p2[0] - p1[0], p2[1] - p1[1], 0.0)
        sketch = axis.deps.get("sketch")
        if not isinstance(sketch, str):
            return list(local)
        return list(rotate(self.sketch_pose(sketch)[1], local))

    def finder_rule(self, node_id: str) -> dict[str, Any]:
        """A finder rule (or an EdgeFinder / FaceFinder) as ``selection`` reads it."""
        node = self.node(node_id)
        if node.type in ("EdgeFinder", "FaceFinder"):
            return self.finder_rule(self.dep(node, "rule"))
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
                "rules": [self.finder_rule(i) for i in _ids(node.deps.get("rules"))],
            }
        if kind == "inBox":
            return {
                "kind": kind,
                "corner1": list(self.point3d(self.dep(node, "corner1"))),
                "corner2": list(self.point3d(self.dep(node, "corner2"))),
            }
        if kind == "inDirection":
            return {
                "kind": kind,
                "direction": list(self.point3d(self.dep(node, "direction"))),
            }
        if kind == "parallelToAxis":
            axis_node = self.node(self.dep(node, "axis"))
            if axis_node.type == "Axis":
                return {"kind": kind, "direction": self.axis_direction(axis_node)}
            axis = self.string(axis_node.id).strip().upper()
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
                "direction": list(self.point3d(self.dep(node, "direction"))),
                "angle": self.number(self.dep(node, "angle")),
            }
        if kind == "atDistance":
            return {
                "kind": kind,
                "point": list(self.point3d(self.dep(node, "point"))),
                "distance": self.number(self.dep(node, "distance")),
            }
        if kind == "containsPoint":
            return {"kind": kind, "point": list(self.point3d(self.dep(node, "point")))}
        if kind == "isCircle":
            return {"kind": kind}
        if kind == "onFace":
            return {
                "kind": kind,
                "rule": self.finder_rule(self.dep(node, "face_finder")),
            }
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
            "rule": self.finder_rule(self.dep(node, "rule")),
            "by": self.string(self.dep(node, "by")).upper(),
            "take": self.string(self.dep(node, "take")).upper(),
            "n": int(self.number(n_id)) if isinstance(n_id, str) else 1,
        }

    def operation(self, node_id: str) -> dict[str, Any]:
        node = self.node(node_id)
        if node.type == "ImportStep":
            fn_id = node.deps.get("filename")
            cut_id = node.deps.get("cut")
            return {
                "node_id": node_id,
                "type": "ImportStep",
                "content": self.string(self.dep(node, "content")),
                "filename": (
                    self.string(fn_id) if isinstance(fn_id, str) else "imported.step"
                ),
                "cut": self.boolean(cut_id) if isinstance(cut_id, str) else False,
            }
        if node.type == "Fillet":
            solid_id = node.deps.get("solid")
            ef_id = node.deps.get("edge_finder")
            re_id = node.deps.get("radius_end")
            return {
                "node_id": node_id,
                "type": "Fillet",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "radius": self.number(self.dep(node, "radius")),
                "radius_end": self.number(re_id) if isinstance(re_id, str) else None,
                "radius_points": sorted(
                    (
                        self.number(self.dep(p, "position")),
                        self.number(self.dep(p, "radius")),
                    )
                    for p in map(self.node, _ids(node.deps.get("radius_points")))
                ),
                "rule": self.optional_rule(ef_id),
                "cut": False,
            }
        if node.type == "Chamfer":
            solid_id = node.deps.get("solid")
            ef_id = node.deps.get("edge_finder")
            d2_id = node.deps.get("distance2")
            ang_id = node.deps.get("angle_deg")
            return {
                "node_id": node_id,
                "type": "Chamfer",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "distance": self.number(self.dep(node, "radius")),
                "distance2": self.number(d2_id) if isinstance(d2_id, str) else None,
                "angle_deg": self.number(ang_id) if isinstance(ang_id, str) else None,
                "rule": self.optional_rule(ef_id),
                "cut": False,
            }
        if node.type == "VertexChamfer":
            solid_id = node.deps.get("solid")
            verts = [self.point3d(v) for v in _ids(node.deps.get("vertices"))]
            return {
                "node_id": node_id,
                "type": "VertexChamfer",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "distance": self.number(self.dep(node, "distance")),
                "vertices": verts,
                "cut": False,
            }
        if node.type == "FullRound":
            solid_id = node.deps.get("solid")
            ff_id = node.deps.get("face_finder")
            return {
                "node_id": node_id,
                "type": "FullRound",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "rule": self.optional_rule(ff_id),
                "cut": False,
            }
        if node.type in ("Draft", "PartingLineDraft"):
            solid_id = node.deps.get("solid")
            np_name_id = node.deps.get("neutral_plane_name")
            np_id = node.deps.get("neutral_plane") or node.deps.get("parting_plane")
            plane_info = None
            if isinstance(np_id, str):
                pl = self.node(np_id, "Plane")
                orig, quat = self.frame(self.dep(pl, "frame"))
                plane_info = {
                    "origin": list(orig),
                    "normal": list(rotate(quat, (0.0, 0.0, 1.0))),
                }
            return {
                "node_id": node_id,
                "type": node.type,
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "angle_deg": self.number(self.dep(node, "angle_deg")),
                "neutral_plane_name": (
                    self.string(np_name_id).upper()
                    if isinstance(np_name_id, str)
                    else "XY"
                ),
                "neutral_plane": plane_info,
                "cut": False,
            }
        if node.type == "OffsetFace":
            solid_id = node.deps.get("solid")
            ff_id = node.deps.get("face_finder")
            return {
                "node_id": node_id,
                "type": "OffsetFace",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "distance": self.number(self.dep(node, "distance")),
                "rule": self.optional_rule(ff_id),
                "cut": False,
            }
        if node.type == "MoveFace":
            solid_id = node.deps.get("solid")
            ff_id = node.deps.get("face_finder")
            tr_id = node.deps.get("translation")
            ang_id = node.deps.get("rotation_angle")
            ax_id = node.deps.get("rotation_axis")
            orig_id = node.deps.get("rotation_origin")
            return {
                "node_id": node_id,
                "type": "MoveFace",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "rule": self.optional_rule(ff_id),
                "translation": (
                    self.point3d(tr_id) if isinstance(tr_id, str) else (0.0, 0.0, 0.0)
                ),
                "rotation_angle": (
                    self.number(ang_id) if isinstance(ang_id, str) else 0.0
                ),
                "rotation_axis": (
                    self.point3d(ax_id) if isinstance(ax_id, str) else (0.0, 0.0, 1.0)
                ),
                "rotation_origin": (
                    self.point3d(orig_id)
                    if isinstance(orig_id, str)
                    else (0.0, 0.0, 0.0)
                ),
                "cut": False,
            }
        if node.type == "DeleteFace":
            solid_id = node.deps.get("solid")
            ff_id = node.deps.get("face_finder")
            return {
                "node_id": node_id,
                "type": "DeleteFace",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "rule": self.optional_rule(ff_id),
                "cut": False,
            }
        if node.type in ("Emboss", "Wrap"):
            solid_id = node.deps.get("solid")
            sk_id = self.dep(node, "sketch")
            ff_id = node.deps.get("face")
            raw_mode = (
                str(node.params.get("mode", "RAISE"))
                .split(".")[-1]
                .split(":")[-1]
                .strip(" '>\"")
                .upper()
            )
            return {
                "node_id": node_id,
                "type": node.type,
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "pose": self.sketch_pose(sk_id),
                "shape": self.shape(self.dep(node, "profile")),
                "depth": self.number(self.dep(node, "depth")),
                "mode": "deboss" if raw_mode == "ENGRAVE" else "emboss",
                "face_rule": self.optional_rule(ff_id),
                "cut": False,
            }
        if node.type == "Rip":
            solid_id = node.deps.get("solid")
            return {
                "node_id": node_id,
                "type": "Rip",
                "gap": self.optional_number(node, "gap") or 0.5,
                "rule": self.optional_rule(node.deps.get("edge_finder")),
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "cut": False,
            }
        if node.type == "Section":
            solid_id = node.deps.get("solid")
            pn_id = node.deps.get("plane_name")
            return {
                "node_id": node_id,
                "type": "Split",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "plane_name": (
                    self.string(pn_id).upper() if isinstance(pn_id, str) else "XZ"
                ),
                "keep": "POSITIVE",
                "cut": False,
            }
        if node.type == "Project":
            shape_id = self.dep(node, "shape")
            return {
                "node_id": node_id,
                "type": "Project",
                "shape_id": shape_id,
                "shape_op": self.operation(shape_id),
                "plane_name": (
                    self.string(node.deps["target_plane_name"]).upper()
                    if isinstance(node.deps.get("target_plane_name"), str)
                    else "XY"
                ),
                "cut": False,
            }
        if node.type == "SheetMetalToSolid":
            steps, base_pose = self._sheet_chain(self.dep(node, "body"))
            return {
                "node_id": node_id,
                "type": "SheetMetalToSolid",
                "steps": steps,
                "base_pose": base_pose,
                "cut": False,
            }
        if node.type == "Shell":
            solid_id = node.deps.get("solid")
            ff_id = node.deps.get("face_finder")
            return {
                "node_id": node_id,
                "type": "Shell",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "thickness": self.number(self.dep(node, "thickness")),
                "face_rule": (
                    self.finder_rule(ff_id) if isinstance(ff_id, str) else None
                ),
                "cut": False,
            }
        if node.type == "Split":
            solid_id = node.deps.get("solid")
            keep_id = node.deps.get("keep")
            return {
                "node_id": node_id,
                "type": "Split",
                "solid_id": solid_id if isinstance(solid_id, str) else None,
                "solid_op": (
                    self.operation(solid_id) if isinstance(solid_id, str) else None
                ),
                "plane_name": (
                    self.string(self.dep(node, "plane_name")).upper()
                    if isinstance(node.deps.get("plane_name"), str)
                    else "XY"
                ),
                "keep": (
                    self.string(keep_id).upper()
                    if isinstance(keep_id, str)
                    else "POSITIVE"
                ),
                "cut": False,
            }
        if node.type == "Stitch":
            tol_id = node.deps.get("tolerance")
            return {
                "node_id": node_id,
                "type": "Stitch",
                "surfaces": [self.surface(s) for s in _ids(node.deps.get("surfaces"))],
                "tolerance": self.number(tol_id) if isinstance(tol_id, str) else 0.01,
                "cut": False,
            }
        if node.type == "Enclose":
            return {
                "node_id": node_id,
                "type": "Enclose",
                "surfaces": [self.surface(s) for s in _ids(node.deps.get("surfaces"))],
                "cut": False,
            }
        if node.type == "Thicken":
            bs_id = node.deps.get("both_sides")
            return {
                "node_id": node_id,
                "type": "Thicken",
                "surface": self.surface(self.dep(node, "surface")),
                "thickness": self.number(self.dep(node, "thickness")),
                "both_sides": self.boolean(bs_id) if isinstance(bs_id, str) else False,
                "cut": False,
            }
        if node.type == "Loft":
            shape_ids = _ids(node.deps.get("shapes"))
            sketch_ids = _ids(node.deps.get("sketchs") or node.deps.get("sketches"))
            if len(shape_ids) < 2 or len(shape_ids) != len(sketch_ids):
                raise _NodeError(
                    node_id,
                    node.type,
                    "Loft requires matching shapes and sketches (>=2)",
                )
            sections = [
                {"shape": self.shape(sh), "sketch_id": sk, "pose": self.sketch_pose(sk)}
                for sh, sk in zip(shape_ids, sketch_ids)
            ]
            guides = [self.curve3d(g) for g in _ids(node.deps.get("guides"))]
            cut_id = node.deps.get("cut")
            return {
                "node_id": node_id,
                "type": "Loft",
                "sections": sections,
                "guides": guides,
                "cut": self.boolean(cut_id) if isinstance(cut_id, str) else False,
            }
        if node.type == "Sweep":
            sketch_id = self.dep(node, "sketch")
            cut_id = node.deps.get("cut")
            twist_id = node.deps.get("twist")
            frenet_id = node.deps.get("frenet")
            return {
                "node_id": node_id,
                "type": "Sweep",
                "sketch_id": sketch_id,
                "pose": self.sketch_pose(sketch_id),
                "shape": self.shape(self.dep(node, "profile")),
                "path": self.curve3d(self.dep(node, "path")),
                "twist": self.number(twist_id) if isinstance(twist_id, str) else 0.0,
                "frenet": (
                    self.boolean(frenet_id) if isinstance(frenet_id, str) else True
                ),
                "cut": self.boolean(cut_id) if isinstance(cut_id, str) else False,
            }
        if node.type == "MultiSectionSweep":
            shape_ids = _ids(node.deps.get("profiles"))
            sketch_ids = _ids(node.deps.get("sketches") or node.deps.get("sketchs"))
            sections = [
                {"shape": self.shape(sh), "sketch_id": sk, "pose": self.sketch_pose(sk)}
                for sh, sk in zip(shape_ids, sketch_ids)
            ]
            cut_id = node.deps.get("cut")
            return {
                "node_id": node_id,
                "type": "MultiSectionSweep",
                "sections": sections,
                "path": self.curve3d(self.dep(node, "path")),
                "cut": self.boolean(cut_id) if isinstance(cut_id, str) else False,
            }
        if node.type == "BooleanOperation":
            raw_op = (
                str(node.params.get("op", "UNION"))
                .split(".")[-1]
                .split(":")[-1]
                .strip(" '>\"")
                .upper()
            )
            op_map = {
                "UNION": "join",
                "SUBTRACT": "cut",
                "DIFFERENCE": "cut",
                "INTERSECT": "intersect",
                "INTERSECTION": "intersect",
            }
            sc_op = op_map.get(raw_op, "join")
            target_id = self.dep(node, "target")
            tool_ids = _ids(node.deps.get("tools"))
            return {
                "node_id": node_id,
                "type": "BooleanOperation",
                "bool_op": sc_op,
                "target_id": target_id,
                "target_op": self.operation(target_id),
                "tool_ids": tool_ids,
                "tool_ops": [self.operation(tid) for tid in tool_ids],
                "cut": False,
            }
        if node.type == "MoveBody":
            shape_id = self.dep(node, "shape")
            tr_id = node.deps.get("translation")
            ang_id = node.deps.get("rotation_angle")
            ax_id = node.deps.get("rotation_axis")
            orig_id = node.deps.get("rotation_origin")
            return {
                "node_id": node_id,
                "type": "MoveBody",
                "shape_id": shape_id,
                "inner_op": self.operation(shape_id),
                "translation": (
                    self.point3d(tr_id) if isinstance(tr_id, str) else (0.0, 0.0, 0.0)
                ),
                "rotation_angle": (
                    self.number(ang_id) if isinstance(ang_id, str) else 0.0
                ),
                "rotation_axis": (
                    self.point3d(ax_id) if isinstance(ax_id, str) else (0.0, 0.0, 1.0)
                ),
                "rotation_origin": (
                    self.point3d(orig_id)
                    if isinstance(orig_id, str)
                    else (0.0, 0.0, 0.0)
                ),
                "cut": False,
            }
        if node.type in ("DeleteBodies", "KeepBodies"):
            return {
                "node_id": node_id,
                "type": node.type,
                "body_op_ids": _ids(node.deps.get("bodies")),
                "cut": False,
            }
        if node.type == "LinearPattern":
            shape_id = self.optional_id(node, "shape")
            d2_id = node.deps.get("direction2")
            c2_id = node.deps.get("count2")
            s2_id = node.deps.get("spacing2")
            return {
                "node_id": node_id,
                "type": "LinearPattern",
                "shape_id": shape_id,
                "shape_op": self.operation(shape_id) if shape_id else None,
                "dir1": self.point3d(self.dep(node, "direction")),
                "count1": int(self.number(self.dep(node, "count"))),
                "spacing1": self.number(self.dep(node, "spacing")),
                "dir2": self.point3d(d2_id) if isinstance(d2_id, str) else None,
                "count2": int(self.number(c2_id)) if isinstance(c2_id, str) else 1,
                "spacing2": self.number(s2_id) if isinstance(s2_id, str) else 0.0,
                "cut": False,
            }
        if node.type == "PolarPattern":
            shape_id = self.optional_id(node, "shape")
            angle = self.optional_number(node, "angle")
            origin = self.optional_id(node, "axis_origin")
            axis = self.optional_id(node, "axis_direction")
            return {
                "node_id": node_id,
                "type": "PolarPattern",
                "shape_id": shape_id,
                "shape_op": self.operation(shape_id) if shape_id else None,
                "count": int(self.number(self.dep(node, "count"))),
                "angle": 360.0 if angle is None else angle,
                "axis_origin": self.point3d(origin) if origin else (0.0, 0.0, 0.0),
                "axis_dir": self.point3d(axis) if axis else (0.0, 0.0, 1.0),
                "cut": False,
            }
        if node.type == "CurvePattern":
            shape_id = self.dep(node, "shape")
            align_id = node.deps.get("align_to_path")
            return {
                "node_id": node_id,
                "type": "CurvePattern",
                "shape_id": shape_id,
                "shape_op": self.operation(shape_id),
                "path": self.curve3d(self.dep(node, "path")),
                "count": int(self.number(self.dep(node, "count"))),
                "align_to_path": (
                    self.boolean(align_id) if isinstance(align_id, str) else False
                ),
                "cut": False,
            }
        if node.type == "Sphere":
            sketch_id = self.dep(node, "sketch")
            cut_id = node.deps.get("cut")
            return {
                "node_id": node_id,
                "type": "Sphere",
                "pose": self.sketch_pose(sketch_id),
                "center": self.point(self.dep(node, "center")),
                "radius": self.number(self.dep(node, "radius")),
                "cut": self.boolean(cut_id) if isinstance(cut_id, str) else False,
            }
        if node.type == "Wedge":
            c_id = node.deps.get("center")
            return {
                "node_id": node_id,
                "type": "Wedge",
                "center": self.point(c_id) if isinstance(c_id, str) else (0.0, 0.0),
                "dx": self.number(self.dep(node, "dx")),
                "dy": self.number(self.dep(node, "dy")),
                "dz": self.number(self.dep(node, "dz")),
                "ltx": self.number(self.dep(node, "ltx")),
                "cut": False,
            }
        if node.type == "Mirror":
            return {
                "node_id": node_id,
                "type": "Mirror",
                "shape_id": self.dep(node, "shape"),
                "plane_name": self.string(self.dep(node, "plane_name")).upper() or "XZ",
                "cut": False,
            }
        if node.type == "Scale":
            return {
                "node_id": node_id,
                "type": "Scale",
                "shape_id": self.dep(node, "shape"),
                "factor": self.number(self.dep(node, "factor")),
                "cut": False,
            }
        if node.type == "BoundingBox":
            shape_id = self.dep(node, "shape")
            return {
                "node_id": node_id,
                "type": "BoundingBox",
                "shape_id": shape_id,
                "inner_op": self.operation(shape_id),
                "cut": False,
            }
        if node.type not in ("Extrusion", "Lathe"):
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
            raw_ec = (
                str(node.params.get("end_condition", "BLIND"))
                .split(".")[-1]
                .split(":")[-1]
                .strip(" '>\"")
                .upper()
            )
            op["start"] = self.number(start_id) if isinstance(start_id, str) else 0.0
            op["end"] = self.number(self.dep(node, "end"))
            op["taper"] = self.number(taper_id) if isinstance(taper_id, str) else 0.0
            op["end_condition"] = raw_ec
            op["thin_wall"] = self.optional_number(node, "thin_wall")
        else:
            axis = self.node(self.dep(node, "axis"), "Axis")
            line = self.node(self.dep(axis, "line"), "Line")
            op["axis"] = (
                self.point(self.dep(line, "p1")),
                self.point(self.dep(line, "p2")),
            )
            angle = self.optional_number(node, "angle")
            op["angle"] = 360.0 if angle is None else angle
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


def _guess_open_curve_ids(cmds: list[dict[str, Any]]) -> list[str]:
    """Guess SolidCraft curve IDs created by open sketch commands in an empty sketch."""
    ids: list[str] = []
    l_n = a_n = s_n = c_n = 0
    for cmd in cmds:
        c = cmd["command"]
        if c == "sketch.line":
            pts = cmd["params"].get("points", [])
            for _ in range(max(1, len(pts) - 1)):
                l_n += 1
                ids.append(f"l{l_n}")
        elif c.startswith("sketch.arc"):
            a_n += 1
            ids.append(f"a{a_n}")
        elif c.startswith("sketch.spline"):
            s_n += 1
            ids.append(f"s{s_n}")
        elif c.startswith("sketch.circle"):
            c_n += 1
            ids.append(f"c{c_n}")
    return ids


def _is_line_polygon(segments: list[dict[str, Any]]) -> bool:
    """A closed chain made only of lines, each starting where the last ended."""
    if len(segments) < 3 or any(s["kind"] != "line" for s in segments):
        return False
    return all(
        _same(s["p2"], segments[(i + 1) % len(segments)]["p1"])
        for i, s in enumerate(segments)
    )


def _seg_endpoints(
    s: dict[str, Any],
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    k = s["kind"]
    if k == "line":
        return (s["p1"], s["p2"])
    if k == "arc":
        return (s["p1"], s["p3"])
    if k in ("bezier", "bspline"):
        return (s["points"][0], s["points"][-1])
    if k == "ellipse_arc":
        cx, cy = s["center"]
        a, b = s["a"], s["b"]
        return (
            (cx + a * math.cos(s["start_angle"]), cy + b * math.sin(s["start_angle"])),
            (cx + a * math.cos(s["end_angle"]), cy + b * math.sin(s["end_angle"])),
        )
    return None


def _snap_closed_commands(
    segments: list[dict[str, Any]], tol: float = 0.05
) -> list[dict[str, Any]]:
    """Emit segment commands for a closed chain, snapping tiny (<tol mm) endpoint gaps."""
    # First materialize sampled points for ellipse_arc so we can snap its endpoints directly.
    mat: list[dict[str, Any]] = []
    for s in segments:
        if s["kind"] == "ellipse_arc":
            cx, cy = s["center"]
            a, b = s["a"], s["b"]
            t0, t1 = s["start_angle"], s["end_angle"]
            n_pts = 25
            pts = [
                (
                    cx + a * math.cos(t0 + (t1 - t0) * i / (n_pts - 1)),
                    cy + b * math.sin(t0 + (t1 - t0) * i / (n_pts - 1)),
                )
                for i in range(n_pts)
            ]
            mat.append({"kind": "bspline", "points": pts, "degree": 3})
        elif s["kind"] in ("bezier", "bspline"):
            mat.append({**s, "points": list(s["points"])})
        else:
            mat.append(dict(s))

    # Snap any pair of segment endpoints within tol to their midpoint (or to the line/arc endpoint).
    def get_ends(seg: dict[str, Any]) -> list[tuple[str, tuple[float, float]]]:
        k = seg["kind"]
        if k == "line":
            return [("p1", seg["p1"]), ("p2", seg["p2"])]
        if k == "arc":
            return [("p1", seg["p1"]), ("p3", seg["p3"])]
        if k in ("bezier", "bspline"):
            return [("first", seg["points"][0]), ("last", seg["points"][-1])]
        return []

    def set_end(seg: dict[str, Any], tag: str, pt: tuple[float, float]) -> None:
        if tag in ("p1", "p2", "p3"):
            seg[tag] = pt
        elif tag == "first":
            seg["points"][0] = pt
        elif tag == "last":
            seg["points"][-1] = pt

    for i in range(len(mat)):
        for j in range(i + 1, len(mat)):
            for ti, pi in get_ends(mat[i]):
                for tj, pj in get_ends(mat[j]):
                    d = math.hypot(pi[0] - pj[0], pi[1] - pj[1])
                    if 1e-9 < d <= tol:
                        # Prefer snapping spline endpoints to exact line/arc endpoints
                        if mat[i]["kind"] in ("line", "arc") and mat[j]["kind"] not in (
                            "line",
                            "arc",
                        ):
                            set_end(mat[j], tj, pi)
                        else:
                            set_end(mat[i], ti, pj)

    commands: list[dict[str, Any]] = []
    if len(mat) == 1 and mat[0]["kind"] == "bspline":
        pts = mat[0]["points"]
        if len(pts) >= 3:
            d_close = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
            if d_close < 1e-4:
                return [
                    {
                        "command": "sketch.spline.fit_point",
                        "params": {
                            "points": [_pt(p) for p in pts[:-1]],
                            "periodic": True,
                        },
                    }
                ]
            # Airfoil-like closed curve with small or sharp trailing edge gap: spline + closing line
            commands.append(
                {
                    "command": "sketch.spline.fit_point",
                    "params": {"points": [_pt(p) for p in pts]},
                }
            )
            commands.append(
                {
                    "command": "sketch.line",
                    "params": {"points": [_pt(pts[-1]), _pt(pts[0])]},
                }
            )
            return commands
    for s in mat:
        commands.extend(_segment_commands(s))
    return commands


def _segment_commands(
    s: dict[str, Any], *, construction: bool = False
) -> list[dict[str, Any]]:
    extra = {"construction": True} if construction else {}
    kind = s["kind"]
    if kind == "line":
        return [
            {
                "command": "sketch.line",
                "params": {"points": [_pt(s["p1"]), _pt(s["p2"])], **extra},
            }
        ]
    if kind == "arc":
        return [
            {
                "command": "sketch.arc.three_point",
                "params": {
                    "start": _pt(s["p1"]),
                    "through": _pt(s["p2"]),
                    "end": _pt(s["p3"]),
                    **extra,
                },
            }
        ]
    if kind == "bezier":
        pts = [_pt(p) for p in s["points"]]
        return [
            {
                "command": "sketch.spline.control_point",
                "params": {"points": pts, "degree": min(len(pts) - 1, 9), **extra},
            }
        ]
    if kind == "bspline":
        pts = [_pt(p) for p in s["points"]]
        return [
            {"command": "sketch.spline.fit_point", "params": {"points": pts, **extra}}
        ]
    if kind == "ellipse_arc":
        cx, cy = s["center"]
        a, b = s["a"], s["b"]
        t0, t1 = s["start_angle"], s["end_angle"]
        n_pts = 25
        pts = [
            _pt(
                (
                    cx + a * math.cos(t0 + (t1 - t0) * i / (n_pts - 1)),
                    cy + b * math.sin(t0 + (t1 - t0) * i / (n_pts - 1)),
                )
            )
            for i in range(n_pts)
        ]
        return [
            {"command": "sketch.spline.fit_point", "params": {"points": pts, **extra}}
        ]
    return []


def _offset_polygon_commands(
    segments: list[dict[str, Any]], dist: float
) -> list[dict[str, Any]]:
    """Exact 2D offset of a closed line polygon (round corners when outward)."""
    pts = [s["p1"] for s in segments]
    n = len(pts)
    # Signed area to determine winding (CCW > 0, CW < 0)
    area2 = sum(
        pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1]
        for i in range(n)
    )
    if area2 < 0:
        pts = list(reversed(pts))
    # Outward unit normal for each edge (CCW -> right-hand normal (dy, -dx))
    edge_normals = []
    edge_starts = []
    edge_ends = []
    for i in range(n):
        p0 = pts[i]
        p1 = pts[(i + 1) % n]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = dy / ln, -dx / ln
        edge_normals.append((nx, ny))
        edge_starts.append((p0[0] + dist * nx, p0[1] + dist * ny))
        edge_ends.append((p1[0] + dist * nx, p1[1] + dist * ny))

    if dist > 0:
        cmds: list[dict[str, Any]] = []
        for i in range(n):
            cmds.append(
                {
                    "command": "sketch.line",
                    "params": {"points": [_pt(edge_starts[i]), _pt(edge_ends[i])]},
                }
            )
            # Round corner arc from edge_ends[i] to edge_starts[(i+1)%n] around pts[(i+1)%n]
            v = pts[(i + 1) % n]
            n1 = edge_normals[i]
            n2 = edge_normals[(i + 1) % n]
            mx, my = n1[0] + n2[0], n1[1] + n2[1]
            mln = math.hypot(mx, my)
            if mln > 1e-9:
                mid = (v[0] + dist * mx / mln, v[1] + dist * my / mln)
                cmds.append(
                    {
                        "command": "sketch.arc.three_point",
                        "params": {
                            "start": _pt(edge_ends[i]),
                            "through": _pt(mid),
                            "end": _pt(edge_starts[(i + 1) % n]),
                        },
                    }
                )
        return cmds
    # Inward offset: intersect adjacent offset lines
    new_pts = []
    for i in range(n):
        a1, a2 = edge_starts[i], edge_ends[i]
        b1, b2 = edge_starts[(i + 1) % n], edge_ends[(i + 1) % n]
        dax, day = a2[0] - a1[0], a2[1] - a1[1]
        dbx, dby = b2[0] - b1[0], b2[1] - b1[1]
        det = dax * dby - day * dbx
        if abs(det) > 1e-9:
            t = ((b1[0] - a1[0]) * dby - (b1[1] - a1[1]) * dbx) / det
            new_pts.append((a1[0] + t * dax, a1[1] + t * day))
        else:
            new_pts.append(a2)
    return [
        {
            "command": "sketch.line",
            "params": {"points": [_pt(p) for p in new_pts], "closed": True},
        }
    ]


def _trace_commands(
    points: list[tuple[float, float]], width: float
) -> list[dict[str, Any]]:
    """Closed ribbon of given width around a 2D polyline with round end caps."""
    r = width / 2.0
    n = len(points)
    left_pts: list[tuple[float, float]] = []
    right_pts: list[tuple[float, float]] = []

    def unit_left(
        a: tuple[float, float], b: tuple[float, float]
    ) -> tuple[float, float]:
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy) or 1.0
        return (-dy / ln, dx / ln)

    for i in range(n):
        p = points[i]
        if i == 0:
            nx, ny = unit_left(points[0], points[1])
            left_pts.append((p[0] + r * nx, p[1] + r * ny))
            right_pts.append((p[0] - r * nx, p[1] - r * ny))
        elif i == n - 1:
            nx, ny = unit_left(points[-2], points[-1])
            left_pts.append((p[0] + r * nx, p[1] + r * ny))
            right_pts.append((p[0] - r * nx, p[1] - r * ny))
        else:
            n1 = unit_left(points[i - 1], p)
            n2 = unit_left(p, points[i + 1])
            bx, by = n1[0] + n2[0], n1[1] + n2[1]
            bln = math.hypot(bx, by)
            if bln < 1e-9:
                nx, ny = n1
                scale = r
            else:
                nx, ny = bx / bln, by / bln
                cos_half = max(0.25, nx * n1[0] + ny * n1[1])
                scale = r / cos_half
            left_pts.append((p[0] + scale * nx, p[1] + scale * ny))
            right_pts.append((p[0] - scale * nx, p[1] - scale * ny))

    cmds: list[dict[str, Any]] = []
    # Left side forward
    cmds.append(
        {"command": "sketch.line", "params": {"points": [_pt(p) for p in left_pts]}}
    )
    # End cap at points[-1]
    dx_e, dy_e = points[-1][0] - points[-2][0], points[-1][1] - points[-2][1]
    ln_e = math.hypot(dx_e, dy_e) or 1.0
    cap_end = (points[-1][0] + r * dx_e / ln_e, points[-1][1] + r * dy_e / ln_e)
    cmds.append(
        {
            "command": "sketch.arc.three_point",
            "params": {
                "start": _pt(left_pts[-1]),
                "through": _pt(cap_end),
                "end": _pt(right_pts[-1]),
            },
        }
    )
    # Right side backward
    cmds.append(
        {
            "command": "sketch.line",
            "params": {"points": [_pt(p) for p in reversed(right_pts)]},
        }
    )
    # Start cap at points[0]
    dx_s, dy_s = points[0][0] - points[1][0], points[0][1] - points[1][1]
    ln_s = math.hypot(dx_s, dy_s) or 1.0
    cap_start = (points[0][0] + r * dx_s / ln_s, points[0][1] + r * dy_s / ln_s)
    cmds.append(
        {
            "command": "sketch.arc.three_point",
            "params": {
                "start": _pt(right_pts[0]),
                "through": _pt(cap_start),
                "end": _pt(left_pts[0]),
            },
        }
    )
    return cmds


def _clip_lathe_shape(
    shape: dict[str, Any], axis: tuple[tuple[float, float], tuple[float, float]]
) -> dict[str, Any]:
    """If a Circle or Ellipse crosses the revolve axis, clip it to one half."""
    if shape["kind"] not in ("circle", "ellipse"):
        return shape
    p1, p2 = axis
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-9:
        return shape
    ux, uy = dx / ln, dy / ln
    nx, ny = -uy, ux  # unit normal to axis
    cx, cy = shape["center"]
    signed_dist = (cx - p1[0]) * nx + (cy - p1[1]) * ny

    if shape["kind"] == "circle":
        r = shape["radius"]
        if abs(signed_dist) >= r - 1e-6:
            return shape
        # Split circle on axis: use half on +normal side
        t_center = (cx - p1[0]) * ux + (cy - p1[1]) * uy
        half_chord = math.sqrt(max(0.0, r * r - signed_dist * signed_dist))
        a_pt = (
            p1[0] + (t_center - half_chord) * ux,
            p1[1] + (t_center - half_chord) * uy,
        )
        b_pt = (
            p1[0] + (t_center + half_chord) * ux,
            p1[1] + (t_center + half_chord) * uy,
        )
        mid_pt = (cx + r * nx, cy + r * ny)
        return {
            "kind": "closed",
            "segments": [
                {"kind": "line", "p1": a_pt, "p2": b_pt},
                {"kind": "arc", "p1": b_pt, "p2": mid_pt, "p3": a_pt},
            ],
        }

    # Ellipse: check if axis passes through interior
    a, b = shape["a"], shape["b"]
    # Support function of ellipse along normal (nx, ny)
    support = math.hypot(a * nx, b * ny)
    if abs(signed_dist) >= support - 1e-6:
        return shape
    # Sample ellipse points on +normal side (signed_dist_pt >= 0)
    # Find intersections with axis line: ((cx + a*cos t - p1x)*nx + (cy + b*sin t - p1y)*ny) = 0
    # => signed_dist + (a*nx)*cos t + (b*ny)*sin t = 0
    A = a * nx
    B = b * ny
    R = math.hypot(A, B)
    phi = math.atan2(B, A)
    val = max(-1.0, min(1.0, -signed_dist / R))
    dtheta = math.acos(val)
    t_start = phi - dtheta
    t_end = phi + dtheta
    # Ensure midpoint is on +normal side
    t_mid = 0.5 * (t_start + t_end)
    if signed_dist + A * math.cos(t_mid) + B * math.sin(t_mid) < 0:
        t_start, t_end = t_end, t_start + 2.0 * math.pi
    p_start = (cx + a * math.cos(t_start), cy + b * math.sin(t_start))
    p_end = (cx + a * math.cos(t_end), cy + b * math.sin(t_end))
    return {
        "kind": "closed",
        "segments": [
            {
                "kind": "ellipse_arc",
                "center": (cx, cy),
                "a": a,
                "b": b,
                "start_angle": t_start,
                "end_angle": t_end,
            },
            {"kind": "line", "p1": p_end, "p2": p_start},
        ],
    }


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
    if shape["kind"] == "offset2d":
        inner = shape["inner"]
        dist = shape["distance"]
        if inner["kind"] == "circle":
            return [
                {
                    "command": "sketch.circle.center",
                    "params": {
                        "center": _pt(inner["center"]),
                        "radius": clean(inner["radius"] + dist),
                    },
                }
            ]
        if inner["kind"] == "closed" and _is_line_polygon(inner["segments"]):
            return _offset_polygon_commands(inner["segments"], dist)
        return shape_commands(inner)
    if shape["kind"] == "trace":
        return _trace_commands(shape["points"], shape["width"])
    if shape["kind"] == "svg":
        params: dict[str, Any] = {
            "text": shape["svg"],
            "at": _pt((shape["xshift"], shape["yshift"])),
            # Foundation centres the drawing and reads one pixel as one mm.
            "align": "center",
            "dpi": 25.4,
        }
        if abs(shape["scale"] - 1.0) > 1e-9:
            params["scale"] = clean(shape["scale"])
        if abs(shape["angle"]) > 1e-9:
            params["angle"] = clean(math.degrees(shape["angle"]))
        return [{"command": "sketch.insert_svg", "params": params}]
    if shape["kind"] == "text":
        return [
            {
                "command": "sketch.text",
                "params": {
                    "text": shape["text"],
                    "at": _pt((shape["xshift"], shape["yshift"])),
                    "height": clean(shape["size"] * _CAP_HEIGHT),
                },
            }
        ]
    if shape["kind"] == "text_on_path":
        p = shape["path"]
        cmds: list[dict[str, Any]] = []
        if p["kind"] == "circle":
            cmds.append(
                {
                    "command": "sketch.circle.center",
                    "params": {
                        "center": _pt(p["center"]),
                        "radius": clean(p["radius"]),
                        "construction": True,
                    },
                }
            )
            path_id = "c1"
        elif p["kind"] == "arc":
            cmds.append(
                {
                    "command": "sketch.arc.three_point",
                    "params": {
                        "start": _pt(p["p1"]),
                        "through": _pt(p["p2"]),
                        "end": _pt(p["p3"]),
                        "construction": True,
                    },
                }
            )
            path_id = "a1"
        else:
            cmds.extend(_segment_commands(p, construction=True))
            path_id = "l1"
        cmds.append(
            {
                "command": "sketch.text",
                "params": {
                    "text": shape["text"],
                    "at": [0.0, 0.0],
                    "height": clean(shape["size"] * _CAP_HEIGHT),
                    "align": shape["align"],
                    "path": path_id,
                },
            }
        )
        return cmds
    if shape["kind"] == "open":
        commands = []
        for s in shape["segments"]:
            commands.extend(_segment_commands(s))
        return commands
    segments = shape["segments"]
    if _is_line_polygon(segments):
        return [
            {
                "command": "sketch.line",
                "params": {"points": [_pt(s["p1"]) for s in segments], "closed": True},
            }
        ]
    return _snap_closed_commands(segments)


def extrude_extent(
    start: float, end: float, end_condition: str = "BLIND"
) -> dict[str, Any]:
    """Foundation extrudes from `start` to `end` along the sketch normal.

    SolidCraft takes a distance, a direction and an offset of the start plane.
    """
    if end_condition == "SYMMETRIC":
        return {"distance": clean(abs(end)), "direction": "symmetric"}
    if end_condition == "THROUGH_ALL_BOTH":
        return {"through_all": True, "direction": "symmetric"}
    if end_condition == "THROUGH_ALL":
        extent: dict[str, Any] = {"through_all": True}
        if end < 0:
            extent["direction"] = "negative"
        if abs(start) > 1e-9:
            extent["start_offset"] = clean(start)
        return extent
    lo, hi = min(start, end), max(start, end)
    distance = clean(hi - lo)
    if abs(lo) < 1e-9:
        return {"distance": distance}
    if abs(hi) < 1e-9:
        return {"distance": distance, "direction": "negative"}
    if abs(lo + hi) < 1e-9:
        return {"distance": distance, "direction": "symmetric"}
    return {"distance": distance, "start_offset": clean(lo)}


def _shape_points(shape: dict[str, Any]) -> list[tuple[float, float]]:
    """Points a shape reaches, enough for its size."""
    if shape["kind"] == "circle":
        (x, y), r = shape["center"], shape["radius"]
        return [(x - r, y - r), (x + r, y + r)]
    if shape["kind"] == "ellipse":
        x, y = shape["center"]
        return [(x - shape["a"], y - shape["b"]), (x + shape["a"], y + shape["b"])]
    return [
        p
        for seg in shape.get("segments", [])
        for p in (seg.get("p1"), seg.get("p2"), seg.get("p3"), *seg.get("points", []))
        if p is not None
    ]


def _thicken_sign(surface: dict[str, Any]) -> int:
    """Whether SolidCraft thickens a surface to foundation's side of it.

    Only revolved surfaces differ: foundation's normal follows the axis the
    profile turns about, SolidCraft's the sketch normal, and SolidCraft runs
    every arc counter-clockwise.
    """
    if surface["type"] != "RevolvedSurface" or surface["shape"]["kind"] != "open":
        return 1
    seg = surface["shape"]["segments"][0]
    points = [seg[k] for k in ("p1", "p2", "p3") if k in seg] or seg["points"]
    first, last = points[0], points[-1]
    along = (last[0] - first[0], last[1] - first[1])
    (x1, y1), (x2, y2) = surface["axis"]
    axis = (x2 - x1, y2 - y1)
    outward = axis[0] * along[0] + axis[1] * along[1] > 0
    if seg["kind"] == "arc":
        a, b, c = points
        turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if turn < 0:
            along = (-along[0], -along[1])
    length = math.hypot(*axis) or 1.0
    mid = points[len(points) // 2]
    away = (mid[0] - x1) * -axis[1] / length + (mid[1] - y1) * axis[0] / length
    radial = (-axis[1] * away, axis[0] * away)
    return 1 if outward == (along[1] * radial[0] - along[0] * radial[1] > 0) else -1


#: A path spline through more points than this is drawn as given.
_FEW_POINTS = 12


def _smooth(points: list[Vec3]) -> list[Vec3]:
    """Extra points along the cubic spline foundation draws through ``points``.

    Through a few points, SolidCraft's own spline takes another way between
    them and leaves the ends at another angle. This is the not-a-knot cubic
    over the chord lengths, sampled eight times a span.
    """
    n = len(points)
    if n < 3 or n > _FEW_POINTS:
        return points
    steps = [math.dist(a, b) for a, b in zip(points, points[1:])]
    if min(steps) < 1e-9:
        return points
    # Solve for the second derivatives at the points.
    rows = [[0.0] * n for _ in range(n)]
    right = [[0.0, 0.0, 0.0] for _ in range(n)]
    for i in range(1, n - 1):
        a, b = steps[i - 1], steps[i]
        rows[i][i - 1 : i + 2] = [a, 2 * (a + b), b]
        for k in range(3):
            before = (points[i][k] - points[i - 1][k]) / a
            after = (points[i + 1][k] - points[i][k]) / b
            right[i][k] = 6 * (after - before)
    if n == 3:
        rows[0][:2], rows[2][1:] = [1.0, -1.0], [1.0, -1.0]
    else:
        rows[0][:3] = [steps[1], -(steps[0] + steps[1]), steps[0]]
        rows[-1][-3:] = [steps[-1], -(steps[-2] + steps[-1]), steps[-2]]
    for i in range(n):
        pivot = max(range(i, n), key=lambda r: abs(rows[r][i]))
        rows[i], rows[pivot] = rows[pivot], rows[i]
        right[i], right[pivot] = right[pivot], right[i]
        for r in range(n):
            if r != i and rows[r][i]:
                f = rows[r][i] / rows[i][i]
                rows[r] = [x - f * y for x, y in zip(rows[r], rows[i])]
                right[r] = [x - f * y for x, y in zip(right[r], right[i])]
    bend = [[c / rows[i][i] for c in right[i]] for i in range(n)]
    out: list[Vec3] = []
    for i, h in enumerate(steps):
        for j in range(8):
            t = j / 8
            u = 1 - t
            out.append(
                tuple(  # type: ignore[arg-type]
                    u * points[i][k]
                    + t * points[i + 1][k]
                    + h
                    * h
                    / 6
                    * ((u**3 - u) * bend[i][k] + (t**3 - t) * bend[i + 1][k])
                    for k in range(3)
                )
            )
    return [*out, points[-1]]


def _path_start(segments: list[dict[str, Any]]) -> tuple[Vec3, Vec3] | None:
    """Where a path starts and which way it leaves, when its points tell."""
    points = segments[0].get("points") or []
    if len(points) < 2:
        return None
    if segments[0]["kind"] == "spline3d" and len(segments) == 1:
        points = _smooth(points)
    p, q = points[0], points[1]
    d1 = tuple(b - a for a, b in zip(p, q))
    if segments[0]["kind"] != "line3d" and len(points) > 2:
        # The tangent of the parabola through the first three points.
        d2 = tuple(b - a for a, b in zip(q, points[2]))
        l1, l2 = math.hypot(*d1), math.hypot(*d2)
        if l1 > 1e-9 and l2 > 1e-9:
            d1 = tuple(
                a / l1 * (1 + l1 / (l1 + l2)) - b / l2 * (l1 / (l1 + l2))
                for a, b in zip(d1, d2)
            )
    length = math.hypot(*d1)
    if length < 1e-9:
        return None
    return p, tuple(c / length for c in d1)  # type: ignore[return-value]


def _turn_onto(quaternion: Quat, direction: Vec3) -> Quat:
    """The pose turned the shortest way so its z axis runs along ``direction``."""
    z = rotate(quaternion, (0.0, 0.0, 1.0))
    if sum(a * b for a, b in zip(z, direction)) < 0:
        direction = tuple(-c for c in direction)  # type: ignore[assignment]
    half = tuple(a + b for a, b in zip(z, direction))
    length = math.hypot(*half)
    hx, hy, hz = (c / length for c in half)
    turn = (
        z[0] * hx + z[1] * hy + z[2] * hz,
        z[1] * hz - z[2] * hy,
        z[2] * hx - z[0] * hz,
        z[0] * hy - z[1] * hx,
    )
    return quat_multiply(turn, quaternion)


def _revolve_sign(op: dict[str, Any]) -> int:
    """Foundation turns by the right-hand rule about the axis.

    SolidCraft's positive angle turns the profile towards the sketch normal,
    whichever way the axis points.
    """
    (x1, y1), (x2, y2) = op["axis"]
    points = [p for s in op["shapes"] for p in _shape_points(s)]
    if not points:
        return 1
    dx = sum(p[0] for p in points) / len(points) - x1
    dy = sum(p[1] for p in points) / len(points) - y1
    return 1 if (x2 - x1) * dy - (y2 - y1) * dx >= 0 else -1


def _hole(op: dict[str, Any]) -> dict[str, float] | None:
    """A cut extrusion that is a drilled hole: SolidCraft's Hole feature makes it.

    That is circles of one size, cut straight from the sketch plane (start 0,
    a plain depth, no taper). ``solid.hole`` drills from the sketch into the
    material on its side, as deep as the cut.
    """
    if op["type"] != "Extrusion" or not op["cut"] or abs(op["start"]) > 1e-9:
        return None
    if op["end_condition"] != "BLIND" or op["thin_wall"] or abs(op["taper"]) > 1e-9:
        return None
    radii = {s.get("radius") for s in op["shapes"] if s["kind"] == "circle"}
    if len(radii) != 1 or any(s["kind"] != "circle" for s in op["shapes"]):
        return None
    return {"diameter": clean(2 * radii.pop()), "depth": clean(abs(op["end"]))}


#: Steps the emitter may add without a name, and what to call them.
_NAMELESS_DEFAULTS = {"solid.combine": "Join", "solid.remove": "Remove"}


class _Emitter:
    def __init__(self, script: Script):
        self.script = script
        self._names: set[str] = set()
        #: What is being emitted, for FeatureRefs and warnings.
        self.op: dict[str, Any] = {}
        self.label = ""
        #: Operations that remove material, and patterns by node id.
        self._cuts: set[str] = set()
        self._patterns: dict[str, dict[str, Any]] = {}
        #: Free edges of the flanges built so far, by flange.
        self._rims: dict[Any, tuple[Vec3, Vec3, Vec3]] = {}

    def name(self, wanted: str) -> str:
        name, n = wanted, 2
        while name in self._names:
            name, n = f"{wanted} ({n})", n + 1
        self._names.add(name)
        return name

    def add(self, command: str, **params: Any) -> None:
        self.step({"command": command, "params": params})

    def pick(
        self,
        command: str,
        params: dict[str, Any],
        kind: str,
        body: str,
        rule: dict[str, Any] | None,
    ) -> None:
        """A step whose edges or faces a rule picks once ``body`` is built."""
        self.step(
            {
                "command": command,
                "params": params,
                "select": {"kind": kind, "body": body, "rule": rule},
            }
        )

    def step(self, step: dict[str, Any]) -> None:
        """Append a step, and record it when it makes a timeline step.

        Every timeline step gets a name and a ``FeatureRef``: a later push
        deletes the recorded names, so an unnamed one would be left behind.
        """
        command, params = step["command"], step["params"]
        if command in _NAMELESS_DEFAULTS and "name" not in params:
            params["name"] = self.name(f"{self.label} {_NAMELESS_DEFAULTS[command]}")
        self.script.commands.append(step)
        if "name" not in params or command == "sheet.manage_rules":
            return
        op = self.op
        sketch = command in ("sketch.create", "sketch.create3d")
        self.script.features.append(
            FeatureRef(
                params["name"],
                "sketch.create" if sketch else command,
                op.get("sketch_id", op["node_id"]) if sketch else op["node_id"],
                "Sketch" if sketch else op["type"],
                self.label,
            )
        )

    def approximate(self, message: str) -> None:
        """Warn that what is built is not exactly what foundation describes."""
        self.script.warnings.append(
            Problem(self.op["node_id"], self.op["type"], f"{self.label}: {message}")
        )

    def leave_out(self, message: str) -> None:
        self.script.unsupported.append(
            Problem(self.op["node_id"], self.op["type"], f"{self.label}: {message}")
        )

    def _seed(
        self,
        label: str,
        index: int,
        op: dict[str, Any],
        has_body: bool,
        part_pose: tuple[Vec3, Quat],
        op_features: dict[str, str],
        op_bodies: dict[str, str],
    ) -> bool:
        """Build the solid a modifier works on, when nothing has built it yet."""
        if op["solid_op"] is None or op["solid_id"] in op_bodies or has_body:
            return has_body
        return self._emit_primitive_op(
            label,
            index * 100,
            op["solid_op"],
            has_body,
            part_pose,
            op_features,
            op_bodies,
        )

    def _world_pt(
        self, pose: tuple[Vec3, Quat], pt2: tuple[float, float]
    ) -> list[float]:
        origin, quat = pose
        local = rotate(quat, (pt2[0], pt2[1], 0.0))
        return clean_vec(
            (origin[0] + local[0], origin[1] + local[1], origin[2] + local[2])
        )

    def _named_plane(self, part_pose: tuple[Vec3, Quat], plane_name: str) -> Any:
        x_dir, y_dir = {
            "XY": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            "XZ": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
            "YZ": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        }[plane_name]
        return {
            "origin": clean_vec(part_pose[0]),
            "x_dir": self._world_vec(part_pose, x_dir),
            "y_dir": self._world_vec(part_pose, y_dir),
        }

    def _world_vec(self, pose: tuple[Vec3, Quat], v: Vec3) -> list[float]:
        return clean_vec(rotate(pose[1], v))

    def _world_pt3(self, pose: tuple[Vec3, Quat], p: Vec3) -> list[float]:
        origin, quat = pose
        local = rotate(quat, p)
        return clean_vec(
            (origin[0] + local[0], origin[1] + local[1], origin[2] + local[2])
        )

    def _emit_3d_curve_sketch(
        self,
        sketch_name: str,
        segs: list[dict[str, Any]],
        part_pose: tuple[Vec3, Quat],
    ) -> tuple[list[str], float]:
        """Emit a 3D sketch holding `segs`, returning (wire_ids, approx_total_length)."""
        self.add("sketch.create3d", name=sketch_name)
        wire_ids: list[str] = []
        total_len = 0.0
        for idx, seg in enumerate(segs, start=1):
            points = seg["points"]
            if seg["kind"] == "spline3d" and len(segs) == 1:
                points = _smooth(points)
            wpts = [self._world_pt3(part_pose, p) for p in points]
            for a, b in zip(wpts, wpts[1:]):
                total_len += math.sqrt(
                    (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2
                )
            if seg["kind"] == "line3d":
                self.add("sketch.line3d", points=wpts)
            else:
                self.add("sketch.spline3d", points=wpts)
            wire_ids.append(f"w{idx}")
        self.add("sketch.finish")
        return wire_ids, total_len

    def _emit_surface(
        self,
        surf: dict[str, Any],
        surf_name: str,
        part_pose: tuple[Vec3, Quat],
    ) -> str:
        """Emit a SolidCraft surface body named `surf_name` and return its name."""
        st = surf["type"]
        if st == "PlanarSurface":
            sk = self.name(f"{surf_name} Sketch")
            self.add("sketch.create", plane=plane_param(surf["pose"]), name=sk)
            self.script.commands.extend(shape_commands(surf["shape"]))
            self.add("sketch.finish")
            self.add(
                "surface.patch",
                sketch=sk,
                body_name=surf_name,
                name=self.name(f"{surf_name} Patch"),
            )
            return surf_name
        if st == "ExtrudedSurface":
            sk = self.name(f"{surf_name} Sketch")
            self.add("sketch.create", plane=plane_param(surf["pose"]), name=sk)
            cmds = shape_commands(surf["shape"])
            self.script.commands.extend(cmds)
            self.add("sketch.finish")
            # For open curves, infer curve ids from emitted sketch commands
            params: dict[str, Any] = {
                "sketch": sk,
                "distance": clean(surf["distance"]),
                "body_name": surf_name,
                "name": self.name(f"{surf_name} Extrude"),
            }
            if surf["shape"]["kind"] == "open":
                cids = _guess_open_curve_ids(cmds)
                if cids:
                    params["curves"] = cids
            self.add("surface.extrude", **params)
            return surf_name
        if st == "RevolvedSurface":
            sk = self.name(f"{surf_name} Sketch")
            self.add("sketch.create", plane=plane_param(surf["pose"]), name=sk)
            # Nudge open curve endpoints that lie directly on the revolve axis by 0.05 mm
            # toward the curve's interior side so SMLib surface.thicken avoids a degenerate pole.
            p1, p2 = surf["axis"]
            ax_dx, ax_dy = p2[0] - p1[0], p2[1] - p1[1]
            ax_ln = math.hypot(ax_dx, ax_dy) or 1.0
            nx, ny = -ax_dy / ax_ln, ax_dx / ax_ln

            draw_shape = surf["shape"]
            if draw_shape["kind"] == "open":
                # Determine which side of the axis the curve lies on
                side_sum = 0.0
                for seg in draw_shape["segments"]:
                    for k in ("p1", "p2", "p3"):
                        if k in seg:
                            pt = seg[k]
                            side_sum += (pt[0] - p1[0]) * nx + (pt[1] - p1[1]) * ny
                sign = 1.0 if side_sum >= 0 else -1.0

                def nudge(pt: tuple[float, float]) -> tuple[float, float]:
                    d = (pt[0] - p1[0]) * nx + (pt[1] - p1[1]) * ny
                    if abs(d) < 0.05:
                        return (pt[0] + sign * 0.05 * nx, pt[1] + sign * 0.05 * ny)
                    return pt

                new_segs = []
                for seg in draw_shape["segments"]:
                    if seg["kind"] == "arc":
                        new_segs.append(
                            {**seg, "p1": nudge(seg["p1"]), "p3": nudge(seg["p3"])}
                        )
                    elif seg["kind"] == "line":
                        new_segs.append(
                            {**seg, "p1": nudge(seg["p1"]), "p2": nudge(seg["p2"])}
                        )
                    else:
                        new_segs.append(seg)
                draw_shape = {"kind": "open", "segments": new_segs}
            cmds = shape_commands(draw_shape)
            self.script.commands.extend(cmds)
            self.add(
                "sketch.line",
                points=[_pt(p1), _pt(p2)],
                construction=True,
                ids=[LATHE_AXIS_ID],
            )
            self.add("sketch.finish")
            params = {
                "sketch": sk,
                "axis": LATHE_AXIS_ID,
                "angle": clean(surf["angle"]),
                "body_name": surf_name,
                "name": self.name(f"{surf_name} Revolve"),
            }
            if surf["shape"]["kind"] == "open":
                cids = _guess_open_curve_ids(cmds)
                if cids:
                    params["curves"] = cids
            self.add("surface.revolve", **params)
            return surf_name
        if st == "SurfaceLoft":
            sec_refs = []
            for idx, sec in enumerate(surf["sections"], start=1):
                sk = self.name(f"{surf_name} Sec {idx}")
                self.add("sketch.create", plane=plane_param(sec["pose"]), name=sk)
                cmds = shape_commands(sec["shape"])
                self.script.commands.extend(cmds)
                self.add("sketch.finish")
                ref: dict[str, Any] = {"sketch": sk}
                if sec["shape"]["kind"] == "open":
                    cids = _guess_open_curve_ids(cmds)
                    if cids:
                        ref["curves"] = cids
                sec_refs.append(ref)
            self.add(
                "surface.loft",
                sections=sec_refs,
                body_name=surf_name,
                name=self.name(f"{surf_name} Loft"),
            )
            return surf_name
        if st == "BoundarySurface":
            curves = surf["curves"]
            if len(curves) >= 3:
                # Loft between opposite 3D boundary curves (works for non-planar saddle patches too)
                sk1 = self.name(f"{surf_name} Bnd1")
                w1, _ = self._emit_3d_curve_sketch(sk1, curves[0], part_pose)
                # Reverse curve 2 so both sections run in the same parametric direction
                rev_c2 = [
                    {"kind": s["kind"], "points": list(reversed(s["points"]))}
                    for s in reversed(curves[2])
                ]
                sk2 = self.name(f"{surf_name} Bnd2")
                w2, _ = self._emit_3d_curve_sketch(sk2, rev_c2, part_pose)
                self.add(
                    "surface.loft",
                    sections=[
                        {"sketch": sk1, "curves": w1},
                        {"sketch": sk2, "curves": w2},
                    ],
                    body_name=surf_name,
                    name=self.name(f"{surf_name} Boundary"),
                )
                return surf_name
            sk = self.name(f"{surf_name} Boundary3D")
            all_segs = [seg for c in curves for seg in c]
            self._emit_3d_curve_sketch(sk, all_segs, part_pose)
            self.add(
                "surface.patch",
                sketch=sk,
                profiles_3d=[0],
                body_name=surf_name,
                name=self.name(f"{surf_name} Boundary"),
            )
            return surf_name
        if st == "OffsetSurface":
            inner = self._emit_surface(
                surf["surface"], self.name(f"{surf_name}_base"), part_pose
            )
            self.pick(
                body=inner,
                kind="faces",
                rule=None,
                command="surface.offset",
                params={
                    "body": inner,
                    "distance": clean(surf["distance"]),
                    "body_name": surf_name,
                    "name": self.name(f"{surf_name} Offset"),
                },
            )
            self.add("solid.remove", bodies=[inner])
            return surf_name
        if st == "FillSurface":
            sup = self._emit_surface(
                surf["support"], self.name(f"{surf_name}_sup"), part_pose
            )
            self.pick(
                body=sup,
                kind="edges",
                rule=self._transform_rule(surf["rule"], part_pose),
                command="surface.patch",
                params={
                    "body": sup,
                    "body_name": surf_name,
                    "name": self.name(f"{surf_name} Fill"),
                },
            )
            return surf_name
        if st == "ExtendSurface":
            inner = self._emit_surface(
                surf["surface"], self.name(f"{surf_name}_base"), part_pose
            )
            self.pick(
                body=inner,
                kind="edges",
                rule=None,
                command="surface.extend",
                params={
                    "body": inner,
                    "distance": clean(surf["distance"]),
                    "name": self.name(f"{surf_name} Extend"),
                },
            )
            return inner
        return surf_name

    def _transform_rule(
        self, rule: dict[str, Any] | None, part_pose: tuple[Vec3, Quat]
    ) -> dict[str, Any] | None:
        """Transform a FinderRule's part-local points/directions into world coordinates."""
        if rule is None:
            return None
        k = rule["kind"]
        if k in ("and", "either"):
            return {
                **rule,
                "rules": [
                    self._transform_rule(r, part_pose) for r in rule.get("rules", [])
                ],
            }
        if k in ("sortBy", "onFace"):
            return {**rule, "rule": self._transform_rule(rule["rule"], part_pose)}
        if k in ("parallelToAxis", "inDirection", "atAngle"):
            d = rule["direction"]
            return {**rule, "direction": self._world_vec(part_pose, (d[0], d[1], d[2]))}
        if k == "inBox":
            c1, c2 = rule["corner1"], rule["corner2"]
            return {
                **rule,
                "corner1": self._world_pt3(part_pose, (c1[0], c1[1], c1[2])),
                "corner2": self._world_pt3(part_pose, (c2[0], c2[1], c2[2])),
            }
        if k in ("atDistance", "containsPoint"):
            pt = rule["point"]
            return {**rule, "point": self._world_pt3(part_pose, (pt[0], pt[1], pt[2]))}
        # Note: in_plane's origin & normal already come from plane.frame (which is world space!)
        return rule

    def _emit_primitive_op(
        self,
        label: str,
        index: int,
        op: dict[str, Any],
        has_body: bool,
        part_pose: tuple[Vec3, Quat],
        op_features: dict[str, str],
        op_bodies: dict[str, str],
        separate_bodies: bool = False,
    ) -> bool:
        """Emit one operation onto `label`; returns whether the part has a body."""
        outer = self.op, self.label
        self.op, self.label = op, label
        if op["cut"]:
            self._cuts.add(op["node_id"])
        try:
            return self._emit(
                label,
                index,
                op,
                has_body,
                part_pose,
                op_features,
                op_bodies,
                separate_bodies,
            )
        finally:
            self.op, self.label = outer

    def _emit(
        self,
        label: str,
        index: int,
        op: dict[str, Any],
        has_body: bool,
        part_pose: tuple[Vec3, Quat],
        op_features: dict[str, str],
        op_bodies: dict[str, str],
        separate_bodies: bool = False,
    ) -> bool:
        if op["cut"] and not has_body:
            self.script.unsupported.append(
                Problem(
                    op["node_id"],
                    op["type"],
                    f"{label}: operation {index} is a cut but the part has no body yet",
                )
            )
            return has_body

        if op["type"] not in (
            "DeleteBodies",
            "KeepBodies",
            "LinearPattern",
            "PolarPattern",
            "CurvePattern",
            "Mirror",
            "Scale",
            "Fillet",
            "Chamfer",
            "VertexChamfer",
            "FullRound",
            "Draft",
            "PartingLineDraft",
            "OffsetFace",
            "MoveFace",
            "DeleteFace",
            "Rip",
            "Emboss",
            "Wrap",
            "Shell",
            "Split",
        ):
            if op["cut"]:
                combine: dict[str, Any] = {"operation": "cut", "targets": [label]}
            elif has_body and not separate_bodies:
                combine = {"operation": "join", "targets": [label]}
            else:
                bname = label if not has_body else self.name(f"{label}_body_{index}")
                combine = {"operation": "new", "body_name": bname}
                op_bodies[op["node_id"]] = bname
        else:
            combine = {}

        if op["type"] == "SheetMetalToSolid":
            bname = label if not has_body else self.name(f"{label}_sm_{index}")
            rule_name = self.name(f"{bname}_rule")
            for s_idx, step in enumerate(op["steps"], start=1):
                st = step["type"]
                if st == "SheetMetalBaseFlange":
                    self.add(
                        "sheet.manage_rules",
                        name=rule_name,
                        thickness=clean(step["thickness"]),
                        bend_radius=clean(step["bend_radius"]),
                        k_factor=clean(step["k_factor"]),
                    )
                    sk = self.name(f"{bname} Base Sketch {s_idx}")
                    self.add("sketch.create", plane=plane_param(step["pose"]), name=sk)
                    self.script.commands.extend(shape_commands(step["shape"]))
                    self.add("sketch.finish")
                    self.add(
                        "sheet.flange",
                        sketch=sk,
                        rule=rule_name,
                        flip=step["flip"],
                        body_name=bname,
                        name=self.name(f"{bname} BaseFlange {s_idx}"),
                    )
                elif st == "SheetMetalContourFlange":
                    self.add(
                        "sheet.manage_rules",
                        name=rule_name,
                        thickness=clean(step["thickness"]),
                        bend_radius=clean(step["bend_radius"]),
                        k_factor=clean(step["k_factor"]),
                    )
                    sk = self.name(f"{bname} Contour Sketch {s_idx}")
                    self.add("sketch.create", plane=plane_param(step["pose"]), name=sk)
                    self.add("sketch.line", points=[_pt(p) for p in step["points"]])
                    self.add("sketch.finish")
                    cids = [f"l{i}" for i in range(1, len(step["points"]))]
                    if step["side"] == "SYMMETRIC":
                        self.approximate(
                            "a contour flange centred on its line is built to one side of it"
                        )
                    self.add(
                        "sheet.flange",
                        sketch=sk,
                        curves=cids,
                        distance=clean(step["extent"]),
                        flip=step["side"] == "POSITIVE",
                        rule=rule_name,
                        body_name=bname,
                        name=self.name(f"{bname} ContourFlange {s_idx}"),
                    )
                elif st == "SheetMetalFromSolid":
                    self.approximate(
                        "a solid turned into sheet keeps SolidCraft's own rips and reliefs"
                    )
                    self._emit_primitive_op(
                        bname,
                        index * 100 + s_idx,
                        step["solid_op"],
                        False,
                        part_pose,
                        op_features,
                        op_bodies,
                    )
                    self.add(
                        "sheet.manage_rules",
                        name=rule_name,
                        thickness=clean(step["thickness"]),
                        bend_radius=clean(step["bend_radius"]),
                        k_factor=clean(step["k_factor"]),
                    )
                    self.pick(
                        body=bname,
                        kind="face",
                        rule=self._transform_rule(step["face_rule"], part_pose),
                        command="sheet.convert",
                        params={
                            "body": bname,
                            "rule": rule_name,
                            "name": self.name(f"{bname} Convert {s_idx}"),
                        },
                    )
                elif st == "SheetMetalFormTool":
                    tool_name = self.name(f"{bname}_tool_{s_idx}")
                    self._emit_primitive_op(
                        tool_name,
                        index * 100 + s_idx,
                        step["tool_op"],
                        False,
                        part_pose,
                        op_features,
                        op_bodies,
                    )
                    self.add(
                        "solid.combine",
                        target=tool_name,
                        tools=[bname],
                        operation="join",
                        keep_tools=False,
                    )
                    bname = tool_name
                    self.approximate(
                        "a form tool is joined to the sheet as a solid, not pressed into it"
                    )
                elif st == "SheetMetalLoftedBend":
                    self.approximate(
                        "a lofted bend is built as a closed shell, with no flat pattern"
                    )
                    sec_refs = []
                    for l_idx, sec in enumerate(step["sections"], start=1):
                        sk = self.name(f"{bname} LoftBend {s_idx} Sec {l_idx}")
                        self.add(
                            "sketch.create", plane=plane_param(sec["pose"]), name=sk
                        )
                        sh = sec["shape"]
                        if sh["kind"] == "open":
                            # Close open section profile with a chord line so solid.loft can form a closed volume
                            segs = sh["segments"]
                            self.script.commands.extend(shape_commands(sh))
                            e0 = _seg_endpoints(segs[0])
                            e1 = _seg_endpoints(segs[-1])
                            if e0 and e1:
                                self.add("sketch.line", points=[_pt(e1[1]), _pt(e0[0])])
                        else:
                            self.script.commands.extend(shape_commands(sh))
                        self.add("sketch.finish")
                        sec_refs.append({"sketch": sk})
                    self.add(
                        "solid.loft",
                        sections=sec_refs,
                        operation="new",
                        body_name=bname,
                        name=self.name(f"{bname} LoftedBend {s_idx}"),
                    )
                    self.add(
                        "solid.shell",
                        body=bname,
                        faces=[],
                        thickness=clean(step["thickness"]),
                        name=self.name(f"{bname} LoftShell {s_idx}"),
                    )
                elif st == "SheetMetalEdgeFlange":
                    self._edge_flange(bname, s_idx, step, op["steps"][0], part_pose)
                elif st == "SheetMetalHem":
                    self._hem(bname, s_idx, step, op["steps"][0], part_pose)
                elif st == "SheetMetalJog":
                    self.approximate(
                        "SolidCraft takes the jog's material from the sheet; foundation adds it"
                    )
                    wp1 = self._world_pt(step["pose"], step["p1"])
                    wp2 = self._world_pt(step["pose"], step["p2"])
                    self.add(
                        "sheet.jog",
                        points=[wp1, wp2],
                        offset=clean(step["offset"] + op["steps"][0]["thickness"]),
                        angle=f"{clean(step['jog_angle'])} deg",
                        body=bname,
                        name=self.name(f"{bname} Jog {s_idx}"),
                    )
                elif st == "SheetMetalSketchedBend":
                    self.approximate(
                        "SolidCraft keeps the sheet's developed length in a fold; foundation measures it differently"
                    )
                    wp1 = self._world_pt(step["pose"], step["p1"])
                    wp2 = self._world_pt(step["pose"], step["p2"])
                    self.add(
                        "sheet.fold",
                        points=[wp1, wp2],
                        angle=f"{clean(step['angle'])} deg",
                        body=bname,
                        name=self.name(f"{bname} Fold {s_idx}"),
                    )
                elif st == "Unfold":
                    if not any(
                        s["type"] == "SheetMetalLoftedBend" for s in op["steps"]
                    ):
                        self.add(
                            "sheet.unfold",
                            body=bname,
                            name=self.name(f"{bname} Unfold {s_idx}"),
                        )
                    else:
                        self.approximate("a lofted bend is not unfolded")
                elif st == "SheetMetalFold":
                    self.add(
                        "sheet.refold",
                        body=bname,
                        name=self.name(f"{bname} Refold {s_idx}"),
                    )
                elif st == "SheetMetalTab":
                    sk = self.name(f"{bname} Tab Sketch {s_idx}")
                    self.add("sketch.create", plane=plane_param(step["pose"]), name=sk)
                    self.script.commands.extend(shape_commands(step["shape"]))
                    self.add("sketch.finish")
                    self.add(
                        "sheet.tab",
                        sketch=sk,
                        body=bname,
                        name=self.name(f"{bname} Tab {s_idx}"),
                    )
                elif st == "SheetMetalCut":
                    sk = self.name(f"{bname} Cut Sketch {s_idx}")
                    self.add("sketch.create", plane=plane_param(step["pose"]), name=sk)
                    self.script.commands.extend(shape_commands(step["shape"]))
                    self.add("sketch.finish")
                    self.add(
                        "solid.extrude",
                        sketch=sk,
                        distance=200.0,
                        direction="symmetric",
                        operation="cut",
                        targets=[bname],
                        name=self.name(f"{bname} Cut {s_idx}"),
                    )
                elif st == "SheetMetalMiterFlange":
                    self.approximate(
                        "a miter flange is built as plain 90 degree flanges as high as its profile"
                    )
                    if step["edges"]:
                        # Compute flange height from the miter cross-section's vertical span
                        ys: list[float] = []
                        sh = step["shape"]
                        if sh["kind"] in ("closed", "open"):
                            for seg in sh["segments"]:
                                for k in ("p1", "p2", "p3"):
                                    if k in seg:
                                        ys.append(seg[k][1])
                        height = max(5.0, (max(ys) - min(ys)) if ys else 15.0)
                        first = op["steps"][0]
                        top = 0.0 if first.get("flip") else first["thickness"]
                        wpts = [
                            self._world_pt3(step["base_pose"], (x, y, top))
                            for x, y in step["edges"]
                        ]
                        self.add(
                            "sheet.flange",
                            edges=wpts,
                            height=clean(height),
                            angle="90 deg",
                            body=bname,
                            name=self.name(f"{bname} MiterFlange {s_idx}"),
                        )
                else:
                    self.approximate(
                        f"{st} has no SolidCraft translation yet; the sheet is left as it is there"
                    )
            if has_body and bname != label and not separate_bodies:
                self.add("solid.combine", target=label, tools=[bname], operation="join")
            return True

        if op["type"] == "ImportStep":
            bname = label if not has_body else self.name(f"{label}_step_{index}")
            self.step(
                {
                    "command": "file.insert_step",
                    "params": {"name": self.name(f"{label} Import {index}")},
                    "open": {
                        "kind": "import_step",
                        "content": op["content"],
                        "filename": op["filename"],
                        "body": bname,
                    },
                }
            )
            op_bodies[op["node_id"]] = bname
            if has_body and bname != label and not separate_bodies:
                self.add(
                    "solid.combine",
                    target=label,
                    tools=[bname],
                    operation="cut" if op["cut"] else "join",
                )
            return True

        if op["type"] == "Fillet":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} Fillet {index}")
            then_params: dict[str, Any] = {
                "body": label,
                "radius": clean(op["radius"]),
                "tangent_chain": False,
                "name": feature_name,
            }
            end = op["radius"] if op["radius_end"] is None else op["radius_end"]
            if op["radius_points"] or abs(end - op["radius"]) > 1e-6:
                then_params["type"] = "variable"
                then_params["radius2"] = clean(end)
                if op["radius_points"]:
                    then_params["mid"] = [
                        [clean(at), clean(r)] for at, r in op["radius_points"]
                    ]
            self.pick(
                body=label,
                kind="edges",
                rule=self._transform_rule(op["rule"], part_pose),
                command="solid.fillet",
                params=then_params,
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Chamfer":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} Chamfer {index}")
            then_params = {
                "body": label,
                "distance": clean(op["distance"]),
                "tangent_chain": False,
                "name": feature_name,
            }
            if op["distance2"] is not None:
                then_params["distance2"] = clean(op["distance2"])
            elif op["angle_deg"] is not None:
                then_params["angle"] = f"{clean(op['angle_deg'])} deg"
            self.pick(
                body=label,
                kind="edges",
                rule=self._transform_rule(op["rule"], part_pose),
                command="solid.chamfer",
                params=then_params,
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "VertexChamfer":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            if op["vertices"]:
                feature_name = self.name(f"{label} VertexChamfer {index}")
                self.add(
                    "solid.vertex_chamfer",
                    body=label,
                    vertices=[self._world_pt3(part_pose, v) for v in op["vertices"]],
                    distance=clean(op["distance"]),
                    name=feature_name,
                )
                op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "FullRound":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            self.approximate(
                "a full round is built as a 1 mm fillet on the edges of the face"
            )
            feature_name = self.name(f"{label} FullRound {index}")
            self.pick(
                body=label,
                kind="edges",
                rule={
                    "kind": "onFace",
                    "rule": self._transform_rule(op["rule"], part_pose),
                },
                command="solid.fillet",
                params={
                    "body": label,
                    "radius": 1.0,
                    "tangent_chain": False,
                    "name": feature_name,
                },
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] in ("Draft", "PartingLineDraft"):
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            neutral = op["neutral_plane"] or self._named_plane(
                part_pose, op["neutral_plane_name"]
            )
            pull = [0.0, 0.0, 1.0]
            if isinstance(neutral, dict):
                if "normal" in neutral:
                    pull = neutral["normal"]
                else:
                    (ax, ay, az), (bx, by, bz) = neutral["x_dir"], neutral["y_dir"]
                    pull = [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx]
            feature_name = self.name(f"{label} Draft {index}")
            self.pick(
                body=label,
                kind="faces",
                rule={"kind": "sideFaces", "pull": pull},
                command="solid.draft",
                params={
                    "body": label,
                    "angle": f"{clean(op['angle_deg'])} deg",
                    "neutral": neutral,
                    "name": feature_name,
                },
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "OffsetFace":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} OffsetFace {index}")
            self.pick(
                body=label,
                kind="faces",
                rule=self._transform_rule(op["rule"], part_pose),
                command="solid.offset_face",
                params={
                    "body": label,
                    "distance": clean(op["distance"]),
                    "name": feature_name,
                },
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "MoveFace":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} MoveFace {index}")
            then_params = {"body": label, "name": feature_name}
            tr = op["translation"]
            if any(abs(c) > 1e-9 for c in tr):
                then_params["translate"] = self._world_vec(part_pose, tr)
            if abs(op["rotation_angle"]) > 1e-9:
                then_params["angle"] = f"{clean(op['rotation_angle'])} deg"
                then_params["axis"] = self._world_vec(part_pose, op["rotation_axis"])
                then_params["origin"] = self._world_pt3(
                    part_pose, op["rotation_origin"]
                )
            self.pick(
                body=label,
                kind="face",
                rule=self._transform_rule(op["rule"], part_pose),
                command="solid.transform_face",
                params=then_params,
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] in ("Emboss", "Wrap"):
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            sk = self.name(f"{label} {op['type']} Sketch {index}")
            self.add("sketch.create", plane=plane_param(op["pose"]), name=sk)
            self.script.commands.extend(shape_commands(op["shape"]))
            self.add("sketch.finish")
            feature_name = self.name(f"{label} {op['type']} {index}")
            self.pick(
                body=label,
                kind="face",
                rule=self._transform_rule(op["face_rule"], part_pose),
                command="solid.emboss",
                params={
                    "sketch": sk,
                    "depth": clean(op["depth"]),
                    "mode": op["mode"],
                    "targets": [label],
                    "name": feature_name,
                },
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Rip":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} Rip {index}")
            self.step(
                {
                    "command": "solid.extrude",
                    "params": {
                        "operation": "cut",
                        "targets": [label],
                        "name": feature_name,
                    },
                    "open": {
                        "kind": "rip",
                        "body": label,
                        "rule": self._transform_rule(op["rule"], part_pose),
                        "gap": clean(op["gap"]),
                    },
                }
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Project":
            tmp_body = self.name(f"{label}_proj_src_{index}")
            self._emit_primitive_op(
                tmp_body,
                index * 100,
                op["shape_op"],
                False,
                part_pose,
                op_features,
                op_bodies,
            )
            # A footprint is a flat face, so it becomes a surface body.
            outline = self.name(f"{label} Project Sketch {index}")
            plane = self._named_plane(part_pose, op["plane_name"])
            self.add("sketch.create", plane=plane, name=outline)
            self.add("sketch.project", refs=[{"body": tmp_body}])
            self.add("sketch.finish")
            feature_name = self.name(f"{label} Project {index}")
            self.add(
                "surface.patch", sketch=outline, body_name=label, name=feature_name
            )
            self.add("solid.remove", bodies=[tmp_body])
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "DeleteFace":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} DeleteFace {index}")
            self.pick(
                "face.delete",
                {"body": label, "name": feature_name},
                "faces",
                label,
                self._transform_rule(op["rule"], part_pose),
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Shell":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} Shell {index}")
            # Foundation: a positive thickness hollows inward, a negative one adds
            # the wall outside; with no finder the topmost face is opened.
            shell: dict[str, Any] = {
                "body": label,
                "thickness": clean(abs(op["thickness"])),
                "name": feature_name,
            }
            if op["thickness"] < 0:
                shell["direction"] = "outside"
            rule = self._transform_rule(op["face_rule"], part_pose)
            if rule is None:
                rule = {
                    "kind": "top",
                    "direction": self._world_vec(part_pose, (0, 0, 1)),
                }
            self.pick("solid.shell", shell, "faces", label, rule)
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Split":
            has_body = self._seed(
                label, index, op, has_body, part_pose, op_features, op_bodies
            )
            feature_name = self.name(f"{label} Split {index}")
            self.step(
                {
                    "command": "solid.split_body",
                    "params": {
                        "body": label,
                        "plane": self._named_plane(part_pose, op["plane_name"]),
                        "name": feature_name,
                    },
                    "open": {"kind": "split", "keep": op["keep"]},
                }
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Stitch":
            surf_names = []
            for s_idx, surf in enumerate(op["surfaces"], start=1):
                sn = self.name(f"{label}_surf_{index}_{s_idx}")
                surf_names.append(self._emit_surface(surf, sn, part_pose))
            feature_name = self.name(f"{label} Stitch {index}")
            self.add(
                "surface.stitch",
                bodies=surf_names,
                tolerance=clean(op["tolerance"]),
                body_name=(
                    label if not has_body else self.name(f"{label}_stitched_{index}")
                ),
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Enclose":
            tools = [
                self._emit_surface(
                    surf, self.name(f"{label}_surf_{index}_{n}"), part_pose
                )
                for n, surf in enumerate(op["surfaces"], start=1)
            ]
            feature_name = self.name(f"{label} Enclose {index}")
            self.step(
                {
                    "command": "solid.boundary_fill",
                    "params": {
                        "tools": tools,
                        "remove_tools": True,
                        **combine,
                        "name": feature_name,
                    },
                    "open": {"kind": "enclose", "surfaces": tools},
                }
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Thicken":
            sn = self.name(f"{label}_surf_{index}")
            sn = self._emit_surface(op["surface"], sn, part_pose)
            feature_name = self.name(f"{label} Thicken {index}")
            self.step(
                {
                    "command": "surface.thicken",
                    "params": {
                        "bodies": [sn],
                        # Foundation's thickness is per side, SolidCraft's in all.
                        "thickness": clean(
                            op["thickness"]
                            * (2 if op["both_sides"] else _thicken_sign(op["surface"]))
                        ),
                        "symmetric": op["both_sides"],
                        **combine,
                        "name": feature_name,
                    },
                    "open": {"kind": "thicken", "surface": sn},
                }
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Loft":
            sec_refs = []
            for s_idx, sec in enumerate(op["sections"], start=1):
                sk_name = self.name(f"{label} Loft {index} Sec {s_idx}")
                self.add("sketch.create", plane=plane_param(sec["pose"]), name=sk_name)
                self.script.commands.extend(shape_commands(sec["shape"]))
                self.add("sketch.finish")
                sec_refs.append({"sketch": sk_name})
            params: dict[str, Any] = {"sections": sec_refs, **combine}
            # Attach guide rails only when sections are 2-section rail lofts (multi-section
            # spline lofts like NACA wings whose guide does not lie on intermediate section outlines
            # are rejected by SolidCraft's strict rail intersection check).
            if op["guides"] and len(op["sections"]) > 2:
                self.approximate(
                    "the loft's guide curves are left out: SolidCraft only takes rails that meet every section's outline"
                )
            if op["guides"] and len(op["sections"]) <= 2:
                self.approximate(
                    "SolidCraft scales the sections along the loft's guide curves in its own way"
                )
            if op["guides"] and len(op["sections"]) <= 2:
                rails = []
                for g_idx, g_segs in enumerate(op["guides"], start=1):
                    g_sk = self.name(f"{label} Loft {index} Guide {g_idx}")
                    wids, _ = self._emit_3d_curve_sketch(g_sk, g_segs, part_pose)
                    rails.append({"sketch": g_sk, "curves": wids})
                params["rails"] = rails
            feature_name = self.name(
                f"{label} {'Loft Cut' if op['cut'] else 'Loft'} {index}"
            )
            params["name"] = feature_name
            self.add("solid.loft", **params)
            op_features[op["node_id"]] = feature_name
            return True if not op["cut"] else has_body

        if op["type"] == "Sweep":
            path_segs = op["path"]
            temp_cleanup: list[str] = []
            # Helical thread sweep -> native solid.coil (avoids SMLib non-monotonic helical B-spline sweep)
            if len(path_segs) == 1 and path_segs[0]["kind"] == "helix3d":
                hx = path_segs[0]
                feature_name = self.name(
                    f"{label} {'Coil Cut' if op['cut'] else 'Coil'} {index}"
                )
                self.approximate(
                    "a sweep along a helix is built as a coil with a triangular section"
                )
                sec_size = min(hx["pitch"] * 0.75, hx["radius"] * 0.5)
                self.add(
                    "solid.coil",
                    diameter=clean(2.0 * hx["radius"]),
                    pitch=clean(hx["pitch"]),
                    height=clean(hx["height"]),
                    section="triangle",
                    section_size=clean(sec_size),
                    base=self._world_pt3(part_pose, hx["center"]),
                    axis=self._world_vec(part_pose, hx["dir"]),
                    **combine,
                    name=feature_name,
                )
                op_features[op["node_id"]] = feature_name
                return True if not op["cut"] else has_body

            path_sk = self.name(f"{label} Sweep {index} Path")
            profile_pose = op["pose"]
            use_pipe = False
            if len(path_segs) == 1 and path_segs[0]["kind"] == "intersection_curve":
                ic = path_segs[0]
                use_pipe = op["shape"]["kind"] == "circle"
                if ic["first_is_surface"]:
                    b1 = self._emit_surface(
                        ic["first_op"], self.name(f"{label}_ic1_{index}"), part_pose
                    )
                    temp_cleanup.append(b1)
                elif ic["first_id"] in op_bodies:
                    b1 = op_bodies[ic["first_id"]]
                else:
                    b1 = self.name(f"{label}_ic1_{index}")
                    self._emit_primitive_op(
                        b1,
                        index * 100 + 1,
                        ic["first_op"],
                        False,
                        part_pose,
                        op_features,
                        op_bodies,
                    )
                    temp_cleanup.append(b1)
                if ic["second_is_surface"]:
                    b2 = self._emit_surface(
                        ic["second_op"], self.name(f"{label}_ic2_{index}"), part_pose
                    )
                    temp_cleanup.append(b2)
                elif ic["second_id"] in op_bodies:
                    b2 = op_bodies[ic["second_id"]]
                else:
                    b2 = self.name(f"{label}_ic2_{index}")
                    self._emit_primitive_op(
                        b2,
                        index * 100 + 2,
                        ic["second_op"],
                        False,
                        part_pose,
                        op_features,
                        op_bodies,
                    )
                    temp_cleanup.append(b2)
                self.add("sketch.create3d", name=path_sk)
                self.add("sketch.intersection_curve", a={"body": b1}, b={"body": b2})
                self.add("sketch.finish")
                wids = ["w1"]
            elif len(path_segs) == 1 and path_segs[0]["kind"] == "iso_curve":
                iso = path_segs[0]
                use_pipe = op["shape"]["kind"] == "circle"
                sb = self._emit_surface(
                    iso["surface"], self.name(f"{label}_iso_{index}"), part_pose
                )
                temp_cleanup.append(sb)
                self.add("sketch.create3d", name=path_sk)
                self.step(
                    {
                        "command": "sketch.isoparametric_curve",
                        "params": {"body": sb, "direction": iso["direction"]},
                        "open": {"kind": "iso_curve", "body": sb},
                    }
                )
                self.add("sketch.finish")
                wids = ["w1"]
            else:
                wids, _ = self._emit_3d_curve_sketch(path_sk, path_segs, part_pose)
                start = _path_start(path_segs)
                if start is not None:
                    # Foundation moves the profile to the path's start and turns
                    # it square to the path there.
                    origin, along = start
                    profile_pose = (
                        tuple(self._world_pt3(part_pose, origin)),
                        _turn_onto(
                            op["pose"][1], tuple(self._world_vec(part_pose, along))
                        ),
                    )

            feature_name = self.name(
                f"{label} {'Sweep Cut' if op['cut'] else 'Sweep'} {index}"
            )
            if use_pipe:
                self.add(
                    "solid.pipe",
                    path_sketch=path_sk,
                    path=wids,
                    diameter=clean(2.0 * op["shape"]["radius"]),
                    **combine,
                    name=feature_name,
                )
            else:
                prof_sk = self.name(f"{label} Sweep {index} Profile")
                self.add("sketch.create", plane=plane_param(profile_pose), name=prof_sk)
                self.script.commands.extend(shape_commands(op["shape"]))
                self.add("sketch.finish")
                params = {
                    "sketch": prof_sk,
                    "path_sketch": path_sk,
                    "path": wids,
                    **combine,
                    "name": feature_name,
                }
                if abs(op["twist"]) > 1e-9:
                    params["twist"] = f"{clean(op['twist'])} deg"
                self.add("solid.sweep", **params)
            if temp_cleanup:
                self.add("solid.remove", bodies=temp_cleanup)
            op_features[op["node_id"]] = feature_name
            return True if not op["cut"] else has_body

        if op["type"] == "MultiSectionSweep":
            sec_refs = []
            for s_idx, sec in enumerate(op["sections"], start=1):
                sk_name = self.name(f"{label} MSS {index} Sec {s_idx}")
                self.add("sketch.create", plane=plane_param(sec["pose"]), name=sk_name)
                self.script.commands.extend(shape_commands(sec["shape"]))
                self.add("sketch.finish")
                sec_refs.append({"sketch": sk_name})
            self.approximate(
                "a multi-section sweep blends straight from section to section, not along its path"
            )
            feature_name = self.name(
                f"{label} {'MSS Cut' if op['cut'] else 'MultiSectionSweep'} {index}"
            )
            self.add(
                "solid.loft",
                sections=sec_refs,
                **combine,
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return True if not op["cut"] else has_body

        if op["type"] == "MoveBody":
            target_bname = (
                label if not has_body else self.name(f"{label}_moved_{index}")
            )
            self._emit_primitive_op(
                target_bname,
                index,
                op["inner_op"],
                False,
                part_pose,
                op_features,
                op_bodies,
            )
            move_params: dict[str, Any] = {"bodies": [target_bname]}
            tr = op["translation"]
            if any(abs(c) > 1e-9 for c in tr):
                move_params["translate"] = self._world_vec(part_pose, tr)
            if abs(op["rotation_angle"]) > 1e-9:
                move_params["angle"] = f"{clean(op['rotation_angle'])} deg"
                move_params["axis"] = self._world_vec(part_pose, op["rotation_axis"])
                move_params["origin"] = self._world_pt3(
                    part_pose, op["rotation_origin"]
                )
            feature_name = self.name(f"{label} MoveBody {index}")
            move_params["name"] = feature_name
            self.add("solid.move", **move_params)
            op_bodies[op["node_id"]] = target_bname
            op_features[op["node_id"]] = feature_name
            if has_body and not separate_bodies:
                self.add(
                    "solid.combine",
                    target=label,
                    tools=[target_bname],
                    operation="join",
                )
            return True

        if op["type"] == "BooleanOperation":
            # Emit target body (if not already emitted)
            tgt_id = op["target_id"]
            if tgt_id in op_bodies:
                tgt_body = op_bodies[tgt_id]
            else:
                tgt_body = (
                    label if not has_body else self.name(f"{label}_bool_tgt_{index}")
                )
                self._emit_primitive_op(
                    tgt_body,
                    index,
                    op["target_op"],
                    False,
                    part_pose,
                    op_features,
                    op_bodies,
                )
                op_bodies[tgt_id] = tgt_body
            tool_bodies: list[str] = []
            for t_idx, (tid, top) in enumerate(
                zip(op["tool_ids"], op["tool_ops"]), start=1
            ):
                if tid in op_bodies:
                    tb = op_bodies[tid]
                else:
                    tb = self.name(f"{label}_bool_tool_{index}_{t_idx}")
                    self._emit_primitive_op(
                        tb,
                        index * 100 + t_idx,
                        top,
                        False,
                        part_pose,
                        op_features,
                        op_bodies,
                    )
                    op_bodies[tid] = tb
                tool_bodies.append(tb)
            feature_name = self.name(f"{label} Boolean {index}")
            self.add(
                "solid.combine",
                target=tgt_body,
                tools=tool_bodies,
                operation=op["bool_op"],
                keep_tools=False,
                name=feature_name,
            )
            op_bodies[op["node_id"]] = tgt_body
            op_features[op["node_id"]] = feature_name
            if has_body and tgt_body != label and not separate_bodies:
                self.add(
                    "solid.combine", target=label, tools=[tgt_body], operation="join"
                )
            return True

        if op["type"] == "DeleteBodies":
            to_del = [
                op_bodies[bid]
                for bid in op["body_op_ids"]
                if bid in op_bodies
                and op_bodies[bid] not in op_bodies.get("__removed__", set())
            ]
            if to_del:
                self.add("solid.remove", bodies=to_del)
                op_bodies.setdefault("__removed__", set()).update(to_del)
            return has_body

        if op["type"] == "KeepBodies":
            removed = op_bodies.get("__removed__", set())
            keep_set = {op_bodies[bid] for bid in op["body_op_ids"] if bid in op_bodies}
            all_created = list(
                dict.fromkeys(v for k, v in op_bodies.items() if k != "__removed__")
            )
            to_del = [b for b in all_created if b not in keep_set and b not in removed]
            if to_del:
                self.add("solid.remove", bodies=to_del)
                op_bodies.setdefault("__removed__", set()).update(to_del)
            return has_body

        if op["type"] in ("LinearPattern", "PolarPattern"):
            if op["shape_id"] is not None and op["shape_id"] not in op_features:
                has_body = self._emit_primitive_op(
                    label,
                    index * 100,
                    op["shape_op"],
                    has_body,
                    part_pose,
                    op_features,
                    op_bodies,
                )
            if not has_body:
                self.leave_out(f"operation {index} is a pattern before there is a body")
                return has_body
            self._pattern(label, index, op, part_pose, op_features)
            return has_body

        if op["type"] == "CurvePattern":
            seed_body = op_bodies.get(op["shape_id"])
            if not seed_body:
                seed_body = self.name(f"{label}_cpat_seed_{index}")
                self._emit_primitive_op(
                    seed_body,
                    index * 100,
                    op["shape_op"],
                    False,
                    part_pose,
                    op_features,
                    op_bodies,
                )
            path_sk = self.name(f"{label} CurvePattern {index} Path")
            wids, total_len = self._emit_3d_curve_sketch(path_sk, op["path"], part_pose)
            feature_name = self.name(f"{label} CurvePattern {index}")
            self.add(
                "solid.pattern.path",
                bodies=[seed_body],
                path_sketch=path_sk,
                path=wids,
                count=op["count"],
                distance=clean(total_len),
                orientation="path" if op["align_to_path"] else "identical",
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return has_body

        if op["type"] == "Sphere":
            feature_name = self.name(
                f"{label} {'Sphere Cut' if op['cut'] else 'Sphere'} {index}"
            )
            self.add(
                "solid.sphere",
                radius=clean(op["radius"]),
                center=self._world_pt(op["pose"], op["center"]),
                **combine,
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return True if not op["cut"] else has_body

        if op["type"] == "Wedge":
            # Build trapezoid in part's XZ plane and extrude symmetrically by dy along Y
            cx, cy = op["center"]
            dx, dy, dz, ltx = op["dx"], op["dy"], op["dz"], op["ltx"]
            origin, quat = part_pose
            p_orig = self._world_pt(part_pose, (cx, cy))
            sketch_plane = {
                "origin": p_orig,
                "x_dir": clean_vec(rotate(quat, (1.0, 0.0, 0.0))),
                "y_dir": clean_vec(rotate(quat, (0.0, 0.0, 1.0))),
            }
            sketch_name = self.name(f"{label} Wedge Sketch {index}")
            self.add("sketch.create", plane=sketch_plane, name=sketch_name)
            pts = [
                [-clean(dx / 2.0), 0.0],
                [clean(dx / 2.0), 0.0],
                [clean(ltx / 2.0), clean(dz)],
                [-clean(ltx / 2.0), clean(dz)],
            ]
            self.add("sketch.line", points=pts, closed=True)
            self.add("sketch.finish")
            feature_name = self.name(f"{label} Wedge {index}")
            self.add(
                "solid.extrude",
                sketch=sketch_name,
                distance=clean(dy),
                direction="symmetric",
                **combine,
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return True

        if op["type"] == "Mirror":
            # Foundation adds the mirror image to the part.
            feature_name = self.name(f"{label} Mirror {index}")
            self.add(
                "solid.mirror",
                bodies=[label],
                plane=self._named_plane(part_pose, op["plane_name"]),
                combine=True,
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return has_body

        if op["type"] == "Scale":
            feature_name = self.name(f"{label} Scale {index}")
            self.add(
                "solid.scale",
                bodies=[label],
                factor=clean(op["factor"]),
                origin=clean_vec(part_pose[0]),
                name=feature_name,
            )
            op_features[op["node_id"]] = feature_name
            return has_body

        if op["type"] == "BoundingBox":
            tmp_body = self.name(f"{label}_bbox_src_{index}")
            self._emit_primitive_op(
                tmp_body,
                index,
                op["inner_op"],
                False,
                part_pose,
                op_features,
                op_bodies,
            )
            feature_name = self.name(f"{label} BoundingBox {index}")
            self.add(
                "solid.bounding_solid",
                bodies=[tmp_body],
                body_name=label,
                name=feature_name,
            )
            self.add("solid.remove", bodies=[tmp_body])
            op_features[op["node_id"]] = feature_name
            return True

        # Extrusion / Lathe
        sketch_name = self.name(f"{label} Sketch {index}")
        self.add("sketch.create", plane=plane_param(op["pose"]), name=sketch_name)
        for shape in op["shapes"]:
            if shape["kind"] == "projected_edges":
                src_body = op_bodies.get(shape["body_id"], label)
                self.add("sketch.project", refs=[{"body": src_body}])
                continue
            draw_shape = (
                _clip_lathe_shape(shape, op["axis"]) if op["type"] == "Lathe" else shape
            )
            self.script.commands.extend(shape_commands(draw_shape))
        if op["type"] == "Lathe":
            p1, p2 = op["axis"]
            self.add(
                "sketch.line",
                points=[_pt(p1), _pt(p2)],
                construction=True,
                ids=[LATHE_AXIS_ID],
            )
        self.add("sketch.finish")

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
        elif op["type"] == "Extrusion":
            feature_name = self.name(
                f"{label} {'Cut' if op['cut'] else 'Extrude'} {index}"
            )
            params = {
                "sketch": sketch_name,
                **extrude_extent(op["start"], op["end"], op["end_condition"]),
                **combine,
                "name": feature_name,
            }
            if op["thin_wall"]:
                # Foundation keeps a band of this width inside the outline.
                params.update(
                    thin=True, thickness=clean(op["thin_wall"]), side="inside"
                )
            if abs(op["taper"]) > 1e-9:
                self._taper(op, params)
                # A symmetric extrude would taper both ways from the middle.
                if params.get("direction") == "symmetric" and op["start"]:
                    down = op["end"] < op["start"]
                    params["direction"] = "negative" if down else "positive"
                    params["start_offset"] = clean(op["start"])
            self.add("solid.extrude", **params)
        else:
            feature_name = self.name(
                f"{label} {'Revolve Cut' if op['cut'] else 'Revolve'} {index}"
            )
            params = {
                "sketch": sketch_name,
                "axis": LATHE_AXIS_ID,
                **combine,
                "name": feature_name,
            }
            if abs(op["angle"] - 360.0) > 1e-9:
                params["angle"] = clean(op["angle"] * _revolve_sign(op))
            self.add("solid.revolve", **params)
        op_features[op["node_id"]] = feature_name
        return True if not op["cut"] else has_body

    def _pattern(
        self,
        label: str,
        index: int,
        op: dict[str, Any],
        part_pose: tuple[Vec3, Quat],
        op_features: dict[str, str],
    ) -> None:
        kind, shape = op["type"], op["shape_id"]
        cuts = shape in self._cuts
        inner = self._patterns.get(shape) if shape is not None else None
        if inner is not None:
            # SolidCraft repeats only the seed of a patterned pattern. A linear
            # pattern of a one-direction linear pattern is the inner one's
            # second direction.
            if (
                kind == "LinearPattern"
                and inner["command"] == "solid.pattern.rectangular"
                and "dir2" not in inner["params"]
                and (op["dir2"] is None or op["count2"] <= 1)
            ):
                inner["params"].update(
                    dir2=self._world_vec(part_pose, op["dir1"]),
                    count2=op["count1"],
                    spacing2=clean(op["spacing1"]),
                )
                op_features[op["node_id"]] = inner["params"]["name"]
                self._patterns[op["node_id"]] = inner
                if cuts:
                    self._cuts.add(op["node_id"])
                return
            self.leave_out(
                f"a {kind} of a pattern has no SolidCraft translation yet; "
                "pattern the feature once, in two directions"
            )
            return
        if shape is None:
            what: dict[str, Any] = {"bodies": [label], "join": True}
        elif shape in op_features:
            what = {"features": [op_features[shape]]}
        else:
            self.leave_out(
                f"{kind} repeats an operation castcraft did not build as a feature"
            )
            return
        name = self.name(f"{label} {kind} {index}")
        if kind == "LinearPattern":
            command = "solid.pattern.rectangular"
            params = {
                **what,
                "dir1": self._world_vec(part_pose, op["dir1"]),
                "count1": op["count1"],
                "spacing1": clean(op["spacing1"]),
            }
            if op["dir2"] is not None and op["count2"] > 1:
                params["dir2"] = self._world_vec(part_pose, op["dir2"])
                params["count2"] = op["count2"]
                params["spacing2"] = clean(op["spacing2"])
        else:
            command = "solid.pattern.circular"
            params = {
                **what,
                "axis": {
                    "origin": self._world_pt3(part_pose, op["axis_origin"]),
                    "dir": self._world_vec(part_pose, op["axis_dir"]),
                },
                "count": op["count"],
            }
            if abs(op["angle"] - 360.0) > 1e-9:
                params["angle"] = clean(op["angle"])
        params["name"] = name
        step = {"command": command, "params": params}
        self.step(step)
        self._patterns[op["node_id"]] = step
        op_features[op["node_id"]] = name
        if cuts:
            self._cuts.add(op["node_id"])
        elif shape is not None:
            self.approximate(
                f"{name}: SolidCraft makes each copy of a feature that adds material a body of its own"
            )

    def _on_sheet_edge(
        self,
        command: str,
        params: dict[str, Any],
        step: dict[str, Any],
        base: dict[str, Any],
        part_pose: tuple[Vec3, Quat],
        up: bool = True,
    ) -> None:
        """A step on one rim of a sheet, which bends towards the side picked."""
        rim = self._rim(step, base)
        if rim is not None:
            point, _, normal = rim
            if not up:
                t = base["thickness"]
                point = tuple(p - t * n for p, n in zip(point, normal))
            self.add(command, edges=[clean_vec(point)], **params)
        elif step["rule"] is not None:
            rule = self._transform_rule(step["rule"], part_pose)
            self.pick(command, params, "edges", params["body"], rule)
        else:
            self.leave_out(f"{params['name']}: its edge has no line and no finder")

    def _rim(
        self, step: dict[str, Any], base: dict[str, Any]
    ) -> tuple[Vec3, Vec3, Vec3] | None:
        """The edge a sheet step starts from: its middle on the side the sheet
        bends towards, the way out of the sheet, and that side's normal."""
        if step["mid2"] is None:
            return self._rims.get(step.get("flange"))
        origin, turn = step["pose"]
        x, y = step["mid2"]
        z = 0.0 if base.get("flip") else base["thickness"]
        edge = compose(step["pose"], ((x, y, z), (1.0, 0.0, 0.0, 0.0)))[0]
        points = _shape_points(base["shape"]) if "shape" in base else [(0.0, 0.0)]
        cx = sum(p[0] for p in points) / len(points)
        cy = sum(p[1] for p in points) / len(points)
        (ax, ay), (bx, by) = step["line2"]
        out = (by - ay, ax - bx)
        if out[0] * (x - cx) + out[1] * (y - cy) < 0:
            out = (-out[0], -out[1])
        length = math.hypot(*out) or 1.0
        outward = rotate(turn, (out[0] / length, out[1] / length, 0.0))
        return edge, outward, rotate(turn, (0.0, 0.0, 1.0))

    def _edge_flange(
        self,
        body: str,
        index: int,
        step: dict[str, Any],
        base: dict[str, Any],
        part_pose: tuple[Vec3, Quat],
    ) -> None:
        """Foundation's length is the flat past the bend; SolidCraft's height
        runs from the corner the outer faces would meet in."""
        thickness = base["thickness"]
        radius = base["bend_radius"] if step["radius"] is None else step["radius"]
        angle = math.radians(abs(step["bend_angle"]))
        outer = radius + thickness
        beyond = outer * math.tan(angle / 2) if angle <= math.pi / 2 + 1e-9 else outer
        params: dict[str, Any] = {
            "height": clean(step["length"] + beyond),
            "angle": clean(abs(step["bend_angle"])),
            "body": body,
            "name": self.name(f"{body} EdgeFlange {index}"),
        }
        if angle > math.pi / 2 + 1e-9:
            params["height_from"] = "tangent"
        if step["radius"] is not None:
            params["radius"] = clean(radius)
        # How far inside the edge foundation starts the bend.
        inset = {
            "MATERIAL_OUTSIDE": radius * math.sin(angle),
            "BEND_OUTSIDE": radius,
        }.get(step["position"], outer * math.sin(angle))
        if abs(angle - math.pi / 2) > 1e-9 or step["position"] != "MATERIAL_INSIDE":
            params["position"] = "outside"
            params["offset"] = clean(-inset)
        up = step["bend_angle"] > 0
        rim = self._rim(step, base)
        if rim is not None:
            # Where the new flange's free edge ends up, for a flange built on it.
            point, out, normal = rim
            if not up:
                point = tuple(p - thickness * n for p, n in zip(point, normal))
                normal = tuple(-n for n in normal)
            shift = (outer if step["position"] == "MATERIAL_INSIDE" else radius) * (
                math.sin(angle) if step["position"] != "BEND_OUTSIDE" else 0.0
            )
            across = radius * math.sin(angle) - shift + step["length"] * math.cos(angle)
            rise = radius - radius * math.cos(angle) + step["length"] * math.sin(angle)
            self._rims[step["node_id"]] = (
                tuple(p + across * o + rise * n for p, o, n in zip(point, out, normal)),
                tuple(
                    math.cos(angle) * o + math.sin(angle) * n
                    for o, n in zip(out, normal)
                ),
                tuple(
                    math.cos(angle) * n - math.sin(angle) * o
                    for o, n in zip(out, normal)
                ),
            )
        self._on_sheet_edge("sheet.flange", params, step, base, part_pose, up)

    def _hem(
        self,
        body: str,
        index: int,
        step: dict[str, Any],
        base: dict[str, Any],
        part_pose: tuple[Vec3, Quat],
    ) -> None:
        thickness, gap = base["thickness"], step["gap"]
        closed = step["hem_type"] == "CLOSED"
        radius = max(gap / 2 if closed else gap, thickness / 2)
        if step["hem_type"] not in ("CLOSED", "OPEN"):
            self.approximate(
                f"a {step['hem_type'].lower()} hem is built as an open one, folded flat"
            )
        params = {
            # Foundation's length is the leg past the bend.
            "length": clean(step["length"] + radius + thickness),
            "gap": clean(2 * radius),
            "body": body,
            "name": self.name(f"{body} Hem {index}"),
        }
        self._on_sheet_edge("sheet.hem", params, step, base, part_pose, up=False)

    def _taper(self, op: dict[str, Any], params: dict[str, Any]) -> None:
        """Foundation's ``taper`` shrinks the far end by that fraction.

        The profile scales about the sketch origin: a far end of ``1 - taper``
        times the profile. SolidCraft drafts every wall by one angle instead,
        which is the same thing for a circle on the origin.
        """
        length = abs(op["end"] - op["start"])
        shapes = op["shapes"]
        reach = max(
            (abs(c) for s in shapes for p in _shape_points(s) for c in p), default=0.0
        )
        size = shapes[0]["radius"] if shapes[0]["kind"] == "circle" else reach
        # A cone's point has no size: stop just short of it.
        shrink = min(size * op["taper"], size - 1e-3)
        params["taper"] = clean(-math.degrees(math.atan2(shrink, length)))
        if not (
            len(shapes) == 1
            and shapes[0]["kind"] == "circle"
            and _same(shapes[0]["center"], (0.0, 0.0))
        ):
            self.approximate(
                f"taper {op['taper']:g} is built as a {-params['taper']:g} degree draft of every wall; "
                "foundation scales the profile about the sketch origin"
            )

    def part(
        self,
        label: str,
        operations: list[dict[str, Any]],
        part_pose: tuple[Vec3, Quat] = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0)),
    ) -> None:
        has_body = False
        is_sheet_metal = False
        op_features: dict[str, str] = {}
        op_bodies: dict[str, str] = {}
        separate_bodies = any(
            op["type"] in ("DeleteBodies", "KeepBodies") for op in operations
        )
        for index, op in enumerate(operations, start=1):
            if (
                is_sheet_metal
                and op["type"] in ("Extrusion", "Lathe", "Sphere", "Wedge")
                and not op["cut"]
            ):
                # Joining a solid feature onto a sheet metal body directly makes SolidCraft refuse
                # later sheet metal features in the same design. Combine into a regular solid instead.
                tmp = self.name(f"{label}_solid_add_{index}")
                self._emit_primitive_op(
                    tmp,
                    index,
                    op,
                    False,
                    part_pose,
                    op_features,
                    op_bodies,
                    separate_bodies=False,
                )
                self.op, self.label = op, label
                self.add(
                    "solid.combine",
                    target=tmp,
                    tools=[label],
                    operation="join",
                    keep_tools=False,
                )
                is_sheet_metal = False
                continue
            has_body = self._emit_primitive_op(
                label,
                index,
                op,
                has_body,
                part_pose,
                op_features,
                op_bodies,
                separate_bodies=separate_bodies,
            )
            if op["type"] == "SheetMetalToSolid":
                is_sheet_metal = True


def _collect_parts(
    resolver: _Resolver, root_id: str, script: Script
) -> list[tuple[str, list[dict[str, Any]], tuple[Vec3, Quat]]]:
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
    frame_id = root.deps.get("frame")
    part_pose: tuple[Vec3, Quat] = (
        resolver.frame(frame_id)
        if isinstance(frame_id, str)
        else ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0))
    )
    operations = []
    for op_id in _ids(root.deps.get("operations")):
        try:
            operations.append(resolver.operation(op_id))
        except _NodeError as error:
            script.unsupported.append(error.problem)
    return [(name, operations, part_pose)]


#: Options with no translation, and the values that need none.
_IGNORED: dict[tuple[str, str], tuple[Any, ...]] = {
    ("FillSurface", "continuity"): ("G0", "C0"),
    ("IsoparametricCurve", "at"): (0.5,),
    ("Loft", "closed"): (False,),
    ("Loft", "ruled"): (False,),
    ("SurfaceLoft", "closed"): (False,),
    ("SurfaceLoft", "ruled"): (False,),
    ("SurfaceLoft", "guides"): (),
    ("MultiSectionSweep", "guides"): (),
    ("PartingLineDraft", "both_sides"): (False,),
    ("PartingLineDraft", "parting_edges"): (),
    ("SheetMetalEdgeFlange", "gap"): (0.0,),
    ("SheetMetalEdgeFlange", "relief"): ("NONE",),
    ("SheetMetalEdgeFlange", "k_factor"): (),
    ("SheetMetalHem", "bend_radius"): (),
    ("SheetMetalHem", "k_factor"): (),
    ("SheetMetalFold", "bend_ids"): (),
    ("SheetMetalFold", "refold"): (),
    ("SheetMetalTab", "face"): (),
    ("SheetMetalSketchedBend", "fixed_face"): (),
    ("SheetMetalJog", "fixed_face"): (),
    ("TextOnPath", "start"): (0.0,),
    ("TextOnPath", "baseline_offset"): (0.0,),
    ("Unfold", "fixed_face"): (),
}


def _warn_of_ignored(resolver: _Resolver, script: Script) -> None:
    """Name every option set on a node that the compiler doesn't translate."""
    for node_id, node in resolver.nodes.items():
        for (kind, option), fine in _IGNORED.items():
            if node.type != kind:
                continue
            value = node.deps.get(option, node.params.get(option))
            if isinstance(value, str) and value in resolver.nodes:
                value = resolver.nodes[value].params.get("value", value)
            if isinstance(value, str):
                value = value.split(".")[-1]
            if value in (None, [], "") or value in fine:
                continue
            script.warnings.append(
                Problem(node_id, kind, f"{option} is not translated and has no effect")
            )
        if node.type in ("Spline", "BSpline", "Spline3D"):
            if 3 <= len(_ids(node.deps.get("points"))) <= _FEW_POINTS:
                script.warnings.append(
                    Problem(
                        node_id,
                        node.type,
                        "SolidCraft draws its own curve through the points; between them it can be a little off",
                    )
                )
        if node.type in ("Text", "TextOnPath"):
            script.warnings.append(
                Problem(node_id, node.type, "the text is in SolidCraft's own font")
            )


def compile_dag(dag: dict[str, Any], *, strict: bool = False) -> Script:
    """Compile a foundation DAG (``show_dag`` output) into a SolidCraft script.

    Operations the compiler cannot express are left out and listed in
    ``Script.unsupported``; with ``strict=True`` they raise instead.
    """
    script = Script()
    resolver = _Resolver(dag)
    emitter = _Emitter(script)
    used: set[str] = set()
    for name, operations, part_pose in _collect_parts(
        resolver, dag["rootNodeId"], script
    ):
        label, n = name, 2
        while label in used:
            label, n = f"{name} {n}", n + 1
        used.add(label)
        script.parts.append(label)
        emitter.part(label, operations, part_pose)
    _warn_of_ignored(resolver, script)
    if strict and script.unsupported:
        raise UnsupportedError(script.unsupported)
    return script
