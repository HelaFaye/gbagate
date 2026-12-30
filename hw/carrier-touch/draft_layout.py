#!/usr/bin/env python3
"""draft_layout.py -- a draft of the touch carrier's board on NOMINAL dimensions: the outline,
where each part sits, the antenna's ground cut-out, and every part's 3D model. With KiCad's
pcbnew.

    python3 hw/carrier-touch/draft_layout.py [OUT.kicad_pcb]

Not for fabrication. The Supermini and the screen module are unmeasured (hw/parts/parts.json:
nominal). The MSP2807's outline, holes and header rows are from LCDWiki's outline drawing
(MSP2807_Size.pdf, V1.0) and Akizuki's datasheet photo of its back; its card slot's size is
estimated from that photo. The Supermini's outline is marked NOMINAL (the user's working figures);
its pads carry the netlist's nets, by the pin order its schematic, a published footprint and the
user's board agree on; its underside pads' places are approximate (doc/CARRIER.md, "Measuring a
Supermini"). route_board.py routes it.

The arrangement (asked for 23 December 2026): the 2.8" MSP2807 (ILI9341) in landscape, wider
than tall, over most of the front; the assembly no bigger than the screen module; USB-C and the
SD card slot along the top; one GBA link port at the bottom.

  - the board is the screen module's outline (86 x 50 mm), the module on its 1x14 socket at
    the left short edge, 11 mm above the carrier (8.5 mm socket + its headers' 2.5 mm spacer);
  - the MSP2807's own card slot, under its PCB, opens on its long edge away from its pin labels:
    with the 14-pin header at the left (VCC at the top) it is along the top edge; its 4-pin card
    header plugs into a 1x4 at the right edge (SD_CS at the top);
  - the Supermini soldered flat at the top-left, under the screen, USB-C at the top edge; its
    antenna end points down into the board over a cut-out in the carrier's ground (simulated as
    case stacked, queued: doc/CARRIER.md); here the screen's 1x14 socket runs beside the
    antenna, which that case does not model;
  - one GBA link socket on the carrier, its mouth on the bottom edge: GB-Link's footprint, with
    its model touched up (tools/hw_models.py);
  - the Battle Chip connector at the right; each passive beside the pin it serves (under the
    screen); mounting holes at the screen module's four holes (standoffs between the two boards).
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
SCREEN_W, SCREEN_H = 86.0, 50.0     # the MSP2807's PCB, landscape (drawing: 86.00 x 50.00)
SCREEN_HDR_IN = 2.0                 # its 1x14 header's row from its left short edge (drawing: 2.00)
SCREEN_SD_HDR_X = 83.0              # its 4-pin card header's row (drawing: 3.00 from the right edge)
SCREEN_HOLES = ((6.92, 3.0), (83.0, 3.0), (6.92, 47.0), (83.0, 47.0))   # drawing: 3.20, 44.00 x 76.08 apart
SCREEN_SLOT = (33.0, 60.0, 18.0, 2.2)   # its card slot under it: X span, depth, height (ESTIMATED from the photo)
HOLE_CRT = 3.45                     # an M3 hole's courtyard radius (KiCad's MountingHole_3.2mm_M3)
SOCKET_H, SPACER = 8.5, 2.5         # the carrier's 2.54 mm female headers; a module's male-header spacer
SOCKET_CRT = 1.77                   # a 2.54 mm socket's courtyard from its pins' line (KiCad's footprint)
SM_L, SM_W = 23.5, 18.0             # the Supermini (its design render, measured by colour; tools/hw_models.py)
SM_ROW_DX, SM_PITCH, SM_PINS = 15.24, 2.54, 9
SM_FIRST_PIN = (23.5 - 8 * 2.54) / 2   # first hole from the USB end: 1.59 mm, the rows centred
SM_ANT = 5.0                        # the antenna area at the far end
SM_X = SCREEN_HOLES[0][0] + HOLE_CRT + 0.25   # its left edge: right of the top-left hole's courtyard
SM_Y = 0.3                          # its USB end from the top edge: its first holes keep 0.5 mm copper to edge,
#                                     the USB-C shell (0.6 mm past the module) still reaches past the edge
SM_USB_H = 1.0 + 3.26               # its top with the USB-C shell, above the carrier (soldered flat)
LINK_BODY = (-3.2, 7.2, -7.2, 0.9)  # GB-Link's socket model in its footprint: x span (legs included), y span
#                                     (footprint y, down): the mouth at y -7.2, the pins at the back
LINK_X = SCREEN_W / 2               # the link socket's centre

BOARD_W, BOARD_H = SCREEN_W, SCREEN_H
CUT = (SCREEN_HDR_IN + SOCKET_CRT, SM_X + SM_W / 2 + 15.0, 16.82, 30.82)   # the antenna's ground cut-out (x0, x1, y0, y1): as case stacked has it
LINK_Y0 = BOARD_H + LINK_BODY[2]    # pad 1's y, the footprint turned 180: the mouth on the bottom edge
HDR_X = SCREEN_HDR_IN
HDR_Y0 = (SCREEN_H - 13 * 2.54) / 2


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


def add_models(fp, base, offset=(0, 0, 0), rot=(0, 0, 0)):
    """Give a footprint a model made of several single-colour files, <base>_<part>.step."""
    for f in sorted(os.listdir(OWN_MODELS)):
        if f.startswith(base + '_') and f.endswith('.step'):
            add_model(fp, os.path.join(OWN_MODELS, f), offset, rot)


def add_model(fp, path, offset=(0, 0, 0), rot=(0, 0, 0)):
    """Give a footprint another 3D model (offset in mm, KiCad's model frame: y up)."""
    if fp is None:
        return
    m = pcbnew.FP_3DMODEL()
    m.m_Filename = path
    m.m_Offset = pcbnew.VECTOR3D(*offset)
    m.m_Rotation = pcbnew.VECTOR3D(*rot)
    fp.Models().push_back(m)


# Footprints whose published model is replaced by a touched-up copy (tools/hw_models.py), placed
# as the footprint places its own (baked in, so offset 0): GB-Link's link socket
TOUCHED = {'gba_linkport': ['gba_linkport_touched_shell.step', 'gba_linkport_touched_body.step',
                            'gba_linkport_touched_gold.step']}


def library_models(fp, name=None):
    """Point a library footprint's models at the pinned STEP files in hw/lib/third_party, or at
    tools/hw_models.py's NOMINAL one where the library publishes none."""
    if name in TOUCHED:
        fp.Models().clear()
        for f in TOUCHED[name]:
            add_model(fp, os.path.join(OWN_MODELS, f))
        return
    models = [m for m in fp.Models()]          # copies: edit them, then put them back
    extra = []
    for m in models:
        name = m.m_Filename.replace('\\', '/').split('/')
        if len(name) >= 2 and name[-2].endswith('.3dshapes'):
            base = os.path.splitext(name[-1])[0]
            for src in ('kicad', 'gekkio', 'gblink_diy'):
                path = os.path.join(THIRD, 'third_party', src, name[-2], base + '.step')
                if os.path.exists(path):
                    m.m_Filename = path
                    break
            else:
                own = os.path.join(OWN_MODELS, base + '_NOMINAL.step')
                parts = sorted(f for f in os.listdir(OWN_MODELS) if f.startswith(base + '_NOMINAL_'))
                if os.path.exists(own):
                    m.m_Filename = own
                elif parts:                             # a model in coloured parts, one file each
                    m.m_Filename = os.path.join(OWN_MODELS, parts[0])
                    for f in parts[1:]:
                        e = pcbnew.FP_3DMODEL()
                        e.m_Filename = os.path.join(OWN_MODELS, f)
                        e.m_Offset, e.m_Rotation, e.m_Scale = m.m_Offset, m.m_Rotation, m.m_Scale
                        extra.append(e)
    fp.Models().clear()
    for m in models + extra:
        fp.Models().push_back(m)


def place(fps, ref, x, y, rot=0):
    fp = fps.get(ref)
    if fp is not None:
        fp.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
        fp.SetOrientationDegrees(rot)


# The Supermini's pads, from the top, USB up (its footprint's frame: x right, y down from its centre):
# the edge rows as its schematic (DeepBlue Embedded's, 2024-10-08: H1, H2), 9veedz's footprint
# (github.com/9veedz/esp32s3supermini at 3fb5b0c, MIT) and the user's board agree; the underside
# pads at 9veedz's places, approximate until measured, by its labels (the schematic agrees on the
# set; the column 39-42/45-48 is cross-labelled there, and unused here)
SM_EDGE_L = ['GPIO43', 'GPIO44'] + ['GPIO%d' % n for n in range(1, 8)]   # TX, RX, 1-7
SM_EDGE_R = ['5V', 'GND', '3V3'] + ['GPIO%d' % n for n in range(13, 7, -1)]
SM_INNER = {14: (5.4, 8.2), 15: (5.5, 6.3), 16: (5.5, 4.5), 17: (5.5, 2.7), 18: (5.6, 0.9), 21: (5.6, -0.9),
            33: (5.6, -2.7), 34: (5.6, -4.5), 35: (3.0, 0.9), 36: (3.0, -0.9), 37: (3.0, -2.7), 38: (3.0, -4.6),
            39: (-5.8, 8.1), 40: (-5.8, 6.3), 41: (-5.7, 4.5), 42: (-5.7, 2.7), 45: (-5.75, 0.9),
            46: (-5.65, -0.9), 47: (-5.65, -2.7), 48: (-5.7, -4.4)}
SM_USB_LEGS = ((4.75, -10.7), (-4.75, -10.7), (4.75, -6.5), (-4.75, -6.5))   # the USB-C's legs (tools/hw_models.py)
EDGE_CLR = 0.5                        # no tracks this close to the board edge (KiCad's default; Freerouting
#                                       otherwise keeps only its track clearance from the outline)
SM_LAND_W, SM_LAND_OUT = 1.5, 1.3     # a castellation's land: its width, and how far it runs past the module's edge


def ref_at(fps, ref, dx, dy):
    """Put a part's reference beside it (dx, dy mm from its centre, upright), clear of its
    neighbours in a tight row."""
    fp = fps.get(ref)
    if fp is not None:
        r = fp.Reference()
        r.SetTextAngleDegrees(0)
        p = fp.GetPosition()
        r.SetPosition(pcbnew.VECTOR2I(p.x + MM(dx), p.y + MM(dy)))


def supermini(board, nets):
    """The Supermini soldered flat: each edge contact a land on the side the module lies on, from
    under it to past the module's edge (its castellation solders to it), with a plated hole at its
    full hole for an optional pin; its underside pads as plated holes under them (soldered from the
    other side); clearance holes for the USB-C's legs. Pads named and netted as the netlist's U1
    (nets: pad name -> NETINFO_ITEM)."""
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference('U1')
    fp.SetValue('ESP32-S3 SuperMini (NOMINAL footprint)')
    fp.SetFPID(pcbnew.LIB_ID('gbagate', 'ESP32-S3_SuperMini_Flat_NOMINAL'))
    board.Add(fp)
    cx = SM_X + SM_W / 2
    cy = SM_Y + SM_L / 2

    def hole(name, x, y, size, drill, plated=True):
        pad = pcbnew.PAD(fp)
        pad.SetNumber(name)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH if plated else pcbnew.PAD_ATTRIB_NPTH)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetSize(pcbnew.VECTOR2I(MM(size), MM(size)))
        pad.SetDrillSize(pcbnew.VECTOR2I(MM(drill), MM(drill)))
        pad.SetLayerSet(pcbnew.PAD.PTHMask() if plated else pcbnew.PAD.UnplatedHoleMask())
        pad.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
        fp.Add(pad)
        if name in nets:
            pad.SetNet(nets[name])
    for names, sx, out in ((SM_EDGE_L, cx - SM_ROW_DX / 2, -1), (SM_EDGE_R, cx + SM_ROW_DX / 2, 1)):
        for k, name in enumerate(names):
            y = SM_Y + SM_FIRST_PIN + k * SM_PITCH
            hole(name, sx, y, 1.7, 1.0)       # its full hole: takes a header pin, if one is wanted
            # the land for its castellation: from under its edge pad to 1.3 mm past the module's
            # edge, on the side the module lies on, so the iron heats it and solder climbs the half-hole
            land = pcbnew.PAD(fp)
            land.SetNumber(name)
            land.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            land.SetShape(pcbnew.PAD_SHAPE_RECTANGLE)
            x0, x1 = sorted((sx, cx + out * (SM_W / 2 + SM_LAND_OUT)))
            land.SetSize(pcbnew.VECTOR2I(MM(x1 - x0), MM(SM_LAND_W)))
            land.SetPosition(pcbnew.VECTOR2I(MM((x0 + x1) / 2), MM(y)))
            ls = pcbnew.LSET()
            for l in (pcbnew.F_Cu, pcbnew.F_Mask, pcbnew.F_Paste):
                ls.AddLayer(l)
            land.SetLayerSet(ls)
            fp.Add(land)
            if name in nets:
                land.SetNet(nets[name])
    for n, (fx, fy) in SM_INNER.items():
        hole('GPIO%d' % n, cx + fx, cy + fy, 1.2, 0.6)
    for fx, fy in SM_USB_LEGS:
        hole('', cx + fx, cy + fy, 1.6, 1.6, plated=False)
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
    rect(board, SM_X, y0, SM_X + SM_W, y1, pcbnew.B_Fab)
    rect(board, SM_X + 1, y1 - SM_ANT, SM_X + SM_W - 1, y1, pcbnew.Cmts_User, 0.1)
    text(board, 'ANTENNA', cx, y1 - SM_ANT / 2, pcbnew.Cmts_User, 0.8)
    text(board, 'U1 NOMINAL', cx, y0 + SM_L / 2, pcbnew.F_Fab, 1.0)
    text(board, 'USB-C', cx, y0 + 4.0, pcbnew.Cmts_User, 0.8)
    fp.Reference().SetPosition(pcbnew.VECTOR2I(MM(cx), MM(y0 + 8.0)))
    # the model runs from the USB end towards +y (up); here the antenna points down the board, so
    # it is turned 180 degrees about its first hole on the right-hand row (the left row's, turned)
    add_models(fp, 'ESP32-S3_SuperMini_Flat_NOMINAL',
              (cx + SM_ROW_DX / 2, -(SM_Y + SM_FIRST_PIN), 0), (0, 0, 180))
    # on the back (asked for 24 December 2026): turned over about its long axis, its parts facing
    # out into the case's recesses, its underside on the carrier's back; seen from the front its
    # rows swap sides (the 5V row on the left) and everything above is mirrored with it
    fp.Flip(pcbnew.VECTOR2I(MM(cx), MM(cy)), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    return fp


def rule_area(board, name, layers, box, tracks=True, vias=True, fill=True):
    x0, x1, y0, y1 = box
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(tracks)
    z.SetDoNotAllowVias(vias)
    z.SetDoNotAllowZoneFills(fill)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    ls = pcbnew.LSET()
    for l in layers:
        ls.AddLayer(l)
    z.SetLayerSet(ls)
    poly = z.Outline()
    poly.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        poly.Append(MM(x), MM(y))
    z.SetZoneName(name)
    board.Add(z)


def keepouts(board):
    """For routing. The module sits on the back: solder mask on solder mask is fine, so tracks and
    tented vias may run under its body, but nothing under its own exposed underside copper (its
    B+/B- pads; its castellations, underside GPIO pads and USB-C legs have their own pads and
    holes here). No tracks under the antenna nor within 6 mm of it in the cut-out past the module
    (tools/hw_models.py SM['antenna'], seen from the front mirrored: towards +x); the rest of the
    cut-out stays free of ground pour (ground_cut) but may carry tracks, leaving a corridor between
    the screen's 1x14 and the module."""
    cx, cy = SM_X + SM_W / 2, SM_Y + SM_L / 2
    for fx, fy in ((1.7, -9.8), (-1.8, -9.8)):           # B+, B- (9veedz), mirrored
        rule_area(board, 'no copper under the Supermini\'s battery pad', (pcbnew.B_Cu,),
                  (cx - fx - 1.3, cx - fx + 1.3, cy + fy - 1.3, cy + fy + 1.3))
    for box in ((0, BOARD_W, 0, EDGE_CLR), (0, BOARD_W, BOARD_H - EDGE_CLR, BOARD_H),
                (0, EDGE_CLR, 0, BOARD_H), (BOARD_W - EDGE_CLR, BOARD_W, 0, BOARD_H)):
        rule_area(board, 'no tracks by the board edge', (pcbnew.F_Cu, pcbnew.B_Cu), box, fill=False)
    ax0, ax1 = cx - 1.0, cx + 5.75                        # the antenna, across
    rule_area(board, 'no tracks under the antenna', (pcbnew.F_Cu, pcbnew.B_Cu),
              (ax0 - 0.75, ax1 + 0.75, cy + 9.53 - 0.75, SM_Y + SM_L))
    rule_area(board, 'no tracks within 6 mm of the antenna', (pcbnew.F_Cu, pcbnew.B_Cu),
              (max(CUT[0], ax0 - 6.0), min(CUT[1], ax1 + 6.0), SM_Y + SM_L, min(CUT[3], SM_Y + SM_L + 6.0)))


def cradl_markers(board, fps):
    """What the case (tools/cradl, doc/CRADL.md) needs that the 3D models do not say: the antenna's
    air pocket (case back_pocket: hw/sim/results/2026-12-24-back.json), the screen's window (its
    visible area: the touch panel's sensitive area lies inside it, so the case's frame round the window
    never presses where a press is read as a touch), and the openings for the plugs (CRADL_OPENING
    fields). The rule areas restrict nothing."""
    cx, cy = SM_X + SM_W / 2, SM_Y + SM_L / 2
    # back_pocket, in the board's frame: 20.4 mm across the module's centre, from 16.8 to 26.8 mm
    rule_area(board, 'CRADL pocket (antenna)', (pcbnew.B_Cu,), (cx - 10.2, cx + 10.2, 16.8, 26.8),
              tracks=False, vias=False, fill=False)
    # the MSP2807's visible area (LCDWiki's MSP2807_Size.pdf: 59.45 x 45.20, 8.45 from the card header's
    # edge, 2.40 in from the long sides); the touch panel's sensitive area (QD-TFT2803 spec: 58.60 x 44.20)
    # and the LCD's active area (57.60 x 43.20) lie inside it
    ax0, ax1, ay0, ay1 = 18.10, 77.55, 2.40, 47.60
    rule_area(board, 'CRADL window (screen)', (pcbnew.F_Cu,), (ax0, ax1, ay0, ay1),
              tracks=False, vias=False, fill=False)
    for ref, opening in (('U1', 'top 12.5x7 :metal'),             # its USB-C (a plug's overmold)
                         ('J1', 'bottom shape+0.5 :shell'),       # the GBA link plug: the socket's own outline
                         ('J6', 'top 29x3.2 :metal'),             # the screen's card slot (its model's)
                         ('J5', 'right 14x6')):                   # the Battle Chip board's cable
        fp = fps.get(ref) if ref != 'U1' else [f for f in board.GetFootprints() if f.GetReference() == 'U1'][0]
        if fp is not None:
            fp.SetField('CRADL_OPENING', opening)
            fp.GetField('CRADL_OPENING').SetVisible(False)   # data for the case, not silkscreen
    # the Supermini's dimensions are the user's working figures (23.5 x 18 mm, the USB-C 1.4 mm past
    # its end, its parts' heights from a render): a little more room round it until it is measured
    u1 = [f for f in board.GetFootprints() if f.GetReference() == 'U1'][0]
    u1.SetField('CRADL_TOLERANCE', 'x 0.3 y 0.5 z 0.4')
    u1.GetField('CRADL_TOLERANCE').SetVisible(False)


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
        library_models(fp, name)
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
    netmap = {}
    for name, nodes in nets:
        for ref, pin in nodes:
            if ref == 'U1':
                netmap[pin] = board.FindNet(name)
    supermini(board, netmap)
    ground_cut(board)
    keepouts(board)

    # the screen module on its 1x14 at the left short edge (pin 1, VCC, at the top); its model rides on it
    place(fps, 'J6', HDR_X, HDR_Y0)
    if fps.get('J6') is not None:
        add_models(fps['J6'], 'TouchPanel_2.8in_NOMINAL', (0, 0, SOCKET_H))
    rect(board, 0, 0, SCREEN_W, SCREEN_H, pcbnew.F_Fab)
    text(board, 'MSP2807 ABOVE (LCDWIKI DRAWING V1.0)', SCREEN_W / 2 + 8, 34.0, pcbnew.F_Fab, 1.0)
    sx0, sx1, sdepth, _ = SCREEN_SLOT
    rect(board, sx0, 0, sx1, sdepth, pcbnew.Cmts_User, 0.1)
    text(board, "SCREEN'S CARD SLOT (ABOVE, ESTIMATED)", (sx0 + sx1) / 2, sdepth / 2, pcbnew.Cmts_User, 0.7)

    # the screen's 4-pin card header in a 1x4 at the right edge, SD_CS (pin 1) at the top
    place(fps, 'J7', SCREEN_SD_HDR_X, (SCREEN_H - 3 * 2.54) / 2)

    # the link socket: GB-Link's footprint turned 180 (its mouth, -y in the footprint, down), the
    # mouth on the edge, centred
    fx_mid = (LINK_BODY[0] + LINK_BODY[1]) / 2
    place(fps, 'J1', LINK_X + fx_mid, LINK_Y0, 180)
    place(fps, 'D1', LINK_X, LINK_Y0 - 4.5)
    text(board, 'GBA LINK', LINK_X, BOARD_H - 1.0, pcbnew.F_Fab, 0.8)

    # the Battle Chip connector (fit J4 or J5) at the right edge; its decoupling and pull-ups in a
    # column beside J4, each level with the pin it serves (C2 and C1 at 3V3 and GND, R6-R8 at SDA,
    # SCL and EXP_INT)
    J4_X, J4_Y = 78.0, 8.0
    place(fps, 'J4', J4_X, J4_Y)
    place(fps, 'J5', 74.0, 44.0, 90)
    for k, ref in enumerate(('C2', 'C1', 'R6', 'R7', 'R8')):
        place(fps, ref, J4_X - 5.0, J4_Y + 2.54 * k)
        ref_at(fps, ref, -3.3, 0.0)
    # the link's series resistors in a row just inside the socket's TVS (D1), centred on the socket
    for k, ref in enumerate(('R1', 'R2', 'R3')):
        place(fps, ref, LINK_X + 3.0 * (k - 1), LINK_Y0 - 8.0, 90)
        ref_at(fps, ref, 0.0, -2.3)
    # the unused SO2/SO3 lines' pull-downs on the front, in the room the Supermini left there
    # (it is on the back), between its USB-C's legs and its underside pads
    for k, ref in enumerate(('R4', 'R5')):
        place(fps, ref, SM_X + SM_W / 2, SM_Y + 3.8 + 2.4 * k)
        ref_at(fps, ref, 0.0, 1.7 if k else -1.7)        # clear of the USB-C's leg holes either side
    # at the screen's 1x14, between it and the Supermini: the 5V bulk (C3) by pin 1, LCD_RST's
    # pull-up (R10) by pin 4; the backlight FET (Q1) and its gate pull-up (R9) just below the
    # antenna's ground cut-out, the nearest they can sit to pin 8 (LCD_BL)
    gap_x = (HDR_X + SOCKET_CRT + SM_X) / 2
    place(fps, 'C3', gap_x, HDR_Y0 + 1.6, 90)
    place(fps, 'R10', gap_x, HDR_Y0 + 3 * 2.54 - 1.8, 90)
    place(fps, 'Q1', gap_x, CUT[3] + 2.5)
    place(fps, 'R9', gap_x + 4.0, CUT[3] + 2.5, 90)
    ref_at(fps, 'D1', 3.5, 0.0)
    cradl_markers(board, fps)
    holes = dict(zip(('H1', 'H2', 'H3', 'H4'), SCREEN_HOLES))
    for ref, (x, y) in holes.items():
        place(fps, ref, x, y)
    text(board, 'DRAFT ON NOMINAL DIMENSIONS - NOT FOR FABRICATION', BOARD_W / 2, -3.0, pcbnew.Cmts_User, 1.0)

    checks = []
    bx0, bx1, by0, by1 = LINK_BODY
    lb = (LINK_X - (bx1 - bx0) / 2, LINK_X + (bx1 - bx0) / 2, LINK_Y0 - by1, LINK_Y0 - by0)
    checks.append(("the link socket's mouth on the bottom edge", abs(lb[3] - BOARD_H) < 1e-6, ''))
    j7 = fps['J7']
    pads = {p.GetNumber(): p.GetPosition() for p in j7.Pads()}
    checks.append(("the card header's 1x4 on the screen's row, SD_CS (pin 1) at the top",
                   abs(pcbnew.ToMM(pads['1'].x) - SCREEN_SD_HDR_X) < 1e-6 and pads['2'].y > pads['1'].y, ''))
    checks.append(("the Supermini's USB end at the top edge (%.1f mm in)" % SM_Y, SM_Y <= 0.5, ''))
    for ref, (hx, hy) in holes.items():
        boxes = [(SM_X, SM_X + SM_W, SM_Y, SM_Y + SM_L), lb,
                 (HDR_X - SOCKET_CRT, HDR_X + SOCKET_CRT, HDR_Y0 - SOCKET_CRT, HDR_Y0 + 13 * 2.54 + SOCKET_CRT)]
        clear = all(hx + HOLE_CRT <= b[0] or hx - HOLE_CRT >= b[1] or hy + HOLE_CRT <= b[2] or
                    hy - HOLE_CRT >= b[3] for b in boxes)
        checks.append(('%s clear of the Supermini, the link socket and the 1x14' % ref, clear, ''))
    checks.append(("the Supermini clear of the 1x14 socket (%.2f mm)" % (SM_X - (HDR_X + SOCKET_CRT)),
                   SM_X - (HDR_X + SOCKET_CRT) >= 0.5, ''))
    u1 = [f for f in board.GetFootprints() if f.GetReference() == 'U1'][0]
    checks.append(("the Supermini on the back, its 5V row on the left seen from the front",
                   u1.IsFlipped() and pcbnew.ToMM(u1.FindPadByNumber('5V').GetPosition().x) < SM_X + SM_W / 2, ''))
    pads_in_cut = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            px, py = pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)
            if fp.GetReference() != 'U1' and CUT[0] <= px <= CUT[1] and CUT[2] <= py <= CUT[3]:
                pads_in_cut.append('%s.%s' % (fp.GetReference(), p.GetNumber()))
    checks.append(("no other part's pads in the antenna's ground cut-out", not pads_in_cut, pads_in_cut))
    checks.append(("the board the screen module's outline (%g x %g)" % (BOARD_W, BOARD_H),
                   (BOARD_W, BOARD_H) == (SCREEN_W, SCREEN_H), ''))
    bad = 0
    for what, ok, detail in checks:
        print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '  %s' % (detail,)))
        bad += not ok
    pcbnew.SaveBoard(out, board)
    print('saved %s: %.1f x %.1f mm, %d footprints (U1 NOMINAL, its pads netted)'
          % (out, BOARD_W, BOARD_H, len(fps) + 1))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
