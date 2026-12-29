import asyncio
import hashlib
import hmac
import base64
import json
import socket
import sys
import time
from pathlib import Path

import pytest

from clawd_cyd import boards, badges, cli, config, context, daemon, flash, floating, links, outside, prompts, secure, sessions, stats, tray, updates
from clawd_cyd.sessions import Tracker


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


def ev(name, sid="a", **kw):
    return {"session_id": sid, "hook_event_name": name, "cwd": r"C:\code\my-app", **kw}


# ---- session state --------------------------------------------------------
def test_tool_flow(clock):
    t = Tracker(clock)
    t.handle(ev("UserPromptSubmit"))
    assert t.snapshot()["s"] == "think"
    t.handle(ev("PreToolUse", tool_name="Edit", tool_input={"file_path": "/x/y/main.cpp", "new_string": "secret"}))
    s = t.snapshot()
    assert (s["s"], s["d"], s["p"]) == ("type", "main.cpp", "my-app")
    t.handle(ev("PostToolUse", tool_name="Edit"))
    assert t.snapshot()["s"] == "type"  # held briefly so it is visible
    clock.t += 3
    assert t.snapshot()["s"] == "think"
    t.handle(ev("Stop"))
    assert t.snapshot()["s"] == "done"
    clock.t += 13
    assert t.snapshot()["s"] == "idle"
    clock.t += 600
    assert t.snapshot()["s"] == "sleep"


def test_commands_are_not_shown(clock):
    t = Tracker(clock)
    t.handle(ev("PreToolUse", tool_name="Bash", tool_input={"command": "curl -H 'token: hunter2'"}))
    assert "hunter2" not in json.dumps(t.snapshot())


def test_waiting_session_wins(clock):
    t = Tracker(clock)
    t.handle(ev("PermissionRequest", sid="a", tool_name="Bash"))
    clock.t += 1
    t.handle(ev("PreToolUse", sid="b", tool_name="Read", tool_input={}))
    s = t.snapshot()
    assert (s["s"], s["n"]) == ("wait", 2)
    t.handle(ev("PostToolUse", sid="a", tool_name="Bash"))
    assert t.snapshot()["s"] == "think"  # answered: back to the most recent session


def test_subagents_and_failures(clock):
    t = Tracker(clock)
    t.handle(ev("PreToolUse", tool_name="Agent", tool_input={"description": "look around"}))
    t.handle(ev("SubagentStart", agent_id="1"))
    t.handle(ev("SubagentStart", agent_id="2"))
    t.handle(ev("PreToolUse", agent_id="1", tool_name="Read", tool_input={}, model="claude-haiku-4-5"))
    s = t.snapshot()
    assert (s["s"], s["a"]) == ("agent", 2)
    t.handle(ev("SubagentStop", agent_id="1"))
    assert t.snapshot()["a"] == 1
    t.handle(ev("PostToolUseFailure", tool_name="Bash", error="x"))
    assert t.snapshot()["s"] == "error"
    t.handle(ev("SessionEnd"))
    assert t.snapshot()["n"] == 0


def test_background_agents_keep_working(clock):
    t = Tracker(clock)
    for i in "12":
        t.handle(ev("SubagentStart", agent_id=i))
        clock.t += 1
    t.handle(ev("SubagentStop", agent_id="internal", agent_type=""))  # not one of ours
    t.handle(ev("Stop", background_tasks=[{"id": "x", "type": "subagent"}, {"id": "y", "type": "shell"}]))
    s = t.snapshot()
    assert (s["s"], s["a"], s["l"]) == ("agent", 1, "1 agent at work")
    t.handle(ev("SubagentStop", agent_id="2"))
    assert t.snapshot()["s"] == "done"
    t.handle(ev("SubagentStart", agent_id="3"))
    t.handle(ev("Stop", background_tasks=[]))
    assert t.snapshot()["a"] == 0
    t.handle(ev("SubagentStart", agent_id="4"))
    clock.t += 1000  # never heard from again
    assert t.snapshot()["a"] == 0


def test_compaction(clock):
    t = Tracker(clock)
    t.handle(ev("PreCompact", trigger="manual"))
    assert t.snapshot()["s"] == "compact"
    t.handle(ev("SessionStart", source="compact"))
    assert t.snapshot()["s"] == "compact"
    t.handle(ev("PostCompact", trigger="manual"))
    assert t.snapshot()["s"] == "done"


# ---- context size ---------------------------------------------------------
def reply(n, side=False):
    return {"type": "assistant", "isSidechain": side,
            "message": {"model": "claude-opus-5-6", "usage": {"input_tokens": 2, "cache_read_input_tokens": n, "output_tokens": 8}}}


def write(path, *entries):
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", "utf-8")
    return path


def test_transcript(tmp_path):
    f = tmp_path / "t.jsonl"
    assert context.read_transcript(f) is None
    write(f, reply(100), reply(5000), reply(9, side=True))
    assert context.read_transcript(f) == (5010, "claude-opus-5-6")
    write(f, reply(5000), {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"postTokens": 700}})
    assert context.read_transcript(f)[0] == 700
    write(f, reply(5000), {"type": "user", "pad": "x" * (context.TAIL + 10)}, reply(6000))
    assert context.read_transcript(f)[0] == 6010


@pytest.mark.parametrize("window,model,settings,want", [
    (1_000_000, "claude-opus-5-6", {}, 400_000),
    (1_000_000, "claude-opus-4-6[1m]", {}, 1_000_000),
    (200_000, "claude-haiku-4-5-20251001", {}, 200_000),
    (1_000_000, "claude-opus-5-6", {"autoCompactWindow": "1M"}, 1_000_000),
    (1_000_000, "claude-opus-5-6", {"modelSettings": {"claude-opus-5-6": {"autoCompactWindow": 500}}}, 500_000),
    (200_000, "claude-opus-4-6", {"autoCompactWindow": 900_000}, 200_000),
])
def test_full_at(window, model, settings, want):
    assert context.full_at(window, model, settings, env={}) == want


@pytest.mark.parametrize("model,want", [("claude-opus-5-6", 1_000_000), ("claude-opus-4-20250514", 200_000),
                                        ("claude-sonnet-4-6", 200_000), ("claude-haiku-5-5", 1_000_000), ("", 200_000)])
def test_model_window(model, want):
    assert context.model_window(model) == want


# ---- settings -------------------------------------------------------------
def test_install_keeps_other_hooks(tmp_path, monkeypatch):
    f = tmp_path / "settings.json"
    before = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}]}}
    f.write_text(json.dumps(before))
    monkeypatch.setattr(cli, "SETTINGS", f)
    cli.edit_settings(cli.with_ours)
    cli.edit_settings(cli.with_ours)  # twice must not duplicate
    got = json.loads(f.read_text())
    assert len(got["hooks"]["Stop"]) == 2 and got["model"] == "opus"
    cli.edit_settings(cli.without_ours)
    assert json.loads(f.read_text()) == before


# ---- WiFi link and daemon against a fake board ----------------------------
class Board:
    def __init__(self, key, ident="TEST"):
        self.ident = ident
        self.key, self.states, self.asks, self.got, self.w, self.nonce, self.seq = key, [], {}, {}, None, "", 0

    def tap(self, body, seq=None, key=None):
        self.seq += 1
        q = seq or self.seq
        self.w.write(json.dumps({"t": "ev", "q": q, "b": body, "m": secure.event_mac(key or self.key, self.nonce, q, body)}).encode() + b"\n")

    def open(self, m):
        c = base64.b64decode(m["x"])
        assert m["m"] == secure._mac(secure.subkey(self.key, "mac"), f"{m['i']}|{m['k']}|{m['of']}|".encode() + c).hex()
        self.asks[m["i"]] = self.asks.get(m["i"], "") + secure._stream(secure.subkey(self.key, "enc"), m["i"], m["k"], c).decode()

    async def __call__(self, r, w):
        authed, self.w = False, w
        while line := await r.readline():
            m = json.loads(line)
            out = None
            if m["t"] == "hi":
                out = {"t": "hello", "id": self.ident, "n": "nonce", "v": 2}
            elif m["t"] == "auth":
                authed = m["h"] == hmac.new(self.key.encode(), b"nonce", hashlib.sha256).hexdigest()
                out = {"t": "ok" if authed else "denied"}
            elif authed:
                assert len(line) < 600  # the board's line buffer
                if m["t"] == "state":
                    self.states.append(m)
                elif m["t"] == "sess":
                    self.nonce, self.seq = m["n"], 0
                elif m["t"] == "ask":
                    self.open(m)
                else:
                    self.got[m["t"]] = m
                out = {"t": "ack"}
            if out:
                w.write(json.dumps(out).encode() + b"\n")
        w.close()


def test_wifi_auth():
    async def go():
        srv = await asyncio.start_server(Board("good"), "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        link = await links.WifiLink.connect("127.0.0.1", port)
        await link.handshake("good")
        await link.state({"t": "state", "s": "idle"})
        await link.close()
        bad = await links.WifiLink.connect("127.0.0.1", port)
        with pytest.raises(links.LinkError, match="refused"):
            await bad.handshake("wrong")
        await bad.close()
        srv.close()
    asyncio.run(go())


def test_discovery():
    async def go():
        class P(asyncio.DatagramProtocol):
            def connection_made(self, t):
                self.t = t

            def datagram_received(self, data, addr):
                if data == b"clawd?":
                    self.t.sendto(b'{"t":"clawd","id":"TEST","port":1}', addr)
        t, _ = await asyncio.get_running_loop().create_datagram_endpoint(P, ("127.0.0.1", 0))
        got = await asyncio.to_thread(links.discover, 1.5, "127.0.0.1", t.get_extra_info("sockname")[1])
        t.close()
        return got
    assert asyncio.run(go()) == {"127.0.0.1": "TEST"}


async def http(port, method, path, body=None, extra=""):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    raw = json.dumps(body).encode() if body is not None else b""
    w.write(f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{extra}Content-Length: {len(raw)}\r\n\r\n".encode() + raw)
    data = await r.read()
    w.close()
    head, _, rest = data.partition(b"\r\n\r\n")
    return int(head.split()[1]), rest


def test_daemon_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")

    async def go():
        board = Board("k")
        srv = await asyncio.start_server(board, "127.0.0.1", 0)
        bport = srv.sockets[0].getsockname()[1]
        connect = links.WifiLink.connect
        monkeypatch.setattr(links.WifiLink, "connect", classmethod(lambda cls, h, port=0: connect(h, bport)))
        s = asyncio.get_running_loop()
        probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = probe.sockets[0].getsockname()[1]
        probe.close()
        d = daemon.Daemon({**config.DEFAULTS, "link": "wifi", "host": "127.0.0.1", "key": "k"}, port)
        run = asyncio.create_task(d.run())
        await asyncio.sleep(0.4)
        f = write(tmp_path / "t.jsonl", reply(90_000))
        big = "x" * 300_000  # larger than the header limit
        status, body = await http(port, "POST", "/hook", ev("PreToolUse", tool_name="Write", transcript_path=str(f),
                                                          tool_input={"file_path": "a.py", "content": big}))
        assert (status, body) == (200, b"")
        end = s.time() + 5
        while s.time() < end and not (board.states and board.states[-1]["s"] == "type"):
            await asyncio.sleep(0.05)
        last = board.states[-1]
        assert (last["s"], last["d"], last["c"], last["m"]) == ("type", "a.py", 90_010, 400_000)
        assert (await http(port, "POST", "/hook", {}, "Origin: http://evil.test\r\n"))[0] == 403
        assert (await http(port, "POST", "/board", {"t": "wifi", "ssid": "x"}))[0] == 503
        assert (await http(port, "POST", "/board", {"t": "ask"}))[0] == 400
        assert (await http(port, "POST", "/board", {"t": "board", "v": "2432S028"}))[0] == 503  # only over USB
        assert (await http(port, "POST", "/board", {"t": "board", "v": "toaster"}))[0] == 400
        assert "board" not in board.got
        assert (await http(port, "POST", "/config", {"key": "x"}))[0] == 400

        async def until(ok):
            end = s.time() + 6
            while not ok():
                assert s.time() < end, "timed out"
                await asyncio.sleep(0.03)

        def shown():
            return d.boards.on[0].shown

        async def ask(command, sid="a"):
            n = len(board.asks)
            job = asyncio.create_task(http(port, "POST", "/hook", ev("PermissionRequest", sid=sid, tool_name="Bash",
                                                                     tool_input={"command": command})))
            await until(lambda: len(board.asks) > n and shown() == list(board.asks)[-1])
            return job, shown()

        job, i = await ask("rm -rf caf\u00e9")
        assert board.asks[i] == "Bash\nmy-app\n0\nrm -rf caf\\xe9"
        board.tap(f"answer {i} allow", key="wrong")  # forged
        board.tap("answer 0000 allow")  # some other prompt
        await asyncio.sleep(0.2)
        assert not job.done()
        await until(lambda: shown() == i)
        board.tap(f"answer {i} allow")
        assert json.loads((await job)[1])["hookSpecificOutput"]["decision"] == {"behavior": "allow"}
        job, i = await ask("x" * 5000)  # cut short: may be denied but never allowed
        board.tap(f"answer {i} allow")
        await asyncio.sleep(0.2)
        assert not job.done()
        await until(lambda: shown() == i)
        board.tap(f"answer {i} deny")
        assert b'"deny"' in (await job)[1]
        job, i = await ask("ls")  # answered on the computer
        await http(port, "POST", "/hook", ev("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}))
        assert (await job) == (200, b"")
        await until(lambda: "unask" in board.got and shown() == "")
        assert (await http(port, "POST", "/hook", ev("PermissionRequest", tool_name="AskUserQuestion")))[1] == b""
        r, w = await asyncio.open_connection("127.0.0.1", port)  # Claude Code gives up
        raw = json.dumps(ev("PermissionRequest", tool_name="Bash", tool_input={"command": "ls"})).encode()
        w.write(f"POST /hook HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {len(raw)}\r\n\r\n".encode() + raw)
        await until(lambda: d.asks)
        w.close()
        await until(lambda: not d.asks)

        await http(port, "POST", "/hook", ev("UserPromptSubmit", sid="bbbbbbbbbb"))
        await until(lambda: len(board.got["list"]["v"]) == 2)
        board.tap("view a")
        await until(lambda: board.states[-1]["i"] == "a")
        board.tap("sound")
        await until(lambda: board.got["info"]["mu"] is True)
        await http(port, "POST", "/limits", {"rate_limits": {"five_hour": {"used_percentage": 15.4, "resets_at": 9e9},
                                                             "seven_day": {"used_percentage": 8, "resets_at": 1}}})
        await until(lambda: board.got["info"]["u"])
        assert board.got["info"]["u"][0] == 15 and board.got["info"]["u"][2:] == [0, 0]
        d.cfg["ha_token"] = "hush"
        assert b"hush" not in (await http(port, "GET", "/status"))[1]
        # control panel: only our own page may use it
        status, page = await http(port, "GET", "/")
        assert status == 200 and d.token.encode() in page and b"%NONCE%" not in page
        ours = f"X-Clawd: {d.token}\r\n"
        same = ours + f"Origin: http://127.0.0.1:{port}\r\n"
        assert (await http(port, "GET", "/ui/state"))[0] == 403
        assert (await http(port, "POST", "/ui/config", {"sound": True}, f"Origin: http://127.0.0.1:{port}\r\n"))[0] == 403
        assert (await http(port, "POST", "/ui/config", {"sound": True}, ours + "Origin: http://evil.test\r\n"))[0] == 403
        assert (await http(port, "POST", "/hook", {}, same))[0] == 403
        status, state = await http(port, "GET", "/ui/state", None, ours)
        assert status == 200 and b"hush" not in state and b'"key"' not in state
        assert b"%NONCE%" not in (await http(port, "GET", "/pet"))[1] and (await http(port, "GET", "/clawd.wasm"))[1][:4] == b"\0asm"
        assert (await http(port, "GET", "/ui/pet"))[0] == 403
        lines = json.loads((await http(port, "GET", "/ui/pet", None, ours))[1])["lines"]
        assert [m["t"] for m in lines] == ["info", "list", "state"] and lines[0]["hb"] == []
        for bad in ("answer 1 allow", "ha 0", "boot", ""):  # the window must never settle a prompt
            assert (await http(port, "POST", "/ui/pet", {"tap": bad}, same))[0] == 400
        assert (await http(port, "POST", "/ui/pet", {"tap": "score 7"}, same))[0] == 200 and d.stats.d["best"] == 7
        assert (await http(port, "POST", "/ui/config", {"sound": True, "volume": 3}, same))[0] == 200 and d.cfg["volume"] == 3
        assert (await http(port, "POST", "/ui/config", {"ha_url": "http://evil.test"}, same))[0] == 400
        d.cfg["ha_url"] = "http://ha"  # the saved token must not follow a new address
        assert (await http(port, "POST", "/ui/ha", {"url": "http://evil.test"}, same))[0] == 400
        monkeypatch.setattr(outside, "ha_names", lambda u, t: {"light.a": "A", "switch.b": "B"})
        assert (await http(port, "POST", "/ui/ha", {"buttons": ["switch.b", "nope"], "alert": "switch.b"}, same))[0] == 200
        assert d.cfg["ha_buttons"] == [{"id": "switch.b", "name": "B"}] and d.cfg["ha_alert"] == ""
        await http(port, "POST", "/ui/demo", {}, same)
        await until(lambda: board.states[-1]["p"] == "Clawd demo")
        await http(port, "POST", "/ui/demo", {}, same)
        await until(lambda: board.states[-1]["p"] != "Clawd demo")
        monkeypatch.setattr(cli, "SETTINGS", tmp_path / "claude.json")
        assert (await http(port, "POST", "/ui/hooks", {"on": True}, same))[0] == 200
        assert "PermissionRequest" in (tmp_path / "claude.json").read_text()
        assert (await http(port, "POST", "/stop", {}))[0] == 200
        await asyncio.wait_for(run, 10)
        srv.close()
    asyncio.run(go())


# ---- prompts, taps, levels, weather, Home Assistant ----------------------
def test_prompt_text_hides_nothing():
    t = prompts.build("Bash", "p", {"command": "ls\r\n\x1b[8mrm", "description": "harmless", "dangerouslyDisableSandbox": True})
    assert t == "Bash\np\n0\ndangerouslyDisableSandbox: true\nls\n\\x1b[8mrm"
    t = prompts.build("Edit", "p", {"file_path": "a.py", "old_string": "x", "new_string": "y\nz"})
    assert t.endswith("a.py\n- x\n+ y\n+ z")
    assert prompts.build("Bash", "p", {"command": "a\n" * 500}).split("\n")[2] == "1"
    assert len(prompts.build("mcp__x__y", "p" * 99, {"q": "\u202e" * 3000})) <= secure.LIMIT


def test_taps_cannot_be_replayed():
    t = secure.Taps("k")
    msg = {"q": 1, "b": "answer 1 allow", "m": secure.event_mac("k", t.nonce, 1, "answer 1 allow")}
    assert t.check({**msg, "b": "answer 2 allow"}) is None
    assert t.check(msg) == "answer 1 allow"
    assert t.check(msg) is None
    assert t.check({"q": 2, "b": "x", "m": "\u00e9"}) is None


def test_levels_hats_and_holidays(tmp_path):
    assert [stats.level(x) for x in (0, 49, 50, 149, 150)] == [(1, 0), (1, 98), (2, 0), (2, 99), (3, 0)]
    assert stats.HATS[stats.hat("auto", 1, 0)] == "none" and stats.HATS[stats.hat("auto", 1, stats.holiday(12, 25))] == "santa"
    assert stats.HATS[stats.hat("auto", 5, 0)] == "cowboy" and stats.hat("crown", 2, 0) == 0
    assert stats.next_hat("auto", 1) == "none" and stats.next_hat("none", 1) == "auto"
    day = [__import__("time").struct_time((2026, 12, 25, 1, 1, 1, 4, 359, 0))]
    s = stats.Stats(tmp_path / "s.json", lambda: day[0])
    s.task(); s.tick(60, True, 40); s.command_ok("cd x && npm run test"); s.command_ok("echo latest"); s.save()
    s = stats.Stats(tmp_path / "s.json", lambda: day[0])
    assert (s.d["xp"], s.d["tasks"], s.d["work"], s.d["peak"]) == (25 + stats.BADGE_XP, 1, 60, 40)
    day[0] = __import__("time").struct_time((2026, 12, 26, 1, 1, 1, 5, 360, 0))
    s.roll()
    assert (s.d["xp"], s.d["tasks"], s.d["peak"]) == (25 + stats.BADGE_XP, 0, 0)


def test_picked_session_and_food(clock, tmp_path):
    t = Tracker(clock)
    f = write(tmp_path / "t.jsonl", reply(1000))
    t.handle(ev("UserPromptSubmit", sid="aaaaaaaa1", transcript_path=str(f)))
    clock.t += 1
    t.handle(ev("UserPromptSubmit", sid="bbbbbbbb1"))
    assert t.snapshot()["i"] == "bbbbbbbb"
    t.select("aaaaaaaa")
    assert t.snapshot()["i"] == "aaaaaaaa"
    t.handle(ev("PermissionRequest", sid="bbbbbbbb1", tool_name="Bash"))
    assert t.snapshot()["i"] == "bbbbbbbb"  # needs you
    t.handle(ev("Stop", sid="bbbbbbbb1"))
    t.handle(ev("PostToolUse", sid="aaaaaaaa1", tool_name="Read"))
    t.refresh_usage()
    assert t.snapshot()["f"] == 1
    write(f, reply(20_000))
    t.refresh_usage()
    assert t.snapshot()["f"] == 5
    assert [x[0] for x in t.listing()] == ["aaaaaaaa", "bbbbbbbb"]


def test_task_timer(clock):
    t = Tracker(clock)
    t.handle(ev("UserPromptSubmit"))
    clock.t += 90
    t.handle(ev("PreToolUse", tool_name="Read", tool_input={}))
    s = t.snapshot()
    assert (s["b"], s["z"]) == (1000, 0)
    t.handle(ev("Stop"))
    clock.t += 240
    s = t.snapshot()
    assert (s["s"], s["b"], s["z"]) == ("sleep", 1000, 1090)
    t.handle(ev("PreToolUse", tool_name="Read", tool_input={}))  # carries on without a prompt
    assert (t.snapshot()["b"], t.snapshot()["z"]) == (1330, 0)
    t.handle(ev("SubagentStart", agent_id="x"))
    t.handle(ev("Stop", background_tasks=[{"id": "x", "type": "subagent"}]))
    assert (t.snapshot()["s"], t.snapshot()["z"]) == ("agent", 0)  # not finished while they work


@pytest.mark.parametrize("tool,inp,want", [
    ("Bash", {"command": "cd host && python -m pytest -q"}, (1, "Testing")),
    ("Bash", {"command": 'git -C "D:/a b" push origin main'}, (2, "Pushing")),
    ("Bash", {"command": "git push --dry-run"}, (0, "Running")),
    ("Bash", {"command": "git log --grep push"}, (0, "Running")),
    ("Bash", {"command": "rg -n foo src"}, (3, "Searching")),
    ("Bash", {"command": "make | grep error"}, (0, "Running")),
    ("Grep", {"pattern": "x"}, (3, "Searching")),
    ("WebSearch", {"query": "x"}, (3, "Browsing")),
    ("Read", {"file_path": "pytest.py"}, (0, "Reading")),
    ("Bash", None, (0, "Running"))])
def test_acts(clock, tool, inp, want):
    t = Tracker(clock)
    t.handle(ev("PreToolUse", tool_name=tool, tool_input=inp))
    assert (t.snapshot()["x"], t.snapshot()["l"]) == want
    t.handle(ev("PostToolUse", tool_name=tool, tool_input=inp))
    clock.t += 6
    assert t.snapshot()["x"] == 0


def test_moods(clock, tmp_path):
    t = Tracker(clock, stats=stats.Stats(tmp_path / "s.json"))
    run = lambda ok, cmd="pytest", **kw: t.handle(ev("PostToolUse" if ok else "PostToolUseFailure", tool_name="Bash", tool_input={"command": cmd}, **kw))
    run(True); run(True)
    assert t.snapshot()["v"] == 0
    run(True)
    assert t.snapshot()["v"] == 1
    run(False)
    assert t.snapshot()["v"] == 0
    run(False, "make"); run(False, "make", is_interrupt=True)
    assert t.snapshot()["v"] == 0
    run(False, "make")
    assert t.snapshot()["v"] == 2
    run(True)
    assert t.snapshot()["v"] == 0 and "shaken" in t.stats.d["badges"]
    for _ in range(3):
        run(False, "make")
    clock.t += 3600
    assert t.snapshot()["v"] == 0


def test_badges_and_days(tmp_path):
    import datetime
    at = [datetime.datetime(2026, 12, 25, 12)]
    path = tmp_path / "s.json"
    path.write_text('{"xp": 100, "day": "2026-12-24", "tasks": 3}')  # from before there were badges
    s = stats.Stats(path, lambda: at[0].timetuple())
    assert not s.prompted() and s.d["badges"] == []
    s.task()
    assert s.d["badges"] == ["first"] and s.d["xp"] == 100 + stats.TASK_XP + stats.BADGE_XP
    for _ in range(6):
        at[0] += datetime.timedelta(days=1)
        s.task(); s.task()
    assert s.d["days"] == 7 and s.d["badges"][-1] == "days7"
    at[0] += datetime.timedelta(days=2)
    assert not s.prompted()
    s.task()
    assert s.d["days"] == 1
    at[0] += datetime.timedelta(days=3, hours=-9)
    assert s.prompted() and "back" in s.d["badges"]
    s.task(secs=4000)
    assert {"owl", "marathon"} <= set(s.d["badges"]) and not s.prompted()
    s.command_ok("git push"); s.game(24); s.game(25); s.tick(1, True, 98)
    assert {"push", "catch25", "full98"} <= set(s.d["badges"])
    s.save()
    assert stats.Stats(path, lambda: at[0].timetuple()).d == s.d
    assert all(len(n) <= 22 and n.isascii() for n, _ in badges.BADGES.values())


def test_quiet_hours():
    assert config.quiet("22-8", 23) and config.quiet("22-8", 7) and not config.quiet("22-8", 8) and not config.quiet("", 3)


def test_weather_and_ha(monkeypatch):
    seen = []

    def fake(req, timeout=8):
        seen.append(req)
        if isinstance(req, str) and "search" in req:
            return {"results": [{"name": "Oslo", "country": "Norway", "country_code": "NO", "latitude": 59.91273, "longitude": 10.74609}]}
        if isinstance(req, str):
            return {"current": {"temperature_2m": -3.4, "weather_code": 73}}
        return [{"entity_id": "light.desk", "attributes": {"friendly_name": "Desk"}}, {"entity_id": "sensor.x"}]
    monkeypatch.setattr(outside, "_json", fake)
    p = outside.find_place("oslo")
    assert (p["lat"], p["unit"]) == (59.9, "c") and outside.weather(p) == (outside.SNOW, "-3C")
    assert outside.ha_names("http://ha:8123/", "tok") == {"light.desk": "Desk"}
    assert seen[-1].full_url == "http://ha:8123/api/states"


def test_status_line_setting(tmp_path, monkeypatch):
    f = tmp_path / "settings.json"
    monkeypatch.setattr(cli, "SETTINGS", f)
    cli.edit_settings(cli.with_ours, True)
    assert cli.our_status_line(json.loads(f.read_text()))
    assert json.loads(f.read_text())["hooks"]["PermissionRequest"][0]["hooks"][0]["timeout"] == 300
    cli.edit_settings(cli.without_ours, False)
    assert json.loads(f.read_text()) == {}
    f.write_text('{"statusLine": {"type": "command", "command": "mine"}}')
    cli.edit_settings(cli.with_ours, True)
    assert json.loads(f.read_text())["statusLine"]["command"] == "mine"


def test_project_name_stays(clock, tmp_path):
    t = Tracker(clock)
    t.handle(ev("UserPromptSubmit"))
    t.handle(ev("PreToolUse", tool_name="Read", cwd="C:/code/my-app/deep/down"))
    assert t.snapshot()["p"] == "my-app"
    f = write(tmp_path / "t.jsonl", {"type": "x"}, {"type": "user", "cwd": "/home/me/site"})
    t.handle(ev("UserPromptSubmit", sid="b", cwd="/home/me/site/src", transcript_path=str(f)))
    assert t.listing()[1][1] == "site"


def test_reply_that_ends_with_a_question(clock):
    t = sessions.Tracker(clock=clock)
    t.handle(ev("Stop", last_assistant_message="It is committed.\n\n**Should I push it?**\n"))
    t.handle(ev("UserPromptSubmit", sid="b"))
    assert (t.snapshot()["s"], t.snapshot()["l"]) == ("wait", "Asked you something")
    t.handle(ev("PostToolUse", agent_id="x", tool_name="Read"))  # a background agent does not answer it
    assert t.moods()["a"] == "wait"
    clock.t += sessions.ASKED_SECS + 1
    assert t.moods()["a"] == "sleep"
    t.handle(ev("Stop", last_assistant_message="Push it?"))
    t.handle(ev("UserPromptSubmit"))
    assert t.moods()["a"] == "think"
    for text in ("Why? Because it was full.", "", None):
        t.handle(ev("Stop", last_assistant_message=text))
        assert t.moods()["a"] == "done"


def test_setup_and_flashing(tmp_path, monkeypatch):
    """Drives the setup page's requests with a stand-in for esptool."""
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(links, "usb_candidates", lambda cfg: [])
    tool = tmp_path / "tool.py"
    calls = tmp_path / "calls"
    tool.write_text(
        "import sys, time\n"
        "if sys.argv[1] == 'busy': sys.exit(\"could not open port 'COM9': PermissionError(13)\")\n"
        "if sys.argv[2] == 'chip': print('Chip is ' + ('ESP32-C3' if sys.argv[1] == 'c3' else 'ESP32-S3 (QFN56)')); sys.exit()\n"
        f"open({str(calls)!r}, 'a').write(' '.join(sys.argv[2:]) + ' ')\n"
        "print('Writing at 0x00001000... (100 %)', flush=True); time.sleep(.3)\n"
        "print('Writing at 0x00010000... (40 %)', flush=True); time.sleep(1)\n"
        "sys.exit(sys.argv[1] == 'flaky' and sys.argv[2] == '460800')\n")
    how = ["ok"]
    monkeypatch.setattr(flash, "esptool", lambda port, *args: [sys.executable, str(tool), how[0], "chip"])
    monkeypatch.setattr(flash, "command", lambda port, baud, chip, before: [sys.executable, str(tool), how[0], str(baud), chip])
    monkeypatch.setattr(flash, "version", lambda: "9.9.9")
    monkeypatch.setattr(flash, "ports", lambda: [{"port": "COM9", "name": "USB"}])

    async def go():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cfg = config.load()
        assert cfg["setup"] is False
        cfg["link"] = "usb"
        d = daemon.Daemon(cfg, port)
        task = asyncio.create_task(d.run())
        await asyncio.sleep(0.2)
        mine = f"X-Clawd: {d.token}\r\n"

        async def ui(method, path, body=None):
            st, raw = await http(port, method, "/ui" + path, body, mine)
            return st, json.loads(raw or b"{}")

        async def finished():
            pct = set()
            for _ in range(200):
                f = (await ui("GET", "/setup"))[1]["flash"]
                pct.add(f["pct"])
                if not f["on"]:
                    return f, pct
                await asyncio.sleep(0.05)
            raise AssertionError("still flashing")

        assert (await http(port, "POST", "/ui/flash", {"port": "COM9"}))[0] == 403  # not from our page
        assert not calls.exists()
        assert (await ui("POST", "/flash", {"port": "COM1"}))[0] == 400  # not a board
        assert (await ui("POST", "/flash", {"port": "COM9"}))[0] == 200
        assert (await ui("POST", "/flash", {"port": "COM9"}))[0] == 409
        f, pct = await finished()
        assert f == {"on": False, "pct": 100, "error": ""} and 40 in pct
        assert calls.read_text() == "460800 esp32s3 "
        how[0] = "flaky"  # a bad cable: tried again, slower
        await ui("POST", "/flash", {"port": "COM9"})
        assert (await finished())[0]["error"] == "" and calls.read_text().endswith("460800 esp32s3 115200 esp32s3 ")
        how[0] = "c3"  # nothing is written to a chip there is no image for
        before = calls.read_text()
        await ui("POST", "/flash", {"port": "COM9"})
        assert "another kind of chip" in (await finished())[0]["error"] and calls.read_text() == before
        how[0] = "busy"
        await ui("POST", "/flash", {"port": "COM9"})
        assert "another program" in (await finished())[0]["error"]
        assert (await ui("POST", "/setup", {"done": True}))[0] == 200 and config.load()["setup"] is True
        how[0] = "ok"  # quitting waits for the board to be finished
        await ui("POST", "/flash", {"port": "COM9"})
        await asyncio.sleep(0.3)
        await http(port, "POST", "/stop", {})
        await asyncio.wait_for(task, 15)
        assert d.flash == {"on": False, "pct": 100, "error": ""}

    asyncio.run(go())


def test_older_installs_skip_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"key": "k", "device_id": "64B2"}))
    assert config.load()["setup"] is True


def test_board_names_match_the_firmware():
    import re
    for file, boards in (("display.cpp", config.BOARDS), ("display_s3.cpp", config.S3_BOARDS)):
        src = (Path(__file__).resolve().parents[2] / "firmware/src" / file).read_text("utf-8")
        assert [n for n in re.findall(r'^    \{"(\w+)", Panel::', src, re.M) if n != "TEST320"] == list(boards)


def test_the_browser_clawd_is_up_to_date():
    here = Path(cli.__file__).parent
    version = __import__("re").search(r'FW_VERSION "([\d.]+)"', (here / "../../firmware/src/main.cpp").read_text("utf-8"))[1]
    assert version.encode() in (here / "clawd.wasm").read_bytes(), "run web/build_wasm.py"


def test_the_image_fits_the_chip():
    assert flash.chip_in("Chip is ESP32-D0WD-V3 (revision v3.1)") == "esp32"
    assert flash.chip_in("Chip is ESP32-S3 (QFN56) (revision v0.2)") == "esp32s3"
    for other in ("Chip is ESP32-S2", "Chip is ESP32-C3 (QFN32)", "Chip is ESP32-C6", "A fatal error occurred"):
        assert flash.chip_in(other) == ""
    old, new = flash.command("COM5", 460800), flash.command("COM6", 460800, "esp32s3")
    assert old[old.index("-z") + 1] == "0x1000" and new[new.index("-z") + 1] == "0x0"
    assert not any("s3" in Path(p).parts for p in old) and str(flash.FIRMWARE / "s3" / "firmware.bin") in new


def test_choosing_the_board():
    class Usb(links.Link):
        name, reply = "usb", "ok"

        async def _write(self, data):
            self.said = json.loads(data)
            self.inbox.put_nowait({"t": self.reply})

    async def go():
        d = daemon.Daemon(dict(config.DEFAULTS), 0)
        b = d.boards.all["64B2"] = boards.Board("64B2")
        b.link = Usb()
        assert await d.route("POST", "/board", {"t": "board", "v": "2432S032", "c": 3}) == (200, {"ok": True, "id": "64B2"})
        assert b.link.said == {"t": "board", "v": "2432S032", "c": 3} and b.relink
        assert (await d.route("POST", "/board", {"t": "board", "v": "", "c": 8}))[0] == 400
        b.link.reply = "denied"
        with pytest.raises(links.LinkError):
            await d.route("POST", "/board", {"t": "board", "v": "2432S024"})
    asyncio.run(go())


# ---- several boards ------------------------------------------------------
def test_sessions_are_shared_out(clock):
    t = Tracker(clock)
    one, two = boards.Board("1"), boards.Board("2")

    def show(*seats):
        clock.t += 1
        return [s and s.id[0] for s in t.share(list(seats))]
    assert show(one, two) == [None, None]
    t.handle(ev("UserPromptSubmit", sid="aaaaaaaa1"))
    assert show(one, two) == ["a", "a"]  # nothing else to show
    t.handle(ev("UserPromptSubmit", sid="bbbbbbbb1"))
    assert show(one, two) == ["a", "b"]
    clock.t += 1
    t.handle(ev("PreToolUse", sid="aaaaaaaa1", tool_name="Read"))
    t.handle(ev("PreToolUse", sid="bbbbbbbb1", tool_name="Read"))
    assert show(one, two) == ["a", "b"]  # they do not trade places
    t.handle(ev("PermissionRequest", sid="cccccccc1", tool_name="Bash"))
    got = show(one, two)
    assert "c" in got and len(set(got)) == 2
    t.handle(ev("Stop", sid="cccccccc1"))
    t.select("cccccccc", one)
    assert show(one, two)[0] == "c" and t.pin == ""
    t.select("bbbbbbbb", two)
    assert show(one, two) == ["c", "b"]
    t.handle(ev("PermissionRequest", sid="aaaaaaaa1", tool_name="Bash"))
    assert "a" in show(one, two)  # needs you, so it wins from a pick
    assert show(one) in (["a"], ["c"])


def test_one_board_config_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"key": "k", "device_id": "64B2", "last_host": "10.0.0.9"}))
    assert config.load()["boards"] == {"64B2": {"host": "10.0.0.9"}}
    assert config.DEFAULTS["boards"] == {}


def test_two_boards(tmp_path, monkeypatch):
    """Two on WiFi, one of which is then plugged in, next to a stranger's board and a printer."""
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    connect, opened, ports = links.WifiLink.connect, [], []
    monkeypatch.setattr(daemon, "HEARTBEAT", 0.5)

    async def go():
        fakes = {"10.0.0.1": Board("k", "AAAA"), "10.0.0.2": Board("k", "BBBB"), "10.0.0.3": Board("other", "CCCC")}
        srv = {h: await asyncio.start_server(b, "127.0.0.1", 0) for h, b in fakes.items()}

        async def reach(host):
            opened.append(host)
            link = await connect("127.0.0.1", srv[host].sockets[0].getsockname()[1])
            link.host = host
            return link
        monkeypatch.setattr(links.WifiLink, "connect", staticmethod(reach))
        monkeypatch.setattr(links, "discover", lambda: {h: b.ident for h, b in fakes.items()})
        monkeypatch.setattr(links, "usb_candidates", lambda cfg: list(ports))

        async def cable(port, key):
            opened.append(port)
            if port == "PRINTER":
                raise links.LinkError("PRINTER: no reply (hello)")
            link = await connect("127.0.0.1", srv["10.0.0.2"].sockets[0].getsockname()[1])
            await link.handshake(key)
            link.name, link.port = "usb", port
            return link
        monkeypatch.setattr(links, "open_usb", cable)
        monkeypatch.setattr(links, "open_ble", None)  # nothing is missing, so it is not used
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        d = daemon.Daemon({**config.DEFAULTS, "key": "k"}, port)
        run, (a, b, _) = asyncio.create_task(d.run()), fakes.values()

        async def until(ok):
            end = time.monotonic() + 6
            while not ok():
                assert time.monotonic() < end and not run.done(), "timed out"
                await asyncio.sleep(0.03)

        async def hook(name, sid, **kw):
            return await http(port, "POST", "/hook", ev(name, sid=sid, **kw))

        def prompt(sid, command):
            return asyncio.create_task(hook("PermissionRequest", sid, tool_name="Bash", tool_input={"command": command}))
        await until(lambda: len(d.boards.on) == 2 and a.states and b.states)
        assert set(d.cfg["boards"]) == {"AAAA", "BBBB"} and d.boards.refused == {"CCCC"}
        await hook("UserPromptSubmit", "aaaaaaaa1")
        await until(lambda: a.states[-1]["i"] == b.states[-1]["i"] == "aaaaaaaa")
        await hook("UserPromptSubmit", "bbbbbbbb1")
        await until(lambda: {a.states[-1]["i"], b.states[-1]["i"]} == {"aaaaaaaa", "bbbbbbbb"})
        # a pick on one board leaves the other alone
        first, second = (a, b) if a.states[-1]["i"] == "aaaaaaaa" else (b, a)
        assert first is a

        # each prompt is only on the board of its session, and only that board can answer it
        ja, jb = prompt("aaaaaaaa1", "ls a"), prompt("bbbbbbbb1", "ls b")
        await until(lambda: a.asks and b.asks and all(x.shown not in ("", "?") for x in d.boards.on))
        (ia, ta), (ib, tb) = *a.asks.items(), *b.asks.items()
        assert ta.endswith("ls a") and tb.endswith("ls b")
        b.tap(f"answer {ia} allow")
        await asyncio.sleep(0.2)
        assert not ja.done() and not jb.done()
        await until(lambda: d.boards.all["BBBB"].shown == ib)
        a.tap(f"answer {ia} allow")
        assert b'"allow"' in (await ja)[1] and not jb.done()
        b.tap(f"answer {ib} deny")
        assert b'"deny"' in (await jb)[1]

        # picking and commands go to one board
        await hook("Stop", "aaaaaaaa1")
        await hook("Stop", "bbbbbbbb1")
        await hook("UserPromptSubmit", "cccccccc1")
        a.tap("view aaaaaaaa")
        b.tap("view cccccccc")
        await until(lambda: (a.states[-1]["i"], b.states[-1]["i"]) == ("aaaaaaaa", "cccccccc"))
        a.got.clear(), b.got.clear()
        assert (await http(port, "POST", "/board", {"t": "flip", "id": "bbbb"}))[0] == 200
        await until(lambda: "flip" in b.got)
        assert "flip" not in a.got and "id" not in b.got["flip"]
        assert (await http(port, "POST", "/board", {"t": "flip", "id": "DDDD"}))[0] == 503
        st = json.loads((await http(port, "GET", "/status"))[1])
        assert [(x["id"], x["link"], x["shows"]) for x in st["boards"]] == [("AAAA", "wifi", "aaaaaaaa"), ("BBBB", "wifi", "cccccccc")]

        # plugging one in moves it to the cable; the printer is left alone after a few tries
        ports[:] = ["COM7", "PRINTER"]
        for _ in range(6):
            d.seek.set()
            await asyncio.sleep(0.1)
        await until(lambda: d.boards.all["BBBB"].link and d.boards.all["BBBB"].link.name == "usb")
        assert len(d.boards.on) == 2 and opened.count("PRINTER") == boards.TRIES and opened.count("COM7") == 1
        assert opened.count("10.0.0.3") == 1  # nor is the stranger's
        n = len(b.states)
        await until(lambda: len(b.states) > n and b.states[-1]["i"] == "cccccccc")  # still its own session

        # one goes away: the other goes on, and it comes back over WiFi
        ports.clear()
        was = len(a.states)
        d.boards.all["BBBB"].link._lost()
        await hook("PreToolUse", "cccccccc1", tool_name="Read")
        await until(lambda: d.boards.all["BBBB"].link and d.boards.all["BBBB"].link.name == "wifi" and b.states[-1]["s"] == "read")
        await until(lambda: len(a.states) > was)

        # writing to one board frees its port and leaves the other running
        ports[:] = ["COM7"]
        d.seek.set()
        await until(lambda: d.boards.on_port("COM7"))
        writing, done = asyncio.Event(), asyncio.Event()

        async def write_it(where, progress):
            assert where == "COM7" and not d.boards.on_port("COM7")
            writing.set()
            await done.wait()
        monkeypatch.setattr(flash, "write", write_it)
        monkeypatch.setattr(flash, "version", lambda: "9.9.9")
        monkeypatch.setattr(flash, "ports", lambda: [{"port": "COM7", "name": "USB"}])
        assert d.start_flash({"port": "COM7"})[0] == 200
        await until(writing.is_set)
        was = len(a.states)
        await until(lambda: len(a.states) > was + 1)
        assert [x.id for x in d.boards.on] == ["AAAA"]
        done.set()
        await until(lambda: d.boards.on_port("COM7") and not d.flash["error"])

        await http(port, "POST", "/stop", {})
        await asyncio.wait_for(run, 10)
        for s in srv.values():
            s.close()
    asyncio.run(go())


# ---- tray icon ------------------------------------------------------------
def test_tray_text():
    assert tray.describe({"l": "Thinking", "p": "my-app"}, ["usb"]) == "Thinking, my-app\nBoard on USB"
    assert tray.describe({"l": "Your turn", "p": ""}, []) == "Your turn\nNo board connected"
    assert tray.describe({"l": "Your turn", "p": ""}, ["usb", "wifi"]) == "Your turn\n2 boards connected"
    assert len(tray.describe({"l": "x" * 200, "p": "y" * 200}, ["ble"])) < 128


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_tray_icon(monkeypatch):
    done = []
    monkeypatch.setattr(tray.Tray, "menu", lambda self: self.act(tray.QUIT))
    icon = tray.Tray({tray.OPEN: lambda: done.append("open"), tray.QUIT: lambda: done.append("quit")})
    assert icon.ready.wait(5) and icon.hwnd
    icon.say("Thinking")
    for what in (tray.WM_LBUTTONUP, tray.WM_RBUTTONUP):
        icon.u.PostMessageW(icon.hwnd, tray.WM_ICON, 1, what)
    icon.close()
    assert done == ["open", "quit"] and not icon.thread.is_alive() and icon.hwnd is None


def test_window_buttons(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    done = []
    monkeypatch.setattr(floating, "do", lambda what, page=None: done.append(what) or {"found": True, "pinned": what == "pin"})
    monkeypatch.setattr(cli, "open_pet", lambda: done.append("open"))
    d = daemon.Daemon(dict(config.DEFAULTS))

    async def go():
        for what in ("pin", "move", "open"):
            assert (await d.panel("POST", "/window", {"do": what}))[0] == 200
        assert (await d.panel("POST", "/window", {"do": "anything"}))[0] == 400
        assert (await d.panel("POST", "/window", {"do": ["pin"]}))[0] == 400
        assert (await d.panel("POST", "/window", {"do": "pin", "page": ["1", 2]}))[0] == 400
    asyncio.run(go())
    assert done == ["pin", "move", "open"]


def test_no_window_elsewhere(monkeypatch):
    monkeypatch.setattr(floating.sys, "platform", "linux")
    assert floating.do("pin") == {"found": False, "pinned": False}


# ---- updates --------------------------------------------------------------
@pytest.fixture
def releases(tmp_path, monkeypatch):
    """A pretend GitHub with version 99.0.0."""
    import http.server
    import io
    import threading
    import zipfile
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("TokenChonk-Setup-99.0.0.exe", b"setup" * 100_000)
    web = {"zip": raw.getvalue(), "tag": "v99.0.0", "sha": "sha256:" + hashlib.sha256(raw.getvalue()).hexdigest()}

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            out = web["zip"] if self.path == "/download/v99.0.0/TokenChonk-Setup-99.0.0.zip" else json.dumps(
                {"tag_name": web["tag"], "assets": [{"name": "TokenChonk-Setup-99.0.0.zip", "digest": web["sha"]}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setattr(updates, "FEED", url + "/latest")
    monkeypatch.setattr(updates, "SITE", url)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    yield web
    srv.shutdown()
    srv.server_close()


def test_versions():
    assert updates.newer("1.10.0", "1.9.9") and updates.newer("2.0.0", "1.9.9")
    assert not updates.newer("1.7.1", "1.7.1") and not updates.newer("1.7.0", "1.7.1")


def test_update_download(releases):
    seen, got = [], updates.latest()
    assert got["version"] == "99.0.0"
    setup = updates.download(got, seen.append)
    assert setup.name == "TokenChonk-Setup-99.0.0.exe" and setup.read_bytes() == b"setup" * 100_000 and seen
    with pytest.raises(updates.UpdateError, match="damaged"):
        updates.download({**got, "sha": "0" * 64}, seen.append)
    assert not updates.folder().exists()  # nothing is left that could be run
    releases["sha"] = None
    with pytest.raises(updates.UpdateError, match="checksum"):
        updates.download(updates.latest(), seen.append)
    for tag in ("nightly", "v1.2", "v1.2.3/../x", None):
        releases["tag"] = tag
        with pytest.raises(updates.UpdateError):
            updates.latest()


def test_update_needs_a_click(releases, monkeypatch):
    ran = []

    class Setup:
        returncode = 2

        def poll(self):
            return 2
    monkeypatch.setattr(updates, "launch", lambda setup: ran.append(setup.name) or Setup())
    d = daemon.Daemon(dict(config.DEFAULTS))

    async def go():
        ask = lambda what: d.panel("POST", "/update", {"do": what})  # noqa: E731
        assert (await ask("install"))[0] == 400  # nothing found yet
        assert (await ask("check")) == (200, {"new": "99.0.0"})
        monkeypatch.setattr(updates, "installed", lambda: False)
        assert (await ask("install"))[0] == 400  # a copy from source
        monkeypatch.setattr(updates, "installed", lambda: True)
        d.flash["on"] = True
        assert (await ask("install"))[0] == 409
        d.flash["on"] = False
        assert not ran
        assert (await ask("later"))[0] == 200 and d.cfg["update_later"] == "99.0.0"
        assert (await ask("install"))[0] == 200 and (await ask("install"))[0] == 409
        await d.update_job
        assert ran == ["TokenChonk-Setup-99.0.0.exe"] and not d.update["on"] and "did not finish" in d.update["error"]
        releases["tag"] = "v0.0.1"
        assert (await ask("check")) == (200, {"new": ""})
    asyncio.run(go())
