#!/bin/bash
# Build openEMS with its Python bindings into PREFIX (default ~/opt/openEMS), at the
# openEMS-Project commit hw/sim's results were checked with: 71dec6f (openEMS
# v0.37.0-102-g37022fcd, CSXCAD v0.8.0-alpha1-17-gff72b26), the same pins as
# hw/sim/openems-arch/PKGBUILD. Headless (no AppCSXCAD); the Python packages go into
# PREFIX/venv.
#
#   tools/build_openems.sh [PREFIX] [SRC]       # SRC: where to clone (default PREFIX-src)
#
# Needs: git, cmake, a C++ compiler, and the dependencies openEMS-Project's
# scripts/install_deps.sh lists (on Ubuntu: libhdf5-dev libtinyxml-dev libboost-all-dev
# zlib1g-dev python3-dev python3-venv cython3 python3-numpy python3-h5py). The clone has
# full history: openEMS-Project's build takes its version strings from git describe.
PIN=71dec6f66771743e1a4a432a59838ad2784ba504
PREFIX=${1:-$HOME/opt/openEMS}
SRC=${2:-$PREFIX-src}

if [ ! -d "$SRC/.git" ]; then
    git clone https://github.com/thliebig/openEMS-Project "$SRC" || exit 1
fi
git -C "$SRC" fetch -q origin || exit 1
git -C "$SRC" checkout -q "$PIN" || exit 1
git -C "$SRC" submodule update --init fparser CSXCAD openEMS || exit 1
for m in fparser CSXCAD openEMS; do
    git -C "$SRC/$m" fetch -q --tags origin || exit 1
done
echo "openEMS-Project $(git -C "$SRC" rev-parse --short HEAD):" \
     "openEMS $(git -C "$SRC/openEMS" describe --tags), CSXCAD $(git -C "$SRC/CSXCAD" describe --tags)"
cd "$SRC" || exit 1
./update_openEMS.sh "$PREFIX" --python --disable-GUI --njobs="$(nproc)" || {
    tail -50 "$(ls -t "$SRC"/build_*.log | head -1)"
    exit 1
}
"$PREFIX/venv/bin/python" -c 'import CSXCAD, openEMS; print("CSXCAD", CSXCAD.__version__, "openEMS", openEMS.__version__)'
