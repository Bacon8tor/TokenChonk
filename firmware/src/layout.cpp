#include "layout.h"

namespace ui {
int W = 480, H = 320, HEAD = 28, STAGE = 220, FOOT = 248, FOOT_H = 72;
bool small = false;
float K = 1;
void begin(bool s) {
  small = s;
  if (!s) return;
  W = 320; H = 240; HEAD = 26; STAGE = 150; FOOT = 176; FOOT_H = 64;
  K = W / 480.0f;
}
}
