"""Reading a design and writing it back as foundation code."""

import os
import shutil
from pathlib import Path

import pytest

from cadbuildr.castcraft import build, compile, read, to_foundation

FIXTURES = Path(__file__).parent / "fixtures"
HAS_ENGINE = bool(
    os.environ.get("SOLIDCRAFT_CLI")
    or shutil.which("solidcraft-cli")
    or shutil.which("solidcraft")
)


def test_read_resolves_sketch_geometry():
    tree = read(FIXTURES / "assembly.design.json")
    assert [f["type"] for f in tree.features] == [
        "sketch",
        "extrude",
        "sketch",
        "revolve",
        "sketch",
        "extrude",
    ]
    arc = next(c for c in tree.features[4]["curves"] if c["type"] == "arc")
    assert [round(v, 6) for v in arc["through"]] == [0.0, 3.0]
    assert "knob Revolve 1" in tree.summary()


def test_generated_code_compiles_to_the_same_script(tmp_path):
    code = to_foundation(read(FIXTURES / "assembly.design.json"))
    assert code.untranslated == []
    source = tmp_path / "back.py"
    source.write_text(code.source)
    again, original = compile(source), compile(FIXTURES / "assembly.py")
    assert [c["command"] for c in again.commands] == [
        c["command"] for c in original.commands
    ]
    extrude = lambda s: [
        c["params"] for c in s.commands if c["command"] == "solid.extrude"
    ]  # noqa: E731
    assert [(p["distance"], p.get("start_offset")) for p in extrude(again)] == [
        (p["distance"], p.get("start_offset")) for p in extrude(original)
    ]


@pytest.mark.skipif(not HAS_ENGINE, reason="needs solidcraft-cli (set SOLIDCRAFT_CLI)")
@pytest.mark.parametrize("name", ["bracket", "shapes", "assembly"])
def test_file_round_trip_keeps_the_volume(tmp_path, name):
    first = build(FIXTURES / f"{name}.py", tmp_path / f"{name}.sc")
    code = to_foundation(read(tmp_path / f"{name}.sc"))
    assert code.untranslated == []
    (tmp_path / "back.py").write_text(code.source)
    second = build(tmp_path / "back.py", tmp_path / "back.sc")
    assert second["body_count"] == first["body_count"]
    assert second["total"]["volume_mm3"] == pytest.approx(
        first["total"]["volume_mm3"], rel=1e-9
    )
