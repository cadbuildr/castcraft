# How castcraft works

`compile` turns Foundation's DAG into a SolidCraft command script: the JSON
that SolidCraft's window, command line, MCP server and plugins all share. Each
Foundation operation gets a sketch with its own profile and a feature on it;
each part is one named body. `build` runs the script with `solidcraft-cli`,
`App.push` sends it to the running app.

Some steps can't be written before the body exists: a fillet on "the edges
along z" needs the edges. The compiler leaves these open (a `select` or `open`
key on the command). `staged.py` builds up to each one, asks the engine for
its edges and faces, and fills the step in. The headless engine and the
running app go through the same code.

| Module | Role |
|---|---|
| `dag.py` | a Part, Assembly, DAG dict or file to Foundation's DAG |
| `compiler.py` | DAG to SolidCraft command script (`Script`) |
| `selection.py`, `staged.py` | finder rules to edges and faces; open steps |
| `engine.py` | `solidcraft-cli`: run a script, save a `.sc`, measure it |
| `live.py` | the running app over its control channel (`App`) |
| `reader.py`, `codegen.py` | `.sc` to feature tree to Foundation code |
| `topology.py` | 0.1's selector functions, for scripts that import them |

A push records the names of what it made in the design's properties
(`com.cadbuildr.castcraft`), so that the next push deletes exactly those
timeline steps.

## Tests

```bash
uv run --extra test pytest -n 4
```

Tests that run SolidCraft's engine are skipped when no `solidcraft-cli` is
found. CI runs them all on 0.62.0, 0.68.0 and 0.69.1, downloaded from
SolidCraft's releases and checked against their SHA-256.

`tests/test_doc_examples.py` builds every example of the CADbuildr
documentation and compares its volume and bounding box with CADbuildr's
kernel. An example that differs has to be in `APPROXIMATE`, and then has to
give a warning; one where the kernel is wrong is in `REFERENCE_OFF` with the
reason. `tests/test_rebuild.py` pushes designs twice and checks that nothing
is left over.

SolidCraft's command catalog, which castcraft writes through, is stable from
release to release. The `document.json` inside a `.sc`, which `read` opens, is
its internal format and can change.

## Releases

A `vX.Y.Z` tag that matches the version in `pyproject.toml` publishes to PyPI
(`.github/workflows/publish-pypi.yml`, Trusted Publishing).
