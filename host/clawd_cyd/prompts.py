"""Permission prompts, as plain text for the screen."""
import json
import re

from . import secure

MAX_LINES = 280
# These need an answer typed or picked on the computer, not a yes or no.
NOT_YES_NO = ("AskUserQuestion", "ExitPlanMode")


def visible(s) -> str:
    """Everything stays visible: odd characters become escapes instead of disappearing."""
    s = str(s).replace("\r\n", "\n").replace("\t", "    ").encode("ascii", "backslashreplace").decode()
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", lambda m: f"\\x{ord(m[0]):02x}", s)


def describe(tool: str, inp: dict) -> str:
    inp = dict(inp) if isinstance(inp, dict) else {"input": inp}
    out = []
    if "command" in inp:
        out.append(visible(inp.pop("command")))
    elif "file_path" in inp:
        out.append(visible(inp.pop("file_path")))
        for key, mark in (("old_string", "- "), ("new_string", "+ "), ("content", "+ ")):
            if key in inp:
                out += [mark + line for line in visible(inp.pop(key)).split("\n")]
    inp.pop("description", None)  # Claude's own words, not what will run
    extra = [f"{visible(k)}: {visible(v if isinstance(v, str) else json.dumps(v))}" for k, v in inp.items()
             if v not in (None, False, "")]
    return "\n".join(extra + out) or "(no details)"


def build(tool: str, project: str, inp: dict) -> str:
    """tool, project, 1 if cut short, then the text. A cut prompt cannot be allowed from the screen."""
    head = f"{visible(tool)[:40]}\n{visible(project)[:30]}\n"
    text, room = describe(tool, inp), secure.LIMIT - len(head) - 2
    cut = len(text) > room or text.count("\n") >= MAX_LINES
    if cut:
        text = "\n".join(text[:room].split("\n")[:MAX_LINES])
    return head + f"{int(cut)}\n" + text


def reply(allow: bool) -> dict:
    d = {"behavior": "allow"} if allow else {"behavior": "deny", "message": "The user pressed Deny on their desk screen."}
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": d}}
