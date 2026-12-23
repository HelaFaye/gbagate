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


# ---- 2.8" ILI9341 / ST7789 touch module (parts.json touch_panel_28: nominal) ---------
PANEL = dict(
    L=86.0, W=50.0, T=1.6,            # PCB (MSP2807-style listings; another listing 81.7 x 50)
    lcd=(69.2, 50.0, 3.6), lcd_x=10.0, # the glass, frame and touch layer: length, width, height; from the header edge
    holes=3.0, hole_in=3.0,           # M3 corners (positions vary between sellers)
    hdr=14, sd=4, pitch=2.54, spacer=2.5, pin_below=6.0, hdr_in=2.5,
    sd_slot=(15.0, 14.5, 2.0), sd_x=71.0, sd_y=5.0,   # the micro SD slot under the PCB: along the length,
    #                                 across, height; at the far end (the card enters there), 5 mm in from
    #                                 one long edge (clear of the corner hole and the card header)
)


def panel():
    """The module on its male headers: origin at the 14-pin header's pin 1 (VCC), the header
    running in -y (down the footprint's column), the panel to the right; z = 0 at the spacer
    bottom (the socket's top)."""
    p = PANEL
    span = p['pitch'] * (p['hdr'] - 1)
    x0 = -p['hdr_in']
    y0 = -(p['W'] - span) / 2 - span                # the PCB's lower edge, the header centred on its short edge
    zb = p['spacer']
    pcb = cq.Workplane('XY').box(p['L'], p['W'], p['T'], centered=False).translate((x0, y0, zb))
    for hx, hy in ((p['hole_in'], p['hole_in']), (p['L'] - p['hole_in'], p['hole_in']),
                   (p['hole_in'], p['W'] - p['hole_in']), (p['L'] - p['hole_in'], p['W'] - p['hole_in'])):
        pcb = pcb.cut(cq.Workplane('XY').circle(p['holes'] / 2).extrude(p['T'] + 1)
                      .translate((x0 + hx, y0 + hy, zb - 0.5)))
    m = pcb
    ll, lw, lh = p['lcd']
    m = m.union(cq.Workplane('XY').box(ll, lw, lh, centered=False).translate((x0 + p['lcd_x'], y0, zb + p['T'])))

    def header(n, hx, ytop):
        h = cq.Workplane('XY').box(2.54, 2.54 * n, p['spacer'], centered=False).translate((hx - 1.27, ytop - 2.54 * n + 1.27, 0))
        for k in range(n):
            h = h.union(cq.Workplane('XY').box(0.64, 0.64, p['pin_below'] + p['spacer'] + p['T'] + 1.0)
                        .translate((hx, ytop - k * 2.54, (p['spacer'] + p['T'] + 1.0 - p['pin_below']) / 2)))
        return h
    m = m.union(header(p['hdr'], 0.0, 0.0))
    sd_span = p['pitch'] * (p['sd'] - 1)
    m = m.union(header(p['sd'], p['L'] - 2 * p['hdr_in'], y0 + (p['W'] + sd_span) / 2))
    sl, sw, sh = p['sd_slot']
    m = m.union(cq.Workplane('XY').box(sl, sw, sh, centered=False)
                .translate((x0 + p['sd_x'], y0 + p['sd_y'], zb - sh)))
    return m


# ---- the MGB link socket (Gekkio_Connector:GameBoy_LinkPort_MGB_Horizontal) ----------
LINK = dict(x=(-1.6, 6.5), y=(-3.1, 7.1), h=6.5, mouth=(5.5, 8.0, 4.0), pin_below=3.0)


def link_port():
    """An envelope on the footprint's fab outline (x -1.6..6.5, y -3.1..7.1 in the footprint,
    y down), its mouth at +x; height nominal. Origin at pad 1."""
    l = LINK
    x0, x1 = l['x']
    # footprint y down -> model y up
    ya, yb = -l['y'][1], -l['y'][0]
    m = cq.Workplane('XY').box(x1 - x0, yb - ya, l['h'], centered=False).translate((x0, ya, 0))
    mw, md, mh = l['mouth']
    m = m.cut(cq.Workplane('XY').box(md, mw, mh).translate((x1, (ya + yb) / 2, l['h'] / 2)))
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
