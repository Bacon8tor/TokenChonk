// Clawd himself. Everything is drawn in "cells" on a 120x55 cell stage; see layout.h.
#pragma once
#include "layout.h"
#include "state.h"

// Palette indexes shared by every 16-colour sprite.
enum Col : uint8_t { BG, FLOOR, CLAY, CLAY_D, CLAY_L, INK, CREAM, GREY, GREY_D, GREEN, BLUE, RED, YELLOW, PINK, BROWN, PANEL };
void applyPalette(lgfx::LGFX_Sprite& s);

class Creature {
 public:
  static const int W = 120, H = 55;
  void begin(lgfx::LGFX_Sprite* s) { g = s; }
  void setState(const AgentState& st);
  void poke();
  void setClock(const char* hhmm, const char* ampm, const char* date);  // empty = unknown
  void draw(uint32_t now);
  float fatness() const { return fat; }
  void setHat(uint8_t h) { hatKind = h; }
  // A small one for the overview, standing on pixel row y.
  static void mini(lgfx::LGFX_Sprite& g, int x, int y, float fat, Mood mood, uint32_t now, int unit = 0);  // unit: px per cell of his

 private:
  enum Eyes { Normal, Closed, Happy, Dead, Wide };
  struct Pose {
    float cx = 60, lift = 0, squash = 0, armL = 0, armR = 0, legPhase = -1, tremble = 0;
    int lookX = 0, lookY = 0;
    Eyes eyes = Normal;
    bool mouth = false, headband = false, brows = false;
  };
  void cell(int x, int y, int w, int h, uint8_t c);
  void body(const Pose& p);
  void worker(int x, int i);
  void hardHat();
  void hat();
  void snack(int x, int y);
  void coat();
  void flask();
  void rocket();
  void deerstalker();
  void magnifier(float arm);
  void medal();
  void shades();
  void clock();
  void spark(int cx, int cy, int r, float a, uint8_t c);
  void heart(int x, int y);
  void sweat();
  float halfWidth(float t) const;

  lgfx::LGFX_Sprite* g = nullptr;
  AgentState st;
  char hhmm[6] = "", ampm[4] = "", date[32] = "";
  float fat = 0, target = 0;
  float jiggle = 0;
  uint32_t t = 0, last = 0, moodAt = 0, pokeAt = 0, eatAt = 0, actAt = 0;
  uint8_t hatKind = 0, meal = 0;
  bool poked = false, eating = false, first = true;
  int gapEyes = 6;
  int top = 0, eyeY = 0, baseY = 0, bodyH = 0, cxCell = 60;
};
