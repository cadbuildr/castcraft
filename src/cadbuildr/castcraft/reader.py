"""Read a SolidCraft design's feature tree. Needs no engine.

A ``.sc`` file is a zip whose ``document.json`` is the parametric history:
parameters, sketches (points, curves, constraints) and each feature's inputs.
``read`` returns that history with sketch geometry resolved to coordinates, so
an agent (or ``to_foundation``) can rewrite it as foundation code.
"""

from __future__ import annotations

import json
import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: SolidCraft's named origin planes as world (x_dir, y_dir). Its XZ sketch y
#: runs along world -Z (see `sketch.create`), unlike foundation's xz plane.
NAMED_PLANES: dict[str, tuple[list[float], list[float]]] = {
    "XY": ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0]),
    "TOP": ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0]),
    "XZ": ([1.0, 0.0, 0.0], [0.0, 0.0, -1.0]),
    "FRONT": ([1.0, 0.0, 0.0], [0.0, 0.0, -1.0]),
    "YZ": ([0.0, 1.0, 0.0], [0.0, 0.0, 1.0]),
    "RIGHT": ([0.0, 1.0, 0.0], [0.0, 0.0, 1.0]),
}


@dataclass
class FeatureTree:
    """A SolidCraft design's history."""

    name: str
    units: str
    format: str
    #: ``[{"name", "expr", "unit"}]``
    parameters: list[dict[str, Any]] = field(default_factory=list)
    #: Timeline steps in order. Each keeps SolidCraft's own keys; a sketch
    #: step's ``plane`` and ``curves`` are resolved (see ``_resolve_sketch``).
    features: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "units": self.units,
            "format": self.format,
            "parameters": self.parameters,
            "features": self.features,
        }

    def summary(self) -> str:
        """The tree as indented text, one line per step."""
        lines = [f"{self.name}  ({self.format}, {self.units})"]
        for p in self.parameters:
            lines.append(f"  param {p.get('name')} = {p.get('expr')}")
        for f in self.features:
            flag = "  [suppressed]" if f.get("suppressed") else ""
            lines.append(
                f"  #{f.get('id')} {f.get('type')} \"{f.get('name')}\"{flag}{_detail(f)}"
            )
        return "\n".join(lines)


def _detail(feature: dict[str, Any]) -> str:
    kind = feature.get("type")
    if kind == "sketch":
        plane = feature.get("plane", {})
        where = (
            plane.get("name")
            or f"origin {plane.get('origin')} x {plane.get('x_dir')} y {plane.get('y_dir')}"
        )
        curves = ", ".join(f"{c['type']} {c['id']}" for c in feature.get("curves", []))
        return f"  on {where}: {curves}"
    if kind == "extrude":
        extent = feature.get("extent", {})
        bits = [
            str(feature.get("operation")),
            f"distance {extent.get('distance')}",
            str(extent.get("direction")),
        ]
        if extent.get("start_offset"):
            bits.append(f"start_offset {extent['start_offset']}")
        return f"  of sketch #{feature.get('sketch')}: " + ", ".join(bits)
    if kind == "revolve":
        return f"  of sketch #{feature.get('sketch')}: {feature.get('operation')}, angle {feature.get('angle')}, axis {feature.get('axis')}"
    return ""


def _load_document(path: Path) -> dict[str, Any]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as container:
            return json.loads(container.read("document.json"))
    return json.loads(path.read_text())


def _resolve_plane(plane: dict[str, Any]) -> dict[str, Any]:
    kind = plane.get("type")
    if kind == "origin":
        name = str(plane.get("name", "XY"))
        named = NAMED_PLANES.get(name.upper())
        if named:
            return {
                "name": name,
                "origin": [0.0, 0.0, 0.0],
                "x_dir": named[0],
                "y_dir": named[1],
            }
    if kind == "custom" and isinstance(plane.get("plane"), dict):
        inner = plane["plane"]
        return {
            "origin": [float(c) + 0.0 for c in inner.get("origin", [0, 0, 0])],
            "x_dir": [float(c) + 0.0 for c in inner["x_dir"]],
            "y_dir": [float(c) + 0.0 for c in inner["y_dir"]],
        }
    # A face, a construction plane...: where it lies needs the engine.
    return {"unresolved": plane}


def _arc_through(
    center: list[float], start: list[float], end: list[float]
) -> list[float]:
    """A point midway along the arc that runs counter-clockwise from start to end."""
    radius = math.hypot(start[0] - center[0], start[1] - center[1])
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    a1 = math.atan2(end[1] - center[1], end[0] - center[0])
    sweep = (a1 - a0) % (2 * math.pi)
    mid = a0 + sweep / 2
    return [center[0] + radius * math.cos(mid), center[1] + radius * math.sin(mid)]


def _resolve_sketch(feature: dict[str, Any]) -> dict[str, Any]:
    sketch = feature.get("sketch") or {}
    points = [p.get("pos", [0.0, 0.0]) for p in sketch.get("points", [])]

    def at(index: Any) -> list[float]:
        return [float(c) for c in points[int(index)]]

    curves: list[dict[str, Any]] = []
    for curve in sketch.get("curves", []):
        kind = curve.get("type")
        out: dict[str, Any] = {
            "id": curve.get("id"),
            "type": kind,
            "construction": bool(curve.get("construction")),
        }
        if kind == "line":
            out.update(start=at(curve["a"]), end=at(curve["b"]))
        elif kind == "circle":
            out.update(center=at(curve["c"]), radius=float(curve["r"]))
        elif kind == "arc":
            # Stored counter-clockwise from a to b about c.
            start, end, center = at(curve["a"]), at(curve["b"]), at(curve["c"])
            out.update(
                start=start,
                end=end,
                center=center,
                through=_arc_through(center, start, end),
            )
        elif kind == "ellipse":
            out.update(
                center=at(curve["c"]),
                major_end=at(curve["m"]),
                minor_radius=float(curve["r"]),
            )
        else:
            out["raw"] = curve
        curves.append(out)
    resolved = {k: v for k, v in feature.items() if k != "sketch"}
    resolved["plane"] = _resolve_plane(feature.get("plane") or {})
    resolved["curves"] = curves
    resolved["constraints"] = sketch.get("constraints", [])
    return resolved


def read(path: str | Path) -> FeatureTree:
    """Read a ``.sc`` design (or a ``.json`` save) into a ``FeatureTree``."""
    path = Path(path)
    document = _load_document(path)
    features = [
        _resolve_sketch(f) if f.get("type") == "sketch" else dict(f)
        for f in document.get("features", [])
    ]
    return FeatureTree(
        name=str(document.get("name") or path.stem),
        units=str(document.get("units", "mm")),
        format=str(document.get("format", "")),
        parameters=[dict(p) for p in document.get("params", [])],
        features=features,
    )
