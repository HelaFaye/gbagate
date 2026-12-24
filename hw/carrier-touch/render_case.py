#!/usr/bin/env python3
"""render_case.py -- put a CRADL case (tools/cradl: back.step, front.step) on the routed carrier for a 3D render: a
footprint at the board's origin carries the back shell and the front bezel, see-through, either
in place or pulled apart along z. With KiCad's pcbnew.

    python3 hw/carrier-touch/render_case.py ROUTED.kicad_pcb CASE_DIR OUT.kicad_pcb [EXPLODE_MM] [OPACITY]

then render OUT.kicad_pcb with kicad-cli pcb render. The case's STEP files are in KiCad's model
frame already (x = the board's X, y = minus its Y, z = 0 at the carrier's front), so they go on
with no offset; EXPLODE_MM spreads the parts apart along z by that much each.
"""
import os
import sys

import pcbnew


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    routed, case_dir, out = argv[:3]
    explode = float(argv[3]) if len(argv) > 3 else 0.0
    opacity = float(argv[4]) if len(argv) > 4 else 0.55
    board = pcbnew.LoadBoard(routed)
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference('CASE')
    fp.Reference().SetVisible(False)
    fp.SetValue('CRADL case (tools/cradl)')
    fp.Value().SetVisible(False)
    fp.SetPosition(pcbnew.VECTOR2I(0, 0))
    board.Add(fp)
    # the case's printed parts, bottom up: back, middle1..., front (tools/cradl), or the older pair
    files = sorted(os.listdir(case_dir))
    order = (['back.step'] + sorted(f for f in files if f.startswith('middle') and f.endswith('.step'))
             + ['front.step'])
    order = [f for f in order if f in files] or [f for f in ('case_back_shell.step', 'case_front_bezel.step')
                                                  if f in files]
    if not order:
        raise SystemExit('render_case.py: no case parts in %s' % case_dir)
    mid = (len(order) - 1) / 2
    for k, name in enumerate(order):
        m = pcbnew.FP_3DMODEL()
        m.m_Filename = os.path.abspath(os.path.join(case_dir, name))
        m.m_Offset = pcbnew.VECTOR3D(0, 0, (k - mid) * explode * (2 if len(order) == 2 else 1))
        m.m_Opacity = opacity
        fp.Models().push_back(m)
    pcbnew.SaveBoard(out, board)
    print('saved %s: the case %s' % (out, 'in place' if not explode else 'pulled apart by %g mm' % explode))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
