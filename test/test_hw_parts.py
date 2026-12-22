#!/usr/bin/env python3
"""test_hw_parts.py -- tools/hw_parts.py verify passes on the committed parts
and fails on each kind of damage it exists to catch, each on its own copy of
the tree: a file changed since the lock, a pad moved off the pitch, a pad
removed, a model that is not STEP, a missing file.

    python3 -I test/test_hw_parts.py
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import hw_parts as H  # noqa: E402

fails = 0
SOCKET = 'kicad/Connector_PinSocket_2.54mm.pretty/PinSocket_1x14_P2.54mm_Vertical.kicad_mod'
SOCKET_MODEL = 'kicad/Connector_PinSocket_2.54mm.3dshapes/PinSocket_1x14_P2.54mm_Vertical.step'


def run(tree, damage=None, relock=False):
    """verify on a copy of hw/ in tree, after damage(lib_dir); relock: the
    lock rewritten to the damaged files, so only the geometry checks can
    catch it. Returns (exit status, output)."""
    hw = os.path.join(tree, 'hw')
    shutil.copytree(os.path.join(ROOT, 'hw', 'parts'), os.path.join(hw, 'parts'))
    shutil.copytree(H.LIB, os.path.join(hw, 'lib', 'third_party'))
    saved = H.ROOT, H.PARTS, H.LOCK, H.LIB
    H.ROOT, H.PARTS = tree, os.path.join(hw, 'parts', 'parts.json')
    H.LOCK, H.LIB = os.path.join(hw, 'parts', 'lock.json'), os.path.join(hw, 'lib', 'third_party')
    try:
        if damage:
            damage(H.LIB)
        if relock:
            lock = json.load(open(H.LOCK))
            for path, entry in lock.items():
                full = os.path.join(tree, path)
                if os.path.exists(full):
                    entry['sha256'] = H.sha256(full)
            json.dump(lock, open(H.LOCK, 'w'))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = H.verify()
        return rc, out.getvalue()
    finally:
        H.ROOT, H.PARTS, H.LOCK, H.LIB = saved


def case(what, damage, expect_fail, relock=False, needle=None):
    global fails
    with tempfile.TemporaryDirectory() as tree:
        rc, out = run(tree, damage, relock)
    ok = (rc != 0) == expect_fail and (needle is None or needle in out)
    print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
    if not ok:
        print('\n'.join('        ' + line for line in out.splitlines() if 'FAIL' in line or 'hw_parts' in line))
    fails += 0 if ok else 1


def edit(path, fn):
    def damage(lib):
        full = os.path.join(lib, path)
        with open(full, encoding='utf-8') as f:
            text = f.read()
        with open(full, 'w', encoding='utf-8') as f:
            f.write(fn(text))
    return damage


def move_pad_14(text):
    # pad 14 sits at y = 33.02 (13 x 2.54): put it 0.1 mm closer to pad 13
    new, n = re.subn(r'(\(pad\s+"14"\s+\S+\s+\S+\s+\(at\s+0\s+)33\.02', r'\g<1>32.92', text)
    assert n == 1, 'pad 14 not where expected'
    return new


def drop_pad_14(text):
    start = text.index('(pad "14"')
    depth, i = 0, start
    while True:
        depth += {'(': 1, ')': -1}.get(text[i], 0)
        i += 1
        if depth == 0:
            return text[:start] + text[i:]


def not_step(lib):
    with open(os.path.join(lib, SOCKET_MODEL), 'wb') as f:
        f.write(b'<html>404</html>')


def main():
    print('hw_parts verify: passes on the parts, fails on each kind of damage')
    case('the committed parts pass', None, False)
    case('a footprint changed since the lock fails', edit(SOCKET, lambda t: t + ' '), True,
         needle='FAIL  panel_socket: hw/lib/third_party/' + SOCKET + ' matches the lock')
    case('a pad moved off the pitch fails, though the lock is rewritten to match', edit(SOCKET, move_pad_14), True,
         relock=True, needle='FAIL  panel_socket: PinSocket_1x14')
    case('a pad removed fails, though the lock is rewritten to match', edit(SOCKET, drop_pad_14), True,
         relock=True, needle='FAIL  panel_socket: PinSocket_1x14')
    case('a model that is not STEP fails, though the lock is rewritten to match', not_step, True,
         relock=True, needle='is a STEP file')
    case('a missing model fails', lambda lib: os.remove(os.path.join(lib, SOCKET_MODEL)), True,
         needle='missing')
    print('test_hw_parts: %s' % ('all checks passed' if not fails else '%d FAILURES' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
