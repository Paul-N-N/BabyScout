# Which running timer the display should follow. No hardware or network
# imports, so it can be unit-tested on a PC.

from lib.utils import iso_to_epoch

# "feedings" covers ALL feedings: BabyBuddy cannot say which method a running
# one uses, so a feeding started on a phone is shown as just "Feeding". One
# started on this device keeps its button's label.
TIMER_NAMES = {
    "sleep": "Sleep",
    "tummy-times": "Tummy Time",
    "pumping": "Breast Pump",
    "feedings": "Feeding",
}


def still_running(active, timers):
    """The BabyBuddy timer the display already follows, or None if it ended."""
    for timer in timers:
        if timer.get("id") == active.get("id"):
            return timer
    return None


def newest(timers):
    """The most recently started timer."""
    return max(timers, key=lambda timer: iso_to_epoch(timer.get("start")) or 0)


def follow(timer, started_here=None):
    """
    What the display tracks for a BabyBuddy timer.

    started_here: Scout.started_here(id) - its label and start tick when it was
        started on this device, else None.
    """
    name = timer.get("name")
    # NOTE: no str.title() here - this MicroPython build lacks it.
    label = TIMER_NAMES.get(name) if isinstance(name, str) else None
    if not label:
        label = name if (isinstance(name, str) and name) else "Timer"
    return {
        "id": timer.get("id"),
        "label": started_here["label"] if started_here else label,
        # Start tick: exact even with no clock, but only known here.
        "start_ms": started_here["ticks"] if started_here else None,
        # Start time, for "since HH:MM" and phone-started timers.
        "since": iso_to_epoch(timer.get("start")),
    }
