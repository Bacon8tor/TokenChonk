#include "secure.h"
#include <mbedtls/base64.h>
#include <mbedtls/md.h>
#include "links.h"

namespace secure {
static String nonce;
static uint32_t seq = 0;

static void hmac(const uint8_t* key, size_t kn, const uint8_t* msg, size_t n, uint8_t out[32]) {
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, kn, msg, n, out);
}

static void subkey(const char* use, uint8_t out[32]) {
  String s = String("clawd ") + use;
  hmac((const uint8_t*)pairingKey().c_str(), pairingKey().length(), (const uint8_t*)s.c_str(), s.length(), out);
}

static String hex(const uint8_t* b) {
  char s[65];
  for (int i = 0; i < 32; i++) snprintf(s + i * 2, 3, "%02x", b[i]);
  return s;
}

int openPart(const char* id, int part, int of, const char* b64, const char* mac, uint8_t* out, size_t cap) {
  static uint8_t buf[340];
  uint8_t key[32], md[32];
  int head = snprintf((char*)buf, 60, "%s|%d|%d|", id, part, of);
  size_t n = 0;
  if (!pairingKey().length() || head >= 60 || strlen(mac) != 64) return -1;
  if (mbedtls_base64_decode(buf + head, sizeof buf - head, &n, (const uint8_t*)b64, strlen(b64)) || n > cap) return -1;
  subkey("mac", key);
  hmac(key, 32, buf, head + n, md);
  String want = hex(md);
  uint8_t diff = 0;
  for (int i = 0; i < 64; i++) diff |= want[i] ^ mac[i];
  if (diff) return -1;
  subkey("enc", key);
  for (size_t i = 0; i < n; i++) {
    if (i % 32 == 0) {
      char block[48];
      int bn = snprintf(block, sizeof block, "%s|%d|%d", id, part, (int)(i / 32));
      hmac(key, 32, (const uint8_t*)block, min<int>(bn, sizeof block - 1), md);
    }
    out[i] = buf[head + i] ^ md[i % 32];
  }
  return n;
}

void session(const char* n) { nonce = n; seq = 0; }

String event(const char* body) {
  if (!nonce.length()) return "";
  uint8_t key[32], md[32];
  String s = nonce + "|" + String(++seq) + "|" + body;
  subkey("ev", key);
  hmac(key, 32, (const uint8_t*)s.c_str(), s.length(), md);
  return "{\"t\":\"ev\",\"q\":" + String(seq) + ",\"b\":\"" + body + "\",\"m\":\"" + hex(md) + "\"}";
}
}  // namespace secure
