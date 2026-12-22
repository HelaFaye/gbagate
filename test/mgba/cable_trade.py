"""Drive Emerald's native two-player Cable Club link-trade path on mGBA.

This is a diagnostic until CI demonstrates the entire trade, evolution and
save lifecycle. It uses Emerald's TryTradeLinkup, CB2_StartCreateTradeMenu,
trade UI, link data protocol, trade animation and full-save implementation;
the script only supplies deterministic controller input and reads results.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import emerald as E
import link4 as L4
import overworld_sync as OW

# Where the injected helpers are built, and where READ_PARTIES leaves its
# 40 bytes; a NovaBoot test moves both into the payload's handoff region.
CODE_BASE = E.FREE_EWRAM
OUT = E.FREE_EWRAM + 0x500
MON_SIZE = 100
MON_DATA_SPECIES = 11
MON_DATA_HELD_ITEM = 12
ITEM_ORAN_BERRY = 139
ITEM_SITRUS_BERRY = 142
ITEM_DEEP_SEA_TOOTH = 192
ITEM_DEEP_SEA_SCALE = 193
SPECIES_CLAMPERL = 373
SPECIES_HUNTAIL = 374
SPECIES_GOREBYSS = 375
LINKUP_SUCCESS = 1

GIVE_MON = """
typedef void (*fn)(void);
typedef unsigned char (*give_fn)(unsigned short, unsigned char, unsigned short,
                                 unsigned, unsigned, unsigned char);
void entry(void) {
    ((give_fn)(SYM_ScriptGiveMon | 1))(SPECIES, 5, ITEM, 0, 0, 0);
    *(volatile unsigned *)(SYM_gMain + 4) = RESTORE;
    ((fn)(RESTORE))();
}
"""

TRY_TRADE_LINKUP = """
typedef void (*fn)(void);
void entry(void) {
    ((fn)(SYM_TryTradeLinkup | 1))();
    *(volatile unsigned *)(SYM_gMain + 4) = SYM_CB2_Overworld | 1;
    ((fn)(SYM_CB2_Overworld | 1))();
}
"""

START_TRADE_MENU = """
typedef void (*fn)(void);
void entry(void) {
    /* The normal Cable Club script sets this before entering the menu. */
    *(volatile unsigned *)(SYM_gMain + 8) = SYM_CB2_StartCreateTradeMenu | 1;
    ((fn)(SYM_CB2_StartCreateTradeMenu | 1))();
}
"""

READ_PARTIES = """
typedef unsigned int (*get_fn)(void *, int, void *);
typedef void (*fn)(void);
void entry(void) {
    volatile unsigned *out = (volatile unsigned *)OUT;
    unsigned char *player = (unsigned char *)SYM_gPlayerParty;
    unsigned char *enemy = (unsigned char *)SYM_gEnemyParty;
    get_fn get = (get_fn)(SYM_GetMonData3 | 1);
    int i;
    out[0] = *(volatile unsigned char *)SYM_gPlayerPartyCount;
    out[5] = *(volatile unsigned char *)SYM_gEnemyPartyCount;
    for (i = 0; i < 2; i++) {
        out[1 + 2 * i] = get(player + MON_SIZE * i, MON_DATA_SPECIES, 0);
        out[2 + 2 * i] = get(player + MON_SIZE * i, MON_DATA_HELD_ITEM, 0);
        out[6 + 2 * i] = get(enemy + MON_SIZE * i, MON_DATA_SPECIES, 0);
        out[7 + 2 * i] = get(enemy + MON_SIZE * i, MON_DATA_HELD_ITEM, 0);
    }
    *(volatile unsigned *)(SYM_gMain + 4) = RESTORE;
    ((fn)(RESTORE))();
}
"""

fails = 0


def check(label, ok, detail=""):
    global fails
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", label,
                         (" (%s)" % detail) if detail else ""))
    fails += 0 if ok else 1


def task_named(g, name):
    fn = g.c.sym.addr.get(name, 0)
    if not fn:
        return None
    tasks = g.c.sym["gTasks"]
    for task_id in range(16):
        task = tasks + 40 * task_id
        if g.c.r8(task + 4) and g.c.r32(task) == (fn | 1):
            return task_id, g.c.r16(task + 8), g.c.r16(task + 10)
    return None


def callback_name(g):
    return g.c.name_of(g.c.callback2())


def link_summary(g):
    try:
        state = L4.status(g.c)
        return "core=%d count=%s master=%s received=%d result=%d callback=%s" % (
            g.i, state.get("count"), state.get("master"),
            g.c.r8(g.c.sym["gReceivedRemoteLinkPlayers"]),
            g.c.r16(g.c.sym["gSpecialVar_Result"]), callback_name(g))
    except Exception as exc:
        return "core=%d status-error=%s callback=%s" % (g.i, exc, callback_name(g))


def tap(m, keys):
    m.run(1, keys)
    m.run(3, [0, 0])


def run_injected(g, limit=30):
    """Run frames until the code call_once put in gMain.callback2 has run
    (callback2 is no longer its entry). One frame is not enough: the code
    is injected while the game waits for VBlank, and runs in the frame
    after; reading its results, or injecting again, before then loses them."""
    entry = g.c.callback2()
    for _ in range(limit):
        g.m.run(1)
        if g.c.callback2() != entry:
            return
    raise RuntimeError("player %d: the injected code did not run in %d frames" % (g.i, limit))


def read_parties(g, restore):
    g.c.call_once(READ_PARTIES, base=CODE_BASE, defines={
        "OUT": hex(OUT), "RESTORE": hex(restore),
        "MON_SIZE": MON_SIZE,
        "MON_DATA_SPECIES": MON_DATA_SPECIES,
        "MON_DATA_HELD_ITEM": MON_DATA_HELD_ITEM,
    })
    run_injected(g)
    values = [g.c.r32(OUT + 4 * i) for i in range(10)]
    player = [(values[1], values[2]), (values[3], values[4])]
    enemy = [(values[6], values[7]), (values[8], values[9])]
    return values[0], player, values[5], enemy


def add_mon(g, species, item):
    restore = g.c.callback2()
    g.c.call_once(GIVE_MON, base=CODE_BASE, defines={
        "SPECIES": species, "ITEM": item, "RESTORE": hex(restore)
    })
    run_injected(g)


def setup_link(m, games):
    print("  -- TryTradeLinkup: real Cable Club link-up")
    for g in games:
        g.c.call_once(TRY_TRADE_LINKUP, base=CODE_BASE)
    m.run(40)

    leader = next((g for g in games if L4.status(g.c).get("master")), games[0])
    linked = all(L4.status(g.c).get("count") == 2 for g in games)
    check("two wired players discovered", linked,
          "; ".join(link_summary(g) for g in games))
    if not linked:
        return False

    # The leader answers the game's own prompts: first the Cable Club message
    # (Task_LinkupConfirmWhenReady), then "Is everyone ready?"
    # (Task_LinkupTryConfirmation). Each needs a new press of A, and the
    # second is drawn only some 250 frames after the first is dismissed:
    # holding A counts once, before it is there. So the leader taps A every
    # 30 frames until both games have each other's records and the link-up
    # has said success.
    def linked_up():
        return all(g.c.r8(g.c.sym["gReceivedRemoteLinkPlayers"]) and
                   g.c.r16(g.c.sym["gSpecialVar_Result"]) == LINKUP_SUCCESS for g in games)

    for f in range(2400):
        keys = [E.A if g.i == leader.i and f % 30 < 3 else 0 for g in games]
        m.run(1, keys)
        if linked_up():
            break
    m.run(30, [0, 0])

    received = all(g.c.r8(g.c.sym["gReceivedRemoteLinkPlayers"]) for g in games)
    results = [g.c.r16(g.c.sym["gSpecialVar_Result"]) for g in games]
    check("both games completed Cable Club link-up", received and
          all(v == LINKUP_SUCCESS for v in results),
          "results=%s; %s" % (results, "; ".join(link_summary(g) for g in games)))
    return received and all(v == LINKUP_SUCCESS for v in results)


def trade_menu_ready(m, games):
    target = m.sym.addr.get("CB2_TradeMenu", 0)
    enemy_count = m.sym.addr.get("gEnemyPartyCount", 0)
    if not target or not enemy_count:
        check("trade-menu symbols available", False,
              "CB2_TradeMenu=%s gEnemyPartyCount=%s" % (target, enemy_count))
        return False
    for _ in range(2400):
        if all(g.c.callback2() == (target | 1) and g.c.r8(enemy_count) == 2
               for g in games):
            return True
        m.run(1)
    check("both trade menus received the partner parties", False,
          "; ".join(link_summary(g) for g in games))
    return False


def complete_trade(m, games, slot, link_trade, menu, label):
    print("  -- %s: select party slot %d and confirm Trade" % (label, slot))
    if slot == 1:
        # In the trade grid, RIGHT moves from party slot 0 to slot 1.
        tap(m, [E.RIGHT, E.RIGHT])
    tap(m, [E.A, E.A])       # select the Pokémon
    tap(m, [E.DOWN, E.DOWN]) # Summary -> Trade
    tap(m, [E.A, E.A])       # accept Trade
    m.run(190)               # selection animation and the 120-frame prompt delay
    tap(m, [E.A, E.A])       # accept "Is this trade OK?" on both games

    seen_trade = [False, False]
    returned = False
    last_names = [None, None]
    # The evolution scene's messages ("What? CLAMPERL is evolving!", then the
    # congratulations) each wait for A: a game in it taps A every 30 frames
    # (B would cancel the evolution; nothing else is pressed, so the trade
    # menu, once back, is left alone).
    evolution = m.sym.addr.get("CB2_TradeEvolutionSceneUpdate", 0) | 1
    for sample in range(3600):  # 18,000 simulated frames, including save completion
        keys = [E.A if sample % 6 == 0 and g.c.callback2() == evolution else 0 for g in games]
        m.run(5, keys)
        names = [callback_name(g) for g in games]
        if names != last_names:
            print("    %s callback frame=%d %s" %
                  (label, (sample + 1) * 5, names))
            last_names = names
        for i, g in enumerate(games):
            if g.c.callback2() == (link_trade | 1):
                seen_trade[i] = True
        if all(seen_trade) and all(g.c.callback2() == (menu | 1) for g in games):
            returned = True
            break
        if sample and sample % 300 == 0:
            print("    %s progress frame=%d callbacks=%s transfers=%d" %
                  (label, (sample + 1) * 5, names, m.transfers()[0]))

    check("%s completed on both games and returned to the trade menu" % label,
          all(seen_trade) and returned,
          "seen_trade=%s returned=%s callbacks=%s" %
          (seen_trade, returned, [callback_name(g) for g in games]))
    return all(seen_trade) and returned


def main(rom, out):
    global fails
    os.makedirs(out, exist_ok=True)
    print("emerald Cable Club: two-player trade, held items, evolutions and saves")
    states, _ = L4.make_states(rom, out)
    m = E.Multi(rom, 2)
    for i in range(2):
        m.core(i).load_state(states[i])
    games = [OW.Game(m, i) for i in range(2)]
    m.run(10)
    where = OW.warp_all(m, games, ((10, 18), (11, 18)))
    check("both players are in the Emerald overworld",
          all(p[:2] == OW.LITTLEROOT for p in where), str(where))
    m.lib.m_bus_plug(0x3)
    m.attach()
    m.run(20)
    trade_lifecycle(m, games, out)
    print("emerald Cable Club trade  %s" %
          ("all checks passed" if not fails else "FAILURES"))
    return 1 if fails else 0


def trade_lifecycle(m, games, out, linked=None):
    """From two linked games in the overworld: the two parties, link-up,
    trade menu, both trades with their evolution and saves, ending in the
    trade menu. linked(m, games), if given, runs once the link is up.
    Returns False once a step has failed and the rest was skipped."""
    # Two healthy party members each: the first is deliberately trade-evolving
    # and carries a distinct held berry; the second prevents a last-mon trade.
    # Clamperl is in Emerald's Hoenn Dex, so it is legal before the National
    # Dex. Its Deep Sea Tooth/Scale is consumed by the game's native trade
    # evolution. The second trade checks that ordinary held berries transfer.
    for g, first_item, second_species, second_item in (
        (games[0], ITEM_DEEP_SEA_SCALE, 277, ITEM_ORAN_BERRY),
        (games[1], ITEM_DEEP_SEA_TOOTH, 280, ITEM_SITRUS_BERRY),
    ):
        add_mon(g, SPECIES_CLAMPERL, first_item)
        add_mon(g, second_species, second_item)

    # Cable Club's link-up advertises the first two selected party slots on
    # each Trainer Card. A fresh save has the zero-initialized four-slot array,
    # so seed the same 1-based ordering the normal party UI provides.
    order_ok = True
    for g in games:
        order_addr = g.c.sym.addr.get("gSelectedOrderFromParty", 0)
        if not order_addr:
            order_ok = False
        else:
            g.c.write(order_addr, bytes((1, 2, 0, 0)))
    check("fresh-save selected party order initialized", order_ok)
    if not order_ok:
        return False

    before_parties = [read_parties(g, g.c.callback2()) for g in games]
    check("each trainer has two live trade candidates",
          all(v[0] == 2 for v in before_parties), str(before_parties))
    check("Hoenn-Dex trade-evolution fixtures and held items are correct",
          before_parties[0][1] == [(SPECIES_CLAMPERL, ITEM_DEEP_SEA_SCALE),
                                   (277, ITEM_ORAN_BERRY)] and
          before_parties[1][1] == [(SPECIES_CLAMPERL, ITEM_DEEP_SEA_TOOTH),
                                   (280, ITEM_SITRUS_BERRY)],
          str([v[1] for v in before_parties]))
    if fails:
        print("  setup checks failed; refusing to start the trade")
        return False

    flash_before = [g.c.savedata() for g in games]
    if not setup_link(m, games):
        for g in games:
            g.c.shot(os.path.join(out, "cable-trade-linkup-player%d.png" % g.i))
        return False
    if linked:
        linked(m, games)

    print("  -- enter Emerald's own trade menu")
    for g in games:
        g.c.call_once(START_TRADE_MENU, base=CODE_BASE)
    if not trade_menu_ready(m, games):
        for g in games:
            g.c.shot(os.path.join(out, "cable-trade-menu-timeout-player%d.png" % g.i))
        return False

    parties = [read_parties(g, g.c.callback2()) for g in games]
    check("each trade menu has the correct partner party and held items",
          parties[0][2] == 2 and parties[1][2] == 2 and
          parties[0][3] == [(SPECIES_CLAMPERL, ITEM_DEEP_SEA_TOOTH),
                            (280, ITEM_SITRUS_BERRY)] and
          parties[1][3] == [(SPECIES_CLAMPERL, ITEM_DEEP_SEA_SCALE),
                            (277, ITEM_ORAN_BERRY)],
          str([v[3] for v in parties]))
    for g in games:
        g.c.shot(os.path.join(out, "cable-trade-menu-player%d.png" % g.i))

    link_trade = m.sym.addr.get("CB2_LinkTrade", 0)
    menu = m.sym.addr.get("CB2_TradeMenu", 0)
    if not link_trade or not menu:
        check("trade lifecycle symbols available", False)
        return False

    if not complete_trade(m, games, 0, link_trade, menu, "Clamperl trade evolution"):
        for g in games:
            g.c.shot(os.path.join(out, "cable-trade-evolution-timeout-player%d.png" % g.i))
        return False
    evolved = [read_parties(g, g.c.callback2()) for g in games]
    # The Deep Sea item moves with the traded Clamperl, then Emerald's own
    # EVO_TRADE_ITEM code consumes it while evolving the received Pokémon.
    check("player 0 receives Huntail after the partner's Deep Sea Tooth",
          evolved[0][1][0] == (SPECIES_HUNTAIL, 0), str(evolved[0][1]))
    check("player 1 receives Gorebyss after the partner's Deep Sea Scale",
          evolved[1][1][0] == (SPECIES_GOREBYSS, 0), str(evolved[1][1]))

    # A second ordinary trade proves that held items are transferred and
    # retained when they are not consumed by a trade evolution.
    if not complete_trade(m, games, 1, link_trade, menu, "held-berry trade"):
        for g in games:
            g.c.shot(os.path.join(out, "cable-trade-held-item-timeout-player%d.png" % g.i))
        return False
    results = [read_parties(g, g.c.callback2()) for g in games]
    check("player 0 receives Torchic holding the partner's Sitrus Berry",
          results[0][1][1] == (280, ITEM_SITRUS_BERRY), str(results[0][1]))
    check("player 1 receives Treecko holding the partner's Oran Berry",
          results[1][1][1] == (277, ITEM_ORAN_BERRY), str(results[1][1]))
    check("the two evolved Clamperl remain in their original party slots",
          results[0][1][0] == (SPECIES_HUNTAIL, 0) and
          results[1][1][0] == (SPECIES_GOREBYSS, 0),
          str([v[1] for v in results]))

    flash_after = [g.c.savedata() for g in games]
    check("both games completed a persistent full-save write",
          all(len(after) == 0x20000 and after != before
              for before, after in zip(flash_before, flash_after)),
          "save sizes=%s changed=%s" %
          ([len(x) for x in flash_after],
           [a != b for a, b in zip(flash_before, flash_after)]))
    for g in games:
        g.c.shot(os.path.join(out, "cable-trade-return-player%d.png" % g.i))

    return True


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("usage: cable_trade.py <emerald.gba> <out-dir>")
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
