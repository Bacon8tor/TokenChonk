#include "screens.h"
#include "secure.h"
#include "sound.h"

namespace screens {
Extras extras;
SessionCard peers[6];
int peerCount = 0;
bool footerDirty = false, touchReady = false;

static void (*emit)(const char*) = nullptr;
static void (*flipScreen)() = nullptr;
static Page cur = Page::Pet;
static uint32_t openedAt = 0;
static char current[9] = "";

// ---- permission prompt ----
static const int ROW_H = 17, MAX_ROWS = 700;
static int COLS = 57, ROWS = 11, TEXT_Y = 30;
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
  if (ui::small) { COLS = 37; ROWS = 7; TEXT_Y = 28; }
}
void setCurrent(const char* id) { strlcpy(current, id, sizeof current); }

void open(Page p) {
  if (cur == Page::Ask && p != Page::Ask && askId[0]) return;  // a prompt stays until it is settled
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

void lostHost() { unask(); cur = Page::Pet; peerCount = 0; extras.limits = false; footerDirty = true; }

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
  if ((cur == Page::List || cur == Page::Menu) && elapsed(now, openedAt) > 25000) open(Page::Pet);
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
  String q = fit(g, String("Allow ") + askTool + "?", ui::S(300));
  g.drawString(q, 10, 14);
  int w = g.textWidth(q);
  g.setFont(&fonts::FreeSans9pt7b);
  g.setTextColor(GREY);
  g.drawString(fit(g, askProject, ui::W - 30 - w), 24 + w, 14);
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
    g.drawString(line, 10, TEXT_Y + r * ROW_H);
  }
  if (rows > ROWS) {
    int all = ROWS * ROW_H - 1, h = max(16, all * ROWS / rows), x = ui::W - 8;
    g.fillRect(x, TEXT_Y, 4, all, GREY_D);
    g.fillRect(x, TEXT_Y + (all - h) * scroll / (rows - ROWS), 4, h, YELLOW);
  }
}

// ---- overview ----
static void drawList(lgfx::LGFX_Sprite& g, uint32_t now) {
  g.fillScreen(INK);
  for (int i = 0; i < peerCount; i++) {
    // Three across, two down.
    const int w = ui::small ? 101 : 152, h = ui::small ? 71 : 104, foot = ui::small ? 10 : 14;
    int x = (ui::small ? 5 : 8) + i % 3 * (w + 4), y = (ui::small ? 3 : 4) + i / 3 * (h + 4);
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
  const int step = ui::small ? 78 : 117, w = step - (ui::small ? 4 : 5), h = ui::small ? 69 : 100, left = ui::small ? 6 : 8;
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
}

void footer(lgfx::LGFX_Sprite& g) {
  const int mid = ui::W / 2, bw = ui::small ? 90 : 140, bh = ui::small ? 52 : 58, by = ui::small ? 6 : 7, right = ui::W - 10 - bw;
  const int y1 = ui::small ? 21 : 26, y2 = ui::small ? 42 : 48;
  g.fillScreen(PANEL);
  g.setFont(ui::small ? &fonts::FreeSansBold9pt7b : &fonts::FreeSansBold12pt7b);
  if (cur == Page::Ask) {
    bool ok = !cut && readAll;
    if (!touchReady) {
      g.setTextDatum(lgfx::middle_center);
      g.setTextColor(CREAM);
      g.drawString("Answer on the PC", mid, y1);
      g.setFont(&fonts::FreeSans9pt7b);
      g.setTextColor(GREY);
      g.drawString("Touch is not set up: clawd calibrate", mid, y2);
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
  } else {
    button(g, right, by, bw, bh, CLAY, CREAM, "Close");
    g.setTextDatum(lgfx::middle_left);
    g.drawString("Level " + String(extras.level), 12, ui::small ? 19 : 22);
    const int len = ui::small ? 200 : 300, y = ui::small ? 38 : 42;
    g.fillRoundRect(12, y, len, 12, 4, GREY_D);
    if (extras.xp) g.fillRoundRect(12, y, max(8, extras.xp * len / 100), 12, 4, YELLOW);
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
    if (x < ui::W / 3) answer(2);
    else if (x > ui::W * 2 / 3 && !cut && readAll) answer(1);
    if (sent) sound::play(sound::Tap);
    return;
  }
  sound::play(sound::Tap);
  if (y >= ui::FOOT) {
    if (cur == Page::List && x > ui::W * 2 / 3) emit("view auto");
    return open(Page::Pet);
  }
  y -= ui::HEAD;
  if (cur == Page::List) {
    int i = constrain(x * 3 / ui::W, 0, 2) + (y > ui::STAGE / 2 - 2 ? 3 : 0);
    if (i < peerCount) emit((String("view ") + peers[i].id).c_str());
    open(Page::Pet);
  } else if (cur == Page::Menu) {
    int i = constrain(x * 4 / ui::W, 0, 3);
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
