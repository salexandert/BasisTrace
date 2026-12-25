---
title: Download BasisTrace
description: Download the latest private offline Windows or macOS build of BasisTrace, a crypto tax audit packet and cost-basis reconciliation tool.
schema_type: SoftwareApplication
---

# Download BasisTrace

BasisTrace was previously called Gainz. The stable and pilot ZIPs still use that name. [Compare the releases and read the import advisories](https://basistrace.app/download/) before choosing a package.

<section class="download-panel">
  <div>
    <h2>Latest Windows Build</h2>
    <p>Extract the ZIP and double-click the application in the extracted folder.</p>
    <div class="button-row">
      <a class="button" href="{{ site.download_url }}">Download BasisTrace for Windows</a>
      <a class="button-secondary" href="{{ site.checksum_url }}">Download SHA-256 checksum</a>
    </div>
  </div>
  <aside class="download-meta" aria-label="Download details">
    <div><span>Version</span><strong>{{ site.version }}</strong></div>
    <div><span>Platform</span><strong>Windows</strong></div>
    <div><span>Data model</span><strong>Offline/private</strong></div>
    <div><span>Price</span><strong>Free, donations optional</strong></div>
  </aside>
</section>

<section class="download-panel">
  <div>
    <h2>Latest macOS Build</h2>
    <p>Extract the ZIP and open the included macOS app bundle.</p>
    <div class="button-row">
      <a class="button" href="{{ site.macos_download_url }}">Download BasisTrace for macOS</a>
      <a class="button-secondary" href="{{ site.macos_checksum_url }}">Download SHA-256 checksum</a>
    </div>
  </div>
  <aside class="download-meta" aria-label="macOS download details">
    <div><span>Version</span><strong>{{ site.version }}</strong></div>
    <div><span>Platform</span><strong>macOS</strong></div>
    <div><span>Data model</span><strong>Offline/private</strong></div>
    <div><span>Price</span><strong>Free, donations optional</strong></div>
  </aside>
</section>

## Before You Run It

Windows may show a SmartScreen warning and macOS may show an operating-system trust prompt. Only download BasisTrace from `basistrace.app` or the official GitHub repository, then verify the published checksum. See [Windows SmartScreen Warning For BasisTrace]({{ '/guides/windows-smartscreen/' | relative_url }}) before continuing through a Windows warning.

BasisTrace runs on your machine without requiring a hosted account, exchange API sync, wallet sync, or transaction-history upload. Imported CSVs, saves, exports, and audit packets stay local unless you choose to share them.

## First Run On Windows

1. Extract the BasisTrace ZIP for Windows.
2. Double-click the application in the extracted folder.
3. Keep the launcher window open while using BasisTrace.
4. Use the launcher’s open button to open BasisTrace in your browser.
5. On first run, create a local admin account in the browser.

The launcher displays a local address. You can also copy that address into your browser.

![BasisTrace home after first run]({{ '/assets/screenshots/gainz-home.jpg' | relative_url }})
{: .screenshot-frame }

If you forget the local password, use **Reset Password** in the launcher. BasisTrace returns to local account setup so you can choose a new username and password; it does not create a temporary password or remove transaction data. See [Reset Your Local BasisTrace Login]({{ '/guides/local-password-reset/' | relative_url }}).

## First Run On macOS

1. Extract the BasisTrace ZIP for macOS.
2. Open the extracted app bundle.
3. Keep the launcher window open while using BasisTrace.
4. Use the launcher’s open button to open BasisTrace in your browser.
5. On first run, create a local admin account in the browser.

If you forget the local password, use **Reset Password** in the launcher. BasisTrace returns to local account setup so you can choose a new username and password without removing transaction data.

## Verify The Download

The release includes SHA-256 checksum files. Advanced users can verify the Windows zip in PowerShell:

```powershell
Get-FileHash .\Gainz-Windows.zip -Algorithm SHA256
```

Compare the hash with `Gainz-Windows.zip.sha256`.

Advanced users can verify the macOS zip in Terminal:

```bash
shasum -a 256 Gainz-macOS.zip
```

Compare the hash with `Gainz-macOS.zip.sha256`.

## Important

BasisTrace is documentation support for crypto tax review. It is not tax, legal, or financial advice. Review outputs with a qualified tax professional before filing.
