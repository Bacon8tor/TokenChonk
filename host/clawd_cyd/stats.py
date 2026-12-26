"""Experience points, hats, holidays and the daily recap."""
import json
import os
import re
import time

from . import config

HATS = ["none", "beanie", "party", "cowboy", "wizard", "crown", "tophat", "santa", "witch", "leprechaun"]
UNLOCKS = {"beanie": 2, "party": 3, "cowboy": 4, "wizard": 6, "crown": 8, "tophat": 10}
TASK_XP, TEST_XP = 10, 15
TESTS = re.compile(r"(^|[\s;&|/\\])(pytest|jest|vitest|ctest|rspec|phpunit|tox|unittest)\b"
                   r"|\b(npm|pnpm|yarn|bun|deno|cargo|go|dotnet|mvn|gradle|gradlew|make|mix|swift|flutter|zig build)\s+(run\s+)?test\b", re.I)


def level(xp: int) -> tuple[int, int]:
    """(level, percent of the way to the next). Each level costs 50 more than the last."""
    n = 1
    while xp >= 50 * n:
        xp -= 50 * n
        n += 1
    return n, 100 * xp // (50 * n)


def holiday(m: int, d: int) -> int:
    """1 Christmas, 2 New Year, 3 Valentine's, 4 St Patrick's, 5 Halloween."""
    if m == 12 and 15 <= d <= 30:
        return 1
    if (m, d) in ((12, 31), (1, 1)):
        return 2
    return {(2, 14): 3, (3, 17): 4}.get((m, d), 5 if m == 10 and d >= 25 else 0)


def hat(choice: str, lv: int, hol: int) -> int:
    if choice != "auto":
        return HATS.index(choice) if choice in HATS and lv >= UNLOCKS.get(choice, 99 if choice != "none" else 0) else 0
    if hol in (1, 2, 4, 5):
        return HATS.index({1: "santa", 2: "party", 4: "leprechaun", 5: "witch"}[hol])
    return max((HATS.index(h) for h, need in UNLOCKS.items() if lv >= need), default=0)


def next_hat(choice: str, lv: int) -> str:
    owned = ["auto", "none"] + [h for h, need in UNLOCKS.items() if lv >= need]
    return owned[(owned.index(choice) + 1) % len(owned)] if choice in owned else "auto"


class Stats:
    def __init__(self, path=None, now=time.localtime):
        self.path, self.now, self.dirty = path or config.HOME / "stats.json", now, False
        self.d = {"xp": 0, "day": "", "tasks": 0, "work": 0.0, "peak": 0}
        try:
            got = json.loads(self.path.read_text("utf-8"))
            self.d.update({k: type(v)(got[k]) for k, v in self.d.items() if k in got})
        except (OSError, ValueError, TypeError):
            pass
        self.roll()

    def roll(self):
        day = time.strftime("%Y-%m-%d", self.now())
        if self.d["day"] != day:
            self.d.update(day=day, tasks=0, work=0.0, peak=0)
            self.dirty = True

    def task(self):
        self.roll()
        self.d["tasks"] += 1
        self.d["xp"] += TASK_XP
        self.dirty = True

    def command_ok(self, command: str):
        if TESTS.search(command):
            self.d["xp"] += TEST_XP
            self.dirty = True

    def tick(self, secs: float, working: bool, fat: int):
        self.roll()
        if working:
            self.d["work"] += secs
            self.dirty = True
        if fat > self.d["peak"]:
            self.d["peak"] = fat
            self.dirty = True

    def save(self):
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d), "utf-8")
        os.replace(tmp, self.path)
        self.dirty = False
