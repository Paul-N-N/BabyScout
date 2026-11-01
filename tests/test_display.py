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


def make_display():
    # Bypass __init__ (which would need real I2C hardware).
    display = Display.__new__(Display)
    display.buf = FakeBuffer()
    display.ok = True
    display.height = 64
    display.last = None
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


def test_missing_display_is_a_noop():
    display = Display.__new__(Display)
    display.buf = None
    display.ok = False
    display.height = 64
    display.last = None
    display.text("Sleep", "45s")  # must not raise
