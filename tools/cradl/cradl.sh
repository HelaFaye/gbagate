#!/bin/sh
# cradl.sh -- a CRADL case for a KiCad board, start to finish (doc/CRADL.md).
#
#   tools/cradl/cradl.sh BOARD.kicad_pcb CRADL.json OUTDIR
#
# 1. kicad-cli exports the populated board as STEP (every part where KiCad puts it);
# 2. cradl_board.py (KiCad's Python) reads its outline, holes and CRADL markers;
# 3. cradl_case.py (FreeCAD) makes OUTDIR/back.step and OUTDIR/front.step.
# KiCad's and FreeCAD's settings folders follow KICAD_CONFIG_HOME/KICAD_CACHE_HOME and
# FREECAD_USER_HOME/XDG_* if set (a sandbox that keeps ~/.config read-only needs them moved).
set -e
[ $# -eq 3 ] || { sed -n '2,10p' "$0"; exit 2; }
board=$(realpath "$1"); config=$(realpath "$2"); out=$(realpath -m "$3")
here=$(dirname "$(realpath "$0")")
mkdir -p "$out"
kicad-cli pcb export step --no-dnp --subst-models -f -o "$out/board.step" "$board"
${KICAD_PYTHON:-/usr/bin/python3} "$here/cradl_board.py" "$board" "$out/board.json"
CRADL_BOARD="$out/board.json" CRADL_STEP="$out/board.step" CRADL_CONFIG="$config" CRADL_OUT="$out" \
    ${FREECADCMD:-freecadcmd} "$here/cradl_case.py"
