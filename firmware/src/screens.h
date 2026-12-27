// The touch pages that cover Clawd: permission prompt, session overview and menu.
#pragma once
#include <ArduinoJson.h>
#include "creature.h"

namespace screens {
enum class Page : uint8_t { Pet, Ask, List, Menu, Game };
extern Extras extras;
extern SessionCard peers[6];
extern int peerCount;
extern bool footerDirty;
extern bool hasTouch;
extern bool touchReady;  // false: taps cannot be trusted yet, so the prompt offers no buttons

void begin(void (*emit)(const char* body), void (*flip)());
Page page();
void open(Page p);
void setCurrent(const char* sessionId);
void askPart(JsonDocument& d);
void unask();
void lostHost();
void poll(uint32_t now);
void draw(lgfx::LGFX_Sprite& stage, uint32_t now);
void footer(lgfx::LGFX_Sprite& hud);
void drag(int y0, int dy);         // stage or footer pixels, while a finger is down
void dragStart(uint32_t now);
void tap(int x, int y);            // screen pixels
void steer(int x, int y);          // where the finger is, for the game
void cycle(int dir);               // next or previous session
String fit(lgfx::LGFX_Sprite& g, const String& text, int width);
}
