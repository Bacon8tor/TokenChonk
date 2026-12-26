// The world behind Clawd: sky, sun and moon, hills, trees, grass. Follows local time.
#pragma once
#include "creature.h"

namespace scenery {
void setHour(float hour);  // 0..24, local
void setExtras(uint8_t weather, uint8_t holiday, uint8_t level);  // see state.h
bool night();
// The sky gradient comes from recolouring the BG entry for each 10-row band.
void bandPalette(lgfx::LGFX_Sprite& s, int band, int bands);
uint32_t bandKey(int band, int bands);  // changes when that band's colours do
void draw(lgfx::LGFX_Sprite& s, uint32_t now, bool clock);  // clock: keep the middle of the sky clear
}
