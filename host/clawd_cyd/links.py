"""USB, WiFi and Bluetooth connections to the board. Same JSON lines on each."""
import asyncio
import hashlib
import hmac
import json
import logging
import socket

import serial
from serial.tools import list_ports

from . import secure

log = logging.getLogger("clawd")

UDP_PORT, TCP_PORT = 47801, 47802
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
# CH340, CP210x, CH9102, FTDI and Espressif native USB.
USB_IDS = {0x1A86, 0x10C4, 0x0403, 0x303A}


class LinkError(Exception):
    pass


class Link:
    name = "?"

    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.hello: dict = {}
        self.closed = False
        self._partial = b""
        self.taps: secure.Taps | None = None
        self.on_event = lambda body: None

    def _feed(self, data: bytes):
        self._partial += data
        *lines, self._partial = self._partial.split(b"\n")
        self._partial = self._partial[-4096:]
        for line in lines:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("t") == "ev":  # a tap; anything unsigned is dropped
                body = self.taps and self.taps.check(msg)
                if body:
                    self.on_event(body)
            elif msg.get("t") == "boot":
                self.on_event("boot")
            else:
                self.inbox.put_nowait(msg)

    def _lost(self):
        self.closed = True
        self.inbox.put_nowait({"t": "closed"})

    async def _write(self, data: bytes):
        raise NotImplementedError

    async def close(self):
        self.closed = True

    async def send(self, **msg):
        if self.closed:
            raise LinkError("connection lost")
        await self._write((json.dumps(msg, separators=(",", ":")) + "\n").encode())

    async def expect(self, *kinds, timeout=3.0) -> dict:
        async def wait():
            while True:
                msg = await self.inbox.get()
                if msg.get("t") == "closed":
                    raise LinkError("connection lost")
                if msg.get("t") in kinds:
                    return msg
        try:
            return await asyncio.wait_for(wait(), timeout)
        except asyncio.TimeoutError:
            raise LinkError(f"no reply ({'/'.join(kinds)})") from None

    async def handshake(self, key: str):
        await self.send(t="hi")
        self.hello = await self.expect("hello")
        nonce = self.hello.get("n", "")
        await self.send(t="auth", h=hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest())
        if (await self.expect("ok", "denied"))["t"] != "ok":
            raise LinkError("board refused the key; connect it by USB once to pair")

    async def state(self, snap: dict):
        """Any message the board acknowledges."""
        await self.send(**snap)
        await self.expect("ack", timeout=5)

    @property
    def rich(self) -> bool:
        """Firmware 1.2 and later: taps, prompts, sessions, weather and so on."""
        return int(self.hello.get("v") or 0) >= 2

    async def arm(self, key: str):
        self.taps = secure.Taps(key)
        await self.state({"t": "sess", "n": self.taps.nonce})


class UsbLink(Link):
    name = "usb"

    def __init__(self, port: str):
        super().__init__()
        self.port = port
        s = serial.Serial()
        s.port, s.baudrate, s.timeout, s.write_timeout = port, 115200, 0.1, 2
        s.dtr = s.rts = False  # leave the ESP32 running instead of resetting it
        try:
            s.open()
        except (OSError, ValueError) as e:
            raise LinkError(str(e)) from None
        self.serial = s
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            while not self.closed:
                data = await asyncio.to_thread(lambda: self.serial.read(self.serial.in_waiting or 1))
                if data:
                    self._feed(data)
        except (OSError, TypeError, AttributeError):
            pass
        finally:
            self._lost()

    async def _write(self, data):
        try:
            await asyncio.to_thread(self.serial.write, data)
        except OSError as e:
            raise LinkError(str(e)) from None

    async def handshake(self, key):
        for attempt in range(5):  # it may still be booting
            await self.send(t="hi")
            try:
                self.hello = await self.expect("hello", timeout=1)
                break
            except LinkError:
                if self.closed or attempt == 4:
                    raise
        await self.send(t="pair", k=key)
        await self.expect("ok")

    async def close(self):
        self.closed = True
        await asyncio.wait([self._reader], timeout=1)
        self.serial.close()


def usb_candidates(cfg) -> list[str]:
    if cfg["port"]:
        return [cfg["port"]]
    found = [p.device for p in list_ports.comports() if p.vid in USB_IDS]
    return sorted(found, key=lambda d: d != cfg["last_port"])


async def open_usb(cfg) -> Link:
    err = LinkError("no USB serial device found")
    for port in await asyncio.to_thread(usb_candidates, cfg):
        link = None
        try:
            link = UsbLink(port)
            await link.handshake(cfg["key"])
            cfg["last_port"], cfg["device_id"] = port, link.hello.get("id", "")
            return link
        except LinkError as e:
            err = LinkError(f"{port}: {e}")
            if link:
                await link.close()
    raise err


class WifiLink(Link):
    name = "wifi"

    @classmethod
    async def connect(cls, host: str, port: int = TCP_PORT):
        self = cls()
        try:
            self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(host, port), 4)
        except (OSError, asyncio.TimeoutError) as e:
            raise LinkError(f"{host}: {e or 'timed out'}") from None
        self._task = asyncio.create_task(self._read())
        return self

    async def _read(self):
        try:
            while data := await self.reader.read(512):
                self._feed(data)
        except OSError:
            pass
        finally:
            self._lost()

    async def _write(self, data):
        try:
            self.writer.write(data)
            await self.writer.drain()
        except OSError as e:
            raise LinkError(str(e)) from None

    async def close(self):
        self.closed = True
        self.writer.close()
        self._task.cancel()


def discover(device_id="", timeout=1.5, target="255.255.255.255", port=UDP_PORT) -> list[str]:
    """Broadcast from every interface, since the default route may be a VPN."""
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        addrs = set()
    socks, found = [], {}
    for a in addrs | {"0.0.0.0"}:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((a, 0))
            s.settimeout(timeout / 4)
            socks.append(s)
        except OSError:
            s.close()
    for _ in range(2):
        for s in socks:
            try:
                s.sendto(b"clawd?", (target, port))
            except OSError:
                pass
        for s in socks:
            try:
                data, (ip, _p) = s.recvfrom(256)
                msg = json.loads(data)
                if msg.get("t") == "clawd":
                    found[ip] = msg.get("id", "")
            except (OSError, ValueError, AttributeError):
                pass
        if found:
            break
    for s in socks:
        s.close()
    return sorted(found, key=lambda ip: found[ip] != device_id)


async def open_wifi(cfg) -> Link:
    hosts = [h for h in dict.fromkeys([cfg["host"], cfg["last_host"]]) if h]
    err = LinkError("board not found on this network")
    for source in ("known", "search"):
        if source == "search":
            if cfg["host"]:
                break
            hosts = [h for h in await asyncio.to_thread(discover, cfg["device_id"]) if h not in hosts]
        for h in hosts:
            link = None
            try:
                link = await WifiLink.connect(h)
                await link.handshake(cfg["key"])
                cfg["last_host"] = h
                return link
            except LinkError as e:
                err = e
                if link:
                    await link.close()
    raise err


class BleLink(Link):
    name = "ble"

    @classmethod
    async def connect(cls, device_id: str):
        from bleak import BleakClient, BleakScanner
        from bleak.exc import BleakError
        want = f"Clawd-{device_id}" if device_id else "Clawd-"
        self = cls()
        try:
            dev = await BleakScanner.find_device_by_filter(
                lambda d, adv: (adv.local_name or d.name or "").startswith(want), timeout=8)
            if not dev:
                raise LinkError(f"no Bluetooth device named {want}")
            self.client = BleakClient(dev, disconnected_callback=lambda _c: self._lost(), timeout=15)
            await self.client.connect()
            await self.client.start_notify(NUS_TX, lambda _c, data: self._feed(bytes(data)))
        except (BleakError, OSError, asyncio.TimeoutError) as e:
            raise LinkError(f"Bluetooth: {e or 'timed out'}") from None
        return self

    async def _write(self, data):
        from bleak.exc import BleakError
        step = max(20, (self.client.mtu_size or 23) - 3)
        try:
            for i in range(0, len(data), step):
                await self.client.write_gatt_char(NUS_RX, data[i:i + step], response=True)
        except (BleakError, OSError) as e:
            raise LinkError(f"Bluetooth: {e}") from None

    async def close(self):
        self.closed = True
        try:
            await asyncio.wait_for(self.client.disconnect(), 5)
        except Exception as e:  # best effort: the radio may already be gone
            log.debug("ble close: %s", e)


async def open_ble(cfg) -> Link:
    link = await BleLink.connect(cfg["device_id"])
    try:
        await link.handshake(cfg["key"])
    except BaseException:
        await link.close()
        raise
    return link


OPENERS = {"usb": open_usb, "wifi": open_wifi, "ble": open_ble}
