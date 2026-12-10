#!/bin/bash
# aura_session.sh — the desktop session of the account Aura runs as.
# The display manager logs the account in at boot and starts this in place of
# the Ubuntu desktop (setup/install_board.sh installs it as the "aura"
# session). It is a black screen and a window manager that draws nothing of
# its own, so the only thing ever on the screen is the app's window, which
# aura4.service puts there. The session lasts as long as the window manager
# runs.

# Black until the app's window is up, and while the app is restarted.
xsetroot -solid black
# The pointer starts in the middle of the screen. The corner is outside the
# round panel.
xdotool mousemove 9999 9999 2>/dev/null
# The screen is not blanked or switched off when nobody touches it.
xset s off -dpms

exec openbox --config-file "$(dirname "${BASH_SOURCE[0]}")/openbox.xml"
