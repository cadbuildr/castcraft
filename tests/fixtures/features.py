"""Parts using fillet, chamfer, hole, shell and patterns, with volumes checkable by hand.

Each is an 80 x 50 x 20 mm block (80000 mm3) and one feature.
"""

import cadbuildr.foundation as f
from cadbuildr.foundation import Circle, Extrusion, Hole, Part, Point, Rectangle, Sketch

UP = f.Point3D(0, 0, 1)


class _Block(Part):
    def block(self):
        s = Sketch(self.xy())
        body = Extrusion(Rectangle.from_center_and_sides(s.origin, 80, 50), 20)
        self.add_operation(body)
        return body


class FilletVertical(_Block):
    """The 4 vertical edges rounded r=3."""

    def __init__(self):
        self.block()
        self.fillet_edges(3, edges=f.EdgeFinder(f.InDirectionFinderRule(UP)))


class ChamferVertical(_Block):
    """The 4 vertical edges bevelled 1 mm."""

    def __init__(self):
        self.block()
        self.chamfer_edges(1, edges=f.EdgeFinder(f.InDirectionFinderRule(UP)))


class ShellOpenTop(_Block):
    """Hollowed to 2 mm walls, the top face removed."""

    def __init__(self):
        body = self.block()
        top = f.FaceFinder(
            f.InBoxFinderRule(f.Point3D(-50, -30, 19), f.Point3D(50, 30, 21))
        )
        self.shell(body, 2, faces=top)


class HoleRow(_Block):
    """Three through holes, d=4, 30 mm apart: one hole and a linear pattern."""

    def __init__(self):
        self.block()
        s = Sketch(self.xy())
        cut = Extrusion(Circle(Point(s, 30, 15), 2), 20, cut=True)
        self.add_operation(cut)
        self.linear_pattern(cut, [-1, 0, 0], 3, 30)


class HoleCircle(_Block):
    """Four through holes, d=4, on a 15 mm radius: a Hole and a polar pattern."""

    def __init__(self):
        self.block()
        hole = Hole(Point(Sketch(self.xy()), 15, 0), 2, 20)
        self.add_operation(hole)
        cut = self.operations[-1]
        self.polar_pattern(cut, 4)


class HolePatternOfPattern(_Block):
    """Four through holes, d=4: one hole, a pattern along X, that pattern along Y."""

    def __init__(self):
        self.block()
        s = Sketch(self.xy())
        cut = Extrusion(Circle(Point(s, -30, -15), 2), 20, cut=True)
        self.add_operation(cut)
        self.linear_pattern(cut, [1, 0, 0], 2, 60)
        row = self.operations[-1]
        self.linear_pattern(row, [0, 1, 0], 2, 30)
