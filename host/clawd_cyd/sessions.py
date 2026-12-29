"""Turns Claude Code hook events into the one state shown on the screen."""
import re
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath

from . import context, stats as rules

DONE_SECS = 12
ERROR_SECS = 6
SLEEP_SECS = 2 * 60  # then the clock screen
ASKED_SECS = 10 * 60  # an unanswered question stops hiding other sessions after this long
AGENT_LOST_SECS = 15 * 60
FORGET_SECS = 6 * 3600
TOOL_MIN_SECS = 2  # keep quick tools on screen long enough to see
PIN_SECS = 3 * 60  # a session picked on the screen stays up this long
BIG_MEAL = 10_000  # tokens
# What he is fed, by the kind of tool that filled the context: sandwich, sushi, hot dog, donut.
FOOD = {"read": 1, "web": 2, "bash": 3, "type": 4}
PIZZA = 5
WORKING = ("think", "type", "bash", "read", "web", "agent", "compact", "error")
STUCK_SECS = 20 * 60  # busy with no events for this long: assume it was killed

TOOLS = [
    (r"(Edit|MultiEdit|Write|NotebookEdit)$", "type", "Editing"),
    (r"(Bash|PowerShell|BashOutput|KillShell|Monitor)$", "bash", "Running"),
    (r"(Read|Glob|Grep|LS|NotebookRead|ToolSearch|Skill)$", "read", "Reading"),
    (r"(WebFetch|WebSearch)$", "web", "Browsing"),
    (r"(Task|Agent)$", "agent", "Delegating"),
    (r"(AskUserQuestion|ExitPlanMode)$", "wait", "Needs you"),
    (r"mcp__.*(browser|chrome|web|search|fetch)", "web", "Browsing"),
    (r"mcp__", "web", "Using a tool"),
]


# What he acts out on top of the tool: 1 tests in a lab coat, 2 a rocket for git push, 3 a detective searching.
TEST, PUSH, SEARCH = 1, 2, 3
ACT_LABELS = {TEST: "Testing", PUSH: "Pushing", SEARCH: "Searching"}
ACT_MIN_SECS = 5
SEARCHING = re.compile(r"^\s*(cd\s+(\"[^\"]*\"|\S+)\s*(&&|;)\s*)?(rg|grep|egrep|git grep|ag|ack|find|findstr|select-string)\s", re.I)
# How things are going: 1 proud, 2 grumpy, 3 excited to see you again.
PROUD, GRUMPY, EXCITED = 1, 2, 3
ROW = 3  # this many passing test runs, or failures, in a row
MOOD_SECS = 15 * 60
BACK_SECS = 90


def act_for(tool: str, inp) -> int:
    cmd = inp.get("command") if isinstance(inp, dict) else None
    if isinstance(cmd, str):
        return TEST if rules.TESTS.search(cmd) else PUSH if rules.PUSH.search(cmd) else SEARCH if SEARCHING.search(cmd) else 0
    return SEARCH if tool in ("Grep", "Glob", "WebSearch", "ToolSearch") else 0


def ascii_text(s, n: int) -> str:
    return re.sub(r"[^\x20-\x7e]+", "?", str(s or "")).strip()[:n]


def basename(p) -> str:
    p = str(p or "").rstrip("/\\")
    return (PureWindowsPath(p) if "\\" in p else PurePosixPath(p)).name


def asks(reply) -> bool:
    """Whether a finished reply ends with a question to the user."""
    lines = str(reply or "").rstrip().splitlines()
    return bool(lines) and lines[-1].rstrip(" *_`\"')").endswith(("?", "\uff1f"))


def describe(tool: str, inp: dict) -> tuple[str, str, str]:
    mood, label = "think", "Working"
    for pat, m, l in TOOLS:
        if re.match(pat, tool, re.I):
            mood, label = m, l
            break
    inp = inp if isinstance(inp, dict) else {}
    # Only a file name or Claude's own description goes out, never commands or contents.
    detail = basename(inp.get("file_path") or inp.get("notebook_path")) or inp.get("description") or ""
    if not detail and tool.startswith("mcp__"):
        detail = tool.split("__")[-1].replace("_", " ")
    return mood, label, detail or tool


@dataclass
class Session:
    id: str
    project: str = "Claude"
    named: bool = False
    mood: str = "idle"
    label: str = "Ready"
    detail: str = ""
    used: int = 0
    model: str = ""
    window: int = 0
    transcript: str = ""
    busy: bool = False
    agents: dict = field(default_factory=dict)  # id -> last heard from
    agent_detail: str = ""
    changed: float = 0
    seen: float = 0
    error_until: float = 0
    tool: tuple = ()
    tool_at: float = -1e9
    food: int = 0
    worked: bool = False  # used a tool since the last prompt
    act: int = 0  # goes with tool
    begun: float = 0  # the task
    ended: float = 0  # 0 = still at it
    passes: int = 0  # test runs in a row
    passed_at: float = 0
    fails: list = field(default_factory=list)  # when; cleared by a passing test run


class Tracker:
    def __init__(self, clock=time.time, settings=lambda: {}, full_override=0, stats=None):
        self.clock, self.settings, self.full_override, self.stats = clock, settings, full_override, stats
        self.pin, self.pin_at, self.session = "", 0.0, ""  # Clawd in the browser
        self.back_until = 0.0
        self.sessions: dict[str, Session] = {}

    def _set(self, s: Session, mood, label, detail="", busy=True):
        s.mood, s.label, s.detail, s.busy = mood, label, detail, busy
        s.changed = self.clock()

    def handle(self, e: dict) -> None:
        sid, ev = e.get("session_id"), e.get("hook_event_name")
        if not sid or not ev:
            return
        if ev == "SessionEnd":
            self.sessions.pop(sid, None)
            return
        s = self.sessions.setdefault(sid, Session(sid))
        s.seen = self.clock()
        s.transcript = e.get("transcript_path") or s.transcript
        if not s.named:
            s.project = basename(context.first_folder(s.transcript) if s.transcript else "") or basename(e.get("cwd")) or s.project
            s.named = s.project != "Claude"
        sub = e.get("agent_id")
        if not sub:
            s.model = e.get("model") or s.model
            s.window = int((e.get("context_window") or {}).get("context_window_size") or s.window)

        if ev == "SubagentStart":
            s.agents[sub or f"?{len(s.agents)}"] = self.clock()
            if self.stats and len(s.agents) >= 5:
                self.stats.mark("crew")
            return
        if ev == "SubagentStop":
            s.agents.pop(sub, None)
            return

        if sub and ev == "PreToolUse":
            s.agents[sub] = self.clock()
            s.agent_detail = describe(e.get("tool_name") or "", e.get("tool_input"))[2]

        if ev == "PostToolUse":
            s.worked = True
            s.food = FOOD.get(describe(e.get("tool_name") or "", {})[0], 0)
        if ev in ("PostToolUse", "PostToolUseFailure") and not e.get("is_interrupt"):
            self._result(s, e, ev == "PostToolUse")

        if ev in ("PermissionRequest", "Elicitation"):
            self._set(s, "wait", "Needs you", e.get("tool_name") or "permission")
        elif ev == "Notification":
            kind = e.get("notification_type")
            if kind in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input"):
                self._set(s, "wait", "Needs you", e.get("message") or "")
        elif sub:
            # A subagent's own tools do not change what the main agent shows,
            # except to clear a permission prompt it had raised.
            if s.mood == "wait" and s.busy and ev in ("PostToolUse", "PostToolUseFailure"):
                self._set(s, "agent", "Delegating")
        elif ev == "SessionStart":
            if e.get("source") == "clear":
                s.used = 0
            if e.get("source") != "compact":
                s.begun = s.ended = 0
                self._set(s, "idle", "Your turn", "taking it easy", busy=False)
        elif ev == "UserPromptSubmit":
            self._set(s, "think", "Thinking")
            s.begun, s.ended = self.clock(), 0
            if self.stats and self.stats.prompted():
                self.back_until = self.clock() + BACK_SECS
        elif ev == "PreToolUse":
            if s.ended:  # carries on by itself, say when a background job is done
                s.begun, s.ended = self.clock(), 0
            s.tool, s.tool_at = describe(e.get("tool_name") or "", e.get("tool_input")), self.clock()
            s.act = act_for(e.get("tool_name") or "", e.get("tool_input"))
            if s.act and s.tool[0] in ("bash", "read"):
                s.tool = (s.tool[0], ACT_LABELS[s.act], s.tool[2])
            self._set(s, *s.tool)
        elif ev == "PostToolUse":
            self._set(s, "think", "Thinking")
        elif ev == "PostToolUseFailure":
            self._set(s, "think", "Thinking")
            if not e.get("is_interrupt"):
                s.error_until = self.clock() + ERROR_SECS
        elif ev == "PreCompact":
            self._set(s, "compact", "Working it off", "compacting context")
        elif ev == "PostCompact":
            self._set(s, "think" if s.busy and e.get("trigger") == "auto" else "done", "Slimmed down",
                      busy=e.get("trigger") == "auto")
            if self.stats:
                self.stats.workout()
        elif ev == "Stop":
            self._keep_background(s, e.get("background_tasks"))
            if asks(e.get("last_assistant_message")):
                self._set(s, "wait", "Asked you something", "answer in Claude", busy=False)
            else:
                self._set(s, "done", "Done", busy=False)
            s.ended = self.clock()
            if s.worked and self.stats:
                self.stats.task(s.ended - s.begun if s.begun else 0)
            s.worked = False
        elif ev == "StopFailure":
            s.agents.clear()
            s.error_until = self.clock() + 60
            s.ended = self.clock()
            self._set(s, "idle", "Hit an error", ascii_text(e.get("error"), 40).replace("_", " "), busy=False)
        elif ev == "Interrupt":
            s.agents.clear()
            s.ended = self.clock()
            self._set(s, "idle", "Your turn", "interrupted", busy=False)

    def _result(self, s: Session, e: dict, ok: bool) -> None:
        """Keeps count of what works and what does not."""
        now, inp = self.clock(), e.get("tool_input")
        cmd = inp.get("command") if isinstance(inp, dict) else None
        cmd = cmd if isinstance(cmd, str) else ""
        test = bool(rules.TESTS.search(cmd))
        if not ok:
            s.fails = [t for t in s.fails if now - t < MOOD_SECS][-9:] + [now]
            if test:
                s.passes = 0
                if self.stats:
                    self.stats.command_failed(cmd)
            return
        if self.stats:
            self.stats.command_ok(cmd, shaken=len(s.fails) >= ROW)
        if test:
            s.passes, s.passed_at, s.fails = s.passes + 1, now, []

    def _feeling(self, s: Session, now: float) -> int:
        if now < self.back_until:
            return EXCITED
        if sum(now - t < MOOD_SECS for t in s.fails) >= ROW:
            return GRUMPY
        return PROUD if s.passes >= ROW and now - s.passed_at < MOOD_SECS else 0

    def _keep_background(self, s: Session, tasks) -> None:
        """Agents left running after the reply keep working on screen."""
        ids = [str(t.get("id")) for t in tasks or [] if isinstance(t, dict) and t.get("type") in ("subagent", "teammate", "workflow")]
        if not ids:
            s.agents.clear()
        elif not s.agents:
            s.agents = {i: self.clock() for i in ids}
        else:
            newest = sorted(s.agents, key=s.agents.get, reverse=True)[:len(ids)]
            s.agents = {i: s.agents[i] for i in newest}

    def refresh_usage(self) -> None:
        now = self.clock()
        for s in list(self.sessions.values()):  # events may arrive meanwhile
            if not s.transcript or now - s.seen > SLEEP_SECS * 6:
                continue
            got = context.read_transcript(s.transcript)
            if got:
                if s.used and got[0] - s.used >= BIG_MEAL:
                    s.food = PIZZA
                s.used = got[0]
                s.model = s.model or got[1]

    def _view(self, s: Session, now: float):
        idle = now - s.changed
        for k in [k for k, seen in s.agents.items() if now - seen > AGENT_LOST_SECS]:
            del s.agents[k]
        if now < s.error_until and s.mood != "wait":
            return "error", "Oops" if s.busy else s.label, s.detail or "a tool failed"
        if s.mood == "think" and s.tool and s.tool[0] != "wait" and now - s.tool_at < (ACT_MIN_SECS if s.act in (TEST, PUSH) else TOOL_MIN_SECS):
            return s.tool
        if s.mood == "wait" and not s.busy and idle > ASKED_SECS:
            return "sleep", "Napping", ""
        if s.busy and idle > STUCK_SECS and not s.agents:
            return "sleep", "Napping", ""
        if s.agents and s.mood in ("done", "idle", "agent"):
            n = len(s.agents)
            return "agent", f"{n} agent{'s' * (n > 1)} at work", s.agent_detail or s.detail
        if s.mood == "done" and idle > DONE_SECS:
            return ("sleep", "Napping", "") if idle > SLEEP_SECS else ("idle", "Your turn", "taking it easy")
        if s.mood == "idle" and idle > SLEEP_SECS:
            return "sleep", "Napping", ""
        return s.mood, s.label, s.detail

    def share(self, seats: list) -> list:
        """A session for each seat, so that every board follows its own. A seat has pin and pin_at (what was picked on it)
        and session (the one it has now, which it keeps while that is still among the most urgent).
        With more boards than sessions the rest show the most urgent one too."""
        now = self.clock()
        for k in [k for k, s in self.sessions.items() if now - s.seen > FORGET_SECS]:
            del self.sessions[k]
        if not self.sessions:
            for b in seats:
                b.session = ""
            return [None] * len(seats)
        need = {i: {"wait": 3, "sleep": 0, "idle": 1}.get(self._view(s, now)[0], 2) for i, s in self.sessions.items()}
        order = sorted(self.sessions, key=lambda i: (need[i], self.sessions[i].changed), reverse=True)
        got = {n: b.pin for n, b in enumerate(seats) if b.pin in self.sessions and now - b.pin_at < PIN_SECS}
        free = [n for n in range(len(seats)) if n not in got]
        top = [i for i in order if i not in got.values()][:len(free)]
        for n in free:
            if seats[n].session in top:
                got[n] = seats[n].session
                top.remove(got[n])
        for n in free:
            if n not in got:
                got[n] = top.pop(0) if top else order[0]
        for i in order:  # one that needs you still wins from a pick
            if need[i] == 3 and i not in got.values():
                n = next((n for n in reversed(range(len(seats))) if need[got[n]] < 3), None)
                if n is None:
                    break
                got[n] = i
        for n, b in enumerate(seats):
            b.session = got[n]
        return [self.sessions[got[n]] for n in range(len(seats))]

    def snapshot(self) -> dict:
        return self.state(self.share([self])[0])

    def state(self, s: Session | None) -> dict:
        now = self.clock()
        if not s:
            return {"t": "state", "s": "sleep", "l": "Napping", "d": "no Claude sessions", "p": "Clawd",
                    "c": 0, "m": 200_000, "n": 0, "a": 0, "i": "", "f": 0, "x": 0, "v": 0, "b": 0, "z": 0}

        mood, label, detail = self._view(s, now)
        full = self._full(s)
        return {"t": "state", "s": mood, "l": ascii_text(label, 27), "d": ascii_text(detail, 43),
                "p": ascii_text(s.project, 31), "c": s.used, "m": full,
                "n": sum(1 for x in self.sessions.values() if self._view(x, now)[0] != "sleep"),
                "a": len(s.agents), "i": s.id[:8], "f": s.food,
                "x": s.act if (mood, label, detail) == s.tool else 0, "v": self._feeling(s, now),
                # when the task began and, unless agents are still on it, when it ended
                "b": int(s.begun), "z": 0 if mood == "agent" else int(s.ended)}

    def _full(self, s: Session) -> int:
        window = s.window or context.model_window(s.model)
        return self.full_override or context.full_at(window, s.model, self.settings())

    def fatness(self, s: Session) -> int:
        return min(100, 100 * s.used // max(1, self._full(s)))

    def listing(self) -> list:
        """The six most recent sessions, in the order they appeared."""
        now = self.clock()
        recent = sorted(self.sessions.values(), key=lambda s: s.seen, reverse=True)[:6]
        return [[s.id[:8], ascii_text(s.project, 14), self._view(s, now)[0], self.fatness(s)]
                for s in self.sessions.values() if s in recent]

    def select(self, short: str, *seats) -> None:
        """Pick one on some boards, or in the browser if none are given. Empty: back to automatic."""
        for b in seats or (self,):
            b.pin = next((i for i in self.sessions if short and i[:8] == short), "")
            b.pin_at = self.clock()

    def moods(self) -> dict[str, str]:
        now = self.clock()
        return {i: self._view(s, now)[0] for i, s in self.sessions.items()}

    def answered(self, sid: str, allow: bool) -> None:
        """A permission prompt was settled from the screen."""
        s = self.sessions.get(sid)
        if s and s.mood == "wait":
            self._set(s, *(s.tool if allow and s.tool else ("think", "Thinking")))
