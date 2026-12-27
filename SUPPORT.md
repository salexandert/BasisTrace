# Support And Parser Requests

BasisTrace is a private offline crypto reconciliation tool. Please keep that privacy model when asking for help.

## Inspect A Packet Without Sharing It

From a source checkout with Python 3, run `python tools/packet_inventory.py "path/to/packet"`.
Use an exported packet folder or the ZIP from the [synthetic sample page](https://basistrace.app/sample-packet/).
For Python integrations, call `from tools.packet_inventory import packet_inventory`, then
`packet_inventory(path)`. This offline preview interface needs no app login or third-party packages.

The JSON counts generated, copied, reference-only, and missing **manifest rows**. It does not
open the underlying evidence, check whether files still exist, verify hashes, or determine filing readiness.
For an inventory support question, share the counts instead of the packet. Omit private paths from errors.

To try it without client data, run this from the repository root:

```text
python tools/packet_inventory.py docs/assets/downloads/gainz-synthetic-audit-packet-sample.zip
```

An example response is:

```json
{"schema_version":1,"manifest_counts":{"generated":1,"copied":1,"reference_only":1,"missing":0}}
```

Check `schema_version` before consuming the counts in an integration. The command writes JSON
to standard output on success; on failure it returns a nonzero exit code and writes a diagnostic
to standard error.

## Before Posting

Do not post:

- real tax returns, Form 8949 files, payment receipts, or audit packets
- full exchange CSV exports
- wallet addresses, transaction IDs, account IDs, legal names, emails, or phone numbers
- screenshots that show private balances, source folders, or tax folders

Do post:

- BasisTrace version and operating system
- whether you used the packaged app or source checkout
- the exact warning or error text
- sanitized screenshots with private data removed
- synthetic CSV headers and 2-5 fake rows that preserve the export format

## Parser Requests

Use the **Parser or CSV Support Request** issue template when an exchange export changed column names, has a new row type, or cannot be detected.

Good parser requests include:

- exchange or source name
- exact header row
- 2-5 synthetic rows that preserve dates, types, assets, quantities, USD columns, and notes
- what each row should mean in BasisTrace, such as buy, sell, send, receive, convert, reward, fee, or owner transfer
- the warning or skipped-row message BasisTrace showed

Do not attach the original CSV. If a sample file is needed, create a tiny synthetic CSV that has the same columns but no real transactions.

## Bug Reports

Use the **Bug Report** issue template for app crashes, confusing workflow states, export issues, release package problems, or privacy concerns.

For packaged app issues, include whether the launcher window opened, whether `http://127.0.0.1:5000/healthz` responded, and whether another app was already using port 5000.

## My Filed Return Doesn't Match BasisTrace's Calculation — Why?

A numeric difference between BasisTrace's calculated Form 8949-style totals and a filed IRS Schedule D or tax-software summary is an **investigation target, not automatic proof of unpaid tax or an error**. Before filing a support issue (and **never** paste real tax returns, IRS transcripts, or real dollar totals into GitHub), check these four common local causes:

1. **Unclassified withdrawals (`Send` rows) shifting the FIFO lot queue:** BasisTrace intentionally refuses to guess whether an outgoing `Send` was a sale or a self-transfer, so those coins remain unconsumed in universal FIFO. For example, in a synthetic case where a user bought `0.20 BTC` in early 2023 at `$20,000/BTC`, withdrew `0.10 BTC` later in 2023 (unclassified), bought `0.10 BTC` in late 2024 at `$60,000/BTC`, and sold `0.10 BTC` in 2025 at `$80,000/BTC`, BasisTrace matches the older 2023 lot (`$6,000` long-term gain), whereas a prior return that treated the earlier withdrawal differently might match the 2024 lot (`$2,000` short-term gain).
2. **Universal FIFO vs. per-wallet pooling or HIFO/LIFO/Specific ID:** Your filed return may have tracked cost basis per wallet/exchange or used Highest-In First-Out (HIFO) or Specific Identification rather than BasisTrace's universal FIFO.
3. **Schedule D vs. Form 1040 total tax paid (and non-crypto assets):** Schedule D often combines stocks, ETFs, and crypto, and Form 1040 total tax paid reflects all income (W-2 wages, brackets, withholding, credits, and state returns) — not crypto gain/loss alone.
4. **Whole-dollar IRS rounding:** Differences of `$1–$2` per line are normal on whole-dollar IRS filings (`Rounded match` in BasisTrace).

If everything lines up with no open gaps, BasisTrace reports **"Looks consistent so far — still have a CPA verify."** Always verify with a qualified tax professional before amending or relying on any calculation.

If you believe BasisTrace misparsed a file format (such as an exchange CSV, Form 1099-DA, or filed-gain summary CSV), open a **Parser or CSV Support Request** using **only 2–5 synthetic fake rows** — never attach real tax filings or transcripts.

## Security Or Privacy Concerns

Do not open a public issue with sensitive details. Use GitHub private vulnerability reporting if available for this repository, or contact the maintainer through a private channel first.
