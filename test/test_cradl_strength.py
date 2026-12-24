#!/usr/bin/env python3
"""test_cradl_strength.py -- tools/cradl/cradl_strength.py against beam theory, and its reading of
the resin catalog.

A cantilever 40 x 10 x 1 mm, its root fixed, 1 N down on its tip face: Euler-Bernoulli gives a tip
deflection of P L^3 / (3 E I) and a root stress of P L c / I (I = b t^3 / 12). Quadratic
tetrahedra with about one element through the thickness should land within 10 % of both. Skips
(exit 0, says so) without gmsh and scikit-fem.

    python3 test/test_cradl_strength.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools', 'cradl'))
import cradl_strength as cs   # noqa: E402

fails = 0


def check(what, ok, detail=''):
    global fails
    print('%s %s %s' % ('ok  ' if ok else 'FAIL', what, detail))
    fails += not ok


# the catalog: strength and modulus from each sheet's own keys, the lower end of a range
cat = {r['name']: r for r in cs.resins(os.path.join(HERE, '..', 'hw', 'materials', 'resins.json'))}
blu = next(v for k, v in cat.items() if 'Blu' in k)
check('Blu: yield, not break', blu['strength'] == 51 and blu['strength_key'] == 'tensile_yield_mpa', str(blu))
check('Blu: modulus 1800', blu['modulus'] == 1800)
grey = next(v for k, v in cat.items() if 'Grey (V5)' in k)
check('Formlabs Grey V5: the most-cured column', grey['strength'] == 62 and grey['modulus'] == 2675, str(grey))
tough = next(v for k, v in cat.items() if 'Tough 2.0' in k)
check('a range: its lower end', tough['strength'] == 30, str(tough))

try:
    import gmsh  # noqa: F401
    import skfem  # noqa: F401
except ImportError:
    print('skip: the cantilever needs gmsh and scikit-fem')
    sys.exit(1 if fails else 0)

import gmsh  # noqa: E402
import numpy as np  # noqa: E402

L, b, t, P, E = 40.0, 10.0, 1.0, 1.0, 1800.0


def cantilever(t):
    gmsh.initialize(['', '-noenv'])
    gmsh.option.setNumber('General.Terminal', 0)
    gmsh.model.occ.addBox(0, 0, 0, L, b, t)
    gmsh.model.occ.synchronize()
    fd, step = tempfile.mkstemp(suffix='.step')
    os.close(fd)
    gmsh.write(step)
    gmsh.finalize()
    m = cs.mesh_step(step, 1.0)
    os.unlink(step)
    bf = m.boundary_facets()
    c, n = cs.facet_geometry(m, bf)
    end = bf[np.abs(c[0] - L) < 1e-6]
    sols = cs.solve_piece(m, lambda c, n: np.abs(c[0]) < 1e-6, [], [(end, [0, 0, -1], P)], 0.38)[0]
    u, ib, vm, area = sols[0]
    cen = m.p[:, m.t].mean(axis=1)
    root = (cen[0] > 2) & (cen[0] < 6)
    return m, end, sols, np.abs(u[ib.nodal_dofs][2, np.unique(m.facets[:, end])]).mean() / E, vm[root].max()


m, _, _, _, _ = cantilever(t)
tip = cs.patch(m, [L, b / 2, t / 2], '-x', 20.0)     # the tip's end face (a -x push lands on +x faces)
# load down (-z) on the tip face: patch picks faces by the push axis, so pick the end face directly
bf = m.boundary_facets()
c, n = cs.facet_geometry(m, bf)
end = bf[np.abs(c[0] - L) < 1e-6]
sols, nfixed, ndof = cs.solve_piece(m, lambda c, n: np.abs(c[0]) < 1e-6, [], [(end, [0, 0, -1], P)], 0.38)
u, ib, vm, area = sols[0]
ux = u[ib.nodal_dofs]
defl = np.abs(ux[2, np.unique(m.facets[:, end])]).mean() / E
I = b * t ** 3 / 12
want_d = P * L ** 3 / (3 * E * I)
cen = m.p[:, m.t].mean(axis=1)
root = (cen[0] > 2) & (cen[0] < 6)                   # past the fixed face's singular corner
s_fe = vm[root].max()
want_s = P * (L - 2) * (t / 2) / I                   # at x = 2 mm
check('tip deflection within 10 %', abs(defl - want_d) / want_d < 0.10, '%.2f mm, theory %.2f' % (defl, want_d))
check('root stress within 10 %', abs(s_fe - want_s) / want_s < 0.10, '%.1f MPa, theory %.1f' % (s_fe, want_s))
check('area of the tip face', abs(area - b * t) < 1e-6, '%.3f' % area)
check('the patch finder finds the tip face', tip is not None and len(tip) == len(end))

# the thickness rule: what it assumes (stress 1/t^2, deflection 1/t^3) and what it gives
_, _, _, d2, s2 = cantilever(2 * t)
check('twice as thick: a quarter the stress', abs(s_fe / s2 - 4) < 0.4, '%.2f x' % (s_fe / s2))
check('twice as thick: an eighth the deflection', abs(defl / d2 - 8) < 0.8, '%.2f x' % (defl / d2))
tn, by = cs.needed(1.0, s_fe, s_fe / 4, defl, defl, 0.8)
check('four times the allowable stress: twice the wall, set by stress', abs(tn - 2.0) < 1e-9 and by == 'stress', '%.2f %s' % (tn, by))
tn, by = cs.needed(1.0, 1.0, 10.0, 8.0, 1.0, 0.8)
check('eight times the deflection allowed: twice the wall, set by deflection', abs(tn - 2.0) < 1e-9 and by == 'deflection')
check('never under min_wall', cs.needed(1.0, 0.01, 10.0, 0.001, 1.0, 0.8)[0] == 0.8)
sys.exit(1 if fails else 0)
