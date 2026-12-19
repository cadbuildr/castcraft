from cadbuildr.foundation import (
    Part,
    Sketch,
    Point,
    Circle,
    Rectangle,
    Square,
    Hexagon,
    Ellipse,
    Extrusion,
    Hole,
    show,
)


class Shapes(Part):
    def __init__(self):
        s = Sketch(self.xy())
        self.add_operation(
            Extrusion(Rectangle.from_center_and_sides(s.origin, 100, 60), 10)
        )
        s2 = Sketch(self.xy())
        self.add_operation(Extrusion(Hexagon(Point(s2, -30, 0), 8), 18, start=10))
        s3 = Sketch(self.xy())
        self.add_operation(Extrusion(Ellipse(Point(s3, 20, 10), 12, 6), 16, start=10))
        s4 = Sketch(self.xy())
        self.add_operation(
            Extrusion(Square.from_center_and_side(Point(s4, 20, -15), 10), 10, cut=True)
        )
        s5 = Sketch(self.xy())
        self.add_operation(Hole(Point(s5, -30, 0), 3, 18))
        s6 = Sketch(self.yz())
        self.add_operation(
            Extrusion(Circle(Point(s6, 0, 5), 2), 50, start=-50, cut=True)
        )


show(Shapes())
