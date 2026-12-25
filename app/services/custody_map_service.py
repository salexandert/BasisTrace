"""Custody & Transfer Map: group inflows/outflows by source and year and flag coverage gaps."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import os

from app.services.import_warning_service import _comparable_datetime, review_category


def _to_decimal(value):
    if value in (None, ""):
        return Decimal("0")
    try:
        cleaned = str(value).strip().replace(",", "").replace("$", "")
        if not cleaned:
            return Decimal("0")
        return abs(Decimal(cleaned))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _format_decimal(value):
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _source_basename(source):
    text = str(source or "").strip()
    if not text or text == "Manual / Unknown":
        return "Manual / Unknown"
    return os.path.basename(text)


def build_custody_transfer_map(transactions, sources, warning_rows):
    """Build grouped inflows/outflows by source & year, status breakdown, and coverage gaps.

    Matching amounts across files are shown strictly as possible matches (clues), never proof of ownership.
    """
    source_meta_by_name = {}
    for item in sources or []:
        name = item.get("name") or _source_basename(item.get("source"))
        source_meta_by_name[name] = item

    # Group all inflows (receive) and outflows (send) by (source_name, year)
    grouped = defaultdict(lambda: {
        "inflow_count": 0,
        "outflow_count": 0,
        "inflow_assets": defaultdict(Decimal),
        "outflow_assets": defaultdict(Decimal),
    })

    for tx in getattr(transactions, "transactions", []) or []:
        tx_type = str(getattr(tx, "trans_type", "") or "").lower()
        if tx_type not in ("send", "receive"):
            continue
        source_name = _source_basename(getattr(tx, "source", ""))
        dt = _comparable_datetime(getattr(tx, "time_stamp", None))
        year = str(dt.year) if dt else "Date unknown"
        asset = str(getattr(tx, "symbol", "") or "").upper() or "UNKNOWN"
        qty = _to_decimal(getattr(tx, "quantity", 0))
        bucket = grouped[(source_name, year)]
        if tx_type == "receive":
            bucket["inflow_count"] += 1
            bucket["inflow_assets"][asset] += qty
        else:
            bucket["outflow_count"] += 1
            bucket["outflow_assets"][asset] += qty

    account_year_rows = []
    for (source_name, year), bucket in sorted(grouped.items(), key=lambda item: (item[0][1], item[0][0])):
        meta = source_meta_by_name.get(source_name, {})
        inflow_summary = ", ".join(
            f"{_format_decimal(qty)} {asset}" for asset, qty in sorted(bucket["inflow_assets"].items())
        ) or "None"
        outflow_summary = ", ".join(
            f"{_format_decimal(qty)} {asset}" for asset, qty in sorted(bucket["outflow_assets"].items())
        ) or "None"
        account_year_rows.append({
            "source_name": source_name,
            "source_alias": meta.get("alias") or source_name,
            "year": year,
            "date_range": meta.get("date_range") or "N/A",
            "inflow_count": bucket["inflow_count"],
            "outflow_count": bucket["outflow_count"],
            "inflow_summary": inflow_summary,
            "outflow_summary": outflow_summary,
        })

    confirmed_transfers = []
    possible_matches = []
    unmatched_movements = []
    coverage_gaps = []
    seen_gaps = set()

    for row in warning_rows or []:
        row_type = str(row.get("row_type") or "")
        if row_type not in ("Send", "Receive"):
            continue
        source_name = row.get("source") or "Unknown source"
        meta = source_meta_by_name.get(source_name, {})
        alias = row.get("source_alias") or meta.get("alias") or source_name
        decision = row.get("decision") or ""
        match = row.get("transfer_match") or {}
        event_day = row.get("event_day") or ""

        entry = {
            "source_name": source_name,
            "source_alias": alias,
            "row": row.get("row"),
            "direction": "Outgoing" if row_type == "Send" else "Incoming",
            "event_day": event_day,
            "asset": row.get("asset") or "",
            "quantity": row.get("quantity") or "",
            "status_label": "",
            "detail": "",
        }

        if decision in ("true_zero_value_transfer", "incoming_self_transfer"):
            entry["status_label"] = "Confirmed transfer"
            if match.get("match_found"):
                other_alias = source_meta_by_name.get(match.get("source"), {}).get("alias") or match.get("source")
                entry["detail"] = f"Matched with {other_alias} on {match.get('date', '')}."
            else:
                entry["detail"] = "Confirmed by user review as own-account movement."
            confirmed_transfers.append(entry)
        elif not decision and match.get("match_found"):
            other_source = match.get("source") or "another file"
            other_alias = source_meta_by_name.get(other_source, {}).get("alias") or other_source
            counterpart = "receive" if row_type == "Send" else "withdrawal"
            entry["status_label"] = "Possible match (unconfirmed)"
            entry["detail"] = (
                f"{match.get('candidate_count', 1)} similar-quantity {counterpart}(s) within "
                f"{match.get('window_days', 7)} days. Nearest: {other_alias} ({other_source}) on {match.get('date', '')}. "
                "Matching amounts are a clue, not proof of ownership."
            )
            possible_matches.append(entry)
        elif not decision:
            entry["status_label"] = "Unmatched movement"
            entry["detail"] = "No matching movement found in the currently loaded files."
            unmatched_movements.append(entry)

            # Check date-coverage gaps against other loaded files
            if event_day:
                for other in sources or []:
                    other_name = other.get("name") or _source_basename(other.get("source"))
                    if other_name == source_name:
                        continue
                    other_alias = other.get("alias") or other_name
                    first_day = other.get("first_day") or ""
                    last_day = other.get("last_day") or ""
                    if first_day and first_day > event_day:
                        gap_key = ("after", other_name, first_day, event_day)
                        if gap_key not in seen_gaps:
                            seen_gaps.add(gap_key)
                            coverage_gaps.append({
                                "kind": "starts_after",
                                "source_name": source_name,
                                "source_alias": alias,
                                "other_name": other_name,
                                "other_alias": other_alias,
                                "event_day": event_day,
                                "boundary_day": first_day,
                                "message": (
                                    f"{other_alias} ({other_name}) starts on {first_day}, after the "
                                    f"{row_type.lower()} on {event_day} in {alias}. Look for an earlier statement."
                                ),
                            })
                    elif last_day and last_day < event_day:
                        gap_key = ("before", other_name, last_day, event_day)
                        if gap_key not in seen_gaps:
                            seen_gaps.add(gap_key)
                            coverage_gaps.append({
                                "kind": "ends_before",
                                "source_name": source_name,
                                "source_alias": alias,
                                "other_name": other_name,
                                "other_alias": other_alias,
                                "event_day": event_day,
                                "boundary_day": last_day,
                                "message": (
                                    f"{other_alias} ({other_name}) ends on {last_day}, before the "
                                    f"{row_type.lower()} on {event_day} in {alias}. Look for a later statement."
                                ),
                            })

    # Group pending questions by source name, year, and question type
    q_counts = defaultdict(int)
    for row in warning_rows or []:
        if row.get("decision"):
            continue
        source_name = row.get("source") or "Unknown source"
        meta = source_meta_by_name.get(source_name, {})
        alias = row.get("source_alias") or meta.get("alias") or source_name
        year = (row.get("event_day") or "")[:4]
        year_label = year if year.isdigit() else "Date unknown"
        q_counts[(source_name, alias, year_label, review_category(row))] += 1

    question_summary = [
        {
            "source_name": source_name,
            "alias": alias,
            "year": year_label,
            "question": question,
            "count": count,
        }
        for (source_name, alias, year_label, question), count in sorted(
            q_counts.items(), key=lambda item: (-item[1], item[0][2], item[0][0])
        )
    ]

    return {
        "account_year_rows": account_year_rows,
        "status_counts": {
            "unmatched": len(unmatched_movements),
            "possible_matches": len(possible_matches),
            "confirmed_transfers": len(confirmed_transfers),
        },
        "unmatched_movements": unmatched_movements,
        "possible_matches": possible_matches,
        "confirmed_transfers": confirmed_transfers,
        "coverage_gaps": coverage_gaps[:12],
        "coverage_gap_total": len(coverage_gaps),
        "question_summary": question_summary,
    }
