#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Serial -> Excel & Direct JSON Webhook Logger (Opsi 2 - Tanpa SharePoint List).
Fitur:
1. Format Memanjang Excel (Tanggal | Waktu | Line Produksi | Berat Coil | Jenis Coil)
2. Otomatis deteksi folder OneDrive (ProjectDigitalisasi)
3. Otomatis buat file Excel baru jika berganti bulan (Data_Timbangan_SPC_<Bulan>_<Tahun>.xlsx)
4. Menyimpan master JSON lokal (Channel_Timbangan_SPC.json) & sinkron langsung ke SharePoint via Power Automate
"""

# ============================================================
#  KONFIGURASI
# ============================================================
SERIAL_PORT = "COM9"                 # Sesuaikan dengan port ESP32 Anda
BAUDRATE = 115200                    # Baudrate ESP32
PA_WEBHOOK_URL = "https://default9b9edfb8440846c9a75d84dd9e39ae.2f.environment.api.powerplatform.com:443/powerautomate/automations/direct/cu/02/workflows/2794f185fd0a453fb3e79d089a2bf71c/triggers/manual/paths/invoke?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=qSEwYc5MwUjnqlRe34SjuDo6z8f_UHJkSlsyajQ6fwo"
SHEET_NAME = "Data Timbangan"
NAMA_FILE_JSON = "Channel_Timbangan_SPC.json"
SERIAL_TIMEOUT = 1
RECONNECT_DELAY = 3
# ============================================================

import os
import re
import sys
import json
import time
import threading
import requests
from datetime import datetime

import serial
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font

HEADERS = ["Tanggal", "Waktu", "Line Produksi", "Berat Coil", "Jenis Coil"]

NAMA_BULAN = {
    1: "Januari", 2: "Februari", 3: "Maret", 4: "April",
    5: "Mei", 6: "Juni", 7: "Juli", 8: "Agustus",
    9: "September", 10: "Oktober", 11: "November", 12: "Desember"
}

NAMA_COIL = {
    "A": "Reguler",
    "B": "Jumbo",
    "C": "Light Weight",
    "REGULER": "Reguler",
    "JUMBO": "Jumbo",
    "LIGHT WEIGHT": "Light Weight",
}

DATA_RE = re.compile(
    r"^Line:\s*(\d+)\s*(?:-\s*Coil:\s*([A-Za-z0-9 ]+?)\s*)?-\s*Berat:\s*([-+]?\d+(?:[.,]\d+)?)\s*(?:kg|g|gr)?$",
    re.IGNORECASE,
)

# Sinkronisasi thread untuk upload JSON non-blocking
json_lock = threading.Lock()
sync_event = threading.Event()
stop_event = threading.Event()
data_json = []
perlu_sync = False

# ------------------------------------------------------------
#  FUNGSI: FOLDER ONEDRIVE & PATH FILE
# ------------------------------------------------------------
def dapatkan_folder_simpan():
    onedrive_path = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer")
    if onedrive_path and os.path.isdir(onedrive_path):
        folder = os.path.join(onedrive_path, "ProjectDigitalisasi")
    else:
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ProjectDigitalisasi")
    os.makedirs(folder, exist_ok=True)
    return folder

def dapatkan_path_excel(waktu_sekarang):
    folder = dapatkan_folder_simpan()
    bulan = NAMA_BULAN[waktu_sekarang.month]
    tahun = waktu_sekarang.year
    nama_file = f"Data_Timbangan_SPC_{bulan}_{tahun}.xlsx"
    return os.path.join(folder, nama_file)

def dapatkan_path_json():
    return os.path.join(dapatkan_folder_simpan(), NAMA_FILE_JSON)

# ------------------------------------------------------------
#  FUNGSI: MASTER JSON LOKAL
# ------------------------------------------------------------
def muat_json_lokal(path_json):
    if not os.path.exists(path_json):
        print(f"[JSON] File lokal belum ada, memulai daftar baru: {path_json}")
        return []
    try:
        with open(path_json, "r", encoding="utf-8") as f:
            isi = json.load(f)
        if not isinstance(isi, list):
            raise ValueError("Format JSON bukan array/list.")
        print(f"[JSON] Memuat {len(isi)} data dari: {path_json}")
        return isi
    except Exception as e:
        print(f"[ERROR] Gagal membaca {path_json}: {e}")
        print("[ERROR] Periksa file JSON lokal terlebih dahulu agar data SharePoint tidak tertimpa kosong.")
        sys.exit(1)

def simpan_json_lokal(daftar_data, path_json):
    folder = os.path.dirname(path_json)
    tmp = os.path.join(folder, "~tmp_" + os.path.basename(path_json))
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(daftar_data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path_json)
        return True
    except OSError as e:
        print(f"[PERINGATAN] Gagal menyimpan JSON lokal: {e}")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False

# ------------------------------------------------------------
#  FUNGSI: KIRIM SELURUH ARRAY JSON KE POWER AUTOMATE
# ------------------------------------------------------------
def kirim_json_ke_power_automate(payload_bytes, total_baris):
    if not PA_WEBHOOK_URL or PA_WEBHOOK_URL == "URL_WEBHOOK_POWER_AUTOMATE_ANDA_DI_SINI":
        print("[HTTP] Lewati: URL Webhook belum diisi.")
        return False

    try:
        respons = requests.post(
            PA_WEBHOOK_URL,
            data=payload_bytes,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=20
        )
        respons.raise_for_status()
        print(f"[HTTP] ✓ Berhasil sinkron ke SharePoint JSON (Total: {total_baris} data)")
        return True
    except requests.exceptions.RequestException as e:
        print(f"[HTTP ERROR] Gagal sinkron JSON (akan otomatis tersinkron pada data berikutnya): {e}")
        return False

def worker_http():
    global perlu_sync
    while True:
        sync_event.wait()
        sync_event.clear()

        with json_lock:
            if not perlu_sync:
                if stop_event.is_set():
                    break
                continue
            perlu_sync = False
            payload_bytes = json.dumps(data_json, ensure_ascii=False).encode("utf-8")
            total_baris = len(data_json)

        kirim_json_ke_power_automate(payload_bytes, total_baris)

        with json_lock:
            if stop_event.is_set() and not perlu_sync:
                break

# ------------------------------------------------------------
#  EXCEL (FORMAT & SIMPAN)
# ------------------------------------------------------------
def simpan_excel(wb, path_file):
    folder = os.path.dirname(path_file)
    tmp = os.path.join(folder, "~tmp_" + os.path.basename(path_file))
    try:
        wb.save(tmp)
        os.replace(tmp, path_file)
        return True
    except PermissionError:
        print("[PERINGATAN] Gagal menyimpan, file Excel sedang dibuka.")
    except OSError as e:
        print(f"[PERINGATAN] Gagal menyimpan: {e}")

    try:
        if os.path.exists(tmp):
            os.remove(tmp)
    except OSError:
        pass
    return False

def format_header(ws):
    for idx, judul in enumerate(HEADERS, start=1):
        sel = ws.cell(row=1, column=idx, value=judul)
        sel.font = Font(bold=True)
        sel.alignment = Alignment(horizontal="center")
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 15
    ws.column_dimensions["E"].width = 16
    ws.freeze_panes = "A2"

def siapkan_excel(path_file):
    if os.path.exists(path_file):
        try:
            wb = load_workbook(path_file)
            ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.active
            format_header(ws)
            print(f"[INFO] Melanjutkan file: {path_file}")
            return wb, ws
        except Exception as e:
            print(f"[ERROR] Gagal memuat {path_file}: {e}")
            sys.exit(1)

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    format_header(ws)
    if not simpan_excel(wb, path_file):
        print(f"[ERROR] Tidak bisa membuat file '{path_file}'.")
        sys.exit(1)
    print(f"[INFO] File baru dibuat: {path_file}")
    return wb, ws

# ------------------------------------------------------------
#  SERIAL
# ------------------------------------------------------------
def buka_serial():
    try:
        return serial.Serial(SERIAL_PORT, BAUDRATE, timeout=SERIAL_TIMEOUT)
    except Exception as e:
        print(f"[ERROR] Gagal membuka {SERIAL_PORT}: {e}. Coba lagi dalam {RECONNECT_DELAY} detik...")
        return None

# ------------------------------------------------------------
#  PROGRAM UTAMA
# ------------------------------------------------------------
def main():
    global data_json, perlu_sync

    path_json = dapatkan_path_json()
    data_json = muat_json_lokal(path_json)

    print("=" * 60)
    print(f" SPC Timbangan Logger (Direct JSON) | {SERIAL_PORT} @ {BAUDRATE} baud")
    print(f" Output Folder: {dapatkan_folder_simpan()}")
    print(f" Master JSON  : {NAMA_FILE_JSON} ({len(data_json)} data tersimpan)")
    print(" Tekan Ctrl+C untuk berhenti")
    print("=" * 60)

    thread_http = threading.Thread(target=worker_http, daemon=True)
    thread_http.start()

    ser = None
    wb = None
    ws = None
    bulan_aktif = None
    path_excel = None

    try:
        while True:
            if ser is None:
                ser = buka_serial()
                if ser is None:
                    time.sleep(RECONNECT_DELAY)
                    continue
                ser.reset_input_buffer()
                print(f"[OK] Terhubung ke {SERIAL_PORT}. Menunggu data...")

            try:
                raw = ser.readline()
            except Exception as e:
                print(f"[ERROR] Koneksi serial terputus: {e}")
                if ser:
                    ser.close()
                ser = None
                time.sleep(RECONNECT_DELAY)
                continue

            if not raw:
                continue

            teks = raw.decode("utf-8", errors="ignore").strip()
            if not teks:
                continue

            cocok = DATA_RE.match(teks)
            if not cocok:
                print(f"[SERIAL] {teks}")
                continue

            nomor_line = int(cocok.group(1))
            kode_coil = cocok.group(2)
            berat = float(cocok.group(3).replace(",", "."))

            sekarang = datetime.now()

            # Cek pergantian bulan untuk file Excel
            if bulan_aktif != sekarang.month:
                path_excel = dapatkan_path_excel(sekarang)
                wb, ws = siapkan_excel(path_excel)
                bulan_aktif = sekarang.month

            tanggal = sekarang.strftime("%Y-%m-%d")
            waktu = sekarang.strftime("%H:%M:%S")
            nama_line = f"Line {nomor_line}"
            jenis_coil = NAMA_COIL.get(kode_coil.strip().upper(), kode_coil.strip()) if kode_coil else "-"

            # --- 1. SIMPAN KE EXCEL LOKAL / ONEDRIVE ---
            ws.append([tanggal, waktu, nama_line, berat, jenis_coil])
            if simpan_excel(wb, path_excel):
                print(f"[EXCEL] {tanggal} {waktu} | {nama_line} | {jenis_coil} | Berat: {berat}")
            else:
                print(f"[EXCEL] TERTUNDA - File {os.path.basename(path_excel)} sedang dibuka.")

            # --- 2. TAMBAH KE MASTER JSON LOKAL & PICU SINKRONISASI ---
            record_baru = {
                "Tanggal": tanggal,
                "Waktu": waktu,
                "Line Produksi": nama_line,
                "Jenis Coil": jenis_coil,
                "Berat Coil": berat
            }
            with json_lock:
                data_json.append(record_baru)
                simpan_json_lokal(data_json, path_json)
                perlu_sync = True
            sync_event.set()

    except KeyboardInterrupt:
        print("\n[INFO] Dihentikan oleh pengguna. Menyelesaikan sinkronisasi terakhir...")
    finally:
        stop_event.set()
        sync_event.set()
        thread_http.join(timeout=10)
        if ser is not None and ser.is_open:
            ser.close()
        if wb and path_excel:
            simpan_excel(wb, path_excel)

if __name__ == "__main__":
    main()