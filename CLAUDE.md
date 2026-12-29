# TokenChonk: notes for Claude

The project is TokenChonk. The pet is Clawd, and the command, Python package (`clawd-cyd`), settings
folder (`~/.clawd-cyd`) and Bluetooth name (`Clawd-XXXX`) keep that name so installs keep working.

Desk buddy for Claude Code on ESP32 "Cheap Yellow Display" boards (2.4" to 3.5", plain ESP32)
and round 480x480 Waveshare screens (ESP32-S3). README.md is the user guide; this file
is what the code does not tell you.

## State (28 Dec 2026)

- Source: firmware 1.5.0 and host 1.9.0. Released: host 1.9.0 with firmware 1.5.0, and earlier ones. Other ESP32-S3 boards (4.3" and up) are a later step.
- Confirmed on a real Waveshare ESP32-S3-LCD-Driver-Board with the 2.8" round screen without touch (ROUND28):
  detection, picture, colours, USB, being flashed by `flash.py`. Not tried on it: WiFi, Bluetooth.
- Confirmed on a real 3248S035C with firmware 1.4.0 and host 1.5.0: being flashed by `flash.py`, detection, USB,
  WiFi on a real network (briefly), touch, the drawing, Allow and Deny on a test prompt. Bluetooth was confirmed with 1.2.0 only.
- Confirmed on that 3248S035C with firmware 1.5.0: USB, WiFi, and the drawing of the test, push, search, mood, timer and badge screens.
  Not tried on a board: the falling tokens game by touch.
- Reported working by the owner on a real 2432S024R and 2432S028R (28 Dec): flashing, the picture, and touch with the five-cross calibration.
  The web page (`web/`) flashed at least one of them. Not reported on either: Allow and Deny, WiFi.
- On 26 Dec the 3248S035C did not enter flashing mode from the reset lines (it kept booting normally); holding BOOT worked.
- Built, never tried on hardware: the round 2.1" (ROUND21), any round screen with touch, 3248S035R, 2432S024C, 2432S028R v3, JC2432W328C, 2432S032 C/R.
  Do not call any of them working until someone ran it on one. README has the same table.
- Two boards at once: seen on real ones with host 1.9.0, a ROUND28 on USB (firmware 1.4.0) with the 3248S035C on WiFi (1.5.0), and reported working by the owner.
  Not tried: two on Bluetooth, or more than two.
- Not yet tried for real: a genuine Claude permission prompt answered from the screen, the speaker,
  a live Home Assistant, Linux with the board attached.
- Plan limit bars need Claude Code in a terminal: the desktop app was not seen running the status line.

## Layout

- `firmware/src`: `main.cpp` (HUD, touch, protocol), `creature` (Clawd), `scenery` (background),
  `screens` (prompt, overview, menu), `display` (board table and detection), `display_s3` (the same for the
  round ESP32-S3 screens), `layout` (sizes for 480x320, 320x240 and round 480x480), `touch` (reading and the five-cross calibration), `links` (USB, WiFi, BLE, pairing), `secure`, `sound`.
- `host/clawd_cyd`: `daemon.py` (hooks over HTTP on 127.0.0.1:47800, drives the board), `sessions.py`
  (hook events to one state), `context.py` (fatness), `prompts.py` and `secure.py` (permission prompts),
  `stats.py`, `outside.py` (weather, Home Assistant), `cli.py`, `panel.html` (control panel, no build step).
- The panel talks to `/ui/*`, which needs the per-run token in the page and our own Origin. Every other
  path refuses any Origin. Never return `ha_token` or `key`, and never let the panel answer permission prompts.
- `boards.py` finds and keeps every connected board (USB, WiFi, Bluetooth at once); `find_boards()` in `daemon.py` is the only place that opens serial ports.
  `Tracker.share()` gives each board its own session. Known boards are in `boards` in the settings, by id; all of them have this computer's one key.
  A prompt can only be answered from the board it is shown on. A serial device that does not answer (a 3D printer) is left alone after three tries.
- `flash.py` asks the board for its chip, then writes the bundled firmware for it (`firmware/`, or `firmware/s3/`) with esptool, only in installer builds: `clawd_cyd/firmware/` does not
  exist in the source, so a source install says it has none. The setup page is in `panel.html` too.
- `tray.py` is the Windows tray icon: ctypes only, on its own thread inside the daemon. Closing the panel never stopped the daemon; the icon shows that it runs.
  It also draws the icon that `installer/build.py` uses.
- `floating.py` makes on-screen Clawd frameless and on top on Windows, from outside the browser: it takes the frame style off the Edge or Chrome window and
  cuts the rest away with a window region. `DWMWA_SYSTEMBACKDROP_TYPE` must be off too, or Windows 11 leaves a pane. It finds the window by the title of `pet.html`.
- `updates.py` offers the newest GitHub release and, in installer copies, runs its setup file with `/SILENT` after a click. It needs the release tag `vX.Y.Z` with
  `TokenChonk-Setup-X.Y.Z.zip` holding the `.exe` of the same name, so keep publishing them that way. It checks the SHA-256 GitHub lists. Never let it install without a click.
  To test it, build with `/DName=... /DPet=... /DId=...` in `tokenchonk.iss`, so the test copy leaves the real one alone.
- `badges.py` has the badge names and rules; `stats.py` counts and gives XP. Task times go to the board as local seconds (`daemon.local_times`).
- `web/build_wasm.py` compiles the real firmware to `host/clawd_cyd/clawd.wasm` (needs `pip install ziglang==0.17.1`), with stand-ins for the board in `web/sim`.
  `clawd.js` runs it, in `pet.html` (`/pet`), the panel and the flashing site. Run it after every firmware change; a test compares only the version.
  It has no key, so it cannot show permission prompts. Taps from it pass the `PET_TAPS` list in `daemon.py`; never add `answer`.
- `web/build_site.py` makes `dist/site`, the page that flashes from a browser, with ESP Web Tools. Its board list comes from the README table.
  The live copy is the `gh-pages` branch (https://bacon8tor.github.io/TokenChonk/); it holds only that folder, so build and push it again after a firmware release.
- `installer/`: `build.py` makes `dist/TokenChonk-Setup-*.exe` from Python's embeddable package and Inno Setup.
  esptool is GPL, so keep it a separate program (`python -m esptool`), never imported.
- `secure.py` and `secure.cpp` must match byte for byte.

## Working on it

- Tests: `cd host && python -m pytest`. Build: `pio run -d firmware -e cyd35`.
- Look at firmware drawing without a board: `node web/shots.js OUTDIR wide|small|round < scenes.jsonl`.
- Run `clawd stop` before flashing or using `tools/board.py`: the daemon holds the serial port.
- After host edits run `setup.ps1` or `setup.sh` again (it installs a copy), then stop and start.
- `cyd35` is the one build for every plain ESP32 board; the name is historic. `round480` is the ESP32-S3 one. `TEST320` as board name (`{"t":"board"}`, test
  build only) shows the 320x240 pages on a 3.5" board. Set it back to "" afterwards.
- `cyd35-test` and `round480-test` accept fake touches for automated page tests. Always flash the normal one afterwards.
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
- Round panel (ST7701): sync signals idle high, commands before the picture starts, chip select released after each
  byte; otherwise it stays white. 12 MHz flickers, 17 does not. The 2.8" needs 2-dot inversion (C2 = 01), not Waveshare's
  07, or dark greys show coloured lines. It never answers reads.
- Without a touch chip `Touch::NONE`: never calibrated, never trusted, so no prompt buttons.
- GPIO 26 to 37 are flash and PSRAM on the ESP32-S3: LED, speaker and light sensor code is under `HAS_LED_SOUND_LDR`.
- Board names are in `display.cpp`, `display_s3.cpp` and `config.py`; a test compares them.
- LovyanGFX anti-aliased lines crash on 4-bit paletted sprites. Use plain rectangles.
- The panel cannot be read back; screenshots come from the sprite buffers.
- `BG`, `PANEL`, `FLOOR` and `GREEN` are recoloured per 10-row band on the stage. Use other colours for UI.
- Compare times with `elapsed()`: a timestamp can be newer than the loop's `now`.
- A line to the board must stay under 600 bytes.
- Never send commands or file contents except inside a sealed permission prompt, and never offer Allow
  for a prompt that was cut short.
