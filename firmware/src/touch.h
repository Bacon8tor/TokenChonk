// Reads the touch chip, and the one-time "tap the crosses" that proves where a tap lands.
#pragma once
#include "display.h"

namespace touch {
// known: this exact board was tried on real hardware, so it needs no check.
void begin(CydDisplay& lcd, const char* board, Touch chip, bool known);
bool present();  // is there a touch chip at all?
bool trusted();  // taps mean what they seem to; until then none are used, as a mirrored screen would swap Allow and Deny
bool read(int32_t* x, int32_t* y, bool flipped);  // screen px
void calibrate(uint32_t now);
bool calibrating();
void poll(uint32_t now, bool flipped);  // draws and listens while calibrating
#ifdef CLAWD_TEST_TAP
void pretend(bool trusted);
#endif
}
