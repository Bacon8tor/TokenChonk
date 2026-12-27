// Every board the firmware knows. display.cpp has the plain ESP32 ones, display_s3.cpp the ESP32-S3 ones: two builds.
// The classic ESP32 "Cheap Yellow Displays". They share the panel's SPI pins (14, 13, 12, CS 15, DC 2), the LED,
// the speaker and the light sensor. The panel chip, touch chip and backlight pin differ, and are found at start.
#pragma once
#define LGFX_USE_V1
#include <LovyanGFX.hpp>

enum class Panel : uint8_t { ST7796, ILI9341, ILI9341_2, ST7789, ST7701_21, ST7701_28 };
enum class Touch : uint8_t { GT911, CST816, XPT_SHARED, XPT_OWN, NONE };  // XPT2046 on the panel's bus, or on pins of its own

struct Board {
  const char* name;
  Panel panel;
  bool small;  // 320x240 instead of 480x320
  uint8_t backlight;
  Touch resistive;  // where the XPT2046 is when there is no capacitive chip, or NONE
  bool invert;
  uint8_t rotate;  // panel mounting: 1..3 quarter turns, +4 mirrored
  bool round;      // 480x480, and the corners are not there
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

// Which of the two firmware builds this is, and pins only the classic boards have.
#if defined CLAWD_WEB
#define CLAWD_CHIP "web"
#elif defined CONFIG_IDF_TARGET_ESP32S3
#define CLAWD_CHIP "esp32s3"
#else
#define CLAWD_CHIP "esp32"
#define HAS_LED_SOUND_LDR 1
#endif

#ifdef CLAWD_WEB
#include "web_display.h"  // web/sim: the same firmware in a browser
#else
class CydDisplay : public lgfx::LGFX_Device {
#ifndef CONFIG_IDF_TARGET_ESP32S3
  lgfx::Bus_SPI _bus;
#endif
  lgfx::Light_PWM _light;

 public:
  void setup(const Board& b, Touch touch, uint8_t fixes);  // call before init()
};
#endif
