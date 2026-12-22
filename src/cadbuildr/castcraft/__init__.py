"""castcraft: foundation <-> SolidCraft.

``build`` casts a foundation Part or Assembly into a SolidCraft design with
native sketches and features; ``read`` and ``to_foundation`` bring a SolidCraft
design's feature tree back as data or as foundation code; ``App`` does the same
against the running desktop app.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .check import check, measure
from .codegen import FoundationCode, to_foundation
from .compiler import FeatureRef, Problem, Script, UnsupportedError, compile_dag
from .dag import dag_of
from .live import App, AppError
from .reader import FeatureTree, read

__all__ = [
    "App",
    "AppError",
    "FeatureRef",
    "FeatureTree",
    "FoundationCode",
    "Problem",
    "Script",
    "UnsupportedError",
    "build",
    "check",
    "compile",
    "compile_dag",
    "dag_of",
    "measure",
    "read",
    "to_foundation",
]


def compile(
    source: Any, *, strict: bool = False
) -> Script:  # noqa: A001 - mirrors castiron's API
    """The SolidCraft command script for a Part, Assembly, DAG or ``.py`` / ``.json`` file."""
    return compile_dag(dag_of(source), strict=strict)


def build(source: Any, out: str | Path, *, strict: bool = True) -> dict[str, Any]:
    """Write ``source`` as a SolidCraft design file (``.sc``) with native features.

    Runs SolidCraft's own engine headless (see ``engine.find_cli``). Returns its
    measurement of the result. ``strict`` (the default here) refuses a build
    that would leave operations out; pass ``strict=False`` to write what can be
    built and read ``compile(source).unsupported`` for the rest.
    """
    from . import engine

    script = compile(source, strict=strict)
    report, _ = engine.build(script.commands, out, strict=strict)
    return report
