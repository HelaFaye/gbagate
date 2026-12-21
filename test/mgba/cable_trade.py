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

OUT = E.FREE_EWRAM + 0x500
MON_SIZE = 100
MON_DATA_PERSONALITY = 0
MON_DATA_SPECIES = 11
MON_DATA_HELD_ITEM = 12
ITEM_ORAN_BERRY = 139
ITEM_SITRUS_BERRY = 142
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
    get_fn get = (get_fn)(SYM_GetMonData | 1);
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


def read_parties(g, restore):
    g.c.call_once(READ_PARTIES, defines={
        "OUT": hex(OUT), "RESTORE": hex(restore),
        "MON_SIZE": MON_SIZE,
        "MON_DATA_SPECIES": MON_DATA_SPECIES,
        "MON_DATA_HELD_ITEM": MON_DATA_HELD_ITEM,
    })
    g.m.run(1)
    values = [g.c.r32(OUT + 4 * i) for i in range(10)]
    player = [(values[1], values[2]), (values[3], values[4])]
    enemy = [(values[6], values[7]), (values[8], values[9])]
    return values[0], player, values[5], enemy


def add_mon(g, species, item):
    restore = g.c.callback2()
    g.c.call_once(GIVE_MON, defines={
        "SPECIES": species, "ITEM": item, "RESTORE": hex(restore)
    })
    g.m.run(1)


def setup_link(m, games):
    print("  -- TryTradeLinkup: real Cable Club link-up")
    for g in games:
        g.c.call_once(TRY_TRADE_LINKUP)
    m.run(40)

    leader = next((g for g in games if L4.status(g.c).get("master")), games[0])
    linked = all(L4.status(g.c).get("count") == 2 for g in games)
    check("two wired players discovered", linked,
          "; ".join(link_summary(g) for g in games))
    if not linked:
        return False

    # The master first displays a Cable Club confirmation message. Dismissing
    # that message moves its real task to Task_LinkupAwaitConfirmation.
    confirm_task = None
    for _ in range(900):
        m.run(1)
        confirm_task = task_named(leader, "Task_LinkupConfirmWhenReady")
        if confirm_task:
            break
        if leader.c.r8(leader.c.sym["gReceivedRemoteLinkPlayers"]):
            break
    if confirm_task:
        tap(m, [E.A if g.i == leader.i else 0 for g in games])
        await_task = None
        for _ in range(180):
            m.run(1)
            await_task = task_named(leader, "Task_LinkupAwaitConfirmation")
            if await_task:
                break
        if await_task:
            keys = [E.A if g.i == leader.i else 0 for g in games]
            m.run(1, keys)
            m.run(45, keys)
            m.run(2, [0, 0])

    for _ in range(1800):
        m.run(1)
        if all(g.c.r8(g.c.sym["gReceivedRemoteLinkPlayers"]) for g in games):
            break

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

    # Two healthy party members each: the first is deliberately trade-evolving
    # and carries a distinct held berry; the second prevents a last-mon trade.
    for g, first, second, held in (
        (games[0], 64, 277, ITEM_ORAN_BERRY),   # Kadabra -> Alakazam
        (games[1], 67, 280, ITEM_SITRUS_BERRY), # Machoke -> Machamp
    ):
        add_mon(g, first, held)
        add_mon(g, second, 0)

    before_parties = [read_parties(g, g.c.callback2()) for g in games]
    check("each trainer has two live trade candidates",
          all(v[0] == 2 for v in before_parties), str(before_parties))
    check("test fixture species and held items are correct",
          before_parties[0][1] == [(64, ITEM_ORAN_BERRY), (277, 0)] and
          before_parties[1][1] == [(67, ITEM_SITRUS_BERRY), (280, 0)],
          str([v[1] for v in before_parties]))
    if fails:
        print("  setup checks failed; refusing to start the trade")
        return 1

    flash_before = [g.c.savedata() for g in games]
    m.lib.m_bus_plug(0x3)
    m.attach()
    m.run(20)
    if not setup_link(m, games):
        for g in games:
            g.c.shot(os.path.join(out, "cable-trade-linkup-player%d.png" % g.i))
        return 1

    print("  -- enter Emerald's own trade menu")
    for g in games:
        g.c.call_once(START_TRADE_MENU)
    if not trade_menu_ready(m, games):
        for g in games:
            g.c.shot(os.path.join(out, "cable-trade-menu-timeout-player%d.png" % g.i))
        return 1

    parties = [read_parties(g, g.c.callback2()) for g in games]
    check("each trade menu has the remote party data",
          parties[0][2] == 2 and parties[1][2] == 2 and
          parties[0][3][0][0] == 67 and parties[1][3][0][0] == 64,
          str([v[3] for v in parties]))
    for g in games:
        g.c.shot(os.path.join(out, "cable-trade-menu-player%d.png" % g.i))

    print("  -- choose party slot 1 and the game's Trade action on both screens")
    tap(m, [E.A, E.A])       # select the first Pokémon
    tap(m, [E.DOWN, E.DOWN]) # Summary -> Trade
    tap(m, [E.A, E.A])       # accept Trade
    m.run(190)               # selected-mon animation and the game's 120-frame prompt delay
    tap(m, [E.A, E.A])       # accept "Is this trade OK?" on both games

    link_trade = m.sym.addr.get("CB2_LinkTrade", 0)
    menu = m.sym.addr.get("CB2_TradeMenu", 0)
    if not link_trade or not menu:
        check("trade lifecycle symbols available", False)
        return 1

    seen_trade = [False, False]
    returned = False
    last_names = [None, None]
    for sample in range(3600):  # 18,000 simulated frames, including save completion
        m.run(5)
        names = [callback_name(g) for g in games]
        if names != last_names:
            print("    trade callback frame=%d %s" %
                  ((sample + 1) * 5, names))
            last_names = names
        for i, g in enumerate(games):
            if g.c.callback2() == (link_trade | 1):
                seen_trade[i] = True
        if all(seen_trade) and all(g.c.callback2() == (menu | 1) for g in games):
            returned = True
            break
        if sample and sample % 300 == 0:
            print("    trade progress frame=%d callbacks=%s transfers=%d" %
                  ((sample + 1) * 5, names, m.transfers()[0]))

    check("both games executed Emerald's link-trade animation and returned to the trade menu",
          all(seen_trade) and returned,
          "seen_trade=%s returned=%s callbacks=%s" %
          (seen_trade, returned, [callback_name(g) for g in games]))

    results = [read_parties(g, g.c.callback2()) for g in games]
    # Emerald runs the standard trade-evolution path after the cable exchange:
    # Kadabra becomes Alakazam on the recipient, and Machoke becomes Machamp.
    check("player 0 received evolved Machamp with the partner's Sitrus Berry",
          results[0][1][0] == (68, ITEM_SITRUS_BERRY), str(results[0][1]))
    check("player 1 received evolved Alakazam with the partner's Oran Berry",
          results[1][1][0] == (65, ITEM_ORAN_BERRY), str(results[1][1]))
    check("the untraded second party slots remain intact",
          results[0][1][1] == (280, 0) and results[1][1][1] == (277, 0),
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

    print("emerald Cable Club trade  %s" %
          ("all checks passed" if not fails else "FAILURES"))
    return 1 if fails else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("usage: cable_trade.py <emerald.gba> <out-dir>")
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
