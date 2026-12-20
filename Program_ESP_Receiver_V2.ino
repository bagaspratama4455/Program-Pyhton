#include <esp_now.h>
#include <WiFi.h>

// Struktur data ini HARUS SAMA PERSIS dengan Transmitter terbaru
typedef struct struct_message {
  int line;             // Menyimpan informasi Line (mis. 15 atau 16)
  char coilType[16];    // Menyimpan jenis Coil ("Reguler", "Jumbo", atau "Light Weight")
  char weightData[32];  // Menyimpan angka timbangan
} struct_message;

struct_message myData;

// Fungsi callback saat menerima data
void OnDataRecv(const uint8_t * mac, const uint8_t *incomingData, int len) {
  // Validasi ukuran paket agar sesuai dengan struct terbaru (mencegah data korup)
  if (len != sizeof(myData)) {
    Serial.print("[PERINGATAN] Ukuran paket tidak sesuai: ");
    Serial.print(len);
    Serial.print(" byte (diharapkan ");
    Serial.print(sizeof(myData));
    Serial.println(" byte). Pastikan Transmitter sudah di-update.");
    return;
  }

  memcpy(&myData, incomingData, sizeof(myData));
  myData.coilType[sizeof(myData.coilType) - 1] = '\0';     // Pastikan string jenis coil aman
  myData.weightData[sizeof(myData.weightData) - 1] = '\0'; // Pastikan string berat aman

  // Format output untuk dibaca program Python di PC
  // Contoh output: "Line: 15 - Coil: Reguler - Berat: 15.50"
  //                "Line: 15 - Coil: Light Weight - Berat: 15.50"
  Serial.print("Line: ");
  Serial.print(myData.line);
  Serial.print(" - Coil: ");
  Serial.print(myData.coilType);
  Serial.print(" - Berat: ");
  Serial.println(myData.weightData);
}

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);

  if (esp_now_init() != ESP_OK) {
    Serial.println("Gagal inisialisasi ESP-NOW");
    return;
  }

  esp_now_register_recv_cb(OnDataRecv);
  Serial.println("ESP32 Receiver siap menerima data...");
}

void loop() {
  // Kosong, menggunakan sistem callback
}