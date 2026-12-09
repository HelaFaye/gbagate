"""novaboot_scale.py -- the scale test (doc/MMO.md, "How many players in
sight"): one Emerald through its own emulated adapter (the hybrid touch
carrier on qemu_esp32, Link: NovaBoot, the agent on the GBA's serial port),
and a crowd of simulated players at the server walking around it, all in
sight: N = 1, 2, 4, 8, 12, 16 players on one screen of Littleroot Town.

    python3 -I test/mgba/novaboot_scale.py <emerald.gba> <out-dir> [N ...]

GBAGATE_XFERS_PER_FRAME sets the link's pace, the transfers the board (the
cable's parent) clocks each frame: 12 by default, the firmware's
(NOVABOOT_LINK_PERIOD_US in pio/src/gate_app.c), as novaboot_adapter.py.

The crowd: players the test server holds itself (mmo_server.add_player),
each stepping at walking pace (a tile every 16 frames, phases spread) on a
random route over the tiles the game's own map grid calls passable (the
collision bits of gBackupMapLayout), within the screen around the player.
Their steps go through the server's checks like anyone's: one onto a held
tile is refused and that player stays. The GBA's own player stands still.

Measured for each N, over the same number of frames:
  on the GBA -- each crowd player's figure against where the server has
    them, every frame: the worst lag in steps, and the share of samples
    more than a step behind ("late"); once the crowd stops, the players
    with no figure drawn on their tile ("not drawn");
  on the board -- from its stats lines (pio/src/gate_app.c, every two
    seconds): the relay queue's high-water mark, overflows, bad frames,
    the relay's CPU cycles a second and its worst single call, the heap's
    low-water mark;
  on the link -- commands sent per second against the words it carries.

The limit is the first N where a GBA shows a step late more than 5% of the
time, a worst lag over two steps, a player not drawn, or the board drops a
command or a frame. QEMU is not cycle-accurate: the relay's cycles compare
N with N, they are not a real board's load.

Checked (each fails when what it covers breaks): with the crowd stopped,
every figure is drawn on its player's tile up to 16 players (the server's
and the relay's cap, 15 others, the object events the game has); no bad
frame at either end, at any N; the board's stats lines arrive. The table is
printed and written to <out-dir>/scale.txt.
"""
import os
import random
import re
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'qemu'))
import emerald as E            # noqa: E402
import link4 as L4             # noqa: E402
import mmo_agent as A          # noqa: E402
import mmo_adapter as MA       # noqa: E402
import mmo_net as N            # noqa: E402
import mmo_server as MS        # noqa: E402
import novaboot_adapter as NA  # noqa: E402
import overworld_sync as OS    # noqa: E402

SIZES = (1, 2, 4, 8, 12, 16)
WINDOW = 480                   # frames each N walks: 30 steps a player
SETTLE = 120                   # frames after the crowd stops
STEP = 16                      # frames a walking step takes
REACH = (6, 4)                 # the crowd stays within this of the player: on screen
PER_FRAME = int(os.environ.get('GBAGATE_XFERS_PER_FRAME', NA.PER_FRAME))

fails = 0


def check(what, ok, detail=None):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, (' (%r)' % (detail,)) if detail is not None and not ok else ''))
    fails += 0 if ok else 1


def passable(c, x, y):
    """The game's map grid at (x, y), map coordinates: collision 0."""
    base = c.sym['gBackupMapLayout']
    w, h = struct.unpack('<ii', c.read(base, 8))
    if not (0 <= x < w and 0 <= y < h):
        return False
    return (c.r16(c.r32(base + 8) + 2 * (x + w * y)) >> 10) & 3 == 0


STATS = re.compile(r'\((\d+)\) [^:]*: novaboot stats: here (\d+) words (\d+) commands (\d+) queued (\d+) '
                   r'max_queued (\d+) overflows (\d+) bad (\d+) places (\d+) relay_cycles (\d+) '
                   r'max_cycles (\d+) heap_free (\d+) heap_min (\d+)')
KEYS = ('ms', 'here', 'words', 'commands', 'queued', 'max_queued', 'overflows', 'bad', 'places',
        'relay_cycles', 'max_cycles', 'heap_free', 'heap_min')


def stats_lines(text):
    return [dict(zip(KEYS, map(int, m.groups()))) for m in STATS.finditer(text)]


class Crowd:
    """Simulated players, created once (the relay knows 16 player ids) and
    put on or taken off the map per N."""

    def __init__(self, srv, c, home, tiles):
        self.srv, self.c, self.home = srv, c, home
        self.tiles = tiles                       # passable tiles in reach
        self.players, self.on = [], []
        self.rng = random.Random(7)

    def ensure(self, k):
        while len(self.players) < k:
            b = self.srv.add_player(N.State(0, 0, 0, 0))      # on no map yet
            self.srv.drop(b)
            b.dir = 1
            self.players.append(b)

    def start(self, k):
        """k players on the map, each on its own free tile."""
        self.ensure(k)
        free = [t for t in self.tiles if t != self.home[2:4]]
        self.rng.shuffle(free)
        self.on = self.players[:k]
        for b, (x, y) in zip(self.on, free):
            self.srv.move(b, N.State(self.home[0], self.home[1], x, y, 1, 3, b.pid & 1))

    def stop(self):
        for b in self.on:
            self.srv.drop(b)
        self.on = []

    def step(self, f):
        """Each player whose phase it is takes a step: on along its way if it
        can, else a turn to a passable neighbour."""
        for i, b in enumerate(self.on):
            if (f + 5 * i) % STEP:
                continue
            s = b.state
            dirs = [b.dir] + self.rng.sample([1, 2, 3, 4], 4)
            for d in dirs:
                dx, dy = {1: (0, 1), 2: (0, -1), 3: (-1, 0), 4: (1, 0)}[d]
                if (s.x + dx, s.y + dy) in self.tiles_set:
                    if self.srv.move(b, N.State(s.group, s.num, s.x + dx, s.y + dy, d, 3, s.gender)):
                        b.dir = d
                        break

    @property
    def tiles_set(self):
        if not hasattr(self, '_ts'):
            self._ts = set(self.tiles)
        return self._ts


def run_size(m, g, board, srv, crowd, n):
    """One N: (row of measures, figures drawn ok)."""
    log0 = len(board.log())
    crowd.start(n - 1)
    lags, late, samples, worst = [], 0, 0, 0
    t0 = time.time()
    for f in range(WINDOW + SETTLE):
        if f < WINDOW:
            crowd.step(f)
        NA.frame(m, [g], srv, [0])
        if STEP * 2 <= f < WINDOW:                   # figures up: measure
            for b in crowd.on:
                fig = g.figure(b.pid)
                samples += 1
                lag = 99 if fig is None else abs(fig[0] - b.state.x) + abs(fig[1] - b.state.y)
                worst = max(worst, lag)
                late += lag > 1
    secs = time.time() - t0
    not_drawn = 0
    for b in crowd.on:
        fig = g.figure(b.pid)
        if not (fig and fig[:2] == (b.state.x, b.state.y) and not fig[4]):
            not_drawn += 1
    time.sleep(2.5)                                  # one more stats line
    lines = stats_lines(board.log()[log0:])
    crowd.stop()
    for _ in range(30):
        NA.frame(m, [g], srv, [0])
    row = {'n': n, 'worst_lag': worst if n > 1 else 0, 'late_pct': 100.0 * late / samples if samples else 0.0,
           'not_drawn': not_drawn, 'frames_s': (WINDOW + SETTLE) / secs}
    if len(lines) >= 2:
        a, z = lines[0], lines[-1]
        dt = max(1, z['ms'] - a['ms']) / 1000
        row.update(max_queued=max(x['max_queued'] for x in lines), overflows=z['overflows'] - a['overflows'],
                   bad=z['bad'] - a['bad'], cmds_s=(z['commands'] - a['commands']) / dt,
                   words_s=(z['words'] - a['words']) / dt, kcyc_s=(z['relay_cycles'] - a['relay_cycles']) / dt / 1000,
                   max_cycles=max(x['max_cycles'] for x in lines), heap_min=z['heap_min'])
    return row, lines


def over_the_line(r):
    return (r['late_pct'] > 5 or r['worst_lag'] > 2 or r['not_drawn'] > 0
            or r.get('overflows', 0) > 0 or r.get('bad', 0) > 0)


def main(rom, out, sizes):
    os.makedirs(out, exist_ok=True)
    print('the scale test: one Emerald through its emulated adapter, N players in sight, '
          '%d link transfers a frame' % PER_FRAME)
    states, _ = L4.make_states(rom, out)
    m = E.Multi(rom, 1)
    m.core(0).load_state(states[0])
    g = OS.Game(m, 0)
    m.run(10)
    where = OS.warp_all(m, [g], OS.SPOTS[:1])
    check('the player in Littleroot Town (%s)' % (where,), where[0][:2] == OS.LITTLEROOT)
    home = g.player()
    tiles = [(x, y) for x in range(home[2] - REACH[0], home[2] + REACH[0] + 1)
             for y in range(home[3] - REACH[1], home[3] + REACH[1] + 1) if passable(g.c, x, y)]
    check('room for the crowd: %d passable tiles on screen' % len(tiles), len(tiles) > 2 * max(sizes))
    code = A.build(m.sym)
    A.install(g.c, code)
    NA.hook(g)

    board, srv, rows = None, MS.Server(), []
    try:
        board = MA.Adapter(0, out)
        m.ext_parent(lambda i, w: board.transfer(w), round(NA.FRAME_QUANTA / PER_FRAME))
        m.attach()
        check('the board boots', board.wait_log('tasks started for the gate image', 120))
        time.sleep(2.5)
        srv.connect('127.0.0.1', board.net_port)
        check('Link: NovaBoot, by touch', board.start_novaboot())
        check('its link is up', board.connect_link())
        end = time.time() + 5
        while time.time() < end and not srv.boards[0].welcomed:
            srv.poll(0.05)
        check('the relay joined the server', srv.boards[0].welcomed)
        board.transfer(0)
        board.resent = 0
        NA.frame(m, [g], srv, [0])
        m.ext_clock(True)
        for _ in range(60):
            NA.frame(m, [g], srv, [0])
        crowd = Crowd(srv, g.c, home, tiles)
        for n in sizes:
            row, lines = run_size(m, g, board, srv, crowd, n)
            rows.append(row)
            print('    N=%-2d  late %5.1f%%  worst %2d  not drawn %2d  max queue %s  overflows %s  bad %s  '
                  '%s commands/s  %s kcycles/s (worst call %s)  heap min %s  [%.1f frames/s]' % (
                      n, row['late_pct'], row['worst_lag'], row['not_drawn'], row.get('max_queued'),
                      row.get('overflows'), row.get('bad'), '%.0f' % row['cmds_s'] if 'cmds_s' in row else '?',
                      '%.0f' % row['kcyc_s'] if 'kcyc_s' in row else '?', row.get('max_cycles'),
                      row.get('heap_min'), row['frames_s']))
            check('N=%d: the board\'s stats lines arrive' % n, len(lines) >= 2, len(lines))
            if n <= 16:
                check('N=%d: with the crowd stopped, every figure drawn on its player\'s tile' % n,
                      row['not_drawn'] == 0, row['not_drawn'])
            check('N=%d: no bad frame at the board' % n, row.get('bad', 1) == 0, row.get('bad'))
        k = A.counts(g.c)
        check('no bad frame reached the agent', k['bad'] == 0, k)
        check('none reached the server', srv.bad_frames() == 0, srv.bad_frames())
        g.c.shot(os.path.join(out, 'novaboot-scale-%d.png' % sizes[-1]))
    except (RuntimeError, TimeoutError) as e:
        check('ran to the end', False, '%s: %s' % (type(e).__name__, e))
    finally:
        if board:
            board.stop()

    limit = next((r['n'] for r in rows if over_the_line(r)), None)
    with open(os.path.join(out, 'scale.txt'), 'w') as f:
        f.write('link transfers a frame: %d\n' % PER_FRAME)
        f.write('N late%% worst not_drawn max_queued overflows bad commands/s words/s kcycles/s max_cycles heap_min\n')
        for r in rows:
            f.write('%d %.1f %d %d %s %s %s %s %s %s %s %s\n' % (
                r['n'], r['late_pct'], r['worst_lag'], r['not_drawn'], r.get('max_queued'), r.get('overflows'),
                r.get('bad'), '%.0f' % r.get('cmds_s', -1), '%.0f' % r.get('words_s', -1),
                '%.0f' % r.get('kcyc_s', -1), r.get('max_cycles'), r.get('heap_min')))
        f.write('limit: %s\n' % ('none up to N=%d' % rows[-1]['n'] if rows and limit is None else 'N=%s' % limit))
    print('    the limit: %s' % ('none up to N=%d' % rows[-1]['n'] if rows and limit is None else 'N=%s' % limit))
    print('the scale test: %s' % ('all checks passed' if not fails else 'FAILURES'))
    return 1 if fails else 0


if __name__ == '__main__':
    rom = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('EMERALD_ROM', '')
    if not rom or not os.path.exists(rom):
        print('the scale test  skipped: no ROM')
        sys.exit(77)
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(E.ROOT, 'build/novaboot-scale')
    sizes = tuple(int(a) for a in sys.argv[3:]) or SIZES
    sys.exit(main(rom, out, sizes))
