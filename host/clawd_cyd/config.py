"""Paths and the small JSON config shared by the CLI and the daemon."""
import json
import os
import secrets
from pathlib import Path

HOME = Path(os.environ.get("CLAWD_HOME", Path.home() / ".clawd-cyd"))
CONFIG = HOME / "config.json"
LOG = HOME / "daemon.log"
PORT = 47800

# The names the firmware knows (firmware/src/display.cpp and display_s3.cpp). There is one image for each chip, and it
# finds out which of these it is on.
BOARDS = {"3248S035": '3.5", ESP32-3248S035C or R', "2432S024": '2.4", ESP32-2432S024C or R', "2432S028": '2.8", ESP32-2432S028R',
          "2432S028v3": '2.8", ESP32-2432S028R with two USB ports', "JC2432W328": '2.8", Guition JC2432W328C',
          "2432S032": '3.2", ESP32-2432S032C or R'}
S3_BOARDS = {"ROUND21": '2.1" round, Waveshare ESP32-S3-LCD-Driver-Board', "ROUND28": '2.8" round, Waveshare ESP32-S3-LCD-Driver-Board'}
ALL_BOARDS = {**BOARDS, **S3_BOARDS}


def boards_for(hello: dict) -> dict:
    return S3_BOARDS if hello.get("chip") == "esp32s3" else BOARDS


DEFAULTS = {
    "link": "auto",  # auto | usb | wifi | ble
    "port": "",  # serial port override, e.g. COM5 or /dev/ttyUSB0
    "last_port": "",
    "boards": {},  # the ones paired by USB: id -> {"host": WiFi address}
    "host": "",  # WiFi address override
    "last_host": "",  # these two are from before there could be more than one board
    "device_id": "",
    "key": "",
    "clock24": False,
    "full_at": 0,  # tokens that count as 100% fat; 0 = the auto-compact window
    "approve": True,  # Allow and Deny buttons on the screen
    "sound": True,
    "volume": 2,  # 1-3
    "quiet": "22-8",  # no sounds between these hours; "" = never quiet
    "dim": True,
    "bright": 200,
    "outfit": "auto",
    "place": {},  # weather; empty = off
    "ha_url": "",
    "ha_token": "",
    "ha_buttons": [],
    "updates": True,  # ask GitHub once a day if there is a newer version
    "update_later": "",  # do not offer this version again on top of the panel
    "update_told": "",  # a notification was shown for this version
    "setup": False,  # the setup page was finished or skipped
    "ha_alert": "",  # light that flashes when Claude needs you
}


def quiet(span: str, hour: int) -> bool:
    try:
        a, b = (int(x) for x in span.split("-"))
    except ValueError:
        return False
    return a <= hour < b if a <= b else hour >= a or hour < b


def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        saved = json.loads(CONFIG.read_text("utf-8"))
        cfg.update({"setup": bool(saved.get("device_id")), **saved})  # already in use before there was a setup page
    except (OSError, ValueError, AttributeError):
        pass
    if not cfg["boards"]:
        cfg["boards"] = {cfg["device_id"]: {"host": cfg["last_host"]}} if cfg["device_id"] else {}
    if not cfg["key"]:
        cfg["key"] = secrets.token_hex(16)
        save(cfg)
    return cfg


def save(cfg: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG)
