"""Finder rules on SolidCraft's edge and face lists, no engine needed."""

from cadbuildr.castcraft.selection import select_edges, select_faces


def edge(i, start, end, mid, length, name="F1|F2"):
    return {
        "index": i,
        "start": start,
        "end": end,
        "mid": mid,
        "length": length,
        "name": name,
    }


EDGES = [
    edge(0, [-40, 25, 20], [-40, -25, 20], [-40, 0, 20], 50),  # top, along Y
    edge(1, [40, -25, 0], [40, -25, 20], [40, -25, 10], 20),  # vertical
    edge(2, [-40, 25, 0], [-40, 25, 20], [-40, 25, 10], 20),  # vertical
    edge(3, [5, 0, 0], [5, 0, 10], [5, 0, 5], 10, name="F2:side:c1"),  # a seam
    edge(4, [5, 0, 0], [5, 0, 0], [-5, 0, 0], 31.4159265359),  # a full circle r=5
]


def test_all_edges_leave_seams_out():
    assert [e.index for e in select_edges(EDGES, None)] == [0, 1, 2, 4]


def test_direction_matches_either_way_and_box_takes_midpoints():
    up = {"kind": "inDirection", "direction": [0, 0, -1]}
    assert [e.index for e in select_edges(EDGES, up)] == [1, 2]
    box = {"kind": "inBox", "corner1": [0, -30, -1], "corner2": [50, 0, 30]}
    rule = {"kind": "and", "rules": [up, box]}
    assert [e.index for e in select_edges(EDGES, rule)] == [1]


def test_circles_by_radius():
    rule = {"kind": "radiusRange", "min": 4, "max": 6}
    picked = select_edges(EDGES, rule)
    assert [e.index for e in picked] == [4] and abs(picked[0].radius - 5) < 1e-6


def test_faces_by_plane():
    faces = [
        {"index": 0, "point": [1, 2, 20], "plane_normal": [0, 0, 1], "name": "top"},
        {"index": 1, "point": [1, 2, 0], "plane_normal": [0, 0, -1], "name": "bottom"},
    ]
    rule = {"kind": "inPlane", "origin": [0, 0, 0], "normal": [0, 0, 1], "distance": 20}
    assert [f.name for f in select_faces(faces, rule)] == ["top"]
