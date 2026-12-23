#!/usr/bin/env python3
"""test_antenna_grid.py -- the regression checks for hw/sim/antenna_placement.py, cheap enough
for CI (no placement is simulated to its end):

  1. The grid around the antenna is the same in every case. The placements are compared
     with each other, so a case whose geometry re-spaces the grid near the antenna moves
     its resonance by itself: the first run of 22 December 2026 did that by 130-150 MHz
     (doc/CARRIER.md, "Antenna placement (simulation)"). Checked: every line of the
     baseline's grid in the box around the antenna is in every case's, unmoved, and what a
     case adds there is at most one line per axis, on an edge of that case's own geometry
     (a carrier edge, a cut-out, the panel), which the solver must have a line on.
  2. The measurement method: a half-wave dipole in free space radiates what it accepts
     (radiation efficiency 1, directivity near 2.15 dBi), as antenna_placement.py measures
     both. openEMS's build and this method, checked together.

    OPENEMS_PYTHON=~/opt/openEMS/venv/bin/python python3 -I test/test_antenna_grid.py

Runs itself under OPENEMS_PYTHON (an interpreter that imports CSXCAD and openEMS).
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOL = 1e-6                                     # mm

fails = 0


def check(what, ok, detail=''):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok or not detail else '  (%s)' % detail))
    fails += 0 if ok else 1


def geometry_edges(A, case):
    """Per axis, the coordinates of this case's own geometry: carrier edge, cut-out, panel."""
    edge, cut, panel = A.geometry(case)
    out = {'x': set(), 'y': {edge}, 'z': set()}
    if cut is not None:
        (x0, y0), (x1, y1) = cut
        out['x'] |= {x0, x1}
        out['y'] |= {y0, y1}
    if panel is not None:
        for i, d in enumerate('xyz'):
            out[d] |= {panel[0][i], panel[1][i]}
    kx0, kx1, ky0, ky1, kz = A.carrier(case)
    out['x'] |= {kx0, kx1}
    out['y'] |= {ky0, ky1}
    out['z'] |= {kz, kz + A.CAR_T / 2, kz + A.CAR_T}
    hole = A.notch(case)
    if hole is not None:
        out['x'] |= {hole[0], hole[1]}
        out['y'] |= {hole[2], hole[3]}
    return out


def grid_check(A):
    tune = {'ret': A.IFA['ret'], 'short_dx': A.IFA['short_dx'], 'lossless': False, 'margin': 45.0,
            'no_carrier': False, 'no_pins': False, 'end': 1e-6, 'nrts': 1000, 'fine': 0.4,
            'numThreads': 0, 'engine': ''}
    pad = 4.0
    box = {'x': (-A.MOD_W / 2 - pad, A.MOD_W / 2 + pad), 'y': (A.GND_END - pad, A.MOD_L + pad),
           'z': (A.Z_MOD - pad, A.Z_TOP + pad)}

    def near(case):
        built = A.build(case, tempfile.mkdtemp(prefix='antgrid-'), tune)   # kept: the grid is its
        mesh = built[3]
        return {d: sorted(v for v in mesh.GetLines(d) if box[d][0] - TOL <= v <= box[d][1] + TOL)
                for d in 'xyz'}

    base = near('edge')
    print(' the grid around the antenna (%s lines in x, y, z), case by case' %
          ', '.join(str(len(base[d])) for d in 'xyz'))
    cases = [c for c in A.CASES if c != 'edge'] + ['panel_meshonly_15', 'panel_side_5', 'panel_small_10']
    for case in cases:
        lines, edges = near(case), geometry_edges(A, case)
        problems = []
        for d in 'xyz':
            missing = [b for b in base[d] if not any(abs(b - v) < TOL for v in lines[d])]
            extra = [v for v in lines[d] if not any(abs(b - v) < TOL for b in base[d])]
            foreign = [v for v in extra if not any(abs(v - e) < TOL for e in edges[d])]
            if missing:
                problems.append('%s: baseline lines moved or gone %s' % (d, [round(v, 3) for v in missing[:4]]))
            if foreign:
                problems.append('%s: lines off its geometry %s' % (d, [round(v, 3) for v in foreign[:4]]))
            if len(extra) > 1:
                problems.append('%s: %d lines added' % (d, len(extra)))
        check('%s: the baseline grid unchanged; what it adds, its own edges' % case, not problems,
              '; '.join(problems))


def dipole_check():
    import numpy as np
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS
    from openEMS.physical_constants import C0
    f0, fc = 2.45e9, 1e9
    half = C0 / f0 / 2 * 0.95 / 1e-3 / 2              # mm
    fdtd = openEMS(NrTS=60000, EndCriteria=1e-4)
    fdtd.SetGaussExcite(f0, fc)
    fdtd.SetBoundaryCond(['MUR'] * 6)
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    mesh = csx.GetGrid()
    mesh.SetDeltaUnit(1e-3)
    pec = csx.AddMetal('pec')
    gap = 0.5
    pec.AddBox([0, 0, gap], [0, 0, half], priority=10)
    pec.AddBox([0, 0, -half], [0, 0, -gap], priority=10)
    port = fdtd.AddLumpedPort(1, 73, [0, 0, -gap], [0, 0, gap], 'z', 1.0, priority=5)
    mesh.AddLine('x', [-100, 0, 100])
    mesh.AddLine('y', [-100, 0, 100])
    mesh.AddLine('z', [-130, -half, -gap, gap, half, 130])
    mesh.SmoothMeshLines('all', C0 / (f0 + fc) / 1e-3 / 20, 1.4)
    nf2ff = fdtd.CreateNF2FFBox()
    path = tempfile.mkdtemp(prefix='dipole-')
    fdtd.Run(path, cleanup=True, verbose=0)
    port.CalcPort(path, np.array([f0]))
    ff = nf2ff.CalcNF2FF(path, f0, np.arange(0, 181, 5.0), np.arange(-180, 181, 5.0), verbose=0)
    eff = float(ff.Prad[0]) / float(np.real(port.P_acc[0]))
    dmax = 10 * np.log10(float(ff.Dmax[0]))
    print(' the measurement method, on a half-wave dipole')
    check('radiated over accepted power is 1 (%.4f)' % eff, abs(eff - 1) < 0.02)
    check('directivity near a dipole\'s 2.15 dBi (%.2f dBi)' % dmax, 2.0 < dmax < 2.5)


def main():
    py = os.environ.get('OPENEMS_PYTHON')
    # not by comparing paths: a venv's python is a symlink to the system's, its own only by
    # where it starts from
    if py and not os.environ.get('TEST_ANTENNA_GRID_CHILD'):
        return subprocess.call([py, os.path.abspath(__file__)] + sys.argv[1:],
                               env=dict(os.environ, TEST_ANTENNA_GRID_CHILD='1'))
    sys.path.insert(0, os.path.join(ROOT, 'hw', 'sim'))
    try:
        import antenna_placement as A
    except ImportError as e:
        print('test_antenna_grid: needs openEMS (set OPENEMS_PYTHON): %s' % e)
        return 1
    print('antenna_placement.py: the grid and the method')
    grid_check(A)
    dipole_check()
    print('test_antenna_grid: %s' % ('all checks passed' if not fails else '%d FAILURES' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
