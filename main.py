# Entry point: MicroPython runs this file at power-on. The app itself is app.py.
#
# If the app ever crashes, say so and restart. Without this the device drops to
# the serial prompt and stays dead until it is unplugged. Ctrl+C still stops it
# (KeyboardInterrupt is not an Exception).
import sys
import time

RESTART_DELAY_S = 10  # long enough to read the screen or interrupt a crash loop

try:
    import app  # noqa: F401 - runs until it fails
except Exception as e:
    sys.print_exception(e)
    try:
        from lib.display import display
        display.wake()
        display.text("Crashed", type(e).__name__, "restarting...")
    except Exception:
        pass
    time.sleep(RESTART_DELAY_S)
    import machine
    machine.reset()
