---
title: BasisTrace.app — Private, offline crypto tax reconciliation
description: Bring your CPA a list of open questions, not a pile of CSVs. Private, offline crypto tax reconciliation for GDAX, Coinbase Pro, Cash App, and wallet records.
schema_type: SoftwareApplication
---

<section class="hero">
  <div>
    <p class="eyebrow">Private, offline crypto tax reconciliation</p>
    <h1>BasisTrace</h1>
    <p><strong>Bring your CPA a list of open questions, not a pile of CSVs.</strong> Trace missing cost basis, reconcile uncertain GDAX, Coinbase Pro, Cash App, and wallet transfers locally, and prepare an evidence-backed draft packet without uploading your financial history.</p>
    <div class="button-row">
      <a class="button" href="{{ '/demo/' | relative_url }}">Try the browser demo (synthetic data)</a>
      <a class="button-secondary" href="{{ '/download/' | relative_url }}">Download BasisTrace</a>
      <a class="button-secondary" href="{{ '/start-here/' | relative_url }}">Start Here</a>
    </div>
  </div>
  <aside class="hero-visual" aria-label="BasisTrace trust summary">
    <img src="{{ '/assets/gainz_logo.png' | relative_url }}" alt="BasisTrace logo">
    <div class="metric-list">
      <div class="metric"><span>Runs</span><strong>Offline on your computer</strong></div>
      <div class="metric"><span>Handles</span><strong>GDAX, Coinbase, Cash App, Ledger, CSV</strong></div>
      <div class="metric"><span>Outputs</span><strong>One-page CPA cover, 8949, audit packet</strong></div>
      <div class="metric"><span>Browser demo</span><strong>Fictional data only, zero upload</strong></div>
    </div>
  </aside>
</section>

<section class="section-band">
  <h2>Before and After: A Synthetic Case</h2>
  <p class="section-intro">A finished packet hides the work that made it useful. Here is how one fictional record set moves from messy CSVs to one clear CPA question.</p>
  <ol class="process-list">
    <li><strong>Raw import (readable, not finished):</strong> Imported a Coinbase CSV with 400 rows (0 parsing problems) and 120 outgoing withdrawals. BasisTrace separates readable rows from unresolved ownership — no withdrawal is guessed as a sale.</li>
    <li><strong>Candidate transfer discovered:</strong> Adding a Ledger wallet export surfaces a possible matching receive of 0.45 BTC on the same day. BasisTrace flags it as a clue, not proof, and notes that the wallet export starts after earlier withdrawals.</li>
    <li><strong>User confirms what is known:</strong> You confirm the 0.45 BTC transfer after checking your wallet statement, reducing the open list immediately with a reversible revision trail.</li>
    <li><strong>One unanswered CPA question remains:</strong> An older 0.12 BTC sale still lacks acquisition history. BasisTrace keeps the balance and basis honest (never substituting $0) and hands your CPA a one-page cover linking directly to source row 42 and the evidence checklist.</li>
  </ol>
  <p><a class="button" href="{{ '/demo/' | relative_url }}">Walk through this synthetic case in your browser</a></p>
</section>

<section class="section-band">
  <h2>Where BasisTrace Fits (Honest Comparison &amp; Limits)</h2>
  <p class="section-intro">BasisTrace works <strong>before or alongside</strong> hosted crypto tax software and professional review. It cannot reconstruct missing ownership from blockchain activity alone and does not file tax returns.</p>
  <div class="grid">
    <div class="card">
      <h3>Cloud crypto tax apps</h3>
      <p>Useful when all exchanges sync cleanly and you are comfortable uploading complete financial history to a hosted service.</p>
    </div>
    <div class="card">
      <h3>BasisTrace (local prep)</h3>
      <p>Built for messy multi-year CSVs (GDAX, Coinbase Pro, Cash App, wallets), missing cost basis, transfer mismatches, and CPA-ready audit trails — completely offline.</p>
    </div>
    <div class="card">
      <h3>CPA / Enrolled Agent</h3>
      <p>Makes filing judgments, applies tax law, and files your return using the one-page open-questions cover and source-linked workpapers BasisTrace prepares.</p>
    </div>
  </div>
</section>

<section class="section-band">
  <h2>Privacy Model &amp; Synced Folders</h2>
  <p class="section-intro">The interactive browser demo uses fictional records only. Real reconciliation runs locally on your machine at <code>127.0.0.1</code> — you choose what to export or share. Keep in mind that saving outputs inside OneDrive, iCloud, or Dropbox folders allows that cloud provider to sync those files.</p>
  <p><a class="button-secondary" href="{{ '/guides/offline-privacy-and-network-transparency/' | relative_url }}">Read the full offline privacy guide</a></p>
</section>

## Start With the Specific Problem You Are Solving

<ul class="guide-list">
  <li><a href="{{ '/guides/gdax-wallet-migration-recovery/' | relative_url }}">GDAX / Coinbase Pro CSV recovery &amp; wallet migration walkthrough</a></li>
  <li><a href="{{ '/guides/cash-app-bitcoin-tax-csv/' | relative_url }}">Cash App Bitcoin tax CSV exports &amp; flagged withdrawals</a></li>
  <li><a href="{{ '/guides/coinbase-missing-cost-basis/' | relative_url }}">Missing cost basis troubleshooting (missing vs. $0 basis)</a></li>
  <li><a href="{{ '/guides/current-holdings-reconciliation/' | relative_url }}">Wallet transfer mismatches &amp; unknown vs. zero holdings</a></li>
  <li><a href="{{ '/guides/crypto-cpa-checklist/' | relative_url }}">CPA &amp; Enrolled Agent intake checklist (what to gather and what not to send)</a></li>
  <li><a href="{{ '/guides/crypto-tax-milestones/' | relative_url }}">Tax milestones: estimated payments, extensions, and notice prep</a></li>
  <li><a href="{{ '/guides/' | relative_url }}">Search all guides or paste an error message</a></li>
</ul>

## Important Limit

BasisTrace.app is documentation support for crypto tax reconciliation. It is not tax, legal, or financial advice, and it does not file returns. Always review outputs with a qualified tax professional before filing.
