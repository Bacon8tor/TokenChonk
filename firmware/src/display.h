// The classic ESP32 "Cheap Yellow Displays". They share the panel's SPI pins (14, 13, 12, CS 15, DC 2), the LED,
// the speaker and the light sensor. The panel chip, touch chip and backlight pin differ, and are found at start.
#pragma once
#define LGFX_USE_V1
#include <LovyanGFX.hpp>

enum class Panel : uint8_t { ST7796, ILI9341, ILI9341_2, ST7789 };
enum class Touch : uint8_t { GT911, CST816, XPT_SHARED, XPT_OWN };  // XPT2046 on the panel's bus, or on pins of its own

struct Board {
  const char* name;
  Panel panel;
  bool small;  // 320x240 instead of 480x320
  uint8_t backlight;
  Touch resistive;  // where the XPT2046 is when there is no capacitive chip
  bool invert;
  uint8_t rotate;  // panel mounting: 1..3 quarter turns, +4 mirrored
};
extern const Board BOARDS[];
extern const int BOARD_COUNT;
const Board* findBoard(const char* name);  // nullptr if there is none

// Corrections for a batch whose panel differs from the usual one.
enum Fix : uint8_t { FIX_INVERT = 1, FIX_SWAP = 2, FIX_MIRROR = 4 };

struct Found {
  const Board* board;
  Touch touch;
  uint32_t panelId;  // what the panel said, FFFFFF when it cannot be read
};
Found detectBoard();
const char* touchName(Touch t);

class CydDisplay : public lgfx::LGFX_Device {
  lgfx::Bus_SPI _bus;
  lgfx::Light_PWM _light;

 public:
  void setup(const Board& b, Touch touch, uint8_t fixes);  // call before init()
};
