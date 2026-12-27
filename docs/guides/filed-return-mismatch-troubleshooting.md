# Troubleshooting Filed-Return Mismatches & Verifying Taxes Paid

BasisTrace is designed to answer two practical questions offline on your own computer:

1. **Does my transaction history line up with what I filed — and if not, why do I need a CPA?**
2. **When everything lines up cleanly, does it look consistent so far?**

> **Note:** BasisTrace is documentation support only, not tax, legal, or financial advice. Even when BasisTrace reports **"Looks consistent so far — still have a CPA verify."**, mistakes, unimported accounts, or tax-rule nuances are always possible.

## 1. How Crypto Gains Compare to Taxes Paid (Schedule D vs. Form 1040)

Form 8949 and Schedule D report **capital gain or loss** (proceeds minus cost basis). Form 1040 total tax paid is a different number that combines:

- All income (W-2 wages, self-employment, interest, dividends, and capital gains)
- Tax brackets and preferential long-term capital-gain rates
- Deductions, tax credits, payroll withholding, estimated payments, and refunds
- Separate state income tax returns

A CSV or spreadsheet named something like `Crypto_Taxes_Paid.csv` is often a **filed-gain summary clue**, not proof of IRS tax paid. BasisTrace keeps calculated gains, confirmed filed Schedule D totals, and payment receipts strictly separate.

## 2. Why BasisTrace Can Disagree With a Prior Filed Return (Synthetic Example)

Suppose synthetic taxpayer **Alex** has the following simplified BTC history:

- **2023-02-01:** Buy `0.20 BTC` for `$4,000.00` (`$20,000/BTC`)
- **2023-09-15:** Outgoing `Send` of `0.10 BTC` (unclassified withdrawal — wallet destination not yet verified)
- **2024-10-01:** Buy `0.10 BTC` for `$6,000.00` (`$60,000/BTC`)
- **2025-03-01:** Sell `0.10 BTC` for `$8,000.00`

Because BasisTrace **never guesses** that an unclassified `Send` was a sale, the earlier 2023 lot stays in the universal FIFO queue and matches the 2025 sale:

- **BasisTrace (universal FIFO, unconsumed Send):** `$8,000 - $2,000 = $6,000` **Long-Term** gain.
- **Prior filing (if earlier lot was already consumed or tracked per-wallet):** `$8,000 - $6,000 = $2,000` **Short-Term** gain.

Both calculations saw the exact same 2025 sale (`0.10 BTC` for `$8,000`), yet total gain and short-term vs. long-term holding periods diverged.

### Top Four Reasons for a Mismatch

1. **FIFO lot-queue drift from unclassified `Send` rows** (check earlier outgoing movements).
2. **Lot-matching or pooling method** (universal FIFO vs. per-wallet tracking, HIFO, LIFO, or Specific Identification).
3. **Non-crypto Schedule D items** (stocks, ETFs, or mutual funds combined on Schedule D without Form 8949 detail).
4. **Whole-dollar IRS rounding** (`$1–$2` differences per line are normal and shown as a **Rounded match** in BasisTrace).

## 3. When You Need a CPA vs. When Things Look Consistent

- **"Looks consistent so far — still have a CPA verify."** — Your imported history, declared holdings, and filed totals line up with no open gaps detected. You should still have a CPA verify completeness, state filings, and tax rules.
- **Why a CPA is needed (4 concrete categories):**
  1. **Missing transaction history / cost basis** — Without acquisition cost and date, BasisTrace cannot determine gain/loss or holding period.
  2. **Potential tax-reporting or payment discrepancy** — Filed totals differ from BasisTrace, or full Form 8949 / state returns / payment records still need verification.
  3. **Unverified transfers or taxable events** — Sends, deposits, rewards, or overlapping CSV exports need statement verification.
  4. **Unverified current holdings** — Ending balances are not yet confirmed against dated wallet or exchange statements.

## 4. Asking for Help Without Exposing Private Tax Data

If you need support with a file format (such as an IRS transcript format, Form 1099-DA layout, or exchange CSV), **never** paste real tax returns, real dollar amounts, wallet addresses, or filenames into GitHub. Share only 2–5 invented synthetic rows preserving the column structure.
