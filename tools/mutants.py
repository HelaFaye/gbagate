#!/usr/bin/env python3
"""mutants.py -- check that a test fails when what it covers breaks
(AGENTS.md: each test must fail when what it covers breaks).

    python3 tools/mutants.py SPEC.json [-- COMMAND ...]

SPEC is a JSON file:

    {"command": "make -s run-mmo",            # run from the repository root
     "mutants": [
        {"name": "no folding",
         "file": "src/mmo_relay.h",
         "old": "#define MMO_FOLD        2",
         "new": "#define MMO_FOLD        99"},
        ...]}

For each mutant: the file's text has `old` (which must occur exactly once)
replaced by `new`, the command runs, and the file is put back byte for byte,
whatever happens (Ctrl-C included). A mutant is "caught" when the command
fails. First the command runs unmutated and must pass. A command given after
`--` replaces the spec's. Exit status: 0 if every mutant was caught.
"""
import importlib.util
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd):
    p = subprocess.run(cmd, shell=True, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def tail(out, n=4):
    lines = [l for l in out.splitlines() if 'FAIL' in l] or out.splitlines()[-n:]
    return '\n'.join('      ' + l for l in lines[:n])



def invalidate_bytecode(path):
    """Drop CPython's cached code for a source file after an in-place edit.

    Timestamp-based .pyc validation stores whole-second mtimes and source
    size. A same-length mutant and its restoration can therefore share the
    same cache key when both edits occur within one second, leaving the
    restored run executing mutant bytecode.
    """
    try:
        cache = importlib.util.cache_from_source(path)
    except (NotImplementedError, ValueError):
        return
    try:
        os.unlink(cache)
    except FileNotFoundError:
        pass

def main(argv):
    spec = json.load(open(argv[0]))
    cmd = spec['command']
    if '--' in argv:
        cmd = ' '.join(argv[argv.index('--') + 1:])
    rc, out = run(cmd)
    print('unmutated: %s' % ('passes' if rc == 0 else 'FAILS'))
    if rc != 0:
        print(tail(out))
        return 2
    survived = 0
    for m in spec['mutants']:
        path = os.path.join(ROOT, m['file'])
        orig = open(path, 'rb').read()
        text = orig.decode()
        if text.count(m['old']) != 1:
            print('%-40s  SPEC ERROR: the text to change occurs %d times in %s'
                  % (m['name'], text.count(m['old']), m['file']))
            survived += 1
            continue
        try:
            open(path, 'w').write(text.replace(m['old'], m['new'], 1))
            invalidate_bytecode(path)
            rc, out = run(cmd)
        finally:
            open(path, 'wb').write(orig)
            invalidate_bytecode(path)
        if rc != 0:
            print('%-40s  caught' % m['name'])
            print(tail(out, 2))
        else:
            print('%-40s  SURVIVED' % m['name'])
            survived += 1
    rc, _ = run(cmd)
    print('restored: %s; %d of %d caught' % ('passes' if rc == 0 else 'FAILS', len(spec['mutants']) - survived,
                                             len(spec['mutants'])))
    return 1 if survived or rc else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
