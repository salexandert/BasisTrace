---
title: Download BasisTrace
description: Download BasisTrace (formerly Gainz), private offline crypto tax reconciliation software for Windows and macOS, with release chooser, SHA-256 verification, and stable advisories.
schema_type: SoftwareApplication
---

# Download BasisTrace

**Private, offline crypto tax reconciliation.** Trace missing cost basis, reconcile uncertain transactions, and prepare an evidence-backed packet for your CPA.

BasisTrace was previously called **Gainz**. Published stable (`0.2.51`) and pilot (`0.2.52`) packages keep their original `Gainz-*.zip` filenames and SHA-256 checksums so historical links remain verifiable. New BasisTrace builds will also ship as signed Windows installers/ZIPs and signed, notarized macOS DMGs/ZIPs with checksums directly from `basistrace.app`.

<p class="note-box">
  Want to see how BasisTrace works before installing anything? <a href="{{ '/demo/' | relative_url }}"><strong>Try the zero-install browser demo (synthetic data only)</strong></a> or <a href="{{ '/guides/sample-crypto-audit-packet/' | relative_url }}"><strong>explore the sample CPA packet</strong></a>.
</p>

## Choose a release

<div class="release-chooser" role="group" aria-label="Select BasisTrace release">
  <button type="button" class="release-tab" id="release-pilot-btn" data-release="pilot" aria-pressed="true">
    CPA Pilot {{ site.pilot_version }} (Recommended for new reviews)
  </button>
  <button type="button" class="release-tab" id="release-stable-btn" data-release="stable" aria-pressed="false">
    Stable {{ site.stable_version }} (Prior release)
  </button>
</div>

<div class="advisory-box" id="stable-advisory">
  <strong>Important advisory for Stable 0.2.51 (Cash App &amp; transfer handling):</strong>
  Stable <code>0.2.51</code> had previously reproduced defects in certain Cash App Bitcoin rows and transfer classifications that are fixed in Pilot <code>0.2.52</code>.
  <strong>Do not silently upgrade existing work:</strong>
  <ol>
    <li>Make a backup copy of your existing local <code>saves/</code> folder before trying a newer release.</li>
    <li>Test Pilot <code>0.2.52</code> in a fresh folder with copies of your CSVs and compare transaction counts, fees, and draft packet totals against your prior save.</li>
    <li>Existing pilot saves open cleanly in BasisTrace without changing storage identifiers or requiring re-import.</li>
  </ol>
</div>

<section class="download-panel" id="windows-download-panel">
  <div>
    <h2>Windows (<span class="js-release-label">Pilot {{ site.pilot_version }}</span>)</h2>
    <p>Extract <code class="js-win-zip">BasisTrace-Windows.zip</code> and double-click the desktop application in the extracted folder.</p>
    <div class="button-row">
      <a class="button" id="win-download-link" href="{{ site.download_url }}">Download Windows ZIP (<span class="js-release-version">{{ site.pilot_version }}</span>)</a>
      <a class="button-secondary" id="win-checksum-link" href="{{ site.checksum_url }}">SHA-256 checksum</a>
      <a class="button-secondary" href="{{ '/guides/windows-smartscreen/' | relative_url }}">Why am I seeing a SmartScreen warning?</a>
    </div>
  </div>
  <aside class="download-meta" aria-label="Windows download details">
    <div><span>Selected release</span><strong class="js-release-label">Pilot {{ site.pilot_version }}</strong></div>
    <div><span>Package filename</span><strong class="js-win-zip">BasisTrace-Windows.zip</strong></div>
    <div><span>Data model</span><strong>100% offline / local</strong></div>
    <div><span>Price</span><strong>Free, donations optional</strong></div>
  </aside>
</section>

<section class="download-panel" id="macos-download-panel">
  <div>
    <h2>macOS (<span class="js-release-label">Pilot {{ site.pilot_version }}</span>)</h2>
    <p>Extract <code class="js-mac-zip">BasisTrace-macOS.zip</code> and open the included macOS app bundle.</p>
    <div class="button-row">
      <a class="button" id="mac-download-link" href="{{ site.macos_download_url }}">Download macOS ZIP (<span class="js-release-version">{{ site.pilot_version }}</span>)</a>
      <a class="button-secondary" id="mac-checksum-link" href="{{ site.macos_checksum_url }}">SHA-256 checksum</a>
    </div>
  </div>
  <aside class="download-meta" aria-label="macOS download details">
    <div><span>Selected release</span><strong class="js-release-label">Pilot {{ site.pilot_version }}</strong></div>
    <div><span>Package filename</span><strong class="js-mac-zip">BasisTrace-macOS.zip</strong></div>
    <div><span>Data model</span><strong>100% offline / local</strong></div>
    <div><span>Price</span><strong>Free, donations optional</strong></div>
  </aside>
</section>

## Direct links for both releases (works without JavaScript)

- **Pilot `{{ site.pilot_version }}` (`pilot-v{{ site.pilot_version }}`):** [Windows ZIP]({{ site.download_url }}) ([SHA-256]({{ site.checksum_url }})) | [macOS ZIP]({{ site.macos_download_url }}) ([SHA-256]({{ site.macos_checksum_url }}))
- **Stable `{{ site.stable_version }}` (`v{{ site.stable_version }}`):** [Windows ZIP]({{ site.stable_download_url }}) ([SHA-256]({{ site.stable_checksum_url }})) | [macOS ZIP]({{ site.stable_macos_download_url }}) ([SHA-256]({{ site.stable_macos_checksum_url }}))

## Verify your selected download (<span class="js-release-label">Pilot {{ site.pilot_version }}</span>)

Verify the downloaded archive before running it. Only download BasisTrace from `basistrace.app` or the official `salexandert/BasisTrace` repository.

**Windows (PowerShell):**

```powershell
Get-FileHash .\BasisTrace-Windows.zip -Algorithm SHA256
```
{: #win-verify-cmd }

Compare the hash with `<span class="js-win-zip">BasisTrace-Windows.zip</span>.sha256` from release `<span class="js-release-tag">pilot-v{{ site.pilot_version }}</span>`.

**macOS (Terminal):**

```bash
shasum -a 256 BasisTrace-macOS.zip
```
{: #mac-verify-cmd }

Compare the hash with `<span class="js-mac-zip">BasisTrace-macOS.zip</span>.sha256` from release `<span class="js-release-tag">pilot-v{{ site.pilot_version }}</span>`.

## First-run walkthrough (<span class="js-release-label">Pilot {{ site.pilot_version }}</span>)

1. Extract `<span class="js-win-zip">BasisTrace-Windows.zip</span>` (or `<span class="js-mac-zip">BasisTrace-macOS.zip</span>` on macOS) into a local folder.
2. Double-click the application to start the local launcher window. Keep the launcher open while working.
3. Open BasisTrace in Chrome or your default browser at `http://127.0.0.1:5000` and create your local password.
4. Import your exchange and wallet CSVs (individually or via **Choose folder**) before answering movement questions.
5. Need a full walkthrough? See [Using BasisTrace from import to audit packet]({{ '/user-walkthrough/' | relative_url }}) or [Reset your local login]({{ '/guides/local-password-reset/' | relative_url }}).

<script>
(() => {
  const releases = {
    pilot: {
      label: "Pilot {{ site.pilot_version }}",
      version: "{{ site.pilot_version }}",
      tag: "pilot-v{{ site.pilot_version }}",
      winUrl: "{{ site.download_url }}",
      winChecksum: "{{ site.checksum_url }}",
      winZip: "BasisTrace-Windows.zip",
      macUrl: "{{ site.macos_download_url }}",
      macChecksum: "{{ site.macos_checksum_url }}",
      macZip: "BasisTrace-macOS.zip"
    },
    stable: {
      label: "Stable {{ site.stable_version }}",
      version: "{{ site.stable_version }}",
      tag: "v{{ site.stable_version }}",
      winUrl: "{{ site.stable_download_url }}",
      winChecksum: "{{ site.stable_checksum_url }}",
      winZip: "BasisTrace-Windows.zip",
      macUrl: "{{ site.stable_macos_download_url }}",
      macChecksum: "{{ site.stable_macos_checksum_url }}",
      macZip: "BasisTrace-macOS.zip"
    }
  };
  function selectRelease(key) {
    const r = releases[key] || releases.pilot;
    document.querySelectorAll(".release-tab").forEach(btn => {
      btn.setAttribute("aria-pressed", String(btn.dataset.release === key));
    });
    document.querySelectorAll(".js-release-label").forEach(el => { el.textContent = r.label; });
    document.querySelectorAll(".js-release-version").forEach(el => { el.textContent = r.version; });
    document.querySelectorAll(".js-release-tag").forEach(el => { el.textContent = r.tag; });
    document.querySelectorAll(".js-win-zip").forEach(el => { el.textContent = r.winZip; });
    document.querySelectorAll(".js-mac-zip").forEach(el => { el.textContent = r.macZip; });
    document.getElementById("win-download-link").href = r.winUrl;
    document.getElementById("win-checksum-link").href = r.winChecksum;
    document.getElementById("mac-download-link").href = r.macUrl;
    document.getElementById("mac-checksum-link").href = r.macChecksum;
  }
  document.querySelectorAll(".release-tab").forEach(btn => {
    btn.addEventListener("click", () => selectRelease(btn.dataset.release));
  });
})();
</script>

## Important

BasisTrace is documentation support for crypto tax review. It is not tax, legal, or financial advice. Review outputs with a qualified tax professional before filing.
