"""test_mmo_crowd.py -- the shared overworld's server with a crowd, on
Emerald's real maps (doc/MMO.md, "A crowd on the maps"). Host only: no
emulator; the maps come from the user's ROM (qemu/emerald_world.py).

    python3 -I qemu/test_mmo_crowd.py <emerald.gba> [N ...]

N players walk at walking pace (a step every 16 frames) from Littleroot
Town to Petalburg City, two thirds of them in Littleroot and Route 101,
the rest spread along the way, each on the tiles the game's collision lets
it walk (emerald_world: the map's walls, its one-way edges, elevation; and
off one map's edge onto the next). A few of them are boards: they talk to
the server over a socket, as a board does, walk the same way, and keep the
table a board keeps (slot -> where that player is) from what they hear.

Checked, for each N (each fails when what it covers breaks):
  - every move the server took is one the game would take, and no two
    players ever stand on one tile at one level (a bridge has two);
  - a step into a wall, a board's or the crowd's, is refused (the board is
    put back with MN_PLACE); a step onto a door is let through;
  - every board's table, every frame the test samples, is exactly the
    nearest 15 players in the screens around it (its own and the eight
    around, across map borders, in its map's frame), worked out here by
    brute force over every player, not through the server's index; slots
    0-14 only, MN_GONE only for a slot in use;
  - MN_WHERE's answer (MN_SEEN per screen, MN_SEEN_END, a page at a time)
    is every other player, screen by screen, and no page is over
    SEEN_PAGE screens; no message to a board is lost to a full socket.
Measured: what a board hears a second (messages, bytes), and the server's
time per simulated second. The server keeps up while that time is under a
second; this is the tests' Python server, so the number is for comparing N,
not a deployment's.
"""
import os
import random
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import emerald_world as W      # noqa: E402
import mmo_net as N            # noqa: E402
import mmo_server as MS        # noqa: E402

SIZES = (60,)
ROUTE = ('LittlerootTown', 'Route101', 'OldaleTown', 'Route103', 'Route102', 'PetalburgCity')
CROWDED = ('LittlerootTown', 'Route101')
BOARDS = 4
STEP = 16                       # frames a walking step takes
SECONDS = 20                    # simulated, at 60 frames a second
BIG = 1000                      # past this many players, the crowd spreads over every town and route
SAMPLE = 8                      # frames between checks of the boards' tables
DIRS = {1: (0, 1), 2: (0, -1), 3: (-1, 0), 4: (1, 0)}

fails = 0


def check(what, ok, detail=None):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, (' (%s)' % (detail,)) if detail and not ok else ''))
    fails += 0 if ok else 1


class Walker:
    """How a player picks its next step: on the way it was going while the
    game allows it, else a turn to a way it allows, on plain ground."""

    def __init__(self, world, maps, rng):
        self.world, self.maps, self.rng = world, maps, rng

    def next(self, st, way):
        w = self.world
        m = w.map(st.map())
        for d in [way] + self.rng.sample([1, 2, 3, 4], 4):
            why, at = w.check_step(m, st.x, st.y, st.elevation, d)
            if why != W.OK:
                continue
            tm, tx, ty, z = at
            if tm.name not in self.maps or not w.crowd_ok(tm, tx, ty):
                continue
            return d, N.State(tm.group, tm.num, tx, ty, d, z, st.gender)
        return way, None


class FakeBoard:
    """A board as the server sees it: a socket. Keeps the board's table."""

    def __init__(self, srv):
        mine, theirs = socket.socketpair()
        theirs.setblocking(False)
        mine.setblocking(False)
        self.sock = mine
        self.b = MS.Board(theirs, len(srv.boards))
        srv.boards.append(self.b)
        self.reader = N.Reader()
        self.table = {}                      # slot -> state
        self.placed = []
        self.seen, self.total, self.next, self.pages = None, None, None, 0
        self.welcome = None
        self.errors = []
        self.bytes = self.msgs = 0

    def send(self, mtype, **kw):
        self.sock.sendall(N.encode(mtype, **kw))

    def drain(self):
        while True:
            try:
                data = self.sock.recv(65536)
            except BlockingIOError:
                return
            if not data:
                return
            self.bytes += len(data)
            for t, f in self.reader.feed(data):
                self.msgs += 1
                if t == N.WELCOME:
                    self.welcome = f['pid']
                elif t == N.PLAYER:
                    if not 0 <= f['pid'] < MS.VIEW_SLOTS:
                        self.errors.append('PLAYER for slot %d' % f['pid'])
                    self.table[f['pid']] = f['state']
                elif t == N.GONE:
                    if f['pid'] not in self.table:
                        self.errors.append('GONE for slot %d, not in use' % f['pid'])
                    self.table.pop(f['pid'], None)
                elif t == N.PLACE:
                    self.placed.append(f['state'])
                elif t == N.SEEN:
                    self.seen = self.seen or {}
                    g, n, sx, sy, count = f['seen']
                    self.seen[(g, n, sx, sy)] = count
                elif t == N.SEEN_END:
                    self.total, self.next = f['total'], f['next']
                    self.pages += 1


def expected_view(world, players, o):
    """The nearest 15 to o in the screens around it, by brute force:
    {state in o's frame}."""
    st = o.state
    home = world.map(st.map())
    cx, cy = (st.x - W.MAP_OFFSET) // 15, (st.y - W.MAP_OFFSET) // 10
    x0, x1 = (cx - 1) * 15 + W.MAP_OFFSET, (cx + 2) * 15 + W.MAP_OFFSET
    y0, y1 = (cy - 1) * 10 + W.MAP_OFFSET, (cy + 2) * 10 + W.MAP_OFFSET
    near = []
    for p in players:
        if p is o or p.state is None:
            continue
        ps = p.state
        at = world.frame(world.map(ps.map()), ps.x, ps.y, home)
        if at is None or not (x0 <= at[0] < x1 and y0 <= at[1] < y1):
            continue
        f = N.State(home.group, home.num, at[0], at[1], ps.facing, ps.elevation, ps.gender)
        near.append((max(abs(at[0] - st.x), abs(at[1] - st.y)), p.pid, f))
    near.sort(key=lambda t: (t[0], t[1]))
    return [f for _d, _p, f in near[:MS.VIEW_SLOTS]], len(near)


def free_tiles(world, maps):
    out = []
    for name in maps:
        m = world.by_name(name)
        for y in range(W.MAP_OFFSET, m.height + W.MAP_OFFSET):
            for x in range(W.MAP_OFFSET, m.width + W.MAP_OFFSET):
                if m.tile(x, y)[0] == 0 and world.crowd_ok(m, x, y):
                    out.append((m, x, y))
    return out


def run(world, n, rng):
    # Past BIG, the crowd has every town and route (map group 0) to spread over.
    route = ROUTE if n <= BIG else tuple(world.map(0, k).name for k in range(world.group_sizes[0]))
    print('N = %d: %d boards and %d simulated players, %d s at walking pace, on %d maps'
          % (n, BOARDS, n - BOARDS, SECONDS, len(route)))
    srv = MS.Server(maxp=16, world=world, view=True)
    walker = Walker(world, route, rng)
    crowded, spread = free_tiles(world, CROWDED), free_tiles(world, route)
    rng.shuffle(crowded)
    rng.shuffle(spread)
    taken = set()

    def place():
        while True:
            pool = crowded if len(taken) < 2 * n // 3 and crowded else spread
            if not pool:
                raise SystemExit('N = %d: more players than free tiles on the route' % n)
            m, x, y = pool.pop()
            if (m.key(), x, y) not in taken:
                taken.add((m.key(), x, y))
                return N.State(m.group, m.num, x, y, 1, m.tile(x, y)[1], rng.randrange(2))

    boards = [FakeBoard(srv) for _ in range(BOARDS)]
    for fb in boards:
        fb.send(N.HELLO)
    srv.poll()
    lr = world.by_name('LittlerootTown')
    # Board 0 beside a wall (for the wall check); board 1 on Littleroot's
    # north edge facing Route 101 (it walks on that way: a border crossing).
    beside = [(m, x, y) for m, x, y in crowded if (m.key(), x, y) not in taken and any(
        world.check_step(m, x, y, m.tile(x, y)[1], d)[0] == W.WALL for d in DIRS)]
    edge = [(lr, x, W.MAP_OFFSET) for x in range(W.MAP_OFFSET, lr.width + W.MAP_OFFSET)
            if world.crowd_ok(lr, x, W.MAP_OFFSET) and lr.tile(x, W.MAP_OFFSET)[0] == 0]
    for i, fb in enumerate(boards):
        fb.drain()
        if i < 2:
            m, x, y = (beside if i == 0 else edge)[0]
            taken.add((m.key(), x, y))
            fb.st = N.State(m.group, m.num, x, y, 1, m.tile(x, y)[1], 0)
        else:
            fb.st = place()
        fb.way = 2 if i == 1 else 1
        fb.send(N.STATE, state=fb.st)
    srv.poll()
    crowd = []
    for _ in range(n - BOARDS):
        b = srv.add_player(place())
        b.way = rng.choice([1, 2, 3, 4])
        crowd.append(b)
    for fb in boards:
        fb.drain()
    check('every board welcomed as slot %d' % MS.VIEW_SELF, all(fb.welcome == MS.VIEW_SELF for fb in boards))

    # Walls: a board and a simulated player each try one.
    fb = boards[0]
    m = world.map(fb.st.map())
    wall = next(((d, world.locate(m, fb.st.x + dx, fb.st.y + dy)) for d, (dx, dy) in DIRS.items()
                 if world.check_step(m, fb.st.x, fb.st.y, fb.st.elevation, d)[0] == W.WALL), None)
    if wall is not None:
        d, (tm, tx, ty) = wall
        fb.send(N.STATE, state=N.State(tm.group, tm.num, tx, ty, d, fb.st.elevation, fb.st.gender))
        srv.poll()
        fb.drain()
        check('a board\'s step into a wall is refused: put back where it was',
              fb.placed and fb.placed[-1] == fb.st and srv.boards[fb.b.pid].state == fb.st, fb.placed)
        fb.send(N.STATE, state=fb.st)        # back where the server has it
        srv.poll()
    else:
        check('a board next to a wall, for the wall check', False)
    walls = []
    for b in crowd:
        m = world.map(b.state.map())
        walls = [(d, world.locate(m, b.state.x + dx, b.state.y + dy)) for d, (dx, dy) in DIRS.items()
                 if world.check_step(m, b.state.x, b.state.y, b.state.elevation, d)[0] in MS.REFUSED]
        if walls:
            break
    check('a simulated player beside a wall, for the wall check', bool(walls))
    if walls:
        d, at = walls[0]
        st = N.State(at[0].group, at[0].num, at[1], at[2], d, b.state.elevation, b.state.gender) if at else \
            N.State(b.state.group, b.state.num, b.state.x + DIRS[d][0], b.state.y + DIRS[d][1], d, 3, 0)
        before = b.state
        check('a simulated player\'s step into a wall is refused', not srv.move(b, st) and b.state == before)
        srv.crowd_refused = {}

    # Doors: from the tile below Littleroot's first warp, a board steps on it.
    door = sorted(lr.warps)[0]
    below = N.State(lr.group, lr.num, door[0], door[1] + 1, 2, 3, 0)
    onto = N.State(lr.group, lr.num, door[0], door[1], 2, 3, 0)
    check('a step onto a door is a warp, let through (%d,%d)' % door,
          srv.judge(below, onto) == MS.WARP, srv.judge(below, onto))

    on_wall = crowding = across = crowd_crossed = tried = walked = 0
    worst_table = mismatches = 0
    first_mismatch = None
    max_view = 0
    t0 = time.process_time()
    frames = 60 * SECONDS
    for f in range(frames):
        for i, b in enumerate(crowd):
            if (f + 3 * i) % STEP == 0:
                b.way, st = walker.next(b.state, b.way)
                tried += 1
                if st is not None:
                    old_map = b.state.map()
                    if srv.move(b, st):
                        walked += 1
                        crowd_crossed += st.map() != old_map
        for i, fb in enumerate(boards):
            if (f + 5 * i) % STEP == 0:
                fb.way, st = walker.next(fb.st, fb.way)
                if st is not None:
                    fb.send(N.STATE, state=st)
                    fb.st = st
        srv.poll()
        for fb in boards:
            fb.drain()
            if srv.boards[fb.b.pid].state != fb.st:    # refused (another player was there): back
                fb.st = srv.boards[fb.b.pid].state
        if f % SAMPLE:
            continue
        everyone = [p for p in srv.boards if p.state is not None]
        tiles = {}
        for p in everyone:
            k = (p.state.map(), p.state.x, p.state.y)
            tiles.setdefault(k, []).append(p.state.elevation)
            if world.map(p.state.map()).tile(p.state.x, p.state.y)[0]:
                on_wall += 1
        # Two on a tile only where the game lets them pass (a bridge: one on
        # it, one under it): elevations neither 0 nor 15, and different.
        for zs in tiles.values():
            for i in range(len(zs)):
                for j in range(i + 1, len(zs)):
                    if zs[i] in (0, 15) or zs[j] in (0, 15) or zs[i] == zs[j]:
                        crowding += 1
        for fb in boards:
            want, cands = expected_view(world, srv.boards, srv.boards[fb.b.pid])
            max_view = max(max_view, cands)
            mine = srv.boards[fb.b.pid].state.map()
            across += sum(1 for p in everyone if p.state.map() != mine and p.pid != fb.b.pid
                          and any(s.x == x and s.y == y for s in fb.table.values()
                                  for x, y in [world.frame(world.map(p.state.map()), p.state.x, p.state.y,
                                                           world.map(mine)) or (None, None)]))
            got = sorted(fb.table.values(), key=lambda s: s.key())
            want = sorted(want, key=lambda s: s.key())
            worst_table = max(worst_table, len(got))
            if got != want:
                mismatches += 1
                first_mismatch = first_mismatch or (f, fb.b.pid, len(got), len(want))
    cpu = time.process_time() - t0

    moves = srv.moves
    check('no player ever on a tile the game calls a wall, nor two on one tile at one level', on_wall == 0 and crowding == 0,
          'on walls %d, shared tiles %d' % (on_wall, crowding))
    check('the crowd\'s moves: none refused by the map (all chosen as the game allows)',
          not any(k in srv.crowd_refused for k in MS.REFUSED), srv.crowd_refused)
    check('every board\'s table is the nearest %d in its screens, at every sample (up to %d players in a view)'
          % (MS.VIEW_SLOTS, max_view), mismatches == 0, 'first (frame, board, got, want) %r' % (first_mismatch,))
    check('a board\'s table never over %d (worst %d) and every slot message valid'
          % (MS.VIEW_SLOTS, worst_table), worst_table <= MS.VIEW_SLOTS and not any(fb.errors for fb in boards),
          [fb.errors[:3] for fb in boards])
    check('the view was full: more players in sight than slots', max_view > MS.VIEW_SLOTS)
    check('the boards\' moves the server judged: %s' % dict(sorted(moves.items())),
          not any(k in moves for k in MS.REFUSED[1:]) and moves.get(MS.STEP, 0) > 0)
    crossed = moves.get(MS.CROSS, 0) + crowd_crossed
    check('players crossed map borders (boards %d, the crowd %d) and boards saw players across one (%d sightings)'
          % (moves.get(MS.CROSS, 0), crowd_crossed, across), moves.get(MS.CROSS, 0) > 0 and across > 0)

    # The region map: where everyone is, a screen at a time.
    fb = boards[1]
    fb.seen, fb.total, fb.next, fb.pages = None, None, 0, 0
    big_page = 0
    while fb.next != N.SEEN_DONE and fb.pages < 1000:
        start, before = fb.next, fb.msgs
        fb.next = None
        fb.send(N.WHERE, start=start)
        srv.poll()
        fb.drain()
        big_page = max(big_page, fb.msgs - before)
        if fb.next is None:
            break
    truth = {}
    for p in srv.boards:
        if p.state is not None and p.pid != fb.b.pid:
            k = MS.cell_of(p.state)
            truth[k] = truth.get(k, 0) + 1
    check('MN_WHERE: %d screens with players, %d players, as they are, in %d pages of at most %d messages'
          % (len(truth), sum(truth.values()), fb.pages, big_page),
          fb.seen == truth and fb.total == n - 1 and big_page <= N.SEEN_PAGE + 1, (len(fb.seen or {}), fb.total))
    check('no message to a board lost to a full socket', not any(p.send_failed for p in srv.boards),
          [p.send_failed for p in srv.boards if p.sock is not None])

    secs = SECONDS
    per = [(fb.msgs / secs, fb.bytes / secs) for fb in boards]
    worst = max(per)
    row = (n, worst[0], worst[1], cpu / secs, crossed, max_view, 100.0 * walked / max(tried, 1))
    print('    a board hears at most %.1f messages a second (%.0f bytes); the server takes %.3f s a simulated '
          'second; %d steps across map borders; %.0f%% of the crowd\'s steps taken (the rest blocked)'
          % (row[1:5] + row[6:7]))
    for fb in boards:
        fb.sock.close()
    return row


def main(rom, sizes):
    world = W.World(rom)
    print('the shared overworld\'s server with a crowd on Emerald\'s maps, %s' % ' -> '.join(ROUTE))
    rows = [run(world, n, random.Random(11 + n)) for n in sizes]
    print('\n  %6s  %10s  %10s  %12s  %10s  %8s' % ('N', 'msgs/s', 'bytes/s', 'server s/s', 'in sight', 'walked'))
    for n, msgs, byts, cpu, _c, view, moved in rows:
        print('  %6d  %10.1f  %10.0f  %12.3f  %10d  %7.0f%%' % (n, msgs, byts, cpu, view, moved))
    print('test_mmo_crowd: %s' % ('all ok' if not fails else '%d FAILED' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], tuple(int(a) for a in sys.argv[2:]) or SIZES))
