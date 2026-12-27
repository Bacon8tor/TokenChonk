#include "screens.h"
#include "scenery.h"
#include "secure.h"
#include "sound.h"

namespace screens {
Extras extras;
SessionCard peers[6];
int peerCount = 0;
bool footerDirty = false, hasTouch = true, touchReady = false;

static void (*emit)(const char*) = nullptr;
static void (*flipScreen)() = nullptr;
static Page cur = Page::Pet;
static uint32_t openedAt = 0;
static char current[9] = "";

// ---- permission prompt ----
static const int ROW_H = 17, MAX_ROWS = 700;
static int COLS = 57, ROWS = 11, TEXT_Y = 30, TEXT_X = 10, BAR_X = 472;
static char askId[20] = "", text[2600];
static int got = 0, parts = 0, partNext = 0;
static uint16_t rowAt[MAX_ROWS + 1];
static int rows = 0, scroll = 0, scrollFrom = 0;
static bool cut = false, readAll = false, touchOk = false;
static const char *askTool = "", *askProject = "", *body = "";
static uint32_t askAt = 0, sentAt = 0;
static uint8_t sent = 0, resends = 0;  // sent: 1 allow, 2 deny

Page page() { return cur; }
void begin(void (*e)(const char*), void (*f)()) {
  emit = e;
  flipScreen = f;
  if (ui::small) { COLS = 37; ROWS = 7; TEXT_Y = 28; BAR_X = 312; }
  if (ui::round) { COLS = 50; TEXT_X = 36; BAR_X = 444; }  // the whole text has to be on the glass
}
void setCurrent(const char* id) { strlcpy(current, id, sizeof current); }

static bool over = true;  // the falling tokens game
static void endGame();
static void startGame();

void open(Page p) {
  if (cur == Page::Ask && p != Page::Ask && askId[0]) return;  // a prompt stays until it is settled
  if (cur == Page::Game) endGame();
  if (p == Page::Game) startGame();
  cur = p;
  openedAt = millis();
  footerDirty = true;
}

String fit(lgfx::LGFX_Sprite& g, const String& t, int width) {
  String s = t;
  if (g.textWidth(s) <= width) return s;
  while (s.length() && g.textWidth(s + "..") > width) s.remove(s.length() - 1);
  return s + "..";
}

static void setScroll(int v) {
  int last = max(0, rows - ROWS);
  scroll = constrain(v, 0, last);
  if (scroll == last && !readAll) { readAll = true; footerDirty = true; }
}

static void layout() {
  text[got] = 0;
  char* p = text;
  char* f[3];
  for (auto& s : f) {
    s = p;
    char* nl = strchr(p, '\n');
    if (!nl) { nl = p + strlen(p); p = nl; } else { *nl = 0; p = nl + 1; }
  }
  askTool = f[0]; askProject = f[1]; cut = f[2][0] != '0'; body = p;
  rows = 0;
  const char* s = body;
  while (true) {  // hard wrap: nothing is dropped or reflowed
    if (rows == MAX_ROWS) { cut = true; break; }
    rowAt[rows++] = s - body;
    int n = 0;
    while (s[n] && s[n] != '\n' && n < COLS) n++;
    s += n;
    if (*s == '\n') s++;
    else if (!*s) break;
  }
  rowAt[rows] = strlen(body);
  readAll = false;
  setScroll(0);
}

void askPart(JsonDocument& d) {
  const char* id = d["i"] | "";
  int k = d["k"] | -1, of = d["of"] | 0;
  if (k == 0) { strlcpy(askId, "", 2); got = 0; parts = of; partNext = 0; }
  if (k != partNext || of != parts || strlen(id) > 16) return;
  int n = secure::openPart(id, k, of, d["x"] | "", d["m"] | "", (uint8_t*)text + got, sizeof text - 1 - got);
  if (n < 0) { partNext = -1; return; }
  got += n;
  if (++partNext < parts) return;
  strlcpy(askId, id, sizeof askId);
  layout();
  if (cur == Page::Game) endGame();
  sent = resends = 0;
  touchOk = false;
  askAt = openedAt = millis();
  cur = Page::Ask;
  footerDirty = true;
  sound::play(sound::NeedsYou);
}

void unask() {
  askId[0] = 0;
  memset(text, 0, sizeof text);
  if (cur == Page::Ask) { cur = Page::Pet; footerDirty = true; }
}

void lostHost() { unask(); open(Page::Pet); peerCount = 0; extras.limits = false; footerDirty = true; }

static void answer(uint8_t what) {
  sent = what;
  sentAt = millis();
  emit((String("answer ") + askId + (what == 1 ? " allow" : " deny")).c_str());
  footerDirty = true;
}

void poll(uint32_t now) {
  if (cur == Page::Ask && sent && elapsed(now, sentAt) > 2500) {  // not confirmed: try again, then give the buttons back
    if (++resends < 4) answer(sent);
    else { sent = resends = 0; footerDirty = true; }
  }
  if ((cur == Page::List || cur == Page::Menu || (cur == Page::Game && over)) && elapsed(now, openedAt) > 25000) open(Page::Pet);
}

// ---- falling tokens ----
// Drag him under what falls. It ends after a while, or as soon as Claude needs you.
static const int GAME_SECS = 45, FLOOR_Y = 51;
enum Drop_ : uint8_t { NOTHING, COIN, PIZZA, BUG };
static struct { float x, y, v; uint8_t kind; } drops[8];
static float himX = 60, himTo = 60;
static int score = 0, secsLeft = 0;
static uint32_t gameAt = 0, gameLast = 0, dropAt = 0, oopsAt = 0, yumAt = 0;

static void startGame() {
  for (auto& d : drops) d.kind = NOTHING;
  himX = himTo = 60;
  score = 0;
  secsLeft = GAME_SECS;
  gameAt = gameLast = dropAt = millis();
  oopsAt = yumAt = 0;
  over = false;
}

static void endGame() {
  if (over) return;
  over = true;
  openedAt = millis();
  footerDirty = true;
  if (score) emit((String("score ") + score).c_str());
  if (score > extras.best) extras.best = score;
}

static float himFat() { return min(1.0f, score / 40.0f); }

static void playGame(uint32_t now) {
  float dt = constrain(elapsed(now, gameLast), 0, 100) / 1000.0f, run = elapsed(now, gameAt) / 1000.0f;
  gameLast = now;
  if (over) return;
  int left = GAME_SECS - (int)run;
  if (left != secsLeft) { secsLeft = left; footerDirty = true; }
  if (left <= 0) { sound::play(sound::Done); return endGame(); }
  const int edge = ui::round ? 18 : 8;
  float gap = himTo - himX, reach = 130 * dt;
  himX = constrain(himX + constrain(gap, -reach, reach), (float)edge, (float)Creature::W - edge);
  if (elapsed(now, dropAt) > 850 - 10 * run) {
    dropAt = now;
    for (auto& d : drops)
      if (d.kind == NOTHING) {
        int r = random(100);
        d = {(float)random(edge, Creature::W - edge), -4, 17 + run * 0.5f + random(8), (uint8_t)(r < 22 ? BUG : r < 32 ? PIZZA : COIN)};
        break;
      }
  }
  const float cellPx = ui::W / (float)Creature::W, u = ui::small ? 3 : 5;
  const float wide = (8 + himFat() * 8) * u / cellPx + 1, tall = (11 + himFat() * 6) * u / cellPx;
  for (auto& d : drops) {
    if (d.kind == NOTHING) continue;
    d.y += d.v * dt;
    if (d.y > FLOOR_Y - tall && fabsf(d.x - himX) < wide) {
      bool bad = d.kind == BUG;
      score = max(0, score + (bad ? -3 : d.kind == PIZZA ? 3 : 1));
      (bad ? oopsAt : yumAt) = now;
      sound::play(bad ? sound::Oops : sound::Tap);
      footerDirty = true;
      d.kind = NOTHING;
    } else if (d.y > FLOOR_Y) {
      d.kind = NOTHING;
    }
  }
}

static void drawDrop(lgfx::LGFX_Sprite& g, int x, int y, uint8_t kind, uint32_t now) {
  auto box = [&](int dx, int dy, int w, int h, uint8_t c) { if (y + dy >= 0) ui::cell(g, x + dx, y + dy, w, h, c); };
  if (kind == COIN) {
    box(-1, -2, 3, 5, YELLOW); box(-2, -1, 5, 3, YELLOW); box(0, -1, 1, 3, BROWN);
  } else if (kind == PIZZA) {
    box(-4, -3, 9, 2, BROWN);
    for (int r = 0; r < 6; r++) box(-3 + r / 2, -1 + r, 7 - r / 2 * 2, 1, YELLOW);
    box(-2, 0, 2, 1, RED); box(1, 1, 1, 1, RED);
  } else {
    int leg = (now / 120) & 1;
    box(-3, -2 + leg, 1, 1, INK); box(3, -2 + leg, 1, 1, INK); box(-3, 1 - leg, 1, 1, INK); box(3, 1 - leg, 1, 1, INK);
    box(-2, -2, 5, 4, RED); box(-1, -3, 3, 1, INK); box(0, -2, 1, 4, INK); box(-1, 0, 1, 1, INK); box(1, -1, 1, 1, INK);
  }
}

static void drawGame(lgfx::LGFX_Sprite& g, uint32_t now) {
  playGame(now);
  scenery::draw(g, now, false);
  for (auto& d : drops)
    if (d.kind) drawDrop(g, lroundf(d.x), lroundf(d.y), d.kind, now);
  bool sad = oopsAt && elapsed(now, oopsAt) < 700, yum = yumAt && elapsed(now, yumAt) < 250;
  int x = ui::P(lroundf(himX)) + (sad ? ((now / 50) & 1) * 4 - 2 : 0);
  Creature::mini(g, x, ui::P(FLOOR_Y) - (yum ? 4 : 0), himFat(), over ? Mood::Done : sad ? Mood::Error : Mood::Idle, now, ui::small ? 3 : 5);
  if (!over && elapsed(now, gameAt) > 3000) return;
  g.setTextDatum(lgfx::top_center);
  g.setFont(ui::small ? &fonts::FreeSansBold9pt7b : &fonts::FreeSansBold12pt7b);
  String s = !over ? String("Drag him to the tokens") : score && score >= extras.best ? String("New best!") : String("Time!");
  g.setTextColor(INK); g.drawString(s, ui::W / 2 + 2, ui::S(22));
  g.setTextColor(YELLOW); g.drawString(s, ui::W / 2, ui::S(20));
}

void steer(int x, int y) {
  if (cur == Page::Game && y < ui::FOOT) himTo = x * (float)Creature::W / ui::W;
}

static void button(lgfx::LGFX_Sprite& g, int x, int y, int w, int h, uint8_t bg, uint8_t ink, const String& label) {
  g.fillRoundRect(x, y, w, h, 10, bg);
  g.setTextDatum(lgfx::middle_center);
  g.setTextColor(ink);
  g.drawString(fit(g, label, w - 8), x + w / 2, y + h / 2);
}

static void drawAsk(lgfx::LGFX_Sprite& g) {
  g.fillScreen(INK);
  g.setTextDatum(lgfx::middle_left);
  g.setFont(&fonts::FreeSansBold9pt7b);
  g.setTextColor(YELLOW);
  String q = fit(g, String("Allow ") + askTool + "?", ui::round ? 240 : ui::S(300));
  const int left = ui::round ? 50 : 10;
  g.drawString(q, left, 14);
  int w = g.textWidth(q);
  g.setFont(&fonts::FreeSans9pt7b);
  g.setTextColor(GREY);
  g.drawString(fit(g, askProject, ui::W - 10 - left * 2 - w), left + 14 + w, 14);
  g.setFont(&fonts::AsciiFont8x16);
  g.setTextDatum(lgfx::top_left);
  char line[64];
  for (int r = 0; r < ROWS && scroll + r < rows; r++) {
    const char* s = body + rowAt[scroll + r];
    int n = min(COLS, rowAt[scroll + r + 1] - rowAt[scroll + r]);
    memcpy(line, s, n);
    line[n] = 0;
    if (char* nl = strchr(line, '\n')) *nl = 0;
    g.setTextColor(CREAM);
    g.drawString(line, TEXT_X, TEXT_Y + r * ROW_H);
  }
  if (rows > ROWS) {
    int all = ROWS * ROW_H - 1, h = max(16, all * ROWS / rows), x = BAR_X;
    g.fillRect(x, TEXT_Y, 4, all, GREY_D);
    g.fillRect(x, TEXT_Y + (all - h) * scroll / (rows - ROWS), 4, h, YELLOW);
  }
}

// ---- overview ----
static void drawList(lgfx::LGFX_Sprite& g, uint32_t now) {
  g.fillScreen(INK);
  for (int i = 0; i < peerCount; i++) {
    // Three across, two down.
    const int w = ui::small ? 101 : ui::round ? 128 : 152, h = ui::small ? 71 : 104, foot = ui::small ? 10 : 14;
    int x = (ui::small ? 5 : ui::round ? 44 : 8) + i % 3 * (w + 4), y = (ui::small ? 3 : 4) + i / 3 * (h + 4);
    bool here = !strcmp(peers[i].id, current);
    g.fillRoundRect(x, y, w, h, 8, here ? CLAY : GREY_D);
    g.fillRoundRect(x + 3, y + 3, w - 6, h - 6, 6, INK);
    Creature::mini(g, x + w / 2, y + (ui::small ? 50 : 76), peers[i].fat / 100.0f, peers[i].mood, now + i * 377);
    g.setFont(&fonts::Font2);
    g.setTextColor(CREAM);
    g.setTextDatum(lgfx::middle_left);
    g.drawString(fit(g, peers[i].project, w - 54), x + 8, y + h - foot);
    g.setTextDatum(lgfx::middle_right);
    g.setTextColor(peers[i].fat < 55 ? GREY : peers[i].fat < 80 ? YELLOW : RED);
    g.drawString(String(peers[i].fat) + "%", x + w - 8, y + h - foot);
  }
}

// ---- menu ----
static void drawMenu(lgfx::LGFX_Sprite& g) {
  static const char* hats[] = {"None", "Beanie", "Party hat", "Cowboy", "Wizard", "Crown", "Top hat", "Santa", "Witch", "Lucky hat"};
  g.fillScreen(INK);
  g.setFont(&fonts::FreeSans9pt7b);
  const int step = ui::small ? 78 : ui::round ? 99 : 117, w = step - (ui::small ? 4 : 5), h = ui::small ? 69 : 100, left = ui::small ? 6 : ui::round ? 44 : 8;
  const int top = ui::small ? 4 : 6, second = ui::small ? 77 : 112;
  const char* name[4] = {"Rotate", "Sound", "Hat", ui::small ? "Dim" : "Night dim"};
  const char* val[4] = {"180", extras.mute ? "off" : "on", hats[extras.hat % 10], extras.dim ? "on" : "off"};
  for (int i = 0; i < 4; i++) {
    int x = left + i * step;
    button(g, x, top, w, h, GREY_D, CREAM, "");
    g.drawString(name[i], x + w / 2, ui::small ? 27 : 40);
    g.setTextColor(YELLOW);
    g.drawString(fit(g, val[i], w), x + w / 2, ui::small ? 50 : 70);
  }
  for (int i = 0; i < extras.buttons; i++) button(g, left + i * step, second, w, h, BLUE, CREAM, extras.button[i]);
  if (!extras.buttons) {
    g.setTextDatum(lgfx::middle_center);
    g.setTextColor(GREY);
    g.drawString(ui::small ? "Lights: run  clawd ha setup" : "Lights go here: run  clawd ha setup", ui::W / 2, second + h / 2 - 2);
  }
}

void draw(lgfx::LGFX_Sprite& g, uint32_t now) {
  if (cur == Page::Ask) drawAsk(g);
  else if (cur == Page::List) drawList(g, now);
  else if (cur == Page::Menu) drawMenu(g);
  else if (cur == Page::Game) drawGame(g, now);
}

// Round glass: the buttons sit side by side below the text and the hints under them. tap() uses the same places.
static const int R_BTN_Y = 8, R_BTN_H = 60, R_BTN_W = 160, R_DENY = 70, R_ALLOW = 250, R_ONE = 160, R_ONE_Y = 66;
static const int R_LEFT = 114, R_RIGHT = 246, R_HALF = 120;  // two of them that low down

static void roundFooter(lgfx::LGFX_Sprite& g) {
  const int mid = ui::W / 2;
  auto text = [&](const String& s, int y, uint8_t c) { g.setTextDatum(lgfx::middle_center); g.setTextColor(c); g.drawString(s, mid, y); };
  g.setFont(&fonts::FreeSansBold12pt7b);
  if (cur == Page::Ask) {
    bool ok = !cut && readAll;
    if (!touchReady) {
      text("Answer on the PC", 30, CREAM);
      g.setFont(&fonts::FreeSans9pt7b);
      text(hasTouch ? "Touch is not set up:" : "This screen has no touch", 60, GREY);
      if (hasTouch) text("clawd calibrate", 82, GREY);
      return;
    }
    if (sent) return text(sent == 1 ? "Allowing..." : "Denying...", 38, CREAM);
    button(g, R_DENY, R_BTN_Y, R_BTN_W, R_BTN_H, RED, CREAM, "Deny");
    button(g, R_ALLOW, R_BTN_Y, R_BTN_W, R_BTN_H, ok ? GREEN : GREY_D, ok ? INK : GREY, "Allow");
    g.setFont(&fonts::FreeSans9pt7b);
    text(cut ? "Too long to show" : ok ? "Just this once" : "Scroll to the end", 88, ok ? GREY : YELLOW);
    return text(cut ? "Allow it on the PC" : ok ? "or answer on PC" : "to allow it", 110, ok ? GREY : YELLOW);
  }
  if (cur == Page::Menu || (cur == Page::Game && over)) {
    button(g, R_LEFT, R_ONE_Y, R_HALF, R_BTN_H - 8, BLUE, CREAM, cur == Page::Menu ? "Play" : "Again");
    button(g, R_RIGHT, R_ONE_Y, R_HALF, R_BTN_H - 8, CLAY, CREAM, "Close");
  } else {
    button(g, R_ONE, R_ONE_Y, R_BTN_W, R_BTN_H - 8, CLAY, CREAM, cur == Page::List ? "Auto" : "Close");
  }
  if (cur == Page::Game) {
    text("Score " + String(score), 18, YELLOW);
    g.setFont(&fonts::FreeSans9pt7b);
    return text(over ? "Best " + String(extras.best) : String(secsLeft) + " seconds left", 44, CREAM);
  }
  if (cur == Page::List) {
    g.setFont(&fonts::FreeSans9pt7b);
    text(peerCount ? "Tap a session to watch it" : "No Claude sessions", 20, CREAM);
    return text("Auto picks the busiest for you", 44, GREY);
  }
  text("Level " + String(extras.level) + (extras.badgeMax ? "    " + String(extras.badges) + "/" + String(extras.badgeMax) + " badges" : String("")), 18, CREAM);
  g.fillRoundRect(110, 38, 260, 12, 4, GREY_D);
  if (extras.xp) g.fillRoundRect(110, 38, max(8, extras.xp * 260 / 100), 12, 4, YELLOW);
}

// The button under a tap in the footer: 1 left, 2 right (or the only one), 3 the menu's middle one, 0 none.
static int buttonAt(int x, int y) {
  if (ui::round && (cur == Page::Menu || (cur == Page::Game && over)))
    return y - ui::FOOT < R_ONE_Y - 6 ? 0 : x >= ui::W / 2 ? 2 : cur == Page::Menu ? 3 : 1;
  if (!ui::round && cur == Page::Menu) return x > ui::W * 2 / 3 ? 2 : x > ui::W / 3 ? 3 : 0;
  if (!ui::round) return x < ui::W / 3 ? 1 : x > ui::W * 2 / 3 ? 2 : 0;
  y -= ui::FOOT;
  if (cur != Page::Ask) return y >= R_ONE_Y - 6 && abs(x - ui::W / 2) <= R_BTN_W / 2 + 10 ? 2 : 0;
  if (y > R_BTN_Y + R_BTN_H + 6) return 0;
  return x <= R_DENY + R_BTN_W + 4 ? 1 : x >= R_ALLOW - 4 ? 2 : 0;
}

void footer(lgfx::LGFX_Sprite& g) {
  const int mid = ui::W / 2, bw = ui::small ? 90 : 140, bh = ui::small ? 52 : 58, by = ui::small ? 6 : 7, right = ui::W - 10 - bw;
  const int y1 = ui::small ? 21 : 26, y2 = ui::small ? 42 : 48;
  g.fillScreen(PANEL);
  if (ui::round) return roundFooter(g);
  g.setFont(ui::small ? &fonts::FreeSansBold9pt7b : &fonts::FreeSansBold12pt7b);
  if (cur == Page::Ask) {
    bool ok = !cut && readAll;
    if (!touchReady) {
      g.setTextDatum(lgfx::middle_center);
      g.setTextColor(CREAM);
      g.drawString("Answer on the PC", mid, y1);
      g.setFont(&fonts::FreeSans9pt7b);
      g.setTextColor(GREY);
      g.drawString(hasTouch ? "Touch is not set up: clawd calibrate" : "This screen has no touch", mid, y2);
      return;
    }
    if (sent) {
      g.setTextDatum(lgfx::middle_center);
      g.setTextColor(CREAM);
      g.drawString(sent == 1 ? "Allowing..." : "Denying...", mid, ui::FOOT_H / 2);
      return;
    }
    button(g, 10, by, bw, bh, RED, CREAM, "Deny");
    button(g, right, by, bw, bh, ok ? GREEN : GREY_D, ok ? INK : GREY, "Allow");
    g.setFont(&fonts::FreeSans9pt7b);
    g.setTextColor(ok ? GREY : YELLOW);
    if (ui::small) {
      g.drawString(cut ? "Too long" : ok ? "Just once" : "Read to the", mid, y1);
      g.drawString(cut ? "Allow on PC" : ok ? "or use the PC" : "end to allow", mid, y2);
      return;
    }
    g.drawString(cut ? "Too long to show" : ok ? "Just this once" : "Scroll to the end", mid, y1);
    g.drawString(cut ? "Allow it on the PC" : ok ? "or answer on PC" : "to allow it", mid, y2);
  } else if (cur == Page::List) {
    button(g, right, by, bw, bh, CLAY, CREAM, "Auto");
    g.setFont(&fonts::FreeSans9pt7b);
    g.setTextDatum(lgfx::middle_left);
    g.setTextColor(CREAM);
    g.drawString(peerCount ? "Tap a session to watch it" : "No Claude sessions", 12, y1 - 2);
    g.setTextColor(GREY);
    g.drawString(ui::small ? "Auto picks the busiest" : "Auto picks the busiest for you", 12, y2);
  } else if (cur == Page::Game) {
    button(g, right, by, bw, bh, CLAY, CREAM, "Close");
    if (over) button(g, 10, by, bw, bh, BLUE, CREAM, "Again");
    g.setTextDatum(over ? lgfx::middle_center : lgfx::middle_left);
    g.setTextColor(YELLOW);
    g.drawString("Score " + String(score), over ? mid : 14, y1);
    g.setFont(&fonts::FreeSans9pt7b);
    g.setTextColor(CREAM);
    g.drawString(over ? "Best " + String(extras.best) : String(secsLeft) + " seconds left", over ? mid : 14, y2);
  } else {
    const int len = ui::small ? 98 : 158, y = ui::small ? 25 : 35;
    button(g, right, by, bw, bh, CLAY, CREAM, "Close");
    button(g, right - bw - (ui::small ? 6 : 8), by, bw, bh, BLUE, CREAM, "Play");
    g.setTextDatum(lgfx::middle_left);
    g.setTextColor(CREAM);
    g.drawString("Level " + String(extras.level), 12, ui::small ? 14 : 20);
    g.fillRoundRect(12, y, len, 9, 4, GREY_D);
    if (extras.xp) g.fillRoundRect(12, y, max(8, extras.xp * len / 100), 9, 4, YELLOW);
    if (!extras.badgeMax) return;
    g.setFont(&fonts::FreeSans9pt7b);
    g.setTextColor(GREY);
    g.drawString(String(extras.badges) + (ui::small ? "/" : " of ") + String(extras.badgeMax) + " badges", 12, ui::small ? 47 : 58);
  }
}

void dragStart(uint32_t now) {
  scrollFrom = scroll;
  // A finger already on its way down when the prompt appears must not answer it.
  touchOk = cur == Page::Ask && elapsed(now, askAt) > 900;
  if (cur != Page::Ask) openedAt = now;
}

void drag(int y0, int dy) {
  if (cur == Page::Ask && !sent && y0 < ui::FOOT) setScroll(scrollFrom - dy / ROW_H);
}

void tap(int x, int y) {
  if (cur == Page::Ask) {
    if (!touchReady || !touchOk || sent) return;
    if (y < ui::FOOT) return setScroll(scroll + (y < (ui::HEAD + ui::FOOT) / 2 ? 1 - ROWS : ROWS - 1));
    int b = buttonAt(x, y);
    if (b == 1) answer(2);
    else if (b == 2 && !cut && readAll) answer(1);
    if (sent) sound::play(sound::Tap);
    return;
  }
  sound::play(sound::Tap);
  if (y >= ui::FOOT) {
    int b = buttonAt(x, y);
    if (cur == Page::Game && !b) return;
    if ((cur == Page::Menu && b == 3) || (cur == Page::Game && over && b == 1)) return open(Page::Game);
    if (cur == Page::Game && b == 1) return;
    if (cur == Page::List && b == 2) emit("view auto");
    return open(Page::Pet);
  }
  if (cur == Page::Game) return;
  y -= ui::HEAD;
  if (cur == Page::List) {
    int i = constrain(ui::round ? (x - 42) / 132 : x * 3 / ui::W, 0, 2) + (y > ui::STAGE / 2 - 2 ? 3 : 0);
    if (i < peerCount) emit((String("view ") + peers[i].id).c_str());
    open(Page::Pet);
  } else if (cur == Page::Menu) {
    int i = constrain(ui::round ? (x - 42) / 99 : x * 4 / ui::W, 0, 3);
    if (y < 0) return;
    if (y < ui::STAGE / 2 - 1) {
      if (i == 0) flipScreen();
      else emit(i == 1 ? "sound" : i == 2 ? "outfit" : "dim");
    } else if (i < extras.buttons) {
      emit((String("ha ") + i).c_str());
    }
  }
}

void cycle(int dir) {
  if (peerCount < 2) return;
  int at = 0;
  for (int i = 0; i < peerCount; i++)
    if (!strcmp(peers[i].id, current)) at = i;
  emit((String("view ") + peers[(at + dir + peerCount) % peerCount].id).c_str());
  sound::play(sound::Tap);
}
}  // namespace screens
