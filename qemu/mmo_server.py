"""mmo_server.py -- a shared overworld server for the tests (doc/MMO.md,
"Netcode"): boards connect, each is given a player id, and each hears where
the other players on its map are.

Interest is the map: a board hears MN_PLAYER for every player on its own
player's map when they move, all of them when it arrives on a map, and
MN_GONE when one leaves it or stops playing. (Chunks, a screen across, are
the plan for maps with many players; one map is enough to test the path.)

Collisions: the server owns positions. A step onto a tile another player
holds on the same map, at an elevation the game would call a collision
(equal, or neither 0 nor 15: AreElevationsCompatible), is refused: it is not
passed on, and the board is sent MN_PLACE with the tile it had. Until that
board says its player is back there, every step it reports is refused the
same way, so a refused player cannot walk on past the one it bumped into. A
change of map (a warp) is not checked: the server has no map data.

The server is the one in the tests, not a deployment: one thread, polling.
It talks to each board over a byte stream: a QEMU UART's TCP socket here
(port/esp32s3/mmo_uart_esp32s3.c's tunnel).
"""
import select
import socket
import time

import mmo_net as N


class Board:
    """A board, or (sock None) a simulated player: the scale test's crowd,
    moved by the test with Server.move()."""

    def __init__(self, sock, pid):
        self.sock, self.pid = sock, pid
        self.reader = N.Reader()
        self.state = None
        self.hello = False
        self.welcomed = False
        self.placing = False                 # refused: waiting for it to be put back
        self.refused = 0
        self.send_failed = 0                 # messages not (wholly) sent: should stay 0
        self.told = 0                        # messages sent to it: the board's net_in should reach it

    def send(self, data):
        if self.sock is None:
            return
        try:
            self.sock.sendall(data)
        except OSError:
            self.send_failed += 1


class Server:
    def __init__(self, maxp=16, log=None, collide=True):
        self.boards = []
        self.collide = collide
        self.maxp = maxp
        self.log = log or (lambda *a: None)
        self.received = {N.HELLO: 0, N.STATE: 0}
        self.sent = {N.WELCOME: 0, N.PLAYER: 0, N.GONE: 0, N.PLACE: 0}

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

    def holder(self, b, st):
        """Who else holds st's tile, as the game's collision sees it."""
        for o in self.boards:
            if (o is not b and o.state is not None and o.state.map() == st.map()
                    and (o.state.x, o.state.y) == (st.x, st.y)
                    and (o.state.elevation in (0, 15) or st.elevation in (0, 15)
                         or o.state.elevation == st.elevation)):
                return o
        return None

    def _refuse(self, b, st):
        before = b.state
        same_map = before is not None and before.map() == st.map()
        tile = same_map and (st.x, st.y) == (before.x, before.y)
        if not self.collide or not same_map:
            b.placing = False
            return False
        if tile:
            b.placing = False                # where the server has it: accepted
            return False
        if b.placing or self.holder(b, st):
            b.placing = True
            b.refused += 1
            self._tell(b, N.PLACE, state=before)
            self.log('board %d: step to %d,%d refused' % (b.pid, st.x, st.y))
            return True
        return False

    def _on_state(self, b, st):
        if self._refuse(b, st):
            return
        before = b.state
        b.state = st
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

    # ---- simulated players ----------------------------------------------

    def add_player(self, state):
        """A simulated player, where state says: heard by the boards on its
        map as any player is."""
        b = Board(None, len(self.boards))
        b.hello = b.welcomed = True
        self.boards.append(b)
        self._on_state(b, state)
        return b

    def move(self, b, state):
        """A simulated player's step, through the same checks as a board's.
        False if refused (it stays where it was)."""
        refused = self._refuse(b, state)
        b.placing = False                    # it is where the server has it
        if refused:
            return False
        self._on_state(b, state)
        return True

    def drop(self, b):
        """A simulated player stops playing: MN_GONE to the boards on its map."""
        if b.state is not None:
            for o in self.boards:
                if o is not b and o.sock is not None and o.state is not None and o.state.map() == b.state.map():
                    self._tell(o, N.GONE, pid=b.pid)
        b.state = None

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
                    self._tell(b, N.WELCOME, pid=b.pid, maxp=self.maxp)
                    b.welcomed = True
                    self.log('board %d: hello, welcomed as player %d' % (b.pid, b.pid))
                elif mtype == N.STATE:
                    self._on_state(b, f['state'])

    def bad_frames(self):
        return sum(b.reader.bad for b in self.boards)
