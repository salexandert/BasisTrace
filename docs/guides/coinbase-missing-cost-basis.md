---
title: Coinbase Missing Cost Basis Troubleshooting
description: Troubleshoot missing Coinbase crypto cost basis by checking import warnings, Convert rows, Coinbase Pro history, transfers, rewards, and manual wallet activity in BasisTrace.
---

# Coinbase Missing Cost Basis Troubleshooting

[Back to the overview](https://basistrace.app/coinbase-gdax-missing-basis/)

Missing Coinbase basis usually means the sale exists, but the earlier acquisition is incomplete, skipped, or classified in a way that needs review. BasisTrace helps surface that gap so you can collect the missing records instead of guessing.

![BasisTrace Import and Manage Data page](https://raw.githubusercontent.com/salexandert/BasisTrace/main/docs/assets/screenshots/gainz-import-manage-data.jpg)

## Common Causes

- The Coinbase CSV does not cover the full account history.
- Older Coinbase Pro or GDAX fills are in a separate export.
- Convert rows were exported differently than buys and sells.
- Crypto was transferred in from another wallet or exchange before it was sold.
- Rewards, income, staking, gifts, or airdrops need supporting records.
- Sends, receives, swaps, or losses were skipped or imported with unsupported columns.
- Coinbase changed a column name and the importer needs column mapping.

## How To Troubleshoot In BasisTrace

1. Import all available Coinbase, Coinbase Pro, GDAX, and related exchange files.
2. Review **Import** for warnings, skipped rows, data sources, and possible overlapping source files.
3. If automatic detection cannot find the needed fields, use the column mapper to select the header row and map date, type, asset, quantity, and USD value columns.
4. Confirm Coinbase Convert rows appear as both the disposed asset and the acquired asset.
5. Return to **Dashboard** and follow the highlighted current stage.
6. Declare current holdings in **Reconcile** and review whether the calculated balance matches what you actually hold.
7. Let BasisTrace apply automatic FIFO basis links when matching acquisitions are available; use Auto Link only when you need to recalculate or compare another method.
8. Use **Portfolio Review** for deeper asset-level inspection after the dashboard points to a specific issue.
9. Add manual transactions only when you have source records that support the entry.

![BasisTrace Current Holdings question](https://raw.githubusercontent.com/salexandert/BasisTrace/main/docs/assets/screenshots/gainz-holdings-accounting.jpg)

## What Not To Do

Do not invent basis just to make a warning disappear. Do not ignore skipped rows. Do not treat a transfer as taxable or non-taxable without supporting facts. BasisTrace can organize the records and expose the gap, but a qualified tax professional should decide the filing treatment.

## Related Guides

- [Coinbase crypto tax CSV import guide](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/coinbase-crypto-tax-csv.md)
- [Coinbase Convert crypto tax guide](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/coinbase-convert-crypto-tax.md)
- [What to give your CPA checklist](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/crypto-cpa-checklist.md)
- [Current crypto holdings reconciliation](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/current-holdings-reconciliation.md)
