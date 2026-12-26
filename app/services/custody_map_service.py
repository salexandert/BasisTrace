"""Custody & Transfer Map: group inflows/outflows by source and year and flag coverage gaps."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import os

from app.services.import_warning_service import _comparable_datetime, review_category

READ_ONLY_MATCH_WINDOW_DAYS = 7
READ_ONLY_QTY_TOLERANCE = Decimal("0.001")  # 0.1%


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


def _quantities_within_tolerance(left, right):
    diff = abs(left - right)
    if diff <= Decimal("0.00000001"):
        return True
    larger = max(left, right, Decimal("0.00000001"))
    return (diff / larger) <= READ_ONLY_QTY_TOLERANCE


def _find_read_only_match(movement, all_movements):
    if not movement["dt"] or not movement["asset"] or movement["asset"] == "UNKNOWN":
        return None
    if movement["qty_dec"] <= 0:
        return None
    counterpart_type = "receive" if movement["tx_type"] == "send" else "send"
    max_seconds = READ_ONLY_MATCH_WINDOW_DAYS * 24 * 60 * 60

    best = None
    best_seconds = None
    candidate_count = 0
    for other in all_movements:
        if other["tx_type"] != counterpart_type:
            continue
        if other["source_name"] == movement["source_name"]:
            continue
        if other["asset"] != movement["asset"]:
            continue
        if not other["dt"]:
            continue
        if not _quantities_within_tolerance(movement["qty_dec"], other["qty_dec"]):
            continue
        seconds_apart = abs((other["dt"] - movement["dt"]).total_seconds())
        if seconds_apart > max_seconds:
            continue
        candidate_count += 1
        if best_seconds is None or seconds_apart < best_seconds:
            best = other
            best_seconds = seconds_apart

    if best is None:
        return None
    return {
        "match_found": True,
        "searched": True,
        "source": best["source_name"],
        "date": best["event_day"],
        "days_apart": int(round(best_seconds / 86400.0)),
        "window_days": READ_ONLY_MATCH_WINDOW_DAYS,
        "candidate_count": candidate_count,
        "asset": best["asset"],
        "quantity": best["qty_str"],
    }


def _direction_phrase(directions, count):
    if len(directions) == 1:
        kind = next(iter(directions))
        noun = "send" if kind == "send" else "receive"
    else:
        noun = "movement"
    return f"1 {noun}" if count == 1 else f"{count} {noun}s"


def build_custody_transfer_map(transactions, sources, warning_rows=None):
    """Build grouped inflows/outflows by source & year, status breakdown, and coverage gaps.

    Matching amounts across files are shown strictly as possible matches (clues), never proof of ownership.
    """
    source_meta_by_name = {}
    for item in sources or []:
        name = item.get("name") or _source_basename(item.get("source"))
        source_meta_by_name[name] = item

    warning_rows = list(warning_rows or [])

    # Index warning rows so metadata merges accurately without double-claiming rows.
    warnings_by_source_row = defaultdict(list)
    warnings_by_source_ts_key = defaultdict(list)
    warnings_by_source_day_key = defaultdict(list)
    for idx, row in enumerate(warning_rows):
        row_type = str(row.get("row_type") or "")
        if row_type not in ("Send", "Receive"):
            continue
        w_source = _source_basename(row.get("source") or "Unknown source")
        w_row = str(row.get("row") or "").strip()
        if w_row and w_row.upper() != "N/A":
            warnings_by_source_row[(w_source, w_row)].append(idx)
        w_asset = str(row.get("asset") or "").upper()
        w_qty = _format_decimal(_to_decimal(row.get("quantity")))
        w_dt = _comparable_datetime(row.get("row_date"))
        if w_dt and w_asset:
            warnings_by_source_ts_key[(w_source, w_dt.isoformat(), w_asset, w_qty)].append(idx)
        w_day = str(row.get("event_day") or (w_dt.date().isoformat() if w_dt else ""))
        if w_day and w_asset:
            warnings_by_source_day_key[(w_source, w_day, w_asset, w_qty)].append(idx)

    # Group all inflows (receive) and outflows (send) by (source_name, year)
    grouped = defaultdict(lambda: {
        "inflow_count": 0,
        "outflow_count": 0,
        "inflow_assets": defaultdict(Decimal),
        "outflow_assets": defaultdict(Decimal),
    })
    all_movements = []

    for tx in getattr(transactions, "transactions", []) or []:
        tx_type = str(getattr(tx, "trans_type", "") or "").lower()
        if tx_type not in ("send", "receive"):
            continue
        source_name = _source_basename(getattr(tx, "source", ""))
        dt = _comparable_datetime(getattr(tx, "time_stamp", None))
        year = str(dt.year) if dt else "Date unknown"
        event_day = dt.date().isoformat() if dt else ""
        asset = str(getattr(tx, "symbol", "") or "").upper() or "UNKNOWN"
        qty_dec = _to_decimal(getattr(tx, "quantity", 0))
        qty_str = _format_decimal(qty_dec)
        raw_row = getattr(tx, "source_row", None)
        row_label = str(raw_row).strip() if raw_row not in (None, "") else "N/A"
        bucket = grouped[(source_name, year)]
        if tx_type == "receive":
            bucket["inflow_count"] += 1
            bucket["inflow_assets"][asset] += qty_dec
        else:
            bucket["outflow_count"] += 1
            bucket["outflow_assets"][asset] += qty_dec
        all_movements.append({
            "tx_type": tx_type,
            "row_type": "Send" if tx_type == "send" else "Receive",
            "source_name": source_name,
            "dt": dt,
            "event_day": event_day,
            "asset": asset,
            "qty_dec": qty_dec,
            "qty_str": qty_str,
            "row": row_label,
        })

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
    grouped_gaps = {}
    used_warning_indices = set()

    def _claim_warning(movement):
        row_str = movement["row"]
        if row_str and row_str.upper() != "N/A":
            for idx in warnings_by_source_row.get((movement["source_name"], row_str), []):
                if idx not in used_warning_indices:
                    used_warning_indices.add(idx)
                    return warning_rows[idx]
        if movement["dt"]:
            ts_key = (movement["source_name"], movement["dt"].isoformat(), movement["asset"], movement["qty_str"])
            for idx in warnings_by_source_ts_key.get(ts_key, []):
                if idx not in used_warning_indices:
                    used_warning_indices.add(idx)
                    return warning_rows[idx]
        if movement["event_day"]:
            day_key = (movement["source_name"], movement["event_day"], movement["asset"], movement["qty_str"])
            for idx in warnings_by_source_day_key.get(day_key, []):
                if idx not in used_warning_indices:
                    used_warning_indices.add(idx)
                    return warning_rows[idx]
        return None

    for movement in all_movements:
        source_name = movement["source_name"]
        row_type = movement["row_type"]
        meta = source_meta_by_name.get(source_name, {})
        warning = _claim_warning(movement)
        alias = (warning.get("source_alias") if warning else None) or meta.get("alias") or source_name
        decision = (warning.get("decision") or "") if warning else ""
        warning_match = (warning.get("transfer_match") or {}) if warning else {}
        if warning_match:
            match = warning_match
        else:
            match = _find_read_only_match(movement, all_movements) or {}
        event_day = movement["event_day"] or ((warning.get("event_day") or "") if warning else "")

        entry = {
            "source_name": source_name,
            "source_alias": alias,
            "row": movement["row"],
            "direction": "Outgoing" if row_type == "Send" else "Incoming",
            "event_day": event_day,
            "asset": movement["asset"],
            "quantity": movement["qty_str"],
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
                f"{match.get('window_days', READ_ONLY_MATCH_WINDOW_DAYS)} days. "
                f"Nearest: {other_alias} ({other_source}) on {match.get('date', '')}. "
                "Matching amounts are a clue, not proof of ownership."
            )
            possible_matches.append(entry)
        else:
            entry["status_label"] = "Unmatched movement"
            entry["detail"] = (
                "Reviewed, but not confirmed as an own-account transfer."
                if decision
                else "No matching movement found in the currently loaded files."
            )
            unmatched_movements.append(entry)

            # Group date-coverage gaps by (source_alias, other_source_alias, kind)
            if event_day:
                for other in sources or []:
                    other_name = other.get("name") or _source_basename(other.get("source"))
                    if other_name == source_name:
                        continue
                    other_alias = other.get("alias") or other_name
                    first_day = other.get("first_day") or ""
                    last_day = other.get("last_day") or ""
                    if first_day and first_day > event_day:
                        gap_key = (alias, other_alias, "starts_after")
                        boundary_day = first_day
                    elif last_day and last_day < event_day:
                        gap_key = (alias, other_alias, "ends_before")
                        boundary_day = last_day
                    else:
                        continue
                    bucket = grouped_gaps.get(gap_key)
                    if bucket is None:
                        grouped_gaps[gap_key] = {
                            "kind": gap_key[2],
                            "source_name": source_name,
                            "source_alias": alias,
                            "other_name": other_name,
                            "other_alias": other_alias,
                            "boundary_day": boundary_day,
                            "earliest_day": event_day,
                            "latest_day": event_day,
                            "affected_count": 1,
                            "directions": Counter({movement["tx_type"]: 1}),
                        }
                    else:
                        bucket["affected_count"] += 1
                        bucket["directions"][movement["tx_type"]] += 1
                        if event_day < bucket["earliest_day"]:
                            bucket["earliest_day"] = event_day
                        if event_day > bucket["latest_day"]:
                            bucket["latest_day"] = event_day

    coverage_gaps = []
    for bucket in sorted(
        grouped_gaps.values(),
        key=lambda item: (-item["affected_count"], item["other_alias"], item["source_alias"], item["kind"]),
    ):
        earliest = bucket["earliest_day"]
        latest = bucket["latest_day"]
        date_span = earliest if earliest == latest else f"{earliest} to {latest}"
        phrase = _direction_phrase(bucket["directions"], bucket["affected_count"])
        if bucket["kind"] == "starts_after":
            message = (
                f"{bucket['other_alias']} starts on {bucket['boundary_day']}, after "
                f"{phrase} in {bucket['source_alias']} ({date_span}). "
                "Look for an earlier statement."
            )
        else:
            message = (
                f"{bucket['other_alias']} ends on {bucket['boundary_day']}, before "
                f"{phrase} in {bucket['source_alias']} ({date_span}). "
                "Look for a later statement."
            )
        coverage_gaps.append({
            "kind": bucket["kind"],
            "source_name": bucket["source_name"],
            "source_alias": bucket["source_alias"],
            "other_name": bucket["other_name"],
            "other_alias": bucket["other_alias"],
            "boundary_day": bucket["boundary_day"],
            "event_day": earliest,
            "earliest_day": earliest,
            "latest_day": latest,
            "affected_count": bucket["affected_count"],
            "message": message,
        })

    # Group pending questions by source name, year, and question type
    q_counts = defaultdict(int)
    for row in warning_rows:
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
