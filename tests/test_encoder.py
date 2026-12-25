import pytest

from lib.encoder import Encoder


class FakePin:
    """A pin that fires its interrupt handler on every change, like the Pico."""

    def __init__(self, value=1):
        self._value = value
        self.handler = None

    def value(self):
        return self._value

    def irq(self, handler, trigger, hard):
        self.handler = handler

    def set(self, value):
        changed = value != self._value
        self._value = value
        if changed and self.handler:
            self.handler(self)


# One click, starting and ending at rest (both contacts open = 1, 1).
FORWARD = [(0, 1), (0, 0), (1, 0), (1, 1)]
REVERSE = [(1, 0), (0, 0), (0, 1), (1, 1)]


def make(**kwargs):
    a, b = FakePin(), FakePin()
    enc = Encoder(a, b, **kwargs)
    enc.attach(trigger=None)
    return a, b, enc


def turn(a, b, states):
    for state in states:
        a.set(state[0])
        b.set(state[1])


def test_one_detent_forward():
    a, b, enc = make()
    turn(a, b, FORWARD)
    assert enc.poll() == 1
    assert enc.poll() == 0


def test_one_detent_reverse():
    a, b, enc = make()
    turn(a, b, REVERSE)
    assert enc.poll() == -1


def test_clicks_between_polls_are_all_counted():
    a, b, enc = make()
    turn(a, b, FORWARD * 7)
    assert enc.poll() == 7
    turn(a, b, REVERSE * 2)
    assert enc.poll() == -2


def test_bounce_on_every_contact_change_counts_once():
    a, b, enc = make()
    for state in FORWARD:
        before = (a.value(), b.value())
        turn(a, b, [state, before, state, before, state])
    assert enc.poll() == 1


def test_turning_back_mid_click_cancels():
    a, b, enc = make()
    turn(a, b, [(0, 1), (0, 0), (0, 1), (1, 1)])
    assert enc.poll() == 0


@pytest.mark.parametrize("missed", [0, 1, 2])
def test_a_missed_transition_does_not_lose_the_click(missed):
    # The handler only sees the pins after both changed (a 2-bit jump).
    a, b = FakePin(), FakePin()
    enc = Encoder(a, b)
    for index, (a_value, b_value) in enumerate(FORWARD):
        a.set(a_value)
        b.set(b_value)
        if index != missed:
            enc._edge()
    assert enc.poll() == 1
    # ... and the next click is unaffected.
    for a_value, b_value in FORWARD:
        a.set(a_value)
        b.set(b_value)
        enc._edge()
    assert enc.poll() == 1


def test_two_clicks_per_cycle_knob():
    a, b, enc = make(per_detent=2)
    turn(a, b, FORWARD)
    assert enc.poll() == 2
    turn(a, b, REVERSE)
    assert enc.poll() == -2
