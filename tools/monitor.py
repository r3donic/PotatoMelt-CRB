#!/usr/bin/env python3
"""
Live monitor for OpenMelt2 serial diagnostics.

Usage:
    python3 tools/monitor.py                      # /dev/ttyACM0 @ 115200
    python3 tools/monitor.py -p /dev/ttyACM1
    python3 tools/monitor.py --csv rc-log.csv
    python3 tools/monitor.py --raw

The firmware prints diagnostics while waiting for an RC signal and while
sitting idle (throttle at 0). It does not print during spin-up/spinning.
"""

import argparse
import csv
import re
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: pip install pyserial")

FIELDS = {
    "accel_g": r"Raw Accel G:\s*(-?[\d.]+)",
    "health": r"RC Health:\s*(\d)",
    "throttle": r"RC Throttle:\s*(-?\d+)",
    "leftright": r"RC L/R:\s*(-?\d+)",
    "forback": r"RC F/B:\s*(-?\d+)",
    "radius": r"Accel Radius:\s*(-?[\d.]+)",
    "led_offset": r"Heading Offset:\s*(-?\d+)",
    "zero_g": r"Zero G Offset:\s*(-?[\d.]+)",
    "battery": r"Battery Voltage:\s*(-?[\d.]+)",
}

RES = {name: re.compile(pattern) for name, pattern in FIELDS.items()}

FB_NAMES = {1: "FWD", 0: "---", -1: "BACK"}


def parse(line):
    values = {}
    for name, regex in RES.items():
        match = regex.search(line)
        if match:
            values[name] = match.group(1)
    return values


def fmt(values):
    health = "OK " if values.get("health") == "1" else "LOST"
    throttle = values.get("throttle", "?")
    lr = values.get("leftright", "?")
    fb = values.get("forback", "?")
    fb_name = FB_NAMES.get(int(fb), "?") if fb not in (None, "?") else "?"
    accel = values.get("accel_g", "?")
    radius = values.get("radius", "?")
    led = values.get("led_offset", "?")
    zero = values.get("zero_g", "?")
    battery = values.get("battery")

    text = (
        f"RC {health}  thr={throttle:>3}%  "
        f"L/R={lr:>4}  F/B={fb_name:>4}  "
        f"accel={accel:>6}g  radius={radius}cm  led={led}  zero={zero}g"
    )
    if battery is not None:
        text += f"  batt={battery}V"
    return text


def main():
    parser = argparse.ArgumentParser(description="Live OpenMelt2 diagnostics monitor")
    parser.add_argument("-p", "--port", default="/dev/ttyACM0")
    parser.add_argument("-b", "--baud", type=int, default=115200)
    parser.add_argument("--csv", metavar="FILE", help="append parsed rows to a CSV file")
    parser.add_argument("--raw", action="store_true", help="print the raw firmware lines")
    args = parser.parse_args()

    csv_file = csv_writer = None
    if args.csv:
        csv_file = open(args.csv, "a", newline="")
        csv_writer = csv.writer(csv_file)
        if csv_file.tell() == 0:
            csv_writer.writerow(["iso_time", *FIELDS.keys()])

    try:
        ser = serial.Serial(args.port, args.baud, timeout=1)
    except serial.SerialException as exc:
        sys.exit(f"Could not open {args.port}: {exc}")

    print(f"Listening on {args.port} @ {args.baud}. Ctrl+C to stop.")
    last_data = time.monotonic()

    try:
        while True:
            raw = ser.readline()
            if not raw:
                if time.monotonic() - last_data > 2:
                    sys.stdout.write("\rno data (firmware only prints while idle / waiting for RC)   ")
                    sys.stdout.flush()
                continue

            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue

            last_data = time.monotonic()

            if args.raw:
                print(line)
                continue

            values = parse(line)
            if not values:
                continue

            sys.stdout.write("\r" + fmt(values).ljust(110))
            sys.stdout.flush()

            if csv_writer:
                csv_writer.writerow([time.strftime("%Y-%m-%dT%H:%M:%S"), *[
                    values.get(name, "") for name in FIELDS
                ]])
                csv_file.flush()
    except KeyboardInterrupt:
        pass
    finally:
        print()
        ser.close()
        if csv_file:
            csv_file.close()


if __name__ == "__main__":
    main()
