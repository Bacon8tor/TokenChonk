#include "touch.h"
#include <Preferences.h>
#include "layout.h"
#include "state.h"

namespace touch {
struct Saved { char board[12]; uint8_t chip; float a[6]; };
static CydDisplay* lcd;
static Preferences prefs;
static Saved cal = {};
static bool known = false, fitted = false;

static const int POINTS = 5;  // three to work it out, two to check it
static const float AT[POINTS][2] = {{0.1f, 0.15f}, {0.9f, 0.15f}, {0.1f, 0.85f}, {0.9f, 0.85f}, {0.35f, 0.6f}};
// The corners are not there on round glass.
static const float AT_ROUND[POINTS][2] = {{0.25f, 0.2f}, {0.75f, 0.2f}, {0.25f, 0.8f}, {0.75f, 0.8f}, {0.35f, 0.6f}};
static int step = -1;
static float raw[POINTS][2];
static float sumX, sumY;
static int seen, used, misses;
static uint32_t lastAt, nextPoll;
static bool dirty, again;

void begin(CydDisplay& d, const char* board, Touch chip, bool k) {
  lcd = &d;
  known = k;
  prefs.begin("clawd-touch", false);
  Saved s;
  fitted = prefs.getBytes("cal", &s, sizeof s) == sizeof s && !strncmp(s.board, board, sizeof s.board) && s.chip == (uint8_t)chip;
  if (fitted) cal = s;
  strlcpy(cal.board, board, sizeof cal.board);
  cal.chip = (uint8_t)chip;
  if (!trusted() && prefs.getString("asked", "") != board) calibrate(millis());
}

bool present() { return cal.chip != (uint8_t)Touch::NONE; }
bool trusted() { return known || fitted; }
bool calibrating() { return step >= 0; }
#ifdef CLAWD_TEST_TAP
void pretend(bool t) { known = t; fitted = false; }
#endif

static void apply(const float* a, float x, float y, float* sx, float* sy) {
  *sx = a[0] * x + a[1] * y + a[2];
  *sy = a[3] * x + a[4] * y + a[5];
}

bool read(int32_t* x, int32_t* y, bool flipped) {
  if (!fitted) return lcd->getTouch(x, y);
  lgfx::touch_point_t p;
  if (!lcd->getTouchRaw(&p)) return false;
  float sx, sy;
  apply(cal.a, p.x, p.y, &sx, &sy);
  *x = constrain((int)lroundf(sx), 0, ui::W - 1);
  *y = constrain((int)lroundf(sy), 0, ui::H - 1);
  if (flipped) { *x = ui::W - 1 - *x; *y = ui::H - 1 - *y; }
  return true;
}

void calibrate(uint32_t now) {
  if (!present()) return;
  step = 0;
  seen = used = misses = 0;
  lastAt = now;
  dirty = true;
  again = false;
}

// Where a cross is with the screen the normal way up; the fit is kept for that.
static void target(int i, float* x, float* y) {
  const float* p = ui::round ? AT_ROUND[i] : AT[i];
  *x = p[0] * ui::W;
  *y = p[1] * ui::H;
}

static bool solve(float* a) {
  const float *p = raw[0], *q = raw[1], *r = raw[2];
  float det = (q[0] - p[0]) * (r[1] - p[1]) - (r[0] - p[0]) * (q[1] - p[1]);
  if (fabsf(det) < 1000) return false;
  float t[3][2];
  for (int i = 0; i < 3; i++) target(i, &t[i][0], &t[i][1]);
  for (int k = 0; k < 2; k++) {
    float d1 = t[1][k] - t[0][k], d2 = t[2][k] - t[0][k];
    float* o = a + k * 3;
    o[0] = (d1 * (r[1] - p[1]) - d2 * (q[1] - p[1])) / det;
    o[1] = (d2 * (q[0] - p[0]) - d1 * (r[0] - p[0])) / det;
    o[2] = t[0][k] - o[0] * p[0] - o[1] * p[1];
  }
  for (int i = 3; i < POINTS; i++) {
    float x, y, wx, wy;
    apply(a, raw[i][0], raw[i][1], &x, &y);
    target(i, &wx, &wy);
    if (fabsf(x - wx) > ui::W * 0.07f || fabsf(y - wy) > ui::W * 0.07f) return false;
  }
  return true;
}

static void stop() {
  step = -1;
  prefs.putString("asked", cal.board);  // offer it once, not at every start
}

static void show(bool flipped) {
  dirty = false;
  float x, y;
  target(step, &x, &y);
  if (flipped) { x = ui::W - 1 - x; y = ui::H - 1 - y; }
  lcd->fillScreen(TFT_BLACK);
  lcd->fillRect(x - 14, y - 1, 29, 3, TFT_ORANGE);
  lcd->fillRect(x - 1, y - 14, 3, 29, TFT_ORANGE);
  lcd->setTextDatum(lgfx::middle_center);
  lcd->setFont(&fonts::FreeSansBold9pt7b);
  lcd->setTextColor(TFT_WHITE);
  lcd->drawString(again ? "Not quite. Once more:" : "Tap the middle of each cross", ui::W / 2, ui::H * 0.38f);
  lcd->drawString(String(step + 1) + " of " + POINTS, ui::W * 0.65f, ui::H * 0.6f);
}

void poll(uint32_t now, bool flipped) {
  if (step < 0) return;
  if (dirty) show(flipped);
  if ((int32_t)(now - nextPoll) < 0) return;
  nextPoll = now + 20;
  if (elapsed(now, lastAt) > 60000) return stop();
  lgfx::touch_point_t p;
  if (lcd->getTouchRaw(&p)) {
    misses = 0;
    if (++seen > 2 && used < 30) {  // the first readings of a press are the worst
      if (!used) sumX = sumY = 0;
      sumX += p.x; sumY += p.y; used++;
    }
    return;
  }
  if (!seen || ++misses < 4) return;
  if (used >= 3) {
    lastAt = now;
    raw[step][0] = sumX / used; raw[step][1] = sumY / used;
    step++;
    dirty = true;
    if (step == POINTS) {
      float a[6];
      if (solve(a)) {
        memcpy(cal.a, a, sizeof a);
        fitted = true;
        prefs.putBytes("cal", &cal, sizeof cal);
        stop();
      } else {
        step = 0;
        again = true;
      }
    }
  }
  seen = used = misses = 0;
}
}  // namespace touch
