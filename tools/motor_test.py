#!/usr/bin/env python3
"""
Upload a minimal ESC test firmware and make the motor move.

This bypasses OpenMelt2, the receiver, and the accelerometer. The test firmware
outputs a standard 50 Hz servo PWM signal on pin 9, which is the most compatible
signal for a BLHeli_S ESC.

Default mode runs a short automatic ramp:
    1000 us -> 1300 us -> 1000 us

Interactive mode lets you raise/lower the throttle yourself:
    python3 tools/motor_test.py --interactive

Safety:
    - remove the propeller / wheel load
    - restrain the robot
    - use a smoke stopper
    - connect the ESC battery only after the firmware is running at idle

Examples:
    python3 tools/motor_test.py
    python3 tools/motor_test.py --interactive
    python3 tools/motor_test.py --no-upload --interactive
    python3 tools/motor_test.py --restore
"""

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: pip install pyserial")

REPO_ROOT = Path(__file__).resolve().parent.parent
TEST_SKETCH = REPO_ROOT / "tools" / "motor_test"
OPENMELT_SKETCH = REPO_ROOT / "openmelt" / "openmelt.ino"

DEFAULT_FQBN = "adafruit:avr:itsybitsy32u4_5V"
DEFAULT_BAUD = 115200


def find_arduino_cli(explicit):
    if explicit:
        return explicit

    env_cli = os.environ.get("ARDUINO_CLI")
    if env_cli:
        return env_cli

    on_path = shutil.which("arduino-cli")
    if on_path:
        return on_path

    # Convenience fallback for the toolchain used during development on this
    # machine. Set ARDUINO_CLI if your install is somewhere else.
    fallback = Path("/tmp/opencode/arduino/arduino-cli")
    if fallback.exists():
        return str(fallback)

    sys.exit(
        "arduino-cli was not found. Install it or set ARDUINO_CLI=/path/to/arduino-cli."
    )


def find_port(explicit):
    if explicit:
        return explicit

    candidates = sorted(glob.glob("/dev/ttyACM*")) + sorted(glob.glob("/dev/ttyUSB*"))
    if not candidates:
        sys.exit("No serial port found. Plug in the ItsyBitsy or pass --port.")

    if len(candidates) > 1:
        sys.exit(
            "Multiple serial ports found: "
            + ", ".join(candidates)
            + ". Choose one with --port."
        )

    return candidates[0]


def arduino_cli_base(args):
    cmd = [args.arduino_cli]
    if args.config_file:
        cmd.extend(["--config-file", args.config_file])
    else:
        # If we are using the bundled fallback CLI, prefer its local config.
        local_conf = Path(args.arduino_cli).resolve().parent / "data" / "arduino-cli.yaml"
        if local_conf.exists():
            cmd.extend(["--config-file", str(local_conf)])
    return cmd


def find_avrdude():
    candidates = []
    for pattern in (
        str(Path.home() / ".arduino15/packages/arduino/tools/avrdude/*/bin/avrdude"),
        str(Path.home() / ".arduino15/packages/adafruit/tools/avrdude/*/bin/avrdude"),
    ):
        candidates.extend(sorted(glob.glob(pattern)))

    on_path = shutil.which("avrdude")
    if on_path:
        candidates.append(on_path)

    for avrdude in candidates:
        conf_candidates = (
            Path(avrdude).parent.parent / "etc" / "avrdude.conf",
            Path("/etc/avrdude.conf"),
        )
        for conf in conf_candidates:
            if conf.exists():
                return avrdude, str(conf)

    sys.exit(
        "avrdude was not found. Install it with the Arduino AVR core or set up "
        "the normal arduino-cli upload path."
    )


def usb_device_present(vendor, product):
    for device in glob.glob("/sys/bus/usb/devices/*"):
        try:
            vid = Path(device, "idVendor").read_text().strip()
            pid = Path(device, "idProduct").read_text().strip()
        except OSError:
            continue
        if vid == vendor and pid == product:
            return True
    return False


def wait_for_bootloader(timeout=120):
    deadline = time.monotonic() + timeout
    announced = False
    while time.monotonic() < deadline:
        if usb_device_present("239a", "000e"):
            return True
        if not announced and time.monotonic() > deadline - timeout + 3:
            print("Waiting for the 32u4 bootloader...")
            print("If nothing happens, double-tap the reset button now.")
            announced = True
        time.sleep(0.1)
    return False


def wait_for_normal_port(fallback, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if usb_device_present("239a", "800e"):
            candidates = sorted(glob.glob("/dev/ttyACM*"))
            if candidates:
                return candidates[0]
        time.sleep(0.2)
    return fallback


def compile_sketch(args, sketch, libraries=()):
    build_dir = Path(tempfile.mkdtemp(prefix="openmelt-build-"))
    cmd = arduino_cli_base(args)
    cmd.extend(
        [
            "compile",
            "-b",
            args.fqbn,
            "--output-dir",
            str(build_dir),
        ]
    )
    for library in libraries:
        cmd.extend(["--library", str(library)])
    cmd.append(str(sketch))

    print("Compiling", sketch)
    subprocess.run(cmd, check=True)

    hex_files = [
        path
        for path in build_dir.glob("*.hex")
        if not path.name.endswith(".with_bootloader.hex")
    ]
    if not hex_files:
        sys.exit(f"Compile produced no .hex file in {build_dir}")
    return hex_files[0]


def flash_hex(port, hex_path):
    avrdude, conf = find_avrdude()

    print("Resetting into the bootloader...")
    if Path(port).exists():
        subprocess.run(["stty", "-F", port, "1200"], check=False)

    if not wait_for_bootloader():
        sys.exit("Bootloader did not appear. Double-tap reset and try again.")

    # The bootloader can take a moment to expose its CDC serial port.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not os.access(port, os.W_OK):
        time.sleep(0.1)
    if not os.access(port, os.W_OK):
        print("Bootloader serial port changed; re-detecting...")
        port = find_port(None)

    cmd = [
        avrdude,
        "-C",
        conf,
        "-v",
        "-patmega32u4",
        "-cavr109",
        f"-P{port}",
        "-b57600",
        "-D",
        f"-U",
        f"flash:w:{hex_path}:i",
    ]

    print("Flashing", hex_path)
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr)
        raise subprocess.CalledProcessError(result.returncode, cmd)

    for line in result.stdout.splitlines():
        if any(word in line for word in ("Writing", "Reading", "verified", "bytes")):
            print(line)

    print("Waiting for the board to restart...")
    return wait_for_normal_port(port)


def upload_sketch(args, sketch, libraries=()):
    hex_path = compile_sketch(args, sketch, libraries)
    return flash_hex(args.port, hex_path)


def open_serial(port, baud):
    deadline = time.monotonic() + 20
    last_error = None
    while time.monotonic() < deadline:
        try:
            return serial.Serial(port, baud, timeout=0.1)
        except (serial.SerialException, OSError) as exc:
            last_error = exc
            time.sleep(0.25)
    sys.exit(f"Could not open {port}: {last_error}")


def start_reader(ser, stop_event, ramp_done):
    def reader():
        while not stop_event.is_set():
            try:
                raw = ser.readline()
            except (serial.SerialException, OSError, TypeError):
                break
            if not raw:
                continue

            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue

            print(line)
            if "RAMP DONE" in line:
                ramp_done.set()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    return thread


def start_heartbeat(ser, stop_event):
    def heartbeat():
        while not stop_event.wait(0.5):
            try:
                ser.write(b"k")
            except (serial.SerialException, OSError):
                break

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    return thread


def wait_for_arm_delay(seconds=5.5):
    print()
    print("Waiting for the ESC to arm at 1000 us.")
    print("If the battery is not connected yet, connect it now through a smoke stopper.")
    time.sleep(seconds)


def run_ramp(ser, ramp_done):
    print()
    print("Starting automatic ramp...")
    ser.write(b"r")

    if ramp_done.wait(timeout=20):
        print("Ramp finished.")
    else:
        print("Did not see RAMP DONE. The motor may not have armed.")
    time.sleep(0.5)


def run_interactive(ser):
    print()
    print("Interactive motor test")
    print("  + / u   increase throttle by 25 us")
    print("  - / d   decrease throttle by 25 us")
    print("  0 / s   idle (1000 us)")
    print("  r       automatic ramp")
    print("  q       stop and quit")
    print()

    while True:
        try:
            command = input("motor> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not command:
            continue

        if command in ("q", "quit", "exit"):
            break

        if command in ("h", "help", "?"):
            print("Commands: + - 0 r q")
            continue

        if command in ("+", "u", "-", "d", "0", "s", "r"):
            ser.write(command.encode("utf-8"))
        else:
            print("Unknown command. Use + - 0 r q.")


def main():
    parser = argparse.ArgumentParser(description="Minimal ESC/motor test")
    parser.add_argument("-p", "--port", help="serial port (default: auto-detect)")
    parser.add_argument("-b", "--baud", type=int, default=DEFAULT_BAUD)
    parser.add_argument("--fqbn", default=DEFAULT_FQBN)
    parser.add_argument("--arduino-cli", help="path to arduino-cli")
    parser.add_argument("--config-file", help="arduino-cli config file")
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="control the throttle manually instead of running the automatic ramp",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="connect to the test firmware without uploading it",
    )
    parser.add_argument(
        "--restore",
        action="store_true",
        help="re-upload the normal OpenMelt2 firmware when the test exits",
    )
    args = parser.parse_args()

    args.port = find_port(args.port)
    args.arduino_cli = find_arduino_cli(args.arduino_cli)

    if not args.no_upload:
        try:
            args.port = upload_sketch(args, TEST_SKETCH)
        except subprocess.CalledProcessError:
            sys.exit(
                "Upload failed. Try double-tapping the reset button while the "
                "uploader is waiting, or use --no-upload if the test firmware is "
                "already on the board."
            )

        # The board usually re-enumerates after upload.
        time.sleep(1.5)

    ser = open_serial(args.port, args.baud)
    stop_event = threading.Event()
    ramp_done = threading.Event()

    start_reader(ser, stop_event, ramp_done)
    start_heartbeat(ser, stop_event)

    try:
        wait_for_arm_delay()
        if args.interactive:
            run_interactive(ser)
        else:
            run_ramp(ser, ramp_done)
    finally:
        try:
            ser.write(b"0")
            time.sleep(0.2)
        except (serial.SerialException, OSError):
            pass

        stop_event.set()
        time.sleep(0.2)
        ser.close()

        if args.restore:
            print()
            print("Restoring OpenMelt2 firmware...")
            try:
                upload_sketch(
                    args,
                    OPENMELT_SKETCH,
                    libraries=(
                        REPO_ROOT / "lib" / "Adafruit_SleepyDog_Library",
                        REPO_ROOT / "lib" / "SparkFun_LIS331_Arduino_Library",
                    ),
                )
            except subprocess.CalledProcessError:
                print(
                    "Could not restore OpenMelt2. Run the build command from README.md "
                    "to flash it again."
                )

    print("Motor test finished. Output is back at 1000 us.")


if __name__ == "__main__":
    main()
