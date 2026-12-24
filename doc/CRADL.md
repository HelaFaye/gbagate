# CRADL: Conformal Relief and Direct Contact Layout

The name (the user's, 24 December 2026) for how the touch carrier and its case
are made together: the case touches the board directly, its solder mask against
the resin, and is relieved conformally round everything that stands off the
board, so the board needs no standoffs on that side and the case holds it flat.
The board is laid out for it, and the case is generated from the board.

Searched before naming it (24 December 2026): KiCad-to-enclosure tools exist,
but none found does this. [TurboCase](https://codeberg.org/MartijnBraam/TurboCase)
([Hackaday](https://hackaday.com/2024/06/03/turbocase-generates-a-pcb-shell-for-you))
stands a board on posts and cuts openings for connectors flagged with a height;
[OpenSCAD parametric generators](https://makerworld.com/en/models/3109619) work
from measured board sizes; a [FreeCAD workflow](https://hackaday.com/2020/07/07/designing-3d-printed-enclosures-for-kicad-pcbs)
builds an enclosure by hand round KiCad's STEP. RevK's PCBCase (now on Codeberg,
which refused this session's address) generates cases from KiCad boards and may
be the nearest; it was not read.

What makes a board CRADL:

- **One side is flat for the case.** Everything that stands off that side
  (here: the Supermini, soldered flat on the back, and the through-hole joints)
  gets a recess the shape of its model, a clearance round it (0.25 mm until the
  resin's shrinkage is known).
- **What radiates gets air, not resin.** The antenna gets a pocket in the case,
  sized by simulation (cases `back`, `back_pocket*`).
- **The board is laid out with the case in mind**: tented vias and tracks may
  run where the case presses (solder mask on resin), lands for a flat module's
  castellations run past its edge where an iron can reach, connectors face
  openings in the walls.

## The tools

For any KiCad board (`tools/cradl/`):

    tools/cradl/cradl.sh BOARD.kicad_pcb CRADL.json OUTDIR

1. `kicad-cli pcb export step --subst-models` exports the populated board: every
   part where KiCad puts it, the 3D models KiCad already has.
2. `cradl_board.py` (KiCad's Python) reads what the export does not say: the
   outline and thickness, the mounting holes, and the CRADL markers drawn on the
   board (below), into `OUTDIR/board.json`.
3. `cradl_case.py` (FreeCAD's `freecadcmd`: OpenCASCADE) makes the printed
   parts, `OUTDIR/back.step`, `OUTDIR/middle1.step`... and `OUTDIR/front.step`,
   in KiCad's 3D model frame (x = the
   board's X, y = minus its Y, z = 0 at its front), and `OUTDIR/report.json`.

To see it: `hw/carrier-touch/render_case.py` puts the two halves on the board,
see-through, in place or pulled apart, for `kicad-cli pcb render`.

### The rules

- CRADL balances mechanical stability against a thin profile; it is not about
  more material. Each printed part is a skin: a plate a `back_wall` thick under
  the board where its back presses (the direct contact), each part's relief
  grown by a `wall` all round (so a bump follows a module instead of the whole
  back being as thick as its tallest part), the walls round the outline,
  bosses round the inserts and screws, a wall round each pocket; less the
  reliefs. `"skin": false` gives a solid block less the reliefs instead.
- The parts' extent: a box round the board's outline (edge clearance, walls)
  from below its lowest part to above its tallest, cut into printed parts at
  the parting planes
  (`splits`, mm above the board's front). One plane gives a back and a front;
  two pieces keep the profile and the part count down, and are the default.
  With a module stacked on the board (a screen on sockets), the space between
  the two boards stays open in two pieces, since both boards pass through it as
  the parts go together; a plane at the board's front and one under the module
  would make a third part, a frame round everything between the boards.
- Each relief opens towards the plane its part arrives from: in the bottom part
  upwards (the board is lowered in), in the top part downwards (it is lowered
  on), and in a part between two planes upwards for what touches the upper
  plane (it hangs from the module above) and downwards for the rest (it stands
  on the board below).
- Every part is relieved by its own shape: its solid grown by `clear`
  (OpenCASCADE's offset), and the volume it sweeps to the parting plane (a prism
  from each face that looks that way, run to the plane), so each half lifts
  straight off. Where the offset fails (KiCad's library models with rounded
  edges, often), that part takes its bounding box, grown and carried the same
  way; the report counts them. `"recess": "box"` gives every part its box
  (seconds, not minutes). The board is grown by `edge_clear` round its edge and
  not at all on its back: that face presses on the case.
- A part whose dimensions are not sure gets extra room along the axes in
  doubt: a footprint's `CRADL_TOLERANCE` field (`x 0.3 y 0.5 z 0.4`, any of the
  axes, or one number for all three), or `"tolerance": {"U1": "z 0.4"}` in the
  config. The grown part is copied, moved that far both ways along each axis
  (in steps where a feature is thinner than that), before the sweep; a box
  grows by it.
- Mounting holes: the screw's clearance and counterbore in the front half, a
  heat-set insert's hole in the back half under the board.

### The markers on the board

- A rule area named `CRADL pocket ...`: air in the case on that side (back if
  on B.Cu, front if on F.Cu), from the board to the outer wall less its
  thickness: over an antenna. Size it by simulation (`hw/sim/antenna_placement.py`).
- A rule area named `CRADL window ...`: a hole through that side's cover (a
  display's active area).
- A footprint field `CRADL_OPENING` = `top|bottom|left|right [WxH] [:part]`: a
  hole through that wall, from the face of what the footprint's model has at
  that edge (a connector's mouth) outwards, W x H mm if given, else the part
  grown by `plug_margin`; with `shape` (`shape+0.5` for a margin), the part's own
  outline where it meets the wall (sliced just inside the edge, the outer wire
  of the biggest piece: a sheet-metal shell's outline) grown by the margin
  (`shape_margin`, 0.5), so the cutout is moulded to the connector;
  `:part` picks the model files whose names contain it (a module whose model
  has several files). If nothing of the model reaches the edge (a cable leaving
  a connector inside), the opening runs from the whole model to the wall.

The rule areas restrict nothing (no keep-out, no routing effect); the fields
are hidden.

### The numbers (`CRADL.json`)

`splits` (parting planes above the board's front, a list; `split` for one),
`skin` (true), `clear` (0.25), `edge_clear`
(0.3), `wall` (1.6), `back_wall` (1.0), `top_wall` (1.2), `plug_margin` (1.8),
`shape_margin` (0.5),
`screw` ([3.4, 6.2, 2.2]: clearance, counterbore diameter and depth), `insert`
([4.0, 4.6]: hole, depth), `tolerance` (by reference, as above), `recess`
(`shape` or `box`). Any left out take these defaults.

### Running it

KiCad 10 (`kicad-cli`, its Python) and FreeCAD (26.3 here). In a sandbox that
keeps `~/.config` read-only, point `KICAD_CONFIG_HOME`, `KICAD_CACHE_HOME`,
`FREECAD_USER_HOME` and `XDG_DATA_HOME`/`XDG_CONFIG_HOME`/`XDG_CACHE_HOME` at
writable folders. On the touch carrier (250 solids, 178 of them with extra
tolerance) the case takes about 5 minutes with shaped recesses, alongside a
Linux build on the same laptop, and 9 seconds with boxes. The cuts go in
batches of 150: one cut of thousands of tools ran out of memory.

### Things KiCad's export does that the tools allow for

- A model of several files is nested one level deeper, and a nested part's own
  shape is relative to its parent: parts are placed by their global placement.
- The board's body is a plain shape named `<board>_PCB`, thinner than the board
  (no copper or mask), not a part; a module of the same outline (the touch
  carrier's screen) is a part and one of the footprints' models.
- FreeCAD writes STEP without colour: renders show the case grey.

### Not yet

- Tolerance corners: between two axes the moved copies leave the corner a
  little short of a full box sum.
- The case is a plain box: no rounded corners, no draft angles, no snap fits.
- Openings are rectangular, sized by hand where a plug's overmold matters.
- The skin is the union of boxes round each part (grown by a wall), so its
  outside steps rather than following curves.
- Its wall thickness and ribs come from the material (Wall thickness from the material, below);
  heat, bosses, snap fits and fillets do not yet.

## Wall thickness from the material

`tools/cradl/cradl_strength.py` answers how thick a case's walls must be: for its resin (from
`hw/materials/resins.json`) and the loads it meets, the thinnest wall that carries each, and where
there is no room for that, a rib in its place.

- **Loads** are listed in the case's config (`loads`): a force (N) pushing on a patch of a piece's
  outer face, at a point on the board, a footprint, a pocket's centre or the middle of a side; each
  governs one wall parameter (`back_wall`, `top_wall`, `wall`). The touch carrier's: a thumb (20 N)
  on the back over the antenna's air pocket and over the Supermini, a finger (20 N) on the front's
  frame either side of the screen, a grip (30 N) squeezing the front's long side.
- **Solved** by finite elements (gmsh's mesh of each piece's STEP, quadratic tetrahedra in
  scikit-fem), the piece held at its screw and insert holes and resting, free to slide, on the board
  and the other piece.
- **Allowable**: the sheet's yield stress (else its tensile strength; the lower end of a range, the
  most-cured column) over a safety factor (3). **Deflection limit**: the clearance the skin keeps
  (past it, the wall touches what it clears).
- **Thickness**: a thin wall bends, so its stress goes as 1/t^2 and its deflection as 1/t^3: from one
  solve at the thickness the case has, each load's wall is t0 x max(sqrt(stress / allowable),
  cbrt(deflection / limit)), at least `min_wall` (0.8). Checked on a cantilever: twice the
  thickness, 4.08x less stress and 7.94x less deflection.
- **Ribs, when space is short**: each wall has a budget (`wall_max`; on the back and front every
  0.1 mm is 0.1 mm on the case's thickness). Past it the wall stays at its budget and takes a rib,
  sized by beam theory so a strip of wall (the load's patch wide) with one rib is as stiff and as
  strong as the thicker wall: as short as it can be, widened where height alone leaves its tip
  over-stressed. Checked on the cantilever: a 1 mm plate with the 3.8 x 1.2 mm rib it sizes for a
  2 mm wall carries 5.29 MPa at the root against the 2 mm plate's 5.16, and bends a third as much.
  Ribs run across a panel through the load's point (along the board's shorter side unless a load
  says), or stand in from a side wall; `cradl_case.py` builds them into the skin before the reliefs
  are cut, so a rib steps round every part with its clearance, and never takes the case past its
  own extent.
- **One solve serves every resin**: stress does not depend on the modulus and deflection goes as 1/E,
  so `--all` gives each resin in the catalog its walls.
- **The loop**: `cradl_strength.py CONFIG OUT --apply` writes the walls (rounded up to 0.1 mm) and
  ribs into the config; `cradl.sh` builds the case again; `cradl_strength.py` again confirms it.
  Repeat until nothing changes: the 1/t scaling is a plate's, and corners, bosses and ribs make it
  approximate.

Needs gmsh, scikit-fem, meshio, scipy, numpy and pyamg (pyamg with the rigid-body modes as its
near-nullspace; without them it diverges). Not modelled yet: heat (HDT keep-outs), screw bosses'
hoop stress and inserts suited to a thermoset, snap fits, fillets in internal corners, drops.

## Next: the material's strength (planned)

A future CRADL should know what its material can carry, so it knows how thin
a skin can be before it fails, where it needs a rib (a cross beam), and where
it must keep away. The first material is recorded:
`hw/materials/siraya-blu-clear-v2.json`, from Siraya Tech's own data sheet
(tensile 51 MPa at yield, modulus 1800 MPa, elongation 32 %, flexural modulus
1750 MPa, HDT 70 C at 0.455 MPa, notched Izod 45 J/m, Shore D80; units
inferred from the test methods, the sheet prints none).

What it would do:

- **Allowable stress, not yield.** Printed resin is weaker than its coupons:
  layers, orientation, voids, post-cure, UV and creep. Use the yield stress
  over a safety factor (about 3 for a resin part carrying load), and the
  modulus for stiffness.
- **Loads the case meets.** A plug pushed in and pulled out (USB-C: up to about
  20 N; the GBA link plug: to be measured), a finger on the screen (about
  10 N), screws clamping, a drop. The board's connectors take most of a plug's
  force through the board, which the case holds flat.
- **Thin where it can be.** Each skin panel between supports (the board it
  presses on, walls, bosses) is a plate: from its span, the load and the
  material, the thickness for an allowed stress and deflection. Where the
  minimum printable wall (about 0.8 mm) or the wall asked for is not enough,
  a rib across the span instead of a thicker panel.
- **Bosses and inserts.** Heat-set inserts are made for thermoplastics: a
  thermoset resin does not flow round them and can crack. For resin: glued-in
  or press-fit inserts, or screws into the resin with a boss sized from the
  hoop stress, the wall round the hole set by it.
- **Snap fits** sized from the elongation (32 % at break; design strain a
  fraction of it), if the halves are to clip instead of screw.
- **Keep-outs.** Areas the case must not touch or press (an antenna, a part that
  flexes, a button), and a temperature keep-out: HDT 70 C, so nothing hot
  against the resin (the regulator, the module under load).
- **Fillets** in internal corners, where a skin's stepped boxes now concentrate
  stress.
- **Checked, not assumed.** FreeCAD's FEM workbench (CalculiX) is on the laptop
  with FreeCAD: the case under those loads, with the material's numbers, before
  a print.

The resin catalog, `hw/materials/resins.json`, holds the popular community resins
and those bundled with printers, each from its maker's own data sheet with the
date read: Siraya Tech, Resione, Formlabs, Anycubic, Sunlu and Phrozen (21
resins, three of them in part). Resins whose makers publish no figures (Elegoo
but its Plant-Based, Creality, Uniformation, Phrozen Onyx Impact Plus) are left
out until their figures can be had without asking the maker.
No maker publishes the RF properties (permittivity, loss tangent near 2.4 GHz)
that decide how far a resin detunes an antenna: the catalog keeps a bracket for
cured acrylates (3.0-3.6, 0.03) until a resin is measured.

Still missing from the material's sheet: flexural strength, the post-cure its
figures assume, shrinkage, creep, layer anisotropy, UV ageing. A coupon print
(tensile bars in two orientations, a bending bar) would fill the ones that
matter here.

## The touch carrier

The first CRADL board: `doc/CARRIER.md` (its markers, its `cradl.json`, the
antenna simulations that sized its pocket).
