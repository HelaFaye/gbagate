"""novaboot_adapter.py -- Pokemon Emeralds in one overworld, each through
its own emulated adapter: the in-game agent's link words go to the touch
carrier's own firmware on qemu_esp32 (the hybrid image, Link: NovaBoot,
reached by touch), whose relay (src/mmo_relay.c) talks to one server
(qemu/mmo_server.py). overworld_sync.py checked the same with the test
script in the board's place; this is the board doing its part.

    python3 -I test/mgba/novaboot_adapter.py <emerald.gba> <out-dir> [players]

players: 2 (the default) to 4, an emulated adapter for each.

What is real: the games (mGBA cores), the agent in each (a game Task,
test/mgba/mmo_agent.py: its player's MMO_STATE out, the board's commands
into its mailbox, run with the game's own functions; its words on the GBA's
own serial port, a Multi-Play child with its own interrupt handler, sharing
the port with the game's link code), the board's firmware and drivers
(QEMU, the hybrid image), the link_proto bridge and the server tunnel, the
server. What stands in: the cable between the GBA's SIO and the board's
bridge -- each game alone on its own cable under an outside parent
(mgba_multi.c, external-parent mode), whose transfers, twelve a frame as
the board's PHY clocks them as parent, this script exchanges with the board
-- and, for the board, the server tunnel (a
UART, where a board would use its network). The town is quieted as
overworld_sync.py quiets it.

Checked, on every game, for every other player:
  - their figure appears, on their tile, facing their way;
  - while they walk their scripted route, the figure is never more than one
    step behind;
  - once they stop, it stands on their tile facing their way, and is drawn
    (its sprite exists, is not hidden);
Collisions: players 0 and 1 stand two tiles apart and step onto the tile
between them in the same frame. Each game lets its player go (the other's
figure is still on its own tile there); the server takes one step and
refuses the other, and that game puts its player back (MMO_PLACE): the two
end on different tiles, the loser where it started with its camera and map
moved with it, and each game shows the other where they are. The winner
then walks back to its spot for the routes.
and: the agents' mailboxes never overflowed, no bad frame reached either
end, no word was resent; the screens and the boards' panels are saved.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'qemu'))
import emerald as E            # noqa: E402
import link4 as L4             # noqa: E402
import mmo_agent as A          # noqa: E402
import overworld_sync as OS    # noqa: E402
import mmo_adapter as MA       # noqa: E402
import mmo_server as MS        # noqa: E402

PER_FRAME = 12                 # link transfers a frame, each way: the board's pace
#                                (NOVABOOT_LINK_PERIOD_US, pio/src/gate_app.c)
FRAME_QUANTA = 274             # mgba_multi.c quanta (1024 cycles) in a frame
GAP_QUANTA = round(FRAME_QUANTA / PER_FRAME)

fails = 0

# One of the game's own link calls (FN: OpenLink, CloseLink), from the main
# loop, then back to the overworld.
LINK_CALL = r'''
typedef void (*fn)(void);
void entry(void) {
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(FN | 1))();
}
'''


def check(what, ok, detail=None):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, (' (%r)' % (detail,)) if detail is not None and not ok else ''))
    fails += 0 if ok else 1


def hook(g):
    """The agent's task, whenever the overworld runs without it (a map load
    resets the tasks)."""
    c, t = g.c, g.c.sym['gTasks']
    if c.callback2() != c.sym['CB2_Overworld'] | 1:
        return
    for k in range(16):
        if c.r8(t + 40 * k + 4) and c.r32(t + 40 * k) == A.AGENT | 1:
            return
    c.call_once(OS.CREATE, base=E.FREE_EWRAM + 0xE00, defines={'AGENT_ENTRY': hex(A.AGENT | 1)})


def press_until_moved(m, games, srv, n, keys, limit=40):
    """Hold each player's key until their step starts (the game moves the
    player's coordinates as a step begins), so each takes exactly one."""
    start = {i: games[i].player()[2:4] for i in keys}
    for _ in range(limit):
        ks = [0] * n
        for i, k in keys.items():
            if games[i].player()[2:4] == start[i]:
                ks[i] = k
        if not any(ks):
            break
        frame(m, games, srv, ks)


def frame(m, games, srv, keys):
    m.run(1, keys)
    OS.keep_quiet(games)
    for g in games:
        hook(g)
    srv.poll(0)


def main(rom, out, n):
    os.makedirs(out, exist_ok=True)
    print('emerald overworld, %d players, each through an emulated adapter' % n)
    states, _ = L4.make_states(rom, out)
    m = E.Multi(rom, n)
    for i in range(n):
        m.core(i).load_state(states[i])
    games = [OS.Game(m, i) for i in range(n)]
    m.run(10)
    where = OS.warp_all(m, games, OS.SPOTS[:n])
    check('every player in Littleroot Town, on its own tile (%s)' % where,
          all(w[:2] == OS.LITTLEROOT for w in where) and len({w[2:] for w in where}) == n)
    code = A.build(m.sym)
    for g in games:
        A.install(g.c, code)
        hook(g)

    boards, srv = [], MS.Server()
    m.ext_parent(lambda i, w: boards[i].transfer(w), GAP_QUANTA)
    m.attach()
    try:
        boards = [MA.Adapter(i, out) for i in range(n)]
        for b in boards:
            check('board %d boots' % b.i, b.wait_log('tasks started for the gate image', 120))
        time.sleep(2.5)
        for b in boards:
            srv.connect('127.0.0.1', b.net_port)
            check('board %d: Link: NovaBoot, by touch' % b.i, b.start_novaboot())
            check('board %d: its link is up' % b.i, b.connect_link())
        end = time.time() + 5
        while time.time() < end and not all(x.welcomed for x in srv.boards):
            srv.poll(0.05)
        check('every relay joined the server', all(x.welcomed for x in srv.boards))
        for b in boards:                       # the sessions idled during set-up
            b.transfer(0)
            b.resent = 0
        frame(m, games, srv, [0] * n)          # each agent claims its port
        m.ext_clock(True)

        for _ in range(60):
            frame(m, games, srv, [0] * n)
        seen = all(g.figure(k) for g in games for k in range(n) if k != g.i)
        check('every game shows every other player', seen,
              ([[bool(g.figure(k)) for k in range(n)] for g in games],
               'server sent %s, failed %s' % (srv.sent, [x.send_failed for x in srv.boards]),
               'told %s, taken %s' % ([x.told for x in srv.boards], [b.net_counts() for b in boards])))

        # Collisions: players 0 and 1 onto the free tile between them, at once.
        p0, p1 = games[0].player(), games[1].player()
        mid = ((p0[2] + p1[2]) // 2, p0[3])
        check('players 0 and 1 two tiles apart, the tile between them free',
              p0[3] == p1[3] and p1[2] - p0[2] == 2, (p0[2:4], p1[2:4]))
        press_until_moved(m, games, srv, n, {0: E.RIGHT, 1: E.LEFT})
        for _ in range(90):
            frame(m, games, srv, [0] * n)
        refused = [b.refused for b in srv.boards[:2]]
        q0, q1 = games[0].player(), games[1].player()
        check('both step onto it: the server refuses one (%s)' % refused, sorted(refused) == [0, 1], refused)
        win = 0 if refused[1] else 1
        lose, start = 1 - win, (p0, p1)
        check('... the winner holds the tile, the loser is back where it started',
              (q0, q1)[win][2:4] == mid and (q0, q1)[lose][2:4] == start[lose][2:4], (q0[2:4], q1[2:4]))
        k = A.counts(games[lose].c)
        check('... put back by its own agent, once', k['placed'] == 1, k['placed'])
        c = games[lose].c
        sb = c.r32(c.sym['gSaveBlock1Ptr'])
        pos = (c.r16(sb) - 0x10000 if c.r16(sb) & 0x8000 else c.r16(sb), c.r16(sb + 2))
        check('... its camera and map moved with it', pos == (start[lose][2] - 7, start[lose][3] - 7), pos)
        f01, f10 = games[0].figure(1), games[1].figure(0)
        check('... and each game shows the other where they are',
              f01 is not None and f10 is not None and f01[:2] == q1[2:4] and f10[:2] == q0[2:4] and not f01[4] and not f10[4],
              (f01, q1[2:4], f10, q0[2:4]))
        press_until_moved(m, games, srv, n, {win: E.LEFT if win == 0 else E.RIGHT})
        for _ in range(60):
            frame(m, games, srv, [0] * n)
        check('the winner walks back to its spot', games[win].player()[2:4] == start[win][2:4],
              (games[win].player()[2:4], start[win][2:4]))

        worst = 0
        routes = OS.ROUTES[:n]
        frames = max(sum(t for _, t in r) for r in routes) + 1
        for f in range(frames + 150):
            frame(m, games, srv, [OS.keys_at(r, f) for r in routes])
            if f < frames:
                for g in games:
                    for k in range(n):
                        fig = g.figure(k) if k != g.i else None
                        if fig:
                            p = games[k].player()
                            worst = max(worst, abs(fig[0] - p[2]) + abs(fig[1] - p[3]))
        check('while walking, every figure within one step of its player (worst %d)' % worst, worst <= 1)

        for g in games:
            for k in range(n):
                if k == g.i:
                    continue
                p, fig = games[k].player(), g.figure(k)
                check('game %d shows player %d on their tile, facing their way, drawn' % (g.i, k),
                      fig is not None and fig[:3] == (p[2], p[3], p[4]) and not fig[4],
                      (fig, p[2:5]))
        counts = [A.counts(g.c) for g in games]
        check('every agent holds the serial port, as a Multi-Play child', all(c['own_port'] for c in counts), counts)
        cables = [m.ext_stats(g.i) for g in games]
        check('every transfer reached its agent: one interrupt each, its GBA on the bus',
              all(x[1] == 0 and c['transfers'] == x[0] & 0xFFFF for x, c in zip(cables, counts)),
              (cables, [c['transfers'] for c in counts]))
        check('no word lost to a full RX ring', not any(c['rx_dropped'] for c in counts), counts)
        check('no agent mailbox overflowed', not any(c['overflow'] for c in counts), counts)
        check('no bad frame reached an agent', not any(c['bad'] for c in counts), counts)
        check('none reached the server', srv.bad_frames() == 0, srv.bad_frames())
        check('no word had to be sent again', not any(b.resent for b in boards), [b.resent for b in boards])
        check('the server sent every message whole', not any(x.send_failed for x in srv.boards),
              [x.send_failed for x in srv.boards])
        taken = [b.net_settled(x.told) for b, x in zip(boards, srv.boards)]
        check('every board took every message the server sent it, none dropped',
              all(t is not None and t[0] == x.told and t[1] == 0 for t, x in zip(taken, srv.boards)),
              ['taken %s vs sent %d' % (t, x.told) for t, x in zip(taken, srv.boards)])

        # The port, shared: the game opens its own cable link on game 0 (as
        # the Cable Club does), and closes it again.
        c, gm = games[0].c, games[0].c.sym['gMain']
        game_cb = c.sym['SerialCB'] | 1
        c.call_once(LINK_CALL, defines={'FN': hex(c.sym['OpenLink'])})
        for _ in range(3):
            frame(m, games, srv, [0] * n)
        mine, cable = A.counts(c)['transfers'], m.ext_stats(0)[0]
        for _ in range(10):
            frame(m, games, srv, [0] * n)
        k = A.counts(c)
        check('the game opens its link: the agent gives the port back (SerialCB the callback)',
              c.r8(c.sym['sLinkOpen']) == 1 and c.r32(gm + 0x18) == game_cb and not k['own_port'],
              (c.r8(c.sym['sLinkOpen']), hex(c.r32(gm + 0x18)), k['own_port']))
        check('... and the transfers go to the game, not the agent',
              k['transfers'] == mine and m.ext_stats(0)[0] > cable, (k['transfers'] - mine, m.ext_stats(0)[0] - cable))
        c.call_once(LINK_CALL, defines={'FN': hex(c.sym['CloseLink'])})
        for _ in range(3):
            frame(m, games, srv, [0] * n)
        mine = A.counts(c)['transfers']
        for _ in range(10):
            frame(m, games, srv, [0] * n)
        k = A.counts(c)
        check('the game closes its link: the agent claims the port again, its transfers resume',
              c.r8(c.sym['sLinkOpen']) == 0 and k['own_port'] and c.r32(gm + 0x18) != game_cb
              and k['transfers'] - mine >= 10 * PER_FRAME - 1, (k['own_port'], k['transfers'] - mine))
        print('    words %s; server: %s in, %s out' % ([b.words for b in boards], srv.received, srv.sent))
        for g in games:
            g.c.shot(os.path.join(out, 'novaboot-adapter-%d.png' % g.i))
        for b in boards:
            b.shot(os.path.join(out, 'novaboot-adapter-board%d.ppm' % b.i))
    except (RuntimeError, TimeoutError) as e:
        check('ran to the end', False, '%s: %s' % (type(e).__name__, e))
    finally:
        for b in boards:
            b.stop()
    print('emerald overworld through emulated adapters: %s' % ('all checks passed' if not fails else 'FAILURES'))
    return 1 if fails else 0


if __name__ == '__main__':
    rom = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('EMERALD_ROM', '')
    if not rom or not os.path.exists(rom):
        print('emerald overworld through emulated adapters  skipped: no ROM')
        sys.exit(77)
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(E.ROOT, 'build/emerald')
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    sys.exit(main(rom, out, n))
