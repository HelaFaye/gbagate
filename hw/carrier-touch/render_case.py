#!/usr/bin/env python3
"""render_case.py -- put a CRADL case (tools/cradl: back.step, front.step) on the routed carrier for a 3D render: a
footprint at the board's origin carries the back shell and the front bezel, see-through, either
in place or pulled apart along z. With KiCad's pcbnew.

    python3 hw/carrier-touch/render_case.py ROUTED.kicad_pcb CASE_DIR OUT.kicad_pcb [EXPLODE_MM] [OPACITY]

then render OUT.kicad_pcb with kicad-cli pcb render. The case's STEP files are in KiCad's model
frame already (x = the board's X, y = minus its Y, z = 0 at the carrier's front), so they go on
with no offset; EXPLODE_MM moves the bezel up and the shell down by that much.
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
    fp.SetValue('case (tools/case_model.py)')
    fp.Value().SetVisible(False)
    fp.SetPosition(pcbnew.VECTOR2I(0, 0))
    board.Add(fp)
    for names, dz in ((('back.step', 'case_back_shell.step'), -explode),
                      (('front.step', 'case_front_bezel.step'), explode)):
        found = [n for n in names if os.path.exists(os.path.join(case_dir, n))]
        if not found:
            raise SystemExit('render_case.py: none of %s in %s' % (names, case_dir))
        m = pcbnew.FP_3DMODEL()
        m.m_Filename = os.path.abspath(os.path.join(case_dir, found[0]))
        m.m_Offset = pcbnew.VECTOR3D(0, 0, dz)
        m.m_Opacity = opacity
        fp.Models().push_back(m)
    pcbnew.SaveBoard(out, board)
    print('saved %s: the case %s' % (out, 'in place' if not explode else 'pulled apart by %g mm' % explode))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
