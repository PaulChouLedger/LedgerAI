#!/usr/bin/env python3
"""
Send the XVF3800 microphone array its settings.

The microphone forgets its settings when it loses power. They are sent
at boot by xvf3800-tuning.service, again whenever the app starts
(boot/start_aura.sh), and whenever the microphone comes back on USB.
It restarts the microphone, unmutes it, switches on its high-pass filter,
automatic gain control and echo cancellation, and turns its LEDs off. The
app's speech thresholds were set with these on.

The settings are sent with Seeed's xvf_host tool, which
setup/install_board.sh installs (stage system) together with the udev rule
that lets this run without root.

Usage:
    python3 tune_xvf3800.py [preset]

PRESETS:
    - agc_20_ec  : restart the microphone, then its settings (the default)
    - apply      : the same settings, without the restart (it just came back on USB)
    - reset      : filter, gain control and echo cancellation off
    - show       : print the microphone's current settings; changes nothing
    - watch      : send the settings whenever the microphone comes back on USB
"""

import sys
import os
import subprocess
import time

# Where setup/install_board.sh puts Seeed's tool (XVF_HOST_DIR there; a test compares the two).
XVF_HOST_PATH = "/opt/xvf_host/xvf_host"

# The microphone's USB vendor number (Seeed), as lsusb prints it.
USB_VENDOR = "2886"

# How long to wait at boot for the microphone to appear on USB, and then for
# the sound system to list it.
USB_WAIT_S = 30
SOUND_WAIT_S = 10

# A start that follows a send this soon does not restart the microphone again.
# The boot's unit and the app's own start would otherwise do it twice.
STAMP = "/tmp/aura_mic_tuned"
AGAIN_WITHIN_S = 180


def _tuned_recently() -> bool:
    try:
        return time.time() - os.path.getmtime(STAMP) < AGAIN_WITHIN_S
    except OSError:
        return False


def _mark_tuned() -> None:
    try:
        open(STAMP, "w").close()
    except OSError:
        pass


def wait_for_microphone():
    """Wait until the microphone is on USB and listed as a sound card.

    Returns False if it never appears on USB.
    """
    for _ in range(USB_WAIT_S):
        found = subprocess.run(["lsusb", "-d", f"{USB_VENDOR}:"], capture_output=True)
        if found.returncode == 0:
            break
        time.sleep(1)
    else:
        return False

    time.sleep(2)
    for _ in range(SOUND_WAIT_S):
        cards = subprocess.run(["arecord", "-l"], capture_output=True, text=True).stdout.lower()
        if "xvf3800" in cards or "respeaker" in cards:
            break
        time.sleep(1)
    return True


def run_xvf_command(cmd, *args):
    """Run xvf_host command and return result
    
    Increased timeout to 5 seconds for boot-time scenarios where device
    may take longer to respond during initialization.
    """
    try:
        full_cmd = [XVF_HOST_PATH, cmd] + list(str(arg) for arg in args)
        result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            # The tool's first line is "Device (USB)::device_init()...".
            # The value is the line that starts with the command.
            for line in result.stdout.splitlines():
                if line.split()[:1] == [cmd]:
                    return line.strip()
            return result.stdout.strip()
        else:
            # Show stderr for debugging
            stderr_msg = f": {result.stderr.strip()}" if result.stderr.strip() else ""
            print(f"  ⚠️  Warning: {cmd} returned {result.returncode}{stderr_msg}")
            return None
    except subprocess.TimeoutExpired:
        print(f"  ⚠️  Warning: {cmd} timed out (device may not be ready)")
        return None
    except Exception as e:
        print(f"  ⚠️  Error running {cmd}: {e}")
        return None

def disable_all_leds():
    """Disable all LEDs on XVF3800 to reduce power draw
    
    Based on official documentation: https://wiki.seeedstudio.com/respeaker_xvf3800_introduction/
    LED commands: led_effect, led_color (hex), led_speed, led_brightness (0-255)
    """
    print("[LED] Disabling all LEDs to reduce power consumption...")
    
    success = False
    
    # Critical order: Disable effect first, then brightness, repeat multiple times
    # This ensures LEDs are completely off, not just dim
    for attempt in range(3):
        if attempt > 0:
            time.sleep(0.3)
        
        # Step 1: Disable LED effect FIRST (stops any patterns/animations)
        result = run_xvf_command("LED_EFFECT", 0)
        if result is not None:
            print(f"  ✅ Set LED_EFFECT=0 (disabled patterns)")
            success = True
        
        # Step 2: Set brightness to 0 (primary way to turn off LEDs)
        result = run_xvf_command("LED_BRIGHTNESS", 0)
        if result is not None:
            print(f"  ✅ Set LED_BRIGHTNESS=0 (LEDs off)")
            success = True
        
        # Step 3: Set color to black (ensures no color bleeding)
        result = run_xvf_command("LED_COLOR", "0x000000")
        if result is not None:
            print(f"  ✅ Set LED_COLOR=0x000000 (black/off)")
            success = True
        
        # Step 4: Set speed to minimum (though brightness=0 should override)
        result = run_xvf_command("LED_SPEED", 1)
        if result is not None:
            print(f"  ✅ Set LED_SPEED=1 (minimum)")
            success = True
        
        # Step 5: Set brightness to 0 AGAIN (ensure it sticks)
        result = run_xvf_command("LED_BRIGHTNESS", 0)
        if result is not None:
            success = True
    
    # Final verification: Set brightness one more time after a short delay
    time.sleep(0.2)
    result = run_xvf_command("LED_BRIGHTNESS", 0)
    if result is not None:
        print(f"  ✅ Final LED_BRIGHTNESS=0 (verification)")
        success = True
    
    if success:
        print("  💡 All LED settings applied - LEDs should be completely off")
        print("  💡 Power consumption reduced")
    else:
        print("  ⚠️  LED control commands not available")
        print("  ⚠️  Check if xvf_host is properly installed and device is connected")
    
    return success

def initialize_gpio_pins():
    """Initialize GPIO pins for microphone and amplifier
    
    Critical GPIO pins:
    - X0D30: Microphone mute circuit control (LOW = unmuted, HIGH = muted)
    - X0D31: Audio amplifier enable (LOW = enabled, HIGH = disabled)
    
    These must be set correctly for audio capture to work!
    
    Retries up to 5 times with delays to handle boot-time device initialization.
    """
    print("[GPIO] Initializing GPIO pins for audio capture...")
    
    success_count = 0
    max_retries = 5
    retry_delay = 1.0  # seconds
    
    # X0D30: Set microphone mute circuit to LOW (unmuted)
    # This is critical - if HIGH, microphone is muted and won't capture audio
    # Retry logic for boot-time scenarios where device may not be ready immediately
    for attempt in range(max_retries):
        result = run_xvf_command("GPO_WRITE_VALUE", 30, 0)
        if result is not None:
            print("  ✅ Set X0D30 (mic mute) = LOW (microphones unmuted)")
            success_count += 1
            break
        elif attempt < max_retries - 1:
            print(f"  ⚠️  Attempt {attempt + 1}/{max_retries} failed, retrying in {retry_delay}s...")
            time.sleep(retry_delay)
        else:
            print("  ⚠️  Failed to set X0D30 (mic mute) after retries - microphone may be muted!")
    
    # X0D31: Set audio amplifier enable to LOW (enabled)
    # This is critical - if HIGH, amplifier is disabled
    # Retry logic for boot-time scenarios where device may not be ready immediately
    for attempt in range(max_retries):
        result = run_xvf_command("GPO_WRITE_VALUE", 31, 0)
        if result is not None:
            print("  ✅ Set X0D31 (amp enable) = LOW (amplifier enabled)")
            success_count += 1
            break
        elif attempt < max_retries - 1:
            print(f"  ⚠️  Attempt {attempt + 1}/{max_retries} failed, retrying in {retry_delay}s...")
            time.sleep(retry_delay)
        else:
            print("  ⚠️  Failed to set X0D31 (amp enable) after retries - amplifier may be disabled!")
    
    # Verify GPIO state
    result = run_xvf_command("GPO_READ_VALUES")
    if result:
        # Parse output: "GPO_READ_VALUES 0 0 0 1 0"
        # Or with debug: "Device (USB)::device_init() -- Found device VID: 10374 PID: 26 interface: 3\nGPO_READ_VALUES 0 0 0 1 0"
        # Values are: X0D11, X0D30, X0D31, X0D33, X0D39
        # Find the line with GPO_READ_VALUES
        lines = result.strip().split('\n')
        gpo_line = None
        for line in lines:
            if 'GPO_READ_VALUES' in line:
                gpo_line = line
                break
        
        if gpo_line:
            # Extract just the numeric values
            values = gpo_line.split()
            # Find GPO_READ_VALUES in the list and get values after it
            try:
                idx = values.index('GPO_READ_VALUES')
                if len(values) > idx + 4:
                    x0d11 = values[idx + 1]  # X0D11
                    x0d30 = values[idx + 2]  # X0D30 (mic mute)
                    x0d31 = values[idx + 3]  # X0D31 (amp enable)
                    x0d33 = values[idx + 4]  # X0D33 (LED power)
                    print(f"  📊 Current GPIO state: X0D30={x0d30} (mic mute), X0D31={x0d31} (amp enable)")
                    
                    if x0d30 == "0" and x0d31 == "0":
                        print("  ✅ GPIO pins correctly configured for audio capture")
                        success_count += 1
                    else:
                        print(f"  ⚠️  GPIO pins may not be correct: X0D30={x0d30}, X0D31={x0d31}")
                else:
                    print("  ⚠️  Could not parse GPIO values from output")
            except (ValueError, IndexError):
                print("  ⚠️  Could not parse GPIO read values")
        else:
            print("  ⚠️  GPO_READ_VALUES output not found in response")
    
    if success_count >= 2:
        print("  💡 GPIO initialization complete - audio capture should work")
    else:
        print("  ⚠️  GPIO initialization may have failed - audio capture may not work")
        print("  💡 Check if xvf_host is properly installed and device is connected")
    
    return success_count >= 2

def _send_the_settings():
    """GPIO, the processing, and the LEDs. The microphone is not restarted."""
    # Step 2: Initialize GPIO pins (critical for audio capture)
    print("[2/3] Configuring GPIO pins for audio capture...")
    reached = initialize_gpio_pins()
    print()
    
    # Step 3: Configure DSP settings
    print("[3/3] Configuring DSP settings...")
    print("  - High-Pass Filter: 70 Hz")
    run_xvf_command("AEC_HPFONOFF", 1)
    
    # The gain is held, and the microphone's own control is off. With the
    # control on, inside the enclosure, a voice after a loud playback was a
    # quarter as loud, and with only a voice speaking the gain climbed toward
    # 6, because the target 0.22 is several times a voice at one metre. At
    # her volume of 20 the control already sat between about 1.6 and 3.6, so
    # 2 is that conversation: a voice after the loudspeaker was as loud as
    # the one before, and nothing sat at the rail (the Orin NX, 12 December,
    # scratch/lead/mic/). The control is switched off first, then the gain
    # is set, so it cannot move the gain between the two.
    print("  - AGC: off, gain held at 2")
    print("  - PP_AGCTIME is not sent: 0.1 is refused (it must be 0.5 to 4),")
    print("    and after a restart the microphone keeps its own 0.9")
    run_xvf_command("PP_AGCONOFF", 0)
    run_xvf_command("PP_AGCGAIN", 2)
    
    print("  - Echo Cancellation: ON")
    run_xvf_command("PP_ECHOONOFF", 1)
    print()
    
    # Step 4: Disable LEDs
    print("[4/4] Disabling LEDs...")
    disable_all_leds()
    print()
    
    if not reached:
        # Usually no permission to open the USB device: see the udev rule
        # setup/install_board.sh installs.
        print("\n  ❌ The microphone did not accept its settings\n")
        return False

    print("\n  ✅ Configuration Complete")
    print("  🎯 DSP configured, LEDs disabled\n")

    return True


def configure_agc_20_ec():
    """Restart the microphone, then send the settings. A restart forgets
    anything sent before it, so the restart comes first."""
    print("\n" + "="*80)
    print("  🔊 XVF3800 Configuration: Reboot → DSP → LEDs")
    print("="*80 + "\n")

    print("[1/3] Rebooting device (software reset)...")
    result = run_xvf_command("REBOOT", 1)
    if result is not None:
        print("  ✅ REBOOT command sent")
        time.sleep(3)  # Wait for device to reboot
    else:
        print("  ⚠️  REBOOT command failed (device may already be reset)")
    print()
    return _send_the_settings()


def apply_settings():
    """The settings, without a restart. A microphone that just came back
    on USB has already forgotten them; restarting it would drop USB again."""
    print("\n" + "="*80)
    print("  🔊 XVF3800 Configuration: DSP → LEDs")
    print("="*80 + "\n")
    return _send_the_settings()


def watch():
    """Send the settings each time the microphone comes back on USB."""
    def present():
        return subprocess.run(["lsusb", "-d", f"{USB_VENDOR}:"], capture_output=True).returncode == 0

    seen = present()
    print(f"[tune] Watching for the microphone on USB (there now: {seen})")
    while True:
        time.sleep(2)
        now = present()
        if now and not seen and not _tuned_recently():
            print("[tune] The microphone came back on USB; sending its settings")
            if wait_for_microphone() and apply_settings():
                _mark_tuned()
        seen = now


def reset_defaults():
    """Reset to factory defaults"""
    print("\n" + "="*80)
    print("  🔄 RESETTING TO FACTORY DEFAULTS")
    print("="*80 + "\n")
    
    # Disable LEDs to reduce power draw
    disable_all_leds()
    print()
    
    print("[1/3] High-Pass Filter: OFF")
    run_xvf_command("AEC_HPFONOFF", 0)
    
    print("[2/3] AGC: OFF")
    run_xvf_command("PP_AGCONOFF", 0)
    
    print("[3/3] Echo Cancellation: OFF")
    run_xvf_command("PP_ECHOONOFF", 0)
    
    print("\n  ✅ Factory defaults restored\n")
    
    return True

def show_current_settings():
    """Show current XVF3800 settings"""
    print("\n" + "="*80)
    print("  📊 CURRENT XVF3800 SETTINGS")
    print("="*80 + "\n")
    
    settings = [
        ("High-Pass Filter", "AEC_HPFONOFF"),
        ("AGC Enabled", "PP_AGCONOFF"),
        ("AGC Gain", "PP_AGCGAIN"),
        ("AGC Target Level", "PP_AGCDESIREDLEVEL"),
        ("AGC Max Gain", "PP_AGCMAXGAIN"),
        ("AGC Attack Time", "PP_AGCTIME"),
        ("Echo Cancellation", "PP_ECHOONOFF"),
    ]
    
    for label, cmd in settings:
        value = run_xvf_command(cmd)
        if value is not None:
            print(f"  {label:25} : {value}")
        else:
            print(f"  {label:25} : ❌ Error reading")
    
    print("\n" + "="*80 + "\n")
    return True

def main():
    """Main execution"""
    # Check if xvf_host exists
    if not os.path.exists(XVF_HOST_PATH):
        print("\n" + "="*80)
        print("  ❌ ERROR: xvf_host not found")
        print("="*80)
        print(f"\n  Expected at: {XVF_HOST_PATH}")
        print("\n  Install it with: setup/install_board.sh --stage system\n")
        return 1

    preset = sys.argv[1] if len(sys.argv) > 1 else "agc_20_ec"
    if preset not in ("agc_20_ec", "apply", "reset", "show", "watch"):
        print(f"\n  ❌ Unknown preset: {preset}")
        print("\n  Available presets: agc_20_ec (the default), apply, reset, show, watch")
        return 1

    if preset == "watch":
        watch()
        return 0

    if preset == "agc_20_ec" and _tuned_recently():
        print("[tune] Settings were sent moments ago; not sent again")
        return 0

    if not wait_for_microphone():
        print(f"\n  ❌ No microphone on USB (vendor {USB_VENDOR}) after {USB_WAIT_S} s; nothing was sent\n")
        return 1
    
    print("\n" + "="*80)
    print("  🎙️  XVF3800 4 MIC ARRAY TUNER")
    print("  Hardware DSP Configuration for Speech Recognition")
    print("="*80)
    
    try:
        success = False
        
        # Presets
        if preset == "agc_20_ec":
            success = configure_agc_20_ec()
        elif preset == "apply":
            success = apply_settings()
        elif preset == "reset":
            success = reset_defaults()
        else:
            success = show_current_settings()

        if success and preset in ("agc_20_ec", "apply"):
            _mark_tuned()
        if success:
            return 0
        else:
            return 1
            
    except KeyboardInterrupt:
        print("\n\n  ⚠️  Interrupted by user")
        return 1
    except Exception as e:
        print(f"\n  ❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(main())

