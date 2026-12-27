// The "panel" is a picture in memory that the page copies to a canvas. Included by firmware/src/display.h.
#pragma once
extern int fingerX, fingerY;
extern bool fingerDown;
class CydDisplay : public lgfx::LGFX_Sprite {
 public:
  int w = 480, h = 320;
  void setup(const Board& b, Touch, uint8_t) { if (b.small) { w = 320; h = 240; } if (b.round) h = 480; }
  void init() { setColorDepth(16); createSprite(w, h); }
  void setRotation(int) {}
  void setBrightness(int) {}
  bool getTouch(int32_t* x, int32_t* y) { *x = fingerX; *y = fingerY; return fingerDown; }
  int getTouchRaw(lgfx::touch_point_t* p) { p->x = fingerX; p->y = fingerY; return fingerDown; }
};
