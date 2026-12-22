"""Measured facts about a design: each body's volume, size and round faces.

A picture can miss a hole; the engine's own numbers can't. ``check`` builds a
Foundation file in the headless engine, away from the open design, so trying
something out never leaves a trace there. ``measure`` reads any engine: a
headless ``engine.Session`` or the running ``live.App``.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any

#: The standard views ``solidcraft-cli snapshot`` draws.
VIEWS = ("iso", "front", "back", "top", "bottom", "left", "right")


def _round(values: Any) -> list[float]:
    return [round(float(v), 3) + 0.0 for v in values]


def _cylinders(faces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The cylindrical faces, those of one diameter and direction together.

    ``closed`` ones go all the way round (a hole or a boss) and ``at`` is their
    middle; the others are part of a round (a fillet, a slot's end).
    """
    groups: dict[tuple, dict[str, Any]] = {}
    for face in faces:
        cylinder = face.get("cylinder")
        if not cylinder:
            continue
        axis, origin = cylinder["axis"], cylinder["origin"]
        if next((a for a in axis if abs(a) > 1e-6), 1.0) < 0:
            axis = [-a for a in axis]
        middle = face["centroid"]
        along = sum((m - o) * a for m, o, a in zip(middle, origin, axis))
        foot = [o + along * a for o, a in zip(origin, axis)]
        closed = math.dist(foot, middle) < 1e-3 * cylinder["radius"] + 1e-6
        diameter = round(2 * cylinder["radius"], 3)
        key = (diameter, *_round(axis), closed)
        group = groups.setdefault(
            key,
            {
                "diameter": diameter,
                "axis": _round(axis),
                "closed": closed,
                "count": 0,
                "at": [],
            },
        )
        group["count"] += 1
        group["at"].append(_round(foot))
    return sorted(groups.values(), key=lambda g: (not g["closed"], g["diameter"]))


def measure(engine: Any) -> list[dict[str, Any]]:
    """Each body of the engine's design: name, volume, box, faces, cylinders."""
    report = engine.execute("document.inspect", timeline=False, measure=True)
    bodies = []
    for body in report.get("bodies") or []:
        reply = engine.execute("model.faces", body=body["name"])
        faces = reply.get("faces", []) if isinstance(reply, dict) else reply
        box = body.get("bbox") or body.get("bounds")
        volume = body.get("volume_mm3")
        bodies.append(
            {
                "name": body["name"],
                "volume_mm3": None if volume is None else round(volume, 3),
                "box": box and {"min": _round(box["min"]), "max": _round(box["max"])},
                "faces": len(faces),
                "cylinders": _cylinders(faces),
            }
        )
    return bodies


def check(
    source: Any,
    *,
    picture: str | Path | None = None,
    view: str = "iso",
    strict: bool = True,
) -> dict[str, Any]:
    """Build ``source`` headless and measure it; nothing is kept but ``picture``.

    Returns ``{"bodies": [...], "warnings": [...]}``.
    """
    from . import compile, engine
    from .staged import resolve

    if view not in VIEWS:
        raise ValueError(f"view must be one of {', '.join(VIEWS)}")
    script = compile(source, strict=strict)
    with tempfile.TemporaryDirectory() as tmp:
        design = Path(tmp) / "check.sc"
        with engine.Session() as session:
            notes = resolve(script.commands, session, strict=strict).notes
            bodies = measure(session)
            if picture is not None:
                session.save(design)
        if picture is not None:
            engine.snapshot(design, picture, view=view)
    return {"bodies": bodies, "warnings": [*map(str, script.warnings), *notes]}


def summary(bodies: list[dict[str, Any]]) -> str:
    """The measurements in a few lines of text."""
    lines = []
    for body in bodies:
        size = ""
        if body["box"]:
            spans = zip(body["box"]["min"], body["box"]["max"])
            size = " x ".join(f"{b - a:g}" for a, b in spans) + " mm, "
        lines.append(
            f"{body['name']}: {size}{body['volume_mm3']} mm3, {body['faces']} faces"
        )
        for c in body["cylinders"]:
            kind = "round (hole or boss)" if c["closed"] else "part round"
            places = ", ".join(f"({x:g}, {y:g}, {z:g})" for x, y, z in c["at"][:24])
            more = ", ..." if len(c["at"]) > 24 else ""
            axis = ", ".join(f"{a:g}" for a in c["axis"])
            lines.append(
                f"  {c['count']} x {kind}, diameter {c['diameter']:g}, along ({axis}), at {places}{more}"
            )
    return "\n".join(lines) or "The design has no bodies."
