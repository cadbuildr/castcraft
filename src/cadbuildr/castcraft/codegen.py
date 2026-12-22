"""Feature tree -> foundation source.

A first, deterministic pass: sketches of lines, arcs, circles and ellipses,
extrudes and full revolves become foundation code that rebuilds the same
solid. Everything else is left as a ``# TODO castcraft`` comment carrying the
feature's data and listed in ``FoundationCode.untranslated``, so the agent
that takes over knows exactly what is still to write.
"""

from __future__ import annotations

import json
import keyword
import re
from dataclasses import dataclass, field
from typing import Any

from .reader import FeatureTree

_UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "deg": 1.0}
_NUMBER = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([a-zA-Z]*)\s*$")
_SAFE_EXPR = re.compile(r"^[\w\s.+\-*/()]+$")

_RESERVED = (
    "Arc",
    "Assembly",
    "Axis",
    "Circle",
    "CustomClosedShape",
    "Ellipse",
    "Extrusion",
    "Lathe",
    "Line",
    "Part",
    "PlaneFactory",
    "Point",
    "Point3D",
    "Polygon",
    "Sketch",
)

_HELPER = '''
def _plane(part, origin, x_dir, y_dir):
    """A sketch plane from a world origin and its x / y directions."""
    o, u, v = origin, x_dir, y_dir
    return PlaneFactory().get_plane_from_3_points(
        part.head.frame,
        [
            Point3D(o[0], o[1], o[2]),
            Point3D(o[0] + u[0], o[1] + u[1], o[2] + u[2]),
            Point3D(o[0] + v[0], o[1] + v[1], o[2] + v[2]),
        ],
    )
'''


@dataclass
class FoundationCode:
    source: str
    #: What the generator left as TODO comments, one line each.
    untranslated: list[str] = field(default_factory=list)


def _identifier(name: str, fallback: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name)
    ident = "".join(w[:1].upper() + w[1:] for w in words) or fallback
    if ident[0].isdigit() or keyword.iskeyword(ident):
        ident = f"{fallback}{ident}"
    return ident


def _num(value: float) -> str:
    rounded = round(float(value), 9)
    return repr(0.0 if rounded == 0 else rounded)


def _pair(p: list[float]) -> str:
    return f"{_num(p[0])}, {_num(p[1])}"


class _Generator:
    def __init__(self, tree: FeatureTree):
        self.tree = tree
        self.params = {str(p.get("name")) for p in tree.parameters}
        self.untranslated: list[str] = []
        self.uses_plane_helper = False
        #: part label -> body lines of its __init__
        self.parts: dict[str, list[str]] = {}
        self.sketches = {
            f.get("id"): f for f in tree.features if f.get("type") == "sketch"
        }
        self.last_part: str | None = None

    def expr(self, text: Any, what: str) -> str:
        """A SolidCraft expression ("6", "80 mm", "L / 2") as Python."""
        if isinstance(text, (int, float)):
            return _num(text)
        text = str(text)
        match = _NUMBER.match(text)
        if match and match.group(2) in ("", *_UNITS):
            return _num(float(match.group(1)) * _UNITS.get(match.group(2), 1.0))
        names = set(re.findall(r"[A-Za-z_]\w*", text))
        if _SAFE_EXPR.match(text) and names <= self.params:
            return text.strip()
        self.untranslated.append(
            f"{what}: expression {text!r} is not translated (0 used)"
        )
        return f"0  # TODO castcraft: {text!r}"

    def todo(self, feature: dict[str, Any], why: str) -> list[str]:
        label = f'{feature.get("type")} "{feature.get("name")}"'
        self.untranslated.append(f"{label}: {why}")
        data = json.dumps(
            {k: v for k, v in feature.items() if k not in ("curves", "constraints")},
            sort_keys=True,
        )
        return [f"# TODO castcraft: {label}: {why}", f"#   {data}"]

    # -- sketches -----------------------------------------------------------

    def plane(self, sketch: dict[str, Any]) -> str | None:
        plane = sketch.get("plane", {})
        if "unresolved" in plane:
            return None
        origin, x_dir, y_dir = plane["origin"], plane["x_dir"], plane["y_dir"]
        if (
            origin == [0.0, 0.0, 0.0]
            and x_dir == [1.0, 0.0, 0.0]
            and y_dir == [0.0, 1.0, 0.0]
        ):
            return "self.xy()"
        self.uses_plane_helper = True
        fmt = lambda v: "(" + ", ".join(_num(c) for c in v) + ")"  # noqa: E731
        return f"_plane(self, {fmt(origin)}, {fmt(x_dir)}, {fmt(y_dir)})"

    def shapes(
        self, sketch: dict[str, Any], var: str, profiles: Any
    ) -> tuple[list[str], list[str]]:
        """(code lines, shape variable names) for the sketch's closed profiles."""
        wanted: set[str] | None = None
        if isinstance(profiles, dict) and profiles.get("type") == "curves":
            wanted = {
                cid
                for loop in profiles.get("loops", [])
                for cid in (loop if isinstance(loop, list) else [])
            }
        elif isinstance(profiles, dict) and profiles.get("type") not in (None, "all"):
            self.untranslated.append(
                f'sketch "{sketch.get("name")}": profile pick {profiles.get("type")!r} read as all'
            )
        lines: list[str] = []
        names: list[str] = []
        chain: list[dict[str, Any]] = []
        for curve in sketch.get("curves", []):
            if curve.get("construction") or (
                wanted is not None and curve.get("id") not in wanted
            ):
                continue
            kind = curve.get("type")
            if kind == "circle":
                name = f"{var}_c{len(names) + 1}"
                lines.append(
                    f"{name} = Circle(Point({var}, {_pair(curve['center'])}), {_num(curve['radius'])})"
                )
                names.append(name)
            elif kind == "ellipse":
                cx, cy = curve["center"]
                mx, my = curve["major_end"]
                major = ((mx - cx) ** 2 + (my - cy) ** 2) ** 0.5
                if abs(my - cy) < 1e-9:
                    a, b = major, curve["minor_radius"]
                elif abs(mx - cx) < 1e-9:
                    a, b = curve["minor_radius"], major
                else:
                    lines += self.todo(
                        {"type": "ellipse", "name": curve.get("id"), **curve},
                        "tilted ellipse",
                    )
                    continue
                name = f"{var}_e{len(names) + 1}"
                lines.append(
                    f"{name} = Ellipse(Point({var}, {_pair(curve['center'])}), {_num(a)}, {_num(b)})"
                )
                names.append(name)
            elif kind in ("line", "arc"):
                chain.append(curve)
            else:
                lines += self.todo(
                    {"type": kind, "name": curve.get("id")}, "curve type not translated"
                )
        for loop in self._loops(chain, sketch):
            name = f"{var}_p{len(names) + 1}"
            parts = []
            for curve, flipped in loop:
                start, end = (
                    (curve["end"], curve["start"])
                    if flipped
                    else (curve["start"], curve["end"])
                )
                if curve["type"] == "line":
                    parts.append(
                        f"Line(Point({var}, {_pair(start)}), Point({var}, {_pair(end)}))"
                    )
                else:
                    parts.append(
                        f"Arc(Point({var}, {_pair(start)}), Point({var}, {_pair(curve['through'])}), Point({var}, {_pair(end)}))"
                    )
            ctor = (
                "Polygon"
                if all(c["type"] == "line" for c, _ in loop)
                else "CustomClosedShape"
            )
            lines.append(f"{name} = {ctor}([")
            lines += [f"    {p}," for p in parts]
            lines.append("])")
            names.append(name)
        return lines, names

    def _loops(
        self, curves: list[dict[str, Any]], sketch: dict[str, Any]
    ) -> list[list[tuple[dict[str, Any], bool]]]:
        """Chain lines and arcs end to end into closed loops."""

        def key(p: list[float]) -> tuple[float, float]:
            return (round(p[0], 6), round(p[1], 6))

        left = list(curves)
        loops = []
        while left:
            first = left.pop(0)
            loop = [(first, False)]
            start, cursor = key(first["start"]), key(first["end"])
            while cursor != start:
                for i, cand in enumerate(left):
                    if key(cand["start"]) == cursor:
                        loop.append((left.pop(i), False))
                        cursor = key(cand["end"])
                        break
                    if key(cand["end"]) == cursor:
                        loop.append((left.pop(i), True))
                        cursor = key(cand["start"])
                        break
                else:
                    break
            if cursor == start and len(loop) > 1:
                loops.append(loop)
            else:
                ids = ", ".join(str(c["id"]) for c, _ in loop)
                self.untranslated.append(
                    f'sketch "{sketch.get("name")}": open chain {ids} left out'
                )
        return loops

    # -- features -----------------------------------------------------------

    def part_for(self, feature: dict[str, Any]) -> tuple[str, bool]:
        """(part label, is this feature a cut)."""
        operation = str(feature.get("operation", "new_body"))
        if operation in ("new_body", "new"):
            names = (
                feature.get("body_names") or feature.get("requested_body_names") or []
            )
            label = str(names[0]) if names else f"Body{len(self.parts) + 1}"
            self.parts.setdefault(label, [])
            self.last_part = label
            return label, False
        targets = feature.get("targets") or []
        label = (
            str(targets[0])
            if targets and str(targets[0]) in self.parts
            else (self.last_part or "Body1")
        )
        self.parts.setdefault(label, [])
        if operation not in ("join", "cut"):
            self.untranslated.append(
                f'{feature.get("type")} "{feature.get("name")}": operation {operation!r} read as join'
            )
        return label, operation == "cut"

    def feature(self, feature: dict[str, Any], index: int) -> None:
        kind = feature.get("type")
        if kind == "sketch":
            return  # emitted with the feature built on it
        if kind == "hole" and not feature.get("suppressed"):
            self.hole(feature, index)
            return
        if kind in ("fillet", "chamfer") and not feature.get("suppressed"):
            if self.edge_feature(feature):
                return
        if kind not in ("extrude", "revolve") or feature.get("suppressed"):
            why = (
                "suppressed"
                if feature.get("suppressed")
                else "feature type not translated"
            )
            target = self.parts.setdefault(self.last_part or "Body1", [])
            target += self.todo(feature, why)
            return
        label, cut = self.part_for(feature)
        body = self.parts[label]
        sketch = self.sketches.get(feature.get("sketch"))
        plane = self.plane(sketch) if sketch else None
        if sketch is None or plane is None:
            body += self.todo(
                feature,
                "its sketch plane is a face or construction plane (needs the engine to locate)",
            )
            return
        var = f"s{index}"
        body.append(f'# {sketch.get("name")} -> {feature.get("name")}')
        body.append(f"{var} = Sketch({plane})")
        lines, shapes = self.shapes(sketch, var, feature.get("profiles"))
        body += lines
        if not shapes:
            body += self.todo(feature, "no closed profile found in its sketch")
            return
        shape_arg = shapes[0] if len(shapes) == 1 else "[" + ", ".join(shapes) + "]"
        if len(shapes) > 1:
            body.append(
                "# NOTE: in SolidCraft a profile drawn inside another is a hole; check this matches."
            )
        cut_arg = ", cut=True" if cut else ""
        what = f'{kind} "{feature.get("name")}"'
        if kind == "extrude":
            extent = feature.get("extent", {})
            if (
                any(
                    extent.get(k) for k in ("through_all", "to", "to_next", "distance2")
                )
                or "distance" not in extent
            ):
                body += self.todo(feature, "extent other than a plain distance")
                return
            distance = self.expr(extent["distance"], what)
            offset = (
                self.expr(extent["start_offset"], what)
                if extent.get("start_offset")
                else None
            )
            direction = str(extent.get("direction", "positive"))
            if direction == "symmetric":
                start, end = f"-({distance}) / 2", f"({distance}) / 2"
            elif direction in ("negative", "reverse", "flip"):
                start, end = "0", f"-({distance})"
            else:
                start, end = "0", distance
            if offset is not None:
                start = offset if start == "0" else f"{offset} + {start}"
                end = f"{offset} + {end}"
            start_arg = "" if start == "0" else f", start={start}"
            if feature.get("taper") or extent.get("taper"):
                self.untranslated.append(f"{what}: taper not translated")
                body.append(
                    "# TODO castcraft: this extrude has a taper (draft angle) that is not translated"
                )
            body.append(
                f"self.add_operation(Extrusion({shape_arg}, {end}{start_arg}{cut_arg}))"
            )
        else:
            axis = feature.get("axis", {})
            angle = self.expr(feature.get("angle", "360 deg"), what)
            line = next(
                (
                    c
                    for c in sketch.get("curves", [])
                    if c.get("id") == axis.get("curve") and c.get("type") == "line"
                ),
                None,
            )
            if axis.get("type") != "sketch_line" or line is None or angle != "360.0":
                body += self.todo(
                    feature, "revolve other than a full turn about a line of its sketch"
                )
                return
            body.append(
                f"axis{index} = Axis(Line(Point({var}, {_pair(line['start'])}), Point({var}, {_pair(line['end'])})))"
            )
            body.append(f"self.add_operation(Lathe({shape_arg}, axis{index}{cut_arg}))")

    def edge_feature(self, feature: dict[str, Any]) -> bool:
        """A fillet or chamfer whose edges SolidCraft stored as points on them.

        Each point becomes a small ``InBoxFinderRule`` box: castcraft's own
        compiler (and CADbuildr's kernel) keep the edges whose midpoint is in
        it, so this holds when the stored point is the edge's midpoint, which
        is what SolidCraft stores for a picked edge. False: left as a TODO.
        """
        kind = feature.get("type")
        points = feature.get("edges")
        size_key = "radius" if kind == "fillet" else "distance"
        if (
            not isinstance(points, list)
            or not points
            or not all(isinstance(p, list) and len(p) == 3 for p in points)
            or feature.get(size_key) is None
            or feature.get("radius_end") is not None
        ):
            return False
        what = f'{kind} "{feature.get("name")}"'
        size = self.expr(feature.get(size_key), what)
        eps = 0.01
        boxes = [
            "InBoxFinderRule(Point3D({}), Point3D({}))".format(
                ", ".join(_num(c - eps) for c in p), ", ".join(_num(c + eps) for c in p)
            )
            for p in points
        ]
        rule = (
            boxes[0]
            if len(boxes) == 1
            else "EitherFinderRule([" + ", ".join(boxes) + "])"
        )
        body = self.parts.setdefault(self.last_part or "Body1", [])
        body.append(f"# {feature.get('name')}")
        method = "fillet_edges" if kind == "fillet" else "chamfer_edges"
        body.append(f"self.{method}({size}, edges=EdgeFinder({rule}))")
        return True

    def hole(self, feature: dict[str, Any], index: int) -> None:
        """A simple hole drilled from sketch circles: a cut of circles that deep."""
        label = self.last_part or "Body1"
        targets = feature.get("participants") or feature.get("targets") or []
        if targets and str(targets[0]) in self.parts:
            label = str(targets[0])
        body = self.parts.setdefault(label, [])
        what = f'hole "{feature.get("name")}"'
        points = feature.get("points") or {}
        sketch = self.sketches.get(points.get("sketch"))
        plane = self.plane(sketch) if sketch else None
        kind = (feature.get("hole") or {}).get("type", "simple")
        if sketch is None or plane is None or kind not in ("simple", "drilled"):
            body += self.todo(
                feature, "only simple holes drilled from sketch points are translated"
            )
            return
        circles = {
            c.get("id"): c
            for c in sketch.get("curves", [])
            if c.get("type") == "circle"
        }
        centres = []
        for ref in points.get("ids") or [c for c in circles]:
            curve = circles.get(str(ref).split(".")[0])
            if curve is None:
                body += self.todo(feature, f"hole point {ref!r} is not a circle centre")
                return
            centres.append(curve["center"])
        if not centres or "depth" not in feature or "diameter" not in feature:
            body += self.todo(feature, "a hole without points, depth or diameter")
            return
        depth = self.expr(feature["depth"], what)
        radius = f"({self.expr(feature['diameter'], what)}) / 2"
        # `direction` points out of the hole; it is drilled the other way.
        out = feature.get("direction") or [0.0, 0.0, -1.0]
        normal = [
            sketch["plane"]["x_dir"][1] * sketch["plane"]["y_dir"][2]
            - sketch["plane"]["x_dir"][2] * sketch["plane"]["y_dir"][1],
            sketch["plane"]["x_dir"][2] * sketch["plane"]["y_dir"][0]
            - sketch["plane"]["x_dir"][0] * sketch["plane"]["y_dir"][2],
            sketch["plane"]["x_dir"][0] * sketch["plane"]["y_dir"][1]
            - sketch["plane"]["x_dir"][1] * sketch["plane"]["y_dir"][0],
        ]
        along = -sum(o * n for o, n in zip(out, normal)) >= 0
        end = depth if along else f"-({depth})"
        var = f"s{index}"
        body.append(f'# {sketch.get("name")} -> {feature.get("name")}')
        body.append(f"{var} = Sketch({plane})")
        shapes = []
        for n, centre in enumerate(centres, start=1):
            shapes.append(f"Circle(Point({var}, {_pair(centre)}), {radius})")
        shape_arg = shapes[0] if len(shapes) == 1 else "[" + ", ".join(shapes) + "]"
        body.append(f"self.add_operation(Extrusion({shape_arg}, {end}, cut=True))")

    def source(self) -> str:
        for index, feature in enumerate(self.tree.features, start=1):
            self.feature(feature, index)
        out = [
            f'"""{self.tree.name}: foundation code generated by castcraft from a SolidCraft design ({self.tree.format})."""',
            "",
            "from cadbuildr.foundation import (",
            "    Arc, Assembly, Axis, Circle, CustomClosedShape, Ellipse, Extrusion, Lathe, Line,",
            "    EdgeFinder, EitherFinderRule, InBoxFinderRule,",
            "    Part, PlaneFactory, Point, Point3D, Polygon, Sketch, show,",
            ")",
            "",
        ]
        for p in self.tree.parameters:
            name = str(p.get("name"))
            out.append(
                f"{name} = {self.expr(p.get('expr'), 'parameter ' + name)}  # {p.get('expr')}"
            )
        if self.uses_plane_helper:
            out.append(_HELPER)
        classes = []
        used: set[str] = set(_RESERVED)
        for label, body in self.parts.items():
            cls = _identifier(label, "Part")
            while cls in used:
                cls += "_"
            used.add(cls)
            classes.append(cls)
            out += [
                "",
                f"class {cls}(Part):",
                f'    """SolidCraft body "{label}"."""',
                "",
                "    def __init__(self):",
            ]
            out += [f"        {line}" for line in (body or ["pass"])]
            out.append("")
        if not classes:
            out += ["", "# The design has no feature castcraft could translate.", ""]
        elif len(classes) == 1:
            out += ["", f"show({classes[0]}())", ""]
        else:
            root = _identifier(self.tree.name, "Design")
            while root in used:
                root += "Design"
            out += ["", f"class {root}(Assembly):", "    def __init__(self):"]
            out += [f"        self.add_component({cls}())" for cls in classes]
            out += ["", "", f"show({root}())", ""]
        return "\n".join(out)


def to_foundation(tree: FeatureTree) -> FoundationCode:
    """Foundation source that rebuilds ``tree``; see the module docstring for limits."""
    generator = _Generator(tree)
    source = generator.source()
    return FoundationCode(source=source, untranslated=generator.untranslated)
