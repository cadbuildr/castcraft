"""castcraft 0.1's selector functions, kept for scripts written against them.

New code uses ``selection``. These take ``body_topology``'s reply and 0.1's
snake_case rule names, and return points instead of edges and faces.
"""

from __future__ import annotations

from typing import Any

from . import selection

_KINDS = {
    "parallel_to_axis": "parallelToAxis",
    "in_direction": "inDirection",
    "at_angle": "atAngle",
    "in_plane": "inPlane",
    "in_box": "inBox",
    "at_distance": "atDistance",
    "contains_point": "containsPoint",
    "is_circle": "isCircle",
    "length_range": "lengthRange",
    "radius_range": "radiusRange",
    "of_type": "ofType",
    "on_face": "onFace",
    "side_faces": "sideFaces",
    "sort_by": "sortBy",
}


def _rule(rule: dict[str, Any]) -> dict[str, Any] | None:
    if rule["kind"] == "all":
        return None
    out = {**rule, "kind": _KINDS.get(rule["kind"], rule["kind"])}
    if "rules" in out:
        out["rules"] = [_rule(r) for r in out["rules"] if r["kind"] != "all"]
    for old, new in (("rule", "rule"), ("face_rule", "rule")):
        if old in out:
            out[new] = _rule(out.pop(old))
    if "type_name" in out:
        out["type"] = out.pop("type_name")
    for key in ("by", "take"):
        if key in out:
            out[key] = str(out[key]).upper()
    return out


def select_edges(topo: dict[str, Any], rule: dict[str, Any]) -> list[list[float]]:
    """The midpoints of the edges ``rule`` picks."""
    picked = selection.select_edges(
        topo.get("edges") or [], _rule(rule), topo.get("faces") or []
    )
    return [e.raw["mid"] for e in picked]


def select_faces(topo: dict[str, Any], rule: dict[str, Any]) -> list[list[float]]:
    """A point on each face ``rule`` picks."""
    picked = selection.select_faces(topo.get("faces") or [], _rule(rule))
    return [f.raw["point"] for f in picked]
