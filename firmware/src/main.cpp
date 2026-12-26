#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <Wire.h>
#include <mbedtls/base64.h>
#include "creature.h"
#include "display.h"
#include "links.h"
#include "scenery.h"
#include "screens.h"
#include "secure.h"
#include "sound.h"
#include "state.h"

#define FW_VERSION "1.2.0"
static const int HEADER_H = 28, STAGE_Y = 28, STAGE_H = 220, FOOTER_Y = 248, FOOTER_H = 72;
static const int LED_R = 4, LED_G = 16, LED_B = 17;  // active low
static const uint32_t LINK_TIMEOUT = 15000;

static CydDisplay lcd;
static lgfx::LGFX_Sprite stage(&lcd), hud(&lcd);
static Creature clawd;
static Preferences ui;
static AgentState state;
static Via via = VIA_NONE;
static uint32_t lastState = 0;
static bool hudDirty = true, capTouch = false;
static uint8_t flip = 0;
static int64_t clockBase = 0;  // local time minus uptime, seconds; 0 = never told
static bool clock24 = false;
static char clockText[12] = "";
static uint32_t frameMs = 0, touches = 0, lastTouch = 0, bannerAt = 0, moodSince = 0;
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

static bool probeGT911() {
  pinMode(25, OUTPUT);
  digitalWrite(25, LOW); delay(10);
  digitalWrite(25, HIGH); delay(60);
  Wire.begin(33, 32, 400000);
  bool found = false;
  for (uint8_t a : {0x5D, 0x14}) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) found = true;
  }
  Wire.end();
  return found;
}

static void led(uint8_t r, uint8_t g, uint8_t b) {
  ledcWrite(0, 255 - r); ledcWrite(1, 255 - g); ledcWrite(2, 255 - b);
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

static uint8_t heat(int pct) { return pct < 55 ? GREEN : pct < 80 ? YELLOW : RED; }

// Header and footer share one sprite to save RAM.
static void paintHeader() {
  hud.setTextDatum(lgfx::middle_left);
  hud.fillScreen(PANEL);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  String right = VIA_NAMES[via];
  if (clockText[0]) right = String(clockText) + "    " + right;
  if (extras.temp[0]) right = String(extras.temp) + "    " + right;
  if (screens::peerCount > 1) {
    int at = 0;
    for (int i = 0; i < screens::peerCount; i++)
      if (!strcmp(screens::peers[i].id, state.id)) at = i;
    right = "< " + String(at + 1) + " of " + String(screens::peerCount) + " >    " + right;
  }
  int rw = hud.textWidth(right);
  hud.fillCircle(16, HEADER_H / 2, 4, via == VIA_NONE ? GREY_D : GREEN);
  hud.setTextColor(CREAM);
  hud.drawString(fit(state.project, 480 - rw - 60), 28, HEADER_H / 2);
  hud.setTextColor(GREY);
  hud.drawString(right, 480 - rw - 12, HEADER_H / 2);
}

// Asleep: today's recap and how much of the plan is left.
static void paintRecap() {
  hud.fillScreen(PANEL);
  hud.setTextDatum(lgfx::middle_left);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  hud.setTextColor(CLAY_L);
  hud.drawString("Today", 12, 15);
  hud.setFont(&fonts::FreeSans9pt7b);
  hud.setTextColor(CREAM);
  hud.drawString(fit(String(extras.tasks) + (extras.tasks == 1 ? " task,  " : " tasks,  ") + span(extras.minutes) + " of work,  peak " +
                     extras.peak + "%", 300), 72, 15);
  String lv = "Level " + String(extras.level);
  hud.setTextColor(YELLOW);
  hud.drawString(lv, 468 - hud.textWidth(lv), 15);
  for (int i = 0; i < 2; i++) {
    int y = 38 + i * 21, pct = i ? extras.used7 : extras.used5;
    if (!extras.limits) {  // no plan data: show the context instead
      if (i) break;
      pct = state.full ? min<int>(100, 100ull * state.used / state.full) : 0;
    }
    hud.setTextColor(GREY);
    hud.drawString(!extras.limits ? "Context" : i ? "Week" : "5 hours", 12, y);
    hud.fillRoundRect(84, y - 5, 150, 10, 4, GREY_D);
    if (pct) hud.fillRoundRect(84, y - 5, max(8, pct * 3 / 2), 10, 4, heat(pct));
    hud.setTextColor(CREAM);
    String s = String(pct) + "%";
    if (extras.limits) s += "   resets in " + span(i ? extras.left7 : extras.left5);
    hud.drawString(s, 248, y);
  }
}

static void paintFooter() {
  if (screens::page() != Page::Pet) return screens::footer(hud);
  if (state.mood == Mood::Sleep && extras.level && via != VIA_NONE) return paintRecap();
  hud.setTextDatum(lgfx::middle_left);
  hud.fillScreen(PANEL);
  float f = state.full ? min(1.0f, (float)state.used / state.full) : 0;
  hud.setFont(&fonts::FreeSansBold12pt7b);
  hud.setTextColor(state.mood == Mood::Wait ? YELLOW : state.mood == Mood::Error ? RED : CLAY_L);
  String label = fit(state.label, 300);
  hud.drawString(label, 12, 18);
  int lw = hud.textWidth(label);
  hud.setFont(&fonts::FreeSans9pt7b);
  hud.setTextColor(GREY);
  hud.drawString(fit(state.detail, 480 - lw - 36), 24 + lw, 19);

  uint8_t c = f < 0.55f ? GREEN : f < 0.8f ? YELLOW : RED;
  hud.fillRoundRect(12, 34, 456, 12, 4, GREY_D);
  int w = lroundf(456 * f);
  if (w > 0) hud.fillRoundRect(12, 34, max(w, 8), 12, 4, c);
  hud.setTextColor(CREAM);
  String ctx = (extras.limits ? "" : "Context ") + kilo(state.used) + " / " + kilo(state.full);
  if (extras.limits && f >= 0.75f) ctx = kilo(state.used);  // make room for the longer words
  hud.drawString(ctx, 12, 59);
  int cw = hud.textWidth(ctx);
  hud.setFont(&fonts::FreeSansBold9pt7b);
  hud.setTextColor(c);
  String tag = String(physique(f)) + "   " + String((int)lroundf(f * 100)) + "%";
  if (!extras.limits) {
    hud.drawString(tag, 468 - hud.textWidth(tag), 59);
    return;
  }
  hud.drawString(fit(tag, 268 - cw), 26 + cw, 59);
  hud.setFont(&fonts::FreeSans9pt7b);
  for (int i = 0; i < 2; i++) {
    int x = i ? 392 : 304, pct = i ? extras.used7 : extras.used5;
    hud.setTextColor(GREY);
    hud.drawString(i ? "wk" : "5h", x, 59);
    hud.fillRoundRect(x + 25, 54, 50, 10, 4, GREY_D);
    if (pct) hud.fillRoundRect(x + 25, 54, max(8, pct / 2), 10, 4, heat(pct));
  }
}

static void drawHud() {
  hudDirty = false;
  paintHeader();
  lcd.setClipRect(0, 0, 480, HEADER_H);
  hud.pushSprite(0, 0);
  lcd.clearClipRect();
  paintFooter();
  hud.pushSprite(0, FOOTER_Y);
}

// Push only the 10-row bands that changed; a full push would halve the frame rate.
static void pushStage(bool force) {
  static uint32_t seen[STAGE_H / 10];
  const uint32_t* px = (const uint32_t*)stage.getBuffer();
  const int words = 480 / 2 * 10 / 4;
  for (int b = 0; b < STAGE_H / 10; b++) {
    uint32_t h = 2166136261u;
    for (int i = 0; i < words; i++) h = (h ^ px[b * words + i]) * 16777619u;
    h ^= scenery::bandKey(b, STAGE_H / 10);
    if (!force && h == seen[b]) continue;
    seen[b] = h;
    scenery::bandPalette(stage, b, STAGE_H / 10);
    lcd.setClipRect(0, STAGE_Y + b * 10, 480, 10);
    stage.pushSprite(0, STAGE_Y);
  }
  lcd.clearClipRect();
}

// Dump the frame buffers as rows of base64(run:u16le, rgb565:u16le). The 3.5" CYD
// does not wire up the panel's read line, so this is what was sent, not a readback.
static void sendRows(lgfx::LGFX_Sprite& src, int rows) {
  static lgfx::rgb565_t row[480];
  static uint16_t runs[960];
  static unsigned char b64[2600];
  for (int y = 0; y < rows; y++) {
    if (&src == &stage) scenery::bandPalette(stage, y / 10, STAGE_H / 10);
    src.readRect(0, y, 480, 1, row);
    int n = 0;
    for (int x = 0; x < 480;) {
      int s = x;
      while (x < 480 && row[x].raw == row[s].raw) x++;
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
  Serial.println("#SHOT 480 320");
  paintHeader();
  sendRows(hud, HEADER_H);
  sendRows(stage, STAGE_H);
  paintFooter();
  sendRows(hud, FOOTER_H);
  Serial.println("#END");
}

static void setFlip(uint8_t f) {
  flip = f & 1;
  ui.putUChar("flip", flip);
  lcd.setRotation(flip ? 3 : 1);
  hudDirty = true;
  pushStage(true);
}

static void sendHello(Via v, int slot) {
  JsonDocument d;
  d["t"] = "hello";
  d["v"] = 2;
  d["fw"] = FW_VERSION;
  d["id"] = deviceId();
  d["wifi"] = wifiStatus();
  d["paired"] = hasPairKey();
  if (v == VIA_USB) {
    d["touch"] = capTouch ? "GT911" : "XPT2046";
    d["touches"] = touches;
    d["at"] = String(touchX) + "," + touchY;
    d["light"] = analogRead(34);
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
  if (extras.level && e.level > extras.level) { bannerAt = millis(); sound::play(sound::LevelUp); }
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
#endif
  } else if (!strcmp(t, "bright")) {
    uint8_t b = constrain((int)(d["v"] | 200), 5, 255);
    ui.putUChar("bright", b);
    baseBright = b;
  } else if (v == VIA_USB) {  // provisioning needs the cable
    if (!strcmp(t, "pair")) {
      setPairKey(d["k"] | "");
      linkSend(v, slot, "{\"t\":\"ok\"}");
    } else if (!strcmp(t, "wifi")) {
      wifiConfigure(d["ssid"] | "", d["pass"] | "");
      linkSend(v, slot, "{\"t\":\"ok\"}");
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
}

static void touchMove(int x, int y) {
  touchX = x; touchY = y;
  screens::drag(finger.y0, y - finger.y0);
}

static void touchUp() {
  finger.down = false;
  if (finger.held) return;
  int dx = touchX - finger.x0, dy = touchY - finger.y0;
  Page p = screens::page();
  if (max(abs(dx), abs(dy)) < 30) {
    // On a prompt, a press only counts if the finger stayed on the button.
    if (p == Page::Ask && max(abs(dx), abs(dy)) > 16) return;
    if (p != Page::Pet) return screens::tap(finger.x0, finger.y0);
    clawd.poke();
    sound::play(sound::Poke);
  } else if (p == Page::Pet) {
    if (abs(dx) > abs(dy)) screens::cycle(dx < 0 ? 1 : -1);
    else screens::open(Page::List);
  } else if (p != Page::Ask) {
    screens::open(Page::Pet);
  }
}

static void pollTouch(uint32_t now) {
  static uint32_t nextPoll = 0;
  static uint8_t misses = 0;
  if ((int32_t)(now - nextPoll) < 0) return;
  nextPoll = now + 30;
  int32_t x, y;
  if (lcd.getTouch(&x, &y)) {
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
  if (elapsed(now, bannerAt) > 6000) { bannerAt = 0; return; }
  stage.setFont(&fonts::FreeSansBold18pt7b);
  stage.setTextDatum(lgfx::top_center);
  String s = "LEVEL " + String(extras.level) + "!";
  stage.setTextColor(INK);
  stage.drawString(s, 243, 13);
  stage.setTextColor((now / 250) & 1 ? YELLOW : CREAM);
  stage.drawString(s, 240, 10);
}

void setup() {
  Serial.setRxBufferSize(2048);
  Serial.begin(115200);
  const int pins[3] = {LED_R, LED_G, LED_B};
  for (int i = 0; i < 3; i++) { ledcSetup(i, 5000, 8); ledcAttachPin(pins[i], i); }
  led(0, 0, 0);

  capTouch = probeGT911();
  lcd.useTouch(capTouch);
  lcd.init();
  ui.begin("clawd-ui", false);
  flip = ui.getUChar("flip", 0);
  lcd.setRotation(flip ? 3 : 1);
  baseBright = ui.getUChar("bright", 200);
  lcd.setBrightness(baseBright);
  screens::begin(emitTap, [] { setFlip(!flip); });

  // Grab the big buffers before the radios fragment the heap.
  stage.setColorDepth(lgfx::palette_4bit);
  hud.setColorDepth(lgfx::palette_4bit);
  if (!stage.createSprite(480, STAGE_H) || !hud.createSprite(480, FOOTER_H)) {
    lcd.fillScreen(TFT_RED);
    lcd.drawString("Out of memory", 10, 10);
    while (true) delay(1000);
  }
  applyPalette(stage);
  applyPalette(hud);
  clawd.begin(&stage);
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
  pollTouch(now);
  screens::poll(now);
  sound::poll(now);
  updateBright(now);
  updateClock(false);
  updateLed(now);
  if (screens::footerDirty) { hudDirty = true; screens::footerDirty = false; }
  if (hudDirty) drawHud();
  if (screens::page() == Page::Pet) {
    clawd.draw(millis());  // fresh: a poke or new mood may have just been stamped
    if (bannerAt) drawBanner(now);
  } else {
    screens::draw(stage, now);
  }
  pushStage(false);
  frameMs = millis() - now;
  if (frameMs < 40) delay(40 - frameMs);  // 25 fps
  else delay(1);
}
