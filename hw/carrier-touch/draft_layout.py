#!/usr/bin/env python3
"""draft_layout.py -- a draft of the touch carrier's board on NOMINAL dimensions: the outline,
where each module and part sits, the antenna's notch and keep-out. With KiCad's pcbnew.

    python3 hw/carrier-touch/draft_layout.py [OUT.kicad_pcb]

Not for fabrication. The Supermini and the panel module are unmeasured (hw/parts/parts.json:
nominal), so their outlines and holes here are placeholders, marked NOMINAL on the board,
and the Supermini's pads carry no nets: which hole carries which signal is a measurement
(doc/CARRIER.md, "Measuring a Supermini"). Nothing is routed. What the draft settles is
the arrangement:

  - the Supermini at the top-left, its antenna end 0.6 mm in from the top edge, over a
    notch cut in from that edge under the antenna (narrower than the pin rows, so every pin
    keeps a socket), the ground running up to it (simulated as case notch: -5 MHz from the
    baseline, 96.6%; a 15 mm keep-out around it, notch_keepout, +54 MHz for nothing);
    "overhang" (the antenna past the edge) would leave the rows' last pins off the board;
  - USB-C at the module's other end: the plug enters along the module, above the carrier
    (the module is on sockets), so the carrier keeps a height-limited zone under the plug
    and a corridor for the cable to the left edge; the socket rows keep 0.95 mm from the
    notch's edges;
  - the touch panel to the right, never over the module (doc/CARRIER.md, antenna results);
  - the three link breakouts (hw/lib/GB-BRK-LINK-B, 30 x 35 mm) along the bottom edge,
    their sockets' link ports facing out;
  - the Battle Chip connector, passives and mounting holes where they fit.
"""
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import load_netlist as LN  # noqa: E402

MM = pcbnew.FromMM

# NOMINAL dimensions (hw/parts/parts.json; to be replaced by measurements)
SM_L, SM_W = 22.52, 18.0            # Supermini PCB (listing text; another project measured 23.67 x 18.50)
SM_ROW_DX = 15.24                   # edge rows, centre to centre (assumed 6 x 2.54)
SM_PITCH, SM_PINS = 2.54, 9
SM_FIRST_PIN = 1.27                 # first hole's centre from the USB end (assumed)
SM_ANT = 5.0                        # antenna area at the far end (the model's: ground ends 5 mm short)
PANEL_L, PANEL_W = 86.0, 50.0       # a 2.8" ILI9341 module's PCB (seller listings, unverified)
BRK_W, BRK_H = 30.0, 35.0           # GB-BRK-LINK-B's outline (its .kicad_pcb)
BRK_HDR = (5.0, 10.85)              # its 1x6 header's pin 1, from the outline's top-left
BRK_PORT = (25.4, 15.2)             # its link port's pad 1, from the outline's top-left; the mouth faces +x,
#                                     1.9 mm past the breakout's edge (6.5 from pad 1)
BRK_GAP = 1.0                       # between the breakouts, side by side

BOARD_W, BOARD_H = 122.0, 92.0
SM_X, SM_Y = 4.0, 0.6               # the Supermini's outline, top-left corner: antenna end 0.6 mm in from the top edge
#                                     (its last holes then clear the edge rule; nominal: recheck when measured)
NOTCH_W, NOTCH_D = 10.8, 6.0        # as simulated (hw/sim/antenna_placement.py, notch); the notch under the antenna: between the pin rows, as deep as the antenna area
# Mechanical (NOMINAL: the sockets bought and the measured module decide)
SOCKET_W, SOCKET_H = 2.54, 8.5      # a 2.54 mm female header's body: width, height above the carrier
SPACER = 2.5                        # the plastic spacer of a male header soldered to a module: the module's
#                                     underside sits SOCKET_H + SPACER (11.0 mm) above the carrier
SM_T = 1.0                          # the Supermini's PCB thickness (as the antenna model's)
SOCKET_TO_NOTCH = 0.9               # least room from a socket body to the notch's edge (routing and part tolerance)
USB_ABOVE_TOP = 1.6                 # the USB-C opening's centre above the module's top (a 3.2 mm top-mount shell)
USB_PLUG_W, USB_PLUG_T = 12.35, 6.5 # a Type-C plug's overmold, the spec's maximum: width, thickness (to verify)
USB_PLUG_L = 30.0                   # overmold and strain relief, from the module's end (typical cables; assumed)
CABLE_BAND = 10.0                   # the corridor the cable takes to the left edge, at the plug's far end
PART_MARGIN = 0.8                   # below the plug's underside
KEEPOUT = 0.5                       # copper keep-out: the notch and this much around it. A 15 mm keep-out
#                                     (Espressif's guidance) moved the stand-in's resonance +54 MHz for no
#                                     efficiency (hw/sim/results/2026-12-23-notch.json: notch_keepout)
PANEL_X, PANEL_Y = 28.0, 2.0
# The breakouts turned a quarter (clockwise as seen from the top) so their ports face the bottom
# edge: 35 wide, 30 tall, flush with the board's edge, the port's mouth 1.9 mm past it
BRK_Y = BOARD_H - BRK_W
BRK_X0 = 7.0

THIRD = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'hw', 'lib')
OWN_MODELS = os.path.join(THIRD, 'gbagate', 'gbagate.3dshapes')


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


def outline(board):
    """The board's edge, with the notch under the antenna, as one closed path."""
    cx = SM_X + SM_W / 2
    nx0, nx1 = cx - NOTCH_W / 2, cx + NOTCH_W / 2
    pts = [(0, 0), (nx0, 0), (nx0, NOTCH_D), (nx1, NOTCH_D), (nx1, 0), (BOARD_W, 0),
           (BOARD_W, BOARD_H), (0, BOARD_H), (0, 0)]
    for a, b in zip(pts, pts[1:]):
        seg(board, a[0], a[1], b[0], b[1], pcbnew.Edge_Cuts, 0.1)


def supermini(board):
    """A placeholder footprint: the nominal outline and edge-row holes, no nets."""
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference('U1')
    fp.SetValue('ESP32-S3 SuperMini (NOMINAL footprint)')
    fp.SetFPID(pcbnew.LIB_ID('gbagate', 'ESP32-S3_SuperMini_Socketed_NOMINAL'))
    board.Add(fp)
    x0, y0 = SM_X, SM_Y
    cx = x0 + SM_W / 2
    for side, sx in (('L', cx - SM_ROW_DX / 2), ('R', cx + SM_ROW_DX / 2)):
        for k in range(SM_PINS):
            y = y0 + SM_L - SM_FIRST_PIN - k * SM_PITCH     # from the USB end (bottom) upwards
            pad = pcbnew.PAD(fp)
            pad.SetNumber('%s%d' % (side, k + 1))
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetSize(pcbnew.VECTOR2I(MM(1.7), MM(1.7)))
            pad.SetDrillSize(pcbnew.VECTOR2I(MM(1.0), MM(1.0)))
            pad.SetLayerSet(pcbnew.PAD.PTHMask())
            pad.SetPosition(pcbnew.VECTOR2I(MM(sx), MM(y)))
            fp.Add(pad)
    rect(board, x0, y0, x0 + SM_W, y0 + SM_L, pcbnew.F_Fab)
    rect(board, x0 + 1.0, y0, x0 + SM_W - 1.0, y0 + SM_ANT, pcbnew.Cmts_User, 0.1)
    text(board, 'ANTENNA', cx, y0 + SM_ANT / 2, pcbnew.Cmts_User, 0.8)
    text(board, 'U1 NOMINAL', cx, y0 + SM_L / 2, pcbnew.F_Fab, 1.0)
    text(board, 'USB-C', cx, y0 + SM_L + 1.0, pcbnew.Cmts_User, 0.8)
    # the socket rows' bodies as courtyards, so the design rules keep parts off them
    for sx in (cx - SM_ROW_DX / 2, cx + SM_ROW_DX / 2):
        for a, b in (((sx - SOCKET_W / 2, y0), (sx + SOCKET_W / 2, y0)),
                     ((sx + SOCKET_W / 2, y0), (sx + SOCKET_W / 2, y0 + SM_L)),
                     ((sx + SOCKET_W / 2, y0 + SM_L), (sx - SOCKET_W / 2, y0 + SM_L)),
                     ((sx - SOCKET_W / 2, y0 + SM_L), (sx - SOCKET_W / 2, y0))):
            c = pcbnew.PCB_SHAPE(fp, pcbnew.SHAPE_T_SEGMENT)
            c.SetStart(pcbnew.VECTOR2I(MM(a[0]), MM(a[1])))
            c.SetEnd(pcbnew.VECTOR2I(MM(b[0]), MM(b[1])))
            c.SetLayer(pcbnew.F_CrtYd)
            c.SetWidth(MM(0.05))
            fp.Add(c)
    # 3D: the two sockets and the module on its headers
    for sx in (cx - SM_ROW_DX / 2, cx + SM_ROW_DX / 2):
        add_model(fp, os.path.join(THIRD, 'third_party', 'kicad', 'Connector_PinSocket_2.54mm.3dshapes',
                                   'PinSocket_1x09_P2.54mm_Vertical.step'),
                  (sx, -(y0 + SM_L - SM_FIRST_PIN), 0), (0, 0, 180))
    add_model(fp, os.path.join(OWN_MODELS, 'ESP32-S3_SuperMini_NOMINAL.step'),
              (cx - SM_ROW_DX / 2, -(y0 + SM_L - SM_FIRST_PIN), SOCKET_H))
    # the plug's zone: nothing taller than its underside, and the cable's corridor to the left edge
    end = y0 + SM_L
    hmax = usb_part_height()
    px0, px1 = cx - USB_PLUG_W / 2 - 0.5, cx + USB_PLUG_W / 2 + 0.5
    rect(board, px0, end, px1, end + USB_PLUG_L, pcbnew.Cmts_User, 0.1)
    text(board, 'USB-C PLUG', cx, end + 8, pcbnew.Cmts_User, 0.8)
    text(board, 'PARTS < %.1f mm' % hmax, cx, end + 10, pcbnew.Cmts_User, 0.7)
    rect(board, 0, end + USB_PLUG_L - CABLE_BAND, px1, end + USB_PLUG_L, pcbnew.Cmts_User, 0.1)
    text(board, 'CABLE TO EDGE', px0 / 2 + 1, end + USB_PLUG_L - CABLE_BAND / 2, pcbnew.Cmts_User, 0.6)
    return fp


def usb_part_height():
    """How tall a carrier part under the plug may be: the plug's underside above the carrier's top, less a margin."""
    return SOCKET_H + SPACER + SM_T + USB_ABOVE_TOP - USB_PLUG_T / 2 - PART_MARGIN


def mechanical_checks():
    """(what, ok, detail) for the clearances the nominal numbers give."""
    cx = SM_X + SM_W / 2
    body = cx - SM_ROW_DX / 2 + SOCKET_W / 2          # the left socket body's inner face
    room = (cx - NOTCH_W / 2) - body
    end = SM_Y + SM_L
    px0 = cx - USB_PLUG_W / 2 - 0.5
    hole_r = 3.0                                       # M3 hole's pad
    h4 = (3.5, 40.0)
    corridor_y0 = end + USB_PLUG_L - CABLE_BAND
    return [
        ('socket bodies %.2f mm from the notch (>= %.1f)' % (room, SOCKET_TO_NOTCH), room >= SOCKET_TO_NOTCH - 1e-9, ''),
        ('parts under the plug below %.1f mm' % usb_part_height(), usb_part_height() > 3.0, ''),
        ('the plug zone and cable corridor end above the link breakouts (y %.1f < %.1f)' %
         (end + USB_PLUG_L, BRK_Y), end + USB_PLUG_L < BRK_Y, ''),
        ('H4 clear of the cable corridor', h4[1] + hole_r <= corridor_y0 or h4[0] - hole_r >= px0, ''),
    ]


def keepout(board):
    """No copper, tracks or vias within KEEPOUT of the antenna area, on both layers."""
    cx = SM_X + SM_W / 2
    x0, x1 = max(0.0, cx - NOTCH_W / 2 - KEEPOUT), cx + NOTCH_W / 2 + KEEPOUT
    y1 = NOTCH_D + KEEPOUT
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowZoneFills(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    ls = pcbnew.LSET()
    ls.AddLayer(pcbnew.F_Cu)
    ls.AddLayer(pcbnew.B_Cu)
    z.SetLayerSet(ls)
    poly = z.Outline()
    poly.NewOutline()
    for x, y in ((x0, 0), (x1, 0), (x1, y1), (x0, y1)):
        poly.Append(MM(x), MM(y))
    z.SetZoneName('antenna keep-out (no copper pour, tracks or vias)')
    board.Add(z)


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
    """Point a library footprint's models at the pinned STEP files in hw/lib/third_party."""
    for m in fp.Models():
        name = m.m_Filename.replace('\\', '/').split('/')
        if len(name) >= 2 and name[-2].endswith('.3dshapes'):
            base = os.path.splitext(name[-1])[0] + '.step'
            for src in ('kicad', 'gekkio'):
                path = os.path.join(THIRD, 'third_party', src, name[-2], base)
                if os.path.exists(path):
                    m.m_Filename = path
                    break
            else:
                if name[-2] == 'Gekkio_Connector.3dshapes':
                    m.m_Filename = os.path.join(OWN_MODELS, os.path.splitext(name[-1])[0] + '_NOMINAL.step')


def place(fps, ref, x, y, rot=0):
    fp = fps.get(ref)
    if fp is None:
        return
    fp.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
    fp.SetOrientationDegrees(rot)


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
    outline(board)
    supermini(board)
    keepout(board)

    # the panel module: its 1x14 socket along the panel's left short edge, the card's 1x4 on
    # the right one (both positions NOMINAL), its outline drawn on Fab
    place(fps, 'J6', PANEL_X + 2.5, PANEL_Y + (PANEL_W - 13 * 2.54) / 2)
    place(fps, 'J7', PANEL_X + PANEL_L - 2.5, PANEL_Y + (PANEL_W - 3 * 2.54) / 2)
    add_model(fps.get('J6'), os.path.join(OWN_MODELS, 'TouchPanel_2.8in_NOMINAL.step'), (0, 0, SOCKET_H))
    rect(board, PANEL_X, PANEL_Y, PANEL_X + PANEL_L, PANEL_Y + PANEL_W, pcbnew.F_Fab)
    text(board, 'TOUCH PANEL MODULE (NOMINAL 86 x 50)', PANEL_X + PANEL_L / 2, PANEL_Y + PANEL_W / 2,
         pcbnew.F_Fab, 1.5)
    # the link breakouts along the bottom edge, turned so their ports face out of it; their
    # sockets turned with them (orientation -90: the breakout's +x is the board's +y)
    for k in (1, 2, 3):
        bx = BRK_X0 + (k - 1) * (BRK_H + BRK_GAP)
        hx, hy = bx + BRK_H - BRK_HDR[1], BRK_Y + BRK_HDR[0]
        place(fps, 'J%d' % k, hx, hy, -90)
        add_model(fps.get('J%d' % k), os.path.join(OWN_MODELS, 'GB-BRK-LINK-B_Plugged_NOMINAL.step'),
                  (0, 0, SOCKET_H))
        place(fps, 'D%d' % k, bx + 12.0, BRK_Y + 12.0)
        rect(board, bx, BRK_Y, bx + BRK_H, BRK_Y + BRK_W, pcbnew.F_Fab)
        text(board, 'LINK PORT %d (GB-BRK-LINK-B)' % k, bx + BRK_H / 2, BRK_Y + BRK_W / 2, pcbnew.F_Fab, 1.0)
        text(board, 'PORT', bx + BRK_H - BRK_HDR[1] - (BRK_PORT[1] - BRK_HDR[1]), BOARD_H - 2.0, pcbnew.F_Fab, 0.8)
    # the Battle Chip connector (fit J4 or J5) with its pull-ups and decoupling, in the strip
    # right of the panel
    place(fps, 'J4', 118.5, 10.0)
    place(fps, 'J5', 118.5, 26.0, 90)
    for ref, (x, y) in (('R6', (116.5, 44.0)), ('R7', (116.5, 48.0)), ('R8', (116.5, 52.0)),
                        ('C1', (120.0, 44.0)), ('C2', (120.0, 48.0))):
        place(fps, ref, x, y, 90)
    # the link's series resistors and pull-downs, and the panel's backlight FET, pull-ups and
    # bulk capacitor, in the strip between the USB plug's clear zone and the panel
    for ref, y in (('R1', 24.0), ('R2', 28.0), ('R3', 32.0), ('R4', 36.0), ('R5', 40.0),
                   ('Q1', 45.0), ('R9', 50.0), ('R10', 54.0), ('C3', 58.0)):
        place(fps, ref, 24.0, y, 90 if ref != 'Q1' else 0)
    for ref, (x, y) in zip(('H1', 'H2', 'H3', 'H4'), ((BOARD_W - 3.5, 3.5), (3.5, BOARD_H - 3.5),
                                                     (BOARD_W - 3.5, BOARD_H - 3.5), (3.5, 40.0))):
        place(fps, ref, x, y)
    text(board, 'DRAFT ON NOMINAL DIMENSIONS - NOT FOR FABRICATION', BOARD_W / 2, -3.0, pcbnew.Cmts_User, 1.5)
    checks = mechanical_checks()
    j1 = fps.get('J1')
    if j1 is not None:
        pads = {p.GetNumber(): p.GetPosition() for p in j1.Pads()}
        d = pads['2'] - pads['1']
        checks.append(("the breakout sockets run as the turned breakout's header (pin 2 at -x of pin 1)",
                       pcbnew.ToMM(d.x) < -2.5 and abs(pcbnew.ToMM(d.y)) < 0.01, ''))
    mouth = BRK_Y + BRK_PORT[0] + 6.5
    last = BRK_X0 + 2 * (BRK_H + BRK_GAP) + BRK_H
    checks.append(("the link ports' mouths past the bottom edge (%.1f > %.1f)" % (mouth, BOARD_H), mouth > BOARD_H, ''))
    checks.append(('the breakouts clear the bottom mounting holes (%.1f .. %.1f within 7 .. %.1f)'
                   % (BRK_X0, last, BOARD_W - 7.0), BRK_X0 >= 7.0 and last <= BOARD_W - 7.0, ''))
    checks.append(('the breakouts below the panel (%.1f >= %.1f)' % (BRK_Y, PANEL_Y + PANEL_W),
                   BRK_Y >= PANEL_Y + PANEL_W, ''))
    bad = 0
    for what, ok, _ in checks:
        print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
        bad += not ok
    pcbnew.SaveBoard(out, board)
    print('saved %s: %.0f x %.0f mm, %d footprints (U1 NOMINAL, no nets on it), notch %g x %g mm'
          % (out, BOARD_W, BOARD_H, len(fps) + 1, NOTCH_W, NOTCH_D))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
