import lib.pin as pin_module
from lib.pin import Debounced, set_keepalive_load


def test_debounce_requires_three_stable_samples():
    level = {"value": 0}
    debounced = Debounced(lambda: level["value"])

    level["value"] = 1
    assert debounced.update() == 0
    assert debounced.update() == 0
    assert debounced.update() == 1

    level["value"] = 0
    assert debounced.update() == 1
    assert debounced.update() == 1
    assert debounced.update() == 0


def test_debounce_ignores_a_single_sample_glitch():
    level = {"value": 0}
    debounced = Debounced(lambda: level["value"])

    level["value"] = 1
    debounced.update()
    level["value"] = 0
    assert debounced.update() == 0
    assert debounced.update() == 0
    assert debounced.update() == 0


def test_keepalive_load_starts_off_and_toggles():
    # Off at import: the load must never be energized before the main loop
    # explicitly pulses it (the hardware pulldown covers pre-firmware too).
    assert pin_module._keepalive.value() == 0
    set_keepalive_load(True)
    assert pin_module._keepalive.value() == 1
    set_keepalive_load(False)
    assert pin_module._keepalive.value() == 0
