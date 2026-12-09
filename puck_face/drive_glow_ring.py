import json, time, os, math, struct, usb.core, usb.util
os.makedirs("/tmp/aura_face", exist_ok=True)
open("/tmp/amber_hold.pid", "w").write(str(os.getpid()))
PER = 4.5
RGB = [255, 140, 20]          # amber
OUT = usb.util.CTRL_OUT | usb.util.CTRL_TYPE_VENDOR | usb.util.CTRL_RECIPIENT_DEVICE
RESID = 20
CMD = {"effect": 12, "brightness": 13, "gammify": 14, "color": 16}


def find():
    return usb.core.find(idVendor=0x2886, idProduct=0x001A)


def wr(c, p):
    # Return success so the loop can re-acquire a stale/missing handle. (The old
    # code swallowed every error silently AND only found the device once at
    # startup — so a boot race, where this started before the XVF3800 finished
    # enumerating, left dev=None and the ring dark forever with no sign why.)
    if not dev:
        return False
    try:
        dev.ctrl_transfer(OUT, 0, CMD[c], RESID, p, 1000)
        return True
    except Exception:
        return False


def init_leds():
    wr("effect", bytes([3])); wr("brightness", bytes([255])); wr("gammify", bytes([1]))


dev = find()
if dev:
    init_leds()
ka = 0.0
while True:
    now = time.time()
    # Self-heal: re-find + re-init whenever we don't have a working handle — fixes
    # the cold-boot race (LEDs never fired after a reboot) and a mid-run USB
    # re-enumeration (unplug/replug), neither of which the one-shot find survived.
    if not dev:
        dev = find()
        if dev:
            init_leds()
    if dev:
        br = 0.75 + 0.25 * (0.5 + 0.5 * math.sin(2.0 * math.pi * now / PER))   # wall-clock breath
        r, g, b = int(RGB[0] * br), int(RGB[1] * br), int(RGB[2] * br)
        if not wr("color", struct.pack("<I", (r << 16) | (g << 8) | b)):
            dev = None                       # lost the device -> re-find next loop
        elif now - ka > 3.0:
            wr("effect", bytes([3])); wr("brightness", bytes([255])); ka = now
    tmp = "/tmp/aura_face/glow_ring.json.tmp"
    json.dump({"at": now, "period": PER, "rgb": RGB}, open(tmp, "w"))
    os.replace(tmp, "/tmp/aura_face/glow_ring.json")
    time.sleep(0.08)
