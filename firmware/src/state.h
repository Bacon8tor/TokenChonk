#pragma once
#include <Arduino.h>

// Time from "then" to "now" that stays right when "then" was read a moment after "now".
inline int32_t elapsed(uint32_t now, uint32_t then) { return (int32_t)(now - then); }

enum class Mood : uint8_t { Sleep, Idle, Think, Type, Bash, Read, Web, Agent, Wait, Done, Error, Compact, Count };
static const char* const MOOD_KEYS[] = {"sleep", "idle", "think", "type", "bash", "read",
                                        "web", "agent", "wait", "done", "error", "compact"};
inline Mood moodFrom(const char* key) {
  for (int i = 0; i < (int)Mood::Count; i++)
    if (!strcmp(key, MOOD_KEYS[i])) return (Mood)i;
  return Mood::Idle;
}

enum Via : uint8_t { VIA_USB, VIA_WIFI, VIA_BLE, VIA_NONE };
static const char* const VIA_NAMES[] = {"USB", "WiFi", "BLE", "--"};

struct AgentState {
  Mood mood = Mood::Sleep;
  char label[28] = "Waiting for host";
  char detail[44] = "";
  char project[32] = "Clawd";
  char id[9] = "";         // session
  uint32_t used = 0;       // tokens in context
  uint32_t full = 200000;  // tokens at which he is 100% fat
  uint8_t sessions = 0;
  uint8_t agents = 0;
  uint8_t food = 0;        // what filled the context last
};

// Slow-changing extras from the host.
struct Extras {
  bool limits = false;
  uint8_t used5 = 0, used7 = 0;     // percent of the plan limits
  uint16_t left5 = 0, left7 = 0;    // minutes until they reset
  uint8_t weather = 0;              // 0 clear, 1 cloudy, 2 fog, 3 rain, 4 snow, 5 thunder
  char temp[8] = "";
  uint8_t level = 0, xp = 0;
  uint8_t hat = 0, holiday = 0;
  uint16_t tasks = 0, minutes = 0;
  uint8_t peak = 0;
  bool mute = false, dim = true;
  uint8_t volume = 2;
  uint8_t buttons = 0;              // Home Assistant
  char button[4][15] = {};
};

struct SessionCard {
  char id[9];
  char project[15];
  Mood mood;
  uint8_t fat;
};
