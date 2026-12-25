---
title: Legacy GDAX / Coinbase Pro CSV Recovery & Wallet Migration Guide
description: Step-by-step walkthrough using invented examples to reconcile an older GDAX or Coinbase Pro export with a wallet migration, check duplicates, and separate missing basis from zero basis.
---

# Legacy GDAX / Coinbase Pro Export & Wallet Migration Guide

[Back to the overview](https://basistrace.app/guides/)

Many multi-year crypto holders bought coins on legacy **GDAX** or **Coinbase Pro**, migrated to **Coinbase**, and later moved assets to a hardware wallet such as **Ledger**. Because each export covers only its own window, a clean 2024 Coinbase CSV can still show unlinked sales or dozens of unexplained transfers.

> **Try it first:** [Walk through a synthetic Coinbase + Ledger transfer match in the zero-install browser demo](https://basistrace.app/demo/).

## Synthetic Example Scenario

Suppose a fictional taxpayer has three exports:
1. `gdax_fills_2018_synthetic.csv` — 2 buys totaling `0.60 BTC` (`0.30 BTC` at 10:01:00 UTC and `0.30 BTC` at 10:01:37 UTC).
2. `coinbase_2024_synthetic.csv` — 1 outgoing withdrawal of `0.45 BTC` on `2024-03-14` and 1 sale of `0.12 BTC` on `2024-06-18`.
3. `ledger_2024_synthetic.csv` — starts on `2024-01-10`, showing an incoming receive of `0.44985 BTC` on `2024-03-14` (after a `0.00015 BTC` network fee).

## Step-by-Step Walkthrough (6 Steps)

1. **Collect all files together (or use Choose folder).** Add the GDAX, Coinbase, and Ledger CSVs before answering any movement questions. BasisTrace checks date coverage across all files first.
2. **Verify near-identical fills are NOT dropped as duplicates.** The two `0.30 BTC` GDAX fills 37 seconds apart have distinct trade IDs and remain two separate buy lots — BasisTrace never skips distinct trades based on similar amounts. Exact duplicate file copies in a folder batch are flagged separately and never double-imported.
3. **Inspect the Custody & Transfer Map.** BasisTrace pairs the `0.45 BTC` Coinbase withdrawal and `0.44985 BTC` Ledger receive as a **possible match** (clue, not proof). Confirm the match only if you recognize both accounts.
4. **Watch for coverage gap callouts.** Because `ledger_2024_synthetic.csv` starts in January 2024, BasisTrace explicitly tells you it cannot establish pre-2024 acquisition history — pointing you back to legacy GDAX/Coinbase Pro statements instead of guessing.
5. **Keep missing cost basis separate from `$0` basis.** If a `0.12 BTC` sale still lacks an earlier purchase record after importing all available files, mark each lot-specific checklist lead (`Found`, `Not available`, or `Ask my CPA`). BasisTrace never silently sets missing basis to `$0` — a conservative `$0`-basis treatment is available only after explicit professional direction.
6. **Export a draft packet for your CPA.** The one-page `README_FIRST.md` cover lists only the remaining open questions, linked directly to source rows and copied vs. reference-only evidence.

## Related Guides

- [Coinbase missing cost basis troubleshooting](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/coinbase-missing-cost-basis.md)
- [Current holdings reconciliation](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/current-holdings-reconciliation.md)
- [CPA & Enrolled Agent intake checklist](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/crypto-cpa-checklist.md)
