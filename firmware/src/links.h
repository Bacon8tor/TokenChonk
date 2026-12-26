// USB serial, WiFi/TCP and BLE transports. All carry newline-delimited JSON.
#pragma once
#include "state.h"

typedef void (*LineHandler)(const char* line, Via via, int slot);

void linksBegin(LineHandler handler);
void linksPoll();
void linkSend(Via via, int slot, const String& line);

void wifiConfigure(const char* ssid, const char* pass);  // empty ssid = off
String wifiStatus();
String deviceId();

void setPairKey(const char* key);
bool hasPairKey();
const String& pairingKey();
bool isAuthed(Via via, int slot);
String nonceFor(Via via, int slot);
bool tryAuth(Via via, int slot, const char* hex);
