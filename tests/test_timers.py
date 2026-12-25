from lib import timers

SLEEP = {"id": 1, "name": "sleep", "start": "2026-12-25T09:00:00-08:00"}
PUMP = {"id": 2, "name": "pumping", "start": "2026-12-25T18:00:00Z"}


def test_still_running_matches_the_same_timer_only():
    active = timers.follow(SLEEP)
    assert timers.still_running(active, [PUMP, SLEEP]) is SLEEP
    # A later sleep is a different session, even with the same name.
    assert timers.still_running(active, [dict(SLEEP, id=3)]) is None


def test_newest_compares_real_times_across_offsets():
    assert timers.newest([SLEEP, PUMP]) is PUMP


def test_follow_prefers_the_button_label_and_tick():
    feed = {"id": 4, "name": "feedings", "start": None}
    assert timers.follow(feed)["label"] == "Feeding"
    here = timers.follow(feed, {"label": "Bottle Feed", "ticks": 123})
    assert (here["label"], here["start_ms"]) == ("Bottle Feed", 123)
    assert timers.follow({"id": 5, "name": None})["label"] == "Timer"
