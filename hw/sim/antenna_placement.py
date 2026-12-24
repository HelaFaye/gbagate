#!/usr/bin/env python3
"""antenna_placement.py -- where the ESP32-S3 Supermini's antenna can go on a
carrier: an openEMS FDTD comparison of placements (doc/CARRIER.md, "Antenna
placement").

    <openEMS venv>/bin/python hw/sim/antenna_placement.py [case ...] [--out DIR] [--post-only]

With no case, all of them ('edge', the baseline, always first); results are
printed and written to DIR/results.json (DIR: build/antenna-sim). Each case
takes about five minutes on four cores. --post-only measures finished runs
again without simulating.

Measured, per case: the resonance (where the input resistance peaks), its
shift from the baseline, and the radiation efficiency (radiated over accepted
power) there and at 2.44 GHz. None of these depends on a matching network.
The run stops when the field energy has fallen 60 dB: at 40 dB the
module-over-carrier structure is still ringing and the port's spectrum comes
out wrong (a lossless model then showed 28% efficiency instead of 100%).

What is modelled. The Supermini on its sockets over the carrier: the module's
FR4 (18 x 23 mm, 1.0 mm), its ground (top layer, ending 5 mm before the
antenna end), its 18 header pins as wires down to the carrier, one of them
ground, joined to the carrier's ground plane; and the carrier (60 x 90 mm FR4,
1.6 mm) with a ground plane on its bottom. Around them, by case: whether the
carrier's ground runs under the antenna, where the carrier's edge is, and the
display module's panel and frame as a metal body beside or over the module.

What stands in. The Supermini's antenna is a ceramic chip whose inside is not
published, so the antenna here is a folded inverted-F printed in the same
place (the module's antenna end), resonating near 2.4 GHz in the baseline
(the module flush with the carrier's edge, the carrier's ground under it). In the 3.5 mm the
module leaves it, it has a small radiation resistance and a high Q, far
narrower than a matched chip antenna (about 100 MHz: Johanson 2450AT18A100,
2400-2500 MHz at 9.5 dB return loss): so its resonance shifts are compared,
in MHz, with that band, and its efficiencies with each other. The numbers
rank placements; they are not the Supermini's performance. The
dimensions of the module are nominal (hw/parts/parts.json: to be measured).
"""
import argparse
import json
import os
import re
import sys
import tempfile

import numpy as np
from CSXCAD import ContinuousStructure
from openEMS import openEMS
from openEMS.physical_constants import C0, EPS0

F0, FC = 2.45e9, 1.0e9           # excitation: 1.45-3.45 GHz
F_WIFI = 2.44e9                   # the middle of the 2.4 GHz band
EPS_FR4 = 4.3
KAPPA_FR4 = 1e-3 * 2 * np.pi * F0 * EPS0 * EPS_FR4      # tan(delta) about 0.001 at F0, as the openEMS examples

# The module: x across it, y along it (USB at y=0, antenna at y=MOD_L), z up.
MOD_W, MOD_L, MOD_T = 18.0, 23.0, 1.0
GND_END = 18.0                    # the module's ground ends here; the antenna area is beyond
PIN_X = 7.62                      # the two edge rows, 15.24 mm apart (nominal)
PIN_Y = [1.27 + 2.54 * k for k in range(9)]
SOCKET_H = 8.5                    # the module's underside above the carrier's top (a 2.54 mm socket)
CAR_T = 1.6
Z_MOD = CAR_T + SOCKET_H          # the module's underside
Z_TOP = Z_MOD + MOD_T             # its top layer: ground and antenna

# The antenna stand-in: a feed and a short from the ground edge, an arm across
# the module, folded down at its end and back along the ground edge (ret mm),
# 1.0 mm clear of the ground and of the arm.
IFA = dict(feed_x=-4.0, short_dx=1.0, h=3.5, w=0.8, arm_to=8.4, ret=4.0)   # tuned on 'edge' (doc/CARRIER.md)
# --antenna chip: a stand-in kept to the Supermini's ANT-C3 ceramic antenna as the board's design
# render places it (tools/hw_models.py SM['antenna']: 6.75 x 2.1 mm, centred 2.37 mm towards the TX
# row, its centre 1.17 mm from the far end; the TX row is -x here, as on the carrier). The same IFA shape,
# its feed on the TX side (where the render has the matching parts), its arm on the far end and
# ending at the chip's end, folded down and back along the chip's inner edge so that its open end
# (the strong field) is under the ceramic, as a chip antenna's is: a ceramic block 1 mm thick whose
# permittivity (--ceramic-eps) is tuned to put 'edge' where the trace stand-in has it.
CHIP = dict(x0=-5.8, x1=1.0, y0=20.8, y1=22.8, t=1.0)   # the measured -5.75..1.0, 20.78..22.88 put on the fine
#                                                          grid (0.4 mm): off it, its edges made 0.02 mm cells
#                                                          and a timestep five times smaller
IFA_CHIP = dict(feed_x=-4.6, short_dx=1.0, h=CHIP['y1'] - 18.0, w=0.8, arm_to=CHIP['x1'], ret=4.0)

# The carrier: x [-30, 30], y [CAR_Y0, edge]; the module's USB end at y=0.
CAR_W, CAR_Y0 = 60.0, -67.0

CASES = {
    'edge':          'the module at the carrier edge (its antenna end flush with it): the carrier ground runs under the antenna',
    'overhang':      'the antenna end 6 mm past the carrier edge',
    'keepout':       'the carrier runs 15 mm past the module, its ground cut out under the antenna area (30 x 12 mm)',
    'ground_under':  'the carrier runs 15 mm past the module, its ground solid under the antenna',
    'panel_side_3':  'edge, with the display panel (metal, 50 x 70 mm) 3 mm to the side of the module',
    'panel_side_15': 'edge, with the panel 15 mm to the side',
    'panel_end_10':  'the carrier runs past the module with a keepout, and the panel starts 10 mm beyond the antenna end',
    'panel_over':    'edge, with the panel stacked over the module, antenna included',
    'notch':         'the draft layout: the antenna end 0.6 mm in from the carrier edge, over a 10.8 x 6 mm notch '
                     'cut through the carrier; the carrier ground runs to the notch',
    'stacked':       'the touch carrier as drawn (hw/carrier-touch/draft_layout.py): 86 x 50 mm, the MSP2807 '
                     'outline in landscape; the module soldered flat at its top edge 10.6 mm from the left, '
                     'USB-C at the edge, the antenna pointing in over a ground cut-out; the screen module '
                     '(its PCB as metal, its LCD frame) on sockets 11 mm above, over everything, its 1x14 '
                     'header beside the antenna',
    'stacked_noscreen': 'stacked without the screen (what the carrier alone does)',
    'back':          "the touch carrier as routed (24 December 2026): the module soldered flat on the carrier's "
                     'back, its antenna facing out into the case; the screen on the front, 11 mm below the '
                     "carrier, its LCD frame facing away; the case's resin (--resin-eps, --resin-tand) filling "
                     'the back from the carrier to 1 mm past the USB-C, pressed against everything',
    'back_noresin':  'back without the case (what the carrier and screen alone do)',
    'back_pocket':   'back, with an air pocket in the resin over the antenna: the module\'s antenna end and '
                     'about 1.2 mm round it (20.4 x 10 mm), up to 3.4 mm over the module, under a 1 mm wall',
    'back_pocket_wide': 'back_pocket, the pocket about 3 mm round the antenna end (24.4 x 15.2 mm)',
    'notch_keepout': "notch, with the draft's keep-out: no carrier ground within 15 mm of the notch "
                     '(40.8 mm wide, 20 mm in from the edge)',
}

# The draft layout's notch (hw/carrier-touch/draft_layout.py): x half-width, depth, and the
# antenna end's distance in from the edge; on the fine grid (0.4 mm, from x = -13, y = 14),
# so it moves no grid line
NOTCH_HALF, NOTCH_D, NOTCH_IN = 5.4, 6.0, 0.6


PANEL = (50.0, 70.0)              # the panel module's metal, x by y (nominal: a 2.8" module)
SMALL = (30.0, 40.0)              # a plate too small to resonate in the band (half-wave above 3.7 GHz)
SIDE = re.compile(r'^panel_(side|small|meshonly)_(\d+(?:\.\d+)?)$')


def describe(case):
    """What a case is: a named one, or panel_side_<mm> / panel_small_<mm> (the
    panel, or the small plate, that far beside the module, on the edge carrier)."""
    if case in CASES:
        return CASES[case]
    m = SIDE.match(case)
    if m:
        w, l = SMALL if m.group(1) == 'small' else PANEL
        if m.group(1) == 'meshonly':
            return 'edge, with the mesh lines of a %g x %g mm plate %s mm beside the module, and no plate (a control)' % (w, l, m.group(2))
        return 'edge, with a %g x %g mm metal plate %s mm beside the module' % (w, l, m.group(2))
    return None


def geometry(case):
    """(carrier edge y, ground cut-out or None, carrier ground covers under the antenna, panel box or None)."""
    edge, cut, panel = MOD_L, None, None
    if case == 'overhang':
        edge = MOD_L - 6.0
    elif case in ('keepout', 'panel_end_10'):
        edge = MOD_L + 15.0
        cut = ([-15.0, GND_END - 1.0], [15.0, edge])
    elif case == 'ground_under':
        edge = MOD_L + 15.0
    elif case.startswith('stacked'):
        edge = MOD_L - SM_LEN - STACK_SM_IN + STACK_L
        cut = ([STACK_X0 + SCREEN_CUT_X0, GND_END - 1.0], [15.0, MOD_L + 8.0])
    elif case.startswith('back'):                 # the same board seen from its back: mirrored in x
        edge = MOD_L - SM_LEN - STACK_SM_IN + STACK_L
        cut = ([-15.0, GND_END - 1.0], [BACK_X1 - SCREEN_CUT_X0, MOD_L + 8.0])
    elif case in ('notch', 'notch_keepout'):
        edge = MOD_L + NOTCH_IN
        if case == 'notch_keepout':
            cut = ([-NOTCH_HALF - 15.0, edge - NOTCH_D - 14.0], [NOTCH_HALF + 15.0, edge])
    z0 = Z_TOP + 3.0                      # a panel module on its own socket: its metal starts about here
    m = SIDE.match(case)
    if m:
        d = float(m.group(2))
        w, l = SMALL if m.group(1) == 'small' else PANEL
        panel = ([MOD_W / 2 + d, MOD_L - l, z0], [MOD_W / 2 + d + w, MOD_L, z0 + 4.0])
    elif case == 'panel_end_10':
        panel = ([-25.0, MOD_L + 10.0, CAR_T + 3.0], [25.0, MOD_L + 10.0 + 70.0, CAR_T + 7.0])
    elif case == 'stacked':
        y0 = MOD_L - SM_LEN - STACK_SM_IN
        panel = ([STACK_X0, y0, Z_MOD + SCREEN_Z], [STACK_X0 + STACK_W, edge, Z_MOD + SCREEN_Z + SCREEN_PCB])
    elif case.startswith('back'):
        y0 = MOD_L - SM_LEN - STACK_SM_IN
        kz = Z_MOD - CAR_T                         # the carrier's front (its ground)
        panel = ([BACK_X1 - STACK_W, y0, kz - SCREEN_Z - SCREEN_PCB], [BACK_X1, edge, kz - SCREEN_Z])
    elif case == 'panel_over':
        panel = ([-25.0, MOD_L - 60.0, Z_TOP + 4.0], [25.0, MOD_L + 10.0, Z_TOP + 8.0])
    return edge, cut, panel


# The stacked carrier, as hw/carrier-touch/draft_layout.py draws it: 86 x 50 mm (the MSP2807's
# outline, landscape), the module's left edge 10.62 mm from the board's, its USB end 0.3 mm in
# from the top edge. Its edges and z either on the fine grid (x from -13, z from Z_MOD - 4, both
# 0.4 mm) or outside it, so it moves no grid line.
STACK_X0, STACK_W, STACK_L = -(10.62 + 9.0), 86.0, 50.0
STACK_SM_IN = 0.3                  # the module's USB end from the top edge
# The parts as the draft and the 3D models have them (tools/hw_models.py; all NOMINAL):
SM_LEN = 23.5                      # the Supermini's length (the antenna model's 23 mm keeps the antenna end;
#                                    the stacked cases start the module 0.5 mm out, at the USB end)
SCREEN_Z = 11.0                    # the screen module's underside above the carrier (8.5 mm socket + 2.5 mm spacer)
SCREEN_PCB = 1.6                   # its PCB, taken as solid ground (the worst case)
SCREEN_FRAME = (10.62, 79.6, 4.0)  # the LCD's frame: x from the board's left edge (drawing 10.40, here on the
#                                    module's edge line: 0.22 mm off, so no grid line moves), to 79.60; its height
SCREEN_HDR = (2.0, 8.49, 14)       # the screen's 1x14: its row from the left edge, pin 1 from the top, pins
SCREEN_CUT_X0 = 2.0 + 1.77         # the ground cut-out from the 1x14 socket's courtyard (the draft's CUT)
# The back-mounted carrier (back, back_noresin): seen from the module's side the board is mirrored,
# so the board's left edge (seen from the front) is at +x: x = BACK_X1 - X for a front-view X.
BACK_X1 = 10.62 + 9.0
# The case's back over it: Siraya Tech's Blu Clear V2, whose dielectric figures are not published;
# cured photopolymers measure about 2.8-3.6 and a loss tangent 0.02-0.04 near 2.4 GHz (the defaults
# are mid-range; run both ends). Solid from the carrier's back to 1 mm past the USB-C (3.26 mm).
RESIN_EPS, RESIN_TAND, RESIN_TOP = 3.3, 0.03, 3.26 + 1.0
# The air pockets over the antenna (x0, x1, y0, y1): on the fine grid (x from -13, y from 14, z from
# Z_MOD - 4, all 0.4 mm), from the carrier's back to 3.4 mm over the module's top
POCKETS = {'back_pocket': (-10.2, 10.2, 16.0, 26.0), 'back_pocket_wide': (-12.2, 12.2, 14.0, 29.2)}
POCKET_TOP = 3.4


def carrier(case):
    """(x0, x1, y0, y1, z0): the carrier's extent and its underside."""
    edge = geometry(case)[0]
    if case.startswith('stacked'):
        return STACK_X0, STACK_X0 + STACK_W, MOD_L - SM_LEN - STACK_SM_IN, edge, Z_MOD - CAR_T
    if case.startswith('back'):
        return BACK_X1 - STACK_W, BACK_X1, MOD_L - SM_LEN - STACK_SM_IN, edge, Z_MOD - CAR_T
    return -CAR_W / 2, CAR_W / 2, CAR_Y0, edge, 0.0


def module_y0(case):
    """Where the module's USB end is: 0, or 0.5 mm out for the stacked cases (23.5 mm long)."""
    return MOD_L - SM_LEN if case.startswith(('stacked', 'back')) else 0.0


def notch(case):
    """(x0, x1, y0, y1) of the hole cut through the carrier under the antenna, or None."""
    if case in ('notch', 'notch_keepout'):
        edge = MOD_L + NOTCH_IN
        return (-NOTCH_HALF, NOTCH_HALF, edge - NOTCH_D, edge)
    return None


def build(case, sim_path, tune):
    chip = tune.get('antenna') == 'chip'
    ifa = dict(IFA_CHIP if chip else IFA, **{k: v for k, v in tune.items() if not (chip and k in ('ret', 'short_dx'))})
    fdtd = openEMS(NrTS=tune['nrts'], EndCriteria=tune['end'])
    fdtd.SetGaussExcite(F0, FC)
    fdtd.SetBoundaryCond(['MUR'] * 6)
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    mesh = csx.GetGrid()
    mesh.SetDeltaUnit(1e-3)
    res = C0 / (F0 + FC) / 1e-3 / 20      # lambda/20 at the top frequency, in mm
    fine = 0.4

    edge, cut, panel = geometry(case)
    fr4 = csx.AddMaterial('fr4', epsilon=EPS_FR4, kappa=0.0 if tune.get('lossless') else KAPPA_FR4)
    pec = csx.AddMetal('pec')

    # carrier: FR4 and its bottom ground, with the cut-out as a hole
    kx0, kx1, ky0, ky1, kz = carrier(case)
    if not tune.get('no_carrier'):
        fr4.AddBox([kx0, ky0, kz], [kx1, ky1, kz + CAR_T], priority=1)
        if cut is None:
            pec.AddBox([kx0, ky0, kz], [kx1, ky1, kz], priority=10)
        else:
            (cx0, cy0), (cx1, cy1) = cut
            pec.AddBox([kx0, ky0, kz], [kx1, cy0, kz], priority=10)
            if cx0 > kx0:
                pec.AddBox([kx0, cy0, kz], [cx0, ky1, kz], priority=10)
            pec.AddBox([cx1, cy0, kz], [kx1, ky1, kz], priority=10)
            if cy1 < ky1:
                pec.AddBox([cx0, cy1, kz], [cx1, ky1, kz], priority=10)
        hole = notch(case)
        if hole is not None:          # air through the carrier, over its FR4 and its ground
            air = csx.AddMaterial('air', epsilon=1.0)
            air.AddBox([hole[0], hole[2], 0], [hole[1], hole[3], CAR_T], priority=20)

    # module: FR4, top ground (clear of the pin rows), the antenna area beyond GND_END
    my0 = module_y0(case)
    fr4.AddBox([-MOD_W / 2, my0, Z_MOD], [MOD_W / 2, MOD_L, Z_TOP], priority=2)
    g = PIN_X - 1.0
    pec.AddBox([-g, my0, Z_TOP], [g, GND_END, Z_TOP], priority=10)
    # header pins: wires from the carrier to the module; pin 1 of the left row is ground,
    # joined to both grounds (a pad strip on the module, the through-hole on the carrier)
    for sx in ((-PIN_X, PIN_X) if not tune.get('no_pins') else ()):
        for k, y in enumerate(PIN_Y):
            is_gnd = sx < 0 and k == 0
            pec.AddBox([sx, y, kz if is_gnd else kz + CAR_T], [sx, y, Z_TOP], priority=10)
    pec.AddBox([-PIN_X, PIN_Y[0] - 0.5, Z_TOP], [-g, PIN_Y[0] + 0.5, Z_TOP], priority=10)

    # antenna, on the top layer: feed strip (the port at its base), short, arm, fold
    fx, w, h = ifa['feed_x'], ifa['w'], ifa['h']
    sx = fx - ifa['short_dx']
    y0, y1 = GND_END, GND_END + h
    port_len = 0.5
    pec.AddBox([fx, y0 + port_len, Z_TOP], [fx + w, y1, Z_TOP], priority=10)            # feed
    pec.AddBox([sx - w, y0, Z_TOP], [sx, y1, Z_TOP], priority=10)                     # short
    pec.AddBox([sx - w, y1 - w, Z_TOP], [ifa['arm_to'], y1, Z_TOP], priority=10)      # arm
    y_ret = CHIP['y0'] if chip else y0 + 1.0                                           # the return's lower edge
    pec.AddBox([ifa['arm_to'] - w, y_ret, Z_TOP], [ifa['arm_to'], y1, Z_TOP], priority=10)          # fold down
    if ifa['ret'] > 0:
        pec.AddBox([ifa['arm_to'] - ifa['ret'], y_ret, Z_TOP], [ifa['arm_to'], y_ret + w, Z_TOP], priority=10)  # return
    if chip:                              # the ceramic over the arm
        cer = csx.AddMaterial('ceramic', epsilon=tune['ceramic_eps'])
        cer.AddBox([CHIP['x0'], CHIP['y0'], Z_TOP], [CHIP['x1'], CHIP['y1'], Z_TOP + CHIP['t']], priority=3)
        mesh.AddLine('x', [CHIP['x0'], CHIP['x1']])
        mesh.AddLine('y', [CHIP['y0'], CHIP['y1']])
        mesh.AddLine('z', [Z_TOP + CHIP['t']])
    port = fdtd.AddLumpedPort(1, 50, [fx, y0, Z_TOP], [fx + w, y0 + port_len, Z_TOP], 'y', 1.0, priority=5)

    if panel is not None and not case.startswith('panel_meshonly_'):
        pec.AddBox(panel[0], panel[1], priority=10)
    frame = None
    if case == 'stacked':                 # the LCD's frame on the screen module's PCB, and its 1x14
        fx0, fx1, fh = SCREEN_FRAME
        frame = ([STACK_X0 + fx0, panel[0][1], panel[1][2]], [STACK_X0 + fx1, panel[1][1], panel[1][2] + fh])
        pec.AddBox(frame[0], frame[1], priority=10)
        # the 1x14's pins and socket contacts, carrier to screen: pin 2 (GND) from the carrier's ground,
        # the rest from its top (as wires: openEMS puts them on the nearest grid lines)
        hx, hy, n = SCREEN_HDR
        for k in range(n):
            y = panel[0][1] + hy + 2.54 * k
            pec.AddBox([STACK_X0 + hx, y, kz if k == 1 else kz + CAR_T], [STACK_X0 + hx, y, panel[0][2]], priority=10)
    if case.startswith('back') and panel is not None:   # the frame under the screen's PCB, facing away; the 1x14
        fx0, fx1, fh = SCREEN_FRAME
        frame = ([BACK_X1 - fx1, panel[0][1], panel[0][2] - fh], [BACK_X1 - fx0, panel[1][1], panel[0][2]])
        pec.AddBox(frame[0], frame[1], priority=10)
        hx, hy, n = SCREEN_HDR                    # pin 2 (GND) from the carrier's ground, the rest from its top
        for k in range(n):
            y = panel[0][1] + hy + 2.54 * k
            pec.AddBox([BACK_X1 - hx, y, kz if k == 1 else kz + CAR_T], [BACK_X1 - hx, y, panel[1][2]], priority=10)
    resin = None
    if case == 'back' or case in POCKETS:         # the case's back, pressed against the carrier and the module
        tand = tune.get('resin_tand', RESIN_TAND)
        eps = tune.get('resin_eps', RESIN_EPS)
        mat = csx.AddMaterial('resin', epsilon=eps, kappa=0.0 if tune.get('lossless') else tand * 2 * np.pi * F0 * EPS0 * eps)
        resin = ([kx0, ky0, kz + CAR_T], [kx1, ky1, Z_TOP + RESIN_TOP])
        mat.AddBox(resin[0], resin[1], priority=0)  # under the module's FR4 (2) and any pocket (1)
        if case in POCKETS:
            px0, px1, py0, py1 = POCKETS[case]
            air = csx.AddMaterial('pocket', epsilon=1.0)
            air.AddBox([px0, py0, kz + CAR_T], [px1, py1, Z_TOP + POCKET_TOP], priority=1)
            mesh.AddLine('x', [px0, px1])
            mesh.AddLine('y', [py0, py1])
            mesh.AddLine('z', [Z_TOP + POCKET_TOP])

    # mesh: the structure's edges, fine at the antenna, then the air box
    for d, lines in (('x', [kx0, kx1, -MOD_W / 2, MOD_W / 2, -PIN_X, PIN_X, -g, g,
                            fx, fx + w, sx - w, sx, ifa['arm_to'] - w, ifa['arm_to'],
                            ifa['arm_to'] - ifa['ret']]),
                     ('y', [ky0, ky1, my0, MOD_L, GND_END, y0 + port_len, y1 - w, y1,
                            y_ret, y_ret + w] + PIN_Y),
                     ('z', [kz, kz + CAR_T, Z_MOD, Z_TOP])):
        mesh.AddLine(d, lines)
    hole = notch(case)
    if hole is not None:
        mesh.AddLine('x', [hole[0], hole[1]])
        mesh.AddLine('y', [hole[2], hole[3]])
    if cut is not None:
        mesh.AddLine('x', [cut[0][0], cut[1][0]])
        mesh.AddLine('y', [cut[0][1], cut[1][1]])
    for box in (panel, frame, resin):
        if box is not None:
            for i, d in enumerate('xyz'):
                mesh.AddLine(d, [box[0][i], box[1][i]])
    # a fixed fine grid around the antenna, the same in every case (in x, y and z: a
    # coarse z above the antenna let other cases' mesh lines move its resonance by
    # 150 MHz; see panel_meshonly_<mm>)
    fine = tune.get('fine', fine)
    pad = 4.0
    mesh.AddLine('x', np.arange(-MOD_W / 2 - pad, MOD_W / 2 + pad + fine / 2, fine))
    mesh.AddLine('y', np.arange(GND_END - pad, MOD_L + pad + fine / 2, fine))
    mesh.AddLine('z', np.arange(Z_MOD - pad, Z_TOP + pad + fine / 2, fine))
    mesh.AddLine('z', np.linspace(Z_MOD, Z_TOP, 3))
    mesh.AddLine('z', np.linspace(kz, kz + CAR_T, 3))
    margin = tune.get('margin', 45.0)      # air around the structure, mm
    xs, ys, zs = (mesh.GetLines(d) for d in 'xyz')
    mesh.AddLine('x', [min(xs) - margin, max(xs) + margin])
    mesh.AddLine('y', [min(ys) - margin, max(ys) + margin])
    mesh.AddLine('z', [min(zs) - margin, max(zs) + margin])
    mesh.SmoothMeshLines('all', res, 1.4)
    nf2ff = fdtd.CreateNF2FFBox()
    return fdtd, port, nf2ff, mesh


def efficiency(sim_path, port, nf2ff, freq):
    """(radiation efficiency %, directivity dBi) at freq: radiated over accepted power."""
    port.CalcPort(sim_path, np.array([freq]))
    p_acc = float(np.real(port.P_acc[0]))
    ff = nf2ff.CalcNF2FF(sim_path, freq, np.arange(0, 181, 5.0), np.arange(-180, 181, 5.0), verbose=0,
                         read_cached=False)
    return round(100 * float(ff.Prad[0]) / p_acc, 1), round(10 * np.log10(float(ff.Dmax[0])), 2)


def run(case, out, tune, simulate=True):
    """Simulate one case (or, simulate=False, read a finished one) and measure
    it: the resonance (the input resistance's peak), and the radiation
    efficiency there and at 2.44 GHz. None of it depends on a matching network."""
    sim_path = os.path.join(out, case)
    fdtd, port, nf2ff, mesh = build(case, sim_path, tune)
    cells = int(np.prod([len(mesh.GetLines(d)) for d in 'xyz']))
    if simulate:
        run_kw = {k: tune[k] for k in ('numThreads', 'engine') if tune.get(k)}
        fdtd.Run(sim_path, cleanup=True, verbose=0, **run_kw)
    f = np.linspace(F0 - FC, F0 + FC, 801)
    port.CalcPort(sim_path, f)
    zin = port.uf_tot / port.if_tot
    np.savetxt(os.path.join(out, case + '-zin.csv'), np.column_stack([f / 1e9, zin.real, zin.imag]),
               delimiter=',', header='f_GHz,re_ohm,im_ohm', comments='', fmt='%.5f')
    band = (f > F0 - FC + 50e6) & (f < F0 + FC - 50e6)   # the whole sweep but its ends (1.9-3.2 GHz missed
    #                                                        the resin cases' resonance, 24 December 2026)
    i_res = int(np.argmax(np.where(band, zin.real, -np.inf)))
    eff_res, dmax_res = efficiency(sim_path, port, nf2ff, f[i_res])
    eff_wifi, _ = efficiency(sim_path, port, nf2ff, F_WIFI)
    return {'case': case, 'what': describe(case), 'cells': cells,
            'f_res_GHz': round(float(f[i_res]) / 1e9, 4), 'r_peak_ohm': round(float(zin.real[i_res]), 1),
            'rad_eff_res_pct': eff_res, 'dmax_res_dBi': dmax_res, 'rad_eff_2g44_pct': eff_wifi}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('cases', nargs='*')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), 'build', 'antenna-sim'))
    ap.add_argument('--ret', type=float, default=IFA['ret'])
    ap.add_argument('--short-dx', type=float, default=IFA['short_dx'])
    ap.add_argument('--antenna', choices=('ifa', 'chip'), default='ifa',
                    help="ifa: the trace stand-in; chip: kept to the ANT-C3's place, under ceramic (CHIP)")
    ap.add_argument('--ceramic-eps', type=float, default=20.0, help='the chip stand-in ceramic permittivity')
    ap.add_argument('--resin-eps', type=float, default=RESIN_EPS, help="the case's resin permittivity (back)")
    ap.add_argument('--resin-tand', type=float, default=RESIN_TAND, help="the case's resin loss tangent (back)")
    ap.add_argument('--lossless', action='store_true', help='FR4 without loss: a check of the method '
                    '(all accepted power must then be radiated)')
    ap.add_argument('--margin', type=float, default=45.0, help='air around the structure, mm')
    ap.add_argument('--end', type=float, default=1e-6, help='stop when the energy has fallen to this fraction')
    ap.add_argument('--nrts', type=int, default=400000, help='at most this many timesteps')
    ap.add_argument('--fine', type=float, default=0.4, help='the fine grid around the antenna, mm')
    ap.add_argument('--threads', type=int, default=0, help="openEMS's numThreads (0: all)")
    ap.add_argument('--engine', default='', help="openEMS's engine (fastest, basic, multithreaded, cpu, gpu)")
    ap.add_argument('--no-baseline', action='store_true',
                    help="don't run 'edge' first (shifts then come from another run's baseline)")
    ap.add_argument('--post-only', action='store_true', help='measure finished runs in --out again, without simulating')
    ap.add_argument('--no-carrier', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--no-pins', action='store_true', help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    a.out = os.path.abspath(a.out)        # openEMS runs in the simulation's folder
    cases = a.cases or list(CASES)
    unknown = [c for c in cases if describe(c) is None]
    if unknown:
        raise SystemExit('unknown case(s) %s; known: %s, panel_side_<mm>, panel_small_<mm>' % (unknown, ', '.join(CASES)))
    os.makedirs(a.out, exist_ok=True)
    tune = {'ret': a.ret, 'short_dx': a.short_dx, 'lossless': a.lossless, 'margin': a.margin,
            'no_carrier': a.no_carrier, 'no_pins': a.no_pins, 'end': a.end, 'nrts': a.nrts, 'fine': a.fine,
            'numThreads': a.threads, 'engine': a.engine, 'antenna': a.antenna, 'ceramic_eps': a.ceramic_eps,
            'resin_eps': a.resin_eps, 'resin_tand': a.resin_tand}
    if 'edge' in cases:
        cases = ['edge'] + [c for c in cases if c != 'edge']
    elif not a.no_baseline:
        cases = ['edge'] + cases          # the baseline the shifts are measured from
    results = []
    for c in cases:
        r = run(c, a.out, tune, simulate=not a.post_only)
        base = results[0] if results and results[0]['case'] == 'edge' else (r if c == 'edge' else None)
        r['shift_MHz'] = round((r['f_res_GHz'] - base['f_res_GHz']) * 1000, 1) if base else None
        results.append(r)
        print('%-14s resonance %.3f GHz (%+6.1f MHz, R %6.1f ohm): radiation efficiency %5.1f%% there, '
              '%5.1f%% at 2.44 GHz; Dmax %4.1f dBi  [%d cells]' % (
                  c, r['f_res_GHz'], r['shift_MHz'] if r['shift_MHz'] is not None else float('nan'), r['r_peak_ohm'], r['rad_eff_res_pct'],
                  r['rad_eff_2g44_pct'], r['dmax_res_dBi'], r['cells']), flush=True)
    with open(os.path.join(a.out, 'results.json'), 'w') as fh:
        ant = (dict(IFA_CHIP, chip=CHIP, ceramic_eps=a.ceramic_eps) if a.antenna == 'chip'
               else dict(IFA, ret=a.ret, short_dx=a.short_dx))
        json.dump({'antenna': ant, 'end_criteria': a.end,
                   'baseline': 'edge', 'results': results}, fh, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
