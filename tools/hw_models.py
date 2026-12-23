#!/usr/bin/env python3
"""hw_models.py -- 3D models (STEP) for the carriers' parts that no library publishes, made
from the NOMINAL dimensions in hw/parts/parts.json and the drafts. With CadQuery:

    python3 tools/hw_models.py [OUT_DIR]        # default hw/lib/gbagate/gbagate.3dshapes

Every model here is a placeholder envelope, not a drawing of the part: outlines, heights
and positions are nominal (sellers' listings, typical parts) until the part is measured
(doc/CARRIER.md, "Measuring a Supermini"; parts.json "measure"). Change the numbers below
when a measurement arrives and run this again. Each STEP's header date is fixed so a
rerun with the same numbers writes the same file.

Coordinates, as KiCad places a footprint's model: x right, y up (towards the footprint's
-y), z up from the board's top, in mm; origin at the footprint's origin (pin 1).
"""
import os
import re
import sys

import cadquery as cq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'hw', 'lib', 'gbagate', 'gbagate.3dshapes')

# ---- ESP32-S3 SuperMini (parts.json esp32s3_supermini: nominal) ----------------------
SM = dict(
    L=22.52, W=18.0, T=1.0,           # PCB (listing text; another unit measured 23.67 x 18.50)
    row_dx=15.24, pitch=2.54, pins=9, first=1.27,   # edge rows; first hole from the USB end
    spacer=2.5, pin_below=6.0, pin_above=1.5, pin=0.64,   # the male headers soldered to it
    usb=(8.94, 7.35, 3.26), usb_over=0.6,           # USB-C shell: width, length, height; past the end
    chip=(7.0, 7.0, 0.9), chip_y=11.0,              # ESP32-S3FH4R2, QFN56
    ant=(3.2, 1.6, 1.1), ant_in=1.5,                # ceramic chip antenna, from the far end
)


def supermini(spacer=None):
    """The module on its male headers, as it sits in the carrier's sockets: origin at the left
    row's first hole (nearest USB), z = 0 at the headers' spacer bottom (the sockets' top).
    spacer=0: soldered flat on the carrier, its pins through both boards."""
    s = dict(SM, spacer=SM['spacer'] if spacer is None else spacer)
    x0 = -(s['W'] - s['row_dx']) / 2               # the PCB's left edge from pin 1
    y0 = -s['first']                                # its USB end
    zb = s['spacer']                                # the PCB's underside
    m = cq.Workplane('XY').box(s['W'], s['L'], s['T'], centered=False).translate((x0, y0, zb))
    for dx in (0.0, s['row_dx']):
        if s['spacer'] > 0:
            m = m.union(cq.Workplane('XY').box(2.54, s['pitch'] * s['pins'], s['spacer'], centered=False)
                        .translate((dx - 1.27, -1.27, 0)))
        for k in range(s['pins']):
            m = m.union(cq.Workplane('XY').box(s['pin'], s['pin'], s['pin_below'] + s['spacer'] + s['T'] + s['pin_above'])
                        .translate((dx, k * s['pitch'], (s['spacer'] + s['T'] + s['pin_above'] - s['pin_below']) / 2)))
    top = zb + s['T']
    cx = x0 + s['W'] / 2
    uw, ul, uh = s['usb']
    m = m.union(cq.Workplane('XY').box(uw, ul, uh).translate((cx, y0 - s['usb_over'] + ul / 2, top + uh / 2)))
    cw, cl, ch = s['chip']
    m = m.union(cq.Workplane('XY').box(cw, cl, ch).translate((cx, y0 + s['chip_y'], top + ch / 2)))
    aw, al, ah = s['ant']
    m = m.union(cq.Workplane('XY').box(aw, al, ah).translate((cx, y0 + s['L'] - s['ant_in'], top + ah / 2)))
    return m


# ---- the 2.8" MSP2807 (ILI9341, resistive touch, SD slot): parts.json touch_panel_28 -----
# From LCDWiki's outline drawing (MSP2807_Size.pdf, LCM OUTLINE V1.0) and Akizuki's datasheet
# photo of the back (msp2807.pdf), in the landscape the carrier uses: the front up, the 14-pin
# header at the left short edge (VCC at the top), the card slot along the top. X from the left
# edge, Y down from the top edge, mm.
PANEL = dict(
    L=86.0, W=50.0, T=1.6,                    # PCB (drawing: 86.00 x 50.00, 1.60)
    hdr=14, sd=4, pitch=2.54,
    hdr_x=2.0,                                # the 14-pin row from the left edge (drawing: 2.00)
    sd_hdr_x=83.0,                            # the 4-pin card header's row (drawing: 3.00 from that edge)
    holes=((6.92, 3.0), (83.0, 3.0), (6.92, 47.0), (83.0, 47.0)), hole_d=3.2,   # drawing: 4x 3.20,
    #                                           44.00 and 76.08 apart, 3.00 from the edges they are near
    lcd=(10.4, 79.6, 4.0),                    # the LCD's X span (drawing: 69.20 long, 6.40 from the card
    #                                           header's edge) and its height over the PCB (5.60 total - 1.60)
    spacer=2.5, pin_below=6.0,                # its male headers (assumed: a 2.54 mm header's spacer)
    sd_slot=(33.0, 60.0, 18.0, 2.2),          # the card slot under the PCB: X span, depth from the top edge,
    #                                           height. ESTIMATED from the datasheet photo (a full-size SD slot,
    #                                           centred near X 46.7: drawing 39.33 from the card header's
    #                                           edge); height the drawing's 2.20 max for parts on the back
)


def panel():
    """The module on its male headers: origin at the 14-pin header's pin 1 (VCC), the header
    running in -y (down the footprint's column), the panel to the right; z = 0 at the spacer
    bottom (the socket's top)."""
    p = PANEL
    span = p['pitch'] * (p['hdr'] - 1)
    top = (p['W'] - span) / 2                       # pin 1's Y (drawing: 8.49)

    def at(X, Y):                                   # board X, Y -> model x, y
        return X - p['hdr_x'], top - Y
    zb = p['spacer']
    x0, y1 = at(0.0, 0.0)
    pcb = cq.Workplane('XY').box(p['L'], p['W'], p['T'], centered=False).translate((x0, y1 - p['W'], zb))
    for X, Y in p['holes']:
        hx, hy = at(X, Y)
        pcb = pcb.cut(cq.Workplane('XY').circle(p['hole_d'] / 2).extrude(p['T'] + 1).translate((hx, hy, zb - 0.5)))
    m = pcb
    lx0, lx1, lh = p['lcd']
    m = m.union(cq.Workplane('XY').box(lx1 - lx0, p['W'], lh, centered=False)
                .translate((at(lx0, 0)[0], y1 - p['W'], zb + p['T'])))

    def header(n, X, Ytop):
        hx, hy = at(X, Ytop)
        h = cq.Workplane('XY').box(2.54, 2.54 * n, p['spacer'], centered=False).translate((hx - 1.27, hy - 2.54 * n + 1.27, 0))
        for k in range(n):
            h = h.union(cq.Workplane('XY').box(0.64, 0.64, p['pin_below'] + p['spacer'] + p['T'] + 1.0)
                        .translate((hx, hy - k * 2.54, (p['spacer'] + p['T'] + 1.0 - p['pin_below']) / 2)))
        return h
    m = m.union(header(p['hdr'], p['hdr_x'], top))
    m = m.union(header(p['sd'], p['sd_hdr_x'], (p['W'] - p['pitch'] * (p['sd'] - 1)) / 2))
    sx0, sx1, sd, sh = p['sd_slot']
    m = m.union(cq.Workplane('XY').box(sx1 - sx0, sd, sh, centered=False)
                .translate((at(sx0, 0)[0], y1 - sd, zb - sh)))
    return m


# ---- the MGB link socket (Gekkio_Connector:GameBoy_LinkPort_MGB_Horizontal) ----------
# The body on the footprint's fab outline (Gekkio: x -1.6..6.5, y -3.1..7.1, the mouth at +x).
# The mouth from Andrew May's "GBA link port" (2001; Reiner Ziegler's archive,
# github.com/gb-archive/reinerziegler, GBA/GBAlinkport.pdf, "Dimensions"): an opening 9 mm wide
# and 5 mm tall with chamfered corners and a 3 mm key notch in one long side, a tongue 6 mm
# wide and 1.5 mm thick across its middle carrying the contacts (P5 P3 P1 on one face, P6 P4
# P2 on the other). The chamfers (1.5 mm) and the notch's depth (1.0 mm) are read off the
# drawing's grid; the body's height, the mouth's depth, which side the notch is on and how far
# in the tongue starts are not given: ESTIMATED until a socket is measured.
LINK = dict(x=(-1.6, 6.5), y=(-3.1, 7.1), pin_below=3.0,
            mouth_w=9.0, mouth_h=5.0, chamfer=1.5, notch_w=3.0, notch_h=1.0,   # Andrew May's drawing
            tongue_w=6.0, tongue_t=1.5,                                         # Andrew May's drawing
            wall=0.6, mouth_depth=6.0, tongue_in=1.0)                           # ESTIMATED


def link_port():
    """The socket, its mouth and tongue as drawn (see above); origin at pad 1, z = 0 on the PCB."""
    l = LINK
    x0, x1 = l['x']
    ya, yb = -l['y'][1], -l['y'][0]                 # footprint y down -> model y up
    yc = (ya + yb) / 2
    h = l['mouth_h'] + 2 * l['wall'] + l['notch_h']
    zc = l['wall'] + l['mouth_h'] / 2               # the mouth's centre above the PCB
    m = cq.Workplane('XY').box(x1 - x0, yb - ya, h, centered=False).translate((x0, ya, 0))
    w, t, c = l['mouth_w'] / 2, l['mouth_h'] / 2, l['chamfer']
    nw, nh = l['notch_w'] / 2, l['notch_h']
    # the opening in the YZ plane (y across, z up), the notch on the side away from the PCB
    pts = [(-w + c, -t), (w - c, -t), (w, -t + c), (w, t - c), (w - c, t), (nw, t), (nw, t + nh),
           (-nw, t + nh), (-nw, t), (-w + c, t), (-w, t - c), (-w, -t + c)]
    mouth = (cq.Workplane('YZ').polyline(pts).close().extrude(l['mouth_depth'])
             .translate((x1 - l['mouth_depth'], yc, zc)))
    m = m.cut(mouth)
    tongue = cq.Workplane('XY').box(l['mouth_depth'] - l['tongue_in'], l['tongue_w'], l['tongue_t'], centered=False) \
        .translate((x1 - l['mouth_depth'], yc - l['tongue_w'] / 2, zc - l['tongue_t'] / 2))
    m = m.union(tongue)
    for px, py in ((0, 0), (2, 0), (0, 2), (2, 2), (0, 4), (2, 4)):
        m = m.union(cq.Workplane('XY').box(0.6, 0.6, l['pin_below']).translate((px, -py, -l['pin_below'] / 2)))
    return m


# ---- GB-BRK-LINK-B, the link socket breakout (hw/lib/GB-BRK-LINK-B) ------------------
BRK = dict(W=30.0, H=35.0, T=1.6, hdr=(5.0, 10.85), port=(25.4, 15.2), spacer=2.5, pin_below=6.0,
           holes=((5, 5), (25, 5), (5, 30), (25, 30)), hole_d=3.2)


def breakout():
    """The breakout on its 1x6 male header, plugged into the carrier's socket: origin at the
    header's pin 1, the header running down the footprint (model -y); the board outline, holes,
    header and port positions from its .kicad_pcb (outline 30 x 35 mm; pin 1 at 5, 10.85; the
    port's pad 1 at 25.4, 15.2, its mouth at +x); the male header (spacer, pin length) assumed."""
    b = BRK
    hx, hy = b['hdr']
    zb = b['spacer']
    m = cq.Workplane('XY').box(b['W'], b['H'], b['T'], centered=False).translate((-hx, hy - b['H'], zb))
    for ux, uy in b['holes']:
        m = m.cut(cq.Workplane('XY').circle(b['hole_d'] / 2).extrude(b['T'] + 1).translate((ux - hx, hy - uy, zb - 0.5)))
    m = m.union(cq.Workplane('XY').box(2.54, 2.54 * 6, b['spacer'], centered=False).translate((-1.27, -2.54 * 5 - 1.27, 0)))
    for k in range(6):
        m = m.union(cq.Workplane('XY').box(0.64, 0.64, b['pin_below'] + b['spacer'] + b['T'] + 1.0)
                    .translate((0, -k * 2.54, (b['spacer'] + b['T'] + 1.0 - b['pin_below']) / 2)))
    px, py = b['port']
    m = m.union(link_port().translate((px - hx, hy - py, zb + b['T'])))
    return m


MODELS = {
    'GB-BRK-LINK-B_Plugged_NOMINAL': breakout,
    'ESP32-S3_SuperMini_NOMINAL': supermini,
    'ESP32-S3_SuperMini_Flat_NOMINAL': lambda: supermini(spacer=0.0),
    'TouchPanel_2.8in_NOMINAL': panel,
    'GameBoy_LinkPort_MGB_Horizontal_NOMINAL': link_port,
}


def main(argv):
    out = argv[0] if argv else OUT
    os.makedirs(out, exist_ok=True)
    for name, make in MODELS.items():
        path = os.path.join(out, name + '.step')
        shape = make()
        cq.exporters.export(shape, path)
        text = open(path).read()
        text = re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2026-12-23T00:00:00'", text, count=1)
        open(path, 'w').write(text)
        bb = shape.val().BoundingBox()
        print('%s.step: %.2f x %.2f x %.2f mm (z %.2f..%.2f)' % (name, bb.xlen, bb.ylen, bb.zlen, bb.zmin, bb.zmax))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
