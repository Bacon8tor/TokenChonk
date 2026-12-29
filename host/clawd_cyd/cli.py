"""clawd: command line for the CYD desk buddy."""
import argparse
import ctypes
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from . import config, demo, outside, stats, tray

SETTINGS = Path.home() / ".claude" / "settings.json"
URL = f"http://127.0.0.1:{config.PORT}"
EVENTS = ["UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest", "Notification",
          "SubagentStart", "SubagentStop", "PreCompact", "PostCompact", "Stop", "StopFailure", "Interrupt", "SessionEnd"]


def call(path, body=None, timeout=10):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data, {"Content-Type": "application/json"})
    # Skip any system proxy: this never leaves the machine.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        raise SystemExit("clawd: " + (json.loads(raw).get("error", "") if raw else f"error {e.code}"))


def running() -> bool:
    try:
        call("/status", timeout=1)
        return True
    except OSError:
        return False


def background_python() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if sys.platform == "win32" and w.exists() else exe)


def start(wait=6.0) -> bool:
    if running():
        return True
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
              cwd=str(Path.home()))
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([background_python(), "-m", "clawd_cyd", "daemon"], **kw)
    end = time.time() + wait
    while time.time() < end:
        if running():
            return True
        time.sleep(0.15)
    return False


def need_daemon():
    if not start():
        raise SystemExit(f"clawd: the background process did not start; see {config.LOG}")


# ---- Claude Code hooks ----------------------------------------------------
def is_ours(hook: dict) -> bool:
    return hook.get("url") == URL + "/hook" or "clawd_cyd" in (hook.get("args") or [])


def without_ours(hooks: dict) -> dict:
    out = {}
    for event, groups in hooks.items():
        kept = []
        for g in groups:
            rest = [h for h in g.get("hooks", []) if not is_ours(h)]
            if rest or not g.get("hooks"):
                kept.append({**g, "hooks": rest})
        if kept:
            out[event] = kept
    return out


def with_ours(hooks: dict) -> dict:
    out = without_ours(hooks)
    # Starts the background process if needed; later events are plain local POSTs.
    boot = {"type": "command", "command": background_python(), "args": ["-m", "clawd_cyd", "session-start"], "timeout": 15,
            "async": True}
    out.setdefault("SessionStart", []).append({"hooks": [boot]})
    for ev in EVENTS:
        # A permission prompt stays open while you decide on the screen; the rest are instant.
        wait = 300 if ev == "PermissionRequest" else 2
        out.setdefault(ev, []).append({"hooks": [{"type": "http", "url": URL + "/hook", "timeout": wait}]})
    return out


def plain_path(exe: Path) -> str:
    """Without spaces if Windows has a short name for it: quoting differs between the shells that may run this."""
    if sys.platform == "win32" and " " in str(exe):
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(str(exe), buf, 1024):
            return Path(buf.value).as_posix()
    return exe.as_posix()


def status_line() -> dict:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":  # the background process; that one cannot print
        exe = exe.with_name("python.exe")
    exe = plain_path(exe)
    return {"type": "command", "command": (f'"{exe}"' if " " in exe else exe) + " -m clawd_cyd statusline"}


def our_status_line(data: dict) -> bool:
    return "clawd_cyd statusline" in str((data.get("statusLine") or {}).get("command", ""))


def edit_settings(change, line=None):
    """line: True adds our status line unless there is another one, False removes ours."""
    data = {}
    if SETTINGS.exists():
        try:
            data = json.loads(SETTINGS.read_text("utf-8-sig"))
        except ValueError:
            raise SystemExit(f"clawd: {SETTINGS} is not valid JSON; fix it first")
        backup = SETTINGS.with_name("settings.json.before-clawd")
        if not backup.exists():
            shutil.copy2(SETTINGS, backup)
    hooks = change(data.get("hooks") or {})
    data.pop("hooks", None)
    if hooks:
        data["hooks"] = hooks
    if line and (our_status_line(data) or not data.get("statusLine")):
        data["statusLine"] = status_line()
    elif line is False and our_status_line(data):
        del data["statusLine"]
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_name("settings.json.clawd-tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
    tmp.replace(SETTINGS)


# ---- commands -------------------------------------------------------------
def cmd_install(a):
    edit_settings(with_ours, True)
    need_daemon()
    print(f"Hooks added to {SETTINGS}. Sessions you start from now on will show up on the screen.")


def cmd_uninstall(a):
    edit_settings(without_ours, False)
    stop()
    print("Hooks removed and background process stopped.")


def cmd_session_start(a):
    raw = sys.stdin.buffer.read() if sys.stdin else b""
    if start() and raw:
        try:
            call("/hook", json.loads(raw))
        except (ValueError, OSError):
            pass


def cmd_statusline(a):
    """Claude Code pipes plan usage in here; it also makes a small status line."""
    try:
        data = json.loads(sys.stdin.buffer.read())
        lim = data.get("rate_limits") or {}
        if running():
            call("/limits", {"rate_limits": lim}, timeout=1)
        bits = [f"{name} {round(lim[k]['used_percentage'])}%" for k, name in (("five_hour", "5h"), ("seven_day", "week")) if k in lim]
        print(" | ".join([(data.get("model") or {}).get("display_name", "Claude")] + bits))
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        print("clawd")


def setting(**kw):
    need_daemon()
    call("/config", kw)


def cmd_status(a):
    if not running():
        raise SystemExit("Background process: not running (start it with: clawd start)")
    s = call("/status")
    if a.json:
        return print(json.dumps(s, indent=2))
    st = s["state"]
    print(f"Link:    {', '.join(b['link'] for b in s['boards']) or 'not connected'} (mode: {s['mode']})")
    if s["error"]:
        print(f"Problem: {s['error']}")
    for one in s["boards"]:
        b = one["board"]
        print(f"Board:   Clawd-{b.get('id')}, {b.get('board') or 'older firmware'}, firmware {b.get('fw')}, WiFi {b.get('wifi')}"
              + (f", shows {one['project'] or 'no session'}" if len(s["boards"]) > 1 else ""))
        if b.get("touch") == "none":
            print("Touch:   this screen has none, so permission prompts are answered on the PC")
        if b.get("ready") is False:
            print("Touch:   off until you tap the crosses: clawd calibrate")
    print(f"Showing: {st['p']}: {st['l']} {st['d']}".rstrip())
    x = s["extras"]
    print(f"Level:   {x['lv']} ({x['xp']}% to next), hat: {s['outfit']}")
    print(f"Today:   {x['rc'][0]} tasks, {x['rc'][1]} minutes of work, peak {x['rc'][2]}% fat")
    print(f"Limits:  5-hour {x['u'][0]}%, weekly {x['u'][2]}%" if x["u"] else "Limits:  no data yet (comes from Claude Code in a terminal)")
    print(f"Badges:  {x['bg'][0]} of {x['bg'][1]}" + (f", newest: {x['bn']}" if x["bn"] else "") + f"   Days in a row: {x['ds']}")
    print(f"Approve: {'on' if s['approve'] else 'off'}   Weather: {s['place'] or 'off'} {x['tp']}".rstrip())
    print(f"Context: {st['c']:,} of {st['m']:,} tokens ({100 * st['c'] // max(1, st['m'])}%)")


def cmd_wifi(a):
    need_daemon()
    if a.off:
        call("/board", {"t": "wifi", "ssid": "", "pass": "", "id": a.on})
        return print("WiFi turned off on the board.")
    ssid = a.ssid or input("WiFi name (2.4 GHz): ").strip()
    if not ssid:
        raise SystemExit("clawd: no WiFi name given")
    password = getpass.getpass("WiFi password (blank if open): ")
    ident = call("/board", {"t": "wifi", "ssid": ssid, "pass": password, "id": a.on})["id"]
    print("Sent over USB. Connecting", end="", flush=True)
    for _ in range(20):
        time.sleep(1)
        print(".", end="", flush=True)
        st = call("/hello", {"id": ident}).get("wifi", "")
        if st[:1].isdigit():
            return print(f"\nConnected at {st}. Unplug the cable, or run: clawd link wifi")
    raise SystemExit(f"\nclawd: still {st}. Check the name and password, and that the network is 2.4 GHz.")


def cmd_link(a):
    need_daemon()
    call("/link", {"link": a.kind})
    for _ in range(30):
        time.sleep(1)
        s = call("/status")
        if s["boards"] and all(a.kind in ("auto", b["link"]) for b in s["boards"]):
            return print(f"Connected over {', '.join(b['link'] for b in s['boards'])}.")
    raise SystemExit(f"clawd: not connected yet: {s['error']}")


def cmd_demo(a):
    need_daemon()
    try:
        for step in demo.STEPS:
            print(f"  {step[1]:15} {step[2]}k / 400k")
            call("/demo", demo.frame(*step))
            time.sleep(a.secs)
    finally:
        call("/demo", {})


def cmd_clock(a):
    setting(clock24=a.hours == "24")


def cmd_approve(a):
    setting(approve=a.state == "on")


def cmd_dim(a):
    setting(dim=a.state == "on")


def cmd_sound(a):
    if a.what in ("on", "off"):
        setting(sound=a.what == "on")
    elif a.what == "quiet":
        if a.value != "off" and not re.fullmatch(r"([01]?\d|2[0-3])-([01]?\d|2[0-3])", a.value or ""):
            raise SystemExit("clawd: give hours like 22-8, or off")
        setting(quiet="" if a.value == "off" else a.value)
    else:
        if a.value not in ("1", "2", "3"):
            raise SystemExit("clawd: volume is 1, 2 or 3")
        setting(volume=int(a.value))


def cmd_outfit(a):
    need_daemon()
    lv, need = call("/status")["extras"]["lv"], stats.UNLOCKS.get(a.hat, 1)
    if lv < need:
        raise SystemExit(f"clawd: {a.hat} unlocks at level {need}; he is level {lv}")
    setting(outfit=a.hat)


def cmd_weather(a):
    if a.place == "off":
        setting(place={})
        return print("Weather off.")
    try:
        p = outside.find_place(a.place)
        if a.units:
            p["unit"] = a.units
        setting(place=p)
        print(f"{p['name']}: {outside.weather(p)[1]}")
    except outside.OutsideError as e:
        raise SystemExit(f"clawd: weather: {e}")


def cmd_ha(a):
    if a.what == "off":
        setting(ha_url="", ha_token="", ha_buttons=[], ha_alert="")
        return print("Home Assistant disconnected and its token deleted from this computer.")
    if a.what == "alert" and a.args == ["off"]:
        return setting(ha_alert="")
    if a.what == "setup":
        url = input("Home Assistant address (like http://homeassistant.local:8123): ").strip()
        token = getpass.getpass("Long-lived access token (from your HA profile page, Security tab): ").strip()
    else:
        cfg = config.load()
        url, token = cfg["ha_url"], cfg["ha_token"]
    if not url.startswith(("http://", "https://")) or not token:
        raise SystemExit("clawd: run 'clawd ha setup' first, with a full address")
    try:
        names = outside.ha_names(url, token)
    except (outside.OutsideError, ValueError) as e:
        raise SystemExit(f"clawd: Home Assistant: {e}")
    if a.what == "setup":
        setting(ha_url=url, ha_token=token)
        print("Connected. Things you can put on the screen:")
        for i, n in sorted(names.items()):
            print(f"  {i:40} {n}")
        return print("Next: clawd ha buttons ID [ID ...]   and optionally: clawd ha alert light.ID")
    bad = [i for i in a.args if i not in names]
    if bad or not a.args:
        raise SystemExit(f"clawd: not found in Home Assistant: {', '.join(bad) or '(nothing given)'}")
    if a.what == "buttons":
        setting(ha_buttons=[{"id": i, "name": names[i]} for i in a.args[:4]])
    else:
        if not a.args[0].startswith("light."):
            raise SystemExit("clawd: the alert has to be a light")
        setting(ha_alert=a.args[0])


def cmd_board(a):
    need_daemon()
    if not a.name:
        b = call("/hello", {"id": a.on})
        print(f"Clawd-{b.get('id')} is a {b.get('board', '?')}" + {True: ", found by itself", False: ", as you chose"}.get(b.get("auto"), ""))
        return print("\n".join(["Choose with: clawd board NAME", *(f"  {k:12} {v}" for k, v in {"auto": "find out by itself", **config.boards_for(b)}.items())]))
    call("/board", {"t": "board", "v": "" if a.name == "auto" else a.name, "c": a.invert + 2 * a.swap_colors + 4 * a.mirror, "id": a.on})
    print("Saved. The board is restarting.")


def cmd_calibrate(a):
    need_daemon()
    call("/board", {"t": "cal", "id": a.on})
    print("Tap the crosses on the screen, one after the other.")


def cmd_simple(msg):
    def f(a):
        need_daemon()
        call("/board", dict(msg, id=a.on, **({"v": a.value} if msg["t"] == "bright" else {})))
    return f


def app_window(url: str, size="1080,860"):
    """A window without tabs or address bar if a Chromium browser is around, else the normal browser."""
    roots = [os.environ.get(v, "") for v in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")]
    paths = [Path(r, p) for p in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe") for r in roots if r]
    names = ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser")
    exe = next((str(p) for p in paths if p.exists()), None) or next(filter(None, map(shutil.which, names)), None)
    if exe:
        subprocess.Popen([exe, f"--app={url}", f"--window-size={size}"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)


def open_panel():
    tray.to_front("TokenChonk") or app_window(URL + "/")  # the page titles


def open_pet():
    tray.to_front("Clawd") or app_window(URL + "/pet", "500,370")


def shortcut() -> Path:
    if sys.platform != "win32":
        f = Path.home() / ".local/share/applications/tokenchonk.desktop"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f'[Desktop Entry]\nType=Application\nName=TokenChonk\nExec="{sys.executable}" -m clawd_cyd gui\n'
                     "Categories=Utility;\n", "utf-8")
        return f
    # Paths go in through the environment so odd characters cannot break the script.
    script = ("$s=(New-Object -ComObject WScript.Shell); $f=Join-Path $s.SpecialFolders('Desktop') 'TokenChonk.lnk';"
              "$l=$s.CreateShortcut($f); $l.TargetPath=$env:CLAWD_EXE; $l.Arguments='-m clawd_cyd gui'; $l.Save(); $f")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                       env={**os.environ, "CLAWD_EXE": background_python()})
    if r.returncode or not r.stdout.strip():
        raise SystemExit("clawd: could not make the shortcut")
    return Path(r.stdout.strip())


def cmd_gui(a):
    if a.shortcut:
        return print(f"Created {shortcut()}")
    need_daemon()
    open_panel()


def cmd_pet(a):
    need_daemon()
    open_pet()


def cmd_start(a):
    need_daemon()
    print("Running.")


def stop():
    """Asks it to finish, and waits until its files are free."""
    if not running():
        return
    pid = call("/status").get("pid")
    k = ctypes.windll.kernel32 if sys.platform == "win32" else None
    if k:
        k.OpenProcess.restype, k.WaitForSingleObject.argtypes = ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_uint32)
        k.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k.OpenProcess(0x100000, False, pid) if k and pid else None  # SYNCHRONIZE
    call("/stop", {})
    if handle:
        k.WaitForSingleObject(handle, 30_000)
        k.CloseHandle(handle)
    end = time.time() + 30
    while running() and time.time() < end:
        time.sleep(0.2)


def cmd_stop(a):
    stop()
    print("Stopped.")


def cmd_refresh(a):
    """After an install or update: point existing hooks at this copy and run it."""
    stop()
    try:
        hooks = json.loads(SETTINGS.read_text("utf-8-sig")).get("hooks") or {}
        if without_ours(hooks) != hooks:
            edit_settings(with_ours, True)
    except (OSError, ValueError, AttributeError):
        pass
    need_daemon()


def cmd_daemon(a):
    from . import daemon
    daemon.run(a.foreground)


def main(argv=None):
    p = argparse.ArgumentParser(prog="clawd", description="Claude Code desk buddy for the ESP32 CYD")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(name, fn, help=None):
        q = sub.add_parser(name, **({"help": help} if help else {}))
        q.set_defaults(fn=fn)
        return q

    add("install", cmd_install, "add the Claude Code hooks and start")
    add("uninstall", cmd_uninstall, "remove the hooks and stop")
    add("status", cmd_status, "show the connection and current state").add_argument("--json", action="store_true")
    add("link", cmd_link, "choose the connection").add_argument("kind", choices=["auto", "usb", "wifi", "ble"])
    q = add("wifi", cmd_wifi, "put the board on your WiFi (needs USB once)")
    q.add_argument("ssid", nargs="?")
    q.add_argument("--off", action="store_true")
    add("demo", cmd_demo, "play every animation").add_argument("--secs", type=float, default=5)
    add("clock", cmd_clock, "12 or 24 hour clock").add_argument("hours", choices=["12", "24"])
    add("approve", cmd_approve, "Allow and Deny buttons on the screen").add_argument("state", choices=["on", "off"])
    q = add("sound", cmd_sound, "on, off, 'quiet 22-8' or 'volume 1-3'")
    q.add_argument("what", choices=["on", "off", "quiet", "volume"])
    q.add_argument("value", nargs="?")
    add("dim", cmd_dim, "dim the screen at night").add_argument("state", choices=["on", "off"])
    add("outfit", cmd_outfit, "choose his hat").add_argument("hat", choices=["auto", "none", *stats.UNLOCKS])
    q = add("weather", cmd_weather, "real weather for a town, or 'off'")
    q.add_argument("place")
    q.add_argument("--units", choices=["c", "f"])
    q = add("ha", cmd_ha, "Home Assistant: setup, buttons, alert, off")
    q.add_argument("what", choices=["setup", "buttons", "alert", "off"])
    q.add_argument("args", nargs="*")
    q = add("board", cmd_board, "show or choose the board type (needs USB)")
    q.add_argument("name", nargs="?", choices=["auto", *config.ALL_BOARDS])
    q.add_argument("--invert", action="store_true", help="if the colors look like a negative")
    q.add_argument("--swap-colors", action="store_true", help="if red and blue are swapped")
    q.add_argument("--mirror", action="store_true", help="if the picture is mirrored")
    add("calibrate", cmd_calibrate, "set up touch by tapping crosses on the screen")
    add("flip", cmd_simple({"t": "flip"}), "rotate the screen 180 degrees")
    add("poke", cmd_simple({"t": "poke"}), "poke him")
    add("bright", cmd_simple({"t": "bright"}), "set brightness, 5-255").add_argument("value", type=int)
    add("gui", cmd_gui, "open the control panel").add_argument("--shortcut", action="store_true",
                                                               help="put an icon on the desktop (Linux: in the app menu)")
    add("pet", cmd_pet, "Clawd in a small window; needs no board")
    add("start", cmd_start, "start the background process")
    add("stop", cmd_stop, "stop the background process")
    add("refresh", cmd_refresh)
    add("daemon", cmd_daemon).add_argument("--foreground", action="store_true")
    add("session-start", cmd_session_start)
    add("statusline", cmd_statusline)
    for name in ("wifi", "board", "calibrate", "flip", "poke", "bright"):
        sub.choices[name].add_argument("--on", metavar="ID", default="", help="with several boards: which one, such as 64B2 (see clawd status)")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except SystemExit as e:
        if sys.platform == "win32" and sys.stderr is None and a.cmd == "gui":  # opened from an icon: nowhere to print
            ctypes.windll.user32.MessageBoxW(None, str(e), "TokenChonk", 0x30)
        raise
