// Board side of host/clawd_cyd/secure.py: opens sealed prompts and signs taps.
#pragma once
#include <Arduino.h>

namespace secure {
// Checks and decrypts one part of a prompt. Returns its length, or -1 if it is not genuine.
int openPart(const char* id, int part, int of, const char* b64, const char* mac, uint8_t* out, size_t cap);
void session(const char* nonce);  // new connection: taps are numbered from 1 again
String event(const char* body);   // signed JSON line, or "" with no session
}
