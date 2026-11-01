# SSD1306 OLED status display (I2C), wrapped so a MISSING or BROKEN display
# can never affect the app: if nothing is found on the bus, every call below
# is a no-op and BabyScout runs exactly as it did before the display existed.
#
# Wiring (4-pin I2C SSD1306 module):
#   GND -> GND
#   VCC -> 3V3
#   SDA -> GP14
#   SCL -> GP15
#
# NOTE: this MicroPython build only accepts fixed (sda, scl) pin PAIRS for
# I2C1: (2,3), (10,11), (14,15), (18,19), (22,23). GP15/GP16 (the common
# default) is NOT one of them - the valid free pair is GP14/GP15.
#
# Driver: lib/ssd1306.py (TimHanewich/MicroPython-SSD1306, Pico-targeted).

from machine import I2C, Pin
from lib.utils import log

DISPLAY_SDA_PIN = 14
DISPLAY_SCL_PIN = 15
DISPLAY_WIDTH = 128
DISPLAY_HEIGHT = 64  # 64 = 8-row (1.3") module; change to 32 for a 0.96" 4-row module
DISPLAY_ADDRS = (0x3C, 0x3D)  # the two standard SSD1306 I2C addresses


class Display:
    """
    Thin wrapper: text(title, detail) updates the two main lines. ok is False
    (and every method a no-op) when no display is present or one failed.
    """

    def __init__(self):
        self.buf = None
        self.ok = False
        self.last = None  # last (title, detail) drawn - skips identical redraws
        try:
            from lib.ssd1306 import SSD1306_I2C
            i2c = None
            for constructor in (
                lambda: I2C(1, sda=Pin(DISPLAY_SDA_PIN), scl=Pin(DISPLAY_SCL_PIN), baudrate=400000),
                lambda: I2C(1, 400000, sda=Pin(DISPLAY_SDA_PIN), scl=Pin(DISPLAY_SCL_PIN)),  # this build's signature
            ):
                try:
                    i2c = constructor()
                    break
                except (TypeError, ValueError):
                    continue
            if i2c is None:
                raise RuntimeError("I2C constructor not supported")
            found = i2c.scan()
            addr = None
            for candidate in DISPLAY_ADDRS:
                if candidate in found:
                    addr = candidate
                    break
            if addr is None:
                log("Display: no SSD1306 found on I2C - continuing without one.")
                return
            self.buf = SSD1306_I2C(DISPLAY_WIDTH, DISPLAY_HEIGHT, i2c, addr)
            self.height = DISPLAY_HEIGHT
            self.ok = True
            log("Display: SSD1306 found at " + hex(addr))
        except Exception as e:
            self.buf = None
            self.ok = False
            log("Display: init failed (" + str(e) + ") - continuing without one.")

    def text(self, title, detail=None):
        """
        Redraw the display: a title line and an optional detail line.
        Never raises - a display fault must not touch the button loop.
        """
        if not self.ok or self.buf is None:
            return
        try:
            # This build's framebuf font is 8 px wide at scale 1, so a 128 px
            # line holds exactly 16 characters. Cap every line to the width so
            # a long string can never run off the panel.
            cap = DISPLAY_WIDTH // 8
            t = (title or "")[:cap]
            d = (detail or "")[:cap]
            if (t, d) == self.last:
                # Nothing changed: skip the ~1 KB I2C transfer (the encoder
                # path redraws on every poll, so this matters).
                return
            self.buf.fill(0)
            if self.height >= 64:
                # 8-row panel (128x64): scale 1 (16 chars/line), centred.
                # (Scale 2 would only fit 8 chars per line.)
                self.buf.text(t, 0, 20, 1)
                if d:
                    self.buf.text(d, 0, 36, 1)
            else:
                self.buf.text(t, 0, 0, 1)
                if d:
                    self.buf.text(d, 0, 8, 1)
            self.buf.show()
            self.last = (t, d)
        except Exception:
            # Display stopped answering (I2C timeout, loose wire, ...): stop
            # trying so the app keeps running, same as if none was fitted.
            self.ok = False
            self.buf = None
            self.last = None


display = Display()