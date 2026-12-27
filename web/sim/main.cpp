// The firmware as a WebAssembly module, for on-screen Clawd and the demo on the flashing page.
// It draws and reacts exactly like a board, but has no key: it is never sent a permission prompt and cannot answer one.
#include "../../firmware/src/main.cpp"

uint32_t clockMs = 1000;
SerialStub Serial;
EspStub ESP;
int fingerX = 0, fingerY = 0;
bool fingerDown = false;

// What LovyanGFX asks of a platform.
namespace lgfx { inline namespace v1 {
unsigned long millis() { return clockMs; }
unsigned long micros() { return clockMs * 1000ul; }
void delay(unsigned long) {}
void delayMicroseconds(unsigned int) {}
void gpio_hi(uint32_t) {}
void gpio_lo(uint32_t) {}
bool gpio_in(uint32_t) { return false; }
void pinMode(int_fast16_t, pin_mode_t) {}
void lgfxPinMode(int_fast16_t, pin_mode_t) {}
} }

// The name of a board whose touch is known to be right: a mouse needs no crosses.
static const Board WEB[] = {{"3248S035", Panel::ST7796, false, 0, Touch::GT911, false, 0, false},
                            {"3248S035", Panel::ST7796, true, 0, Touch::GT911, false, 0, false},
                            {"3248S035", Panel::ST7701_28, false, 0, Touch::GT911, false, 0, true}};
static int shape = 0;
const Board* findBoard(const char*) { return nullptr; }
Found detectBoard() { return {&WEB[shape], Touch::GT911, 0}; }
const char* touchName(Touch) { return "web"; }

static std::string taps;  // one per line
namespace secure {
int openPart(const char*, int, int, const char*, const char*, uint8_t*, size_t) { return -1; }
void session(const char*) {}
String event(const char* body) { taps += body; taps += '\n'; return ""; }
}
void linksBegin(LineHandler) {}
void linksPoll() {}
void linkSend(Via, int, const String&) {}
String wifiStatus() { return "off"; }
String deviceId() { return "WEB"; }
void setPairKey(const char*) {}
bool hasPairKey() { return true; }
bool isAuthed(Via, int) { return true; }
String nonceFor(Via, int) { return ""; }
bool tryAuth(Via, int, const char*) { return false; }
void wifiConfigure(const char*, const char*) {}

#define API(name) extern "C" __attribute__((export_name(#name)))
static char in[2048];
static uint8_t rgba[480 * 480 * 4];
static std::string out;
API(input) char* input() { return in; }
API(inputSize) int inputSize() { return sizeof in; }
API(start) void start(int s, int seed) {
  shape = s < 0 || s > 2 ? 0 : s;
  srand(seed);
  setup();
}
API(line) void line() { in[sizeof in - 1] = 0; onLine(in, VIA_USB, 0); }
API(finger_) void finger_(int x, int y, int down) { fingerX = x; fingerY = y; fingerDown = down; }
API(width) int width() { return lcd.w; }
API(height) int height() { return lcd.h; }
API(frame) uint8_t* frame(double ms) {
  clockMs = 1000 + (uint32_t)ms;
  loop();
  const uint16_t* p = (const uint16_t*)lcd.getBuffer();
  for (int i = 0; i < lcd.w * lcd.h; i++) {
    uint16_t c = p[i] >> 8 | p[i] << 8;  // the panel wants the high byte first
    uint8_t r = c >> 11, g = c >> 5 & 63, b = c & 31;
    rgba[i * 4] = r << 3 | r >> 2; rgba[i * 4 + 1] = g << 2 | g >> 4; rgba[i * 4 + 2] = b << 3 | b >> 2; rgba[i * 4 + 3] = 255;
  }
  return rgba;
}
API(tapped) const char* tapped() { out.swap(taps); taps.clear(); return out.c_str(); }
