"""The Hub example compiles to native features, and builds when an engine is found."""

import importlib.util
import math
from pathlib import Path

import pytest

from cadbuildr.castcraft import compile_dag
from cadbuildr.castcraft.dag import dag_of
from cadbuildr.castcraft.engine import EngineNotFound, find_cli

EXAMPLE = Path(__file__).parents[1] / "examples" / "enclosure.py"


def _enclosure():
    spec = importlib.util.spec_from_file_location("enclosure_example", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Enclosure()


def test_example_compiles_to_native_features():
    script = compile_dag(dag_of(_enclosure()))
    assert not script.unsupported
    commands = [c["command"] for c in script.commands]
    for command in ("solid.extrude", "solid.fillet", "solid.shell", "solid.hole"):
        assert command in commands
    assert "solid.pattern.rectangular" in commands


def _engine() -> bool:
    try:
        find_cli()
        return True
    except EngineNotFound:
        return False


@pytest.mark.skipif(not _engine(), reason="no solidcraft-cli")
def test_example_builds_four_holes_on_the_grid(tmp_path):
    from cadbuildr.castcraft import build
    from cadbuildr.castcraft.engine import exec_command

    design = tmp_path / "enclosure.sc"
    report = build(_enclosure(), design)
    assert report["body_count"] == 1
    reply = exec_command(design, "model.faces", {"body": "enclosure"})
    faces = reply.get("faces") or reply["result"]["faces"]
    holes = sorted(
        (round(f["centroid"][0]), round(f["centroid"][1]))
        for f in faces
        if f["surface_type"] == "cylinder"
        and f["area"] == pytest.approx(math.pi * 3.2 * 2.0, rel=1e-6)
    )
    assert holes == [(-40, -20), (-40, 20), (40, -20), (40, 20)]
