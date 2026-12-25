"""Whole-app tests: main.py on a simulated Pico (see tests/sim.py)."""


def test_boots_and_shows_ready(sim):
    assert sim.run(30) == "stopped"
    assert "BabyScout ready" in sim.lines
    assert sim.led == 1


def test_diaper_press_is_recorded(sim):
    sim.press("Wet Diaper", 20)
    sim.run(30)
    assert sim.server.entries == [("changes", {"wet": True, "solid": False, "child": 1})]
    assert "Recorded Wet Dia" in sim.lines


def test_sleep_starts_and_stops(sim):
    sim.press("Sleep", 20)
    sim.press("Sleep", 60)
    sim.run(63)
    assert [name for name, _ in sim.server.entries] == ["sleep"]
    assert sim.server.timers == []
    assert sim.lines[1:3] == ["Sleep", "ended 40s"]
