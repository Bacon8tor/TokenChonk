#include "sound.h"

namespace sound {
#ifdef HAS_LED_SOUND_LDR
static const int PIN = 26, CH = 4;  // channel 4 has a timer the LED and backlight do not use
struct Note { uint16_t hz, ms; };
static const Note TUNES[][7] = {
    {{1319, 90}, {0, 50}, {1760, 140}, {0, 0}},
    {{784, 90}, {988, 90}, {1175, 90}, {1568, 220}, {0, 0}},
    {{392, 130}, {294, 220}, {0, 0}},
    {{1047, 90}, {1319, 90}, {1568, 90}, {2093, 120}, {1568, 90}, {2093, 260}, {0, 0}},
    {{1568, 40}, {2093, 60}, {0, 0}},
    {{1200, 18}, {0, 0}}};
static const Note* cur = nullptr;
static uint32_t until = 0;
static bool muted = true;
static uint8_t vol = 2;

static void stop() {
  cur = nullptr;
  ledcWrite(CH, 0);
  ledcDetachPin(PIN);  // a quiet pin keeps the amplifier from hissing
  pinMode(PIN, OUTPUT);
  digitalWrite(PIN, LOW);
}

static void note(uint32_t now) {
  if (!cur->ms) return stop();
  static const uint16_t duty[4] = {0, 20, 90, 512};  // of 1024
  ledcWriteTone(CH, cur->hz ? cur->hz : 1000);
  ledcWrite(CH, cur->hz ? duty[vol] : 0);
  until = now + cur->ms;
}

void set(bool m, uint8_t v) {
  muted = m;
  vol = constrain(v, 1, 3);
  if (muted && cur) stop();
}

void play(Tune t) {
  if (muted) return;
  ledcSetup(CH, 1000, 10);
  ledcAttachPin(PIN, CH);
  cur = TUNES[t];
  note(millis());
}

void poll(uint32_t now) {
  if (cur && (int32_t)(now - until) >= 0) { cur++; note(now); }
}
#else  // no speaker; GPIO 26 is the flash on an ESP32-S3
void set(bool, uint8_t) {}
void play(Tune) {}
void poll(uint32_t) {}
#endif
}  // namespace sound
