#!/bin/bash
# build_hybrid.sh -- the hybrid carrier-touch firmware the Emerald-through-
# the-board tests run on qemu_esp32 (the gate image with the UART bridge, as
# CI's emulator job builds it), and its merged 4 MB flash image.
#
#   tools/build_hybrid.sh [build dir]     default build/hw-gate-carrier-touch-mgba
#
# Needs ESP-IDF: its environment already sourced, or IDF_PATH set to the tree,
# or the tree at ../esp-idf beside the repository or at ~/esp-idf. A build of another relay (a comparison, a mutant) goes in
# a directory of its own; the tests pick it with
#   GBAGATE_HYBRID_FLASH=<dir>/flash-qemu.bin
ROOT=$(cd "$(dirname "$0")/.." && pwd)
DIR=${1:-$ROOT/build/hw-gate-carrier-touch-mgba}
case "$DIR" in /*) ;; *) DIR="$ROOT/$DIR" ;; esac
if ! command -v idf.py >/dev/null 2>&1; then
    if [ -n "${IDF_PATH:-}" ] && [ -f "$IDF_PATH/export.sh" ]; then
        . "$IDF_PATH/export.sh" >/dev/null 2>&1
    else
        for d in "$ROOT/../esp-idf" "$HOME/esp-idf"; do   # beside the repository, or in $HOME
            if [ -f "$d/export.sh" ]; then
                . "$d/export.sh" >/dev/null 2>&1
                break
            fi
        done
    fi
fi
command -v idf.py >/dev/null 2>&1 || { echo "build_hybrid: no ESP-IDF (source \$IDF_PATH/export.sh)"; exit 1; }
if command -v ccache >/dev/null 2>&1; then export IDF_CCACHE_ENABLE=1; fi
cd "$ROOT" || exit 1
GBAGATE_BUILD_DIR="$DIR" \
    GBAGATE_MODEL_GBA_TEST="${GBAGATE_MODEL_GBA_TEST:-1}" \
    GBAGATE_UART_BRIDGE=1 GBAGATE_UART_TX_GPIO=37 GBAGATE_UART_RX_GPIO=38 \
    BOARD=carrier-touch tools/build_hw.sh gate || { echo "build_hybrid: the build failed"; exit 1; }
(cd "$DIR" && python -m esptool --chip esp32s3 merge_bin --fill-flash-size 4MB -o flash-qemu.bin @flash_args) \
    >/dev/null || { echo "build_hybrid: merging the flash image failed"; exit 1; }
echo "build_hybrid: $DIR/flash-qemu.bin"
