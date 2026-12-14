#!/bin/bash
# aura_session.sh — the desktop session of the account Aura runs as.
# The display manager logs the account in at boot and starts this in place of
# the Ubuntu desktop (setup/install_board.sh installs it as the "aura"
# session). It is a window manager that draws nothing of its own, and behind
# the app's window, which aura4.service puts there, a picture of her start or
# black. The session lasts as long as the window manager runs.

# Black until the app's window is up, and while the app is restarted.
xsetroot -solid black
# In place of the black, her start as the app last drew it: the app keeps the
# first picture of each start (aura/screen/screen.py), so that her start seems
# to be there before the app is. On the Orin NX the session has the screen for
# eight seconds before the app's window. A new board has no picture yet, and
# neither has one whose face was turned since its last start: those stay
# black, and so does a file that is no picture. xsetbg is xloadimage's, which
# NVIDIA's own session paints its logo with.
FIRST_PICTURE="$HOME/.cache/aura/first_picture.png"
if [ -r "$FIRST_PICTURE" ]; then
    xsetbg -center "$FIRST_PICTURE" -border black >/dev/null 2>&1
fi
# The pointer starts in the middle of the screen. The corner is outside the
# round panel.
xdotool mousemove 9999 9999 2>/dev/null
# The screen is not blanked or switched off when nobody touches it.
xset s off -dpms

exec openbox --config-file "$(dirname "${BASH_SOURCE[0]}")/openbox.xml"
