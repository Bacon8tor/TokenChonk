# TokenChonk

![Clawd thinking, typing, running commands, directing mini Clawds, testing, waving for attention and celebrating, fatter each time, until a treadmill slims him down](docs/images/demo.gif)

A desk buddy for Claude Code on an ESP32 Cheap Yellow Display or a round Waveshare screen. He eats tokens and gets chonky:
the pet, Clawd, acts out what Claude is doing and **gets fatter as the context window fills up**. When Claude compacts,
he hits the treadmill and slims down. Works from Windows or Linux over USB, WiFi or Bluetooth.

Inspired by [TamaClaude](https://github.com/thaitop/tamaclaude) by thaitop (macOS, MIT), which had the idea
of a desk pet that mirrors Claude Code. This is separate code and artwork.

Unofficial hobby project, not affiliated with or endorsed by Anthropic. Claude and Clawd are theirs.

## Screenshots

Drawn by the board's firmware, showing demo data. He gets fatter from one to the next, until he works it off.

| | | |
| :---: | :---: | :---: |
| ![Clawd relaxing under a parasol by day, skinny at 5% context](docs/images/idle-day.png)<br>Your turn | ![Clawd with a thought bubble](docs/images/thinking.png)<br>Thinking | ![Clawd reading a book](docs/images/reading.png)<br>Reading |
| ![Clawd typing on a laptop, chubby](docs/images/editing.png)<br>Editing | ![Clawd watching a terminal](docs/images/running.png)<br>Running commands | ![Clawd spinning a globe, chonky](docs/images/browsing.png)<br>Browsing |
| ![Clawd in a hard hat directing four mini Clawds](docs/images/agents.png)<br>Running subagents | ![Clawd waving under a big exclamation mark at sunset](docs/images/needs-you.png)<br>Needs you | ![Clawd celebrating with confetti, about to pop](docs/images/done.png)<br>Done |
| ![Clawd on a treadmill at 98% context](docs/images/compacting.png)<br>Compacting | ![Clawd at a campfire at night, slim again](docs/images/idle-night.png)<br>Your turn, at night | ![Clawd asleep under a big clock](docs/images/napping.png)<br>Napping |
| ![Clawd in a lab coat and glasses next to a bubbling flask](docs/images/testing.png)<br>Running tests | ![A rocket taking off next to Clawd](docs/images/pushing.png)<br>Pushing to git | ![Clawd in a detective hat with a magnifying glass](docs/images/searching.png)<br>Searching |

Moods, the task timer, badges and the game:

| | | |
| :---: | :---: | :---: |
| ![Clawd smiling with a medal on his chest](docs/images/medal.png)<br>Three passing test runs in a row | ![Clawd frowning and steaming](docs/images/grumpy.png)<br>Grumpy after three errors | ![Clawd jumping with hearts around him](docs/images/overjoyed.png)<br>You came back after days away |
| ![Clawd under a parasol, with the text finished 5 min ago](docs/images/timer.png)<br>How long ago the task finished | ![The words Survived 98% context, New badge above Clawd at his laptop](docs/images/badge.png)<br>A new badge | ![A small Clawd with a token, a pizza slice and a bug falling, plus a score and a Close button](docs/images/game.png)<br>Falling tokens |

## Try him without a board

`clawd pet` opens Clawd in a small window that follows your Claude sessions like a board does. It runs the
same firmware, compiled for the browser, so he can be poked and plays the same game. In Edge and Chrome
**Keep on top** floats him above your other windows. On Windows that takes the title bar away too: hover over him to move him by the
strip at the top, unpin or close him, and drag the bottom right corner to change his size. He never answers permission prompts there. It is also
in the Start menu as **Clawd on screen**, and on the control panel. It works with or without a board.

## Set up on Windows

You need a "Cheap Yellow Display", a touchscreen board with an ESP32, from the list under [Boards](#boards),
and a USB cable that carries data. Four have been tested on real hardware: the ESP32-3248S035C (3.5"),
the ESP32-2432S028R (2.8"), the ESP32-2432S024R (2.4") and the Waveshare ESP32-S3-LCD-Driver-Board with a 2.8" round screen.

1. Open `TokenChonk-Setup-<version>.exe`. The app is not signed, so Windows may say it protected your PC:
   choose **More info**, then **Run anyway**, if you trust where you got it.
2. Plug in the board and follow the setup page. It puts Clawd on the board (replacing what was there),
   connects Claude Code, and can put the board on your WiFi.

Everything is included and nothing needs administrator rights. When there is a newer version, a notification
and the control panel say so: click **Update** and it downloads, installs and restarts by itself. Opening a newer installer
works too. If the board needs an update too, the control panel says so. Removing TokenChonk in Windows Settings also takes
its hooks out of Claude. Your TokenChonk settings stay in `.clawd-cyd` in your user folder.

`dist/` is where `python installer/build.py` puts the installer (needs PlatformIO and Inno Setup 6).

## Set up from source, or on Linux

1. **Flash the board** (needs [PlatformIO](https://platformio.org/install/cli)), with it on USB:
   `pio run -d firmware -e cyd35 -t upload`, or `-e round480` for the round Waveshare screens
2. **Install the host tool.**
   Windows: `powershell -ExecutionPolicy Bypass -File setup.ps1`
   Linux: `sh setup.sh`
3. **Connect Claude Code:** `clawd install`, then start a new Claude session.
   On Windows run it from this folder as `.\clawd`.

`clawd install` adds hooks to `~/.claude/settings.json` (your original is kept as
`settings.json.before-clawd`). `clawd uninstall` removes only those hooks.

## Install from a web page

**<https://bacon8tor.github.io/TokenChonk/>** puts the firmware on a board from Chrome or Edge on a computer, and lets you try Clawd first.

`python web/build_site.py` makes `dist/site`, a page that puts the firmware on a board straight from Chrome or
Edge, with nothing to install, and lets people try Clawd first. The folder stands on its own: copy it to any https host,
such as a public repository with GitHub Pages. It links to the releases here for the
Windows program; `--installer dist/TokenChonk-Setup-<version>.exe` puts that on the page itself. To look at it on this computer: `python -m http.server -d dist/site 8000`.

## Control panel

`clawd gui` opens a window with everything in one place: what he is doing, your sessions, badges, hats, sound,
screen, connection, WiFi, weather and Home Assistant. `clawd gui --shortcut` puts an icon on the
desktop (on Linux, in the app menu). It uses Edge or Chrome for a plain window if you have one,
otherwise your normal browser. It works only on this computer, and other websites cannot use it.

You can close the window: Clawd keeps running. On Windows his icon sits next to the clock (Windows 11 may put it
behind the **^** arrow; drag it out to keep it in view). Hover to see what Claude is doing, click to open the control panel, and
right-click for on-screen Clawd or **Quit**. After Quit he comes back with your next Claude session, or when you open TokenChonk.

## Going wireless

Plug the board in by USB once. That pairs it, by giving it a secret key that WiFi and
Bluetooth connections must prove they know.

- **Bluetooth:** nothing more to do. Unplug it and power it from anything.
- **WiFi:** run `clawd wifi` while on USB and enter your 2.4 GHz network details.

It picks USB, then WiFi, then Bluetooth, whichever works. Force one with
`clawd link usb|wifi|ble|auto`. The board takes one Bluetooth computer at a time.

## More than one board

Plug in a second board and it joins the first, each by its own USB, WiFi or Bluetooth connection. Every board follows its own
Claude session: the ones that need you first, then the most recent. With only one session open they all show that one.

- **Pick a session** by swiping on a board, or choose the board and then the session in the control panel. The other board keeps its own.
- **Permission prompts** appear on the board that shows that session. If no board shows it, any of them can answer.
- **Settings** such as sound, hat and weather are shared. Brightness, rotation, WiFi, board type and touch belong to each board: choose it in the
  control panel, or add its name to the command, as in `clawd flip --on 64B2`. `clawd status` lists the names.

## What he does

| Claude is | Clawd |
| --- | --- |
| thinking | thought bubble |
| editing files | types on a laptop |
| running commands | watches a terminal |
| running tests | lab coat, glasses and a bubbling flask |
| pushing to git | launches a rocket |
| reading files | reads a book |
| searching files or the web | detective hat and magnifying glass |
| on the web or using a connector | spins a globe |
| running subagents | hard hat on, directing a crew of mini Clawds, each at his own laptop |
| waiting for you | waves under a big `!`, LED pulses amber |
| finished | jumps with confetti, LED green |
| hit an error | sees stars, LED red |
| compacting | treadmill, dumbbells and skipping rope, shrinking as he goes |
| waiting for your next message | relaxes: parasol, shades and a drink by day, campfire by night |
| idle for 2 minutes | naps under a big clock and the date |

The scenery follows your local time: dawn, day, sunset, then stars and fireflies. Agents still
running after Claude replies keep him at work until they finish.

He has moods too. He wears a medal after three passing test runs in a row, gets grumpy after three errors in a short time,
and is overjoyed when you come back after three days or more.

The screen shows how long the current task has been running, and afterwards how long ago it finished.

When the context jumps he eats what caused it: sandwiches for files read, sushi for the web,
hot dogs for commands, donuts for edits, and pizza for anything over 10k tokens. Then he grows: skinny, fit (15%), chubby (35%),
chonky (55%), ABSOLUTE UNIT (75%), ABOUT TO POP (90%). With several sessions open, the
screen shows one that needs you first (a permission prompt, or a reply that ends with a question), otherwise the most recent.

## Touch

| Do this | To |
| --- | --- |
| tap | poke him |
| swipe left or right | switch between Claude sessions |
| swipe up or down | see all sessions, each with its own Clawd |
| hold for a second | open the menu: rotate, sound, hat, night dimming, lights, and the game |

A session you pick stays up for 3 minutes, unless another one needs you.

**Permission prompts** appear with Deny and Allow. Allow works once, for that one request, and only
after you have scrolled to the end. Prompts too long for the screen can only be denied there. The
normal prompt stays on the computer and either one can answer. Turn it off with `clawd approve off`.

## Extras

- **Sounds** need a small speaker on the board's speaker connector. `clawd sound on|off`,
  `clawd sound volume 1-3`, `clawd sound quiet 22-8` (the default quiet hours) or `quiet off`.
- **Levels:** 10 XP for each finished task that used a tool, 15 for a passing test run. Levels unlock
  hats (2, 3, 4, 6, 8, 10) and scenery (3, 5, 7, 9). `clawd outfit auto|none|beanie|...`.
- **Badges:** 18 of them, such as "100 tests passed", "Survived 98% context" and "Coded past 2 AM". Each gives 25 XP
  and pops up on the screen when you earn it.
  The control panel lists them all, and counts the days in a row with a finished task.
- **Falling tokens:** choose Play in the hold menu and drag Clawd under them for 45 seconds. Tokens give 1, pizza 3, and bugs
  take 3 away. It closes by itself when Claude needs you. It needs touch.
- **Holidays** dress him and the scenery: Christmas, New Year, Valentine's, St Patrick's, Halloween.
- **Weather:** `clawd weather "Your town"`, or `off`. Uses Open-Meteo, which gets the town name once
  and then coordinates rounded to about 10 km.
- **Plan limits:** bars for the 5-hour and weekly limits. The numbers come from Claude Code's status
  line, which `clawd install` adds if you have none. They need a Pro or Max plan and a terminal
  session. If you have your own status line, pipe its input to `python -m clawd_cyd statusline` too.
- **Dimming** at night, waking when he needs you: `clawd dim on|off`.
- **Home Assistant:** `clawd ha setup`, then `clawd ha buttons light.desk switch.fan` (up to four, in
  the hold menu) and `clawd ha alert light.desk` to flash a light when Claude needs you. `clawd ha off`
  forgets it. The token is stored only on the computer, in `~/.clawd-cyd/config.json`.

100% is the point where Claude Code auto-compacts, which on 1M-token models is about 400k
by default. It follows your auto-compact settings. To choose your own number, set `full_at`
in `~/.clawd-cyd/config.json`, then `clawd stop` and `clawd start`.

## Commands

`clawd gui`, `pet`, `status`, `approve`, `sound`, `dim`, `outfit`, `weather`, `ha`, `demo`, `link`, `wifi`, `wifi --off`, `bright 5-255`, `clock 12|24`, `flip`, `poke`, `board`, `calibrate`, `start`,
`stop`, `install`, `uninstall`. The log is `~/.clawd-cyd/daemon.log`.

Run `clawd stop` before flashing, because it holds the serial port.

## What is sent

To the board: project folder name, file name or Claude's short description of the step,
token counts, limits and your daily totals. When Claude asks permission, the command or edit itself is
sent too, encrypted, and your answer comes back signed, so nobody on the network can read the
command or fake an Allow. The rest is not encrypted. WiFi and Bluetooth connections are
authenticated, but someone on your network could read those labels. WiFi
details are only accepted over USB, and are stored unencrypted on the board.

Once a day TokenChonk asks GitHub for the newest version number. That sends nothing about you or your projects, but GitHub
sees your internet address, as with any website. Turn it off in the control panel under **Updates**.

## Boards

There is one firmware for the plain ESP32 boards and one for the round ESP32-S3 screens. Each works out which board it is on when it starts.

| Board | Screen | State |
|---|---|---|
| ESP32-3248S035C | 3.5", 480x320, ST7796 | **tested, works** |
| ESP32-3248S035R | 3.5", 480x320, ST7796 | built, untested |
| ESP32-2432S024R | 2.4", 320x240, ILI9341 | **tested, works** |
| ESP32-2432S024C | 2.4", 320x240, ILI9341 | built, untested |
| ESP32-2432S028R | 2.8", 320x240, ILI9341 | **tested, works** |
| ESP32-2432S028R with two USB ports (v3) | 2.8", 320x240, ST7789 | built, untested |
| Guition JC2432W328C | 2.8", 320x240, ST7789 | built, untested |
| ESP32-2432S032C, R | 3.2", 320x240, ST7789 | built, untested |
| Waveshare ESP32-S3-LCD-Driver-Board, no touch | 2.8" round, 480x480, ST7701 | **tested, works** (over USB) |
| Waveshare ESP32-S3-LCD-Driver-Board, with touch | 2.8" round, 480x480, ST7701 | built, untested |
| Waveshare ESP32-S3-LCD-Driver-Board, with or without touch | 2.1" round, 480x480, ST7701 | built, untested |

Other boards with an ESP32-S3 or C3 (most 4.3" and larger ones) do not work yet.

- **Blank or wrong picture?** Choose the board on the setup page or in the control panel, or run
  `clawd board` to see the names and `clawd board NAME` to choose. The 3.2" is the most likely to need it.
  For wrong colors or a mirrored picture add `--invert`, `--swap-colors` or `--mirror`. `clawd board auto`
  undoes the choice. This needs USB.
- **No touch?** The round screens are sold without it too. Then he shows everything, but permission prompts are
  answered on the computer, and there is no menu or swiping. Without touch a round screen is taken for the 2.8";
  for a 2.1" run `clawd board ROUND21`. The driver board has no light or speaker that TokenChonk uses.
- **Touch:** every board except the 3248S035C asks you to tap five crosses the first time. Until that is done
  it ignores touches and shows permission prompts without buttons. `clawd calibrate` starts it again.

## Tests

`cd host && python -m pytest`. `node web/shots.js` draws scenes without a board (see the top of the file). `tools/board.py` sends states straight to the board and saves
screenshots of its frame buffer. The `cyd35-test` firmware also accepts fake touches for testing; never
leave it on a board, because those touches can press Allow.
