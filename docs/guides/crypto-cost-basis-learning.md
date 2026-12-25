---
title: Crypto Cost Basis Learning Path
description: Learn what crypto cost basis is, why missing basis happens, and how BasisTrace helps organize records for review without replacing professional tax advice.
---

# Crypto Cost Basis Learning Path

[Back to the overview](https://basistrace.app/guides/)

Cost basis is the record of what you paid to acquire crypto, including supported acquisition costs. When crypto is sold, exchanged, or otherwise disposed of, basis is compared with proceeds to calculate a gain or loss.

BasisTrace does not decide your filing position. It helps organize the records behind the question: **can every reported sale be explained by earlier acquisition records and current holdings?**

<div class="note-box">
This page is educational. It is not tax, legal, or financial advice. Review BasisTrace outputs with a qualified tax professional before filing.
</div>

## The Basic Idea

For a simple buy and sell:

```text
proceeds - cost basis = gain or loss
```

Crypto gets harder because a single asset can move through exchanges, wallets, conversions, rewards, transfers, gifts, and old accounts. A sale may be visible in one CSV while the original acquisition lives somewhere else.

## Learn The Concepts First

Good external learning resources help users understand why BasisTrace asks for complete CSVs, current holdings, and supporting notes.

- [Gordon Law Group's crypto cost basis guide](https://gordonlaw.com/learn/crypto-cost-basis/) is a plain-language overview of cost basis, proceeds, common methods, missing basis, and audit documentation issues.
- [IRS virtual currency transaction FAQs](https://www.irs.gov/individuals/international-taxpayers/frequently-asked-questions-on-virtual-currency-transactions) explain that virtual currency is treated as property, that gain or loss is based on adjusted basis versus amount received, and that records must support positions taken on returns.

## A Practical Workflow

<ol class="process-list">
  <li><strong>Collect every source file.</strong> Export CSVs from each exchange, app, wallet tool, and prior platform that touched the assets being reviewed.</li>
  <li><strong>Import and inspect warnings.</strong> Load files in BasisTrace and resolve skipped rows, unsupported conversions, or changed column names before relying on reports.</li>
  <li><strong>Follow the Dashboard next action.</strong> BasisTrace surfaces the highest-priority review group instead of making you guess which page to open.</li>
  <li><strong>Reconcile current holdings.</strong> Declare what is actually held today and compare it to what imported buys and sells imply should remain.</li>
  <li><strong>Link sells to earlier acquisitions when needed.</strong> Use FIFO auto-link or a reviewed method after BasisTrace says sales still need basis support.</li>
  <li><strong>Explain the gaps.</strong> For differences, look for missing sales, sends, losses, transfers, gifts, income, rewards, or manually documented transactions.</li>
  <li><strong>Package evidence for review.</strong> Export the audit packet with source files, Form 8949-style rows, totals, import warnings, holdings reconciliation, and methodology notes.</li>
</ol>

## How BasisTrace Fits

BasisTrace is built for the middle of the workflow: turning raw transaction files into reviewable evidence.

<div class="grid">
  <div class="card">
    <h3>Basis Linking</h3>
    <p>BasisTrace links taxable sale quantities to earlier buy lots so cost basis can be inspected instead of guessed.</p>
  </div>
  <div class="card">
    <h3>Holdings Reconciliation</h3>
    <p>BasisTrace compares declared holdings with calculated holdings so missing activity becomes visible.</p>
  </div>
  <div class="card">
    <h3>Audit Packet</h3>
    <p>BasisTrace packages exports, warnings, source manifests, hashes, and methodology notes for review.</p>
  </div>
</div>

If a known source record is missing from a CSV, use **Import** to add supported manual transactions in a batch. Blank rows are ignored, and the batch is saved as one revision so the change can be reviewed later.

![BasisTrace manual transaction batch entry table](https://raw.githubusercontent.com/salexandert/BasisTrace/main/docs/assets/screenshots/gainz-manual-batch-entry.jpg)

## Common Reasons Basis Is Missing

- The sale is imported, but the original buy was on another exchange.
- A transfer-in was really a prior acquisition that needs source records.
- A Coinbase Convert, swap, reward, gift, airdrop, staking deposit, or income event needs separate review.
- An old platform, wallet, or CSV export is missing.
- A row was skipped because a platform changed its column names.
- Current holdings do not match imported buys and sells, which means the transaction story is incomplete.

## What To Avoid

Do not enter numbers just to make warnings disappear. Manual transactions should be backed by source records, written notes, or professional review. A clean-looking report is only useful if the evidence behind it is explainable later.

## Next Steps In BasisTrace

- [Download BasisTrace](https://basistrace.app/download/)
- [Use the walkthrough from import to audit packet](https://basistrace.app/user-walkthrough/)
- [How BasisTrace calculates basis](https://github.com/salexandert/BasisTrace/blob/main/docs/how-gainz-calculates-basis.md)
- [What to give your CPA](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/crypto-cpa-checklist.md)
