"""Builds host/clawd_cyd/clawd.wasm: the firmware's own drawing code, for a browser.

Needs `pip install ziglang==0.17.1`, and one `pio run -d firmware -e cyd35` first, which fetches the libraries."""
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIBS = Path.home() / ".platformio/workspaces/clawd-cyd/libdeps/cyd35"
GFX = LIBS / "LovyanGFX/src"
OUT = ROOT / "host/clawd_cyd/clawd.wasm"
SIM = ROOT / "web/sim"
FLAGS = ["-target", "wasm32-wasi", "-Os", "-w", "-fno-sanitize=all", "-ffunction-sections", "-fdata-sections", "-DLGFX_LINUX_FB",
         "-D__linux__", "-DCLAWD_WEB", "-DARDUINOJSON_ENABLE_ARDUINO_STRING=0", f"-I{SIM / 'libc'}", f"-I{SIM}", f"-I{GFX}",
         f"-I{LIBS / 'ArduinoJson/src'}", f"-I{ROOT / 'firmware/src'}"]


def zig(*args):
    r = subprocess.run([sys.executable, "-m", "ziglang", *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit("\n".join(l for l in r.stderr.splitlines() if "error" in l or "undefined" in l)[:4000] or r.stderr[-4000:])


def main():
    if not GFX.exists():
        sys.exit("LovyanGFX is missing; run: pio run -d firmware -e cyd35")
    lib = [p for d in ("lgfx/v1", "lgfx/utility", "lgfx/Fonts") for p in sorted((GFX / d).rglob("*")) if p.suffix in (".c", ".cpp") and p.name not in ("lgfx_v1_platforms.cpp", "lgfx_v1_panel.cpp", "lgfx_v1_touch.cpp")
           and "platforms" not in p.relative_to(GFX).parts and "panel" not in p.relative_to(GFX).parts and "touch" not in p.relative_to(GFX).parts]
    ours = [SIM / "main.cpp", *(ROOT / "firmware/src" / f for f in ("creature.cpp", "scenery.cpp", "screens.cpp", "layout.cpp", "touch.cpp", "sound.cpp"))]
    cache = Path(tempfile.gettempdir()) / "tokenchonk-wasm"
    cache.mkdir(exist_ok=True)

    def compile(src):
        obj = cache / (src.parent.name + "_" + src.name + ".o")
        # The library does not change between builds; our own files always do.
        if src in ours or not obj.exists() or obj.stat().st_mtime < max(src.stat().st_mtime, Path(__file__).stat().st_mtime):
            zig("cc" if src.suffix == ".c" else "c++", *FLAGS, *([] if src.suffix == ".c" else ["-std=gnu++17", "-fno-exceptions", "-include", "Arduino.h"]),
                "-c", src, "-o", obj)
        return obj

    with ThreadPoolExecutor(4) as pool:
        objs = list(pool.map(compile, lib + ours))
    zig("c++", "-target", "wasm32-wasi", "-mexec-model=reactor", "-Os", "-s", "-Wl,--gc-sections", *objs, "-o", OUT)
    print(f"{OUT}  {OUT.stat().st_size // 1024} KB")


main()
