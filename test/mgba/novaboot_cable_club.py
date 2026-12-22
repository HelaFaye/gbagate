"""novaboot_cable_club.py -- Emerald's own two-player Cable Club trade and
battle with NovaBoot's native agent resident in both games: the order of
work's first two items (doc/MMO.md) on the emulator, wired.

    python3 -I test/mgba/novaboot_cable_club.py <emerald.gba> <out-dir> [trade] [battle]

(both phases, in that order, by default). Both games boot through the
NovaBoot payload (novaboot_native_adapter.py's boot: the multiboot entry,
the handoff, Continue into the overworld), and a cable joins them. Then:
  - trade: cable_trade.py's trade, unchanged (link-up, the trade menu, a
    trade evolution and a held-berry trade, each with the game's full
    save); both players cancel in the trade menu;
  - battle: overworld_sync.py --battle's battle, unchanged (the Cable Club
    battle from the overworld, fought to its end on both games); Emerald
    closes the battle's link, saves, and reopens it in its linked
    overworld, where the games reconnect.
After each, both leave as from the Cable Club room (the game's
ExitLinkRoom: the link closes and the game warps each player back where
they stood).

Checked around each, the wired acceptance sequence: before the link each
agent owns the port (its serial callback is gMain.serialCallback,
Multi-Play, its ownership flag set); once the game's link is up, the game
owns it (its SerialCB, the agent's flag clear: with the agent's claim left
in, the games never find each other, test/mutants/novaboot_cable_club.json);
after the link closes, each agent owns the port again and runs, its error
counters clear.

What this does not show: the board's relay during the link (the cable is
between the two games, as on a real Cable Club cable, so the agent's own
transfers are none before or after); RFU; Double and Multi battles; a real
GBA.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import emerald as E                     # noqa: E402
import emerald_save as ES               # noqa: E402
import overworld_sync as OW             # noqa: E402
import cable_trade as CT                # noqa: E402
import novaboot_native_adapter as NNA   # noqa: E402

PARTY_BYTES = 6 * CT.MON_SIZE
OT_ID_OFFSET = 0x0A                     # struct SaveBlock2 playerTrainerId
WARP_ID_NONE = -1
MAP_OFFSET = 7                          # object coordinates include the map's 7-tile border

# Leaving as the Cable Club room's exit script does (pret
# data/scripts/cable_club.inc EventScript_TerminateLink: special ExitLinkRoom):
# the exit key is queued; once every player has sent it the game runs
# EventScript_DoLinkRoomExit, which closes the link and warps to the dynamic
# warp. Our games are not in the room, so the dynamic warp is set to where
# each player stands.
EXIT_LINK_ROOM = """
typedef void (*fn)(void);
typedef void (*warp_fn)(int, signed char, signed char, signed char, signed char, signed char);
void entry(void) {
    ((warp_fn)(SYM_SetDynamicWarpWithCoords | 1))(0, GROUP, NUM, WARP_ID_NONE, X, Y);
    ((fn)(SYM_ExitLinkRoom | 1))();
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
"""


def check(what, ok, detail=None):
    CT.check(what, ok, "" if detail is None else str(detail))


def agent(g, stats_addr):
    """(stats, gMain.serialCallback, SIOCNT) of game g's agent."""
    c = g.c
    return (struct.unpack('<10I', c.read(stats_addr, 40)), c.r32(c.sym['gMain'] + 0x18) & ~1,
            c.r16(0x04000128))


def name(g, addr):
    return g.c.name_of(addr) or hex(addr)


def fails():
    return CT.fails + OW.fails


def leave_link(m, games):
    """Leave as from the Cable Club room (EXIT_LINK_ROOM), where each player
    stands; True once both games warped back, the link closed."""
    stood = [g.player()[:4] for g in games]
    for g, p in zip(games, stood):
        g.c.call_once(EXIT_LINK_ROOM, base=NNA.WARP_CODE,
                      defines={'GROUP': p[0], 'NUM': p[1], 'WARP_ID_NONE': WARP_ID_NONE,
                               'X': p[2] - MAP_OFFSET, 'Y': p[3] - MAP_OFFSET})
    back, last, loaded = False, None, [False, False]
    for f in range(3000):
        m.run(1)
        NNA.keep_quiet_native(games)
        names = [CT.callback_name(g) for g in games]
        loaded = [l or n == 'CB2_LoadMap' for l, n in zip(loaded, names)]
        if names != last:
            print("    leaving frame=%d %s" % (f + 1, names))
            last = names
        if all(loaded) and all(n == 'CB2_Overworld' for n in names) and \
                not any(g.c.r8(g.c.sym['gReceivedRemoteLinkPlayers']) for g in games):
            back = True
            break
    for _ in range(60):
        m.run(1)
        NNA.keep_quiet_native(games)
    link_open = [g.c.r8(g.c.sym['sLinkOpen']) for g in games]
    ok = back and not any(link_open) and [g.player()[:4] for g in games] == stood
    check("after leaving: both games warped back into the overworld where they stood, the link closed",
          ok, (last, loaded, link_open, [g.player()[:4] for g in games]))
    return ok


class Port:
    """The serial port's owner around one of the game's links."""

    def __init__(self, games, stats_addr, serial_cb):
        self.games, self.stats_addr, self.serial_cb = games, stats_addr, serial_cb

    def read(self):
        return [agent(g, self.stats_addr) for g in self.games]

    def agent_owns(self, what):
        now = self.read()
        check("%s: each agent owns the port (its callback, Multi-Play, its flag)" % what,
              all(cb == self.serial_cb & ~1 and (sio & 0x7000) == 0x6000 and st[5] == 1
                  for st, cb, sio in now),
              [(st[5], name(g, cb), hex(sio)) for g, (st, cb, sio) in zip(self.games, now)])
        return now

    def game_owns(self, what):
        now = self.read()
        check("%s: the game owns the port (SerialCB, the agent's flag clear)" % what,
              all(cb == self.games[0].c.sym['SerialCB'] & ~1 and st[5] == 0 for st, cb, _ in now),
              [(st[5], name(g, cb)) for g, (st, cb, _) in zip(self.games, now)])
        return now

    def agent_back(self, what, then):
        now = self.agent_owns(what)
        check("... its agent running again (its frame count moving), its error counters clear",
              all(st[0] > t[0][0] and not any(st[k] for k in (2, 3, 4))
                  for (st, _, _), t in zip(now, then)),
              [st for st, _, _ in now])


def empty_parties(games):
    for g in games:
        c = g.c
        c.write(c.sym['gPlayerParty'], bytes(PARTY_BYTES))
        c.w8(c.sym['gPlayerPartyCount'], 0)


def trade(m, games, out, port):
    print("  == the trade")
    empty_parties(games)                    # cable_trade.py's parties exactly
    port.agent_owns("before the link")
    if not CT.trade_lifecycle(m, games, out, lambda m, games: port.game_owns("the link up")):
        return False
    then = port.game_owns("... kept through both trades and saves")
    # Cancel (below the party, reached with DOWN), and Yes, on both: the game
    # returns to its linked overworld, as to the Cable Club room.
    print("  -- cancel trading on both games, then leave as from the Cable Club room")
    for _ in range(3):
        CT.tap(m, [E.DOWN, E.DOWN])
    CT.tap(m, [E.A, E.A])
    m.run(30)
    CT.tap(m, [E.A, E.A])
    for _ in range(600):
        m.run(1)
        if all(CT.callback_name(g) == 'CB2_Overworld' for g in games):
            break
    m.run(30)
    if not leave_link(m, games):
        return False
    port.agent_back("after the trade", then)
    for g in games:
        g.c.shot(os.path.join(out, "novaboot-cable-club-trade-player%d.png" % g.i))
    return True


def battle(m, games, out, port):
    print("  == the battle")
    empty_parties(games)                    # overworld_sync.py's: one starter each
    for g, species in ((games[0], 277), (games[1], 280)):
        g.c.call_once(OW.GIVE_MON, base=NNA.WARP_CODE, defines={'SPECIES': species})
        CT.run_injected(g)
    m.run(10)
    port.agent_owns("before the link")
    back = OW.battle_lifecycle(m, games, out, base=NNA.WARP_CODE,
                               linked=lambda m, games: port.game_owns("the link up"))
    if not back:
        return False
    then = port.read()
    # Emerald closes the battle's link as the battle ends (CB2_EndLinkBattle),
    # saves, then returns to its linked overworld (CB2_ReturnToFieldFromMultiplayer),
    # where it opens the link again and reconnects, as players back in the
    # Colosseum. The agent holds the port in between and yields when the
    # game opens it. Wait for that: both games reconnected (or the link
    # closed, for a second).
    closed_for, reopened = 0, False
    for _ in range(1200):
        m.run(1)
        NNA.keep_quiet_native(games)
        if all(g.c.r8(g.c.sym['gReceivedRemoteLinkPlayers']) for g in games):
            reopened = True
            break
        closed_for = 0 if any(g.c.r8(g.c.sym['sLinkOpen']) for g in games) else closed_for + 1
        if closed_for >= 60:
            break
    print("    after the battle the game's link %s" % ("reconnected" if reopened else "stayed closed"))
    if reopened:
        port.game_owns("after the battle, the game's link reconnected")
        print("  -- leave as from the Cable Club room")
        if not leave_link(m, games):
            return False
    port.agent_back("after the battle", then)
    for g in games:
        g.c.shot(os.path.join(out, "novaboot-cable-club-battle-player%d.png" % g.i))
    return True


def main(rom, out, phases):
    os.makedirs(out, exist_ok=True)
    print("emerald Cable Club (%s) with NovaBoot's native agent resident" % ", ".join(phases))
    syms = NNA.payload_symbols(NNA.PROBE_ELF)
    port_syms = syms['nb_agent_stats'], syms['nb_serial_callback']
    # E.FREE_EWRAM is inside the payload's region (AGENTS.md): cable_trade.py's
    # helpers go into the one-shot handoff region instead, where
    # novaboot_native_adapter.py puts its own: the code at +0x100 (to the
    # report at +0x1F0), READ_PARTIES' 40 bytes at +0x80, past its quieted
    # map events (+0x20) and scripts (+0x60).
    CT.CODE_BASE, CT.OUT = NNA.WARP_CODE, NNA.HANDOFF_BASE + 0x80

    m = E.Multi(rom, 2)
    games = [OW.Game(m, i) for i in range(2)]
    NNA.boot_native_payload(m, games, ES.continue_save(rom, out), open(NNA.MB, 'rb').read(), port_syms[0])
    where = NNA.warp_native_all(m, games, ((10, 18), (11, 18)))
    check("both players are in the Emerald overworld",
          all(p[:2] == OW.LITTLEROOT for p in where), where)
    # Both games continue the same save: give the second its own trainer id,
    # as a different player's game would have.
    sb2 = games[1].c.r32(games[1].c.sym['gSaveBlock2Ptr'])
    games[1].c.w32(sb2 + OT_ID_OFFSET, games[1].c.r32(sb2 + OT_ID_OFFSET) ^ 0x00010001)
    m.lib.m_bus_plug(0x3)
    m.attach()
    m.run(20)
    port = Port(games, *port_syms)
    for phase in phases:
        if not {'trade': trade, 'battle': battle}[phase](m, games, out, port):
            break

    print("emerald Cable Club with the native agent  %s" %
          ("all checks passed" if not fails() else "FAILURES"))
    return 1 if fails() else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith('-')]
    if len(args) < 2:
        raise SystemExit("usage: novaboot_cable_club.py <emerald.gba> <out-dir> [trade] [battle]")
    phases = [a for a in args[2:] if a in ('trade', 'battle')] or ['trade', 'battle']
    raise SystemExit(main(args[0], args[1], phases))
