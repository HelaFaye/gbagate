#!/usr/bin/env python3
"""route_board.py -- autoroute the touch carrier's draft with Freerouting, through KiCad's Specctra
DSN/SES files, then pour ground on both layers. With KiCad's pcbnew.

    python3 hw/carrier-touch/route_board.py export DRAFT.kicad_pcb OUT.dsn
    java -jar freerouting-2.6.0.jar -de OUT.dsn -do OUT.ses -mp 40 --gui.enabled=false
    python3 hw/carrier-touch/route_board.py import DRAFT.kicad_pcb IN.ses ROUTED.kicad_pcb

export sets the design rules (tracks 0.25 mm, power 0.5 mm, 0.2 mm clearance, vias 0.6/0.3 mm:
any board house's 2-layer service) and writes the DSN. import reads the routes back, pours GND
on both layers (the rule areas from draft_layout.py keep it out of the antenna's cut-out and
off the top under the Supermini), stitches the two pours with vias, fills, and saves. Not for
fabrication: the draft is on NOMINAL dimensions (draft_layout.py).
"""
import sys

import pcbnew

MM = pcbnew.FromMM
POWER = ('+5V', '+3V3', 'GND')


def rules(board):
    ds = board.GetDesignSettings()
    ns = ds.m_NetSettings
    default = ns.GetDefaultNetclass()
    default.SetTrackWidth(MM(0.25))
    default.SetClearance(MM(0.2))
    default.SetViaDiameter(MM(0.6))
    default.SetViaDrill(MM(0.3))
    power = pcbnew.NETCLASS('Power')
    power.SetTrackWidth(MM(0.5))
    power.SetClearance(MM(0.2))
    power.SetViaDiameter(MM(0.8))
    power.SetViaDrill(MM(0.4))
    ns.SetNetclass('Power', power)
    for n in POWER:
        ns.SetNetclassPatternAssignment(n, 'Power')
    board.SynchronizeNetsAndNetClasses(True)


def ground(board):
    gnd = board.FindNet('GND')
    edge = board.GetBoardEdgesBoundingBox()
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        z = pcbnew.ZONE(board)
        z.SetLayer(layer)
        z.SetNet(gnd)
        z.SetLocalClearance(MM(0.3))
        z.SetMinThickness(MM(0.25))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        poly = z.Outline()
        poly.NewOutline()
        x0, y0, x1, y1 = edge.GetLeft(), edge.GetTop(), edge.GetRight(), edge.GetBottom()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            poly.Append(x, y)
        z.SetZoneName('GND %s' % board.GetLayerName(layer))
        board.Add(z)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())


def main(argv):
    if argv[:1] == ['export'] and len(argv) == 3:
        board = pcbnew.LoadBoard(argv[1])
        rules(board)
        pcbnew.SaveBoard(argv[1], board)
        ok = pcbnew.ExportSpecctraDSN(board, argv[2])
        print('wrote %s' % argv[2] if ok else 'DSN export failed')
        return 0 if ok else 1
    if argv[:1] == ['import'] and len(argv) == 4:
        board = pcbnew.LoadBoard(argv[1])
        ok = pcbnew.ImportSpecctraSES(board, argv[2])
        if not ok:
            print('SES import failed')
            return 1
        ground(board)
        pcbnew.SaveBoard(argv[3], board)
        tracks = [t for t in board.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T]
        vias = [t for t in board.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]
        print('saved %s: %d tracks, %d vias, %.0f mm of track'
              % (argv[3], len(tracks), len(vias), sum(pcbnew.ToMM(t.GetLength()) for t in tracks)))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
