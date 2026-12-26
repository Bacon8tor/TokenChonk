// Where things go on this screen. The art is drawn on a 120x55 cell stage that fills the width:
// exactly 4 px per cell at 480x320 and on the round 480x480, 8/3 px at 320x240.
#pragma once
#include "display.h"

namespace ui {
extern int W, H, HEAD, STAGE, FOOT, FOOT_H;  // header height, stage height (tens only), footer position and height
extern bool small, round;
extern float K;  // 1 on the 480 px wide screen
void begin(bool small, bool round);
inline uint8_t turn(uint8_t flip) { return round ? flip * 2 : flip ? 3 : 1; }  // the round panel is not on its side
inline int P(int cells) { return (cells * W + 120 * 4096) / 120 - 4096; }  // cells to px, rounded down below 0 too
inline float S(float px) { return px * K; }                               // from px on the 480 px wide screen
inline void cell(lgfx::LGFX_Sprite& s, int x, int y, int w, int h, uint8_t c) {
  s.fillRect(P(x), P(y), P(x + w) - P(x), P(y + h) - P(y), c);
}
}
