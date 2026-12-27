// Just enough Arduino for the firmware to run in a browser. See main.cpp here.
#pragma once
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <algorithm>
#include <map>
#include <string>
using std::max;
using std::min;
#define constrain(a, l, h) ((a) < (l) ? (l) : ((a) > (h) ? (h) : (a)))
#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define INPUT 0
extern uint32_t clockMs;
inline uint32_t millis() { return clockMs; }
inline void delay(uint32_t) {}  // the page decides when the next frame is
inline int64_t esp_timer_get_time() { return clockMs * 1000ll; }
inline long random(long n) { return n > 0 ? rand() % n : 0; }
inline long random(long a, long b) { return a + random(b - a); }

class String {
  std::string s;

 public:
  String(const char* c = "") : s(c ? c : "") {}
  String(const std::string& c) : s(c) {}
  explicit String(char c) : s(1, c) {}
  explicit String(int v) : s(std::to_string(v)) {}
  explicit String(unsigned v) : s(std::to_string(v)) {}
  explicit String(long v) : s(std::to_string(v)) {}
  explicit String(unsigned long v) : s(std::to_string(v)) {}
  explicit String(float v, int d = 2) { char b[40]; snprintf(b, sizeof b, "%.*f", d, v); s = b; }
  const char* c_str() const { return s.c_str(); }
  size_t length() const { return s.size(); }
  size_t write(uint8_t c) { s += (char)c; return 1; }
  size_t write(const uint8_t* b, size_t n) { s.append((const char*)b, n); return n; }
  void remove(size_t i) { s.erase(i); }
  bool concat(const char* c) { s += c; return true; }
  bool concat(char c) { s += c; return true; }
  String& operator+=(const char* c) { s += c; return *this; }
  String& operator+=(const String& c) { s += c.s; return *this; }
  bool operator!=(const char* c) const { return s != c; }
  bool operator==(const char* c) const { return s == c; }
  operator const char*() const { return s.c_str(); }
  char operator[](size_t i) const { return s[i]; }
  friend String operator+(const String& a, const String& b) { return String(a.s + b.s); }
  friend String operator+(const String& a, const char* b) { return String(a.s + b); }
  friend String operator+(const char* a, const String& b) { return String(a + b.s); }
  friend String operator+(const String& a, int b) { return String(a.s + std::to_string(b)); }
};

struct SerialStub {
  void setRxBufferSize(int) {}
  void begin(int) {}
  void flush() {}
  void println(const char*) {}
  template <class... A> void printf(const char*, A...) {}
  void write(const unsigned char*, size_t) {}
  void write(char) {}
};
extern SerialStub Serial;
struct EspStub {
  uint32_t getFreeHeap() { return 0; }
  uint32_t getMinFreeHeap() { return 0; }
  void restart() {}
};
extern EspStub ESP;
