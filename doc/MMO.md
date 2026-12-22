# A shared overworld: plan

Where the memory agent (`doc/AGENT.md`) goes next, and the netcode a shared
Emerald overworld needs. This is the design and implementation record, in
order. The initial NovaBoot entry/residency experiment is proven in mGBA;
the native in-game MMO agent is now being integrated into that resident
payload. Later gameplay features remain planned. Each step is held to its
own mGBA, QEMU, CI and hardware evidence before the next is built on it.

## Feature-parity gate: Pokémon Emerald multiplayer first

The first product milestone is feature parity with the multiplayer facilities
that Pokémon Emerald already provides. A persistent MMO world, custom maps,
large crowds, account systems and other new online features are explicitly
secondary until this gate is met. We should extend the original game flows,
not replace their battle, trade, contest or minigame rules with server-side
reimplementations.

Emerald is the initial reference title because the current agent, symbols and
mGBA integration target its exact retail-compatible decompilation. The
baseline includes both transport modes; they are not interchangeable:

| Emerald feature | Game Link Cable | Wireless Adapter | Parity acceptance |
|---|---:|---:|---|
| Union Room presence, greetings/chat and Trainer Card viewing | No | Yes | Join, discover, list, greet/chat and inspect another trainer using the game's UI |
| Pokémon trade | 2 players | 2 players | Complete a real trade, including held items and trade evolutions; both saves agree |
| Single battle | 2 players | 2 players | Complete battle with matching state, result and return to play |
| Double battle | 2 players | 2 players | Complete doubles battle end-to-end |
| Multi Battle | 4 players | 4 players | Four games enter, exchange teams/roles, finish the battle and return consistently |
| Record mixing | 2–4 players | 2–4 players | Complete the game's record exchange and verify resulting save/record effects |
| Berry Crush | No | 2–5 players | Complete the minigame and verify synchronized result/reward |
| Pokéblock blending | 2–4 players | 2–4 players | Complete the cooperative timing/gameplay and verify resulting Pokéblocks |
| Link Contest | 2–4 players | 2–4 players | Complete the contest and verify judging/results; preserve Emerald's player-count rules |
| Wireless minigames | No | 2–5 players | Enumerate and complete each minigame exposed by Emerald's Wireless Club |

The player counts and transport matrix come from the Emerald manual's
"Transmission Compatibility Chart" (pp. 76–77). The Union Room is a separate
Wireless Adapter facility; the Cable Club's Direct Corner provides the
cable-based trade, battle and record-mixing paths. The implementation must
respect those distinctions rather than pretending every feature works over
every transport.

**Order of work and exit criteria**

1. **Stabilize the native agent and transport handoff.** The resident NovaBoot
   agent must coexist with the game's own RFU and Multi-Play sessions. The
   wired acceptance sequence is: agent owns an idle port; the game's
   `OpenLink` yields ownership and restores the game's serial callback;
   game-owned transfers proceed without agent interference; `CloseLink`
   restores agent ownership and transfers resume. Assert callback ownership,
   transfer counters, no duplicate/lost words and no mailbox overflow.
   Exercise RFU/Wireless ownership as a separate mode; wired coverage does
   not imply RFU coverage.
2. **Complete the two-player Cable Club paths first.** Bring the current
   experiments into the native-agent/board path. First complete a real trade
   and verify both parties' Pokémon, held items, trade evolutions and saves.
   Then complete a single battle, verify matching battle state and result,
   and return both games to play. A handshake, battle callback or menu entry
   is not completion.
3. **Expand battle coverage only after the two-player gate.** Complete
   two-player Double Battles, then four-player Multi Battles, including team
   exchange, battle completion and consistent return to play.
4. **Implement record mixing.** Exercise the original transfer and save
   update code with 2–4 peers; compare the resulting records and side effects.
5. **Implement cooperative activities.** Berry Crush, Pokéblock blending,
   Link Contests and every Emerald Wireless Club minigame, retaining their
   native game logic and required player counts.
6. **Complete Union Room social features.** Presence is already demonstrated
   in RFU emulation; finish greetings/Trainer Cards, chat, requests, and
   their associated UI and session lifecycle.
7. **Expand compatibility.** After Emerald parity, validate Ruby/Sapphire and
   FireRed/LeafGreen separately against their actual feature matrices. Do not
   infer support from Emerald or share symbol maps across revisions.

Keep the existing crowd, GB-Link and other broad regressions as regression
coverage, but do not prioritize new MMO scale/features while the native
handoff and original Emerald activities remain incomplete. Each feature needs
a repeatable multi-core mGBA regression against the exact game build, then
board-through-QEMU integration where the transport is involved, then physical
GBA/adapter testing for timing and RF behavior. A feature is not "parity"
merely because a menu opens, peers are discovered, or a protocol handshake
succeeds: the complete activity and its persistent effects must be checked.

### Parallel Cable Club diagnostics (21 December 2026)

The current feature-parity work now has separate diagnostics for trade and
battle startup. They are deliberately not acceptance gates yet.

`test/mgba/cable_trade.py` uses two fresh Emerald saves and the game's actual
`TryTradeLinkup`, trainer-card exchange, trade menu, trade link protocol,
trade animation, `TradeMons`, trade-evolution and full-save paths. Its first
trade exchanges two Hoenn-Dex Clamperl: one holds Deep Sea Scale and the other
Deep Sea Tooth, so Emerald must evolve the received Pokémon into Gorebyss and
Huntail and consume the evolution items. A second trade exchanges Treecko and
Torchic holding Oran and Sitrus Berries, checking that normal held items move
with their Pokémon and remain held. The test also checks the exchanged party
data and that each game's 128-KiB save flash changed after the save sequence.
The `gSelectedOrderFromParty` array is explicitly initialized because it is
zero on a fresh save but Cable Club link-up reads its first two entries when
building Trainer Cards. The standalone target is
`make mgba-emerald-trade`; CI runs it as a non-blocking diagnostic and
preserves its log/screenshots. Passing this test on the exact pinned build is
required before trade can be marked complete.

The existing `test/mgba/overworld_sync.py --battle` diagnostic now samples
each emulated frame during wired battle startup. It records both games'
main callback, link callback/status, link error flag, battle flags, remote
player state and Cable Club battle task state whenever one changes, plus a
five-second heartbeat. This is intended to capture a transient failure
callback before `CloseLink()` clears the live link status. It is diagnostic
instrumentation only: until both games enter `BattleMainCB2`, exchange turns,
finish with matching results and return to play, single-battle parity remains
incomplete.

These tests run independently of the native NovaBoot handoff regression.
Neither a Cable Club handshake nor a successful in-memory trade animation
alone establishes parity; the complete game flow and persistent effects must
pass.

**First exact-pin diagnostic result (21 December 2026).** CI run
[50768996021](https://github.com/HelaFaye/gbagate/actions/runs/50768996021)
built the pinned mGBA and Emerald targets, but `cable_trade.py` stopped
before link-up: its injected party reader named `GetMonData`, which is not
present in the pinned linker-symbol file. The file exports `GetMonData3`
(the three-argument alias matching the helper signature) and `GetMonData2`;
`cable_trade.py` now calls `GetMonData3` (commit
`ca27e14edff585a2b6f05d334e1d7dac294aa952`). The same run's battle trace
confirmed both `Task_StartWiredCableClubBattle` tasks were scheduled, then
both games entered `CB2_LinkError` and `CB2_PrintErrorMessage` without
reaching `BattleMainCB2`. The final transition snapshots show 1161 cable
transfers, zero sampled `gLinkErrorOccurred`/error status/queue counts, and
link status cleared; the root cause is still unknown. The diagnostic then
raised a `NameError` because its periodic heartbeat referenced an undefined
`callback_name`; commit `6360fbe3cd1befde4ae1edbfe9be54d2c7d0d6fa` changes
that formatter to the resolver already used for transition snapshots. The
updated diagnostics must be rerun; these failures are explicitly not feature
parity evidence.

**Battle setup follow-up (21 December 2026).** Source review found that the
manual two-player link setup in `overworld_sync.py --battle` exchanged link
player records but skipped the saved-roster operation that the game's real
`TryTradeLinkup` path performs before entering the Colosseum. The battle
reconnect runs `Task_WaitForLinkPlayerConnection`, which validates the new
pair against `SaveLinkPlayers` data through `DoesLinkPlayerCountMatchSaved`;
without that saved pair, the task can call `CB2_LinkError` even when the
serial exchange itself works. The diagnostic now calls Emerald's own
`SaveLinkPlayers(2)` on both cores and asserts the saved count and local
multiplayer IDs before triggering the battle task (commit
`92900361b47dd3be4a98c2997966a5977199a2d3`). This is a narrowly scoped
fixture correction supported by the game code; it still needs a CI rerun and
must not be reported as a battle pass until both games enter and complete the
battle lifecycle.

**Current gap assessment (21 December 2026)**

- Demonstrated: two-player Emerald Wireless Union Room discovery and avatar
  rendering; four-player Multi-Play link-player exchange; four-player shared
  overworld movement, map transitions and player-to-player dialog.
- Partial: the native-agent shared-overworld path passes the
  multi-core mGBA and QEMU-board regression on PR #8 head
  `3b03a3a0bfc310f236c88107de4b23fd56377666`, including player discovery,
  movement/collision, map transitions, delivery and serial-port ownership
  handoff. This validates the tested overworld/transport path, not full
  multiplayer feature parity. A two-player battle experiment exists in
  `test/mgba/overworld_sync.py`; it is not yet an accepted native-agent
  parity test. The latest push and PR diagnostics
  ([50751599728](https://github.com/HelaFaye/gbagate/actions/runs/50751599728),
  [50751608793](https://github.com/HelaFaye/gbagate/actions/runs/50751608793))
  now get past the held-key callback: both games clear
  `gLinkCallback` and schedule `Task_StartWiredCableClubBattle` (task 4,
  state 1). The close-link sequence nevertheless ends in
  `CB2_PrintErrorMessage` on both games before `BattleMainCB2`; neither
  enters the battle. Both have `gBattleTypeFlags=0x0A`, but the link state
  has been cleared by the timeout. The new read-only samples of
  `gLinkErrorOccurred`, `sLinkErrorBuffer.status`, error-queue counts and
  last send/receive queue counts all remain zero, while the cable-transfer
  count stops at 1161. These observations do not identify the cause. The
  wired-battle diagnostic remains non-blocking and is not a parity pass.
- Not yet demonstrated end-to-end: completed trade, double battle,
  four-player Multi Battle, record mixing, Berry Crush, Pokéblock blending,
  Link Contest, Wireless minigames, and complete Union Room social actions.
- Explicitly deferred: persistent MMO progression, custom maps, large-scale
  crowd features, cross-title shared instances and new server-owned gameplay.

The source references for the baseline are the
[Emerald instruction manual, transmission compatibility chart](https://www.videogamemanual.com/gba/Pokemon%20-%20Emerald%20Version%20%28USA%29.pdf#page=76)
and the [Generation III Cable Club feature summary](https://bulbapedia.bulbagarden.net/wiki/Pok%C3%A9mon_Cable_Club).
The manual is authoritative for the Emerald player-count/transport matrix;
the latter is a secondary feature description.

## mGBA source and patch ownership

All changes to mGBA emulator/library source code for this workstream belong
in [`HelaFaye/mgbAI`](https://github.com/HelaFaye/mgbAI), the maintained fork
of [`mgba-emu/mgba`](https://github.com/mgba-emu/mgba). This includes GBA
SIO/link behavior, core timing, scheduler behavior, and internal APIs needed
for validated link tests. GBAGate contains the adapter, test harnesses,
ctypes shims and CI orchestration; it must consume a pinned mgbAI commit
rather than grow a parallel mGBA patch set.

At inspection, mgbAI `master` was
`9d543a9851353771c5d8d8a54857d71fb0d9f67d`; upstream mGBA `master` was
`e86d28f1387a6b68c49a255e1b3edf56d9469b26`. The fork is two commits ahead
of upstream, with fork-only changes limited to contribution documentation.
However, current `master` is 60 commits ahead of the GBAGate-tested source pin
`d58ea8a86f30598fbf3958585de3d33028535072`. Those intervening commits include
mGBA core fixes across GBA BIOS/DMA/serialization, ARM, GB, video, scripting
and utility code; the changed-file comparison identifies no GBA SIO
implementation file. The older pin remains intentional for this qualification
pass. Review and test the newer baseline independently before advancing it.

The CI mGBA configure/build now produces both `mgba-headless` and the shared
`libmgba` from that exact pinned source. It installs the matching headers
and generated `mgba/flags.h`, then links both native ctypes shims against
that same install and verifies the actual runtime library path. The CMake
Release flags omit `-DNDEBUG` to preserve the internal structure layout
expected by `mgba_multi.c`. Local `make mgba-shim` still defaults to the
system library; set `MGBA_CPPFLAGS`, `MGBA_LDFLAGS` and `MGBA_LIBS` to
select an explicitly matched fork build. Native-shim and headless CI results
now use the same pinned source; neither qualifies the 60-commit-newer
`mgbAI/master` until that revision is promoted and tested.

## Independent GBA accuracy cross-check: SkAIEmu

SkAIEmu is an additional single-console reference for GBA CPU, PPU, memory,
I/O and timing observations. It is not currently a link-cable emulator and
does not replace the multi-core mGBA tests in this document.

The maintained fork is
[`HelaFaye/SkAIEmu` `dev` at `c993e1f3fd0bcea09fd53106eb174ac51be24f26`](https://github.com/HelaFaye/SkAIEmu/tree/c993e1f3fd0bcea09fd53106eb174ac51be24f26),
renamed from `HelaFaye/SkyEmu`. At this revision, in
`src/gba.h:2671-2696`, `gba_tick_sio()` is explicitly marked as a stub. It
counts down a simplified transfer and can raise the serial IRQ, but it does
not exchange serial data between emulator instances or implement GBA
Multi-Player bus behavior. The upstream
[Link Cable Emulation request](https://github.com/skylersaleh/SkyEmu/issues/44)
remains open. Do not use this revision to qualify Emerald cable trades,
battles, link-player exchange, four-player sessions, serial IRQ behavior or
physical cable timing.

The first CI attempt did not reach the smoke test: its SkAIEmu compile failed
because the CI configure explicitly disabled RetroAchievements, which also
removed `SE_RC_BUFFER_SIZE` and atlas declarations still consumed by
`main.c` through `retro_achievements.h`. The SkAIEmu build step is
non-blocking, so GitHub displayed a successful step conclusion while the
actual step outcome was failure; the dependent smoke test was correctly
skipped. CI now keeps the project's default RetroAchievements-enabled
configuration. No SkAIEmu smoke pass is claimed until a subsequent run
actually executes the HTTP checks.

SkAIEmu's documented headless HTTP control API can load a ROM, step a
controlled number of frames, read memory, accept inputs and return a
screenshot. The optional GBAGate CI prototype builds the pinned fork revision
and uses the generated Emerald ROM for a smoke test: verify the ROM header
through emulated memory, step 600 frames, and capture a 240x160 screenshot.
The test is non-blocking and uploads only logs/status/screenshot diagnostics.
It does not upload the generated ROM, save data or emulator binary.

**Security constraint:** SkAIEmu's current HTTP control server binds to
`0.0.0.0` and has no authentication. Run it only inside the disposable
GitHub Actions runner used by this smoke test; never expose it as a network
service or reuse it in a shared environment.

SkAIEmu's published accuracy comparison reports promising GBA CPU/PPU/timing
results, but those claims are not a substitute for our own repeatable
comparison against the pinned mGBA source build and, where relevant, physical
GBA observations. Start with stable behavioral checkpoints; do not require
exact pixel equality where emulator rendering pipelines differ. Keep mGBA as
the multi-core cable/link authority until SkAIEmu's serial bus, clocking,
master/slave behavior, interrupt delivery and multi-instance synchronization
are implemented and independently validated.

## 1. The agent inside a running game

The standalone memory agent still runs by itself when sent with no
cartridge. The MMO agent has a different job: it must live beside an already
running Emerald cartridge, while yielding the serial port back to Emerald
when the game's own link or Wireless Adapter session is active.

**Boot.** GBATEK ("Multiboot Slave with Cartridge"): a GBA with a
cartridge in enters multiboot instead of the game if SELECT and START are held
at power-on. So the player holds them, the board sends the agent, and the
cartridge is already there to read: the agent checks its header (game code,
version, header checksum) against a map it has. No cartridge goes in or out
with the power on.

**Surviving the game's own start.** The agent cannot simply jump to the
ROM's entry and expect to be there afterwards:

- The game's start-up resets RAM and I/O through the BIOS's RegisterRamReset
  (or its own clearing). GBATEK: that clears all of EWRAM and IWRAM *except*
  `0x03007E00`–`0x03007FFF`, resets the SIO registers if asked, and always
  blanks the screen.
- It then installs its own interrupt handler at `0x03007FFC` (the BIOS
  forwards every IRQ through that pointer, in ARM state, with
  `0x03007F00`–`0x03007F9F` as the IRQ stack; GBATEK "BIOS Interrupt
  handling").

So hooking `0x03007FFC` before the jump is overwritten by the game, and the
agent's code anywhere in RAM may be erased. What survives is a per-game
question, answered from the map:

1. Where to live: a region that game's start-up does not clear and its code
   never uses. The 512 bytes at `0x03007E00` survive every reset but hold
   the BIOS's stacks and the IRQ vector, so at most a few words there.
2. When to take hold: after the game's start-up, not before. The map names a
   point the game reaches once it is running (its main loop, its own IRQ
   table in RAM); the agent patches the game's RAM-resident IRQ dispatch
   there, so the game's handler stays the handler and calls ours.
3. How to get there: run the game's start-up ourselves up to that point, or
   start the game normally and have the board re-send a small agent through
   the game's own link code. Which one works is the first experiment of
   step 1, on the emulator with the game's real start-up code.

**Sharing the serial port.** The game uses SIO itself for link play. The
agent serves only while the game's link is idle (the game's link state
variable, from the map) and hands the port back with SIOCNT restored, so a
link battle started through the agent uses the game's own link code
untouched.

**Timing.** Work is done in VBlank, a bounded number of words per frame, so
the game never drops a frame. The agent already uses GBATEK's SO ready
handshake (`doc/AGENT.md`): when an interrupt or the game delays it, the
board waits for it, instead of clocking a word it would lose. The emulator
gains a VBlank IRQ and a scripted "game" loop to prove the budget.

## 2. Per-game maps

A map names what the agent may touch in one exact ROM: addresses of
variables and functions, the free IWRAM and EWRAM, the IRQ table. For
Emerald it comes from pret's `pokeemerald`, whose build is byte-identical to
the retail ROM, so its linker symbol file gives real addresses. The map is
generated from that file by a tool, checked against the ROM's game code and
checksum at boot, and kept as a small table on the board. Nothing in it is
typed by hand.

The first symbols needed:

| what | for |
|---|---|
| the main callbacks (`gMain`) | knowing which screen the game is on; starting a battle, a warp, a script |
| the player's object event and position | sending our steps |
| the object event table | drawing other players with the game's own sprites |
| the map header and backup map buffer | loading a custom map built from existing tilesets |
| the script engine entry | dialog and events, run the game's own way |
| the save blocks | the trainer card, the party, for the server |
| the link state | knowing when the serial port is the game's |

Functions are called through `CALL` with the arguments the map's signature
says. Every write goes through the map, so a wrong ROM is refused and not
corrupted.

## 3. What the game does, what the server does

The game does everything it already knows how to do: walking, drawing,
menus, dialog, battles. The server decides what is shared: who is where, who
may talk to whom, what map an instance is. The board is the go-between.

| feature | how |
|---|---|
| other players walking | each is an object event using a player sprite; their steps arrive as movement actions the game animates itself |
| entering buildings | a warp; the server moves the player to that map's instance, and the players shown change |
| dialog | the game's script engine, with text the server sends |
| trainer cards | each player's card is read from their save at join; the game's own card screen shows a fetched one |
| battles | the server pairs two players and relays their link exactly as Link: Online does; the agent starts the link battle from the overworld instead of the Cable Club |
| trades | the same, with the trade screen |
| custom maps | layouts built from tiles the game already has: the server sends metatile ids and collision, the agent writes them to the map buffer |

The game's own limits are the design's limits. It has a fixed number of
object event slots, shared with NPCs, so a screen shows only some of the
players near you: the server picks the nearest. A map's size is bounded by
the backup map buffer.

## 4. Netcode

Movement in Gen 3 is on a tile grid, in whole steps: a walk is 16 frames, a
run 8, a bike 4. So players are synced as steps, not as continuous vectors,
and a step is tiny:

```
step: player id (2) | x, y (2 + 2) | facing + movement kind (1) | tick (1)
```

**Authority.** The server owns positions. A player's own step happens at
once on their GBA (the game does it); the board sends it, and the server
checks it against the map's collision. A refused step snaps the player back,
which in normal play never happens, so it costs nothing to the honest player
and stops a patched one.

**Showing others: a short delay, not prediction.** Each remote player's
steps are played back about one step late from a small queue. Steps are
discrete, so there is nothing to extrapolate; a late step only shifts the
animation. If the queue grows past two steps (a stall, then a burst), the
next ones play at run speed until it catches up, and past a limit the player
is placed directly. This is what keeps a 300 ms phone connection looking
smooth.

**Frame boundaries across map changes.** The board-to-agent stream is a
word-at-a-time transport, but each MMO message remains atomic on the wire.
When the agent reports a new map, the relay discards unsent commands from the
old map and queues fresh figures for the new one. If an encoded frame has
already begun, the relay completes its checksum before sending idle or a
new-map command. The relay keeps its live cumulative sent counter: the agent's
acknowledgment is sampled before its eight-word state message crosses the
link, so other frames may start or finish while that report is in flight.
Only selected frames increment sent; unsent queue entries are discarded, and
`MMO_PLACE` remains outside the credit count. The agent filters stale spawns
by map identity and clears its command mailbox on the map change. This
prevents a map transition from inserting `MMO_IDLE` where a checksum belongs
and desynchronizing the frame decoder. The deterministic host regression is
`test_map_change_mid_frame` in `test/test_mmo.c`, part of `make`.

**Two channels.**

| channel | carries | delivery |
|---|---|---|
| state | steps, presence | unreliable: only the newest matters; each packet acks the last few by bitfield, and a lost step is repaired by the next snapshot |
| commands | chat, interact, battle and trade requests, trainer card fetches, warps, map data | reliable, in order, resent on the RTO the Celio client already uses |

Both go over UDP where the network allows, over a WebSocket where it does
not. Over a WebSocket the state channel is still reliable underneath, so the
server sends only the newest state per player and drops what a slow socket
has not taken.

**Interest management.** The world is cut into chunks a screen across
(15 × 10 tiles); a player hears the players in their chunk and the eight
around it. Buildings are their own maps and so their own areas. A server tick
(20 per second) sends each player only what changed in their area since the
last snapshot they acknowledged.

**Chunk and map loading.** Map data is sent by the command channel ahead of
need: the chunks around a player, and a building's layout when they step on
its door. It is small: two bytes a metatile, so a 64 × 64 map is 8 KiB, sent
once and cached on the board.

**Scale.** At hundreds of players per server the cost is the fan-out, not
the CPU. A player who sees ten others walking receives about ten 8-byte steps
every quarter second: about 300 bytes a second, plus headers. Per area, the
server's work is linear in who is in it, and areas are independent, so a
server shards by map.

**Latency, measured.** The harness that drives two boards through the real
Celio server under delay, jitter and stalls (`test_celio_latency.mjs`) is
how this netcode will be tested too: a scripted crowd of simulated boards
against the server, each on its own bad line.

## Tested on mGBA (Emerald)

`make mgba-emerald EMERALD_ROM=...` runs `test/mgba/union_room.py`. It
uses Ubuntu's libmgba and the user's own ROM, which must be the build pret's
pokeemerald matches; nothing derived from it is committed. Addresses come
from pret's symbols. It shows, from power-on:

- **The game's own warp works from injected code.** A Thumb routine runs once
  as `gMain.callback2`, calls `SetWarpDestination` and `DoWarp`, and hands
  back to `CB2_Overworld`.
- **The Union Room needs a Wireless Adapter.** Its on-resume script runs
  `RunUnionRoom`, which ends in "Communication error" with none.
- **The RAM map header can be redirected.** The game copies the header from
  ROM into `gMapHeader`, then runs the room's scripts from that copy a few
  frames later (`ResumeMap`). Pointing `mapScripts` at an empty table on the
  frame of the copy gives a quiet room. The same window serves `events` (who
  stands in the room) and `mapLayout`. The copy happens twice during a warp,
  so the write must follow it, not lead it.

**A Wireless Adapter on mGBA.** Our firmware's Wireless Adapter mode
(0x07), unchanged, in the GB-Link simulator, plugged into mGBA's link port:
- **The cable** is shared memory (`test/gblink_sim/rfu_wire.h`):
  - On the simulator's side, `sim_rfu_wire.c` implements the same
    adapter-side driver as `sim_rfu.c` (`GBLINK_RFU_WIRE=<file>` selects it).
  - On the game's side, an mGBA serial driver in `test/mgba/mgba_shim.c`
    plays the GBA's serial hardware. Transfers the game clocks (GBATEK:
    Normal 32-bit, 2 MHz) take the adapter's staged word, the serial IRQ is
    raised, SIOCNT bit 2 shows the adapter's SI, and the reset pulse on SD is
    read from RCNT.
- **Pacing.** The adapter is firmware with real-time waits, so the emulator
  is paced to real time. An mGBA timing event every 256 cycles brings the
  wires up to date and waits for the wall clock.
- **One player** (`rfu_union.py`): the real `RunUnionRoom` runs with no
  error. The game logs in and alternates hosting (0x19/0x1A) with searching
  (0x1C-0x1E). The wire shows no unstaged or late words.
- **Two players** (`rfu_union2.py`): two mGBA processes, each on its own
  simulator, with the 64-byte radio stream relayed between the adapters.
  - Every scan finds the other adapter.
  - Each room lists the other trainer among its players.
  - Each field draws the other with the sprite the game's own table
    (`sUnionRoomObjGfxIds`) gives their gender and trainer ID.

  This is the real Union Room, two players together, on our adapter
  emulation.

**Four on one cable** (`link4.py`, `mgba_multi.c`): four mGBA cores in
lockstep (1,024-cycle quanta, one thread each) on a modelled Multi-Player
cable, as GBATEK gives it:
- SI/SD terminals and IDs;
- the parent's Start;
- every unit's SIOMLT_SEND latched in turn;
- SIOMULTI0-3 the same on all at the end;
- mGBA's cycle counts per transfer.

For live diagnostics, set `GBAGATE_MGBA_TRACE=1`. The native harness then
prints an aggregate heartbeat from the shared timing barrier every 16,384
quanta (about one emulated second): all four frame counters, cumulative and
per-interval cable transfers, the shared quantum and its delta, and elapsed
wall time. Because the record is emitted while the cores are still running,
it remains visible during a long `m_run()` rather than only after its worker
threads have joined. Initialization traces remain available as well.

Four new games, each with its own trainer, call the game's own `OpenLink()`.
Every game sees four players, and only the parent is master. After the
parent's `CheckShouldAdvanceLinkState()`, every game holds the same four
trainer IDs in link order, with no link errors. This is the ground truth for
the board's 4-player relay.

**Four players in one overworld** (`overworld_sync.py`, step 3 of the order
below): four Emeralds warped into Littleroot Town, each walking a scripted
route with emulated controls (steps, turns in place, bumps into walls and
each other). On every game an agent stand-in runs as a game Task:
`CreateTask` puts it in the game's own `RunTasks`, called every frame. It
reads a mailbox and acts with the game's own functions:
- `SpawnSpecialObjectEventParameterized` draws each other player as Brendan
  or May;
- `ObjectEventSetHeldMovement` walks or turns them, one step after another;
- `RemoveObjectEvent` takes them away.

A server stand-in reads each player's map, tile, facing and elevation every
frame and queues their steps for the others.
- **While walking:** every figure stays within one step of its player.
- **Once everyone stops:** every figure, on every game, stands on its
  player's tile facing the same way, drawn and on screen where the two
  positions say.
- **Screens:** the four screens show the same four trainers in the same
  places.

**In and out of a building.** By Professor Birch's lab:
- player 0 goes in: gone from the three screens outside, and alone inside;
- player 1 follows: the two inside see each other in place, and the two
  outside see neither;
- player 0 walks about inside, and player 1 sees it;
- player 0 goes back out: seen again outside at the door, and gone from
  player 1's lab.

A warp clears a game's object events, so the server forgets what that game
was showing when its map changes, and every map is quieted as it loads.

**Talking to another player.** Player 2 turns to face player 3's figure and
presses A. The server answers with a script that the game's own engine
runs, started with `ScriptContext_SetupScript` (lockall, message,
waitmessage, waitbuttonpress, closemessage, releaseall, end). Its text is
player 3's own name, from their save, and a line. Checked:
- the message box says it (`gStringVar4`), and player 2's controls are
  locked;
- player 3 keeps walking meanwhile: talking holds up only the one reading;
- A closes the box, the script is done, the controls come back, and
  player 2 walks again.

A figure has no script of its own (it is not from a map template), so
pressing A at one does nothing in the game itself. In the test, the server
stand-in sees the A press and that player 2 is facing the figure. On the
board, the agent checks the same two things: the press, and a figure on
the tile ahead.

**A battle between two players, in progress** (`overworld_sync.py
--battle`). The session's place is the overworld: two players in Littleroot
start a link battle where they stand, with no trip to the Cable Club. Each
is given a starter with `ScriptGiveMon`. Their games link on a cable between
just the two of them (`m_bus_plug`), with the game's own `OpenLink` and
link-player exchange (both pass), then `StartSendingKeysToLink`, as the
Club does. Then the Club's own `Task_StartWiredCableClubBattle` is meant to
start the battle. It does not yet: once keys go over the cable, the
game's `HandleLinkConnection` skips every callback in a frame where nothing
arrived, and in the harness that is every frame. Next: find whether the
modelled cable falls short of the key-exchange timing, or the Club does
more set-up before this point. Once it runs, the test checks:
- each game fights the other's real Pokémon;
- both games see the same HP, change by change;
- one wins and one loses;
- both come back to the same overworld spot.

**Other players are solid** (decided December 2026). As object events
they already block the player, as the game's own NPCs do; a player standing
on a doormat blocks the door, and a crowd can wall a corridor off (the
tests' players step off the mat). What the game cannot see is a race: a
figure is drawn about a step late, so two players can step onto the same
free tile at once, each game seeing it empty. The server settles it
(Netcode, "Authority"; "Collisions" under Through the emulated adapter).

What it took:
- **Not `gMain.callback2`.** The overworld's input (`CB1_Overworld`) only
  runs while callback2 *is* `CB2_Overworld`, so a hook there freezes the
  player. A Task is the right place.
- **The intro's step-on triggers.** Littleroot's coord events move a
  new-game player. They are dropped in the RAM header's copy of the events
  as the warp lands; the doors stay, for buildings.
- **The EWRAM past pokeemerald's data is 4 KB** (`0x0203F000`–`0x0203FFFF`).
  Past it is a mirror of `0x02000000`, the game's heap, which overwrites
  anything put there.

Next on mGBA:
- **Talking, trading and battling** in the room. Each starts a link session
  over the same adapters.
- **More than two players.** The firmware tracks up to 4 remote peers, and a
  room holds 5.
- **A custom room** loaded through the header window and the IRQ-table hook.
- **The ROM-patch route,** for a modded copy.

## Through the emulated adapter

The board now does its own part. Before, the test script sat between the
games, reading one game's RAM and writing the others' agent mailboxes. Now
the in-game agent talks to the board over link words, and the board talks
to the server:

```
Emerald (agent)  --link words-->  board: Link: NovaBoot  --mmo_net-->  server
                 <--commands----  src/mmo_relay.c          <--players--
```

- **Link words** (`src/mmo_link.h`): frames of 16-bit words, one word each
  way per link transfer, as Multi-Play moves them, with a checksum. 0xFFFF
  is never sent, since on the bus it means an empty slot.
  - The agent sends `MMO_STATE`: its player, plus how many commands it has
    received and how many mailbox slots are free.
  - The board sends the commands the agent already runs: `MMO_SPAWN` (for
    one map), `MMO_MOVE` and `MMO_REMOVE`; and `MMO_PLACE`, its own player
    put back after a refused step (Collisions, below).
- **The relay** (`src/mmo_relay.c`) is the server stand-in's logic, moved
  to the board, as section 3 says. It spawns a figure when a player arrives
  on this map, walks it a step at a time, turns it in place, places it
  again after a stall or a warp, and removes it when the player leaves.
  - Credits: it sends no more commands than the agent has room for.
  - On this board's own change of map, it starts the figures again.
  - A queue that overflows marks the players who lost a step, and they are
    placed again when there is room.
- **Board to server** (`src/mmo_net.h`): SLIP frames with a CRC.
  - Board to server: `MN_HELLO`, and `MN_STATE` on every change.
  - Server to board: `MN_WELCOME` (a player id), `MN_PLAYER` for the
    players on this board's map, `MN_GONE`, and `MN_PLACE` (a refused step).
  - Interest is the map; chunks come when maps get crowded.
- **The mode:** Link: NovaBoot (a working name) in the Link chooser. It is offered only
  where the board has a way to the server (`HW_CAP_SERVER`). The hybrid
  emulator image uses its UART2 tunnel, marked as a stand-in. Ordinary hardware
  requires both a saved Wi-Fi station and a separate raw MMO WebSocket URL in
  `wifi.txt` (`mmo = wss://host/path`) or the setup page; this is separate from
  the Celio Socket.IO URL.

Tested:
- `test_mmo` (host), against a model agent with the real agent's contract:
  - the framing at both layers;
  - arrivals, walks, turns, jumps, departures and changes of map;
  - credits under pressure (twelve fast steps on a fast link);
  - fifteen players walking at once through a link of one word a frame.
  - Each fails when what it covers is broken.
- `qemu/test_mmo_adapter.py`: two touch carriers, each the hybrid image
  with its own firmware and drivers on qemu_esp32, each in Link: NovaBoot
  (reached by touch). Each has a model GBA on its link, through one server
  (`qemu/mmo_server.py`):
  - each sees the other where they stand, facing their way;
  - a walk is followed at most a step behind and ends on the walker's
    tile;
  - going indoors removes the figure, and coming back out shows it again;
  - no mailbox overflow, no bad frame at either end, no word resent.
  - With the server's departures removed, it fails.
  - This fixture attaches its model GBA over UART1; qemu_esp32 does not model
    a GBA peer on the multiboot SPI pins. Its test-only build sets
    `GBAGATE_MODEL_GBA_TEST=1`, which logs and bypasses the physical `mb_send()`
    step. These checks cover mode entry, the UART link bridge, relay and server;
    they do **not** validate NovaBoot image delivery or BIOS acceptance. The
    ordinary hardware build does not enable this option.
- `test/mgba/novaboot_adapter.py`: the same with Emeralds. The agent
  (`test/mgba/mmo_agent.py`) is a game Task speaking the link words over
  the GBA's own serial port, and the players walk overworld_sync.py's
  routes. It needs the ROM
  (`EMERALD_ROM=... make mgba-novaboot`, `PLAYERS=4` for four). First run
  8 December 2026, qemu_esp32 c9c2477: all checks pass with two and with
  four Emeralds in Littleroot, each through its own board (every game shows
  every other player in place and facing their way, at most a step behind
  while walking; no overflow, bad frame or resend; 2419 words a board).
  The same day, with the agent's own SIO driver: all checks pass again,
  every transfer one interrupt in the agent, no word dropped.
  **Messages lost in the tunnel (14 December 2026).** Under CPU load the
  four-player run sometimes failed "every game shows every other player":
  one server message sat in a board's UART2 RX FIFO (the tunnel stand-in)
  while the others got theirs, once for 900 s. The cause is QEMU's UART
  model, not gbagate. When the receive timeout fires, ESP-IDF's handler
  reads the FIFO. Bytes that arrive meanwhile re-arm the timeout, and it
  fires again before the handler's INT_CLR. INT_CLR then cleared both, and
  the bytes, below the full threshold, waited for more. qemu_esp32 patch
  0042 arms the timeout again when INT_CLR leaves bytes in the FIFO; its
  QTest fails without the patch. `qemu/accurate.sh` pins qemu_esp32
  e8d0ea7 (`claude/determined-cray-ubv8bw`), which has it. The tests now
  count it: each board's stats line
  gives `net_in` (whole messages from the server) and `net_bad` (frames
  dropped), and the server counts what it `told` each board.
  `test_mmo_adapter.py` and `novaboot_adapter.py` check that every board
  took every message sent to it and dropped none. With the server losing
  one message on purpose, the check fails (taken 12 of 13). With patch
  0042 (local build): the model-GBA test passes, and so do four Emeralds
  (7122 words a board; the server sent 143 messages, every one taken). A
  four-player run under four extra busy loops did not finish within 25
  minutes on this session's 4 cores, so the fix is shown by the QTest and
  by unloaded runs, not by a loaded one.

**The agent's SIO driver.** The agent is a Multi-Play child (slot 1) on
the board's cable; the board is the parent (slot 0) and clocks every
transfer. GBATEK, SIO Multi-Player Mode: the unit whose SI is low is the
parent, and the board as parent holds its SO, the GBA's SI, high. The
parent "blindly sends data regardless of whether childs have already
processed old data/supplied new data", so the board keeps the pace: the
PHY (`port/esp32s3/gba_link_esp32s3.c`, the gate client as parent, set by
`gba_link_gate_parent()` on entering the mode) starts a transfer once the
relay has staged its next word, SD reads high (every unit ready: a GBA not
in Multi-Play does not drive it) and `NOVABOOT_LINK_PERIOD_US` has passed
since the last, twelve a frame; a transfer no child answered (FFFFh) is
not passed on, and the same word goes again. Until 9 December 2026 the
firmware left the gate a child here, and the GBA would have come up as the
parent: the tests' cable had the board as parent, which is how this was
missed. The board as parent is not yet run on a board or on qemu_esp32's
pins. The agent's serial interrupt handler takes the board's word from
SIOMULTI0 into a 128-word ring and loads its next word, or idle, into
SIOMLT_SEND; framing and the mailbox stay at frame time, in the task.
Emerald installs its own `SerialCB` as the serial callback at boot and
never removes it; it parks its link by turning the serial interrupt off.
So the port is the game's while its cable link is open (`sLinkOpen`) or it
runs the wireless adapter (`gWirelessCommType`), and the agent's otherwise.
The agent claims it (Multi-Play, interrupt on, its handler as the callback);
if the game opens its link, the handler gives the callback back to
`SerialCB` on the first interrupt and passes that interrupt on. Checked
with the game's own `OpenLink` and `CloseLink`: the port goes to the game
and comes back, and the agent's transfers resume. Each check fails when
the agent never enables its interrupt, or never gives the port back.
While the game holds the port, the board's words to the agent are lost;
the board does not yet know the game took it.

Stand-ins, said as such:
- The cable: each mGBA core is alone on its own cable under an outside
  parent (`test/mgba/mgba_multi.c`, external-parent mode). Each transfer
  latches the GBA's SIOMLT_SEND and sends it to the board through the
  board's bridge, carries the word the board answered the transfer before
  (the parent's word goes first, so it cannot answer this one), and
  completes with mGBA's own cycle count and the serial interrupt. A GBA not
  in Multi-Play is not passed to the board. The script keeps the board's
  pace, twelve transfers a frame.
- The server tunnel is a UART. A board's own network, WiFi as Link: Online
  has, is to come, and until then no real board offers the mode.

**Collisions.** The server owns positions. A step onto a tile another
player holds, on the same map and at an elevation the game would call a
collision (equal, or either 0 or 15: `AreElevationsCompatible`), is
refused: it is not passed on, and that board is sent `MN_PLACE` with the
tile the server has. The relay sends it on as `MMO_PLACE`, ahead of the
queued commands and outside the mailbox's credits; only the newest one is
kept. Once its player stands still (the game's own test,
`gPlayerAvatar.tileTransitionState`), the agent puts the player back with
`MovePlayerToMapCoords` and moves the camera and map with
`MoveCameraAndRedrawMap`. Until the board reports its player back on that
tile, every step it reports is refused the same way, so a refused player
cannot walk on past the one it bumped into. A warp is not checked: the
server has no map data yet, nor any collision but players'.

Tested: `test_mmo` (the place goes ahead of a full queue, outside the
credits, the newest of two, not for another map); `test_mmo_adapter.py`
(both model players onto one tile at once: one refused and put back, each
sees the other in place; at elevations 3 and 4 both stand);
`novaboot_adapter.py` (two Emeralds step onto the tile between them in the
same frame: the server takes one, the other game puts its player back, its
camera and map with it, and each shows the other where they are). Each
fails with the relay holding the place behind the queue, the server's
check off, or the agent ignoring the place: without it both Emeralds'
players end on one tile.

Found on the way: each link transfer through QEMU's TCP serial sockets
took 25-50 ms. Nagle's algorithm met delayed ACKs, and the UART transport
waited out a 20 ms read for every packet. With `nodelay` and reads that
take what has arrived, a transfer takes about 4 ms (`qemu/mmo_adapter.py`,
`port/esp32s3/transport_uart.c`).

## Two ways to carry other players

**Object events, driven by the agent** (tested: `overworld_sync.py`). The
agent spawns each nearby player as an object event and plays their steps
as held movements. Each step is a small packet, and nothing in the game's
own link code is involved, so it works on any map, at any distance, with
any number of players the object table can hold.

**The game's own link protocol, changed in RAM by the loader.** Emerald
already moves linked players in a shared room: in the Cable Club rooms the
games exchange their keys every frame over the link (`gLinkPlayerObjectEvents`,
the link field's key exchange), and every game moves every player's
avatar from the same keys. The loader can patch that code where it runs,
in RAM:
- let it run on overworld maps, not only in the Cable Club rooms;
- carry steps instead of raw keys, so a slow player does not hold up the
  others;
- leave the transport as it is: the board relays it as Link: Online does.

That reuses the game's own drawing, collision and facing for linked
players, and the link battle and trade paths that start from them. Both
routes draw with the same object events, so the step stream, the server
and the checks in `overworld_sync.py` carry over.

**Custom worlds need chunk preloading either way.** A map that is not in
the ROM has no layout for the game to load. The board sends its metatiles
and collision ahead of the player, chunk by chunk (Netcode, above), and
the loader writes them into the map buffer before the player can see
them.

## Raising the player limit: gba-mmo, and two tiers in Emerald

**What gba-mmo is** (maciel310/gba-mmo, GB-Link/gba-mmo at 7b7e69e;
maciel310/gba-mmo-server is archived into the former; all GPL-3.0, as
gbagate is). A homebrew GBA game with its own engine and world, multibooted
over the cable, and a Node server. The GBA is a Normal-mode 32-bit SIO child.
Each server message is a `0xBEEF`+length word, a nanopb `ServerUpdate` and a
`0xDEADBEEF` terminator into a 512-byte buffer. The GBA answers with a
`PlayerStatus` (position, facing, interaction) of under 30 bytes. Other
players, NPCs, trees and chests are all `WorldObject`s: an id, x, y, a sprite
and a size, drawn as plain sprites.

How it scales, from `server/index.mjs` and `server/update_cap.mjs`:
- a 5 Hz tick;
- every object on the player's map re-sent in full every tick, with removed
  ids listed so the GBA can free them;
- the encoded update capped at 508 bytes, the GBA's buffer: past it,
  removed ids and then objects are dropped from the end of the list, so
  beyond roughly 25-30 objects on one map, who disappears is arbitrary;
- no interest management beyond the map, and no priority by distance.

**What we take from it.**
- Other players can be drawn as plain sprites, which the game does not
  otherwise know about. That is how Emerald goes past its object events
  (below).
- Object ids are reused, and their removal is announced.
- Login is a stored token; the server owns warps (its teleporters).

**What we do not take.**
- Re-sending the whole map every tick, and truncating by bytes. This design
  sends steps, prioritises the nearest, and tells the GBA only what changed
  (Netcode).
- Its engine. gba-mmo is not Emerald and cannot run inside it; what carries
  over is the shape of the server, not code.

**Two tiers, measured in Emerald** (`test/mgba/crowd_capacity.py`, in
`make mgba-emerald`). In Littleroot Town, quieted:

| tier | what it is | how many | what it can do |
|---|---|---|---|
| 1. object events | `SpawnSpecialObjectEventParameterized`, as `overworld_sync.py` | **15** (16 slots, the player holds one; a map's NPCs take more) | walk, face, collide, be talked to, start a battle or trade |
| 2. sprite-only figures | `CreateObjectGraphicsSprite` with the same graphics, `coordOffsetEnabled` set so the camera scrolls them | **44 more**, until the game's 64 sprites are all in use | be seen, and animate; the agent moves them itself |

That is **59 other players** on one screen. The game keeps every frame (60
counted in 60), the player still walks among them, and a sprite-only figure
stays where it stands in the world: it is drawn 48 px higher after the player
walks 48 px down. The hardware draws every figure that is on screen (OBJ
entries in OAM against `gOamLimit`, 64 in the overworld). What runs out is
sprites, not OAM or tile VRAM.

So the agent shows the nearest 15 or so as object events, the ones you can
interact with, and the next ones as figures. A figure is promoted to an
object event when it comes near or a slot frees, and demoted when it leaves.

Still to do:
- **Headroom.** Weather, field effects (grass, footprints, the surf blob) and
  menus take sprites too. Leave some, perhaps ten, and count what a map
  actually uses before choosing the figure budget.
- **Depth.** A figure is drawn over a roof. It needs the BG priority and
  subpriority by y that object events get (the object event code's own
  priority update, or the same arithmetic in the agent).
- **Walking.** The agent plays a figure's step: `StartSpriteAnim` for the
  direction and 16 frames of x/y (8 running, 4 on a bike), as the game moves
  an object event.
- **The link.** At walking pace, 15 players are about one step a frame,
  which a word a frame carries (`test_mmo`). 59 are about four. Figures can
  take a cheaper message than tier 1 -- a 1-byte index and 2 bits of
  direction, or position snapshots every few frames -- or the agent takes
  more words a frame. The scale test below chose the latter: twelve
  transfers a frame carry 15 figures at walking pace.

## How many players in sight: the scale test

Once the player limit is raised and the link protocol changed, the question
is how many players can be within each other's draw/sync distance before
something gives. Three places can give first, and each needs its own bench:

| where | what runs out | how it shows | tested on |
|---|---|---|---|
| the GBA | object events (Emerald has 16, the player holds one), sprite palettes (16 in hardware), sprite tile VRAM, the agent's time in VBlank | a player not drawn, wrong colours, a dropped frame | mGBA: `overworld_sync.py` with N figures in one chunk |
| the cable | the steps a frame of the link can carry to the GBA | steps arriving late, then the catch-up at run speed | mGBA and the board, together |
| the board | core time (PHY on core 1, network and relay on core 0), queue depth, heap per player, WiFi | queues filling, drops, late steps, a missed link frame | the board's own code under realistic timing: **qemu_esp32** |

The board's side is why the test runs on qemu_esp32
(https://github.com/HelaFaye/qemu_esp32), which is Espressif's QEMU with
the patch series in `patches/espressif-qemu`. That patch set is still in
progress. `qemu/accurate.sh` pins the commit last checked and builds it
there.

**Checked on it so far** (`qemu/accurate.sh boot gate carrier-touch`, and
`devkit`): the hardware image runs, not the emulator image (`GBAGATE_QEMU=0`),
with the board's parts on its pins. On the touch carrier these are the
ILI9341, the XPT2046, an SD card and the Battle Chip board's expanders; on
the devkit, the ST7735.
- The panel drivers draw a picture that is read back from the glass and
  checked. The touch is pressed through the emulated controller.
- The SD card mounts, and the link PHYs start on core 1 on real GPIO.
- USB-OTG is still not emulated on the S3.

qemu/README.md lists the bugs this has found.

The current pin is `e8d0ea71bbce3d6297950dd5e90230118b6a37f6` (branch `claude/determined-cray-ubv8bw`, 14 December 2026). Since c9c2477 it adds fading and echoes in the SDR model's scene (0040, and a test of the fading's distribution, 0043), la-drive (0041: each recorded pin's drive and pull, taken when a recording opens) and the UART fix (0042: the receive timeout after INT_CLR, "Messages lost in the tunnel" above). That the chip itself raises the timeout again after a clear is not yet checked on hardware: `hw-test/uart_tout` is the check. Before that: Since `14147077`, QEMU adds an SDR model of the S3's radio (0028), a GPIO logic analyzer writing VCD for PulseView (0029), I2SPI and fan-hub models for SlimeVR (0030, 0031, 0033), CCOUNT at the clock the SYSTEM registers select (0032, 0034), and the UART, RMT, LEDC, GP-SPI and I2C signals driven onto their pins (0035-0039). None of these changed a gbagate result. CI reruns the carrier-touch and devkit checks, the two-adapter overworld, the mGBA regression and `qemu/boards.sh` (the fork's own three-board checks, the SuperMini included) against this pin.

**Still needed before the test can run.** First, from the emulator (watch
the fork for these):
- A GBA on the link pins: a device on SC, SD, SI and SO, wired with
  `esp32s3.pin-link`, that speaks pin-level to an mGBA core, or to the sim's
  GBA model, over a socket.
- A network for the board on the S3 machine. On the S3 the fork has
  `open_eth`, which ESP-IDF drives as `CONFIG_ETH_USE_OPENETH`. Its master
  branch has a WiFi model, but only for the ESP32.

Then from us:
- An openeth netif in place of WiFi for the QEMU run.
- The step protocol on the board (Order of work, step 4).
- A crowd generator: N scripted players walking one chunk through the server.

**Timing caveat.** QEMU is not cycle-accurate. Runs use `-icount` so the
numbers repeat. Core load is compared between N and N+1, not read as an
absolute. One bench run on a real board calibrates it.

**The run.** N = 1, 2, 4, 8, … players in one chunk, each on a scripted
route. For each N, measure:
- on every GBA: steps shown late, and players not drawn;
- on the board: queue depth and drops, core load (FreeRTOS run-time stats),
  heap low-water, and missed link frames.

The limit is the first N where any of these crosses its line. The table
above says where to look first.

### Results so far (9 December 2026)

`test/mgba/novaboot_scale.py`: one Emerald through the hybrid touch
carrier on qemu_esp32 (the board's own relay, the agent on the GBA's serial
port), and a crowd of N - 1 players the test server walks at walking pace on
random routes over the passable tiles of one screen of Littleroot Town,
their steps checked for collisions like anyone's: N players in sight,
the GBA's own among them. 480 frames for each N.
"Late" is the share of samples with a figure more than a step behind its
player; the limit is the first N over 5% late, two steps behind, a figure
not drawn, or any overflow or bad frame.

| what changed | N=8 | N=12 | N=16 |
|---|---|---|---|
| 6 transfers a frame, each step at walking pace | 0% | 18.9% | 70.2% |
| 6 a frame, a figure with another step queued catches up at run speed | 0% | 0.6% | 30.3% |
| 12 a frame, the same (the pace chosen) | 0% | 0% | 0% |
| 12 a frame, the board as parent (its word from the transfer before) | 0% | 0% | 0% |

What the steps showed:
- **The figures.** A figure played each step at walking pace, 16 frames,
  and only then took its next: a figure behind could never catch up. Now
  the agent plays a step at run speed (8 frames, `WALK_FAST_*`) while the
  same figure has another queued behind it, and per figure in order.
- **The link.** At six transfers a frame the steps of 15 figures did not
  fit; at twelve they do, with the worst lag one step at every N. The
  board's PHY clocks twelve (`NOVABOOT_LINK_PERIOD_US`); a transfer of
  two units at 115200 bd takes about 0.4 ms of the 1.4 ms between them.
- **The board.** No overflow, no bad frame, the heap flat. The relay's
  queue for the agent (`MMO_QUEUE`, 32 commands) peaks at about two
  commands a figure: 15 at N=8, 22 at N=12, 31 at N=16. That is
  the next limit: past it a player's step is dropped and its position is
  sent again once there is room (`resync`), so a figure jumps. Its cycle
  counts are QEMU's (`-icount`) and include time the relay's task was
  preempted holding the lock; they are for comparing N, not for reading.

No figure went undrawn at any N. N=16 is 15 figures, every object event
Emerald has for them (tier 1 above): more players in sight need the
sprite-only figures of tier 2, which the agent does not draw yet.

## A crowd on the maps

**Collision on the server.** The server reads Emerald's maps from the
player's own ROM when it starts (`qemu/emerald_world.py`, through pret's
symbols and metatile behaviour names in `build/ref`; nothing from the ROM is
stored). Per tile it has the collision bits, the elevation and the metatile's
behaviour; per map its connections, warps and object events' home tiles. It
judges a step as the game's `GetCollisionAtCoords` and
`CheckForObjectEventCollision` do: walls, off the map where no connection
is, one-way edges (`MB_IMPASSABLE_*`, the tile left and the tile entered),
the elevation rule, a ledge jumped even though ledge tiles have the wall bit
set, and a step off one map's edge landing on the connected map.

`test/mgba/world_check.py` holds the reader to the game on mGBA, on twelve
maps from Littleroot to Rustboro, the offset connections, the contest hall
and Victory Road: the game's map buffer (`gBackupMapLayout`) tile by tile
against the reader, the connected maps' strips and corners and
`MAPGRID_UNDEFINED` beyond them included; and every step from every tile in
four directions against the game's own `GetCollisionAtCoords` and
`GetLedgeJumpDirection` (64,852 steps, none different). Each of the
reader's rules was broken once to see a check fail. One thing it cannot see:
map scripts that set metatiles when a map loads (Shoal Cave's tides). The
server judges those tiles from the ROM's layout.

What the server does with a board's move (`mmo_server.judge`): a step the
game never takes (into a wall, off the map, through a one-way edge) is
refused, and the board is sent `MN_PLACE`. Let through and counted, because
the server cannot see the game state that allows them: a step onto a door or
other warp tile, an elevation change (getting on or off the water), a ledge
jump, and any longer move (a warp's arrival, Fly). The tests' simulated
players are held to the strict rule: one step the game would take.

**Interest: a board's view.** With `view=True` the server tells each board
only the 15 players nearest it within its own screen and the eight around it
(a screen is 15 x 10 tiles, counted from the map's corner), across a map
border too: a player on the connected map is placed in the board's map's
frame, where the game has that strip loaded. Each is put in one of the
board's 15 slots, and the slot goes on the wire as the pid: the board's relay
and the agent keep their 16-entry tables unchanged (the board is welcomed as
slot 15), while the server holds any number of players. A slot's player is
told when it enters the view and when it moves in it; `MN_GONE` frees the
slot when it leaves, or a nearer player takes the slot. Fifteen is the
object events the game has for others with its townspeople quieted; with
townspeople there are fewer, and sprite-only figures (above) are the way to
more.

**Where everyone is, for the region map.** `MN_WHERE` asks; the answer is
one `MN_SEEN` per screen with players on it (map, screen column and row, how
many) and `MN_SEEN_END` with the total. It comes a page of 32 screens per
`MN_WHERE`, `MN_SEEN_END` naming the next page: at 2,000 players spread over
Hoenn it is over 400 screens, which sent at once filled the test's socket and
lost the end. These are in the Python codec (`qemu/mmo_net.py`), not yet in
the board's (`src/mmo_net.c`): the board and the agent do not ask yet, and
drawing the players on the game's region map is still to be built.

**From gen3-poke-multiplayer** (Wired-Ariel, a6248f3, GPL-3.0; read, no
code taken). Its remote players are object events walked with movement
actions, as ours; it shows friends on the strip of a connected map the game
keeps loaded (we place cross-border players in the board's frame for the
same reason); it treats a map change as its own event, never a step (our
`CROSS`, checked against the connection); and its website's Live map shows
where everyone is (ours is meant for the game's own region map, from
`MN_WHERE`). Its limit is the one this section starts from: 16 object events
a map, so 2-3 friends on a busy map, the rest only on the Live map.

**The crowd test, on the server** (`qemu/test_mmo_crowd.py`, host only, the
ROM's maps). N players walk at walking pace from Littleroot to Petalburg
(past 1,000, over every town and route), two thirds in Littleroot and
Route 101; four of them are boards on sockets that keep a board's table.
Every 8 frames each board's table is compared with the nearest 15 worked out
by brute force over every player; MN_WHERE's pages with the truth; no player
on a wall or two on one tile at one level (a bridge has two levels); a wall
step, a board's and the crowd's, refused; a door let through. Each of six
mutations of the server (nearest by id, no players across borders, moves in
view not told, walls not refused, the asker counted, players not solid) fails
a check. 20 simulated seconds per N (15 December 2026):

| N | a board hears, msgs/s | bytes/s | server, s per simulated s | most in one view | crowd steps taken |
|---|---|---|---|---|---|
| 60 | 18.7 | 270 | 0.024 | 34 | 36% |
| 1,000 | 10.7 | 130 | 0.253 | 375 | 3% |
| 2,000 (all routes) | 30.0 | 342 | 0.734 | 375 | 28% |
| 4,000 (all routes) | 35.2 | 398 | 1.556 | 375 | 16% |

- What a board hears is bounded by its 15 slots, whatever N: at most 35
  messages a second. Fifteen figures walking without a pause, which the
  scale test above carried with the worst lag one step, is 56.
- These numbers are from before two corrections (16 December, below): the
  server column counted the test's own checks too, and the crowd's walker
  walked into other players until two facing each other were stuck for
  good, so few steps were taken. With a crowd that walks around others (99%
  of its steps taken) a board hears about 100 messages a second, and the
  tests' Python server, timed alone, keeps up to about 3,000 players.

**The crowd through the board** (`test/mgba/novaboot_crowd.py`): one
Emerald through its emulated adapter on qemu_esp32, the server telling the
board by view, and N - 1 players walking Littleroot, Route 101 and Oldale by
the game's collision. At N = 60 (15 December 2026, 960 frames of walking): 27 players in the
board's view, its 15 slots full, slots changing hands 25 times; no figure
more than a step behind (0% late, worst 1); with the crowd stopped every
slot's figure on its player's tile and no other figure, and when the crowd
left every figure went; no bad frame or overflow at the board, the agent or
the server; none of the crowd's moves refused by the map. Taking out the
server's `MN_GONE` for a freed slot left 15 figures standing and failed
the test. (While the view stays full a freed slot is taken again at once,
and its figure moved to the newcomer, so only a view emptying shows it.) The relay's queue for the agent peaked at 32, its size
(`MMO_QUEUE`): slots changing hands send a removal and a spawn at once.

**Folding a figure's backlog** (16 December, `src/mmo_relay.c`). After a
stall the server's steps reach the board at once; the relay queued a walk
for each and its queue overflowed, so figures had to be placed again. Now a
figure with `MMO_FOLD` (2) commands queued takes no more: further updates
are folded into the newest, and once its commands have gone it catches up
from where its figure will be (one tile, a walk; two in a straight line,
two walks; anything else, placed once). And nothing is pushed into a full
queue: a spawn, a removal or a place without room waits the same way.
`test/test_mmo.c` (`test_fold`, `test_churn`) checks both; each of five
mutations of the relay fails it. `novaboot_crowd.py` now stalls the
server's link for 120 frames half way. On qemu_esp32 with 60 players (the
crowd walking around each other now, so its 15 nearest take nearly every
step), 122 messages were released at once: this relay had 0 overflows (120
updates folded) and passed; the relay before it had 16 and failed. The
queue still peaks at 32, when the 15 figures first spawn (two commands
each); with nothing pushed past it, that only makes some wait. Past 60, the
same test with the same stall:

| N | in view | slots changing hands | late | worst | folded | overflows |
|---|---|---|---|---|---|---|
| 60 | 32 | 85 | 0.0% | 2 | 117 | 0 |
| 120 | 56 | 170 | 0.2% | 2 | 126 | 0 |
| 250 | 119 | 257 | 0.7% | 2 | 137 | 0 |

Every figure on its player's tile once the crowd stops and all gone when it
leaves, at each N. What grows with N is the coming and going in the view,
not the figures, which the 15 slots cap; `MMO_QUEUE` stays 32.

**Latency, and the crowd in CI** (16 December 2026). `test_mmo_crowd.py
--synthetic` runs on a made-up grid of 64 connected maps (`qemu/synthetic_world.py`:
no ROM, so CI can run it; the game's own rules stay checked against the ROM
by `world_check.py`), and `--latency` puts each board's link behind a
profile: every message held back a random time, in order as a stream,
sometimes behind a stall. CI's `mmo-crowd` job runs N = 60 to 8,000 under
each, fails on any wrong view, position or answer, and writes the table of
where it gave first as the job summary.

The stress runner also emits live progress at startup and once per simulated
second: the server-observed active population (`active/target`), split into
crowd players and board clients, how many boards have completed the welcome
exchange, the run's latency profile, walking or settling phase, simulated
frame/time and elapsed wall time. CI runs the command with unbuffered Python,
so these lines stream into the Actions log and the retained `mmo-crowd.log`
artifact rather than appearing only after a case finishes. The population
count is from this synthetic test server's current player state, not a
production service or a live endpoint.

| profile | each message | stalls |
|---|---|---|
| none | 0 | none |
| wifi | 33-117 ms | none |
| mobile | 83-400 ms | 1% wait behind a 1 s stall |
| bad | 150-800 ms | 3% wait behind a 2 s stall |

What latency found, before any limit of N:
- **A board put back twice.** The server sent `MN_PLACE` again for every
  step a board sent before it heard the first one; each copy arrived late
  and put the player back again after it had walked on, and its next step
  read as a two-tile jump, which the server lets through unchecked. Now
  `MN_PLACE` goes once and the steps behind it are refused silently.
- **A put-back ended by chance.** A step still on its way could land on the
  very tile the board was being put back to (it walked away and back); the
  server took that as the board being back, and the late `MN_PLACE` then
  moved the player back again: another jump. Nothing in a step tells "put
  back" from "came back". So `MN_PLACE` now may carry the server's count of
  put-backs for that board, and `MN_STATE` the count of the last one the
  board applied; a board that sends a count ends a put-back only with the
  current one. The byte is optional: the board's C codec does not send it
  yet, and without it the server behaves as before (`make mmo-adapter`
  passes). Taking the count out of the test's boards brings the jumps back
  under the "bad" profile. A move to another map while a board is being put
  back is now refused too (before, any change of map was let through as a
  warp, a step across a border among them).

Then the results, 20 simulated seconds per run (the server's own calls
timed, not the test's; the crowd walking around other players, 98-100% of
its steps taken; a8c28bf, 16 December):

| N | a board hears, msgs/s | none: late | wifi: late | mobile: late, most MN_PLAYER in a frame | bad: late, most in a frame | server s per simulated s |
|---|---|---|---|---|---|---|
| 60 | 50-55 | 0% | 1.9% | 34.0%, 80 | 79.5%, 120 | 0.01 |
| 1,000 | 65-82 | 0% | 4.1% | 8.9%, 73 | 21.8%, 138 | 0.81-0.95 |
| 2,000 | 81-99 | 0% | 3.6% | 17.2%, 87 | 26.8%, 152 | 0.83-1.03 |
| 3,000 | 83-102 | 0% | 4.8% | 15.9%, 87 | 31.3%, 155 | 1.06-1.16 |
| 8,000 | 84-100 | 0% | 4.2% | 12.5%, 77 | 17.2%, 179 | 4.37-4.57 |

(Up to 1,000 the crowd walks six maps, past it 64.)

("Late": each player the server would show a board, against the nearest
entry in its table, more than a step away; at 60 the players all walk in
two maps, so every one is in view and late is the latency itself.)

- **Latency gives first, and at any N.** With 83-400 ms and stalls a board's
  table is over 5% late from N = 60. That is the latency itself (a walking
  step is 267 ms), not the server: with no latency nothing is late up to
  8,000, and the views are right once everyone stands still in every run.
- **After a stall, bursts.** A board is handed up to 179 `MN_PLAYER` in one
  frame once a 2 s stall clears, far past the 32 commands the relay queues
  for the agent (`MMO_QUEUE`). The relay now folds them (above): on the
  board, no overflow. With no latency or Wi-Fi, never over 26.
- **The server** keeps up to about 3,000 players, 2,000 with the "bad"
  profile (one thread; the work per move is the views it touches, and areas
  are independent, so a real server shards by map). A board hears at most
  about 100 messages a second (1,250 bytes) at any N: its 15 slots bound it.
- **Boards' steps refused** rise with latency (up to 23% on Wi-Fi at 8,000):
  a board sees the others a little late and steps where one has just
  arrived. The server puts it back once (above).

**Steps or motion vectors?** Keep steps, and add a little on top.
- Gen 3 moves on a grid in whole steps that the game animates itself; the
  figure plays a step as a movement action. A motion vector (a direction and
  speed) has to be cut back into steps on the GBA anyway, and the player has
  no destination the game knows: each step is chosen by the keys as it
  starts. A step is 9 bytes, a vector no smaller.
- Steps are what the server checks the game's collision against. A predicted
  position is not a move anyone made; predicting into a wall or another
  player and taking it back is the rubber-banding that steps avoid.
- What the latency runs point to is smaller than a new model: (1) the relay
  folding a backlog of steps for one figure into its newest position (the
  idea of "current destination": after a stall, only where each player is
  now matters), so a burst does not overflow `MMO_QUEUE` (done, above); (2) at most one
  step of prediction for a figure whose steps stop arriving mid-straight-run
  (players hold a direction for several tiles), taken back by the game
  itself, as the figure is an object event the game moves; measured against
  the late share above before it is kept. Destinations proper fit what the
  server moves itself (NPCs it walks, a warp's arrival), not players.

Still to do for the crowd:
- the board and agent side of `MN_WHERE`, and the players drawn on the
  game's region map;
- sprite-only figures for players past the 15 object events;
- the warps and elevation changes the server lets through, checked against
  the map's warp events and the water;
- metatiles a map script sets as the map loads (Shoal Cave), in the
  server's map;
- the crowd test past 60 through the board;
- the put-back count in the C codec, the relay and the agent.

## Combining with gen3-poke-multiplayer

gen3-poke-multiplayer (Wired-Ariel; HelaFaye's fork at the same commit,
a6248f3; GPL-3.0 as gbagate is) runs a shared Emerald overworld for up to
four players on real GBAs today. Read for this section: its README,
`hw/mbstub/main.c` and `handoff.S`, `payload/hook.S`, `payload/sio.c`, the
top of `payload/main.c` and its movement, door and card parts, and
`net/protocol.py` (16 December 2026). Its comments are in Italian; what is
said of it here is from that source, not from running it.

The two were built from opposite ends. It started on the GBA: getting in,
staying in, and making a friend look exactly like a player. We started on
the network: a server that decides, views that scale, a board that relays,
all tested on emulators. The combination takes each side's strong half.

| part | gen3-poke-multiplayer | ours | take |
|---|---|---|---|
| getting the code in | multiboot with the slot empty, the cartridge inserted with the power on; a stub copies the payload to the top of EWRAM and enters `AgbMain` past its RAM clear (retail `crt0` clears nothing) | written into RAM by the test; on hardware, not built | **theirs**, the handoff into `AgbMain`; we try first entering multiboot with the cartridge in (START + SELECT held, as section 1 plans), which spares the hot insert, and keep theirs as the proven way if not |
| staying in | the IRQ vector `0x03007FFC` hooked and chained; serial I/O in the interrupt, everything that touches object events from the main loop before the game's `callback1` | a game Task (`CreateTask`), started again by the test after a map load | **theirs**: the vector survives every scene, a Task does not |
| where it lives | the EWRAM tail `0x0203D000`-`0x02040000`, measured untouched by the game over two whole play sessions; 11.5 KB used | 4 KB at `0x0203F000` | **theirs**: the larger measured region, room for both |
| the link to the GBA | Multi-Play child at 115200, the Pico as master, about 226 words a second, every event sent twice because the hop drops words | Multi-Play child, the board as parent clocking 12 transfers a frame (about 720 words a second each way), checksummed frames, credits for the agent's mailbox | **ours**: faster, lossless, no doubled sends |
| what a step carries | the player's own `movementActionId` and avatar state (walk, run, bikes, Surf, ledges, diving, poses for fishing and field moves), filtered against the sprite's animation table before use | position and facing; the board works out walks and turns | **theirs on the GBA, ours on the wire**: the agent adds the action and avatar state to `MMO_STATE`; the server checks the move it implies; the relay passes the action, through their filter |
| who decides where players are | nobody: the relay forwards a room's datagrams unread | the server, against the game's collision from the ROM; players solid; a refused step put back | **ours** |
| how many | four a room; 16 object events, so two or three friends on a busy map | any number on the server; each board the nearest 15 in the screens around it; folding after stalls | **ours**, then sprite-only figures past 15 |
| across map borders | the payload translates through the map's connections | the server places them in the board's frame | **ours**, plus their settling rules for the frames when map and coordinates change apart |
| doors | a friend walking into a door opens it, by the game's own door animation | a warp places the figure | **theirs** |
| trainer card, party | chunks of the game's link trainer card into `gTrainerCards`, shown by the game's own card screen; the party in its spare bytes | none | **theirs**, carried by the server |
| emotes, status | "!", "?", heart over a player by the game's field effects; an icon while a friend is in battle or a menu | none | **theirs**, as server messages |
| Cable Club over the internet | the payload says "entering the club"; the PC client switches the Pico to Celio's link mode | the board relays Cable Club play itself (Link: Online), not yet started from the overworld | **both**: their trigger, our board-side relay, the server pairing two players |
| the save | the payload never writes it; a guard keeps its data out of the save staging buffers | the agent never writes it | **theirs**, the guard and the rule that the interrupt touches nothing of the game's |
| versions | Emerald English and Italian: addresses found by signature, one stub patching the payload per cartridge | English (US/EU) from pret's symbols | **theirs**: their signature tool on our symbol maps |
| region / live map | a live map on their website | the server's `MN_WHERE`, for the game's own region map | **ours** in the game; the same data can feed a web map |
| testing | network tests in Python; real hardware with players since September 2026 | collision held to the game in mGBA; the real board image on qemu_esp32 with Emeralds; the crowd in CI under latency | **both**: ours in CI, theirs on hardware |

**What changes in our design.** The agent leaves the test's Python string
and becomes a payload built like theirs: entered through the handoff, kept by
the IRQ hook, its game work in `callback1`, in their EWRAM region. Its link
side stays ours (`src/mmo_link.h`, the board as parent). `MMO_STATE` gains
the movement action and the avatar state; `MMO_MOVE` passes an action
through their filter. The server learns the moves it now waves through
(ledges, Surf, warps), from that action and the ROM's warp events. New
commands for doors, cards, emotes and status follow the same path:
server, relay, agent.

**Order.** Each step is held to what the steps before were (the crowd, the
board under latency, CI) before the next:
1. Entry and residency, proved in mGBA: our multiboot sender sends the stub,
   the stub enters `AgbMain` with the agent inside, the IRQ hook holds
   through map loads, battles and menus, and the save is untouched.
   START + SELECT with the cartridge in, else their hot insert.
2. The native MMO agent in that payload: the same link words and
   commands run from `callback1`, with serial transfers captured by the
   IRQ-side callback. Then replace the test's injected Python Task with this
   payload in the board-through-QEMU tests.
3. Movement actions and avatar states end to end; the server judging
   ledges, Surf and warps; doors.
4. Trainer cards, party, emotes, status.
5. Cable Club started from the overworld: the server pairs, the board
   relays.
6. Italian Emerald, through their signature tool.
7. On a real GBA, with the board: entry, link timing, a walk with a friend.

**Step 1, entering and staying (16 December 2026).** `rom/novaboot`:
the stub (`stub.c`), the handoff (`handoff.S`, ported from theirs) and the
resident payload entry (`probe.S`, `probe.c`). `make -C rom/novaboot`
builds `build/novaboot/novaboot.mb` from pret's symbols, with GCC or clang;
CI builds it both ways. Unlike theirs, the stub holds no address measured on
a ROM and no byte of one: it decodes AgbMain's first calls from the cartridge
(RegisterRamReset, InitGpuRegManager, InitKeys, InitIntrHandlers, against
pret's symbols) and takes from them where to enter (0x080003CE) and AgbMain's
stack (24 bytes), the values theirs measured. `test/mgba/novaboot_entry.py`
starts it on mGBA as the BIOS leaves a received program with the cartridge
in, the cartridge holding a save the game made (`emerald_save.py`): the game
boots to its title, continues into the overworld, warps to Route 101 and
back, opens the start menu and party screen, fights a wild battle and runs
from it; through all of it the IRQ vector is the payload's and chains the
game's handler, and in the overworld its hook on `gMain.callback1` runs
every frame. The payload's code and the 11 KB after it remain intact, and
the save is unchanged. Each of five breaks (the hook not set, the game's
handler not chained, EWRAM cleared through the payload, AgbMain's calls
expected in another order, the callback hook kept outside the overworld)
fails the test (`test/mutants/novaboot_entry.json`).

**Step 2, native MMO agent (19 December 2026; implementation in
progress).** `rom/novaboot/agent.c` ports the C agent embedded in
`test/mgba/mmo_agent.py` into the resident payload. `probe.c` now calls
`nb_agent_frame()` from the overworld's `callback1`; the serial IRQ
callback captures the board's incoming words and stages the next reply.
`gen_syms.py` adds the Emerald functions and globals the agent uses.
`novaboot_entry.py` now checks that the native callback runs, an initial
`MMO_STATE` frame is staged, the error counters remain clear, and serial
ownership moves to Emerald while `sLinkOpen` is set and back to the agent
when it clears. The mutation spec covers loss of the callback and a wrong
serial callback installation.

**Step 2, the guards (22 December 2026).** `rom/novaboot/guards.c`, after
gen3-poke-multiplayer's FrontObjectClass, callback1 trampoline and
ScrubSaveStaging (a6248f3; rewritten, credited in the file):
- *The A button.* From the main-loop hook, before the game's `callback1`
  reads the keys: in a frame A is newly pressed, the game's own search for
  what the player faces is repeated (the first active object event on the
  tile in front at a compatible elevation, else across a counter); if it is
  a figure (local id 0x40-0x4F) or another object event of this map with no
  template, A is taken out of that frame's keys.
- *The save.* From the IRQ on each VBlank, wherever the game is: a figure in
  the save block's copy of the object events (`gSaveBlock1Ptr->objectEvents`)
  is cleared as the game's `ClearObjectEvent` clears a slot.
`novaboot_native_adapter.py` checks both with the two native payloads: after
the tile race the loser faces the winner's figure and presses A, and the
guard takes it, no script runs, and the save block's flags and variables are
unchanged; then that game saves with the figure on screen, and neither the
save on flash nor the save block's copy holds a figure, while the figure
stays on screen. Each of three mutations (no A guard, no save guard, the
guard not clearing A from `newKeys`) fails it (`test/mutants/novaboot_guards.json`),
and their failures show both hazards are real: without the A guard a script
runs; without the save guard local id 0x40 is in the save on flash.

The save also showed this: it holds the game's main loop for its length (281
frames on mGBA) while the serial interrupt goes on filling the agent's RX
ring, which only the main loop empties, so the ring overflows (3,223 words
dropped). The board's words then are idle words (it sends commands only
against the agent's credits), and no bad frame follows and every figure is
right after; the test counts the save's drops apart from the rest, which
must be none. A save on a real GBA lasts as long or longer.

The crowd test runs on the native agent too: `make mgba-novaboot-crowd
NATIVE=1` (`novaboot_crowd.py --native`, booting the payload as the native
regression does). At 60 players with the 2 s stall: 32 in view, 85 slots
changing hands, 0.2% late (worst 2 tiles), 113 updates folded, no overflow at
the board; the native agent took 1,101 commands with no bad frame, no
mailbox overflow and no word dropped. The two-board `novaboot_adapter.py`
still uses the injected Task.

**The Cable Club trade and battle with the native agent (22 December
2026).** The order of work's first two items together, on the emulator,
wired: `test/mgba/novaboot_cable_club.py` (`make mgba-novaboot-cable-club`)
boots both games through the NovaBoot payload, then on a cable between them
runs `cable_trade.py`'s trade (both trades, the evolutions and the saves,
checked as there) and then `overworld_sync.py --battle`'s battle (each
fighting the other's Pokemon, the same HP change by change on both, one
winner, both back in the overworld). Around each, the port's owner: before
the link each agent owns it (its serial callback, Multi-Play, its flag);
from the game's link-up on, the game does (`SerialCB`, the agent's flag
clear); after it, both leave as the Cable Club room's exit script does (the
game's `ExitLinkRoom`: the link closes and the game warps each back where
they stood), and each agent owns the port again and runs, its error
counters clear.

The battle's end showed the agent working as meant through a sequence the
trade does not have: Emerald closes the battle's link as the battle ends
(`CB2_EndLinkBattle`), the agent takes the port for the save that follows,
and back in its linked overworld (`CB2_ReturnToFieldFromMultiplayer`, as in
the Colosseum) the game opens its link again; the agent yields within a
frame and the games reconnect. The test waits for the link to settle before
checking who owns it.

Two mutations each fail it (`test/mutants/novaboot_cable_club.json`): an
agent that keeps claiming the port (the two games then never find each
other at link-up: yielding is not optional), and one whose yield sticks
after a link. CI runs it as a non-blocking diagnostic, as the trade and
battle themselves. Not shown: the board relaying during the link (the cable
here is between the games, so the agent has no transfers of its own before
or after), RFU, Double and Multi battles, a real GBA.

The native multi-adapter regression is now available as
`EMERALD_ROM=/path/to/emerald.gba make mgba-novaboot-native`. It boots the
resident payload on every mGBA core, then exercises the board relay, server,
collisions, movement and shared serial-port ownership. It uses the model-GBA
UART test mode; it does not validate the physical SPI multiboot transfer or
GBA BIOS acceptance. It requires the user's own Emerald ROM and a hybrid
firmware flash built by `tools/build_hybrid.sh` (which enables
`GBAGATE_MODEL_GBA_TEST=1` by default). This harness has not been run in this
session; the existing `novaboot_adapter.py` and crowd tests still use the
injected Python Task until the native harness passes with an authorized ROM.
The hardware
`mode_enter_novaboot()` stages `novaboot/novaboot.mb` from the active
storage volume, validates the header, borrows the logo from a valid user-owned
root-level `.gba` or `.mb` file, and sends it through the existing Normal
32-bit SPI multiboot path. QEMU intentionally skips this physical send and
continues to use the emulator's injected agent path. The ordinary hardware
build now includes an optional raw-WebSocket MMO v1 client: it requires a
user-configured endpoint and a separately deployed compatible server. The
UART transport remains the QEMU stand-in. Neither physical SPI transfer nor
the hardware WebSocket path has run on a board; no production endpoint or
server deployment has been verified. The stdlib-only `qemu/mmo_ws_server.py`
gateway wraps the TCP test server as a raw-WebSocket binary-framing test; it
binds to loopback by default and is not a production server. Its handshake,
fragmentation, ping/pong and MMO HELLO/WELCOME tests run in host `make`.

For the hardware image path, build with `make -C rom/novaboot`, copy
`build/novaboot/novaboot.mb` to `novaboot/novaboot.mb` on the board's active
storage volume, and keep a valid GBA `.gba` or `.mb` program in the volume
root so its logo can be borrowed. With an Emerald cartridge installed, hold
START+SELECT while powering on the GBA before entering Link: NovaBoot. The
next gate is to run the native payload regression with an authorized Emerald
ROM, then change the two-/four-player adapter and crowd tests from the
injected Python Task to the native image without losing relay and latency
coverage.

What it found:
- **The callback hook only in the overworld.** A battle saves
  `gMain.callback1` when it starts and restores it at the end. Kept up
  during the battle, our hook chained the battle's own callback, which then
  kept running on the field: the return stopped at `CB2_ReturnToField`.
  Theirs refreshes the hook only in the overworld, and so does ours now.
- **The tests' scratch EWRAM is the payload's.** `emerald.FREE_EWRAM`
  (0x0203F000), where the tests put injected code and today's agent, is
  inside the payload's region; the test runs its injected code from the
  handoff's bytes, used once at boot. Step 2 moves the agent out of there.
- **lld and GNU ld lay out the image differently**: with lld the footer
  landed on the handoff and `.bss` (the payload's stack) was left out of the
  image; both fixed in the linker scripts, and both builds pass the test.
- **Pressing A at a figure** (from their source): a figure has no script
  template, and the game runs whatever it then reads as a script; they
  measured random dialogue and a warp, and such a script can set flags in
  the save. Our figures are spawned the same way. Guarded since step 2's
  guards (below).

Not shown: the entry on a real GBA, with START + SELECT held or the
cartridge inserted while the stub waits (mGBA cannot load a multiboot
program and a cartridge together; the test starts from the state the BIOS
leaves).

**Provenance.** Code taken from them goes in with its source named (repository,
commit, file), what was changed, and the tests it passes, as `backport/`
does for other projects; their comments are translated where kept. Fixes we
find in their parts go back to them as pull requests, with the user's say.

## Custom maps: authoring, format, loading

A server's overworld is its own maps, drawn in porymap
(HelaFaye/porymap) and played on retail cartridges. This is the design; none
of it is built. The facts it rests on are pokeemerald's (`src/fieldmap.c`,
`src/overworld.c`), and step 1 below proves them on the emulator before
anything else is built on them.

### What the game allows

- **The map buffer.** The overworld reads blocks from one RAM buffer,
  `sBackupMapData` (`0x02032318`, 20 KB): the map with a 7-block margin, at
  most (width + 15) x (height + 14) = 10240 blocks. So a map can be up to
  about 86 x 86, or any shape inside that bound.
- **When it is filled.** `InitMap` fills it from `gMapHeader.mapLayout->map`
  on a warp (`LoadMapFromWarp`), across a map border
  (`LoadMapFromCameraTransition`), and on loading a save
  (`InitMapFromSavedGame`, which then restores the 15 x 14 view the save
  kept). Returning from a battle, a menu or the bag does not refill it
  (`ReturnToFieldLocal` resumes the map as it was). So a custom map written
  into the buffer once, right after the warp, lasts until the next warp.
- **The header is RAM.** `gMapHeader` (`0x02037318`) is a copy the game makes
  from the ROM on each warp, with the layout pointer, music, weather, map
  type, the running, cycling and escape flags, and the events. It can be
  pointed at a layout in RAM for as long as the player is on that map.
- **A block** is two bytes: metatile id (bits 0-9), collision (10-11),
  elevation (12-15), exactly porymap's `map.bin`.
- **Graphics** come from tilesets already in the cartridge: 75 named
  `gTileset_*` symbols in Emerald (`build/ref/pokeemerald.sym`). A map uses
  one primary and one secondary tileset, as every vanilla map does. New tiles
  or palettes are out of scope (they need VRAM and palette work the game does
  not do for us).

### Loading: a host map, then a swap

1. The server puts the player on a custom map by warping them, through the
   agent, to its **host map**: a vanilla map the pack names (a map type,
   music and region-map section to start from). The game does the warp its
   own way: fade, load, object events.
2. Before the screen fades in, the agent swaps the map in, with the game's
   own functions: `gMapHeader.mapLayout` to a 24-byte `MapLayout` in free
   RAM (the pack's width, height, border and tilesets), the header fields
   the pack overrides, the host's connections cleared (a custom map's edges
   are the server's, as its warps are), `gBackupMapLayout`'s size, the
   blocks written into the
   buffer, then the tilesets and palettes loaded (`CopyMapTilesetsToVram`,
   `LoadMapTilesetPalettes`) and the view redrawn (`DrawWholeMapView`).
3. The blocks are streamed from the board at that moment, not kept on the
   GBA: free EWRAM is about 12 KB in all, which the agent shares, and a
   64 x 64 map is 8 KB. At the agent's Normal-mode clock (115200 Hz,
   `doc/AGENT.md`) that is about 14 KB/s before handshakes, so under a
   second, about a fade's length. The Multi-Play words the step protocol
   uses carry about 450 B/s (gen3-poke-multiplayer measured 226 words/s),
   18 s for the same map, so the swap is a Normal-mode transfer. The board
   keeps every map it was sent, so a warp never waits on the network.
4. After a battle or a menu nothing needs doing (the buffer is untouched).
   After loading a save, the agent repeats step 2 for the map the save is on.
5. A save made on a custom map records the host map and a 15 x 14 view of
   custom blocks. Booted later without NovaBoot, the player stands on the
   host map with a patch of custom tiles around them until the next warp:
   untidy, never corrupt. The server can avoid even that by choosing host
   maps whose tilesets match the custom map's.

Step 2's timing is the first experiment: the swap must land after
`LoadMapFromWarp` and before the first frame is shown. If the agent's hook
cannot reach that window, the fallback is to swap during the fade-in with
the screen held black for those frames.

### The map pack

What a server publishes, made from the porymap project by a converter
(`tools/mappack.py`, to come) that reads the files porymap saves (each map's
`map.json`, `data/layouts/layouts.json`, the layouts' `map.bin` and
`border.bin`). JSON with the block data in base64; one pack per server, and
every map in it named by the SHA-256 of its canonical encoding, so a board's
cache is keyed by content:

```
{"format": "novaboot-mappack", "version": 1,
 "game": "BPEE",                 # Emerald; maps name tilesets, not addresses
 "maps": {"<sha256>": {
   "name": "MyTown",             # porymap's map name
   "host": [0, 9],               # vanilla map group, num
   "width": 32, "height": 24,
   "tilesets": ["gTileset_General", "gTileset_Petalburg"],
   "border": "<base64, 4 blocks>",
   "blocks": "<base64, width x height blocks, u16 LE>",
   "header": {"music": "MUS_LITTLEROOT", "weather": "WEATHER_SUNNY",
              "map_type": "MAP_TYPE_TOWN", "allow_running": true,
              "allow_cycling": true, "allow_escaping": false, "show_map_name": true},
   "connections": [{"dir": "up", "offset": 0, "map": "<sha256>"}],
   "warps": [{"x": 10, "y": 5, "elevation": 3, "to": "<sha256>", "warp": 0}],
   "signs": [{"x": 4, "y": 7, "text": "MYTOWN"}],
   "npcs": [{"gfx": "OBJ_EVENT_GFX_BOY_1", "x": 12, "y": 9,
             "movement": "MOVEMENT_TYPE_WANDER_AROUND", "text": "..."}]}},
 "start": {"map": "<sha256>", "x": 10, "y": 8}}
```

Constants (music, weather, graphics, movement types) are porymap's names;
the board resolves them per cartridge from the symbol map, as it does
tilesets. The converter refuses a pack that would not run: an unknown
tileset or constant, a metatile id past its tilesets' count, a map past the
buffer bound, a warp or connection to a map not in the pack.

Warps, signs and NPCs are the server's, not the game's script engine's: the
agent reports the player stepping on a warp or facing a sign or NPC (it
already reports every step), and the server answers with the warp or the
text, which the agent shows with the game's own message box. Connections
work the same way at map edges. Scripts written in porymap's script files
are out of scope for version 1.

### Netcode for maps

On the reliable command channel (section 4), between the server and the
board (`src/mmo_net.h`), three messages:

| message | when | carries |
|---|---|---|
| `MN_MAP` | on joining, and on every warp the server makes | the map's hash, its host map, the player's tile |
| `MN_MAP_GET` | from the board, for a hash it has not cached | the hash |
| `MN_MAP_DATA` | the answer, in chunks | the map's canonical encoding, checked against its hash |

Between the board and the agent (`src/mmo_link.h`), the swap of step 2 as
`MMO_MAP_BEGIN` (layout, header fields), `MMO_MAP_ROWS` (blocks, a few rows
a frame) and `MMO_MAP_END`; the agent acknowledges with its next
`MMO_STATE`. A board fetches a server's whole pack when it joins, so it
has every map before the first warp; the hashes make a second visit free.

Interest is per map instance, as it already is (`qemu/mmo_server.py`): the
custom map's hash is its key, where a vanilla map's group and number are
today.

### In porymap

Authors use porymap as it is, on a pokeemerald project: pick a host-like
map type and tilesets, draw, place warps, signs and NPCs, save. The fork
adds nothing the converter needs, since porymap's saved files are the
input. What it can add, as a script in porymap's own scripting API
(`utility.registerAction`), is a check run before publishing: the map's
size against the buffer bound, its tilesets vanilla, its events of the
kinds the server handles. That keeps the fork a plain porymap that follows
upstream.

### Order

1. On the emulator: the swap of step 2 into a vanilla host map, from a
   block array the test supplies; timing, redraw, a battle and a save in it.
2. `tools/mappack.py` from a pokeemerald project as porymap saves it, with
   the canonical encoding and the checks; tested on vanilla maps, whose
   blocks it must reproduce exactly.
3. The messages above in `mmo_net` and `mmo_link`, the board's cache, the
   test server serving a pack.
4. Warps, signs and NPCs through the server.
5. The porymap check script.

## The server

`qemu/mmo_server.py` is the tests' server. The real one is proposed to grow
out of Celio-Server, which already does what a board needs from a server:
sessions keyed by a short code, clients that come and go, commands
acknowledged and resent, data batched and ordered per receiver. The MMO adds
what Celio does not have: a persistent world, map instances, interest
management, the map packs.

**Which Celio-Server.** Three lines exist:

| | head | state |
|---|---|---|
| GB-Link/Celio-Server | main 9f02d3e (June), MULTI 368327e (July) | stopped |
| HelaFaye/Celio-Server `gbagate-fixes` | 94c5dde | GB-Link's June code plus two of ours: Celio-Client's acknowledged protocol, and forgetting a client that leaves |
| Celio-Link/Celio-Server | main = production f4b92bc (17 October) | acknowledged protocol since early October, 4-player sessions, 3.0's player settings; what Celio-Client 3.0 speaks |

Both of `gbagate-fixes`' commits are already in Celio-Link's main: it speaks
the acknowledged protocol natively, and its `removeClient()` forgets a
leaving client's state (`clientState.delete`), as our second commit does. So
`gbagate-fixes` is not where the MMO server should start: Celio-Link's main
is, as a fork with the MMO in its own module beside the link sessions, so the
link play the board already relies on keeps working on the same server. Its
4-player sessions also supersede `backport/Celio-Link-Server/0002`. Fixes to
the shared core go back as pull requests; GB-Link/Celio-Server would need
Celio-Link's October work before any of ours applies there. MMO features stay
in the fork.

## Order of work

1. The agent hooked into a running game, on the emulator with a scripted
   game loop: VBlank budget, giving the serial port back.
2. The map generator from pokeemerald's symbols, and the boot check.
3. One remote player drawn and walked from a script, on the emulator.
4. The step protocol and server, two boards, then a simulated crowd. The
   protocol, the board's relay and a crowd of 60 on the ROM's maps by the
   game's collision are verified through emulated adapters. An optional
   hardware raw-WebSocket MMO v1 client and a stdlib loopback WebSocket
   gateway for host/integration testing are now implemented. Next: exercise
   the ESP-IDF client against a compatible endpoint, then qualify the client
   with a separately deployed service on physical ESP32-S3/GBA hardware.
   Neither live endpoint integration nor physical hardware operation is
   claimed yet.
5. Commands: interact, trainer card, battle through the existing link relay.
6. Custom maps from existing tilesets ("Custom maps" above).
7. Packet inspection on the board (below), before anything is opened to
   players who do not know each other.

## Packet inspection: the board as the GBA's firewall

Over a cable, a GBA trusts its partner, because the partner is another
cartridge. Over the network, the partner is whatever the other end sends.
The Gen 3 games accept link data that can crash them or run code: a
malformed Pokémon, an over-long mail or a record mixing block. On an open
server, one player could reach everyone's GBA.

The board is the last hop before the GBA and the only one the player owns,
so it checks there. The server checks too, but a GBA should not depend on
a server it does not run.

- **Positive validation, per game and per activity.** Know the shape of
  every block the activity sends (`BBBB size id`, then `8888` continuations,
  as `src/mp_relay.c` sees them), reassemble it, and pass it only if it
  parses:
  - Pokémon: checksum, species, moves, item and ability in range, no Bad
    Egg flags, and strings terminated. The PKHeX port's legality checks are
    the natural source.
  - Mail: terminated text, a valid item.
  - Link player records, trainer cards, record mixing blocks: fixed sizes
    and value ranges.
- **Anything it cannot parse is dropped**, not passed: the session ends
  cleanly on that board, and its page says why.
- **The same for the Wireless Adapter stream** (Union Room, trading over
  RFU). There the blocks arrive inside librfu's frames.
- **Tests:** every captured session from the mGBA suites must pass
  unchanged, and a corpus of crafted bad blocks must all be stopped.

This comes after the 250-player tests and the audit, which will show which
activities players actually use, so those are covered first.


## GB-Link GBA MMO protocol adapter

The GB-Link GBA MMO application is a separate game and transport from the
Emerald NovaBoot client. The checked upstream contract is
GB-Link/gba-mmo@7b7e69eff8f65a5517af75a61daacc78734836a9 (11 November 2026),
a public fork of maciel310/gba-mmo. Its web client uses the WebSocket
protocol in web/src/services/WsClient.js: text control messages
(login~~ / create~~) and binary protobuf messages. The browser bridge
(web/src/services/Bridge.js) carries PlayerStatus bytes from the GBA and
ServerUpdate bytes to it, framed on the GBA side as 32-bit words with
0xBEEF length and 0xDEADBEEF terminator markers.

This is not our MMO v1 wire format. Our board-side WebSocket transport uses
binary SLIP frames containing MN_HELLO, MN_STATE, MN_WELCOME,
MN_PLAYER, MN_GONE and MN_PLACE. Reusing the existing NovaBoot serial
agent for this game would therefore be incorrect: the GBA MMO ROM has its
own 32-bit SIO slave protocol and its own protobuf data model.

### Translation contract

qemu/gblink_mmo_proto.py implements the protocol boundary without copying
upstream code. Its supported subset is:

| GB-Link GBA MMO | MMO v1 | Adapter behavior |
|---|---|---|
| PlayerStatus.x, .y, .direction | MN_STATE | Convert pixel coordinates to MMO tile coordinates and map direction |
| MN_WELCOME | local adapter state | Retain the server-assigned player id |
| MN_PLAYER | ServerUpdate.world_object | Add a remote player sprite |
| MN_GONE | ServerUpdate.removed_world_object_ids | Remove the corresponding remote sprite |
| MN_PLACE | ServerUpdate.player_status | Correct position; echo the put-back epoch after the matching PlayerStatus arrives |

The upstream MapLocation enum is 1=LUMBER_RIDGE, 2=VAR_ROCK,
3=TOWN. The default binding uses MMO map group 0xFE with the same map
number, so these locations cannot accidentally collide with Emerald map IDs.
Callers may supply explicit (group, map, x_offset, y_offset) bindings after
verifying the intended shared map and coordinate origin. The default
coordinate scale is 16 pixels per MMO tile, matching the 15-by-10 tile
screen model used by the Emerald server. That intentionally quantizes GB-Link's
8-pixel movement grid to the coarser shared tile model. GB-Link directions
map as UP to NORTH, DOWN to SOUTH, LEFT to WEST, RIGHT to EAST; the upstream
UNKNOWN_DIRECTION default follows its own player sprite's right-facing
fallback, while corrections use the explicit RIGHT enum. If MN_PLACE carries
an epoch, stale reports are suppressed and the epoch is echoed only after the
GBA reports the corrected coordinates. Remote sprites use
the upstream player sprite IDs (0, 16, 32, 48) and TALL_16x32.

The upstream game bridge caps each protobuf ServerUpdate at 508 bytes.
The adapter sends presence as a separate additive ServerUpdate rather than
rewriting or truncating the original game update. It prioritizes nearby
players and caps the remote-player set at the MMO v1 board limit of 15.

### Scope and remaining integration

The adapter itself implements only the shared player-presence subset. The
loopback development gateway in `qemu/gblink_mmo_gateway.py` proxies the
original GB-Link `login~~` / `create~~` account controls and binary game
payloads to the upstream service, then opens a separate MMO v1 presence
connection only after the upstream login reply is exactly `success`. It
does not replace GB-Link authentication or send account tokens to the MMO
presence service. Before forwarding PlayerStatus, it removes only the reserved
synthetic-avatar interaction ID; other protobuf fields are retained.

This gateway is a development/integration proxy, not a production service.
Browser traffic requires a managed TLS reverse proxy, and the unauthenticated
MMO v1 endpoint must remain private and network-restricted.

The adapter does not translate inventories, skill progression, NPCs,
resources, bank actions, dialogue, teleports, or GB-Link-specific object
interaction. Those remain part of the original GB-Link game protocol. The
current default map namespace is isolated; players from Emerald and GB-Link
will not appear together until a verified map and coordinate binding is
configured. If the upstream map is unknown or has no binding, the adapter
moves that player to a per-player synthetic map (group 0xFF (reserved; explicit map bindings cannot use it)) so it cannot
remain visible at its previous location. The gateway allocates unique
synthetic map numbers for active sessions, including view-mode deployments
where the server assigns every board the same self id. The QEMU tests prove
the simulated gateway and protobuf conversion, not a live GB-Link service,
physical 32-bit SIO, or an end-to-end hardware game.

Run the focused checks with:

```sh
python3 -I qemu/test_gblink_mmo_proto.py
make gblink-mmo-test
```


### Running the GB-Link MMO gateway

The gateway is a loopback development service which proxies the existing
GB-Link game protocol and adds MMO v1 player presence only after the upstream
server replies `success` to `login~~TOKEN`. Account creation is proxied but
does not start a presence session. Account tokens are never sent to the MMO v1
service. The gateway does not replace the GB-Link account server.

A local deployment can run the existing GBAGate test presence service and
the gateway as two separate processes:

```sh
python3 -I qemu/mmo_ws_server.py --host 127.0.0.1 --port 8765 --path /mmo --view
python3 -I qemu/gblink_mmo_gateway.py --listen-host 127.0.0.1 --listen-port 8766 --path /gblink --gblink-upstream wss://gbammoserver.gblink.io --mmo-upstream ws://127.0.0.1:8765/mmo
```

The browser's GB-Link WebSocket URL is then pointed at the gateway's
`/gblink` endpoint (through the same-origin TLS reverse proxy in production).
For a non-loopback listener, specify one or more exact `--allowed-origin`
values. The gateway rejects cleartext `ws://` upstreams except loopback
test endpoints, and does not implement inbound TLS itself.

The gateway accepts repeatable `--map-binding GBMAP:GROUP:NUMBER:X_OFFSET:Y_OFFSET`
arguments for verified cross-game mappings. For example, bind GB-Link map 3
(Town) to a chosen MMO map group/number with tile offsets after verifying the
actual map layout and coordinate origin. Omitted bindings keep all three
GB-Link maps in the isolated group 0xFE namespace.

The gateway preserves GB-Link text controls and all game protobuf fields. It
removes only a reserved synthetic MMO avatar id from
`PlayerStatus.interaction_object_id`: those remote WorldObjects do not exist
in GB-Link's own WorldObjectTracker, and forwarding such an id could make
the original game server dereference a missing object. Bank actions and other
PlayerStatus fields remain unchanged byte-for-byte. The browser receives the original
ServerUpdate first, then independent additive ServerUpdate messages for
remote figures and server-issued corrections. Both stay within the 508-byte
GBA receive payload limit.

The default GB-Link map namespace (group 0xFE) is not present in the
Emerald collision database. The shared MMO server therefore applies player
occupancy checks to these clients but cannot validate GB-Link walls, one-way
edges, or map-specific warp rules. The original GB-Link game continues to
handle its own map movement; shared static collision validation requires
verified GB-Link map data in the MMO server.

The presence connection is opened only after a successful upstream login and
is closed when that login is retried or the browser disconnects. If the MMO
presence endpoint drops mid-session, GB-Link gameplay continues, but presence
is not automatically reconnected until the player logs in again. The MMO v1
presence service itself has no account authentication; do not expose its
WebSocket endpoint publicly. Keep it private to the gateway (or behind
network controls) and put the browser-facing gateway behind a managed TLS
reverse proxy. The current test MMO service still has its existing small
player-capacity and single-threaded development-server limitations.

Focused end-to-end checks:

```sh
python3 -I qemu/test_gblink_mmo_gateway.py
make gblink-mmo-test
```

### CI API and harness follow-up (20 December 2026)

The first CI run that installed the exact pinned `mgbAI` library and headers then failed to compile the GBAGate-native shims: they still targeted the older SIO callback/register names and `mCore` register API. This did not fail the mGBA source build; the `ldd` linkage check and native NovaBoot test were never reached. The correct boundary remains GBAGate shims/adapters here, emulator source changes in `HelaFaye/mgbAI`. The shims now target the pinned `GBA_REG_*` / `GBA_SIO_*` names, `GBASIODriver` callback contract, `mColor` framebuffer type and current register callbacks. CI must still verify compile and runtime behavior before any pass is claimed.

The same CI attempt exposed two independent harness issues. SkAIEmu's `/read_byte` header response carries a trailing NUL, which the HTTP smoke check now removes before comparing the 16-byte header; the smoke remains an optional non-blocking single-console diagnostic and its actual outcome is recorded in the summary. The Celio compatibility suite now patches only the generated server bundles to accept `CELIO_PORT`, allocates a loopback ephemeral port once per run, and passes that port to all HTTP/WebSocket clients. No upstream Celio source is modified and the workflow no longer lowers the runner's privileged-port threshold. Both fixes still require a green run on the updated branch head.

### First pinned-mGBA integration regression result (20 December 2026)

CI run `50737429258` passed the exact pinned mgbAI headless build/install, Emerald ROM build, SkAIEmu build + corrected HTTP smoke, Celio compatibility, and board checks. Its native NovaBoot multi-core Emerald regression failed; dependent shared-overworld and accurate carrier-touch mGBA checks were skipped. The current result does not identify whether the native failure is in shim build/linkage, ROM/save preparation, payload boot, game state, or runtime cable/agent behavior. Keep those distinctions unresolved until the failing step's output is available.

The first combined job-log response was truncated by the large Emerald asset-build output before the native step, and no native board console artifact was produced. CI now retains the Emerald build log separately and writes native-step stdout/stderr to `build/novaboot-native-ci.log`, prints its tail on failure, includes that tail in the job summary, and uploads it with `ldd` reports. The non-blocking Emerald battle diagnostic's actual outcome is recorded explicitly as well.
