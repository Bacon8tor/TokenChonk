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
DRIVERS = {"1A86": "https://www.wch-ic.com/downloads/CH341SER_EXE.html",
           "10C4": "https://www.silabs.com/developer-tools/usb-to-uart-bridge-vcp-drivers"}


class FlashError(Exception):
    pass


def version() -> str:
    """Of the bundled firmware, or empty when this copy cannot flash."""
    try:
        if importlib.util.find_spec("esptool") and all((FIRMWARE / f).exists() for f in PARTS.values()):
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


def command(port: str, baud: int) -> list[str]:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    cmd = [str(exe), "-u", "-m", "esptool", "--chip", "esp32", "--port", port, "--baud", str(baud), "write_flash", "-z"]
    for at, name in PARTS.items():
        cmd += [hex(at), str(FIRMWARE / name)]
    return cmd


def explain(out: str) -> str:
    if "Access is denied" in out or "PermissionError" in out or "port is busy" in out:
        return "another program is using the board; close it (Arduino, a serial monitor) and try again"
    if "This chip is" in out:
        return "this board has another kind of chip; only the 2.4 to 3.5 inch boards with a plain ESP32 work, not ESP32-S3 or C3"
    if "Failed to connect" in out or "No serial data" in out:
        return "the board did not answer; hold its BOOT button, press Try again, and let go when the bar moves"
    if "could not open port" in out or "ClearCommError" in out or "WriteFile failed" in out:
        return "the board was unplugged; plug it back in and try again"
    return "writing failed; try again, with another USB cable if it keeps happening"


async def write(port: str, progress) -> None:
    """Slower the second time: cheap cables lose data at full speed."""
    for baud in (460800, 115200):
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        p = await asyncio.create_subprocess_exec(*command(port, baud), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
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
        if b"Writing at" not in out:  # never got going, so speed is not the problem
            break
    raise FlashError(explain(text))
