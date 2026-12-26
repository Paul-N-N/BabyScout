# Spec — baby-scout (private fork)

Living spec (PRD+SRS in one): the source of truth agents and humans
build against. Update it in the same change as any behaviour change.

## Vision
A bench-hardened fork of BabyScout for home use: 9-button + EC11 input, OLED feedback, power-bank keepalive, honest clock and volume persistence.

## Users & success
Household users (one hand, half asleep) and the maintainer flashing/configuring it. Success = timer start/stop is one-press reliable, state survives reboots, display never lies about time.

## Capabilities
- Button/encoder input incl. press-vs-hold semantics and wake behavior
- Every knob click changes the volume by one step, including while the device is busy
- OLED rendering (timers, clock, since/at timestamps)
- The home screen keeps the last event and its time together, never cut off, with the pump volume on the bottom line
- BabyBuddy sync over Wi-Fi with idle self-recovery
- The screen and LED never claim "ready" while BabyBuddy cannot be reached (WiFi down, or 3 failed checks in a row); they recover by themselves
- Failures name their real cause on the OLED (WiFi, network, Cloudflare Access, token, server); never a generic or misleading one
- Over HTTPS, tokens are sent only to a server whose certificate passes: trusted CA, right name, in date. No clock or no CA certificates means no connection, never an unchecked one. Plain `http://` still works
- HTTP 4xx is never retried. A running timer is cleared only when BabyBuddy says `Duration too long`, or when it duplicates a longer one just recorded; any other rejection keeps it
- A press is recorded at most once: after a lost reply, BabyBuddy is checked before anything is sent again; if it cannot be checked, the screen says `Not confirmed`
- A feeding is saved with the button that started it, whichever feeding button stops it (phone-started: the button that stops it)
- With several timers running, the display follows one until it ends, then the newest
- Recovers without being unplugged: an unexpected crash is shown, then the Pico restarts; WiFi scan/join errors are retried
- Works the same after weeks of uptime
- Optional power-bank keepalive pulsed load

## Stack
Raspberry Pi Pico W + MicroPython firmware, host-side pytest with hardware mocks, 3D-printed enclosure (upstream design).

## Constraints & boundaries
- No credentials in git (secrets.json gitignored, template only)
- Upstream attribution/license preserved; fork differences documented in README

## Success criteria
- Host tests green; on-device flash verified and noted; wiring.md matches code pins
