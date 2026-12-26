#include "scenery.h"
#include <math.h>

namespace scenery {
using ui::cell;
using ui::S;
static const int W = Creature::W, GROUND = 51;
static float hour = 12;
enum { CLEAR, CLOUDY, FOG, RAIN, SNOW, THUNDER };
static uint8_t weather = CLEAR, holiday = 0, level = 0;

struct Key { float h; uint32_t top, low, hill, ground, grass; };
static const Key KEYS[] = {
    {0.0f, 0x0A0F2C, 0x25305E, 0x1C2B45, 0x17301F, 0x2A5234},
    {5.0f, 0x0A0F2C, 0x2B3466, 0x1C2B45, 0x17301F, 0x2A5234},
    {6.6f, 0x6A7CC0, 0xFBB48A, 0x6F7C98, 0x47784A, 0x5E9C58},
    {8.5f, 0x58B0EC, 0xCDEEFC, 0x93CF92, 0x5AA452, 0x3C8644},
    {16.5f, 0x58B0EC, 0xCDEEFC, 0x93CF92, 0x5AA452, 0x3C8644},
    {18.6f, 0x4B4C94, 0xFB9A68, 0x74608C, 0x476B42, 0x3B7D45},
    {20.2f, 0x0A0F2C, 0x25305E, 0x1C2B45, 0x17301F, 0x2A5234},
    {24.0f, 0x0A0F2C, 0x25305E, 0x1C2B45, 0x17301F, 0x2A5234}};

static uint32_t mix(uint32_t a, uint32_t b, float k) {
  uint32_t out = 0;
  for (int s = 0; s <= 16; s += 8) {
    int x = (a >> s) & 255, y = (b >> s) & 255;
    out |= (uint32_t)lroundf(x + (y - x) * k) << s;
  }
  return out;
}

static Key now_() {
  int i = 0;
  while (hour >= KEYS[i + 1].h && i < 6) i++;
  const Key &a = KEYS[i], &b = KEYS[i + 1];
  float k = (hour - a.h) / (b.h - a.h);
  Key c = {hour, mix(a.top, b.top, k), mix(a.low, b.low, k), mix(a.hill, b.hill, k), mix(a.ground, b.ground, k), mix(a.grass, b.grass, k)};
  bool dark = hour < 6.0f || hour >= 19.4f;
  if (weather != CLEAR) {
    uint32_t grey = dark ? 0x2A3040 : weather == THUNDER ? 0x5C6675 : 0x9AA7B4;
    c.top = mix(c.top, grey, 0.7f); c.low = mix(c.low, grey, 0.55f); c.hill = mix(c.hill, grey, 0.35f);
  }
  if (weather == SNOW) {
    c.hill = dark ? 0x4A5878 : 0xC2D0DC; c.ground = dark ? 0x7C8CB0 : 0xEAF1F7; c.grass = dark ? 0x5F7098 : 0xB4C6D6;
  }
  return c;
}

static Key cur = KEYS[3];
void setHour(float h) { hour = h < 0 ? 0 : h > 23.99f ? 23.99f : h; cur = now_(); }
void setExtras(uint8_t w, uint8_t h, uint8_t l) { weather = w; holiday = h; level = l; cur = now_(); }
bool night() { return hour < 6.0f || hour >= 19.4f; }

static uint32_t skyAt(int band, int bands) { return mix(cur.top, cur.low, min(1.0f, band / (bands * 0.8f))); }
uint32_t bandKey(int band, int bands) { return skyAt(band, bands) ^ (cur.hill * 31) ^ (cur.ground * 131) ^ (cur.grass * 517); }

static void put(lgfx::LGFX_Sprite& s, int i, uint32_t c) { s.setPaletteColor(i, (c >> 16) & 255, (c >> 8) & 255, c & 255); }
void bandPalette(lgfx::LGFX_Sprite& s, int band, int bands) {
  put(s, BG, skyAt(band, bands));
  put(s, PANEL, cur.hill);
  put(s, FLOOR, cur.ground);
  put(s, GREEN, band * 10 >= ui::P(40) ? cur.grass : 0x7FC46B);  // grass low down, terminal text above
}

// Rewards: mushrooms at level 3, a balloon at 5, a castle at 7, a rainbow at 9.
static void rewards(lgfx::LGFX_Sprite& s, uint32_t t, bool dark, bool clock) {
  if (level >= 9 && !clock && weather == CLEAR) {
    static const uint8_t bow[4] = {RED, YELLOW, GREEN, BLUE};
    for (int x = 0; x < W; x++)
      for (int i = 0; i < 4; i++) {
        float r = 52 - i * 1.5f, dx = x - 60;
        if (fabsf(dx) < r) cell(s, x, 58 - lroundf(sqrtf(r * r - dx * dx)), 1, 1, dark ? (i & 1 ? GREEN : BLUE) : bow[i]);
      }
  }
  if (level >= 7) {
    cell(s, 86, 31, 13, 12, GREY); cell(s, 84, 27, 4, 16, GREY); cell(s, 97, 27, 4, 16, GREY);
    for (int i = 0; i < 4; i++) cell(s, 88 + i * 3, 30, 1, 1, GREY);
    cell(s, 85, 26, 1, 1, GREY); cell(s, 87, 26, 1, 1, GREY); cell(s, 97, 26, 1, 1, GREY); cell(s, 99, 26, 1, 1, GREY);
    cell(s, 91, 37, 3, 6, GREY_D); cell(s, 85, 31, 1, 2, dark ? YELLOW : GREY_D); cell(s, 98, 31, 1, 2, dark ? YELLOW : GREY_D);
    cell(s, 86, 21, 1, 5, GREY_D); cell(s, 87, 21 + ((t / 400) & 1), 3, 2, RED);
  }
  if (level >= 5 && !dark && !clock) {
    int x = (int)(t / 700) % 160 - 20, y = 12 + lroundf(2 * sinf(t / 2300.0f));
    for (int r = 0; r < 9; r++) {
      int w = lroundf(sqrtf(max(0.0f, 25.0f - (r - 4) * (r - 4)))) + (r < 5);
      for (int i = -w; i < w; i++) cell(s, x + i, y + r, 1, 1, ((i + 40) / 3) & 1 ? RED : YELLOW);
    }
    cell(s, x - 2, y + 9, 1, 2, INK); cell(s, x + 1, y + 9, 1, 2, INK); cell(s, x - 2, y + 11, 4, 2, BROWN);
  }
}

static void cloud(lgfx::LGFX_Sprite& s, int x, int y, int k, uint8_t CREAM = Col::CREAM) {
  cell(s, x + 3, y, 6 + k, 1, CREAM);
  cell(s, x + 1, y + 1, 11 + k, 2, CREAM);
  cell(s, x + 7 + k, y - 1, 5, 2, CREAM);
  cell(s, x - 1, y + 3, 16 + k, 1, CREAM);
}

static void tree(lgfx::LGFX_Sprite& s, int x, int h) {
  cell(s, x, GROUND - 4, 2, 5, BROWN);
  for (int r = 0; r < h; r++) {  // stacked tiers of a little pine
    int w = 1 + (r % 4) + r / 4 * 2;
    cell(s, x + 1 - w, GROUND - 4 - h + r, w * 2, 1, FLOOR);
  }
}

static void festive(lgfx::LGFX_Sprite& s, uint32_t t, bool dark) {
  static const uint8_t bulbs[4] = {RED, YELLOW, BLUE, PINK};
  if (holiday == 1) {  // Christmas: lights on the trees, a star and presents
    static const uint8_t at[4][2] = {{7, 14}, {16, 9}, {105, 11}, {114, 16}};
    for (auto& a : at) {
      for (int r = 2; r < a[1]; r += 2) {
        int w = (r % 4) + r / 4 * 2;
        cell(s, a[0] - w + (r * 5) % max(1, w * 2), GROUND - 4 - a[1] + r, 1, 1, bulbs[(r / 2 + t / 600) & 3]);
      }
      cell(s, a[0] - 1, GROUND - 5 - a[1], 3, 1, YELLOW); cell(s, a[0], GROUND - 6 - a[1], 1, 3, YELLOW);
    }
    cell(s, 20, GROUND - 4, 6, 5, RED); cell(s, 22, GROUND - 4, 1, 5, YELLOW); cell(s, 21, GROUND - 5, 3, 1, YELLOW);
    cell(s, 95, GROUND - 5, 6, 6, BLUE); cell(s, 97, GROUND - 5, 2, 6, CREAM); cell(s, 96, GROUND - 6, 4, 1, CREAM);
  } else if (holiday == 2) {  // New Year: fireworks
    for (int i = 0; i < 3; i++) {
      uint32_t k = t + i * 700, n = k / 2100;
      float age = (k % 2100) / 1000.0f;
      int x = S(60 + (n * 97 + i * 151) % 360), y = S(34 + (n * 41 + i * 23) % 50);
      if (age > 1.3f) continue;
      for (int j = 0; j < 14; j++) {
        float a = j * 0.4488f, r = S(42) * (1 - (1 - age / 1.3f) * (1 - age / 1.3f));
        s.fillRect(x + cosf(a) * r, y + sinf(a) * r + age * age * 9, 4, 4, bulbs[(n + i + j % 2) & 3]);
      }
    }
  } else if (holiday == 3) {  // Valentine's: hearts drift up
    for (int i = 0; i < 7; i++) {
      int y = 46 - (int)(t / 160 + i * 9) % 52, x = 6 + i * 17 + lroundf(2 * sinf(t / 800.0f + i));
      cell(s, x, y, 2, 2, i & 1 ? RED : PINK); cell(s, x + 3, y, 2, 2, i & 1 ? RED : PINK);
      cell(s, x, y + 1, 5, 1, i & 1 ? RED : PINK); cell(s, x + 1, y + 2, 3, 1, i & 1 ? RED : PINK); cell(s, x + 2, y + 3, 1, 1, i & 1 ? RED : PINK);
    }
  } else if (holiday == 4) {  // St Patrick's: a pot of gold
    cell(s, 21, GROUND - 5, 10, 6, INK); cell(s, 20, GROUND - 6, 12, 1, INK); cell(s, 22, GROUND - 8, 8, 2, YELLOW); cell(s, 24, GROUND - 9, 4, 1, YELLOW);
  } else if (holiday == 5) {  // Halloween: pumpkins and bats
    for (int x : {20, 92}) {
      cell(s, x, GROUND - 6, 10, 7, CLAY); cell(s, x + 1, GROUND - 7, 8, 1, CLAY); cell(s, x + 4, GROUND - 9, 2, 2, BROWN);
      uint8_t glow = dark ? YELLOW : INK;
      cell(s, x + 2, GROUND - 5, 2, 2, glow); cell(s, x + 6, GROUND - 5, 2, 2, glow); cell(s, x + 2, GROUND - 2, 6, 1, glow);
    }
    for (int i = 0; i < 3; i++) {
      int x = (int)(t / 90 + i * 50) % 140 - 10, y = 10 + i * 6 + lroundf(3 * sinf(t / 500.0f + i)), f = (t / 140 + i) & 1;
      cell(s, x - 1, y, 3, 2, INK); cell(s, x - 4, y - f, 3, 1, INK); cell(s, x + 2, y - f, 3, 1, INK);
    }
  }
}

void draw(lgfx::LGFX_Sprite& s, uint32_t t, bool clock) {
  s.fillScreen(BG);
  bool dark = night();
  if (weather != CLEAR) {
    // Overcast: no sun, moon or stars.
  } else if (dark) {
    for (int i = 0; i < 34; i++) {
      int x = S((i * 53 + 17) % 480), y = S((i * 37 + 11) % 135);
      int tw = (t / 350 + i * 7) % 23;  // now and then one twinkles
      s.fillRect(x, y, i % 5 ? 2 : 4, i % 5 ? 2 : 4, tw == 0 ? BG : i % 3 ? GREY : CREAM);
    }
    int mx = S(clock ? (ui::round ? 424 : 440) : 404);
    s.fillCircle(mx, S(36), S(18), CREAM);
    s.fillCircle(mx + S(8), S(30), S(16), BG);  // crescent
  } else {
    float k = (hour - 6) / 13.4f;  // sun crosses the sky over the day
    int x = S(40 + 400 * k), y = S(92 - 66 * sinf(k * 3.1416f));
    if (clock) x = S(ui::round ? 62 : 42), y = S(40);
    s.fillCircle(x, y, S(16), YELLOW);
    for (int i = 0; i < 8; i++) {
      float a = i * 0.7854f + t / 9000.0f;
      s.fillRect(x + cosf(a) * S(24) - 2, y + sinf(a) * S(24) - 2, 4, 4, YELLOW);
    }
  }
  if (weather == THUNDER && t % 5200 < 160) {
    static const int8_t bolt[7] = {0, -2, -4, -1, -3, -5, -6};
    int x = 25 + (t / 5200 * 37) % 70;
    for (int i = 0; i < 7; i++) cell(s, x + bolt[i], i * 5, 3, 5, YELLOW);
  }
  if (weather != CLEAR && !clock)
    for (int i = 0; i < 6; i++) cloud(s, (int)(t / (800 + i * 90) + i * 26) % 150 - 20, 2 + i * 5 % 9, i % 4 * 2, i & 1 ? GREY : GREY_D);
  else if (!dark && !clock) {
    cloud(s, (int)(t / 900) % 150 - 20, 6, 0);
    cloud(s, (int)(t / 1300 + 62) % 150 - 20, 13, 5);
    cloud(s, (int)(t / 1100 + 108) % 150 - 20, 4, 2);
  }
  rewards(s, t, dark, clock);
  for (int x = 0; x < W; x++) {
    int top = 41 + lroundf(3.2f * sinf(x * 0.075f + 0.6f) + 1.6f * sinf(x * 0.17f));
    cell(s, x, top, 1, GROUND + 1 - top, PANEL);
  }
  tree(s, 6, 14); tree(s, 15, 9); tree(s, 104, 11); tree(s, 113, 16);
  s.fillRect(0, ui::P(GROUND + 1), ui::W, ui::STAGE - ui::P(GROUND + 1), FLOOR);
  for (int i = 0; i < 46; i++) {  // tufts leaning in the breeze
    int x = (i * 29 + 3) % W, h = 1 + i % 3;
    cell(s, x, GROUND + 1 - h, 1, h, GREEN);
  }
  if (level >= 3)
    for (int x : {24, 30, 92}) { cell(s, x, GROUND - 1, 2, 3, CREAM); cell(s, x - 1, GROUND - 3, 4, 2, RED); cell(s, x, GROUND - 3, 1, 1, CREAM); }
  festive(s, t, dark);
  static const uint8_t petals[4] = {PINK, YELLOW, CREAM, RED};
  if (weather != SNOW) for (int i = 0; i < 9; i++) {
    int x = (i * 43 + 9) % (W - 4) + 1;
    cell(s, x, GROUND, 3, 1, petals[i & 3]); cell(s, x + 1, GROUND - 1, 1, 3, petals[i & 3]);
    cell(s, x + 1, GROUND, 1, 1, i & 3 ? YELLOW : CREAM);
  }
  if (weather == RAIN || weather == THUNDER) {
    for (int i = 0; i < 44; i++) {
      int y = (t / 3 + i * 97) % 230 - 14;
      s.fillRect(S((i * 71 + 480 - y / 5) % 480), S(y), 2, S(12), i % 3 ? BLUE : GREY);
    }
  } else if (weather == SNOW) {
    for (int i = 0; i < 40; i++) {
      int y = (t / (18 + i % 4 * 5) + i * 61) % 224 - 4, d = i % 3 ? 3 : 5;
      s.fillRect(S((i * 83 + (int)(9 * sinf(t / 1100.0f + i)) + 480) % 480), S(y), d, d, CREAM);
    }
  } else if (weather == FOG) {
    for (int i = 0; i < 5; i++)
      for (int k = -1; k < 5; k++) cell(s, k * 34 + (int)(t / (260 + i * 60) + i * 13) % 34, 27 + i * 5, 24 - i * 2, 1, i & 1 ? GREY : CREAM);
  } else if (dark) {
    for (int i = 0; i < 6; i++) {  // fireflies
      if ((t / 300 + i * 5) % 9 < 4) continue;
      s.fillRect(S(240 + 215 * sinf(t / 5200.0f + i * 1.3f)), S(165 + 22 * sinf(t / 1900.0f + i * 2.1f)), 4, 4, YELLOW);
    }
  } else {
    int x = 60 + lroundf(50 * sinf(t / 7000.0f)), y = 38 + lroundf(5 * sinf(t / 900.0f));  // butterfly
    int f = (t / 160) & 1;
    cell(s, x - 2 + f, y - 1, 2 - f, 3, PINK); cell(s, x + 1, y - 1, 2 - f, 3, PINK); cell(s, x, y - 1, 1, 3, INK);
  }
}
}  // namespace scenery
