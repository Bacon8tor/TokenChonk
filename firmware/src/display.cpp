#include "display.h"
#include <Arduino.h>
#include <Wire.h>

#ifndef CONFIG_IDF_TARGET_ESP32S3

static const int SCLK = 14, MOSI_ = 13, MISO_ = 12, CS = 15, DC = 2;

// Panel settings follow LovyanGFX's own detection (2.8", Guition) and openHASP's board files (2.4", 3.2").
const Board BOARDS[] = {
    {"3248S035", Panel::ST7796, false, 27, Touch::XPT_SHARED, false, 0},
    {"2432S024", Panel::ILI9341, true, 27, Touch::XPT_SHARED, false, 2},
    {"2432S028", Panel::ILI9341, true, 21, Touch::XPT_OWN, false, 2},
    {"2432S028v3", Panel::ST7789, true, 21, Touch::XPT_OWN, false, 0},
    {"JC2432W328", Panel::ILI9341_2, true, 27, Touch::XPT_SHARED, true, 6},
    {"2432S032", Panel::ST7789, true, 27, Touch::XPT_SHARED, true, 0},
#ifdef CLAWD_TEST_TAP
    {"TEST320", Panel::ST7796, true, 27, Touch::XPT_SHARED, false, 0},  // the 320x240 pages on a 3.5" board
#endif
};
const int BOARD_COUNT = sizeof BOARDS / sizeof *BOARDS;

// ---- slow SPI by hand, before the display driver owns the pins ----
static uint32_t shift(int clk, int out, int in, uint32_t v, int bits) {
  uint32_t got = 0;
  for (int i = bits - 1; i >= 0; i--) {
    digitalWrite(out, (v >> i) & 1);
    delayMicroseconds(1);
    digitalWrite(clk, HIGH);
    got = got << 1 | digitalRead(in);
    delayMicroseconds(1);
    digitalWrite(clk, LOW);
  }
  return got;
}

static uint32_t panelRead(uint8_t cmd, int dummy, int bits) {
  digitalWrite(CS, LOW);
  digitalWrite(DC, LOW);
  shift(SCLK, MOSI_, MISO_, cmd, 8);
  digitalWrite(DC, HIGH);
  shift(SCLK, MOSI_, MISO_, 0, dummy);
  uint32_t v = shift(SCLK, MOSI_, MISO_, 0, bits);
  digitalWrite(CS, HIGH);
  return v;
}

// One byte of a longer register, the way the ILI9341 gives its ID away.
static uint8_t panelIndexed(uint8_t cmd, uint8_t index) {
  digitalWrite(CS, LOW);
  digitalWrite(DC, LOW);
  shift(SCLK, MOSI_, MISO_, 0xD9, 8);
  digitalWrite(DC, HIGH);
  shift(SCLK, MOSI_, MISO_, 0x10 | index, 8);
  digitalWrite(CS, HIGH);
  return panelRead(cmd, 0, 8);
}

// The XPT2046 has a thermometer, so it answers without being touched.
static bool xptAnswers(int clk, int out, int in, int cs) {
  pinMode(clk, OUTPUT); digitalWrite(clk, LOW);
  pinMode(out, OUTPUT); pinMode(in, INPUT);
  int low = 4095, high = 0;
  for (int i = 0; i < 4; i++) {
    digitalWrite(cs, LOW);
    shift(clk, out, in, 0x87, 8);  // temperature, reference on
    int v = (shift(clk, out, in, 0, 16) >> 3) & 0xFFF;
    digitalWrite(cs, HIGH);
    delayMicroseconds(200);
    if (i) { low = min(low, v); high = max(high, v); }  // the first one wakes the reference
  }
  digitalWrite(cs, LOW);
  shift(clk, out, in, 0x80, 8);  // reference off, pen detection back on
  shift(clk, out, in, 0, 16);
  digitalWrite(cs, HIGH);
  return low > 300 && high < 2500 && high - low < 80;
}

Found detectBoard() {
  Found f = {&BOARDS[0], Touch::XPT_SHARED, 0xFFFFFF};
  bool gt911 = false, cst = false;
  pinMode(25, OUTPUT);
  digitalWrite(25, LOW); delay(10);
  digitalWrite(25, HIGH); delay(60);
  Wire.begin(33, 32, 400000);
  for (uint8_t a : {0x5D, 0x14, 0x15}) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) (a == 0x15 ? cst : gt911) = true;
  }
  Wire.end();

  bool cap = gt911 || cst;
  if (!cap) { pinMode(33, OUTPUT); digitalWrite(33, HIGH); }  // keep a resistive touch chip off the bus
  pinMode(CS, OUTPUT); digitalWrite(CS, HIGH);
  pinMode(SCLK, OUTPUT); digitalWrite(SCLK, LOW);
  pinMode(MOSI_, OUTPUT); pinMode(DC, OUTPUT);
  pinMode(MISO_, INPUT_PULLUP);  // an unconnected line reads as all ones
  f.panelId = panelRead(0x04, 1, 24);
  bool ili = false, big = f.panelId == 0xFFFFFF;
  if (!f.panelId) {
    big = (panelRead(0xD3, 1, 24) & 0xFFFF) == 0x7796;
    ili = !big && panelIndexed(0xD3, 2) == 0x93 && panelIndexed(0xD3, 3) == 0x41;
  }
  bool shared = !cap && xptAnswers(SCLK, MOSI_, MISO_, 33);
  bool own = !cap && !shared && xptAnswers(25, 32, 39, 33);
  for (int p : {CS, SCLK, MOSI_, MISO_, DC}) pinMode(p, INPUT);

  const char* name = "3248S035";
  if (cst) name = ili ? "2432S024" : "JC2432W328";
  else if (big) name = own ? "2432S028v3" : "3248S035";
  else if (ili) name = shared ? "2432S024" : "2432S028";
  else if (f.panelId >> 8 == 0x8181) name = "JC2432W328";
  else if (f.panelId >> 16 == 0x85) name = gt911 || shared ? "2432S032" : "2432S028v3";
  f.board = findBoard(name);
  f.touch = gt911 ? Touch::GT911 : cst ? Touch::CST816 : f.board->resistive;
  return f;
}

void CydDisplay::setup(const Board& b, Touch touch, uint8_t fixes) {
  {
    auto c = _bus.config();
    c.spi_host = HSPI_HOST;
    c.freq_write = 40000000;
    c.freq_read = 8000000;
    c.pin_sclk = SCLK;
    c.pin_mosi = MOSI_;
    c.pin_miso = MISO_;
    c.pin_dc = DC;
    c.dma_channel = SPI_DMA_CH_AUTO;
    _bus.config(c);
  }
  lgfx::Panel_LCD* p;
  switch (b.panel) {
    case Panel::ILI9341: p = new lgfx::Panel_ILI9341(); break;
    case Panel::ILI9341_2: p = new lgfx::Panel_ILI9341_2(); break;
    case Panel::ST7789: p = new lgfx::Panel_ST7789(); break;
    default: p = new lgfx::Panel_ST7796();
  }
  bool narrow = b.small && b.panel != Panel::ST7796;
  p->setBus(&_bus);
  {
    auto c = p->config();
    c.pin_cs = CS;
    c.pin_rst = -1;
    c.panel_width = narrow ? 240 : 320;
    c.panel_height = narrow ? 320 : 480;
    c.readable = false;  // SDO is not connected on every board
    c.invert = b.invert != !!(fixes & FIX_INVERT);
    c.rgb_order = fixes & FIX_SWAP;
    c.offset_rotation = b.rotate ^ (fixes & FIX_MIRROR);
    c.bus_shared = true;
    p->config(c);
  }
  {
    auto c = _light.config();
    c.pin_bl = b.backlight;
    c.freq = 12000;
    c.pwm_channel = 7;
    _light.config(c);
    p->setLight(&_light);
  }
  if (touch == Touch::GT911 || touch == Touch::CST816) {
    lgfx::ITouch* t;
    if (touch == Touch::GT911) t = new lgfx::Touch_GT911();
    else t = new lgfx::Touch_CST816S();
    auto c = t->config();
    c.i2c_port = 0;
    c.pin_sda = 33;
    c.pin_scl = 32;
    c.pin_rst = 25;
    c.pin_int = -1;
    c.freq = 400000;
    c.x_max = narrow ? 239 : 319;
    c.y_max = narrow ? 319 : 479;
    t->config(c);
    p->setTouch(t);
  } else {
    bool own = touch == Touch::XPT_OWN;
    auto t = new lgfx::Touch_XPT2046();
    auto c = t->config();
    c.spi_host = own ? -1 : HSPI_HOST;  // -1: by software, the panel has the other bus
    c.pin_sclk = own ? 25 : SCLK;
    c.pin_mosi = own ? 32 : MOSI_;
    c.pin_miso = own ? 39 : MISO_;
    c.pin_cs = 33;
    c.pin_int = own ? -1 : 36;
    c.freq = 1000000;
    c.bus_shared = !own;
    c.x_min = 300;
    c.x_max = 3900;
    c.y_min = 300;
    c.y_max = 3900;
    t->config(c);
    p->setTouch(t);
  }
  setPanel(p);
}
#endif

const Board* findBoard(const char* name) {
  for (int i = 0; i < BOARD_COUNT; i++)
    if (!strcmp(BOARDS[i].name, name)) return &BOARDS[i];
  return nullptr;
}

const char* touchName(Touch t) { return t == Touch::GT911 ? "GT911" : t == Touch::CST816 ? "CST816" : t == Touch::NONE ? "none" : "XPT2046"; }
