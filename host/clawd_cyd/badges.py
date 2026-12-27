"""Badges: small one-time rewards. The order is the order they are listed in."""

# id: (name, what it takes). Names go on the screen, so plain ASCII and at most 22 characters.
BADGES = {
    "first": ("First bite", "Finish a task"),
    "tasks100": ("Hundred helpings", "Finish 100 tasks"),
    "tasks1000": ("All you can eat", "Finish 1,000 tasks"),
    "tests10": ("Lab assistant", "10 passing test runs"),
    "tests100": ("100 tests passed", "100 passing test runs"),
    "green10": ("On a roll", "10 passing test runs in a row"),
    "shaken": ("Shook it off", "Pass a test run after three failures"),
    "push": ("Lift-off", "Push to git"),
    "push50": ("Frequent flyer", "Push to git 50 times"),
    "full98": ("Survived 98% context", "Fill the context to 98%"),
    "gym10": ("Gym rat", "Work it off 10 times"),
    "crew": ("Team lead", "Run five agents at once"),
    "marathon": ("Marathon", "One task that takes an hour"),
    "owl": ("Coded past 2 AM", "Finish a task between 2 and 5 AM"),
    "days7": ("Regular", "Finish a task 7 days in a row"),
    "days30": ("Part of the furniture", "Finish a task 30 days in a row"),
    "back": ("Good to be back", "Return after three days away"),
    "catch25": ("Token catcher", "Score 25 in the falling tokens game"),
}


def earned(d: dict, hour: int) -> list[str]:
    """What the counters are good for. The one-off moments are marked where they happen, in d["did"]."""
    did = d["did"]
    rules = {
        "first": d["all"] >= 1, "tasks100": d["all"] >= 100, "tasks1000": d["all"] >= 1000,
        "tests10": d["tests"] >= 10, "tests100": d["tests"] >= 100, "green10": d["green"] >= 10,
        "push": d["pushes"] >= 1, "push50": d["pushes"] >= 50, "full98": d["peak"] >= 98, "gym10": d["gym"] >= 10,
        "owl": "task" in did and 2 <= hour < 5, "days7": d["days"] >= 7, "days30": d["days"] >= 30, "catch25": d["best"] >= 25,
        **{k: k in did for k in ("shaken", "crew", "marathon", "back")},
    }
    return [k for k in BADGES if rules[k]]
