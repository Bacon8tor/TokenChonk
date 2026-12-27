// Runs clawd.wasm, the board's own firmware (see web/sim), on a canvas. Used by the on-screen window and the flashing page.
"use strict";
const Clawd = {
  SHAPES: {wide: 0, small: 1, round: 2},

  async load(source, shape = "wide") {
    const module = await WebAssembly.compile(source instanceof Response ? await source.arrayBuffer() : source);
    let mem;
    const view = () => new DataView(mem.buffer);
    // The C library asks for these; nothing here needs more than "there is nothing".
    const wasi = {
      environ_sizes_get: (a, b) => { view().setUint32(a, 0, true); view().setUint32(b, 0, true); return 0; },
      clock_time_get: (id, precision, at) => { view().setBigUint64(at, BigInt(Math.round(Date.now())) * 1000000n, true); return 0; },
      fd_write: (fd, iovs, n, at) => { let sum = 0; for (let i = 0; i < n; i++) sum += view().getUint32(iovs + i * 8 + 4, true); view().setUint32(at, sum, true); return 0; },
      proc_exit: code => { throw new Error("Clawd stopped: " + code); },
    };
    const imports = {};
    for (const {module: m, name} of WebAssembly.Module.imports(module)) (imports[m] ??= {})[name] = wasi[name] || (() => 8);  // 8: no such file
    const x = (await WebAssembly.instantiate(module, imports)).exports;
    mem = x.memory;
    x._initialize?.();
    x.start(Clawd.SHAPES[shape] ?? 0, Math.floor(Math.random() * 2 ** 31));
    const w = x.width(), h = x.height(), enc = new TextEncoder(), dec = new TextDecoder();
    return {
      w, h,
      send(msg) {  // one line of the board's protocol
        const b = enc.encode(JSON.stringify(msg)), at = x.input();
        if (b.length >= x.inputSize()) return;
        const m = new Uint8Array(mem.buffer, at, b.length + 1);
        m.set(b); m[b.length] = 0;
        x.line();
      },
      frame(ms) { const at = x.frame(ms); return new Uint8ClampedArray(mem.buffer, at, w * h * 4); },
      finger(px, py, down) { x.finger_(Math.round(px), Math.round(py), down ? 1 : 0); },
      taps() {  // what the board would have told the computer, like "view 1a2b3c4d"
        const at = x.tapped(), m = new Uint8Array(mem.buffer);
        return dec.decode(m.slice(at, m.indexOf(0, at))).split("\n").filter(Boolean);
      },
    };
  },

  // Draws it and passes on the mouse or finger. tap gets what each touch means, and every: [ms, fn] runs fn while it is on show.
  // Call moved() after putting the canvas in another window.
  show(pet, canvas, {tap = () => {}, every} = {}) {
    canvas.width = pet.w; canvas.height = pet.h;
    const g = canvas.getContext("2d"), born = performance.now();
    const calm = matchMedia("(prefers-reduced-motion:reduce)");
    let last = -1e9, asked = 0, down = false, turn = 0;
    const at = e => { const r = canvas.getBoundingClientRect(); return [(e.clientX - r.left) * pet.w / r.width, (e.clientY - r.top) * pet.h / r.height]; };
    const inside = v => [Math.max(0, Math.min(pet.w - 1, v[0])), Math.max(0, Math.min(pet.h - 1, v[1]))];
    let held = 0, spot = [0, 0];
    canvas.addEventListener("pointerdown", e => { if (e.button) return; down = true; held = performance.now(); canvas.setPointerCapture(e.pointerId); spot = inside(at(e)); pet.finger(...spot, true); });
    canvas.addEventListener("pointermove", e => { if (down) { spot = inside(at(e)); pet.finger(...spot, true); } });
    const up = () => { if (!down) return; down = false; const wait = Math.max(0, 90 - (performance.now() - held)); setTimeout(() => { if (!down) pet.finger(...spot, false); }, wait); };  // a quick click still counts
    canvas.addEventListener("pointerup", up); canvas.addEventListener("pointercancel", up);
    const begin = () => {
      const mine = ++turn, next = () => (canvas.ownerDocument.defaultView || window).requestAnimationFrame(tick);
      const tick = () => {
        if (mine !== turn) return;
        next();
        const now = performance.now();
        if (every && now - asked >= every[0]) { asked = now; every[1](); }
        if (now - last < (calm.matches && !down ? 1000 : 38)) return;  // 25 frames a second, like the board
        last = now;
        g.putImageData(new ImageData(pet.frame(now - born), pet.w, pet.h), 0, 0);
        for (const m of pet.taps()) tap(m);
      };
      next();
    };
    begin();
    return {moved: begin};
  },
};
if (typeof module !== "undefined") module.exports = Clawd;
