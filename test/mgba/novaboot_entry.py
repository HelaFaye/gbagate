"""novaboot_entry.py -- NovaBoot's way into a running Emerald, on mGBA
(doc/MMO.md, "Combining with gen3-poke-multiplayer", step 1).

    python3 -I test/mgba/novaboot_entry.py <emerald.gba> <out-dir>

build/novaboot/novaboot.mb (make -C rom/novaboot: the stub, the handoff and
the probe payload) is started where the BIOS starts a program it received
over the cable with the cartridge in: copied to 0x02000000, the CPU in ARM
mode at 0x020000C0, interrupts off. (mGBA cannot load a multiboot program and
a cartridge together; this is the state the BIOS leaves, START + SELECT held
at power-on.) The cartridge has a save to continue from (emerald_save.py).

Before the stub runs, the top of EWRAM past the payload is filled with a
pattern: the game must not touch it, as gen3-poke-multiplayer measured.

Checked (each fails when what it covers breaks):
  - the stub found AgbMain as pret's symbols say, read from the cartridge:
    entered after InitIntrHandlers (0x080003CE), 24 bytes of stack;
  - the game starts: the title screen, then Continue into the overworld
    where the save left the player;
  - through all of it, and through a warp to another map, the start menu
    and the party screen, and a wild battle and running from it: the IRQ
    vector is the payload's and chains the game's handler, the payload
    counts interrupts and VBlanks, and in the overworld its hook on
    gMain.callback1 runs every frame of the main loop (put back after each
    change of scene; during the battle still chaining the overworld's
    callback1, so the field the battle returns to runs its own);
  - at the end the payload's code is as the stub copied it, the pattern past
    it untouched, and the cartridge's save the same bytes (nothing saved).
"""
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import emerald as E            # noqa: E402
import emerald_save as ES      # noqa: E402
import overworld_sync as OS    # noqa: E402

OUT = os.path.join(ROOT, 'build', 'novaboot')
MB = os.path.join(OUT, 'novaboot.mb')
PROBE = os.path.join(OUT, 'probe.bin')
PROBE_ELF = os.path.join(OUT, 'probe.elf')

PAYLOAD_BASE, HANDOFF_BASE, REPORT = 0x0203D000, 0x0203FE00, 0x0203FFF0
INTR_VECTOR = 0x03007FFC
# Where this test runs the code it injects (call_once): the handoff's bytes,
# used once at boot. Not emerald.FREE_EWRAM (0x0203F000), which is inside the
# payload's region and would read as the game writing there.
INJECT = HANDOFF_BASE
PAYLOAD_MAGIC, REPORT_MAGIC = 0x41564F4E, 0x5442424E
PATTERN = 0xA5
SPECIES_POOCHYENA = 261

BATTLE = '''
typedef void (*fn)(void);
typedef void (*wild_fn)(unsigned short, unsigned char, unsigned short);
void entry(void) {
    ((wild_fn)(SYM_CreateScriptedWildMon | 1))(SPECIES, 2, 0);   /* the enemy party */
    ((fn)(SYM_BattleSetup_StartWildBattle | 1))();               /* returns to the field by itself */
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
}
'''

fails = 0


def check(what, ok, detail=None):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, (' (%s)' % (detail,)) if detail is not None and not ok else ''))
    fails += 0 if ok else 1


def counts(e):
    return dict(zip(('irqs', 'vblanks', 'cb1_runs', 'cb1_installs', 'cb1_orig'),
                    struct.unpack('<5I', e.read(PAYLOAD_BASE + 0x0C, 20))))


def payload_symbols(elf):
    out = subprocess.run(['arm-none-eabi-nm', '-n', elf], capture_output=True, text=True, check=True).stdout
    result = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 3:
            try:
                result[p[2]] = int(p[0], 16)
            except ValueError:
                pass
    return result


def text_size(elf):
    out = subprocess.run(['arm-none-eabi-readelf', '-S', elf], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        p = line.split()
        if '.text' in p:
            i = p.index('.text')
            return int(p[i + 4], 16)                   # Size
    raise RuntimeError('no .text in %s' % elf)


def resident(e, what, before, frames=60, field=True):
    """The hook still there and alive over `frames` more frames: the IRQ
    hook always; the main-loop hook in the overworld (field), where the
    payload keeps it (probe.c)."""
    vec = e.r32(INTR_VECTOR)
    orig = e.r32(PAYLOAD_BASE + 4)
    c0 = counts(e)
    e.run(frames)
    c1 = counts(e)
    runs = c1['cb1_runs'] - c0['cb1_runs']
    alive = (vec == PAYLOAD_BASE and orig == e.sym['IntrMain_Buffer'] and c1['vblanks'] - c0['vblanks'] >= frames - 2
             and (runs >= frames - 2 if field else True))
    check('%s: the IRQ vector the payload\'s, chaining the game\'s; %d VBlanks%s in %d frames'
          % (what, c1['vblanks'] - c0['vblanks'], ' and %d main-loop callbacks' % runs if field else '', frames),
          alive,
          'vector %#x orig %#x counts %r -> %r' % (vec, orig, c0, c1))
    return c1


def until(e, pred, limit, keys=0, every=1):
    for i in range(limit):
        if pred():
            return True
        e.run(every, keys)
    return pred()


def name(e):
    return e.name_of(e.callback2() & ~1)


def main(rom, out):
    os.makedirs(out, exist_ok=True)
    print('NovaBoot into Emerald: the stub, resident MMO agent and link ownership (mGBA)')
    if not os.path.exists(MB):
        raise SystemExit('%s not built: make -C rom/novaboot' % MB)
    save = ES.continue_save(rom, out)
    mb, probe = open(MB, 'rb').read(), open(PROBE, 'rb').read()
    psym = payload_symbols(PROBE_ELF)
    stats_addr = psym['nb_agent_stats']
    serial_callback = psym['nb_serial_callback'] | 1

    def agent_stats():
        return struct.unpack('<10I', e.read(stats_addr, 40))

    e = E.Emu(rom)
    check('a save to continue from in the cartridge (%d good sectors)' % ES.sectors_ok(save),
          e.put_savedata(save) and e.savedata() == save)
    e.write(PAYLOAD_BASE, bytes([PATTERN]) * (HANDOFF_BASE - PAYLOAD_BASE))
    e.write(0x02000000, mb)
    e.set_reg('cpsr', 0xDF)                  # SYS mode, ARM, IRQ and FIQ masked: as the BIOS leaves it
    e.set_reg('pc', 0x020000C0)
    ok = until(e, lambda: e.r32(REPORT) == REPORT_MAGIC, 30)
    check('the stub ran and reported', ok)
    resume, stack, size = struct.unpack('<3I', e.read(REPORT + 4, 12))
    check('... AgbMain read from the cartridge: entered at %#x, %d bytes of stack' % (resume, stack),
          resume == 0x080003CF and stack == 24)
    check('... the payload copied whole (%d bytes)' % size,
          size == len(probe) and e.read(PAYLOAD_BASE + 0x20, 64) == probe[0x20:0x60])

    ok = until(e, lambda: 'Title' in name(e) or 'MainMenu' in name(e), 3000, every=5)
    check('the game starts: %s' % name(e), ok)
    c = resident(e, 'on the title screen', None, field=False)
    for _ in range(200):                     # title, then Continue
        if name(e) == 'CB2_Overworld':
            break
        e.press(E.A if _ % 2 else E.START, hold=3, after=20)
    e.run(120)
    where = e.location()
    check('Continue: in the overworld where the save left the player (%s)' % (where,), name(e) == 'CB2_Overworld')
    c = resident(e, 'in the overworld', c)

    stats = agent_stats()
    sio = e.r16(0x04000128)
    ie = e.r16(0x04000200)
    check('the native agent runs from callback1 (%d frames)' % stats[0], stats[0] >= 60)
    check('the native agent staged its first MMO_STATE frame (%d words)' % stats[9], stats[9] >= 8)
    check('native agent starts without mailbox, frame or RX errors', stats[2] == 0 and stats[3] == 0 and stats[4] == 0, stats[2:5])
    check('the native agent owns the serial port', stats[5] == 1, stats[5])
    check('the native agent claims Multi-Play with its serial IRQ enabled',
          (sio & 0x7000) == 0x6000 and (sio & 0x4000) != 0 and (ie & 0x0080) != 0,
          'SIOCNT=%#06x IE=%#06x' % (sio, ie))
    check('the native agent installed its serial callback',
          e.r32(e.sym['gMain'] + 0x18) == serial_callback,
          'got %#x wanted %#x' % (e.r32(e.sym['gMain'] + 0x18), serial_callback))

    # Exercise the ownership hand-off without starting a multiplayer session:
    # the game owns the port while sLinkOpen is set; the agent reclaims it once
    # that flag clears. This is the same gate used by OpenLink/CloseLink.
    e.w8(e.sym['sLinkOpen'], 1)
    e.run(3)
    check('the game takes the serial callback while its link is open',
          e.r32(e.sym['gMain'] + 0x18) == (e.sym['SerialCB'] | 1) and agent_stats()[5] == 0)
    e.w8(e.sym['sLinkOpen'], 0)
    e.run(3)
    sio = e.r16(0x04000128)
    check('the native agent reclaims Multi-Play when the game closes its link',
          e.r32(e.sym['gMain'] + 0x18) == serial_callback and (sio & 0x7000) == 0x6000 and agent_stats()[5] == 1,
          'callback=%#x SIOCNT=%#06x owned=%d' % (e.r32(e.sym['gMain'] + 0x18), sio, agent_stats()[5]))

    lr = OS.LITTLEROOT
    e.call_once(OS.WARP, base=INJECT, defines={'MAP_GROUP': 0, 'MAP_NUM': 16, 'X': 10, 'Y': 10})
    e.run(240)
    check('a warp to Route 101 (%s)' % (e.location(),), e.location()[:2] == (0, 16))
    c = resident(e, 'after the warp', c)
    e.call_once(OS.WARP, base=INJECT, defines={'MAP_GROUP': lr[0], 'MAP_NUM': lr[1], 'X': 10, 'Y': 13})
    e.run(240)
    c = resident(e, 'back in Littleroot', c)

    e.press(E.START, after=30)
    c = resident(e, 'the start menu open', c, 30)
    e.press(E.A, after=60)                   # POKeMON, the first item before the Pokedex
    party = name(e)
    check('the party screen (%s)' % party, 'Party' in party)
    c = resident(e, 'on the party screen', c, field=False)
    until(e, lambda: name(e) == 'CB2_Overworld', 40, every=1) or None
    for _ in range(6):
        e.press(E.B, after=30)
    check('back in the overworld (%s)' % name(e), name(e) == 'CB2_Overworld')

    installs = c['cb1_installs']
    e.call_once(BATTLE, base=INJECT, defines={'SPECIES': SPECIES_POOCHYENA})
    ok = until(e, lambda: 'Battle' in name(e) and 'Init' not in name(e), 600, every=5)
    check('a wild battle (%s)' % name(e), ok)
    e.run(400)
    c = resident(e, 'in the battle', c, field=False)
    check('... the main-loop hook still chains the overworld\'s callback1 (%s)' % e.name_of(c['cb1_orig'] & ~1),
          c['cb1_orig'] == e.sym['CB1_Overworld'] | 1)
    trail = []

    def back():
        n = name(e)
        if not trail or trail[-1] != n:
            trail.append(n)
        return n == 'CB2_Overworld'

    for attempt in range(8):                 # RUN: right, down, A; through the texts
        e.press(E.RIGHT, after=8)
        e.press(E.DOWN, after=8)
        e.press(E.A, after=60)
        for _ in range(8):
            e.press(E.A, after=30)
            back()
        if until(e, back, 200, every=5):
            break
    check('ran from it, back in the overworld (%s)' % name(e), name(e) == 'CB2_Overworld',
          'callback2 went %s; gMain callback1 %#x (%s) callback2 %#x saved %#x vblank %#x; the hook chains %s'
          % (' -> '.join(trail), e.r32(e.sym['gMain']), e.name_of(e.r32(e.sym['gMain']) & ~1),
             e.r32(e.sym['gMain'] + 4), e.r32(e.sym['gMain'] + 8), e.r32(e.sym['gMain'] + 12),
             e.name_of(counts(e)['cb1_orig'] & ~1)))
    c = resident(e, 'after the battle', c)
    check('the main-loop hook put back after each scene that replaced it (the continue, two warps): %d times'
          % c['cb1_installs'], c['cb1_installs'] >= 3 and installs >= 3)

    tsize = text_size(PROBE_ELF)
    check('the payload\'s code as the stub copied it (%d bytes)' % (tsize - 0x20),
          e.read(PAYLOAD_BASE + 0x20, tsize - 0x20) == probe[0x20:tsize])
    rest = e.read(PAYLOAD_BASE + len(probe), HANDOFF_BASE - PAYLOAD_BASE - len(probe))
    changed = [PAYLOAD_BASE + len(probe) + i for i, b in enumerate(rest) if b != PATTERN]
    if changed:
        runs, start, prev = [], changed[0], changed[0]
        for a in changed[1:] + [None]:
            if a != prev + 1:
                runs.append('%#x-%#x' % (start, prev))
                start = a
            prev = a if a is not None else prev
        print('    changed past the payload: %s' % ', '.join(runs[:12]))
    check('the top of EWRAM past the payload untouched by the game (%d bytes)' % len(rest),
          rest == bytes([PATTERN]) * len(rest), '%d bytes changed' % sum(1 for b in rest if b != PATTERN))
    check('the cartridge\'s save the same bytes', e.savedata() == save)
    e.shot(os.path.join(out, 'novaboot-entry.png'))
    print('novaboot_entry: %s' % ('all ok' if not fails else '%d FAILED' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))
