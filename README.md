# PotatoMelt-CRB

Meltybrain (translational drift) robot firmware for an Adafruit ItsyBitsy 32u4.

This build now runs **[OpenMelt2](https://github.com/nothinglabs/openmelt2)** by Rich Olson
(nothinglabs) instead of the earlier custom PotatoMelt fork. The switch was made
because this robot uses a **4-channel PWM receiver** (FlySky FS2A), which OpenMelt2
reads directly. The previous PotatoMelt code (iBUS + DShot + tank mode) is still
available in git history at commit `8a647ff`.

The `openmelt/` sketch is upstream OpenMelt2 with small Linux/hardware fixes:

- `arduino.h` includes changed to `Arduino.h` (case-sensitive Linux builds)
- `THROTTLE_TYPE` set to `FIXED_PWM_THROTTLE` for a BLHeli_S ESC
- PWM duty values set for a 1000-2000us ESC signal at 490Hz
- Battery alert disabled (no voltage divider wired to A0 yet)

## Hardware

| Part | Notes |
|---|---|
| Adafruit ItsyBitsy 32u4 5V 16MHz | `adafruit:avr:itsybitsy32u4_5V` |
| Adafruit H3LIS331 400g accelerometer | I2C address `0x18` |
| FlySky FS2A 4-channel PWM receiver | 3 channels used |
| BLHeli_S 45A ESC | Configure for **PWM input**, not DShot |
| 2S LiPo | |

The accelerometer must be mounted so it experiences no more than 400g at the
expected maximum RPM.

## Wiring

### Receiver (FS2A, PWM)

| Receiver output | ItsyBitsy pin | Function |
|---|---|---|
| CH1 | **7** | Left / right steering |
| CH2 | **1** (`TX`) | Forward / back translation |
| CH3 | **0** (`RX`) | Throttle / spin |
| CH4 | — | Unused |
| `+` | **5V** | |
| `-` | **GND** | |

Pin 1 is used as an input by OpenMelt2; it is not a serial output in this firmware.

### Motors / ESC

| Signal | ItsyBitsy pin |
|---|---|
| ESC 1 signal | **9** |
| ESC 2 signal (optional) | **10** |
| ESC signal ground | **GND** |

Cut and insulate the ESC BEC red wire. Do not feed BEC 5V into the 5V rail.

### Accelerometer

| H3LIS331 | ItsyBitsy |
|---|---|
| VIN | **5V** (Adafruit breakout only) |
| GND | **GND** |
| SDA | **2** |
| SCL | **3** |
| SDO | Low / `0x18` |
| CS | High / float for I2C |

If using the SparkFun 3.3V breakout, power it from **3V**, add I2C level shifting,
and change `ACCEL_I2C_ADDRESS` to `0x19`.

### Heading LED

| LED | ItsyBitsy |
|---|---|
| Anode (+) through 100-330 ohm | **8** |
| Cathode (-) | **GND** |

Pin 8 is the heading beacon, not the on-board pin-13 LED. With no receiver
connected the board may look dark.

### Battery monitor (optional)

- 100k from battery + (after the switch) to **A0**
- 10k from **A0** to GND
- Re-enable `BATTERY_ALERT_ENABLED` in `openmelt/melty_config.h`

## Build and flash

Using `arduino-cli` from this repo:

```sh
arduino-cli compile --upload \
  -b adafruit:avr:itsybitsy32u4_5V \
  -p /dev/ttyACM0 \
  --library lib/Adafruit_SleepyDog_Library \
  --library lib/SparkFun_LIS331_Arduino_Library \
  openmelt/openmelt.ino
```

The 32u4 bootloader only stays up for a few seconds. If the automatic reset does
not catch, double-tap the reset button while the uploader is waiting.

## ESC configuration

The firmware outputs a **490Hz PWM** signal on pins 9/10:

| Setting | Value |
|---|---|
| `THROTTLE_TYPE` | `FIXED_PWM_THROTTLE` |
| `PWM_MOTOR_ON` | 250 (~2000us) |
| `PWM_MOTOR_COAST` | 125 (~1000us) |
| `PWM_MOTOR_OFF` | 125 (~1000us) |

Configure the BLHeli_S ESC for **PWM input**, 1000-2000us throttle range, and
verify it arms and reaches full throttle before installing the robot. OpenMelt2
has been tested most thoroughly with SimonK ESCs; BLHeli_S should work in PWM
mode but must be tested.

For a MOSFET/brushed setup instead, set `THROTTLE_TYPE` to `BINARY_THROTTLE`.

## Motor / ESC test

`tools/motor_test.py` uploads a tiny standalone sketch that bypasses OpenMelt2,
the receiver, and the accelerometer. It outputs a standard **50 Hz servo PWM**
signal on pin 9 and ramps the motor from 1000 us to 1300 us and back:

```sh
python3 tools/motor_test.py
```

Interactive throttle control:

```sh
python3 tools/motor_test.py --interactive
```

Commands are `+` / `-` (25 us steps), `0` for idle, `r` for the automatic ramp,
and `q` to quit.

This is the quickest way to tell whether the ESC itself arms and drives the
motor. If it works at 50 Hz but not with OpenMelt2's 490 Hz signal, the problem
is the board's PWM output or wiring, not the ESC firmware.

The script uploads the test firmware, so the normal OpenMelt2 firmware is
replaced until you flash it again. Add `--restore` to re-upload OpenMelt2 when
the test exits:

```sh
python3 tools/motor_test.py --restore
```

Use `--no-upload` to connect to the test firmware without reflashing it.

**Safety:** remove the propeller/wheel load, restrain the robot, use a smoke
stopper, and connect the ESC battery only after the board is running at idle.

## Controls

OpenMelt2 uses 3 channels: CH1 steering, CH2 forward/back, CH3 throttle.

- Hold the stick back ~1s at rest to enter configuration mode.
- In config mode, spin up and adjust steering until the heading LED tracks.
- Pull back to translate "backwards" and use the lower diagonal stick positions
  to adjust the LED heading offset.
- Exit config mode by holding the stick back ~1s at zero throttle.

Configuration is saved to EEPROM when leaving config mode.

## Live telemetry

The firmware prints diagnostics over USB serial at **115200** baud while it is
waiting for an RC signal and while it is sitting idle (throttle at 0). It does
not print while spinning.

Any serial terminal works:

```sh
arduino-cli monitor -p /dev/ttyACM0 -c baudrate=115200
# or
stty -F /dev/ttyACM0 115200 raw -echo && cat /dev/ttyACM0
```

A cleaner live display with optional CSV logging is included:

```sh
python3 tools/monitor.py
python3 tools/monitor.py --csv rc-log.csv
python3 tools/monitor.py --raw
```

To get continuous output while moving the throttle (motors disabled), uncomment
`JUST_DO_DIAGNOSTIC_LOOP` in `openmelt/melty_config.h`, reflash, and the firmware
will print every 250 ms without ever driving the motors. Comment it out and
reflash to return to normal operation.

Do not add serial printing inside the spin loop for flight use: USB serial can
block and disturb the motor timing.

## Safety

This is a spinning robot. Keep the battery disconnected while connecting USB,
because USB power can put the controller in an unexpected state. Verify receiver
failsafe sets throttle to zero. Use a switch rated for the full motor current.
