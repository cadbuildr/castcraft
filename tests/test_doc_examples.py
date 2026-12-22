"""Every example of the CADbuildr documentation, built by SolidCraft and measured.

``fixtures/doc_examples.json.gz`` holds each example's DAG with the volume and
bounding box CADbuildr's own kernel gives it. An example must match both, or be
listed here: ``APPROXIMATE`` for those SolidCraft builds differently, which must
then say so in a warning, and ``REFERENCE_OFF`` for those where the reference is
the one that is wrong.
"""

import gzip
import json
import math
from pathlib import Path

import pytest

from cadbuildr.castcraft import compile_dag, engine
from cadbuildr.castcraft.staged import resolve

FIXTURE = Path(__file__).parent / "fixtures" / "doc_examples.json.gz"
EXAMPLES = json.loads(gzip.decompress(FIXTURE.read_bytes()))

#: A lone sketch: nothing to build.
SKETCHES = {
    "Part1160",
    "pencil_close",
    "pencil_example",
    "plate",
    "sketches_circle_in_square",
}

#: Built with a known difference, and the volume SolidCraft gives (None: a
#: volume that isn't compared).
APPROXIMATE = {
    "bspline_profile": 4226.5,
    "loft_with_guides": None,
    "multi_section_sweep": 24046.6,
    "parting_draft_corners": 76484.1,
    "projected_curve_sweep": 1299.8,
    "rip_example": None,
    "sheet_metal_box_corners": 27446.1,
    "sheet_metal_corner_break": 15371.4,
    "sheet_metal_corner_relief": 15172.1,
    "sheet_metal_form_tool": 8934.5,
    "sheet_metal_forming": 9295.2,
    "sheet_metal_from_solid": 7200.0,
    "sheet_metal_hem_types": 8253.7,
    "sheet_metal_inline_bend": 9615.1,
    "sheet_metal_jog": 16030.2,
    "sheet_metal_lofted_bend": 8839.4,
    "sheet_metal_lofted_unfold": 17678.8,
    "sheet_metal_miter": 8502.7,
    "sheet_metal_miter_tray": 19159.8,
    "sheet_metal_partial_fold": 43275.6,
    "sheet_metal_unfold_fixed_face": 14411.4,
    "surface_features": 9118.1,
    "wing_naca_loft": None,
    "wing_rib_attachment": None,
}

_FLAT = "the kernel's flat pattern is a bend setback too long at every bend"
#: The reference is wrong; the volume is checked by hand instead.
REFERENCE_OFF = {
    "ellipsoid": (4 / 3 * math.pi * 30 * 20 * 15, "the reference mesh is empty"),
    "mountain_svg": (131820.7, "the reference cuts more than the drawing covers"),
    "project_footprint": (6000.0, "the reference counts a flat footprint as volume"),
    "section_example": (5210.9, "the reference isn't sectioned"),
    "sheet_metal_contour_flange": (23085.5, _FLAT),
    "sheet_metal_cut": (14229.9, _FLAT),
    "sheet_metal_hat_channel": (
        30140.6,
        _FLAT + "; and it seats the outward lips a sheet thickness lower",
    ),
    "sheet_metal_unfold_comparison": (14411.4, _FLAT),
    "sheet_metal_unfolded_bracket": (7194.4, _FLAT),
    "stitch_box": (0.0, "an open tube; the reference gives it a negative volume"),
    "sweep_twist": (9976.6, "the reference isn't twisted"),
}


def _built(name: str) -> tuple[float, list[float], list[str]]:
    script = compile_dag(EXAMPLES[name]["dag"], strict=True)
    with engine.Session() as session:
        notes = resolve(script.commands, session).notes
        bodies = session._tool("inspect_design")["bodies"]
    boxes = [b.get("bbox") or b.get("bounds") for b in bodies]
    low = [min(b["min"][i] for b in boxes) for i in range(3)]
    high = [max(b["max"][i] for b in boxes) for i in range(3)]
    volume = sum(b.get("volume_mm3") or 0.0 for b in bodies)
    return volume, low + high, [str(w) for w in script.warnings] + notes


def test_lists_name_real_examples():
    listed = [*SKETCHES, *APPROXIMATE, *REFERENCE_OFF]
    assert len(listed) == len(set(listed)) and set(listed) <= set(EXAMPLES)
    assert len(EXAMPLES) - len(SKETCHES) == 127


@pytest.mark.parametrize("name", sorted(SKETCHES))
def test_a_lone_sketch_is_refused(name):
    with pytest.raises(ValueError, match="found Sketch"):
        compile_dag(EXAMPLES[name]["dag"])


@pytest.mark.parametrize("name", sorted(set(EXAMPLES) - SKETCHES))
def test_example_builds_as_foundation_does(name):
    volume, box, said = _built(name)
    if name in APPROXIMATE:
        assert said, "differs from foundation without a warning"
        if APPROXIMATE[name] is not None:
            assert volume == pytest.approx(APPROXIMATE[name], rel=0.02)
        return
    if name in REFERENCE_OFF:
        assert volume == pytest.approx(REFERENCE_OFF[name][0], rel=0.02, abs=0.1)
        return
    reference = EXAMPLES[name]
    assert volume == pytest.approx(reference["volume"], rel=0.02)
    size = math.dist(reference["box"][:3], reference["box"][3:])
    assert box == pytest.approx(reference["box"], abs=0.01 * size)
