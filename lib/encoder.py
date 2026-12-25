# Quadrature decode for an EC11 rotary encoder. Kept in its own module (no
# hardware imports) so main.py and the bench test exercise the SAME code, and
# the logic can be unit-tested on a PC with fake pins.
#
# Channel state is (A << 1) | B. A and B are 90 deg apart, so a valid
# electrical step changes one bit, and WHICH bit tells the direction. The table
# is indexed by (previous << 2) | current; 0 = no change or a missed step.
_STEP = (0, -1, 1, 0,
         1, 0, 0, -1,
         -1, 0, 0, 1,
         0, 1, -1, 0)

# Transitions per click. 4 = the knob rests with both contacts open at every
# click (one full A/B cycle). Some EC11s click twice per cycle: use 2 if two
# clicks are always needed for one step.
TRANSITIONS_PER_DETENT = 4


class Encoder:
    """
    Interrupt-driven quadrature decoder for an EC11 (channels a, b).

    attach() runs _edge() on every pin change, so clicks are counted even while
    the main loop sleeps, redraws the OLED or waits on the network. poll()
    returns the signed number of clicks since the previous poll (0 if none).

    Contact bounce flips one channel back and forth, which adds and subtracts
    the same step and so cancels out. The count is settled each time the knob
    reaches a rest position, so one missed transition cannot lose a click or
    throw off the following ones.

    a, b: anything with .value() -> 0/1 (machine.Pin on the Pico, or a fake
        object in tests).
    """

    def __init__(self, a, b, per_detent=TRANSITIONS_PER_DETENT):
        self.a = a
        self.b = b
        self.half = per_detent // 2
        # Rest states: both open (3), plus both closed (0) for 2-per-click knobs.
        self.rest2 = 0 if per_detent == 2 else 3
        self.state = (a.value() << 1) | b.value()
        self.acc = 0
        self.count = 0  # written only by _edge()
        self.taken = 0  # written only by poll(), so no locking is needed

    def attach(self, trigger):
        """Count from pin interrupts (trigger: Pin.IRQ_RISING | IRQ_FALLING)."""
        handler = self._edge
        self.a.irq(handler=handler, trigger=trigger, hard=True)
        self.b.irq(handler=handler, trigger=trigger, hard=True)

    def _edge(self, _pin=None):
        # Hard interrupt handler: must not allocate memory (no tuples, floats,
        # strings or prints).
        state = (self.a.value() << 1) | self.b.value()
        if state == self.state:
            return
        self.acc += _STEP[(self.state << 2) | state]
        self.state = state
        if state == 3 or state == self.rest2:
            if self.acc >= self.half:
                self.count += 1
            elif self.acc <= -self.half:
                self.count -= 1
            self.acc = 0

    def poll(self):
        count = self.count
        steps = count - self.taken
        self.taken = count
        return steps
