# castcraft

Foundation ⇄ [SolidCraft](https://github.com/tangency-labs/solidcraft), the
open-source parametric CAD app. castcraft compiles a
[CADbuildr Foundation](https://github.com/cadbuildr/foundation) `Part` or
`Assembly` into **native SolidCraft sketches and features** (a `.sc` file, or
the running app), and reads a SolidCraft design's feature tree back, as data
or as Foundation code. The name follows
[castiron](https://github.com/cadbuildr/castiron) (cast + IronStream): cast +
SolidCraft.

- Hub: <https://hub.cadbuildr.com/projects/cadbuildr/castcraft>
- Docs: <https://documentation.cadbuildr.com/plugins/solidcraft>
- PyPI: [`cadbuildr-castcraft`](https://pypi.org/project/cadbuildr-castcraft/) (not published yet: install from the git tag)
- Reference round trip: [cadbuildr/solidcraft-roundtrip-box](https://github.com/cadbuildr/solidcraft-roundtrip-box)

castcraft is tooling, like the `cadbuildr` CLI: a compiler, with no agent and
no app glue beyond SolidCraft's command-line tool and control channel. The
CADbuildr agent in SolidCraft's Assistant panel is the SolidCraft plugin
(`cadbuildr-solidcraft-plugin`), which builds through castcraft.

## Install

```bash
pip install "cadbuildr-castcraft @ git+https://github.com/cadbuildr/castcraft@v0.2.0"
```

Writing a `.sc` file needs SolidCraft's own engine, `solidcraft-cli`. castcraft
looks for it in this order:

1. `SOLIDCRAFT_CLI` (the path to a `solidcraft-cli`);
2. `solidcraft-cli` on `PATH` (an installed SolidCraft puts it there);
3. the `solidcraft` command of SolidCraft's own PyPI package
   (`pip install solidcraft`), which downloads a checksum-verified CLI once.

Compiling, reading a `.sc` and generating Foundation code need no engine.

## Quickstart

```python
from cadbuildr.foundation import Part, Sketch, Rectangle, Extrusion
from cadbuildr.castcraft import build, compile, read, to_foundation

class Plate(Part):
    def __init__(self):
        super().__init__()
        s = Sketch(self.xy())
        self.add_operation(Extrusion(Rectangle.from_center_and_sides(s.origin, 80, 50), 6))

script = compile(Plate())          # SolidCraft command script, no engine needed
print(script.feature_names)        # the timeline steps it will make
build(Plate(), "plate.sc")         # runs solidcraft-cli: a design with a real Extrude

tree = read("plate.sc")            # a .sc is a zip around document.json
print(tree.summary())
code = to_foundation(tree)         # code.source, code.untranslated
```

`compile` and `build` take a `Part`, an `Assembly`, a DAG dict, or the path of
a `.py` (one that calls `show()`) or DAG `.json` file. `build` is strict by
default: it writes nothing when an operation has no SolidCraft translation
(`strict=False` writes the rest; `compile(...).unsupported` lists what was left
out).

## CLI

The same calls from a shell, which is how an agent uses castcraft:

```bash
castcraft build bracket.py -o bracket.sc        # --partial to write what can be built
castcraft tree bracket.sc                       # --json for the full tree
castcraft code bracket.sc -o bracket_from_solidcraft.py
castcraft push bracket.py                       # into the running app
castcraft live-tree                             # the running app's timeline
castcraft screenshot view.png                   # --window for the whole window
```

Every command and flag: [docs/cli.md](docs/cli.md).

## Push to a running app

SolidCraft listens on loopback when its control channel is on (Preferences >
AI) and writes its port and token to a control folder
(`SOLIDCRAFT_CONTROL_DIR` moves it). `App` sends the same commands the UI
does, so the features appear in the History bar as you watch.

```python
from cadbuildr.castcraft import App, compile

with App() as app:
    app.push(compile("examples/enclosure.py"))   # replaces what the last push built
    app.screenshot("enclosure.png")
    print(app.tree())
```

A push is one all-or-nothing `engine.batch`. It records what it made in the
design's properties (`com.cadbuildr.castcraft`), so the next push deletes
exactly those timeline steps, fillets, shells and patterns included;
`push(..., replace=False)` (`castcraft push --keep`) adds on top instead.

## Round trip

[cadbuildr/solidcraft-roundtrip-box](https://github.com/cadbuildr/solidcraft-roundtrip-box)
([Hub](https://hub.cadbuildr.com/projects/cadbuildr/solidcraft-roundtrip-box))
takes a design from SolidCraft's own test corpus (MIT OR Apache-2.0) through
`castcraft code`, the CADbuildr Prototype app and `castcraft build`, and
compares the two in SolidCraft's engine: same volume (22 390.5753 mm³), same
bounding box, same face and edge counts, IoU 1.000000.

```bash
castcraft code source/m0-box-fillet-hole.solidcraft -o part.py
castcraft build part.py -o out/roundtrip.sc
python compare.py
```

The same check runs in this repo's tests
(`tests/test_solidcraft_corpus.py`, fixture in `tests/fixtures/`).

## How it works

`compile` turns the Foundation DAG into a SolidCraft command script, the JSON
that SolidCraft's UI, CLI, MCP server and plugins all share. Per Foundation
operation it draws one sketch holding that operation's profile and builds one
feature on it; each Foundation part is one named body. `build` runs the script
with SolidCraft's own engine (`solidcraft-cli run --save`); `App.push` sends it
to the running app.

Edges and faces are picked by Foundation's finder rules, evaluated in
`selection.py` with replicad's meaning (a direction matches either sign,
`inBox` keeps midpoints in the box). `staged.py` builds up to each pick, asks
the engine for `model.edges` / `model.faces`, and fills the command in with
`{body, index}` refs or face points, in the headless engine and in the running
app alike.

| Module | Role |
|---|---|
| `dag.py` | a Part, Assembly, DAG dict or file → Foundation's DAG |
| `compiler.py` | DAG → SolidCraft command script (`Script`) |
| `selection.py`, `staged.py` | finder rules → edge and face refs |
| `engine.py` | `solidcraft-cli`: run a script, save a `.sc`, measure it |
| `live.py` | the running app over its control channel (`App`) |
| `reader.py`, `codegen.py` | `.sc` → feature tree → Foundation code |

## What's translated

| Foundation | SolidCraft |
|---|---|
| `Extrusion` (start / end, cut) | `solid.extrude` (distance, direction, start offset; new / join / cut) |
| `Lathe` | `solid.revolve` about a construction line of the sketch |
| `Hole`, or a cut `Extrusion` of equal circles starting on the sketch plane | `solid.hole` (diameter, depth) at the circle centres |
| `Rectangle`, `Square`, `Polygon`, `Hexagon` | one closed `sketch.line` |
| `CustomClosedShape` of `Line` and `Arc` | `sketch.line`, `sketch.arc.three_point` |
| `Circle`, `Ellipse` | `sketch.circle.center`, `sketch.ellipse` |
| any sketch plane, parts placed in an `Assembly` | an explicit world plane per sketch |
| `Fillet` (`fillet_edges`; `radius_end` = variable) | `solid.fillet` |
| `Chamfer` (distance, `distance2` or `angle_deg`) | `solid.chamfer` |
| `Shell` (open faces from a `FaceFinder`, none = closed hollow) | `solid.shell` |
| `LinearPattern` (one or two directions) | `solid.pattern.rectangular` |
| `PolarPattern` | `solid.pattern.circular` |

Anything else (lofts, sweeps, splines, sheet metal, `radius_points` fillets,
patterns of patterns other than the two-direction case) is listed in
`Script.unsupported`. Reading back, `to_foundation` covers sketches of lines,
arcs, circles and axis-aligned ellipses, extrudes with a plain distance, full
revolves, holes, and fillets and chamfers on picked edges; anything else stays
in the output as a `# TODO castcraft` comment with its data. Details and known
limits: [docs/translation.md](docs/translation.md).

## Testing

```bash
uv run --extra test pytest
```

The tests that run SolidCraft's engine (file round trips, feature volumes) are
skipped when no `solidcraft-cli` is found. CI downloads `solidcraft-cli`
0.62.0 and 0.68.0 from SolidCraft's releases, checks their SHA-256, caches
them and runs them all against each (`.github/workflows/ci.yml`).

## Status

0.2.0, early access, checked against SolidCraft 0.62.0 (design format
`solidcraft/89`) and 0.68.0 (`solidcraft/96`). SolidCraft releases often and its format number moves: the
command catalog castcraft writes through is the stable side; the
`document.json` layout it reads is not guaranteed.

Releases: a `vX.Y.Z` tag that matches `pyproject.toml` publishes to PyPI by
Trusted Publishing (`.github/workflows/publish-pypi.yml`).

## Licence

MIT (`LICENSE`). No SolidCraft code or assets are bundled; SolidCraft's name
and logo are its authors'. `tests/fixtures/m0-box-fillet-hole.solidcraft` is
from SolidCraft's test corpus, MIT (`tests/fixtures/LICENSE-solidcraft-corpus`).
