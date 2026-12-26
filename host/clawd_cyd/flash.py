"""Puts the bundled firmware on a board, with esptool as a separate program."""
import asyncio
import importlib.util
import logging
import re
import subprocess
import sys
from pathlib import Path

from serial.tools import list_ports

from . import links

log = logging.getLogger("clawd")
FIRMWARE = Path(__file__).parent / "firmware"  # only in the installers; see installer/build.py
PARTS = {0x1000: "bootloader.bin", 0x8000: "partitions.bin", 0xE000: "boot_app0.bin", 0x10000: "firmware.bin"}
# One image for each chip: its folder, and where that chip wants the bootloader.
CHIPS = {"esp32": ("", 0x1000), "esp32s3": ("s3", 0)}
DRIVERS = {"1A86": "https://www.wch-ic.com/downloads/CH341SER_EXE.html",
           "10C4": "https://www.silabs.com/developer-tools/usb-to-uart-bridge-vcp-drivers"}


class FlashError(Exception):
    pass


def version() -> str:
    """Of the bundled firmware, or empty when this copy cannot flash."""
    try:
        if importlib.util.find_spec("esptool") and all((FIRMWARE / d / f).exists() for d, _ in CHIPS.values() for f in PARTS.values()):
            return (FIRMWARE / "version.txt").read_text("utf-8").strip()
    except OSError:
        pass
    return ""


def ports() -> list[dict]:
    return [{"port": p.device, "name": p.description or p.device} for p in list_ports.comports() if p.vid in links.USB_IDS]


def missing_driver() -> str:
    """Where to get the driver, if Windows sees a USB serial chip it has none for."""
    if sys.platform != "win32":
        return ""
    ask = "Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode=28' | ForEach-Object DeviceID"
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True, timeout=15,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return next((url for vid, url in DRIVERS.items() if f"VID_{vid}" in r.stdout.upper()), "")


def esptool(port: str, *args) -> list[str]:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    return [str(exe), "-u", "-m", "esptool", "--port", port, *args]


def command(port: str, baud: int, chip: str = "esp32", before: str = "default_reset") -> list[str]:
    folder, boot = CHIPS[chip]
    cmd = esptool(port, "--chip", chip, "--baud", str(baud), "--before", before, "write_flash", "-z")
    for at, name in PARTS.items():
        cmd += [hex(boot if name == "bootloader.bin" else at), str(FIRMWARE / folder / name)]
    return cmd


def chip_in(out: str) -> str:
    """Which image a board needs, from what esptool says. Empty if there is none for it."""
    m = re.search(r"Chip is (ESP32[-\w]*)", out)
    name = m[1].upper() if m else ""
    if name.startswith("ESP32-S3"):
        return "esp32s3"
    return "esp32" if re.match(r"ESP32(-D|-U|-PICO|-WROOM|-WROVER|$)", name) else ""


def explain(out: str) -> str:
    if "Access is denied" in out or "PermissionError" in out or "port is busy" in out:
        return "another program is using the board; close it (Arduino, a serial monitor) and try again"
    if "This chip is" in out or "Chip is" in out and not chip_in(out):
        return "this board has another kind of chip; see the README for the ones that work"
    if "Failed to connect" in out or "No serial data" in out:
        return "the board did not answer; hold its BOOT button, press Try again, and let go when the bar moves"
    if "could not open port" in out or "ClearCommError" in out or "WriteFile failed" in out:
        return "the board was unplugged; plug it back in and try again"
    return "writing failed; try again, with another USB cable if it keeps happening"


async def write(port: str, progress) -> None:
    """Asks which chip it is, then writes the image for it. Slower the second time: cheap cables lose data at full speed."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    p = await asyncio.create_subprocess_exec(*esptool(port, "--after", "no_reset", "chip_id"), stdin=subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
    text = (await p.communicate())[0].decode("utf-8", "replace")
    chip = chip_in(text)
    if p.returncode or not chip:
        log.warning("no chip to write to: %s", text[-600:])
        raise FlashError(explain(text))
    # It is still waiting for data, so the first try needs no reset (some boards only get there with the BOOT button).
    for baud, before in ((460800, "no_reset"), (115200, "default_reset")):
        p = await asyncio.create_subprocess_exec(*command(port, baud, chip, before), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                 stderr=subprocess.STDOUT, creationflags=flags)
        out = b""
        while part := await p.stdout.read(256):
            out += part
            # The first three files are tiny, so the last one is the whole bar.
            seen = re.findall(rb"Writing at 0x([0-9a-f]+)\D+(\d+) ?%", out[-400:])
            if seen and int(seen[-1][0], 16) >= 0x10000:
                progress(int(seen[-1][1]))
        if await p.wait() == 0:
            return
        text = out.decode("utf-8", "replace")
        log.warning("flashing at %s failed: %s", baud, text[-600:])
    raise FlashError(explain(text))
