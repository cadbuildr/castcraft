# What castcraft translates

## Foundation to SolidCraft

| Foundation | SolidCraft |
|---|---|
| `Rectangle`, `Square`, `Polygon`, `Hexagon`, `Circle`, `Ellipse`, `CustomClosedShape` and `CustomOpenShape` of lines, arcs, elliptic arcs, Béziers and splines, `Offset2D`, `Trace`, `ProjectedEdges` | sketch curves |
| `Text`, `TextOnPath`, `SVGShape` | `sketch.text`, `sketch.insert_svg` |
| `Line3D`, `Spline3D`, `Helix3D`, `CompositeCurve`, `ProjectedCurve`, `IntersectionCurve`, `IsoparametricCurve` | 3D sketches, `solid.coil` |
| `Extrusion` (start and end, symmetric, taper, cut), `Lathe`, `Sphere`, `Wedge` | `solid.extrude`, `solid.revolve`, `solid.sphere` |
| `Hole`, or a cut `Extrusion` of equal circles | `solid.hole` |
| `Loft`, `Sweep`, `MultiSectionSweep` | `solid.loft`, `solid.sweep`, `solid.pipe` |
| `Fillet` (constant, `radius_end`, `radius_points`), `FullRound`, `Chamfer`, `VertexChamfer`, `Shell` | `solid.fillet`, `solid.chamfer`, `solid.vertex_chamfer`, `solid.shell` |
| `LinearPattern`, `PolarPattern`, `CurvePattern`, `Mirror` | `solid.pattern.*`, `solid.mirror` |
| `BooleanOperation`, `MoveBody`, `DeleteBodies`, `KeepBodies`, `Scale`, `BoundingBox`, `Split`, `Section` | `solid.combine`, `solid.move`, `solid.remove`, `solid.scale`, `solid.split_body` |
| `Draft`, `PartingLineDraft`, `OffsetFace`, `MoveFace`, `DeleteFace`, `Emboss`, `Wrap`, `Rip`, `Project` | `solid.draft`, `solid.offset_face`, `solid.transform_face`, `solid.emboss` |
| `PlanarSurface`, `ExtrudedSurface`, `RevolvedSurface`, `RuledSurface`, `SurfaceLoft`, `BoundarySurface`, `FillSurface`, `OffsetSurface`, `ExtendSurface`, `Stitch`, `Thicken`, `Enclose` | `surface.*` |
| `SheetMetalBaseFlange`, `SheetMetalEdgeFlange`, `SheetMetalContourFlange`, `SheetMetalTab`, `SheetMetalCut`, `SheetMetalHem`, `SheetMetalJog`, `SheetMetalSketchedBend`, `SheetMetalFromSolid`, `Unfold`, `SheetMetalFold` | `sheet.*` |
| `ImportStep` | `file.insert_step` |
| an `Assembly`, nested or not | one named body per part, in place |

`EdgeFinder` and `FaceFinder` rules pick the same edges and faces as in
Foundation: a direction matches either sign, `inBox` keeps the edges whose
midpoint is in the box.

An operation with no translation is listed in `Script.unsupported`, and
`build` and `push` then refuse to run unless told to build the rest
(`strict=False`, `--partial`).

## Built differently

These build, with a warning (`Script.warnings`, or on stderr), because
SolidCraft's nearest feature isn't quite the same:

- **Sheet metal.** Closed corners, corner reliefs and breaks, beads, dimples
  and extruded holes are left out; the sheet is plain there. A miter flange is
  built as plain 90° flanges, a lofted bend as a closed shell with no flat
  pattern, a teardrop or rolled hem as a flat open one, and a form tool is
  joined to the sheet as a solid. Jogs and sketched bends keep the sheet's
  developed length, so their legs end elsewhere.
- **Lofts and sweeps.** Guide curves bend a loft in SolidCraft's own way, or
  are left out when they don't touch every section. A multi-section sweep
  goes straight from section to section. A triangular profile swept along a
  helix is a coil.
- **Curves and text.** A spline through a few points can stray a little
  between them. Text is in SolidCraft's font.
- **Fillets and draft.** A full round is a small fillet on the face's edges. A
  parting-line draft drafts one side.
- **Patterns.** Copies of a feature that adds material are bodies of their
  own.
- **Surfaces.** A surface SolidCraft can't thicken stays a surface. A filled
  surface meets its neighbours at an edge, not tangentially.

An option castcraft doesn't translate gives a warning that names it.

## SolidCraft to Foundation

`read` opens a `.sc` and returns a `FeatureTree`: parameters, sketches with
their geometry, and each feature's inputs. `to_foundation` writes code for:

- sketches of lines, arcs, circles and axis-aligned ellipses;
- extrudes with a plain distance, full revolves about a sketch line, holes;
- fillets and chamfers, each edge found with an `InBoxFinderRule`.

Constraints and parameters come back as the coordinates they solve to. Any
other feature is a `# TODO castcraft` comment with its data, and is listed in
`FoundationCode.untranslated`.
