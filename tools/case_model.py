#!/usr/bin/env python3
"""case_model.py -- a CRADL case (Conformal Relief and Direct Contact Layout: doc/CARRIER.md) for the
touch carrier, made around the board as routed: a back
shell whose back presses flat against the carrier with recesses for everything that stands off
it, and a front bezel over the screen. With CadQuery (the same venv as tools/hw_models.py).

    python3 tools/case_model.py [OUTDIR]       (default hw/case)

writes case_back_shell.step and case_front_bezel.step (one colour each, byte-identical on a
rerun, as tools/hw_models.py writes its models), in KiCad's 3D model frame: x = the board's X, y =
minus its Y (both mm, from the board's top-left corner seen from the front), z out of the front
with 0 at the carrier's front face. A footprint at the board's origin can carry them for a render
(hw/carrier-touch/render_case.py).

Every number comes from the parameters below or from the sources they name, so the method moves
to another board by changing them: the board's outline and stack, the module's model and where it
sits, the through-hole joints on the back (read from the routed board), the openings, and the
antenna pocket (from the simulations: doc/CARRIER.md, "Antenna placement").

Not for printing yet: the board rests on NOMINAL dimensions (the Supermini's are the user's working
figures), and the resin's shrinkage is unknown, hence 0.25 mm clearances.
"""
import os
import sys

import cadquery as cq

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hw_models as H  # noqa: E402

# ---- the board and what is on it (hw/carrier-touch/draft_layout.py, the routed board) ----------
BOARD = (86.0, 50.0, 1.6)            # the carrier: X, Y, thickness (the MSP2807's outline)
SCREEN_Z = 11.0                      # the screen's PCB above the carrier's front (8.5 socket + 2.5 spacer)
SCREEN_PCB = 1.6
LCD = (10.4, 79.6, 4.0)              # the LCD over the screen's PCB: X span, height (tools/hw_models.py PANEL)
ACTIVE = (19.1, 76.7, 3.4, 46.6)     # its active area: X and Y spans
SCREEN_PINS = [(2.0, 8.49 + 2.54 * k) for k in range(14)] + [(83.0, 21.19 + 2.54 * k) for k in range(4)]
HOLES = ((6.92, 3.0), (83.0, 3.0), (6.92, 47.0), (83.0, 47.0))   # M3, through both boards
# The Supermini on the back: its model (tools/hw_models.py, soldered flat), turned over about the
# board's X axis, its 5V hole at (12.0, 1.89) (draft_layout.py: the module's centre X 19.62, its
# rows 15.24 mm apart, the 5V row on the left seen from the front)
SM_ORIGIN = (12.0, 1.89)
SM_BOX = (10.62, 28.62, 0.3, 23.8)   # its PCB on the board: X and Y spans
SM_LANDS_OUT = 1.3 + 0.3             # its castellation lands run this far past its edges (+ a fillet)
# Through-hole joints on the back (the routed board's pads, but U1's): X, Y, pad size
THT = [(45.0, 42.8, 1.5), (45.0, 44.8, 1.5), (43.0, 42.8, 1.5), (43.0, 44.8, 1.5), (41.0, 42.8, 1.5),
       (41.0, 44.8, 1.5), (48.0, 44.8, 2.8), (38.0, 44.8, 2.8)]                    # J1, the link socket
THT += [(78.0, 8.0 + 2.54 * k, 1.7) for k in range(6)]                            # J4
THT += [(83.0, 21.19 + 2.54 * k, 1.7) for k in range(4)]                          # J7
THT += [(2.0, 8.49 + 2.54 * k, 1.7) for k in range(14)]                           # J6
THT += [(74.0, 44.0 - 2.0 * k, 1.75) for k in range(6)]                           # J5
# The link socket on the front (GB-Link's model, touched up): its body's X span and height; its
# mouth on the bottom edge
LINK = (37.8, 48.2, 7.9)
USB = (19.62, 9.0, 3.26)             # the module's USB-C: centre X, width, height (under the module)

# ---- the case ----------------------------------------------------------------------------------
CLEAR = 0.25                         # round every part in a recess (Blu Clear V2's shrinkage unknown)
EDGE_CLEAR = 0.3                     # between the boards' edges and the walls
WALL = 1.6
BACK_WALL = 1.0                      # resin under the deepest part (the USB-C)
LEAD = 2.5                           # a through-hole joint's height on the back (lead + solder)
# The antenna's air pocket (cases back_pocket*, hw/sim/antenna_placement.py), on the board: X and Y
# spans, and its depth past the module's top: case back_pocket, which brings the antenna back to
# -80..-91 MHz at about 95% (hw/sim/results/2026-12-24-back.json; a wider pocket gains 18 MHz)
POCKET = (9.42, 29.82, 16.8, 26.8)
POCKET_DEPTH = 3.4
# Openings: the USB-C's plug (its overmold), the SD card under the screen, the GBA link plug, the
# Battle Chip board's cable from J5 (a 6-pin PH cable)
USB_PLUG = (12.5, 7.0)
SD = (32.0, 61.0, 2.8)               # X span, height under the screen's PCB
LINK_PLUG = (15.0, 9.0)
J5_CABLE = (32.0, 46.0, 6.0)         # Y span, height over the carrier on the right wall
BEZEL_TOP = 1.2                      # over the LCD
SCREW = (3.4, 6.2, 2.2)              # M3: clearance, head counterbore diameter and depth
INSERT = (4.0, 4.6)                  # M3 heat-set insert: hole diameter, depth

BW, BH, BT = BOARD
Z_BACK = -BT                                         # the carrier's back
Z_SM_TOP = Z_BACK - 1.0                              # the module's top (its PCB is 1 mm)
Z_FLOOR = Z_SM_TOP - USB[2] - BACK_WALL              # the shell's outer back
Z_SCREEN = SCREEN_Z                                  # the screen's PCB, underside
Z_SCREEN_TOP = SCREEN_Z + SCREEN_PCB
Z_TOP = Z_SCREEN_TOP + LCD[2] + BEZEL_TOP            # the bezel's front


def B(x, y):
    """Board X, Y -> the model frame's x, y."""
    return x, -y


def box(x0, x1, y0, y1, z0, z1):
    """A box from board X/Y spans and z."""
    return cq.Workplane('XY').box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, -y1, z0))


def cyl(x, y, z0, z1, d):
    return cq.Workplane('XY').circle(d / 2).extrude(z1 - z0).translate((x, -y, z0))


def module_parts():
    """The Supermini's solids on the board's back, one by one (board frame: turned over about X)."""
    parts = H.supermini(spacer=0.0)
    out = []
    for name, (w, _) in parts.items():
        if name == 'gold':                         # pads and castellation plating: inside the PCB's box
            continue
        for s in w.val().Solids():
            s = s.rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), 180).translate(
                cq.Vector(SM_ORIGIN[0], -SM_ORIGIN[1], Z_BACK))
            out.append(s)
    return out


def grown(solid, d):
    """A solid's bounding box grown by d: the recess for it (the module's parts are boxes, and its
    turned chip and round USB-C are fine in theirs)."""
    bb = solid.BoundingBox()
    return cq.Workplane('XY').box(bb.xlen + 2 * d, bb.ylen + 2 * d, bb.zlen + 2 * d).translate(bb.center.toTuple())


def back_shell():
    x0, x1 = -EDGE_CLEAR - WALL, BW + EDGE_CLEAR + WALL
    y0, y1 = -EDGE_CLEAR - WALL, BH + EDGE_CLEAR + WALL
    shell = box(x0, x1, y0, y1, Z_FLOOR, Z_SCREEN_TOP)
    shell = shell.cut(box(-EDGE_CLEAR, BW + EDGE_CLEAR, -EDGE_CLEAR, BH + EDGE_CLEAR, Z_BACK, Z_SCREEN_TOP + 1))
    # the module: its PCB and lands, then each of its parts, CLEAR round
    sx0, sx1, sy0, sy1 = SM_BOX
    shell = shell.cut(box(sx0 - SM_LANDS_OUT, sx1 + SM_LANDS_OUT, sy0 + 0.6, sy1 - 0.6, Z_BACK - 0.6, Z_BACK + 0.1))
    shell = shell.cut(box(sx0 - CLEAR, sx1 + CLEAR, sy0 - CLEAR - 2.0, sy1 + CLEAR, Z_SM_TOP - CLEAR, Z_BACK + 0.1))
    for s in module_parts():
        shell = shell.cut(grown(s, CLEAR))
    # the antenna's air pocket
    px0, px1, py0, py1 = POCKET
    shell = shell.cut(box(px0, px1, py0, py1, Z_SM_TOP - POCKET_DEPTH, Z_BACK + 0.1))
    # the through-hole joints
    for x, y, d in THT:
        shell = shell.cut(cyl(x, y, Z_BACK - LEAD, Z_BACK + 0.1, d + 1.0))
    # the screws' heat-set inserts
    for x, y in HOLES:
        shell = shell.cut(cyl(x, y, Z_BACK - INSERT[1], Z_BACK + 0.1, INSERT[0]))
    # openings: the USB-C's plug at the top, under the board
    ux, uw = USB[0], USB_PLUG[0]
    uz = Z_SM_TOP - USB[2] / 2
    shell = shell.cut(box(ux - uw / 2, ux + uw / 2, y0 - 1, 1.0, uz - USB_PLUG[1] / 2, uz + USB_PLUG[1] / 2))
    # the SD card at the top, under the screen's PCB
    shell = shell.cut(box(SD[0], SD[1], y0 - 1, 1.0, Z_SCREEN - SD[2], Z_SCREEN))
    # the GBA link plug at the bottom, on the socket's mouth
    lx = (LINK[0] + LINK[1]) / 2
    lz = LINK[2] / 2
    shell = shell.cut(box(lx - LINK_PLUG[0] / 2, lx + LINK_PLUG[0] / 2, BH - 1.0, y1 + 1,
                          max(0.0, lz - LINK_PLUG[1] / 2) - 0.6, lz + LINK_PLUG[1] / 2))
    # the Battle Chip board's cable, out of the right wall by J5
    shell = shell.cut(box(BW - 1.0, x1 + 1, J5_CABLE[0], J5_CABLE[1], 0.0, J5_CABLE[2]))
    return shell


def front_bezel():
    x0, x1 = -EDGE_CLEAR - WALL, BW + EDGE_CLEAR + WALL
    y0, y1 = -EDGE_CLEAR - WALL, BH + EDGE_CLEAR + WALL
    bezel = box(x0, x1, y0, y1, Z_SCREEN_TOP, Z_TOP)
    lx0, lx1, lh = LCD
    bezel = bezel.cut(box(lx0 - CLEAR, lx1 + CLEAR, -EDGE_CLEAR, BH + EDGE_CLEAR, Z_SCREEN_TOP - 1, Z_SCREEN_TOP + lh + CLEAR))
    ax0, ax1, ay0, ay1 = ACTIVE
    bezel = bezel.cut(box(ax0, ax1, ay0, ay1, Z_SCREEN_TOP, Z_TOP + 1))
    for x, y in SCREEN_PINS:                       # the screen's header joints on its PCB's front
        bezel = bezel.cut(cyl(x, y, Z_SCREEN_TOP - 1, Z_SCREEN_TOP + 2.0, 2.4))
    for x, y in HOLES:
        bezel = bezel.cut(cyl(x, y, Z_SCREEN_TOP - 1, Z_TOP + 1, SCREW[0]))
        bezel = bezel.cut(cyl(x, y, Z_TOP - SCREW[2], Z_TOP + 1, SCREW[1]))
    return bezel


CLEAR_RESIN = (0.78, 0.88, 0.95)     # Blu Clear V2: clear, a blue tint


def main(argv):
    out = argv[0] if argv else os.path.join(os.path.dirname(HERE), 'hw', 'case')
    os.makedirs(out, exist_ok=True)
    for name, shape in (('case_back_shell', back_shell()), ('case_front_bezel', front_bezel())):
        col = H.Coloured([(name, shape, CLEAR_RESIN)])
        path = os.path.join(out, name + '.step')
        H.write_step(col, path)                    # the header's date fixed: reruns repeat
        bb = shape.val().BoundingBox()
        print('%s: %.1f x %.1f x %.1f mm (z %.2f..%.2f), %.1f cm3'
              % (path, bb.xlen, bb.ylen, bb.zlen, bb.zmin, bb.zmax, shape.val().Volume() / 1000))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
