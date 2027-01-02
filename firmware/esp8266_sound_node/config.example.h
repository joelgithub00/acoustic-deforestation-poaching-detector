#pragma once

// ---------------------------------------------------------------------------
// Acoustic Sentinel ESP8266 field node configuration
//
// Copy this file to acoustic_config.h in this folder and edit the values below.
// acoustic_config.h is ignored by git so local WiFi credentials are not committed.
// If acoustic_config.h is absent, the firmware falls back to these placeholder
// defaults; use the build script or copy step before flashing.
// ---------------------------------------------------------------------------

// WiFi network shared by the laptop and the NodeMCU board (2.4 GHz only).
#define WIFI_SSID "YOUR_WIFI_NAME"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

// Laptop running Acoustic Sentinel. Use the laptop's LAN IP, not localhost.
// The server must listen on 0.0.0.0:8000 (see docs/ESP8266.md).
#define SERVER_BASE_URL "http://192.168.1.50:8000"

// Node identity and label shown in the dashboard.
// Leave NODE_ID empty to derive "esp8266-xxxxxx" from the board's MAC address.
#define NODE_ID ""
#define SITE_NAME "Field sensor node"
#define FIRMWARE_VERSION "1.0.0"

// ------------------------------- Wiring ------------------------------------
// NodeMCU ESP8266 pin labels (board target: NodeMCU 1.0 / ESP-12E).
#define PIN_BUZZER D5      // GPIO14 -> active buzzer module I/O / signal
#define PIN_SOUND_DO D6    // GPIO12 <- LM393 sound sensor DO
#define PIN_GPS_RX D1      // GPIO5  <- NEO-6M GPS TX
#define PIN_GPS_TX D2      // GPIO4  -> NEO-6M GPS RX (optional)
// LM393 sound sensor AO -> A0 (ESP8266 analog input, 0-3.3 V)

// Most LM393 sound modules pull DO LOW when the potentiometer threshold is
// exceeded. Set false if your module drives DO HIGH on sound.
#define SOUND_DIGITAL_ACTIVE_LOW true

// Analog envelope trigger as a percentage of the 10-bit ADC swing (0-100).
// Works alongside the digital DO; set 0 to rely only on the module's DO pin.
#define SOUND_ANALOG_TRIGGER_PERCENT 30.0f
#define SOUND_SAMPLE_INTERVAL_MS 1
#define SOUND_WINDOW_MS 50

// Active buzzer module: HIGH turns it on. Set false for low-level trigger boards.
#define BUZZER_ACTIVE_HIGH true
#define BUZZER_EVENT_MS 700
#define BUZZER_MAX_REMOTE_MS 5000

// ------------------------------- Timing -----------------------------------
#define GPS_BAUD 9600
#define TELEMETRY_INTERVAL_MS 5000UL
#define SOUND_EVENT_COOLDOWN_MS 6000UL
#define GPS_FIX_STALE_MS 10000UL
#define WIFI_CONNECT_TIMEOUT_MS 15000UL
#define WIFI_RETRY_INTERVAL_MS 10000UL
#define HTTP_TIMEOUT_MS 3000
#define SERIAL_BAUD 115200
