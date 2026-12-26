# TokenChonk: notes for Claude

The project is TokenChonk. The pet is Clawd, and the command, Python package (`clawd-cyd`), settings
folder (`~/.clawd-cyd`) and Bluetooth name (`Clawd-XXXX`) keep that name so installs keep working.

Desk buddy for Claude Code on an ESP32-3248S035C (3.5" CYD). README.md is the user guide; this file
is what the code does not tell you.

## State (25 Dec 2026)

- Firmware 1.2.0 and host 1.3.0. All planned features are built.
- Confirmed on the real board: USB, Bluetooth, touch, the drawing.
- Not yet tried for real: a genuine Claude permission prompt answered from the screen, the speaker,
  a live Home Assistant, WiFi on a real network, the resistive 3248S035R, Linux with the board attached.
- Plan limit bars need Claude Code in a terminal: the desktop app was not seen running the status line.

## Layout

- `firmware/src`: `main.cpp` (HUD, touch, protocol), `creature` (Clawd), `scenery` (background),
  `screens` (prompt, overview, menu), `links` (USB, WiFi, BLE, pairing), `secure`, `sound`.
- `host/clawd_cyd`: `daemon.py` (hooks over HTTP on 127.0.0.1:47800, drives the board), `sessions.py`
  (hook events to one state), `context.py` (fatness), `prompts.py` and `secure.py` (permission prompts),
  `stats.py`, `outside.py` (weather, Home Assistant), `cli.py`, `panel.html` (control panel, no build step).
- The panel talks to `/ui/*`, which needs the per-run token in the page and our own Origin. Every other
  path refuses any Origin. Never return `ha_token` or `key`, and never let the panel answer permission prompts.
- `flash.py` writes the bundled firmware with esptool, only in installer builds: `clawd_cyd/firmware/` does not
  exist in the source, so a source install says it has none. The setup page is in `panel.html` too.
- `installer/`: `build.py` makes `dist/TokenChonk-Setup-*.exe` from Python's embeddable package and Inno Setup.
  esptool is GPL, so keep it a separate program (`python -m esptool`), never imported.
- `secure.py` and `secure.cpp` must match byte for byte.

## Working on it

- Tests: `cd host && python -m pytest`. Build: `pio run -d firmware -e cyd35`.
- Run `clawd stop` before flashing or using `tools/board.py`: the daemon holds the serial port.
- After host edits run `setup.ps1` or `setup.sh` again (it installs a copy), then stop and start.
- `cyd35-test` accepts fake touches for automated page tests. Always flash `cyd35` afterwards.
- Pairing is per computer: a new computer has its own key and must connect by USB once, which
  replaces the previous computer's key on the board.

- Test an installer with `USERPROFILE` set to an empty folder and `/VERYSILENT /DIR=...`, after `clawd stop`.
  Otherwise it takes over the real hooks and settings.

## Traps

- LovyanGFX anti-aliased lines crash on 4-bit paletted sprites. Use plain rectangles.
- The panel cannot be read back; screenshots come from the sprite buffers.
- `BG`, `PANEL`, `FLOOR` and `GREEN` are recoloured per 10-row band on the stage. Use other colours for UI.
- Compare times with `elapsed()`: a timestamp can be newer than the loop's `now`.
- A line to the board must stay under 600 bytes.
- Never send commands or file contents except inside a sealed permission prompt, and never offer Allow
  for a prompt that was cut short.
