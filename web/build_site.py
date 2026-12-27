"""Builds dist/site: one folder that installs the firmware from a browser, ready for GitHub Pages or any https host.

  python web/build_site.py [--installer dist/TokenChonk-Setup-X.exe] [--skip-firmware-build]

It needs nothing else from this repository once built. The flasher is ESP Web Tools (Apache-2.0), from npm.
Try it with: python -m http.server -d dist/site 8000"""
import argparse
import base64
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist/site"
PIO = Path.home() / ".platformio"
REPO = "https://github.com/Bacon8tor/TokenChonk"
FLASHER = "10.5.2"
FLASHER_SHA512 = "i5qsHv1bnrb/9gmKEN7qIaDTMOMy6OctrgFVXStrU2s79erY2Z7IKydveNk0eDhQTarfwyR4eXspOUIF6kYawg=="
CHIPS = [("ESP32", "cyd35", "esp32", 0x1000), ("ESP32-S3", "round480", "esp32s3", 0)]  # family, build, folder, where the bootloader goes


def flasher() -> dict[str, bytes]:
    kept = Path(tempfile.gettempdir()) / f"esp-web-tools-{FLASHER}.tgz"
    if not kept.exists():
        with urllib.request.urlopen(f"https://registry.npmjs.org/esp-web-tools/-/esp-web-tools-{FLASHER}.tgz", timeout=60) as r:
            kept.write_bytes(r.read())
    data = kept.read_bytes()
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != FLASHER_SHA512:
        sys.exit(f"{kept} is not the expected file; delete it and try again")
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        return {m.name.removeprefix("package/"): t.extractfile(m).read() for m in t if m.isfile()}


def boards() -> str:
    """The table in the README, so there is one list."""
    rows = re.findall(r"^\| ([^|]+) \| (\d[^|]+) \| ([^|]+) \|$", (ROOT / "README.md").read_text("utf-8").split("## Boards")[1], re.M)
    if len(rows) < 5:
        sys.exit("cannot read the board table in README.md")
    return "\n".join(f'<tr><td>{html.escape(b)}</td><td>{html.escape(s)}</td><td class="{"yes" if "tested, works" in t else "no"}">'
                     f'{html.escape(t.replace("**", ""))}</td></tr>' for b, s, t in rows)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--installer", type=Path, help="Windows setup program to offer on the page")
    a.add_argument("--skip-firmware-build", action="store_true", help="use the firmware built last")
    a = a.parse_args()
    if not a.skip_firmware_build:
        pio = shutil.which("pio") or PIO / "penv/Scripts/pio.exe"
        subprocess.run([str(pio), "run", "-d", str(ROOT / "firmware"), "-e", "cyd35", "-e", "round480"], check=True)
    version = re.search(r'#define FW_VERSION "([\d.]+)"', (ROOT / "firmware/src/main.cpp").read_text("utf-8"))[1]
    tools = flasher()
    shutil.rmtree(OUT, ignore_errors=True)
    shutil.copytree(ROOT / "web/site", OUT)
    (OUT / ".nojekyll").touch()  # GitHub Pages: serve the files as they are

    builds = []
    for family, env, folder, boot in CHIPS:
        src, to = PIO / "workspaces/clawd-cyd/build" / env, OUT / "firmware" / folder
        if version.encode() + b"\0" not in (src / "firmware.bin").read_bytes():
            sys.exit(f"{env} is not the version in the source; build it again")
        to.mkdir(parents=True)
        for name in ("bootloader.bin", "partitions.bin", "firmware.bin"):
            shutil.copy2(src / name, to)
        shutil.copy2(PIO / "packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin", to)
        builds.append({"chipFamily": family, "parts": [{"path": f"firmware/{folder}/{n}?v={version}", "offset": at} for n, at in
                       (("bootloader.bin", boot), ("partitions.bin", 0x8000), ("boot_app0.bin", 0xE000), ("firmware.bin", 0x10000))]})
    # Asking before erasing keeps the pairing and WiFi of a board that is only being updated.
    (OUT / "manifest.json").write_text(json.dumps({"name": "TokenChonk", "version": version, "new_install_prompt_erase": True, "builds": builds}, indent=1), "utf-8")

    (OUT / "flasher").mkdir()
    for name, data in tools.items():
        if name.startswith("dist/web/"):
            (OUT / "flasher" / Path(name).name).write_bytes(data)
    host = ROOT / "host/clawd_cyd"
    for name in ("clawd.js", "clawd.wasm"):
        shutil.copy2(host / name, OUT)
    if version.encode() not in (host / "clawd.wasm").read_bytes():
        sys.exit("clawd.wasm is older than the firmware; run web/build_wasm.py")
    libs = PIO / "workspaces/clawd-cyd/libdeps/cyd35"
    texts = [("ESP Web Tools", tools["LICENSE"].decode())] + [(n, (libs / n / f).read_text("utf-8", "replace")) for n, f in
             (("LovyanGFX", "license.txt"), ("ArduinoJson", "LICENSE.txt"), ("NimBLE-Arduino", "LICENSE"))]
    texts.append(("Arduino core for the ESP32", "LGPL 2.1 or later. Source: https://github.com/espressif/arduino-esp32"))
    (OUT / "licenses.txt").write_text("\n\n".join(f"{'=' * 70}\n{n}\n{'=' * 70}\n{t}" for n, t in texts), "utf-8")

    if a.installer:
        shutil.copy2(a.installer, OUT)
        get = f'<a href="{html.escape(a.installer.name)}">Download it for Windows</a> ({a.installer.stat().st_size / 1e6:.0f} MB), run it, and follow the setup page.'
    else:
        get = (f'<a href="{REPO}/releases/latest">Download it for Windows</a>, run it, and follow the setup page. '
               f'On Linux, <a href="{REPO}#set-up-from-source-or-on-linux">set it up from source</a>.')
    page = (OUT / "index.html").read_text("utf-8")
    for k, v in (("%VERSION%", version), ("%BOARDS%", boards()), ("%DOWNLOAD%", get)):
        assert k in page
        page = page.replace(k, v)
    (OUT / "index.html").write_text(page, "utf-8")
    print(f"{OUT}  {sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.1f} MB")


main()
