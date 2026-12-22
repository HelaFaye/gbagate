#!/usr/bin/env python3
"""bench_openems.py -- how fast an openEMS build or setting runs antenna_placement.py's
baseline case, and whether it gives the same answer.

    python3 hw/sim/bench_openems.py OUT LABEL [--python PY] [--env K=V ...] [--repeat 3]
                                    [--steps 60000] [-- ARGS for antenna_placement.py]

Runs the 'edge' case for a fixed number of timesteps (the end criterion is never reached, so
every variant does the same work), --repeat times, with the interpreter --python (a venv's
or the system's, to compare builds) and the environment --env adds (PYTHONPATH,
LD_LIBRARY_PATH for a staged build). Arguments after -- go to antenna_placement.py
(--threads N, --engine NAME). Prints openEMS's own speed (MCells/s, its last "Speed:" line)
per run and their median, and compares the run's input impedance with OUT/reference.csv
(written by the first variant run): the largest relative difference, which a build or
setting that changes the arithmetic shows. Appends a line to OUT/bench.tsv.

Speed is only comparable between variants run on the same idle machine.
"""
import argparse
import csv
import os
import re
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def zin(path):
    with open(path) as f:
        rows = list(csv.reader(f))[1:]
    return [(float(r[1]), float(r[2])) for r in rows]


def worst_diff(a, b):
    worst = 0.0
    for (ra, xa), (rb, xb) in zip(a, b):
        scale = max(abs(complex(rb, xb)), 1e-12)
        worst = max(worst, abs(complex(ra - rb, xa - xb)) / scale)
    return worst


def main(argv):
    if '--' in argv:
        i = argv.index('--')
        argv, extra = argv[:i], argv[i + 1:]
    else:
        extra = []
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('label')
    ap.add_argument('--python', default=sys.executable)
    ap.add_argument('--env', action='append', default=[], help='K=V added to the environment')
    ap.add_argument('--repeat', type=int, default=3)
    ap.add_argument('--steps', type=int, default=60000)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    env = dict(os.environ, MPLBACKEND='Agg')
    for kv in a.env:
        k, v = kv.split('=', 1)
        env[k] = v
    speeds, diff = [], None
    ref = os.path.join(a.out, 'reference.csv')
    for k in range(a.repeat):
        run_dir = os.path.join(a.out, 'run-%s' % re.sub(r'[^A-Za-z0-9_.-]', '_', a.label))
        cmd = [a.python, os.path.join(HERE, 'antenna_placement.py'), 'edge', '--nrts', str(a.steps),
               '--end', '1e-30', '--out', run_dir] + extra
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if p.returncode != 0:
            print('%s: run %d failed (rc %d):\n%s' % (a.label, k, p.returncode, (p.stdout + p.stderr)[-2000:]))
            return 1
        found = re.findall(r'^Speed:\s*([\d.]+) MCells/s', p.stdout + p.stderr, re.M)
        if not found:
            print('%s: no "Speed:" line in openEMS\'s output' % a.label)
            return 1
        speeds.append(float(found[-1]))
        z = zin(os.path.join(run_dir, 'edge-zin.csv'))
        if not os.path.exists(ref):
            with open(ref, 'w') as f:
                f.write('re_ohm,im_ohm\n' + ''.join('%.17g,%.17g\n' % rx for rx in z))
            diff = 0.0
        else:
            diff = max(diff or 0.0, worst_diff(z, [tuple(map(float, r)) for r in list(csv.reader(open(ref)))[1:]]))
        print('%s: run %d %.1f MCells/s' % (a.label, k, speeds[-1]), flush=True)
    med = statistics.median(speeds)
    line = '%s\t%.1f\t%s\t%.3g\t%s' % (a.label, med, ' '.join('%.1f' % s for s in speeds), diff, ' '.join(extra))
    print('%s: median %.1f MCells/s; largest relative difference from the reference %.3g' % (a.label, med, diff))
    with open(os.path.join(a.out, 'bench.tsv'), 'a') as f:
        f.write(line + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
