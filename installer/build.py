"""Builds dist/TokenChonk-Setup-<version>.exe. Run it on 64-bit Windows with Python 3.10+, PlatformIO and Inno Setup 6.

The program runs on Python's own signed embeddable package, so nothing is repackaged into a homemade exe."""
import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = "3.13.17"
PY_SHA = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"


def run(*cmd, **kw):
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def find(what, *places):
    got = next((p for p in places if p and Path(p).exists()), None)
    return got or sys.exit(f"{what} not found")


def icon(path: Path):
    """Clawd on a 16 by 16 grid, at the sizes Windows asks for."""
    def pixel(x, y):
        if x in (5, 10) and y in (5, 6):
            return b"\x08\x08\x08\xff"
        body = 3 <= y <= 10 and 3 <= x <= 12 or 5 <= y <= 7 and 1 <= x <= 14 or y in (11, 12) and x in (4, 5, 10, 11)
        return b"\xd9\x77\x57\xff" if body else bytes(4)

    def png(k):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        rows = b"".join((b"\0" + b"".join(pixel(x, y) * k for x in range(16))) * k for y in range(16))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16 * k, 16 * k, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    images = [(16 * k, png(k)) for k in (1, 2, 3, 4, 16)]
    at, head, data = 6 + 16 * len(images), struct.pack("<HHH", 0, 1, len(images)), b""
    for size, d in images:
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(d), at + len(data))
        data += d
    path.write_bytes(head + data)


def firmware(out: Path, skip_build: bool):
    home = Path.home() / ".platformio"
    if not skip_build:
        run(find("PlatformIO", shutil.which("pio"), home / "penv/Scripts/pio.exe"), "run", "-d", ROOT / "firmware", "-e", "cyd35", "-e", "round480")
    version = re.search(r'#define FW_VERSION "([\d.]+)"', (ROOT / "firmware/src/main.cpp").read_text("utf-8"))[1]
    for env, folder in (("cyd35", out), ("round480", out / "s3")):  # the folders in flash.py's CHIPS
        build = home / "workspaces/clawd-cyd/build" / env
        if version.encode() + b"\0" not in (build / "firmware.bin").read_bytes():
            sys.exit(f"{env} is not the version in the source; build it again")
        folder.mkdir(parents=True)
        for name in ("bootloader.bin", "partitions.bin", "firmware.bin"):
            shutil.copy2(build / name, folder)
        shutil.copy2(home / "packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin", folder)
    (out / "version.txt").write_text(version, "utf-8")


def python(out: Path, cache: Path):
    zipped = cache / f"python-{PY}-embed-amd64.zip"
    if not zipped.exists():
        part = zipped.with_suffix(".part")
        urllib.request.urlretrieve(f"https://www.python.org/ftp/python/{PY}/{zipped.name}", part)
        part.replace(zipped)
    if hashlib.sha256(zipped.read_bytes()).hexdigest() != PY_SHA:
        sys.exit(f"{zipped} is not the expected file; delete it and try again")
    zipfile.ZipFile(zipped).extractall(out)
    major = "".join(PY.split(".")[:2])
    (out / f"python{major}._pth").write_text(f"python{major}.zip\n.\nLib\\site-packages\n", "ascii")
    site, wheels = out / "Lib/site-packages", cache / "wheels"
    pip = (sys.executable, "-m", "pip", "--disable-pip-version-check", "-q")
    shutil.rmtree(cache / "host", ignore_errors=True)  # pip cannot build on a network share without leaving files there
    shutil.copytree(ROOT / "host", cache / "host", ignore=shutil.ignore_patterns("build", "*.egg-info", "__pycache__", ".pytest_cache"))
    # Only esptool and our own package come as source; both are plain Python.
    run(*pip, "wheel", "--no-deps", "-w", wheels, "esptool==4.9.0", cache / "host")
    run(*pip, "install", "--no-compile", "--target", site, "--platform", "win_amd64", "--python-version", major, "--only-binary=:all:",
        "--find-links", wheels, "-r", ROOT / "installer/requirements.txt")
    ours = max(wheels.glob("clawd_cyd-*.whl"), key=os.path.getmtime)
    run(*pip, "install", "--no-compile", "--target", site, "--no-deps", "--platform", "win_amd64", "--python-version", major,
        "--only-binary=:all:", ours)
    shutil.rmtree(site / "bin", ignore_errors=True)
    return site


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--skip-firmware-build", action="store_true", help="use the firmware built last")
    a = a.parse_args()
    iscc = find("Inno Setup 6", shutil.which("iscc"), Path(os.environ["LOCALAPPDATA"], "Programs/Inno Setup 6/ISCC.exe"),
                Path(os.environ["ProgramFiles(x86)"], "Inno Setup 6/ISCC.exe"))
    cache = Path(tempfile.gettempdir()) / "tokenchonk-build"
    app = cache / "app"
    shutil.rmtree(app, ignore_errors=True)
    app.mkdir(parents=True)
    site = python(app / "python", cache)
    firmware(site / "clawd_cyd/firmware", a.skip_firmware_build)
    exe = app / "python/python.exe"
    run(exe, "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", site)
    run(exe, "-c", "import bleak, esptool, serial; from clawd_cyd import daemon, flash; assert flash.version()")
    icon(app / "tokenchonk.ico")
    (app / "clawd.cmd").write_text('@"%~dp0python\\python.exe" -m clawd_cyd %*\n', "ascii")
    version = re.search(r'"(.+)"', (ROOT / "host/clawd_cyd/__init__.py").read_text("utf-8"))[1]
    run(iscc, "/Q", f"/DVersion={version}", f"/DApp={app}", f"/O{cache}", ROOT / "installer/tokenchonk.iss")
    (ROOT / "dist").mkdir(exist_ok=True)
    out = shutil.copy2(cache / f"TokenChonk-Setup-{version}.exe", ROOT / "dist")
    print(f"{out}  {os.path.getsize(out) / 1e6:.0f} MB")


main()
