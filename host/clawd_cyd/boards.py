"""The boards this computer drives, and finding them. Each keeps its own Claude session."""
import asyncio
import logging

from . import config, links

log = logging.getLogger("clawd")
LOOK_SECS = 20  # for boards that are not connected, once one is
BLE_SECS = 300  # a Bluetooth scan is slow
TRIES = 3  # at a serial port that does not answer like a board, such as a 3D printer


class Board:
    def __init__(self, ident: str):
        self.id = ident
        self.link: links.Link | None = None
        self.lock = asyncio.Lock()
        self.pin, self.pin_at = "", 0.0  # the session picked on it
        self.session = ""  # the one it shows
        self.job: asyncio.Task | None = None
        self.again = False
        self.relink = False
        self.forget()

    def forget(self):
        """What a freshly connected board has not been told yet."""
        self.last: dict | None = None
        self.last_sent = 0.0
        self.sent: dict[str, dict] = {}  # extras it already has
        self.shown = "?"  # the permission prompt on it

    @property
    def hello(self) -> dict:
        return self.link.hello if self.link else {}


class Boards:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.all: dict[str, Board] = {}
        self.trouble: dict[str, str] = {}  # why a serial port did not work
        self.tries: dict[str, int] = {}
        self.refused: set = set()  # boards on this network that belong to another computer
        self.searched = False
        self.ble_at = -1e9

    @property
    def on(self) -> list[Board]:
        """The connected ones, always in the same order."""
        known = list(self.cfg["boards"])
        return sorted((b for b in self.all.values() if b.link), key=lambda b: (known.index(b.id) if b.id in known else len(known), b.id))

    @property
    def missing(self) -> list[str]:
        on = {b.id for b in self.on}
        return [i for i in self.cfg["boards"] if i not in on]

    def on_port(self, port: str) -> Board | None:
        return next((b for b in self.on if getattr(b.link, "port", "") == port), None)

    async def drop(self, b: Board, link=None):
        if b.link and link in (None, b.link):
            old, b.link = b.link, None
            await old.close()

    async def add(self, link: links.Link):
        ident = str(link.hello.get("id", ""))
        b = self.all.setdefault(ident, Board(ident))
        if b.link and not (link.name == "usb" and b.link.name != "usb"):  # the cable is better
            return await link.close()
        await self.drop(b)
        b.forget()
        b.link, b.relink = link, False
        self.refused.discard(ident)
        if link.name == "usb":
            self.cfg["last_port"] = link.port
        self.note_address(b)
        log.info("connected over %s: %s", link.name, link.hello)

    def note_address(self, b: Board):
        """Remember a board, and where it lives on WiFi whenever it tells us."""
        host = str(b.hello.get("wifi", ""))
        host = host if host[:1].isdigit() else self.cfg["boards"].get(b.id, {}).get("host", "")
        if b.id and self.cfg["boards"].get(b.id) != {"host": host}:
            self.cfg["boards"] = {**self.cfg["boards"], b.id: {"host": host}}
            config.save(self.cfg)

    # ---- finding them -----------------------------------------------------
    async def look(self, now: float) -> str:
        """One round over every way in. Returns what went wrong if nothing is connected after it."""
        errors = []
        for kind in links.KINDS if self.cfg["link"] == "auto" else (self.cfg["link"],):
            try:
                await getattr(self, "look_" + kind)(now)
            except links.LinkError as e:
                errors.append(f"{kind}: {e}")
        return "" if self.on else "; ".join(errors)

    async def look_usb(self, _now):
        ports = await asyncio.to_thread(links.usb_candidates, self.cfg)
        for d in (self.trouble, self.tries):  # unplugged: a new start
            for p in [p for p in d if p not in ports]:
                del d[p]
        err = links.LinkError("no USB serial device found")
        for port in ports:
            # Once a board is connected, leave other devices alone after a few tries.
            if self.on_port(port) or self.on and self.tries.get(port, 0) >= TRIES:
                continue
            try:
                link = await links.open_usb(port, self.cfg["key"])
            except links.LinkError as e:
                err, self.trouble[port], self.tries[port] = e, str(e), self.tries.get(port, 0) + 1
                continue
            self.trouble.pop(port, None)
            self.tries.pop(port, None)
            await self.add(link)
        if not self.on:
            raise err

    async def look_wifi(self, _now):
        err = links.LinkError("board not found on this network")

        async def go(host):
            nonlocal err
            try:
                await self.add(await links.open_wifi(host, self.cfg["key"]))
            except links.LinkError as e:
                err = e
                return False
            return True

        if self.cfg["host"]:
            if not any(getattr(b.link, "host", "") == self.cfg["host"] for b in self.on):
                await go(self.cfg["host"])
        else:
            for i in self.missing:
                if (host := self.cfg["boards"][i].get("host")) and not any(getattr(b.link, "host", "") == host for b in self.on):
                    await go(host)
            if self.missing or not self.on or not self.searched:
                self.searched = True
                found = await asyncio.to_thread(links.discover)
                for host, i in sorted(found.items(), key=lambda x: x[1] not in self.cfg["boards"]):
                    if i in (b.id for b in self.on) or i in self.refused and self.on:
                        continue
                    if not await go(host) and "refused" in str(err):
                        self.refused.add(i)
        if not self.on:
            raise err

    async def look_ble(self, now):
        want = self.missing or ([] if self.on else [""])
        if not want or self.on and now - self.ble_at < BLE_SECS:
            return
        err = None
        for i in want:
            try:
                await self.add(await links.open_ble(i, self.cfg["key"]))
            except links.LinkError as e:
                err = e
        self.ble_at = now
        if err and not self.on:
            raise err
