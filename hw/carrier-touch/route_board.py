#!/usr/bin/env python3
"""route_board.py -- autoroute the touch carrier's draft with Freerouting, through KiCad's Specctra
DSN/SES files, then pour ground on both layers. With KiCad's pcbnew.

    python3 hw/carrier-touch/route_board.py export DRAFT.kicad_pcb OUT.dsn
    java -Djava.awt.headless=true -jar freerouting-2.1.0.jar -de OUT.dsn -do OUT.ses \
        --router.job_timeout=00:07:00 --gui.enabled=false
    python3 hw/carrier-touch/route_board.py again DRAFT.kicad_pcb OUT.ses OUT2.dsn   (then route OUT2.dsn)
    python3 hw/carrier-touch/route_board.py import DRAFT.kicad_pcb IN.ses ROUTED.kicad_pcb

Freerouting 2.1.0 is the last release that runs on Java 21 (2.2 on need Java 25). In headless mode
it ignores -mp (only its GUI turns that into a stop pass): --router.job_timeout bounds a run. It can
also save an earlier, less complete board than the best it reached; again re-exports a session
with its wiring so a second run finishes what the first left (on 24 December 2026 the first run
left 11 connections, the second 1, which the ground pour joined).

export sets the design rules (tracks 0.25 mm, +5V and +3V3 0.4 mm (GND at signal width: the
pours carry it, and a 0.5 mm ground track could not reach the module's corner), 0.2 mm clearance, vias 0.6/0.3 mm:
any board house's 2-layer service) and writes the DSN. import reads the routes back, pours GND
on both layers (the rule areas from draft_layout.py keep it out of the antenna's cut-out),
stitches the two pours with vias on a 5 mm grid wherever both have room, fills, and saves. Not for
fabrication: the draft is on NOMINAL dimensions (draft_layout.py).
"""
import sys

import pcbnew

MM = pcbnew.FromMM
POWER = ('+5V', '+3V3')            # GND rides the pours: its own tracks only join pieces, at signal width


def rules(board):
    ds = board.GetDesignSettings()
    ns = ds.m_NetSettings
    default = ns.GetDefaultNetclass()
    default.SetTrackWidth(MM(0.25))
    default.SetClearance(MM(0.2))
    default.SetViaDiameter(MM(0.6))
    default.SetViaDrill(MM(0.3))
    power = pcbnew.NETCLASS('Power')
    power.SetTrackWidth(MM(0.4))          # over 1 A on outer copper; 0.5 mm left two connections unroutable
    power.SetClearance(MM(0.2))
    power.SetViaDiameter(MM(0.8))
    power.SetViaDrill(MM(0.4))
    ns.SetNetclass('Power', power)
    ns.ClearNetclassPatternAssignments()      # the project file beside the board keeps old ones
    for n in POWER:
        ns.SetNetclassPatternAssignment(n, 'Power')
    board.SynchronizeNetsAndNetClasses(True)


def dedupe(board):
    """Remove exact duplicate tracks and vias (a second pass's session carries the first's wiring
    again). Returns how many went."""
    seen, dup = set(), []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            k = ('v', t.GetNetCode(), t.GetPosition().x, t.GetPosition().y)
        else:
            a, b = (t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y)
            k = ('t', t.GetNetCode(), t.GetLayer(), t.GetWidth()) + tuple(sorted((a, b)))
        if k in seen:
            dup.append(t)
        seen.add(k)
    for t in dup:
        board.Delete(t)
    return len(dup)


def trim_stubs(board):
    """Remove track ends that touch nothing (the router leaves the odd stub), until none is left."""
    def key(p):
        return (p.x // 1000, p.y // 1000)
    while True:
        touch = {}
        for t in board.GetTracks():
            pts = [t.GetStart(), t.GetEnd()] if t.Type() == pcbnew.PCB_TRACE_T else [t.GetPosition()]
            for p in pts:
                touch.setdefault((t.GetNetCode(), key(p), t.GetLayer() if t.Type() == pcbnew.PCB_TRACE_T else -1), []).append(t)
        pads = [(p.GetNetCode(), p.GetPosition(), p) for f in board.GetFootprints() for p in f.Pads()]
        dead = []
        for t in board.GetTracks():
            if t.Type() != pcbnew.PCB_TRACE_T:
                continue
            for p in (t.GetStart(), t.GetEnd()):
                others = [o for (n, k, layer), ts in touch.items()
                          if n == t.GetNetCode() and k == key(p) and layer in (t.GetLayer(), -1)
                          for o in ts if o.m_Uuid.AsString() != t.m_Uuid.AsString()]   # wrappers differ per call
                on_pad = any(n == t.GetNetCode() and pad.HitTest(p) for n, _, pad in pads)
                if not others and not on_pad:
                    dead.append(t)
                    break
        if not dead:
            return
        for t in dead:
            board.Delete(t)


def ground(board):
    gnd = board.FindNet('GND')
    # the through-hole ground pins joined solid: a socket's pin among tracks can't get two spokes
    for f in board.GetFootprints():
        for p in f.Pads():
            if p.GetNetname() == 'GND' and p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                p.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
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
    n = stitch(board, gnd)
    filler.Fill(board.Zones())
    return n


def stitch(board, gnd, pitch=5.0, r=0.4):
    """Ground stitching vias on a pitch-mm grid, wherever both layers' fills have room for one
    with the fills' own clearance kept round it: they join the two pours (and any piece of one
    cut off by tracks) and keep them at one potential."""
    fills = [z.GetFilledPolysList(z.GetLayer()) for z in board.Zones()
             if not z.GetIsRuleArea() and z.GetNetname() == 'GND']
    edge = board.GetBoardEdgesBoundingBox()
    import math
    ring = [(math.cos(a * math.pi / 4) * (r + 0.35), math.sin(a * math.pi / 4) * (r + 0.35)) for a in range(8)]
    n = 0
    x = pcbnew.ToMM(edge.GetLeft()) + pitch / 2
    while x < pcbnew.ToMM(edge.GetRight()):
        y = pcbnew.ToMM(edge.GetTop()) + pitch / 2
        while y < pcbnew.ToMM(edge.GetBottom()):
            pts = [pcbnew.VECTOR2I(MM(x + dx), MM(y + dy)) for dx, dy in ring + [(0, 0)]]
            if all(f.Contains(p) for f in fills for p in pts):
                v = pcbnew.PCB_VIA(board)
                v.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
                v.SetWidth(MM(2 * r))
                v.SetDrill(MM(0.3))
                v.SetNet(gnd)
                board.Add(v)
                n += 1
            y += pitch
        x += pitch
    # then every piece of either pour still without a via gets one, at the first point on a 1 mm
    # grid where both pours have room (the grid misses the small pieces tracks cut off)
    placed = [v.GetPosition() for v in board.GetTracks() if v.Type() == pcbnew.PCB_VIA_T and v.GetNetname() == 'GND']
    for f in fills:
        for i in range(f.OutlineCount()):
            piece = pcbnew.SHAPE_POLY_SET(f.Outline(i))
            if any(piece.Contains(p) for p in placed):
                continue
            bb = f.Outline(i).BBox()
            done = False
            yy = pcbnew.ToMM(bb.GetTop()) + 0.5
            while yy < pcbnew.ToMM(bb.GetBottom()) and not done:
                xx = pcbnew.ToMM(bb.GetLeft()) + 0.5
                while xx < pcbnew.ToMM(bb.GetRight()) and not done:
                    pts = [pcbnew.VECTOR2I(MM(xx + dx), MM(yy + dy)) for dx, dy in ring + [(0, 0)]]
                    if all(piece.Contains(p) for p in pts) and all(g.Contains(p) for g in fills for p in pts):
                        v = pcbnew.PCB_VIA(board)
                        v.SetPosition(pts[-1])
                        v.SetWidth(MM(2 * r))
                        v.SetDrill(MM(0.3))
                        v.SetNet(gnd)
                        board.Add(v)
                        placed.append(pts[-1])
                        n += 1
                        done = True
                    xx += 1.0
                yy += 1.0
    return n


def main(argv):
    if argv[:1] == ['export'] and len(argv) == 3:
        board = pcbnew.LoadBoard(argv[1])
        rules(board)
        pcbnew.SaveBoard(argv[1], board)
        ok = pcbnew.ExportSpecctraDSN(board, argv[2])
        print('wrote %s' % argv[2] if ok else 'DSN export failed')
        return 0 if ok else 1
    if argv[:1] == ['again'] and len(argv) == 4:
        board = pcbnew.LoadBoard(argv[1])
        if not pcbnew.ImportSpecctraSES(board, argv[2]):
            print('SES import failed')
            return 1
        ok = pcbnew.ExportSpecctraDSN(board, argv[3])
        print('wrote %s, with the wiring' % argv[3] if ok else 'DSN export failed')
        return 0 if ok else 1
    if argv[:1] == ['import'] and len(argv) == 4:
        board = pcbnew.LoadBoard(argv[1])
        ok = pcbnew.ImportSpecctraSES(board, argv[2])
        if not ok:
            print('SES import failed')
            return 1
        n = dedupe(board)
        trim_stubs(board)
        vias = ground(board)
        if n:
            print('dropped %d duplicate tracks and vias' % n)
        print('%d ground stitching vias' % vias)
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
