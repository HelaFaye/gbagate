# DIY carrier boards: design

Two first-version boards, both built around the ESP32-S3 Supermini and
both made of breakouts on 2.54 mm headers, so they can be built by hand.
Both are powered only from USB-C, with no battery.

| | touch carrier | knob carrier |
|---|---|---|
| MCU | ESP32-S3 Supermini | the same |
| link | up to 3 GBA link ports, one Multi-Play chain | the same |
| Battle Chip | the reader board, MCP23017 on board, over I2C | the same |
| display | 2.4"–3.2" 320x240 SPI panel, ILI9341 or ST7789, with its XPT2046 touch controller | 2.0" 240x320 ST7789V module with an EC11 encoder and two keys |
| card | the panel module's own micro SD slot | a micro SD breakout |
| input | touch | the module's encoder and two keys, direct |
| build flag | `BOARD_CARRIER_TOUCH` | `BOARD_CARRIER_KNOB` |

The pin maps are in `port/esp32s3/board.h`, and `test/test_board.c` checks
them. They must not collide, must use only pins the Supermini brings out,
must stay off the strapping and USB pins, and must leave UART0 (43, 44) as
UART0. Nothing here has been built yet; see "Firmware still to write" at
the end.

## The Supermini's pins

The Supermini has two rows of pins:

- **The edge rows** (the two pin headers): GPIO 1–13, 43 (TX) and 44 (RX),
  plus 5V, GND and 3V3.
- **The inner rows** (through-holes on the underside): GPIO 14–18, 21, 33,
  34, 37 and 38 on one side, and 35, 36, 39–42 and 45–48 on the other.

Pins left alone:
- **45 and 46** are strapping pins.
- **48** is the board's own RGB LED. Its pad also sits at the top edge, but
  using it for anything else drives the LED's data input too.
- **0** is BOOT, and **19 and 20** are USB.
- **33–37** are free only because the Supermini's ESP32-S3FH4R2 has quad
  PSRAM. A module with octal PSRAM uses them, so check the chip marking if a
  different Supermini turns up.

The core signals (link port 1, the SPI bus, the panel and I2C) stay on the
edge rows, where they were. The inner rows take the rest. That leaves 43 and
44 as UART0, the console or the bridge UART: the ROM prints its boot banner
on 43 at every reset, so nothing else should sit there. It also leaves
GPIO 3, a strapping pin, unused.

**For the carrier's footprint:** fit headers to the inner rows the same way
as the edge rows, and plug the Supermini into sockets. Measure the inner
row's spacing from the edge rows on your board before laying out the PCB:
if it is not on the 2.54 mm grid, give it its own pads and route them.

## Pin map

| GPIO | row | touch carrier | knob carrier |
|---|---|---|---|
| 1 | edge | I2C SDA | I2C SDA |
| 2 | edge | I2C SCL | I2C SCL |
| 4 | edge | link SC (all ports) | link SC (all ports) |
| 5 | edge | link SD (all ports) | link SD (all ports) |
| 6 | edge | SI1: port 1's GBA's SO (the socket's pin 3) | SI1: port 1's GBA's SO (the socket's pin 3) |
| 7 | edge | SO: to port 1's GBA's SI (the socket's pin 2) | SO: to port 1's GBA's SI (the socket's pin 2) |
| 8 | edge | SI2: port 2's SO | SI2: port 2's SO |
| 9 | edge | LCD DC | LCD DC |
| 10 | edge | LCD CS | LCD CS |
| 11 | edge | SPI MOSI | SPI MOSI |
| 12 | edge | SPI SCK | SPI SCK |
| 13 | edge | SPI MISO | SPI MISO |
| 43, 44 | edge | UART0 (console, or the bridge UART) | UART0 |
| 14 | inner | SI3: port 3's SO | SI3: port 3's SO |
| 15 | inner | SD CS | SD CS |
| 16 | inner | touch CS | encoder A |
| 17 | inner | touch IRQ | encoder B |
| 18 | inner | LCD reset | LCD reset |
| 21 | inner | backlight (PWM) | backlight (PWM) |
| 33 | inner | spare | encoder push |
| 34 | inner | spare | confirm key |
| 35 | inner | spare | back key |
| 36 | inner | Battle Chip board INT | Battle Chip board INT |
| 48 | LED | the Supermini's own LED | the same |

Spare on both boards: GPIO 3 (strapping, so outputs only and pulled up),
37–42 and 47. That leaves room for a second SD path for GB-Link's GBC
cables, an infrared emitter, or the sleek version's extra parts.

## The link ports: one chain

A Multi-Play cable passes a "your turn" signal along the units: each GBA's
SO feeds the next one's SI, while SC and SD are shared by all. The parent is
the unit whose SI is low. The carrier wires its three ports as that chain
with the board at both ends:

```
            SC, SD  ──────┬─────────────┬─────────────┬──── GPIO 4, 5
                          │             │             │
 GPIO 7 (SO) ──► SI ┌─────┴──┐  SI ┌───┴────┐  SI ┌───┴────┐
                    │ port 1 │ ┌──►│ port 2 │ ┌──►│ port 3 │
                    └───┬────┘ │   └───┬────┘ │   └───┬────┘
                     SO │      │    SO │      │    SO │
                        ├──────┘       ├──────┘       │
 GPIO 6 (SI1) ◄─────────┘              │              │
 GPIO 8 (SI2) ◄────────────────────────┘              │
 GPIO 14 (SI3) ◄──────────────────────────────────────┘
```

What that gives:

- **Port 1 is wired exactly like the single port always was**: the board's
  SO goes to the GBA's SI, and its SO comes back on SI1. Every one-cable
  mode runs there unchanged, including the 2-player link, the Wireless
  Adapter, multiboot, Battle Chip Gate, infrared and the printer.
- **Three local GBAs plus the board as player 4.** The board holds its SO
  low, so port 1's GBA is the parent. The board waits for SI3 (port 3's
  turn ends) and then answers in slot 3.
- **Fewer local GBAs, remote players in the other slots.** The board
  answers each slot after the last local GBA, timed from that GBA's SI
  line. Or it takes slot 0 itself: it drives SC as the parent and releases
  port 1 with its SO.
- **Fill the ports in order.** An empty port 2 leaves port 3's SI floating.
  100 kΩ pull-downs on SI2 and SI3 make an empty port read as absent, which
  is half of how the board counts the GBAs it has (`gblink_cable_gbas`).
  The other half is the handshake words (`mp_detect` in `src/mp_relay.c`).

**Each socket is wired as a GBA's own socket is**, because a cable plugs into
it as it plugs into a GBA: pin 2 (SO) is this side's output and pin 3 (SI)
its input, and the cable crosses 2 and 3 to the GBA at its far end. So the
board's SO (through R3) goes to port 1's pin 2, and port 1's GBA's SO comes
in on its pin 3. GB-Link's DIY board, with the same socket footprint, does
the same: its firmware drives the socket's pin 2 (`third_party/gblink-firmware`,
`src/module/gb.cpp`: `PIN_SOUT 2`, an output) and reads pin 3. The carrier's
netlist had these the other way round until 24 December 2026, which through a
standard cable would have put the board's output on the GBA's. The mini
board's wiring (`doc/BOARD-MINI.md`: SI to GPIO 6, SO to GPIO 7, against a
breakout labelled from the socket's side) was already right.

Per line, on the carrier: 100 Ω series resistors on everything the board
drives (SC, SD, SO), against ringing on a long cable. Leave the link port's
VCC pin unconnected, as Nintendo's cables do. Each GBA powers itself.

GBA links are 3.3 V, so no level shifting is needed. A Game Boy or Game
Boy Color is 5 V and must not be connected without a shifter
(`doc/GBLINK.md`, Wiring). Whether a GBA running a Game Boy game raises its
link port to 5 V is not established: measure it before connecting one.

Port breakouts: any GBA link socket breakout (SC, SD, SI, SO, GND), on
a 1x6 header. Optional footprint: a 4-line TVS array (SRV05-4 or similar)
on each port, since the ports are the board's exposed connectors.

## The Battle Chip board

One MCP23017 at **0x20** (A0–A2 to ground), wired as `src/mcp23017.c`
expects:

| expander | Battle Chip slot |
|---|---|
| GPA0–GPA7 | pads 1–8 |
| GPB0–GPB2 | pads 9–11 |
| GPB3 | Advance/Progress slot detect switch (to ground when seated) |
| GPB4 | Beast Link slot detect switch |
| GPB5–GPB7 | spare |

The internal pull-ups are used. Both slots share the eleven pad lines
(`src/chip_slot.h` explains why that is safe).

**Connector to the carrier:** 1x6 at 2.54 mm (or JST-PH 6 for a cable):
`3V3, GND, SDA, SCL, INT, 5V`. INT is the expanders' interrupt, open-drain
and shared, on GPIO 36 with a 10 kΩ pull-up on the carrier. It tells the
firmware a chip went in or came out without polling the bus. The carrier
has the bus's only pull-ups (4.7 kΩ). The board's own footprints for them
stay unpopulated, because two sets in parallel are too strong for the
MCP23017's 400 kHz.

**Later, as a controller:** face and shoulder buttons on the same
connector, through a second expander on this board at **0x21**. (That is
where `buttons_mcp.c` already looks for buttons.) Its INT joins the shared
line, so the connector does not change.

## The touch carrier

**Panels.** The red 2.8"/3.2" ILI9341 modules and the DIYables 2.4"/2.8"
ST7789 touch modules carry the same 14 signals in the same order:
`VCC GND CS RESET DC SDI SCK LED SDO T_CLK T_CS T_DIN T_DO T_IRQ`. The
DIYables module lists them bottom to top. Their card slot has its own
4-pin header (`SD_CS SD_MOSI SD_MISO SD_SCK`). One 1x14 socket and one
1x4 fit all of them.

| module pin | carrier |
|---|---|
| VCC | **5V** (the module's regulator; leave its J1 3.3 V jumper open) |
| CS / DC | GPIO 10 / 9 |
| RESET | GPIO 18, with 10 kΩ to 3V3 so the panel stays out of reset while the GPIO floats at boot |
| SDI, SCK | MOSI, SCK |
| LED | through a P-channel MOSFET (AO3401 or similar) from 3V3, with its gate on GPIO 21 and 10 kΩ to 3V3, so the backlight starts off and dims by PWM. The backlight draws 30–60 mA, more than a GPIO may source |
| **SDO** | **not connected.** On many of these modules the panel's SDO does not let go of MISO when its CS is high, which corrupts the touch and card reads. The firmware never reads the panel |
| T_CLK, T_DIN, T_DO | SCK, MOSI, MISO |
| T_CS | GPIO 16 |
| T_IRQ | GPIO 17: low while touched, so the controller is read only then |
| SD_CS / MOSI / MISO / SCK | GPIO 15 / MOSI / MISO / SCK |

ILI9341 or ST7789 cannot be told apart without reading the panel, and the
panel is not read. So it is a setting, with a test pattern to confirm it.

## The knob carrier

**Panel module (2.0" ST7789V, EC11, two keys).** The panel's SPI pins
(`SCL/SDA`, which here are SCK/MOSI) go to the shared bus. Its other pins:

| module pin | carrier |
|---|---|
| CS | GPIO 10 |
| DC | GPIO 9 |
| RES | GPIO 18, with 10 kΩ to 3V3 |
| BLK | GPIO 21, through the same MOSFET as on the touch carrier, or direct if the module switches its own backlight |
| encoder A, B | GPIO 16, 17. The encoder's common goes to ground and the internal pull-ups are used. The ESP32-S3's pulse counter decodes them, as on the devkit |
| encoder push | GPIO 33 |
| confirm, back keys | GPIO 34, 35 (to ground) |

The panel and the input are direct, so this board needs no expander of its
own.

**Card:** a micro SD breakout on the shared bus, with CS on GPIO 15. Use a
3.3 V breakout, or a 5 V one with its own regulator and buffer on the 5V
rail.

## Power

USB-C on the Supermini is the only input. Its 3.3 V regulator (500 mA
class) feeds the ESP32-S3, the expanders and a 3.3 V card. The panel module
is fed from 5 V through its own regulator, which keeps the backlight off
the Supermini's regulator.

| | typical | peak |
|---|---|---|
| ESP32-S3, WiFi on | 100 mA | 350 mA (transmit) |
| card, writing | 30 mA | 100 mA |
| expanders | 2 mA | 2 mA |
| **3.3 V rail** | **~130 mA** | **~450 mA** |
| panel and backlight (from 5 V) | 60–90 mA | 100 mA |

Bulk capacitance: 47 µF on 5 V at the panel header, and 10 µF plus 100 nF
at each breakout's 3V3 pin.

## USB-C

The ESP32-S3 has one USB port. On these boards it is the Supermini's own
USB-C, which carries the gbagate interfaces (GB-Link vendor and CDC, USB
storage) and the power. On the sleek version, the "two clearly labelled
USB-C ports" can be one data-and-power port wired to the S3's USB pins, and
one power-only port. Both feed 5 V through diodes or an ideal-diode OR, and
the power-only port's data pins stay unconnected. A second data port would
need a USB hub chip.

## The UI on 320x240

The UI is written for a 128x128 panel. Its sizes are compile-time
constants (`src/ui_list.h`: 12-pixel rows, a 14-pixel header and an
18-pixel footer), and its input is buttons and an encoder.

**Not touch-friendly yet.** On a 2.8" 320x240 panel a pixel is about
0.18 mm, so a 12-pixel row is about 2 mm. A comfortable touch target is
7–9 mm, which is 40–48 pixels. Scaling the current screens up does not
work either: 2x is 256x256, which does not fit 240 lines.

**What runs now** (`src/touch_pad.c`, `port/esp32s3/lcd_ili9341_esp32s3.c`,
`port/esp32s3/touch_xpt2046_esp32s3.c`): the 128x128 UI scaled by 15/8 into
the 240x240 square in the middle of the landscape panel, with five touch
keys in the 40-pixel strip either side. Each key is 40x48 pixels, about
7x9 mm, the size a finger can hit. The keys are the ten buttons of the
d-pad boards (INPUT_DPAD5):

| left | | right | |
|---|---|---|---|
| `<` TAB | tab left | `>` TAB | tab right |
| `L` PG UP | page up | `A` OK | select, send |
| `^` | up | `B` BACK | back |
| `v` | down | `SEL` FAV | favourite |
| `R` PG DN | page down | `ST` MENU | sort, options |

**The keys are a stand-in**, and Diagnostics says so ("input touch keys*"):
they make a touch panel work a UI built for buttons, until there is one built
for touch (below). A touch is a button held for as long as the finger stays on it, so every
screen, its hints ("A send", "B back") and its long presses work as they
do with switches. A held key is drawn lit on the panel's next flush, so a
press that changes nothing on screen (down at the end of a list) is not
lit until something else is drawn. Text at 15/8 is 13 pixels
high, about 2.4 mm. The touch calibration defaults to a 2.8" module's
plates (200 to 3900 raw on both axes, X along the long side); a module
that reads otherwise needs `tp_cal_t` changed until the calibration
screen exists.

Checked on qemu_esp32 (`qemu/accurate.sh boot gate carrier-touch`):
- The picture comes off the emulated glass: the 15/8 scaling (every
  doubled line is a true copy), the keys, and the theme's colours.
- A touch on a key lights it and moves the menu; lifting the finger
  releases it.
- Touch alone reaches Send Program, which lists the program on the SD card.

Not yet on a real panel.

What a UI made for touch would need, beyond this:

1. The layout's sizes come from the board, and every screen is drawn from
   them. `test_screens` renders the whole gallery at both 128x128 and
   320x240, and checks each screen at both.
2. A 2x font for the large panels: the current font, doubled.
3. Touch events in `ui_event.h`: tap at (x, y), drag and release. Lists
   map a tap to a row, and a drag to a scroll.
4. On-screen Back and OK buttons in the footer, because touch has no keys.
5. The Battle Chip gate screens and the chip list shown as touch targets.

The knob carrier's 240x320 panel needs steps 1 and 2. Its input is the
encoder, which the UI already supports.

## Footprints and 3D models

`hw/parts/parts.json` lists the carriers' parts: for each, the footprint and
3D model, where they come from, the library release, the license, and how far
the part is verified. `tools/hw_parts.py fetch` downloads them at the pinned
releases into `hw/lib/third_party` (attribution in its `README.md`) and
records each file's SHA-256 in `hw/parts/lock.json`; `tools/hw_parts.py
verify` checks, offline, that every file matches the lock, that each
footprint's pads match what parts.json expects (count, pitch, span), and that
each model is a STEP file and the one the footprint names. CI runs it in the
host job, with `test/test_hw_parts.py` (the checker fails on a changed file,
a pad moved or removed, a non-STEP model, a missing file;
`test/mutants/hw_parts.json`).

**Library parts (verified against the part's standard dimensions):** the
2.54 mm sockets for the Supermini's edge rows (1x9), the panel (1x14 and 1x4),
the link ports and the Battle Chip connector (1x6); JST-PH 6 for the Battle
Chip cable; SOT-23 (AO3401), SOT-23-6 (SRV05-4); 0805 and 1206 passives; M3
holes. All from the KiCad libraries 10.0.9, with their STEP models. The GBA
link socket's footprint is Gekkio's (`GameBoy_LinkPort_MGB_Horizontal`, as on
`hw/lib/GB-BRK-LINK-B`): no 3D model of the socket is published.

**Modules (nominal, to be measured):** the Supermini, the panel modules, the
knob module and the micro SD breakout. No vendor drawing exists for any of
them, and published sizes disagree (the Supermini: 22.52 x 18 mm in its
listing's text, 23 x 18 in its drawing, 23.67 x 18.50 as measured by another
project). parts.json lists what to measure on each before a layout uses it;
for the Supermini, the checklist below.

### The GBA link socket's footprint and model

The touch carrier uses GB-Link's footprint and model for the link port
(`GB-Link/GB-Link-USB-DIY`, MIT, pinned at 863308130 in `hw/parts/parts.json`,
part `link_port_connector`): GB-Link's DIY adapter is built on it, with the
replacement sockets sold today. Its pads are Gekkio's numbering on the same 2 mm
grid turned 90 degrees (1 VCC, 2 SO, 3 SI, 4 SD, 5 SC, 6 GND), with the shell's
legs 10 mm apart (Gekkio's MGB footprint, kept for GB-BRK-LINK-B: 9 mm, a
different spot). Its model is the socket's outer form, solid at the front;
`tools/hw_models.py` refines it subtractively (a derived work under the same
licence, credited in `hw/lib/gbagate/README.md`): nothing added, the details cut
from it: the opening around the tongue from Andrew May's "GBA link port" drawing
(2001, in Reiner Ziegler's archive: `github.com/gb-archive/reinerziegler`,
`GBA/GBAlinkport.pdf`: 9 x 5 mm, the 3 mm key notch under the ridge, the 6 x 1.5 mm
tongue left standing), the tongue's front set back; from sellers' photos (shared
23 December 2026, read allowing for their perspective) the opening as the
sheet's whole inside (their outline 0.4 mm in, 9.6 x 5.4 mm: only the sheet's
thin edge shows at the front; Andrew May's 9 x 5 mm agrees within half a
millimetre), C-shaped latch slots and dimples in the side walls, three contact
slots at the back, and the plastic standing out of the shell there; what is left is split into a 0.4 mm sheet-metal shell
following their outline (their legs' thickness), the plastic body and the block
holding the pins, and gold (the contacts, the rear blades, the pins). The depths,
the tongue's setback, the slots and the dimples are estimated.

The cable's plug, PCB-mounted (for a board that plugs straight into a GBA), is
`loopj/gba-link-port` (commit 4c26b5c): recorded with its files' hashes under
`references` in `parts.json`, not copied, because it states no licence.

To settle what is estimated, measure a socket. With calipers, on a socket you have (loose, or on
a GB-BRK-LINK-B), pins down, mouth facing you, from pad 1:

- [ ] Body width (across the mouth), depth (front face to back) and height
      above the PCB
- [ ] The front face's distance from pad 1, and from the PCB edge on a breakout
- [ ] The mouth: width, height, depth, and the height of its centre above the PCB
- [ ] The tongue or blade inside it, if any: width, thickness, how far in
- [ ] The shell's tabs: where they leave the body, their width and thickness
- [ ] The pins: length below the body, cross-section
- [ ] A photo of the front and one of the side

### Measuring a Supermini

Measure the board you will build with: Superminis from different sellers
differ, and nothing here is verified until one is measured. Calipers
(0.02 mm) and a loupe or a phone camera are enough. Work with the board
flat, top side up, USB-C at the bottom, and take every position from the
**bottom-left corner of the PCB** (x to the right, y up, in mm). Measure each
length twice and record both; repeat on a second board if you have one.

Identify the board first:

- [ ] Seller, listing and order date
- [ ] Silkscreen and revision on the back (e.g. `HW-747 V0.0.2`)
- [ ] Chip marking: `ESP32-S3FH4R2` (quad PSRAM: GPIO 33-37 free, as the
      pin map assumes). A different marking (octal PSRAM) changes the pin
      map: stop and check "The Supermini's pins" above.
- [ ] Antenna type: ceramic chip (colour, size, any marking) or PCB trace

Outline and thickness:

- [ ] PCB length (y) and width (x), at the board edge, not the USB shell
- [ ] PCB thickness
- [ ] How far the USB-C shell overhangs the bottom edge
- [ ] Tallest part on top (usually the USB-C shell) and on the bottom, above
      the PCB surface

The edge rows (9 holes each side):

- [ ] Centre of the first hole (nearest USB) in each row: x and y
- [ ] Centre of the last hole in each row: y (pitch = span / 8; expect 2.54)
- [ ] Row spacing, centre to centre (the left row's x to the right row's x)
- [ ] Hole diameter, and whether the holes are castellated (cut through the
      edge) or full holes
- [ ] Which hole is which signal, against the silkscreen: GPIO 1-13, 43,
      44, 5V, GND, 3V3 (compare with `port/esp32s3/board.h`)

The inner rows (the through-holes on the underside):

- [ ] Centre of every inner hole, and which GPIO it is (14-18, 21, 33, 34,
      37, 38 on one side; 35, 36, 39-42, 45-48 on the other)
- [ ] Whether they sit on the 2.54 mm grid of the edge rows: if not, the
      carrier gives them their own pads (see "The Supermini's pins")

The antenna and what is near it:

- [ ] The antenna's outline: its near and far edge (y) and its sides (x)
- [ ] Where the module's ground copper ends below it (the bare area's y),
      top and bottom, by eye or by light through the board
- [ ] Any matching parts next to it (the small passives between the chip
      and the antenna): position
- [ ] The nearest edge-row holes to the antenna: their y

Record the results in `hw/parts/parts.json`, under the module's entry, as
`measured` (each value with its unit), set its `status` to `measured`, and
note the board's identity; a photo of each side with a ruler in frame helps
the next reader. Then the module footprint and the antenna simulation
(`hw/sim/antenna_placement.py`: `MOD_W`, `MOD_L`, `PIN_X`, `PIN_Y`,
`GND_END`, and the antenna's place) take the measured values instead of the
nominal ones.

## The touch carrier's netlist

`hw/carrier-touch/carrier_touch.py` is the touch carrier's circuit as code: the
parts above, their footprints from `hw/parts`, and the nets, written as a KiCad
netlist (`hw/carrier-touch/carrier-touch.net`, 25 parts, 26 nets) for the PCB
editor's netlist import (`hw/carrier-touch/fp-lib-table` points the project at
`hw/lib/third_party`). `test/test_carrier_netlist.py` checks it against
`port/esp32s3/board.h` as the firmware build sees it (`-DBOARD_CARRIER_TOUCH`):
every pin the firmware uses reaches its GPIO on the net its job needs, nothing
else is on the Supermini, and BOOT, the strapping pins, USB, the RGB LED and
UART0 stay free; and against this document: the link chain, series resistors,
pull-downs and open VDD, the panel's 5V, open SDO, backlight FET and pull-ups.
`test/mutants/carrier_netlist.json`: 7 of 7 caught.

The first version fits **one GBA link socket** (`LINK_PORTS = 1`, 23 December
2026), on the carrier itself (Gekkio's MGB footprint, its shell on ground) rather
than on a GB-BRK-LINK-B breakout. The firmware keeps its three-port chain
(`BOARD_LINK_PORTS 3`): SI2 and SI3 keep their 100 k pull-downs, so it reads the
ports that are not there as absent. The netlist takes up to three.

The Supermini is one part whose pads are named by what they carry (`GPIO4`,
`5V`, ...). Which hole carries which signal belongs to its footprint
(`gbagate:ESP32-S3_SuperMini_Socketed`), to be made from a measured board, so
no unmeasured pinout is in the netlist. In KiCad 10.0.9
(`hw/carrier-touch/load_netlist.py`, with KiCad's own `pcbnew`), the netlist
loads (with the three ports it had then): 28 footprints and 91 pads on their nets, U1 pending; the design rules
then report only what an unplaced, unrouted board has (overlaps, no outline,
65 unconnected items). The AO3401's and SRV05-4's pin numbers are to be checked
against their makers' datasheets before parts are ordered.

**Draft layout, on nominal dimensions (not for fabrication).**
`hw/carrier-touch/draft_layout.py` (KiCad's `pcbnew`) places the board and
attaches every part's 3D model. Nothing is routed; the Supermini's pads carry
no nets. The arrangement asked for (23 December 2026): the 2.8" **MSP2807**
(ILI9341) in landscape over most of the front, the assembly no bigger than the
screen module, USB-C and the SD card slot along the top, one GBA link port at
the bottom.

- **The board is the MSP2807's outline, 86 x 50 mm.** Its geometry is from
  LCDWiki's outline drawing (`MSP2807_Size.pdf`, LCM OUTLINE V1.0) and the
  photo of its back in Akizuki's datasheet (`msp2807.pdf`), read 23 December
  2026 (`hw/parts/parts.json`, `touch_panel_28`): four 3.2 mm holes, 44.00 x
  76.08 mm apart; the 14-pin row 2.00 mm from one short edge, the 4-pin card
  header 3.00 mm from the other; LCD 69.20 mm long, 5.60 mm over the PCB's back.
  The drawing names the driver ILI9341V, Akizuki's datasheet ILI9341.
- **Its card slot is along the top.** The slot is under the screen's PCB and
  opens on a long edge. With the 14-pin header at the left (VCC at the top) it
  is the top edge, and the 4-pin card header comes to the right edge with
  SD_CS at the top. The slot's size and height are estimated from the photo
  (a full-size SD slot, about 27 x 18 mm, under 2.2 mm).
- The screen plugs into a 1x14 at the left and a 1x4 at the right, 11 mm above
  the carrier (8.5 mm sockets + its headers' 2.5 mm spacer). M3 holes at its
  four holes take standoffs between the two boards.
- **The Supermini is soldered flat on the carrier's back, top-left seen from
  the front** (asked for 24 December 2026), turned over about its long axis:
  its parts face out into recesses in the case, its underside lies on the
  carrier's back, its USB-C on the top edge, its antenna end pointing down
  over a cut-out in the carrier's ground. Seen from the front its rows swap
  sides (the 5V row on the left, by the screen's 1x14). Its castellations
  solder to plated holes; its twenty underside pads to plated holes under
  them, soldered from the front (their places are 9veedz's, approximate until
  a board is measured); its USB-C's legs pass through clearance holes. The
  antenna now faces the case, not the screen: case `stacked` (results above)
  modelled it on the front under the screen, so it is to be rerun, with the
  case's resin over the antenna.
- **One GBA link socket** on the carrier itself, its mouth on the bottom edge.
- The Battle Chip connector (J4 or J5) at the right. Each passive sits beside
  what it serves, under the screen: the link's series resistors (R1-R3) in a
  row just inside its TVS (D1); the unused SO2/SO3 pull-downs (R4, R5) on the
  front in the room the Supermini left there; J4's decoupling and pull-ups (C2, C1, R6-R8) in a
  column level with its pins; the 5V bulk (C3) and LCD_RST's pull-up (R10)
  between the screen's 1x14 and the Supermini, by pins 1 and 4; the backlight
  FET (Q1) and its gate pull-up (R9) just below the antenna's ground cut-out,
  the nearest they can sit to pin 8.

### Routing

`hw/carrier-touch/route_board.py` autoroutes the draft with Freerouting
through KiCad's Specctra files, then pours ground on both layers:

    python3 hw/carrier-touch/draft_layout.py build/carrier-touch-draft.kicad_pcb
    python3 hw/carrier-touch/route_board.py export build/carrier-touch-draft.kicad_pcb build/carrier.dsn
    java -Djava.awt.headless=true -jar freerouting-2.1.0.jar -de build/carrier.dsn \
        -do build/carrier.ses --router.job_timeout=00:07:00 --gui.enabled=false
    python3 hw/carrier-touch/route_board.py again build/carrier-touch-draft.kicad_pcb build/carrier.ses build/carrier2.dsn
    (Freerouting again, on carrier2.dsn, to carrier2.ses)
    python3 hw/carrier-touch/route_board.py import build/carrier-touch-draft.kicad_pcb build/carrier2.ses build/carrier-touch-routed.kicad_pcb

Rules: 0.25 mm signal and ground tracks (the pours carry ground), 0.4 mm
+5V and +3V3, 0.2 mm
clearance, 0.6/0.3 mm vias (any board house's 2-layer service). Keep-outs:
no back copper under the Supermini's exposed B+/B- pads; no tracks under its
antenna nor within 6 mm of it past the module; the rest of the cut-out
carries tracks but no pour. Tracks and tented vias run under the module's
body (solder mask on solder mask). Through-hole ground pins join the pours
solid. Freerouting 2.1.0 is the last release on Java 21 (2.2 and later need
Java 25); headless it ignores `-mp`, and it can save a less complete board
than the best it reached, hence the second pass.

The routing (24 December 2026, on the laptop): 367 tracks, 62 vias (38 of
them ground stitching), 1601 mm of track; KiCad's DRC finds no unconnected
items and no violations but the Supermini's footprint library (it is built by
the script). On the way: the carrier first had no lands under the module's
castellations (only plated holes at its full holes, which without pins leave
solder to bridge two holes): each edge contact now has a 1.5 mm land on the
back running 1.3 mm past the module's edge, where the iron goes. The module's
corner of ground was fenced off by tracks until ground's own tracks went to
signal width (the pours carry it); power went to 0.4 mm so the last two
power connections fit; a 0.5 mm ring along the board edge keeps tracks off
it. Not for fabrication: everything rests on NOMINAL dimensions and the
user's working figures for the Supermini.

The 3D models (`tools/hw_models.py`, `hw/lib/gbagate/README.md`) are in colour,
one file per colour. The Supermini's places come from the board's own design
render (DeepBlue Embedded's ESP32-S3 Super Mini page: a straight-down render,
scaled 29.94 px/mm along and 30.41 px/mm across, its outlines measured by colour
and the model overlaid on it to check), checked against photos of the user's own
HW-747 (the same layout), with parts from its schematic (dated 2024-10-08): a
black board 23.5 x 18 mm, castellated edge rows, the USB-C 1.4 mm past its end (those three
the user's working figures until the board is measured),
BOOT and RESET dome switches (3 x 2 x 0.6 mm) either side of the 2016 40 MHz
crystal, the ME6217C33 regulator and TP4054 charger (SOT-23-5), the
ESP32-S3FH4R2 turned 45 degrees, the WS2812 (GPIO 48), a BAT60 diode, and the
ANT-C3 ceramic antenna across the far end **off-centre towards the TX row** (the
antenna simulations centre their stand-in on the module: a case to rerun).
Underneath, the inner GPIOs are solid pads, not holes, and B+/B- square pads.

The script's own checks pass (the mouths and headers on their edges and rows,
the holes, sockets and Supermini clear of each other, nothing else in the
ground cut-out, the USB-C under the screen and its card slot); KiCad 10.0.9's
design rules report only the placeholder Supermini's missing library.
Earlier arrangements (116 x 92 mm with three breakouts, a portrait one, a
carrier-mounted micro SD socket) are in the history of this file and
`draft_layout.py`.

To see it in 3D, render the saved board with KiCad:
`kicad-cli pcb render --side top --quality high --perspective --rotate '-40,0,20' -o render.png carrier-touch-draft.kicad_pcb`.
Where `~/.config` and `~/.cache` are read-only (Claude's sandbox on the laptop),
point KiCad's settings and 3D cache into the project with `KICAD_CONFIG_HOME`
and `KICAD_CACHE_HOME`; without a writable cache it renders the bare board.

**Next, for the layout:** the Supermini's footprint from its measurements; the
screen's card slot and height checked on the module bought; routing. The
`stacked` case ran (below): the screen 11 mm over the antenna costs no
measurable efficiency.

## CRADL: Conformal Relief and Direct Contact Layout

The name (the user's, 24 December 2026) for how the touch carrier and its case
are made together: the case touches the board directly, its solder mask against
the resin, and is relieved conformally round everything that stands off the
board, so the board needs no standoffs on that side and the case holds it flat.
The board is laid out for it, and the case is generated from the board.

Searched before naming it (24 December 2026): KiCad-to-enclosure tools exist,
but none found does this. [TurboCase](https://codeberg.org/MartijnBraam/TurboCase)
([Hackaday](https://hackaday.com/2024/06/03/turbocase-generates-a-pcb-shell-for-you))
stands a board on posts and cuts openings for connectors flagged with a height;
[OpenSCAD parametric generators](https://makerworld.com/en/models/3109619) work
from measured board sizes; a [FreeCAD workflow](https://hackaday.com/2020/07/07/designing-3d-printed-enclosures-for-kicad-pcbs)
builds an enclosure by hand round KiCad's STEP. RevK's PCBCase (now on Codeberg,
which refused this session's address) generates cases from KiCad boards and may
be the nearest; it was not read.

What makes a board CRADL:

- **One side is flat for the case.** Everything that stands off that side
  (here: the Supermini, soldered flat on the back, and the through-hole joints)
  gets a recess the shape of its model, a clearance round it (0.25 mm until the
  resin's shrinkage is known).
- **What radiates gets air, not resin.** The antenna gets a pocket in the case,
  sized by simulation (cases `back`, `back_pocket*`).
- **The board is laid out with the case in mind**: tented vias and tracks may
  run where the case presses (solder mask on resin), lands for a flat module's
  castellations run past its edge where an iron can reach, connectors face
  openings in the walls.

The tools, in order (all in the repository):

1. `hw/carrier-touch/carrier_touch.py`: the netlist, checked against
   `port/esp32s3/board.h` (`test/test_carrier_netlist.py`).
2. `hw/carrier-touch/draft_layout.py`: the board, every part placed, the
   keep-outs; `tools/hw_models.py` the parts' 3D models.
3. `hw/carrier-touch/route_board.py` with Freerouting 2.1.0: routes, pours
   ground, stitches (Routing, above).
4. `hw/sim/antenna_placement.py`: the antenna in its real surroundings,
   case resin included.
5. `tools/case_model.py`: the case, from the board's stack, the module's own
   model, the through-hole joints and the pocket; every dimension a named
   parameter at its top.
6. `hw/carrier-touch/render_case.py`: the case on the routed board for
   `kicad-cli pcb render`, in place or pulled apart.

For another board: give `case_model.py` its outline and stack, the model and
place of whatever lies on the flat side, its through-hole joints (read from its
routed board), its openings and its pocket. The scripts are still written
round this carrier; making them take a board's file as input is the next step
of generalising them.

## Antenna placement (simulation)

`hw/sim/antenna_placement.py` (openEMS FDTD; how to run it in its header and
in AGENTS.md) models the Supermini on its sockets over a 60 x 90 mm carrier:
the module's ground and its 18 header pins, the carrier's ground plane, and,
by case, the display panel's metal. The antenna is a stand-in: a folded
inverted-F in the module's antenna area, because the Supermini's ceramic chip
antenna has no published model. It is much narrower-band than a matched chip
antenna, so what it gives is how each placement moves the antenna's
resonance (to be read against the roughly 100 MHz a chip antenna covers:
Johanson 2450AT18A100, 2400-2500 MHz at 9.5 dB return loss) and how the
radiation efficiency compares. The module's dimensions are nominal. These
results rank placements; they are not the Supermini's performance, which
only the bench can give.

**These results are invalid; do not use them (found 22 December 2026).** A
control run gave the panel-beside cases' resonance shift (+152.5 MHz) with
the panel's mesh lines added and no panel at all
(`panel_meshonly_15`). The shifts come from the simulation grid, which
every case changes, not from the placements. A panel sweep at 5-30 mm, and a
smaller plate, gave the same +130-150 MHz whatever the distance, as an
artifact would. The table and the conclusions below are kept as the record
of that run, not as findings. The model is being fixed (a fixed fine grid
around the antenna in all three axes, shown to converge before any case is
compared), and the comparison will be rerun.

**Grid fixed (22 December 2026, `hw/sim/results/2026-12-22-grid-check.json`).**
With a fixed 0.4 mm grid around the antenna in x, y and z, the same in every
case, the baseline resonates at 2.413 GHz and the mesh-only control at 2.415
GHz: +2.5 MHz, where the old grid gave +152.5 MHz. Both runs stopped at the
900,000-step limit at about -56 dB, short of -60. On a 0.25 mm grid the
baseline resonates at 2.420 GHz: halving the cells moves it 7 MHz, small
against a chip antenna's 100 MHz, so the 0.4 mm grid ranks placements that
differ by more than about 10 MHz. Efficiency is less settled (87.8% on the
finer grid against 91.9%): differences of a few points are within it.

**The placements on the converged grid (22 December 2026,
`hw/sim/results/2026-12-22-converged.json`).** Every case on the fixed 0.4 mm
grid, each stopped at the 900,000-step limit near -56 dB; run partly in the
container and partly on a Ryzen 7 7730U with the same openEMS build (the two
checked against each other):

| case | placement | resonance | shift | radiation efficiency at 2.44 GHz |
|---|---|---|---|---|
| edge (baseline) | module flush with the carrier edge, the carrier ground under the antenna | 2.413 GHz | 0 | 92.4% |
| ground_under | the carrier runs 15 mm on, its ground solid under the antenna | 2.413 GHz | 0 | 89.4% |
| keepout | the carrier runs 15 mm on, its ground cut out under the antenna (30 x 12 mm) | 2.430 GHz | +17 MHz | 96.0% |
| overhang | the antenna end 6 mm past the carrier edge | 2.513 GHz | +100 MHz | 97.3% |
| panel_end_10 | keepout, and the panel starting 10 mm beyond the antenna end | 2.425 GHz | +12 MHz | 93.1% |
| panel_side_3 | edge, the panel 3 mm beside the module | 2.405 GHz | -8 MHz | 90.1% |
| panel_side_15 | edge, the panel 15 mm beside the module | 2.413 GHz | 0 | 91.9% |
| panel_over | edge, the panel stacked over the module and its antenna | 2.430 GHz | +17 MHz | 78.5% |
| notch | the draft layout: antenna end 0.6 mm in from the edge over a 12.4 x 6 mm notch through the carrier, the ground to the notch | 2.408 GHz | -5 MHz | 96.6% |
| notch_keepout | notch, and no carrier ground within 15 mm of it (42.4 x 20 mm) | 2.467 GHz | +54 MHz | 95.8% |
| stacked | the touch carrier as drawn: 86 x 50 mm, the module flat on it over a ground cut-out, the MSP2807 11 mm above (its PCB as solid metal, its LCD frame, its 1x14 beside the antenna) | 2.382 GHz | -31 MHz | ~100% (99.8) |
| stacked_noscreen | the same board without the screen | 2.303 GHz | -110 MHz | ~100% (101.2) |

The two notch cases (23 December 2026, `hw/sim/results/2026-12-23-notch.json`)
ran later on the laptop with the `openems` package, on the same grid; they too
stopped at the step limit, `notch` at -54 dB and `notch_keepout` at -51 dB
(the others near -56 dB).

What they say, within the stand-in's limits (the shifts are this antenna's,
not the chip's; read them against each other and against ~100 MHz):

- **Never put the panel over the antenna.** The only large efficiency loss
  (78.5%, against 89-97% for every other placement).
- **Ground under the antenna is the least efficient board choice** (89.4-92.4%,
  edge and ground_under); a cut-out under it (96.0%) or the antenna past the
  edge (97.3%) is better. That agrees with Espressif's guidance for its modules
  (esp-hardware-design-guidelines, ESP32-S3, PCB layout design): the antenna
  outside the base board, or the board cut away on both sides of and below it.
- **Where the carrier's ground stops tunes the antenna most.** Moving it from
  under the antenna to 6 mm short of it (overhang) shifts the resonance by
  100 MHz, a chip antenna's whole band; the cut-out by 17 MHz. The
  Supermini's matching is fixed on the module and was tuned for an
  environment nobody publishes, so which of these it suits is the bench's to
  say: the first check of a carrier is Wi-Fi signal strength against a bare
  Supermini at the same spot.
- **The draft's notch keeps the baseline's tuning with the cut-out's
  efficiency:** -5 MHz and 96.6%, where the cut-out without a notch is +17 MHz
  and 96.0%. Taking the carrier's ground away for 15 mm around the notch
  moves the resonance +54 MHz for no gain, so the draft keeps its ground up
  to the notch.
- **The Supermini on the carrier's back, under the case** (24 December 2026,
  `hw/sim/results/2026-12-24-back.json`; cases `back`, `back_noresin`). On
  the back with no case the antenna barely moves: 2.380 GHz, -33 MHz, ~100%
  efficiency, as the stacked case. With the case's resin solid against it
  (Blu Clear V2's figures unpublished: permittivity 3.0 and 3.6, loss tangent
  0.03), its resonance falls about 500 MHz, to 1.91 and 1.86 GHz: at 2.44 GHz
  its input resistance is 3-4 ohm and the resin takes about 17%. **Keep the
  resin off the antenna**: with an air pocket over it (`back_pocket`: 20.4 x
  10 mm round the module's antenna end, 3.4 mm deep, under a 1 mm wall) it
  comes back to 2.32-2.33 GHz (-80 to -91 MHz) at about 95% efficiency at
  either permittivity; a wider pocket (24.4 x 15.2 mm) gains only 18 MHz. The
  case takes the small pocket.
  The stand-in is the trace IFA; the real ceramic chip is likely less
  sensitive, but not immune.
- **A chip-shaped stand-in** (23 December 2026,
  `hw/sim/results/2026-12-23-chip-standin.json`): kept to the ANT-C3's
  place on the board's design render (6.8 x 2.0 mm, 2.37 mm towards the TX
  row), under a ceramic block, to rerun the stacked case with the antenna
  where it really is. It does not tune: a fourfold change in the ceramic's
  permittivity moves its resonance about 2% (3.32 to 3.26 GHz, against the
  2.41 GHz needed), with its open end outside the block or inside it. The
  copper sets the resonance; a chip antenna's conductor meanders inside its
  ceramic, and the ANT-C3's is not published. No stacked run was made with
  it. The trace stand-in's feed and short (x -4 mm) are on the TX side,
  near the board's matching parts (about -4.6 mm); its open end runs on
  towards the 5V side, where the chip does not reach. Hardware is the next
  check (the received signal strength with the screen on and off).
- **The stacked touch carrier** (23 December 2026,
  `hw/sim/results/2026-12-23-stacked.json`): the screen 11 mm above the
  antenna costs no efficiency the method can see (both cases read 100% to
  within its 2 points), unlike `panel_over`'s 4 mm (78.5%). Soldered flat,
  on the carrier's FR4, the antenna resonates 110 MHz low; the screen pulls it
  back to 31 MHz below `edge`. With the screen the pattern is directional
  (9.0 dBi against 4.2): signal strength will depend on which way the board
  faces. Both runs stopped with the energy flat, `stacked` at -51 dB (about
  3 dB above the others), and `stacked` shows a second, weak resonance at
  2.615 GHz (R 23 ohm), likely a mode between the carrier's ground and the
  screen. The first check of a built carrier is still Wi-Fi signal strength
  against a bare Supermini, in several orientations.
- **The panel beside or past the end barely matters:** -8 MHz at 3 mm, 0 at
  15 mm, +12 MHz 10 mm past the antenna end, with efficiency within 2 points
  of the baseline. (The invalid run's +130-150 MHz here was the grid.)

**Running it fast (23 December 2026, `hw/sim/results/2026-12-23-openems-bench.tsv`,
`hw/sim/bench_openems.py`).** On a Ryzen 7 7730U (8 cores, 16 threads), openEMS's
default of one thread per hardware thread is slow: FDTD is limited by memory
bandwidth, and 6 threads ran this case at 631-742 MCells/s against 404-407 with
all 16, with identical results; 8 and 12 came between, 4 below. Pass
`--threads 6` there (in the 4-core container, 2 beat 4: the best count is per
machine, so measure it with bench_openems.py). The default engine (`fastest`)
beats `multithreaded` (222) and the experimental `cpu` (133, and its numbers
differ by 1e-6). The Arch package (`hw/sim/openems-arch/PKGBUILD`) at pkgrel 2
runs as fast as the update_openEMS.sh build (650-695 against 655-674); pkgrel 1,
with Arch's `_GLIBCXX_ASSERTIONS` and frame pointers, about 8% slower. The
package's results differ from that build's by up to 3.6e-7 (relative, input
impedance): rounding from other compiler flags, not another answer.

**Benchmarks to come back to** (paused 23 December 2026, to work on the board):
- The GPU engine on the 7730U's integrated GPU (gfx90c): the build-folder openEMS
  has the HIP plugin; Claude's sandbox on the laptop hides `/dev/kfd` and
  `/dev/dri`, so it is run from a terminal:
  `cd gbagate/build/openems && /usr/bin/python3 sim/bench_openems.py bench-idle2 gpu
  --python prefix/venv/bin/python --repeat 2 --steps 30000 -- --engine gpu`
  (if it finds no usable device, again with `HSA_OVERRIDE_GFX_VERSION=9.0.0`).
  Against about 690 MCells/s on 6 CPU threads.
- Install the pkgrel 2 package (`sudo pacman -U` on
  `build/openems/pkg/openems-0.37.0.r102.g37022fc-2-x86_64.pkg.tar.zst`): pkgrel 1,
  installed now, is about 8% slower.
- The MI50 (gfx906) once `mi50-arm` runs HIP on the Orange Pi 5 Plus: openEMS built
  there with `CMAKE_HIP_ARCHITECTURES=gfx906` (its default list leaves gfx906 out),
  checked against the CPU with openEMS's own Engine_Compare test.
- `--threads` defaults to openEMS's all-threads: pick the per-machine best
  automatically, or document it per machine.

Run of 22 December 2026 (`hw/sim/results/2026-12-22.json`; openEMS-Project
71dec6f, openEMS v0.37.0-102-g37022fcd; each case stopped at -60 dB),
**invalid, see above**:

| case | placement | resonance shift | radiation efficiency at 2.44 GHz |
|---|---|---|---|
| edge (baseline) | module flush with the carrier edge, the carrier ground under the antenna | 0 (2.402 GHz) | 93.0% |
| ground_under | the carrier runs 15 mm on, its ground solid under the antenna | 0 MHz | 90.0% |
| keepout | the carrier runs 15 mm on, its ground cut out under the antenna (30 x 12 mm) | +20 MHz | 96.5% |
| overhang | the antenna end 6 mm past the carrier edge | +108 MHz | 97.8% |
| panel_end_10 | keepout, and the panel starting 10 mm beyond the antenna end | +15 MHz | 94.1% |
| panel_side_3 | edge, the panel 3 mm beside the module | +130 MHz | 92.7% |
| panel_side_15 | edge, the panel 15 mm beside the module | +150 MHz | 93.7% |
| panel_over | edge, the panel stacked over the module and its antenna | +248 MHz | 75.2% |

What that run seemed to say (**invalid**: grid artifacts, see above):

- **The carrier's ground and the panel tune the antenna, a lot.** Moving the
  carrier's edge 6 mm, or putting the panel beside the module, shifts the
  resonance by more than a chip antenna's whole band. The Supermini's
  matching is fixed on the module and was tuned for an environment nobody
  publishes, so a placement can leave it mismatched: the first bench check
  of a carrier is Wi-Fi signal strength against a bare Supermini at the same
  spot (see below).
- **Never put the panel over the antenna.** The largest shift (+248 MHz) and
  the only real efficiency loss (75%).
- **Ground under the antenna is the worst board choice** for efficiency
  (90-93%); a cut-out (96.5%) or the antenna past the edge (97.8%) is better.
  That agrees with Espressif's guidance for its modules
  (esp-hardware-design-guidelines, ESP32-S3, PCB layout design): the antenna
  outside the base board, or the board cut away on both sides of and below
  it; keep 15 mm clear of metal in all directions.
- **Unexpected:** the panel 15 mm to the side shifts the resonance more
  than at 3 mm. A large metal plate beside the antenna can resonate with it,
  which could explain this; it is not confirmed. A finer sweep of the
  panel's distance and side (5-30 mm) is the next simulation.

For the touch carrier's layout, the converged run and Espressif's guidance
agree: put the Supermini at a carrier edge with its antenna end past the edge
(or over a ground cut-out if it must sit inside the board, cut on both sides
and below), never put the panel module over the module, and keep 15 mm of
clearance around the antenna (Espressif's figure; the simulation found the
panel beside it harmless from 3 mm, which a bench check should confirm
before the layout relies on it). Then measure: with the carrier assembled, compare RSSI
from a fixed access point, over several minutes at a few orientations,
against a bare Supermini at the same spot. Then do the same with the panel
in place.

## Firmware still to write

- Written for the touch carrier: the ILI9341 driver (ST7789 with
  `-DBOARD_LCD_ST7789=1`), which scales the UI in 30-row chunks with no
  full-frame buffer, and the XPT2046, which is read only while PENIRQ is
  low, with two samples that must agree. Still to write: a calibration
  screen, with the calibration saved, and PWM on the backlight (it is on
  or off today).
- The knob carrier: its encoder's and keys' pins in the input driver
  (`tools/build_hw.sh` does not build it yet), and the chip board's INT
  as a "chip changed" event.
- The three-port PHY is written (`src/mp_bus.c`, and the four-player mode
  in `port/esp32s3/gba_link_esp32s3.c`) and tested against modelled GBAs.
  It still has to be scoped on the carrier, and Link: Online has to start
  it (`doc/MULTIPLAY.md`, "What has to be built").
- Build environments and CI images: `carrier-touch` is built
  (`BOARD=carrier-touch tools/build_hw.sh gate`) and booted on qemu_esp32
  in CI; `carrier-knob` is to come.
- Then the PCB: KiCad, two layers, all headers through-hole.
