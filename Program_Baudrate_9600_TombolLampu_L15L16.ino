#include <esp_now.h>
#include <WiFi.h>

// MAC Address ESP32 Receiver
uint8_t broadcastAddress[] = {0x00, 0x70, 0x07, 0x7D, 0x44, 0x60};

// Struktur pesan dengan identitas line & jenis coil
// PENTING: Pastikan struct di ESP32 Receiver juga diubah menjadi "char coilType[16];"
typedef struct struct_message {
  int line;             // Menyimpan informasi Line (15 atau 16)
  char coilType[16];    // Menyimpan jenis Coil ("Reguler", "Jumbo", atau "Light Weight")
  char weightData[32];  // Menyimpan angka timbangan
} struct_message;

struct_message myData;
esp_now_peer_info_t peerInfo;

// Deklarasi Pin Line (Tetap)
const int btnLine15 = 32;   // Tombol Kuning (Line 15)
const int btnLine16 = 33;   // Tombol Biru (Line 16)
const int ledLine15 = 25;   // Lampu indikator Line 15
const int ledLine16 = 26;   // Lampu indikator Line 16

// Deklarasi Pin Switch 3-Pin Selector Coil (Pin Tengah ke GND)
const int swCoilKiri  = 19; // Posisi Kiri  -> Reguler
const int swCoilKanan = 18; // Posisi Kanan -> Light Weight

// Deklarasi Pin LED Indikator Jenis Coil
const int ledCoilReguler     = 27; // Lampu indikator Reguler
const int ledCoilJumbo       = 14; // Lampu indikator Jumbo
const int ledCoilLightWeight = 13; // Lampu indikator Light Weight

// Konstanta nama jenis Coil
const char* COIL_REGULER      = "Reguler";
const char* COIL_JUMBO        = "Jumbo";
const char* COIL_LIGHT_WEIGHT = "Light Weight";

// Variabel status
int activeLine = 15;
const char* activeCoil  = COIL_JUMBO;   // Default posisi tengah
const char* lastRawCoil = COIL_JUMBO;
unsigned long lastCoilDebounce = 0;
const unsigned long debounceDelay = 50; // Debounce non-blocking 50 ms

String serialBuffer = "";               // Penampung sementara data timbangan (non-blocking)
volatile bool triggerBlink = false;     // Penanda untuk menyalakan kedipan LED di loop()

// Fungsi untuk membuat lampu berkedip
void blinkLed(int ledPin) {
  for (int i = 0; i < 2; i++) {
    digitalWrite(ledPin, LOW);
    delay(150);
    digitalWrite(ledPin, HIGH);
    delay(150);
  }
}

// Membaca posisi fisik switch 3-pin (SPDT ON-OFF-ON)
const char* bacaPosisiSwitch() {
  if (digitalRead(swCoilKiri) == LOW) {
    return COIL_REGULER;      // Switch ke kiri
  } else if (digitalRead(swCoilKanan) == LOW) {
    return COIL_LIGHT_WEIGHT; // Switch ke kanan
  } else {
    return COIL_JUMBO;        // Switch di tengah (kedua pin HIGH)
  }
}

// Mengatur nyala 3 LED indikator jenis Coil
void setLedCoil(const char* coil) {
  digitalWrite(ledCoilReguler,     (strcmp(coil, COIL_REGULER) == 0) ? HIGH : LOW);
  digitalWrite(ledCoilJumbo,       (strcmp(coil, COIL_JUMBO) == 0) ? HIGH : LOW);
  digitalWrite(ledCoilLightWeight, (strcmp(coil, COIL_LIGHT_WEIGHT) == 0) ? HIGH : LOW);
}

// Update selector coil secara non-blocking dengan debounce
void updateSelectorCoil() {
  const char* reading = bacaPosisiSwitch();

  if (strcmp(reading, lastRawCoil) != 0) {
    lastCoilDebounce = millis();
    lastRawCoil = reading;
  }

  if ((millis() - lastCoilDebounce) >= debounceDelay) {
    if (strcmp(reading, activeCoil) != 0) {
      activeCoil = reading;
      setLedCoil(activeCoil);
      Serial.print(">> Jenis Coil berubah ke: ");
      Serial.println(activeCoil);
    }
  }
}

// Fungsi Callback ESP-NOW: Tereksekusi SETELAH pengiriman selesai
void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
  if (status == ESP_NOW_SEND_SUCCESS) {
    Serial.println("--> Data berhasil terkirim ke Receiver!");
    triggerBlink = true; // Beri tanda agar LED berkedip di loop()
  } else {
    Serial.println("Gagal mengirim data via ESP-NOW");
  }
}

void setup() {
  Serial.begin(115200);

  // Konfigurasi Pin Tombol & Switch dengan PULLUP
  pinMode(btnLine15, INPUT_PULLUP);
  pinMode(btnLine16, INPUT_PULLUP);
  pinMode(swCoilKiri, INPUT_PULLUP);
  pinMode(swCoilKanan, INPUT_PULLUP);

  // Konfigurasi Pin Lampu Indikator Line & Coil
  pinMode(ledLine15, OUTPUT);
  pinMode(ledLine16, OUTPUT);
  pinMode(ledCoilReguler, OUTPUT);
  pinMode(ledCoilJumbo, OUTPUT);
  pinMode(ledCoilLightWeight, OUTPUT);

  // Set default awal ke Line 15
  digitalWrite(ledLine15, HIGH);
  digitalWrite(ledLine16, LOW);
  activeLine = 15;

  // Baca posisi awal switch agar LED Coil langsung sinkron saat menyala
  activeCoil = bacaPosisiSwitch();
  lastRawCoil = activeCoil;
  setLedCoil(activeCoil);

  // Konfigurasi komunikasi ke Timbangan
  Serial2.begin(9600, SERIAL_8N1, 16, 17, true);

  Serial.println("Sistem Timbangan siap! Menunggu data dari tombol Print...");
  Serial.print("Status awal: LINE ");
  Serial.print(activeLine);
  Serial.print(" | Jenis Coil: ");
  Serial.println(activeCoil);

  WiFi.mode(WIFI_STA);

  if (esp_now_init() != ESP_OK) {
    Serial.println("Gagal inisialisasi ESP-NOW");
    return;
  }

  esp_now_register_send_cb(OnDataSent);

  memcpy(peerInfo.peer_addr, broadcastAddress, 6);
  peerInfo.channel = 0;
  peerInfo.encrypt = false;

  if (esp_now_add_peer(&peerInfo) != ESP_OK) {
    Serial.println("Gagal menambahkan peer Receiver");
    return;
  }
}

void loop() {
  // 1. Cek posisi Switch Selector Coil (non-blocking)
  updateSelectorCoil();

  // 2. Cek jika Tombol Line 15 (Kuning) ditekan
  if (digitalRead(btnLine15) == LOW) {
    if (activeLine != 15) {
      activeLine = 15;
      digitalWrite(ledLine15, HIGH);
      digitalWrite(ledLine16, LOW);
      Serial.println(">> Beralih ke LINE 15 <<");
    }
    delay(200);
  }

  // 3. Cek jika Tombol Line 16 (Biru) ditekan
  if (digitalRead(btnLine16) == LOW) {
    if (activeLine != 16) {
      activeLine = 16;
      digitalWrite(ledLine16, HIGH);
      digitalWrite(ledLine15, LOW);
      Serial.println(">> Beralih ke LINE 16 <<");
    }
    delay(200);
  }

  // 4. Jalankan kedipan LED jika pengiriman ESP-NOW baru saja sukses
  if (triggerBlink) {
    triggerBlink = false;
    if (activeLine == 15) {
      blinkLed(ledLine15);
    } else if (activeLine == 16) {
      blinkLed(ledLine16);
    }
  }

  // 5. Membaca data dari Timbangan secara non-blocking (tidak menghambat tombol)
  while (Serial2.available()) {
    char c = Serial2.read();

    if (c == '\n') { // Data satu baris sudah lengkap
      serialBuffer.trim();

      if (serialBuffer.length() > 0) {
        String cleanWeight = serialBuffer;
        cleanWeight.replace("WTST", "");
        cleanWeight.replace("WTUS", "");
        cleanWeight.replace("g", "");
        cleanWeight.trim();

        if (cleanWeight.length() > 0) {
          myData.line = activeLine;
          strncpy(myData.coilType, activeCoil, sizeof(myData.coilType) - 1);
          myData.coilType[sizeof(myData.coilType) - 1] = '\0';
          strncpy(myData.weightData, cleanWeight.c_str(), sizeof(myData.weightData) - 1);
          myData.weightData[sizeof(myData.weightData) - 1] = '\0';

          Serial.print("Menerima Print Timbangan. Mengirim sebagai Line ");
          Serial.print(myData.line);
          Serial.print(" | Jenis Coil: ");
          Serial.print(myData.coilType);
          Serial.print(" | Berat: ");
          Serial.println(myData.weightData);

          esp_now_send(broadcastAddress, (uint8_t *) &myData, sizeof(myData));
        }
      }
      serialBuffer = ""; // Kosongkan buffer untuk pembacaan berikutnya
    } else if (c != '\r') {
      // Cegah buffer kepenuhan jika ada noise dari kabel
      if (serialBuffer.length() < 64) {
        serialBuffer += c;
      } else {
        serialBuffer = "";
      }
    }
  }
}