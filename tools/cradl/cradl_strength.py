#!/usr/bin/env python3
"""cradl_strength.py -- how thick a CRADL case's walls must be, for its resin and the loads it meets.

    python cradl_strength.py CONFIG.json CRADL_OUT [--resin NAME] [--all] [--apply] [--size 1.4]

Each load is solved by finite elements on the printed part it lands on, at the thickness the case
has now (t0). The walls are thin panels that bend, so stress goes as 1/t^2 and deflection as 1/t^3:
the thickness the load needs is

    t = t0 * max(sqrt(stress / allowable), cbrt(deflection / limit)),  at least min_wall

for the wall parameter the load governs (back_wall, top_wall or wall). Each parameter takes the
largest any of its loads needs. The scaling is the plate's, and a wall's ribs, corners and bosses
make it only approximate, so --apply writes the thicknesses into CONFIG (rounded up to 0.1 mm), and
cradl.sh then this again confirm them; repeat until they hold (doc/CRADL.md).

CRADL_OUT is cradl.sh's output directory (board.json, report.json, one STEP per piece). The pieces
are in the board's frame (x = X, y = -Y, z = 0 at the board's front: cradl_case.py moves them so).
CONFIG is the case's cradl.json, read for:

  material   {"catalog": "hw/materials/resins.json", "name": "Blu"}: the resin, a catalog entry whose
             name contains this (first match); its yield (or tensile) stress over safety_factor is
             the allowable, its modulus gives the deflections
  safety_factor  (3): printed resin is weaker than its coupons (layers, voids, post-cure, creep)
  poisson    (0.38): no sheet gives it; typical of cured acrylates
  min_wall   (0.8): the thinnest wall the printer and resin hold to
  wall_max   {"back_wall": 1.5, ...}: the room each wall parameter has; past it a wall stays at its
             maximum and takes ribs instead, sized so a strip of the wall (the load's patch wide)
             with one rib is as stiff and strong as the thicker wall: under the panel (back), over
             it (front), standing in from a side wall; --apply writes them to the config's 'ribs',
             cradl_case.py builds them into the skin before the reliefs are cut, so a rib steps round
             every part. A rib never takes the case past its own extent.
  rib        {"width": wall's thickness, "max": 4.0}: a rib's width and the most it may stand
  loads[].rib_along  "x" or "y": the rib's direction across a back or front panel (default: the
             board's shorter side, the shorter span)
  loads      a list of {name, piece, governs, at, push, force, radius, limit}:
               governs: the config's wall parameter this load sizes (back_wall, top_wall, wall)
               at:     [X, Y] on the board, {"ref": "U1"} (a footprint's position), {"pocket": 0}
                       (a CRADL pocket's centre) or {"edge": "+y"} (the middle of that side of the
                       piece, at mid-height)
               push:   "+z", "-z", "+x", "-x", "+y", "-y": the force's direction in the piece's frame;
                       it lands on the outermost faces facing against it, within radius (mm, 4) of at
               force:  N, spread evenly over that patch
               limit:  the deflection allowed at the patch, mm (the config's clear: past it the
                       part touches what it clears)

Supports: each piece is held at its screw and insert holes (every face within the counterbore's
radius of a hole's axis is fixed), and rests, free to slide, on the faces where it meets the board
or the other piece (the board's back at z = -thickness, the parting plane at z = 0, facing it:
only the normal displacement is held, and only pushes towards them are realistic).

Elements: quadratic tetrahedra (scikit-fem) on a gmsh mesh of the piece's STEP. Linear elastic and
isotropic, so stress does not depend on the modulus and deflection goes as 1/E: one solve per load
gives every resin in the catalog, which --all lists. Stresses within 1.5 mm of a hole's axis region
are left out of the maximum (a fully fixed hole is stiffer than a screw is: it raises stress there
falsely).

Needs: gmsh, scikit-fem, meshio, scipy, numpy (pyamg if present). Not a substitute for printing
and breaking one: the sheets give no layer anisotropy, creep or fatigue.
"""
import argparse
import json
import os
import re
import sys
import tempfile

import numpy as np

AXES = {'x': 0, 'y': 1, 'z': 2}


def lower(v):
    """a sheet's value: a number, or 'a-b' (the lower end)"""
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r'\s*([0-9.]+)', str(v))
    return float(m.group(1)) if m else None


def flat(mech):
    """the mechanical table, or its most-cured column where a sheet gives several cure states"""
    if any(isinstance(v, dict) for k, v in mech.items() if k != 'methods'):
        cols = [k for k, v in mech.items() if isinstance(v, dict) and k != 'methods']
        return mech[cols[-1]]
    return mech


def strength_of(mech):
    m = flat(mech)
    for k in ('tensile_yield_mpa', 'tensile_mpa', 'tensile_break_mpa'):
        if k in m and lower(m[k]):
            return lower(m[k]), k
    return None, None


def modulus_of(mech):
    m = flat(mech)
    for k in ('youngs_modulus_mpa', 'tensile_modulus_mpa', 'flexural_modulus_mpa', 'flexural_modulus_mpa_corrected'):
        if k in m and lower(m[k]):
            return lower(m[k]), k
    return None, None


def resins(catalog):
    data = json.load(open(catalog))
    out = []
    for r in data['resins']:
        s, sk = strength_of(r.get('mechanical', {}))
        e, ek = modulus_of(r.get('mechanical', {}))
        if s and e:
            hdt = None
            m = flat(r['mechanical'])
            for k in ('hdt_c_0_455mpa', 'hdt_c_0_45mpa', 'hdt_c'):
                if k in m:
                    hdt = lower(m[k])
                    break
            out.append({'name': '%s %s' % (r['maker'], r['name']), 'strength': s, 'strength_key': sk,
                        'modulus': e, 'modulus_key': ek, 'hdt': hdt,
                        'elongation': lower(m.get('elongation_break_pct', 'nan') or 'nan') if 'elongation_break_pct' in m else None})
    return out


def needed(t0, stress, allowable, deflection, limit, min_wall):
    """the wall a load needs: a bending panel's stress goes as 1/t^2, its deflection as 1/t^3"""
    ks, kd = (stress / allowable) ** 0.5, (deflection / limit) ** (1 / 3)
    return max(t0 * max(ks, kd), min_wall), ('stress' if ks >= kd else 'deflection')


def tee(t, h, spacing, width):
    """a strip of panel, spacing wide and t thick, with one rib width wide standing h off it: its
    second moment and its section modulus (to the fibre farthest from the neutral axis)"""
    a1, a2 = spacing * t, width * h
    zc = (a1 * t / 2 + a2 * (t + h / 2)) / (a1 + a2)
    i = spacing * t ** 3 / 12 + a1 * (zc - t / 2) ** 2 + width * h ** 3 / 12 + a2 * (t + h / 2 - zc) ** 2
    return i, i / max(zc, t + h - zc)


def rib_height(t, t_need, spacing, width, h_max):
    """the shortest rib (0.1 mm steps) that makes a t-thick strip as stiff and as strong as a
    t_need-thick one, and its width: width first, widened in 0.2 mm steps to 2 t where height alone
    cannot (a tall thin rib is stiff, but its tip is the farthest fibre and over-stressed);
    (None, None) if no rib under h_max does"""
    i_need, z_need = spacing * t_need ** 3 / 12, spacing * t_need ** 2 / 6
    w = width
    while w <= max(width, 2 * t) + 1e-9:
        h = 0.1
        while h <= h_max + 1e-9:
            i, z = tee(t, h, spacing, w)
            if i >= i_need and z >= z_need:
                return round(h, 1), round(w, 1)
            h += 0.1
        w += 0.2
    return None, None


def mesh_step(path, size):
    import gmsh
    gmsh.initialize(['', '-noenv'])
    gmsh.option.setNumber('General.Terminal', 0)
    gmsh.option.setNumber('General.NumThreads', 4)
    gmsh.model.add('piece')
    gmsh.model.occ.importShapes(path)
    gmsh.model.occ.synchronize()
    gmsh.option.setNumber('Mesh.MeshSizeMax', size)
    gmsh.option.setNumber('Mesh.MeshSizeMin', size / 5)
    gmsh.option.setNumber('Mesh.MeshSizeFromCurvature', 8)
    gmsh.option.setNumber('Mesh.Algorithm3D', 10)            # HXT
    gmsh.option.setNumber('Mesh.ElementOrder', 1)
    gmsh.model.mesh.generate(3)
    fd, msh = tempfile.mkstemp(suffix='.msh')
    os.close(fd)
    gmsh.option.setNumber('Mesh.MshFileVersion', 2.2)
    gmsh.write(msh)
    gmsh.finalize()
    import meshio
    from skfem import MeshTet
    mio = meshio.read(msh)
    os.unlink(msh)
    tets = np.vstack([c.data for c in mio.cells if c.type == 'tetra'])
    used = np.unique(tets)
    remap = -np.ones(len(mio.points), dtype=int)
    remap[used] = np.arange(len(used))
    return MeshTet(mio.points[used].T.copy(), remap[tets].T.copy())


def facet_geometry(m, facets):
    p = m.p[:, m.facets[:, facets]]                     # 3 x 3 x n
    c = p.mean(axis=1)
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0], axis=0)
    n /= np.linalg.norm(n, axis=0) + 1e-30
    return c, n


def solve_piece(m, fixed_fn, planes, loads, poisson):
    """loads: [(facets, direction vector, force)]; returns per load (u, basis, vm per element)"""
    from skfem import Basis, ElementTetP2, ElementVector, FacetBasis, asm, condense, LinearForm
    from skfem.models.elasticity import linear_elasticity, lame_parameters
    from scipy.sparse.linalg import spsolve
    e = ElementVector(ElementTetP2())
    ib = Basis(m, e)
    lam, mu = lame_parameters(1.0, poisson)               # E = 1: stresses hold for any E, u scales 1/E
    K = asm(linear_elasticity(lam, mu), ib)
    bf = m.boundary_facets()
    c, n = facet_geometry(m, bf)
    fixed = fixed_fn(c, n)
    dofs = [ib.get_dofs(bf[fixed]).all()] if fixed.any() else []
    for z in planes:                                       # rests on: hold the normal displacement
        on = (np.abs(c[2] - z) < 0.02) & (np.abs(n[2]) > 0.95) & ~fixed
        if on.any():
            dofs.append(ib.get_dofs(bf[on]).all('u^3'))
    D = np.unique(np.concatenate(dofs)) if dofs else np.array([], dtype=int)
    try:
        import pyamg
    except ImportError:
        pyamg = None
    out = []
    rigid = None
    for facets, direction, force in loads:
        fb = FacetBasis(m, e, facets=facets)
        area = asm(LinearForm(lambda v, w: v + 0 * w.x[0]), FacetBasis(m, ElementTetP2(), facets=facets)).sum()
        t = np.asarray(direction, dtype=float) * force / area

        @LinearForm
        def traction(v, w):
            return t[0] * v.value[0] + t[1] * v.value[1] + t[2] * v.value[2]
        f = asm(traction, fb)
        A, b, x, I = condense(K, f, D=D)
        sol = None
        if pyamg is not None:                              # elasticity's near-nullspace: the rigid modes
            if rigid is None:
                xyz = ib.doflocs                           # 3 x dofs: each dof's point
                B = np.zeros((ib.N, 6))
                d0 = np.zeros(ib.N, dtype=int)             # each dof's component
                for k, name in enumerate(('u^1', 'u^2', 'u^3')):
                    d0[ib.get_dofs().all(name)] = k
                for k in range(3):
                    B[d0 == k, k] = 1.0                    # translations
                X, Y, Z = xyz
                # rotations about x, y, z: (0, -z, y), (z, 0, -x), (-y, x, 0)
                B[d0 == 1, 3] = -Z[d0 == 1]; B[d0 == 2, 3] = Y[d0 == 2]
                B[d0 == 0, 4] = Z[d0 == 0];  B[d0 == 2, 4] = -X[d0 == 2]
                B[d0 == 0, 5] = -Y[d0 == 0]; B[d0 == 1, 5] = X[d0 == 1]
                rigid = pyamg.smoothed_aggregation_solver(A.tocsr(), B=B[I], symmetry='symmetric',
                                                          strength='symmetric', max_coarse=3000)
            resid = []
            s1 = rigid.solve(b, tol=1e-10, accel='cg', maxiter=600, residuals=resid)
            if resid and resid[-1] <= 1e-8 * resid[0]:
                sol = s1
        if sol is None:
            sol = spsolve(A.tocsc(), b)
        u = x.copy()
        u[I] = sol
        w = ib.interpolate(u)
        G = w.grad                                         # 3 x 3 x elements x points
        eps = 0.5 * (G + G.transpose(1, 0, 2, 3))
        tr = eps[0, 0] + eps[1, 1] + eps[2, 2]
        s = 2 * mu * eps
        for i in range(3):
            s[i, i] += lam * tr
        vm = np.sqrt(0.5 * ((s[0, 0] - s[1, 1]) ** 2 + (s[1, 1] - s[2, 2]) ** 2 + (s[2, 2] - s[0, 0]) ** 2)
                     + 3 * (s[0, 1] ** 2 + s[1, 2] ** 2 + s[2, 0] ** 2))
        out.append((u, ib, vm.max(axis=1), area))
    return out, int(fixed.sum()), int(K.shape[0])


def patch(m, point, push, radius):
    sign = 1 if push[0] == '+' else -1
    ax = AXES[push[1]]
    bf = m.boundary_facets()
    c, n = facet_geometry(m, bf)
    others = [i for i in range(3) if i != ax]
    near = np.ones(bf.shape[0], dtype=bool)
    for i in others:
        if point[i] is not None:
            near &= np.abs(c[i] - point[i]) < radius
    near &= np.hypot(*[c[i] - point[i] for i in others if point[i] is not None]) < radius \
        if all(point[i] is not None for i in others) else near
    near &= np.abs(n[ax]) > 0.9
    if not near.any():
        return None
    # the outermost faces against the push: a push +z lands on the lowest faces
    coord = c[ax][near]
    edge = coord.min() if sign > 0 else coord.max()
    pick = near.copy()
    pick[near] = np.abs(coord - edge) < 0.3
    return bf[pick]


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('config')
    ap.add_argument('out')
    ap.add_argument('--resin')
    ap.add_argument('--catalog')
    ap.add_argument('--size', type=float, default=1.4)
    ap.add_argument('--all', action='store_true', help='every resin in the catalog')
    ap.add_argument('--apply', action='store_true', help="write the chosen resin's thicknesses into CONFIG")
    a = ap.parse_args(argv[1:])
    cfg = json.load(open(a.config))
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mat = cfg.get('material', {})
    catalog = a.catalog or os.path.join(root, mat.get('catalog', 'hw/materials/resins.json'))
    want = a.resin or mat.get('name', 'Blu')
    cat = resins(catalog)
    chosen = next((r for r in cat if want.lower() in r['name'].lower()), None)
    if chosen is None:
        raise SystemExit('cradl_strength.py: no resin matching %r with strength and modulus in %s' % (want, catalog))
    sf = cfg.get('safety_factor', 3.0)
    nu = cfg.get('poisson', 0.38)
    spec = json.load(open(os.path.join(a.out, 'board.json')))
    report = json.load(open(os.path.join(a.out, 'report.json')))
    t = spec['board']['thickness']
    holes = [(h['x'], -h['y']) for h in spec['holes']]
    screw = cfg.get('screw', [3.4, 6.2, 2.2])
    insert = cfg.get('insert', [4.0, 4.6])
    hole_r = max(screw[1], insert[0]) / 2
    clear = cfg.get('clear', 0.25)
    by_piece = {}
    for ld in cfg.get('loads', []):
        by_piece.setdefault(ld['piece'], []).append(ld)
    results = []
    for piece in report['files']:
        lds = by_piece.get(piece, [])
        if not lds:
            continue
        m = mesh_step(os.path.join(a.out, piece + '.step'), a.size)
        zlo, zhi = m.p[2].min(), m.p[2].max()
        planes = [z for z in (-t, 0.0) if zlo - 1e-6 <= z <= zhi + 1e-6]
        wanted = []
        for ld in lds:
            at, push = ld['at'], ld['push']
            ax = AXES[push[1]]
            if isinstance(at, list):
                pt = [at[0], -at[1], None]
            elif 'ref' in at:
                fp = next(f for f in spec['footprints'] if f['ref'] == at['ref'])
                pt = [fp['pos'][0], -fp['pos'][1], None]
            elif 'pocket' in at:
                b = spec['pockets'][at['pocket']]['box']
                pt = [(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2, None]
            elif 'edge' in at:
                e = at['edge']
                pt = [(m.p[0].min() + m.p[0].max()) / 2, (m.p[1].min() + m.p[1].max()) / 2, None]
                i = AXES[e[1]]
                pt[i] = m.p[i].max() if e[0] == '+' else m.p[i].min()
            else:
                raise SystemExit('cradl_strength.py: load %r: no position' % ld['name'])
            if ax != 2 and pt[2] is None:
                pt[2] = (zlo + zhi) / 2
            pt_b = list(pt)
            pt[ax] = None
            fac = patch(m, pt, push, ld.get('radius', 4.0))
            if fac is None or len(fac) == 0:
                raise SystemExit('cradl_strength.py: load %r: no face found there' % ld['name'])
            d = [0.0, 0.0, 0.0]
            d[ax] = 1.0 if push[0] == '+' else -1.0
            wanted.append((ld, fac, d, pt_b))
        def at_holes(c, n):
            fixed = np.zeros(c.shape[1], dtype=bool)
            for hx, hy in holes:
                fixed |= np.hypot(c[0] - hx, c[1] - hy) < hole_r + 0.3
            return fixed
        sols, nfixed, ndof = solve_piece(m, at_holes, planes, [(f, d, ld['force']) for ld, f, d, _ in wanted], nu)
        cen = m.p[:, m.t].mean(axis=1)
        away = np.ones(m.t.shape[1], dtype=bool)
        for hx, hy in holes:
            away &= np.hypot(cen[0] - hx, cen[1] - hy) > hole_r + 1.5
        for (ld, fac, d, pt_b), (u, ib, vm, area) in zip(wanted, sols):
            nodes = np.unique(m.facets[:, fac])
            ux = u[ib.nodal_dofs]                          # 3 x vertices (E = 1)
            defl1 = np.abs(ux[AXES[ld['push'][1]], nodes]).max()
            k = int(np.argmax(np.where(away, vm, 0)))
            res = {'load': ld['name'], 'piece': piece, 'governs': ld['governs'], 't0_mm': cfg[ld['governs']],
                   'push': ld['push'], 'at_board': [round(float(pt_b[0]), 2), round(float(-pt_b[1]), 2)],
                   'z_mm': [round(float(zlo), 2), round(float(zhi), 2)], 'radius': ld.get('radius', 4.0),
                   'rib_along': ld.get('rib_along'),
                   'force_n': ld['force'], 'patch_mm2': round(float(area), 1),
                   'max_von_mises_mpa': round(float(vm[away].max()), 2),
                   'at_mm': [round(float(v), 1) for v in (cen[0, k], -cen[1, k], cen[2, k])],
                   'deflection_e1': float(defl1), 'limit_mm': ld.get('limit', clear),
                   'mesh': {'tets': int(m.t.shape[1]), 'dofs': ndof, 'fixed_faces': nfixed}}
            results.append(res)
    min_wall = cfg.get('min_wall', 0.8)
    wall_max = cfg.get('wall_max', {})
    rib_cfg = cfg.get('rib', {})
    ox0, oy0, ox1, oy1 = spec['board']['outline']
    ec = cfg.get('edge_clear', 0.3)

    def place(res, h, width):
        """a rib for a load: across the panel through the load's point, or in from the side wall"""
        x, y = res['at_board']
        p = res['push']
        if p[1] == 'z':
            along = res['rib_along'] or ('y' if (oy1 - oy0) <= (ox1 - ox0) else 'x')
            fr, to = ([x, oy0 - ec], [x, oy1 + ec]) if along == 'y' else ([ox0 - ec, y], [ox1 + ec, y])
            return {'piece': res['piece'], 'from': fr, 'to': to, 'width': width, 'height': h, 'load': res['load']}
        # a side wall: a rib standing in from its inner face (board frame: case y = -Y)
        if p[1] == 'y':
            wall_y = oy0 - ec if p[0] == '-' else oy1 + ec      # a push -y lands on the case's +y side: board Y min
            inward = 1 if p[0] == '-' else -1
            fr, to = [x, wall_y], [x, wall_y + inward * h]
        else:
            wall_x = ox1 + ec if p[0] == '-' else ox0 - ec
            inward = -1 if p[0] == '-' else 1
            fr, to = [wall_x, y], [wall_x + inward * h, y]
        return {'piece': res['piece'], 'from': fr, 'to': to, 'width': width, 'z': res['z_mm'], 'load': res['load']}
    table = []
    for r in (cat if a.all else [chosen]):
        allow = r['strength'] / sf
        rows, need, ribs = [], {}, []
        for res in results:
            d = res['deflection_e1'] / r['modulus']
            t0 = res['t0_mm']
            t, by = needed(t0, res['max_von_mises_mpa'], allow, d, res['limit_mm'], min_wall)
            row = {'load': res['load'], 'governs': res['governs'], 't0_mm': t0,
                   'stress_mpa': res['max_von_mises_mpa'], 'allowable_mpa': round(allow, 1),
                   'deflection_mm': round(d, 3), 'limit_mm': res['limit_mm'],
                   'set_by': by, 'needs_mm': round(t, 2)}
            tmax = wall_max.get(res['governs'])
            if tmax is not None and t > tmax:              # no room: the wall at its most, and a rib
                width = rib_cfg.get('width', tmax)
                spacing = 2 * res['radius']
                h, width = rib_height(tmax, t, spacing, width, rib_cfg.get('max', 4.0))
                row['rib'] = place(res, h, width) if h else 'no room: a rib would stand over %.1f mm' % rib_cfg.get('max', 4.0)
                if h:
                    ribs.append(row['rib'])
                t = tmax
            rows.append(row)
            need[res['governs']] = max(need.get(res['governs'], 0), t)
        table.append({'resin': r['name'], 'strength_mpa': r['strength'], 'strength_from': r['strength_key'],
                      'modulus_mpa': r['modulus'], 'hdt_c': r['hdt'], 'rows': rows,
                      'walls_mm': {k: round(v, 2) for k, v in need.items()}, 'ribs': ribs})
    out = {'material': chosen['name'], 'safety_factor': sf, 'poisson': nu, 'mesh_size_mm': a.size,
           'loads': results, 'resins': table}
    for res in results:
        res.pop('deflection_e1')
    json.dump(out, open(os.path.join(a.out, 'strength.json'), 'w'), indent=1)
    for tb in table:
        print('%s (allowable %.1f MPa = %s %.0f / %.1f; E %.0f MPa; HDT %s C): %s'
              % (tb['resin'], tb['strength_mpa'] / sf, tb['strength_from'], tb['strength_mpa'], sf, tb['modulus_mpa'],
                 tb['hdt_c'], ', '.join('%s %.2f mm' % kv for kv in sorted(tb['walls_mm'].items()))))
        if not a.all or tb['resin'] == chosen['name']:
            for x in tb['rows']:
                print('    %-50s %-9s at %.2f: %6.2f MPa (allow %.1f), %.3f mm (limit %.2f) -> %.2f mm, by %s%s'
                      % (x['load'][:50], x['governs'], x['t0_mm'], x['stress_mpa'], x['allowable_mpa'],
                         x['deflection_mm'], x['limit_mm'], x['needs_mm'], x['set_by'],
                         '' if 'rib' not in x else ('; ' + x['rib'] if isinstance(x['rib'], str) else
                                                    '; past its room: a rib %.1f wide, %.1f mm'
                                                    % (x['rib']['width'], x['rib'].get('height') or
                                                       abs((x['rib']['to'][0] - x['rib']['from'][0]) + (x['rib']['to'][1] - x['rib']['from'][1]))))))
    if a.apply:
        import math
        mine = next(tb for tb in table if tb['resin'] == chosen['name'])
        for k, v in mine['walls_mm'].items():
            cfg[k] = math.ceil(v * 10 - 1e-9) / 10
        cfg['ribs'] = [x for x in cfg.get('ribs', []) if 'load' not in x] + mine['ribs']   # keep hand-placed ones
        json.dump(cfg, open(a.config, 'w'), indent=1)
        open(a.config, 'a').write('\n')
        print('wrote %s: %s; %d ribs' % (a.config, ', '.join('%s %.1f' % (k, cfg[k]) for k in sorted(mine['walls_mm'])),
                                         len(mine['ribs'])))
    for res in results:
        print('  %s: %s, peak at %s (board X, Y, z), %d tets' % (res['piece'], res['load'], res['at_mm'], res['mesh']['tets']))


if __name__ == '__main__':
    main(sys.argv)
