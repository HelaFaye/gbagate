# CRADL in gbagate

CRADL (Conformal Relief and Direct Contact Layout: a 3D-printed case generated from a KiCad
board, touching it directly and relieved round its parts, its walls sized from its resin) lives in
its own repository, [HelaFaye/CRADL](https://github.com/HelaFaye/CRADL), with its method, tools,
tests and resin catalog. gbagate pins it as a git submodule at `tools/cradl`:

    git submodule update --init tools/cradl         # after cloning gbagate
    tools/cradl/cradl.sh hw/.../board.kicad_pcb hw/carrier-touch/cradl.json OUTDIR
    python tools/cradl/cradl_strength.py hw/carrier-touch/cradl.json OUTDIR [--all] [--apply]

Pinned: CRADL `d771679` (24 December 2026): the tools moved from gbagate at `e71ea66` (`b2afede`),
progress on stderr (`6a64ae1`), boards as stops and rounded window corners (`7204346`), contact
pads (`456f7ff`, unused here), Siraya resins' shrinkage (`d771679`).
To move the pin: `git -C tools/cradl fetch && git -C tools/cradl checkout <commit>`, review CRADL's
changes, rebuild the touch carrier's case, commit the new pin with what changed.

`hw/carrier-touch/cradl.json` holds the touch carrier's numbers; its resin comes from CRADL's
catalog (`materials/resins.json`, found beside the tools). Rendering a case on the board:
`hw/carrier-touch/render_case.py`.

## The touch carrier

The first CRADL board: `doc/CARRIER.md` (its markers, its `cradl.json`, the
antenna simulations that sized its pocket).
