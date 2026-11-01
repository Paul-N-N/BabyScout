# BabyScout Pico — AI Handover Document

> Written for the next AI agent taking over. Everything below was verified
> against the actual code and the live device/API in the session noted unless
> marked otherwise. Read sections 2, 3 and 6 first.
>
> **Historical note:** sections 4.1–4.10 describe the 2026-10-31 hardening
> sessions and are kept as an engineering log. The current source of truth is
> the repo root (`main.py`, `lib/`, `picoconnection/`); the old `release/`
> directory no longer exists. Section 4.11 lists the code-review pass that
> followed, and sections 5–10 have been refreshed for it.

## 1. What this device is

- **BabyScout**: a Raspberry Pi Pico W + 9 baby-action buttons (GP2–GP10, wired
  to GND) + an EC11 rotary encoder (GP17–19; center push = Breast Pump) that
  records actions to a **BabyBuddy** instance.
- Status OLED: **SSD1306, 128×64** (confirmed this session; see §4.1), I2C.
- LED status signals (acknowledge / success / failure).
- `log()` prints to serial (COM6 @115200) with elapsed-since-boot
  timestamps — the diagnostic channel (the old UDP syslog REMOTE_LOG was
  removed, §4.7).
- App entry: `main.py` (MicroPython, no OS, flash FS). MicroPython build is
  feature-limited — see §6.
- BabyBuddy API: `https://babybuddy.pythonpaul.net/api/` (Cloudflare tunnel;
  public — the PC can reach it, not just the Pico). Credentials:
  `secrets.json` (`BASE_URL`, `AUTHORIZATION` — note `AUTHORIZATION` is a
  **dict**, not a plain string; inspect its shape before using as an HTTP
  header).

## 2. State at handover

| Item | State |
|---|---|
| Device | **Connected at COM6 @115200** (session 2026-10-31); mpremote installed on the PC (Python 3.12) and verified working. |
| Code on device | **Version 2.1 deployed + byte-verified** (see §4.11 and §9). Device root: `lib/ main.py picoconnection/ pump_volume.json secrets.json`. |
| BabyBuddy data | **No active timers** at the start of the review session. CHILD_ID 1. Pump volume is whatever the knob last saved (device-only `pump_volume.json`). |
| App | Runs the §4.11 review build. Boot log clean, display found at `0x3c`, WiFi joins first try, main loop reached. |
| User test §3.1 | **Done (2026-10-31, user-confirmed):** timer ticking works and button latency is "much better" — the §4.5 fixes are confirmed in the field. |
| User test knob direction | **Done (2026-10-31, user-confirmed):** clockwise increases / counter-clockwise decreases pump volume (§4.9). |
| User test §3.2 | **Basic live test passed** (all 9-button/encoder paths fired and logged). The exact release+re-press-during-API-call race was not reproduced; see §10. |

## 3. Open items (in priority order)

### 3.1 ✅ VERIFIED (2026-10-31): Sleep start→stop cycle + press latency
User-confirmed this session: **timer ticking works** and **button latency is
"much better now"** — the §4.5 fixes hold in the field. (What was checked,
for the record:)
1. Hold the **Sleep** button (GP2, button index 0) ≥150 ms — quick taps are
   deliberately rejected (`MIN_HOLD_MS = 150`, main.py:248).
2. Expected: **the screen changes within ~50 ms of the press** — `Sleep` /
   `recording...` (optimistic, shown before the API answers) → then
   `Sleep` / `started` → live ticking `Sleep` / `45 s`, `7 min 12 s`, ...
   → press again → `Sleep` / `ended 45 s` (or `ended 1h 02m 03s`) + success
   LED. The instant `recording...` is the visible proof the ~1 s latency is
   gone (before, the screen only changed after the full network round-trip
   plus the 0.8 s LED blink).
3. Also: **Bottle Feed** (timer) must keep its own label while ticking
   (`Bottle Feed` / `45 s`) and must NOT be overwritten by the 20 s poll's
   generic `Feeding` — stop it when done; one left-side button (immediate
   `Recorded`); center press (Breast Pump, volume 0); a volume turn; let it
   sit 30 s for the idle heartbeat.

### 3.2 MITIGATED (2026-10-31): one Sleep press did not stop a known-active timer
Facts (all verified this session):
- The user had **two** duplicate Sleep timers running (leftovers from phone
  testing). Press #1 worked: display flashed `Recorded`/`Sleep`, and one timer
  was stopped — but `Sleep` / `from the app` returned because timer id=58
  was still running (confirmed by probe: `BEFORE_COUNT 1, id=58`).
- Press #2 (user) produced no visible change and timer 58 was **still
  running** afterwards.
- But an on-device REPL script calling the *identical* code path —
  `BABY_SCOUT.resolve_timers(child, "sleep", label="Sleep")` — stopped id=58
  immediately: logged "Recorded Sleep.", `AFTER_COUNT 0`.
- Conclusion: the API stop path is fine. The failure was almost certainly
  **on the press-detection side** (the press never fired), not the action.
- Most likely mechanism: the press was released and re-pressed **while the
  first `_handle_action()` was blocking** on the network. The old loop only
  sampled edges between actions, so that release/re-press could be missed.
- Mitigations now deployed (§4.11): 3-sample debounce on every button and the
  encoder switch, an edge log (`btn <label> down` / `up`), and
  `resync_buttons()` immediately after every blocking action. This does not
  add `Pin.irq` edge capture (deliberately deferred as a fallback if the
  symptom recurs).
Leads for the next agent (updated session 2026-10-31 — diagnosis is now much
cheaper thanks to the §4.5 change):
- A fired press *always* changes the screen instantly: `Sleep` /
  `recording...` plus the `led_acknowledge()` blink. Ask the user "did the
  screen show recording...?" to split "never fired" from "fired but failed" —
  a screen change is far easier to see than a 150 ms LED blink.
- Press path: `button_pressed()` in `main.py` (debounced edge detect +
  150 ms min-hold + one-fire-per-press `acted[]` + startup baseline +
  post-action `resync_buttons()`); the fire branch logs the edge and the
  action outcome. Check the startup baseline if a button reads held at boot
  (log line "Button baseline (1=pressed): ...").
- Open COM6 @115200 in a serial terminal (or a short pyserial drain) and
  reproduce — every fired action logs (`_handle_action` logs success, 4xx
  rejection, retry and failure).

## 4. Changes made this session (all on the device, byte-verified)

### 4.1 `lib/display.py`
- `DISPLAY_HEIGHT`: 32 → **64**. The panel is 128×64 (per the user's listing
  + visible dead band); it had been rendering in the top half only. After the
  switch the user confirmed: "Text is centred on the full panel, no more
  dark band - looks great".
- `text(title, detail)`: **hard-caps every line to 16 characters**
  (`DISPLAY_WIDTH // 8`). This is the real root cause of the original
  truncation complaint: this MicroPython build's framebuf font is **8 px wide
  at scale 1** (128 px / 8 px = exactly 16 chars), not the 6 px previously
  assumed. No string can ever run off the panel now, regardless of future
  message lengths.
- Layout: 128×64 → lines at y=20 and y=36 (centred); 128×32 → y=0 and y=8
  (so a swap to a 0.96" 4-row module still works with `DISPLAY_HEIGHT=32`).
- `find_ssd1306()` scans **both 0x3C and 0x3D** (was 0x3C-only); this panel
  answers at 0x3C.

### 4.2 `lib/utils.py` — `fmt_duration()`
Compact formats that always fit 16 chars. **Superseded in §4.11**: the format
is now uniformly compact (`45s` · `7m 12s` · `1h 02m 03s`).
- Historical format: `<60 s` → `45 s` · `<1 h` → `7 min 12 s` · `≥1 h` →
  `1h 02m 03s` (max realistic: `23h 59m 59s` = 11 chars).
- The PC copy's docstring update (stale example + a note about the 16-char
  rule) was deployed + byte-verified in the 2026-10-31 session — the device
  is fully in sync with the repo root (see §2).

### 4.3 `main.py` — all OLED messages redesigned
Every display string is now ≤16 chars, in a two-line `Label / Status` layout
(full table in §5). Splash (main.py:50–63) is height-aware (centred box on
the 64 px panel).

### 4.4 Data cleanup
Stopped leftover BabyBuddy Sleep timer id=58 (duplicate from earlier phone
app testing). BabyBuddy had two concurrent Sleep timers at one point — this
is user data, not a device bug, but it explains §3.2's confusion.

### 4.5 Timer messaging + press latency — root causes found & fixed (session 2026-10-31)
Symptoms reported: (a) timers showed no elapsed time, and a START showed
`Recorded` / `Sleep` (misleading — nothing is recorded until the timer
stops); (b) ~1 s delay between a press and any screen change.

Root causes:
1. **All seven timed methods in `lib/scout.py`** (`sleep`, `tummy_time`,
   `breast_pump`, `breast_feed`, `left_breast`, `right_breast`,
   `bottle_feed`) called `resolve_timers(...)` **without `return`** →
   `_handle_action` received `None` → always showed `Recorded / <label>`,
   and `note_timer_result(None)` early-returned → `active_timer` was never
   set → the existing 1 Hz live-elapsed loop was dead code.
2. **`resolve_timers()`'s return value** lacked the API activity name, so
   the display layer couldn't tell *which* timer was running (feedings can't
   be distinguished while running — the API only stores `volume_ml` /
   `start_time`).
3. **Latency**: the screen only updated after the full network round-trip,
   then `led_signal_success()` blocked 0.8 s *before* the result was drawn.

Fixes (all deployed + byte-verified, app rebooted on new code):
- `lib/scout.py`: both return paths of `resolve_timers()` now include
  `"timer": activity` (the API name) alongside `"started"` / `"label"`;
  all seven timed methods now `return resolve_timers(...)`.
- `main.py` `note_timer_result()`: on start shows `<label>` / `started` and
  stores `{"label", "start_ms", "timer"}` (so the 1 Hz loop now ticks live
  elapsed); on stop shows `<label>` / `ended <duration>` if THIS Pico
  started it (else just `ended`), falling back to the bare duration for very
  long timers so it still fits 16 chars.
- `main.py` `_handle_action()`: screen updates **before** the LED sequence
  on every path; branches on the result — timed → `note_timer_result`,
  immediate → `Recorded / <label>`; failure paths show `FAILED` /
  `Retrying...` first, then the LED.
- `main.py` fire branches (baby buttons + EC11 center): instantly show
  `<label>` / `recording...` + `led_acknowledge()` the moment the press
  fires — the real result replaces it when the API answers.
- `main.py` `refresh_timer_state()`: matches on the API timer name instead of
  the display label — a feeding started on this Pico keeps its specific
  label (`Bottle Feed` etc.) and its own start tick instead of being
  overwritten by the 20 s poll's generic `Feeding`.
- Feeding labels now match the button names and fit 16 chars: `Bottle Feed`
  / `Left Breast` / `Breast Feed` / `Right Breast` (were `Bottle Feeding` /
  `Left Breast Feeding` / ...).
- `lib/display.py`: cosmetic — `found at 0x0x3c` → `found at 0x3c` (doubled
  `0x` in the detection log).

### 4.6 Cleanup: watchdog removed + dead files deleted (session 2026-10-31, part 2)
- **Watchdog removed from `main.py`** (`_setup_wdt()`, the `feed()` closure,
  all `feed()` calls, `WATCHDOG_MS`, `import machine`): this MicroPython
  build cannot configure a safe WDT (no `.timeout()` setter, and a bare
  `machine.WDT()` would have an unknown window that could reset the device
  mid-operation), so it had *never* been active on this firmware — every
  boot logged "Watchdog unavailable...". That dead code is gone; the boot
  line can no longer appear. Hang safety now rests on: `ACTION_TIMEOUT = 15`
  per API call (`lib/scout.py`), the one-retry + `FAILED` screen in
  `_handle_action`, and the kept 30 s heartbeat log line (the way a frozen
  loop shows up on serial). A stale comment in `lib/scout.py` referencing
  the watchdog was updated.
- **picowebrouter is dead code** — nothing imports it (main.py only uses
  `picoconnection` + `lib.scout`). Removed from PC **and** device:
  `picowebrouter/`, `webpages/`, `lib/webpage.py`, `lib/template.py` (the
  orphaned web-UI config page). **`lib/ssd1306.py` was KEPT** —
  `lib/display.py` imports it (it is the OLED driver). Device strays also
  removed: `test.py`, `log_receiver.py` (a PC-side tool that had been
  copied onto the device).
- **PC throwaway scripts moved to `cleanup_backup/`** (`bench_*.py`,
  `device_ssd1306_check.py`, `probe_i2c.py`, `boot_capture.py`,
  `uptime_check.py`, `compile_check.py`) plus copies of everything removed
  above (incl. the device's `test.py` as `device_test.py` and, later,
  `log_receiver.py` from §4.7). The release dir is now `HANDOVER.md
  babyscout.log cleanup_backup/ lib/ main.py picoconnection/ secrets.json
  wiring.md`. Nothing was destroyed — restore from `cleanup_backup/`
  (PC-local only, not in the git repo) if the web UI is ever wanted.

### 4.7 REMOTE_LOG removed (session 2026-10-31, part 3)
The optional UDP syslog remote logging never worked in practice (the PC
receiver was rarely running; the target IP in secrets.json had gone stale),
so it is gone:
- `lib/utils.py`: `configure_remote_log()`, `_remote_send()`, the `_REMOTE`
  state, `import socket`, and the send call inside `log()`. `log()` now just
  prints the timestamped line to serial.
- `main.py`: the `configure_remote_log(...)` startup block and its import.
- `secrets.json`: the `REMOTE_LOG` key (pointed at a stale LAN IP,
  `192.168.1.29:5514`, with `enabled: false`).
- PC: `log_receiver.py` (the receiving side) moved to `cleanup_backup/`.
Diagnostics are now purely serial: open COM6 @115200 (a serial terminal, or
a short pyserial drain) *before* the event you want to see — this session's
boot captures prove the channel works.

### 4.8 WiFi startup: warm-up, no `active(False)`, display progress (session 2026-10-31, part 4)
Symptom: on **cold** boots WiFi often failed to join; a power cycle fixed it.
Root cause (probable, evidence-based): both retry paths called
`wlan.active(False)` (`connect_to_access_point`'s retry and the zero-AP
branch in `ensure_wifi`). This codebase's own comment in
`scan_access_points` warns that deactivating the radio can leave the CYW43
in a bad state — and a wedged CYW43 is exactly what only a power cycle
recovers. So every failed cold boot made things *worse* with each retry.
Changes:
- `picoconnection/__init__.py`: `wireless_client_setup()` now waits **2 s**
  after `wlan.active(True)` before the first scan (cold-boot firmware
  settle); `connect_to_access_point(ssid, password, timeout, warmup)` takes a
  warm-up param and its retry now does `disconnect()` + reconnect only —
  **the `active(False)`/`active(True)` toggle is gone** (the radio is never
  de-activated at runtime anywhere).
- `main.py`: `ensure_wifi()` reports each stage on the OLED
  (`WiFi / scanning...` → `WiFi / no APs - waiting` → `WiFi / trying
  <SSID>` → `WiFi / <IP>`), and a failed round escalates the join warm-up
  (`_wifi_rounds_failed`: 1 s → 2 s → … → 6 s cap, reset on success); the
  zero-AP branch now waits + re-scans instead of toggling the radio.
  `wait_for_babybuddy()` distinguishes the two wait states on screen
  (`Waiting... / no WiFi yet` vs `Waiting... / BabyBuddy...`).
Verified: deployed + byte-verified, soft-reset boot captured — AP list after
the 2 s settle, `Attempting to connect to RileysBuddies` → `status: 1` →
`status: 2` → `WLAN Connected` **on the first try** (no re-init path),
`Connected to BabyBuddy - ready` @ 21.2 s. The true cold-boot (unplug) case
is for the user to confirm — the escalating warm-up is what should recover
radios that previously needed a power cycle.

### 4.9 Knob direction reversed (session 2026-10-31, part 5)
User report: turning the EC11 **clockwise lowered** the pump volume.
Most likely the encoder's A/B channels were wired swapped at build time
(the classic quadrature mirror) — but the fix is at the **app level**, so
no rewiring is needed and the raw decoder stays canonical:
- `main.py` (encoder block in the main loop): the sign is inverted when
  the step is applied — `pump_volume_step(-1 if enc_steps > 0 else 1)`.
  `lib/encoder.py` is deliberately untouched (it is shared with the bench
  test, and its "positive = A leads B" convention is now compensated for
  here, at the product level).
- `wiring.md`: the EC11 section now documents the behaviour —
  **clockwise = increase, counter-clockwise = decrease**.
Verified: `main.py` deployed + device reset (back in the main loop within
~8 s); **user-confirmed (2026-10-31): "works now as expected"** —
clockwise increases, counter-clockwise decreases.

### 4.10 Reliability: idle WiFi self-recovery, faster link polling, uptime-wrap fix (session 2026-10-31, part 6)
Three small targeted hardenings from a full codebase review:
- **Idle WiFi self-recovery (`main.py`)**: after boot, nothing else
  watched the radio — a router reboot would leave the "ready" LED + a
  stale screen, and the next button press would block ~15 s on the API
  timeout before failing. The 20 s housekeeping tick (previously just the
  GET /timers display poll) now first checks `wlan.isconnected()`: on a
  drop it shows `WiFi / reconnecting...` and calls `ensure_wifi()` (same
  per-stage display + escalating warm-up as at boot), keeping
  `_wifi_rounds_failed` escalating across rounds until the link is back.
  `ensure_wifi()` now resets that counter on success, so boot and idle
  share one escalation state. The timer poll runs only while the link is
  up.
- **Faster link polling (`picoconnection`)**: `_wait_connected` polls
  radio status every 0.5 s instead of 2 s — a join finishes sooner (the
  common first-try case) and a failed join is detected sooner.
- **Uptime wrap fix (`main.py`)**: the running-timer display gate
  compared raw `ticks_ms()` against `note_hold_until`; `ticks_ms()`
  wraps to negative every ~24.8 days, after which an expired status
  message could hold the screen forever. Now
  `time.ticks_diff(...) >= 0`, like every other time comparison in the
  codebase.
Verified: deployed + reset; device probe after boot: WiFi up
(192.168.1.175), main loop reached at ~22.7 s uptime. The WiFi-DROP
branch is for the user to confirm: reboot the router mid-session — the
screen should show `WiFi / reconnecting...` and recover within a 20 s
housekeeping tick (no Pico power cycle).

### 4.11 Full code-review pass: reliability, performance, tests, tooling (session 2026-10-31, part 7)

A complete review of the codebase produced this batch. Everything below is
in the working tree, covered by `make check`, and was deployed + byte-verified
(§9).

**Reliability / correctness**

- **HTTP responses are always closed** (`lib/scout.py`,
  `send_api_request`): the request/parse/`response.close()` is wrapped in
  `try/finally`. The 20 s timer poll used to leak one socket per request.
  `headers=None` and `body` are only built for POST/DELETE.
- **Timer auto-clear is 4xx-only** (`resolve_timers`): a transient network /
  5xx error must not delete a perfectly good running timer. A 4xx
  (`Duration too long`) still clears the stale timer and re-raises.
- **Idempotent toggle retries**: before re-raising an ambiguous network error,
  the timer list is re-read. If the start/stop was actually applied and only
  the response was lost, the action is reported as successful — the caller's
  one retry can no longer flip the state (stop → start, or start → stop).
  `resolve_timers` now stops **all** duplicate matching timers in one press.
- **Secrets are cached in memory** (`lib/utils.py`): `secrets.json` used to be
  re-read + JSON-parsed on every API request. `send_api_request` copies the
  cached `AUTHORIZATION` dict before adding per-request headers, so the cache
  is never mutated. A failed load is not cached.
- **Mutable default arguments removed**: `send_data(..., data=None)` copies the
  caller's dict; `resolve_timers(..., data=None)` builds a fresh payload;
  `send_api_request(..., headers=None)`.
- **`drop_timer_tracking()` only for timed actions**: a 4xx on a diaper action
  no longer clears the display state of an unrelated running timer.
- **Press timestamp starts the elapsed clock** (`press_ts`): the live timer
  readout no longer loses the network round-trip.
- **Shared ended-duration formatter** (`_ended_detail`): one helper decides
  between `ended <duration>` and the bare duration when the 16-char line is
  too short.
- **Timer-poll failures are throttled**: logged at most once a minute instead
  of every 20 s.
- **`_wifi_ok_reported` resets** when the link drops, so a reconnect logs
  `WiFi OK` again; `ensure_wifi(rescan=True)` is used on recovery paths while
  boot reuses the scan `PicoConnection()` already did (one scan per boot).
- **Button/encoder debounce + post-action resync**: `lib/pin.py` adds
  `Debounced` (3 stable samples ≈ 20–30 ms at 100 Hz). Every edge is logged
  (`btn <label> down/up`, `enc sw down/up`), and `resync_buttons()` runs
  immediately after a blocking action so a release/re-press during the API
  call is not swallowed (the §3.2 mitigation). `Pin.irq` capture remains
  deliberately unimplemented.
- **Encoder applies all detents, then nudges once**: `led_nudge()` sleeps
  50 ms, so per-detent blips could lose steps during a fast flick. The poll
  also speeds up to 2 ms while knob activity is pending.
- **Display initialised before the radio** (`main.py`): the ~2 s CYW43 settle
  + scan no longer leaves the OLED blank at boot. The splash shows
  `BabyScout v2.1`, and `hard_fault()` now writes the reason to the OLED.
- **`Display.text` redraw cache**: identical `(title, detail)` pairs skip the
  ~1 KB I2C transfer (the encoder path redraws constantly).

**Performance / dead code**

- Removed unused `gas_burp()` and `previous_child()` (`lib/scout.py`), the old
  non-persistent LED helpers (`onboard_led`, `led_off`, `led_toggle`,
  `led_flash_brief`), the unused `access_point_wifi_setup` /
  `access_point_nearby` (`picoconnection`), and `get_base_path()`
  (`lib/utils.py`). `next_child()` is kept.
- `wiring.md`: deleted the stale duplicated sections that followed the
  sanity-check block; updated the sanity-check text to the current messages
  and the `make test` / `make deploy` recipes.

**Docs / tests / tooling**

- `README.md` added: controls, setup, secrets shape, deploy/test recipes,
  display states, troubleshooting.
- `tests/` added (pytest, 23 tests): encoder decode, `fmt_duration`,
  secrets cache/validation, `Debounced`, display truncation/redraw cache, and
  the timer toggle (start, duplicate stop, 4xx clear, ambiguous network
  errors, dict non-mutation, trailing-slash normalisation). MicroPython
  modules are stubbed in `tests/conftest.py`.
- `Makefile` (`test`, `compile`, `check`, `deploy`, `verify`, `reset`,
  `logs`, `clean`) and `scripts/deploy.sh` / `scripts/verify.sh`
  (copy → read back → `cmp`, never touching `secrets.json` or
  `pump_volume.json`).
- `.gitignore`: `pump_volume.json`, `.pytest_cache/`, `.ruff_cache/`,
  `.deploy_check`.

**Behaviour changes worth knowing**

- `fmt_duration` is now uniformly compact: `45s`, `7m 12s`, `1h 02m 03s`
  (previously `45 s`, `7 min 12 s`).
- `APP_VERSION = "2.1"` is logged at boot and shown on the splash.
- A BASE_URL without a trailing slash is normalised, and `secrets.json`
  tokens that already start with `Token ` are not prefixed twice.

### 4.12 Diaper button remap (session 2026-10-31, part 8)

User request: swap the three diaper switches on the physical panel.
`main.py` `button_actions` / `button_labels` now map:

| GPIO | Old action | New action |
|---|---|---|
| GP3 | Wet Diaper | **Solid Diaper** |
| GP4 | Solid Diaper | **Wet + Solid** |
| GP5 | Wet + Solid | **Wet Diaper** |

`wiring.md` (diagram + switch table) and `README.md` (controls table) were
updated to match. `button_timed` is unchanged (all three are immediate).

### 4.13 OLED lifetime: contrast + idle power-off (session 2026-10-31, part 9)

The display datasheet (0.96" 128x64 SSD1306 module) warns that continuous
operation dims the panel after **~1000 h** and recommends turning it off when
not needed. The old build left it powered at the driver default of **maximum
contrast (0xFF)** 24/7, with a mostly static idle screen.

- `lib/display.py`: `DISPLAY_CONTRAST = 0x7F` (~50%) is applied at init and
  re-applied on wake. New `Display.sleep()` / `Display.wake()` use the
  driver's `poweroff()` / `poweron()`; the framebuffer is retained. Text drawn
  while asleep updates the buffer but skips the I2C `show()`; `wake()` pushes
  the dirty buffer.
- `main.py`: `DISPLAY_OFF_MS = 5 * 60 * 1000`. After 5 minutes with no
  button/encoder input **and no running timer** (and no held status message),
  the panel is powered off and logs `Display off (idle)`. Any button edge,
  encoder step or center press wakes it; `note()` also wakes it so a result is
  never hidden. A running timer keeps the screen on, by user choice.
- Corrected the `DISPLAY_HEIGHT` comment: this datasheet's 0.96" module is
  128x64 (8-page), not 128x32.
- Tests: display sleep/wake/buffering added; suite is now **25 tests**.

### 4.14 OLED clock (session 2026-10-31, part 11)

User request: show the date and time as `Sat Oct 31 HH:MM` at the top.

- `lib/utils.py`: `fmt_clock(epoch_seconds)` returns `Sat Oct 31 21:05`
  (exactly 16 chars, so it fills one OLED line). NTP supplies UTC; the helper
  applies **US Pacific** time with the real DST rule (second Sunday in March
  10:00 UTC to first Sunday in November 09:00 UTC).
- `lib/display.py`: new optional `Display.header` plus `set_header()`. The
  header is drawn at **y=0**; title/detail stay at y=20/36 on 128x64 (the
  128x32 fallback shifts them down one line). The redraw cache keys on
  `(header, title, detail)`, and `set_header()` repaints the screen that is
  already showing. While the panel is asleep it updates the buffer only.
- `main.py`: `import ntptime`; `CLOCK_SYNC_MS = 6 h`, `CLOCK_RETRY_MS = 5 min`.
  `sync_clock()` runs once WiFi is up (during boot) and from the 20 s
  housekeeping tick. The main loop recomputes the clock string and calls
  `display.set_header()` only when the minute changes. The line stays blank
  until the first successful sync (the RTC has no battery backup).
- Tests: header placement/repaint and Pacific DST formatting added; suite is
  now **28 tests**.

### 4.15 Reliability + UX polish (session 2026-10-31, part 12)

User request: implement the top 3 suggestions, all five quick wins, and
switch the clock to 12-hour time.

- **Pump volume flash writes** (`main.py`): save delay is now
  `PUMP_SAVE_DELAY_MS = 2 s` (was 800 ms), and the volume is written **only
  when it differs from `last_saved_volume`** (turn-then-reverse to the saved
  value writes nothing). `save_pump_volume()` is atomic: temp file
  `pump_volume.json.tmp` + `os.rename` (with a remove+rename fallback for
  filesystems that refuse overwrite), so a power loss mid-write cannot
  corrupt the file. A failed save now shows `Volume / not saved` on the
  screen (previously serial-only). Fast 500 Hz polling now only lasts while
  the knob is actively moving (last 300 ms), not for the whole save window.
- **Honest clock** (`main.py`): `sync_clock()` sets `ntptime.timeout = 3`
  (verified present on this MicroPython build) so a dead network cannot
  block the button loop, and NTP failure logs are throttled to once per
  30 min. `last_clock_ok` tracks the last success; after **24 h** without a
  successful sync the header is cleared (`Clock: stale ...` log line) and
  retries resume at the 5 min cadence.
- **Home screen** (`main.py`): new `home_screen()` shows `<last event>` /
  `Pump <vol> ml`. It is the boot screen (replaces `press a button`, so the
  knob's setting is visible immediately) and is re-shown whenever a status
  note expires with no running timer — previously the last note (e.g.
  `Recorded / Sleep`) stayed on the panel until the 5-minute idle timeout.
  `note(..., remember=True)` captures results into the module-level
  `last_event` (truncated to 16 chars); transient lines
  (`recording...`, `from the app`, `Volume saved` → now gone on success)
  do not.
- **12-hour clock** (`lib/utils.py`): `fmt_clock()` now returns
  `Sat 10/31 9:05P` (15-16 chars, A/P = AM/PM — a full `AM`/`PM` cannot fit
  the 16-char line alongside the weekday). `TIMEZONE` is a constant:
  `"US/Pacific"` (default, DST-aware) or an int = fixed offset in minutes
  east of UTC.
- **Quick wins**: timer polling is `TIMER_POLL_IDLE_MS = 60 s` when no
  timer runs (20 s while one does); the clock string is recomputed only
  when the minute changes (was every loop pass); the timezone is the
  `TIMEZONE` constant above.
- Tests: clock format/DST/12-hour edges (midnight & noon → 12:xx) and the
  fixed-offset `TIMEZONE` path; suite is now **29 tests**.

### 4.16 The spare 4th line: `since HH:MM` + `at HH:MM` (session 2026-10-31, part 13)

User request: put the display's unused 4th line to work. Of five proposed
uses, the user chose #1 (`since` while a timer runs) and #2 (`at` for the
last event on the home screen). The others (RSSI, HTTP code, child name)
were proposed only and are NOT implemented.

- **Geometry** (`lib/display.py`): on 128x64 the foot line sits at **y=48**
  under header y=0 / title y=20 / detail y=36 — the existing three lines are
  untouched. 128x32 panels have no room for a foot and ignore it.
- `Display.text(title, detail, foot=None)`. The redraw cache now keys on
  `(header, title, detail, foot)`, and `set_header()` repaints with
  `self.last[3]`, so a clock update never drops the foot line.
- **`since HH:MM` while a timer runs** (`main.py`): `active_timer` carries
  a `"since"` wall-clock epoch. Pico-started: `int(time.time())` at start
  (None while the clock has never synced). Phone-started:
  `iso_to_epoch(t.get("start"))` from the API — so a phone timer now shows
  a **true elapsed count-up** plus `since HH:MM` instead of the bare
  `from the app` (that fallback remains only when no start time is known).
  When such a timer ends (poll or Pico button), the result shows the true
  `ended <duration>`.
- **`at HH:MM` on the home screen** (`main.py`): `last_event_at` is stamped
  in `note(..., remember=True)` (only when `clock_synced`); `home_screen()`
  shows the foot only when both `last_event` and `last_event_at` exist.
- **`lib/utils.py`**: `fmt_time(epoch_seconds)` — local 12-hour time only
  (`9:05P`); `fmt_clock()` delegates its time part to it, passing the UTC
  epoch (passing the already-shifted one double-applied the offset and
  broke the DST tests). `iso_to_epoch(value)` parses BabyBuddy's
  `"2026-10-31T22:10:00.123456Z"` timestamps to epoch seconds (Z-only;
  never raises).
- Tests: foot-line placement/cache/repaint, small-panel no-foot,
  `fmt_time`, `iso_to_epoch` (leap year + bad inputs); suite is now
  **35 tests**.

### 4.17 Watchdog attempt — blocked by the firmware, reverted (session 2026-10-31, part 14)

User request: a `machine.WDT` watchdog so a wedged main loop self-heals
instead of leaving a silent device. Implemented `lib/watchdog.py`
(`create_wdt()` / `feed()`, graceful no-op when unavailable) + feed calls in
`wait_for_babybuddy()`, `ensure_wifi()` stage boundaries and the main loop —
then found on the real device that **this MicroPython build cannot run a
safe watchdog**. All facts below were measured on COM6, not assumed:

- `machine.WDT` exists but **takes no arguments**: `WDT(60000)`,
  `WDT(16000)`, ..., `WDT(1000)` all raise `ValueError: WDT(x) doesn't
  exist`, and `WDT(timeout_ms=...)` raises `TypeError`. It auto-arms on
  construction with a **fixed ~4-5 s window** (feed at t=20 s, board reset
  observed between t=24 and t=25 s) and exposes **only `feed()`** — no
  `.active()`, so it cannot even be disarmed once created.
- The firing is real: `machine.reset_cause()` returned
  `machine.WDT_RESET` (3) after the probe that starved it.
- `machine.Timer` is a **stub**: all 16 timer ids raise
  `ValueError: Timer doesn't exist`, so a software watchdog with a
  configurable window is not available.
- Why the 5 s window is unusable, not just inconvenient: the app's
  *legitimate* main-thread blocking calls exceed it — `ACTION_TIMEOUT =
  15 s` (button recordings), the WiFi join attempt (`timeout=10` + up to
  6 s warm-up, the §4.8/§4.10 cold-boot design), and a scan (~5 s).
  Nothing can `feed()` while blocked (single threaded), so the WDT would
  reset the board mid-button-press and mid-WiFi-join. Shortening the
  timeouts below ~4 s was rejected: it would regress exactly the WiFi
  join reliability §4.8/§4.10 built, and the scan duration is not even
  controllable from app code.

Resolution: full revert (code, tests, deploy-script entries, docs) — the
device runs the pre-watchdog build, byte-verified. Hang detection remains
the 30 s `Alive: idle` serial heartbeat (§4.6). The only path to a real
watchdog is a firmware with a configurable WDT or working `machine.Timer`
(e.g. stock MicroPython for pico_w) — that is a re-verification project
(CYW43 quirks, `ntptime.timeout`, drivers), not a code change.

Side finds: `machine.reset_cause()` works on this build (constants
`PWRON_RESET` = 1, `WDT_RESET` = 3) — a one-line boot log of the reset
cause would be a cheap diagnostic if ever wanted. mpremote quirk
confirmed: a `run`/`exec` session that ends in a traceback can leave the
board half-reset on the next connect; a clean `mpremote reset` recovers.

## 5. Current OLED message table (all lines ≤16 chars)

| Situation | Line 1 | Line 2 | Line 3 (128x64 only) |
|---|---|---|---|
| Idle (home) | `BabyScout ready` | `Pump <vol> ml` | — |
| Home (after a result) | `<last event>` (≤16) | `Pump <vol> ml` | `at 9:04P` (when clock synced) |
| Boot | `BabyScout` | `starting up...` | — |
| Press fired (before the API answers) | `<label>` | `recording...` | — |
| Timer started (Pico) | `<label>` | `started` | — |
| Timer running (Pico) | `<label>` | `45s` / `7m 12s` / `1h 02m 03s` | `since 9:41P` (when clock synced) |
| Timer running (phone, start known) | `<label>` | `45s` / `7m 12s` (true elapsed) | `since 9:41P` |
| Timer running (phone, start unknown) | `<label>` | `from the app` | — |
| Timer running (phone, feeding) | `Feeding` | as the two rows above | as above |
| Timer ended, duration known | `<label>` | `ended 45s` / `ended 1h 02m 03s` | — |
| Timer ended, started remotely | `<label>` | `ended` | — |
| Immediate action OK | `Recorded` | `<label>` | — |
| 4xx rejected | `FAILED` | `<label>` | — |
| Network retry | `Retrying...` | `<label>` | — |
| Encoder turning | `Pump Volume` | `100 ml` | — |
| Encoder save failed | `Volume` | `not saved` | — |
| WiFi joining | `WiFi` | `scanning...` / `no APs - waiting` / `trying <SSID9>` / `retry shortly` |
| WiFi joined (also while waiting for BabyBuddy) | `WiFi` | `192.168.1.175` |
| Waiting, no WiFi yet | `Waiting...` | `no WiFi yet` |
| Waiting, WiFi up (BabyBuddy down) | `Waiting...` | `BabyBuddy...` / error text |

Labels: `Sleep`, `Wet Diaper`, `Solid Diaper`, `Wet + Solid`, `Bottle Feed`,
`Left Breast`, `Breast Feed`, `Right Breast`, `Tummy Time`, `Breast Pump`.

Once NTP sync succeeds, every screen also shows the local clock on the top
line (`Sat 10/31 9:05P` — 12-hour, A/P = AM/PM, US Pacific with DST by
default, updated once a minute); it is blank until the first sync and
cleared if no sync succeeds for 24 h (§4.14, §4.15). The spare 4th line
(128x64 only) shows *when*: `since 9:41P` while a timer runs (from the
Pico start tick, or the API's `start` timestamp for phone timers) and
`at 9:04P` for the last event on the home screen; both are blank until the
clock has synced (§4.16).

The panel is powered off after 5 minutes with no input and no running timer
(§4.13); any input wakes it. This is intentional, not a fault. When no timer
runs and a status note has expired, the screen returns to the home screen
(`<last event>` / `Pump <vol> ml`) rather than freezing on the note (§4.15).

## 6. Environment & tooling quirks (READ before driving the device)

1. **Windows + bash sandbox; hard ~30 s timeout per shell command.** Long
   operations must be `timeout`-wrapped and/or split.
2. **Stale python.exe locks COM6.** Before every mpremote call, kill all
   python processes (the §8 recipes do this). **mpremote is now installed**
   on the PC's Python 3.12 (`pip install mpremote`) and verified working on
   COM6 in the 2026-10-31 session — no reinstall needed.
3. **If mpremote says "failed to access COM6 (it may be in use)" but no
   python is running — the port may not exist at all** (device unplugged /
   BOOTSEL). Check with:
   `python -c "import serial.tools.list_ports as lp; print(lp.comports())"`.
4. **UNRELIABLE:** `mpremote cp x :x` then a separate `mpremote run :x` —
   intermittently "could not read file" even when `ls :` shows the file.
   **RELIABLE:** one session, local path: `mpremote connect COM6 run local.py`.
5. `mpremote run` soft-resets the device; when the script ends the device
   stays at the **REPL** — send `mpremote connect COM6 reset` to bring the
   app back.
6. **Logs:** the channel is serial (COM6 @115200). Open it *before* the
   event you want to see (a serial terminal, or a pyserial drain script) —
   you only capture what prints while the port is open; anything logged
   earlier is gone. (The old UDP syslog REMOTE_LOG + `log_receiver.py` were
   removed 2026-10-31, §4.7; `babyscout.log` is a historical artifact.)
7. **MicroPython build limitations** (do not "fix" by assuming CPython):
   - `str.title()`, `str.capitalize()`, `str.swapcase()` do **not exist**
     (the old `.title()` in `refresh_timer_state` crashed the app on the
     first live timer; main.py:356–358 documents this — keep using the
     `TIMER_NAMES` dict).
   - **Watchdog: removed entirely from `main.py`** (2026-10-31, §4.6) —
     this build cannot set a safe WDT window, so it never worked here. The
     old "Watchdog unavailable on this build..." boot line **no longer
     exists**; if you ever see it, the device is running old code.
   - framebuf font is 8 px wide at scale 1 → the 16-char line limit.
8. BabyBuddy is at a public tunnel URL (§1) — the PC can query it directly
   (needs the `AUTHORIZATION` header; it's a dict in secrets.json — check
   shape). The Pico's `lib/scout.py` `send_api_request` already handles it.
9. **Pico W radio: never call `wlan.active(False)` at runtime.** Deactivating
   the CYW43 can wedge it in a bad state that only a full power cycle
   recovers — the old "cold boot fails, power cycle fixes it" symptom
   (§4.8). If WiFi misbehaves: wait, re-scan, re-associate — never toggle
   the radio off.

## 7. Code map (function names — line numbers drift, so use grep)

**main.py**
- `APP_VERSION` / startup log · `hard_fault(reason)` (OLED + flashing LED) ·
  boot splash (height-aware, `BabyScout v2.1`) · `ensure_wifi(rescan=False)`
  (per-stage OLED progress, escalating warm-up, never `active(False)` —
  §4.8; reuses the boot scan unless `rescan` is set) · `wait_for_babybuddy()`
  · `BABY_SCOUT = wait_for_babybuddy()`
- Pump volume block (defined before `wait_for_babybuddy` so the boot screen
  can show it: `clamp/load/save_pump_volume`, `pump_volume_step`,
  `PUMP_SAVE_DELAY_MS = 2 s`, `last_saved_volume` — unchanged values are
  never rewritten; `save_pump_volume` is atomic via temp file + rename,
  §4.15) · `home_screen()` (boot + post-note idle screen: `<last event>` /
  `Pump <vol> ml`) · `breast_pump_action` = center press, volume read at
  press time
- `button_gpio_pins` / `button_actions` / `button_labels` / `button_timed` —
  **index 0 = Sleep (GP2)**; EC11 center push = Breast Pump (not a button
  key). `button_timed[i]` says whether a 4xx should drop timer tracking.
- `MIN_HOLD_MS = 150` · `HEARTBEAT_MS = 30000` (idle log marker — the only
  hang indicator left, see §4.6) · `DISPLAY_OFF_MS = 300000` (OLED idle
  power-off, §4.13) · clock constants `CLOCK_SYNC_MS = 6 h` / `CLOCK_RETRY_MS = 5 min` / `CLOCK_STALE_MS = 24 h` / `NTP_TIMEOUT_S = 3` · `clock_due()` / `sync_clock()` (time-boxed NTP, 30-min failure-log throttle, 24 h stale-line clear, §4.14/§4.15)
- `TIMER_POLL_MS = 20000` (a timer is running) ·
  `TIMER_POLL_IDLE_MS = 60000` (no timer) · `TIMER_NAMES` (`"feedings":
  "Feeding"` is generic — the API can't tell which feeding is running)
- `active_timer` (also carries `"since"` = wall-clock epoch, §4.16) /
  `note_hold_until` / `last_event` (last result, ≤16 chars) /
  `last_event_at` (wall-clock epoch of `last_event`) /
  `_last_refresh_error_log` globals
- `note(title, detail, remember=False)` (4 s hold; `remember=True` on
  results stores it as `last_event` for the home screen) · `_ended_detail(elapsed)` (shared
  `ended <duration>` formatter with 16-char fallback) ·
  `note_timer_result(result, start_ms=None)` — start → `started` + store
  label/start_ms/timer/since; stop → `ended <duration>` when the start time
  is known (Pico tick or API `start`, §4.16), else `ended`
- `refresh_timer_state()` (20 s poll while a timer runs, 60 s when idle; matches on the API timer name so a
  Pico-started feeding keeps its own label/start tick; a phone timer gets
  `"since"` from `iso_to_epoch(t.get("start"))` (§4.16); tracks only
  `timers[0]`; never raises; failures logged at most once a minute) ·
  `drop_timer_tracking()`
- `_handle_action(action, label, timed=False, press_ts=None)` — screen
  **before** LED: timed → `note_timer_result`, immediate → `Recorded`;
  4xx → `FAILED` (no retry, drop tracking only if `timed`); 5xx/network →
  `Retrying...` + `ensure_wifi(rescan=True)` + one retry
- `button_pressed()` — main loop (no watchdog, §4.6): `Debounced` inputs,
  edge logging, press fire branch (instant `recording...` + ack +
  `_handle_action` + `resync_buttons()`), encoder (all steps then one
  `led_nudge()`), EC11 center press (also resynced), 1 Hz timer display,
  timer poll, heartbeat. Idle sleep 10 ms, 2 ms while knob activity pending.

**lib/scout.py**
- `send_data(child_id, activity, data=None)` (copies the caller's dict) ·
  `resolve_timers(child_id, activity, data=None, label=None)` — the
  start/stop toggle; **both return paths include `"timer": activity`** (the
  API name) alongside `"started"` / `"label"`. Stops ALL matching duplicate
  timers; on 4xx auto-`clear_timer` + re-raise (caller shows `FAILED`); on an
  ambiguous network/5xx error re-reads timers and reports success if the
  state already changed. · `set_timer` · `get_timer` · `list_timers` ·
  `clear_timer` · `sleep` · `tummy_time` · `breast_pump` · `breast_feed` ·
  `left_breast` · `right_breast` · `bottle_feed` — **all timed actions
  `return resolve_timers(...)`** (the missing returns were the §4.5 root
  cause) · `connect_to_baby_buddy(base_url, retries, delay)` ·
  `send_api_request(base_url, path, headers=None, data=None, timeout=...)`
  (closes the response in `finally`, copies auth headers, normalises the
  base URL in `Scout.__init__`).

**lib/display.py** — `DISPLAY_WIDTH/HEIGHT` (128/64) ·
`DISPLAY_CONTRAST = 0x7F` · `find_ssd1306()` (scans 0x3C then 0x3D) ·
`Display.text(title, detail, foot=None)` (16-char cap, height-aware
y-positions: header y=0, title y=20, detail y=36, foot y=48; optional
`Display.header` at the top, `(header, title, detail, foot)` redraw cache;
foot ignored on 128x32 panels, §4.16) · `Display.set_header()` (clock
repaint, keeps the foot line) · `Display.sleep()` / `wake()`
(`poweroff`/`poweron`, dirty-buffer push, §4.13). A missing/broken display is
a no-op by design — it can never stop the app working.

**lib/utils.py** — `log(msg)` (elapsed-since-boot prefix, serial only) ·
`fmt_duration(ms)` (compact `45s` / `7m 12s` / `1h 02m 03s`) ·
`fmt_clock(epoch)` (`Sat 10/31 9:05P` — 12-hour, A/P = AM/PM, `TIMEZONE` = `"US/Pacific"` default or int offset minutes) ·
`fmt_time(epoch)` (`9:05P` — the time part of `fmt_clock`, also the `since`/`at` foot lines, §4.16) ·
`iso_to_epoch("2026-10-31T22:10:00.123456Z")` (BabyBuddy timestamps → epoch seconds; Z-only; never raises, §4.16) ·
`retrieve_auth_variables` (cached, adds `Token ` once) ·
`auth_variables_valid` · `join_path` · `partial`.
**lib/pin.py** — `create_button`, `button_is_pressed`, persistent LED
functions, `create_encoder`, `Debounced`. **lib/encoder.py** — EC11 decode.

## 8. Deploy / test recipes (proven this session)

All from the repo root. WSL uses the Windows Python for COM ports; native
Linux/macOS use `MPREMOTE="python3 -m mpremote"` and the device node.

```bash
# 0) check the device is actually attached first
python.exe -c "import serial.tools.list_ports as lp; print(lp.comports())"

# 1) host tests + syntax check (also clears __pycache__)
make check

# 2) deploy every source file, byte-verify, reset
make deploy PORT=COM6

# 3) verify an existing device without changing it
make verify PORT=COM6

# 4) interactive serial console (boot log / button edge logs)
make logs PORT=COM6

# 5) reboot only
make reset PORT=COM6

# 6) one-shot script ON the device (RELIABLE: local path, one session)
timeout 25 python.exe -m mpremote connect COM6 run my_probe.py

# 7) list device root
python.exe -m mpremote connect COM6 ls :
```

If a stale `python.exe` holds COM6, close it (or kill the process) and retry.
`make deploy` never copies `secrets.json` or `pump_volume.json`.

## 9. Verified this session (evidence)

- Truncation fix: user confirmed on-screen `Sleep` / `from the app` with no
  cutoff, and after the 128×64 switch: "Text is centred on the full panel,
  no more dark band - looks great".
- Timer probe (reliable `run local.py` form), device output verbatim:
  `CHILD_ID 1` · `BEFORE_COUNT 1` · `BEFORE id=58` · `Recorded Sleep.` ·
  `RESOLVE_OK {'started': False, 'label': 'Sleep'}` · `AFTER_COUNT 0`.
- All edits byte-diff-verified on the device (session 1: main.py,
  lib/display.py; session 2026-10-31: main.py, lib/scout.py, lib/utils.py,
  lib/display.py after the §4.5 fixes).
- Temporary test files removed from the **device** (`probe_timers.py` etc.).
  The PC still has throwaway scripts from that session (`bench_*.py`,
  `device_ssd1306_check.py`, `probe_i2c.py`, `boot_capture.py`,
  `uptime_check.py`, `compile_check.py`) — they do nothing and can be
  deleted at any time.
- Session 2026-10-31: both reported symptoms root-caused (§4.5) — the seven
  missing `return`s in `lib/scout.py` and the screen-only-updates-after-
  network+LED ordering in `main.py`. Fixed, deployed, byte-verified, app
  rebooted on the new code. Boot log clean: `Display: SSD1306 found at
  0x3c` · `WLAN Connected` · `Connected to BabyBuddy - ready` ·
  `Button baseline (1=pressed): [0, 0, 0, 0, 0, 0, 0, 0, 0]`. Read-only API
  check: **no active timers** — a clean user test can run immediately.
- Session 2026-10-31 (part 2): watchdog code fully removed from `main.py`;
  dead web-UI files removed from PC + device (§4.6). Boot log after the
  cleanup: **no** "Watchdog unavailable" line · `Connected to BabyBuddy -
  ready` @ 27.6 s · pump volume 115 ml (set via the knob) · baseline all 0.
  Device root now: `lib main.py picoconnection pump_volume.json
  secrets.json`.
- Session 2026-10-31 (part 3): REMOTE_LOG fully removed — `lib/utils.py`
  (`configure_remote_log` / `_remote_send` / `_REMOTE` / `import socket`),
  the `main.py` startup block + import, the `secrets.json` key, and the PC
  `log_receiver.py` → `cleanup_backup/` (§4.7). Boot log after:
  `Connected to BabyBuddy - ready` @ 17.1 s · pump volume 115 ml · baseline
  all 0 · no errors.
- Session 2026-10-31 (part 4): WiFi startup hardened (§4.8) — user first
  confirmed §3.1 (ticking works, latency "much better"), then reported
  cold-boot WiFi failures fixed only by a power cycle. Removed the
  `wlan.active(False)` toggles from both retry paths, added the 2 s
  cold-boot settle + escalating per-round warm-up (1→6 s), and per-stage
  OLED progress. Boot log after (soft reset): `WLAN Connected` **first
  try** · `Connected to BabyBuddy - ready` @ 21.2 s · pump volume 125 ml ·
  baseline all 0.
- Session 2026-10-31 (part 5): knob direction reversed (§4.9) — `main.py`
  deployed + device reset (main loop within ~8 s); **user-confirmed
  (2026-10-31): "works now as expected"** — clockwise increases,
  counter-clockwise decreases (user suspects the EC11 A/B channels were
  wired swapped at build time; the app compensates, no rewiring).
  `wiring.md` documents the direction; repo now tracks live code + docs
  only (fresh single-commit history, secrets/artifacts gitignored).
- Session 2026-10-31 (part 6): reliability hardening (§4.10) — idle WiFi
  self-recovery in the 20 s housekeeping tick, `_wait_connected` poll 2 s
  -> 0.5 s, ticks-wrap fix in the timer-display gate. Deployed + reset;
  device probe: WiFi up (192.168.1.175), main loop at ~22.7 s uptime.
- Session 2026-10-31 (part 7, §4.11): `make check` → **23 passed**;
  `git diff --check` clean. `make deploy PORT=COM6` copied all 9 source
  files, read each back and reported **MATCH** for every one. Boot log after
  reset: `Display: SSD1306 found at 0x3c` @ **0.3 s** (display now before the
  radio) · `BabyScout v2.1 starting` · `WLAN Connected` (one retry) ·
  `Connected to BabyBuddy - ready` @ 25.3 s · `Button baseline (1=pressed):
  [0, 0, 0, 0, 0, 0, 0, 0, 0]`. Read-only probe: `BASE_URL
  https://babybuddy.pythonpaul.net/api/` · `CHILD_IDS [1]` · `TIMERS []`.
- Session 2026-10-31 (part 7, live physical test with serial capture):
  knob clockwise 5 detents → `Pump volume` 110/115/120/125/130 ml saved,
  then counter-clockwise 3 → 125/120/115 ml saved (each detent was slower
  than the 800 ms save delay, hence one flash write per detent).
  Sleep press → `btn Sleep down` → `Started Sleep` → `btn Sleep up`;
  second press → `Recorded Sleep`; Wet Diaper → `Recorded Wet Diaper
  Change`; encoder center → `Started Breast Pump` / `Recorded Breast Pump`;
  Bottle Feed → `Started Bottle Feed` / `Recorded Bottle Feed`. Every press
  produced a `down` **and** `up` edge log, and every action reached the API
  on the first attempt (no retries). After the test, a read-only probe showed
  `ACTIVE_TIMERS []`, and `make verify PORT=COM6` reported **MATCH** for all
  9 files — the device is in sync with the working tree.
- Session 2026-10-31 (part 9, §4.13): OLED idle power-off verified with a
  360 s serial capture — `Display off (idle)` at **331.1 s** (exactly 300 s
  after ready at 31.0 s), loop still alive afterwards; a knob turn at
  **467.6 s** produced `Display on` + `Pump volume: 120 ml (saved)`.
  `make check` → **25 passed**, deploy **MATCH** for all 9 files.
- Session 2026-10-31 (part 11, §4.14): clock added. `make check` → **28
  passed**, `git diff --check` clean, deploy **MATCH** for all 9 files.
  Boot log: `Clock: NTP synced` · `Connected to BabyBuddy - ready`; the
  panel top line should read the current `Sat Oct 31 HH:MM`.
- Session 2026-10-31 (part 12, §4.15): reliability + UX polish. `make check` → **29
  passed**, `git diff --check` clean. Volume: save delay 800 ms → 2 s, skip unchanged values, atomic temp+rename, on-screen `Volume / not
  saved` warning. Clock: `ntptime.timeout = 3`, 30-min failure log throttle, 24 h stale-line clear, 12-hour format `Sat 10/31 9:05P` (`TIMEZONE` constant). Home screen: `<last event>` / `Pump <vol> ml`
  at boot and after any expired note. Polling 20 s → 60 s while no timer runs; fast knob polling only while moving.
  Deploy: all 9 files **MATCH**. Device probes: NTP clock returned
  `Sat 10/31 10:06P` (16 chars); the volume-save sequence (temp file +
  direct `os.rename`) read back correctly on the device filesystem and
  the user’s saved value (125 ml) was restored after the test; boot
  reached `Button baseline` + `Alive: idle` heartbeat, so the new home
  screen, clock block and 60 s idle poll all ran.
- Session 2026-10-31 (part 13, §4.16): spare 4th line. `make check` → **35
  passed**, `git diff --check` clean, deploy **MATCH** for all 9 files.
  Boot log: `Clock: NTP synced` · `Connected to BabyBuddy - ready` ·
  `Button baseline` all 0 · `Alive: idle` heartbeat on schedule.
  On-device probes: `fmt_time` → `10:25P` (matches `fmt_clock`) ·
  `iso_to_epoch('2026-10-31T22:10:00.123456Z')` → 1793484600 (== host
  `calendar.timegm`) · bad inputs (`garbage`, `+05:00`, `None`) → None.
  ⚠ mpremote quirk found: after an exec session that ends in a
  traceback, the next `mpremote connect` can silently RESET the board
  into a half-state (WiFi joined, but the main loop went silent — no
  heartbeats on serial). Recovered with a clean
  `mpremote connect COM6 reset` + fresh boot capture (ready @ 33 s,
  heartbeat @ 63 s). Avoid display-touching probes mid-session; the
  foot-line rendering is covered by unit tests, and a live `since`/`at`
  screen check needs a real timer (ask first).
- Session 2026-10-31 (part 14, §4.17): watchdog attempt, reverted.
  `lib/watchdog.py` (graceful `create_wdt()`/`feed()`) + feed calls in
  `wait_for_babybuddy`/`ensure_wifi`/main loop, 4 host tests, deploy +
  byte-verified (10 files) — then device probing found this MicroPython
  build's `machine.WDT` takes NO arguments (any timeout rejected),
  auto-arms a fixed ~4-5 s window (measured: feed t=20 s, reset between
  t=24/t=25 s; `reset_cause() == WDT_RESET`), and exposes only `feed()`;
  `machine.Timer` is a stub (all 16 ids raise). The 5 s window is shorter
  than the app's legitimate 15 s API / 10 s WiFi-join / ~5 s scan blocks,
  so arming it would reset the board mid-button-press. User chose full
  revert: working tree clean, `make check` → **35 passed**, device
  redeployed to the pre-watchdog build + stray `:lib/watchdog.py` removed
  (byte-verified). Device healthy: `Clock: NTP synced` · ready ·
  baseline · heartbeat; `RESET_CAUSE` read 3 (WDT) only because the last
  probe's starved WDT had just reset it.

## 10. Suggested next steps (ordered)

1. **§3.2 follow-up:** the §4.11 debounce + edge logging + post-action resync
   are deployed, and a normal start→stop cycle passed in the live test.
   The original failure needed a **release + re-press while the first API
   call was still in flight**; that exact timing was not reproduced. If it
   recurs, open the serial console (`make logs PORT=COM6`) and check whether
   the second press produced a `btn <label> down` line. If it did, the
   problem is the action path; if it did not, add `Pin.irq` edge capture
   (deliberately deferred so far).
2. **Cold-boot check (§4.8):** power-cycle the Pico (unplug USB, re-plug) a
   few times and confirm WiFi joins without another power cycle — the screen
   should walk `scanning...` → `trying RileysBud` → the IP, and the serial
   log shows the escalating warm-up rounds if any attempt fails.
3. **Router-drop check (§4.10):** reboot the router mid-session — the screen
   should show `WiFi / reconnecting...` and recover within one housekeeping
   tick (20 s if a timer is running, 60 s when idle — §4.15); no Pico
   power cycle needed. This also exercises the `rescan=True` recovery
   path added in §4.11.
4. Optional polish (only if asked): `refresh_timer_state()` tracks only
   `timers[0]` when multiple *different* timers run (documented behaviour,
   probably fine); night mode (lower contrast / shorter idle timeout).
   A WDT watchdog was attempted and is **blocked by this firmware**
   (fixed ~5 s window, stub `machine.Timer`) — needs a firmware upgrade
   first, see §4.17. The volume-save coalescing and the phone-timer
   elapsed readout formerly listed here are done (§4.15, §4.16).