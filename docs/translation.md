# What castcraft translates

## Foundation → SolidCraft

`compile` emits one sketch per Foundation operation, holding that operation's
profile, and one feature on it. Each Foundation part becomes one named body;
parts placed in an `Assembly` keep their placement through an explicit world
plane per sketch.

| Foundation | SolidCraft command |
|---|---|
| `Extrusion` (start / end, cut) | `solid.extrude` (distance, direction, start offset; new / join / cut) |
| `Lathe` | `solid.revolve` about a construction line of the sketch |
| `Hole`, or a cut `Extrusion` of equal circles starting on the sketch plane | `solid.hole` (diameter, depth) at the circle centres |
| `Rectangle`, `Square`, `Polygon`, `Hexagon` | one closed `sketch.line` |
| `CustomClosedShape` of `Line` and `Arc` | `sketch.line`, `sketch.arc.three_point` |
| `Circle`, `Ellipse` | `sketch.circle.center`, `sketch.ellipse` |
| `Fillet` (`fillet_edges`; `radius_end` = variable radius) | `solid.fillet` |
| `Chamfer` (distance, `distance2` or `angle_deg`) | `solid.chamfer` |
| `Shell` (open faces from a `FaceFinder`; none = closed hollow) | `solid.shell` |
| `LinearPattern` (one or two directions; a linear pattern of a one-direction one becomes its second direction) | `solid.pattern.rectangular` |
| `PolarPattern` | `solid.pattern.circular` |

Edge and face picks use Foundation's finder rules (`EdgeFinder`,
`FaceFinder`), evaluated with replicad's meaning: a direction matches either
sign, `inBox` keeps the edges or faces whose midpoint is in the box. The
compiler leaves each pick open; `staged.py` builds the design up to that
feature, asks the engine for `model.edges` / `model.faces`, and fills in
`{body, index}` refs or face points. This works the same in the headless
engine and in the running app.

Not translated, listed in `Script.unsupported`: lofts, sweeps, splines, sheet
metal, `radius_points` fillets, patterns of patterns other than the
two-direction case. `build` refuses to write when the list is not empty,
unless `strict=False` (`--partial` on the CLI).

Known limits:

- An extrusion taper is passed through as SolidCraft's draft angle, with a
  warning: its sign is unchecked.
- A pattern of a feature that adds material makes each copy a body of its own
  in SolidCraft (a warning says so).
- Fillet, chamfer, shell, hole and both patterns are checked against
  hand-worked volumes in the real engine (`tests/test_features.py`).

## SolidCraft → Foundation

`read` opens a `.sc` (a zip around `document.json`) and returns a
`FeatureTree`: parameters, sketches with their geometry, and each feature's
inputs. `to_foundation` turns it into Foundation code:

- sketches of lines, arcs, circles and axis-aligned ellipses, on the origin
  planes or explicit planes;
- extrudes with a plain distance, full revolves about a sketch line, holes;
- fillets and chamfers on picked edges, written as `fillet_edges` /
  `chamfer_edges` with an `InBoxFinderRule` around each edge.

Sketch constraints and parameter-driven dimensions come back as solved
coordinates. Any other feature stays in the code as a `# TODO castcraft`
comment with its data, and is listed in `FoundationCode.untranslated`.

Only arcs drawn through the compiler were read back so far; the reader assumes
an arc runs counter-clockwise from its first to its second point. The
`document.json` layout is SolidCraft's internal format (`solidcraft/89` in
0.62.0) and can change between SolidCraft releases.
