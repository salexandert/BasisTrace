---
title: Fully Offline Crypto Tax Reconciliation With Removable Media — BasisTrace.app
description: Step-by-step guide to downloading, verifying, disconnecting, reconciling synthetic or local BTC records offline with removable media, and closing safely.
---

# Fully Offline Crypto Tax Reconciliation With Removable Media

[Back to the overview](https://basistrace.app/guides/)

BasisTrace is designed to run locally without uploading your transaction history. Follow these steps when you want a disconnected workflow using a local non-synced folder and removable media (USB drive or external SSD).

> **Important distinction:** Running offline prevents network transmission during reconciliation, but it is **not** disk encryption and does **not** guarantee zero residual files on the host computer. Protect drives and folders like any other sensitive tax records.

## 1. Download while connected

1. On a connected machine, open [Download BasisTrace](https://basistrace.app/download/) and download the desktop ZIP and its matching `.sha256` checksum for your operating system.
2. Verify all 64 hexadecimal SHA-256 characters before opening or transferring the archive:
   - **Windows PowerShell:** `Get-FileHash .\BasisTrace-Windows-v0.2.55.zip -Algorithm SHA256`
   - **macOS Terminal:** `shasum -a 256 BasisTrace-macOS-v0.2.55.zip`
3. Gather your exchange and wallet CSV exports, any tax evidence files, and a local copy of `OFFLINE.md` (included inside the ZIP) onto your removable drive before disconnecting.

## 2. Disconnect before launch

1. Turn off Wi-Fi, unplug Ethernet, and disconnect any tethered network connections.
2. Launch BasisTrace and open the loopback address (`http://127.0.0.1:5000`) in your browser. A browser works without internet because `127.0.0.1` points exclusively to the local server running on your own computer.
3. Complete first-run local login setup.
4. **Skip optional online actions** while disconnected: skip optional public price refresh (use manual prices or leave current estimates blank) and avoid external website/GitHub links.

## 3. Choose one of two removable-media paths

- **Path A (Recommended — Local non-synced working folder + removable media I/O):** Extract BasisTrace into a local folder outside OneDrive, iCloud, Dropbox, or Google Drive. Import CSVs from your mounted USB drive or external SSD, and copy generated audit packets and backups back to the drive when done.
- **Path B (Air-gapped transfer / direct execution caution):** For a computer that never goes online, transfer the verified ZIP, checksum, and CSVs via removable media, re-verify the SHA-256 hash on the offline machine, and extract locally. Launching BasisTrace directly from an extracted folder on a writable USB drive or external SSD is **unverified per platform** — test with synthetic BTC records first and only rely on direct removable-media execution on systems where you have verified save and restart behavior.

## 4. Finish the review offline

1. Practice first with synthetic BTC records in a clean folder (never mix demo records with personal files).
2. Import all transaction CSVs or folders (**Choose folder**) before answering movement questions.
3. Record dated holdings balances, or mark unknown balances as **unknown** (never substitute zero).
4. Review open gaps and preview the draft packet. Check where working files live via **Privacy Mode**:
   - `saves/` (human-readable Excel revision history)
   - `uploads/` (retained source CSV copies)
   - `exports/` and `audit_packets/` (generated workbooks and CPA packets)
   - `instance/` (local login database)
5. **Drive-letter and mount warning:** Tax evidence added by reference stores its path rather than copying the file. Unplugging a USB drive or having Windows/macOS assign a different drive letter or mount path breaks reference-only links until the drive is mounted at the expected path again.
6. Generate the draft packet locally, open `README_FIRST.md` and `PACKET_STATUS.md`, and verify the manifest counts match your preview.

## 5. Close safely before reconnecting

1. Stop the BasisTrace launcher cleanly so no save or database file remains open.
2. Copy both your generated packet **and** a complete backup of your local `saves/` and original source files to encrypted or physically secured removable media, then reopen the copied packet to verify readability.
3. Safely eject the removable drive.
4. Remember that the local browser login does **not** encrypt files on disk, and browser cache, temporary files, and local working directories (`saves/`, `uploads/`, `logs/`, `instance/`) remain on the computer until you explicitly remove them.
5. Before reconnecting to the internet, confirm no sensitive working folder or packet was saved inside a cloud-synced directory (OneDrive, iCloud, Dropbox, Google Drive).
