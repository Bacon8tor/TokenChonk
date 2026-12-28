"""Background process: takes hook events over local HTTP, drives the board."""
import asyncio
import json
import logging
import hmac
import logging.handlers
import os
import secrets
import shutil
import sys
import time
from pathlib import Path

from . import __version__, badges, config, demo, flash, floating, links, outside, prompts, secure, stats, tray, updates
from .sessions import WORKING, Tracker

log = logging.getLogger("clawd")
HEARTBEAT = 5
USB_RECHECK = 20
ASK_SECS = 280  # just under the hook's own 300 second limit
WEATHER_SECS = 20 * 60
UPDATE_SECS = 24 * 3600
BOARD_COMMANDS = ("flip", "poke", "bright", "wifi", "cal", "board")
SETTABLE = {"approve": bool, "sound": bool, "volume": int, "quiet": str, "dim": bool, "outfit": str, "place": dict,
            "ha_url": str, "ha_token": str, "ha_buttons": list, "ha_alert": str, "clock24": bool, "updates": bool}


def claude_settings() -> dict:
    try:
        return json.loads((Path.home() / ".claude" / "settings.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def local_seconds() -> int:
    """Wall-clock time as if it were UTC, so the board needs no time zone data."""
    now = time.time()
    return int(now + time.localtime(now).tm_gmtoff)


HERE = Path(__file__).parent
PAGES = {"/": "panel.html", "/pet": "pet.html"}
FILES = {"/clawd.js": "text/javascript; charset=utf-8", "/clawd.wasm": "application/wasm"}
PET_TAPS = ("view", "score", "sound", "dim", "outfit")  # never an answer to a permission prompt


def local_times(snap: dict) -> dict:
    """The board only knows local time."""
    off = local_seconds() - int(time.time())
    return {**snap, **{k: snap[k] + off for k in ("b", "z") if snap.get(k)}}


class Daemon:
    def __init__(self, cfg: dict, port=config.PORT, icon=False, updates=False):
        self.icon = icon  # show one next to the Windows clock
        self.look = updates  # look for new versions now and then
        self.tray: tray.Tray | None = None
        self.release: dict = {}  # the newest one, if it is newer than this
        self.looked = -1e9
        self.update = {"on": False, "pct": 0, "error": ""}
        self.update_job: asyncio.Task | None = None
        self.cfg, self.port = cfg, port
        self.stats = stats.Stats()
        self.tracker = Tracker(settings=claude_settings, full_override=cfg["full_at"], stats=self.stats)
        self.asks: dict[str, dict] = {}  # waiting permission prompts, oldest first
        self.shown = ""  # the one on the board now
        self.sent: dict[str, dict] = {}  # extras the board already has
        self.limits: list = []
        self.sky = (0, "")
        self.jobs: set = set()
        self.token = secrets.token_urlsafe(24)  # proves a request comes from our own page
        self.demo_job: asyncio.Task | None = None
        self.alerted: set = set()
        self.link: links.Link | None = None
        self.error = ""
        self.wake = asyncio.Event()
        self.stop = asyncio.Event()
        self.relink = False
        self.override: dict | None = None  # demo frames
        self.lock = asyncio.Lock()
        self.flash = {"on": False, "pct": 0, "error": ""}
        self.flash_job: asyncio.Task | None = None
        self.parked = asyncio.Event()  # the serial port is free for flashing
        self.usb_error = ""  # why the cable did not work, known before WiFi and Bluetooth are tried
        self.ports: list = []
        self.driver = (-1e9, "")
        self.read_at = -1e9

    # ---- local HTTP -------------------------------------------------------
    async def serve(self, reader, writer):
        status, body, extra, kind = 400, {}, "", ""
        try:
            head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)).decode("latin1")
            first, *rest = head.split("\r\n")
            method, path, _ = first.split(" ", 2)
            headers = {k.strip().lower(): v.strip() for k, v in (h.split(":", 1) for h in rest if ":" in h)}
            length = int(headers.get("content-length") or 0)
            raw = await asyncio.wait_for(reader.readexactly(length), 5) if 0 < length <= 32 << 20 else b""
            host = headers.get("host", "").rsplit(":", 1)[0]
            # Web pages can reach localhost too: turn away anything browser-shaped.
            if host not in ("127.0.0.1", "localhost"):
                status = 403
            elif path in PAGES and method == "GET":
                status, body, extra = self.page(PAGES[path])
                if path == "/" and self.look and self.cfg["updates"] and time.monotonic() - self.looked > 3600:
                    self.background_task(self.find_update())
            elif path in FILES and method == "GET":
                status, body, kind = 200, (HERE / path[1:]).read_bytes(), FILES[path]
                extra = "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nCross-Origin-Resource-Policy: same-origin\r\n"
            elif path.startswith("/ui/"):
                if headers.get("origin", f"http://{headers['host']}") != f"http://{headers['host']}" or not hmac.compare_digest(
                        headers.get("x-clawd", "").encode(), self.token.encode()):
                    status = 403
                else:
                    msg = json.loads(raw) if raw else {}
                    status, body = await self.panel(method, path[3:], msg) if isinstance(msg, dict) else (400, {})
            elif "origin" in headers:
                status = 403
            else:
                msg = json.loads(raw) if raw else {}
                if path == "/hook" and isinstance(msg, dict) and msg.get("hook_event_name") == "PermissionRequest":
                    status, body = 200, await self.permission(msg, reader)
                else:
                    status, body = await self.route(method, path, msg)
        except (ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        except (links.LinkError, outside.OutsideError) as e:
            status, body = 503, {"error": str(e)}
        except OSError:
            return writer.close()
        # Claude Code reads the reply to a hook as hook output, so it must stay empty.
        kind = kind or ("text/html; charset=utf-8" if isinstance(body, str) else "application/json")
        out = body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body).encode() if body else b""
        try:
            writer.write(f"HTTP/1.1 {status} X\r\nContent-Type: {kind}\r\n{extra}Content-Length: {len(out)}\r\n"
                         "Connection: close\r\n\r\n".encode() + out)
            await writer.drain()
        except OSError:
            pass
        writer.close()

    # ---- control panel ----------------------------------------------------
    def page(self, name):
        """Other sites cannot read this page (no CORS), frame it, or run scripts in it."""
        nonce = secrets.token_urlsafe(16)
        html = (HERE / name).read_text("utf-8")
        csp = (f"default-src 'none'; script-src 'nonce-{nonce}' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; "
               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        head = (f"Content-Security-Policy: {csp}\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\n"
                "X-Content-Type-Options: nosniff\r\nCache-Control: no-store\r\n")
        return 200, html.replace("%NONCE%", nonce).replace("%TOKEN%", self.token), head

    async def panel(self, method, path, body):
        if method == "GET" and path == "/pet":
            return 200, {"lines": await self.pet()}
        if method == "GET" and path == "/state":
            from . import cli
            c = self.cfg
            try:
                hooks = claude_settings().get("hooks") or {}
                hooked = cli.without_ours(hooks) != hooks
            except (AttributeError, TypeError):
                hooked = False
            return 200, {"pet": await self.pet(), **(await self.route("GET", "/status", {}))[1], "hooked": hooked, "demo": self.override is not None,
                         "unlocks": stats.UNLOCKS, "badges": [[n, how, k in self.stats.d["badges"]] for k, (n, how) in badges.BADGES.items()], "ha": {"url": c["ha_url"], "on": bool(c["ha_token"]), "buttons": c["ha_buttons"],
                                                          "alert": c["ha_alert"]},
                         "set": {**{k: c[k] for k in ("approve", "sound", "volume", "quiet", "dim", "bright", "outfit", "clock24")},
                                 **{k: v for k, v in (self.link.hello if self.link else {}).items() if k == "bright"}},  # each board has its own
                         "unit": c["place"].get("unit", ""), "setup": c["setup"], "tray": self.icon,
                         "update": {**self.update, "have": __version__, "new": self.release.get("version", ""), "can": updates.installed(), "auto": c["updates"],
                                    "later": c["update_later"] == self.release.get("version"), "notes": updates.SITE}}
        if method == "GET" and path == "/setup":
            return 200, await self.setup_state()
        if method != "POST":
            return 404, {"error": "not found"}
        if path == "/setup":
            self.change({"setup": bool(body.get("done"))})
            return 200, {"ok": True}
        if path == "/update":
            if body.get("do") == "check":
                await self.find_update()
                return (503, {"error": self.update["error"]}) if self.update["error"] else (200, {"new": self.release.get("version", "")})
            if body.get("do") == "later":
                self.change({"update_later": self.release.get("version", "")})
                return 200, {"ok": True}
            return self.start_update() if body.get("do") == "install" else (400, {"error": "unknown"})
        if path == "/flash":
            return self.start_flash(body)
        if path == "/config":
            if any(k.startswith("ha_") or k == "place" for k in body):  # these have their own, checked, ways in
                return 400, {"error": "unknown setting"}
            return await self.route("POST", path, body)
        if path in ("/board", "/link"):
            return await self.route("POST", path, body)
        if path == "/hello":
            return await self.route("GET", path, {})
        if path == "/pet":
            tap = str(body.get("tap") or "")
            if tap.split(" ")[0] not in PET_TAPS:
                return 400, {"error": "not from here"}
            self.on_event(tap)
            return 200, {"ok": True}
        if path == "/window":  # on-screen Clawd's own window
            what = body.get("do")
            if what in ("open", "panel"):
                from . import cli
                await asyncio.to_thread(cli.open_pet if what == "open" else cli.open_panel)
                return 200, {"ok": True}
            page = body.get("page")
            if what not in ("state", "pin", "unpin", "fit", "move", "size", "close") or page is not None and not (
                    isinstance(page, list) and len(page) == 2 and all(type(n) is int and 0 < n < 20000 for n in page)):
                return 400, {"error": "unknown"}
            return 200, await asyncio.to_thread(floating.do, what, page)
        if path == "/view":
            self.on_event("view " + (str(body.get("id") or "") or "auto"))
            return 200, {"ok": True}
        if path == "/demo":
            if self.demo_job and not self.demo_job.done():
                self.demo_job.cancel()
            else:
                self.demo_job = asyncio.create_task(self.play_demo())
            return 200, {"ok": True}
        if path == "/weather":
            name = str(body.get("place") or "").strip()
            place = await asyncio.to_thread(outside.find_place, name) if name else {}
            if place and body.get("unit") in ("c", "f"):
                place["unit"] = body["unit"]
            self.change({"place": place})
            return 200, {"name": place.get("name", "")}
        if path == "/hooks":
            from . import cli
            try:
                on = bool(body.get("on"))
                cli.edit_settings(cli.with_ours if on else cli.without_ours, on)
            except SystemExit as e:
                return 400, {"error": str(e)}
            return 200, {"ok": True}
        if path == "/ha":
            return await self.panel_ha(body)
        return 404, {"error": "not found"}

    async def pet(self) -> list:
        """What a board would be sent, for the Clawd in the browser. No permission prompts, and no lights to switch."""
        if not self.link and time.monotonic() - self.read_at > 2:  # with a board, drive() does this
            self.read_at = time.monotonic()
            await asyncio.to_thread(self.tracker.refresh_usage)
        return [{**self.info(), "hb": []}, {"t": "list", "v": self.tracker.listing()}, {**self.snap(), "w": local_seconds()}]

    def snap(self) -> dict:
        return local_times({**(self.override or self.tracker.snapshot()), "h": self.cfg["clock24"]})

    async def setup_state(self) -> dict:
        ports = await asyncio.to_thread(flash.ports)
        if ports != self.ports and not self.link:  # something was plugged in or out: look again now
            self.ports, self.usb_error = ports, ""
            self.wake.set()
        now = time.monotonic()
        if not ports and not self.link and now - self.driver[0] > 15:
            self.driver = (now, self.driver[1])
            self.driver = (now, await asyncio.to_thread(flash.missing_driver))
        return {"ports": ports, "port": getattr(self.link, "port", ""), "driver": "" if ports else self.driver[1], "usb_error": self.usb_error,
                "fw": await asyncio.to_thread(flash.version), "flash": self.flash, "boards": config.boards_for(self.link.hello if self.link else {}),
                "claude": bool(shutil.which("claude")) or (Path.home() / ".claude").exists()}

    def start_flash(self, body):
        port = body.get("port")
        if not flash.version():
            return 400, {"error": "this copy has no firmware in it; use the Windows installer, or see the README"}
        if port not in [p["port"] for p in flash.ports()]:
            return 400, {"error": "that board is no longer plugged in"}
        if self.flash["on"]:
            return 409, {"error": "already writing to the board"}
        if self.update["on"]:
            return 409, {"error": "TokenChonk is being updated; wait a moment"}
        self.flash = {"on": True, "pct": 0, "error": ""}
        self.parked.clear()
        self.wake.set()
        self.flash_job = asyncio.create_task(self.flash_board(port))
        return 200, {"ok": True}

    async def flash_board(self, port):
        error = ""
        try:
            await asyncio.wait_for(self.parked.wait(), 60)
            log.info("writing firmware %s to %s", flash.version(), port)
            await flash.write(port, lambda pct: self.flash.update(pct=pct))
            log.info("firmware written")
        except (flash.FlashError, OSError) as e:
            error = str(e)
        except asyncio.TimeoutError:
            error = "the board is busy; try again"
        finally:
            self.usb_error = ""
            self.flash = {"on": False, "pct": 0 if error else 100, "error": error}
            self.wake.set()

    # ---- new versions -----------------------------------------------------
    async def find_update(self):
        if self.update["on"]:
            return
        self.looked, self.update["error"] = time.monotonic(), ""
        try:
            got = await asyncio.to_thread(updates.latest)
        except updates.UpdateError as e:
            log.info("looking for updates: %s", e)
            self.update["error"] = str(e)
            return
        self.release = got if updates.newer(got["version"]) else {}
        if self.tray:
            self.tray.update = self.release.get("version", "") if updates.installed() else ""
        if self.release and self.tray and self.cfg["update_told"] != got["version"]:
            self.change({"update_told": got["version"]})
            self.tray.tell(f"TokenChonk {got['version']} is ready", "Click here to see it in the control panel.")

    async def watch_updates(self):
        await asyncio.sleep(5)  # the network and the icon may not be there yet
        await asyncio.to_thread(updates.clean)
        while True:
            if self.cfg["updates"] and time.monotonic() - self.looked > UPDATE_SECS:
                await self.find_update()
                if self.update["error"]:
                    self.looked = time.monotonic() - UPDATE_SECS + 1800  # offline: try again in half an hour
            await asyncio.sleep(60)

    def start_update(self):
        if not self.release or not updates.installed():
            return 400, {"error": "there is no update to install"}
        if self.flash["on"]:
            return 409, {"error": "the board is being written; wait until that is done"}
        if self.update["on"]:
            return 409, {"error": "already updating"}
        self.update = {"on": True, "pct": 0, "error": ""}
        self.update_job = asyncio.create_task(self.install_update())
        return 200, {"ok": True}

    async def install_update(self):
        def progress(pct):
            if self.stop.is_set():
                raise updates.UpdateError("stopped")
            self.update["pct"] = pct
        error = ""
        try:
            setup = await asyncio.to_thread(updates.download, self.release, progress)
            self.update["pct"] = 100
            log.info("starting %s", setup.name)
            p = updates.launch(setup)
            while p.poll() is None:  # it stops this program first, so normally this never ends
                await asyncio.sleep(1)
            error = f"setup did not finish (code {p.returncode}); get the new version from GitHub"
        except updates.UpdateError as e:
            error = str(e)
        except OSError as e:
            error = f"the setup file could not be started: {e.strerror}"
        log.warning("update: %s", error)
        self.update = {"on": False, "pct": 0, "error": error}

    async def panel_ha(self, body):
        """setup: address and token. save: chosen buttons and alert light. Always answers with what can be chosen."""
        if body.get("off"):
            self.change({"ha_url": "", "ha_token": "", "ha_buttons": [], "ha_alert": ""})
            return 200, {"ok": True}
        url, token = str(body.get("url") or "").strip() or self.cfg["ha_url"], str(body.get("token") or "").strip()
        if not token and url == self.cfg["ha_url"]:  # never send the saved token to a new address
            token = self.cfg["ha_token"]
        if not url.startswith(("http://", "https://")) or not token or not (url + token).isprintable():
            return 400, {"error": "give the full address, starting with http, and an access token"}
        try:
            names = await asyncio.to_thread(outside.ha_names, url, token)
        except ValueError as e:
            raise outside.OutsideError(str(e)) from None
        new = {"ha_url": url, "ha_token": token}
        if "buttons" in body:
            ids, alert = [i for i in body["buttons"] or [] if i in names][:4], body.get("alert") or ""
            new["ha_buttons"] = [{"id": i, "name": names[i]} for i in ids]
            new["ha_alert"] = alert if alert in names and alert.startswith("light.") else ""
        self.change(new)
        self.wake.set()
        return 200, {"names": names}

    async def play_demo(self):
        try:
            for step in demo.STEPS:
                self.override = demo.frame(*step)
                self.wake.set()
                await asyncio.sleep(4)
        finally:
            self.override = None
            self.wake.set()

    async def permission(self, e: dict, reader) -> dict:
        """Hold the hook open while the prompt is on the screen. An empty reply leaves the decision
        to the prompt on the computer, which can be answered the whole time."""
        self.tracker.handle(e)
        self.wake.set()
        tool, sid = str(e.get("tool_name") or ""), str(e.get("session_id") or "")
        if not self.cfg["approve"] or not (self.link and self.link.rich) or not tool or tool in prompts.NOT_YES_NO:
            return {}
        ident, answer = secure.new_id(), asyncio.get_running_loop().create_future()
        s = self.tracker.sessions.get(sid)
        inp = e.get("tool_input") or {}
        self.asks[ident] = {"answer": answer, "session": sid, "call": (tool, inp),
                            "text": prompts.build(tool, s.project if s else "", inp)}
        gone = asyncio.create_task(reader.read(1))  # ends when Claude Code stops waiting
        try:
            await asyncio.wait({answer, gone}, timeout=ASK_SECS, return_when=asyncio.FIRST_COMPLETED)
        finally:
            gone.cancel()
            self.asks.pop(ident, None)
            self.wake.set()
        if not answer.done() or answer.cancelled():
            return {}
        self.tracker.answered(sid, answer.result())
        log.info("%s %s from the screen", tool, "allowed" if answer.result() else "denied")
        return prompts.reply(answer.result())

    def drop_stale_asks(self, e: dict):
        """The prompt was answered on the computer."""
        ev, sid = e.get("hook_event_name"), e.get("session_id")
        for a in list(self.asks.values()):
            if a["session"] != sid or a["answer"].done():
                continue
            same = ev in ("PostToolUse", "PostToolUseFailure") and a["call"] == (e.get("tool_name"), e.get("tool_input"))
            if same or (ev in ("Stop", "Interrupt", "SessionEnd", "UserPromptSubmit") and not e.get("agent_id")):
                a["answer"].cancel()

    def on_event(self, body: str):
        """A tap on the board, already checked by the link."""
        what, *args = body.split(" ")
        if what == "boot":
            self.relink = True
        elif what == "answer" and len(args) == 2 and args[1] in ("allow", "deny"):
            a = self.asks.get(args[0])
            # Only the prompt on screen, and never one that was cut short.
            if a and args[0] == self.shown and not a["answer"].done() and (args[1] == "deny" or a["text"].split("\n")[2] == "0"):
                a["answer"].set_result(args[1] == "allow")
            self.shown = "?"  # make the board clear it even if it was no longer waiting
        elif what == "view" and args:
            self.tracker.select("" if args[0] == "auto" else args[0])
        elif what == "score" and args and args[0].isdigit() and len(args[0]) < 4:
            self.stats.game(int(args[0]))
        elif what in ("sound", "dim"):
            self.change({what: not self.cfg[what]})
        elif what == "outfit":
            self.change({"outfit": stats.next_hat(self.cfg["outfit"], stats.level(self.stats.d["xp"])[0])})
        elif what == "ha" and args and args[0].isdigit() and int(args[0]) < len(self.cfg["ha_buttons"]):
            self.background(outside.ha_toggle, dict(self.cfg), int(args[0]))
        self.wake.set()

    def change(self, new: dict):
        self.cfg.update(new)
        config.save(self.cfg)

    def background_task(self, job):
        t = asyncio.create_task(job)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)

    def background(self, fn, *args):
        """Slow network work, away from the screen updates."""
        async def job():
            try:
                await asyncio.to_thread(fn, *args)
            except outside.OutsideError as e:
                log.warning("%s: %s", fn.__name__, e)
        t = asyncio.create_task(job())
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)

    async def watch_weather(self):
        while not self.stop.is_set():
            place = self.cfg["place"]
            if place:
                try:
                    self.sky = await asyncio.to_thread(outside.weather, place)
                except outside.OutsideError as e:
                    log.warning("weather: %s", e)
            else:
                self.sky = (0, "")
            self.wake.set()
            for _ in range(WEATHER_SECS):
                await asyncio.sleep(1)
                if self.cfg["place"] != place:
                    break

    def info(self) -> dict:
        """Slow-changing extras: limits, weather, level, recap and settings."""
        t = time.localtime()
        lv, pct = stats.level(self.stats.d["xp"])
        hol, d, now = stats.holiday(t.tm_mon, t.tm_mday), self.stats.d, time.time()
        limits, got = [], d["badges"]
        for used, resets in self.limits:
            limits += [used if resets > now else 0, max(0, int(resets - now) // 60)]
        return {"t": "info", "u": limits, "wx": self.sky[0], "tp": self.sky[1], "lv": lv, "xp": pct,
                "of": stats.hat(self.cfg["outfit"], lv, hol), "hd": hol, "rc": [d["tasks"], int(d["work"] // 60), d["peak"]],
                "mu": not self.cfg["sound"] or config.quiet(self.cfg["quiet"], t.tm_hour), "vo": self.cfg["volume"],
                "dm": self.cfg["dim"], "hb": [str(b["name"])[:14] for b in self.cfg["ha_buttons"][:4]],
                "bg": [len(got), len(badges.BADGES)], "bn": badges.BADGES.get(got[-1], ("",))[0] if got else "", "ds": d["days"], "gs": d["best"]}

    async def send_extras(self):
        for msg in (self.info(), {"t": "list", "v": self.tracker.listing()}):
            if self.sent.get(msg["t"]) != msg:
                await self.link.state(msg)
                self.sent[msg["t"]] = msg
        want = next((i for i, a in self.asks.items() if not a["answer"].done()), "")
        if want == self.shown:
            return
        if want:
            for part in secure.seal(self.cfg["key"], want, self.asks[want]["text"]):
                await self.link.state(part)
        else:
            await self.link.state({"t": "unask"})
        self.shown = want

    def tick(self, secs: float):
        moods = self.tracker.moods()
        fat = max((self.tracker.fatness(s) for s in self.tracker.sessions.values()), default=0)
        self.stats.tick(secs, any(m in WORKING for m in moods.values()), fat)
        waiting = {i for i, m in moods.items() if m == "wait"}
        if waiting - self.alerted and self.cfg["ha_alert"]:
            self.background(outside.ha_flash, dict(self.cfg))
        self.alerted = waiting

    def set_limits(self, body: dict):
        """Plan usage, as Claude Code gives it to a status line."""
        got = []
        for w in ("five_hour", "seven_day"):
            x = (body.get("rate_limits") or {}).get(w) or {}
            if "used_percentage" not in x or "resets_at" not in x:
                return
            got.append((max(0, min(100, round(float(x["used_percentage"])))), int(x["resets_at"])))
        self.limits = got

    async def route(self, method, path, body):
        if method == "POST" and path == "/hook":
            if isinstance(body, dict):
                self.tracker.handle(body)
                self.drop_stale_asks(body)
                self.wake.set()
            return 200, {}
        if method == "POST" and path == "/limits":
            if isinstance(body, dict):
                self.set_limits(body)
                self.wake.set()
            return 200, {}
        if method == "POST" and path == "/config":
            if not isinstance(body, dict) or any(type(v) is not SETTABLE.get(k) for k, v in body.items()):
                return 400, {"error": "unknown setting"}
            self.change(body)
            self.wake.set()
            return 200, {"ok": True}
        if method == "GET" and path == "/status":
            return 200, {"version": __version__, "pid": os.getpid(), "link": self.link.name if self.link else None, "mode": self.cfg["link"],
                         "error": self.error, "board": self.link.hello if self.link else {}, "state": self.tracker.snapshot(),
                         "extras": self.info(), "sessions": self.tracker.listing(), "approve": self.cfg["approve"],
                         "place": self.cfg["place"].get("name", ""), "outfit": self.cfg["outfit"]}
        if method == "POST" and path == "/board":
            if body.get("t") not in BOARD_COMMANDS:
                return 400, {"error": "unknown board command"}
            if not self.link:
                raise links.LinkError(self.error or "board not connected")
            if body.get("t") == "wifi" and self.link.name != "usb":
                raise links.LinkError("WiFi details are only sent over USB; plug the board in")
            if body.get("t") == "board":
                return await self.choose_board(body)
            async with self.lock:
                await self.link.send(**body)
                if body.get("t") == "bright":
                    self.change({"bright": max(5, min(255, int(body.get("v") or 200)))})
                    if "bright" in self.link.hello:
                        self.link.hello["bright"] = self.cfg["bright"]
                if body.get("t") == "wifi":
                    await self.link.expect("ok", timeout=5)
            return 200, {"ok": True}
        if method == "GET" and path == "/hello":
            if not self.link:
                raise links.LinkError(self.error or "board not connected")
            async with self.lock:
                await self.link.send(t="hi")
                self.link.hello = await self.link.expect("hello")
                self.note_address()
            return 200, self.link.hello
        if method == "POST" and path == "/demo":
            self.override = body or None
            self.wake.set()
            return 200, {"ok": True}
        if method == "POST" and path == "/link":
            if body.get("link") not in ("auto", *links.OPENERS):
                return 400, {"error": "unknown link"}
            self.cfg["link"] = body["link"]
            config.save(self.cfg)
            self.relink = True
            self.wake.set()
            return 200, {"ok": True}
        if method == "POST" and path == "/stop":
            self.stop.set()
            return 200, {"ok": True}
        return 404, {"error": "not found"}

    async def choose_board(self, body):
        """Overrides what the board found out about itself. It restarts, so the link is opened again."""
        name, fix = body.get("v") or "", body.get("c") or 0
        if name and name not in config.ALL_BOARDS or type(fix) is not int or not 0 <= fix <= 7:
            return 400, {"error": "unknown board"}
        if self.link.name != "usb":
            raise links.LinkError("the board type can only be changed over USB; plug the board in")
        async with self.lock:
            await self.link.send(t="board", v=name, c=fix)
            if (await self.link.expect("ok", "denied", timeout=5))["t"] != "ok":
                raise links.LinkError("the firmware on the board does not know that type; update it")
        self.relink = True
        self.wake.set()
        return 200, {"ok": True}

    def note_address(self):
        """Remember where the board lives on WiFi whenever it tells us."""
        ip = str(self.link.hello.get("wifi", ""))
        if ip[:1].isdigit() and ip != self.cfg["last_host"]:
            self.cfg["last_host"] = ip
            config.save(self.cfg)

    # ---- board ------------------------------------------------------------
    async def connect(self):
        order = ["usb", "wifi", "ble"] if self.cfg["link"] == "auto" else [self.cfg["link"]]
        errors = []
        for kind in order:
            before = dict(self.cfg)
            try:
                link = await links.OPENERS[kind](self.cfg)
            except links.LinkError as e:
                errors.append(f"{kind}: {e}")
                if kind == "usb":
                    self.usb_error = str(e)
                continue
            if self.cfg != before:
                config.save(self.cfg)
            log.info("connected over %s: %s", kind, link.hello)
            self.error = self.usb_error = ""
            return link
        msg = "; ".join(errors)
        if msg != self.error:
            log.warning("not connected: %s", msg)
        self.error = msg
        return None

    async def try_usb_upgrade(self):
        """In auto mode, move back to the cable when it is plugged in."""
        if self.cfg["link"] != "auto" or self.link.name == "usb":
            return
        if not await asyncio.to_thread(links.usb_candidates, self.cfg):
            return
        try:
            usb = await links.open_usb(self.cfg)
        except links.LinkError:
            return
        old, self.link = self.link, usb
        await old.close()
        log.info("switched to usb")

    async def drive(self):
        loop = asyncio.get_running_loop()
        backoff, last, last_sent, usb_check, ticked = 2, None, 0.0, loop.time(), loop.time()
        while not self.stop.is_set() or self.flash["on"]:
            now = loop.time()
            self.tick(min(now - ticked, 5))
            if now // 30 != ticked // 30:
                self.save_stats()
            ticked = now
            if self.relink and self.link:
                await self.link.close()
                self.link = None
            self.relink = False
            if self.flash["on"]:
                if self.link:
                    await self.link.close()
                    self.link = None
                self.parked.set()
                backoff = 2
                await self.pause(1)
                continue
            if not self.link:
                self.link = await self.connect()
                last = None
                if not self.link:
                    await self.pause(backoff)
                    backoff = min(backoff * 2, 30)
                    continue
                backoff = 2
                self.note_address()
            await asyncio.to_thread(self.tracker.refresh_usage)
            snap = self.snap()
            try:
                if self.link.rich and self.link.taps is None:
                    async with self.lock:
                        self.link.on_event = self.on_event
                        await self.link.arm(self.cfg["key"])
                    self.sent, self.shown = {}, "?"
                if snap != last or loop.time() - last_sent > HEARTBEAT:
                    async with self.lock:
                        await self.link.state({**snap, "w": local_seconds()})
                    last, last_sent = snap, loop.time()
                if self.link.rich:
                    async with self.lock:
                        await self.send_extras()
                if loop.time() - usb_check > USB_RECHECK:
                    usb_check = loop.time()
                    before = self.link
                    await self.try_usb_upgrade()
                    if self.link is not before:
                        last = None
            except links.LinkError as e:
                log.warning("lost %s: %s", self.link.name, e)
                await self.link.close()
                self.link = None
                continue
            await self.pause(1)
        if self.link:
            await self.link.close()

    def save_stats(self):
        try:
            self.stats.save()
        except OSError as e:
            log.warning("stats: %s", e)

    async def watch_tray(self):
        from . import cli
        loop = asyncio.get_running_loop()

        def update():
            loop.call_soon_threadsafe(self.start_update)
            cli.open_panel()  # shows how it is going
        icon = self.tray = tray.Tray({tray.OPEN: cli.open_panel, tray.PET: cli.open_pet, tray.UPDATE: update, tray.QUIT: lambda: loop.call_soon_threadsafe(self.stop.set)})
        try:
            while True:
                icon.say(tray.describe(self.tracker.snapshot(), self.link.name if self.link else None))
                try:
                    await asyncio.to_thread(floating.keep)
                except Exception:  # the icon matters more
                    log.exception("on-screen Clawd's window")
                await asyncio.sleep(2)
        finally:
            self.tray = None
            floating.keep(stop=True)
            icon.close()

    async def pause(self, secs):
        """Sleep, but wake early for a hook event, a command or shutdown."""
        try:
            await asyncio.wait_for(self.wake.wait(), secs)
        except asyncio.TimeoutError:
            pass
        self.wake.clear()

    async def run(self):
        try:
            server = await asyncio.start_server(self.serve, "127.0.0.1", self.port, limit=1 << 16)
        except OSError:
            log.info("already running on port %s", self.port)
            return
        log.info("listening on 127.0.0.1:%s, link=%s", self.port, self.cfg["link"])
        task = asyncio.create_task(self.drive())
        stopper = asyncio.create_task(self.stop.wait())
        weather = asyncio.create_task(self.watch_weather())
        icon = asyncio.create_task(self.watch_tray()) if self.icon else None
        news = asyncio.create_task(self.watch_updates()) if self.look else None
        await asyncio.wait({task, stopper}, return_when=asyncio.FIRST_COMPLETED)
        if self.flash_job and not self.flash_job.done():  # never leave a board half written
            await asyncio.wait({self.flash_job}, timeout=300)
        self.stop.set()
        self.wake.set()
        server.close()
        weather.cancel()
        for t in (icon, news, self.update_job):
            if t:
                t.cancel()
        if self.demo_job:
            self.demo_job.cancel()
        for a in self.asks.values():
            a["answer"].cancel()
        await asyncio.wait({task}, timeout=20)
        self.save_stats()
        if task.done() and task.exception():
            raise task.exception()


def run(foreground=False):
    config.HOME.mkdir(parents=True, exist_ok=True)
    handler = logging.StreamHandler() if foreground else logging.handlers.RotatingFileHandler(
        config.LOG, maxBytes=512_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        asyncio.run(Daemon(config.load(), icon=sys.platform == "win32", updates=True).run())
    except KeyboardInterrupt:
        pass
    except Exception:
        log.exception("daemon crashed")
        raise
