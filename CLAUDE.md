# TokenChonk: notes for Claude

The project is TokenChonk. The pet is Clawd, and the command, Python package (`clawd-cyd`), settings
folder (`~/.clawd-cyd`) and Bluetooth name (`Clawd-XXXX`) keep that name so installs keep working.

Desk buddy for Claude Code on ESP32 "Cheap Yellow Display" boards (2.4" to 3.5", plain ESP32 only). README.md is the user guide; this file
is what the code does not tell you.

## State (26 Dec 2026)

- Firmware 1.3.0 and host 1.4.0. All planned features are built. ESP32-S3 boards (4.3" and up) are a later step.
- Confirmed on a real 3248S035C with firmware 1.3.0: detection, USB, touch, the drawing, Allow and Deny on a test
  prompt. Bluetooth was confirmed with 1.2.0 only. Host 1.4.0 runs with it, from the installer.
- The 320x240 pages and the calibration have only run in a PC simulation.
- Built, never tried on hardware: 3248S035R, 2432S024 C/R, 2432S028R, 2432S028R v3, JC2432W328C, 2432S032 C/R.
  Do not call any of them working until someone ran it on one. README has the same table.
- Not yet tried for real: a genuine Claude permission prompt answered from the screen, the speaker,
  a live Home Assistant, WiFi on a real network, Linux with the board attached.
- Plan limit bars need Claude Code in a terminal: the desktop app was not seen running the status line.

## Layout

- `firmware/src`: `main.cpp` (HUD, touch, protocol), `creature` (Clawd), `scenery` (background),
  `screens` (prompt, overview, menu), `display` (board table and detection), `layout` (sizes for 480x320 and
  320x240), `touch` (reading and the five-cross calibration), `links` (USB, WiFi, BLE, pairing), `secure`, `sound`.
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
- `cyd35` is the one build for every board; the name is historic. `TEST320` as board name (`{"t":"board"}`, test
  build only) shows the 320x240 pages on a 3.5" board. Set it back to "" afterwards.
- `cyd35-test` accepts fake touches for automated page tests. Always flash `cyd35` afterwards.
- Pairing is per computer: a new computer has its own key and must connect by USB once, which
  replaces the previous computer's key on the board.

- Test an installer with `USERPROFILE` set to an empty folder and `/VERYSILENT /DIR=...`, after `clawd stop`.
  Otherwise it takes over the real hooks and settings.

## Traps

- The 3.5" does not connect the panel's read line, so no answer means 3248S035. A 3.2" that does not answer
  either is taken for one too; `clawd board 2432S032` fixes that.
- Touch counts only when `touch::trusted()`: the 3248S035C, or a board that was calibrated. Otherwise the prompt has
  no buttons. Add a board to the trusted ones only after Deny and Allow were pressed on a real one.
- Size and place things with `ui::` (`P` for cells, `S` for 480-wide pixels), never with raw 480x320 numbers.
- Board names are in `display.cpp` and `config.py`; a test compares them.
- LovyanGFX anti-aliased lines crash on 4-bit paletted sprites. Use plain rectangles.
- The panel cannot be read back; screenshots come from the sprite buffers.
- `BG`, `PANEL`, `FLOOR` and `GREEN` are recoloured per 10-row band on the stage. Use other colours for UI.
- Compare times with `elapsed()`: a timestamp can be newer than the loop's `now`.
- A line to the board must stay under 600 bytes.
- Never send commands or file contents except inside a sealed permission prompt, and never offer Allow
  for a prompt that was cut short.
