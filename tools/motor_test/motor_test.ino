// Minimal ESC test firmware for the ItsyBitsy 32u4.
//
// This intentionally does NOT use OpenMelt2, the receiver, or the accelerometer.
// It puts a standard 50 Hz servo PWM signal on pin 9 so you can verify that the
// ESC arms and the motor turns.
//
// Safety:
//   - remove the propeller / wheel load
//   - restrain the robot
//   - power the ESC through a smoke stopper
//   - keep the throttle at idle when connecting the battery
//
// Serial commands (115200 baud):
//   + or u  increase throttle by 25 us
//   - or d  decrease throttle by 25 us
//   0 or s  idle (1000 us)
//   r       automatic ramp: 1000 -> 1300 -> 1000 us
//   k       keep-alive heartbeat (the firmware idles after 3 s without one)

const uint8_t ESC_PIN = 9;

const unsigned int IDLE_US = 1000;
const unsigned int MAX_US = 2000;
const unsigned int STEP_US = 25;

const unsigned int RAMP_TARGET_US = 1300;
const unsigned long RAMP_STEP_MS = 150;
const unsigned long RAMP_HOLD_MS = 1500;

const unsigned long ARM_DELAY_MS = 5000;
const unsigned long COMMAND_TIMEOUT_MS = 3000;

unsigned int throttle_us = IDLE_US;
unsigned long boot_ms = 0;
unsigned long last_command_ms = 0;

bool ramp_active = false;
bool ramp_holding = false;
int ramp_direction = 1;
unsigned long ramp_last_step_ms = 0;
unsigned long ramp_hold_start_ms = 0;

void print_throttle(const char *label) {
  Serial.print(label);
  Serial.print(": ");
  Serial.print(throttle_us);
  Serial.println(" us");
}

// Timer1 fast PWM, top = ICR1, prescaler 8.
// 16 MHz / 8 = 2 MHz -> 0.5 us per tick.
// ICR1 = 39999 -> 20 ms period = 50 Hz.
// OCR1A = 2000 -> 1000 us, OCR1A = 4000 -> 2000 us.
void setup_esc_pwm() {
  pinMode(ESC_PIN, OUTPUT);

  noInterrupts();
  TCCR1A = 0;
  TCCR1B = 0;
  TCNT1 = 0;
  ICR1 = 39999;
  OCR1A = IDLE_US * 2;
  TCCR1A = _BV(COM1A1) | _BV(WGM11);
  TCCR1B = _BV(WGM13) | _BV(WGM12) | _BV(CS11);
  interrupts();
}

void apply_throttle() {
  OCR1A = throttle_us * 2;
}

void start_ramp() {
  if (millis() - boot_ms < ARM_DELAY_MS) {
    Serial.println("Still waiting for the ESC to arm. Try again in a moment.");
    return;
  }

  ramp_active = true;
  ramp_holding = false;
  ramp_direction = 1;
  ramp_last_step_ms = millis();

  throttle_us = IDLE_US;
  apply_throttle();
  Serial.println("RAMP start: 1000 -> 1300 -> 1000 us");
}

void handle_command(char command) {
  last_command_ms = millis();

  switch (command) {
    case '+':
    case 'u':
      if (millis() - boot_ms < ARM_DELAY_MS) {
        Serial.println("Still waiting for the ESC to arm. Try again in a moment.");
        break;
      }
      ramp_active = false;
      if (throttle_us + STEP_US <= MAX_US) throttle_us += STEP_US;
      apply_throttle();
      print_throttle("THROTTLE");
      break;

    case '-':
    case 'd':
      ramp_active = false;
      if (throttle_us >= IDLE_US + STEP_US) {
        throttle_us -= STEP_US;
      } else {
        throttle_us = IDLE_US;
      }
      apply_throttle();
      print_throttle("THROTTLE");
      break;

    case '0':
    case 's':
      ramp_active = false;
      throttle_us = IDLE_US;
      apply_throttle();
      print_throttle("IDLE");
      break;

    case 'r':
      start_ramp();
      break;

    case 'k':
      // Heartbeat only.
      break;

    default:
      Serial.println("Commands: + - 0 r k");
      break;
  }
}

void update_ramp() {
  if (!ramp_active) return;

  unsigned long now = millis();

  if (ramp_holding) {
    if (now - ramp_hold_start_ms >= RAMP_HOLD_MS) {
      ramp_holding = false;
      ramp_direction = -1;
      ramp_last_step_ms = now;
      Serial.println("RAMP down");
    }
    return;
  }

  if (now - ramp_last_step_ms < RAMP_STEP_MS) return;
  ramp_last_step_ms = now;

  if (ramp_direction > 0) {
    if (throttle_us + STEP_US >= RAMP_TARGET_US) {
      throttle_us = RAMP_TARGET_US;
      apply_throttle();
      print_throttle("RAMP");
      ramp_holding = true;
      ramp_hold_start_ms = now;
      Serial.println("RAMP hold");
    } else {
      throttle_us += STEP_US;
      apply_throttle();
      print_throttle("RAMP");
    }
  } else {
    if (throttle_us <= IDLE_US + STEP_US) {
      throttle_us = IDLE_US;
      apply_throttle();
      print_throttle("RAMP");
      ramp_active = false;
      Serial.println("RAMP DONE");
    } else {
      throttle_us -= STEP_US;
      apply_throttle();
      print_throttle("RAMP");
    }
  }
}

void setup() {
  // Start the 50 Hz signal first so the ESC sees a valid idle pulse early.
  setup_esc_pwm();

  Serial.begin(115200);
  boot_ms = millis();
  last_command_ms = millis();

  // Wait for USB serial, but keep sending 1000 us to the ESC.
  while (!Serial && millis() - boot_ms < 2000) {
    delay(10);
  }

  Serial.println();
  Serial.println("OpenMelt ESC motor test");
  Serial.print("Signal: pin ");
  Serial.print(ESC_PIN);
  Serial.println(" at 50 Hz servo PWM");
  Serial.println("Idle: 1000 us, max: 2000 us");
  Serial.println("Commands: + - 0 r k");
  Serial.print("Waiting ");
  Serial.print(ARM_DELAY_MS / 1000);
  Serial.println(" s before accepting throttle input...");
  print_throttle("THROTTLE");
}

void loop() {
  while (Serial.available() > 0) {
    char command = Serial.read();
    if (command == '\r' || command == '\n' || command == ' ') continue;
    handle_command(command);
  }

  // Failsafe: if the host disappears, go back to idle.
  if (millis() - last_command_ms > COMMAND_TIMEOUT_MS) {
    if (throttle_us != IDLE_US || ramp_active) {
      ramp_active = false;
      throttle_us = IDLE_US;
      apply_throttle();
      Serial.println("TIMEOUT -> idle");
    }
    last_command_ms = millis();
  }

  update_ramp();
}
