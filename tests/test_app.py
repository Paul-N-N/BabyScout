"""Whole-app tests: main.py on a simulated Pico (see tests/sim.py)."""


def test_boots_and_shows_ready(sim):
    assert sim.run(30) == "stopped"
    assert "BabyScout ready" in sim.lines
    assert sim.led == 1


def test_diaper_press_is_recorded(sim):
    sim.press("Wet Diaper", 20)
    sim.run(30)
    assert sim.server.entries == [("changes", {"wet": True, "solid": False, "child": 1})]
    assert sim.lines[1:] == ["Wet Diaper", "recorded 9:00A", "Pump 100 ml"]


def test_home_screen_shows_what_when_then_pump(sim):
    sim.press("Sleep", 20)
    sim.press("Sleep", 11110)  # wakes the screen
    sim.press("Sleep", 11130)
    sim.run(11145)
    assert sim.lines[1:] == ["Sleep 3h 05m", "ended 12:05P", "Pump 100 ml"]


def test_home_screen_fits_a_long_name_and_duration(sim):
    sim.press("Right Breast", 20)
    sim.press("Right Breast", 3910)  # wakes the screen
    sim.press("Right Breast", 3930)
    sim.run(3945)
    assert sim.lines[1:] == ["Right Breast", "1h 05m, 10:05A", "Pump 100 ml"]


def test_home_screen_without_a_clock_leaves_the_time_out(sim):
    sim.ntp = False
    sim.press("Sleep", 20)
    sim.press("Sleep", 80)
    sim.run(95)
    assert [line for line in sim.lines if line] == ["Sleep 1m", "ended", "Pump 100 ml"]


def test_sleep_starts_and_stops(sim):
    sim.press("Sleep", 20)
    sim.press("Sleep", 60)
    sim.run(63)
    assert [name for name, _ in sim.server.entries] == ["sleep"]
    assert sim.server.timers == []
    assert sim.lines[1:3] == ["Sleep", "ended 40s"]


# --- entries must never be lost, duplicated or mislabelled --------------------

OVERLAP = (400, b'{"non_field_errors":["Another entry intersects the specified time period."]}')
TOO_LONG = (400, b'{"non_field_errors":["Duration too long."]}')


def fail_first(sim, method, path, outcome, times=1):
    """Make the first matching request(s) fail in the given way."""
    left = [times]

    def fault(m, p):
        if m == method and p.startswith(path) and left[0]:
            left[0] -= 1
            return outcome
    sim.server.fault = fault


def test_overlap_keeps_the_running_timer(sim):
    timer = sim.server.add_timer("sleep", age=3600)
    fail_first(sim, "post", "sleep", OVERLAP)
    sim.press("Sleep", 20)
    sim.run(24)
    assert sim.server.timers == [timer]
    assert sim.shown("Overlaps entry", after=20)


def test_too_long_clears_the_stale_timer(sim):
    sim.server.add_timer("sleep", age=90000)
    fail_first(sim, "post", "sleep", TOO_LONG)
    sim.press("Sleep", 20)
    sim.run(24)
    assert sim.server.timers == []
    assert sim.shown("Timer too long", after=20)


def test_lost_reply_does_not_log_a_diaper_twice(sim):
    fail_first(sim, "post", "changes", "lost")
    sim.press("Wet Diaper", 20)
    sim.run(60)
    assert len(sim.server.changes) == 1
    assert sim.shown("Recorded", after=20)


def test_diaper_is_retried_when_it_did_not_arrive(sim):
    fail_first(sim, "post", "changes", OSError(110))
    sim.press("Wet Diaper", 20)
    sim.run(60)
    assert len(sim.server.changes) == 1
    assert sim.shown("Recorded", after=20)


def test_same_diaper_logged_earlier_is_not_mistaken_for_this_one(sim):
    sim.press("Wet Diaper", 20)
    sim.at(100, lambda: fail_first(sim, "post", "changes", OSError(110)))
    sim.press("Wet Diaper", 110)
    sim.run(150)
    assert len(sim.server.changes) == 2


def test_lost_diaper_reply_without_a_clock_is_not_resent(sim):
    sim.ntp = False
    fail_first(sim, "post", "changes", "lost")
    sim.press("Wet Diaper", 20)
    sim.run(60)
    assert len(sim.server.changes) == 1
    assert sim.shown("Check BabyBuddy", after=20)


def test_lost_stop_reply_does_not_start_a_new_timer(sim):
    # The stop arrives, but both its reply and the follow-up check are lost.
    sim.server.add_timer("sleep", age=600)
    outcomes = ["lost", OSError(110)]

    def fault(method, path):
        if sim.server.requests.count(("post", "sleep/")) and outcomes:
            return outcomes.pop(0)
    sim.server.fault = fault
    sim.press("Sleep", 20)
    sim.run(60)
    assert [name for name, _ in sim.server.entries] == ["sleep"]
    assert sim.server.timers == []
    assert ("post", "timers/") not in sim.server.requests


def test_feed_is_saved_with_the_button_that_started_it(sim):
    sim.press("Bottle Feed", 20)
    sim.press("Left Breast", 80)
    sim.run(83)
    assert [data["method"] for _, data in sim.server.entries] == ["bottle"]
    assert sim.lines[1:3] == ["Bottle Feed", "ended 1m 00s"]


def test_phone_started_feed_uses_the_button_that_stops_it(sim):
    sim.server.add_timer("feedings", age=600)
    sim.press("Left Breast", 20)
    sim.run(30)
    assert [data["method"] for _, data in sim.server.entries] == ["left breast"]


def test_duplicate_timers_record_the_longest_once(sim):
    short, long = sim.server.add_timer("sleep", age=60), sim.server.add_timer("sleep", age=600)

    def fault(method, path):
        if (method, path) == ("post", "sleep/") and sim.server.entries:
            return OVERLAP
    sim.server.fault = fault
    sim.press("Sleep", 20)
    sim.run(30)
    assert [data["timer"] for _, data in sim.server.entries] == [long["id"]]
    assert sim.server.timers == []
    assert not sim.shown("FAILED")


# --- what the screen says about running timers --------------------------------

def test_phone_timer_shows_the_real_elapsed_time(sim):
    sim.at(20, lambda: sim.server.add_timer("sleep", age=600))
    sim.run(100)
    assert sim.lines[1] == "Sleep"
    assert sim.lines[2].startswith("11m")


def test_second_timer_does_not_replace_the_one_shown(sim):
    sim.press("Sleep", 20)
    sim.at(40, lambda: sim.server.add_timer("pumping"))
    sim.run(100)
    assert sim.lines[1:3] == ["Sleep", "1m 19s"]


def test_remaining_timer_is_shown_after_the_other_ends(sim):
    sim.press("Sleep", 20)
    sim.press("Breast Pump", 60)
    sim.press("Breast Pump", 100)
    sim.run(125)
    assert sim.lines[1] == "Sleep"
    assert sim.lines[2].startswith("1m 4")
    assert not sim.shown("from the app")


# --- staying alive ------------------------------------------------------------

HALF_WRAP = (1 << 29) + 1000  # ticks after about 6.2 days of uptime


def test_undecodable_neighbour_ssid_is_ignored(sim):
    sim.scan = [(b"caf\xe9",), (b"home",)]
    assert sim.run(30) == "stopped"
    assert "BabyScout ready" in sim.lines


def test_failed_wifi_scan_is_retried(sim):
    sim.scan_error = OSError(5)
    sim.at(20, lambda: setattr(sim, "scan_error", None))
    assert sim.run(60) == "stopped"
    assert "BabyScout ready" in sim.lines


def test_unexpected_crash_restarts_the_device(sim):
    def crash():
        raise RuntimeError("bug")
    sim.at(30, crash)
    assert sim.run(60) == "reset"
    assert any("bug" in line for line in sim.log)
    assert sim.shown("restarting", after=30)


def test_display_still_sleeps_after_a_week(sim):
    sim.start_ticks = HALF_WRAP
    sim.run(400)
    assert sim.display_on is False


def test_wifi_recovery_still_works_after_a_week(sim):
    sim.start_ticks = HALF_WRAP
    sim.at(30, lambda: setattr(sim, "wifi", False))
    sim.at(40, lambda: setattr(sim, "wifi", True))
    sim.run(150)
    assert ("get", "timers/") in sim.server.requests


# --- never say "ready" when it is not -----------------------------------------

def outage(sim, start, end, outcome):
    def fault(method, path):
        if start * 1000 <= sim.ms < end * 1000:
            return outcome
    sim.server.fault = fault


def test_outage_after_boot_is_shown_and_clears(sim):
    outage(sim, 30, 240, (502, b"bad gateway"))
    sim.run(200)
    assert "BabyBuddy down" in sim.lines
    assert "BabyScout ready" not in sim.lines
    assert sim.led == 0


def test_status_recovers_after_an_outage(sim):
    outage(sim, 30, 200, (502, b"bad gateway"))
    sim.run(280)
    assert sim.shown("BabyBuddy down")
    assert "BabyScout ready" in sim.lines
    assert sim.led == 1


def test_one_failed_check_is_not_an_outage(sim):
    outage(sim, 60, 80, (502, b"bad gateway"))
    sim.run(200)
    assert not sim.shown("BabyBuddy down")


def test_outage_keeps_the_running_timer_on_screen(sim):
    sim.press("Sleep", 20)
    outage(sim, 30, 999, (502, b"bad gateway"))
    sim.run(200)
    assert sim.lines[1] == "Sleep"
    assert sim.lines[2].startswith("2m 59")
    assert sim.lines[3] == "BabyBuddy down"


def test_home_screen_returns_after_wifi_reconnects(sim):
    sim.at(30, lambda: setattr(sim, "wifi", False))
    sim.at(100, lambda: setattr(sim, "wifi", True))
    sim.run(200)
    assert sim.shown("reconnecting", after=30)
    assert "BabyScout ready" in sim.lines
    assert sim.led == 1


def test_wifi_outage_is_shown(sim):
    sim.at(30, lambda: setattr(sim, "wifi", False))
    sim.run(130)
    assert "No WiFi" in sim.lines
    assert sim.led == 0


def test_display_comes_back_after_a_glitch(sim):
    sim.press("Sleep", 20)
    sim.at(40, lambda: setattr(sim, "display_broken", True))
    sim.at(50, lambda: setattr(sim, "display_broken", False))
    sim.run(150)
    assert sim.screens[-1][0] > 140000
    assert sim.lines[1] == "Sleep"


def test_buttons_still_respond_while_wifi_cannot_be_joined(sim):
    sim.at(30, lambda: setattr(sim, "join_fails", True))
    sim.run(400)
    # Each retry blocks the loop for up to ~30 s; there must be gaps between.
    tries = [i for i, line in enumerate(sim.log) if "WiFi dropped" in line]
    seconds = [float(sim.log[i][1:].split("s]")[0]) for i in tries]
    ends = [float(sim.log[i][1:].split("s]")[0]) for i, line in enumerate(sim.log)
            if "Not connected" in line]
    assert len(seconds) >= 3
    assert min(b - a for a, b in zip(seconds, seconds[1:])) >= 40
    assert ends
