#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <Wire.h>
#include <mbedtls/base64.h>
#include "creature.h"
#include "layout.h"
#include "links.h"
#include "scenery.h"
#include "screens.h"
#include "secure.h"
#include "sound.h"
#include "state.h"
#include "touch.h"

#define FW_VERSION "1.5.0"
static const int LED_R = 4, LED_G = 16, LED_B = 17;  // active low
static const uint32_t LINK_TIMEOUT = 15000;

static CydDisplay lcd;
static lgfx::LGFX_Sprite stage(&lcd), hud(&lcd);
static Creature clawd;
static Preferences saved;
static AgentState state;
static Via via = VIA_NONE;
static uint32_t lastState = 0;
static bool hudDirty = true, autoBoard = true;
static Found hw;
static uint8_t fixes = 0;
static uint8_t flip = 0;
static int64_t clockBase = 0;  // local time minus uptime, seconds; 0 = never told
static bool clock24 = false;
static char clockText[12] = "";
static uint32_t frameMs = 0, touches = 0, lastTouch = 0, levelAt = 0, badgeAt = 0, moodSince = 0;
static int touchX = -1, touchY = -1;
static uint8_t baseBright = 200;
static Via evVia = VIA_NONE;  // where taps are reported
static int evSlot = 0;
using screens::extras;
using screens::Page;

static void copy(char* dst, size_t n, const char* src) { strlcpy(dst, src ? src : "", n); }

static void emitTap(const char* body) {
  String s = secure::event(body);
  if (s.length()) linkSend(evVia, evSlot, s);
}

// Bright when it matters, soft at night, almost off once he sleeps in the dark.
static void updateBright(uint32_t now) {
  static float cur = -1;
  static int shown = -1;
  float want = 1;
  bool alert = state.mood == Mood::Wait || screens::page() != Page::Pet || (lastTouch && elapsed(now, lastTouch) < 12000);
  if (extras.dim && clockBase && !alert) {
    bool asleep = state.mood == Mood::Sleep;
    if (scenery::night()) want = asleep ? 0.07f : 0.4f;
    else if (asleep && elapsed(now, moodSince) > 600000) want = 0.45f;
  }
  if (cur < 0) cur = want;
  cur += constrain(want - cur, -0.02f, 0.12f);
  int b = max(3, (int)lroundf(baseBright * cur));
  if (b != shown) lcd.setBrightness(shown = b);
}

static void led(uint8_t r, uint8_t g, uint8_t b) {
#ifdef HAS_LED_SOUND_LDR
  ledcWrite(0, 255 - r); ledcWrite(1, 255 - g); ledcWrite(2, 255 - b);
#endif
}

static void updateLed(uint32_t now) {
  uint8_t pulse = 60 + 55 * sinf(now / 220.0f);
  switch (state.mood) {
    case Mood::Wait: led(pulse, pulse / 3, 0); break;
    case Mood::Error: led(70, 0, 0); break;
    case Mood::Done: led(0, 45, 0); break;
    default: led(0, 0, 0);
  }
}

static const char* physique(float f) {
  if (f < 0.15f) return "skinny";
  if (f < 0.35f) return "fit";
  if (f < 0.55f) return "chubby";
  if (f < 0.75f) return "chonky";
  if (f < 0.90f) return "ABSOLUTE UNIT";
  return "ABOUT TO POP";
}

static String kilo(uint32_t n) {
  if (n >= 1000000) return String(n / 1000000.0f, n % 1000000 ? 1 : 0) + "M";
  return n >= 1000 ? String((n + 500) / 1000) + "k" : String(n);
}

static String fit(const String& text, int width) { return screens::fit(hud, text, width); }

static String span(uint16_t min) {
  if (min >= 2880) return String(min / 1440) + "d";
  return min >= 60 ? String(min / 60) + "h " + String(min % 60) + "m" : String(min) + "m";
}

// How long the task has taken, and once it is over how long ago that was. The host sends when, the board counts.
static char timer[12] = "", since[32] = "";
static uint8_t recapPage = 0;  // asleep: today, the last task, badges

static void updateTimer() {
  static uint32_t last = 0;
  uint32_t t = clockBase ? clockBase + esp_timer_get_time() / 1000000 : 0;
  if (t == last && !hudDirty) return;
  last = t;
  char a[sizeof timer] = "", b[sizeof since] = "";
  bool known = t && state.begun && via != VIA_NONE, done = state.ended;
  if (known && (!done || state.mood == Mood::Done)) {
    uint32_t end = done ? state.ended : t, s = end > state.begun ? end - state.begun : 0;
    if (s < 3600) snprintf(a, sizeof a, "%u:%02u", (unsigned)(s / 60), (unsigned)(s % 60));
    else if (s < 86400) snprintf(a, sizeof a, "%uh %02um", (unsigned)(s / 3600), (unsigned)(s / 60 % 60));
  }
  if (known && done && t >= state.ended + 60) {
    uint32_t m = (t - state.ended) / 60;
    if (m < 60) snprintf(b, sizeof b, "finished %u min ago", (unsigned)m);
    else if (m < 1440) snprintf(b, sizeof b, "finished %uh %um ago", (unsigned)(m / 60), (unsigned)(m % 60));
  }
  uint8_t page = 0;
  if (state.mood == Mood::Sleep) {
    page = t / 6 % 3;
    if ((page == 1 && !b[0]) || (page == 2 && !extras.badges)) page = 0;
  }
  if (strcmp(a, timer) || strcmp(b, since) || page != recapPage) hudDirty = true;
  strcpy(timer, a);
  strcpy(since, b);
  recapPage = page;
}

static String recap() {
  if (recapPage == 1) return (ui::small ? "Task " : "Last task ") + String(since);
  if (recapPage == 2) return String(extras.badges) + " of " + String(extras.badgeMax) + " badges" + (extras.streak > 1 && !ui::small ? ",  " + String(extras.streak) + " days in a row" : String(""));
  return String(extras.tasks) + (extras.tasks == 1 ? " task,  " : " tasks,  ") + span(extras.minutes) + (ui::small ? String("") : " of work,  peak " + String(extras.peak) + "%");
}

static uint8_t heat(int pct) { return pct < 55 ? GREEN : pct < 80 ? YELLOW : RED; }

static void centred(const String& s, int y, uint8_t c) {
  hud.setTextDatum(lgfx::middle_center);
  hud.setTextColor(c);
  hud.drawString(s, ui::W / 2, y);
}

static void meter(int x, int y, int w, int pct) {
  hud.fillRoundRect(x, y - 5, w, 10, 4, GREY_D);
  if (pct) hud.fillRoundRect(x, y - 5, max(8, pct * w / 100), 10, 4, heat(pct));
}

// Round glass: everything is centred, and shorter towards the top and bottom.
static void roundHeader() {
  hud.fillScreen(PANEL);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  String s = clockText;
  if (extras.temp[0]) s = String(extras.temp) + (s.length() ? "    " : "") + s;
  centred(s, 32, GREY);
  if (screens::peerCount > 1) {
    int at = 0;
    for (int i = 0; i < screens::peerCount; i++)
      if (!strcmp(screens::peers[i].id, state.id)) at = i;
    centred("< " + String(at + 1) + " of " + String(screens::peerCount) + " >", 85, GREY);
  }
  hud.setFont(&fonts::FreeSansBold12pt7b);
  s = fit(state.project, 270);
  int w = hud.textWidth(s);
  centred(s, 60, CREAM);
  hud.fillCircle(ui::W / 2 - w / 2 - 14, 60, 4, via == VIA_NONE ? GREY_D : GREEN);
}

static void roundLimits(int y, bool left) {
  hud.setTextDatum(lgfx::middle_left);
  for (int i = 0; i < 2; i++) {
    int pct = i ? extras.used7 : extras.used5;
    if (left) {  // a line each, with the time until it resets
      int at = y + i * 24;
      hud.setTextColor(GREY);
      hud.drawString(i ? "Week" : "5 hours", 104, at);
      meter(172, at, 80, pct);
      hud.setTextColor(CREAM);
      hud.drawString(String(pct) + "%, " + span(i ? extras.left7 : extras.left5) + " left", 262, at);
    } else {
      int x = i ? 248 : 140;
      hud.setTextColor(GREY);
      hud.drawString(i ? "wk" : "5h", x, y);
      meter(x + 28, y, 60, pct);
    }
  }
}

static void roundFooter() {
  float f = state.full ? min(1.0f, (float)state.used / state.full) : 0;
  int pct = lroundf(f * 100);
  hud.fillScreen(PANEL);
  if (state.mood == Mood::Sleep && extras.level && via != VIA_NONE) {  // the recap
    hud.setFont(&fonts::FreeSansBold9pt7b);
    centred("Today    Level " + String(extras.level), 20, YELLOW);
    hud.setFont(&fonts::FreeSans9pt7b);
    centred(recap(), 44, CREAM);
    if (extras.limits) return roundLimits(72, true);
    centred("Context " + String(pct) + "%", 70, GREY);
    return meter(140, 92, 200, pct);
  }
  hud.setFont(&fonts::FreeSansBold12pt7b);
  centred(fit(state.label, 380), 20, state.mood == Mood::Wait ? YELLOW : state.mood == Mood::Error ? RED : CLAY_L);
  hud.setFont(&fonts::FreeSans9pt7b);
  centred(fit(state.mood == Mood::Idle && since[0] ? since : state.detail, 360), 45, GREY);
  hud.fillRoundRect(80, 60, 320, 12, 4, GREY_D);
  if (pct) hud.fillRoundRect(80, 60, max(8, (int)lroundf(320 * f)), 12, 4, heat(pct));
  hud.setFont(&fonts::FreeSansBold9pt7b);
  centred(String(physique(f)) + "   " + String(pct) + "%", 88, heat(pct));
  hud.setFont(&fonts::FreeSans9pt7b);
  centred(kilo(state.used) + " / " + kilo(state.full) + (timer[0] ? "      " + String(timer) : String("")), 109, CREAM);
  if (extras.limits) roundLimits(130, false);
}

// Header and footer share one sprite to save RAM.
static void paintHeader() {
  if (ui::round) return roundHeader();
  hud.setTextDatum(lgfx::middle_left);
  hud.fillScreen(PANEL);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  const int mid = ui::HEAD / 2;
  String right = ui::small ? "" : VIA_NAMES[via];  // the dot has to do on a narrow screen
  if (clockText[0]) right = ui::small ? String(clockText) : String(clockText) + "    " + right;
  if (extras.temp[0] && !(ui::small && screens::peerCount > 1)) right = String(extras.temp) + "    " + right;
  if (screens::peerCount > 1) {
    int at = 0;
    for (int i = 0; i < screens::peerCount; i++)
      if (!strcmp(screens::peers[i].id, state.id)) at = i;
    right = "< " + String(at + 1) + " of " + String(screens::peerCount) + " >    " + right;
  }
  int rw = hud.textWidth(right);
  hud.fillCircle(16, mid, 4, via == VIA_NONE ? GREY_D : GREEN);
  hud.setTextColor(CREAM);
  hud.drawString(fit(state.project, ui::W - rw - (ui::small ? 50 : 60)), 28, mid);
  hud.setTextColor(GREY);
  hud.drawString(right, ui::W - rw - 12, mid);
}

// Asleep: today's recap and how much of the plan is left.
static void paintRecap() {
  const int y0 = ui::small ? 12 : 15, bx = ui::small ? 82 : 84, bw = ui::small ? 80 : 150;
  String lv = "Level " + String(extras.level);
  hud.fillScreen(PANEL);
  hud.setTextDatum(lgfx::middle_left);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  hud.setTextColor(CLAY_L);
  if (!recapPage) hud.drawString("Today", 12, y0);
  hud.setFont(&fonts::FreeSans9pt7b);
  int lw = hud.textWidth(lv);
  hud.setTextColor(YELLOW);
  hud.drawString(lv, ui::W - 12 - lw, y0);
  hud.setTextColor(CREAM);
  const int from = recapPage ? 12 : 72;
  hud.drawString(fit(recap(), ui::W - from - 24 - lw), from, y0);
  for (int i = 0; i < 2; i++) {
    int y = (ui::small ? 33 : 38) + i * (ui::small ? 20 : 21), pct = i ? extras.used7 : extras.used5;
    if (!extras.limits) {  // no plan data: show the context instead
      if (i) break;
      pct = state.full ? min<int>(100, 100ull * state.used / state.full) : 0;
    }
    hud.setTextColor(GREY);
    hud.drawString(!extras.limits ? "Context" : i ? "Week" : "5 hours", 12, y);
    hud.fillRoundRect(bx, y - 5, bw, 10, 4, GREY_D);
    if (pct) hud.fillRoundRect(bx, y - 5, max(8, pct * bw / 100), 10, 4, heat(pct));
    hud.setTextColor(CREAM);
    String s = String(pct) + "%";
    if (extras.limits) s += (ui::small ? ", " : "   resets in ") + span(i ? extras.left7 : extras.left5) + (ui::small ? " left" : "");
    hud.drawString(s, bx + bw + (ui::small ? 8 : 14), y);
  }
}

static void paintFooter() {
  if (screens::page() != Page::Pet) return screens::footer(hud);
  if (ui::round) return roundFooter();
  if (state.mood == Mood::Sleep && extras.level && via != VIA_NONE) return paintRecap();
  hud.setTextDatum(lgfx::middle_left);
  hud.fillScreen(PANEL);
  float f = state.full ? min(1.0f, (float)state.used / state.full) : 0;
  const int y1 = ui::small ? 13 : 18, barY = ui::small ? 25 : 34, barH = ui::small ? 10 : 12, y3 = ui::small ? 50 : 59, bw = ui::W - 24;
  hud.setFont(ui::small ? &fonts::FreeSansBold9pt7b : &fonts::FreeSansBold12pt7b);
  hud.setTextColor(state.mood == Mood::Wait ? YELLOW : state.mood == Mood::Error ? RED : CLAY_L);
  String label = fit(state.label, ui::S(300));
  hud.drawString(label, 12, y1);
  int lw = hud.textWidth(label);
  hud.setFont(&fonts::FreeSans9pt7b);
  int tw = 0;
  if (timer[0]) {
    tw = hud.textWidth(timer) + 12;
    hud.setTextColor(CREAM);
    hud.drawString(timer, ui::W - tw, ui::small ? y1 : 19);
  }
  hud.setTextColor(GREY);
  hud.drawString(fit(state.mood == Mood::Idle && since[0] ? since : state.detail, ui::W - lw - 36 - tw), 24 + lw, ui::small ? y1 : 19);

  uint8_t c = f < 0.55f ? GREEN : f < 0.8f ? YELLOW : RED;
  hud.fillRoundRect(12, barY, bw, barH, 4, GREY_D);
  int w = lroundf(bw * f);
  if (w > 0) hud.fillRoundRect(12, barY, max(w, 8), barH, 4, c);
  hud.setTextColor(CREAM);
  String ctx = (extras.limits || (ui::small && f >= 0.75f) ? "" : "Context ") + kilo(state.used) + " / " + kilo(state.full);
  if (extras.limits && (ui::small || f >= 0.75f)) ctx = kilo(state.used);  // make room for the longer words
  hud.drawString(ctx, 12, y3);
  int cw = hud.textWidth(ctx);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  hud.setTextColor(c);
  String tag = String((int)lroundf(f * 100)) + "%";
  if (!ui::small || !extras.limits) tag = String(physique(f)) + "   " + tag;
  if (!extras.limits) {
    hud.drawString(tag, ui::W - 12 - hud.textWidth(tag), y3);
    return;
  }
  hud.drawString(ui::small ? tag : fit(tag, 268 - cw), 26 + cw, y3);
  hud.setFont(&fonts::FreeSans9pt7b);
  for (int i = 0; i < 2; i++) {
    int x = ui::W - (i ? 88 : 176), pct = i ? extras.used7 : extras.used5;
    hud.setTextColor(GREY);
    hud.drawString(i ? "wk" : "5h", x, y3);
    hud.fillRoundRect(x + 25, y3 - 5, 50, 10, 4, GREY_D);
    if (pct) hud.fillRoundRect(x + 25, y3 - 5, max(8, pct / 2), 10, 4, heat(pct));
  }
}

static void drawHud() {
  hudDirty = false;
  paintHeader();
  lcd.setClipRect(0, 0, ui::W, ui::HEAD);
  hud.pushSprite(0, 0);
  lcd.clearClipRect();
  paintFooter();
  hud.pushSprite(0, ui::FOOT);
}

// Push only the 10-row bands that changed; a full push would halve the frame rate.
static void pushStage(bool force) {
  static uint32_t seen[22];
  const uint32_t* px = (const uint32_t*)stage.getBuffer();
  const int words = ui::W / 2 * 10 / 4, bands = ui::STAGE / 10;
  for (int b = 0; b < bands; b++) {
    uint32_t h = 2166136261u;
    for (int i = 0; i < words; i++) h = (h ^ px[b * words + i]) * 16777619u;
    h ^= scenery::bandKey(b, bands);
    if (!force && h == seen[b]) continue;
    seen[b] = h;
    scenery::bandPalette(stage, b, bands);
    lcd.setClipRect(0, ui::HEAD + b * 10, ui::W, 10);
    stage.pushSprite(0, ui::HEAD);
  }
  lcd.clearClipRect();
}

// Dump the frame buffers as rows of base64(run:u16le, rgb565:u16le). Not every board
// wires up the panel's read line, so this is what was sent, not a readback.
static void sendRows(lgfx::LGFX_Sprite& src, int rows) {
  static lgfx::rgb565_t row[480];
  static uint16_t runs[960];
  static unsigned char b64[2600];
  for (int y = 0; y < rows; y++) {
    if (&src == &stage) scenery::bandPalette(stage, y / 10, ui::STAGE / 10);
    src.readRect(0, y, ui::W, 1, row);
    int n = 0;
    for (int x = 0; x < ui::W;) {
      int s = x;
      while (x < ui::W && row[x].raw == row[s].raw) x++;
      runs[n++] = x - s;
      runs[n++] = row[s].raw;
    }
    size_t out = 0;
    mbedtls_base64_encode(b64, sizeof b64, &out, (const unsigned char*)runs, n * 2);
    Serial.write(b64, out);
    Serial.write('\n');
  }
}

static void sendShot() {
  Serial.printf("#SHOT %d %d\n", ui::W, ui::H);
  paintHeader();
  sendRows(hud, ui::HEAD);
  sendRows(stage, ui::STAGE);
  paintFooter();
  sendRows(hud, ui::FOOT_H);
  Serial.println("#END");
}

static void setFlip(uint8_t f) {
  flip = f & 1;
  saved.putUChar("flip", flip);
  lcd.setRotation(ui::turn(flip));
  hudDirty = true;
  if (!touch::calibrating()) pushStage(true);
}

static void sendHello(Via v, int slot) {
  JsonDocument d;
  d["t"] = "hello";
  d["v"] = 2;
  d["fw"] = FW_VERSION;
  d["id"] = deviceId();
  d["wifi"] = wifiStatus();
  d["paired"] = hasPairKey();
  d["board"] = hw.board->name;
  d["chip"] = CLAWD_CHIP;
  d["bright"] = baseBright;
  if (touch::present()) d["ready"] = touch::trusted();  // false: taps are off until it was calibrated
  else d["touch"] = "none";
  if (touch::calibrating()) d["cal"] = true;
  if (v == VIA_USB) {
    d["auto"] = autoBoard;
    d["fix"] = fixes;
    d["panel"] = hw.panelId;
    d["touch"] = touchName(hw.touch);
    d["touches"] = touches;
    d["at"] = String(touchX) + "," + touchY;
#ifdef HAS_LED_SOUND_LDR
    d["light"] = analogRead(34);
#endif
    d["heap"] = ESP.getFreeHeap();
    d["minheap"] = ESP.getMinFreeHeap();
    d["frame"] = frameMs;
  } else {
    d["n"] = nonceFor(v, slot);
  }
  String s;
  serializeJson(d, s);
  linkSend(v, slot, s);
}


static void updateClock(bool force);
static void touchDown(int x, int y, uint32_t now);
static void touchMove(int x, int y);
static void touchUp();

static void onExtras(JsonDocument& d) {
  Extras e;
  JsonArray u = d["u"], rc = d["rc"], hb = d["hb"];
  e.limits = u.size() == 4;
  e.used5 = min(u[0] | 0, 100); e.left5 = u[1] | 0; e.used7 = min(u[2] | 0, 100); e.left7 = u[3] | 0;
  e.weather = d["wx"] | 0; copy(e.temp, sizeof e.temp, d["tp"] | "");
  e.level = d["lv"] | 0; e.xp = d["xp"] | 0; e.hat = d["of"] | 0; e.holiday = d["hd"] | 0;
  e.tasks = rc[0] | 0; e.minutes = rc[1] | 0; e.peak = rc[2] | 0;
  e.mute = d["mu"] | false; e.volume = d["vo"] | 2; e.dim = d["dm"] | true;
  for (JsonVariant b : hb)
    if (e.buttons < 4) copy(e.button[e.buttons++], sizeof e.button[0], b | "");
  sound::set(e.mute, e.volume);
  e.badges = d["bg"][0] | 0; e.badgeMax = d["bg"][1] | 0; copy(e.badge, sizeof e.badge, d["bn"] | "");
  e.streak = d["ds"] | 0; e.best = d["gs"] | 0;
  bool badge = extras.badgeMax && e.badges > extras.badges, up = extras.level && e.level > extras.level;
  if (badge) badgeAt = millis();
  if (up) levelAt = millis() + (badge ? 6000 : 0);  // one after the other
  if (badge || up) sound::play(sound::LevelUp);
  extras = e;
  clawd.setHat(e.hat);
  scenery::setExtras(e.weather, e.holiday, e.level);
  hudDirty = true;
}

static void onPeers(JsonDocument& d) {
  screens::peerCount = 0;
  for (JsonArray v : d["v"].as<JsonArray>()) {
    if (screens::peerCount == 6) break;
    SessionCard& p = screens::peers[screens::peerCount++];
    copy(p.id, sizeof p.id, v[0] | "");
    copy(p.project, sizeof p.project, v[1] | "");
    p.mood = moodFrom(v[2] | "idle");
    p.fat = v[3] | 0;
  }
  hudDirty = true;
}

static void onLine(const char* line, Via v, int slot) {
  JsonDocument d;
  if (deserializeJson(d, line)) return;
  const char* t = d["t"] | "";
  if (!strcmp(t, "hi")) return sendHello(v, slot);
  if (!strcmp(t, "auth")) {
    linkSend(v, slot, tryAuth(v, slot, d["h"] | "") ? "{\"t\":\"ok\"}" : "{\"t\":\"denied\"}");
    return;
  }
  if (!isAuthed(v, slot)) return;

  if (!strcmp(t, "state")) {
    AgentState s;
    s.mood = moodFrom(d["s"] | "idle");
    copy(s.id, sizeof s.id, d["i"] | "");
    s.food = d["f"] | 0;
    s.act = d["x"] | 0;
    s.vibe = d["v"] | 0;
    s.begun = d["b"] | 0u;
    s.ended = d["z"] | 0u;
    copy(s.label, sizeof s.label, d["l"] | "");
    copy(s.detail, sizeof s.detail, d["d"] | "");
    copy(s.project, sizeof s.project, d["p"] | "Clawd");
    s.used = d["c"] | 0u;
    s.full = d["m"] | 200000u;
    s.sessions = d["n"] | 0;
    s.agents = d["a"] | 0;
    lastState = millis();
    if (d["w"].is<int64_t>()) {
      int64_t base = d["w"].as<int64_t>() - esp_timer_get_time() / 1000000;
      bool h24 = d["h"] | false;
      if (llabs(base - clockBase) > 1 || h24 != clock24) {
        clockBase = base;
        clock24 = h24;
        updateClock(true);
      }
    }
    if (via != v || memcmp(&s, &state, sizeof s)) hudDirty = true;
    if (s.mood == Mood::Wait && (s.mood != state.mood || strcmp(s.id, state.id)) && screens::page() == Page::Game) screens::open(Page::Pet);
    if (s.mood != state.mood) {
      moodSince = millis();
      bool same = !strcmp(s.id, state.id) && via != VIA_NONE;  // not just a switch to another session
      if (s.mood == Mood::Wait) sound::play(sound::NeedsYou);
      else if (same && s.mood == Mood::Done) sound::play(sound::Done);
      else if (same && s.mood == Mood::Error) sound::play(sound::Oops);
    }
    via = v;
    state = s;
    screens::setCurrent(s.id);
    clawd.setState(s);
    linkSend(v, slot, "{\"t\":\"ack\"}");
  } else if (!strcmp(t, "sess")) {
    secure::session(d["n"] | "");
    evVia = v;
    evSlot = slot;
    linkSend(v, slot, "{\"t\":\"ack\"}");
  } else if (!strcmp(t, "info") || !strcmp(t, "list") || !strcmp(t, "ask") || !strcmp(t, "unask")) {
    if (t[0] == 'i') onExtras(d);
    else if (t[0] == 'l') onPeers(d);
    else if (t[0] == 'a') screens::askPart(d);
    else screens::unask();
    linkSend(v, slot, "{\"t\":\"ack\"}");
  } else if (!strcmp(t, "flip")) {
    setFlip(!flip);
  } else if (!strcmp(t, "poke")) {
    clawd.poke();
    sound::play(sound::Poke);
#ifdef CLAWD_TEST_TAP  // fake touches, never in a normal build: they could press Allow
  } else if (!strcmp(t, "tap")) {
    touchDown(d["x"], d["y"], millis());
    touchMove(d["x2"] | d["x"].as<int>(), d["y2"] | d["y"].as<int>());
    if (d["hold"] | false) screens::open(Page::Menu);
    else touchUp();
  } else if (!strcmp(t, "touch")) {
    touch::pretend(d["v"] | false);
#endif
  } else if (!strcmp(t, "cal")) {
    touch::calibrate(millis());
  } else if (!strcmp(t, "bright")) {
    uint8_t b = constrain((int)(d["v"] | 200), 5, 255);
    saved.putUChar("bright", b);
    baseBright = b;
  } else if (v == VIA_USB) {  // provisioning needs the cable
    if (!strcmp(t, "pair")) {
      setPairKey(d["k"] | "");
      linkSend(v, slot, "{\"t\":\"ok\"}");
    } else if (!strcmp(t, "wifi")) {
      wifiConfigure(d["ssid"] | "", d["pass"] | "");
      linkSend(v, slot, "{\"t\":\"ok\"}");
    } else if (!strcmp(t, "board")) {  // which board this is, when it was not recognised; "" = work it out
      const char* name = d["v"] | "";
      if (*name && !findBoard(name)) return linkSend(v, slot, "{\"t\":\"denied\"}");
      saved.putString("board", name);
      saved.putUChar("fix", d["c"] | 0);
      linkSend(v, slot, "{\"t\":\"ok\"}");
      Serial.flush();
      ESP.restart();
    } else if (!strcmp(t, "shot")) {
      sendShot();
    }
  }
}

// The host sends local time with each update; the board keeps it going in between.
static void updateClock(bool force) {
  static int64_t shown = -1;
  if (!clockBase) return;
  time_t t = clockBase + esp_timer_get_time() / 1000000;
  if (!force && t / 60 == shown) return;
  shown = t / 60;
  struct tm tm;
  gmtime_r(&t, &tm);
  static const char* days[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
  static const char* months[] = {"January", "February", "March", "April", "May", "June",
                                 "July", "August", "September", "October", "November", "December"};
  char hhmm[6], date[32];
  snprintf(hhmm, sizeof hhmm, clock24 ? "%02u:%02u" : "%u:%02u", (unsigned)(clock24 ? tm.tm_hour : (tm.tm_hour + 11) % 12 + 1) % 100u,
           (unsigned)tm.tm_min % 100u);
  snprintf(date, sizeof date, "%s, %s %d", days[tm.tm_wday], months[tm.tm_mon], tm.tm_mday);
  const char* ap = clock24 ? "" : tm.tm_hour < 12 ? "AM" : "PM";
  clawd.setClock(hhmm, ap, date);
  snprintf(clockText, sizeof clockText, "%s%s%s", hhmm, *ap ? " " : "", ap);
  scenery::setHour(tm.tm_hour + tm.tm_min / 60.0f);
  hudDirty = true;
}

// Tap: poke or press. Swipe sideways: next session. Swipe up or down: overview. Hold: menu.
static struct { bool down, held; int x0, y0; uint32_t at; } finger;

static void touchDown(int x, int y, uint32_t now) {
  finger = {true, false, x, y, now};
  touchX = x; touchY = y;
  touches++;
  screens::dragStart(now);
  screens::steer(x, y);
}

static void touchMove(int x, int y) {
  touchX = x; touchY = y;
  screens::steer(x, y);
  screens::drag(finger.y0, y - finger.y0);
}

static void touchUp() {
  finger.down = false;
  if (finger.held) return;
  int dx = touchX - finger.x0, dy = touchY - finger.y0;
  Page p = screens::page();
  if (max(abs(dx), abs(dy)) < (ui::small ? 24 : 30)) {
    // On a prompt, a press only counts if the finger stayed on the button.
    if (p == Page::Ask && max(abs(dx), abs(dy)) > 16) return;
    if (p != Page::Pet) return screens::tap(finger.x0, finger.y0);
    clawd.poke();
    sound::play(sound::Poke);
  } else if (p == Page::Pet) {
    if (abs(dx) > abs(dy)) screens::cycle(dx < 0 ? 1 : -1);
    else screens::open(Page::List);
  } else if (p != Page::Ask && p != Page::Game) {
    screens::open(Page::Pet);
  }
}

static void pollTouch(uint32_t now) {
  static uint32_t nextPoll = 0;
  static uint8_t misses = 0;
  if ((int32_t)(now - nextPoll) < 0) return;
  nextPoll = now + 30;
  if (!touch::trusted()) return;  // unused until the crosses were tapped
  int32_t x, y;
  if (touch::read(&x, &y, flip)) {
    misses = 0;
    lastTouch = now;
    if (!finger.down) return touchDown(x, y, now);
    touchMove(x, y);
    if (!finger.held && elapsed(now, finger.at) > 900 && abs(x - finger.x0) < 20 && abs(y - finger.y0) < 20 && screens::page() == Page::Pet) {
      finger.held = true;
      screens::open(Page::Menu);
    }
  } else if (finger.down && ++misses >= 2) {  // one missed reading is not a lifted finger
    touchUp();
  }
}

static void drawBanner(uint32_t now) {
  if (badgeAt && elapsed(now, badgeAt) > 6000) badgeAt = 0;
  if (levelAt && elapsed(now, levelAt) > 6000) levelAt = 0;
  if (!badgeAt && (!levelAt || elapsed(now, levelAt) < 0)) return;
  String s = badgeAt ? String(extras.badge) : "LEVEL " + String(extras.level) + "!";
  stage.setTextDatum(lgfx::top_center);
  if (badgeAt) {
    stage.setFont(&fonts::FreeSansBold9pt7b);
    const int y = ui::small ? 34 : 46;
    stage.setTextColor(INK); stage.drawString("New badge", ui::W / 2 + 2, y + 2);
    stage.setTextColor(CREAM); stage.drawString("New badge", ui::W / 2, y);
  }
  stage.setFont(ui::small ? &fonts::FreeSansBold12pt7b : &fonts::FreeSansBold18pt7b);
  if (stage.textWidth(s) > ui::W - (ui::round ? 110 : 20)) stage.setFont(ui::small ? &fonts::FreeSansBold9pt7b : &fonts::FreeSansBold12pt7b);
  stage.setTextColor(INK);
  stage.drawString(s, ui::W / 2 + 3, 13);
  stage.setTextColor((now / 250) & 1 ? YELLOW : CREAM);
  stage.drawString(s, ui::W / 2, 10);
}

void setup() {
  Serial.setRxBufferSize(2048);
  Serial.begin(115200);
#ifdef HAS_LED_SOUND_LDR
  const int pins[3] = {LED_R, LED_G, LED_B};
  for (int i = 0; i < 3; i++) { ledcSetup(i, 5000, 8); ledcAttachPin(pins[i], i); }
#endif
  led(0, 0, 0);

  hw = detectBoard();
  saved.begin("clawd-ui", false);
  fixes = saved.getUChar("fix", 0);
  if (const Board* chosen = findBoard(saved.getString("board", "").c_str())) {
    autoBoard = false;
    hw.board = chosen;
    if (hw.touch != Touch::GT911 && hw.touch != Touch::CST816) hw.touch = chosen->resistive;
  }
  ui::begin(hw.board->small, hw.board->round);
  lcd.setup(*hw.board, hw.touch, fixes);
  lcd.init();
  flip = saved.getUChar("flip", 0);
  lcd.setRotation(ui::turn(flip));
  baseBright = saved.getUChar("bright", ui::round ? 90 : 200);  // the round one is far brighter
  lcd.setBrightness(baseBright);
  screens::begin(emitTap, [] { setFlip(!flip); });

  // Grab the big buffers before the radios fragment the heap.
  stage.setColorDepth(lgfx::palette_4bit);
  hud.setColorDepth(lgfx::palette_4bit);
  if (!stage.createSprite(ui::W, ui::STAGE) || !hud.createSprite(ui::W, ui::FOOT_H)) {
    lcd.fillScreen(TFT_RED);
    lcd.drawString("Out of memory", 10, 10);
    while (true) delay(1000);
  }
  applyPalette(stage);
  applyPalette(hud);
  clawd.begin(&stage);
  // The only one tried on real hardware so far. List others here once Deny and Allow were pressed on them.
  touch::begin(lcd, hw.board->name, hw.touch, !strcmp(hw.board->name, "3248S035") && hw.touch == Touch::GT911 && !fixes);
  screens::hasTouch = touch::present();
  linksBegin(onLine);
  Serial.println("{\"t\":\"boot\"}");
}

void loop() {
  uint32_t now = millis();
  linksPoll();
  if (via != VIA_NONE && millis() - lastState > LINK_TIMEOUT) {
    via = VIA_NONE;
    state.mood = Mood::Sleep;
    state.agents = 0;
    screens::lostHost();
    copy(state.label, sizeof state.label, "Waiting for host");
    copy(state.detail, sizeof state.detail, "");
    clawd.setState(state);
    hudDirty = true;
  }
  static bool was = false;
  if (touch::calibrating()) {  // it has the screen to itself
    was = true;
    finger.down = false;  // whatever was pressed before does not count afterwards
    touch::poll(now, flip);
    updateBright(now);
    updateLed(now);
    return delay(5);
  }
  bool back = was;
  was = false;
  if (back || screens::touchReady != touch::trusted()) { screens::touchReady = touch::trusted(); hudDirty = true; }
  pollTouch(now);
  screens::poll(now);
  sound::poll(now);
  updateBright(now);
  updateClock(false);
  updateTimer();
  updateLed(now);
  if (screens::footerDirty) { hudDirty = true; screens::footerDirty = false; }
  if (hudDirty) drawHud();
  if (screens::page() == Page::Pet) {
    clawd.draw(millis());  // fresh: a poke or new mood may have just been stamped
    if (badgeAt || levelAt) drawBanner(now);
  } else {
    screens::draw(stage, now);
  }
  pushStage(back);
  frameMs = millis() - now;
  if (frameMs < 40) delay(40 - frameMs);  // 25 fps
  else delay(1);
}
