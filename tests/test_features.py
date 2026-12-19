"""Fillet, chamfer, shell, hole and patterns built by SolidCraft's engine, checked by volume.

The edges and faces these pick by rule are looked up in the built body
(``staged``); each part's volume is worked out by hand in its comment.
"""

import math
import sys
from pathlib import Path

import pytest

from cadbuildr.castcraft import build, compile
from cadbuildr.castcraft.engine import EngineNotFound, find_cli

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
import features  # noqa: E402

BLOCK = 80 * 50 * 20
HOLE = math.pi * 2**2 * 20

EXPECTED = {
    # Each rounded edge leaves (1 - pi/4) r^2 of its corner, 20 mm long.
    "FilletVertical": BLOCK - 4 * (1 - math.pi / 4) * 3**2 * 20,
    # Each bevel cuts a 1 x 1 / 2 triangle, 20 mm long.
    "ChamferVertical": BLOCK - 4 * 0.5 * 20,
    # Walls and floor 2 mm thick, inward: the inside is 76 x 46 x 18.
    "ShellOpenTop": BLOCK - 76 * 46 * 18,
    "HoleRow": BLOCK - 3 * HOLE,
    "HoleCircle": BLOCK - 4 * HOLE,
    "HolePatternOfPattern": BLOCK - 4 * HOLE,
}


def _engine() -> bool:
    try:
        find_cli()
        return True
    except EngineNotFound:
        return False


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_compiles_to_native_features(name):
    script = compile(getattr(features, name)())
    assert script.unsupported == []
    kinds = [c["command"] for c in script.commands if c["command"].startswith("solid.")]
    assert kinds[0] == "solid.extrude" and len(kinds) >= 2


@pytest.mark.skipif(not _engine(), reason="solidcraft-cli not installed")
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_volume(name, tmp_path):
    report = build(getattr(features, name)(), tmp_path / f"{name}.sc")
    assert report["body_count"] == 1
    assert report["total"]["volume_mm3"] == pytest.approx(EXPECTED[name], rel=1e-6)
