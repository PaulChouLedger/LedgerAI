# The board's Ubuntu, Python and PySide6, with an X server that takes input devices as they come and go.
# For trying what the app's screen does when the panel's touch leaves the USB (run.sh); nothing of the app runs so on a board.
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    xserver-xorg-core xserver-xorg-video-dummy xserver-xorg-input-libinput udev xinput x11-utils x11-xserver-utils \
    python3 python3-pip python3-evdev gdb \
    libgl1 libegl1 libgl1-mesa-dri libglx-mesa0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
    libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xfixes0 libxcb-xkb1 \
    libxcb-xinput0 libfontconfig1 libdbus-1-3 libglib2.0-0 fonts-dejavu-core >/dev/null && rm -rf /var/lib/apt/lists/*
ARG PYSIDE
RUN pip install -q --no-cache-dir PySide6-Essentials==$PYSIDE
