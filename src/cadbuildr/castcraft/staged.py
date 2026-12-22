"""Run a script whose steps depend on what the steps before them built.

``compile_dag`` leaves such a step unfinished, in one of two ways:

- ``"select": {"kind": "edges" | "faces" | "face", "body", "rule"}``: the edges
  or faces are picked by a rule, looked up in the built body;
- ``"open": {"kind": ...}``: a step SolidCraft can only take once something is
  known: which body a split made (``split``) or a STEP file brought in
  (``import_step``), which way a surface's faces point (``thicken``), or where
  a surface is (``iso_curve``).

``resolve`` runs the commands in order, asks the engine what it needs to know
and finishes each step. The headless engine (``engine.Session``) and the running
app (``live.App``) are driven by the same loop: both have ``batch``,
``execute`` and ``bodies``.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Protocol

from .selection import corner_slot, needs_faces, select_edges, select_faces

Command = dict[str, Any]


class Engine(Protocol):
    """What ``resolve`` needs from the engine it drives."""

    def batch(self, commands: list[Command]) -> Any: ...

    def execute(self, command: str, **params: Any) -> Any: ...

    def bodies(self) -> list[str]: ...


class SelectionEmpty(RuntimeError):
    """A rule picked nothing, so the command would fail or do nothing."""


class Resolved:
    """What ``resolve`` ran: finished commands, and where it had to improvise."""

    def __init__(self) -> None:
        self.commands: list[Command] = []
        self.notes: list[str] = []

    @property
    def names(self) -> list[str]:
        """The timeline steps the commands made."""
        return [
            c["params"]["name"]
            for c in self.commands
            if "name" in c["params"] and c["command"] != "sheet.manage_rules"
        ]


def is_open(step: Command) -> bool:
    return "select" in step or "open" in step


def resolve(
    commands: list[Command], engine: Engine, *, strict: bool = True
) -> Resolved:
    """Run ``commands`` on ``engine``, finishing each open step on the way.

    Finished commands go in batches, one before each open step (so the engine
    has built what the step looks at) and one at the end. A rule that picks
    nothing raises ``SelectionEmpty``; with ``strict=False`` its step is left
    out and noted instead.
    """
    return _Run(engine, strict).all(commands)


def _list(reply: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(reply, dict):
        if isinstance(reply.get(key), list):
            return reply[key]
        inner = reply.get("result")
        if isinstance(inner, dict) and isinstance(inner.get(key), list):
            return inner[key]
    raise RuntimeError(f"unexpected reply to model.{key}: {str(reply)[:200]}")


class _Run:
    def __init__(self, engine: Engine, strict: bool):
        self.engine = engine
        self.strict = strict
        self.done = Resolved()

    def all(self, commands: list[Command]) -> Resolved:
        pending: list[Command] = []
        for step in commands:
            if not is_open(step):
                pending.append(step)
                continue
            if pending:
                self.run(*pending)
                pending = []
            if "select" in step:
                self.select(step)
            else:
                getattr(self, "open_" + step["open"]["kind"])(step)
        if pending:
            self.run(*pending)
        return self.done

    def run(self, *commands: Command) -> None:
        self.engine.batch(list(commands))
        self.done.commands.extend(commands)

    def edges(self, body: str) -> list[dict[str, Any]]:
        return _list(self.engine.execute("model.edges", body=body), "edges")

    def faces(self, body: str) -> list[dict[str, Any]]:
        return _list(self.engine.execute("model.faces", body=body), "faces")

    # -- steps that pick edges or faces ------------------------------------

    def select(self, step: Command) -> None:
        body, rule = step["select"]["body"], step["select"]["rule"]
        kind, name = step["select"]["kind"], step["params"].get("name")
        if kind != "edges" and rule is not None and rule["kind"] == "containsPoint":
            # SolidCraft takes a face by a point on it, which is what this is.
            point = list(rule["point"])
            where = {"face": point} if kind == "face" else {"faces": [point]}
            self.attempt(step["command"], {**step["params"], **where}, body, [])
            return
        if kind == "edges":
            faces = self.faces(body) if needs_faces(rule) else None
            surface = step["command"].startswith("surface.")
            picked: list[Any] = select_edges(
                self.edges(body), rule, faces, seams=surface
            )
        else:
            picked = select_faces(self.faces(body), rule)
        if not picked:
            what = "edge" if kind == "edges" else "face"
            message = f"{name}: the {what} rule picks no {what} of {body!r}"
            if self.strict:
                raise SelectionEmpty(message)
            self.done.notes.append(f"{message}; the step is left out")
            return
        params = dict(step["params"])
        if kind == "edges":
            if params.get("type") == "variable":
                self.variable_fillet(step["command"], params, body, picked)
                return
            if step["command"].startswith("sheet."):
                params["edges"] = [list(picked[0].mid)]
            elif surface:
                params["edges"] = [list(e.mid) for e in picked]
            else:
                params["edges"] = [{"body": body, "index": e.index} for e in picked]
            if step["command"] in ("solid.fillet", "solid.chamfer"):
                # The rule already chose every edge; don't add tangent ones.
                params.setdefault("tangent_chain", False)
        elif kind == "faces":
            params["faces"] = [list(f.point) for f in picked]
        else:
            params["face"] = list(picked[0].point)
        self.attempt(step["command"], params, body, picked)

    def attempt(
        self, command: str, params: dict[str, Any], body: str, picked: list[Any]
    ) -> None:
        try:
            self.run({"command": command, "params": params})
        except RuntimeError as error:
            other = self.instead(command, params, body, picked, str(error))
            if other is None:
                raise
            self.run(*other)

    def variable_fillet(
        self, command: str, params: dict[str, Any], body: str, picked: list[Any]
    ) -> None:
        """One step per edge: SolidCraft grows the radius from a point of one edge."""
        for n, edge in enumerate(picked, start=1):
            own = {
                **params,
                # By point: the edges are renumbered after each fillet.
                "edges": [list(edge.mid)],
                "start": list(edge.start),
                "tangent_chain": False,
            }
            if n > 1:
                own["name"] = f"{params['name']}.{n}"
            self.run({"command": command, "params": own})

    def instead(
        self,
        command: str,
        params: dict[str, Any],
        body: str,
        picked: list[Any],
        error: str,
    ) -> list[Command] | None:
        """Another way to build a step the engine refuses, for refusals we know."""
        name = params.get("name")
        if command == "solid.emboss" and re.search(
            "seam|crosses an edge|not fitting", error
        ):
            deboss = params.get("mode") == "deboss"
            self.done.notes.append(
                f"{name}: SolidCraft can't wrap this profile on the face; built as a straight extrusion of the sketch"
            )
            return [
                {
                    "command": "solid.extrude",
                    "params": {
                        "sketch": params["sketch"],
                        "distance": params["depth"],
                        "direction": "negative" if deboss else "symmetric",
                        "operation": "cut" if deboss else "join",
                        "targets": params["targets"],
                        "name": name,
                    },
                }
            ]
        if command == "solid.offset_face" and "loops cross" in error:
            distance, sketch = params["distance"], f"{name} Sketch"
            if len(picked) != 1:
                return None
            face = picked[0]
            return [
                {
                    "command": "sketch.create",
                    "params": {
                        "plane": {
                            "face": list(face.point),
                            "body": body,
                            "index": face.index,
                        },
                        "name": sketch,
                    },
                },
                {"command": "sketch.finish", "params": {}},
                {
                    "command": "solid.extrude",
                    "params": {
                        "sketch": sketch,
                        "distance": abs(distance),
                        "direction": "positive" if distance > 0 else "negative",
                        "operation": "join" if distance > 0 else "cut",
                        "targets": [body],
                        "name": name,
                    },
                },
            ]
        return None

    # -- the other open steps ----------------------------------------------

    def open_split(self, step: Command) -> None:
        """Split, then drop the piece that isn't kept."""
        before = set(self.engine.bodies())
        self.run({"command": step["command"], "params": step["params"]})
        made = [b for b in self.engine.bodies() if b not in before]
        keep = step["open"]["keep"]
        if keep == "BOTH" or not made:
            return
        # The piece on the plane's positive side keeps the body's name.
        body = step["params"]["body"]
        drop = [body] if keep == "NEGATIVE" else made
        self.run(
            {
                "command": "solid.remove",
                "params": {"bodies": drop, "name": f"{step['params']['name']} Remove"},
            }
        )
        if keep == "NEGATIVE":
            self.run(
                {"command": "body.rename", "params": {"bodies": made[:1], "name": body}}
            )

    def open_import_step(self, step: Command) -> None:
        """Insert a STEP file held in the script, and name the body it brings."""
        wanted, name = step["open"]["body"], step["open"]["filename"] or "import"
        name = Path(name).name
        if not name.lower().endswith((".step", ".stp")):
            name += ".step"
        before = set(self.engine.bodies())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_text(step["open"]["content"], encoding="utf-8")
            self.run(
                {
                    "command": step["command"],
                    # No link: the file is gone once this step has run.
                    "params": {**step["params"], "path": str(path), "link": False},
                }
            )
        made = [b for b in self.engine.bodies() if b not in before]
        if not made:
            raise RuntimeError(f"{name}: the STEP file brought no body")
        if made[0] != wanted:
            self.run(
                {
                    "command": "body.rename",
                    "params": {"bodies": made[:1], "name": wanted},
                }
            )

    def open_thicken(self, step: Command) -> None:
        """Thicken a surface, turning faces that point the other way first."""
        surface, params = step["open"]["surface"], dict(step["params"])
        remove = {
            "command": "solid.remove",
            "params": {"bodies": [surface], "name": f"{params['name']} Remove"},
        }
        for _ in range(8):
            try:
                self.run({"command": step["command"], "params": params})
            except RuntimeError as error:
                message = str(error)
                if "different ways" in message:
                    pair = re.search(r"faces (\d+) and (\d+)", message)
                    index = int(pair.group(2)) if pair else 0
                    face = next(
                        f for f in self.faces(surface) if int(f["index"]) == index
                    )
                    self.run(
                        {
                            "command": "surface.reverse_normal",
                            "params": {
                                "body": surface,
                                "faces": [face["point"]],
                                "name": self.fresh(f"{params['name']} Flip"),
                            },
                        }
                    )
                    continue
                if "offset is refused" in message:
                    self.done.notes.append(
                        f"{params['name']}: SolidCraft cannot thicken this surface; it stays a surface"
                    )
                    self.run(
                        {
                            "command": "body.rename",
                            "params": {
                                "bodies": [surface],
                                "name": params["body_name"],
                            },
                        }
                    )
                    return
                if "thicker than" in message and params["thickness"] > 0:
                    params["thickness"] = -params["thickness"]
                    self.done.notes.append(
                        f"{params['name']}: thickened to the other side of the surface; SolidCraft refuses foundation's side"
                    )
                    continue
                raise
            self.run(remove)
            return
        raise RuntimeError(
            f"{params['name']}: could not turn the surface's faces one way"
        )

    def open_enclose(self, step: Command) -> None:
        """Fill what a set of surfaces closes off on all sides.

        A box around the surfaces is cut by each of them, extended to reach
        through it; the pieces that don't touch the box's own walls are the
        enclosed ones.
        """
        params, surfaces = dict(step["params"]), step["open"]["surfaces"]
        name, body = params["name"], params["body_name"]
        faces = {s: self.faces(s) for s in surfaces}
        ends = [
            p for s in surfaces for e in self.edges(s) for p in (e["start"], e["mid"])
        ]
        low = [min(c) - 10.0 for c in zip(*ends)]
        high = [max(c) + 10.0 for c in zip(*ends)]
        before = set(self.engine.bodies())
        self.run(
            {
                "command": "solid.box",
                "params": {
                    "corner": low,
                    "length": high[0] - low[0],
                    "width": high[1] - low[1],
                    "height": high[2] - low[2],
                    "operation": "new",
                    "body_name": body,
                    "name": name,
                },
            }
        )
        cuts = 0
        for surface in surfaces:
            for piece in [b for b in self.engine.bodies() if b not in before]:
                cuts += 1
                split = {
                    "body": piece,
                    "tool": {"body": surface, "point": faces[surface][0]["point"]},
                    "name": f"{name} Cut {cuts}",
                }
                try:
                    self.run({"command": "solid.split_body", "params": split})
                except RuntimeError:
                    continue  # the surface doesn't reach this piece
        inside, outside = [], []
        for piece in [b for b in self.engine.bodies() if b not in before]:
            touches = any(
                f.get("plane_normal")
                and any(
                    abs(c - a) < 1e-6 or abs(c - b) < 1e-6
                    for c, a, b, n in zip(f["centroid"], low, high, f["plane_normal"])
                    if abs(n) > 1 - 1e-9
                )
                for f in self.faces(piece)
            )
            (outside if touches else inside).append(piece)
        if not inside:
            raise RuntimeError(f"{name}: the surfaces close off no region")
        removed = {"bodies": [*outside, *surfaces], "name": f"{name} Remove"}
        self.run({"command": "solid.remove", "params": removed})
        if len(inside) > 1:
            join = {"target": inside[0], "tools": inside[1:], "operation": "join"}
            self.run(
                {"command": "solid.combine", "params": {**join, "name": f"{name} Join"}}
            )
        if inside[0] != body:
            self.run(
                {
                    "command": "body.rename",
                    "params": {"bodies": inside[:1], "name": body},
                }
            )

    def open_rip(self, step: Command) -> None:
        """Cut a slot along each picked corner, where its two walls meet.

        The slot lies in the plane that halves the corner and goes twice the
        wall's thickness deep, as CADbuildr's kernel cuts it.
        """
        params, how = step["params"], step["open"]
        edges = select_edges(self.edges(how["body"]), how["rule"])
        faces = select_faces(self.faces(how["body"]), None)
        slots = []
        for edge in edges:
            walls = [f for f in faces if f.name in edge.name.split("|")]
            if (
                not edge.straight
                or len(walls) != 2
                or None in [w.normal for w in walls]
            ):
                self.done.notes.append(
                    f"{params['name']}: left out a curved corner; only a straight one between two flat walls is ripped"
                )
                continue
            slots.append(corner_slot(edge, walls, faces))
        if not edges:
            raise SelectionEmpty(f"{params['name']}: the edge rule picks no edge")
        for n, (origin, across, inward, length, depth) in enumerate(slots, start=1):
            name = params["name"] if n == 1 else f"{params['name']}.{n}"
            half = how["gap"] / 2
            corners = [[-half, -0.1], [half, -0.1], [half, depth], [-half, depth]]
            plane = {"origin": origin, "x_dir": across, "y_dir": inward}
            self.run(
                {
                    "command": "sketch.create",
                    "params": {"plane": plane, "name": f"{name} Sketch"},
                },
                {
                    "command": "sketch.line",
                    "params": {"points": corners, "closed": True},
                },
                {"command": "sketch.finish", "params": {}},
                {
                    "command": step["command"],
                    "params": {
                        **params,
                        "name": name,
                        "sketch": f"{name} Sketch",
                        "distance": length,
                    },
                },
            )

    def open_iso_curve(self, step: Command) -> None:
        face = self.faces(step["open"]["body"])[0]
        self.run(
            {
                "command": step["command"],
                "params": {**step["params"], "face": face["point"]},
            }
        )

    def fresh(self, name: str) -> str:
        taken, wanted, n = set(self.done.names), name, 2
        while name in taken:
            name, n = f"{wanted} ({n})", n + 1
        return name
