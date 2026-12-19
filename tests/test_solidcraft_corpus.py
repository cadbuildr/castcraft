"""A design made in SolidCraft (its own test corpus) read back as foundation code and rebuilt.

fixtures/m0-box-fillet-hole.solidcraft is from tangency-labs/solidcraft
(apps/solidcraft-cli/tests/corpus), MIT OR Apache-2.0, (c) 2026 SolidCraft
contributors: a 40 x 30 x 20 block, a 3 mm fillet on one vertical edge, a
10 mm through hole.
"""

from pathlib import Path

import pytest

from cadbuildr.castcraft import build, read, to_foundation
from cadbuildr.castcraft import engine

DESIGN = Path(__file__).parent / "fixtures" / "m0-box-fillet-hole.solidcraft"
# 40*30*20 - (3^2 - pi*3^2/4)*20 - pi*5^2*20
VOLUME = 22390.57534261664


def test_every_feature_translates():
    code = to_foundation(read(DESIGN))
    assert code.untranslated == []
    assert "self.fillet_edges(3.0, edges=EdgeFinder(InBoxFinderRule(" in code.source
    assert "Extrusion(s2_p1, width / 2)" in code.source


def test_round_trip_keeps_the_geometry(tmp_path):
    try:
        engine.find_cli()
    except Exception:
        pytest.skip("no SolidCraft engine")
    source = tmp_path / "part.py"
    source.write_text(to_foundation(read(DESIGN)).source)
    out = tmp_path / "roundtrip.sc"
    build(source, out)
    (a,) = engine.measure(DESIGN)["bodies"]
    (b,) = engine.measure(out)["bodies"]
    assert b["volume_mm3"] == pytest.approx(VOLUME, rel=1e-9)
    assert a["volume_mm3"] == pytest.approx(VOLUME, rel=1e-9)
    assert b["bbox"] == a["bbox"]
    assert (b["faces"], b["edges"]) == (a["faces"], a["edges"])
