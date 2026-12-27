// Draws scenes with clawd.wasm, without a board: node web/shots.js OUTDIR [shape] < scenes.jsonl
// Each line is a message for the board, or {"run": ms}, {"tap": [x, y]}, {"drag": [x1, y1, x2, y2]}, {"hold": [x, y]}, {"shot": "name"}.
// Shots are PPM files. Taps the board would report are printed.
const fs = require("fs"), path = require("path"), Clawd = require("../host/clawd_cyd/clawd.js");
globalThis.Response ??= class {};
(async () => {
  const [out, shape] = process.argv.slice(2), pet = await Clawd.load(fs.readFileSync(path.join(__dirname, "../host/clawd_cyd/clawd.wasm")), shape);
  let t = 0, px, state, sent = 0;
  const run = ms => { for (const end = t + ms; t < end;) { if (state && t - sent > 5000) { pet.send(state); sent = t; } t += 40; px = pet.frame(t); for (const m of pet.taps()) console.log(m); } };
  run(200);
  for (const l of fs.readFileSync(0, "utf8").split("\n").filter(Boolean)) {
    const m = JSON.parse(l);
    if (m.run) run(m.run);
    else if (m.tap) { pet.finger(...m.tap, true); run(120); pet.finger(...m.tap, false); run(200); }
    else if (m.hold) { pet.finger(...m.hold, true); run(1100); pet.finger(...m.hold, false); run(200); }
    else if (m.drag) { const [a, b, c, d] = m.drag; for (let i = 0; i <= 8; i++) { pet.finger(a + (c - a) * i / 8, b + (d - b) * i / 8, true); run(40); } pet.finger(c, d, false); run(200); }
    else if (m.shot) {
      const rgb = Buffer.alloc(pet.w * pet.h * 3);
      for (let i = 0; i < pet.w * pet.h; i++) { rgb[i * 3] = px[i * 4]; rgb[i * 3 + 1] = px[i * 4 + 1]; rgb[i * 3 + 2] = px[i * 4 + 2]; }
      fs.writeFileSync(path.join(out, m.shot + ".ppm"), Buffer.concat([Buffer.from(`P6 ${pet.w} ${pet.h} 255\n`), rgb]));
    } else { pet.send(m); if (m.t === "state") { state = {...m, w: undefined}; sent = t; } }  // repeated, as the host does
  }
})();
