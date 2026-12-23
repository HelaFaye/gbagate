#!/usr/bin/env python3
"""carrier_touch.py -- the touch carrier's circuit (doc/CARRIER.md), as code: its parts, their
footprints (hw/parts/parts.json) and its nets, written as a KiCad netlist the PCB editor
imports (File > Import > Netlist). test/test_carrier_netlist.py checks it against
port/esp32s3/board.h, the pin map the firmware is built with.

    python3 hw/carrier-touch/carrier_touch.py [OUT.net]       # default hw/carrier-touch/carrier-touch.net

The Supermini is one part, U1, whose pads are named by what they carry: GPIO numbers
("GPIO4"), 5V, GND, 3V3. Which hole of the module carries which signal is not here: it is
in the module's footprint (gbagate:ESP32-S3_SuperMini_Socketed), which is made from a
measured board (doc/CARRIER.md, "Measuring a Supermini") and does not exist yet. So nothing
here depends on an unmeasured pin order; the PCB editor reports U1's footprint missing
until it does.

The three GBA link sockets sit on the carrier itself (Gekkio_Connector:GameBoy_LinkPort_MGB_
Horizontal, as GB-BRK-LINK-B uses), pins named VDD SO SI SD SC GND from the board's side
(Gekkio_Connector_Specialized's GameBoy_LinkPort), the shell (SH) on ground: the board drives
pin 2 (SO), the cable crosses it to the GBA's SI, the GBA's SO arrives on pin 3 (SI). Sockets
for the modules (the Battle Chip board, the panel) are numbered as the modules' own pins.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

# Footprint library IDs, by part id in hw/parts/parts.json
PARTS = json.load(open(os.path.join(ROOT, 'hw', 'parts', 'parts.json')))
FP = {p['id']: '%s:%s' % (p['lib'], p['name']) for p in PARTS['parts']}
SUPERMINI_FP = 'gbagate:ESP32-S3_SuperMini_Socketed'     # to be made from a measured board

# The Supermini's pads (doc/CARRIER.md, "The Supermini's pins"): the edge rows and the inner
# rows, by what they carry
SUPERMINI_PADS = (['GPIO%d' % n for n in list(range(1, 14)) + [43, 44]] + ['5V', 'GND', '3V3'] +
                  ['GPIO%d' % n for n in (14, 15, 16, 17, 18, 21, 33, 34, 37, 38,
                                          35, 36, 39, 40, 41, 42, 45, 46, 47, 48)])

LINK_PORTS = 1      # link sockets fitted: one in the first version (asked 23 December 2026); the
#                     firmware's chain takes up to three (board.h BOARD_LINK_PORTS), and SI2/SI3 keep
#                     their pull-downs so it reads the missing ports as absent
LINK_PIN = {'VDD': 1, 'SO': 2, 'SI': 3, 'SD': 4, 'SC': 5, 'GND': 6}   # a link breakout's header
CHIP_PIN = {'3V3': 1, 'GND': 2, 'SDA': 3, 'SCL': 4, 'INT': 5, '5V': 6}  # the Battle Chip board's
PANEL_PIN = {name: i + 1 for i, name in enumerate(                     # the touch panel module's
    'VCC GND CS RESET DC SDI SCK LED SDO T_CLK T_CS T_DIN T_DO T_IRQ'.split())}
# The carrier's micro SD socket (Hirose DM3AT): the microSD standard's contacts in SPI mode (to
# check against Hirose's drawing); 9 and 10 are its card-detect switch, left open (no GPIO spare
# is assigned to it)
MICROSD_PIN = {'DAT2': 1, 'CS': 2, 'CMD': 3, 'VDD': 4, 'CLK': 5, 'VSS': 6, 'DAT0': 7, 'DAT1': 8}
# AO3401 (SOT-23): 1 gate, 2 source, 3 drain. SRV05-4 (SOT-23-6): 1 I/O1, 2 GND, 3 I/O2,
# 4 I/O3, 5 VP, 6 I/O4. Both to be checked against the makers' datasheets before ordering.
PFET_PIN = {'G': 1, 'S': 2, 'D': 3}
TVS_PIN = {'IO1': 1, 'GND': 2, 'IO2': 3, 'IO3': 4, 'VP': 5, 'IO4': 6}


class Board:
    def __init__(self):
        self.parts = {}                 # ref -> (value, footprint, description, dnp)
        self.nets = {}                  # net -> [(ref, pin)]

    def part(self, ref, value, footprint, description, dnp=False):
        assert ref not in self.parts, ref
        self.parts[ref] = (value, footprint, description, dnp)

    def connect(self, net, ref, pin):
        assert ref in self.parts, ref
        node = (ref, str(pin))
        for other, nodes in self.nets.items():
            assert node not in nodes, '%s pin %s on %s and %s' % (ref, pin, other, net)
        self.nets.setdefault(net, []).append(node)

    def resistor(self, ref, value, a, b, why):
        self.part(ref, value, FP['resistor'], why)
        self.connect(a, ref, 1)
        self.connect(b, ref, 2)

    def capacitor(self, ref, value, a, b, why, fp='capacitor'):
        self.part(ref, value, FP[fp], why)
        self.connect(a, ref, 1)
        self.connect(b, ref, 2)


def build():
    b = Board()
    b.part('U1', 'ESP32-S3 SuperMini', SUPERMINI_FP, 'the MCU board, on sockets')

    def mcu(net, pad):
        assert pad in SUPERMINI_PADS, pad
        b.connect(net, 'U1', pad)

    for pad, net in (('5V', '+5V'), ('GND', 'GND'), ('3V3', '+3V3')):
        mcu(net, pad)

    # The link ports: one Multi-Play chain (doc/CARRIER.md, "The link ports: one chain").
    # SC and SD shared, driven through 100 R at the board; the board's SO through 100 R to
    # port 1's SI; each port's SO to the next port's SI and back to the board (SI1..SI3);
    # 100 k pull-downs on SI2 and SI3 so an empty port reads absent; VDD left open.
    mcu('LINK_SC_MCU', 'GPIO4')
    mcu('LINK_SD_MCU', 'GPIO5')
    mcu('LINK_SO_MCU', 'GPIO7')
    b.resistor('R1', '100', 'LINK_SC_MCU', 'LINK_SC', 'series, SC (all ports)')
    b.resistor('R2', '100', 'LINK_SD_MCU', 'LINK_SD', 'series, SD (all ports)')
    b.resistor('R3', '100', 'LINK_SO_MCU', 'LINK_SO0', "series, the board's SO to port 1's SI")
    mcu('LINK_SO1', 'GPIO6')           # SI1: port 1's GBA's SO
    mcu('LINK_SO2', 'GPIO8')           # SI2
    mcu('LINK_SO3', 'GPIO14')          # SI3
    b.resistor('R4', '100k', 'LINK_SO2', 'GND', 'pull-down, SI2: an empty port 2 reads absent')
    b.resistor('R5', '100k', 'LINK_SO3', 'GND', 'pull-down, SI3: an empty port 3 reads absent')
    for k in range(1, LINK_PORTS + 1):
        j, d = 'J%d' % k, 'D%d' % k
        b.part(j, 'link port %d' % k, FP['link_port_connector'], 'GBA link socket, port %d' % k)
        b.connect('LINK_SC', j, LINK_PIN['SC'])
        b.connect('LINK_SD', j, LINK_PIN['SD'])
        b.connect('LINK_SO%d' % (k - 1), j, LINK_PIN['SI'])
        b.connect('LINK_SO%d' % k, j, LINK_PIN['SO'])
        b.connect('GND', j, LINK_PIN['GND'])
        b.connect('GND', j, 'SH')          # the socket's shell
        # VDD (pin 1) unconnected, as Nintendo's cables leave it
        b.part(d, 'SRV05-4', FP['port_tvs'], 'TVS array, port %d (optional)' % k, dnp=True)
        for io, net in (('IO1', 'LINK_SC'), ('IO2', 'LINK_SD'), ('IO3', 'LINK_SO%d' % (k - 1)),
                        ('IO4', 'LINK_SO%d' % k)):
            b.connect(net, d, TVS_PIN[io])
        b.connect('GND', d, TVS_PIN['GND'])
        b.connect('+3V3', d, TVS_PIN['VP'])

    # The Battle Chip board: 3V3 GND SDA SCL INT 5V; the bus's only pull-ups here (4.7 k);
    # INT shared, open drain, 10 k to 3V3 (doc/CARRIER.md, "The Battle Chip board")
    mcu('I2C_SDA', 'GPIO1')
    mcu('I2C_SCL', 'GPIO2')
    mcu('EXP_INT', 'GPIO36')
    for ref, fp, dnp in (('J4', 'battle_chip_header', False), ('J5', 'battle_chip_jst', True)):
        b.part(ref, 'Battle Chip board', FP[fp], 'the Battle Chip board' +
               (' (JST-PH, for a cable; fit one of J4, J5)' if dnp else ''), dnp=dnp)
        for name, net in (('3V3', '+3V3'), ('GND', 'GND'), ('SDA', 'I2C_SDA'), ('SCL', 'I2C_SCL'),
                          ('INT', 'EXP_INT'), ('5V', '+5V')):
            b.connect(net, ref, CHIP_PIN[name])
    b.resistor('R6', '4.7k', 'I2C_SDA', '+3V3', 'I2C pull-up, SDA')
    b.resistor('R7', '4.7k', 'I2C_SCL', '+3V3', 'I2C pull-up, SCL')
    b.resistor('R8', '10k', 'EXP_INT', '+3V3', "pull-up, the expanders' INT")
    b.capacitor('C1', '10u', '+3V3', 'GND', "bulk at the Battle Chip board's 3V3")
    b.capacitor('C2', '100n', '+3V3', 'GND', "decoupling at the Battle Chip board's 3V3")

    # The touch panel module (doc/CARRIER.md, "The touch carrier"): VCC on 5V (its own
    # regulator), SDO not connected, the backlight through a P-FET from 3V3 with its gate on
    # GPIO 21 and 10 k to 3V3 (off at boot), RESET with 10 k to 3V3
    mcu('LCD_CS', 'GPIO10')
    mcu('LCD_DC', 'GPIO9')
    mcu('LCD_RST', 'GPIO18')
    mcu('SPI_MOSI', 'GPIO11')
    mcu('SPI_SCK', 'GPIO12')
    mcu('SPI_MISO', 'GPIO13')
    mcu('LCD_BL_GATE', 'GPIO21')
    mcu('TOUCH_CS', 'GPIO16')
    mcu('TOUCH_IRQ', 'GPIO17')
    mcu('SD_CS', 'GPIO15')
    b.part('J6', 'touch panel', FP['panel_socket'], 'the touch panel module, 14 pins')
    for name, net in (('VCC', '+5V'), ('GND', 'GND'), ('CS', 'LCD_CS'), ('RESET', 'LCD_RST'),
                      ('DC', 'LCD_DC'), ('SDI', 'SPI_MOSI'), ('SCK', 'SPI_SCK'), ('LED', 'LCD_BL'),
                      ('T_CLK', 'SPI_SCK'), ('T_CS', 'TOUCH_CS'), ('T_DIN', 'SPI_MOSI'),
                      ('T_DO', 'SPI_MISO'), ('T_IRQ', 'TOUCH_IRQ')):
        b.connect(net, 'J6', PANEL_PIN[name])
    # SDO (pin 9) not connected: it does not let go of MISO on many of these modules
    # The card: the carrier's own micro SD socket at its top edge (the MSP2807's slot is at its
    # short end and goes unused), on the shared SPI bus: CS (DAT3) on SD_CS, CMD the bus's MOSI,
    # DAT0 its MISO; 10 k pull-ups on CS (deselected while the GPIO floats) and on DAT1 and DAT2
    # (unused in SPI mode, not left floating); 100 n and 10 u at its VDD
    b.part('J7', 'micro SD', FP['microsd_socket'], 'micro SD socket, card in from the top edge')
    for name, net in (('CS', 'SD_CS'), ('CMD', 'SPI_MOSI'), ('CLK', 'SPI_SCK'), ('DAT0', 'SPI_MISO'),
                      ('VDD', '+3V3'), ('VSS', 'GND'), ('DAT1', 'SD_DAT1'), ('DAT2', 'SD_DAT2')):
        b.connect(net, 'J7', MICROSD_PIN[name])
    b.connect('GND', 'J7', 'SH')
    b.resistor('R11', '10k', 'SD_CS', '+3V3', 'pull-up, the card\'s CS: deselected while the GPIO floats')
    b.resistor('R12', '10k', 'SD_DAT1', '+3V3', 'pull-up, DAT1 (unused in SPI mode)')
    b.resistor('R13', '10k', 'SD_DAT2', '+3V3', 'pull-up, DAT2 (unused in SPI mode)')
    b.capacitor('C4', '100n', '+3V3', 'GND', 'decoupling at the micro SD socket')
    b.capacitor('C5', '10u', '+3V3', 'GND', 'bulk at the micro SD socket')
    b.part('Q1', 'AO3401', FP['backlight_pfet'], 'backlight switch, P-channel')
    b.connect('LCD_BL_GATE', 'Q1', PFET_PIN['G'])
    b.connect('+3V3', 'Q1', PFET_PIN['S'])
    b.connect('LCD_BL', 'Q1', PFET_PIN['D'])
    b.resistor('R9', '10k', 'LCD_BL_GATE', '+3V3', 'gate pull-up: the backlight off at boot')
    b.resistor('R10', '10k', 'LCD_RST', '+3V3', 'RESET pull-up: the panel out of reset while the GPIO floats')
    b.capacitor('C3', '47u', '+5V', 'GND', 'bulk at the panel header (5V)', fp='bulk_capacitor')

    for k in (1, 2, 3, 4):
        b.part('H%d' % k, 'M3', FP['mounting_hole'], 'mounting hole')
    return b


def sexp_str(s):
    return '"%s"' % str(s).replace('\\', '\\\\').replace('"', '\\"')


def netlist(b):
    """KiCad's netlist format (version E), as the PCB editor imports it."""
    out = ['(export (version "E")',
           '  (design (source "hw/carrier-touch/carrier_touch.py") (tool "carrier_touch.py"))',
           '  (components']
    for ref in sorted(b.parts, key=lambda r: (r.rstrip('0123456789'), int(r[len(r.rstrip('0123456789')):]))):
        value, fp, desc, dnp = b.parts[ref]
        props = '(property (name "Description") (value %s))' % sexp_str(desc)
        if dnp:
            props += ' (property (name "dnp") (value "1"))'
        out.append('    (comp (ref %s) (value %s) (footprint %s) %s)' % (
            sexp_str(ref), sexp_str(value), sexp_str(fp), props))
    out.append('  )')
    out.append('  (nets')
    for code, net in enumerate(sorted(b.nets), 1):
        nodes = ' '.join('(node (ref %s) (pin %s))' % (sexp_str(r), sexp_str(p)) for r, p in b.nets[net])
        out.append('    (net (code "%d") (name %s) %s)' % (code, sexp_str(net), nodes))
    out.append('  )')
    out.append(')')
    return '\n'.join(out) + '\n'


def main(argv):
    out = argv[0] if argv else os.path.join(HERE, 'carrier-touch.net')
    b = build()
    with open(out, 'w') as f:
        f.write(netlist(b))
    print('%s: %d parts, %d nets' % (os.path.relpath(out, ROOT), len(b.parts), len(b.nets)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
