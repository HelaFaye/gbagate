#!/usr/bin/env python3
"""test_carrier_netlist.py -- the touch carrier's netlist (hw/carrier-touch/carrier_touch.py)
against the firmware's pin map and doc/CARRIER.md's wiring.

    python3 -I test/test_carrier_netlist.py

Checked:
  - every PIN_* the firmware uses on the touch carrier (port/esp32s3/board.h, preprocessed
    with -DBOARD_CARRIER_TOUCH as the build is) reaches the Supermini pad of that GPIO, on the
    net that pin's job needs; and the Supermini has no other GPIO connected;
  - the pins left alone stay unconnected: BOOT (0), the strapping pins 3, 45, 46, USB (19,
    20), the RGB LED (48), UART0 (43, 44: the console);
  - the link chain: SC and SD shared by the three ports and driven through series resistors;
    the board's SO through one to port 1's SI; each port's SO to the next port's SI and back
    to the board; 100 k pull-downs on SI2 and SI3; the ports' VDD open;
  - the panel: VCC on 5V, SDO open, the backlight through the P-FET with its gate pulled up,
    RESET pulled up; the I2C pull-ups and INT's;
  - every node is a pad of its footprint (hw/lib/third_party), every net has two nodes.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hw', 'carrier-touch'))
import carrier_touch as CT  # noqa: E402

fails = 0

# The job of each PIN_* on the touch carrier: the net its GPIO must be on
EXPECT = {
    'PIN_I2C_SDA': 'I2C_SDA', 'PIN_I2C_SCL': 'I2C_SCL', 'PIN_EXP_INT': 'EXP_INT',
    'PIN_LINK_SC': 'LINK_SC_MCU', 'PIN_LINK_SD': 'LINK_SD_MCU', 'PIN_LINK_SO': 'LINK_SO_MCU',
    'PIN_LINK_SI': 'LINK_SO1', 'PIN_LINK_SI2': 'LINK_SO2', 'PIN_LINK_SI3': 'LINK_SO3',
    'PIN_LCD_DC': 'LCD_DC', 'PIN_LCD_CS': 'LCD_CS', 'PIN_LCD_RST': 'LCD_RST',
    'PIN_LCD_BL': 'LCD_BL_GATE', 'PIN_SPI_MOSI': 'SPI_MOSI', 'PIN_SPI_SCK': 'SPI_SCK',
    'PIN_SPI_MISO': 'SPI_MISO', 'PIN_SD_CS': 'SD_CS', 'PIN_TOUCH_CS': 'TOUCH_CS',
    'PIN_TOUCH_IRQ': 'TOUCH_IRQ',
}
NOT_ON_CARRIER = {'PIN_BRIDGE_TX', 'PIN_BRIDGE_RX', 'PIN_RGB_LED', 'PIN_LINK_SD_ALT'}
LEFT_ALONE = {0, 3, 19, 20, 43, 44, 45, 46, 48}


def check(what, ok, detail=''):
    global fails
    print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok or not detail else '  (%s)' % detail))
    fails += 0 if ok else 1


def board_pins():
    out = subprocess.run(['cc', '-dM', '-E', '-DBOARD_CARRIER_TOUCH', '-x', 'c',
                          os.path.join(ROOT, 'port', 'esp32s3', 'board.h')],
                         capture_output=True, text=True, check=True).stdout
    pins = {}
    for name, val in re.findall(r'^#define (PIN_\w+) \(?(-?\d+)\)?\s*$', out, re.M):
        pins[name] = int(val)
    return pins, re.search(r'^#define BOARD_NAME "([^"]+)"', out, re.M).group(1)


def footprint_pads(fp):
    lib, name = fp.split(':', 1)
    for src in ('kicad', 'gekkio'):
        path = os.path.join(ROOT, 'hw', 'lib', 'third_party', src, lib + '.pretty', name + '.kicad_mod')
        if os.path.exists(path):
            return set(re.findall(r'\(pad\s+"([^"]+)"', open(path).read()))
    return None


def main():
    b = CT.build()
    net_of = {node: net for net, nodes in b.nets.items() for node in nodes}
    pins, board = board_pins()
    print('touch carrier netlist against board.h (%s) and doc/CARRIER.md' % board)
    check('board.h is the touch carrier\'s', board == 'carrier-touch', board)

    used = {n: v for n, v in pins.items() if n not in NOT_ON_CARRIER and v >= 0}
    unknown = sorted(set(used) - set(EXPECT))
    check('every pin board.h gives the touch carrier has a job here', not unknown, unknown)
    for name, net in sorted(EXPECT.items()):
        pad = 'GPIO%d' % pins.get(name, -1)
        got = net_of.get(('U1', pad))
        check('%s (GPIO %s) is on %s' % (name, pins.get(name), net), got == net, got)
    mcu_pads = {p for (r, p) in net_of if r == 'U1' and p.startswith('GPIO')}
    expected_pads = {'GPIO%d' % pins[n] for n in EXPECT}
    check('the Supermini has no other GPIO connected', mcu_pads == expected_pads,
          sorted(mcu_pads ^ expected_pads))
    gpios = [pins[n] for n in EXPECT]
    check('no GPIO has two jobs', len(gpios) == len(set(gpios)), sorted(gpios))
    touched = sorted(g for g in LEFT_ALONE if ('U1', 'GPIO%d' % g) in net_of)
    check('BOOT, the strapping pins, USB, the RGB LED and UART0 are left alone', not touched, touched)
    check('the Supermini\'s pads are ones it has',
          all(p in CT.SUPERMINI_PADS for (r, p) in net_of if r == 'U1'))

    def on(ref, pin):
        return net_of.get((ref, str(pin)))

    def parts_between(a, c, prefix):
        return sorted(r for r in b.parts if r.startswith(prefix) and {on(r, 1), on(r, 2)} == {a, c})

    L = CT.LINK_PIN
    ports = CT.LINK_PORTS
    check('1 to 3 link ports fitted (%d)' % ports, 1 <= ports <= 3)
    check('the ports fitted are J1..J%d, no more' % ports,
          sorted(r for r in b.parts if r[0] == 'J' and b.parts[r][1] == CT.FP['link_port_connector']) ==
          ['J%d' % k for k in range(1, ports + 1)])
    check('SC and SD: the same nets on every port', all(
        on('J%d' % k, L['SC']) == 'LINK_SC' and on('J%d' % k, L['SD']) == 'LINK_SD' for k in range(1, ports + 1)))
    for mcu, port in (('LINK_SC_MCU', 'LINK_SC'), ('LINK_SD_MCU', 'LINK_SD'), ('LINK_SO_MCU', 'LINK_SO0')):
        rs = parts_between(mcu, port, 'R')
        check('%s reaches %s through a series resistor' % (mcu, port),
              len(rs) == 1 and b.parts[rs[0]][0] == '100', rs)
        check('... and only through it', len(b.nets[mcu]) == 2, b.nets[mcu])
    check("port 1's SI is the board's SO", on('J1', L['SI']) == 'LINK_SO0')
    for k in range(1, ports + 1):
        check('port %d: its SO is SO%d, the next one\'s SI and SI%d back to the board' % (k, k, k),
              on('J%d' % k, L['SO']) == 'LINK_SO%d' % k and
              (k == ports or on('J%d' % (k + 1), L['SI']) == 'LINK_SO%d' % k))
        check('port %d: VDD open, as Nintendo\'s cables leave it' % k, on('J%d' % k, L['VDD']) is None)
        check('port %d: GND, and the shell on it' % k,
              on('J%d' % k, L['GND']) == 'GND' and on('J%d' % k, 'SH') == 'GND')
    for k in (2, 3):
        rs = parts_between('LINK_SO%d' % k, 'GND', 'R')
        check('SI%d pulled down (100 k): an empty port reads absent' % k,
              len(rs) == 1 and b.parts[rs[0]][0] == '100k', rs)
    check('SI1 has no pull-down (port 1 is where the one-cable modes run)',
          not parts_between('LINK_SO1', 'GND', 'R'))

    P = CT.PANEL_PIN
    check('the panel: VCC on 5V (its own regulator)', on('J6', P['VCC']) == '+5V')
    check('the panel: SDO open (it does not let go of MISO)', on('J6', P['SDO']) is None)
    check('the panel: touch on the shared bus, its CS and IRQ its own',
          on('J6', P['T_CLK']) == 'SPI_SCK' and on('J6', P['T_DIN']) == 'SPI_MOSI' and
          on('J6', P['T_DO']) == 'SPI_MISO' and on('J6', P['T_CS']) == 'TOUCH_CS')
    check('the backlight: from 3V3 through the P-FET, its gate on the GPIO',
          on('Q1', CT.PFET_PIN['S']) == '+3V3' and on('Q1', CT.PFET_PIN['D']) == 'LCD_BL' and
          on('J6', P['LED']) == 'LCD_BL' and on('Q1', CT.PFET_PIN['G']) == 'LCD_BL_GATE')
    M = CT.MICROSD_PIN
    check('the micro SD socket in SPI mode: CS on SD_CS, CMD on MOSI, CLK on SCK, DAT0 on MISO, 3V3, GND, shell',
          on('J7', M['CS']) == 'SD_CS' and on('J7', M['CMD']) == 'SPI_MOSI' and on('J7', M['CLK']) == 'SPI_SCK' and
          on('J7', M['DAT0']) == 'SPI_MISO' and on('J7', M['VDD']) == '+3V3' and on('J7', M['VSS']) == 'GND' and
          on('J7', 'SH') == 'GND')
    check('the card is a footprint of hw/parts (microsd_socket)', b.parts['J7'][1] == CT.FP['microsd_socket'])
    for net, value, why in (('SD_CS', '10k', "the card deselected while the GPIO floats"),
                            ('SD_DAT1', '10k', 'DAT1 not left floating'), ('SD_DAT2', '10k', 'DAT2 not left floating'),
                            ('LCD_BL_GATE', '10k', 'the backlight off at boot'),
                            ('LCD_RST', '10k', 'the panel out of reset while the GPIO floats'),
                            ('I2C_SDA', '4.7k', "the bus's pull-up"), ('I2C_SCL', '4.7k', "the bus's pull-up"),
                            ('EXP_INT', '10k', 'the shared open-drain INT')):
        rs = parts_between(net, '+3V3', 'R')
        check('%s pulled up (%s): %s' % (net, value, why), len(rs) == 1 and b.parts[rs[0]][0] == value, rs)

    bad = []
    for (ref, pin), net in net_of.items():
        fp = b.parts[ref][1]
        if ref == 'U1':
            continue
        pads = footprint_pads(fp)
        if pads is None or pin not in pads:
            bad.append('%s pin %s (%s)' % (ref, pin, fp))
    check('every node is a pad of its footprint, from hw/lib/third_party', not bad, bad[:5])
    lonely = sorted(n for n, nodes in b.nets.items() if len(nodes) < 2)
    check('every net has at least two nodes', not lonely, lonely)
    print('test_carrier_netlist: %s' % ('all checks passed' if not fails else '%d FAILURES' % fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
