"""cradl_case.py -- a two-part CRADL case (Conformal Relief and Direct Contact Layout: doc/CRADL.md)
for any KiCad board, from its 3D export. Runs in FreeCAD (freecadcmd), whose geometry is
OpenCASCADE's:

    CRADL_BOARD=board.json CRADL_STEP=board.step CRADL_CONFIG=cradl.json CRADL_OUT=outdir \\
        freecadcmd tools/cradl/cradl_case.py

board.json is tools/cradl/cradl_board.py's; board.step is the populated board from
`kicad-cli pcb export step --subst-models` (every part where KiCad puts it); cradl.json the
board's numbers (below; any left out take the defaults). Writes back.step, middle*.step and front.step in
KiCad's 3D model frame (x = the board's X, y = minus its Y, z = 0 at its front face), so a
footprint at the board's origin carries them (hw/carrier-touch/render_case.py).

The rules, for any board:
  - The case is a box round the board's outline (edge clearance, walls), from below its lowest
    part to above its tallest, cut at the parting planes ('splits', mm above the board's front)
    into printed parts, bottom up: back.step, middle1.step..., front.step. A plane at the board's
    front and one under a module stacked on it make the part between them a conformal frame (the
    spacer), solid but for each part's relief, instead of an empty column.
  - Each relief opens towards the plane its part arrives from: in the bottom part upwards (the
    board is lowered in), in the top part downwards (it is lowered on), in a part between two
    planes upwards for what touches the upper plane (it hangs from the module above) and
    downwards for the rest (it stands on the board below).
  - Every part is relieved by its own shape grown by `clear` (OpenCASCADE's offset) and the
    volume it sweeps to the parting plane (a prism from each face that looks that way), so that
    each half lifts off straight; a part whose offset fails takes its bounding box, and
    'recess': 'box' gives every part its box. The board is relieved by its outline grown by
    `edge_clear`, and not at all on its back, which presses on the case: the direct contact.
  - Pockets (air, from the board to the outer wall less its thickness), windows (through the
    cover) and openings (through a wall, for a connector's plug) come from the markers on the
    board (cradl_board.py); holes get the screw's clearance and counterbore in the front half and
    a heat-set insert's hole in the back half.
"""
import json
import os
import re
import sys

import FreeCAD as App
import Import
import Part

DEFAULTS = {
    'split': 0.0,            # one parting plane, mm above the board's front face ('splits' for several)
    'splits': None,          # parting planes, mm above the board's front: a printed part between each
    'clear': 0.25,           # round every part in a recess
    'edge_clear': 0.3,       # round the board's edge
    'wall': 1.6,             # side walls
    'back_wall': 1.0,        # under the lowest part
    'top_wall': 1.2,         # over the tallest part
    'plug_margin': 1.8,      # an opening's growth round its part, where no size is given
    'shape_margin': 0.5,     # a shaped opening's growth round the part's outline at the wall
    'screw': [3.4, 6.2, 2.2],    # clearance, counterbore diameter and depth
    'insert': [4.0, 4.6],        # heat-set insert's hole: diameter, depth
    'tolerance': {},         # extra per-axis tolerance by reference, as a CRADL_TOLERANCE field: {"U1": "z 0.4"}
    'skin': True,            # True: each piece a skin a wall thick round what it holds (a thin profile,
    #                          material only where it carries); False: a solid block less the reliefs
    'recess': 'shape',       # 'shape': each part's own shape, grown and swept to the parting plane;
    #                          'box': its bounding box (quicker, looser)
    'ribs': [],              # stiffening ribs (cradl_strength.py --apply sizes and places them):
    #                          {"piece": "back", "from": [X, Y], "to": [X, Y], "width": mm, "height": mm}
    #                          on the board's coordinates, standing in from the piece's outer face
    #                          (or "z": [z0, z1], mm above the board's front); part of the skin before
    #                          the reliefs are cut, so a rib steps round every part with its clearance
}


def bar(x0, y0, x1, y1, width, z0, z1):
    """A rib: a bar from (x0, y0) to (x1, y1), width wide, from z0 to z1."""
    dx, dy = x1 - x0, y1 - y0
    n = (dx * dx + dy * dy) ** 0.5 or 1.0
    px, py = -dy / n * width / 2, dx / n * width / 2
    pts = [App.Vector(x0 + px, y0 + py, z0), App.Vector(x1 + px, y1 + py, z0),
           App.Vector(x1 - px, y1 - py, z0), App.Vector(x0 - px, y0 - py, z0)]
    face = Part.Face(Part.makePolygon(pts + [pts[0]]))
    return face.extrude(App.Vector(0, 0, z1 - z0))


def grown(s, d):
    """A solid grown by d all round (OpenCASCADE's offset, sharp corners kept), or None where the
    offset fails or comes out wrong (then the part takes its box)."""
    if d <= 0:
        return s
    for join in (2, 0):                       # intersection (sharp), then arcs
        try:
            g = s.makeOffsetShape(d, 0.01, False, False, 0, join, False)
        except Exception:
            continue
        if g.isNull() or not g.Solids:
            continue
        g = g.Solids[0] if len(g.Solids) == 1 else Part.makeCompound(g.Solids)
        b, sb = g.BoundBox, s.BoundBox
        if g.isValid() and g.Volume > s.Volume and abs(b.XLength - sb.XLength - 2 * d) < 0.05 * max(1.0, sb.XLength):
            return g
    return None


def tolerance_pieces(g, tol, up):
    """A grown solid with its tolerance added, as copies of it moved along each axis by up to
    tol[axis] both ways (in steps no longer than the solid is thick that way, so they join). The
    copy moved towards the parting plane (up: +z) is left out: the sweep to the plane covers it.
    The corners between two axes come out a little short: a small buffer, not an exact box sum."""
    out = [g]
    b = g.BoundBox
    size = (b.XLength, b.YLength, b.ZLength)
    for axis, t in enumerate(tol):
        if t <= 0:
            continue
        steps = min(2, max(1, int(-(-t // max(size[axis], 0.05)))))
        for sign in (1, -1):
            if axis == 2 and (sign > 0) == up:
                continue
            for k in range(1, steps + 1):
                c = g.copy()
                c.translate(App.Vector(*[sign * t * k / steps if i == axis else 0 for i in range(3)]))
                out.append(c)
    return out


def shaped_opening(s, wall, edge, outer, margin):
    """A hole the shape of a part where it meets a wall: the part sliced 0.3 mm inside the board's
    edge, the outer wire of the biggest piece (a sheet-metal shell's outline, not its inside) grown
    by margin, run from 1 mm inside the edge out past the wall's outer face. None if the slice
    gives nothing to work with (the opening then falls back to its box)."""
    n = App.Vector(*{'top': (0, 1, 0), 'bottom': (0, -1, 0), 'left': (-1, 0, 0), 'right': (1, 0, 0)}[wall])
    plane_n = App.Vector(abs(n.x), abs(n.y), 0)
    at = edge - 0.3 * (n.x + n.y)                  # 0.3 mm inside the edge, along the wall's axis
    try:
        wires = s.slice(plane_n, at)
    except Exception:
        return None
    faces = []
    for wr in wires:
        try:
            if wr.isClosed():
                faces.append(Part.Face(wr))
        except Exception:
            pass
    if not faces:
        return None
    f = Part.Face(max(faces, key=lambda x: x.Area).OuterWire)
    if margin > 0:
        try:
            f = f.makeOffset2D(margin, 2, False, False, False)
        except Exception:
            return None
    f.translate(n * (-0.7))                        # back to 1 mm inside the edge
    try:
        return f.extrude(n * (abs(outer - edge) + 2.0))
    except Exception:
        return None


def swept(g, zs, up):
    """The volume a solid sweeps on its way to the parting plane zs (up: towards +z): itself and a
    prism from each face that looks that way (a face's normal, at its middle, has some z that way),
    run to the plane. What the case must leave for the part to come out of it straight."""
    out = [g]
    for f in g.Faces:
        try:
            u0, u1, v0, v1 = f.ParameterRange
            n = f.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
        except Exception:
            continue
        if (n.z if up else -n.z) < 0.02:
            continue
        b = f.BoundBox
        dz = (zs - b.ZMin) if up else (zs - b.ZMax)
        if (dz <= 0) if up else (dz >= 0):
            continue
        try:
            pr = f.extrude(App.Vector(0, 0, dz))
        except Exception:
            continue
        if not pr.isNull() and pr.Solids:
            out.append(pr)
    return out


def env(name):
    v = os.environ.get(name)
    if not v:
        sys.stderr.write(__doc__)
        raise SystemExit('cradl_case.py: %s not set' % name)
    return v


def box(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, App.Vector(x0, y0, z0))


def cyl(x, y, z0, z1, d):
    return Part.makeCylinder(d / 2, z1 - z0, App.Vector(x, y, z0))


def leaves(doc):
    """The 3D export's placed parts: App::Part objects with no App::Part in them, each with its
    shape where the board has it (its global placement: KiCad nests a model of several files one
    level deeper, and a nested part's own shape is relative to its parent) and its model's name
    (the label, without FreeCAD's numeric suffix, of its ancestor just under the export's root)."""
    def parts_in(o):
        return [p for p in o.InList if p.TypeId == 'App::Part']
    out = []
    for o in doc.Objects:
        if o.TypeId != 'App::Part':
            continue
        if any(c.TypeId == 'App::Part' for c in o.Group):
            continue
        if o.Shape.isNull() or not o.Shape.Solids:
            continue
        named = o
        while parts_in(named) and parts_in(parts_in(named)[0]):     # up to the child of the root
            named = parts_in(named)[0]
        shape = o.Shape.copy()
        shape.Placement = o.getGlobalPlacement()
        out.append((re.sub(r'\d{3}$', '', named.Label), shape))
    return out


def main():
    spec = json.load(open(env('CRADL_BOARD')))
    cfg = dict(DEFAULTS)
    cfg.update(json.load(open(env('CRADL_CONFIG'))))
    step, out = env('CRADL_STEP'), env('CRADL_OUT')
    os.makedirs(out, exist_ok=True)
    c, ec, t = cfg['clear'], cfg['edge_clear'], spec['board']['thickness']
    ox0, oy0, ox1, oy1 = spec['board']['outline']

    doc = App.newDocument('cradl')
    Import.insert(step, doc.Name)
    parts = leaves(doc)
    # the board's own body: KiCad exports it as a plain shape (not a part) named <board>_PCB, the
    # outline's size, a little thinner than the board (no copper or mask); a module of the same
    # outline (the touch carrier's screen) is a part, and one of the footprints' models
    models = {m for f in spec['footprints'] for m in f['models']}
    feats = [(o.Label, o.Shape) for o in doc.Objects
             if o.TypeId == 'Part::Feature' and not o.Shape.isNull() and o.Shape.Solids
             and [p for p in o.InList if p.TypeId == 'App::Part']
             and not [q for p in o.InList if p.TypeId == 'App::Part' for q in p.InList if q.TypeId == 'App::Part']]
    def outline_sized(s):
        b = s.BoundBox
        return abs(b.XLength - (ox1 - ox0)) < 0.1 and abs(b.YLength - (oy1 - oy0)) < 0.1 and 0.5 * t < b.ZLength < 1.1 * t
    bodies = ([p for p in feats if p[0].endswith('_PCB') and outline_sized(p[1])]
              or [p for p in feats + parts if outline_sized(p[1]) and p[0] not in models])
    if not bodies:
        raise SystemExit('cradl_case.py: no board body in %s' % step)
    body = bodies[0]
    parts = [p for p in parts if p is not body and p[0] != body[0]]
    bb = body[1].BoundBox
    dx, dy, zb = bb.XMin - ox0, bb.YMax + oy0, bb.ZMin           # board -> export: x = X + dx, y = -Y + dy

    def X(x):
        return x + dx

    def Y(y):
        return -y + dy
    X0, X1, Y0, Y1 = X(ox0), X(ox1), Y(oy1), Y(oy0)
    zf = zb + t                                                    # the board's front face
    # the parting planes, bottom up: 'splits' (mm above the board's front), or the older 'split'
    planes = sorted(zf + v for v in (cfg.get('splits') or [cfg['split']]))
    zmin = min([s.BoundBox.ZMin for _, sh in parts for s in sh.Solids] + [zb])
    zmax = max([s.BoundBox.ZMax for _, sh in parts for s in sh.Solids] + planes)
    floor = min(zmin - c, zb) - cfg['back_wall']
    top = max(zmax + c, planes[-1]) + cfg['top_wall']
    bounds = [floor] + planes + [top]
    nl = len(bounds) - 1                                           # layers: printed parts, bottom up
    w = cfg['wall']
    ex0, ex1, ey0, ey1 = X0 - ec - w, X1 + ec + w, Y0 - ec - w, Y1 + ec + w
    cuts = [[] for _ in range(nl)]
    envs = [[] for _ in range(nl)]       # the skin: what each piece keeps round its reliefs
    bw, tw = cfg['back_wall'], cfg['top_wall']

    def layers_of(z0, z1):
        return [i for i in range(nl) if z0 < bounds[i + 1] and z1 > bounds[i]]

    def toward(i, zmax_raw):
        """Which way a part's relief opens in layer i: towards the plane the part comes from. The
        bottom layer is lowered onto from above (up), the top layer lowered onto what is below it
        (down); in a layer between two planes, a part touching the upper plane hangs from what
        sits on it (up), anything else stands on what is under it (down)."""
        if i == 0:
            return True
        if i == nl - 1:
            return False
        return zmax_raw >= bounds[i + 1] - 0.3
    # the board: its back presses on the case, its edge has edge_clear, up to the first plane
    above = [z for z in planes if z >= zf - 1e-6]
    zb_top = above[0] if above else top
    for i in layers_of(zb, zb_top):
        cuts[i].append(box(X0 - ec, X1 + ec, Y0 - ec, Y1 + ec, zb, zb_top))
    # the skin's plate under the board (its back presses there) and the walls round it all
    for i in layers_of(zb - bw, zb):
        envs[i].append(box(X0 - ec, X1 + ec, Y0 - ec, Y1 + ec, zb - bw, zb))
    for i in range(nl):
        ring = box(ex0, ex1, ey0, ey1, bounds[i], bounds[i + 1]).cut(
            box(X0 - ec, X1 + ec, Y0 - ec, Y1 + ec, bounds[i] - 1, bounds[i + 1] + 1))
        envs[i].append(ring)
    # extra tolerance per footprint (its CRADL_TOLERANCE field, or the config's 'tolerance' by
    # reference), for the export's parts of its models near it
    tolerances = {f['ref']: f.get('tolerance') for f in spec['footprints']}
    for ref, text in cfg.get('tolerance', {}).items():
        words = str(text).replace(',', ' ').split()
        tolerances[ref] = ([float(words[0])] * 3 if len(words) == 1 else
                           [dict(zip(words[::2], map(float, words[1::2]))).get(a, 0.0) for a in 'xyz'])
    def tolerance_of(name, shape):
        for f in spec['footprints']:
            tl = tolerances.get(f['ref'])
            if not tl or name not in f['models']:
                continue
            cx0, cy0, cx1, cy1 = f['courtyard']
            ctr = shape.BoundBox.Center
            if X(cx0) - 3 <= ctr.x <= X(cx1) + 3 and Y(cy1) - 3 <= ctr.y <= Y(cy0) + 3:
                return tl
        return None
    solids = [(name, s, tolerance_of(name, sh)) for name, sh in parts for s in sh.Solids]
    boxed = tolerated = shaped = 0
    for _, s, tol in solids:
        b = s.BoundBox
        if tol and s.Volume < 0.5:          # a pad or a sliver: its neighbours' room covers it
            tol = None
        tx, ty, tz = tol or (0.0, 0.0, 0.0)
        tolerated += bool(tol)
        x0, x1, y0, y1 = b.XMin - c - tx, b.XMax + c + tx, b.YMin - c - ty, b.YMax + c + ty
        z0, z1 = b.ZMin - c - tz, b.ZMax + c + tz
        g = grown(s, c) if cfg['recess'] == 'shape' else None
        boxed += g is None and cfg['recess'] == 'shape'
        for i in layers_of(z0, z1):
            up = toward(i, b.ZMax)
            target = bounds[i + 1] if up else bounds[i]
            # its skin: its box a wall thick all round, from beyond it to the plane it opens to
            envs[i].append(box(x0 - w, x1 + w, y0 - w, y1 + w, z0 - bw, target) if up
                           else box(x0 - w, x1 + w, y0 - w, y1 + w, target, z1 + tw))
            if g is None:
                cuts[i].append(box(x0, x1, y0, y1, z0, target) if up else box(x0, x1, y0, y1, target, z1))
                continue
            for piece in (tolerance_pieces(g, tol, up) if tol else [g]):
                cuts[i].extend(swept(piece, target, up))
    for p in spec['pockets']:
        px0, py0, px1, py1 = p['box']
        if p['side'] in ('back', 'both'):
            cuts[0].append(box(X(px0), X(px1), Y(py1), Y(py0), floor + cfg['back_wall'], zb))
            envs[0].append(box(X(px0) - w, X(px1) + w, Y(py1) - w, Y(py0) + w, floor, zb))
        if p['side'] in ('front', 'both'):
            cuts[nl - 1].append(box(X(px0), X(px1), Y(py1), Y(py0), bounds[nl - 1], top - cfg['top_wall']))
            envs[nl - 1].append(box(X(px0) - w, X(px1) + w, Y(py1) - w, Y(py0) + w, bounds[nl - 1], top))
    for wdw in spec['windows']:
        px0, py0, px1, py1 = wdw['box']
        if wdw['side'] in ('front', 'both'):
            cuts[nl - 1].append(box(X(px0), X(px1), Y(py1), Y(py0), bounds[nl - 1] - 1, top + 1))
        if wdw['side'] in ('back', 'both'):
            cuts[0].append(box(X(px0), X(px1), Y(py1), Y(py0), floor - 1, zb))
    for o in spec['openings']:
        cx0, cy0, cx1, cy1 = o['courtyard']
        near = (X(cx0) - 3, X(cx1) + 3, Y(cy1) - 3, Y(cy0) + 3)
        cands = [s for name, sh in parts
                 if name in o['models'] and (not o['part'] or o['part'] in name)
                 and near[0] <= sh.BoundBox.Center.x <= near[1] and near[2] <= sh.BoundBox.Center.y <= near[3]
                 for s in sh.Solids]
        wall = o['wall']
        reach = {'top': lambda b: b.YMax >= Y1 - 0.5, 'bottom': lambda b: b.YMin <= Y0 + 0.5,
                 'left': lambda b: b.XMin <= X0 + 0.5, 'right': lambda b: b.XMax >= X1 - 0.5}[wall]
        hits = [s.BoundBox for s in cands if reach(s.BoundBox)]
        if not hits and cands:                                     # nothing at the edge: the whole part
            u = cands[0].BoundBox
            for s in cands[1:]:
                u.add(s.BoundBox)
            hits = [u]
        if o.get('shape') is not None:                             # the part's own outline at the wall
            margin = cfg['shape_margin'] if o['shape'] < 0 else o['shape']
            edge = {'top': Y1, 'bottom': Y0, 'left': X0, 'right': X1}[wall]
            outer = {'top': ey1, 'bottom': ey0, 'left': ex0, 'right': ex1}[wall]
            done = []
            for s in [s for s in cands if reach(s.BoundBox)]:
                g = shaped_opening(s, wall, edge, outer, margin)
                if g is not None:
                    gb = g.BoundBox
                    for i in layers_of(gb.ZMin, gb.ZMax):
                        cuts[i].append(g)
                    done.append(g)
            shaped += bool(done)
            if done:
                continue
        for b in hits:
            if wall in ('top', 'bottom'):
                a0, a1 = b.XMin, b.XMax
            else:
                a0, a1 = b.YMin, b.YMax
            z0, z1 = b.ZMin, b.ZMax
            if o['size']:
                ac, zc, W, H = (a0 + a1) / 2, (z0 + z1) / 2, o['size'][0], o['size'][1]
                a0, a1, z0, z1 = ac - W / 2, ac + W / 2, zc - H / 2, zc + H / 2
            else:
                m = cfg['plug_margin']
                a0, a1, z0, z1 = a0 - m, a1 + m, z0 - m, z1 + m
            # from 1 mm inside the part's face on that wall (a connector's mouth: the plug stops there)
            # out through the wall
            if wall == 'top':
                g = box(a0, a1, min(b.YMax, Y1) - 1.0, ey1 + 1, z0, z1)
            elif wall == 'bottom':
                g = box(a0, a1, ey0 - 1, max(b.YMin, Y0) + 1.0, z0, z1)
            elif wall == 'left':
                g = box(ex0 - 1, max(b.XMin, X0) + 1.0, a0, a1, z0, z1)
            else:
                g = box(min(b.XMax, X1) - 1.0, ex1 + 1, a0, a1, z0, z1)
            for i in layers_of(z0, z1):
                cuts[i].append(g)
    # screws from the front through every layer above the board into heat-set inserts under it
    sd, cbd, cbh = cfg['screw']
    idia, idep = cfg['insert']
    for h in spec['holes']:
        hx, hy = X(h['x']), Y(h['y'])
        for i in range(nl):
            if bounds[i + 1] > zf + 1e-6:
                cuts[i].append(cyl(hx, hy, max(bounds[i], zb) - 1, bounds[i + 1] + 1, sd))
        cuts[nl - 1].append(cyl(hx, hy, top - cbh, top + 1, cbd))
        for i in layers_of(zb - idep, zb):
            cuts[i].append(cyl(hx, hy, zb - idep, zb + 0.1, idia))
            envs[i].append(cyl(hx, hy, zb - idep - bw, zb, idia + 2 * w))     # the insert's boss
        for i in range(nl):                                        # the screw's boss in the front
            if bounds[i + 1] > zf + 1e-6:
                envs[i].append(cyl(hx, hy, max(bounds[i], zb), bounds[i + 1], cbd + 2 * w if i == nl - 1 else sd + 2 * w))
    def cut_all(shape, tools, batch=100):     # in batches: one cut of thousands runs out of memory
        for i in range(0, len(tools), batch):
            shape = shape.cut(tools[i:i + batch])
        return shape
    names = ['back'] + ['middle%d' % i for i in range(1, nl - 1)] + ['front'] if nl > 1 else ['case']
    # ribs: in from the piece's outer face (the bottom of the lowest piece, the top of the highest),
    # or over the z given; the skin's reliefs then carve them round the parts
    for r in cfg.get('ribs', []):
        i = names.index(r['piece'])
        if 'z' in r:
            z0, z1 = zf + r['z'][0], zf + r['z'][1]
        elif i == nl - 1 and nl > 1:
            z0, z1 = bounds[i + 1] - r['height'], bounds[i + 1]
        else:
            z0, z1 = bounds[i], bounds[i] + r['height']
        (fx, fy), (tx, ty) = r['from'], r['to']
        envs[i].append(bar(X(fx), Y(fy), X(tx), Y(ty), r['width'], z0, z1))
    def body_of(i):
        slab = box(ex0, ex1, ey0, ey1, bounds[i], bounds[i + 1])
        if not cfg['skin']:
            return slab
        skin = envs[i][0].multiFuse(envs[i][1:]) if len(envs[i]) > 1 else envs[i][0]
        return slab.common(skin).removeSplitter()
    pieces = [cut_all(body_of(i), cuts[i]) for i in range(nl)]
    move = App.Vector(-dx, -dy, -zf)                               # to KiCad's model frame
    report = {}
    for name, shape in zip(names, pieces):
        shape.translate(move)
        path = os.path.join(out, name + '.step')
        shape.exportStep(path)
        text = open(path).read()
        text = re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2026-12-24T00:00:00'", text, count=1)
        open(path, 'w').write(text)
        b = shape.BoundBox
        report[name] = {'size_mm': [round(b.XLength, 2), round(b.YLength, 2), round(b.ZLength, 2)],
                        'z_mm': [round(b.ZMin, 2), round(b.ZMax, 2)], 'volume_cm3': round(shape.Volume / 1000, 2),
                        'valid': shape.isValid()}
        print('%s: %.1f x %.1f x %.1f mm (z %.2f..%.2f), %.1f cm3%s'
              % (path, b.XLength, b.YLength, b.ZLength, b.ZMin, b.ZMax, shape.Volume / 1000,
                 '' if shape.isValid() else ', NOT VALID'))
    report.update({'parts': len(parts), 'solids': len(solids), 'files': names, 'cuts': [len(x) for x in cuts],
                   'recess': cfg['recess'], 'boxed_solids': boxed, 'tolerated_solids': tolerated,
                   'shaped_openings': shaped, 'ribs': len(cfg.get('ribs', [])),
                   'pockets': len(spec['pockets']), 'windows': len(spec['windows']),
                   'openings': len(spec['openings']), 'holes': len(spec['holes'])})
    json.dump(report, open(os.path.join(out, 'report.json'), 'w'), indent=1)
    print('%d parts (%d solids, %d boxed, %d with extra tolerance), cuts per piece %s, %d pockets, '
          '%d windows, %d openings, %d holes'
          % (len(parts), len(solids), boxed, tolerated, [len(x) for x in cuts], len(spec['pockets']),
             len(spec['windows']), len(spec['openings']), len(spec['holes'])))


main()
