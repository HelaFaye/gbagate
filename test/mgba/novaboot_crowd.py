"""novaboot_crowd.py -- a crowd on Emerald's maps, seen by one Emerald
through its own emulated adapter (doc/MMO.md, "A crowd on the maps").

    python3 -I test/mgba/novaboot_crowd.py <emerald.gba> <out-dir> [N ...]

The board is the hybrid touch carrier on qemu_esp32 (Link: NovaBoot, the
agent on the GBA's serial port), as novaboot_scale.py. The server tells it
by view (qemu/mmo_server.py, view=True): the 15 players nearest it in the
screens around it, in slots. The crowd is N - 1 players the server holds,
walking at walking pace through Littleroot Town, Route 101 and Oldale Town
by the game's own collision (qemu/emerald_world.py, read from the ROM), two
thirds of them in Littleroot and Route 101: more in sight than the game has
object events, so players come into and go out of the view all the time.
The GBA's own player stands in Littleroot.

Half way through, the server's link to the board stalls for STALL frames:
what the server sends it is held back, then arrives at once, as after a
mobile network's stall (qemu/test_mmo_crowd.py's latency profiles). The
relay folds each figure's backlog of steps into its newest position
(src/mmo_relay.h, MMO_FOLD): no overflow is allowed.

Measured for each N, over WINDOW frames (not counting the stall and the
RECOVER frames after it): each slot the server has given the
board, its figure in the game against where the server has that player
(once the slot has held the same player for SETTLED frames: a slot that
changes hands has its figure removed and spawned again); the share more
than a step behind ("late") and the worst; the board's stats lines (the
relay's queue, overflows, bad frames).

Checked (each fails when what it covers breaks): with the crowd stopped,
every slot the server holds for the board has its figure on that player's
tile, and no figure stands for a slot it does not hold; when the crowd
leaves, every figure goes (MN_GONE frees each slot); no bad frame at the
board, the agent or the server; the board's stats lines arrive. The
townspeople are quieted, as in every overworld test here, so the 15 object
events are the figures'; on a map with townspeople there are fewer.
"""
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'qemu'))
import emerald as E            # noqa: E402
import emerald_world as W      # noqa: E402
import link4 as L4             # noqa: E402
import mmo_agent as A          # noqa: E402
import mmo_adapter as MA       # noqa: E402
import mmo_net as N            # noqa: E402
import mmo_server as MS        # noqa: E402
import novaboot_adapter as NA  # noqa: E402
import novaboot_native_adapter as NNA  # noqa: E402
import emerald_save as ES      # noqa: E402
import struct                  # noqa: E402
import novaboot_scale as NS    # noqa: E402
import overworld_sync as OS    # noqa: E402
import test_mmo_crowd as TC    # noqa: E402

SIZES = (60,)
MAPS = ('LittlerootTown', 'Route101', 'OldaleTown')
CROWDED = ('LittlerootTown', 'Route101')
WINDOW = 960                   # frames each N walks: 60 steps a player
SETTLE = 150                   # frames after the crowd stops
SETTLED = 48                   # frames a slot holds one player before its figure is measured
STALL_AT, STALL = WINDOW // 2, 120   # the link from the server held back, then all at once
RECOVER = 4 * SETTLED          # frames after a stall not counted as late
STEP = 16
PER_FRAME = int(os.environ.get('GBAGATE_XFERS_PER_FRAME', NA.PER_FRAME))
# --native: the agent is NovaBoot's resident payload (rom/novaboot), booted as
# novaboot_native_adapter.py boots it, instead of the injected Task; the map
# is quieted without writing into the payload's EWRAM.
NATIVE = '--native' in sys.argv
FRAME = NNA.frame if NATIVE else (lambda m, games, srv, keys: NA.frame(m, games, srv, keys))

fails = 0


def check(what, ok, detail=None):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, (' (%r)' % (detail,)) if detail is not None and not ok else ''))
    fails += 0 if ok else 1


class Crowd:
    def __init__(self, srv, world, home, rng):
        self.srv, self.world, self.rng = srv, world, rng
        self.walker = TC.Walker(world, MAPS, rng)
        self.crowded = TC.free_tiles(world, CROWDED)
        self.spread = TC.free_tiles(world, MAPS)
        self.home = home
        self.on = []

    def start(self, k):
        rng = self.rng
        taken = {self.home}
        pools = [list(self.crowded), list(self.spread)]
        for p in pools:
            rng.shuffle(p)
        for i in range(k):
            pool = pools[0] if i < 2 * k // 3 and pools[0] else pools[1]
            while True:
                m, x, y = pool.pop()
                if (m.key(), x, y) not in taken:
                    break
            taken.add((m.key(), x, y))
            b = self.srv.add_player(N.State(m.group, m.num, x, y, 1, m.tile(x, y)[1], i & 1))
            b.way = rng.choice([1, 2, 3, 4])
            self.on.append(b)

    def step(self, f):
        for i, b in enumerate(self.on):
            if (f + 3 * i) % STEP == 0:
                b.way, st = self.walker.next(b.state, b.way,
                                             held=lambda x, b=b: self.srv.holder(b, x) is not None)
                if st is not None:
                    self.srv.move(b, st)

    def stop(self):
        for b in self.on:
            self.srv.drop(b)
        self.on = []


def run_size(m, g, board, srv, crowd, me, n):
    log0 = len(board.log())
    crowd.start(n - 1)
    late = samples = worst = churn = 0
    since = {}                                   # slot -> (player pid, frame it took the slot)
    t0 = time.time()
    held_back, stalled = [], 0
    for f in range(WINDOW + SETTLE):
        if f < WINDOW:
            crowd.step(f)
        if f == STALL_AT:                        # a stall: what the server sends the board waits
            me.send = held_back.append
        elif f == STALL_AT + STALL:              # ... then arrives at once
            del me.send
            stalled = len(N.Reader().feed(b''.join(held_back)))
            me.send(b''.join(held_back))
        FRAME(m, [g], srv, [0])
        held = {slot: (pid, st) for pid, (slot, st) in me.held.items()}
        for slot, (pid, _st) in held.items():
            if since.get(slot, (None,))[0] != pid:
                since[slot] = (pid, f)
                churn += 1
        if f < WINDOW and not STALL_AT <= f < STALL_AT + STALL + RECOVER:
            for slot, (pid, st) in held.items():
                if f - since[slot][1] < SETTLED:
                    continue
                fig = g.figure(slot)
                samples += 1
                lag = 99 if fig is None else abs(fig[0] - st.x) + abs(fig[1] - st.y)
                worst = max(worst, lag)
                late += lag > 1
    secs = time.time() - t0
    held = {slot: st for _pid, (slot, st) in me.held.items()}
    not_drawn = sum(1 for slot, st in held.items()
                    if not ((lambda fig: fig and fig[:2] == (st.x, st.y) and not fig[4])(g.figure(slot))))
    extra = sum(1 for slot in range(MS.VIEW_SLOTS) if slot not in held and g.figure(slot) is not None)
    time.sleep(2.5)
    text = board.log()[log0:]
    lines = NS.stats_lines(text)
    folds = [int(x) for x in re.findall(r'novaboot stats: .* folded (\d+)', text)]
    in_view = len(srv.nearby(me))
    crowd.stop()                                 # everyone leaves: every slot freed by MN_GONE
    for _ in range(120):
        FRAME(m, [g], srv, [0])
    left = sum(1 for slot in range(MS.VIEW_SLOTS) if g.figure(slot) is not None)
    row = {'stalled': stalled, 'left': left, 'still_held': len(me.held), 'n': n, 'worst_lag': worst, 'late_pct': 100.0 * late / samples if samples else 0.0,
           'not_drawn': not_drawn, 'extra': extra, 'held': len(held), 'in_view': in_view, 'churn': churn,
           'frames_s': (WINDOW + SETTLE) / secs}
    if len(lines) >= 2:
        a, z = lines[0], lines[-1]
        dt = max(1, z['ms'] - a['ms']) / 1000
        row.update(folded=folds[-1] - folds[0] if len(folds) >= 2 else None)
        row.update(max_queued=max(x['max_queued'] for x in lines), overflows=z['overflows'] - a['overflows'],
                   bad=z['bad'] - a['bad'], cmds_s=(z['commands'] - a['commands']) / dt, heap_min=z['heap_min'])
    return row, lines


def main(rom, out, sizes):
    os.makedirs(out, exist_ok=True)
    print('a crowd on Emerald\'s maps through one emulated adapter, by view, %d link transfers a frame' % PER_FRAME)
    world = W.World(rom)
    if NATIVE:
        print('  the agent: NovaBoot\'s resident payload (%s)' % NNA.MB)
        symbols = NNA.payload_symbols(NNA.PROBE_ELF)
        m = E.Multi(rom, 1)
        g = OS.Game(m, 0)
        NNA.boot_native_payload(m, [g], ES.continue_save(rom, out), open(NNA.MB, 'rb').read(),
                                symbols['nb_agent_stats'])
        where = NNA.warp_native_all(m, [g], OS.SPOTS[:1])
        NNA.keep_quiet_native([g])
    else:
        states, _ = L4.make_states(rom, out)
        m = E.Multi(rom, 1)
        m.core(0).load_state(states[0])
        g = OS.Game(m, 0)
        m.run(10)
        where = OS.warp_all(m, [g], OS.SPOTS[:1])
    check('the player in Littleroot Town (%s)' % (where,), where[0][:2] == OS.LITTLEROOT)
    home = g.player()
    if not NATIVE:
        code = A.build(m.sym)
        A.install(g.c, code)
        NA.hook(g)

    board, rows = None, []
    srv = MS.Server(world=world, view=True)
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
        check('the relay joined the server, as slot %d' % MS.VIEW_SELF, srv.boards[0].welcomed)
        board.transfer(0)
        board.resent = 0
        FRAME(m, [g], srv, [0])
        m.ext_clock(True)
        for _ in range(60):
            FRAME(m, [g], srv, [0])
        me = srv.boards[0]
        check('the server has the GBA\'s player where the game has it',
              me.state is not None and (me.state.map(), me.state.x, me.state.y) == (home[:2], home[2], home[3]),
              (me.state, home))
        crowd = Crowd(srv, world, (home[:2], home[2], home[3]), random.Random(5))
        for n in sizes:
            row, lines = run_size(m, g, board, srv, crowd, me, n)
            rows.append(row)
            print('    N=%-3d a %d-frame stall, %d messages released at once' % (n, STALL, row['stalled']))
            print('    N=%-3d in view %2d, slots held %2d, slots changing hands %d; late %5.1f%%  worst %2d  '
                  'not drawn %d  extra %d  max queue %s  folded %s  overflows %s  bad %s  %s commands/s  heap min %s  '
                  '[%.1f frames/s]' % (
                      n, row['in_view'], row['held'], row['churn'], row['late_pct'], row['worst_lag'],
                      row['not_drawn'], row['extra'], row.get('max_queued'), row.get('folded'), row.get('overflows'),
                      row.get('bad'),
                      '%.0f' % row['cmds_s'] if 'cmds_s' in row else '?', row.get('heap_min'), row['frames_s']))
            check('N=%d: the board\'s stats lines arrive' % n, len(lines) >= 2, len(lines))
            check('N=%d: with the crowd stopped, every slot held has its figure on its player\'s tile, '
                  'and no other figure' % n, row['not_drawn'] == 0 and row['extra'] == 0,
                  (row['not_drawn'], row['extra']))
            check('N=%d: when the crowd leaves, every figure goes' % n, row['left'] == 0 and row['still_held'] == 0,
                  (row['left'], row['still_held']))
            check('N=%d: the view was full (%d in it, %d slots)' % (n, row['in_view'], MS.VIEW_SLOTS),
                  row['in_view'] > MS.VIEW_SLOTS and row['held'] == MS.VIEW_SLOTS)
            check('N=%d: no bad frame and no overflow at the board' % n,
                  row.get('bad', 1) == 0 and row.get('overflows', 1) == 0, (row.get('bad'), row.get('overflows')))
        if NATIVE:
            st = struct.unpack('<10I', g.c.read(symbols['nb_agent_stats'], 40))
            k = {'bad': st[3], 'overflow': st[2], 'rx_dropped': st[4], 'commands': st[1]}
            check('no word lost to a full native RX ring, no mailbox overflow (%s)' % k,
                  k['rx_dropped'] == 0 and k['overflow'] == 0)
        else:
            k = A.counts(g.c)
        check('no bad frame reached the agent', k['bad'] == 0, k)
        check('none reached the server', srv.bad_frames() == 0, srv.bad_frames())
        check('the crowd\'s moves: none refused by the map', not any(r in srv.crowd_refused for r in MS.REFUSED),
              srv.crowd_refused)
        check('the GBA\'s moves the server judged: %s' % dict(sorted(srv.moves.items())),
              not any(r in srv.moves for r in MS.REFUSED))
        g.c.shot(os.path.join(out, 'novaboot-crowd-%d.png' % sizes[-1]))
    except (RuntimeError, TimeoutError) as e:
        check('ran to the end', False, '%s: %s' % (type(e).__name__, e))
    finally:
        if board:
            board.stop()

    with open(os.path.join(out, 'crowd.txt'), 'w') as f:
        f.write('link transfers a frame: %d\n' % PER_FRAME)
        f.write('N in_view held churn late%% worst not_drawn extra max_queued overflows bad commands/s heap_min\n')
        for r in rows:
            f.write('%d %d %d %d %.1f %d %d %d %s %s %s %s %s\n' % (
                r['n'], r['in_view'], r['held'], r['churn'], r['late_pct'], r['worst_lag'], r['not_drawn'],
                r['extra'], r.get('max_queued'), r.get('overflows'), r.get('bad'),
                '%.0f' % r.get('cmds_s', -1), r.get('heap_min')))
    print('novaboot_crowd: %s' % ('all checks passed' if not fails else 'FAILURES'))
    return 1 if fails else 0


if __name__ == '__main__':
    rom = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('EMERALD_ROM', '')
    if not rom or not os.path.exists(rom):
        print('novaboot_crowd  skipped: no ROM')
        sys.exit(77)
    out = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else \
        os.path.join(E.ROOT, 'build/novaboot-crowd')
    sys.exit(main(rom, out, tuple(int(a) for a in sys.argv[3:] if not a.startswith('--')) or SIZES))
