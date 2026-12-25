---
title: Crypto Tax Milestones & Reconciliation Prep Calendar — BasisTrace.app
description: Practical preparation milestones for estimated payments, spring filing and extensions, autumn extended filing, and notice responses — without sharing private financial data.
---

# Crypto Tax Milestones & Reconciliation Prep Calendar

[Back to the overview](https://basistrace.app/guides/)

Organizing exchange CSVs and wallet histories before deadlines reduces rushed guesses and avoids hand-editing spreadsheets under pressure. **Always verify exact federal and state filing dates with the IRS, your state tax authority, or a qualified tax professional for the applicable tax year.**

## 1. Winter / January intake (Start of filing season)

- Export full-year CSVs from every exchange, brokerage, and self-custody wallet before older portals retire or change formats.
- Take a dated year-end holdings snapshot for every asset (recording unknown balances as unknown, never zero).
- Share the [CPA & Enrolled Agent Intake Checklist](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/crypto-cpa-checklist.md) with your preparer and run a local BasisTrace import to identify missing periods early.

## 2. Spring filing & extension requests (Typically April)

- If historical exchange records (such as legacy GDAX or closed-account statements) have not arrived yet, do **not** guess `$0` basis just to finish faster.
- Generate a **DRAFT** BasisTrace packet showing the exact open questions and supported calculation scope so your CPA can help you evaluate whether an extension and estimated payment calculation make sense.
- Note: an extension to file is generally not an extension to pay tax owed — confirm payment rules with your tax professional.

## 3. Quarterly estimated payments (Spring, Summer, Autumn, Winter)

- Use local reconciliation snapshots during the year to keep transfer records matched while exchange statements and wallet addresses are still fresh in memory.
- Keep separate revisions in BasisTrace History so each quarterly snapshot remains reproducible.

## 4. Autumn extended filing (Typically October)

- Re-run **Choose folder** or add newly retrieved legacy statements so BasisTrace automatically refreshes the Custody & Transfer Map and candidate matches.
- Work through the lot-specific evidence checklist (`Found`, `Not available`, `Ask my CPA`) and export the updated CPA packet with `01_reports/revision_history.csv`.

## 5. Responding to a tax notice (Any time of year)

- Never upload notices or raw account transcripts to third-party sites. Use BasisTrace's **Tax Evidence** workflow locally (reference-only by default) to log notice dates and compare aggregate filed totals against lot-level Form 8949 detail.
- Hand your CPA or enrolled agent the one-page `README_FIRST.md` cover and `01_reports/import_row_receipts.csv` so every reported number traces directly back to its original CSV row.

## Privacy Note

This guide is static documentation and collects zero personal or financial information. To practice the workflow safely without your own records, open the [zero-install browser demo (synthetic data only)](https://basistrace.app/demo/).
