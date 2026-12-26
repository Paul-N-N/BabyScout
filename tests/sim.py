"""Run the whole app on a PC: fake Pico, OLED and BabyBuddy on a virtual clock.

The app is started exactly as on the device (main.py, top to bottom). Time only
passes in sleep() and in requests, so minutes of device time take well under a
second. ticks_ms() wraps like MicroPython's (2**30), which start_ticks can use
to put the device days into its uptime.
"""

import calendar
import json
import re
import runpy
import sys
import time
import types

import conftest

TICKS = 1 << 30
EPOCH = calendar.timegm((2026, 12, 25, 17, 0, 0))  # when the simulation starts
TIMEDOUT = 110
APP_MODULES = ("app", "lib", "picoconnection")


class Stop(BaseException):
    """End of the simulated run (not an Exception: the app must not catch it)."""


class Reset(BaseException):
    """machine.reset() was called."""


class BabyBuddy:
    """The parts of BabyBuddy's API the app uses, with its -08:00 timestamps."""

    def __init__(self, sim):
        self.sim = sim
        self.timers = []
        self.entries = []  # (activity, payload) in the order recorded
        self.changes = []
        self.requests = []  # (method, path)
        self.next_id = 100
        # fault(method, path) -> None | "lost" (applied, reply lost)
        #   | OSError (raised, not applied) | (status, body)
        self.fault = lambda method, path: None

    def stamp(self, epoch):
        t = time.gmtime(epoch - 8 * 3600)
        return "%04d-%02d-%02dT%02d:%02d:%02d.123456-08:00" % tuple(t[:6])

    def add_timer(self, name, age=0):
        self.next_id += 1
        timer = {"id": self.next_id, "name": name, "child": 1,
                 "start": self.stamp(self.sim.epoch() - age)}
        self.timers.insert(0, timer)  # newest first, like the API
        return timer

    def request(self, method, url, headers=None, data=None, timeout=None):
        path = url.split("/api/", 1)[1]
        self.requests.append((method, path))
        self.sim.advance(200)
        if not self.sim.wifi:
            raise OSError(113)
        fault = self.fault(method, path)
        if isinstance(fault, OSError):
            raise fault
        if isinstance(fault, tuple):
            return Response(*fault)
        result = self.apply(method, path.split("?")[0].strip("/"),
                            json.loads(data) if data else None)
        if fault == "lost":
            self.sim.advance(5000)
            raise OSError(TIMEDOUT)
        return result

    def apply(self, method, path, data):
        if method == "delete":
            self.timers = [t for t in self.timers if path != "timers/%d" % t["id"]]
            return Response(204, b"")
        if method == "get":
            results = {"children": [{"id": 1}], "timers": self.timers,
                       "changes": self.changes[::-1]}[path]
            return Response(200, json.dumps({"results": results}).encode())
        if path == "timers":
            return Response(201, json.dumps(self.add_timer(data["name"])).encode())
        self.next_id += 1
        entry = dict(data, id=self.next_id, time=self.stamp(self.sim.epoch()))
        if "timer" in data:
            if data["timer"] not in [t["id"] for t in self.timers]:
                return Response(400, b'{"timer":["Invalid pk"]}')
            self.timers = [t for t in self.timers if t["id"] != data["timer"]]
        if path == "changes":
            self.changes.append(entry)
        self.entries.append((path, data))
        return Response(201, json.dumps(entry).encode())


class Response:
    def __init__(self, status_code, content):
        self.status_code = status_code
        self.content = content

    def close(self):
        pass


class Sim:
    BUTTONS = {"Sleep": 2, "Solid Diaper": 3, "Wet + Solid": 4, "Wet Diaper": 5,
               "Bottle Feed": 6, "Left Breast": 7, "Breast Feed": 8,
               "Right Breast": 9, "Tummy Time": 10, "Breast Pump": 19}

    def __init__(self, monkeypatch, tmp_path, start_ticks=0):
        self.monkeypatch = monkeypatch
        self.tmp_path = tmp_path
        self.ms = 0
        self.start_ticks = start_ticks
        self.end_ms = None
        self.events = []
        self.wifi = True
        self.join_fails = False  # the network is visible but cannot be joined
        self.ntp = True
        self.synced = False
        self.ntp_hosts = []  # every server asked for the time
        self.scan = [(b"home",)]
        self.scan_error = None
        self.levels = {}
        self.display_broken = False
        self.display_on = True
        self.lines = []
        self.screens = []  # (ms, lines) every time the panel is updated
        self.log = []
        self.led = None
        self.server = BabyBuddy(self)

    # --- script -----------------------------------------------------------
    def at(self, seconds, action):
        self.events.append((int(seconds * 1000), action))
        self.events.sort(key=lambda event: event[0])

    def press(self, label, seconds, hold=0.3):
        pin = self.BUTTONS[label]
        self.at(seconds, lambda: self.levels.__setitem__(pin, 0))
        self.at(seconds + hold, lambda: self.levels.__setitem__(pin, 1))

    def shown(self, text, after=0, before=1e9):
        """Was a line containing text on the panel in this period (seconds)?"""
        return any(text in line for ms, lines in self.screens for line in lines
                   if after * 1000 <= ms <= before * 1000)

    # --- clock ------------------------------------------------------------
    def epoch(self):
        return EPOCH + self.ms // 1000

    def ticks(self):
        return (self.start_ticks + self.ms) % TICKS

    def advance(self, ms):
        target = self.ms + max(1, int(ms))
        while self.events and self.events[0][0] <= target:
            at, action = self.events.pop(0)
            self.ms = max(self.ms, at)
            action()
        self.ms = target
        if self.ms >= self.end_ms:
            raise Stop()

    # --- run --------------------------------------------------------------
    def run(self, seconds):
        """Run main.py for this long. Returns "stopped" or "reset"."""
        self.end_ms = int(seconds * 1000)
        patch = self.monkeypatch
        with patch.context() as context:
            self._install(context)
            try:
                runpy.run_path(conftest.ROOT + "/main.py", run_name="__main__")
            except Stop:
                return "stopped"
            except Reset:
                return "reset"
            finally:
                for name in self._app_modules():
                    del sys.modules[name]
                sys.modules.update(self._saved)
        raise AssertionError("main.py returned")

    @staticmethod
    def _app_modules():
        return [name for name in sys.modules if name.split(".")[0] in APP_MODULES]

    def _install(self, context):
        sim = self
        self._saved = {name: sys.modules.pop(name) for name in self._app_modules()}
        secrets = {"SSIDS_PASSWORD": {"home": "pw"},
                   "BASE_URL": "https://babybuddy.test/api/",
                   "AUTHORIZATION": {"Authorization": "abc"}}
        (self.tmp_path / "secrets.json").write_text(json.dumps(secrets))
        context.chdir(self.tmp_path)
        context.setattr("builtins.print",
                        lambda *args, **kw: sim.log.append(" ".join(map(str, args))))

        def diff(a, b):
            return ((a - b + TICKS // 2) % TICKS) - TICKS // 2

        for name, value in {
            "ticks_ms": sim.ticks,
            "ticks_diff": diff,
            "ticks_add": lambda a, b: (a + b) % TICKS,
            "time": lambda: sim.epoch() if sim.synced else 1609459200 + sim.ms // 1000,
            "sleep": lambda s: sim.advance(s * 1000),
            "sleep_ms": sim.advance,
        }.items():
            context.setattr(time, name, value, raising=False)

        def module(name, **members):
            fake = types.ModuleType(name)
            fake.__dict__.update(members)
            context.setitem(sys.modules, name, fake)

        class Pin:
            IN, OUT, PULL_UP, PULL_DOWN, IRQ_RISING, IRQ_FALLING = range(6)

            def __init__(self, pin, mode=None, pull=None):
                self.pin = pin

            def value(self):
                return sim.levels.get(self.pin, 1)

            def irq(self, handler=None, trigger=None, hard=False):
                pass

            def _set(self, level):
                if self.pin == "LED":
                    sim.led = level

            def on(self):
                self._set(1)

            def off(self):
                self._set(0)

        class I2C:
            def __init__(self, *args, **kwargs):
                pass

            def scan(self):
                return [] if sim.display_broken else [0x3C]

        def reset():
            raise Reset()

        class WLAN:
            def __init__(self, interface):
                self.joined = False

            def active(self, on):
                pass

            def config(self, **kwargs):
                pass

            def scan(self):
                sim.advance(1000)
                if sim.scan_error:
                    raise sim.scan_error
                return sim.scan if sim.wifi else []

            def connect(self, ssid, password):
                self.joined = True

            def disconnect(self):
                self.joined = False

            def isconnected(self):
                if not sim.wifi or sim.join_fails:
                    self.joined = False
                return self.joined

            def status(self):
                return 3 if self.isconnected() else -2

            def ifconfig(self):
                return ("10.0.0.2", "", "", "")

        def settime():
            sim.ntp_hosts.append(sys.modules["ntptime"].host)
            sim.advance(100)
            if not (sim.ntp and sim.wifi):
                raise OSError(TIMEDOUT)
            sim.synced = True

        class Panel:
            def __init__(self, width, height, i2c, addr):
                self.pending = []

            def _bus(self):
                if sim.display_broken:
                    raise OSError(5)

            def fill(self, value):
                self.pending = []

            def fill_rect(self, *args):
                pass

            def text(self, text, x, y, color):
                self.pending.append(text)

            def show(self):
                self._bus()
                sim.lines = list(self.pending)
                sim.screens.append((sim.ms, sim.lines))

            def contrast(self, value):
                self._bus()

            def poweron(self):
                self._bus()
                sim.display_on = True

            def poweroff(self):
                self._bus()
                sim.display_on = False

        def http(method):
            def call(url, headers=None, data=None, timeout=None):
                return sim.server.request(method, url, headers, data, timeout)
            return call

        # lib.https replaces tls: put the original back after the run.
        context.setitem(sys.modules, "tls", sys.modules["tls"])
        module("machine", Pin=Pin, I2C=I2C, reset=reset)
        module("network", WLAN=WLAN, STA_IF=0)
        module("ntptime", settime=settime, timeout=1, host="pool.ntp.org")
        module("urequests", get=http("get"), post=http("post"), delete=http("delete"))
        module("lib.ssd1306", SSD1306_I2C=Panel)
        context.setattr(sys, "print_exception",
                        lambda e: sim.log.append("CRASH " + repr(e)), raising=False)
