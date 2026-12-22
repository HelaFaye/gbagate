"""overworld_sync.py -- four Pokemon Emeralds in one overworld: each player
walks with emulated controls, and every other player's screen shows them
walking, in the right place, facing the right way (doc/MMO.md, step 3).

    python3 -I test/mgba/overworld_sync.py <emerald.gba> <out-dir>

Four new games (link4.py's), each warped into Littleroot Town on its own
tile with the game's own warp. The town is quieted as the warp lands, in
the RAM copy of its header (as union_room.py does): no map scripts, no
townspeople, no step-on triggers (the intro's move the player); the doors
stay. Then on each game:

  - an agent stand-in: a game Task (CreateTask), which the game's own
    RunTasks calls every frame, that runs a mailbox of commands in free EWRAM
    with the game's own functions: SpawnSpecialObjectEventParameterized
    for a remote player (Brendan or May, by the player's own gender),
    ObjectEventSetHeldMovement to walk or turn it, RemoveObjectEvent...;
  - a server stand-in (this script): every frame it reads each player's map,
    tile, facing and elevation, and when a player steps or turns it queues
    that step for the player's figure on every other game on the same map.
    Steps play back in order, each when the last has finished: doc/MMO.md's
    "a short delay, not prediction".

Each player walks a scripted route (steps in every direction, turns in
place, walking into walls). Checked, on every game, for every other player:
  - while they walk, the figure is never more than one step behind;
  - once they stop, the figure stands on the player's tile and faces their
    way;
  - it is drawn: its sprite exists, is not hidden, and is on screen where
    the two players' positions say (each game's camera centres its player);
  - the screens are saved, one per player, for a person to look at.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import emerald as E      # noqa: E402
import link4 as L4       # noqa: E402

N = 4
LITTLEROOT = (0, 9)                       # pokeemerald data/maps/map_groups.json
SPOTS = ((10, 13), (12, 13), (10, 15), (12, 15))   # each player's tile in the town
LOCALID = 0x40                            # remote player i is local id LOCALID + i
# The 4 KB of EWRAM past pokeemerald's data (0x0203F000-0x0203FFFF); past
# its end is a mirror of 0x02000000, the game's heap:
#   +0x000 call_once's scratch   +0x800 an empty map script table
#   +0x840 the quieted events    +0x900 the agent stand-in
#   +0xD00 its mailbox           +0xE00 the task-creating stub
AGENT = E.FREE_EWRAM + 0x900
AGENT_MAX = 0x400
MAILBOX = E.FREE_EWRAM + 0xD00            # u16 count, then 8 commands of 6 u16
MB_MAX = 8
OBJ = 0x24                                # sizeof(struct ObjectEvent)

GFX_BRENDAN, GFX_MAY = 0, 89              # OBJ_EVENT_GFX_*_NORMAL
WALK = {'down': 0x08, 'up': 0x09, 'left': 0x0A, 'right': 0x0B}   # MOVEMENT_ACTION_WALK_NORMAL_*
FACE = {1: 0x00, 2: 0x01, 3: 0x02, 4: 0x03}                      # DIR_* -> MOVEMENT_ACTION_FACE_*
DIRS = {1: 'down', 2: 'up', 3: 'left', 4: 'right'}               # DIR_SOUTH.. DIR_EAST
C_SPAWN, C_MOVE, C_REMOVE, C_SAY = 1, 2, 3, 4
SAY_SCRIPT = E.FREE_EWRAM + 0x400       # a script and its text, for C_SAY

WARP = '''
typedef void (*fn)(void);
typedef void (*warp_fn)(int, int, int, int, int);
void entry(void) {
    ((warp_fn)(SYM_SetWarpDestination | 1))(MAP_GROUP, MAP_NUM, -1, X, Y);
    ((fn)(SYM_DoWarp | 1))();
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
'''

# Not as gMain.callback2: the overworld's input (CB1_Overworld) only runs
# while callback2 is CB2_Overworld itself, so a hook there freezes the
# player. A Task is called every frame by the game's RunTasks.
CREATE = '''
typedef void (*fn)(void);
typedef unsigned char (*create_fn)(void *, unsigned char);
void entry(void) {
    ((create_fn)(SYM_CreateTask | 1))((void *)(AGENT_ENTRY), 80);
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
'''

# The agent stand-in. Commands run in order; a step for a figure still
# walking stays, with everything after it, for the next frame.
AGENT_SRC = '''
typedef unsigned char u8;
typedef short s16;
typedef void (*fn)(void);
typedef u8 (*spawn_fn)(u8, u8, u8, s16, s16, u8);
typedef u8 (*id_fn)(u8, u8, u8);
typedef u8 (*u8obj_fn)(void *);
typedef u8 (*set_fn)(void *, u8);
typedef void (*rm_fn)(void *);
typedef void (*script_fn)(const u8 *);
#define MB ((volatile unsigned short *)MAILBOX)
void entry(u8 task) {
    (void)task;
    const u8 *sb = *(u8 **)SYM_gSaveBlock1Ptr;
    const u8 group = sb[4], num = sb[5];
    int n = MB[0], k = 0;
    for (; k < n; k++) {
        volatile unsigned short *c = MB + 1 + 6 * k;
        const u8 lid = (u8)c[1];
        const u8 id = ((id_fn)(SYM_GetObjectEventIdByLocalIdAndMap | 1))(lid, num, group);
        u8 *obj = (u8 *)SYM_gObjectEvents + 0x24 * id;
        if (c[0] == 1) {                       /* spawn: gfx, x, y, elevation */
            if (id == 16)
                ((spawn_fn)(SYM_SpawnSpecialObjectEventParameterized | 1))((u8)c[2], 0, lid, (s16)c[3], (s16)c[4], (u8)c[5]);
        } else if (c[0] == 2) {                /* a held movement, once the last one is done */
            if (id == 16) continue;
            const u8 st = ((u8obj_fn)(SYM_ObjectEventClearHeldMovementIfFinished | 1))(obj);
            if (st == 0) break;                /* still walking: this and the rest wait */
            ((set_fn)(SYM_ObjectEventSetHeldMovement | 1))(obj, (u8)c[2]);
        } else if (c[0] == 3) {                /* remove */
            if (id != 16) ((rm_fn)(SYM_RemoveObjectEvent | 1))(obj);
        } else if (c[0] == 4) {                /* run a script: once none is running */
            if (*(volatile u8 *)SYM_sGlobalScriptContextStatus != 2) break;
            ((script_fn)(SYM_ScriptContext_SetupScript | 1))((const u8 *)(c[2] | (unsigned)c[3] << 16));
        }
    }
    for (int i = k; i < n; i++)                /* what is left, to the front */
        for (int w = 0; w < 6; w++) MB[1 + 6 * (i - k) + w] = MB[1 + 6 * i + w];
    MB[0] = (unsigned short)(n - k);
}
'''

fails = 0


def check(what, ok):
    global fails
    print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
    fails += 0 if ok else 1


class Game:
    def __init__(self, m, i):
        self.m, self.i, self.c = m, i, m.core(i)
        self.queue = []                      # commands not yet in the mailbox
        self.shown = {}                      # remote player -> last (x, y, facing) given

    def player(self):
        """(map group, map num, x, y, facing, elevation, gender) of this game's player."""
        c, s = self.c, self.c.sym
        sb = c.r32(s['gSaveBlock1Ptr'])
        oid = c.r8(s['gPlayerAvatar'] + 5)
        ob = s['gObjectEvents'] + OBJ * oid
        x, y = struct.unpack('<hh', c.read(ob + 0x10, 4))
        return (c.r8(sb + 4), c.r8(sb + 5), x, y, c.r8(ob + 0x18) & 0x0F, c.r8(ob + 0x0B) & 0x0F,
                c.r8(s['gPlayerAvatar'] + 7))

    def figure(self, k):
        """Remote player k's figure here: (x, y, facing, sprite id, invisible, offscreen, walking), or None."""
        c, s = self.c, self.c.sym
        for oid in range(16):
            ob = s['gObjectEvents'] + OBJ * oid
            if c.r8(ob) & 1 and c.r8(ob + 8) == LOCALID + k:
                x, y = struct.unpack('<hh', c.read(ob + 0x10, 4))
                b0, b1 = c.r8(ob), c.r8(ob + 1)
                return (x, y, c.r8(ob + 0x18) & 0x0F, c.r8(ob + 4), bool(b1 & 0x20), bool(b1 & 0x40),
                        bool(b0 & 0x40) and not bool(b0 & 0x80))
        return None

    def send(self, *cmd):
        self.queue.append(list(cmd) + [0] * (6 - len(cmd)))

    def flush(self):
        """Into the mailbox, as much as fits after what is still there."""
        c = self.c
        n = c.r16(MAILBOX)
        while self.queue and n < MB_MAX:
            for w, v in enumerate(self.queue.pop(0)):
                c.w16(MAILBOX + 2 + 12 * n + 2 * w, v)
            n += 1
        c.w16(MAILBOX, n)

    def pending(self):
        return len(self.queue) + self.c.r16(MAILBOX)

    def hook(self):
        """The agent stand-in's task, whenever the overworld runs without it
        (a map load resets the tasks)."""
        c, t = self.c, self.c.sym['gTasks']
        if c.callback2() != c.sym['CB2_Overworld'] | 1:
            return
        for k in range(16):
            if c.r8(t + 40 * k + 4) and c.r32(t + 40 * k) == AGENT | 1:
                return
        c.call_once(CREATE, base=E.FREE_EWRAM + 0xE00, defines={'AGENT_ENTRY': hex(AGENT | 1)})


QUIET_EVENTS = E.FREE_EWRAM + 0x840     # a copy of the map's events: warps only


def quiet(g, mh):
    """The town as a test needs it, set in the RAM header the frame the game
    copies it: no map scripts, no townspeople and no step-on triggers (the
    intro's, which move the player), the doors kept."""
    c = g.c
    ev = c.r32(mh + 4)
    if ev != QUIET_EVENTS and ev >= 0x08000000:
        hdr = bytearray(c.read(ev, 20))
        hdr[0] = 0                             # objectEventCount
        hdr[2] = 0                             # coordEventCount
        c.write(QUIET_EVENTS, bytes(hdr))
        c.w32(mh + 4, QUIET_EVENTS)
    c.w32(mh + 8, E.FREE_EWRAM + 0x800)        # an empty map script table


def keep_quiet(games):
    """Every map as it loads (the town, the lab): its header is in RAM with
    ROM pointers until quieted, and the game copies it twice in a warp."""
    for g in games:
        mh = g.c.sym['gMapHeader']
        if g.c.r32(mh + 8) >= 0x08000000:
            quiet(g, mh)


def warp_all(m, games, spots=SPOTS):
    """Every player into Littleroot Town on its own tile, quieted."""
    for g, (x, y) in zip(games, spots):
        g.c.w32(E.FREE_EWRAM + 0x800, 0)
        g.c.call_once(WARP, defines={'MAP_GROUP': LITTLEROOT[0], 'MAP_NUM': LITTLEROOT[1], 'X': x, 'Y': y})
    for _ in range(400):
        m.run(1)
        keep_quiet(games)
    return [g.player()[:4] for g in games]


class Server:
    """Who is where, and what each game must be told."""

    def __init__(self, games):
        self.games = games
        self.last = [None] * len(games)
        self.steps = [0] * len(games)            # each player's steps and turns, as seen
        self.turns = [0] * len(games)
        self.maps = [g.player()[:2] for g in games]
        for g in games:                             # a new server: nothing shown yet
            g.shown = {}
            g.queue = []
            g.c.w16(MAILBOX, 0)

    def tick(self):
        for j, h in enumerate(self.games):          # a game that changed map lost its figures
            where = h.player()[:2]
            if where != self.maps[j]:
                self.maps[j] = where
                h.shown = {}
                h.queue = []
                h.c.w16(MAILBOX, 0)
        for k, g in enumerate(self.games):
            now = g.player()
            before = self.last[k]
            self.last[k] = now
            if before and before[:2] == now[:2] and abs(before[2] - now[2]) + abs(before[3] - now[3]) <= 1:
                if before[2:4] != now[2:4]:
                    self.steps[k] += 1
                elif before[4] != now[4]:
                    self.turns[k] += 1
            for j, h in enumerate(self.games):
                if j == k:
                    continue
                if h.player()[:2] != now[:2]:
                    if k in h.shown:                       # left this map
                        h.send(C_REMOVE, LOCALID + k)
                        del h.shown[k]
                    continue
                if k not in h.shown:                       # new here: spawn, then face
                    h.send(C_SPAWN, LOCALID + k, GFX_MAY if now[6] else GFX_BRENDAN, now[2], now[3], now[5])
                    h.send(C_MOVE, LOCALID + k, FACE[now[4]])
                    h.shown[k] = now[2:5]
                    continue
                sx, sy, sf = h.shown[k]
                dx, dy = now[2] - sx, now[3] - sy
                if (dx, dy) != (0, 0):
                    if abs(dx) + abs(dy) == 1:            # one step
                        h.send(C_MOVE, LOCALID + k, WALK['right' if dx > 0 else 'left' if dx < 0 else
                                                         'down' if dy > 0 else 'up'])
                    else:                                  # more (a stall, a warp): place it
                        h.send(C_REMOVE, LOCALID + k)
                        h.send(C_SPAWN, LOCALID + k, GFX_MAY if now[6] else GFX_BRENDAN, now[2], now[3], now[5])
                    h.shown[k] = (now[2], now[3], now[4])
                elif now[4] != sf and before and before[2:4] == now[2:4]:   # turned in place
                    h.send(C_MOVE, LOCALID + k, FACE[now[4]])
                    h.shown[k] = (sx, sy, now[4])
        for g in self.games:
            g.flush()


# Each player's route: (key, frames held). 16 frames a step when walking;
# a 2-frame tap turns in place; into a wall or another player is a bump.
ROUTES = [
    [(E.UP, 32), (0, 6), (E.LEFT, 48), (0, 6), (E.DOWN, 2), (0, 10), (E.RIGHT, 16), (0, 4), (E.DOWN, 32),
     (0, 4), (E.RIGHT, 32)],     # (ends in the open: behind the house the roof covers sprites)
    [(E.RIGHT, 32), (0, 8), (E.UP, 48), (0, 4), (E.LEFT, 2), (0, 12), (E.LEFT, 32), (0, 6), (E.DOWN, 16)],
    [(E.DOWN, 16), (0, 4), (E.RIGHT, 48), (0, 10), (E.UP, 2), (0, 8), (E.UP, 48), (E.LEFT, 16)],
    [(E.LEFT, 2), (0, 6), (E.LEFT, 16), (0, 6), (E.DOWN, 32), (0, 6), (E.RIGHT, 32), (0, 2), (E.UP, 2)],
]


def frame(m, games, srv, keys=None):
    m.run(1, keys or [0] * N)
    keep_quiet(games)
    for g in games:
        g.hook()
    srv.tick()


def keys_at(route, f):
    t = 0
    for key, n in route:
        if f < t + n:
            return key
        t += n
    return 0


def main(rom, out):
    os.makedirs(out, exist_ok=True)
    print('emerald overworld, four players: walking, seen by each other')
    states, _ = L4.make_states(rom, out)
    m = E.Multi(rom, N)
    for i, st in enumerate(states):
        m.core(i).load_state(st)
    games = [Game(m, i) for i in range(N)]
    m.run(10)
    where = warp_all(m, games)
    check('every player in Littleroot Town, on its own tile (%s)' % where,
          all(w[:2] == LITTLEROOT for w in where) and len({w[2:] for w in where}) == N)
    code = E.build_thumb(AGENT_SRC, AGENT, m.sym, {'MAILBOX': hex(MAILBOX)})
    assert len(code) <= AGENT_MAX, 'the agent stand-in outgrew its room (%d bytes)' % len(code)
    for g in games:
        g.c.write(AGENT, code)
        g.c.w16(MAILBOX, 0)
        g.hook()
    srv = Server(games)
    for _ in range(30):                           # everyone spawned on everyone's game
        srv.tick()
        m.run(1)
        for g in games:
            g.hook()
    seen = all(g.figure(k) for g in games for k in range(N) if k != g.i)
    check('every game shows the three others', seen)

    worst = 0
    frames = max(sum(n for _, n in r) for r in ROUTES) + 1
    for f in range(frames + 120):
        m.run(1, [keys_at(r, f) for r in ROUTES])
        for g in games:
            g.hook()
        srv.tick()
        for g in games:                           # while walking: never more than a step behind
            for k in range(N):
                if k == g.i:
                    continue
                fig, p = g.figure(k), games[k].player()
                if fig:
                    worst = max(worst, abs(fig[0] - p[2]) + abs(fig[1] - p[3]))
    check('while walking, every figure within one step of its player (worst %d)' % worst, worst <= 1)
    for _ in range(60):                           # settle: the queues drain
        m.run(1)
        for g in games:
            g.hook()
        srv.tick()
    check('every queue drained', all(g.pending() == 0 for g in games))

    check('every player walked and turned (steps %s, turns %s)' % (srv.steps, srv.turns),
          all(srv.steps) and all(srv.turns))
    for g in games:
        me = g.player()
        for k in range(N):
            if k == g.i:
                continue
            p, fig = games[k].player(), g.figure(k)
            if not fig:
                check('game %d shows player %d' % (g.i, k), False)
                continue
            check('game %d: player %d at %s facing %s, figure at %s facing %s' %
                  (g.i, k, p[2:4], DIRS.get(p[4]), fig[:2], DIRS.get(fig[2])),
                  fig[:2] == p[2:4] and fig[2] == p[4])
            dx, dy = (p[2] - me[2]) * 16, (p[3] - me[3]) * 16
            on_screen = abs(dx) <= 112 and abs(dy) <= 72
            check('... drawn: sprite %d, %s, %s' % (fig[3], 'hidden' if fig[4] else 'shown',
                                                    'on screen' if on_screen and not fig[5] else 'off screen'),
                  fig[3] < 64 and not fig[4] and (fig[5] == (not on_screen)))
        g.c.shot(os.path.join(out, 'overworld-player%d.png' % g.i))
    buildings(m, games, out)
    dialog(m, games, out)
    if '--battle' in sys.argv:              # in progress (doc/MMO.md): not yet passing
        battle(m, games, out)
    print('emerald overworld, four players  %s' % ('all checks passed' if not fails else 'FAILURES'))
    return 1 if fails else 0


# Emerald's text encoding (pokeemerald charmap.txt), as much as the test says
def encode(text):
    out = bytearray()
    for ch in text:
        if ch == ' ':
            out.append(0x00)
        elif ch == '\n':
            out.append(0xFE)
        elif 'A' <= ch <= 'Z':
            out.append(0xBB + ord(ch) - ord('A'))
        elif 'a' <= ch <= 'z':
            out.append(0xD5 + ord(ch) - ord('a'))
        elif '0' <= ch <= '9':
            out.append(0xA1 + ord(ch) - ord('0'))
        else:
            out.append({'!': 0xAB, '?': 0xAC, '.': 0xAD, ':': 0xF0, ',': 0xB8}[ch])
    return bytes(out)


def decode(b):
    table = {0x00: ' ', 0xFE: '\n', 0xAB: '!', 0xAC: '?', 0xAD: '.', 0xF0: ':', 0xB8: ','}
    s = ''
    for v in b:
        if v == 0xFF:
            break
        if 0xBB <= v < 0xBB + 26:
            s += chr(ord('A') + v - 0xBB)
        elif 0xD5 <= v < 0xD5 + 26:
            s += chr(ord('a') + v - 0xD5)
        elif 0xA1 <= v < 0xA1 + 10:
            s += chr(ord('0') + v - 0xA1)
        else:
            s += table.get(v, '?')
    return s


def say(g, name, line):
    """What the server sends when a player talks to another: a script the
    game's own engine runs (lockall, message, waitmessage, waitbuttonpress,
    closemessage, releaseall, end; pokeemerald's script_cmd_table.inc), with
    the other player's name and line as the text."""
    text = name + encode(': ' + line) + b'\xff'
    at = SAY_SCRIPT + 16
    script = bytes([0x69, 0x67]) + struct.pack('<I', at) + bytes([0x66, 0x6D, 0x68, 0x6B, 0x02])
    g.c.write(SAY_SCRIPT, script)
    g.c.write(at, text)
    g.send(C_SAY, 0, SAY_SCRIPT & 0xFFFF, SAY_SCRIPT >> 16)


def name_of_player(g):
    """The player's own name, from their save, in the game's encoding."""
    sb2 = g.c.r32(g.c.sym['gSaveBlock2Ptr'])
    raw = g.c.read(sb2, 8)
    return raw[:raw.index(0xFF)] if 0xFF in raw else raw


def facing_figure(g, games):
    """The other player whose figure stands on the tile this player faces."""
    me = g.player()
    dx, dy = {1: (0, 1), 2: (0, -1), 3: (-1, 0), 4: (1, 0)}[me[4]]
    for k in range(N):
        fig = g.figure(k) if k != g.i else None
        if fig and fig[:2] == (me[2] + dx, me[3] + dy):
            return k
    return None


def dialog(m, games, out):
    """One player talks to another's figure: the game's own message box."""
    print('  -- dialog: talking to another player')
    warp_all(m, games, ((5, 13), (14, 13), (10, 18), (11, 18)))
    srv = Server(games)
    settle(m, games, srv, 40)
    walk(m, games, srv, 2, E.RIGHT, 3)                       # a tap: face player 3 (solid: no step)
    settle(m, games, srv, 20)
    k = facing_figure(games[2], games)
    check('player 2 faces player 3\'s figure (%s; player 2 %s, player 3 %s, its figure %s)' %
          (k, games[2].player()[:5], games[3].player()[:5], games[2].figure(3)), k == 3)
    keys = [0] * N
    keys[2] = E.A
    m.run(2, keys)                                         # A, as the game reads it
    if k is not None:                                      # the server: player 3's name and line
        say(games[2], name_of_player(games[k]), 'Hi!\nWant to battle?')
    settle(m, games, srv, 90)
    c = games[2].c
    shown = decode(c.read(c.sym['gStringVar4'], 64))
    want = decode(name_of_player(games[3])) + ': Hi!\nWant to battle?'
    check('the message box says %r' % shown, shown == want)
    check('... and player 2\'s controls are locked while it is open', c.r8(c.sym['sLockFieldControls']) == 1)
    c.shot(os.path.join(out, 'overworld-dialog-player2.png'))           # face to face
    before3 = games[3].player()[2:4]
    walk(m, games, srv, 3, E.DOWN, 16)
    settle(m, games, srv, 20)
    check('player 3 is not held up: walks while player 2 reads (%s -> %s)' % (before3, games[3].player()[2:4]),
          games[3].player()[2:4] != before3)
    c.shot(os.path.join(out, 'overworld-dialog-player2-after.png'))     # player 3 walked on
    keys = [0] * N
    keys[2] = E.A
    m.run(4, keys)                                         # close it
    settle(m, games, srv, 60)
    check('A closes it: no script running, controls back',
          c.r8(c.sym['sGlobalScriptContextStatus']) == 2 and c.r8(c.sym['sLockFieldControls']) == 0)
    before2 = games[2].player()[2:4]
    walk(m, games, srv, 2, E.UP, 16)
    settle(m, games, srv, 20)
    check('... and player 2 walks again (%s -> %s)' % (before2, games[2].player()[2:4]),
          games[2].player()[2:4] != before2)


GIVE_MON = '''
typedef void (*fn)(void);
typedef unsigned char (*give_fn)(unsigned short, unsigned char, unsigned short, unsigned, unsigned, unsigned char);
void entry(void) {
    ((give_fn)(SYM_ScriptGiveMon | 1))(SPECIES, 5, 0, 0, 0, 0);
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
'''

# The real Cable Club link-up saves its roster before the battle reconnects.
# Task_WaitForLinkPlayerConnection checks that saved roster after OpenLink.
SAVE_LINK_PLAYERS = '''
typedef void (*fn)(void);
typedef void (*save_fn)(unsigned char);
void entry(void) {
    ((save_fn)(SYM_SaveLinkPlayers | 1))(2);
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
'''

# What the Cable Club's Colosseum does once both players sit down
# (cable_club.c): its own task, with the link service in gSpecialVar_0x8004.
START_BATTLE = '''
typedef void (*fn)(void);
typedef unsigned char (*create_fn)(void *, unsigned char);
void entry(void) {
    *(volatile unsigned short *)SYM_gSpecialVar_0x8004 = 1;       /* USING_SINGLE_BATTLE */
    ((create_fn)(SYM_CreateTask | 1))((void *)(SYM_Task_StartWiredCableClubBattle | 1), 80);
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
'''

BATTLE_MON = 0x58                         # sizeof(struct BattlePokemon); hp at 0x28
SPECIES_NAMES = {277: 'Treecko', 280: 'Torchic'}


def battle_mon(g, battler):
    """(species, hp) of a battler, from gBattleMons. Only the link battle's
    parent fills gBattleMons: the child runs controllers that apply what the
    parent sends, and keeps its own Pokemon and its opponent's in
    gPlayerParty and gEnemyParty (party_mon). Battler 0 is the parent's
    Pokemon on both games; the child shows it on the opponent's side."""
    c = g.c
    b = c.sym['gBattleMons'] + BATTLE_MON * battler
    return c.r16(b), c.r16(b + 0x28)      # species, hp


PARTY_MON = 100                           # sizeof(struct Pokemon)
# The order of the four 12-byte substructures (Growth, Attacks, EVs, Misc),
# by personality % 24 (pokeemerald src/pokemon.c, GetSubstruct).
SUBSTRUCT_ORDERS = ('GAEM', 'GAME', 'GEAM', 'GEMA', 'GMAE', 'GMEA', 'AGEM', 'AGME',
                    'AEGM', 'AEMG', 'AMGE', 'AMEG', 'EGAM', 'EGMA', 'EAGM', 'EAMG',
                    'EMGA', 'EMAG', 'MGAE', 'MGEA', 'MAGE', 'MAEG', 'MEGA', 'MEAG')


def party_mon(g, party, k=0):
    """(species, hp) of party slot k ('gPlayerParty' or 'gEnemyParty'),
    read without calling the game: the species from the box data, decrypted
    as the game does (key personality ^ otId), the HP from the unencrypted
    party fields."""
    c = g.c
    base = c.sym[party] + PARTY_MON * k
    personality, ot_id = struct.unpack('<II', c.read(base, 8))
    growth = SUBSTRUCT_ORDERS[personality % 24].index('G')
    word = struct.unpack('<I', c.read(base + 0x20 + 12 * growth, 4))[0] ^ personality ^ ot_id
    return word & 0xFFFF, c.r16(base + 0x56)


def battle_task(g):
    """Return (task id, state, timer) for the wired Cable Club battle task."""
    c = g.c
    task_fn = c.sym.addr.get('Task_StartWiredCableClubBattle', 0)
    if not task_fn:
        return None
    tasks = c.sym['gTasks']
    for task_id in range(16):
        task = tasks + 40 * task_id
        if c.r8(task + 4) and c.r32(task) == (task_fn | 1):
            return task_id, c.r16(task + 8), c.r16(task + 10)
    return None


def link_snapshot(label, m, g):
    """Capture game link state, serial IRQ delivery and cable transfer progress."""
    c = g.c
    base = c.sym['gLink']
    main = c.sym['gMain']
    status = c.r32(c.sym['gLinkStatus'])
    last = m.transfers()
    # gMain.serialCallback / intrCheck offsets are from include/main.h.
    serial_cb = c.r32(main + 0x18)
    serial_cb_expected = c.sym.addr.get('SerialCB', 0)
    serial_cb_name = c.name_of(serial_cb & ~1) if serial_cb else 'none'
    intr_check = c.r16(main + 0x1C)
    ie = c.r16(0x04000200)
    iflag = c.r16(0x04000202)
    ime = c.r16(0x04000208)
    cpsr = c.reg('cpsr')
    irq_masked = (cpsr >> 7) & 1
    intr_table = c.sym['gIntrTable']
    serial_intr = c.r32(intr_table + 4)
    serial_intr_expected = c.sym.addr.get('SerialIntr', 0)
    serial_intr_name = c.name_of(serial_intr & ~1) if serial_intr else 'none'
    timer_intr = c.r32(intr_table + 8)
    timer_intr_expected = c.sym.addr.get('Timer3Intr', 0)
    timer_intr_name = c.name_of(timer_intr & ~1) if timer_intr else 'none'
    intr_vector = c.r32(0x03007FFC)
    intr_main_buffer = c.sym.addr.get('IntrMain_Buffer', 0)
    vsync_disabled = c.r8(c.sym['gLinkVSyncDisabled'])
    wireless = c.r8(c.sym['gWirelessCommType'])
    vblank1 = c.r32(main + 0x20)
    vblank2 = c.r32(main + 0x24)
    tm3low = c.r16(0x0400010C)
    tm3high = c.r16(0x0400010E)
    remote_players = c.r8(c.sym['gReceivedRemoteLinkPlayers'])
    ready = [c.r8(c.sym['gReadyToCloseLink'] + i) for i in range(4)]
    link_cb = c.r32(c.sym['gLinkCallback'])
    link_cb_name = c.name_of(link_cb & ~1) if link_cb else 'none'
    main_cb2 = c.r32(main + 4)
    main_cb2_name = c.name_of(main_cb2 & ~1) if main_cb2 else 'none'
    task = battle_task(g)
    task_id, task_state, task_timer = (-1, -1, -1) if task is None else task
    error_buffer = c.sym.addr.get('sLinkErrorBuffer', 0)
    error_status = c.r32(error_buffer) if error_buffer else 0
    error_recv = c.r8(error_buffer + 4) if error_buffer else 0
    error_send = c.r8(error_buffer + 5) if error_buffer else 0
    error_disconnected = c.r8(error_buffer + 6) if error_buffer else 0
    link_error = c.r8(c.sym['gLinkErrorOccurred'])
    last_send = c.r8(c.sym['gLastSendQueueCount'])
    last_recv = c.r8(c.sym['gLastRecvQueueCount'])
    print('    link %s player=%d frame=%d status=%08x master=%d localId=%d '
          'state=%d players=%d receivedNothing=%d serialIntr=%d hwError=%d lag=%d '
          'SIOCNT=%04x serialCB=%08x(%s) expectedSerialCB=%08x '
          'serialHandler=%08x(%s) expectedSerialHandler=%08x '
          'timerHandler=%08x(%s) expectedTimerHandler=%08x '
          'intrVector=%08x expectedIntrMain=%08x CPSR=%08x irqMasked=%d '
          'intrCheck=%04x IE=%04x IF=%04x IME=%04x vsyncDisabled=%d wireless=%d '
          'vblank=%u/%u TM3=%04x:%04x remotePlayers=%d readyClose=%s '
          'linkCallback=%08x(%s) mainCB2=%08x(%s) battleTask=%d:%d/%d '
          'linkError=%d errorStatus=%08x errQueues=%d/%d disconnected=%d '
          'lastQueues=%d/%d transfers=%d last=%s' % (
              label, g.i, m.lib.m_frame(g.i), status,
              c.r8(base), c.r8(base + 2), c.r8(base + 1), c.r8(base + 3),
              c.r8(base + 0x0C), c.r8(base + 0x0D), c.r8(base + 0x10),
              c.r8(base + 0x13), c.r16(0x04000128), serial_cb,
              serial_cb_name, serial_cb_expected, serial_intr, serial_intr_name,
              serial_intr_expected, timer_intr, timer_intr_name, timer_intr_expected,
              intr_vector, intr_main_buffer, cpsr, irq_masked, intr_check, ie, iflag,
              ime, vsync_disabled, wireless, vblank1, vblank2, tm3low, tm3high,
              remote_players, ready, link_cb, link_cb_name, main_cb2, main_cb2_name,
              task_id, task_state, task_timer, link_error, error_status,
              error_recv, error_send, error_disconnected, last_send, last_recv,
              last[0], ['%04x' % x for x in last[1]]))


def battle(m, games, out):
    """Two players fight a link battle from the overworld, the Cable Club's way."""
    print('  -- battle: two players, a link battle')
    warp_all(m, games, ((10, 18), (11, 18), (5, 13), (14, 13)))
    a, b = games[0], games[1]
    for g, species in ((a, 277), (b, 280)):                 # a starter each: Treecko, Torchic
        g.c.call_once(GIVE_MON, defines={'SPECIES': species})
    m.run(10)
    m.lib.m_bus_plug(0x3)                                   # a cable between players 0 and 1 only
    m.attach()                                              # ... player 0 the parent
    m.run(30)
    battle_lifecycle(m, games, out)


def battle_lifecycle(m, games, out, base=E.FREE_EWRAM, linked=None):
    """From games 0 and 1 on one cable in the overworld, each with its one
    Pokemon (player 0 Treecko, player 1 Torchic): the game's link, the Cable
    Club battle, fought to its end, and back to the overworld. Injected
    helpers are built at base; linked(m, games), if given, runs once the
    link is up. Returns whether both games got back to the overworld."""
    a, b = games[0], games[1]
    for g in (a, b):
        g.c.call_once(L4.CALL % 'OpenLink', base=base)
    for _ in range(80):
        m.run(15)
        if all(L4.status(g.c)['count'] == 2 for g in (a, b)):
            break
    check('linked: both games count two players', all(L4.status(g.c)['count'] == 2 for g in (a, b)))
    a.c.call_once(L4.CALL % 'CheckShouldAdvanceLinkState', base=base)
    for _ in range(160):
        m.run(15)
        if all(g.c.r8(m.sym['gReceivedRemoteLinkPlayers']) for g in (a, b)):
            break
    check('... and exchanged their link player records',
          all(g.c.r8(m.sym['gReceivedRemoteLinkPlayers']) for g in (a, b)))
    if linked:
        linked(m, games)

    # TryTradeLinkup saves the linked player roster before entering the
    # Colosseum. link4's lower-level OpenLink helper intentionally does not,
    # so reproduce that game-owned state transition before testing battle's
    # close/reopen sequence.
    for g in (a, b):
        g.c.call_once(SAVE_LINK_PLAYERS, base=base)
    m.run(1)
    saved_counts = [g.c.r8(g.c.sym['gSavedLinkPlayerCount']) for g in (a, b)]
    saved_ids = [g.c.r8(g.c.sym['gSavedMultiplayerId']) for g in (a, b)]
    check('both games saved the active two-player roster',
          saved_counts == [2, 2] and saved_ids == [0, 1])

    for g in (a, b):                                        # as the Cable Club does next
        g.c.call_once(L4.CALL % 'StartSendingKeysToLink', base=base)
    previous = 0
    for sample in (1, 4, 10, 30):
        m.run(sample - previous)
        previous = sample
        for g in (a, b):
            link_snapshot('after-key-send-%d' % sample, m, g)

    # The real Cable Club task begins by calling ClearLinkCallback_2().
    # During held-key transmission HandleLinkConnection() can return TRUE
    # when no receive word is queued; UpdateLinkAndCallCallbacks() then skips
    # both main callbacks, including our one-shot START_BATTLE helper. Mirror
    # that first task action before installing the helper so the main loop
    # gets an opportunity to run it. This clears the game's held-key callback,
    # not the serial hardware or the link state machine.
    for g in (a, b):
        c = g.c
        callback_addr = c.sym['gLinkCallback']
        callback = c.r32(callback_addr)
        expected = c.sym['LinkCB_SendHeldKeys'] | 1
        check('player %d is using the held-key link callback before battle' % g.i,
              callback == expected)
        c.w32(callback_addr, 0)  # same wired-mode effect as ClearLinkCallback_2()
        check('player %d cleared the held-key callback for the Cable Club transition' % g.i,
              c.r32(callback_addr) == 0)

    for g in (a, b):
        g.c.call_once(START_BATTLE, base=base)
    m.run(1)  # give both one-shot helpers a main-loop opportunity
    for g in (a, b):
        task = battle_task(g)
        check('player %d scheduled Task_StartWiredCableClubBattle (%s)' %
              (g.i, task), task is not None)
        check('player %d returned its callback2 to CB2_Overworld' % g.i,
              g.c.callback2() == (m.sym['CB2_Overworld'] | 1))
    for g in (a, b):
        link_snapshot('after-battle-task-injection', m, g)
    in_battle = False
    # Record every material lifecycle transition rather than sampling only
    # after batches of five frames. The first failure callback may be brief:
    # capture it before CloseLink() clears the live status. A periodic summary
    # remains as a heartbeat if the callback/task state becomes stuck.
    previous = [None, None]
    for frame_sample in range(3000):
        m.run(1)
        for g in (a, b):
            c = g.c
            callback2 = c.callback2()
            link_callback = c.r32(c.sym['gLinkCallback'])
            link_status = c.r32(c.sym['gLinkStatus'])
            link_error = c.r8(c.sym['gLinkErrorOccurred'])
            battle_flags = c.r32(c.sym['gBattleTypeFlags'])
            remote_players = c.r8(c.sym['gReceivedRemoteLinkPlayers'])
            task = battle_task(g)
            task_state = None if task is None else (task[0], task[1])
            signature = (callback2, link_callback, link_status, link_error,
                         battle_flags, remote_players, task_state)
            if signature != previous[g.i]:
                print('    transition frame=%d player=%d callback=%s '
                      'linkCallback=%s status=%08x error=%d battleFlags=%08x '
                      'remotePlayers=%d battleTask=%s transfers=%d' %
                      (frame_sample + 1, g.i, c.name_of(callback2),
                       c.name_of(link_callback) if link_callback else 'none',
                       link_status, link_error, battle_flags, remote_players,
                       task_state, m.transfers()[0]))
                link_snapshot('battle-transition-%d-core%d' %
                              (frame_sample + 1, g.i), m, g)
                previous[g.i] = signature
        if all(g.c.callback2() == (m.sym['BattleMainCB2'] | 1) for g in (a, b)):
            in_battle = True
            break
        if frame_sample % 300 == 299:
            print('    battle heartbeat frame=%d callbacks=%s transfers=%d' %
                  (frame_sample + 1, [g.c.name_of(g.c.callback2()) for g in (a, b)],
                   m.transfers()[0]))
    for g in (a, b):
        link_snapshot('battle-start-' + ('ok' if in_battle else 'timeout'), m, g)
    check('both games in the battle', in_battle)
    flags = [g.c.r32(m.sym['gBattleTypeFlags']) for g in (a, b)]
    check('... a link trainer battle on both (%s)' % [hex(f) for f in flags], all(f & 0x0A == 0x0A for f in flags))
    m.run(120)
    # The parent (a) runs the battle: battler 0 its own Pokemon, battler 1 the
    # child's. The child (b) holds the same two in its parties.
    parent = (battle_mon(a, 0)[0], battle_mon(a, 1)[0])
    a_own, a_enemy = party_mon(a, 'gPlayerParty')[0], party_mon(a, 'gEnemyParty')[0]
    b_own, b_enemy = party_mon(b, 'gPlayerParty')[0], party_mon(b, 'gEnemyParty')[0]
    check('each fights the other\'s own Pokemon: player 0 %s vs %s, player 1 %s vs %s (the parent\'s battlers %s)'
          % (SPECIES_NAMES.get(a_own), SPECIES_NAMES.get(a_enemy), SPECIES_NAMES.get(b_own),
             SPECIES_NAMES.get(b_enemy), [SPECIES_NAMES.get(x) for x in parent]),
          parent == (277, 280) and (a_own, a_enemy) == (277, 280) and (b_own, b_enemy) == (280, 277))
    a.c.shot(os.path.join(out, 'overworld-battle-player0.png'))
    b.c.shot(os.path.join(out, 'overworld-battle-player1.png'))

    seen_a, seen_b, agree, turns = [], [], True, 0
    for f in range(12000):                                  # both press A: FIGHT, the first move, the text
        keys = [0] * m.n
        if f % 20 < 3:
            keys[0] = keys[1] = E.A
        m.run(1, keys)
        # (player 0's Pokemon, player 1's), as each game holds them: from the
        # parties, which both games update (battle_mon is the parent's only)
        hp = (party_mon(a, 'gPlayerParty')[1], party_mon(a, 'gEnemyParty')[1])
        hp_b = (party_mon(b, 'gEnemyParty')[1], party_mon(b, 'gPlayerParty')[1])
        if not seen_a or seen_a[-1] != hp:
            seen_a.append(hp)
        if not seen_b or seen_b[-1] != hp_b:
            seen_b.append(hp_b)
        outcomes = [g.c.r8(m.sym['gBattleOutcome']) for g in (a, b)]
        if all(outcomes):
            break
    turns = len(seen_a) - 1
    check('both games saw the same HP, change by change (%d changes)' % turns, seen_a == seen_b and turns > 0)
    outcomes = [g.c.r8(m.sym['gBattleOutcome']) for g in (a, b)]
    check('it ends, one winning and one losing (outcomes %s)' % outcomes, sorted(outcomes) == [1, 2])
    winner = 0 if outcomes[0] == 1 else 1
    print('    player %d won: HP %s' % (winner, seen_a[-1]))
    back = False
    for _ in range(900):
        m.run(5, [E.A if _ % 4 == 0 else 0] * m.n)
        if all(g.c.callback2() == m.sym['CB2_Overworld'] | 1 for g in (a, b)):
            back = True
            break
    check('both back in the overworld afterwards', back)
    for g in (a, b):
        g.c.shot(os.path.join(out, 'overworld-after-battle-player%d.png' % g.i))
    return back


LAB_DOOR = (7, 16)                        # Littleroot Town's warp 2: Professor Birch's lab
LAB = (1, 4)
NEAR_LAB = ((7, 18), (8, 18), (10, 18), (11, 18))


def shows(g, k):
    return g.figure(k) is not None


def walk(m, games, srv, who, key, frames):
    for _ in range(frames):
        keys = [0] * N
        keys[who] = key
        frame(m, games, srv, keys)


def settle(m, games, srv, frames=90):
    for _ in range(frames):
        frame(m, games, srv)


def until_map(m, games, srv, who, key, where, limit=400):
    """Hold key for player who until their map is where and the overworld runs again."""
    for _ in range(limit):
        keys = [0] * N
        keys[who] = key if games[who].player()[:2] != where else 0
        frame(m, games, srv, keys)
        c = games[who].c
        if games[who].player()[:2] == where and c.callback2() in (c.sym['CB2_Overworld'] | 1,):
            break
    settle(m, games, srv, 60)


def same_place(g, k, games):
    p, fig = games[k].player(), g.figure(k)
    return fig is not None and fig[:2] == p[2:4]


def buildings(m, games, out):
    """In and out of Professor Birch's lab, next to the others."""
    print('  -- buildings: Professor Birch\'s lab')
    warp_all(m, games, NEAR_LAB)
    srv = Server(games)
    settle(m, games, srv, 40)
    check('outside the lab, every game shows the three others',
          all(shows(g, k) for g in games for k in range(N) if k != g.i))

    until_map(m, games, srv, 0, E.UP, LAB)                  # player 0 goes in
    check('player 0 is in the lab (%s)' % (games[0].player()[:4],), games[0].player()[:2] == LAB)
    check('... and gone from the three screens outside', not any(shows(games[j], 0) for j in (1, 2, 3)))
    check('... and alone in there', not any(shows(games[0], k) for k in (1, 2, 3)))
    # off the doormat: other players are solid, so one standing on it
    # blocks the door for everyone (doc/MMO.md)
    walk(m, games, srv, 0, E.UP, 16)
    walk(m, games, srv, 0, E.RIGHT, 16)

    walk(m, games, srv, 1, E.LEFT, 16)                      # player 1 follows
    until_map(m, games, srv, 1, E.UP, LAB)
    check('player 1 is in the lab too', games[1].player()[:2] == LAB)
    walk(m, games, srv, 1, E.UP, 16)
    walk(m, games, srv, 1, E.LEFT, 16)
    settle(m, games, srv, 30)
    check('... and they see each other there, in place', same_place(games[0], 1, games) and same_place(games[1], 0, games))
    check('... while the two outside see neither', not any(shows(games[j], k) for j in (2, 3) for k in (0, 1)))

    walk(m, games, srv, 0, E.UP, 32)                        # player 0 walks about inside
    walk(m, games, srv, 0, E.RIGHT, 16)
    settle(m, games, srv, 40)
    check('player 0 walks in the lab, and player 1 sees it in place (%s, %s)' %
          (games[0].player()[2:4], (games[1].figure(0) or [None, None])[:2]), same_place(games[1], 0, games))
    games[0].c.shot(os.path.join(out, 'overworld-lab-player0.png'))
    games[1].c.shot(os.path.join(out, 'overworld-lab-player1.png'))

    walk(m, games, srv, 0, E.LEFT, 16)                      # back to the door, and out
    walk(m, games, srv, 0, E.DOWN, 32)
    walk(m, games, srv, 0, E.LEFT, 16)
    until_map(m, games, srv, 0, E.DOWN, LITTLEROOT)
    settle(m, games, srv, 60)
    check('player 0 is back outside (%s)' % (games[0].player()[:4],), games[0].player()[:2] == LITTLEROOT)
    check('... seen again by the two outside, in place', same_place(games[2], 0, games) and same_place(games[3], 0, games))
    check('... and gone from player 1\'s lab', not shows(games[1], 0))
    for g in games:
        g.c.shot(os.path.join(out, 'overworld-after-lab-player%d.png' % g.i))


if __name__ == '__main__':
    rom = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('EMERALD_ROM', '')
    if not rom or not os.path.exists(rom):
        print('emerald overworld  skipped: no ROM')
        sys.exit(77)
    out = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else os.path.join(E.ROOT, 'build/emerald')
    sys.exit(main(rom, out))
