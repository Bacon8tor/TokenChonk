// Little tunes on the speaker connector (GPIO26, through the board's own amplifier).
#pragma once
#include <Arduino.h>

namespace sound {
enum Tune : uint8_t { NeedsYou, Done, Oops, LevelUp, Poke, Tap };
void set(bool mute, uint8_t volume);  // volume 1..3
void play(Tune t);
void poll(uint32_t now);
}
