# UART receive timeout test: any ESP32-S3, nothing to wire

When software clears a UART's receive timeout flag (RXFIFO_TOUT) while bytes
are still in the FIFO, does the timeout come again once the line has been
quiet for the threshold? Or does it stay off until more bytes arrive?

qemu_esp32's patch 0042 makes the emulator do the first. Without it, gbagate's
MMO tunnel lost messages in QEMU: ESP-IDF's handler drains the FIFO on a
timeout, and bytes that arrived while it ran were stuck below the full
threshold, because the clear at the end of the handler also cleared their
timeout (doc/MMO.md). The patch is labelled an assumption: nobody has checked
the real chip does the same. This firmware checks it.

## What it does

UART1 with no driver and its interrupts off, at 115200 baud, with the
timeout set to 10 bit times and the full threshold at 120. The chip's own
loopback feeds TX back to RX, so nothing is wired. The firmware polls the
raw interrupt flags.

| case | what happens | prints |
|---|---|---|
| 1 | 3 bytes sent, line idle | TOUT must be 1 (sanity) |
| 2 | TOUT cleared with all 3 bytes still in the FIFO, none read | TOUT straight after the clear, then after the idle time |
| 3 | one byte read, then TOUT cleared with 2 left | TOUT after the idle time |
| 4 | gbagate's case: TOUT, FIFO read empty, 2 more bytes arrive (TOUT again), then cleared with 2 left | TOUT after the idle time |
| 5 | control: TOUT cleared with the FIFO empty | TOUT must stay 0 |

The result is repeated every 3 seconds, so a late serial monitor still sees
it:

    uart_tout: RESULT rearm=1 none_read=1 one_read=1 after_drain=1 sane=1

- `rearm` is case 4. It answers the question. 1: the chip re-arms, as patch
  0042 does. 0: it does not. Then 0042 is wrong, and gbagate's driver needs to
  handle stuck bytes itself, for example by reading the FIFO before every
  clear.
- `none_read`, `one_read` are cases 2 and 3: the same question, without a
  drain first.
- `sane` is 1 when cases 1 and 5 came out as they must. If it is 0, the other
  numbers mean nothing.

## On the board

    . $IDF_PATH/export.sh
    idf.py -C hw-test/uart_tout -B build/uart_tout set-target esp32s3
    idf.py -C hw-test/uart_tout -B build/uart_tout flash monitor

The console is on UART0, and on the USB-JTAG port as well, so a SuperMini's
USB-C port works. Please send the RESULT line, and the board you used.

## In QEMU

QEMU has no loopback, so `tools/qemu_check.py` echoes UART1's bytes back
through a TCP socket:

    python3 -I hw-test/uart_tout/tools/qemu_check.py build/uart_tout --want-rearm 1

It uses `$QEMU_XTENSA`, or else gbagate's pinned build
(`build/esp-qemu/build/qemu-system-xtensa`, from `qemu/accurate.sh build`). On
qemu_esp32 with 0042 it prints rearm=1. With 0042's change to
`hw/char/esp32_uart.c` taken out, it prints rearm=0, sane=1, and exits 1. CI
runs it in the emulator job against the pinned fork.
