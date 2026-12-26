from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation
import csv
import datetime
import os
import re
from functools import lru_cache

from date_parsing import parse_gainz_datetime


ROW_WARNING_RE = re.compile(
    r"^(?P<verb>Skipped|Imported) row (?P<row>\d+) from (?P<source>[^:]+?)(?::| with )\s*(?P<detail>.*)$",
    re.IGNORECASE,
)
UNRECOGNIZED_TYPE_RE = re.compile(r"unrecognized transaction type '([^']+)'", re.IGNORECASE)
IMPORT_WARNING_DECISIONS = {
    "incoming_other_origin": {
        "label": "Received from someone else; origin evidence needed",
        "status": "Needs origin evidence",
        "resolved": False,
    },
    "true_zero_value_transfer": {
        "label": "Own wallet/account transfer",
        "status": "Resolved",
        "resolved": True,
    },
    "needs_manual_usd_value": {
        "label": "Left my ownership; value still needed",
        "status": "Needs value or evidence",
        "resolved": False,
    },
    "owner_transfer_missing_receive": {
        "label": "Own wallet/account; receiving record still missing",
        "status": "Destination record needed",
        "resolved": False,
    },
    "ignore_for_now": {
        "label": "Leave unresolved for draft only",
        "status": "Draft-only unresolved",
        "resolved": False,
    },
    "note": {
        "label": "Note added",
        "status": "Needs review",
        "resolved": False,
    },
    "unknown_needs_research": {
        "label": "I do not know yet",
        "status": "Needs research",
        "resolved": False,
    },
    "cleared_by_source_update": {
        "label": "Cleared by source update",
        "status": "Cleared",
        "resolved": True,
    },
}


TRANSFER_MATCH_WINDOW_DAYS = 14


@lru_cache(maxsize=24)
def _source_snapshot(path, modified, size):
    from parsers import analyze_csv_import
    with open(path, newline='', encoding='utf-8-sig', errors='replace') as file:
        rows = list(csv.reader(file))
    return rows, analyze_csv_import(path)


def _source_name(value):
    source = str(value or "").strip()
    return os.path.basename(source) or source or "Unknown source"


def _build_transaction_index(transactions):
    if transactions is None:
        return None
    all_txs = getattr(transactions, "transactions", []) or []
    raw_candidates = {}
    saved_by_source_row = {}
    source_paths_by_name = {}
    seen_sources = set()

    for idx, transaction in enumerate(all_txs):
        source = str(getattr(transaction, "source", "") or "")
        source_name = _source_name(source)
        if source and source not in seen_sources:
            seen_sources.add(source)
            if os.path.exists(source):
                normalized = os.path.abspath(source)
                bucket = source_paths_by_name.setdefault(source_name, [])
                if normalized not in bucket:
                    bucket.append(normalized)

        source_row = str(getattr(transaction, "source_row", ""))
        saved_key = (source_name, source_row)
        if saved_key not in saved_by_source_row:
            saved_by_source_row[saved_key] = transaction

        tx_type = str(getattr(transaction, "trans_type", "") or "").lower()
        if tx_type not in ("send", "receive"):
            continue
        asset = str(getattr(transaction, "symbol", "") or "").upper()
        if not asset:
            continue
        counterpart_date = _comparable_datetime(getattr(transaction, "time_stamp", None))
        if counterpart_date is None:
            continue
        raw_qty = getattr(transaction, "quantity", None)
        try:
            abs_qty = abs(float(raw_qty or 0.0))
        except (TypeError, ValueError):
            abs_qty = None
        uid = str(getattr(transaction, "uid", ""))
        raw_candidates.setdefault((asset, tx_type), []).append(
            (counterpart_date, idx, source_name, abs_qty, transaction, uid)
        )

    candidates = {}
    for key, entries in raw_candidates.items():
        entries.sort(key=lambda item: (item[0], item[1]))
        candidates[key] = ([item[0] for item in entries], entries)

    active = set(getattr(transactions, "import_warnings", []) or [])
    reviews_by_warning = {}
    reserved_receive_uids = set()
    for review in getattr(transactions, "import_warning_reviews", []) or []:
        warning_key = str(review.get("warning", ""))
        if warning_key not in reviews_by_warning:
            reviews_by_warning[warning_key] = review
        if (
            review.get("warning") in active
            and review.get("confirmed_receive_uid")
            and review.get("decision") == "true_zero_value_transfer"
        ):
            reserved_receive_uids.add(str(review["confirmed_receive_uid"]))

    return {
        "candidates": candidates,
        "saved_by_source_row": saved_by_source_row,
        "source_paths_by_name": source_paths_by_name,
        "reviews_by_warning": reviews_by_warning,
        "reserved_receive_uids": reserved_receive_uids,
    }


def _candidate_source_paths(transactions, source_name, _index=None):
    source_name = _source_name(source_name)
    candidates = []

    if os.path.exists(source_name):
        candidates.append(source_name)

    if _index is not None:
        candidates.extend(_index["source_paths_by_name"].get(source_name, ()))
    else:
        sources = {str(getattr(transaction, 'source', '') or '')
                   for transaction in getattr(transactions, 'transactions', [])} if transactions else set()
        for source in sorted(sources):
            if not source:
                continue
            if os.path.basename(source) == source_name and os.path.exists(source):
                candidates.append(source)

    seen = set()
    unique_candidates = []
    for candidate in candidates:
        normalized = os.path.abspath(candidate)
        if normalized in seen:
            continue
        seen.add(normalized)
        unique_candidates.append(normalized)

    return unique_candidates


def _read_csv_row_details(source_name, row_number, transactions=None, _index=None):
    if str(row_number or "").upper() == "N/A":
        return {}

    try:
        row_number = int(row_number)
    except (TypeError, ValueError):
        return {}

    source_paths = _candidate_source_paths(transactions, source_name, _index=_index)
    if not source_paths:
        return {}

    source_path = source_paths[0]
    try:
        from parsers import (
            analyze_csv_import,
            build_column_lookup,
            get_row_value,
            normalize_asset_symbol,
            parse_quantity_value,
            standardize_transaction_type,
            detect_csv_format,
        )

        stat = os.stat(source_path)
        rows, analysis = _source_snapshot(source_path, stat.st_mtime_ns, stat.st_size)

        if row_number < 1 or row_number > len(rows):
            return {"source_path": source_path}

        header_row = max(int(analysis.get("header_row") or 1), 1)
        if header_row > len(rows):
            header_row = 1

        headers = [str(value or "").strip() for value in rows[header_row - 1]]
        values = rows[row_number - 1]
        row = {
            headers[index]: values[index] if index < len(values) else ""
            for index in range(len(headers))
        }
        lookup = build_column_lookup(headers)
        raw_type = get_row_value(row, lookup, "transaction_type", "")
        raw_quantity = get_row_value(row, lookup, "asset_amount", "")
        raw_asset = get_row_value(row, lookup, "asset_type", "")
        raw_usd_amount = (
            get_row_value(row, lookup, "fiat_amount", "")
            or get_row_value(row, lookup, "total", "")
            or get_row_value(row, lookup, "net_amount", "")
            or get_row_value(row, lookup, "subtotal", "")
        )
        asset = normalize_asset_symbol(raw_asset)
        quantity = _format_exact_quantity(raw_quantity) if raw_quantity != "" else ""
        # Dual-leg native exports do not have the generic asset/quantity columns.
        if analysis.get('detected_format') == 'coinbase_raw':
            leg = next((item for item in analysis.get('_normalized_rows', []) if item.get('Source Row') == row_number), None)
            if leg:
                asset = str(leg.get('Asset Type') or '')
                quantity = str(leg.get('Asset Amount') or '')
                raw_type = leg.get('Source Event Type') or raw_type
                raw_usd_amount = str(leg.get('Source USD') or 0)
                return {
                    'source_path': source_path,
                    'row_date': str(leg.get('Date') or ''),
                    'row_type': str(leg.get('Transaction Type') or ''),
                    'raw_row_type': str(raw_type or ''),
                    'asset': asset, 'quantity': quantity,
                    'raw_usd_amount': raw_usd_amount,
                    'notes': str(leg.get('Source Notes') or ''),
                    'nearby_row': None,
                }
        nearby_row = _nearby_source_row(
            rows,
            headers,
            lookup,
            header_row,
            row_number,
            asset,
            quantity,
            normalize_asset_symbol,
            parse_quantity_value,
            standardize_transaction_type,
            get_row_value,
        )

        return {
            "source_path": source_path,
            "row_date": str(get_row_value(row, lookup, "date", "") or ""),
            "row_type": standardize_transaction_type(raw_type),
            "raw_row_type": str(raw_type or ""),
            "asset": asset,
            "quantity": quantity,
            "raw_usd_amount": str(raw_usd_amount or ""),
            "notes": str(get_row_value(row, lookup, "notes", "") or ""),
            "nearby_row": nearby_row,
        }
    except Exception:
        return {"source_path": source_path}


def _nearby_source_row(
    rows,
    headers,
    lookup,
    header_row,
    row_number,
    asset,
    quantity,
    normalize_asset_symbol,
    parse_quantity_value,
    standardize_transaction_type,
    get_row_value,
):
    if not rows or row_number <= 1:
        return None

    for candidate_number in (row_number + 1, row_number - 1):
        if candidate_number <= header_row or candidate_number > len(rows):
            continue

        values = rows[candidate_number - 1]
        row = {
            headers[index]: values[index] if index < len(values) else ""
            for index in range(len(headers))
        }
        raw_type = get_row_value(row, lookup, "transaction_type", "")
        candidate_type = standardize_transaction_type(raw_type)
        candidate_asset = normalize_asset_symbol(get_row_value(row, lookup, "asset_type", ""))
        raw_quantity = get_row_value(row, lookup, "asset_amount", "")
        candidate_quantity = str(parse_quantity_value(raw_quantity)) if raw_quantity != "" else ""

        if asset and candidate_asset and candidate_asset != asset:
            continue
        if quantity and candidate_quantity and candidate_quantity != quantity:
            continue
        if candidate_type not in ("Buy", "Sell", "Receive", "Send"):
            continue

        raw_usd_amount = (
            get_row_value(row, lookup, "fiat_amount", "")
            or get_row_value(row, lookup, "total", "")
            or get_row_value(row, lookup, "net_amount", "")
            or get_row_value(row, lookup, "subtotal", "")
        )
        return {
            "row": str(candidate_number),
            "row_type": candidate_type,
            "raw_row_type": str(raw_type or ""),
            "asset": candidate_asset,
            "quantity": candidate_quantity,
            "raw_usd_amount": str(raw_usd_amount or ""),
            "notes": str(get_row_value(row, lookup, "notes", "") or ""),
        }

    return None


def _comparable_datetime(value):
    if value in (None, ""):
        return None

    try:
        parsed = parse_gainz_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None

    if isinstance(parsed, datetime.date) and not isinstance(parsed, datetime.datetime):
        parsed = datetime.datetime.combine(parsed, datetime.time.min)
    if not isinstance(parsed, datetime.datetime):
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return parsed


def _quantities_match(left_quantity, right_quantity):
    try:
        left = abs(float(left_quantity or 0.0))
        right = abs(float(right_quantity or 0.0))
    except (TypeError, ValueError):
        return False

    absolute_delta = abs(left - right)
    if absolute_delta <= 0.00000001:
        return True

    larger = max(left, right, 0.00000001)
    return absolute_delta / larger <= 0.001


def _format_exact_quantity(value):
    if value in (None, ""):
        return ""
    text = str(value).strip().replace(",", "")
    if not text:
        return ""
    try:
        dec = abs(Decimal(text))
        formatted = format(dec.normalize(), "f")
        if "." in formatted:
            formatted = formatted.rstrip("0").rstrip(".")
        return formatted or "0"
    except (InvalidOperation, ValueError):
        return _format_quantity(value)


def _format_display_usd(value):
    if value in (None, ""):
        return ""
    text = str(value).strip().replace("$", "").replace(",", "")
    if not text:
        return ""
    try:
        dec = Decimal(text)
        sign = "-" if dec < 0 else ""
        return f"{sign}${abs(dec):,.2f}"
    except (InvalidOperation, ValueError):
        return ""


def _format_quantity(value):
    if value in (None, ""):
        return ""
    try:
        dec = Decimal(str(value).strip().replace(",", ""))
        formatted = format(dec.normalize(), "f")
        if "." in formatted:
            formatted = formatted.rstrip("0").rstrip(".")
        return formatted or "0"
    except (InvalidOperation, ValueError):
        try:
            return f"{float(value):.12f}".rstrip("0").rstrip(".")
        except (TypeError, ValueError):
            return str(value or "")


def is_reward_label(label):
    return any(word in str(label or "").lower() for word in (
        "reward", "staking", "stake", "earn", "interest", "airdrop", "fork"))


def _movement_facts(tx):
    stamp = getattr(tx, "time_stamp", None)
    fee = getattr(tx, "source_fee_amount", None)
    return {
        "uid": str(getattr(tx, "uid", "") or ""),
        "source": _source_name(getattr(tx, "source", "")),
        "row": getattr(tx, "source_row", None),
        "timestamp": str(stamp or "Date unknown") + (
            "" if isinstance(stamp, datetime.datetime) and stamp.utcoffset() is not None else " (zone unknown)"),
        "fee": f"{_format_exact_quantity(fee)} {getattr(tx, 'fee_currency', '')}" if fee is not None else "Not recorded",
        "quantity": _format_exact_quantity(tx.quantity),
        "asset": tx.symbol,
        "direction": tx.trans_type,
    }


def _matching_receive_context(transactions, row_details, confirmed_uid="", _index=None):
    context = {
        "searched": False,
        "match_found": False,
    }
    if transactions is None:
        return context

    row_type = str(row_details.get("row_type", "") or "")
    raw_type = str(row_details.get("raw_row_type", "") or "").lower()
    is_outgoing = row_type == "Send" or "withdraw" in raw_type
    is_incoming = row_type == "Receive" and not is_outgoing
    if is_reward_label(raw_type) or (not is_outgoing and not is_incoming):
        return context

    asset = str(row_details.get("asset", "") or "").upper()
    quantity = row_details.get("quantity")
    event_date = _comparable_datetime(row_details.get("row_date"))
    if not asset or not quantity or event_date is None:
        return context

    context["searched"] = True
    target_trans_type = "receive" if is_outgoing else "send"
    direction = "outgoing_to_receive" if is_outgoing else "incoming_from_send"
    row_source_name = row_details.get("source_name")

    try:
        left_qty = abs(float(quantity or 0.0))
    except (TypeError, ValueError):
        context["direction"] = direction
        return context

    if _index is None:
        _index = _build_transaction_index(transactions)

    # One confirmed incoming row cannot explain a second withdrawal.
    reserved = _index["reserved_receive_uids"] if is_outgoing else set()
    dates, entries = _index["candidates"].get((asset, target_trans_type), ((), ()))
    if not entries:
        context["direction"] = direction
        return context

    window_seconds = TRANSFER_MATCH_WINDOW_DAYS * 24 * 60 * 60
    window_delta = datetime.timedelta(seconds=window_seconds)
    lo = bisect_left(dates, event_date - window_delta)
    hi = bisect_right(dates, event_date + window_delta)

    matches = []
    for counterpart_date, idx, source_name, right_qty, transaction, uid in entries[lo:hi]:
        if is_outgoing and ((confirmed_uid and uid != confirmed_uid) or (not confirmed_uid and uid in reserved)):
            continue
        if source_name == row_source_name or is_reward_label(getattr(transaction, "source_event_type", "")):
            continue
        if right_qty is None:
            continue
        absolute_delta = abs(left_qty - right_qty)
        if absolute_delta > 0.00000001 and absolute_delta / max(left_qty, right_qty, 0.00000001) > 0.001:
            continue

        seconds_apart = abs((counterpart_date - event_date).total_seconds())
        if seconds_apart > window_seconds:
            continue
        matches.append((seconds_apart, uid, counterpart_date, transaction))

    if not matches:
        context["direction"] = direction
        return context

    matches.sort(key=lambda entry: entry[:2])
    best_seconds, _, best_date, best_match = matches[0]
    days_apart = int(best_seconds // (24 * 60 * 60))
    return {
        "searched": True,
        "match_found": True,
        "direction": direction,
        "candidate_count": len(matches),
        "candidates": [_movement_facts(entry[3]) for entry in matches],
        "source_row": getattr(best_match, "source_row", None),
        "window_days": TRANSFER_MATCH_WINDOW_DAYS,
        "asset": asset,
        "quantity": _format_quantity(getattr(best_match, "quantity", quantity)),
        "date": best_date.strftime("%Y-%m-%d %H:%M:%S") if best_date else "",
        "source": _source_name(getattr(best_match, "source", "")),
        "days_apart": days_apart,
        "seconds_apart": best_seconds,
        "candidate_uid": getattr(best_match, 'uid', ''),
        "ownership_confirmed": bool(confirmed_uid),
    }


def _decision_follow_up(decision, row_details):
    asset = row_details.get("asset") or "asset"
    transfer_match = row_details.get("transfer_match") or {}

    if decision == "incoming_other_origin":
        return f"Find the receipt or payment record showing why you received {asset} and its documented value."
    if decision == "owner_transfer_missing_receive":
        if row_details.get('row_type') == 'Receive':
            return (
                f"You identified an own-account transfer into this account. Find the earlier {asset} "
                "acquisition records and the sending account's export to preserve the original cost. "
                "This remains a filing-readiness blocker until that support is recorded."
            )
        return (
            f"You identified this as an own-account transfer, but BasisTrace still needs the matching "
            f"{asset} receive, destination wallet/account, or source-backed explanation. This remains "
            "a filing-readiness blocker until that support is recorded."
        )
    if decision == "true_zero_value_transfer":
        if transfer_match.get("match_found"):
            return (
                "You confirmed the possible matching receive as the other side of this own-account "
                "transfer. BasisTrace will keep it out of sale proceeds."
            )
        return "You recorded this as an own-account transfer. Keep the destination evidence with the review."
    if decision == "needs_manual_usd_value":
        if row_details.get('row_type') != 'Send':
            return (
                f"The {asset} record still needs a source-backed USD value. Correct the value or "
                "column mapping and re-import the source; a note alone does not repair the calculation."
            )
        return (
            f"You indicated that the {asset} left your ownership. Record what you received and its "
            "documented USD fair market value at that time, then add or re-import the supported disposal. "
            "A note by itself does not change the tax calculation."
        )
    if decision == "unknown_needs_research":
        return (
            "BasisTrace will preserve this uncertainty as a research blocker. Add any wallet, exchange, receipt, "
            "or memory clues you have so the question is useful to you or your CPA."
        )
    if decision == "ignore_for_now":
        return (
            "This remains unresolved and any export stays draft-only. BasisTrace will include the question in "
            "the reconciliation work order."
        )
    return ""


def _likely_category(issue, row_details):
    row_type = str(row_details.get("row_type", "") or "").lower()
    issue_lower = str(issue or "").lower()

    if "$0 usd spot" in issue_lower:
        if row_type == "send":
            transfer_match = row_details.get("transfer_match") or {}
            if transfer_match.get("match_found"):
                return "Possible owner transfer with a matching receive"
            if transfer_match.get("searched"):
                return "Outbound transfer with no matching receive"
            return "Outbound transfer with an unconfirmed destination"
        if row_type == "receive":
            return "Inbound transfer with an unconfirmed source"
        if row_type in ("buy", "sell"):
            return "Likely missing USD value"
        return "Zero-value or missing-price row"

    if "unrecognized transaction type" in issue_lower:
        return "Needs transaction classification"

    if "required columns" in issue_lower:
        return "Needs column mapping"

    return "Needs source-row review"


def _warning_guidance(issue, row_details):
    issue_lower = str(issue or "").lower()
    row_type = str(row_details.get("row_type", "") or "")
    raw_type = str(row_details.get("raw_row_type", "") or row_type or "source row")
    asset = row_details.get("asset") or "asset"
    quantity = row_details.get("quantity") or ""
    is_zero_usd = "$0 usd spot" in issue_lower
    is_transfer_like = row_type in ("Send", "Receive") or any(
        term in raw_type.lower()
        for term in ("withdraw", "deposit", "send", "receive", "transfer")
    )

    if row_type == 'Receive':
        return {
            'mode': 'incoming_origin',
            'card_title': f"Where did this {quantity} {asset} come from?",
            'current_task': f"Identify the origin and acquisition cost of {asset}",
            'summary': 'BasisTrace recorded an incoming asset. A blank or $0 USD field does not establish zero cost. '
                       'Was this moved from your own wallet, purchased elsewhere, or received as income, a fork, or an airdrop?',
            'question': 'Do you have the earlier acquisition or origin records?',
            'best_next_action': 'Find the sending wallet or acquisition record, or save the question for research.',
            'nearby_summary': '',
            'decision_options': [
                {'decision': 'unknown_needs_research', 'label': 'Find earlier acquisition / origin records', 'style': 'primary'},
                {'decision': 'owner_transfer_missing_receive', 'label': 'My own transfer; earlier acquisition records needed', 'style': 'secondary'},
                {'decision': 'ignore_for_now', 'label': 'Leave unresolved for research packet', 'style': 'quiet'},
            ],
        }

    if (is_zero_usd or 'transfer ownership' in issue_lower) and is_transfer_like:
        direction = "withdrawal" if row_type == "Send" or "withdraw" in raw_type.lower() else "transfer"
        is_outbound = direction == "withdrawal"
        nearby = row_details.get("nearby_row") or {}
        transfer_match = row_details.get("transfer_match") or {}
        nearby_summary = ""
        if nearby:
            nearby_type = nearby.get("raw_row_type") or nearby.get("row_type") or "nearby row"
            nearby_quantity = nearby.get("quantity") or quantity
            nearby_asset = nearby.get("asset") or asset
            nearby_usd = nearby.get("raw_usd_amount") or ""
            nearby_summary = (
                f"Nearby source row: row {nearby.get('row')}: {nearby_type}, "
                f"{nearby_quantity} {nearby_asset}"
            )
            if nearby_usd:
                nearby_summary = f"{nearby_summary}, {nearby_usd}"
            nearby_summary = f"{nearby_summary}."

        quantity_label = f"{quantity} {asset}".strip()
        if is_outbound:
            if transfer_match.get("match_found"):
                match_days = transfer_match.get("days_apart")
                timing = "the same day" if match_days == 0 else f"{match_days} day{'s' if match_days != 1 else ''} apart"
                matching_receive_summary = (
                    f"Possible matching receive: {transfer_match.get('quantity')} "
                    f"{transfer_match.get('asset')} on {transfer_match.get('date')} from "
                    f"{transfer_match.get('source')} ({timing}). Confirm that it is the other side "
                    "of this withdrawal before treating the movement as an own-account transfer."
                )
                summary = (
                    f"It looks like {quantity_label} was withdrawn from the account represented in "
                    f"{row_details.get('source_name') or 'this source file'}. BasisTrace found a nearby "
                    f"same-asset, same-quantity receive in another imported record, but it needs your "
                    "confirmation before BasisTrace treats the two rows as an own-account transfer."
                )
                title = f"BasisTrace found a possible destination for {quantity_label}"
                question = f"Does the matching receive show where this {quantity_label} went?"
                current_task = f"Confirm whether two {asset} records are the same transfer"
                best_next_action = "Compare the possible receive below, then confirm or reject the match."
                first_option = {
                    "decision": "true_zero_value_transfer",
                    "label": "Yes, this is my own wallet/account transfer",
                    "style": "primary",
                }
            else:
                matching_receive_summary = ""
                search_statement = (
                    f"BasisTrace did not find a nearby matching {asset} receive in the other imported records."
                    if transfer_match.get("searched")
                    else f"BasisTrace has not confirmed a matching {asset} receive in the imported records."
                )
                summary = (
                    f"It looks like {quantity_label} was withdrawn from the account represented in "
                    f"{row_details.get('source_name') or 'this source file'}. {search_statement} BasisTrace "
                    "needs to know whether it moved to another wallet/account you owned or left your "
                    "ownership. If it was sold, swapped, spent, gifted, or paid to someone, record what "
                    "you received and its documented USD value at the time. BasisTrace will not guess."
                )
                title = f"BasisTrace could not trace {quantity_label} after this withdrawal"
                question = f"Do you know where this {quantity_label} went?"
                current_task = f"Identify where {quantity_label} went"
                best_next_action = (
                    "Answer the destination question below. Choose I do not know where it went yet "
                    "if you are unsure."
                )
                first_option = {
                    "decision": "owner_transfer_missing_receive",
                    "label": "It went to my own wallet/account; the receive is missing",
                    "style": "primary",
                }

            return {
                "mode": "zero_usd_transfer",
                "card_title": title,
                "current_task": current_task,
                "best_next_action": best_next_action,
                "summary": summary,
                "question": question,
                "nearby_summary": nearby_summary,
                "matching_receive_summary": matching_receive_summary,
                "transfer_match_searched": bool(transfer_match.get("searched")),
                "matching_receive_found": bool(transfer_match.get("match_found")),
                "decision_options": [
                    first_option,
                    {
                        "decision": "needs_manual_usd_value",
                        "label": "It left my ownership; I need to record what I received",
                        "style": "secondary",
                    },
                    {
                        "decision": "unknown_needs_research",
                        "label": "I do not know where it went yet",
                        "style": "secondary",
                    },
                    {
                        "decision": "ignore_for_now",
                        "label": "Leave unresolved for draft only",
                        "style": "quiet",
                    },
                ],
            }

        return {
            "mode": "zero_usd_transfer",
            "card_title": f"BasisTrace found a $0 {asset} {direction}",
            "summary": (
                f"This looks like a {asset} {direction}. If it went to your own wallet or account, "
                "it can stay as a transfer. If it was sold, spent, or paid to someone, BasisTrace needs "
                "a USD value or supporting note before reports are filing-ready."
            ),
            "question": f"What happened to this {asset}?",
            "nearby_summary": nearby_summary,
            "matching_receive_summary": "",
            "decision_options": [
                {
                    "decision": "true_zero_value_transfer",
                    "label": "This went to my own wallet/account",
                    "style": "primary",
                },
                {
                    "decision": "needs_manual_usd_value",
                    "label": "This was sold, spent, or paid to someone",
                    "style": "secondary",
                },
                {
                    "decision": "unknown_needs_research",
                    "label": "I do not know yet",
                    "style": "secondary",
                },
                {
                    "decision": "ignore_for_now",
                    "label": "Leave unresolved for draft only",
                    "style": "quiet",
                },
            ],
        }

    if is_zero_usd and row_type in ("Buy", "Sell"):
        return {
            "mode": "missing_usd_value",
            "card_title": f"BasisTrace found a $0 USD {row_type.lower()} row",
            "summary": (
                "This row looks like taxable activity or basis activity with a missing USD value. "
                "Open the source row, check the USD columns, and enter or re-import the correct value."
            ),
            "question": "Can you find the missing USD value?",
            "nearby_summary": "",
            "decision_options": [
                {
                    "decision": "needs_manual_usd_value",
                    "label": "This row needs a USD value",
                    "style": "primary",
                },
                {
                    "decision": "unknown_needs_research",
                    "label": "I do not know yet",
                    "style": "secondary",
                },
                {
                    "decision": "ignore_for_now",
                    "label": "Leave unresolved for draft only",
                    "style": "quiet",
                },
            ],
        }

    return {
        "mode": "import_repair",
        "card_title": "BasisTrace found an import row that needs review",
        "summary": (
            "Review the source row and decide whether this is a missing value, a row that should "
            "be imported differently, or a research item."
        ),
        "question": "What should happen with this row?",
        "nearby_summary": "",
        "decision_options": [
            {
                "decision": "needs_manual_usd_value",
                "label": "This needs a corrected value",
                "style": "primary",
            },
            {
                "decision": "unknown_needs_research",
                "label": "I do not know yet",
                "style": "secondary",
            },
            {
                "decision": "ignore_for_now",
                "label": "Leave unresolved for draft only",
                "style": "quiet",
            },
        ],
    }


def _review_for_warning(transactions, raw_message, _index=None):
    if _index is not None:
        return _index["reviews_by_warning"].get(str(raw_message or "")) or {}
    if transactions is not None and hasattr(transactions, "get_import_warning_review"):
        return transactions.get_import_warning_review(raw_message) or {}

    return {}


def _decision_state(review_record):
    decision = str(review_record.get("decision", "") or "")
    state = IMPORT_WARNING_DECISIONS.get(decision, {})

    return {
        "decision": decision,
        "decision_label": state.get("label", "Not reviewed" if not decision else decision),
        "review_status": state.get("status", "Needs review"),
        "is_resolved": bool(state.get("resolved", False)),
        "review_note": review_record.get("note", "") or "",
        "review_updated_at": review_record.get("updated_at", "") or "",
    }


def classify_import_warning(message, transactions=None, _index=None):
    raw_message = str(message or "").strip()
    lower_message = raw_message.lower()
    match = ROW_WARNING_RE.match(raw_message)
    source = _source_name(match.group("source")) if match else "Current import"
    row_number = match.group("row") if match else "N/A"
    detail = match.group("detail").strip() if match else raw_message
    issue = detail or raw_message
    status = "Needs review"
    next_action = (
        f"Open the source file and check row {row_number} plus the relevant mapped columns. "
        "If the row or column mapping is wrong, remove this source and re-import using "
        "Advanced Import. If it belongs in BasisTrace but the source cannot be fixed, add a "
        "source-backed manual transaction."
    )

    if "$0 usd spot price" in lower_message or "usd spot price" in lower_message:
        issue = "$0 USD spot price"
        status = "Price review"
        next_action = (
            f"Open the source file and check row {row_number} and the USD spot/total USD value "
            "column. If the row has a USD value or the wrong column was mapped, remove this "
            "source and re-import using Advanced Import with the correct USD spot price or total "
            "USD value column. If the row was truly zero-value, keep documentation with the "
            "source file."
        )
    elif "unrecognized transaction type" in lower_message:
        type_match = UNRECOGNIZED_TYPE_RE.search(raw_message)
        transaction_type = type_match.group(1) if type_match else "unknown"
        issue = f"Unrecognized transaction type: {transaction_type}"
        status = "Classification review"

        if "coinbase earn" in lower_message:
            next_action = (
                "Coinbase Earn rows are now treated as receive/reward activity. Remove and re-import "
                "this source so those rows are included, then review holdings reconciliation."
            )
        else:
            next_action = (
                f"Open the source file and check row {row_number} plus the type, asset, quantity, "
                "and USD columns. If the row should be imported, remove this source and re-import "
                "using Advanced Import, or add a source-backed manual transaction."
            )
    elif "could not identify required columns" in lower_message:
        issue = "Required columns were not identified"
        status = "Mapping needed"
        next_action = (
            "Open the source file, confirm the header row and the date, type, asset, quantity, "
            "and USD value columns, then re-import using Advanced Import."
        )
    elif "missing or non-crypto asset" in lower_message:
        issue = "Missing or non-crypto asset"
        status = "Skipped row"
        next_action = (
            "Confirm whether this source row is fiat-only. If it contains crypto activity, map the "
            "asset symbol column or add the transaction manually."
        )
    elif "could not parse this row" in lower_message:
        issue = "Could not parse row"
        status = "Row review"
        next_action = (
            "Check the source row's date, type, quantity, and USD value. Correct the CSV or add a "
            "manual transaction if the row should be included."
        )
    elif "missing one of the required import columns" in lower_message:
        issue = "Missing required row value"
        status = "Row review"
        next_action = "Review the source row for blank required fields, then correct the CSV or add it manually."
    elif "currently imports csv files" in lower_message:
        issue = "Unsupported file type"
        status = "Import blocked"
        next_action = "Export or save the source data as CSV, then import it again."

    row_details = _read_csv_row_details(source, row_number, transactions, _index=_index)
    if _index is not None:
        saved = _index["saved_by_source_row"].get((source, str(row_number)))
    else:
        saved = next((item for item in getattr(transactions, 'transactions', []) or []
                      if _source_name(item.source) == source and str(getattr(item, 'source_row', '')) == str(row_number)), None)
    if saved:
        row_details['imported_type'] = saved.trans_type
        for key, value in {'asset': saved.symbol, 'quantity': _format_exact_quantity(saved.quantity),
                           'row_date': str(saved.time_stamp), 'raw_row_type': getattr(saved, 'source_event_type', ''),
                           'row_type': saved.trans_type.title(), 'notes': getattr(saved, 'source_notes', '')}.items():
            if not row_details.get(key):
                row_details[key] = value
    row_details["source_name"] = source
    review = _review_for_warning(transactions, raw_message, _index=_index)
    confirmed_uid = review.get('confirmed_receive_uid', '')
    row_details["transfer_match"] = _matching_receive_context(transactions, row_details, confirmed_uid, _index=_index)
    decision = _decision_state(review)
    if confirmed_uid and not row_details["transfer_match"].get("match_found"):
        decision = _decision_state({})
        decision["review_note"] = "The confirmed receiving record no longer matches. Review this withdrawal again."
    guidance = _warning_guidance(issue, row_details)
    decision["decision_follow_up"] = _decision_follow_up(decision.get("decision"), row_details)
    if guidance.get("mode") == "zero_usd_transfer" and str(row_details.get("row_type") or "") == "Send":
        if guidance.get("matching_receive_found"):
            next_action = (
                "Confirm whether the possible matching receive is the destination of this withdrawal. "
                "If it is, record the own-account transfer. If it is not, identify the actual destination "
                "or document what you received when the asset left your ownership."
            )
        else:
            next_action = (
                "Identify or import the receiving wallet/account record. If the asset left your ownership, "
                "record what you received and its documented USD fair market value at that time. If you do "
                "not know yet, keep it as a research blocker instead of guessing."
            )

    return {
        "raw": raw_message,
        "source": source,
        "row": row_number,
        "event_day": event_date.date().isoformat() if (event_date := _comparable_datetime(row_details.get("row_date"))) else "",
        "row_date": row_details.get("row_date", ""),
        "movement_facts": _movement_facts(saved) if saved else {},
        "row_type": row_details.get("row_type", ""),
        "raw_row_type": row_details.get("raw_row_type", ""),
        "imported_type": row_details.get('imported_type', row_details.get('row_type', '')),
        "asset": row_details.get("asset", ""),
        "quantity": row_details.get("quantity", ""),
        "raw_usd_amount": row_details.get("raw_usd_amount", ""),
        "display_usd_amount": _format_display_usd(row_details.get("raw_usd_amount", "")),
        "notes": row_details.get("notes", ""),
        "source_path": row_details.get("source_path", ""),
        "nearby_row": row_details.get("nearby_row"),
        "transfer_match": row_details.get("transfer_match"),
        "likely_category": _likely_category(issue, row_details),
        "issue": issue,
        "status": status,
        "next_action": next_action,
        **guidance,
        **decision,
    }


def review_category(row):
    return {"Send": "Outgoing destination", "Receive": "Incoming origin"}.get(row.get("row_type"), "Source check")


def review_count_summary(rows):
    counts = {"Outgoing destination": 0, "Incoming origin": 0, "Source check": 0}
    for row in rows:
        counts[review_category(row)] += 1
    return " | ".join(f"{category}: {count}" for category, count in counts.items())


def import_warning_review_rows(warnings, transactions=None):
    index = _build_transaction_index(transactions) if transactions is not None else None
    groups = {}
    for warning in warnings or []:
        row = classify_import_warning(warning, transactions=transactions, _index=index)
        key = (row['source'], row['row']) if row['row'] != 'N/A' else (row['raw'],)
        if key not in groups:
            row['raw_warnings'] = [row['raw']]
            row['concerns'] = [row['issue']]
            row['concern_count'] = 1
            groups[key] = row
            continue
        group = groups[key]
        group['raw_warnings'].append(row['raw'])
        if row['issue'] not in group['concerns']:
            group['concerns'].append(row['issue'])
        group['concern_count'] = len(group['concerns'])
        group['is_resolved'] = group['is_resolved'] and row['is_resolved']
        if not row.get('decision') or group.get('decision') != row.get('decision'):
            group.update(_decision_state({}))
    for group in groups.values():
        context = {**group, 'source_name': group['source']}
        group.update(_warning_guidance('; '.join(group['concerns']), context))
        group['likely_category'] = _likely_category('; '.join(group['concerns']), context)
    return list(groups.values())


def import_warning_audit_rows(transactions):
    active_warnings = list(getattr(transactions, "import_warnings", []) or [])
    active_set = set(active_warnings)
    rows = []
    for row in import_warning_review_rows(active_warnings, transactions=transactions):
        row["active_status"] = "Active"
        rows.append(row)

    index = _build_transaction_index(transactions) if transactions is not None else None
    for review in getattr(transactions, "import_warning_reviews", []) or []:
        warning = review.get("warning")
        if not warning or warning in active_set:
            continue

        row = classify_import_warning(warning, transactions=transactions, _index=index)
        row["active_status"] = "Cleared from active warnings"
        row["next_action"] = (
            "This warning is no longer active in the current save. The historical review "
            "decision is preserved for the audit trail."
        )
        rows.append(row)

    return rows


def unresolved_import_warning_rows(transactions):
    return [
        row
        for row in import_warning_review_rows(
            getattr(transactions, "import_warnings", []) or [],
            transactions=transactions,
        )
        if not row.get("is_resolved")
    ]


def warning_matches_source(warning, source):
    source_name = _source_name(source)
    warning_text = str(warning or "")
    return bool(source_name and source_name in warning_text)


def clear_import_warnings_for_source(transactions, source):
    warnings = list(getattr(transactions, "import_warnings", []) or [])
    removed_warnings = [
        warning
        for warning in warnings
        if warning_matches_source(warning, source)
    ]
    transactions.import_warnings = [
        warning
        for warning in warnings
        if not warning_matches_source(warning, source)
    ]
    if removed_warnings:
        for warning in removed_warnings:
            if transactions.get_import_warning_review(warning):
                continue
            transactions.set_import_warning_review(
                warning,
                decision="cleared_by_source_update",
                note=(
                    "Warning removed from the active list when its source was re-imported "
                    "or removed. Review the current source records before relying on reports."
                ),
            )
