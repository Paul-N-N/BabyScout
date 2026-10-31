# BabyScout Pico 2 W — Complete Wiring Guide

Everything in this file matches the deployed code exactly
(`main.py`, `lib/pin.py`, `lib/display.py`).

## Control scheme

- **9 keyboard switches** = Sleep, Wet, Solid, Wet+Solid, Bottle,
  Left Breast, Breast Feed, Right Breast, Tummy Time
- **EC11 knob turn** = set breast-pump volume (10–500 ml, auto-saves)
- **EC11 center press** = the Breast Pump action (start/stop + record)
- **SSD1306 OLED** = live status of all of the above

## Parts

| Part | Pins | Notes |
|---|---|---|
| 9 keyboard switches (momentary) | 2 each | electrically identical to tactile buttons |
| EC11 rotary encoder with center push button | 5 (A, B, C, GND, +V) | 3–4 wires used |
| SSD1306 OLED 0.96" I2C module | 4 (GND, VCC, SCL, SDA) | **I2C version, not SPI** |
| Pico 2 W | — | powered via USB-C (5 V) |
| Jumper wires | — | ~25 wires |

## Master diagram

```
                        USB-C 5V (power in)
        ┌─────────────────────────────────────────────────────────┐
        │                         PICO 2 W                        │
  LEFT  │                                                             RIGHT
  EDGE  │   pin  GP     wire to             pin  GP       wire to    EDGE
        │─────────────────────────────────────────────────────────────────────
        │  1   GP0    (free/reserved)       21   GP13     (free/reserved)
        │  2   GP1    (free/reserved)       22   GP12     (free/reserved)
        │  3   GP2   ─── SLEEP btn ─────────┐                              │
        │  4   GP3   ─── WET DIAPER btn ────┤                              │
        │  5   GP4   ─── SOLID DIAPER btn ──┤                              │
        │  6   GP5   ─── WET+SOLID btn ─────┤                              │
        │  7   GP6   ─── BOTTLE btn ────────┤                              │
        │  8   GP7   ─── LEFT BREAST btn ───┤                              │
        │  9   GP8   ─── BREAST FEED btn ───┤                              │
        │ 10   GP9   ─── RIGHT BREAST btn ──┤                              │
        │ 11   GND ─── ALL BUTTON COMMONS ──┼──────────────────────────────┤
        │ 12   VSYS  (do not use)           │                              │
        │ 13   3V3 ─── OLED VCC ────────────┤                              │
        │ 14   GP16   (free/reserved)       │                              │
        │ 15   GP17  ─── EC11 channel A ────┤                              │
        │ 16   GP18  ─── EC11 channel B ────┤                              │
        │ 17   GP19  ─── EC11 center sw ────┤   (center = BREAST PUMP)    │
        │ 18   GP20   (free/reserved)       23   GP11     (free/reserved)  │
        │ 19   GP21   (free/reserved)       24   GP10  ─── TUMMY TIME btn ─┤
        │ 20   GP22   (free/reserved)       25   GP15  ─── OLED SCL ───────┤
        │                                    26   GP14  ─── OLED SDA ──────┤
        │                                    27   3V3    (spare)           │
        │                                    28   5V     (do not use)      │
        │                                    29   VIN    (do not use)      │
        │                                    30   ADC    (do not use)      │
        │                                    31   GP23   CYW43 (reserved)  │
        │                                    32   GP24   CYW43 (reserved)  │
        │                                    33   GP25   CYW43 (reserved)  │
        │                                    34   GP26   CYW43 (reserved)  │
        │                                    35   GP27   CYW43 (reserved)  │
        │                                    36   GP28   CYW43 (reserved)  │
        │                                    37   GP29   CYW43 (reserved)  │
        │                                    38   GND ─── OLED GND ────────┤
        │                                    39   VSYS   (do not use)      │
        │                                    40   3V3    (spare)           │
        └─────────────────────────────────────────────────────────────────┘

  All button second wires + EC11 GND + OLED GND  ──►  one GND rail (pins 11 / 38)
```

## 1) The 9 keyboard switches

One wire from each switch to its GPIO, the other wire to GND.
Internal pull-ups are enabled in code (`BUTTON_TO_GROUND = True`), so
**no external resistors are needed**. Press = pin pulled LOW.

| Switch (label on screen) | GPIO | Pico pin # |
|---|---|---|
| Sleep | GP2 | 3 |
| Wet diaper | GP3 | 4 |
| Solid diaper | GP4 | 5 |
| Wet + Solid diaper | GP5 | 6 |
| Bottle feed | GP6 | 7 |
| Left breast | GP7 | 8 |
| Breast feed | GP8 | 9 |
| Right breast | GP9 | 10 |
| Tummy time | GP10 | 24 |
| **Common (all switches)** | **GND** | **11 or 38** |

## 2) EC11 rotary encoder — the breast pump

Open-drain channels + internal pull-ups: **no external resistors needed**.

| EC11 pin | Function | GPIO | Pico pin # |
|---|---|---|---|
| A | channel A (turn = volume) | GP17 | 15 |
| B | channel B (turn = volume) | GP18 | 16 |
| C | **center push = BREAST PUMP action** | GP19 | 17 |
| GND | common | GND | 11 or 38 |
| +V (if fitted) | supply | 3V3 | 13 (optional) |

- Turn = set pump volume, ±5 ml per detent, clamped 10–500 ml
- Volume **auto-saves** ~0.8 s after you stop turning (one flash write per
  adjustment) and shows `Volume saved / N ml` on the OLED
- Center press (hold ≥ 150 ms) = fire the Breast Pump action (start/stop +
  record at that volume), same OK/FAILED feedback as the keys
- With the encoder unplugged the pull-ups hold all three lines HIGH and the
  app is completely safe (no phantom steps, no phantom pumps) — verified

## 3) SSD1306 OLED (I2C)

| OLED pin | Function | GPIO | Pico pin # |
|---|---|---|---|
| GND | ground | GND | 11 or 38 |
| VCC | 3.3 V power | 3V3 | 13 |
| SCL | I2C clock | **GP15** | 25 |
| SDA | I2C data | **GP14** | 26 |

**Build quirk (important):** this MicroPython build only accepts fixed
I2C1 pin *pairs* — `(2,3) (10,11) (14,15) (18,19) (22,23)`. The common
"GP15/GP16" default is NOT a valid pair here, so the display MUST sit on
GP14 (SDA) / GP15 (SCL). Address 0x3C is auto-detected (0x3D also tried).
The module has internal pull-ups + regulator: no external parts needed.

## 4) Power

- Pico powered from USB-C (5 V wall charger or hub)
- 3V3 pin (13/27/40) supplies the OLED (~20–30 mA) — well within budget
- Switches & encoder are pure signal (no supply needed)
- Do NOT connect VCC to the 5V/VIN pins, and do not back-power the 3V3 pin

## 5) Reserved / do-not-touch pins

- **GP23–GP29** — CYW43 WiFi radio (internal). Never wire anything here.
- **VSYS / ADC** — internal measurement pins, leave alone.
- **Free for future use:** GP0, GP1, GP11, GP12, GP13, GP16, GP20–GP22.
- The status LED is the **onboard** CYW43 LED (GP25) — no external LED.

## 6) Quick sanity checks after wiring

1. **Power on.** OLED shows a 1 s splash box, then
   `BabyScout / starting up...` → `Waiting...` → `BabyScout ready / press a button`.
   Onboard LED blinks while waiting, solid when ready.
2. **Turn the knob** → `Pump Volume / N ml` live-updates; stop turning →
   `Volume saved / N ml`.
3. **Center press (hold ~0.2 s)** → Breast Pump fires → `OK: Breast Pump`
   (or `FAILED: Breast Pump` if BabyBuddy is unreachable).
4. **Press any key** → `OK: <action>` (or `FAILED: <action>` + retry).
5. **Reboot** → the pump volume is still there.

Bench tests (from PC, Pico on COMx):

```bash
python -m mpremote connect COM6 reset
python -m mpremote connect COM6 run bench_button_test.py      # needs the 9 switches wired
python -m mpremote connect COM6 run bench_encoder_test.py     # no knob needed
python -m mpremote connect COM6 run bench_display_test.py     # needs the OLED wired
```

## 1) BabyBuddy buttons (11)

One wire from each button to its GPIO, the other wire to GND.
Internal pull-ups are enabled in code (`BUTTON_TO_GROUND = True`), so
**no external resistors are needed**. Press = pin pulled LOW.

| Button (label on screen) | GPIO | Pico pin # |
|---|---|---|
| Sleep | GP2 | 3 |
| Wet + Solid diaper | GP3 | 4 |
| Solid diaper | GP4 | 5 |
| Wet diaper | GP5 | 6 |
| Bottle feed | GP6 | 7 |
| Right breast | GP7 | 8 |
| Breast feed | GP8 | 9 |
| Left breast | GP9 | 10 |
| Tummy time | GP10 | 24 |
| Breast pump (uses knob volume) | GP11 | 23 |
| Gas / burp | GP12 | 22 |
| **Common (all buttons)** | **GND** | **11 or 38** |

## 2) EC11 rotary encoder (pump volume 10–500 ml)

Open-drain channels + internal pull-ups: **no external resistors needed**.

| EC11 pin | Function | GPIO | Pico pin # |
|---|---|---|---|
| A | channel A | GP17 | 15 |
| B | channel B | GP18 | 16 |
| C | center push button (save volume) | GP19 | 17 |
| GND | common | GND | 11 or 38 |
| +V (if fitted) | supply | 3V3 | 13 (optional) |

- Turn = ±5 ml per detent, clamped 10–500 ml
  (**clockwise = increase**, counter-clockwise = decrease)
- Center press = save to `pump_volume.json` (survives reboot)
- With the encoder unplugged the pin pull-ups hold both channels HIGH and
  the app is completely safe (no phantom steps) — verified on hardware

## 3) SSD1306 OLED (I2C)

| OLED pin | Function | GPIO | Pico pin # |
|---|---|---|---|
| GND | ground | GND | 11 or 38 |
| VCC | 3.3 V power | 3V3 | 13 |
| SCL | I2C clock | **GP15** | 25 |
| SDA | I2C data | **GP14** | 26 |

**Build quirk (important):** this MicroPython build only accepts fixed
I2C1 pin *pairs* — `(2,3) (10,11) (14,15) (18,19) (22,23)`. The common
"GP15/GP16" default is NOT a valid pair here, so the display MUST sit on
GP14 (SDA) / GP15 (SCL). Address 0x3C is auto-detected (0x3D also tried).
The module has internal pull-ups + regulator: no external parts needed.

## 4) Power

- Pico powered from USB-C (5 V wall charger or hub)
- 3V3 pin (13/27/40) supplies the OLED (~20–30 mA) — well within budget
- Buttons & encoder are pure signal (no supply needed)
- Do NOT connect VCC to the 5V/VIN pins, and do not back-power the 3V3 pin

## 5) Reserved / do-not-touch pins

- **GP23–GP29** — CYW43 WiFi radio (internal). Never wire anything here.
- **VSYS / ADC** — internal measurement pins, leave alone.
- **GP0, GP1, GP13, GP16, GP20, GP21, GP22** — currently free (reserved for
  future buttons; the code's button list only uses GP2–GP12).
- The status LED is the **onboard** CYW43 LED (GP25) — no external LED.

## 6) Quick sanity checks after wiring

1. **Power on.** OLED shows a 1 s splash box, then
   `BabyScout / starting up...` → `Waiting...` → `BabyScout ready / press a button`.
   Onboard LED blinks while waiting, solid when ready.
2. **Turn the knob** → `Pump Volume / N ml` live-updates (±5 ml per detent),
   quick LED blip per step.
3. **Center press** → `Volume saved / N ml`; log shows `(saved)`.
4. **Press any button** → `OK: <action>` (or `FAILED: <action>` + retry).
5. **Reboot** → the pump volume is still there.

Bench tests (from PC, Pico on COMx):

```bash
python -m mpremote connect COM6 reset
python -m mpremote connect COM6 run bench_button_test.py      # needs buttons wired
python -m mpremote connect COM6 run bench_encoder_test.py     # no knob needed
python -m mpremote connect COM6 run bench_display_test.py     # needs OLED wired
```