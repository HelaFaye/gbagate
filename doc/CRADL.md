# CRADL in gbagate

CRADL (Conformal Relief and Direct Contact Layout: a 3D-printed case generated from a KiCad
board, touching it directly and relieved round its parts, its walls sized from its resin) lives in
its own repository, [HelaFaye/CRADL](https://github.com/HelaFaye/CRADL), with its method, tools,
tests and resin catalog. gbagate pins it as a git submodule at `tools/cradl`:

    git submodule update --init tools/cradl         # after cloning gbagate
    tools/cradl/cradl tools                         # the kicad-cli, FreeCAD and FEM Python it finds
    tools/cradl/cradl build hw/.../board.kicad_pcb hw/carrier-touch/cradl.json OUTDIR
    tools/cradl/cradl strength hw/carrier-touch/cradl.json OUTDIR [--all] [--fine 0.6]
    tools/cradl/cradl render hw/.../board.kicad_pcb OUTDIR case.png --view front|back|exploded
    tools/cradl/cradl export OUTDIR hw/carrier-touch/cradl.json PRINTDIR   # the files to print

Pinned: CRADL's main as of 30 December 2026 (see `git -C tools/cradl log`): the snap-together
case (pins, lip joints, snaps inside), button flaps, the strength check with contact, finer meshes
and pins as supports, the calibration print, the `cradl` command with a board reader that needs no
KiCad Python, and the KiCad plugin (task first: suggestions, the selected part, the plan on the
board, case, loads, strength verdicts, printing; packaged for the Plugin and Content Manager; CI
against KiCad 9 and 10).

CRADL is tooling for more than gbagate: its working checkout sits beside gbagate, at the root of
the same volume (`../CRADL` from here), and CRADL is changed there; KiCad's CRADL plugin is linked
from that checkout's `kicad-plugin/` (or installed as a Plugin and Content Manager package). gbagate
keeps its own pinned copy in `tools/cradl`, so its case is built with a known CRADL whatever the
working checkout holds; another project pins CRADL the same way.

To move the pin: `git -C tools/cradl fetch && git -C tools/cradl checkout <commit>`, review CRADL's
changes, rebuild the touch carrier's case, commit the new pin with what changed.

Before printing the case, print the calibration (resin shrinks 1.5-2 % per axis, more than the
case's 0.1 mm fit):

    CRADL_BOARD=OUTDIR/board.json CRADL_CONFIG=hw/carrier-touch/cradl.json CRADL_OUT=CALDIR \
        freecadcmd tools/cradl/cradl_calibrate.py          # CALDIR/calibration.step, .stl, .json
    python3 tools/cradl/cradl_calibrate.py measure CALDIR/calibration.json --apply hw/carrier-touch/cradl.json

For the touch carrier (24 December 2026): 102.3 x 70.3 x 18 mm, 5.5 cm3 of resin, 20 features to
measure; print it unscaled, oriented and cured as the case will be. With `print_scale` applied,
`cradl.sh` also writes `back_print.step` and `front_print.step`, the ones to print.

`hw/carrier-touch/cradl.json` holds the touch carrier's numbers; its resin comes from CRADL's
catalog (`materials/resins.json`, found beside the tools). Rendering a case on the board: `cradl render` (gbagate's `hw/carrier-touch/render_case.py`, which
needs KiCad's Python, does the same).

## The touch carrier

The first CRADL board: `doc/CARRIER.md` (its markers, its `cradl.json`, the
antenna simulations that sized its pocket).
