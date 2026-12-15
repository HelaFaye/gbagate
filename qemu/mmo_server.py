"""mmo_server.py -- a shared overworld server for the tests (doc/MMO.md,
"Netcode"): boards connect, each is given a player id, and each hears where
the other players near it are.

Two ways to tell a board about the others:
  - by map (the default): MN_PLAYER for every player on its own player's map
    when they move, all of them when it arrives on a map, and MN_GONE when one
    leaves it or stops playing. The pid on the wire is the player's own, so at
    most MMO_MAX_PLAYERS (16) players in all.
  - by view (view=True; doc/MMO.md, "Interest"): a board hears only the 15
    players nearest it within the screens around it -- its own screen (15 x
    10 tiles, counted from the map's corner) and the eight around it, across
    a map border too, placed in its map's frame. Each is put in one of the
    board's 15 slots, and the slot goes on the wire as the pid: the board and
    the agent keep their 16-player tables (the board itself is slot 15), and
    the server may hold any number of players. A player is told to a board
    when it enters its view, its moves while in it, and MN_GONE for its slot
    when it leaves the view or a nearer one takes the slot.
MN_WHERE asks where everyone is, a screen at a time (for the region map):
the answer is MN_SEEN per screen with players on it, then MN_SEEN_END, a
page (SEEN_PAGE screens) per MN_WHERE.

Collisions: the server owns positions.
  - Players: a step onto a tile another player holds on the same map, at an
    elevation the game would call a collision (equal, or neither 0 nor 15:
    AreElevationsCompatible), is refused.
  - The map (world=, an emerald_world.World, the game's own collision read
    from the player's ROM): a one-tile step into what the game calls a wall,
    off the map, or through a one-way edge is refused. A step to a door or
    other warp tile, an elevation change (getting on or off the water: the
    surf moves the player across it), a ledge jump and a move of more than a
    step (a warp, fly) are let through and counted: the server cannot see the
    game's state that allows them.
A refused step is not passed on, and the board is sent MN_PLACE with the
tile it had, once. Until that board says its player is back there, every
move it reports is refused, to another map too (silently: those were sent before it heard
MN_PLACE), so a refused player cannot walk on past the one it bumped into.

The simulated players (add_player, move: the tests' crowds) are held to the
strict rule: with a world, each move must be one step the game would take
(or a step across a map's edge into the next), else it is refused.

The server is the one in the tests, not a deployment: one thread, polling.
It talks to each board over a byte stream: a QEMU UART's TCP socket here
(port/esp32s3/mmo_uart_esp32s3.c's tunnel).
"""
import select
import socket
import time

import mmo_net as N

VIEW_SLOTS = 15                  # others a board is told about: the game's object events
VIEW_SELF = 15                   # the board's own pid when the server tells it by view
SCREEN = (15, 10)                # tiles a screen across and down (doc/MMO.md, "Netcode")
MAP_OFFSET = 7                   # game coordinates are map tiles plus this

# What a move is, as the server judges it (judge()).
STEP, CROSS, LEDGE, ELEVATION, WARP, JUMP, TURN = 'step', 'cross', 'ledge', 'elevation', 'warp', 'jump', 'turn'
PUT_BACK = 'put back'            # refused while the board is being put back (not judged)
REFUSED = ('wall', 'outside', 'direction')     # emerald_world's reasons the server refuses


class Board:
    """A board, or (sock None) a simulated player: a test's crowd, moved by
    the test with Server.move()."""

    def __init__(self, sock, pid):
        self.sock, self.pid = sock, pid
        self.reader = N.Reader()
        self.state = None
        self.cell = None                     # where the server's index has it
        self.hello = False
        self.welcomed = False
        self.placing = False                 # refused: waiting for it to be put back
        self.refused = 0
        self.send_failed = 0                 # messages not (wholly) sent: should stay 0
        self.told = 0                        # messages sent to it: the board's net_in should reach it
        self.epoch = None                    # put-backs counted, once the board sends a count
        self.slots = [None] * VIEW_SLOTS     # by view: the player in each slot
        self.held = {}                       # by view: player pid -> [slot, state as last told]

    def send(self, data):
        if self.sock is None:
            return
        try:
            self.sock.sendall(data)
        except OSError:
            self.send_failed += 1


def cell_of(st):
    return (st.group, st.num, (st.x - MAP_OFFSET) // SCREEN[0], (st.y - MAP_OFFSET) // SCREEN[1])


class Server:
    def __init__(self, maxp=16, log=None, collide=True, world=None, view=False):
        self.boards = []
        self.collide = collide
        self.world = world
        self.view = view
        self.maxp = maxp
        self.log = log or (lambda *a: None)
        self.received = {N.HELLO: 0, N.STATE: 0, N.WHERE: 0}
        self.sent = {N.WELCOME: 0, N.PLAYER: 0, N.GONE: 0, N.PLACE: 0, N.SEEN: 0, N.SEEN_END: 0}
        self.cells = {}                      # (group, num, screen x, screen y) -> boards there
        self.moves = {}                      # judge()'s verdicts on the boards' moves, counted
        self.crowd_refused = {}              # the crowd's moves the rules refused, by why

    def connect(self, host, port, timeout=30):
        """A board, by its tunnel's TCP port; it is given the next player id."""
        end = time.time() + timeout
        while True:
            try:
                s = socket.create_connection((host, port), timeout=2)
                break
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(0.2)
        s.setblocking(False)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        b = Board(s, len(self.boards))
        self.boards.append(b)
        return b

    def _tell(self, b, mtype, **kw):
        self.sent[mtype] += 1
        if b.sock is not None:
            b.told += 1
        b.send(N.encode(mtype, **kw))

    # ---- what a move is ---------------------------------------------------

    def judge(self, before, st):
        """A move from before to st: TURN (same tile), STEP (one tile the
        game allows), CROSS (one step off the map's edge onto the next map),
        LEDGE (a ledge jumped), ELEVATION (one tile the game allows only to
        a player getting on or off the water), WARP (onto a warp tile), JUMP
        (anything else: a warp's arrival, fly; not checked), or one of
        REFUSED (a step the game never takes)."""
        if (before.map(), before.x, before.y) == (st.map(), st.x, st.y):
            return TURN
        if self.world is None:
            near = before.map() == st.map() and abs(st.x - before.x) + abs(st.y - before.y) == 1
            return STEP if near else JUMP
        w = self.world
        m = w.map(before.map())
        if m is None:
            return JUMP
        for d, (dx, dy) in ((1, (0, 1)), (2, (0, -1)), (3, (-1, 0)), (4, (1, 0))):
            at = w.locate(m, before.x + dx, before.y + dy)
            why, _ = w.check_step(m, before.x, before.y, before.elevation, d)
            if at is not None and (at[0].key(), at[1], at[2]) == (st.map(), st.x, st.y):
                if (at[1], at[2]) in at[0].warps:
                    return WARP
                if why == 'ok':
                    return STEP if at[0] is m else CROSS
                if why == 'elevation':
                    return ELEVATION
                if why == 'ledge':
                    return JUMP
                return why
            if why == 'ledge':
                two = w.locate(m, before.x + 2 * dx, before.y + 2 * dy)
                if two is not None and (two[0].key(), two[1], two[2]) == (st.map(), st.x, st.y):
                    return LEDGE
        return JUMP

    def _count(self, b, kind):
        if b.sock is not None:
            self.moves[kind] = self.moves.get(kind, 0) + 1

    def holder(self, b, st):
        """Who else holds st's tile, as the game's collision sees it."""
        for o in self.cells.get(cell_of(st), ()):
            if (o is not b and o.state is not None
                    and (o.state.x, o.state.y) == (st.x, st.y)
                    and (o.state.elevation in (0, 15) or st.elevation in (0, 15)
                         or o.state.elevation == st.elevation)):
                return o
        return None

    def _refuse(self, b, st, epoch=None):
        before = b.state
        if before is None:
            b.placing = False
            return False
        if epoch is not None and b.epoch is None:
            b.epoch = epoch                  # the board counts put-backs: from now on, by its count
        if b.placing and b.epoch is not None and epoch != b.epoch:
            b.refused += 1                   # sent before it heard the last MN_PLACE
            self._count(b, PUT_BACK)
            return True
        if b.placing and b.epoch is not None:
            b.placing = False                # it applied the last MN_PLACE: judged as any move
        kind = self.judge(before, st)
        if kind == TURN:
            b.placing = False                # where the server has it: accepted
            self._count(b, kind)
            return False
        if b.placing and self.collide:
            # Being put back: everything but its return to the tile is
            # refused, a move to another map too (a step sent before it
            # heard MN_PLACE that crossed a border, not a warp). MN_PLACE
            # went once: a copy for each step still on its way here would
            # arrive late and put the player back again after it had walked
            # on (both found with latency, test_mmo_crowd.py).
            b.refused += 1
            self._count(b, PUT_BACK)
            return True
        self._count(b, kind)
        same_map = before.map() == st.map()
        if not self.collide or (not same_map and kind != CROSS):
            b.placing = False
            return False
        if kind in REFUSED or self.holder(b, st):
            b.placing = True
            b.refused += 1
            if b.epoch is not None:
                b.epoch = (b.epoch + 1) & 0xFF
            self._tell(b, N.PLACE, state=before, epoch=b.epoch)
            self.log('board %d: move to %d.%d %d,%d refused (%s)'
                     % (b.pid, st.group, st.num, st.x, st.y, kind if kind in REFUSED else 'player'))
            return True
        return False

    # ---- who hears what ---------------------------------------------------

    def _index(self, b, st):
        c = cell_of(st) if st is not None else None
        if c == b.cell:
            return
        if b.cell is not None:
            here = self.cells[b.cell]
            here.discard(b)
            if not here:
                del self.cells[b.cell]
        if c is not None:
            self.cells.setdefault(c, set()).add(b)
        b.cell = c

    def _on_state(self, b, st, epoch=None):
        if self._refuse(b, st, epoch):
            return
        before = b.state
        b.state = st
        self._index(b, st)
        if self.view:
            self._views_after(b, before)
            return
        for o in self.boards:
            if o is b or o.state is None:
                continue
            here_now = o.state.map() == st.map()
            here_before = before is not None and o.state.map() == before.map()
            if here_now:
                self._tell(o, N.PLAYER, pid=b.pid, state=st)
            elif here_before:
                self._tell(o, N.GONE, pid=b.pid)
        if before is None or before.map() != st.map():
            # On a new map: everyone already there.
            for o in self.boards:
                if o is not b and o.state is not None and o.state.map() == st.map():
                    self._tell(b, N.PLAYER, pid=o.pid, state=o.state)

    def area(self, o):
        """Board o's view: the screens around its player's, as (map, cell
        range) per map it reaches (its own and the maps connected to it),
        and the tile window in o's frame."""
        st = o.state
        cx, cy = (st.x - MAP_OFFSET) // SCREEN[0], (st.y - MAP_OFFSET) // SCREEN[1]
        x0, x1 = (cx - 1) * SCREEN[0] + MAP_OFFSET, (cx + 2) * SCREEN[0] + MAP_OFFSET
        y0, y1 = (cy - 1) * SCREEN[1] + MAP_OFFSET, (cy + 2) * SCREEN[1] + MAP_OFFSET
        maps = [(st.map(), (cx - 1, cx + 1, cy - 1, cy + 1))]
        if self.world is not None:
            home = self.world.map(st.map())
            if home is not None:
                for _d, _off, key in home.connections:
                    other = self.world.map(key)
                    a = self.world.frame(home, x0, y0, other)
                    z = self.world.frame(home, x1 - 1, y1 - 1, other)
                    if a is None or z is None:
                        continue
                    maps.append((key, ((a[0] - MAP_OFFSET) // SCREEN[0], (z[0] - MAP_OFFSET) // SCREEN[0],
                                       (a[1] - MAP_OFFSET) // SCREEN[1], (z[1] - MAP_OFFSET) // SCREEN[1])))
        return maps, (x0, x1, y0, y1)

    def placed(self, p, o):
        """Player p's state in board o's frame, or None when p's map is not
        o's nor connected to it."""
        st, home = p.state, o.state.map()
        if st.map() == home:
            return st
        if self.world is None:
            return None
        src, dst = self.world.map(st.map()), self.world.map(home)
        at = self.world.frame(src, st.x, st.y, dst) if src is not None and dst is not None else None
        if at is None:
            return None
        return N.State(home[0], home[1], at[0], at[1], st.facing, st.elevation, st.gender)

    def nearby(self, o):
        """The players in board o's view, nearest first: [(distance, pid,
        player, state in o's frame)]."""
        maps, (x0, x1, y0, y1) = self.area(o)
        out = []
        for (g, n), (ca, cb, ra, rb) in maps:
            for cx in range(ca, cb + 1):
                for cy in range(ra, rb + 1):
                    for p in self.cells.get((g, n, cx, cy), ()):
                        if p is o or p.state is None:
                            continue
                        f = self.placed(p, o)
                        if f is None or not (x0 <= f.x < x1 and y0 <= f.y < y1):
                            continue
                        out.append((max(abs(f.x - o.state.x), abs(f.y - o.state.y)), p.pid, p, f))
        out.sort(key=lambda t: (t[0], t[1]))
        return out

    def in_view(self, o, p):
        """Whether player p could be in board o's view (its screens)."""
        if p.state is None or o.state is None:
            return False
        f = self.placed(p, o)
        if f is None:
            return False
        _maps, (x0, x1, y0, y1) = self.area(o)
        return x0 <= f.x < x1 and y0 <= f.y < y1

    def update_view(self, o, fresh=False):
        """Tell board o what changed in its view: GONE for the slots of the
        players that left it, PLAYER for the ones that moved in it or came."""
        if fresh:                            # its map changed: the game dropped every figure
            for pid, (slot, _st) in list(o.held.items()):
                self._tell(o, N.GONE, pid=slot)
            o.held, o.slots = {}, [None] * VIEW_SLOTS
        want = self.nearby(o)[:VIEW_SLOTS] if o.state is not None else []
        keep = {pid for _d, pid, _p, _f in want}
        for pid in [pid for pid in o.held if pid not in keep]:
            slot, _st = o.held.pop(pid)
            o.slots[slot] = None
            self._tell(o, N.GONE, pid=slot)
        for _d, pid, _p, f in want:
            h = o.held.get(pid)
            if h is None:
                slot = o.slots.index(None)
                o.slots[slot] = pid
                o.held[pid] = h = [slot, None]
            if h[1] != f:
                h[1] = f
                self._tell(o, N.PLAYER, pid=h[0], state=f)

    def _views_after(self, b, before):
        """After player b moved (or arrived, or left: state None): the views
        it is in, was in, or now enters; and its own, if it is a board."""
        for o in self.boards:
            if o is b or o.sock is None or o.state is None:
                continue
            if b.pid in o.held or self.in_view(o, b):
                self.update_view(o)
        if b.sock is not None and b.state is not None:
            self.update_view(b, fresh=before is None or before.map() != b.state.map())

    def roster(self, asker=None):
        """Where everyone is, a screen at a time: {(group, num, sx, sy): count}."""
        out = {}
        for c, there in self.cells.items():
            n = sum(1 for p in there if p is not asker)
            if n:
                out[c] = n
        return out

    def _answer_where(self, b, start):
        """One page of the roster from screen index start: a page, not the
        whole roster, so the answer never floods the board's link (at 2000
        players spread over Hoenn it is over 400 screens)."""
        items = sorted(self.roster(b).items())
        page = items[start:start + N.SEEN_PAGE]
        for (g, n, sx, sy), count in page:
            self._tell(b, N.SEEN, seen=(g, n, sx, sy, min(count, 0xFFFF)))
        more = start + len(page) < len(items)
        self._tell(b, N.SEEN_END, total=min(sum(c for _k, c in items), 0xFFFF),
                   next_=start + len(page) if more else N.SEEN_DONE)

    # ---- simulated players ----------------------------------------------

    def add_player(self, state):
        """A simulated player, where state says: heard by the boards near it
        as any player is."""
        b = Board(None, len(self.boards))
        b.hello = b.welcomed = True
        self.boards.append(b)
        self._on_state(b, state)
        return b

    def move(self, b, state):
        """A simulated player's move, through the same checks as a board's,
        and with a world held to one step the game would take (or a step
        onto the next map). False if refused (it stays where it was)."""
        if self.world is not None and b.state is not None:
            kind = self.judge(b.state, state)
            if kind not in (STEP, CROSS, TURN):
                self.crowd_refused[kind] = self.crowd_refused.get(kind, 0) + 1
                return False
        refused = self._refuse(b, state)
        b.placing = False                    # it is where the server has it
        if refused:
            return False
        self._on_state(b, state)
        return True

    def drop(self, b):
        """A simulated player stops playing: MN_GONE to the boards that hear it."""
        if b.state is not None:
            if self.view:
                before = b.state
                b.state = None
                self._index(b, None)
                self._views_after(b, before)
                return
            for o in self.boards:
                if o is not b and o.sock is not None and o.state is not None and o.state.map() == b.state.map():
                    self._tell(o, N.GONE, pid=b.pid)
        b.state = None
        self._index(b, None)

    def poll(self, timeout=0.0):
        socks = [b.sock for b in self.boards if b.sock is not None]
        if not socks:
            return
        ready, _, _ = select.select(socks, [], [], timeout)
        for b in self.boards:
            if b.sock not in ready:
                continue
            try:
                data = b.sock.recv(4096)
            except BlockingIOError:
                continue
            if not data:
                continue
            for mtype, f in b.reader.feed(data):
                self.received[mtype] = self.received.get(mtype, 0) + 1
                if mtype == N.HELLO:
                    b.hello = True
                    pid = VIEW_SELF if self.view else b.pid
                    self._tell(b, N.WELCOME, pid=pid, maxp=self.maxp)
                    b.welcomed = True
                    self.log('board %d: hello, welcomed as player %d' % (b.pid, pid))
                elif mtype == N.STATE:
                    self._on_state(b, f['state'], f.get('epoch'))
                elif mtype == N.WHERE:
                    self._answer_where(b, f['start'])

    def bad_frames(self):
        return sum(b.reader.bad for b in self.boards)
