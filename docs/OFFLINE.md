# BasisTrace offline walkthrough

Keep this guide beside the launcher. Open it in a text editor without an internet connection.

## 1. Download and verify

On a connected computer, download the ZIP for your operating system and its matching SHA-256 checksum from https://basistrace.app/download/. Verify the ZIP before opening it. Replace the example filename with your actual download name.

- Windows PowerShell: `Get-FileHash .\BasisTrace-Windows.zip -Algorithm SHA256`
- macOS Terminal: `shasum -a 256 BasisTrace-macOS.zip`

Compare all 64 hexadecimal characters with the checksum. If they differ, stop. If you move the ZIP to a different computer, check it again there. Follow your operating system's security prompts; do not disable protection to run the app.

## 2. Prepare your offline workspace

For a computer that stays offline, transfer the verified ZIP, checksum and source exports on a trusted USB drive or external SSD. Keep the originals unchanged. Use a separate, writable local folder outside any cloud sync service for the extracted app and working files.

Disconnect Wi-Fi, Ethernet and any tethered connection before launch. Open the extracted app, keep its launcher running and use the browser button. A web address beginning with `http://127.0.0.1:` connects to this computer, not a remote website. Set up your local login if prompted.

**Removable media:** Use the drive for input and output. Running the launcher directly from removable storage is unverified. Do not assume the app, browser or operating system leaves no files on the computer.

## 3. Review without a connection

1. Try the synthetic demo in a separate clean workspace first. Do not mix demo data with personal records.
2. In Source Files, select your transaction exports. Check recognized rows, skipped records and fees against the originals. Add other accounts before deciding where transfers went.
3. Enter verified holdings for the review date. Record an unknown balance as unknown, not zero. Leave unsupported conclusions open for research.
4. Add only the evidence you need. References point to files; they do not include the documents. Keep the drive mounted while reviewing referenced files. A change of drive letter or folder name can break a reference.
5. Check Results. Skip online price refresh; enter a known quote manually or leave the estimate unavailable. Avoid external links while disconnected.
6. Preview the packet. If questions remain, review them and acknowledge draft output. Generate the packet locally. Open README_FIRST.md and PACKET_STATUS.md and compare the manifest with the preview before sharing.

## 4. Back up and close

Use Privacy Mode to locate local data. The login does not encrypt your files. Imported copies, saves, exports, account data, temporary files and browser history may remain on the computer. Keep sensitive files outside synced folders, including after reconnecting.

Quit the launcher before backing up working data. Copy the full packet and necessary backups to protected removable media. Verify the copied files reopen before safely ejecting the drive. A packet is not a complete backup of your case. Keep original evidence separately, including anything listed only by reference.
