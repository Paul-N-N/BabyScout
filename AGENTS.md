# Agent instructions — baby-scout (private fork)

Hardened fork of the upstream BabyScout Pico W baby-tracking keypad: more buttons, EC11 encoder, OLED display, reliability fixes. Upstream attribution stays intact; this fork's changes are documented in README differences.

## Commands
- Host tests: `python3 -m pytest tests/ -q` (firmware runs on Pico W/MicroPython; tests mock hardware)
- Deploy: flash via serial (see README Setup) — hardware step, ask-first territory

## Testing
Built-in exceptions cannot take attributes on MicroPython (`e.code = 400` fails), and `ticks_diff()` is only valid for ~6 days; CPython tests do not show either.
Do not use `mpremote mount` to try code on the device: an interrupted run froze it until it was unplugged.
`lib/https.py` relies on `requests` importing `tls` on every call. After a MicroPython upgrade, check on the device that a bad certificate (e.g. `expired.badssl.com`) is still refused.
Host pytest suite must pass; on-device verification is manual (document in commit/PR what was flashed and observed).

## Project structure
- `main.py` (entry point, crash restart), `app.py` (the app), `lib/`, `picoconnection/` — device code (MicroPython); `tests/` — host-side tests, incl. whole-app tests on a simulated Pico (`tests/sim.py`)
- `wiring.md` — pinout/diagram source of truth; `README.md` — fork differences + setup
- `secrets.example.json` — config template (real secrets.json is gitignored)

## Code style
Match upstream code style; keep hardware constants in one config place; every wiring change updates `wiring.md` in the same commit. Conventional commits for all fork work (hook + CI enforce).

## Git workflow & boundaries (harness)

- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/)
  `type(scope): imperative summary` — types: `feat fix docs style refactor
  perf test build ci chore revert`. Enable the gate once per clone:
  `git config core.hooksPath .githooks`. CI (`commit-check` workflow)
  re-validates every PR/push range; merge commits are exempt.
- Fork of MikeSchapp/BabyScout: keep upstream history/attribution; rebase onto upstream deliberately, never rewrite upstream commits.
- **Specs before code:** behavioural changes update the spec first
  (see `SPEC.md`); implementation follows in small, reviewable commits.

### ✅ Always
- Run the repo's tests/build before declaring done; keep diffs scoped to one concern
- Update docs/spec in the same change when behaviour changes

### ⚠️ Ask first
- New dependencies, CI changes, schema or infrastructure changes, force-pushes
- Pin reassignments or power-path changes (bench safety), upstream rebases

### 🚫 Never
- Commit secrets, tokens, real `.env` values, or personal data
- Commit `secrets.json`, Wi-Fi/BabyBuddy credentials, or device-specific endpoints
- Flash firmware to the physical device without explicit go-ahead
- Edit generated/vendor directories by hand
- Delete or skip a failing test to make CI pass
