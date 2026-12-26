#include "creature.h"
#include "scenery.h"
#include <math.h>

static const int GROUND = 51;

void applyPalette(lgfx::LGFX_Sprite& s) {
  static const uint32_t rgb[16] = {0x181818, 0x393431, 0xD97757, 0xAE5438, 0xEFA083, 0x080808, 0xF5F0E6, 0xA8A49A,
                                   0x5E5B55, 0x7FC46B, 0x4A86C8, 0xE0483E, 0xF2C14E, 0xF08AA0, 0x7A5238, 0x292829};
  s.createPalette();
  for (int i = 0; i < 16; i++) s.setPaletteColor(i, (rgb[i] >> 16) & 255, (rgb[i] >> 8) & 255, rgb[i] & 255);
  if (ui::round) s.setPaletteColor(PANEL, 0, 0, 0);  // melts into the edge of the glass
}

static float clamp01(float v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
static float smooth(float v) { v = clamp01(v); return v * v * (3 - 2 * v); }
static float wave(uint32_t t, float periodMs, float phase = 0) { return sinf(t * 6.2832f / periodMs + phase); }

void Creature::cell(int x, int y, int w, int h, uint8_t c) { ui::cell(*g, x, y, w, h, c); }

void Creature::setState(const AgentState& s) {
  uint32_t now = millis();
  if (s.mood != st.mood) { moodAt = now; jiggle = 1; }
  float next = s.full ? clamp01((float)s.used / s.full) : 0;
  // Context grew: he eats the new tokens before getting fatter.
  if (!first && s.used > st.used && (s.used - st.used) * 200 > s.full && !eating) { eating = true; eatAt = now; meal = s.food; }
  if (first && s.used) { fat = next; first = false; }
  target = next;
  st = s;
}

void Creature::poke() { poked = true; pokeAt = millis(); jiggle = 1.6f; }

// Body silhouette: a plain block when thin, a pear when fat. t is 0 top..1 bottom.
float Creature::halfWidth(float q) const {
  float bulge = q < 0.62f ? smooth(q / 0.62f) : 1 - 0.30f * powf((q - 0.62f) / 0.38f, 2);
  float w = 11 + fat * (6 + 26 * bulge);
  w += jiggle * (0.6f + 3.0f * fat) * bulge * wave(t, 260, q * 3.0f);
  return w;
}

void Creature::spark(int cx, int cy, int r, float a, uint8_t c) {
  const int u = ui::small ? 3 : 4;
  for (int i = 0; i < 8; i++) {
    float an = a + i * 0.7854f, rr = ui::P(r) * (i & 1 ? 0.72f : 1.0f);
    // Plain squares: LovyanGFX's anti-aliased lines crash on paletted sprites.
    for (float d = 0; d <= rr; d += u * 0.75f)
      g->fillRect(ui::P(cx) + (int)(cosf(an) * d) - u / 2, ui::P(cy) + (int)(sinf(an) * d) - u / 2, u, u, c);
  }
}

void Creature::heart(int x, int y) {
  cell(x, y, 2, 2, PINK); cell(x + 3, y, 2, 2, PINK);
  cell(x, y + 1, 5, 2, PINK); cell(x + 1, y + 3, 3, 1, PINK); cell(x + 2, y + 4, 1, 1, PINK);
}

// A mini Clawd hard at work on his own tiny laptop.
void Creature::worker(int x, int i) {
  int bob = (t / 210 + i) & 1, y = GROUND - 7 + bob;
  cell(x, y, 9, 6 - bob, CLAY); cell(x - 1, y + 2, 1, 2, CLAY); cell(x + 9, y + 2, 1, 2, CLAY);
  cell(x + 2, y + 1, 1, 2, INK); cell(x + 6, y + 1, 1, 2, INK);
  cell(x + 1, GROUND - 1, 1, 2, CLAY_D); cell(x + 7, GROUND - 1, 1, 2, CLAY_D);
  cell(x + 1, GROUND - 3, 7, 3, GREY); cell(x + 2, GROUND - 2, 5, 1, GREY_D);
  cell(x, GROUND, 9, 1, CREAM);
  static const uint8_t cs[3] = {YELLOW, CREAM, PINK};
  int k = (t / 70 + i * 9) % 20;
  if (k < 14) cell(x + 2 + (i * 3 + k / 5) % 5, y - 2 - k / 2, 2, 1, cs[(k / 5 + i) % 3]);
}

void Creature::hardHat() {
  int w = max(6, (int)lroundf(halfWidth(0.05f)) - 3), x = cxCell;
  cell(x - w + 2, top - 4, w * 2 - 4, 1, YELLOW);
  cell(x - w + 1, top - 3, w * 2 - 2, 3, YELLOW);
  cell(x - 1, top - 5, 3, 4, CREAM);
  cell(x - w - 2, top, w * 2 + 4, 1, YELLOW);
}

// 1 beanie, 2 party, 3 cowboy, 4 wizard, 5 crown, 6 top hat, 7 santa, 8 witch, 9 leprechaun.
void Creature::hat() {
  int w = max(6, (int)lroundf(halfWidth(0.05f)) - 3), x = cxCell, y = top;
  auto cone = [&](int h, int base, uint8_t c, int lean) {
    for (int r = 0; r < h; r++) {
      int hw = max(1, base * (r + 1) / h);
      cell(x - hw + lean * (h - r) / h, y - h + r, hw * 2, 1, c);
    }
  };
  switch (hatKind) {
    case 1:
      cell(x - w + 2, y - 4, w * 2 - 4, 1, BLUE); cell(x - w, y - 3, w * 2, 2, BLUE);
      cell(x - w - 1, y - 1, w * 2 + 2, 2, CREAM); cell(x - 1, y - 6, 3, 2, CREAM);
      break;
    case 2:
      cone(8, 5, PINK, 0);
      cell(x - 2, y - 5, 3, 1, YELLOW); cell(x - 3, y - 2, 6, 1, YELLOW); cell(x - 1, y - 10, 2, 2, YELLOW);
      break;
    case 3:
      cell(x - w + 2, y - 6, w - 3, 1, BROWN); cell(x + 1, y - 6, w - 3, 1, BROWN);
      cell(x - w + 1, y - 5, w * 2 - 2, 4, BROWN); cell(x - w + 1, y - 2, w * 2 - 2, 1, RED);
      cell(x - w - 4, y - 1, w * 2 + 8, 1, BROWN); cell(x - w - 5, y - 2, 2, 1, BROWN); cell(x + w + 3, y - 2, 2, 1, BROWN);
      break;
    case 4:
      cone(10, w - 1, BLUE, 3);
      cell(x - w - 3, y - 1, w * 2 + 6, 1, BLUE);
      cell(x - 2, y - 3, 1, 1, YELLOW); cell(x + 2, y - 5, 1, 1, YELLOW); cell(x + 1, y - 8, 1, 1, YELLOW);
      break;
    case 5:
      cell(x - w, y - 2, w * 2, 2, YELLOW);
      for (int i = 0; i < 4; i++) cell(x - w + i * (w * 2 - 2) / 3, y - 5, 2, 3, YELLOW);
      cell(x - 1, y - 2, 2, 1, RED); cell(x - w + 2, y - 2, 1, 1, BLUE); cell(x + w - 3, y - 2, 1, 1, BLUE);
      break;
    case 6:
      cell(x - w + 2, y - 8, w * 2 - 4, 7, INK); cell(x - w + 2, y - 3, w * 2 - 4, 1, RED); cell(x - w - 1, y - 1, w * 2 + 2, 1, INK);
      break;
    case 7:
      cone(7, w, RED, w);
      cell(x + w - 1, y - 7, 3, 3, CREAM); cell(x - w - 1, y - 1, w * 2 + 2, 2, CREAM);
      break;
    case 8:
      cone(9, w - 2, INK, -3);
      cell(x - w + 1, y - 2, w * 2 - 2, 1, YELLOW); cell(x - w - 4, y - 1, w * 2 + 8, 1, INK);
      break;
    case 9:
      cell(x - w + 2, y - 7, w * 2 - 4, 6, GREEN); cell(x - w + 2, y - 3, w * 2 - 4, 1, INK); cell(x - 1, y - 3, 2, 1, YELLOW);
      cell(x - w - 1, y - 1, w * 2 + 2, 1, GREEN);
      break;
  }
}

// What the context grew on: 0 coin, 1 sandwich, 2 sushi, 3 hot dog, 4 donut, 5 a whole pizza.
void Creature::snack(int x, int y) {
  switch (meal) {
    case 1:
      cell(x - 3, y - 3, 7, 2, BROWN); cell(x - 4, y - 1, 9, 1, GREEN); cell(x - 3, y, 7, 1, RED); cell(x - 3, y + 1, 7, 2, BROWN);
      break;
    case 2:
      cell(x - 3, y - 2, 7, 5, INK); cell(x - 2, y - 3, 5, 5, CREAM); cell(x - 1, y - 2, 3, 2, PINK);
      break;
    case 3:
      cell(x - 4, y - 1, 9, 3, BROWN); cell(x - 5, y - 2, 11, 2, RED); cell(x - 3, y - 2, 2, 1, YELLOW); cell(x + 1, y - 2, 2, 1, YELLOW);
      break;
    case 4:
      cell(x - 2, y - 3, 5, 7, PINK); cell(x - 3, y - 2, 7, 5, PINK); cell(x - 1, y - 1, 3, 3, BROWN); cell(x, y, 1, 1, INK);
      cell(x - 2, y - 2, 1, 1, CREAM); cell(x + 2, y + 2, 1, 1, YELLOW);
      break;
    case 5:
      cell(x - 7, y - 5, 15, 2, BROWN);
      for (int r = 0; r < 9; r++) cell(x - 6 + r * 2 / 3, y - 3 + r, 13 - r * 4 / 3, 1, YELLOW);
      cell(x - 4, y - 2, 2, 2, RED); cell(x + 2, y - 1, 2, 2, RED); cell(x - 1, y + 2, 2, 2, RED);
      break;
    default:
      cell(x - 1, y - 2, 3, 5, YELLOW); cell(x - 2, y - 1, 5, 3, YELLOW); cell(x, y - 1, 1, 3, BROWN);
  }
}

void Creature::mini(lgfx::LGFX_Sprite& g, int x, int y, float fat, Mood mood, uint32_t now) {
  const int u = ui::small ? 2 : 3;
  auto box = [&](int cx, int cy, int w, int h, uint8_t c) { g.fillRect(x + cx * u, y + cy * u, w * u, h * u, c); };
  bool asleep = mood == Mood::Sleep, wait = mood == Mood::Wait, rest = asleep || mood == Mood::Idle || mood == Mood::Done;
  int bob = wait ? (now / 180) % 3 : rest ? 0 : (now / 200) & 1;
  int w = 6 + lroundf(fat * 8), h = 9 + lroundf(fat * 6), t = -h - 2 - bob;
  box(-w - 1, 0, w * 2 + 2, 1, GREY_D);
  box(-w + 1, -2 - bob, 2, 2, CLAY_D); box(w - 3, -2 - bob, 2, 2, CLAY_D);
  int arm = wait ? t - 1 + (now / 160) % 2 * 2 : t + h / 2;
  box(-w - 2, arm, 3, 3, CLAY); box(w - 1, arm, 3, 3, CLAY);
  box(-w + 1, t, w * 2 - 2, 1, CLAY); box(-w, t + 1, w * 2, h - 1, CLAY); box(-w, t + h - 1, w * 2, 1, CLAY_D);
  if (fat > 0.3f) box(-w / 2, t + h / 2, w / 2 * 2, h / 2 - 1, CLAY_L);
  bool shut = asleep || (now % 3700) < 130;
  for (int e : {-4, 2}) box(e, t + (shut ? 4 : 2), 2, shut ? 1 : 3, INK);
  g.setTextDatum(lgfx::middle_center);
  g.setFont(&fonts::FreeSansBold9pt7b);
  if (asleep) { g.setTextColor(GREY); g.drawString((now / 700) & 1 ? "z" : "Z z", x + ui::S(50), y + t * u - 2); }
  if (wait) { g.setTextColor(YELLOW); g.drawString("!", x + ui::S(58), y + t * u + 4); }
  if (mood == Mood::Error) { g.setTextColor(RED); g.drawString("x", x + ui::S(58), y + t * u + 4); }
  if (!rest && !wait && mood != Mood::Error)
    for (int i = 0; i < 3; i++) g.fillRect(x + (int)ui::S(48) + i * 7, y + t * u + 2 - (int)((now / 200) % 3 == i) * 4, 4, 4, CREAM);
}

void Creature::shades() {
  int l = cxCell - gapEyes - 4, r = cxCell + gapEyes - 3;
  cell(l, eyeY, 7, 4, INK); cell(r, eyeY, 7, 4, INK);
  cell(l, eyeY, r - l + 7, 1, INK);
  cell(l + 1, eyeY + 1, 2, 1, GREY); cell(r + 1, eyeY + 1, 2, 1, GREY);
}

void Creature::setClock(const char* h, const char* ap, const char* d) {
  strlcpy(hhmm, h, sizeof hhmm); strlcpy(ampm, ap, sizeof ampm); strlcpy(date, d, sizeof date);
}

void Creature::clock() {
  static const uint16_t glyph[10] = {0x7B6F, 0x2C97, 0x73E7, 0x73CF, 0x5BC9, 0x79CF, 0x79EF, 0x7249, 0x7BEF, 0x7BCF};
  if (!hhmm[0]) return;
  uint8_t ink = scenery::night() ? CREAM : INK;
  const int Z = ui::S(12), STEP = ui::S(44), COLON = ui::S(20);
  int width = -ui::S(8);
  for (const char* p = hhmm; *p; p++) width += *p == ':' ? COLON : STEP;
  int x = (ui::W - width) / 2, y = 2;
  for (const char* p = hhmm; *p; p++) {
    if (*p == ':') {
      if ((t / 500) & 1) { g->fillRect(x, y + ui::S(16), Z, Z, ink); g->fillRect(x, y + ui::S(40), Z, Z, ink); }
      x += COLON;
      continue;
    }
    uint16_t bits = glyph[*p - '0'];
    for (int i = 0; i < 15; i++)
      if (bits >> (14 - i) & 1) g->fillRect(x + i % 3 * Z, y + i / 3 * Z, Z, Z, ink);
    x += STEP;
  }
  g->setTextColor(ink);
  g->setFont(ui::small ? &fonts::FreeSansBold9pt7b : &fonts::FreeSansBold12pt7b);
  g->setTextDatum(lgfx::bottom_left);
  if (ampm[0]) g->drawString(ampm, x + 2, y + ui::S(60));
  g->setTextDatum(lgfx::top_center);
  g->drawString(date, ui::W / 2, y + ui::S(64));
}

void Creature::body(const Pose& p) {
  int legs = lroundf(4 - 2 * fat);
  float hf = (14 + 21 * fat) * (1 - 0.12f * p.squash);
  bodyH = lroundf(hf);
  cxCell = lroundf(p.cx + p.tremble * wave(t, 70));
  int cx = cxCell;
  baseY = GROUND - legs - lroundf(p.lift);
  top = baseY - bodyH;

  // Shadow shrinks as he jumps.
  int sw = lroundf(halfWidth(0.7f) - p.lift * 0.5f);
  cell(cx - sw, GROUND, sw * 2, 1, INK);

  // Legs.
  float spread = halfWidth(1) * 0.78f;
  for (int i = 0; i < 4; i++) {
    float k = (i < 2 ? -1 : 1) * (i == 0 || i == 3 ? 1.0f : 0.52f);
    int lx = lroundf(cx + k * spread) - 1;
    int up = p.legPhase >= 0 && sinf(p.legPhase + i * 1.9f) > 0 ? 1 : 0;
    cell(lx, baseY - 1, 2 + (fat > 0.5f), legs + 1 - up, CLAY_D);
  }

  // Arms, drawn first so the belly overlaps them. arm: -1 down .. 1 raised.
  float shoulder = 0.42f;
  int ay = top + lroundf(bodyH * shoulder);
  int al = ay - lroundf(p.armL * 4), ar = ay - lroundf(p.armR * 4);
  // Anchor to the silhouette at the arm's own height so it never floats free.
  int wl = lroundf(halfWidth(clamp01((al + 3.5f - top) / bodyH))), wr = lroundf(halfWidth(clamp01((ar + 3.5f - top) / bodyH)));
  cell(cx - wl - 4, al, 8, 4, CLAY);
  cell(cx + wr - 4, ar, 8, 4, CLAY);

  // Torso, one row at a time, with a shaded underside.
  for (int r = 0; r < bodyH; r++) {
    float q = (r + 0.5f) / bodyH;
    int w = lroundf(halfWidth(q));
    if (fat > 0.15f && (r == 0 || r == bodyH - 1)) w -= 1 + lroundf(fat * 2);
    cell(cx - w, top + r, w * 2, 1, q > 0.9f ? CLAY_D : CLAY);
    if (fat > 0.25f) cell(cx + w - 1 - (fat > 0.6f), top + r, 1 + (fat > 0.6f), 1, CLAY_D);
  }

  // Belly.
  if (fat > 0.22f) {
    float k = clamp01((fat - 0.22f) / 0.6f);
    int bh = lroundf(bodyH * (0.28f + 0.24f * k)), bw = lroundf(halfWidth(0.68f) * (0.45f + 0.25f * k));
    int by = top + lroundf(bodyH * 0.44f);
    for (int r = 0; r < bh; r++) {
      float y = (r + 0.5f) / bh * 2 - 1;
      int w = lroundf(bw * sqrtf(1 - y * y));
      cell(cx - w, by + r, w * 2, 1, CLAY_L);
    }
    if (fat > 0.45f) cell(cx - 1, by + bh * 2 / 3, 2, 1, CLAY_D);
  }

  // Face. Eyes stay the same size, so he reads as fatter rather than larger.
  int gap = gapEyes = 6 + lroundf(fat * 5);
  eyeY = top + 3 + lroundf(fat * 2);
  int ex[2] = {cx - gap - 1 + p.lookX, cx + gap - 1 + p.lookX}, ey = eyeY + p.lookY;
  for (int i = 0; i < 2; i++) {
    int x = ex[i];
    switch (p.eyes) {
      case Normal: cell(x, ey, 2, 4, INK); break;
      case Wide: cell(x - 1, ey - 1, 4, 5, CREAM); cell(x, ey, 2, 3, INK); break;
      case Closed: cell(x - 1, ey + 2, 4, 1, INK); break;
      case Happy: cell(x - 1, ey + 2, 1, 1, INK); cell(x, ey + 1, 2, 1, INK); cell(x + 2, ey + 2, 1, 1, INK); break;
      case Dead:
        for (int d = 0; d < 4; d++) { cell(x - 1 + d, ey + d, 1, 1, INK); cell(x + 2 - d, ey + d, 1, 1, INK); }
        break;
    }
  }
  if (fat > 0.35f) {  // chubby cheeks
    cell(cx - gap - 5, eyeY + 5, 3, 2, PINK);
    cell(cx + gap + 2, eyeY + 5, 3, 2, PINK);
  }
  if (p.mouth) cell(cx - 2, eyeY + 4, 4, 3, INK);
  else if (fat > 0.35f) cell(cx - 1, eyeY + 5, 2, 1, INK);
  if (fat > 0.6f) {  // double chin
    int cw = gap + 1;
    cell(cx - cw, eyeY + 8, cw * 2, 1, CLAY_D);
    cell(cx - cw - 1, eyeY + 7, 1, 1, CLAY_D);
    cell(cx + cw, eyeY + 7, 1, 1, CLAY_D);
  }
  if (p.headband) {
    int w = lroundf(halfWidth(0.08f));
    cell(cx - w, top + 1, w * 2, 2, RED);
  }
}

void Creature::sweat() {
  int d = (t / 90) % 14, w = lroundf(halfWidth(0.2f));
  if (d < 9) cell(cxCell + w + 2, top + d, 1, 2, BLUE);
  int e = (t / 90 + 7) % 14;
  if (e < 9) cell(cxCell - w - 3, top + e, 1, 2, BLUE);
}

void Creature::draw(uint32_t now) {
  float dt = last ? min(0.1f, (now - last) / 1000.0f) : 0;
  last = t = now;
  uint32_t age = now - moodAt;
  if (!(eating && now - eatAt < 900)) {
    float rate = target < fat ? 0.45f : 0.12f;  // slims fast, fattens slowly
    // Exercise: the weight comes off while he works out, then settles on the real number.
    float goal = st.mood == Mood::Compact ? target * max(0.15f, expf(-(float)age / 30000.0f)) : target;
    float d = goal - fat;
    fat += fabsf(d) < rate * dt ? d : copysignf(rate * dt, d);
  }
  jiggle *= powf(0.12f, dt);
  if (jiggle < 0.02f) jiggle = 0;

  scenery::draw(*g, now, st.mood == Mood::Sleep && hhmm[0]);
  bool dark = scenery::night();
  float sip = 0;  // 0..1, drink raised while relaxing

  Pose p;
  bool blink = (now % 3700) < 130;
  p.squash = 0.5f + 0.5f * wave(now, 2600);  // breathing
  if (blink) p.eyes = Closed;
  int side = lroundf(halfWidth(0.3f)), workout = age / 8000 % 3;

  switch (st.mood) {
    case Mood::Sleep:
      p.squash = 1.2f + 0.8f * wave(now, 4200);
      p.eyes = Closed;
      p.armL = p.armR = -1;
      break;
    case Mood::Idle: {  // your turn: he puts his feet up
      p.squash = 1.0f + 0.5f * wave(now, 3600);
      if (dark) {
        p.cx = 74;
        p.lookX = -2;
        p.armL = 0.1f + 0.15f * wave(now, 2600);
        if ((now / 5000) % 3 == 2) p.eyes = Happy;
      } else {
        sip = smooth((wave(now, 7000) - 0.55f) * 4);
        p.armR = -0.4f + 1.0f * sip;
        p.armL = -0.8f;
      }
      break;
    }
    case Mood::Think:
      p.lookX = 1; p.lookY = -1;
      p.armR = 0.9f + 0.2f * wave(now, 700);
      p.cx = 52 + 1.5f * wave(now, 2200);
      break;
    case Mood::Type:
      p.armL = -0.8f + 0.7f * ((now / 90) & 1);
      p.armR = -0.8f + 0.7f * ((now / 90 + 1) & 1);
      p.lookY = 1;
      jiggle = max(jiggle, 0.18f);
      break;
    case Mood::Bash:
      p.cx = 78 - 8 * fat; p.lookX = -2;
      p.armL = 0.4f + 0.8f * wave(now, 260);
      jiggle = max(jiggle, 0.15f);
      break;
    case Mood::Read:
      p.lookY = 1; p.lookX = lroundf(2 * wave(now, 1700));
      p.armL = p.armR = -0.4f;
      break;
    case Mood::Web:
      p.cx = 46 + 6 * fat; p.lookX = 2;
      p.armR = 0.6f + 0.4f * wave(now, 900);
      break;
    case Mood::Agent:
      p.armL = 1.0f + 0.7f * wave(now, 620); p.armR = -0.5f;  // directing the crew
      p.lookX = (now / 1500) & 1 ? 2 : -2;
      jiggle = max(jiggle, 0.12f);
      break;
    case Mood::Wait:
      p.eyes = blink ? Closed : Wide;
      p.armL = 1.4f + 0.9f * wave(now, 320); p.armR = 1.4f - 0.9f * wave(now, 320);
      p.lift = (4 - 2.5f * fat) * fabsf(wave(now, 900));
      jiggle = max(jiggle, 0.3f);
      break;
    case Mood::Done:
      p.eyes = Happy;
      p.armL = p.armR = 1.8f;
      p.lift = age < 6000 ? (8 - 5 * fat) * fabsf(wave(now, 1000)) : 0;
      if (age < 6000) jiggle = max(jiggle, 0.45f);
      break;
    case Mood::Error:
      p.eyes = Dead;
      p.armL = p.armR = -1;
      p.cx = 60 + 1.5f * wave(now, 1500);
      p.squash = 1.6f;
      break;
    case Mood::Compact:
      p.headband = true;
      jiggle = max(jiggle, 0.7f);
      if (workout == 1) {  // dumbbells
        p.armL = p.armR = 0.5f + 1.1f * wave(now, 1100);
        p.eyes = p.armL > 1 ? Closed : Normal;
      } else if (workout == 2) {  // skipping
        p.lift = 5 * max(0.0f, wave(now, 560));
        p.armL = p.armR = -0.3f;
      } else {
        p.legPhase = now / 55.0f;
        p.armL = 0.9f * wave(now, 340); p.armR = -0.9f * wave(now, 340);
        p.lift = 2 + fabsf(wave(now, 340));
      }
      break;
    default: break;
  }

  if (fat > 0.9f && st.mood != Mood::Sleep) p.tremble = 0.7f;
  if (poked) {
    if (now - pokeAt > 1800) poked = false;
    else { p.eyes = Happy; p.lookX = p.lookY = 0; }
  }
  int crumb = -1;
  if (eating) {
    crumb = now - eatAt;
    if (crumb > 2700) { eating = false; crumb = -1; }
    else if (p.eyes != Dead) { p.mouth = (crumb / 150) & 1; p.eyes = Happy; }
  }

  // Props behind him.
  if (st.mood == Mood::Sleep) clock();
  if (st.mood == Mood::Idle && !dark) {  // parasol
    cell(59, 6, 2, GROUND - 5, GREY);
    for (int r = 0; r < 9; r++) {
      int w = lroundf(36 * sqrtf(1 - (8 - r) * (8 - r) / 81.0f));
      for (int x = -w; x < w; x++) cell(60 + x, 1 + r, 1, 1, ((x + 108) / 12) & 1 ? RED : CREAM);
    }
  }
  if (st.mood == Mood::Compact && workout == 0) {
    cell(18, GROUND - 1, 84, 2, GREY_D);
    for (int i = 0; i < 84; i += 7) cell(18 + (i + 84 - (now / 40) % 7) % 84, GROUND - 1, 2, 1, GREY);
    cell(100, GROUND - 26, 2, 26, GREY); cell(94, GROUND - 26, 8, 2, GREY);
  }

  body(p);
  bool roof = st.mood == Mood::Agent || st.mood == Mood::Compact || (st.mood == Mood::Sleep && top < 33 && hhmm[0]);
  if (!roof) hat();
  if ((fat > 0.8f && st.mood != Mood::Sleep) || st.mood == Mood::Compact) sweat();

  // Props in front.
  side = lroundf(halfWidth(0.3f));
  uint8_t zed = dark ? CREAM : GREY_D;
  switch (st.mood) {
    case Mood::Idle:
      if (dark) {  // campfire and a marshmallow on a stick
        int fx = 16, f = (now / 120) % 4;
        static const int8_t hgt[4][5] = {{3, 6, 9, 5, 2}, {2, 7, 8, 6, 3}, {4, 5, 10, 7, 2}, {2, 8, 7, 5, 4}};
        for (int i = 0; i < 5; i++) {
          int h = hgt[f][i];
          cell(fx - 5 + i * 2, GROUND - 1 - h, 2, h, RED);
          cell(fx - 5 + i * 2, GROUND - 1 - h * 2 / 3, 2, h * 2 / 3, i == 2 ? YELLOW : CLAY);
        }
        cell(fx - 7, GROUND - 1, 14, 2, BROWN); cell(fx - 5, GROUND - 2, 3, 1, BROWN); cell(fx + 3, GROUND - 2, 3, 1, BROWN);
        for (int i = 0; i < 3; i++) {
          int k = (now / 90 + i * 11) % 32;
          cell(fx + lroundf(2 * wave(now, 1500, i * 2)), GROUND - 12 - k * 2 / 3, 1, 1, k < 16 ? YELLOW : CLAY_D);
        }
        int hx = cxCell - lroundf(halfWidth(0.42f)) - 4, hy = top + lroundf(bodyH * 0.42f) + 1;
        for (int x = fx + 6; x < hx + 1; x++) cell(x, GROUND - 11 + (hy - GROUND + 11) * (x - fx - 6) / max(1, hx - fx - 6), 1, 1, BROWN);
        cell(fx + 4, GROUND - 13, 4, 4, CREAM); cell(fx + 4, GROUND - 10, 4, 1, YELLOW);
      } else {
        if (p.eyes != Happy) shades();
        int gx = cxCell + lroundf(halfWidth(0.42f)) + 1 - lroundf(sip * halfWidth(0.42f) * 0.55f);
        int gy = top + lroundf(bodyH * 0.42f) - lroundf(p.armR * 4) - 5;
        cell(gx, gy, 6, 7, CREAM); cell(gx + 1, gy + 2, 4, 4, YELLOW);
        cell(gx + 4, gy - 4, 1, 5, PINK); cell(gx + 4, gy - 4, 3, 1, PINK);
        cell(gx - 1, gy, 2, 2, RED);
      }
      break;
    case Mood::Agent: hardHat(); break;
    case Mood::Compact:
      if (workout == 1) {
        int ay = top + lroundf(bodyH * 0.42f) - lroundf(p.armL * 4), w = lroundf(halfWidth(0.42f));
        for (int s : {-1, 1}) {
          int x = cxCell + s * (w + 3);
          cell(x - 6, ay + 1, 12, 2, GREY); cell(x - 7, ay - 2, 3, 8, INK); cell(x + 4, ay - 2, 3, 8, INK);
        }
      } else if (workout == 2) {
        int ay = top + lroundf(bodyH * 0.55f) + 2, w = lroundf(halfWidth(0.42f)) + 4;
        float turn = cosf(now * 6.2832f / 560), reach = turn > 0 ? GROUND - ay : ay - 1;
        for (int i = 0; i <= 60; i++) {
          float a = i * 3.1416f / 60;
          cell(cxCell + lroundf((w + 4 * sinf(a)) * cosf(a)), ay + lroundf(reach * turn * powf(sinf(a), 0.6f)), 1, 1, CREAM);
        }
        cell(cxCell - w - 1, ay - 1, 2, 3, RED); cell(cxCell + w, ay - 1, 2, 3, RED);
      }
      break;
    case Mood::Sleep:
      for (int i = 0; i < 3; i++) {
        int k = (now / 60 + i * 24) % 72, s = 3 + i, x = cxCell + side + 3 + k / 9, y = top + 8 - k / 7;
        if (y < 1) continue;
        cell(x, y, s, 1, zed); cell(x, y + s - 1, s, 1, zed);
        for (int j = 1; j < s - 1; j++) cell(x + s - 1 - j, y + j, 1, 1, zed);
      }
      break;
    case Mood::Think: {
      int bx = 100, by = 12;
      cell(cxCell + side + 3, top - 1, 2, 2, CREAM);
      cell(cxCell + side + 6, top - 5, 3, 3, CREAM);
      g->fillEllipse(ui::P(bx), ui::P(by), ui::P(17), ui::P(10), CREAM);
      spark(bx, by, 6 + lroundf(1.2f * wave(now, 900)), now / 900.0f, CLAY);
      break;
    }
    case Mood::Type: {
      int lx = cxCell - 13, ly = GROUND - 11;
      cell(lx, ly, 26, 10, GREY); cell(lx + 1, ly + 1, 24, 8, GREY_D);
      spark(cxCell, ly + 5, 2, 0, CLAY);
      cell(lx - 2, GROUND - 1, 30, 2, CREAM);
      static const uint8_t cs[4] = {GREEN, BLUE, YELLOW, CREAM};
      for (int i = 0; i < 6; i++) {  // code flying off the keyboard
        int k = (now / 45 + i * 11) % 66, dir = i & 1 ? 1 : -1;
        int x = 60 + dir * (side + 9 + (i * 5) % 12) + (dir < 0 ? -4 : 0), y = GROUND - 6 - k * 2 / 3;
        if (y > 0) { cell(x, y, 3 + i % 3, 1, cs[i & 3]); if (i % 3) cell(x + 1, y + 2, 2, 1, cs[(i + 1) & 3]); }
      }
      break;
    }
    case Mood::Bash: {
      cell(3, 8, 42, 30, GREY_D); cell(4, 11, 40, 26, INK);
      cell(5, 9, 1, 1, RED); cell(7, 9, 1, 1, YELLOW); cell(9, 9, 1, 1, GREEN);
      int n = (now / 260) % 9;
      for (int i = 0; i < min(n, 7); i++) cell(6, 13 + i * 3, 8 + ((i * 13 + (now / 2340) * 7) % 26), 1, i % 3 == 1 ? GREY : GREEN);
      int cy = 13 + min(n, 7) * 3;
      cell(6, cy - 1, 1, 1, CREAM); cell(7, cy, 1, 1, CREAM); cell(6, cy + 1, 1, 1, CREAM);
      if ((now / 250) & 1) cell(9, cy + 1, 3, 1, CREAM);
      break;
    }
    case Mood::Read: {
      int by = GROUND - 12, flip = (now / 110) % 14;
      cell(cxCell - 16, by - 1, 32, 12, BROWN);
      cell(cxCell - 15, by, 14, 10, CREAM); cell(cxCell + 1, by, 14, 10, CREAM);
      for (int i = 0; i < 4; i++) { cell(cxCell - 13, by + 1 + i * 2, 10 - i % 2 * 3, 1, GREY); cell(cxCell + 3, by + 1 + i * 2, 7 + i % 2 * 3, 1, GREY); }
      if (flip < 7) cell(cxCell + 9 - flip * 3, by - 2, 4, 11, GREY);
      break;
    }
    case Mood::Web: {
      int gx = ui::P(101), gy = ui::P(24), r = ui::P(14);
      g->fillCircle(gx, gy, r + 4, INK);
      g->fillCircle(gx, gy, r, BLUE);
      for (int i = 0; i < 3; i++) {  // meridians sweeping round
        float a = fmodf(now / 1400.0f + i * 1.047f, 3.1416f);
        g->drawEllipse(gx, gy, max(1, (int)fabsf(cosf(a) * r)), r, CREAM);
      }
      g->drawFastHLine(gx - r, gy, r * 2, CREAM);
      g->drawFastHLine(gx - r * 0.86f, gy - r / 2, r * 1.72f, CREAM);
      g->drawFastHLine(gx - r * 0.86f, gy + r / 2, r * 1.72f, CREAM);
      break;
    }
    case Mood::Wait: {
      int y = 2 + lroundf(1.5f * wave(now, 450));
      int x = min(W - 9, cxCell + side + 8);
      cell(x - 1, y - 1, 7, 14, INK); cell(x - 1, y + 13, 7, 6, INK);
      cell(x, y, 5, 12, YELLOW); cell(x, y + 14, 5, 4, YELLOW);
      break;
    }
    case Mood::Done:
      if (age < 6000) {
        static const uint8_t cs[5] = {YELLOW, GREEN, BLUE, PINK, CREAM};
        for (int i = 0; i < 26; i++) {
          int y = (int)(age / (30 + i % 5 * 6)) + (i * 17) % 50 - 50 + (int)(age / 40);
          if (y >= 0 && y < GROUND) cell((i * 37 + 5 + (int)(2 * wave(now, 700, i))) % W, y, 1 + (i & 1), 2 - (i & 1), cs[i % 5]);
        }
      }
      break;
    case Mood::Error:
      for (int i = 0; i < 3; i++) {
        float a = now / 350.0f + i * 2.094f;
        spark(cxCell + lroundf(15 * cosf(a)), max(4, top - 4 + (int)lroundf(3 * sinf(a))), 2, a, YELLOW);
      }
      break;
    default: break;
  }

  if (st.mood != Mood::Sleep) {  // subagents, each at a desk of his own
    static const int8_t desk[6] = {2, 109, 15, 96, 28, 83};
    for (int i = 0; i < min<int>(st.agents, 6); i++) worker(desk[i], i);
  }

  if (crumb >= 0) {  // tokens lobbed into his mouth
    for (int i = 0; i < (meal == 5 ? 3 : 4); i++) {
      float k = (crumb - i * 480) / 700.0f;
      if (k < 0 || k > 1) continue;
      int x0 = i & 1 ? 116 : 2;
      int x = lroundf(x0 + (cxCell - x0) * k), y = lroundf(30 + (eyeY + 5 - 30) * k - 22 * 4 * k * (1 - k) * 0.5f);
      snack(x, y);
    }
    if (crumb % 480 > 440) jiggle = max(jiggle, 0.8f);
  }
  if (poked) {
    int k = (now - pokeAt) / 90;
    heart(cxCell - side - 8, max(0, top + 6 - k)); heart(cxCell + side + 4, max(0, top + 2 - k));
  }
}
