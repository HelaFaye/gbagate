#!/usr/bin/env python3
"""hw_parts.py -- the carriers' footprints and 3D models (hw/parts/parts.json).

    python3 tools/hw_parts.py fetch     download each pinned file into hw/lib/third_party
                                        and record its SHA-256 in hw/parts/lock.json
    python3 tools/hw_parts.py verify    offline: every file there, matching the lock; each
                                        footprint's pads as parts.json expects them (count,
                                        pitch, span); each model a STEP file and the one the
                                        footprint names
    python3 tools/hw_parts.py list      the parts and the modules still to measure

The files are third-party library parts, kept as published (their licenses
in parts.json "sources" and hw/lib/third_party/README.md).
"""
import hashlib
import json
import math
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARTS = os.path.join(ROOT, 'hw', 'parts', 'parts.json')
LOCK = os.path.join(ROOT, 'hw', 'parts', 'lock.json')
LIB = os.path.join(ROOT, 'hw', 'lib', 'third_party')
TOL = 0.005                                  # mm


def load():
    with open(PARTS) as f:
        return json.load(f)


def files(spec):
    """(kind, url, local path) for each file a part needs."""
    src = spec['sources'] if 'sources' in spec else None
    out = []
    for name, s in sorted(src.items()):              # a source's licence, where it must travel with copies
        if 'license_file' in s:
            out.append(({'id': name}, 'license', s['license_file'], os.path.join(LIB, name, 'LICENSE')))
    for p in spec['parts']:
        s = src[p['source']]
        fp = (s['footprints'].format(lib=p['lib'], name=p['name']),
              os.path.join(LIB, p['source'], p['lib'] + '.pretty', p['name'] + '.kicad_mod'))
        out.append((p, 'footprint') + fp)
        if p.get('model', True) is not None and 'models' in s:
            md = (s['models'].format(lib=p['lib'], name=p['name']),
                  os.path.join(LIB, p['source'], p['lib'] + '.3dshapes', p['name'] + '.step'))
            out.append((p, 'model') + md)
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 16), b''):
            h.update(block)
    return h.hexdigest()


def rel(path):
    return os.path.relpath(path, ROOT)


def fetch():
    spec = load()
    lock = {}
    seen = set()
    for p, kind, url, path in files(spec):
        if path in seen:
            continue
        seen.add(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
        with open(path, 'wb') as f:
            f.write(data)
        lock[rel(path)] = {'url': url, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
        print('fetched %-80s %8d' % (rel(path), len(data)))
    with open(LOCK, 'w') as f:
        json.dump(lock, f, indent=1, sort_keys=True)
        f.write('\n')
    return 0


PAD = re.compile(r'\(pad\s+"([^"]*)"\s+(\S+)\s+\S+\s+\(at\s+([-\d.]+)\s+([-\d.]+)')


def pads(text):
    """Numbered pads: [(number, x, y)]. Unnumbered (mechanical) pads are left out."""
    return [(n, float(x), float(y)) for n, kind, x, y in PAD.findall(text) if n != '']


def rows(ps):
    """Pads grouped into straight rows (same x or same y), each sorted along
    the row; the grouping that gives the fewest rows wins."""
    best = None
    for axis in (0, 1):
        groups = {}
        for n, x, y in ps:
            key = round((x, y)[axis], 3)
            groups.setdefault(key, []).append((x, y)[1 - axis])
        r = [sorted(v) for v in groups.values()]
        if best is None or len(r) < len(best):
            best = r
    return best


def geometry(ps):
    """(distinct pad numbers, pitch, span): pitch the smallest step along a
    row, span the longest row's length."""
    numbers = len({n for n, _, _ in ps})
    steps, spans = [], []
    for r in rows(ps):
        steps += [b - a for a, b in zip(r, r[1:]) if b - a > TOL]
        spans.append(r[-1] - r[0] if r else 0.0)
    return numbers, (min(steps) if steps else None), (max(spans) if spans else None)


def verify():
    spec = load()
    try:
        with open(LOCK) as f:
            lock = json.load(f)
    except FileNotFoundError:
        print('FAIL  no %s: run fetch' % rel(LOCK))
        return 1
    fails = 0

    def check(ok, what):
        nonlocal fails
        print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
        fails += 0 if ok else 1

    for p, kind, url, path in files(spec):
        r = rel(path)
        if not os.path.exists(path):
            check(False, '%s: %s missing' % (p['id'], r))
            continue
        entry = lock.get(r)
        check(entry is not None and entry['url'] == url and entry['sha256'] == sha256(path),
              '%s: %s matches the lock (%s)' % (p['id'], r, url.split('/-/raw/')[-1] if '/-/raw/' in url else url))
        if kind == 'footprint':
            text = open(path, encoding='utf-8').read()
            n, pitch, span = geometry(pads(text))
            e = p['expect']
            got = ['%d pads' % n]
            ok = n == e['pads']
            if 'pitch_mm' in e:
                ok = ok and pitch is not None and math.isclose(pitch, e['pitch_mm'], abs_tol=TOL)
                got.append('pitch %s' % pitch)
            if 'span_mm' in e:
                ok = ok and span is not None and math.isclose(span, e['span_mm'], abs_tol=TOL)
                got.append('span %s' % span)
            check(ok, '%s: %s has %s (expected %s)' % (p['id'], p['name'], ', '.join(got), e))
            models = re.findall(r'\(model\s+"?([^"\s)]+)', text)
            if p.get('model', True) is not None and 'models' in spec['sources'][p['source']]:
                stem = p.get('footprint_model', p['name'])     # the name its footprint gives its model
                check(any(os.path.splitext(os.path.basename(m.replace('\\', '/')))[0] == stem for m in models),
                      '%s: the footprint names its model %s' % (p['id'], models))
        elif kind == 'model':
            with open(path, 'rb') as f:
                head = f.read(64)
            check(head.startswith(b'ISO-10303-21;'), '%s: %s is a STEP file' % (p['id'], r))
    unlisted = set(lock) - {rel(path) for _, _, _, path in files(spec)}
    check(not unlisted, 'no locked file without a part (%s)' % sorted(unlisted))
    print('hw_parts: %s' % ('all checks passed' if not fails else '%d FAILURES' % fails))
    return 1 if fails else 0


def list_parts():
    spec = load()
    for p in spec['parts']:
        print('%-22s %-9s %s:%s' % (p['id'], p['status'], p['lib'], p['name']))
    for mod in spec['modules']:
        print('%-22s %-9s measure: %s' % (mod['id'], mod['status'], '; '.join(mod['measure'])))
    return 0


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'verify'
    sys.exit({'fetch': fetch, 'verify': verify, 'list': list_parts}[cmd]())
