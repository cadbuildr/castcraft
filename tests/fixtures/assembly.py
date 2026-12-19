from cadbuildr.foundation import (
    Part,
    Assembly,
    Sketch,
    Point,
    Circle,
    Rectangle,
    Extrusion,
    Lathe,
    Axis,
    Line,
    Polygon,
    Arc,
    CustomClosedShape,
    show,
)


class Plate(Part):
    def __init__(self):
        s = Sketch(self.xy())
        self.add_operation(
            Extrusion(Rectangle.from_center_and_sides(s.origin, 60, 40), 5)
        )


class Knob(Part):
    def __init__(self):
        s = Sketch(self.xz())
        pts = [
            Point(s, 0, 0),
            Point(s, 10, 0),
            Point(s, 10, 4),
            Point(s, 4, 12),
            Point(s, 0, 12),
        ]
        prof = Polygon([Line(pts[i], pts[(i + 1) % 5]) for i in range(5)])
        axis = Axis(Line(Point(s, 0, 0), Point(s, 0, 10)))
        self.add_operation(Lathe(prof, axis))
        s2 = Sketch(self.xy())
        a = Arc(Point(s2, -3, 0), Point(s2, 0, 3), Point(s2, 3, 0))
        l = Line(Point(s2, 3, 0), Point(s2, -3, 0))
        self.add_operation(Extrusion(CustomClosedShape([a, l]), 14, start=12))


class Asm(Assembly):
    def __init__(self):
        self.add_component(Plate())
        k = Knob()
        k.translate([0, 0, 5])
        self.add_component(k)


show(Asm())
