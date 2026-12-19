"""The compiler needs no engine: DAG in, command script out."""

import json
from pathlib import Path

import pytest

from cadbuildr.castcraft import UnsupportedError, compile_dag

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.dag.json").read_text())


def test_bracket_is_two_sketches_and_two_features():
    script = compile_dag(load("bracket"))
    assert [c["command"] for c in script.commands] == [
        "sketch.create", "sketch.line", "sketch.finish", "solid.extrude",
        "sketch.create", "sketch.circle.center", "sketch.finish", "solid.hole",
    ]  # fmt: skip
    base, cut = script.commands[3]["params"], script.commands[7]["params"]
    assert base == {
        "sketch": "bracket Sketch 1",
        "distance": 6.0,
        "operation": "new",
        "body_name": "bracket",
        "name": "bracket Extrude 1",
    }
    # A straight cut of one circle size is SolidCraft's Hole feature.
    assert cut == {
        "sketch": "bracket Sketch 2",
        "diameter": 8.0,
        "depth": 6.0,
        "targets": ["bracket"],
        "name": "bracket Hole 2",
    }
    assert script.commands[1]["params"] == {
        "points": [[-40.0, -25.0], [40.0, -25.0], [40.0, 25.0], [-40.0, 25.0]],
        "closed": True,
    }
    assert script.unsupported == [] and script.parts == ["bracket"]


def test_assembly_places_parts_and_keeps_them_apart():
    script = compile_dag(load("assembly"))
    assert script.parts == ["plate", "knob"]
    by_name = {
        c["params"].get("name"): c for c in script.commands if "name" in c["params"]
    }
    # The knob sits 5 mm up, on foundation's xz plane (sketch y along world +Z).
    assert by_name["knob Sketch 1"]["params"]["plane"] == {
        "origin": [0.0, 0.0, 5.0],
        "x_dir": [1.0, 0.0, 0.0],
        "y_dir": [0.0, 0.0, 1.0],
    }
    assert by_name["knob Revolve 1"]["params"]["axis"] == "cadbuildr_axis"
    # Extrusion(start=12, end=14) -> 2 mm, starting 12 mm off the plane, joined to its own body only.
    top = by_name["knob Extrude 2"]["params"]
    assert (top["distance"], top["start_offset"], top["targets"]) == (
        2.0,
        12.0,
        ["knob"],
    )
    arcs = [c for c in script.commands if c["command"] == "sketch.arc.three_point"]
    assert arcs[0]["params"] == {
        "start": [-3.0, 0.0],
        "through": [0.0, 3.0],
        "end": [3.0, 0.0],
    }


def test_symmetric_extent_and_ellipse():
    script = compile_dag(load("shapes"))
    extrudes = [c["params"] for c in script.commands if c["command"] == "solid.extrude"]
    assert (
        extrudes[-1]["direction"] == "symmetric" and extrudes[-1]["distance"] == 100.0
    )
    ellipse = next(
        c["params"] for c in script.commands if c["command"] == "sketch.ellipse"
    )
    assert ellipse["major"] == [32.0, 10.0] and ellipse["minor_radius"] == 6.0


def test_unsupported_operation_is_reported_not_dropped_silently():
    dag = load("bracket")
    dag["serializableNodes"]["Fillet"] = 999
    cut_id = next(
        node_id
        for node_id, node in dag["DAG"].items()
        if node["type"] == dag["serializableNodes"]["Extrusion"]
    )
    dag["DAG"][cut_id]["type"] = 999
    script = compile_dag(dag)
    # The base became a Fillet (no translation), so the cut after it has no body to cut.
    assert [p.node_type for p in script.unsupported] == ["Fillet", "Extrusion"]
    assert script.commands == []
    with pytest.raises(UnsupportedError):
        compile_dag(dag, strict=True)
