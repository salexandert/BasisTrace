"""Local, deterministic Guided Investigation Plan (no AI or network required).

Replaces a row-by-row question wall with at most 3 highest-leverage,
research-only investigations backed by stable event IDs and reconciled counts.
Matching amounts and source event labels are surfaced as clues, never as
verified tax classifications or ownership decisions.
"""
from collections import Counter, defaultdict
import hashlib
from pathlib import Path

from app.services.import_warning_service import (
    _build_transaction_index,
    _matching_receive_context,
    review_category,
)


_REWARD_MARKERS = (
    "reward",
    "staking",
    "stake",
    "earn",
    "interest",
    "airdrop",
    "fork",
    "learning reward",
    "coinbase earn",
)


def readable_provider_name(source_path, receipt_fmt=""):
    """Map an internal file path or parser code to a recognizable provider name."""
    fmt = str(receipt_fmt or "").strip().lower()
    if fmt == "coinbase_raw":
        return "Coinbase (Raw)"
    if fmt == "coinbase":
        return "Coinbase"
    if fmt == "cashapp":
        return "Cash App"
    if fmt == "ledger_live":
        return "Ledger Live"
    if fmt == "gdax":
        return "Coinbase Pro / GDAX"

    lower = Path(str(source_path or "")).name.lower()
    if "coinbase" in lower and "pro" in lower:
        return "Coinbase Pro / GDAX"
    if "gdax" in lower:
        return "Coinbase Pro / GDAX"
    if "coinbase" in lower:
        return "Coinbase"
    if "cashapp" in lower or "cash_app" in lower or "cash app" in lower:
        return "Cash App"
    if "ledger" in lower:
        return "Ledger Live"
    if "kraken" in lower:
        return "Kraken"
    if "gemini" in lower:
        return "Gemini"
    basename = Path(str(source_path or "")).name
    return basename or "Imported source"


def _is_reward_label(label):
    lower = str(label or "").strip().lower()
    return any(marker in lower for marker in _REWARD_MARKERS)


def _group_id(prefix, *parts):
    raw = "|".join(str(part or "") for part in (prefix, *parts))
    return f"{prefix}-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:10]}"


def _plain_coverage_note(event_day, source_alias, sources):
    if not event_day or not sources:
        return ""
    covering_others = []
    before_others = []
    after_others = []
    for src in sources:
        alias = src.get("alias") or ""
        if not alias or alias == source_alias:
            continue
        provider = src.get("provider_name") or alias
        first_day = src.get("first_day") or ""
        last_day = src.get("last_day") or ""
        if first_day and last_day and first_day <= event_day <= last_day:
            covering_others.append(provider)
        elif first_day and first_day > event_day:
            before_others.append((first_day, provider))
        elif last_day and last_day < event_day:
            after_others.append((last_day, provider))

    if covering_others:
        joined = ", ".join(dict.fromkeys(covering_others))
        return f"Other imported source(s) spanning {event_day}: {joined}. Still confirm ownership before linking."
    if before_others or after_others:
        parts = []
        for first_day, provider in sorted(before_others)[:2]:
            parts.append(f"{provider} starts {first_day}")
        for last_day, provider in sorted(after_others)[:2]:
            parts.append(f"{provider} ends {last_day}")
        return f"No other imported file covers {event_day} ({'; '.join(parts)}). Request an earlier or later statement."
    return f"Only one imported file is present for {event_day}."


def build_investigation_plan(transactions, data_summary=None):
    """Build a concise, reconciled, research-only investigation plan."""
    summary = data_summary or {}
    receipts = list(getattr(transactions, "import_receipts", []) or [])
    warnings = list(getattr(transactions, "import_warnings", []) or [])
    raw_reviews = getattr(transactions, "import_warning_reviews", None) or []
    reviews = {}
    if isinstance(raw_reviews, dict):
        reviews = dict(raw_reviews)
    else:
        for item in raw_reviews:
            if isinstance(item, dict) and item.get("warning"):
                reviews[str(item["warning"])] = item
    tx_list = list(getattr(transactions, "transactions", []) or [])
    tx_index = _build_transaction_index(transactions) if tx_list else None

    receipt_fmt_by_src = {}
    for receipt in receipts:
        if receipt.get("outcome") != "Imported":
            continue
        src = str(receipt.get("source") or receipt.get("source_file") or "")
        fmt = str(receipt.get("parser") or receipt.get("detected_format") or receipt.get("source_format") or "")
        if src and fmt and src not in receipt_fmt_by_src:
            receipt_fmt_by_src[src] = fmt

    # Build provider summary using data_summary.sources when available
    raw_sources = list(summary.get("sources") or [])
    provider_summary = []
    alias_to_provider = {}
    for src in raw_sources:
        src_path = str(src.get("source") or src.get("name") or "")
        alias = str(src.get("alias") or "")
        provider = readable_provider_name(src_path, receipt_fmt_by_src.get(src_path, ""))
        if alias:
            alias_to_provider[alias] = provider
        if src_path:
            alias_to_provider[src_path] = provider
            alias_to_provider[Path(src_path).name] = provider
        provider_summary.append({
            "alias": alias or provider,
            "provider_name": provider,
            "source_name": Path(src_path).name if src_path else (src.get("name") or provider),
            "first_day": str(src.get("first_day") or ""),
            "last_day": str(src.get("last_day") or ""),
            "entry_count": int(src.get("rows") or src.get("count") or 0),
        })

    if not provider_summary and tx_list:
        by_src = defaultdict(list)
        for tx in tx_list:
            by_src[str(getattr(tx, "source", "") or "Imported source")].append(tx)
        for idx, (src_path, items) in enumerate(sorted(by_src.items()), start=1):
            days = sorted(t.time_stamp.date().isoformat() for t in items if getattr(t, "time_stamp", None) is not None)
            alias = f"File {idx}"
            provider = readable_provider_name(src_path, receipt_fmt_by_src.get(src_path, ""))
            alias_to_provider[alias] = provider
            alias_to_provider[src_path] = provider
            alias_to_provider[Path(src_path).name] = provider
            provider_summary.append({
                "alias": alias,
                "provider_name": provider,
                "source_name": Path(src_path).name,
                "first_day": days[0] if days else "",
                "last_day": days[-1] if days else "",
                "entry_count": len(items),
            })

    # Reconciled, non-double-counted warning status buckets
    warning_rows = list(summary.get("import_warning_rows") or [])
    if not warning_rows and warnings:
        from app.services.import_warning_service import import_warning_review_rows
        warning_rows = import_warning_review_rows(warnings, transactions)

    needs_answer = 0
    waiting_for_records = 0
    ready_for_cpa = 0
    resolved = 0
    open_rows = []
    for row in warning_rows:
        raw = str(row.get("raw") or "")
        review = reviews.get(raw) or {}
        decision = str(review.get("decision") or row.get("decision") or "").strip()
        if not decision:
            needs_answer += 1
            open_rows.append(row)
        elif decision in {"unknown_needs_research", "needs_research", "needs_manual_usd_value", "find_earlier_records"}:
            waiting_for_records += 1
        elif decision in {"sent_to_cpa", "deferred_to_cpa"}:
            ready_for_cpa += 1
        else:
            resolved += 1

    type_counts = Counter(str(getattr(tx, "trans_type", "") or "").lower() for tx in tx_list)
    outgoing_movements = type_counts.get("send", 0)
    incoming_movements = type_counts.get("receive", 0)
    parsing_errors = int(summary.get("input_reliability_failure_count") or 0)

    reconciled_counts = {
        "files_read": len(provider_summary),
        "total_entries": len(tx_list),
        "parsing_errors": parsing_errors,
        "outgoing_movements": outgoing_movements,
        "incoming_movements": incoming_movements,
        "open_questions_total": needs_answer + waiting_for_records + ready_for_cpa,
        "needs_answer": needs_answer,
        "waiting_for_records": waiting_for_records,
        "ready_for_cpa": ready_for_cpa,
        "resolved": resolved,
        "definitions": {
            "needs_answer": "No decision recorded yet.",
            "waiting_for_records": "Deferred with a retrieval task; still open.",
            "ready_for_cpa": "Escalated for professional review; still open.",
            "resolved": "Reviewed with a documented outcome.",
        },
    }

    # Build grouped investigations from open rows
    pair_groups = []
    repeated_buckets = defaultdict(list)
    coverage_buckets = defaultdict(list)
    split_counts = Counter()

    for row in open_rows:
        source_alias = str(row.get("source_alias") or row.get("source") or "")
        provider = alias_to_provider.get(source_alias) or readable_provider_name(source_alias)
        row_type = str(row.get("row_type") or "")
        raw_label = str(row.get("raw_row_type") or row_type or "Movement")
        asset = str(row.get("asset") or "").upper() or "Unknown"
        event_day = str(row.get("event_day") or str(row.get("row_date") or "")[:10])
        match = row.get("transfer_match") or {}
        if not match and tx_list and row_type in {"Send", "Receive"}:
            match = _matching_receive_context(transactions, row, _index=tx_index) or {}

        if _is_reward_label(raw_label):
            split_counts["source_labeled_rewards"] += 1
        elif row_type == "Send":
            split_counts["sends_withdrawals"] += 1
        elif row_type == "Receive":
            split_counts["other_incoming"] += 1
        else:
            split_counts["other"] += 1

        if match.get("match_found"):
            counterpart_provider = readable_provider_name(str(match.get("source") or ""))
            gid = _group_id("pair", source_alias, row.get("row"), match.get("source"), match.get("source_row"))
            ambiguous = int(match.get("candidate_count") or 1) > 1
            pair_groups.append({
                "group_id": gid,
                "kind": "candidate_transfer_pair",
                "title": (
                    f"Compare {int(match.get('candidate_count') or 1)} possible matches for {row.get('quantity', '')} {asset}"
                    if ambiguous
                    else f"Compare a possible {asset} transfer ({provider} <-> {counterpart_provider})"
                ),
                "summary": (
                    f"Found a {row_type.lower()} and a possible counterpart with similar timing and amount "
                    f"({match.get('quantity', '')} {match.get('asset', asset)}). "
                    "Matching amounts alone are a clue, not proof of ownership."
                ),
                "provider_name": provider,
                "source_alias": source_alias,
                "asset": asset,
                "original_event_type": raw_label,
                "count": 1,
                "earliest_date": event_day,
                "latest_date": event_day,
                "examples": [
                    f"{provider}, row {row.get('row', '?')}, {event_day}: {row_type} {row.get('quantity', '')} {asset}",
                    f"{counterpart_provider}, row {match.get('source_row', '?')}, {match.get('date', '')}: possible counterpart",
                ],
                "affected_warning_raws": [str(row.get("raw") or "")],
                "affected_rows": [str(row.get("row") or "")],
                "plain_coverage_note": _plain_coverage_note(event_day, source_alias, provider_summary),
                "primary_cta": "Compare both records",
                "secondary_cta": "I don't have that information",
                "ambiguous": ambiguous,
                "comparison": {
                    "left_provider": provider,
                    "left_row": row.get("row", ""),
                    "left_date": row.get("row_date") or event_day,
                    "left_type": raw_label,
                    "left_qty": row.get("quantity", ""),
                    "right_provider": counterpart_provider,
                    "right_row": match.get("source_row", ""),
                    "right_date": match.get("date", ""),
                    "right_qty": match.get("quantity", ""),
                    "candidate_count": int(match.get("candidate_count") or 1),
                    "match_reason": f"Same asset, similar quantity (within 0.1%), within {match.get('window_days', 7)} days.",
                    "missing_proof": "Confirm both accounts belong to the same owner before linking.",
                },
                "priority_rank": (0 if not ambiguous else 1, event_day or "9999-99-99"),
            })
            continue

        bucket_key = (provider, source_alias, asset, raw_label if _is_reward_label(raw_label) else (row_type or review_category(row)))
        repeated_buckets[bucket_key].append(row)

        if event_day:
            note = _plain_coverage_note(event_day, source_alias, provider_summary)
            if "No other imported file covers" in note:
                coverage_buckets[(provider, source_alias, event_day[:4])].append(row)

    groups = list(pair_groups)
    for (provider, source_alias, asset, event_label), rows in sorted(
        repeated_buckets.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        dates = sorted(str(r.get("event_day") or str(r.get("row_date") or "")[:10]) for r in rows if (r.get("event_day") or r.get("row_date")))
        earliest = dates[0] if dates else ""
        latest = dates[-1] if dates else ""
        is_reward = _is_reward_label(event_label)
        gid = _group_id("group", provider, asset, event_label)
        if is_reward:
            title = f"Review repeated {event_label} ({asset}): {len(rows)} entries"
            summary_text = (
                f"{provider} calls these {event_label} ({len(rows)} rows, {earliest or 'date unknown'} to {latest or 'date unknown'}). "
                "Source labels are clues, not verified tax treatment. Do you have a statement for this period?"
            )
        else:
            title = f"Review {event_label} in {provider} ({asset}): {len(rows)} entries"
            summary_text = (
                f"{len(rows)} unreviewed {event_label.lower()} event(s) in {provider}"
                + (f" ({earliest} to {latest})." if earliest else ".")
                + " Request one statement covering this period instead of answering row by row."
            )
        examples = [
            f"Row {r.get('row', '?')}, {r.get('event_day') or str(r.get('row_date') or '')[:10]}: {r.get('quantity', '')} {asset}"
            for r in rows[:2]
        ]
        groups.append({
            "group_id": gid,
            "kind": "repeated_source_event",
            "title": title,
            "summary": summary_text,
            "provider_name": provider,
            "source_alias": source_alias,
            "asset": asset,
            "original_event_type": event_label,
            "count": len(rows),
            "earliest_date": earliest,
            "latest_date": latest,
            "examples": examples,
            "affected_warning_raws": [str(r.get("raw") or "") for r in rows if r.get("raw")],
            "affected_rows": [str(r.get("row") or "") for r in rows],
            "plain_coverage_note": _plain_coverage_note(earliest, source_alias, provider_summary) if earliest else "",
            "primary_cta": "Request statement for this group",
            "secondary_cta": "Ask my CPA",
            "ambiguous": False,
            "priority_rank": (2 if is_reward else 3, -len(rows), earliest or "9999-99-99"),
        })

    for (provider, source_alias, year), rows in sorted(
        coverage_buckets.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        dates = sorted(str(r.get("event_day") or str(r.get("row_date") or "")[:10]) for r in rows if (r.get("event_day") or r.get("row_date")))
        earliest = dates[0] if dates else year
        latest = dates[-1] if dates else year
        gid = _group_id("coverage", provider, year)
        groups.append({
            "group_id": gid,
            "kind": "missing_statement_coverage",
            "title": f"Find missing {year} statements ({len(rows)} uncovered {provider} events)",
            "summary": (
                f"No other imported file covers {year} ({earliest} to {latest}). "
                "A missing export does not mean a sale occurred; check for older wallet or exchange records."
            ),
            "provider_name": provider,
            "source_alias": source_alias,
            "asset": "Multiple",
            "original_event_type": "Coverage gap",
            "count": len(rows),
            "earliest_date": earliest,
            "latest_date": latest,
            "examples": [
                f"Row {r.get('row', '?')}, {r.get('event_day') or ''}: {r.get('row_type', '')} {r.get('quantity', '')} {r.get('asset', '')}"
                for r in rows[:2]
            ],
            "affected_warning_raws": [str(r.get("raw") or "") for r in rows if r.get("raw")],
            "affected_rows": [str(r.get("row") or "") for r in rows],
            "plain_coverage_note": _plain_coverage_note(earliest, source_alias, provider_summary),
            "primary_cta": "Save statement request",
            "secondary_cta": "Ask my CPA",
            "ambiguous": False,
            "priority_rank": (4, -len(rows), year),
        })

    # Choose at most 3 highest-leverage recommended investigations
    recommended = []
    seen_kinds = set()
    # 1. Lead with best cross-file pair when available
    if pair_groups:
        pair_groups_sorted = sorted(pair_groups, key=lambda g: g["priority_rank"])
        recommended.append(pair_groups_sorted[0])
        seen_kinds.add("pair")
    # 2. Next add largest repeated event group (rewards prioritized)
    repeated_only = [g for g in groups if g["kind"] == "repeated_source_event"]
    if repeated_only:
        repeated_sorted = sorted(repeated_only, key=lambda g: g["priority_rank"])
        recommended.append(repeated_sorted[0])
        if len(recommended) < 3 and len(repeated_sorted) > 1 and not pair_groups:
            recommended.append(repeated_sorted[1])
    # 3. Add largest coverage request if room remains
    coverage_only = [g for g in groups if g["kind"] == "missing_statement_coverage"]
    if len(recommended) < 3 and coverage_only:
        coverage_sorted = sorted(coverage_only, key=lambda g: g["priority_rank"])
        recommended.append(coverage_sorted[0])
    # Fill remaining slots up to 3 with next highest-leverage groups not yet added
    used_ids = {g["group_id"] for g in recommended}
    for g in sorted(groups, key=lambda item: item["priority_rank"]):
        if len(recommended) >= 3:
            break
        if g["group_id"] not in used_ids:
            recommended.append(g)
            used_ids.add(g["group_id"])

    return {
        "provider_summary": provider_summary,
        "reconciled_counts": reconciled_counts,
        "split_counts": dict(split_counts),
        "recommended": recommended[:3],
        "groups": groups,
        "has_open_investigations": bool(open_rows),
        "source_integrity_failed": parsing_errors > 0,
    }
