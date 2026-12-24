#!/usr/bin/env python3
"""cradl_board.py -- read a KiCad board for a CRADL case (Conformal Relief and Direct Contact
Layout: doc/CRADL.md): what the board's 3D export does not say. With KiCad's pcbnew, any board.

    python3 tools/cradl/cradl_board.py BOARD.kicad_pcb OUT.json

Writes JSON with, in board mm (X right, Y down, as KiCad draws):
  - board: the outline's bounding box (Edge.Cuts) and the thickness;
  - holes: every mounting hole (a footprint from the MountingHole library, or any footprint whose
    only pads are holes of 2.5 mm or more): X, Y, drill;
  - pockets / windows: rule areas named 'CRADL pocket' / 'CRADL window' (any restrictions or
    none): their bounding boxes and side ('front' if on F.Cu, else 'back'). A pocket is air in the
    case on that side, from the board to the case's outer wall (an antenna's); a window is a hole
    through that side's cover (a display's active area);
  - openings: footprints with a CRADL_OPENING field, 'top|bottom|left|right [WxH] [shape[+M]]
    [:part]': a hole through that wall for what the footprint's model has at that edge (a
    connector's mouth), W x H mm if given (else the part grown by the config's plug margin), or,
    with 'shape', the part's own outline where it meets the wall grown by M mm (the config's
    shape_margin if not given); ':part' picks the footprint's model files whose names contain it
    (a module whose model has several files);
  - footprints: reference, side, position, courtyard box, model file names (for matching the 3D
    export's parts, which it labels by model file name), and the extra tolerance its
    CRADL_TOLERANCE field asks for: 'x 0.3 y 0.5 z 0.4' (any of the axes), or one number for all
    three, mm, on top of the clearance, for a part whose dimensions are not sure.
"""
import json
import os
import sys

import pcbnew

M = pcbnew.ToMM


def bbox_mm(b):
    return [round(M(b.GetLeft()), 3), round(M(b.GetTop()), 3), round(M(b.GetRight()), 3), round(M(b.GetBottom()), 3)]


def parse_tolerance(text):
    """'x 0.3 y 0.5 z 0.4' (any of them) or '0.4' (all three) -> [x, y, z] mm."""
    words = text.replace(',', ' ').split()
    if len(words) == 1:
        v = float(words[0])
        return [v, v, v]
    tol = [0.0, 0.0, 0.0]
    for axis, v in zip(words[::2], words[1::2]):
        tol['xyz'.index(axis.lower())] = float(v)
    return tol


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    board = pcbnew.LoadBoard(argv[0])
    out = {'source': os.path.basename(argv[0]),
           'board': {'outline': bbox_mm(board.GetBoardEdgesBoundingBox()),
                     'thickness': round(M(board.GetDesignSettings().GetBoardThickness()), 3)},
           'holes': [], 'pockets': [], 'windows': [], 'openings': [], 'footprints': []}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        side = 'back' if fp.IsFlipped() else 'front'
        pos = fp.GetPosition()
        crt = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
        box = bbox_mm(crt.BBox()) if crt.OutlineCount() else bbox_mm(fp.GetBoundingBox(False))
        models = [os.path.splitext(os.path.basename(m.m_Filename))[0] for m in fp.Models()]
        tol = parse_tolerance(fp.GetFieldText('CRADL_TOLERANCE')) if fp.HasField('CRADL_TOLERANCE') else None
        out['footprints'].append({'ref': ref, 'side': side, 'pos': [round(M(pos.x), 3), round(M(pos.y), 3)],
                                  'courtyard': box, 'models': models, 'tolerance': tol})
        pads = list(fp.Pads())
        lib = fp.GetFPID().GetLibNickname().wx_str() if hasattr(fp.GetFPID().GetLibNickname(), 'wx_str') \
            else str(fp.GetFPID().GetLibNickname())
        big = [p for p in pads if p.GetDrillSize().x >= pcbnew.FromMM(2.5)]
        if pads and (lib.startswith('MountingHole') or len(big) == len(pads)):
            p = big[0] if big else pads[0]
            out['holes'].append({'ref': ref, 'x': round(M(p.GetPosition().x), 3), 'y': round(M(p.GetPosition().y), 3),
                                 'drill': round(M(p.GetDrillSize().x), 3)})
        if fp.HasField('CRADL_OPENING'):
            words = fp.GetFieldText('CRADL_OPENING').split()
            spec = {'ref': ref, 'side': side, 'wall': words[0], 'size': None, 'part': None,
                    'shape': None, 'courtyard': box, 'models': models}
            for w in words[1:]:
                if w.startswith(':'):
                    spec['part'] = w[1:]
                elif w.startswith('shape'):
                    spec['shape'] = float(w[6:]) if w.startswith('shape+') else -1.0   # -1: the config's
                elif 'x' in w:
                    spec['size'] = [float(v) for v in w.split('x')]
            out['openings'].append(spec)
    for z in board.Zones():
        name = z.GetZoneName()
        if not z.GetIsRuleArea() or not name.startswith('CRADL'):
            continue
        side = 'front' if z.GetLayerSet().Contains(pcbnew.F_Cu) and not z.GetLayerSet().Contains(pcbnew.B_Cu) \
            else 'back' if z.GetLayerSet().Contains(pcbnew.B_Cu) and not z.GetLayerSet().Contains(pcbnew.F_Cu) \
            else 'both'
        item = {'name': name, 'side': side, 'box': bbox_mm(z.GetBoundingBox())}
        if name.startswith('CRADL pocket'):
            out['pockets'].append(item)
        elif name.startswith('CRADL window'):
            out['windows'].append(item)
    with open(argv[1], 'w') as fh:
        json.dump(out, fh, indent=1)
    print('%s: outline %s, %d holes, %d pockets, %d windows, %d openings, %d footprints'
          % (argv[1], out['board']['outline'], len(out['holes']), len(out['pockets']), len(out['windows']),
             len(out['openings']), len(out['footprints'])))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
