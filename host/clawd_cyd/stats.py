"""Experience points, badges, hats, holidays and the daily recap."""
import datetime
import json
import os
import re
import time

from . import badges, config

HATS = ["none", "beanie", "party", "cowboy", "wizard", "crown", "tophat", "santa", "witch", "leprechaun"]
UNLOCKS = {"beanie": 2, "party": 3, "cowboy": 4, "wizard": 6, "crown": 8, "tophat": 10}
TASK_XP, TEST_XP, BADGE_XP = 10, 15, 25
AWAY_DAYS = 3  # then he is excited to see you
TESTS = re.compile(r"(^|[\s;&|/\\])(pytest|jest|vitest|ctest|rspec|phpunit|tox|unittest)\b"
                   r"|\b(npm|pnpm|yarn|bun|deno|cargo|go|dotnet|mvn|gradle|gradlew|make|mix|swift|flutter|zig build)\s+(run\s+)?test\b", re.I)
PUSH = re.compile(r"\bgit(\s+-[cC]\s+(\"[^\"]*\"|\S+))*\s+push\b(?!.*--dry-run)", re.I)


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
        self.d = {"xp": 0, "day": "", "tasks": 0, "work": 0.0, "peak": 0,
                  # for good: all tasks, passing test runs (and in a row), pushes, workouts, days in a row, best game score
                  "all": 0, "tests": 0, "green": 0, "pushes": 0, "gym": 0, "days": 0, "last": "", "best": 0, "badges": []}
        self.did: set = set()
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

    def away(self) -> int:
        """Days since a task was last finished; 0 if that never happened."""
        try:
            t = self.now()
            return (datetime.date(t.tm_year, t.tm_mon, t.tm_mday) - datetime.date.fromisoformat(self.d["last"])).days
        except ValueError:
            return 0

    def mark(self, *did):
        """Something happened: see which badges that earns."""
        self.did.update(did)
        self.dirty = True
        for b in badges.earned({**self.d, "did": self.did}, self.now().tm_hour):
            if b not in self.d["badges"]:
                self.d["badges"].append(b)
                self.d["xp"] += BADGE_XP
        self.did.clear()

    def task(self, secs: float = 0):
        self.roll()
        gap = self.away()
        if gap or not self.d["last"]:
            self.d.update(days=self.d["days"] + 1 if gap == 1 else 1, last=self.d["day"])
        self.d["tasks"] += 1
        self.d["all"] += 1
        self.d["xp"] += TASK_XP
        self.mark("task", *["marathon"] * (secs >= 3600))

    def prompted(self) -> bool:
        """You are back at work. True after some days away."""
        back = self.away() >= AWAY_DAYS
        if back:
            self.mark("back")
        return back

    def command_ok(self, command: str, shaken=False):
        if PUSH.search(command):
            self.d["pushes"] += 1
            self.mark()
        if TESTS.search(command):
            self.d["xp"] += TEST_XP
            self.d["tests"] += 1
            self.d["green"] += 1
            self.mark(*["shaken"] * shaken)

    def command_failed(self, command: str):
        if TESTS.search(command):
            self.d["green"] = 0
            self.dirty = True

    def workout(self):
        self.d["gym"] += 1
        self.mark()

    def game(self, score: int):
        if score > self.d["best"]:
            self.d["best"] = score
            self.mark()

    def tick(self, secs: float, working: bool, fat: int):
        self.roll()
        if working:
            self.d["work"] += secs
            self.dirty = True
        if fat > self.d["peak"]:
            self.d["peak"] = fat
            self.mark()

    def save(self):
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d), "utf-8")
        os.replace(tmp, self.path)
        self.dirty = False
