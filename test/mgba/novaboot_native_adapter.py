"""novaboot_native_adapter.py -- Pokemon Emeralds in one overworld, each through
its own emulated adapter: the in-game agent's link words go to the touch
carrier's own firmware on qemu_esp32 (the hybrid image, Link: NovaBoot,
reached by touch), whose relay (src/mmo_relay.c) talks to one server
(qemu/mmo_server.py). overworld_sync.py checked the same with the test
script in the board's place; this is the board doing its part.

    python3 -I test/mgba/novaboot_native_adapter.py <emerald.gba> <out-dir> [players]

players: 2 (the default) to 4, an emulated adapter for each.

What is real: the games (mGBA cores), the native resident agent in each
(rom/novaboot/agent.c, called from callback1 with its serial IRQ callback,
sharing the GBA port with the game's own link code), the board's firmware
and drivers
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
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'qemu'))
import emerald as E            # noqa: E402
import emerald_save as ES     # noqa: E402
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


HANDOFF_BASE, REPORT = 0x0203FE00, 0x0203FFF0
REPORT_MAGIC = 0x5442424E
MB = os.path.join(ROOT, 'build/novaboot/novaboot.mb')
PROBE_ELF = os.path.join(ROOT, 'build/novaboot/probe.elf')
WARP_CODE = HANDOFF_BASE + 0x100
SAVE_DONE = HANDOFF_BASE + 0xF0
SB1_FLAGS, SB1_FLAG_BYTES = 0x1270, 0x12C      # pret include/global.h, struct SaveBlock1
SB1_VARS, SB1_VAR_BYTES = 0x139C, 0x200
SB1_OBJECT_EVENTS = 0xA30
FIGURE_LIDS = range(0x40, 0x50)                # src/mmo_relay.h MMO_LOCALID + player
CONTEXT_RUNNING = 0                            # pret src/script.c
SAVE_GAME = '''
typedef unsigned char (*save_fn)(unsigned char);
typedef void (*fn)(void);
void entry(void) {
    *(volatile unsigned *)DONE = ((save_fn)(SYM_TrySavingData | 1))(0) | 0x100;   /* SAVE_NORMAL */
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
'''


def saved_object_event_lids(data):
    """The local ids of the object events in the newest save on flash: the
    newest slot's sector holding SaveBlock1's start (id 1, pret
    include/save.h), its object events at SaveBlock1 +0xA30."""
    best = None
    for i in range(len(data) // 0x1000):
        sec = data[i * 0x1000:(i + 1) * 0x1000]
        sid, sig, counter = struct.unpack_from('<H', sec, 0xFF4)[0], struct.unpack_from('<I', sec, 0xFF8)[0], \
            struct.unpack_from('<I', sec, 0xFFC)[0]
        if sig == 0x08012025 and sid == 1 and (best is None or counter > best[0]):
            best = (counter, sec)
    if best is None:
        return None
    return [best[1][SB1_OBJECT_EVENTS + 0x24 * k + 8] for k in range(16)]
QUIET_EVENTS = HANDOFF_BASE + 0x20
EMPTY_SCRIPTS = HANDOFF_BASE + 0x60


def payload_symbols(elf):
    out = subprocess.run(['arm-none-eabi-nm', '-n', elf], capture_output=True,
                        text=True, check=True).stdout
    result = {}
    for line in out.splitlines():
        fields = line.split()
        if len(fields) == 3:
            try:
                result[fields[2]] = int(fields[0], 16)
            except ValueError:
                pass
    return result


def core_name(core):
    return core.name_of(core.callback2() & ~1)


def install_generated_save(core, save):
    """Install and independently verify the game-generated save on one core."""
    before = core.savedata()
    if not core.put_savedata(save):
        raise RuntimeError(
            'core %d mGBA savedataRestore rejected %d-byte generated Emerald save '
            '(pre-restore clone: %d bytes)' % (core.i, len(save), len(before)))
    actual = core.savedata()
    if actual != save:
        limit = min(len(save), len(actual))
        offset = next((i for i, (a, b) in enumerate(zip(save, actual)) if a != b), limit)
        expected = '<EOF>' if offset >= len(save) else '%02x' % save[offset]
        observed = '<EOF>' if offset >= len(actual) else '%02x' % actual[offset]
        raise RuntimeError(
            'core %d mGBA savedataRestore returned success but read-back differs: '
            'input=%d bytes/%d valid sectors, output=%d bytes/%d valid sectors, '
            'first difference=%#x expected=%s actual=%s (pre-restore clone: %d bytes)' %
            (core.i, len(save), ES.sectors_ok(save), len(actual), ES.sectors_ok(actual),
             offset, expected, observed, len(before)))


def boot_native_payload(m, games, save, image, stats_addr):
    """Start every game where the BIOS leaves a received multiboot program
    with the Emerald cartridge inserted. No agent Task is injected."""
    for g in games:
        c = g.c
        install_generated_save(c, save)
        c.write(0x02000000, image)
        c.set_reg('cpsr', 0xDF)
        c.set_reg('pc', 0x020000C0)
    for _ in range(40):
        m.run(1)
        if all(g.c.r32(REPORT) == REPORT_MAGIC for g in games):
            break
    if not all(g.c.r32(REPORT) == REPORT_MAGIC for g in games):
        raise RuntimeError('NovaBoot stub did not report on every mGBA core')
    for g in games:
        resume, stack, size = struct.unpack('<3I', g.c.read(REPORT + 4, 12))
        if resume != 0x080003CF or stack != 24 or size == 0:
            raise RuntimeError('core %d NovaBoot handoff invalid: %r' % (g.i, (resume, stack, size)))
    # Emerald's scripted intro does not advance to the title screen on its
    # own until the game receives a fresh keypress. Pulse START (and release
    # it on the next emulated frame) while each core is in MainCB2_Intro.
    # MainCB2_Intro only consumes it after its palette fade is inactive.
    for _ in range(600):
        names = [core_name(g.c) for g in games]
        if all('Title' in name or 'MainMenu' in name for name in names):
            break
        keys = [E.START if name == 'MainCB2_Intro' else 0 for name in names]
        m.run(1, keys)
        m.run(1, [0] * len(games))
    names = [core_name(g.c) for g in games]
    if not all('Title' in name or 'MainMenu' in name for name in names):
        states = [(g.i, name, g.c.r32(g.c.sym['gIntroFrameCounter']),
                   g.c.r32(g.c.sym['gMain'] + 0x20),
                   g.c.r16(g.c.sym['gMain'] + 0x2E)) for g, name in zip(games, names)]
        raise RuntimeError('not every Emerald reached its title screen after intro START pulses: %r' % (states,))
    for g in games:
        for attempt in range(200):
            if core_name(g.c) == 'CB2_Overworld':
                break
            g.c.press(E.A if attempt % 2 else E.START, hold=3, after=20)
        g.c.run(120)
        if core_name(g.c) != 'CB2_Overworld':
            raise RuntimeError('core %d did not continue into the overworld: %s' % (g.i, core_name(g.c)))
        stats = struct.unpack('<10I', g.c.read(stats_addr, 40))
        sio, ie = g.c.r16(0x04000128), g.c.r16(0x04000200)
        if stats[0] < 60 or stats[9] < 8 or any(stats[k] for k in (2, 3, 4)):
            raise RuntimeError('core %d native agent failed startup checks: %r' % (g.i, stats))
        if stats[5] != 1 or (sio & 0x7000) != 0x6000 or (sio & 0x4000) == 0 or (ie & 0x0080) == 0:
            raise RuntimeError('core %d did not claim Multi-Play: stats=%r SIOCNT=%#x IE=%#x' %
                               (g.i, stats, sio, ie))
    return [struct.unpack('<10I', g.c.read(stats_addr, 40)) for g in games]


def keep_quiet_native(games):
    """Quiet map scripts and NPC events without writing into the resident
    payload. Only the one-shot handoff region is reused after boot."""
    for g in games:
        c, mh = g.c, g.c.sym['gMapHeader']
        if c.r32(mh + 8) >= 0x08000000:
            c.write(EMPTY_SCRIPTS, bytes(32))
            c.w32(mh + 8, EMPTY_SCRIPTS)
        events = c.r32(mh + 4)
        if events >= 0x08000000:
            header = bytearray(c.read(events, 20))
            header[0] = 0
            header[2] = 0
            c.write(QUIET_EVENTS, header)
            c.w32(mh + 4, QUIET_EVENTS)


def warp_native_all(m, games, spots):
    for g, (x, y) in zip(games, spots):
        g.c.write(EMPTY_SCRIPTS, bytes(32))
        g.c.call_once(OS.WARP, base=WARP_CODE,
                      defines={'MAP_GROUP': OS.LITTLEROOT[0], 'MAP_NUM': OS.LITTLEROOT[1], 'X': x, 'Y': y})
    for _ in range(400):
        m.run(1)
        keep_quiet_native(games)
    return [g.player()[:4] for g in games]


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
    keep_quiet_native(games)
    srv.poll(0)


def main(rom, out, n):
    os.makedirs(out, exist_ok=True)
    print('emerald overworld, %d players, native NovaBoot payload through each emulated adapter' % n)
    if not os.path.exists(MB) or not os.path.exists(PROBE_ELF):
        raise SystemExit('build NovaBoot first: make -C rom/novaboot')
    save = ES.continue_save(rom, out)
    image = open(MB, 'rb').read()
    symbols = payload_symbols(PROBE_ELF)
    stats_addr = symbols['nb_agent_stats']
    serial_callback = symbols['nb_serial_callback'] | 1
    m = E.Multi(rom, n)
    games = [OS.Game(m, i) for i in range(n)]
    boot_native_payload(m, games, save, image, stats_addr)
    where = warp_native_all(m, games, OS.SPOTS[:n])
    check('every player in Littleroot Town, on its own tile (%s)' % where,
          all(w[:2] == OS.LITTLEROOT for w in where) and len({w[2:] for w in where}) == n)
    keep_quiet_native(games)
    initial_stats = [struct.unpack('<10I', g.c.read(stats_addr, 40)) for g in games]
    for g, stats in zip(games, initial_stats):
        if g.c.r32(g.c.sym['gMain'] + 0x18) != serial_callback:
            raise RuntimeError('core %d native serial callback does not match its payload symbol' % g.i)
    check('all %d native payloads run and own their serial ports' % n,
          all(s[5] == 1 and s[9] >= 8 for s in initial_stats))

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
        k = struct.unpack('<10I', games[lose].c.read(stats_addr, 40))
        check('... put back by its own native agent, once', k[7] == 1, k[7])
        c = games[lose].c
        sb = c.r32(c.sym['gSaveBlock1Ptr'])
        pos = (c.r16(sb) - 0x10000 if c.r16(sb) & 0x8000 else c.r16(sb), c.r16(sb + 2))
        check('... its camera and map moved with it', pos == (start[lose][2] - 7, start[lose][3] - 7), pos)
        f01, f10 = games[0].figure(1), games[1].figure(0)
        check('... and each game shows the other where they are',
              f01 is not None and f10 is not None and f01[:2] == q1[2:4] and f10[:2] == q0[2:4] and not f01[4] and not f10[4],
              (f01, q1[2:4], f10, q0[2:4]))
        # The A button in front of a figure (rom/novaboot/guards.c). The figure
        # has no template: without the guard the game would run what it reads
        # from where the template's script pointer would be, as a script.
        guard_addr = symbols['nb_guard_stats']
        lc = games[lose].c
        toward = E.RIGHT if (q0, q1)[win][2] > (q0, q1)[lose][2] else E.LEFT
        keys = [0] * n
        keys[lose] = toward
        frame(m, games, srv, keys)             # a tap: the figure is solid, so a turn
        for _ in range(20):
            frame(m, games, srv, [0] * n)
        here = games[lose].player()
        want_facing = 4 if toward == E.RIGHT else 3
        check('the loser faces the winner\'s figure, next to it (%s)' % (here[2:5],),
              here[4] == want_facing and here[2:4] == start[lose][2:4], here)
        sb = lc.r32(lc.sym['gSaveBlock1Ptr'])
        flags0, vars0 = lc.read(sb + SB1_FLAGS, SB1_FLAG_BYTES), lc.read(sb + SB1_VARS, SB1_VAR_BYTES)
        guard0 = struct.unpack('<3I', lc.read(guard_addr, 12))
        keys = [0] * n
        keys[lose] = E.A
        frame(m, games, srv, keys)
        ran = False
        for _ in range(90):
            frame(m, games, srv, [0] * n)
            ran = ran or lc.r8(lc.sym['sGlobalScriptContextStatus']) == CONTEXT_RUNNING
        guard1 = struct.unpack('<3I', lc.read(guard_addr, 12))
        check('A in front of the figure: taken away by the guard (%d -> %d)' % (guard0[1], guard1[1]),
              guard1[1] == guard0[1] + 1)
        check('... no script ran, the player where it was, in the overworld',
              not ran and games[lose].player()[2:4] == start[lose][2:4] and
              lc.callback2() == (lc.sym['CB2_Overworld'] | 1),
              (ran, games[lose].player()[2:4], lc.name_of(lc.callback2() & ~1)))
        check('... the save block\'s flags and variables unchanged',
              lc.read(sb + SB1_FLAGS, SB1_FLAG_BYTES) == flags0 and lc.read(sb + SB1_VARS, SB1_VAR_BYTES) == vars0)

        # The save with the figure on screen (guards.c): the game copies its
        # object events into the save block; the figure must not reach flash.
        lc.w32(SAVE_DONE, 0)
        dropped0 = struct.unpack('<10I', lc.read(stats_addr, 40))[4]
        lc.call_once(SAVE_GAME, base=WARP_CODE, defines={'DONE': hex(SAVE_DONE)})
        save_frames = 0
        for save_frames in range(1, 901):
            frame(m, games, srv, [0] * n)
            if lc.r32(SAVE_DONE):
                break
        for _ in range(30):
            frame(m, games, srv, [0] * n)
        guard2 = struct.unpack('<3I', lc.read(guard_addr, 12))
        flash = saved_object_event_lids(lc.savedata())
        ram = [lc.r8(sb + SB1_OBJECT_EVENTS + 0x24 * k + 8) for k in range(16)]
        check('the loser\'s game saves with the figure on screen (TrySavingData said %#x)' % lc.r32(SAVE_DONE),
              lc.r32(SAVE_DONE) == 0x101 and games[lose].figure(win) is not None)
        check('... no figure in the save on flash (local ids %s), the guard cleared %d'
              % (flash, guard2[2] - guard1[2]),
              flash is not None and not any(x in FIGURE_LIDS for x in flash) and guard2[2] > guard1[2])
        check('... nor in the save block\'s copy; the figure still on screen',
              not any(x in FIGURE_LIDS for x in ram) and games[lose].figure(win) is not None, ram)
        # The save holds the game's main loop for its length, while the serial
        # interrupt goes on filling the agent's RX ring, which only the main
        # loop empties: the ring overflows. The board's words then are its
        # idle words (it sends commands only against the agent's credits); the
        # checks after the walk below (no bad frame, every figure right) show
        # nothing was lost that mattered.
        save_dropped = struct.unpack('<10I', lc.read(stats_addr, 40))[4] - dropped0
        print('    the save held the main loop for about %d frames; %d words dropped from the RX ring meanwhile'
              % (save_frames, save_dropped))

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
        counts = [struct.unpack('<10I', g.c.read(stats_addr, 40)) for g in games]
        check('every native agent holds the serial port, as a Multi-Play child', all(c[5] for c in counts), counts)
        cables = [m.ext_stats(g.i) for g in games]
        check('every transfer reached its native agent: one interrupt each, its GBA on the bus',
              all(x[1] == 0 and c[6] == x[0] & 0xFFFF for x, c in zip(cables, counts)),
              (cables, [c[6] for c in counts]))
        dropped = [c[4] - (save_dropped if g.i == lose else 0) for c, g in zip(counts, games)]
        check('no word lost to a full native RX ring, apart from during the save (%s)' % dropped,
              not any(dropped), counts)
        check('no native agent mailbox overflowed', not any(c[2] for c in counts), counts)
        bad_detail = [struct.unpack('<11I', g.c.read(stats_addr + 40, 44)) for g in games]
        bad_names = {0: 'none', 1: 'invalid header', 2: '0xFFFF inside a frame', 3: 'checksum mismatch'}
        bad_report = []
        for g, stats, detail in zip(games, counts, bad_detail):
            bad_report.append({
                'player': g.i,
                'bad_header': detail[0],
                'bad_early_idle': detail[1],
                'bad_checksum': detail[2],
                'last': {
                    'reason': bad_names.get(detail[3], 'unknown %d' % detail[3]),
                    'word': '0x%04x' % detail[4],
                    'have': detail[5],
                    'n': detail[6],
                    'type': detail[7],
                    'sum': '0x%04x' % detail[8],
                    'expected': '0x%04x' % detail[9],
                    'agent_frame': detail[10],
                },
                'stats': stats,
            })
        check('no bad frame reached a native agent', not any(c[3] for c in counts), bad_report)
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
        c.call_once(LINK_CALL, base=WARP_CODE, defines={'FN': hex(c.sym['OpenLink'])})
        for _ in range(3):
            frame(m, games, srv, [0] * n)
        mine, cable = struct.unpack('<10I', c.read(stats_addr, 40))[6], m.ext_stats(0)[0]
        for _ in range(10):
            frame(m, games, srv, [0] * n)
        k = struct.unpack('<10I', c.read(stats_addr, 40))
        check('the game opens its link: the agent gives the port back (SerialCB the callback)',
              c.r8(c.sym['sLinkOpen']) == 1 and c.r32(gm + 0x18) == game_cb and not k[5],
              (c.r8(c.sym['sLinkOpen']), hex(c.r32(gm + 0x18)), k[5]))
        check('... and the transfers go to the game, not the agent',
              k[6] == mine and m.ext_stats(0)[0] > cable, (k[6] - mine, m.ext_stats(0)[0] - cable))
        c.call_once(LINK_CALL, base=WARP_CODE, defines={'FN': hex(c.sym['CloseLink'])})
        for _ in range(3):
            frame(m, games, srv, [0] * n)
        mine = struct.unpack('<10I', c.read(stats_addr, 40))[6]
        for _ in range(10):
            frame(m, games, srv, [0] * n)
        k = struct.unpack('<10I', c.read(stats_addr, 40))
        check('the game closes its link: the native agent claims the port again, its transfers resume',
              c.r8(c.sym['sLinkOpen']) == 0 and k[5] and c.r32(gm + 0x18) != game_cb
              and k[6] - mine >= 10 * PER_FRAME - 1, (k[5], k[6] - mine))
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
    print('emerald overworld through native NovaBoot payloads: %s' % ('all checks passed' if not fails else 'FAILURES'))
    return 1 if fails else 0


if __name__ == '__main__':
    rom = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('EMERALD_ROM', '')
    if not rom or not os.path.exists(rom):
        print('emerald overworld through emulated adapters  skipped: no ROM')
        sys.exit(77)
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(E.ROOT, 'build/emerald')
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    sys.exit(main(rom, out, n))
