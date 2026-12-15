# In the container (run.sh): this folder is /try, the tree's aura/ is /tree/aura.
# The kernel's own /dev, so that the device made here has a file; udev, which tells the X server that it came.
mkdir -p /devtmp && mount -t devtmpfs none /devtmp && rm -rf /dev/input && ln -s /devtmp/input /dev/input
/lib/systemd/systemd-udevd --daemon && udevadm trigger --action=add --subsystem-match=input && udevadm settle
Xorg :7 -config /try/xorg.conf -noreset -nolisten tcp -logfile /tmp/Xorg.log >/tmp/Xorg.out 2>&1 &
sleep 3
export DISPLAY=:7
xdpyinfo 2>/dev/null | grep -m1 dimensions || { echo "the X server did not start"; tail -20 /tmp/Xorg.out /tmp/Xorg.log; exit 1; }
cd /try && python3 -u cable.py /tree/aura "$@"
said=$?
echo
echo "The X server took the device away $(grep -c 'Stand-in Waveshare: device removed' /tmp/Xorg.log) times, by its own log"
pkill Xorg
pkill systemd-udevd
exit $said
