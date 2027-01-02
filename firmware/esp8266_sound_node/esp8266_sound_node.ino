/*
 * Acoustic Sentinel - ESP8266 field sound node
 *
 * Hardware: NodeMCU ESP8266 (CH340), LM393 sound sensor module, u-blox
 * NEO-6M GPS module (with EEPROM), active buzzer module, NodeMCU baseboard.
 *
 * The board monitors the LM393 digital output and the A0 analog envelope,
 * sounds the local buzzer on a loud-sound event, adds GPS coordinates when
 * available, and POSTs telemetry/events to the laptop Acoustic Sentinel API
 * over WiFi. It also polls for a laptop-queued buzzer test via telemetry.
 *
 * Board target: NodeMCU 1.0 (ESP-12E Module) -> FQBN esp8266:esp8266:nodemcuv2
 */

#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <SoftwareSerial.h>
#include <math.h>

#if __has_include("acoustic_config.h")
#include "acoustic_config.h"
#else
#include "config.example.h"
#endif

SoftwareSerial gpsSerial(PIN_GPS_RX, PIN_GPS_TX);

struct GpsState {
  bool fix = false;
  float lat = 0.0f;
  float lon = 0.0f;
  float altitudeM = 0.0f;
  float speedKmh = 0.0f;
  float courseDeg = 0.0f;
  float hdop = 0.0f;
  uint8_t satellites = 0;
  unsigned long lastFixMs = 0;
  unsigned long sentences = 0;
  unsigned long checksumErrors = 0;
};

GpsState gps;
static char nmeaBuffer[128];
static uint8_t nmeaLength = 0;

String nodeId;
bool wifiWasConnected = false;
unsigned long lastWifiAttemptMs = 0;
unsigned long lastTelemetryMs = 0;

int soundRaw = 0;
float soundPercent = 0.0f;
int soundPeakRaw = 0;
int soundWindowMin = 1023;
int soundWindowMax = 0;
unsigned long soundWindowStartMs = 0;
unsigned long lastSoundSampleMs = 0;
unsigned long lastSoundEventMs = 0;
unsigned long soundAboveSinceMs = 0;
bool soundAbove = false;
bool soundDetected = false;

bool buzzerOn = false;
unsigned long buzzerOffAt = 0;

// ---------------------------------------------------------------- JSON helpers
String jsonEscape(const String &value) {
  String out;
  out.reserve(value.length() + 8);
  for (size_t i = 0; i < value.length(); ++i) {
    char c = value[i];
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if ((unsigned char)c < 0x20) {
          char escaped[7];
          snprintf(escaped, sizeof(escaped), "\\u%04x", (unsigned char)c);
          out += escaped;
        } else {
          out += c;
        }
        break;
    }
  }
  return out;
}

// ------------------------------------------------------------------- GPS NMEA
bool gpsFresh() {
  return gps.fix && (millis() - gps.lastFixMs <= GPS_FIX_STALE_MS);
}

void refreshGpsFreshness() {
  if (gps.fix && (millis() - gps.lastFixMs > GPS_FIX_STALE_MS)) {
    gps.fix = false;
  }
}

bool verifyNmeaChecksum(const char *line) {
  if (line[0] != '$') {
    return false;
  }
  const char *star = strchr(line, '*');
  if (star == nullptr || !isxdigit((unsigned char)star[1]) || !isxdigit((unsigned char)star[2])) {
    return false;
  }
  uint8_t calculated = 0;
  for (const char *p = line + 1; p < star; ++p) {
    calculated ^= (uint8_t)(*p);
  }
  char hex[3] = {star[1], star[2], '\0'};
  unsigned long provided = strtoul(hex, nullptr, 16);
  return calculated == (uint8_t)provided;
}

bool parseNmeaCoordinate(const char *value, char hemisphere, float &output) {
  if (value == nullptr || value[0] == '\0') {
    return false;
  }
  bool latAxis = (hemisphere == 'N' || hemisphere == 'S');
  bool lonAxis = (hemisphere == 'E' || hemisphere == 'W');
  if (!latAxis && !lonAxis) {
    return false;
  }
  double raw = atof(value);
  int degrees = (int)(raw / 100.0);
  double minutes = raw - (double)degrees * 100.0;
  if (minutes < 0.0 || minutes >= 60.0) {
    return false;
  }
  double decimal = (double)degrees + minutes / 60.0;
  if (hemisphere == 'S' || hemisphere == 'W') {
    decimal = -decimal;
  }
  if (latAxis && (decimal < -90.0 || decimal > 90.0)) {
    return false;
  }
  if (lonAxis && (decimal < -180.0 || decimal > 180.0)) {
    return false;
  }
  output = (float)decimal;
  return true;
}

void processNmeaLine(char *line) {
  if (!verifyNmeaChecksum(line)) {
    gps.checksumErrors++;
    return;
  }
  char *star = strchr(line, '*');
  if (star != nullptr) {
    *star = '\0';
  }

  char *fields[16];
  int fieldCount = 0;
  char *cursor = line;
  while (fieldCount < 16) {
    fields[fieldCount++] = cursor;
    char *comma = strchr(cursor, ',');
    if (comma == nullptr) {
      break;
    }
    *comma = '\0';
    cursor = comma + 1;
  }
  gps.sentences++;

  if (strcmp(fields[0], "$GPRMC") == 0 || strcmp(fields[0], "$GNRMC") == 0) {
    if (fieldCount < 10) {
      return;
    }
    if (fields[2][0] == 'A') {
      float lat = 0.0f;
      float lon = 0.0f;
      if (parseNmeaCoordinate(fields[3], fields[4][0], lat) &&
          parseNmeaCoordinate(fields[5], fields[6][0], lon)) {
        gps.lat = lat;
        gps.lon = lon;
        gps.fix = true;
        gps.lastFixMs = millis();
      }
      if (fields[7][0] != '\0') {
        gps.speedKmh = (float)atof(fields[7]) * 1.852f;  // knots -> km/h
      }
      if (fields[8][0] != '\0') {
        gps.courseDeg = (float)atof(fields[8]);
      }
    } else {
      gps.fix = false;
    }
    return;
  }

  if (strcmp(fields[0], "$GPGGA") == 0 || strcmp(fields[0], "$GNGGA") == 0) {
    if (fieldCount < 11) {
      return;
    }
    int quality = atoi(fields[6]);
    if (fields[7][0] != '\0') {
      int sats = atoi(fields[7]);
      if (sats < 0) sats = 0;
      if (sats > 64) sats = 64;
      gps.satellites = (uint8_t)sats;
    }
    if (fields[8][0] != '\0') {
      gps.hdop = (float)atof(fields[8]);
    }
    if (quality > 0) {
      float lat = 0.0f;
      float lon = 0.0f;
      if (parseNmeaCoordinate(fields[2], fields[3][0], lat) &&
          parseNmeaCoordinate(fields[4], fields[5][0], lon)) {
        gps.lat = lat;
        gps.lon = lon;
        gps.fix = true;
        gps.lastFixMs = millis();
      }
      if (fields[9][0] != '\0') {
        gps.altitudeM = (float)atof(fields[9]);
      }
    } else {
      gps.fix = false;
    }
  }
}

void feedGps() {
  while (gpsSerial.available()) {
    char c = (char)gpsSerial.read();
    if (c == '\n') {
      nmeaBuffer[nmeaLength] = '\0';
      if (nmeaLength > 0 && nmeaBuffer[0] == '$') {
        processNmeaLine(nmeaBuffer);
      }
      nmeaLength = 0;
    } else if (c == '\r') {
      // Ignore CR.
    } else if (c == '$' && nmeaLength > 0 && nmeaBuffer[nmeaLength - 1] == '$') {
      // Ignore repeated start characters.
    } else if (nmeaLength < sizeof(nmeaBuffer) - 1) {
      if (c == '$' && nmeaLength > 0) {
        nmeaLength = 0;  // Start a fresh sentence on a new '$'.
      }
      nmeaBuffer[nmeaLength++] = c;
    } else {
      nmeaLength = 0;  // Drop an overlong/garbled sentence.
    }
  }
}

String gpsJson() {
  refreshGpsFreshness();
  bool fix = gpsFresh();
  String out;
  out.reserve(220);
  out = "{\"fix\":";
  out += fix ? "true" : "false";
  if (fix) {
    out += ",\"latitude\":" + String(gps.lat, 6);
    out += ",\"longitude\":" + String(gps.lon, 6);
    out += ",\"altitude_m\":" + String(gps.altitudeM, 2);
    out += ",\"speed_kmh\":" + String(gps.speedKmh, 2);
    out += ",\"course_deg\":" + String(gps.courseDeg, 2);
    out += ",\"satellites\":" + String((unsigned int)gps.satellites);
    out += ",\"hdop\":" + String(gps.hdop, 2);
    out += ",\"age_ms\":" + String((unsigned long)(millis() - gps.lastFixMs));
  } else {
    out += ",\"latitude\":null,\"longitude\":null,\"altitude_m\":null";
    out += ",\"speed_kmh\":null,\"course_deg\":null";
    out += ",\"satellites\":" + String((unsigned int)gps.satellites);
    out += ",\"hdop\":null,\"age_ms\":null";
  }
  out += "}";
  return out;
}

// ---------------------------------------------------------------- Buzzer/LED
void writeBuzzer(bool on) {
  digitalWrite(PIN_BUZZER, on == BUZZER_ACTIVE_HIGH ? HIGH : LOW);
}

void serviceBuzzer() {
  if (buzzerOn && (long)(millis() - buzzerOffAt) >= 0) {
    buzzerOn = false;
    writeBuzzer(false);
  }
}

void startBuzzer(unsigned long durationMs) {
  if (durationMs == 0) {
    return;
  }
  if (durationMs > BUZZER_MAX_REMOTE_MS) {
    durationMs = BUZZER_MAX_REMOTE_MS;
  }
  unsigned long offAt = millis() + durationMs;
  if (!buzzerOn || (long)(offAt - buzzerOffAt) > 0) {
    buzzerOffAt = offAt;
  }
  buzzerOn = true;
  writeBuzzer(true);
}

// --------------------------------------------------------------- HTTP/WiFi
int postJson(const String &path, const String &payload, String &response) {
  if (WiFi.status() != WL_CONNECTED) {
    return -1;
  }
  WiFiClient client;
  HTTPClient http;
  http.setReuse(false);
  http.setTimeout(HTTP_TIMEOUT_MS);
  String url = String(SERVER_BASE_URL) + path;
  if (!http.begin(client, url)) {
    return -2;
  }
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(payload);
  response = "";
  if (code > 0) {
    response = http.getString();
  }
  http.end();
  return code;
}

int parseBuzzerMs(const String &response) {
  int key = response.indexOf("\"buzzer_ms\"");
  if (key < 0) {
    return 0;
  }
  int colon = response.indexOf(':', key + 11);
  if (colon < 0) {
    return 0;
  }
  int i = colon + 1;
  while (i < (int)response.length() && (response[i] == ' ' || response[i] == '\t')) {
    ++i;
  }
  long value = 0;
  bool digit = false;
  while (i < (int)response.length() && isdigit((unsigned char)response[i])) {
    value = value * 10 + (response[i] - '0');
    digit = true;
    ++i;
    if (value > 100000) {
      break;
    }
  }
  if (!digit || value <= 0) {
    return 0;
  }
  if (value > BUZZER_MAX_REMOTE_MS) {
    value = BUZZER_MAX_REMOTE_MS;
  }
  return (int)value;
}

String buildStateFields() {
  String out;
  out.reserve(520);
  out = "\"device_id\":\"" + jsonEscape(nodeId) + "\",";
  out += "\"site\":\"" + jsonEscape(String(SITE_NAME)) + "\",";
  out += "\"firmware_version\":\"" + jsonEscape(String(FIRMWARE_VERSION)) + "\",";
  out += "\"ip\":\"" + WiFi.localIP().toString() + "\",";
  out += "\"rssi_dbm\":" + String(WiFi.RSSI()) + ",";
  out += "\"uptime_ms\":" + String((unsigned long)millis()) + ",";
  out += "\"free_heap\":" + String((unsigned long)ESP.getFreeHeap()) + ",";
  out += "\"sound_raw\":" + String(soundRaw) + ",";
  out += "\"sound_percent\":" + String(soundPercent, 1) + ",";
  out += "\"threshold_percent\":" + String(SOUND_ANALOG_TRIGGER_PERCENT, 1) + ",";
  out += "\"sound_detected\":" + String(soundDetected ? "true" : "false") + ",";
  out += "\"buzzer_on\":" + String(buzzerOn ? "true" : "false");
  return out;
}

String buildEventPayload(int raw, float percent, int peak, unsigned long durationMs) {
  // Use the event snapshot values rather than values that may change during HTTP.
  String out;
  out.reserve(760);
  out = "{\"device_id\":\"" + jsonEscape(nodeId) + "\",";
  out += "\"site\":\"" + jsonEscape(String(SITE_NAME)) + "\",";
  out += "\"firmware_version\":\"" + jsonEscape(String(FIRMWARE_VERSION)) + "\",";
  out += "\"ip\":\"" + WiFi.localIP().toString() + "\",";
  out += "\"rssi_dbm\":" + String(WiFi.RSSI()) + ",";
  out += "\"uptime_ms\":" + String((unsigned long)millis()) + ",";
  out += "\"free_heap\":" + String((unsigned long)ESP.getFreeHeap()) + ",";
  out += "\"sound_raw\":" + String(raw) + ",";
  out += "\"sound_percent\":" + String(percent, 1) + ",";
  out += "\"threshold_percent\":" + String(SOUND_ANALOG_TRIGGER_PERCENT, 1) + ",";
  out += "\"sound_detected\":true,";
  out += "\"buzzer_on\":" + String(buzzerOn ? "true" : "false") + ",";
  out += "\"kind\":\"sound_threshold\",";
  out += "\"peak_raw\":" + String(peak) + ",";
  out += "\"duration_ms\":" + String(durationMs) + ",";
  out += "\"gps\":" + gpsJson() + "}";
  return out;
}

void postTelemetry() {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  String payload = "{" + buildStateFields() + ",\"gps\":" + gpsJson() + "}";
  String response;
  int code = postJson("/api/esp/telemetry", payload, response);
  Serial.printf("Telemetry HTTP %d (rssi %d dBm, sound %.1f%%, gps %s)\n",
                code, WiFi.RSSI(), soundPercent, gpsFresh() ? "fix" : "no-fix");
  if (code >= 200 && code < 300) {
    int remoteMs = parseBuzzerMs(response);
    if (remoteMs > 0) {
      startBuzzer((unsigned long)remoteMs);
      Serial.printf("Laptop queued buzzer pulse: %d ms\n", remoteMs);
    }
  } else if (code < 0) {
    Serial.printf("Telemetry request failed (%d)\n", code);
  }
}

// ------------------------------------------------------------------- sensing
void postSoundEvent() {
  unsigned long now = millis();
  int raw = soundRaw;
  float percent = soundPercent;
  int peak = soundPeakRaw > raw ? soundPeakRaw : raw;
  unsigned long durationMs = 0;
  if (soundAbove && now >= soundAboveSinceMs) {
    durationMs = now - soundAboveSinceMs;
  }
  soundPeakRaw = 0;
  Serial.printf("Sound event: raw=%d percent=%.1f peak=%d duration=%lu ms\n",
                raw, percent, peak, durationMs);
  startBuzzer(BUZZER_EVENT_MS);
  String response;
  int code = postJson("/api/esp/events", buildEventPayload(raw, percent, peak, durationMs), response);
  Serial.printf("Event HTTP %d\n", code);
  if (code >= 200 && code < 300) {
    int remoteMs = parseBuzzerMs(response);
    if (remoteMs > 0) {
      startBuzzer((unsigned long)remoteMs);
    }
  }
  serviceBuzzer();
}

void updateSound() {
  unsigned long now = millis();
  if (now - lastSoundSampleMs < SOUND_SAMPLE_INTERVAL_MS) {
    return;
  }
  lastSoundSampleMs = now;

  int sample = analogRead(A0);
  if (sample < soundWindowMin) soundWindowMin = sample;
  if (sample > soundWindowMax) soundWindowMax = sample;

  if (now - soundWindowStartMs < SOUND_WINDOW_MS) {
    return;
  }

  soundRaw = soundWindowMax - soundWindowMin;
  if (soundRaw < 0) soundRaw = 0;
  if (soundRaw > 1023) soundRaw = 1023;
  soundPercent = ((float)soundRaw * 100.0f) / 1023.0f;
  if (soundPercent > 100.0f) soundPercent = 100.0f;
  if (soundRaw > soundPeakRaw) soundPeakRaw = soundRaw;

  soundWindowMin = 1023;
  soundWindowMax = 0;
  soundWindowStartMs = now;

  bool digitalActive = (digitalRead(PIN_SOUND_DO) == (SOUND_DIGITAL_ACTIVE_LOW ? LOW : HIGH));
  bool analogActive = (SOUND_ANALOG_TRIGGER_PERCENT > 0.0f && soundPercent >= SOUND_ANALOG_TRIGGER_PERCENT);
  soundDetected = digitalActive || analogActive;

  if (soundDetected) {
    if (!soundAbove) {
      soundAbove = true;
      soundAboveSinceMs = now;
    }
    if (lastSoundEventMs == 0 || now - lastSoundEventMs >= SOUND_EVENT_COOLDOWN_MS) {
      lastSoundEventMs = now;
      postSoundEvent();
      soundAboveSinceMs = millis();
    }
  } else {
    soundAbove = false;
  }
}

void ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiWasConnected) {
      wifiWasConnected = true;
      lastWifiAttemptMs = millis();
      Serial.print("WiFi connected, IP: ");
      Serial.println(WiFi.localIP());
    }
    return;
  }
  if (wifiWasConnected) {
    wifiWasConnected = false;
    Serial.println("WiFi connection lost");
  }
  unsigned long now = millis();
  if (lastWifiAttemptMs != 0 && now - lastWifiAttemptMs < WIFI_RETRY_INTERVAL_MS) {
    return;
  }
  lastWifiAttemptMs = now;
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.println("Attempting WiFi connection...");
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(200);
  Serial.println();
  Serial.println("Acoustic Sentinel ESP8266 field node starting");

  pinMode(PIN_BUZZER, OUTPUT);
  writeBuzzer(false);
  pinMode(PIN_SOUND_DO, INPUT_PULLUP);

  gpsSerial.begin(GPS_BAUD);
  soundWindowStartMs = millis();
  lastSoundSampleMs = millis();
  lastSoundEventMs = millis() - SOUND_EVENT_COOLDOWN_MS;

  WiFi.mode(WIFI_STA);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  String mac = WiFi.macAddress();
  String compact = "";
  for (size_t i = 0; i < mac.length(); ++i) {
    if (mac[i] != ':') compact += (char)tolower((unsigned char)mac[i]);
  }
  if (strlen(NODE_ID) > 0) {
    nodeId = String(NODE_ID);
  } else {
    String suffix = compact.length() >= 6 ? compact.substring(compact.length() - 6) : compact;
    nodeId = "esp8266-" + suffix;
  }
  Serial.print("Node ID: ");
  Serial.println(nodeId);

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long connectStart = millis();
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED && millis() - connectStart < WIFI_CONNECT_TIMEOUT_MS) {
    feedGps();
    serviceBuzzer();
    delay(20);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    wifiWasConnected = true;
    lastWifiAttemptMs = millis();
    Serial.print("WiFi connected, IP: ");
    Serial.println(WiFi.localIP());
    postTelemetry();
    lastTelemetryMs = millis();
  } else {
    wifiWasConnected = false;
    lastWifiAttemptMs = millis();
    Serial.println("WiFi not connected yet; retrying in background");
  }
}

void loop() {
  feedGps();
  updateSound();
  serviceBuzzer();
  ensureWifi();

  if (WiFi.status() == WL_CONNECTED && millis() - lastTelemetryMs >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryMs = millis();
    postTelemetry();
  }

  delay(1);
}
