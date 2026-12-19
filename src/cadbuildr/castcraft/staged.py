"""Run a script whose fillets, chamfers and shells pick edges or faces by rule.

``compile_dag`` leaves those picks open: such a command carries
``"select": {"kind": "edges" | "faces", "body", "rule"}``. ``resolve`` runs
the commands before it, asks the engine for the body's edges (``model.edges``)
or faces (``model.faces``), keeps those the rule matches and fills the command
in. The same loop drives the headless engine (``engine.build``) and the running
app (``App.push``): only the two callbacks differ.
"""

from __future__ import annotations

from typing import Any, Callable

from .selection import select_edges, select_faces

#: Runs a list of finished commands on the design built so far.
RunBatch = Callable[[list[dict[str, Any]]], Any]
#: ``query("model.edges" | "model.faces", body)`` -> the engine's reply.
Query = Callable[[str, str], Any]


class SelectionEmpty(RuntimeError):
    """A rule picked nothing, so the command would fail or do nothing."""


def fill(step: dict[str, Any], query: Query) -> dict[str, Any]:
    """``step`` with its rule turned into the edges or faces it picks."""
    select = step["select"]
    params = dict(step["params"])
    body = select["body"]
    if select["kind"] == "edges":
        reply = query("model.edges", body)
        edges = select_edges(_list(reply, "edges"), select["rule"])
        if not edges:
            raise SelectionEmpty(
                f"{params.get('name')}: the edge rule picks no edge of {body!r}"
            )
        params["edges"] = [{"body": body, "index": e.index} for e in edges]
        # The rule already chose every edge; don't let SolidCraft add tangent ones.
        params.setdefault("tangent_chain", False)
    else:
        reply = query("model.faces", body)
        faces = select_faces(_list(reply, "faces"), select["rule"])
        if not faces:
            raise SelectionEmpty(
                f"{params.get('name')}: the face rule picks no face of {body!r}"
            )
        params["faces"] = [list(f.point) for f in faces]
    return {"command": step["command"], "params": params}


def _list(reply: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(reply, dict):
        if isinstance(reply.get(key), list):
            return reply[key]
        inner = reply.get("result")
        if isinstance(inner, dict) and isinstance(inner.get(key), list):
            return inner[key]
    raise RuntimeError(f"unexpected reply to model.{key}: {str(reply)[:200]}")


def resolve(
    commands: list[dict[str, Any]], run: RunBatch, query: Query
) -> list[dict[str, Any]]:
    """Run ``commands`` in order, filling each open pick in; return them all, filled.

    Finished commands go to ``run`` in batches, one batch before each pick (so
    the engine has built what the rule looks at) and one at the end.
    """
    done: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for step in commands:
        if "select" not in step:
            pending.append(step)
            continue
        if pending:
            run(pending)
            pending = []
        filled = fill(step, query)
        done_step = [filled]
        run(done_step)
        done.extend(done_step)
    if pending:
        run(pending)
    # Rebuild the order: every command, with picks filled.
    out: list[dict[str, Any]] = []
    filled_iter = iter(done)
    for step in commands:
        out.append(next(filled_iter) if "select" in step else step)
    return out
