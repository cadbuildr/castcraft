from cadbuildr.foundation import Part, Sketch, Point, Circle, Rectangle, Extrusion, show


class Bracket(Part):
    def __init__(self):
        s = Sketch(self.xy())
        base = Rectangle.from_center_and_sides(s.origin, 80, 50)
        self.add_operation(Extrusion(base, 6))

        top = Sketch(self.xy())
        hole = Circle(Point(top, 20, 10), 4)
        self.add_operation(Extrusion(hole, 6, cut=True))


show(Bracket())
