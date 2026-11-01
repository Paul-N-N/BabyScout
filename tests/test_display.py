from lib.display import Display


class FakeBuffer:
    def __init__(self):
        self.calls = []

    def fill(self, value):
        self.calls.append(("fill", value))

    def text(self, string, x, y, color):
        self.calls.append(("text", string, x, y, color))

    def show(self):
        self.calls.append(("show",))

    def poweroff(self):
        self.calls.append(("poweroff",))

    def poweron(self):
        self.calls.append(("poweron",))

    def contrast(self, value):
        self.calls.append(("contrast", value))


def make_display():
    # Bypass __init__ (which would need real I2C hardware).
    display = Display.__new__(Display)
    display.buf = FakeBuffer()
    display.ok = True
    display.height = 64
    display.ip = None
    display.last = None
    display.awake = True
    display.dirty = False
    return display


def test_text_is_capped_to_16_chars():
    display = make_display()
    display.text("x" * 20, "y" * 20)
    texts = [call for call in display.buf.calls if call[0] == "text"]
    assert texts[0][1] == "x" * 16
    assert texts[1][1] == "y" * 16


def test_identical_redraw_is_skipped():
    display = make_display()
    display.text("Sleep", "45s")
    drawn = len(display.buf.calls)
    display.text("Sleep", "45s")
    assert len(display.buf.calls) == drawn


def test_changed_text_redraws():
    display = make_display()
    display.text("Sleep", "45s")
    display.text("Sleep", "46s")
    texts = [call[1] for call in display.buf.calls if call[0] == "text"]
    assert texts == ["Sleep", "45s", "Sleep", "46s"]


def test_ip_header_is_drawn_at_the_top():
    display = make_display()
    display.ip = "192.168.1.175"
    display.text("Sleep", "45s")
    texts = [call for call in display.buf.calls if call[0] == "text"]
    assert texts[0] == ("text", "IP 192.168.1.175", 0, 0, 1)
    assert texts[1] == ("text", "Sleep", 0, 20, 1)


def test_long_ip_drops_the_label_instead_of_truncating():
    display = make_display()
    display.ip = "192.168.100.100"
    display.text("Sleep", "45s")
    texts = [call for call in display.buf.calls if call[0] == "text"]
    assert texts[0][1] == "192.168.100.100"


def test_ip_change_forces_a_redraw():
    display = make_display()
    display.ip = "192.168.1.175"
    display.text("Sleep", "45s")
    display.ip = "192.168.1.176"
    display.text("Sleep", "45s")
    headers = [call[1] for call in display.buf.calls
               if call[0] == "text" and call[3] == 0]
    assert headers == ["IP 192.168.1.175", "IP 192.168.1.176"]


def test_missing_display_is_a_noop():
    display = Display.__new__(Display)
    display.buf = None
    display.ok = False
    display.height = 64
    display.ip = None
    display.last = None
    display.awake = False
    display.dirty = False
    display.text("Sleep", "45s")  # must not raise
    assert display.sleep() is False
    assert display.wake() is False


def test_sleep_powers_off_and_wake_pushes_changes():
    display = make_display()
    display.text("Sleep", "45s")
    assert display.sleep() is True
    assert ("poweroff",) in display.buf.calls

    # While asleep, text updates the framebuffer but does not touch the panel.
    before = len(display.buf.calls)
    display.text("Sleep", "46s")
    new_calls = display.buf.calls[before:]
    assert ("show",) not in new_calls
    assert display.dirty is True

    assert display.wake() is True
    assert ("poweron",) in display.buf.calls
    assert ("show",) in display.buf.calls
    assert display.dirty is False


def test_sleep_is_a_noop_when_already_asleep():
    display = make_display()
    assert display.sleep() is True
    assert display.sleep() is False
    assert display.wake() is True
    assert display.wake() is False
