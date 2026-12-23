#!/usr/bin/env python3
"""draft_layout.py -- a draft of the touch carrier's board on NOMINAL dimensions: the outline,
where each part sits, the antenna's ground cut-out, and every part's 3D model. With KiCad's
pcbnew.

    python3 hw/carrier-touch/draft_layout.py [OUT.kicad_pcb]

Not for fabrication. The Supermini and the screen module are unmeasured (hw/parts/parts.json:
nominal), so their outlines, holes and models are placeholders marked NOMINAL, and the
Supermini's pads carry no nets: which hole carries which signal is a measurement
(doc/CARRIER.md, "Measuring a Supermini"). Nothing is routed.

The arrangement (asked for 23 December 2026): the assembly no bigger than the screen module
than it must be; USB-C at the top, the SD card slot along the top, the GBA link ports at the
bottom, the screen over most of the front.

  - the board is the screen module's outline, portrait (50 x 86 mm), plus a strip at the
    bottom for the link sockets: the screen's 14-pin header runs along its bottom short edge
    (the SD end is the top), so the sockets cannot share that edge;
  - the screen module plugs into a 1x14 socket at the bottom and a 1x4 (its card) at the top,
    11 mm above the carrier (8.5 mm socket + its headers' 2.5 mm spacer); its SD slot, under
    its PCB at the far end, opens on the top edge;
  - the Supermini soldered flat at the top-left, under the screen, USB-C at the top edge; its
    antenna end points down into the board over a cut-out in the carrier's ground (simulated
    as case stacked; queued, doc/CARRIER.md);
  - the three GBA link sockets on the carrier itself, their mouths on the bottom edge;
  - the Battle Chip connector at the right edge; the passives under the screen; mounting holes
    at the screen module's corner holes (NOMINAL), less the one the Supermini covers.
"""
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import load_netlist as LN  # noqa: E402

MM = pcbnew.FromMM
THIRD = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'hw', 'lib')
OWN_MODELS = os.path.join(THIRD, 'gbagate', 'gbagate.3dshapes')

# NOMINAL dimensions (hw/parts/parts.json; tools/hw_models.py uses the same)
SCREEN_W, SCREEN_L = 50.0, 86.0     # the 2.8" module's PCB, portrait (MSP2807-style listings)
SCREEN_HDR_IN = 2.5                 # its header rows from its short edges
SCREEN_HOLES_IN = 3.0               # its corner holes from the edges
SCREEN_SD = (14.5, 15.0, 5.0)       # its SD slot (across, along, from the right edge), under its PCB at the top end
SOCKET_H, SPACER = 8.5, 2.5         # the carrier's 2.54 mm female headers; a module's male-header spacer
SM_L, SM_W = 22.52, 18.0            # the Supermini (another unit measured 23.67 x 18.50)
SM_ROW_DX, SM_PITCH, SM_PINS = 15.24, 2.54, 9
SM_FIRST_PIN = 1.27                 # first hole from the USB end
SM_ANT = 5.0                        # the antenna area at the far end
SM_X = 1.2                          # its left edge from the board's (as simulated: case stacked)
SM_Y = 0.3                          # its USB end from the top edge: its first holes keep 0.5 mm copper to edge,
#                                     the USB-C shell (0.6 mm past the module) still reaches past the edge
SM_USB_H = 1.0 + 3.26               # its top with the USB-C shell, above the carrier (soldered flat)
LINK_FAB = (-1.6, 6.5, -3.1, 7.1)   # the MGB socket's fab outline in its footprint (x: mouth at +x; y)
LINK_PITCH = 13.4                   # the sockets' spacing; a GBA link plug must fit in it (to measure)
CUT = (0.0, 25.2, 16.5, 30.5)       # the antenna's ground cut-out: x0, x1, y0, y1 (as simulated)
HOLE_PAD_R = 3.0                    # an M3 hole's pad

BOARD_W = SCREEN_W
# the link sockets just below the screen's 1x14 socket, their mouths flush with the bottom edge
HDR_Y = SCREEN_L - SCREEN_HDR_IN
SOCKET_CRT = 1.77                   # a 2.54 mm socket's courtyard from its pins' line (KiCad's footprint)
LINK_CRT_BACK = 2.0                 # the MGB socket's courtyard behind pad 1 (Gekkio's footprint: x -2.0)
LINK_Y0 = HDR_Y + SOCKET_CRT + LINK_CRT_BACK      # pad 1's y: the two courtyards touching
BOARD_H = LINK_Y0 + LINK_FAB[1]


def seg(board, x0, y0, x1, y1, layer, width=0.1):
    s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y0)))
    s.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y1)))
    s.SetLayer(layer)
    s.SetWidth(MM(width))
    board.Add(s)


def rect(board, x0, y0, x1, y1, layer, width=0.12):
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        seg(board, a[0], a[1], b[0], b[1], layer, width)


def text(board, s, x, y, layer, size=1.2):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(MM(size), MM(size)))
    board.Add(t)


def add_model(fp, path, offset=(0, 0, 0), rot=(0, 0, 0)):
    """Give a footprint another 3D model (offset in mm, KiCad's model frame: y up)."""
    if fp is None:
        return
    m = pcbnew.FP_3DMODEL()
    m.m_Filename = path
    m.m_Offset = pcbnew.VECTOR3D(*offset)
    m.m_Rotation = pcbnew.VECTOR3D(*rot)
    fp.Models().push_back(m)


def library_models(fp):
    """Point a library footprint's models at the pinned STEP files in hw/lib/third_party, or at
    tools/hw_models.py's NOMINAL one where the library publishes none."""
    models = [m for m in fp.Models()]          # copies: edit them, then put them back
    for m in models:
        name = m.m_Filename.replace('\\', '/').split('/')
        if len(name) >= 2 and name[-2].endswith('.3dshapes'):
            base = os.path.splitext(name[-1])[0]
            for src in ('kicad', 'gekkio'):
                path = os.path.join(THIRD, 'third_party', src, name[-2], base + '.step')
                if os.path.exists(path):
                    m.m_Filename = path
                    break
            else:
                own = os.path.join(OWN_MODELS, base + '_NOMINAL.step')
                if os.path.exists(own):
                    m.m_Filename = own
    fp.Models().clear()
    for m in models:
        fp.Models().push_back(m)


def place(fps, ref, x, y, rot=0):
    fp = fps.get(ref)
    if fp is not None:
        fp.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
        fp.SetOrientationDegrees(rot)


def supermini(board):
    """A placeholder footprint, soldered flat: the nominal outline and edge-row holes, no nets."""
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference('U1')
    fp.SetValue('ESP32-S3 SuperMini (NOMINAL footprint)')
    fp.SetFPID(pcbnew.LIB_ID('gbagate', 'ESP32-S3_SuperMini_Flat_NOMINAL'))
    board.Add(fp)
    cx = SM_X + SM_W / 2
    for side, sx in (('L', cx - SM_ROW_DX / 2), ('R', cx + SM_ROW_DX / 2)):
        for k in range(SM_PINS):
            pad = pcbnew.PAD(fp)
            pad.SetNumber('%s%d' % (side, k + 1))
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetSize(pcbnew.VECTOR2I(MM(1.7), MM(1.7)))
            pad.SetDrillSize(pcbnew.VECTOR2I(MM(1.0), MM(1.0)))
            pad.SetLayerSet(pcbnew.PAD.PTHMask())
            pad.SetPosition(pcbnew.VECTOR2I(MM(sx), MM(SM_Y + SM_FIRST_PIN + k * SM_PITCH)))
            fp.Add(pad)
    # its outline as the courtyard: soldered flat, nothing goes under it
    y0, y1 = SM_Y, SM_Y + SM_L
    for a, b in (((SM_X, y0), (SM_X + SM_W, y0)), ((SM_X + SM_W, y0), (SM_X + SM_W, y1)),
                 ((SM_X + SM_W, y1), (SM_X, y1)), ((SM_X, y1), (SM_X, y0))):
        c = pcbnew.PCB_SHAPE(fp, pcbnew.SHAPE_T_SEGMENT)
        c.SetStart(pcbnew.VECTOR2I(MM(a[0]), MM(a[1])))
        c.SetEnd(pcbnew.VECTOR2I(MM(b[0]), MM(b[1])))
        c.SetLayer(pcbnew.F_CrtYd)
        c.SetWidth(MM(0.05))
        fp.Add(c)
    rect(board, SM_X, y0, SM_X + SM_W, y1, pcbnew.F_Fab)
    rect(board, SM_X + 1, y1 - SM_ANT, SM_X + SM_W - 1, y1, pcbnew.Cmts_User, 0.1)
    text(board, 'ANTENNA', cx, y1 - SM_ANT / 2, pcbnew.Cmts_User, 0.8)
    text(board, 'U1 NOMINAL', cx, y0 + SM_L / 2, pcbnew.F_Fab, 1.0)
    text(board, 'USB-C', cx, y0 + 4.0, pcbnew.Cmts_User, 0.8)
    fp.Reference().SetPosition(pcbnew.VECTOR2I(MM(cx), MM(y0 + 8.0)))
    add_model(fp, os.path.join(OWN_MODELS, 'ESP32-S3_SuperMini_Flat_NOMINAL.step'),
              (cx - SM_ROW_DX / 2, -(SM_Y + SM_FIRST_PIN), 0))
    return fp


def ground_cut(board):
    """The antenna's ground cut-out: no copper pour on either layer (the module's own pins and
    their tracks may cross it, as in the simulation; no other parts in it)."""
    x0, x1, y0, y1 = CUT
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(False)
    z.SetDoNotAllowVias(False)
    z.SetDoNotAllowZoneFills(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    ls = pcbnew.LSET()
    ls.AddLayer(pcbnew.F_Cu)
    ls.AddLayer(pcbnew.B_Cu)
    z.SetLayerSet(ls)
    poly = z.Outline()
    poly.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        poly.Append(MM(x), MM(y))
    z.SetZoneName('antenna ground cut-out (no copper)')
    board.Add(z)
    text(board, 'NO COPPER', (x0 + x1) / 2, y1 - 2.0, pcbnew.Cmts_User, 0.8)


def link_body(x0, y0):
    """A link socket's fab box on the board, its footprint turned -90 (mouth down): x0, x1, y0, y1."""
    fx0, fx1, fy0, fy1 = LINK_FAB
    return x0 - fy1, x0 - fy0, y0 + fx0, y0 + fx1


def main(argv):
    out = argv[0] if argv else os.path.join(HERE, 'carrier-touch-draft.kicad_pcb')
    comps, nets = LN.read_netlist(os.path.join(HERE, 'carrier-touch.net'))
    libs = LN.lib_paths()
    board = pcbnew.NewBoard(out)
    fps = {}
    for ref, value, fpid in comps:
        if fpid in LN.PENDING:
            continue
        lib, name = fpid.split(':', 1)
        fp = pcbnew.FootprintLoad(libs[lib], name)
        fp.SetReference(ref)
        fp.SetValue(value)
        library_models(fp)
        board.Add(fp)
        fps[ref] = fp
    for name, nodes in nets:
        net = pcbnew.NETINFO_ITEM(board, name)
        board.Add(net)
        for ref, pin in nodes:
            if ref in fps:
                for p in fps[ref].Pads():
                    if p.GetNumber() == pin:
                        p.SetNet(net)
    rect(board, 0, 0, BOARD_W, BOARD_H, pcbnew.Edge_Cuts, 0.1)
    supermini(board)
    ground_cut(board)

    # the screen module: 1x14 at the bottom (pin 1, VCC, at the left), 1x4 (its card) at the top,
    # both turned so their pins run +x; its model rides on the 1x14
    span = 13 * 2.54
    hdr_x = (SCREEN_W - span) / 2
    place(fps, 'J6', hdr_x, HDR_Y, 90)
    add_model(fps.get('J6'), os.path.join(OWN_MODELS, 'TouchPanel_2.8in_NOMINAL.step'), (0, 0, SOCKET_H))
    place(fps, 'J7', SCREEN_W / 2 - 3 * 2.54 / 2, SCREEN_HDR_IN, 90)
    rect(board, 0, 0, SCREEN_W, SCREEN_L, pcbnew.F_Fab)
    text(board, 'SCREEN MODULE ABOVE (NOMINAL 50 x 86)', SCREEN_W / 2, 42.0, pcbnew.F_Fab, 1.2)
    sd0 = SCREEN_W - SCREEN_SD[2] - SCREEN_SD[0]
    rect(board, sd0, 0, sd0 + SCREEN_SD[0], SCREEN_SD[1], pcbnew.Cmts_User, 0.1)
    text(board, 'SD SLOT (ON THE SCREEN)', sd0 + SCREEN_SD[0] / 2, SCREEN_SD[1] / 2, pcbnew.Cmts_User, 0.6)

    # the link sockets: footprints turned -90 (the mouth, +x in the footprint, down), mouths on the edge
    centres = [BOARD_W / 2 + (k - 1) * LINK_PITCH for k in range(3)]
    fy_mid = (LINK_FAB[2] + LINK_FAB[3]) / 2
    for k, c in enumerate(centres, 1):
        x0 = c + fy_mid
        place(fps, 'J%d' % k, x0, LINK_Y0, -90)
        place(fps, 'D%d' % k, c, HDR_Y - 5.0)
        text(board, 'LINK %d' % k, c, BOARD_H - 1.0, pcbnew.F_Fab, 0.8)

    # the Battle Chip connector (fit J4 or J5) at the right edge, its pull-ups and decoupling
    place(fps, 'J4', 47.5, 36.0)
    place(fps, 'J5', 46.0, 64.0, 90)
    for ref, (x, y) in (('R6', (42.0, 36.0)), ('R7', (42.0, 40.0)), ('R8', (42.0, 44.0)),
                        ('C1', (42.0, 48.0)), ('C2', (42.0, 52.0))):
        place(fps, ref, x, y, 90)
    # the link's series resistors and pull-downs; the panel's backlight FET, pull-ups and bulk
    for ref, (x, y) in (('R1', (14.0, 40.0)), ('R2', (18.0, 40.0)), ('R3', (22.0, 40.0)),
                        ('R4', (26.0, 40.0)), ('R5', (30.0, 40.0)),
                        ('Q1', (10.0, 68.0)), ('R9', (14.0, 68.0)), ('R10', (18.0, 68.0)),
                        ('C3', (24.0, 68.0))):
        place(fps, ref, x, y, 0 if ref == 'Q1' else 90)
    # mounting holes at the screen's corner holes, but its top-left one is under the Supermini:
    # H1 goes to the left edge instead (an enclosure hole, not a screen standoff)
    i = SCREEN_HOLES_IN
    holes = {'H1': (3.5, 40.0), 'H2': (SCREEN_W - i, i), 'H3': (i, SCREEN_L - i), 'H4': (SCREEN_W - i, SCREEN_L - i)}
    for ref, (x, y) in holes.items():
        place(fps, ref, x, y)
    text(board, 'DRAFT ON NOMINAL DIMENSIONS - NOT FOR FABRICATION', BOARD_W / 2, -3.0, pcbnew.Cmts_User, 1.0)

    checks = []
    bodies = [link_body(c + fy_mid, LINK_Y0) for c in centres]
    checks.append(('the link sockets\' mouths on the bottom edge', all(abs(b[3] - BOARD_H) < 1e-6 for b in bodies), ''))
    checks.append(('the link sockets behind the 1x14 socket (bodies %.2f mm apart)' % (bodies[0][2] - (HDR_Y + 1.27)),
                   bodies[0][2] - (HDR_Y + 1.27) >= 0.5 - 1e-6, ''))
    for ref in ('H3', 'H4'):
        hx = holes[ref][0]
        clear = all(b[0] >= hx + HOLE_PAD_R or b[1] <= hx - HOLE_PAD_R for b in bodies)
        checks.append(('%s clear of the link sockets' % ref, clear, ''))
    gap = min(b2[0] - b1[1] for b1, b2 in zip(bodies, bodies[1:]))
    checks.append(('a link plug fits in %.1f mm (socket gap %.1f mm): to check with a measured plug'
                   % (LINK_PITCH, gap), gap > 0, ''))
    j7_x0 = SCREEN_W / 2 - 3 * 2.54 / 2 - 1.27
    checks.append(('the Supermini clear of the screen\'s 1x4 socket (%.2f mm)' % (j7_x0 - (SM_X + SM_W)),
                   j7_x0 - (SM_X + SM_W) >= 0.5, ''))
    checks.append(('the Supermini\'s USB-C (%.2f mm) under the screen (%.1f mm)' % (SM_USB_H, SOCKET_H + SPACER),
                   SM_USB_H < SOCKET_H + SPACER - 1.0, ''))
    pads_in_cut = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            px, py = pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)
            if fp.GetReference() != 'U1' and CUT[0] <= px <= CUT[1] and CUT[2] <= py <= CUT[3]:
                pads_in_cut.append('%s.%s' % (fp.GetReference(), p.GetNumber()))
    checks.append(('no other part\'s pads in the antenna\'s ground cut-out', not pads_in_cut, pads_in_cut))
    checks.append(('the board within the screen\'s width, and %.1f mm past its length' % (BOARD_H - SCREEN_L),
                   BOARD_W <= SCREEN_W and BOARD_H - SCREEN_L < 10.0, ''))
    bad = 0
    for what, ok, detail in checks:
        print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '  %s' % (detail,)))
        bad += not ok
    pcbnew.SaveBoard(out, board)
    print('saved %s: %.1f x %.1f mm, %d footprints (U1 NOMINAL, no nets on it)'
          % (out, BOARD_W, BOARD_H, len(fps) + 1))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
