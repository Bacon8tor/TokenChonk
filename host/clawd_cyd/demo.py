"""Every animation, in order: mood, label, thousands of tokens, then what is special about it (see sessions.py)."""
STEPS = [("idle", "Your turn", 10), ("think", "Thinking", 40), ("read", "Reading", 90), ("type", "Editing", 140),
         ("read", "Searching", 160, 3), ("bash", "Running", 190), ("bash", "Testing", 200, 1), ("bash", "Pushing", 210, 2), ("web", "Browsing", 240), ("agent", "Delegating", 290), ("wait", "Needs you", 330),
         ("error", "Oops", 350), ("think", "Grumpy", 355, 0, 2), ("think", "Proud", 360, 0, 1), ("done", "Done", 392), ("compact", "Working it off", 392), ("idle", "Your turn", 30),
         ("think", "Good to see you", 30, 0, 3), ("sleep", "Napping", 30)]


def frame(mood: str, label: str, k: int, act=0, vibe=0) -> dict:
    return {"t": "state", "s": mood, "l": label, "d": "demo", "p": "Clawd demo", "c": k * 1000, "m": 400_000, "n": 1,
            "a": 4 if mood == "agent" else 0, "x": act, "v": vibe}
