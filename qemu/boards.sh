#!/bin/sh
# boards.sh -- qemu_esp32's own checks of gbagate's three boards, against this
# checkout: its firmware/gbagate/boards_check.py, at accurate.sh's FORK_REV
# (the clone `./qemu/accurate.sh build` makes, in build/qemu_esp32). Where
# accurate_boot.py checks the touch carrier and the devkit, this adds:
#   - the SuperMini (the mini image): its button expander (0x21 on I2C) found,
#     a press of "down" on it changes the screen;
#   - the devkit by its encoder alone: Settings > input to the five-way,
#     applied at once (0da7c4c's fix), then its switches: B leaves Settings;
#   - every board: all tasks start, the card mounts, a picture, no panic,
#     abort, watchdog or reset.
# It reads the pins from port/esp32s3/board.h and the touch layout from
# src/touch_pad.[ch] here, so it follows this tree, not a copy.
#
#   ./qemu/boards.sh [board ...]       (default: devkit supermini carrier-touch)
#
# Needs: ./qemu/accurate.sh build first; ESP-IDF 5.5 exported; mtools; the
# tester ROM (make rom) for the cards.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FORK="$ROOT/build/qemu_esp32"
QEMU="$ROOT/build/esp-qemu/build/qemu-system-xtensa"
OUT="$ROOT/build/qemu-boards"
[ -x "$QEMU" ] || { echo "no $QEMU: run ./qemu/accurate.sh build" >&2; exit 1; }
[ -f "$FORK/firmware/gbagate/boards_check.py" ] || { echo "no $FORK/firmware/gbagate/boards_check.py" >&2; exit 1; }
[ -n "${IDF_PATH:-}" ] || { echo "source \$IDF_PATH/export.sh first" >&2; exit 1; }
[ $# -gt 0 ] || set -- devkit supermini carrier-touch

# The layout boards_check.py takes (the fork's firmware/gbagate/build.sh makes
# the same from a pinned commit): OUT/src, the tree; OUT/<board>/flash.bin.
mkdir -p "$OUT"
ln -sfn "$ROOT" "$OUT/src"
for board in "$@"; do
    case "$board" in
        supermini) variant=mini ;;
        devkit|carrier-touch) variant=gate ;;
        *) echo "boards: devkit, supermini, carrier-touch" >&2; exit 1 ;;
    esac
    dir="$ROOT/build/hw-$variant-$board"
    echo "==> the $variant image for the $board"
    BOARD="$board" "$ROOT/tools/build_hw.sh" "$variant" >/dev/null
    mkdir -p "$OUT/$board"
    # merge_bin and --fill-flash-size: esptool 4 (ESP-IDF 5.5) knows only these, and 5 still takes them
    (cd "$dir" && python -m esptool --chip esp32s3 merge_bin --fill-flash-size 4MB \
        -o "$OUT/$board/flash.bin" @flash_args >/dev/null)
    cp "$dir/gbagate.elf" "$OUT/$board/"
done
QEMU_XTENSA="$QEMU" python3 -I "$FORK/firmware/gbagate/boards_check.py" "$OUT" "$@"
