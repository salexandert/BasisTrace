---
title: Crypto Tax Reconciliation Guides
description: Choose your path, search BasisTrace crypto tax reconciliation guides or paste an error message, and find paired overviews and step-by-step walkthroughs.
---

# Crypto Tax Reconciliation Guides — Guides Hub

Start with your immediate problem below, or search the full library. Reading time and step counts reflect the length of each guide — they do not predict how long your own reconciliation will take.

## 1. Choose your path

<table class="path-table">
  <thead>
    <tr>
      <th>What do you need help with?</th>
      <th>Next action</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>I haven't installed the app yet.</td>
      <td>
        <a href="{{ '/download/' | relative_url }}"><strong>Download the app</strong></a>.
        On Windows, see <a href="{{ '/guides/windows-smartscreen/' | relative_url }}"><strong>Why am I seeing a SmartScreen warning?</strong></a> right beside the Windows download.
      </td>
    </tr>
    <tr>
      <td>I want to see what I'll get before importing anything.</td>
      <td>
        <a href="{{ '/guides/sample-crypto-audit-packet/' | relative_url }}"><strong>Explore the sample packet</strong></a> to see what a CPA receives using fictional records, or <a href="{{ '/demo/' | relative_url }}"><strong>try the zero-install browser demo</strong></a>.
      </td>
    </tr>
    <tr>
      <td>I imported my files and something looks wrong.</td>
      <td>
        Open <a href="{{ '/guides/coinbase-missing-cost-basis/' | relative_url }}"><strong>Missing cost basis</strong></a> if a sale has no purchase history, or <a href="{{ '/guides/current-holdings-reconciliation/' | relative_url }}"><strong>Wrong holdings</strong></a> if your balance doesn't match.
      </td>
    </tr>
  </tbody>
</table>

## 2. How the workflow fits together

**Import → Reconcile → Export a draft packet.** BasisTrace separates readable CSV rows from ownership and cost-basis questions so you can gather missing records before handing a clean draft to your CPA.

<figure>
  <img class="screenshot-frame" src="{{ '/assets/screenshots/gainz-export-audit-readiness.jpg' | relative_url }}" alt="BasisTrace Reports and Export screen showing readiness status, unlinked sales, and holdings review">
  <figcaption><strong>Not ready means there are questions to review. It doesn't mean your import failed.</strong> (Shown: Pilot 0.2.52.)</figcaption>
</figure>

1. **Unlinked sales:** <a href="{{ '/guides/coinbase-missing-cost-basis/' | relative_url }}">Find the sale and check which acquisition records are missing.</a>
2. **Holdings needed:** <a href="{{ '/guides/current-holdings-reconciliation/' | relative_url }}">Enter a verified balance or record that it is unknown where supported. Don't substitute zero.</a>
3. **Readiness review:** <a href="{{ '/guides/crypto-form-8949-audit-packet/' | relative_url }}">Check which questions remain open before sharing a draft.</a>

## 3. Find a guide by topic or error

<section class="guide-search-panel" aria-label="Search guides locally">
  <label for="guide-search-input"><strong>Search guides or paste an error message</strong></label>
  <input id="guide-search-input" class="guide-search-input" type="search" autocomplete="off" spellcheck="false" placeholder="e.g. unlinked sales, clean preview, GDAX, Cash App withdrawal, SmartScreen...">
  <p style="margin:.45rem 0 0;color:var(--muted);font-size:.9rem;">Runs locally in your browser — search text is never added to URLs, analytics, or network requests. <strong>Do not paste personal records, balances, or wallet addresses.</strong></p>
  <div class="filter-row" role="group" aria-label="Filter guides by topic">
    <button type="button" class="filter-chip" data-guide-filter="setup" aria-pressed="false">Setup</button>
    <button type="button" class="filter-chip" data-guide-filter="coinbase" aria-pressed="false">Coinbase</button>
    <button type="button" class="filter-chip" data-guide-filter="cashapp" aria-pressed="false">Cash App</button>
    <button type="button" class="filter-chip" data-guide-filter="cpa" aria-pressed="false">CPA handoff</button>
    <button type="button" class="filter-chip" data-guide-filter="privacy" aria-pressed="false">Privacy</button>
    <button type="button" class="button-secondary" id="guide-clear-filters" hidden style="min-height:auto;padding:.35rem .7rem;">Clear filters</button>
  </div>
  <p id="guide-search-count" role="status" style="margin:.6rem 0 0;font-weight:600;"></p>
  <p id="guide-no-results" hidden style="margin:.5rem 0 0;">No guides matched that query. <a href="{{ '/start-here/#get-help' | relative_url }}">Open Get help</a> for local diagnostics and safe troubleshooting.</p>
</section>

## 4. Guides directory (paired overviews and walkthroughs)

<div id="guide-directory">
  <div class="paired-guide" data-guide-item data-categories="cashapp" data-keywords="cash app bitcoin csv withdrawal flagged row 955 buy sell fiat">
    <h3>Cash App Bitcoin CSV <span class="effort-tag">4 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/cash-app-bitcoin-tax-csv/' | relative_url }}">What the Cash App Bitcoin export contains</a></p>
    <p>Step-by-step: <a href="https://github.com/salexandert/BasisTrace/wiki/Using-BasisTrace-From-Import-To-Audit-Packet#3-import-transaction-files" rel="noopener noreferrer">Check a flagged withdrawal against the original CSV (GitHub Wiki, 9 steps)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="coinbase" data-keywords="coinbase gdax coinbase pro missing cost basis unlinked sales zero basis fills">
    <h3>Coinbase / GDAX missing cost basis <span class="effort-tag">5 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/coinbase-missing-cost-basis/' | relative_url }}">Why purchase history may be missing</a></p>
    <p>Step-by-step: <a href="{{ '/guides/gdax-wallet-migration-recovery/' | relative_url }}">Compare Coinbase activity with older GDAX fills and wallet migrations (6 steps)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="coinbase" data-keywords="coinbase csv import raw dual leg send receive convert warning clean preview hundreds of questions">
    <h3>Coinbase CSV &amp; Convert imports <span class="effort-tag">4 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/coinbase-crypto-tax-csv/' | relative_url }}">How BasisTrace reads Coinbase CSV rows</a> &middot; <a href="{{ '/guides/coinbase-convert-crypto-tax/' | relative_url }}">How Coinbase Convert splits into legs</a></p>
    <p>Step-by-step: <a href="https://github.com/salexandert/BasisTrace/wiki/Using-BasisTrace-From-Import-To-Audit-Packet#6-review-import-warnings-and-source-issues" rel="noopener noreferrer">Review movement questions without guessing ownership (GitHub Wiki)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="cpa" data-keywords="wrong holdings current holdings balance mismatch unknown balance zero balance reconciliation">
    <h3>Current holdings reconciliation <span class="effort-tag">4 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/current-holdings-reconciliation/' | relative_url }}">Why declared holdings may differ from imported trades (and how unknown stays blank)</a></p>
    <p>Step-by-step: <a href="https://github.com/salexandert/BasisTrace/wiki/Using-BasisTrace-From-Import-To-Audit-Packet#5-follow-next-action-and-declare-holdings" rel="noopener noreferrer">Enter a dated balance or record unknown holdings (GitHub Wiki)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="cpa" data-keywords="taxes paid match my return did I pay the right tax IRS transcript 1099-DA looks good when do I need a CPA FIFO lot drift">
    <h3>Filed-return mismatches &amp; verifying taxes paid <span class="effort-tag">4 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/filed-return-mismatch-troubleshooting/' | relative_url }}">Why BasisTrace can disagree with a prior filing, Schedule D vs. Form 1040, and when things look consistent (still verify with a CPA)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="cpa" data-keywords="form 8949 audit packet cpa checklist draft packet readiness review not ready sample packet">
    <h3>CPA audit packet &amp; intake checklist <span class="effort-tag">5 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/crypto-form-8949-audit-packet/' | relative_url }}">What goes into a BasisTrace Form 8949 audit packet</a> &middot; <a href="{{ '/guides/sample-crypto-audit-packet/' | relative_url }}">Explore the synthetic sample packet</a></p>
    <p>Practitioner kit: <a href="{{ '/guides/crypto-cpa-checklist/' | relative_url }}">Co-brandable January CPA checklist (what to gather and what not to send)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="setup" data-keywords="windows smartscreen warning install download checksum sha256 password reset login">
    <h3>Installation, Windows SmartScreen &amp; local login <span class="effort-tag">3 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/windows-smartscreen/' | relative_url }}">Why Windows may show a SmartScreen warning</a> &middot; <a href="{{ '/guides/local-password-reset/' | relative_url }}">Reset your local BasisTrace login</a></p>
    <p>Step-by-step: <a href="{{ '/download/' | relative_url }}">Choose your release, verify SHA-256, and run locally (5 steps)</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="privacy setup" data-keywords="offline privacy local crypto tax software network transparency onedrive icloud dropbox synced folders usb removable media air gap disconnected">
    <h3>Offline privacy, removable media &amp; local data handling <span class="effort-tag">5 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/offline-privacy-and-network-transparency/' | relative_url }}">What stays on your computer and how synced folders affect privacy</a> &middot; <a href="{{ '/guides/fully-offline-removable-media/' | relative_url }}">Run fully offline with removable media (5 steps)</a></p>
    <p>Comparison: <a href="{{ '/guides/local-crypto-tax-software/' | relative_url }}">Where BasisTrace fits before or alongside hosted tax apps</a></p>
  </div>

  <div class="paired-guide" data-guide-item data-categories="cpa setup" data-keywords="cost basis learning fifo proceeds source record integrity clean preview hundreds of questions tax milestones extension">
    <h3>Cost basis concepts, source integrity &amp; tax milestones <span class="effort-tag">6 min read</span></h3>
    <p>Overview: <a href="{{ '/guides/crypto-cost-basis-learning/' | relative_url }}">Crypto cost basis learning path</a> &middot; <a href="{{ '/how-gainz-calculates-basis/' | relative_url }}">How BasisTrace calculates basis</a></p>
    <p>Reference: <a href="{{ '/guides/source-record-integrity/' | relative_url }}">Source record integrity</a> &middot; <a href="{{ '/guides/crypto-tax-milestones/' | relative_url }}">Tax milestones &amp; prep calendar</a></p>
  </div>
</div>

<script defer src="{{ '/assets/guides-search.js' | relative_url }}"></script>
