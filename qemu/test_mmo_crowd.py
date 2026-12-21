"""test_mmo_crowd.py -- the shared overworld's server with a crowd
(doc/MMO.md, "A crowd on the maps"). Host only: no emulator.

    python3 -I qemu/test_mmo_crowd.py <emerald.gba | --synthetic>
                                      [--latency none,wifi,...] [--summary file.md] [N ...]

The maps are Emerald's, from the user's ROM (qemu/emerald_world.py), or with
--synthetic a made-up grid of connected maps (qemu/synthetic_world.py: no
ROM, for CI). N players walk at walking pace (a step every 16 frames), two
thirds of them on the first two maps of the route (Littleroot Town and Route
101; M0_0 and M0_1), the rest along it, past BIG over every map (the crowded maps never more
than a third full: packed fuller, nobody can move), each on
the tiles the game's collision lets it walk. Four of them are boards: they
talk to the server over a socket, as a board does, walk the same way, keep
the table a board keeps (slot -> where that player is), and when the server
puts them back (MN_PLACE) go back and say so, as the agent does.

--latency runs each N once per profile (LATENCY): every message between a
board and the server is held back a random time, in order (a stream, as
TCP), sometimes behind a stall. The crowd walks for SECONDS, then everyone
stands still for SETTLE frames, long enough for any stall to clear.

Checked, for each N and profile (each fails when what it covers breaks):
  - every move the server took is one the game would take, and no two
    players ever stand on one tile at one level (a bridge has two);
  - a step into a wall, a board's or the crowd's, is refused (the board is
    put back with MN_PLACE); with the ROM, a step onto a door is let
    through;
  - with no latency, every board's table, every frame the test samples, is
    exactly the nearest 15 players in the screens around it (its own and
    the eight around, across map borders, in its map's frame), worked out
    here by brute force over every player, not through the server's index;
    with latency, the same once everyone has stood still; slots 0-14 only,
    MN_GONE only for a slot in use;
  - every board ends where the server has it;
  - MN_WHERE's answer (MN_SEEN per screen, MN_SEEN_END, a page at a time)
    is every other player, screen by screen, and no page is over
    SEEN_PAGE screens; no message to a board is lost to a full socket.
Measured: what a board hears a second (messages, bytes) and the most
MN_PLAYER it is handed in one frame (after a stall: each is a step the
board's relay queues for the agent, 32 at most, MMO_QUEUE; past that a
figure is placed instead of walked); how far behind its table is while the crowd
walks (each player in its view against the nearest entry: "late" more than
a step); its steps the server refused; and the server's own time (its poll
and the crowd's moves, not the test's checks) per simulated second. The
server keeps up while that is under a second; this is the tests' Python
server, so the number is for comparing N, not a deployment's.
"""
import os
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
import synthetic_world as SW   # noqa: E402

SIZES = (60,)
ROUTE = ('LittlerootTown', 'Route101', 'OldaleTown', 'Route103', 'Route102', 'PetalburgCity')
CROWDED = ('LittlerootTown', 'Route101')
SYNTH_ROUTE = ('M0_0', 'M0_1', 'M0_2', 'M0_3', 'M0_4', 'M0_5')
SYNTH_CROWDED = ('M0_0', 'M0_1')
# Latency profiles, in frames (60 a second): each message held back between
# lo and hi, and with chance p behind a stall of that many more.
LATENCY = {
    'none':   (0, 0, 0.0, 0),
    'wifi':   (2, 7, 0.0, 0),               # 33-117 ms
    'mobile': (5, 24, 0.01, 60),            # 83-400 ms, 1% behind a 1 s stall
    'bad':    (9, 48, 0.03, 120),           # 150-800 ms, 3% behind a 2 s stall
}
SETTLE = 300                    # frames everyone stands still at the end
BOARDS = 4
STEP = 16                       # frames a walking step takes
SECONDS = 20                    # simulated, at 60 frames a second
BIG = 1000                      # past this many players, the crowd spreads over every town and route
SAMPLE = 8                      # frames between checks of the boards' tables
PROGRESS_INTERVAL = 60         # log live population once per simulated second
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

    def next(self, st, way, figures=(), held=None):
        """figures: tiles (in st's map's frame) where the player sees another
        player; a board's game will not step there (figures are object
        events, and the game's own collision stops the step). held: for the
        crowd, whether another player holds a state's tile; the crowd walks
        around them too, as players do, instead of walking into them until
        two facing each other are stuck for good."""
        w = self.world
        m = w.map(st.map())
        for d in [way] + self.rng.sample([1, 2, 3, 4], 4):
            why, at = w.check_step(m, st.x, st.y, st.elevation, d)
            if why != W.OK or (st.x + DIRS[d][0], st.y + DIRS[d][1]) in figures:
                continue
            tm, tx, ty, z = at
            if tm.name not in self.maps or not w.crowd_ok(tm, tx, ty):
                continue
            nxt = N.State(tm.group, tm.num, tx, ty, d, z, st.gender)
            if held is not None and held(nxt):
                continue
            return d, nxt
        return way, None


class FakeBoard:
    """A board as the server sees it: a socket, behind a link with latency.
    Keeps the board's table, and goes back where MN_PLACE says."""

    def __init__(self, srv, latency, rng):
        mine, theirs = socket.socketpair()
        theirs.setblocking(False)
        mine.setblocking(False)
        self.sock = mine
        self.b = MS.Board(theirs, len(srv.boards))
        srv.boards.append(self.b)
        self.reader = N.Reader()
        self.latency, self.rng = latency, rng
        self.f = 0
        self.up, self.down = [], []          # (frame due, bytes), in order
        self.up_due = self.down_due = 0
        self.epoch = 0                       # the last put-back applied (mmo_net, "Put-back count")
        self.table = {}                      # slot -> state
        self.placed = []
        self.st = None
        self.seen, self.total, self.next, self.pages = None, None, None, 0
        self.welcome = None
        self.errors = []
        self.bytes = self.msgs = 0
        self.burst = 0                       # most MN_PLAYER handed to it in one frame
        self.counting = False

    def delay(self, last):
        lo, hi, p, stall = self.latency
        due = self.f + self.rng.randint(lo, hi) if hi else self.f
        if p and self.rng.random() < p:
            due += stall
        return max(last, due)

    def send(self, mtype, **kw):
        if mtype == N.STATE:
            kw['epoch'] = self.epoch
        self.up_due = self.delay(self.up_due)
        self.up.append((self.up_due, N.encode(mtype, **kw)))

    def pump(self):
        """What is due goes to the server."""
        while self.up and self.up[0][0] <= self.f:
            self.sock.sendall(self.up.pop(0)[1])

    def idle(self):
        return not self.up and not self.down

    def drain(self):
        while True:
            try:
                data = self.sock.recv(65536)
            except BlockingIOError:
                break
            if not data:
                break
            self.down_due = self.delay(self.down_due)
            self.down.append((self.down_due, data))
        n = 0                                # MN_PLAYER handed over this frame
        while self.down and self.down[0][0] <= self.f:
            data = self.down.pop(0)[1]
            if self.counting:
                self.bytes += len(data)
            for t, f in self.reader.feed(data):
                n += t == N.PLAYER
                if self.counting:
                    self.msgs += 1
                self.handle(t, f)
        if self.counting:
            self.burst = max(self.burst, n)

    def handle(self, t, f):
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
            # The agent puts the player back and reports where it now is.
            if f['epoch'] is not None and f['epoch'] == self.epoch:
                return                       # a put-back already applied: nothing to do
            self.placed.append(f['state'])
            if f['epoch'] is not None:
                self.epoch = f['epoch']
            self.st = f['state']
            self.send(N.STATE, state=self.st)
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


def staleness(world, srv, fb):
    """How far behind board fb's table is: for each player the server would
    show it, the distance to the nearest entry in its table. (lags, view size)."""
    want, cands = expected_view(world, srv.boards, srv.boards[fb.b.pid])
    have = list(fb.table.values())
    lags = [min([max(abs(h.x - w.x), abs(h.y - w.y)) for h in have] or [99]) for w in want]
    return lags, cands


class Setup:
    def __init__(self, world, route, crowded, edge, door):
        self.world, self.route, self.crowded = world, route, crowded
        self.edge = edge                     # (map, way): board 1 starts on that edge walking off it
        self.door = door


def run(setup, n, profile, rng):
    world = setup.world
    latency = LATENCY[profile]
    # Past BIG, the crowd has every map of group 0 to spread over.
    route = setup.route if n <= BIG else tuple(world.map(0, k).name for k in range(world.group_sizes[0]))
    print('N = %d, latency %s: %d boards and %d simulated players, %d s at walking pace, on %d maps'
          % (n, profile, BOARDS, n - BOARDS, SECONDS, len(route)), flush=True)
    wall_started = time.monotonic()
    srv = MS.Server(maxp=16, world=world, view=True)
    walker = Walker(world, route, rng)
    crowded, spread = free_tiles(world, setup.crowded), free_tiles(world, route)
    rng.shuffle(crowded)
    rng.shuffle(spread)
    crowded_cap = len(crowded) // 3
    taken = set()

    def place():
        while True:
            # Two thirds on the crowded maps, but never over a third of their
            # free tiles: packed fuller, nobody can move (players are solid).
            pool = crowded if len(taken) < min(2 * n // 3, crowded_cap) and crowded else spread
            if not pool:
                raise SystemExit('N = %d: more players than free tiles on the route' % n)
            m, x, y = pool.pop()
            if (m.key(), x, y) not in taken:
                taken.add((m.key(), x, y))
                return N.State(m.group, m.num, x, y, 1, m.tile(x, y)[1], rng.randrange(2))

    boards = [FakeBoard(srv, LATENCY['none'], rng) for _ in range(BOARDS)]

    def settle(frames=1):
        for _ in range(frames):
            for fb in boards:
                fb.f += 1
                fb.pump()
            srv.poll()
            for fb in boards:
                fb.drain()

    for fb in boards:
        fb.send(N.HELLO)
    settle()
    # Board 0 beside a wall (for the wall check); board 1 on an edge of the
    # first map facing the next (it walks on that way: a border crossing).
    beside = [(m, x, y) for m, x, y in crowded if (m.key(), x, y) not in taken and any(
        world.check_step(m, x, y, m.tile(x, y)[1], d)[0] == W.WALL for d in DIRS)]
    em, eway = world.by_name(setup.edge[0]), setup.edge[1]
    if eway == 2:
        line = [(x, W.MAP_OFFSET) for x in range(W.MAP_OFFSET, em.width + W.MAP_OFFSET)]
    else:
        line = [(em.width - 1 + W.MAP_OFFSET, y) for y in range(W.MAP_OFFSET, em.height + W.MAP_OFFSET)]
    edge = [(em, x, y) for x, y in line if world.crowd_ok(em, x, y) and em.tile(x, y)[0] == 0
            and world.check_step(em, x, y, em.tile(x, y)[1], eway)[0] == W.OK]
    for i, fb in enumerate(boards):
        if i < 2:
            m, x, y = (beside if i == 0 else edge)[0]
            taken.add((m.key(), x, y))
            fb.st = N.State(m.group, m.num, x, y, 1, m.tile(x, y)[1], 0)
        else:
            fb.st = place()
        fb.way = eway if i == 1 else 1
        fb.send(N.STATE, state=fb.st)
    settle()
    crowd = []
    for _ in range(n - BOARDS):
        b = srv.add_player(place())
        b.way = rng.choice([1, 2, 3, 4])
        crowd.append(b)
    settle()
    check('every board welcomed as slot %d' % MS.VIEW_SELF, all(fb.welcome == MS.VIEW_SELF for fb in boards))

    # Walls: a board and a simulated player each try one.
    fb = boards[0]
    m = world.map(fb.st.map())
    wall = next(((d, world.locate(m, fb.st.x + dx, fb.st.y + dy)) for d, (dx, dy) in DIRS.items()
                 if world.check_step(m, fb.st.x, fb.st.y, fb.st.elevation, d)[0] == W.WALL), None)
    if wall is not None:
        d, (tm, tx, ty) = wall
        home = fb.st
        fb.send(N.STATE, state=N.State(tm.group, tm.num, tx, ty, d, fb.st.elevation, fb.st.gender))
        settle(2)
        check('a board\'s step into a wall is refused: put back where it was',
              fb.placed and fb.placed[-1] == home and srv.boards[fb.b.pid].state == home, fb.placed)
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

    if setup.door:
        # Doors: from the tile below Littleroot's first warp, a board steps on it.
        lr = world.by_name('LittlerootTown')
        door = sorted(lr.warps)[0]
        below = N.State(lr.group, lr.num, door[0], door[1] + 1, 2, 3, 0)
        onto = N.State(lr.group, lr.num, door[0], door[1], 2, 3, 0)
        check('a step onto a door is a warp, let through (%d,%d)' % door,
              srv.judge(below, onto) == MS.WARP, srv.judge(below, onto))

    # From here, the links have the profile's latency.
    for fb in boards:
        fb.latency = latency
        fb.counting = True
        fb.placed = []
    srv.moves = {}
    on_wall = crowding = across = crowd_crossed = tried = walked = 0
    worst_table = mismatches = 0
    first_mismatch = None
    max_view = 0
    lag_n = late = worst_lag = 0
    board_steps = 0
    server_time = 0.0
    frames = 60 * SECONDS
    total_frames = frames + SETTLE

    def log_progress(completed_frames, phase):
        active_players = sum(p.state is not None for p in srv.boards)
        active_boards = sum(srv.boards[fb.b.pid].state is not None for fb in boards)
        welcomed_boards = sum(fb.welcome is not None for fb in boards)
        active_crowd = active_players - active_boards
        elapsed_sim = completed_frames / 60.0
        print('    [crowd] N=%d latency=%s phase=%s sim=%.0f/%.0fs frame=%d/%d '
              'players=%d/%d (crowd=%d, boards=%d/%d active, %d/%d welcomed) wall=%.1fs'
              % (n, profile, phase, elapsed_sim, total_frames / 60.0,
                 completed_frames, total_frames, active_players, n, active_crowd,
                 active_boards, BOARDS, welcomed_boards, BOARDS,
                 time.monotonic() - wall_started), flush=True)

    log_progress(0, 'ready')
    for f in range(total_frames):
        moving = f < frames
        if moving:
            for i, b in enumerate(crowd):
                if (f + 3 * i) % STEP == 0:
                    b.way, st = walker.next(b.state, b.way, held=lambda x, b=b: srv.holder(b, x) is not None)
                    tried += 1
                    if st is not None:
                        old_map = b.state.map()
                        t = time.process_time()      # the server's work, not the walker's choice
                        ok = srv.move(b, st)
                        server_time += time.process_time() - t
                        if ok:
                            walked += 1
                            crowd_crossed += st.map() != old_map
        for i, fb in enumerate(boards):
            fb.f += 1
            if moving and (f + 5 * i) % STEP == 0:
                fb.way, st = walker.next(fb.st, fb.way, {(s.x, s.y) for s in fb.table.values()})
                if st is not None:
                    fb.send(N.STATE, state=st)
                    fb.st = st
                    board_steps += 1
            fb.pump()
        t = time.process_time()
        srv.poll()
        server_time += time.process_time() - t
        for fb in boards:
            fb.drain()
        completed_frames = f + 1
        if completed_frames % PROGRESS_INTERVAL == 0 or completed_frames == total_frames:
            phase = 'walking' if completed_frames <= frames else 'settling'
            log_progress(completed_frames, phase)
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
            lags, cands = staleness(world, srv, fb)
            max_view = max(max_view, cands)
            worst_table = max(worst_table, len(fb.table))
            if moving:
                lag_n += len(lags)
                late += sum(1 for x in lags if x > 1)
                worst_lag = max([worst_lag] + lags)
            mine = srv.boards[fb.b.pid].state.map()
            across += sum(1 for p in everyone if p.state.map() != mine and p.pid != fb.b.pid
                          and any(s.x == x and s.y == y for s in fb.table.values()
                                  for x, y in [world.frame(world.map(p.state.map()), p.state.x, p.state.y,
                                                           world.map(mine)) or (None, None)]))
            if profile == 'none' or not moving:
                if f >= frames and not fb.idle():
                    continue                 # still delivering what was held back
                want, _ = expected_view(world, srv.boards, srv.boards[fb.b.pid])
                got = sorted(fb.table.values(), key=lambda s: s.key())
                want = sorted(want, key=lambda s: s.key())
                if got != want and (profile == 'none' or f >= frames + SETTLE - SAMPLE):
                    mismatches += 1
                    first_mismatch = first_mismatch or (f, fb.b.pid, len(got), len(want))

    moves = srv.moves
    refused = sum(len(fb.placed) for fb in boards)
    check('no player ever on a tile the game calls a wall, nor two on one tile at one level',
          on_wall == 0 and crowding == 0, 'on walls %d, shared tiles %d' % (on_wall, crowding))
    check('the crowd\'s moves: none refused by the map (all chosen as the game allows)',
          not any(k in srv.crowd_refused for k in MS.REFUSED), srv.crowd_refused)
    check('every board\'s table is the nearest %d in its screens, %s (up to %d players in a view)'
          % (MS.VIEW_SLOTS, 'at every sample' if profile == 'none' else 'once everyone stood still', max_view),
          mismatches == 0, 'first (frame, board, got, want) %r' % (first_mismatch,))
    check('a board\'s table never over %d (worst %d) and every slot message valid'
          % (MS.VIEW_SLOTS, worst_table), worst_table <= MS.VIEW_SLOTS and not any(fb.errors for fb in boards),
          [fb.errors[:3] for fb in boards])
    check('every board ends where the server has it',
          all(srv.boards[fb.b.pid].state == fb.st and fb.idle() for fb in boards),
          [(srv.boards[fb.b.pid].state, fb.st) for fb in boards if srv.boards[fb.b.pid].state != fb.st])
    check('the view was full: more players in sight than slots', max_view > MS.VIEW_SLOTS)
    check('the boards\' moves the server judged: %s; none a jump (a board put back twice)'
          % dict(sorted(moves.items())),
          not any(k in moves for k in MS.REFUSED[1:]) and moves.get(MS.STEP, 0) > 0 and MS.JUMP not in moves)
    crossed = moves.get(MS.CROSS, 0) + crowd_crossed
    check('players crossed map borders (boards %d, the crowd %d) and boards saw players across one (%d sightings)'
          % (moves.get(MS.CROSS, 0), crowd_crossed, across), moves.get(MS.CROSS, 0) > 0 and across > 0)

    # The region map: where everyone is, a screen at a time.
    fb = boards[1]
    fb.latency = LATENCY['none']
    fb.seen, fb.total, fb.next, fb.pages = None, None, 0, 0
    fb.counting = False
    big_page = 0
    while fb.next != N.SEEN_DONE and fb.pages < 1000:
        start, before, pages = fb.next, fb.msgs, fb.pages
        fb.next = None
        fb.counting = True
        fb.send(N.WHERE, start=start)
        fb.f += 1
        fb.pump()
        srv.poll()
        fb.drain()
        fb.counting = False
        big_page = max(big_page, fb.msgs - before)
        if fb.pages == pages:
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

    secs = (frames + SETTLE) / 60.0
    row = {'n': n, 'profile': profile,
           'msgs_s': max(b.msgs for b in boards) / secs, 'bytes_s': max(b.bytes for b in boards) / secs,
           'burst': max(b.burst for b in boards), 'server_s': server_time / secs,
           'late_pct': 100.0 * late / lag_n if lag_n else 0.0, 'worst_lag': worst_lag,
           'refused_pct': 100.0 * refused / max(board_steps, 1), 'view': max_view,
           'walked_pct': 100.0 * walked / max(tried, 1), 'crossed': crossed}
    print('    a board hears at most %(msgs_s).1f messages a second (%(bytes_s).0f bytes), %(burst)d MN_PLAYER '
          'in one frame; '
          'its table late %(late_pct).1f%% (worst %(worst_lag)d tiles); its steps refused %(refused_pct).1f%%; '
          'the server takes %(server_s).3f s a simulated second; %(walked_pct).0f%% of the crowd\'s steps taken'
          % row)
    for fb in boards:
        fb.sock.close()
    return row


def table(rows):
    head = '| N | latency | msgs/s | bytes/s | most MN_PLAYER in a frame | late | worst lag | board steps refused | ' \
           'server s/s | most in a view | crowd steps taken |'
    out = [head, '|' + '---|' * 11]
    for r in rows:
        out.append('| %(n)d | %(profile)s | %(msgs_s).1f | %(bytes_s).0f | %(burst)d | %(late_pct).1f%% | '
                   '%(worst_lag)d | %(refused_pct).1f%% | %(server_s).3f | %(view)d | %(walked_pct).0f%% |' % r)
    return '\n'.join(out)


def limits(rows):
    """Per profile, the first N where something gave: the server behind
    real time, a table late more than 5% of the time, more than a stall's
    worth of MN_PLAYER handed to a board in one frame (over the relay's
    32-command queue)."""
    out = []
    for prof in LATENCY:
        mine = [r for r in rows if r['profile'] == prof]
        if not mine:
            continue
        what = []
        for label, bad in (('the server behind real time', lambda r: r['server_s'] > 1.0),
                           ('a board\'s table late over 5%', lambda r: r['late_pct'] > 5.0),
                           ('over 32 MN_PLAYER to a board in one frame', lambda r: r['burst'] > 32)):
            hit = next((r['n'] for r in mine if bad(r)), None)
            what.append('%s: %s' % (label, 'N=%d' % hit if hit else 'not up to N=%d' % mine[-1]['n']))
        out.append('- %s: %s' % (prof, '; '.join(what)))
    return '\n'.join(out)


def main(argv):
    args = list(argv)
    profiles, summary = ['none'], None
    if '--latency' in args:
        i = args.index('--latency')
        profiles = args[i + 1].split(',')
        del args[i:i + 2]
    if '--summary' in args:
        i = args.index('--summary')
        summary = args[i + 1]
        del args[i:i + 2]
    src = args.pop(0)
    if src == '--synthetic':
        setup = Setup(SW.SynthWorld(), SYNTH_ROUTE, SYNTH_CROWDED, ('M0_0', 4), door=False)
        print('the shared overworld\'s server with a crowd on a made-up grid of %d maps' % len(setup.world._maps))
    else:
        setup = Setup(W.World(src), ROUTE, CROWDED, ('LittlerootTown', 2), door=True)
        print('the shared overworld\'s server with a crowd on Emerald\'s maps, %s' % ' -> '.join(ROUTE))
    sizes = tuple(int(a) for a in args) or SIZES
    rows = []
    for prof in profiles:
        for n in sizes:
            rows.append(run(setup, n, prof, random.Random(11 + n)))
    text = table(rows) + '\n\nWhere it gave first:\n' + limits(rows)
    print('\n' + text)
    if summary:
        with open(summary, 'a') as f:
            f.write('## The crowd test (qemu/test_mmo_crowd.py)\n\n%s\n\n%s\n' % (
                text, 'all checks passed' if not fails else '**%d checks FAILED**' % fails))
    print('test_mmo_crowd: %s' % ('all ok' if not fails else '%d FAILED' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
