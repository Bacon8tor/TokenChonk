// Settings last as long as the page.
#pragma once
#include "Arduino.h"
struct Preferences {
  std::map<std::string, std::string> m;
  void begin(const char*, bool) {}
  uint8_t getUChar(const char* k, uint8_t d) { return m.count(k) ? m[k][0] : d; }
  void putUChar(const char* k, uint8_t v) { m[k] = std::string(1, (char)v); }
  String getString(const char* k, const char* d) { return m.count(k) ? String(m[k]) : String(d); }
  void putString(const char* k, const char* v) { m[k] = v; }
  size_t getBytes(const char* k, void* b, size_t n) {
    if (!m.count(k) || m[k].size() != n) return 0;
    memcpy(b, m[k].data(), n);
    return n;
  }
  void putBytes(const char* k, const void* b, size_t n) { m[k] = std::string((const char*)b, n); }
};
