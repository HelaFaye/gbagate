#!/usr/bin/env python3
"""hw_models.py -- 3D models (STEP) for the carriers' parts that no library publishes, made
from the NOMINAL dimensions in hw/parts/parts.json and the drafts. With CadQuery:

    python3 tools/hw_models.py [OUT_DIR]        # default hw/lib/gbagate/gbagate.3dshapes

Each model says where its numbers come from: drawings, published footprints and models,
sellers' photos, or NOMINAL guesses until the part is measured (doc/CARRIER.md; parts.json
"measure"). Change the numbers when a measurement arrives and run this again. A model in
several colours is several files, one colour each (<name>_<part>.step): with several in one
file the colours came out in a different order each run. Each STEP's header date is fixed, so
a rerun with the same numbers writes the same files.

Coordinates, as KiCad places a footprint's model: x right, y up (towards the footprint's
-y), z up from the board's top, in mm; origin at the footprint's origin (pin 1).
"""
import os
import re
import sys

import cadquery as cq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'hw', 'lib', 'gbagate', 'gbagate.3dshapes')

# Colours, one file each (see Coloured)
C = dict(pcb_blue=(0.10, 0.22, 0.52), pcb_black=(0.06, 0.06, 0.07), red=(0.80, 0.12, 0.10), pcb_red=(0.70, 0.10, 0.10), pcb_green=(0.08, 0.40, 0.18),
         black=(0.08, 0.08, 0.08), metal=(0.74, 0.74, 0.77), gold=(0.85, 0.66, 0.20),
         white=(0.92, 0.92, 0.90), tan=(0.72, 0.60, 0.42), glass=(0.03, 0.03, 0.05))


def box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane('XY').box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def cyl(x, y, z0, z1, d):
    return cq.Workplane('XY').circle(d / 2).extrude(z1 - z0).translate((x, y, z0))


def union(parts):
    m = None
    for p in parts:
        m = p if m is None else m.union(p)
    return m


# ---- ESP32-S3 SuperMini, HW-747 (parts.json esp32s3_supermini) -------------------------
# Places from the board's own design render (DeepBlue Embedded's ESP32-S3 Super Mini page, saved
# by the user 23 December 2026: a straight-down render of its PCB, 768 x 588 px). The render is
# scaled differently each way: 29.94 px/mm along the board (from the 2.54 mm pitch) and 30.41 px/mm
# across (from the rows' 15.24 mm), so outlines were measured by colour at those scales (about
# 0.05 mm a pixel). Checked against photos of the user's own board (the same layout); parts from
# the board's schematic (same page, dated 2024-10-08); the holes as in two published footprints
# that agree with both (MIT: github.com/9veedz/esp32s3supermini at 3fb5b0c, github.com/Olyveon/
# esp32s3sminiTHT at 2830f65):
#   - a black board 23.5 x 18 mm (the end holes 1.59 mm from each end; the render's width reads
#     17.85; 23.5 x 18 the user's working figures until measured), the USB-C (16-pin) 1.4 mm past its
#     end (the user's working figure; the render is cropped there), its twelve rear pins in a row at its inner end and its four shell legs;
#   - the edge rows 15.24 mm apart, nine holes each at 2.54 mm: TX, RX, GPIO 1-7 on the left,
#     5V, GND, 3V3, GPIO 13-8 on the right (from the top, USB up); each pin castellated: a hole, a
#     half-hole in the edge, a gold pad between;
#   - on the underside the twenty inner GPIOs are solid pads in three columns (9veedz's places,
#     approximate) and B+/B- square pads near the USB end;
#   - on top: RESET (right) and BOOT (left) dome switches (3 x 2 x 0.6 mm, metal lids, pads at
#     their ends) with the 2016 40 MHz crystal between them; two SOT-23-5s (ME6217C33 3.3 V
#     regulator, TP4054 charger), the upper along the board, the lower across it; the
#     ESP32-S3FH4R2 turned 45 degrees; the WS2812 (GPIO 48) by GPIO 10; a SOD-123 by GND and an
#     SOD-323 by GPIO 3; an inductor-sized part by the antenna's matching parts; the ANT-C3 ceramic
#     antenna (red, silver ends) across the far end off-centre towards the TX row; 0603/0402/0201
#     passives where the render shows them (its silkscreen labels are left out).
# Everything is in the footprints' frame (USB at -y, the TX row at -x) and moved to the model's:
# origin at the 5V hole, the 5V row at x 0, the TX row at x 15.24, the antenna end at +y.
SM = dict(
    W=18.0, L=23.5, T=1.0, usb_over=1.4,              # PCB; the USB shell past its end (the user's figure)
    rows=(7.62, 15.24), pitch=2.54,
    drill=1.0, pad=(1.5, 1.6),                        # a pin's pad: width, from its hole to the edge
    inner=((5.4, 8.2), (5.5, 6.3), (5.5, 4.5), (5.5, 2.7), (5.6, 0.9), (5.6, -0.9), (5.6, -2.7), (5.6, -4.5),
           (3.0, 0.9), (3.0, -0.9), (3.0, -2.7), (3.0, -4.6),
           (-5.8, 8.1), (-5.8, 6.3), (-5.7, 4.5), (-5.7, 2.7), (-5.75, 0.9), (-5.65, -0.9), (-5.65, -2.7), (-5.7, -4.4)),
    inner_pad=1.2, batt=((1.7, -9.7), (-1.8, -9.7)), batt_pad=1.7,
    usb_slots=((4.75, -10.7), (-4.75, -10.7), (4.75, -6.5), (-4.75, -6.5)),
    spacer=2.5, pin_below=6.0, pin_above=1.5, pin=0.64,   # the male headers, when socketed
    usb=(8.94, 11.75 - 5.47 + 1.4, 3.26),                 # USB-C: width (the standard's), length to its rear
    #                                                       (render: 5.47 from the centre), height
    usb_pins=(-5.1, (3.15, 2.38, 1.69, 1.19, 0.70, 0.21, -0.29, -0.75, -1.26, -1.77, -2.44, -3.21)),
    chip=(-0.06, 3.65, 7.0, 0.9, 45.0),                   # ESP32-S3FH4R2 (QFN56): centre, side, height, turned
    antenna=(-2.37, 10.58, 6.75, 2.1, 1.0, 0.45),         # ANT-C3: centre, length (across), width, height, ends
    switches=((4.43, -3.08), (-4.53, -3.08)),             # RESET, BOOT: 3 x 2 x 0.6 (across 4.2 with pads)
    # (footprint x, y, size x (across), size y (along), height, colour)
    parts=[(-0.99, -3.11, 2.0, 1.6, 0.5, 'metal'),      # 40 MHz crystal, 2016
           (-0.99, -3.11, 2.27, 1.9, 0.05, 'gold'),     #   its pads
           (4.80, -0.19, 1.6, 2.9, 1.1, 'black'),       # SOT-23-5, along (ME6217C33 or TP4054)
           (-5.15, -0.11, 2.9, 1.6, 1.1, 'black'),      # SOT-23-5, across (the other)
           (5.55, 6.19, 2.0, 2.0, 0.84, 'white'),       # WS2812 (GPIO 48)
           (5.96, -6.89, 1.6, 2.9, 1.1, 'black'),       # SOD-123 by GND
           (-6.05, 3.0, 1.25, 1.7, 0.9, 'black'),       # SOD-323 (BAT60) by GPIO 3
           (-5.45, 6.75, 1.5, 1.3, 0.9, 'black'),       # by the matching parts
           (5.9, -10.37, 0.8, 1.6, 0.45, 'black'),      # 0603 by BAT
           (-6.2, -10.38, 0.8, 1.6, 0.45, 'black'),     # 0603 by 48 (LED1)
           (3.95, 6.48, 0.8, 1.6, 0.45, 'black'),       # 0603 by the WS2812
           (-5.63, 5.29, 1.6, 0.8, 0.45, 'black'),      # 0603s either side of the matching part
           (-5.66, 8.12, 1.6, 0.8, 0.45, 'black'),
           (5.7, 1.96, 1.6, 0.8, 0.45, 'tan'),          # 0603 above the upper SOT-23
           (0.15, -1.67, 1.4, 0.6, 0.45, 'tan'),        # 0603 left of the chip
           (-5.9, -8.5, 1.0, 0.5, 0.35, 'black'),       # four 0402s by TX/RX
           (-5.9, -7.45, 1.0, 0.5, 0.35, 'black'),
           (-5.9, -6.45, 1.0, 0.5, 0.35, 'black'),
           (-5.9, -5.38, 1.0, 0.5, 0.35, 'black'),
           (5.7, -8.9, 1.0, 0.5, 0.35, 'tan'),
           (2.39, -0.9, 1.0, 0.5, 0.35, 'tan'), (2.39, -1.66, 1.0, 0.5, 0.35, 'tan'),
           (-2.27, -1.6, 1.0, 0.5, 0.35, 'tan'), (-2.28, -0.9, 1.0, 0.5, 0.35, 'tan'),
           (-3.2, 0.0, 0.5, 1.0, 0.35, 'tan'), (1.05, -3.66, 1.0, 0.5, 0.35, 'tan'), (1.05, -2.89, 1.0, 0.5, 0.35, 'tan'),
           (2.72, -0.05, 0.5, 1.0, 0.35, 'tan'), (1.27, -1.6, 0.7, 0.4, 0.3, 'tan'),
           (-3.05, -1.57, 0.7, 0.4, 0.3, 'tan'), (-3.05, -0.91, 0.7, 0.4, 0.3, 'tan'),
           (5.85, 2.86, 1.0, 0.5, 0.35, 'tan'), (5.75, 4.12, 1.0, 0.5, 0.35, 'tan'),
           (2.5, 7.47, 0.5, 1.0, 0.35, 'tan'), (-5.07, 2.45, 0.5, 1.0, 0.35, 'tan'),
           (-4.0, 6.7, 0.5, 1.0, 0.35, 'tan'), (-4.0, 8.1, 0.5, 1.0, 0.35, 'tan'),
           (-3.15, 6.96, 0.5, 1.0, 0.35, 'tan'),
           # pads: the SOT-23s' legs, the USB-C's shell legs
           (3.55, -1.14, 0.6, 0.5, 0.05, 'gold'), (3.55, -0.21, 0.6, 0.5, 0.05, 'gold'), (3.55, 0.81, 0.6, 0.5, 0.05, 'gold'),
           (6.05, -0.79, 0.6, 0.5, 0.05, 'gold'), (6.05, 0.81, 0.6, 0.5, 0.05, 'gold'),
           (-4.18, -1.39, 0.5, 0.6, 0.05, 'gold'), (-5.15, -1.39, 0.5, 0.6, 0.05, 'gold'), (-6.08, -1.34, 0.5, 0.6, 0.05, 'gold'),
           (-6.08, 1.13, 0.5, 0.6, 0.05, 'gold'), (-4.60, 1.19, 0.5, 0.6, 0.05, 'gold'),
           (4.72, -10.71, 0.5, 1.6, 0.05, 'gold'), (4.72, -6.54, 0.5, 2.1, 0.05, 'gold'),
           (-4.80, -10.70, 0.5, 1.4, 0.05, 'gold'), (-4.80, -6.49, 0.5, 1.8, 0.05, 'gold')],
    dot=(6.75, 11.2, 0.5),                                # the round pad by GPIO 8
)


def sm_xy(fx, fy):
    """A point of the footprints' frame in the model's."""
    return SM['rows'][0] - fx, fy + 4 * SM['pitch']


def supermini(spacer=None):
    """The module, as {part: (solid, colour)}: on its male headers (z = 0 at the spacers' bottom,
    the sockets' top), or soldered flat (spacer=0: its pins through both boards)."""
    s = dict(SM, spacer=SM['spacer'] if spacer is None else spacer)
    zb = s['spacer']
    zt = zb + s['T']
    W, L = s['W'], s['L']
    x0, y0 = sm_xy(W / 2, -L / 2)                     # the outline in the model's frame
    x1, y1 = sm_xy(-W / 2, L / 2)
    pcb = box(x0, x1, y0, y1, zb, zt)
    rows = [(fx, (k - 4) * s['pitch']) for fx in (s['rows'][0], -s['rows'][0]) for k in range(9)]
    holes = [sm_xy(*h) for h in rows]
    gold = []
    pw, pl = s['pad']
    for (fx, fy), (x, y) in zip(rows, holes):
        edge = x0 if fx > 0 else x1                    # the edge nearest this row, in the model's x
        pcb = pcb.cut(cyl(x, y, zb - 1, zt + 1, s['drill'])).cut(cyl(edge, y, zb - 1, zt + 1, s['drill']))
        xa, xb = sorted((x, edge))
        for z0, z1 in ((zt, zt + 0.035), (zb - 0.035, zb)):
            ring = cyl(x, y, z0, z1, s['drill'] + 0.5).union(box(xa, xb, y - pw / 2, y + pw / 2, z0, z1))
            gold.append(ring.cut(cyl(x, y, z0 - 1, z1 + 1, s['drill'])).cut(cyl(edge, y, z0 - 1, z1 + 1, s['drill'])))
        # the plating of the hole and of the half-hole
        for cx in (x, edge):
            gold.append(cyl(cx, y, zb, zt, s['drill'] + 0.06).cut(cyl(cx, y, zb - 1, zt + 1, s['drill']))
                        .intersect(box(x0, x1, y0, y1, zb - 1, zt + 1)))
    for fx, fy in s['inner']:
        x, y = sm_xy(fx, fy)
        gold.append(cyl(x, y, zb - 0.035, zb, s['inner_pad']))
    for fx, fy in s['batt']:
        x, y = sm_xy(fx, fy)
        bp = s['batt_pad'] / 2
        gold.append(box(x - bp, x + bp, y - bp, y + bp, zb - 0.035, zb))
    for fx, fy in s['usb_slots']:
        x, y = sm_xy(fx, fy)
        gold.append(box(x - 0.5, x + 0.5, y - 0.9, y + 0.9, zb - 0.035, zb))
    dx, dy, dd = s['dot']
    x, y = sm_xy(dx, dy)
    gold.append(cyl(x, y, zt, zt + 0.035, dd))
    black, metal, white, tan, red = [], [], [], [], []
    # the headers when socketed; soldered flat, no pins: its castellations solder to the carrier
    if zb > 0:
        for x, y in holes:
            gold.append(box(x - s['pin'] / 2, x + s['pin'] / 2, y - s['pin'] / 2, y + s['pin'] / 2,
                            -s['pin_below'], zt + s['pin_above']))
        for fx in (s['rows'][0], -s['rows'][0]):
            x, ya = sm_xy(fx, -4 * s['pitch'])
            black.append(box(x - 1.27, x + 1.27, ya - 1.27, ya - 1.27 + 9 * s['pitch'], 0, zb))
    # USB-C: a rounded shell, open at its end, a tongue inside
    uw, ul, uh = s['usb']
    ux, uy0 = sm_xy(0.0, -L / 2 - s['usb_over'])
    shell = (cq.Workplane('XZ').rect(uw, uh).extrude(-ul).edges('|Y').fillet(uh / 2 - 0.01)
             .translate((ux, uy0, zt + uh / 2)))
    mouth = (cq.Workplane('XZ').rect(uw - 0.6, uh - 0.6).extrude(-(ul - 1.0)).edges('|Y').fillet(uh / 2 - 0.31)
             .translate((ux, uy0 - 0.01, zt + uh / 2)))
    metal.append(shell.cut(mouth))
    black.append(box(ux - 3.3, ux + 3.3, uy0 + 0.8, uy0 + ul - 1.0, zt + uh / 2 - 0.35, zt + uh / 2 + 0.35))
    # the chip, turned
    cx, cy, cs, ch, ca = s['chip']
    x, y = sm_xy(cx, cy)
    black.append(cq.Workplane('XY').rect(cs, cs).extrude(ch).rotate((0, 0, 0), (0, 0, 1), ca).translate((x, y, zt)))
    # its 56 pads (14 a side at 0.4 mm), just outside the body, as the render shows them
    ring = []
    for k in range(14):
        t = (k - 6.5) * 0.4
        for px, py in ((t, cs / 2 + 0.25), (t, -cs / 2 - 0.25), (cs / 2 + 0.25, t), (-cs / 2 - 0.25, t)):
            ring.append(box(px - 0.1, px + 0.1, py - 0.1, py + 0.1, zt, zt + 0.05))
    gold.append(union(ring).rotate((0, 0, 0), (0, 0, 1), ca).translate((x, y, 0)))
    # the antenna: red, silver ends
    ax, ay, al, aw, ah, ae = s['antenna']
    x, y = sm_xy(ax, ay)
    red.append(box(x - al / 2 + ae, x + al / 2 - ae, y - aw / 2, y + aw / 2, zt, zt + ah))
    for e in (-1, 1):
        metal.append(box(x + e * al / 2 - (ae if e > 0 else 0), x + e * al / 2 + (0 if e > 0 else ae),
                         y - aw / 2, y + aw / 2, zt, zt + ah))
    # the USB-C's rear pins
    py, pxs = s['usb_pins']
    for px in pxs:
        x, y = sm_xy(px, py)
        gold.append(box(x - 0.15, x + 0.15, y - 0.25, y + 0.25, zt, zt + 0.05))
    # the dome switches: a metal lid, pads at its ends, a dimple
    for fx, fy in s['switches']:
        x, y = sm_xy(fx, fy)
        metal.append(box(x - 1.5, x + 1.5, y - 1.0, y + 1.0, zt, zt + 0.6))
        for e in (-1, 1):
            gold.append(box(x + e * 1.9 - 0.2, x + e * 1.9 + 0.2, y - 0.95, y + 0.95, zt, zt + 0.05))
        black.append(cyl(x, y, zt + 0.6, zt + 0.62, 0.4))
    groups = {'black': black, 'metal': metal, 'white': white, 'tan': tan, 'red': red, 'gold': gold}
    for fx, fy, sx, sy, h, col in s['parts']:
        x, y = sm_xy(fx, fy)
        groups[col].append(box(x - sx / 2, x + sx / 2, y - sy / 2, y + sy / 2, zt, zt + h))
    out = {'pcb': (pcb, C['pcb_black']), 'gold': (union(gold), C['gold'])}
    groups.pop('gold')
    for col, items in groups.items():
        if items:
            out[col] = (union(items), C[col])
    return out


# ---- the 2.8" MSP2807 (ILI9341, resistive touch, SD slot): parts.json touch_panel_28 -----
# From LCDWiki's outline drawing (MSP2807_Size.pdf, LCM OUTLINE V1.0, drawn 2026-04-03: the PCB,
# the LCD stack, the visible and active areas, the back with the card slot, measured off it at
# 15 px/mm), the panel's own specification (QD-TFT2803 v1.1, Fig. 1: the backlight 50.00 x 69.20,
# the touch panel 49.60 x 68.80, 0.20 in, the active area 2.90 from the end away from the FPC)
# and a photo of the back; in the landscape the carrier uses: the front up, the 14-pin header at
# the left short edge (VCC at the top), the card slot along the top. X from the left edge, Y down
# from the top edge, mm.
PANEL = dict(
    L=86.0, W=50.0, T=1.6,                    # PCB (drawing: 86.00 x 50.00, 1.60)
    hdr=14, sd=4, pitch=2.54,
    hdr_x=2.0,                                # the 14-pin row from the left edge (drawing: 2.00)
    sd_hdr_x=83.0,                            # the 4-pin card header's row (drawing: 3.00 from that edge)
    holes=((6.92, 3.0), (83.0, 3.0), (6.92, 47.0), (83.0, 47.0)), hole_d=3.2, hole_pad=4.7,   # drawing
    lcd=(10.4, 79.6),                         # the LCD's X span (drawing: 69.20, 6.40 from the card header's edge)
    tape=0.50, lcd_t=2.30, tp_t=1.20,         # its stack over the PCB (drawing: back tape 0.50, LCD 2.30, touch
    #                                           panel 1.20: 5.60 in all with the PCB's 1.60)
    tp_inset=0.20,                            # the touch panel within the backlight (spec: 49.60 x 68.80 of 50 x 69.20)
    visible=(18.10, 77.55, 2.40, 47.60),      # the visible area, X and Y (drawing: 59.45 x 45.20, 8.45 from the
    #                                           card header's edge, 2.40 in from the long sides): the bezel round it
    active=(19.1, 76.7, 3.4, 46.6),           # the active area (drawing: 57.60 x 43.20, 9.30 from the card header's
    #                                           edge, i.e. 2.90 from the LCD's end and 8.70 from its FPC end; 3.40
    #                                           in from the long sides)
    spacer=2.5, pin_below=6.0,                # its male headers (assumed: a 2.54 mm header's spacer)
    sd_slot=dict(x=(31.7, 58.6), y=(0.93, 19.93), h=2.8, sheet=0.2, base=3.0,
                 arm=(58.6, 61.1, 0.93, 4.13), contacts=9),
    #                                           the full-size SD slot under the PCB, its mouth along the top edge:
    #                                           X span and Y from the mouth to its back (the drawing's back view,
    #                                           measured: 26.9 x 19.0, the mouth 0.93 in from the edge), its eject
    #                                           arm's step by the mouth, 9 contacts at the back. Height ESTIMATED
    #                                           2.8: a full-size card is 2.10 thick and its sockets 2.8-3.0 (the
    #                                           drawing's 2.20 max for the back's SMD parts cannot hold one)
    ics=((16.0, 12.0, 5.0, 4.4, 1.1), (24.0, 30.0, 6.5, 3.5, 1.6)),   # NOMINAL: XPT2046 (TSSOP-16), regulator
)


def panel():
    """The module on its male headers, as {part: (solid, colour)}: origin at the 14-pin header's
    pin 1 (VCC), the header running in -y (down the footprint's column), the panel to the right;
    z = 0 at the spacer bottom (the socket's top)."""
    p = PANEL
    span = p['pitch'] * (p['hdr'] - 1)
    top = (p['W'] - span) / 2                       # pin 1's Y (drawing: 8.49)

    def at(X, Y):                                   # board X, Y -> model x, y
        return X - p['hdr_x'], top - Y
    zb = p['spacer']
    zt = zb + p['T']
    x0, y1 = at(0.0, 0.0)
    pcb = box(x0, x0 + p['L'], y1 - p['W'], y1, zb, zt)
    gold = []
    for X, Y in p['holes']:
        hx, hy = at(X, Y)
        pcb = pcb.cut(cyl(hx, hy, zb - 1, zt + 1, p['hole_d']))
        for z in (zt, zb - 0.035):
            gold.append(cyl(hx, hy, z, z + 0.035, p['hole_pad']).cut(cyl(hx, hy, z - 1, z + 1, p['hole_d'])))
    lx0, lx1 = p['lcd']
    z_tape, z_lcd = zt + p['tape'], zt + p['tape'] + p['lcd_t']
    z_tp = z_lcd + p['tp_t']
    black, metal = [], []
    # the stack: the back tape, the LCD (backlight and glass), the touch panel 0.20 in, its bezel a
    # black print on top round the visible area
    black.append(box(at(lx0, 0)[0], at(lx1, 0)[0], y1 - p['W'], y1, zt, z_tape))
    frame = box(at(lx0, 0)[0], at(lx1, 0)[0], y1 - p['W'], y1, z_tape, z_lcd)
    ti = p['tp_inset']
    tp = box(at(lx0 + ti, 0)[0], at(lx1 - ti, 0)[0], y1 - p['W'] + ti, y1 - ti, z_lcd, z_tp)
    vx0, vx1, vy0, vy1 = p['visible']
    visible = box(at(vx0, 0)[0], at(vx1, 0)[0], at(0, vy1)[1], at(0, vy0)[1], z_tp - 0.05, z_tp + 0.01)
    bezel = box(at(lx0 + ti, 0)[0], at(lx1 - ti, 0)[0], y1 - p['W'] + ti, y1 - ti, z_tp - 0.05, z_tp).cut(visible)
    black.append(bezel)
    glass = tp.cut(bezel)                            # the touch panel's glass, the bezel printed into its top

    def header(n, X, Ytop):
        hx, hy = at(X, Ytop)
        black.append(box(hx - 1.27, hx + 1.27, hy - 2.54 * n + 1.27, hy + 1.27, 0, zb))
        for k in range(n):
            gold.append(box(hx - 0.32, hx + 0.32, hy - k * 2.54 - 0.32, hy - k * 2.54 + 0.32,
                            -p['pin_below'], zt + 1.0))
    header(p['hdr'], p['hdr_x'], top)
    header(p['sd'], p['sd_hdr_x'], (p['W'] - p['pitch'] * (p['sd'] - 1)) / 2)
    sl = p['sd_slot']
    (sx0, sx1), (sy0, sy1), sh, st = sl['x'], sl['y'], sl['h'], sl['sheet']
    zf_ = zb - sh                                    # the slot's far face (under the PCB: the outside)

    def bx(X0, X1, Y0, Y1, z0, z1):
        (xa, ya), (xb_, yb) = at(X0, Y0), at(X1, Y1)
        return box(min(xa, xb_), max(xa, xb_), min(ya, yb), max(ya, yb), z0, z1)
    # the metal shell: the far sheet over the card and its two sides, open at the mouth for the card; the
    # eject arm's step beside the mouth
    metal.append(bx(sx0, sx1, sy0, sy1, zf_, zf_ + st))
    metal.append(bx(sx0, sx0 + st, sy0, sy1, zf_, zb))
    metal.append(bx(sx1 - st, sx1, sy0, sy1, zf_, zb))
    ax0_, ax1_, ay0_, ay1_ = sl['arm']
    metal.append(bx(ax0_, ax1_, ay0_, ay1_, zf_, zb))
    # the plastic: its back block and a floor against the PCB, the card's room between floor and sheet
    black.append(bx(sx0 + st, sx1 - st, sy1 - sl['base'], sy1, zf_ + st, zb))
    black.append(bx(sx0 + st, sx1 - st, sy0, sy1 - sl['base'], zb - 0.3, zb))
    # the contacts: tails out of the back onto their pads
    n = sl['contacts']
    pitch = (sx1 - sx0 - 4.0) / (n - 1)
    for k in range(n):
        cx_ = sx0 + 2.0 + k * pitch
        gold.append(bx(cx_ - 0.4, cx_ + 0.4, sy1, sy1 + 1.2, zb - 0.15, zb))
    for X, Y, sx, sy, h in p['ics']:
        cx, cy = at(X, Y)
        black.append(box(cx - sx / 2, cx + sx / 2, cy - sy / 2, cy + sy / 2, zb - h, zb))
    return {'pcb': (pcb, C['pcb_red']), 'lcd': (frame, C['white']), 'glass': (glass, C['glass']),
            'black': (union(black), C['black']), 'metal': (union(metal), C['metal']), 'gold': (union(gold), C['gold'])}


# ---- the GBA link socket: GB-Link's model, refined -------------------------------------
# GB-Link's footprint and model (GB-Link/GB-Link-USB-DIY at 863308130fbf8d8bdd4a45ba7dfd8e4bc11b35b8,
# libraries/gba_linkport Libraries/gba_linkport-Body.step, by fairy0715; MIT, the licence in
# hw/lib/third_party/gblink_diy/LICENSE), pinned as published in hw/lib/third_party/gblink_diy.
# Their model is the socket's outer form, solid at the front. The refined version here (a derived
# work under the same MIT licence) only takes material away from it and splits what is left by
# colour; nothing is added. From sellers' photos (shared 23 December 2026, read allowing for
# their perspective) and Andrew May's "GBA link port" drawing (2001; github.com/gb-archive/
# reinerziegler, GBA/GBAlinkport.pdf):
#   - the shell is sheet metal, as thick as their legs (0.4 mm), over a black plastic body: the
#     split follows their own outline, 0.4 mm in; the plastic block at the back standing on the
#     board, and the pins, as in their model;
#   - the opening is the sheet's whole inside (their outline 0.4 mm in: 9.6 x 5.4 mm, the ridge's
#     channel above it), with no plastic frame: only the sheet's thin edge shows at the front, as
#     in the photos; Andrew May's 9 x 5 mm opening with its 3 mm notch agrees within half a
#     millimetre. The tongue (6 x 1.5 mm, their material) stands in it, its front set back;
#   - at the back the plastic stands out of the shell, as in the rear photo;
#   - each side wall has a C-shaped latch slot (leaving the spring tab) and a round dimple;
#   - the back shows three contact blades in slots in the plastic.
# The recess's and opening's depths, the tongue's setback, the slots and the dimples are
# ESTIMATED. Coordinates as GB-Link's footprint places its model (rotated 180 degrees, moved 2 mm
# in x), baked in: the files sit at the footprint's origin.
GBL_STEP = os.path.join(ROOT, 'hw', 'lib', 'third_party', 'gblink_diy', 'gba_linkport.3dshapes', 'gba_linkport.step')
LINK = dict(cx=2.0, front=7.2, back=-0.9, base=0.8, side=(-3.2, 7.2),   # their body (model frame, y up)
            block=(-2.1, 6.1, 4.5),                                     # their plastic block: x span, its front y
            sheet=0.4,                                                  # their legs' thickness
            mouth_w=9.0, mouth_h=5.0, chamfer=1.5, notch_w=3.0, notch_h=1.0,   # Andrew May's drawing
            tongue_w=6.0, tongue_t=1.5,                                         # Andrew May's drawing
            floor=0.6, mouth_depth=6.0, tongue_in=1.2, contact=(1.0, 0.08),            # ESTIMATED
            shell_back=0.8,                                                     # ESTIMATED: plastic out of the back
            latch=(2.2, 1.8, 1.2, 0.3), dimple=(0.9, 0.15, 3.0),               # ESTIMATED
            rear_slot=(1.2, 2.2, 0.6, 0.1))                                     # ESTIMATED: w, h, depth, gold floor
LINK_COLOURS = {'shell': (0.58, 0.58, 0.60), 'body': (0.08, 0.08, 0.08), 'gold': (0.85, 0.66, 0.20)}


def link_port_parts():
    """GB-Link's socket refined, as {part: solid}: their solid with the details cut away, split
    into shell, plastic and gold."""
    l = LINK
    gbl = cq.importers.importStep(GBL_STEP).rotate((0, 0, 0), (0, 0, 1), -180).translate((2, 0, 0))
    fy, by = l['front'], l['back']
    length = fy - by
    zc = l['base'] + l['floor'] + l['mouth_h'] / 2                # the mouth's centre above the PCB
    w, t, c = l['mouth_w'] / 2, l['mouth_h'] / 2, l['chamfer']
    nw, nh = l['notch_w'] / 2, l['notch_h']
    tw, tt = l['tongue_w'] / 2, l['tongue_t'] / 2
    pts = [(-w, -t), (w, -t), (w, t - c), (w - c, t), (nw, t), (nw, t + nh), (-nw, t + nh), (-nw, t),
           (-w + c, t), (-w, t - c)]

    def prism(points, depth, at=0.0):                 # back from `at` behind the front face, along -y
        return cq.Workplane('XZ').polyline(points).close().extrude(depth).translate((l['cx'], fy + 0.01 - at, zc))

    def box(x0, x1, y0, y1, z0, z1):
        return cq.Workplane('XY').box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))
    # their outline at the front, and the sheet's inside: 0.4 mm in from it
    front = gbl.intersect(box(-20, 20, fy - 0.3, fy - 0.2, -20, 20)).faces('>Y').val()
    inner = front.outerWire().offset2D(-l['sheet'], 'intersection')[0]
    inside = cq.Workplane('XY').add(cq.Solid.extrudeLinear(cq.Face.makeFromWires(inner), cq.Vector(0, -(length + 2), 0))
                                    .translate(cq.Vector(0, 1.2 - 0.25, 0)))
    # the cuts: the opening (the sheet's inside) around the tongue, the tongue's setback
    tongue = [(-tw, -tt), (tw, -tt), (tw, tt), (-tw, tt)]
    mouth = inside.intersect(box(-20, 20, fy - l['mouth_depth'], fy + 1, -20, 20))
    cut = mouth.cut(prism(tongue, l['mouth_depth'])).union(prism(tongue, l['tongue_in']))
    ll, lh, lf, lw = l['latch']
    yl0, yl1 = fy - lf - ll, fy - lf
    for x0, x1 in ((l['side'][0] - 0.05, l['side'][0] + l['sheet'] + 0.05), (l['side'][1] - l['sheet'] - 0.05, l['side'][1] + 0.05)):
        cut = cut.union(box(x0, x1, yl1 - lw, yl1, zc - lh / 2, zc + lh / 2))         # the C, open to the back
        cut = cut.union(box(x0, x1, yl0, yl1, zc + lh / 2 - lw, zc + lh / 2))
        cut = cut.union(box(x0, x1, yl0, yl1, zc - lh / 2, zc - lh / 2 + lw))
    dd, dh, dy = l['dimple']
    for x, d in ((l['side'][0], 1), (l['side'][1], -1)):
        cut = cut.union(cq.Workplane('YZ').circle(dd / 2).extrude(dh * d).translate((x, dy, zc)))
    sw, shh, sd, sg = l['rear_slot']
    slots = None
    for k in (-1, 0, 1):
        sl = box(l['cx'] + 2.0 * k - sw / 2, l['cx'] + 2.0 * k + sw / 2, by - 0.05, by + sd, zc, zc + shh)
        slots = sl if slots is None else slots.union(sl)
    cut = cut.union(slots)
    solid = gbl.cut(cut)
    # the split: plastic inside the sheet and the block at the back; gold the contacts and pins
    bx0, bx1, byf = l['block']
    pins = box(bx0, bx1, by - 0.1, byf, -5, 0)
    plastic = solid.intersect(inside.union(box(bx0, bx1, by - 0.1, byf, 0, l['base'] + 0.01))).cut(pins)
    shell = solid.cut(inside).cut(box(bx0, bx1, by - 0.1, byf, -5, l['base'] + 0.01)) \
        .cut(box(-20, 20, by - 0.1, by + l['shell_back'], l['base'] + 0.01, 20))     # the plastic out of the back
    cw, cd = l['contact']
    clen = l['mouth_depth'] - l['tongue_in'] - 0.6
    areas = None
    for k in (-1, 0, 1):
        for face in (1, -1):
            a = box(l['cx'] + 2.0 * k - cw / 2, l['cx'] + 2.0 * k + cw / 2, fy - l['tongue_in'] - 0.3 - clen,
                    fy - l['tongue_in'] - 0.3, zc + face * tt - (cd if face > 0 else 0), zc + face * tt + (0 if face > 0 else cd))
            areas = a if areas is None else areas.union(a)
        f = box(l['cx'] + 2.0 * k - sw / 2, l['cx'] + 2.0 * k + sw / 2, by + sd, by + sd + sg, zc, zc + shh)
        areas = areas.union(f)                                       # the blades at the slots' floors
    gold = plastic.intersect(areas).union(solid.intersect(pins))
    return {'shell': shell, 'body': plastic.cut(areas), 'gold': gold}


class Coloured:
    """A part with one colour, written as a STEP with OpenCASCADE's document writer. A file holds
    one coloured part: with several, both CadQuery's assembly export and this writer listed the
    colours in an order that changed from run to run, so the files did not repeat; a footprint
    takes the parts as separate models."""
    def __init__(self, parts):
        self.parts = parts                          # [(name, cq.Workplane, (r, g, b))]: one

    def bbox(self):
        return cq.Compound.makeCompound([w.val() for _, w, _ in self.parts]).BoundingBox()

    def write(self, path):
        from OCP.TDocStd import TDocStd_Document
        from OCP.TCollection import TCollection_ExtendedString, TCollection_AsciiString
        from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorSurf
        from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TDataStd import TDataStd_Name
        doc = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
        shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
        for name, w, (r, g, b) in self.parts:
            # always a compound: a lone solid got a colour 'by context', which KiCad does not read
            label = shapes.AddShape(cq.Compound.makeCompound(w.vals()).wrapped, False)
            TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
            colours.SetColor(label, Quantity_Color(r, g, b, Quantity_TOC_sRGB), XCAFDoc_ColorSurf)
        writer = STEPCAFControl_Writer()
        writer.SetColorMode(True)
        writer.SetNameMode(True)
        writer.Transfer(doc, STEPControl_AsIs)
        writer.Write(path)


def link_port_part(name):
    """One of the socket's parts, coloured, as its own file."""
    return lambda: Coloured([(name, link_port_parts()[name], LINK_COLOURS[name])])


# ---- GB-BRK-LINK-B, the link socket breakout (hw/lib/GB-BRK-LINK-B) ------------------
BRK = dict(W=30.0, H=35.0, T=1.6, hdr=(5.0, 10.85), port=(25.4, 15.2), spacer=2.5, pin_below=6.0,
           holes=((5, 5), (25, 5), (5, 30), (25, 30)), hole_d=3.2)


def breakout():
    """The breakout on its 1x6 male header, plugged into the carrier's socket, as {part: (solid,
    colour)}: origin at the header's pin 1, the header running down the footprint (model -y); the
    board outline, holes, header and port positions from its .kicad_pcb (outline 30 x 35 mm; pin 1
    at 5, 10.85; the port's pad 1 at 25.4, 15.2, its mouth at +x); the male header (spacer, pin
    length) assumed; the port GB-Link's socket refined, turned onto Gekkio's footprint."""
    b = BRK
    hx, hy = b['hdr']
    zb = b['spacer']
    pcb = box(-hx, -hx + b['W'], hy - b['H'], hy, zb, zb + b['T'])
    for ux, uy in b['holes']:
        pcb = pcb.cut(cyl(ux - hx, hy - uy, zb - 1, zb + b['T'] + 1, b['hole_d']))
    black = [box(-1.27, 1.27, -2.54 * 5 - 1.27, 1.27, 0, zb)]
    gold = [box(-0.32, 0.32, -k * 2.54 - 0.32, -k * 2.54 + 0.32, -b['pin_below'], zb + b['T'] + 1.0) for k in range(6)]
    px, py = b['port']
    shift = (px - hx, hy - py, zb + b['T'])
    port = {n: w.rotate((0, 0, 0), (0, 0, 1), -90).translate(shift) for n, w in link_port_parts().items()}
    return {'pcb': (pcb, C['pcb_green']), 'black': (union(black + [port['body']]), C['black']),
            'gold': (union(gold + [port['gold']]), C['gold']), 'shell': (port['shell'], LINK_COLOURS['shell'])}


MODELS = {
    'GB-BRK-LINK-B_Plugged_NOMINAL': breakout,
    'ESP32-S3_SuperMini_NOMINAL': supermini,
    'ESP32-S3_SuperMini_Flat_NOMINAL': lambda: supermini(spacer=0.0),
    'TouchPanel_2.8in_NOMINAL': panel,
    'gba_linkport_touched_shell': link_port_part('shell'),
    'gba_linkport_touched_body': link_port_part('body'),
    'gba_linkport_touched_gold': link_port_part('gold'),
}


def write_step(shape, path):
    shape.write(path)
    text = open(path).read()
    text = re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2026-12-23T00:00:00'", text, count=1)
    open(path, 'w').write(text)


def main(argv):
    """Write every model: one file per colour, <name>_<part>.step, where a model has parts."""
    out = argv[0] if argv else OUT
    os.makedirs(out, exist_ok=True)
    for name, make in MODELS.items():
        shape = make()
        files = ({'%s_%s' % (name, part): Coloured([(part, w, col)]) for part, (w, col) in shape.items()}
                 if isinstance(shape, dict) else {name: shape})
        for fname, c in files.items():
            write_step(c, os.path.join(out, fname + '.step'))
        bb = cq.Compound.makeCompound([w.val() for c in files.values() for _, w, _ in c.parts]).BoundingBox()
        print('%s: %d file(s), %.2f x %.2f x %.2f mm (z %.2f..%.2f)'
              % (name, len(files), bb.xlen, bb.ylen, bb.zlen, bb.zmin, bb.zmax))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
