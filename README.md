# castcraft

Turn a [CADbuildr Foundation](https://github.com/cadbuildr/foundation) part or assembly into a [SolidCraft](https://solidcraft.io) design with native, editable sketches and features, and read a SolidCraft design back as Foundation code.

SolidCraft is an open-source parametric CAD app; Foundation is CAD written in
Python. castcraft doesn't export a dead solid: each Foundation operation
becomes a sketch, an extrude, a fillet, a hole or a pattern in SolidCraft's
timeline, which you can edit there by hand.

## Install

```bash
pip install cadbuildr-castcraft
```

Writing a `.sc` file also needs SolidCraft's own engine, `solidcraft-cli`.
An installed SolidCraft puts it on `PATH`; without the app,
`pip install solidcraft` fetches it. `SOLIDCRAFT_CLI=/path/to/solidcraft-cli`
picks a particular one. Compiling, reading a `.sc` and generating code need no
engine.

## Example

```python
from cadbuildr.foundation import Extrusion, Part, Rectangle, Sketch
from cadbuildr.castcraft import build, read, to_foundation


class Plate(Part):
    def __init__(self):
        sketch = Sketch(self.xy())
        outline = Rectangle.from_center_and_sides(sketch.origin, 80, 50)
        self.add_operation(Extrusion(outline, 6))


build(Plate(), "plate.sc")  # a design with a real sketch and a real extrude
print(to_foundation(read("plate.sc")).source)  # and back to Foundation code
```

The same from a shell, where `bracket.py` is a file that calls `show()`:

```bash
castcraft build bracket.py -o bracket.sc   # a .sc file
castcraft check bracket.py                 # sizes and holes, measured
castcraft push bracket.py                  # into the SolidCraft you have open
castcraft code bracket.sc -o back.py       # Foundation code from a design
```

`push` talks to the running app (turn its control channel on in Preferences >
AI). Pushing an edited part replaces what the last push built and leaves your
own features alone.

## What's included

- **`build`, `compile`**: a `Part`, an `Assembly`, or the path of a `.py` or
  DAG `.json` file to a `.sc`, or to the command script SolidCraft runs.
- **`App`**: the running app. Push a script, list the timeline, take a
  screenshot.
- **`check`, `measure`**: a design's size, volume and every hole's diameter and
  position, from the engine rather than a picture.
- **`read`, `to_foundation`**: a `.sc` to its feature tree, and to Foundation
  code.
- **`castcraft`**: all of these on the command line.

Sketches, solids, fillets and chamfers, holes, patterns, surfaces, sheet metal
and assemblies are translated:
[the full table](https://github.com/cadbuildr/castcraft/blob/main/docs/translation.md).

## Learn more

- [What is translated, and how closely](https://github.com/cadbuildr/castcraft/blob/main/docs/translation.md)
- [Command line](https://github.com/cadbuildr/castcraft/blob/main/docs/cli.md)
- [`examples/enclosure.py`](https://github.com/cadbuildr/castcraft/blob/main/examples/enclosure.py): a hollow box with rounded corners and a grid of holes
- [How it works, tests and releases](https://github.com/cadbuildr/castcraft/blob/main/docs/development.md)
- [Changes](https://github.com/cadbuildr/castcraft/blob/main/CHANGELOG.md)
- [Using CADbuildr in SolidCraft](https://documentation.cadbuildr.com/plugins/solidcraft)

## Limits

The 127 buildable examples of the CADbuildr documentation are built with
SolidCraft 0.62.0, 0.68.0 and 0.69.1 in the tests, and their volume and size
compared with CADbuildr's own kernel. 24 of them come out different, mostly
sheet metal corners, miters and lofted bends; castcraft prints a warning for
each. An operation with no translation stops the build instead of being
dropped (`--partial` builds the rest).

Reading a design back covers sketches, extrudes, full revolves, holes, fillets
and chamfers; any other feature is left in the code as a `# TODO castcraft`
comment with its data.

## Licence

MIT. castcraft is not affiliated with SolidCraft and bundles none of its code
or assets. One test design comes from SolidCraft's own test files, under MIT
(`tests/fixtures/LICENSE-solidcraft-corpus`).
