# castcraft command line

`castcraft` (also `python -m cadbuildr.castcraft`) makes the Python API's calls
from a shell. Warnings and unsupported operations go to stderr; the result
goes to stdout. A command exits 1 when it wrote or pushed nothing.

## Files

| Command | What it does |
|---|---|
| `castcraft build SOURCE [-o OUT] [--script PATH] [--partial]` | Compile a Foundation `.py` (one that calls `show()`) or DAG `.json` and write a SolidCraft `.sc` with native features. `OUT` defaults to `SOURCE` with a `.sc` suffix. `--script` also writes the command script that was run. Without `--partial`, an unsupported operation means nothing is written. Prints the timeline step count, the body count and the total volume. Needs `solidcraft-cli`. |
| `castcraft tree DESIGN [--json]` | Print a `.sc` design's feature tree: parameters, sketches and their geometry, each feature's inputs. `--json` prints all of it. No engine needed. |
| `castcraft code DESIGN [-o OUT]` | Foundation code from a `.sc` design's feature tree, printed or written to `OUT`. Features without a translation are listed on stderr as `untranslated:` and stay in the code as `# TODO castcraft` comments. No engine needed. |
| `castcraft check SOURCE [--png OUT] [--view VIEW] [--partial] [--json]` | Build SOURCE in the headless engine and print each body's size, volume and round faces: how many of each diameter, along which axis, and where. The open design isn't touched, so use it to count holes or to try something out. `--png` also draws it from `iso`, `front`, `back`, `top`, `bottom`, `left` or `right`. Needs `solidcraft-cli`. |

## The running app

These talk to a running SolidCraft over its control channel (Preferences > AI
turns it on). `--control-dir` points at the app's control folder; the default
is SolidCraft's own (`SOLIDCRAFT_CONTROL_DIR` also moves it).

| Command | What it does |
|---|---|
| `castcraft push SOURCE [--keep] [--partial] [--json]` | Build a Foundation `.py` into the open design. If a step fails, the design goes back to what it was. By default it first deletes every timeline step the previous push made; `--keep` adds on top. `--json` prints `{"ok", "feature_count", "features", "warnings", "detail"}` for an agent. |
| `castcraft check [--json]` | Measure the open design, as `check SOURCE` above. Changes nothing. |
| `castcraft live-tree [--json]` | The open design's timeline: `#id type "name"` per step, or `{"features": [{"id", "type", "label"}]}`. |
| `castcraft screenshot OUT [--window]` | A PNG of the model view, or of the whole window with `--window`. Prints the path written. |

## Engine

`build` (and the Python `build`) look for `solidcraft-cli` in this order:
`SOLIDCRAFT_CLI`, `solidcraft-cli` on `PATH`, then the `solidcraft` command of
SolidCraft's PyPI package (`pip install solidcraft`). castcraft is tested with
`solidcraft-cli` 0.62.0, 0.68.0 and 0.69.1.
