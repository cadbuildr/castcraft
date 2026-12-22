# Changelog

## 0.3.0

Brings the two earlier lines together: the operations of 0.1 with the rebuild
behaviour and edge selection of 0.2.

**If you use 0.1.x, upgrade.** Many shapes it accepted came out with the wrong
size or position and no warning: 56 of the 127 examples in the CADbuildr
documentation. Volume and bounding box of each are now tested against
CADbuildr's kernel, on SolidCraft 0.62.0, 0.68.0 and 0.69.1.

### Added

- Lofts, sweeps, splines, 3D curves, surfaces, sheet metal, text, SVG, STEP
  import, booleans, drafts, direct edits and the rest of 0.1's operations, for
  users of 0.2.
- `radius_points` fillets.
- A warning for everything SolidCraft builds differently, and for each option
  that isn't translated.
- `castcraft check` (`check` and `measure` in Python): the size, volume, and
  every hole's diameter and position, of a file built away from the open
  design, or of the open design.
- `castcraft push --json` lists `warnings`.
- `App.bodies()`; `build` and `App.push` take `strict`.

### Fixed

- Pushing an edited part deletes everything the last push built, for every
  operation (0.1 left fillets, shells and patterns behind).
- A push that fails puts the design back as it was, also when it is built in
  several steps. Command line errors are one line, not a traceback.
- Tapered and symmetric extrudes, revolves, mirrors, thickened surfaces,
  drafts, text and SVG size, sweep profiles, flanges and hems, against
  CADbuildr's kernel.

### Changed

- A step whose rule picks no edge or face stops a strict build with
  `SelectionEmpty`. With `strict=False` the step is left out with a warning.
- `compile` marks a step that needs the built body with `select` or `open`
  (0.1 had its own markers). `engine.run_script`, `build` and `App.push`
  finish them; `solidcraft-cli run` can't. Check `Script.needs_topology`.
- `Script.to_json()` no longer raises for such a script (0.2 did).
- `engine.build` runs one engine process instead of one per step;
  `staged.resolve` takes the engine and returns a `Resolved`.
- `topology.select_edges` and `select_faces` still work, and now go through
  `selection`. The rest of 0.1's `topology` module is gone.

## 0.2.0

Never on PyPI. Its own repository, edge and face selection by rule, holes,
fillets, chamfers, shells and patterns as native features, rebuild in place.

## 0.1.1, 0.1.0

First versions on PyPI.
