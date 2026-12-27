"use strict";
(() => {
  const $ = id => document.getElementById(id);
  // Button, mood, what the screen says, act and vibe: the same fields the board gets.
  const MOODS = [["thinking", "think", "Thinking"], ["editing", "type", "Editing"], ["reading", "read", "Reading"], ["searching", "read", "Searching", 3],
    ["testing", "bash", "Testing", 1], ["pushing", "bash", "Pushing", 2], ["browsing", "web", "Browsing"], ["running agents", "agent", "Delegating"],
    ["waiting for you", "wait", "Needs you"], ["stuck", "error", "Oops"], ["done", "done", "Done"], ["compacting", "compact", "Working it off"], ["idle", "idle", "Your turn"], ["asleep", "sleep", "Napping"]];
  let pet, on = 0, begun = local(), best = 0;
  function local() { return Math.floor(Date.now() / 1000) - new Date().getTimezoneOffset() * 60; }

  function send() {
    const [, s, l, x = 0] = MOODS[on], now = local(), over = ["done", "idle", "sleep"].includes(s);
    $("pct").textContent = $("fat").value + "%";
    pet?.send({t: "state", s, l, d: "", p: "try me", c: $("fat").value * 4000, m: 400000, n: 1, a: s === "agent" ? 4 : 0, i: "demo", f: 0,
      x, v: 0, b: s === "agent" ? 0 : begun, z: over ? now : 0, w: now});
  }
  function info() { pet.send({t: "info", u: [], wx: 0, tp: "", lv: 3, xp: 40, of: 0, hd: 0, rc: [6, 84, 62], mu: true, vo: 0, dm: false, hb: [], bg: [4, 18], bn: "", ds: 3, gs: best}); }
  function pick(i) {
    on = i; begun = local();
    [...$("moods").children].forEach((b, n) => b.setAttribute("aria-pressed", n === i));
    send();
  }
  $("moods").append(...MOODS.map(([name], i) => { const b = document.createElement("button"); b.type = "button"; b.textContent = name; b.onclick = () => pick(i); return b; }));
  $("fat").oninput = send;
  pick(0);
  fetch("clawd.wasm").then(r => Clawd.load(r)).then(p => {
    pet = p; info(); send();
    Clawd.show(p, $("pet"), {every: [4000, send], tap(m) { const [what, n] = m.split(" "); if (what === "score") { best = Math.max(best, +n); info(); } }});
  }).catch(e => { document.querySelector("figcaption").textContent = "The live demo could not start here: " + e.message; });
})();
