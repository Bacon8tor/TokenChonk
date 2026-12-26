"""How many tokens a session holds, and how many count as full."""
import json
import os
import re
from pathlib import Path

TAIL = 512 * 1024


def _entries_backwards(path: Path):
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        start = max(0, size - TAIL)
        f.seek(start)
        lines = f.read().split(b"\n")
    if start:
        lines = lines[1:]  # first line is probably cut in half
    for line in reversed(lines):
        if b'"usage"' not in line and b"compact_boundary" not in line:
            continue
        try:
            yield json.loads(line)
        except ValueError:
            continue


def first_folder(path) -> str:
    """Where the session started; hooks report wherever its shell has wandered to since."""
    try:
        with open(path, "rb") as f:
            for line in f.read(TAIL).split(b"\n"):
                if b'"cwd"' in line:
                    try:
                        cwd = json.loads(line).get("cwd")
                    except (ValueError, AttributeError):
                        continue
                    if isinstance(cwd, str) and cwd:
                        return cwd
    except OSError:
        pass
    return ""


def read_transcript(path) -> tuple[int, str] | None:
    """(tokens in context, model) from the newest main-thread reply."""
    try:
        for e in _entries_backwards(Path(path)):
            if e.get("isSidechain"):
                continue
            if e.get("subtype") == "compact_boundary":
                meta = e.get("compactMetadata") or {}
                return int(meta.get("postTokens") or 0), ""
            msg = e.get("message")
            if e.get("type") != "assistant" or not isinstance(msg, dict):
                continue
            u = msg.get("usage")
            if not isinstance(u, dict) or msg.get("model") == "<synthetic>":
                continue
            keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
            return sum(int(u.get(k) or 0) for k in keys), msg.get("model") or ""
    except OSError:
        pass
    return None


def _tokens(v) -> int:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*", str(v or ""))
    if not m:
        return 0
    n = float(m[1]) * {"": 1, "k": 1e3, "m": 1e6}[m[2].lower()]
    return int(n * 1000 if not m[2] and 100 <= n <= 1000 else n)


def model_window(model: str) -> int:
    """Context window by model name, for when the hook does not report one."""
    if "[1m]" in model:
        return 1_000_000
    m = re.search(r"claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d{1,2})(?!\d))?", model)
    if not m:
        return 200_000
    family, ver = m[1], (int(m[2]), int(m[3] or 0))
    native = {"opus": (4, 7), "sonnet": (5, 0), "haiku": (5, 5)}.get(family, (0, 0))
    return 1_000_000 if ver >= native else 200_000


def full_at(window: int, model: str, settings: dict, env=os.environ) -> int:
    """The auto-compact window: the point where Claude Code slims the context."""
    if env.get("CLAUDE_CODE_DISABLE_1M_CONTEXT") == "1" or (settings.get("env") or {}).get("CLAUDE_CODE_DISABLE_1M_CONTEXT") == "1":
        window = min(window, 200_000)
    base = re.sub(r"\[.*?\]|-\d{8}$", "", model)
    per_model = (settings.get("modelSettings") or {}).get(base) or {}
    for v in (
        env.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"),
        (settings.get("env") or {}).get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"),
        per_model.get("autoCompactWindow"),
        settings.get("autoCompactWindow"),
    ):
        n = _tokens(v)
        if n:
            return min(max(n, 100_000), window)
    # Default "auto": models with a native 1M window compact near 400k.
    return 400_000 if window >= 1_000_000 and model_window(base) >= 1_000_000 else window
