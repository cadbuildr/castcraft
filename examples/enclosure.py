"""A project enclosure, as the CADbuildr agent built it in SolidCraft.

100 x 60 x 30 mm, 6 mm rounded vertical corners, hollowed to 2 mm walls open
at the top, and four 3.2 mm mounting holes on an 80 x 40 mm grid (one hole and
one two-direction pattern). Every operation becomes a native SolidCraft
feature:

    castcraft build examples/enclosure.py -o enclosure.sc   # a .sc file
    castcraft push examples/enclosure.py                    # the open design
"""

from cadbuildr.foundation import (
    Circle,
    EdgeFinder,
    Extrusion,
    FaceFinder,
    InBoxFinderRule,
    InDirectionFinderRule,
    Part,
    Point,
    Point3D,
    Rectangle,
    Sketch,
    show,
)

LENGTH, WIDTH, HEIGHT = 100.0, 60.0, 30.0
CORNER_RADIUS = 6.0
WALL = 2.0
HOLE_DIAMETER = 3.2
GRID_X, GRID_Y = 80.0, 40.0


class Enclosure(Part):
    def __init__(self):
        super().__init__()
        sketch = Sketch(self.xy())
        box = Extrusion(
            Rectangle.from_center_and_sides(sketch.origin, LENGTH, WIDTH), HEIGHT
        )
        self.add_operation(box)
        self.fillet_edges(
            CORNER_RADIUS, edges=EdgeFinder(InDirectionFinderRule(Point3D(0, 0, 1)))
        )
        top = InBoxFinderRule(
            Point3D(-LENGTH, -WIDTH, HEIGHT - 0.5), Point3D(LENGTH, WIDTH, HEIGHT + 0.5)
        )
        self.shell(box, WALL, faces=FaceFinder(top))
        holes = Sketch(self.xy())
        hole = Extrusion(
            Circle(Point(holes, -GRID_X / 2, -GRID_Y / 2), HOLE_DIAMETER / 2),
            WALL,
            cut=True,
        )
        self.add_operation(hole)
        self.linear_pattern(
            hole, [1, 0, 0], 2, GRID_X, direction2=[0, 1, 0], count2=2, spacing2=GRID_Y
        )


if __name__ == "__main__":
    show(Enclosure())
