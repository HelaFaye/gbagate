#!/usr/bin/env python3
"""load_netlist.py -- check the touch carrier's netlist in KiCad itself: with KiCad's own
Python (pcbnew), load every part's footprint from the project's fp-lib-table libraries,
give each pad its net, and save an unplaced board.

    python3 hw/carrier-touch/load_netlist.py [NETLIST] [OUT.kicad_pcb]

(KiCad 10's pcbnew module on the system Python, as Arch packages it.) A part whose
footprint is not in the project's libraries is reported and left out; today that is U1,
the Supermini, whose footprint waits for a measured board. Anything else missing, or a
netlist pad its footprint does not have, fails the run.
"""
import os
import re
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
PENDING = {'gbagate:ESP32-S3_SuperMini_Socketed'}     # made from a measured board, later


def read_netlist(path):
    text = open(path).read()
    comps = re.findall(r'\(comp \(ref "([^"]+)"\) \(value "([^"]*)"\) \(footprint "([^"]+)"\)', text)
    nets = []
    for name, body in re.findall(r'\(net \(code "\d+"\) \(name "([^"]+)"\)(.*?)\)\n', text):
        nets.append((name, re.findall(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', body)))
    return comps, nets


def lib_paths():
    """The project's fp-lib-table: nickname -> directory."""
    text = open(os.path.join(HERE, 'fp-lib-table')).read()
    return {n: u.replace('${KIPRJMOD}', HERE)
            for n, u in re.findall(r'\(lib \(name "([^"]+)"\)\(type "KiCad"\)\(uri "([^"]+)"\)', text)}


def main(argv):
    src = argv[0] if argv else os.path.join(HERE, 'carrier-touch.net')
    out = argv[1] if len(argv) > 1 else os.path.join(HERE, 'carrier-touch-unplaced.kicad_pcb')
    comps, nets = read_netlist(src)
    libs = lib_paths()
    board = pcbnew.NewBoard(out)
    fps, errors, pending = {}, [], []
    for k, (ref, value, fpid) in enumerate(comps):
        if fpid in PENDING:
            pending.append(ref)
            continue
        lib, name = fpid.split(':', 1)
        if lib not in libs:
            errors.append('%s: library %s not in fp-lib-table' % (ref, lib))
            continue
        fp = pcbnew.FootprintLoad(libs[lib], name)
        if fp is None:
            errors.append('%s: footprint %s not found in %s' % (ref, name, libs[lib]))
            continue
        fp.SetReference(ref)
        fp.SetValue(value)
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(10 + 12 * (k % 8)), pcbnew.FromMM(10 + 12 * (k // 8))))
        board.Add(fp)
        fps[ref] = fp
    assigned = 0
    for name, nodes in nets:
        net = pcbnew.NETINFO_ITEM(board, name)
        board.Add(net)
        for ref, pin in nodes:
            if ref in pending:
                continue
            if ref not in fps:
                continue
            pads = [p for p in fps[ref].Pads() if p.GetNumber() == pin]
            if not pads:
                errors.append('%s has no pad %s (net %s)' % (ref, pin, name))
                continue
            for p in pads:
                p.SetNet(net)
                assigned += 1
    pcbnew.SaveBoard(out, board)
    print('KiCad %s: %d footprints loaded, %d pads given nets, %d nets; pending (no footprint yet): %s'
          % (pcbnew.Version(), len(fps), assigned, len(nets), ', '.join(pending) or 'none'))
    for e in errors:
        print('ERROR ' + e)
    print('saved %s' % out)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
