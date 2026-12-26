"""Turns Claude Code hook events into the one state shown on the screen."""
import re
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath

from . import context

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


class Tracker:
    def __init__(self, clock=time.time, settings=lambda: {}, full_override=0, stats=None):
        self.clock, self.settings, self.full_override, self.stats = clock, settings, full_override, stats
        self.pin, self.pin_at = "", 0.0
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
            cmd = (e.get("tool_input") or {}).get("command") if isinstance(e.get("tool_input"), dict) else None
            if self.stats and isinstance(cmd, str):
                self.stats.command_ok(cmd)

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
                self._set(s, "idle", "Your turn", "taking it easy", busy=False)
        elif ev == "UserPromptSubmit":
            self._set(s, "think", "Thinking")
        elif ev == "PreToolUse":
            s.tool, s.tool_at = describe(e.get("tool_name") or "", e.get("tool_input")), self.clock()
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
        elif ev == "Stop":
            self._keep_background(s, e.get("background_tasks"))
            if asks(e.get("last_assistant_message")):
                self._set(s, "wait", "Asked you something", "answer in Claude", busy=False)
            else:
                self._set(s, "done", "Done", busy=False)
            if s.worked and self.stats:
                self.stats.task()
            s.worked = False
        elif ev == "StopFailure":
            s.agents.clear()
            s.error_until = self.clock() + 60
            self._set(s, "idle", "Hit an error", ascii_text(e.get("error"), 40).replace("_", " "), busy=False)
        elif ev == "Interrupt":
            s.agents.clear()
            self._set(s, "idle", "Your turn", "interrupted", busy=False)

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
        for s in self.sessions.values():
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
        if s.mood == "think" and s.tool and s.tool[0] != "wait" and now - s.tool_at < TOOL_MIN_SECS:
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

    def snapshot(self) -> dict:
        now = self.clock()
        for k in [k for k, s in self.sessions.items() if now - s.seen > FORGET_SECS]:
            del self.sessions[k]
        if not self.sessions:
            return {"t": "state", "s": "sleep", "l": "Napping", "d": "no Claude sessions", "p": "Clawd",
                    "c": 0, "m": 200_000, "n": 0, "a": 0, "i": "", "f": 0}

        def rank(s):
            mood = self._view(s, now)[0]
            return ({"wait": 3, "sleep": 0, "idle": 1}.get(mood, 2), s.changed)

        s = max(self.sessions.values(), key=rank)
        pinned = self.sessions.get(self.pin)
        if pinned and now - self.pin_at < PIN_SECS and rank(s)[0] < 3:  # one that needs you still wins
            s = pinned
        mood, label, detail = self._view(s, now)
        full = self._full(s)
        return {"t": "state", "s": mood, "l": ascii_text(label, 27), "d": ascii_text(detail, 43),
                "p": ascii_text(s.project, 31), "c": s.used, "m": full,
                "n": sum(1 for x in self.sessions.values() if self._view(x, now)[0] != "sleep"),
                "a": len(s.agents), "i": s.id[:8], "f": s.food}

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

    def select(self, short: str) -> None:
        self.pin = next((i for i in self.sessions if short and i[:8] == short), "")
        self.pin_at = self.clock()

    def moods(self) -> dict[str, str]:
        now = self.clock()
        return {i: self._view(s, now)[0] for i, s in self.sessions.items()}

    def answered(self, sid: str, allow: bool) -> None:
        """A permission prompt was settled from the screen."""
        s = self.sessions.get(sid)
        if s and s.mood == "wait":
            self._set(s, *(s.tool if allow and s.tool else ("think", "Thinking")))
