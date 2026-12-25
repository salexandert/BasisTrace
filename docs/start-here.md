---
title: Start Here — BasisTrace.app
description: Get oriented with BasisTrace, try the synthetic browser demo, download locally, or troubleshoot why a clean import still asks ownership questions.
---

# Start Here with BasisTrace

**Bring your CPA a list of open questions, not a pile of CSVs.**

BasisTrace is private, offline crypto tax reconciliation software. It helps people with multi-year Cash App, GDAX, Coinbase Pro, and wallet records figure out which files disagree, what the evidence supports, and what to ask their CPA — without uploading private financial history.

## 1. Choose where to begin

- **See the payoff first:** [Try the zero-install browser demo](https://basistrace.app/demo/) (fictional records only, no upload or login) or [explore the synthetic sample CPA packet](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/sample-crypto-audit-packet.md).
- **Ready to reconcile locally:** [Download BasisTrace](https://basistrace.app/download/) (formerly Gainz; existing pilot saves open cleanly without re-importing).
- **Stuck on an import or mismatch:** [Search the Guides hub](https://basistrace.app/guides/) or check Get Help below.

## 2. How BasisTrace works with your CPA

1. **Collect all your files first** (single CSVs or entire folders via **Choose folder**) before answering ownership questions. Another export often explains an earlier withdrawal.
2. **Review the Custody & Transfer Map.** BasisTrace separates readable CSV rows from unresolved ownership and flags coverage gaps (for example, when a wallet export starts after an older withdrawal).
3. **Work the ranked queue one question at a time.** Confirm only what you recognize, mark genuine unknowns honestly (never substituting zero), and track lot-specific leads (`Found`, `Not available`, `Ask my CPA`).
4. **Export a standalone draft packet.** Your CPA gets a one-page **What Still Needs Judgment** cover, executive gap summary, holdings reconciliation separating dated/unknown/confirmed-zero balances, revision history, and source-row links — readable without opening BasisTrace.

## Get Help {#get-help}

### Why did a clean preview produce hundreds of questions?

**Reading a CSV cleanly and knowing who owned every wallet are two separate checks.**

- A preview showing `400 rows recognized, 0 parsing problems` means BasisTrace understood every column, date, quantity, and fee in that file.
- If that file also contains 120 outgoing withdrawals and 105 incoming deposits, a single exchange export cannot prove whether those coins moved to another wallet you own or left your ownership.
- **A movement alone does not prove a taxable sale.**
- **What to do next:** Add your other wallet or exchange CSVs first before answering questions. Confirm a candidate transfer only when you recognize both accounts. Choose **Unsure** for genuine unknowns so BasisTrace saves a retrieval task without guessing.

### How to report a bug safely (without sharing real financial data)

1. Open **Get help** inside BasisTrace to inspect and copy the **Redacted diagnostic preview** (contains only app version, last parser, integer counts, and error code — never logs, paths, balances, IDs, wallet addresses, or source rows).
2. If you hit a CSV formatting or parsing problem, open **Privacy Mode → Safe Synthetic Support Fixture Generator** inside BasisTrace. It builds an allowlisted synthetic CSV locally with invented dates, quantities, and IDs and lets you inspect every line before saving.
3. Only after inspecting the synthetic preview, open a [public GitHub issue (external)](https://github.com/salexandert/BasisTrace/issues/new?template=parser_request.yml) with invented examples only. Never attach real tax records or logs.
