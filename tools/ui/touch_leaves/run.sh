#!/usr/bin/env bash
# What the app's screen does when the panel's touch leaves the X server and comes back, tried without a board.
#
#   tools/ui/touch_leaves/run.sh                    # the cable pulled six ways, the screen as the app has it
#   tools/ui/touch_leaves/run.sh --as-qt-has-it     # the same with Qt told that the device has gone
#   WHERE=1 tools/ui/touch_leaves/run.sh --as-qt-has-it "the first there was"   # one of the six under gdb,
#                                                   # which says where in Qt it falls
#
# A container with the board's Ubuntu (22.04), Python (3.10) and PySide6 (the version setup/requirements-board.txt
# names) runs an X server with no display behind it, the app's screen on it (aura/screen/ of this tree, and
# nothing else of the app), and a touch screen made with the kernel's uinput: the X server takes it through udev
# and libinput as the board's takes the panel's, and to it and to Qt a device that is taken away is a cable
# pulled. Each way says whether the app is alive after it, and whether a tap works when the touch is back.
#
# It needs Docker, and the container is privileged and on the Docker machine's own network: the kernel says
# only there that a device has come. A minute and a half; the first time, two more for the image.
# For trying only. Nothing of the app is run so on a board.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
version="$(sed -n 's/^PySide6-Essentials==//p' "$repo/setup/requirements-board.txt")"
docker build -q --build-arg "PYSIDE=$version" -t aura-touch-leaves "$here" >/dev/null
exec docker run --rm --privileged --net=host -e "WHERE=${WHERE:-}" -v "$here":/try:ro -v "$repo/aura":/tree/aura:ro \
    aura-touch-leaves sh /try/in_container.sh "$@"
