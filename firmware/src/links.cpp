#include "links.h"
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <mbedtls/md.h>

static const uint16_t UDP_PORT = 47801, TCP_PORT = 47802;
static const size_t MAX_LINE = 600;
static const char* NUS = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E";
static const char* NUS_RX = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E";
static const char* NUS_TX = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E";

struct LineBuf {
  char b[MAX_LINE];
  size_t n = 0;
  bool overflow = false;
  // Returns true when b holds a complete line; oversized lines are dropped.
  bool feed(char c) {
    if (c == '\n') {
      bool ok = n > 0 && !overflow;
      b[n] = 0;
      n = 0;
      overflow = false;
      return ok;
    }
    if (c == '\r') return false;
    if (n < MAX_LINE - 1) b[n++] = c;
    else overflow = true;
    return false;
  }
  void reset() { n = 0; overflow = false; }
};

struct Peer {
  bool authed = false;
  String nonce;
  void reset() { authed = false; nonce = ""; }
};

static LineHandler onLine;
static Preferences prefs;
static String pairKey;

static LineBuf usbBuf;

static const int SLOTS = 2;
static WiFiServer server(TCP_PORT);
static WiFiUDP udp;
static WiFiClient clients[SLOTS];
static LineBuf tcpBuf[SLOTS];
static Peer tcpPeer[SLOTS];
static uint32_t tcpSince[SLOTS];
static bool wifiWanted = false, wifiUp = false;

static NimBLECharacteristic* tx = nullptr;
static NimBLEServer* bleServer = nullptr;
static LineBuf bleBuf;  // touched only from the NimBLE task
static Peer blePeer;    // touched only from loop()
static volatile uint16_t bleConn = BLE_HS_CONN_HANDLE_NONE;
static QueueHandle_t bleQueue;  // char*; nullptr marks a new connection

String deviceId() {
  char s[5];
  snprintf(s, sizeof s, "%04X", (uint16_t)(ESP.getEfuseMac() >> 32));
  return s;
}

class ServerCb : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer*, NimBLEConnInfo& info) override {
    bleBuf.reset();
    char* mark = nullptr;
    xQueueSend(bleQueue, &mark, 0);
    bleConn = info.getConnHandle();
  }
  void onDisconnect(NimBLEServer*, NimBLEConnInfo&, int) override {
    bleConn = BLE_HS_CONN_HANDLE_NONE;
    char* mark = nullptr;
    xQueueSend(bleQueue, &mark, 0);
  }
} serverCb;

class RxCb : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* ch, NimBLEConnInfo&) override {
    std::string v = ch->getValue();
    for (char c : v) {
      if (!bleBuf.feed(c)) continue;
      char* copy = strdup(bleBuf.b);
      if (copy && xQueueSend(bleQueue, &copy, 0) != pdTRUE) free(copy);
    }
  }
} rxCb;

static void bleBegin() {
  bleQueue = xQueueCreate(8, sizeof(char*));
  std::string name = ("Clawd-" + deviceId()).c_str();
  NimBLEDevice::init(name);
  NimBLEDevice::setMTU(247);
  bleServer = NimBLEDevice::createServer();
  bleServer->setCallbacks(&serverCb, false);
  bleServer->advertiseOnDisconnect(true);
  NimBLEService* svc = bleServer->createService(NUS);
  tx = svc->createCharacteristic(NUS_TX, NIMBLE_PROPERTY::NOTIFY);
  svc->createCharacteristic(NUS_RX, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR)->setCallbacks(&rxCb);
  bleServer->start();
  NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
  adv->enableScanResponse(true);
  adv->addServiceUUID(NUS);
  adv->setName(name);
  adv->start();
}

static void wifiStart() {
  String ssid = prefs.getString("ssid", ""), pass = prefs.getString("pass", "");
  wifiWanted = ssid.length() > 0;
  if (!wifiWanted) {
    WiFi.disconnect(true, false);
    WiFi.mode(WIFI_OFF);
    return;
  }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(true);  // required while BLE shares the radio
  WiFi.setAutoReconnect(true);
  WiFi.setHostname(("clawd-" + deviceId()).c_str());
  WiFi.begin(ssid.c_str(), pass.c_str());
}

void wifiConfigure(const char* ssid, const char* pass) {
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  for (auto& c : clients) c.stop();
  if (wifiUp) { server.end(); udp.stop(); wifiUp = false; }
  WiFi.disconnect(false, false);
  wifiStart();
}

String wifiStatus() {
  if (!wifiWanted) return "off";
  if (WiFi.status() == WL_CONNECTED) return WiFi.localIP().toString();
  return WiFi.status() == WL_NO_SSID_AVAIL ? "not found" : "connecting";
}

void linksBegin(LineHandler handler) {
  onLine = handler;
  prefs.begin("clawd", false);
  pairKey = prefs.getString("key", "");
  bleBegin();
  wifiStart();
}

void setPairKey(const char* key) {
  if (pairKey == key) return;
  pairKey = key;
  prefs.putString("key", key);
  blePeer.reset();
  for (auto& p : tcpPeer) p.reset();
}
bool hasPairKey() { return pairKey.length() > 0; }
const String& pairingKey() { return pairKey; }

static Peer* peer(Via via, int slot) {
  if (via == VIA_BLE) return &blePeer;
  if (via == VIA_WIFI && slot >= 0 && slot < SLOTS) return &tcpPeer[slot];
  return nullptr;
}

// A USB cable is physical access, so it is trusted and is how pairing happens.
bool isAuthed(Via via, int slot) {
  if (via == VIA_USB) return true;
  Peer* p = peer(via, slot);
  return p && p->authed;
}

String nonceFor(Via via, int slot) {
  Peer* p = peer(via, slot);
  if (!p) return "";
  char s[33];
  for (int i = 0; i < 4; i++) snprintf(s + i * 8, 9, "%08x", (unsigned)esp_random());
  p->nonce = s;
  return p->nonce;
}

// Proves the peer knows the pair key without sending it over the air.
bool tryAuth(Via via, int slot, const char* hex) {
  Peer* p = peer(via, slot);
  if (!p || !p->nonce.length() || !hasPairKey()) return false;
  uint8_t mac[32];
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), (const uint8_t*)pairKey.c_str(), pairKey.length(),
                  (const uint8_t*)p->nonce.c_str(), p->nonce.length(), mac);
  p->nonce = "";
  if (strlen(hex) != 64) return false;
  uint8_t diff = 0;
  char two[3];
  for (int i = 0; i < 32; i++) {
    snprintf(two, 3, "%02x", mac[i]);
    diff |= (two[0] ^ hex[i * 2]) | (two[1] ^ hex[i * 2 + 1]);
  }
  p->authed = diff == 0;
  return p->authed;
}

static void pollWifi() {
  if (!wifiWanted) return;
  bool up = WiFi.status() == WL_CONNECTED;
  if (up && !wifiUp) {
    server.begin();
    server.setNoDelay(true);
    udp.begin(UDP_PORT);
  } else if (!up && wifiUp) {
    for (auto& c : clients) c.stop();
    server.end();
    udp.stop();
  }
  wifiUp = up;
  if (!up) return;

  if (udp.parsePacket() > 0) {
    char q[16] = {0};
    udp.read(q, sizeof q - 1);
    udp.flush();
    if (!strcmp(q, "clawd?")) {
      udp.beginPacket(udp.remoteIP(), udp.remotePort());
      udp.printf("{\"t\":\"clawd\",\"id\":\"%s\",\"port\":%u}", deviceId().c_str(), TCP_PORT);
      udp.endPacket();
    }
  }

  WiFiClient fresh = server.available();
  if (fresh) {
    int slot = -1;
    for (int i = 0; i < SLOTS; i++)
      if (!clients[i].connected()) { slot = i; break; }
    if (slot < 0) fresh.stop();
    else {
      clients[slot].stop();
      clients[slot] = fresh;
      tcpBuf[slot].reset();
      tcpPeer[slot].reset();
      tcpSince[slot] = millis();
    }
  }
  for (int i = 0; i < SLOTS; i++) {
    if (!clients[i].connected()) continue;
    for (int budget = 1024; budget > 0 && clients[i].available(); budget--) {
      if (tcpBuf[i].feed(clients[i].read())) {
        tcpSince[i] = millis();
        onLine(tcpBuf[i].b, VIA_WIFI, i);
      }
    }
    // Free the slot when a peer never authenticates or goes silent.
    if (millis() - tcpSince[i] > (tcpPeer[i].authed ? 30000u : 5000u)) clients[i].stop();
  }
}

void linksPoll() {
  for (int budget = 1024; budget > 0 && Serial.available(); budget--)
    if (usbBuf.feed(Serial.read())) onLine(usbBuf.b, VIA_USB, 0);
  char* line;
  while (xQueueReceive(bleQueue, &line, 0) == pdTRUE) {
    if (!line) { blePeer.reset(); continue; }
    onLine(line, VIA_BLE, 0);
    free(line);
  }
  pollWifi();
}

void linkSend(Via via, int slot, const String& line) {
  if (via == VIA_USB) {
    Serial.println(line);
  } else if (via == VIA_WIFI) {
    if (slot >= 0 && slot < SLOTS && clients[slot].connected()) clients[slot].print(line + "\n");
  } else if (via == VIA_BLE && bleConn != BLE_HS_CONN_HANDLE_NONE) {
    String s = line + "\n";
    size_t step = max(20, (int)bleServer->getPeerMTU(bleConn) - 3);
    for (size_t i = 0; i < s.length(); i += step) {
      tx->setValue((const uint8_t*)s.c_str() + i, min(step, s.length() - i));
      for (int tries = 0; !tx->notify() && tries < 10; tries++) delay(5);
    }
  }
}
