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
        from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TDataStd import TDataStd_Name
        doc = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
        shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
        for name, w, (r, g, b) in self.parts:
            label = shapes.AddShape(w.val().wrapped, False)
            TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
            colours.SetColor(label, Quantity_Color(r, g, b, Quantity_TOC_RGB), XCAFDoc_ColorSurf)
        writer = STEPCAFControl_Writer()
        writer.SetColorMode(True)
        writer.SetNameMode(True)
        writer.Transfer(doc, STEPControl_AsIs)
        writer.Write(path)


def link_port_part(name):
    """One of the socket's parts, coloured, as its own file."""
    return lambda: Coloured([(name, link_port_parts()[name], LINK_COLOURS[name])])


def link_port_solid():
    """The socket as one solid, in Gekkio's MGB footprint's frame (GB-BRK-LINK-B): GB-Link's
    footprint turned so its pins land on Gekkio's (their pin 3 on Gekkio's pin 3, 2 on 2)."""
    parts = list(link_port_parts().values())
    m = parts[0]
    for p in parts[1:]:
        m = m.union(p)
    return m.rotate((0, 0, 0), (0, 0, 1), -90)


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
    m = m.union(link_port_solid().translate((px - hx, hy - py, zb + b['T'])))
    return m


MODELS = {
    'GB-BRK-LINK-B_Plugged_NOMINAL': breakout,
    'ESP32-S3_SuperMini_NOMINAL': supermini,
    'ESP32-S3_SuperMini_Flat_NOMINAL': lambda: supermini(spacer=0.0),
    'TouchPanel_2.8in_NOMINAL': panel,
    'gba_linkport_touched_shell': link_port_part('shell'),
    'gba_linkport_touched_body': link_port_part('body'),
    'gba_linkport_touched_gold': link_port_part('gold'),
}


def main(argv):
    out = argv[0] if argv else OUT
    os.makedirs(out, exist_ok=True)
    for name, make in MODELS.items():
        path = os.path.join(out, name + '.step')
        shape = make()
        if isinstance(shape, Coloured):            # coloured parts: KiCad shows the colours
            shape.write(path)
            bb = shape.bbox()
        else:
            cq.exporters.export(shape, path)
            bb = shape.val().BoundingBox()
        text = open(path).read()
        text = re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2026-12-23T00:00:00'", text, count=1)
        open(path, 'w').write(text)
        print('%s.step: %.2f x %.2f x %.2f mm (z %.2f..%.2f)' % (name, bb.xlen, bb.ylen, bb.zlen, bb.zmin, bb.zmax))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
