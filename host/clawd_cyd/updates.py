"""Finds a newer release on GitHub, and on Windows downloads its setup file and runs it. Only after a click."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import __version__, config

FEED = "https://api.github.com/repos/Bacon8tor/TokenChonk/releases/latest"
SITE = "https://github.com/Bacon8tor/TokenChonk/releases"
LARGEST = 200 << 20
AGENT = {"User-Agent": "TokenChonk"}  # GitHub wants one; nothing else about this computer is sent


class UpdateError(Exception):
    pass


def installed() -> bool:
    """Did the Windows installer put this copy here? Others are updated by hand."""
    return sys.platform == "win32" and (Path(sys.executable).parent.parent / "unins000.exe").exists()


def newer(a: str, b: str = __version__) -> bool:
    return [int(x) for x in a.split(".")] > [int(x) for x in b.split(".")]


def asset(version: str) -> str:
    return f"TokenChonk-Setup-{version}.zip"


def latest() -> dict:
    """The version and checksum of the newest release. The version is only digits and dots, so it is safe in names."""
    try:
        with urllib.request.urlopen(urllib.request.Request(FEED, headers=AGENT), timeout=15) as r:
            d = json.loads(r.read(4 << 20))
        version = d["tag_name"].removeprefix("v")
        if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version):
            raise ValueError
        file = next((f for f in d["assets"] if f["name"] == asset(version)), {})
        sha = re.fullmatch(r"sha256:([0-9a-f]{64})", file.get("digest") or "")
        return {"version": version, "sha": sha[1] if sha else ""}
    except urllib.error.HTTPError as e:
        raise UpdateError(f"GitHub answered with error {e.code}") from None
    except OSError:
        raise UpdateError("GitHub could not be reached") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UpdateError("GitHub's answer was not understood") from None


def folder() -> Path:
    return config.HOME / "update"


def clean():
    shutil.rmtree(folder(), ignore_errors=True)


def download(release: dict, progress) -> Path:
    """The setup file, checked. progress gets a percentage, and may raise to stop."""
    version, sha = release["version"], release["sha"]
    if not sha:
        raise UpdateError("this release has no setup file with a checksum; get it from GitHub")
    clean()
    folder().mkdir(parents=True, exist_ok=True)
    packed, setup, seen, size = folder() / "setup.zip", folder() / asset(version).replace(".zip", ".exe"), hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{SITE}/download/v{version}/{asset(version)}", headers=AGENT), timeout=30) as r, \
                packed.open("wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while block := r.read(1 << 18):
                size += len(block)
                if size > LARGEST:
                    raise UpdateError("the download is too large")
                seen.update(block)
                f.write(block)
                progress(min(99, 100 * size // total) if total else 0)
        if seen.hexdigest() != sha:
            raise UpdateError("the download was damaged; try again")
        with zipfile.ZipFile(packed) as z:
            info = z.getinfo(setup.name)
            if info.file_size > LARGEST:
                raise UpdateError("the setup file is too large")
            with z.open(info) as a, setup.open("wb") as b:
                shutil.copyfileobj(a, b)
        packed.unlink()
        return setup
    except UpdateError:
        clean()
        raise
    except urllib.error.HTTPError as e:
        raise UpdateError(f"the download failed with error {e.code}") from None
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        raise UpdateError("the download failed: " + str(getattr(e, "reason", e))) from None


def launch(setup: Path) -> subprocess.Popen:
    """Setup stops this program, replaces it and starts the new one. /SILENT still shows its progress and any problem."""
    return subprocess.Popen([str(setup), "/SILENT", "/NORESTART", "/SP-"], cwd=str(config.HOME), close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
