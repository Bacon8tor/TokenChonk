"""Every animation, in order: mood, label, thousands of tokens."""
STEPS = [("idle", "Your turn", 10), ("think", "Thinking", 40), ("read", "Reading", 90), ("type", "Editing", 140),
         ("bash", "Running", 190), ("web", "Browsing", 240), ("agent", "Delegating", 290), ("wait", "Needs you", 330),
         ("error", "Oops", 350), ("done", "Done", 392), ("compact", "Working it off", 392), ("idle", "Your turn", 30),
         ("sleep", "Napping", 30)]


def frame(mood: str, label: str, k: int) -> dict:
    return {"t": "state", "s": mood, "l": label, "d": "demo", "p": "Clawd demo", "c": k * 1000, "m": 400_000, "n": 1,
            "a": 4 if mood == "agent" else 0}
