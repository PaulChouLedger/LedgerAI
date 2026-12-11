#!/usr/bin/env bash
# Prepare this machine to draw the app's screens (aura/screen/) one at a time,
# without the app (tools/ui/look.py), and to compile the glass shaders.
# Works on a development machine and on the board.
#
#   tools/ui/setup.sh [python3.10]    make the environment, .venv-ui
#   tools/ui/setup.sh --shaders       compile the glass shaders again, after changing a .frag or .vert
#
# The environment holds Qt 6 for Python (PySide6) and nothing else, at the
# version the board's install gets (setup/requirements-board.txt), so a screen
# looks on the board as it did on the Mac.
#
# Compiling shaders needs Qt's `qsb`, which is in PySide6-Addons. The board does
# not get that package (150 MB more): the compiled .qsb files are in git, and
# tests/ui fails if a shader was changed and not compiled again.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_DIR="$REPO_ROOT/.venv-ui"
SHADERS_DIR="$REPO_ROOT/aura/screen/LiquidGlass/shaders"
PYSIDE_VERSION="$(sed -n 's/^PySide6-Essentials==//p' "$REPO_ROOT/setup/requirements-board.txt")"
[ -n "$PYSIDE_VERSION" ] || { echo "setup: no PySide6-Essentials==VERSION in setup/requirements-board.txt" >&2; exit 1; }
SHADERS="liquidglass.vert liquidglass.frag"

sha256_of() {
    if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

compile_shaders() {
    local qsb="$ENV_DIR/bin/pyside6-qsb"
    "$qsb" --help >/dev/null 2>&1 || {
        echo "setup: compiling shaders needs PySide6-Addons, which this machine's .venv-ui does not have." >&2
        echo "setup: run it on a development machine: tools/ui/setup.sh, then tools/ui/setup.sh --shaders" >&2
        exit 1
    }
    cd "$SHADERS_DIR"
    : > compiled_from.sha256.tmp
    for shader in $SHADERS; do
        # OpenGL ES 3.0 and OpenGL 3.3 for the board, Metal for a Mac, Direct3D for Windows.
        "$qsb" --glsl "300 es,330" --hlsl 50 --msl 12 -o "$shader.qsb" "$shader"
        echo "$(sha256_of "$shader")  $shader" >> compiled_from.sha256.tmp
        echo "setup: compiled $shader"
    done
    mv compiled_from.sha256.tmp compiled_from.sha256
}

if [ "${1:-}" = "--shaders" ]; then
    [ -x "$ENV_DIR/bin/python" ] || { echo "setup: no .venv-ui yet; run tools/ui/setup.sh first" >&2; exit 1; }
    compile_shaders
    exit 0
fi

PYTHON="${1:-python3.10}"
command -v "$PYTHON" >/dev/null || {
    echo "setup: $PYTHON not found. Give the path of a Python 3.10 (the board's version):" >&2
    echo "setup:   tools/ui/setup.sh /path/to/python3.10" >&2
    exit 1
}

[ -x "$ENV_DIR/bin/python" ] || "$PYTHON" -m venv "$ENV_DIR"
packages=("PySide6-Essentials==$PYSIDE_VERSION")
# The shader compiler, everywhere but on the board.
if [ "$(uname -s)-$(uname -m)" != "Linux-aarch64" ]; then
    packages+=("PySide6-Addons==$PYSIDE_VERSION")
fi
"$ENV_DIR/bin/pip" install --quiet --disable-pip-version-check "${packages[@]}"
"$ENV_DIR/bin/python" -c "import PySide6; print('setup: PySide6', PySide6.__version__, 'in .venv-ui')"
echo "setup: try  .venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --picture scratch/ui/face.png"
