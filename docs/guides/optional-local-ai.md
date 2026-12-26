---
title: Optional Local AI
description: How BasisTrace supports strictly offline local AI helpers for grounded workflow questions and human-reviewed CSV column-mapping suggestions.
---

# Optional Local AI

BasisTrace works completely without AI. The deterministic Python engine always imports, links, and calculates every quantity, fee, date, cost basis, and gain/loss figure.

An optional, user-supplied local model can assist with two read-only tasks — strictly offline on your own computer, using OS process pipes (`subprocess`) with zero network activity.

## What Optional Local AI Does (and Never Does)

- **May assist with:**
  - Explaining movement warnings, coverage dates, and matching rules using explicit citations to your local row, file coverage dates, and bundled offline guides.
  - Suggesting unfamiliar CSV column-role mappings (`header_row`, `data_start_row`, `column_mapping`) inside the column-review form for you to verify manually.
- **Never does:**
  - Never calls cloud LLM APIs, sends telemetry, or downloads models automatically.
  - Never calculates tax liability, capital gains, or dollar totals.
  - Never gives tax, legal, or financial advice (tax-liability and filing-treatment questions are refused immediately).
  - Never auto-imports rows, modifies saves, or approves/overrides decisions.
  - Never trusts fabricated citations (answers without verified local references abstain cleanly).

## Recommended Hardware Tiers

| Tier | Example Quantized Model (`Q4_K_M`) | Disk Size | Typical RAM | Best Fit |
| :--- | :--- | :--- | :--- | :--- |
| Compact (CPU-friendly) | `Qwen2.5-3B-Instruct` | ~2.0–2.5 GB | ~3.5–4.5 GB | Standard 8–16 GB RAM laptops without a discrete GPU. |
| Larger (optional) | `Qwen2.5-7B-Instruct` or `Llama-3.1-8B-Instruct` | ~4.7–5.0 GB | ~6.5–7.5 GB | 16+ GB RAM desktops or Apple Silicon Macs. |

Even with local AI disabled, **local guide search** (BM25 lookup over `docs/guides/*.md`) works instantly with zero extra downloads.

## Configuration (Environment Variables)

BasisTrace stays lightweight because it does not bundle a model or runtime. To enable an optional local `llama.cpp` CLI binary (`llama-cli` / `llama-completion`) and GGUF model, set these three environment variables before launching BasisTrace:

| Variable | Purpose |
| :--- | :--- |
| `BASISTRACE_LOCAL_AI_BIN` | Full path to your local `llama.cpp` executable. |
| `BASISTRACE_LOCAL_AI_MODEL` | Full path to your local `.gguf` model file. |
| `BASISTRACE_LOCAL_AI_MODEL_SHA256` | Optional expected lowercase 64-character SHA-256 hash of the model file. When set, BasisTrace refuses to launch the model if the checksum does not match. |

### Windows (PowerShell)

```powershell
$env:BASISTRACE_LOCAL_AI_BIN = "D:\BasisTrace-Models\llama-cli.exe"
$env:BASISTRACE_LOCAL_AI_MODEL = "D:\BasisTrace-Models\qwen2.5-3b-instruct-q4_k_m.gguf"
$env:BASISTRACE_LOCAL_AI_MODEL_SHA256 = (Get-FileHash $env:BASISTRACE_LOCAL_AI_MODEL -Algorithm SHA256).Hash.ToLowerInvariant()
.\BasisTrace.exe
```

### macOS / Linux (Shell)

```bash
export BASISTRACE_LOCAL_AI_BIN="$HOME/basistrace-models/llama-cli"
export BASISTRACE_LOCAL_AI_MODEL="$HOME/basistrace-models/qwen2.5-3b-instruct-q4_k_m.gguf"
export BASISTRACE_LOCAL_AI_MODEL_SHA256="$(shasum -a 256 "$BASISTRACE_LOCAL_AI_MODEL" | awk '{print tolower($1)}')"
open /Applications/BasisTrace.app
```

## Air-Gapped & Removable Media Use

You can download and verify both the `llama.cpp` binary and the `.gguf` model while connected, copy them onto an encrypted USB drive or external SSD, disconnect from the network, and point the environment variables above to the removable drive. Check [Fully Offline With Removable Media](https://github.com/salexandert/BasisTrace/blob/main/docs/guides/fully-offline-removable-media.md) for safe shutdown and residual-file guidance.

## Verify Status in Privacy Mode

Open **Privacy Mode** inside BasisTrace and scroll to **Optional Local AI Status**:

- Confirm **Network policy** displays `offline_subprocess_only`.
- Confirm **Configured local model** matches your `.gguf` filename and **SHA-256 verified** shows **Yes** when a checksum is configured.
- Use **Test local offline guide / AI Q&A** to confirm grounded answers return citations and tax-advice prompts are refused.
- In **Import → Column Review**, the **Suggest columns locally (AI)** button enables only when the local helper reports ready. Every suggestion must still be checked manually and confirmed via **Review interpreted rows** before any data is imported.
