#!/bin/sh
# pret/pokeemerald's linker symbols for the retail ROM it rebuilds, from
# its `symbols` branch, pinned; and the metatile behaviour names
# (include/constants/metatile_behaviors.h), which qemu/emerald_world.py
# reads the game's collision with. Into build/ref, never committed.
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$ROOT/build/ref"
fetch() {   # <commit> <path in the repository> <destination>
    [ -f "$3" ] && return 0
    T=$(mktemp -d)
    git -C "$T" init -q
    git -C "$T" fetch -q --depth 1 https://github.com/pret/pokeemerald "$1"
    git -C "$T" show "FETCH_HEAD:$2" > "$3.tmp"
    mv "$3.tmp" "$3"
    rm -rf "$T"
    echo "$(basename "$3"): $(wc -l < "$3") lines at $1"
}
fetch dba968c67d85caf9595abe12a51ff739d4dc5937 pokeemerald.sym "$ROOT/build/ref/pokeemerald.sym"
fetch 6794a61d4d2d1efdc5a8002bd0fd05ac2a06f516 include/constants/metatile_behaviors.h \
    "$ROOT/build/ref/metatile_behaviors.h"
