from . import blueprint
from app.services.folder_import_service import BatchChanged, folder_review
from flask import Flask, render_template, session, redirect, url_for, request, current_app
from flask_wtf import FlaskForm
from flask_login import login_required, current_user
from wtforms import (SelectField,StringField,
                     SubmitField, DecimalField, DateField)

from wtforms.fields import DateField
from transaction import Buy, Sell
import json
from pathlib import Path
from hashlib import sha256
from flask import jsonify
from conversion import Conversion

from wtforms.fields import DateTimeLocalField
from utils import *

import os
from collections import Counter
from datetime import date, datetime, time

from flask import Blueprint, request
from transactions import Transactions
from date_parsing import parse_gainz_datetime
from app.services.import_service import ImportService, SourceFilenameConflict
from app.services.mapping_review_service import MappingReviewError, propose_layout
from app.services.investigation_plan_service import build_investigation_plan, comparison_key, readable_provider_name
from app.services.local_ai_service import (
    ABSTENTION_MESSAGE,
    TAX_ADVICE_REFUSAL_MESSAGE,
    answer_movement_question,
    get_local_ai_status,
    is_disallowed_tax_advice_query,
    propose_unfamiliar_csv_mapping,
    retrieve_local_guide_excerpts,
)
from app.services.auto_link_service import AutoLinkService, public_auto_link_result
from app.services.import_warning_service import (
    review_category,
    review_count_summary,
    clear_import_warnings_for_source,
    import_warning_review_rows,
    unresolved_import_warning_rows,
)
from app.services.source_overlap_service import detect_source_overlaps, sources_with_overlaps
from app.services.guided_interview_service import (
    build_guided_interview,
    guided_sources_complete,
    guided_sources_signature,
    mark_guided_sources_complete,
)
from runtime_paths import resource_dir

import_transactions_bp = Blueprint('import_transactions', __name__)

class ManualTransaction(FlaskForm):
    '''
    Manual Transaction values
    '''
    timestamp = DateTimeLocalField('Timestamp', format='%Y-%m-%dT%H:%M')
    type  = SelectField(u'Type', choices=[('buy', 'Buy'), ('sell', 'Sell')])
    symbol = StringField('Crypto Symbol')
    quantity = DecimalField('Quantity', rounding=None)
    usd_spot = DecimalField('USD Spot', rounding=None)

    submit = SubmitField('Submit')


class CurrentHoldings(FlaskForm):
    symbol = StringField('Crypto Symbol')
    quantity = DecimalField('Quantity', rounding=None)

    submit = SubmitField('Submit')


MANUAL_TRANSACTION_SOURCE = "Gainz App Manual Add"


def _safe_filename(value):
    return os.path.basename(str(value or "").replace("\\", "/"))


def _manual_row_is_blank(row):
    return not any(
        str(row.get(field, "") or "").strip()
        for field in ("timestamp", "symbol", "quantity", "usd_spot")
    )


def _manual_transaction_from_values(row, row_number=None):
    prefix = f"Row {row_number}: " if row_number else ""
    trans_type = str(row.get("type", "") or "").strip().lower()
    timestamp = str(row.get("timestamp", "") or "").strip()
    symbol = str(row.get("symbol", "") or "").strip().upper()
    quantity = str(row.get("quantity", "") or "").strip()
    usd_spot = str(row.get("usd_spot", "") or "").strip()

    if trans_type not in ("buy", "sell"):
        raise ValueError(f"{prefix}choose Buy or Sell.")

    missing = [
        label
        for field, label in (
            ("timestamp", "Timestamp"),
            ("symbol", "Crypto Symbol"),
            ("quantity", "Quantity"),
            ("usd_spot", "USD Spot"),
        )
        if not str(row.get(field, "") or "").strip()
    ]
    if missing:
        raise ValueError(f"{prefix}complete {', '.join(missing)}.")

    try:
        parsed_timestamp = parse_gainz_datetime(timestamp)
    except (TypeError, ValueError):
        raise ValueError(f"{prefix}enter a valid timestamp.")

    try:
        parsed_quantity = float(quantity)
        parsed_usd_spot = float(usd_spot)
    except (TypeError, ValueError):
        raise ValueError(f"{prefix}quantity and USD spot must be numbers.")

    if parsed_quantity <= 0:
        raise ValueError(f"{prefix}quantity must be greater than zero.")

    if parsed_usd_spot < 0:
        raise ValueError(f"{prefix}USD spot cannot be negative.")

    transaction_class = Buy if trans_type == "buy" else Sell
    return transaction_class(
        trans_type=trans_type,
        time_stamp=parsed_timestamp,
        quantity=parsed_quantity,
        usd_spot=parsed_usd_spot,
        symbol=symbol,
        source=MANUAL_TRANSACTION_SOURCE,
    )


def _manual_batch_rows(form_data):
    types = form_data.getlist("manual_type[]")
    timestamps = form_data.getlist("manual_timestamp[]")
    symbols = form_data.getlist("manual_symbol[]")
    quantities = form_data.getlist("manual_quantity[]")
    usd_spots = form_data.getlist("manual_usd_spot[]")
    row_count = max(
        len(types),
        len(timestamps),
        len(symbols),
        len(quantities),
        len(usd_spots),
    )
    rows = []

    for index in range(row_count):
        rows.append({
            "row_number": index + 1,
            "type": (types + [""] * row_count)[index],
            "timestamp": (timestamps + [""] * row_count)[index],
            "symbol": (symbols + [""] * row_count)[index],
            "quantity": (quantities + [""] * row_count)[index],
            "usd_spot": (usd_spots + [""] * row_count)[index],
        })

    return rows


def _format_modified_time(timestamp):
    if not timestamp:
        return "N/A"

    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %I:%M %p")


def _current_save_summary(transactions, refresh=False):
    saves = transactions.load_saves() if refresh else list(getattr(transactions, "saves", []) or [])
    current_view = getattr(transactions, "view", "") or ""
    current_save = next((save for save in saves if save["value"] == current_view), None)

    if current_save is None and saves:
        current_save = saves[-1]

    revision = getattr(transactions, "revision_num", None)
    if (revision is None or revision == 0) and current_save:
        revision = current_save.get("revision_num") or revision

    return {
        "revision": revision or 0,
        "save_count": len(saves),
        "current_file": current_save["value"] if current_save else "Unsaved session",
        "current_name": os.path.basename(current_save["value"]) if current_save else "Unsaved session",
        "current_description": current_save["description"] if current_save else "",
        "current_modified": _format_modified_time(current_save["modified_time"]) if current_save else "N/A",
        "recent_saves": [
            {
                "file": save["value"],
                "name": os.path.basename(save["value"]),
                "description": save["description"] or "",
                "revision": save.get("revision_num") or "",
                "modified": _format_modified_time(save.get("modified_time")),
            }
            for save in reversed(saves[-5:])
        ],
    }


def _support_preview(parser, counts, questions, failures, error_code=None):
    from app_version import APP_VERSION

    # Construct from constants and counts only. Never sanitize a raw response or exception for sharing.
    supported = {"cashapp", "coinbase", "coinbase_raw", "ledger_live", "gdax", "generic", "mapped"}
    allowed_codes = {
        "NONE",
        "INPUT_REVIEW",
        "MAPPING_REQUIRED",
        "AMBIGUOUS_DATE",
        "SOURCE_FAILURE",
        "UNREADABLE_CSV",
    }
    parser = parser if isinstance(parser, str) and parser in supported else "unknown"
    def count(value):
        return value if type(value) is int and value >= 0 else "unknown"

    normalized_code = str(error_code or "").upper()
    if normalized_code in allowed_codes and normalized_code != "NONE":
        code = normalized_code
    elif failures:
        code = "INPUT_REVIEW"
    else:
        code = "NONE"
    return "\n".join([
        f"BasisTrace {APP_VERSION}", f"Last parser: {parser}",
        f"Imported source rows: {count(counts.get('imported'))}",
        f"Unresolved source rows: {count(counts.get('unresolved'))}",
        f"Unverified files: {count(counts.get('unavailable_sources'))}",
        f"Questions awaiting answers: {count(questions)}",
        f"Error code: {code}",
    ])


def _quiet_months(days):
    # Only name complete calendar months between observed rows, never infer missing transactions.
    months = sorted({day.year * 12 + day.month - 1 for day in days})
    def label(index):
        year, month = divmod(index, 12)
        return f"{year:04d}-{month + 1:02d}"

    return [
        label(start + 1) if end == start + 2 else f"{label(start + 1)} to {label(end - 1)}"
        for start, end in zip(months, months[1:]) if end > start + 1
    ]


def _data_source_summary(transactions):
    cache_key = (
        id(transactions),
        getattr(transactions, "revision_num", None),
        len(getattr(transactions, "transactions", []) or []),
        len(getattr(transactions, "import_warnings", []) or []),
        len(getattr(transactions, "import_warning_reviews", []) or []),
        len(getattr(transactions, "import_receipts", []) or []),
    )
    if (
        getattr(transactions, "_cached_data_summary_key", None) == cache_key
        and hasattr(transactions, "_cached_data_summary_val")
    ):
        return transactions._cached_data_summary_val

    from app.services.import_warning_service import _comparable_datetime
    source_counter = Counter()
    type_counter = Counter()
    source_ranges = {}
    source_transaction_count = 0

    for transaction in getattr(transactions, "transactions", []):
        source = str(getattr(transaction, "source", "") or "").strip()
        if source.startswith("Gainz professional basis adjustment "):
            continue
        documented_prefix = "Gainz professional documented disposition from "
        if source.startswith(documented_prefix):
            source = source[len(documented_prefix):].strip()
        source = source or "Manual / Unknown"
        source_transaction_count += 1
        source_counter[source] += 1
        type_counter[getattr(transaction, "trans_type", "unknown")] += 1
        timestamp = getattr(transaction, "time_stamp", None)
        if timestamp is not None:
            if hasattr(timestamp, "to_pydatetime"):
                timestamp = timestamp.to_pydatetime()
            if isinstance(timestamp, date) and not isinstance(timestamp, datetime):
                timestamp = datetime.combine(timestamp, time.min)
            if hasattr(timestamp, "replace"):
                try:
                    timestamp = timestamp.replace(tzinfo=None)
                except TypeError:
                    pass
            source_ranges.setdefault(source, []).append(timestamp)

    source_overlaps = detect_source_overlaps(transactions)
    overlapped_sources = sources_with_overlaps(source_overlaps)
    sources = []
    source_labels = {source: f"File {index}" for index, source in enumerate(source_counter, 1)}
    for source, count in source_counter.most_common():
        exists = os.path.exists(str(source))
        is_gainz_source = (
            str(source).startswith("Gainz App")
            or "Converted in Gainz App" in str(source)
            or "Reclassified in Gainz App" in str(source)
        )
        timestamps = source_ranges.get(source, [])
        date_range = "N/A"
        if timestamps:
            first = min(timestamps)
            last = max(timestamps)
            if hasattr(first, "strftime") and hasattr(last, "strftime"):
                date_range = f"{first.strftime('%Y-%m-%d')} to {last.strftime('%Y-%m-%d')}"
            else:
                date_range = f"{first} to {last}"
        days = [parsed.date() for value in timestamps if (parsed := _comparable_datetime(value))]
        sources.append({
            "alias": source_labels[source],
            "first_day": min(days).isoformat() if days else "",
            "last_day": max(days).isoformat() if days else "",
            "quiet_months": _quiet_months(days),
            "source": source,
            "name": os.path.basename(str(source)) if source != "Manual / Unknown" else source,
            "count": count,
            "status": (
                "Potential overlap"
                if source in overlapped_sources
                else "Available" if exists else "Generated in BasisTrace" if is_gainz_source else "Not found"
            ),
            "is_file": exists,
            "is_gainz_source": is_gainz_source,
            "has_overlap": source in overlapped_sources,
            "date_range": date_range,
        })
    sources.sort(key=lambda item: int(str(item["alias"]).split()[-1]))

    import_warnings = getattr(transactions, "import_warnings", []) or []
    from app.services.input_integrity_service import input_integrity_issues
    from app.services.source_controls_service import source_coverage
    integrity_issues = input_integrity_issues(transactions)
    coverage = source_coverage(transactions)
    row_accounting = {
        key: sum(source.get("row_counts", {}).get(key, 0) for source in coverage)
        for key in ("imported", "intentional", "duplicate", "unresolved")
    }
    row_accounting["unavailable_sources"] = sum("row_counts" not in source for source in coverage)
    warning_rows = import_warning_review_rows(import_warnings, transactions=transactions)
    unresolved_warning_rows = unresolved_import_warning_rows(transactions)
    unreviewed_warning_rows = [row for row in warning_rows if not row.get("decision")]
    questions = {}
    aliases = {item["name"]: item["alias"] for item in sources}
    for row in unreviewed_warning_rows:
        source = row["source"]
        alias = aliases.get(source, source)
        row["source_alias"] = alias
        year = row["event_day"][:4]
        question = review_category(row)
        key = (alias, year if year.isdigit() else "Date unknown", question)
        questions[key] = questions.get(key, 0) + 1
    coverage_lines = []
    for item in sources:
        line = f"{item['alias']}: {item['name']} | {item['date_range']}"
        if item["quiet_months"]:
            line += " | No recorded activity: " + ", ".join(item["quiet_months"])
        coverage_lines.append(line)
    candidate_lines = []
    for row in unreviewed_warning_rows:
        match = row.get("transfer_match") or {}
        if match.get("match_found"):
            counterpart = "receive(s)" if str(row.get("row_type") or "") == "Send" else "withdrawal(s)"
            candidate_lines.append(
                f"{row['source_alias']} ({row['source']}) row {row['row']}: {match['candidate_count']} possible "
                f"{counterpart} of similar quantity within {match['window_days']} days. "
                f"Nearest: {aliases.get(match['source'], match['source'])} ({match['source']}), {match['date']}."
            )
    from app.services.custody_map_service import build_custody_transfer_map
    custody_map = build_custody_transfer_map(transactions, sources, warning_rows)
    all_economics_rows = get_import_economics_rows(transactions)
    economics_rows = []
    for row in reversed(all_economics_rows):
        economics_source = str(row.get("source_file") or "")
        if economics_source.startswith("Gainz professional basis adjustment "):
            continue
        timestamp = row.get("date")
        if hasattr(timestamp, "strftime"):
            timestamp = timestamp.strftime("%Y-%m-%d %H:%M:%S")
        trans_type = str(row.get("transaction_type") or "").lower()
        economics_rows.append({
            **row,
            "date": str(timestamp or ""),
            "source_file": _safe_filename(row.get("source_file")) or "Manual / Unknown",
            "source_row": row.get("source_row") or "N/A",
            "total_label": (
                "Total cost"
                if trans_type == 'buy'
                else 'Source incoming value (basis unconfirmed)' if trans_type == 'receive'
                else 'Source transfer value (not proceeds)' if trans_type == 'send'
                else "Net proceeds" if trans_type == 'sell' else "Net USD value"
            ),
        })
        if len(economics_rows) >= 12:
            break

    import_receipts = []
    for receipt in list(getattr(transactions, "import_receipts", []) or [])[-25:]:
        display_receipt = dict(receipt)
        display_receipt["source_name"] = os.path.basename(str(receipt.get("source") or "")) or "Unknown source"
        import_receipts.append(display_receipt)

    summary = {
        "transaction_count": source_transaction_count,
        "coverage_lines": coverage_lines,
        "candidate_lines": candidate_lines,
        "custody_map": custody_map,
        "asset_count": len(getattr(transactions, "assets", set())),
        "link_count": len(getattr(transactions, "links", set())),
        "source_count": len(sources),
        "source_overlaps": source_overlaps,
        "source_overlap_count": len(source_overlaps),
        "sources": sources,
        "type_counts": {
            "buy": type_counter.get("buy", 0),
            "sell": type_counter.get("sell", 0),
            "send": type_counter.get("send", 0),
            "receive": type_counter.get("receive", 0),
        },
        "import_warnings": import_warnings,
        "import_warning_rows": warning_rows,
        "unresolved_import_warning_rows": unresolved_warning_rows,
        "unresolved_import_warning_count": len(unresolved_warning_rows),
        "unreviewed_import_warning_rows": unreviewed_warning_rows,
        "question_groups": [
            dict(alias=alias, year=year, question=question, count=count)
            for (alias, year, question), count in questions.items()
        ],
        "unreviewed_import_warning_count": len(unreviewed_warning_rows),
        "pending_questions": review_count_summary(unreviewed_warning_rows),
        "import_economics_count": len(all_economics_rows),
        "import_economics_warning_count": sum(
            1
            for row in all_economics_rows
            if str(row.get("economic_warning") or "").strip()
        ),
        "input_reliability_failure_count": len(integrity_issues),
        "input_integrity_issues": integrity_issues,
        "import_receipts": import_receipts,
        "import_receipt_count": len(getattr(transactions, "import_receipts", []) or []),
        "row_accounting": row_accounting,
        "support_preview": _support_preview(
            (getattr(transactions, "last_import_result", None) or {}).get("parser"),
            row_accounting,
            len(unreviewed_warning_rows),
            len(integrity_issues),
            error_code=(getattr(transactions, "last_import_result", None) or {}).get("error_code"),
        ),
        "import_economics_rows": economics_rows,
    }
    transactions._cached_data_summary_key = cache_key
    transactions._cached_data_summary_val = summary
    return summary


def _public_import_result(result):
    public_result = dict(result or {})
    for key in [name for name in public_result if str(name).startswith("_")]:
        public_result.pop(key, None)
    file_path = public_result.pop("file_path", None)
    if file_path and "filename" not in public_result:
        public_result["filename"] = _safe_filename(file_path)

    if "files" in public_result:
        public_files = []
        for item in public_result.get("files", []) or []:
            public_item = dict(item)
            item_path = public_item.pop("file_path", None)
            if item_path and "filename" not in public_item:
                public_item["filename"] = _safe_filename(item_path)
            public_files.append(public_item)
        public_result["files"] = public_files

    if public_result.get("mapping_required"):
        public_result["warning_rows"] = []
    else:
        public_result["warning_rows"] = import_warning_review_rows(public_result.get("warnings", []))

    return public_result


def _public_import_response(transactions, result):
    public_result = _public_import_result(result)
    public_result["data_summary"] = _data_source_summary(transactions)
    if not result.get('mapping_required') and not result.get('native_preview_required'):
        public_result['revision'] = transactions.revision_num
    return public_result


def _ensure_fifo_after_data_change(transactions, result, reason):
    if result.get("mapping_required") or result.get("imported_count", 0) <= 0:
        return result

    auto_link_result = AutoLinkService().ensure_default_fifo_links(
        transactions,
        reason=reason,
    )
    result["auto_link"] = public_auto_link_result(auto_link_result)
    return result


def _import_error_response(action):
    current_app.logger.exception("Import failed while handling %s.", action)
    return jsonify({
        "error": "BasisTrace could not complete that import. Review the file format and try again."
    }), 400


def _remove_data_source(transactions, source):
    source = str(source or "")
    original_transactions = list(getattr(transactions, "transactions", []))
    removed_transactions = [
        transaction
        for transaction in original_transactions
        if str(getattr(transaction, "source", "") or "Manual / Unknown") == source
    ]

    if not removed_transactions:
        return {
            "removed_count": 0,
            "source": source,
            "source_name": os.path.basename(source) or source or "Manual / Unknown",
        }

    removed_ids = {id(transaction) for transaction in removed_transactions}
    removed_links = {
        link
        for transaction in removed_transactions
        for link in getattr(transaction, "links", [])
    }

    remaining_transactions = [
        transaction
        for transaction in original_transactions
        if id(transaction) not in removed_ids
    ]

    for transaction in remaining_transactions:
        transaction.links = [
            link
            for link in getattr(transaction, "links", [])
            if (
                link not in removed_links
                and id(getattr(link, "buy", None)) not in removed_ids
                and id(getattr(link, "sell", None)) not in removed_ids
            )
        ]
        transaction.update_linked_transactions()
        transaction.set_multi_link()

    transactions.transactions = remaining_transactions
    transactions.conversions = [
        conversion
        for conversion in getattr(transactions, "conversions", [])
        if str(getattr(conversion, "source", "") or "") != source
    ]
    clear_import_warnings_for_source(transactions, source)
    transactions.import_receipts = [
        receipt
        for receipt in getattr(transactions, "import_receipts", []) or []
        if str(receipt.get("source") or "") != str(source)
    ]

    return {
        "removed_count": len(removed_transactions),
        "source": source,
        "source_name": os.path.basename(source) or source or "Manual / Unknown",
    }


@blueprint.route('/', methods=['GET', 'POST'])
@login_required
def import_wizard():
    transactions = current_app.config['transactions']
    manual_trans = ManualTransaction()
    current_holdings = CurrentHoldings()
    guided_import = str(request.args.get("guided") or "").lower() in ("1", "true", "yes")
    guided_add_source = guided_import and str(request.args.get("add") or "").lower() in ("1", "true", "yes")

    if 'current_holdings' not in session:
        session['current_holdings'] = []

    # if file is uploaded add new transactions
    if request.method == 'POST':
        # Import from CSV File
        if 'file' in request.files:
            file = request.files['file']
            if file and file.filename:
                review_columns = request.form.get("review_columns") in ("1", "true", "on", "yes")
                session.pop("pending_import_file_path", None)
                session.pop("pending_mapping_digest", None)
                session.pop("pending_mapping_preview", None)
                old_payload = session.pop("pending_import_payload_path", None)
                if old_payload:
                    try:
                        os.remove(old_payload)
                    except FileNotFoundError:
                        pass
                try:
                    result = ImportService(current_app.config['UPLOAD_FOLDER']).import_upload(
                        file,
                        transactions,
                        review_columns=review_columns,
                    )
                except SourceFilenameConflict as exc:
                    return jsonify({"error": str(exc)}), 409
                except Exception:
                    return _import_error_response("uploaded CSV")
                if result.get("mapping_required") or result.get("native_preview_required"):
                    session["pending_import_file_path"] = result["file_path"]
                    if result.get('mapping_required'):
                        mapping = result['mapping']
                        session['pending_mapping_digest'] = mapping.pop('_source_sha256')
                        mapping.pop('_normalized_rows', None)
                        mapping['source_digest'] = session['pending_mapping_digest']
                    if result.get("_prepared_payload_path"):
                        session["pending_import_payload_path"] = result["_prepared_payload_path"]
                        result["preview_id"] = _preview_id(session["pending_import_payload_path"])
                else:
                    result = _ensure_fifo_after_data_change(
                        transactions,
                        result,
                        "import",
                    )
                return jsonify(_public_import_response(transactions, result))

        # Current holdings
        if current_holdings.validate_on_submit():
            pass

        if "manual_batch_submit" in request.form:
            rows = [
                row
                for row in _manual_batch_rows(request.form)
                if not _manual_row_is_blank(row)
            ]

            if not rows:
                return redirect(
                    url_for(
                        'import_transactions_blueprint.import_wizard',
                        manual_error="Enter at least one manual transaction.",
                    ) + '#manual-transactions'
                )

            try:
                manual_transactions = [
                    _manual_transaction_from_values(row, row.get("row_number"))
                    for row in rows
                ]
            except ValueError as exc:
                return redirect(
                    url_for(
                        'import_transactions_blueprint.import_wizard',
                        manual_error=str(exc),
                    ) + '#manual-transactions'
                )

            transactions.transactions.extend(manual_transactions)
            count = len(manual_transactions)
            transactions.save(
                description=f"Manually Added {count} Transaction{'s' if count != 1 else ''}"
            )
            AutoLinkService().ensure_default_fifo_links(
                transactions,
                reason="manual transaction update",
            )
            return redirect(
                url_for(
                    'import_transactions_blueprint.import_wizard',
                    manual_added=count,
                ) + '#manual-transactions'
            )

        if manual_trans.validate_on_submit():
            trans = _manual_transaction_from_values({
                "type": manual_trans.type.data,
                "timestamp": manual_trans.timestamp.data,
                "symbol": manual_trans.symbol.data,
                "quantity": manual_trans.quantity.data,
                "usd_spot": manual_trans.usd_spot.data,
            })

            transactions.transactions.append(trans)
            transactions.save(description="Manually Added Transaction")
            AutoLinkService().ensure_default_fifo_links(
                transactions,
                reason="manual transaction update",
            )
            return redirect(
                url_for(
                    'import_transactions_blueprint.import_wizard',
                    manual_added=1,
                ) + '#manual-transactions'
            )

    data_summary = _data_source_summary(transactions)
    investigation_plan = build_investigation_plan(transactions, data_summary)
    compare = request.args.get('compare') if guided_import else None
    if compare and not guided_add_source:
        event = next((r for r in data_summary['unreviewed_import_warning_rows']
                      if r.get('transfer_match', {}).get('match_found')
                      and comparison_key(transactions, r) == compare), None)
        if not guided_sources_complete(transactions):
            event = None
        return render_template(
            'compare_movement.html', guided_import=True, first_import_warning=event,
            data_summary=data_summary, comparison_id=compare, provider=readable_provider_name,
        ), 200 if event else 409
    return render_template(
        'import_transactions.html',
        manual_trans=manual_trans,
        current_holdings=current_holdings,
        save_summary=_current_save_summary(transactions),
        data_summary=data_summary,
        investigation_plan=investigation_plan,
        guided_import=guided_import,
        guided_add_source=guided_add_source,
        saved_review=session.pop('guided_saved_review', None),
        reopened_review=session.pop('guided_reopened_review', False),
        undo_token=session.get('guided_undo_token'),
        guided_sources_complete=guided_sources_complete(transactions),
        local_ai=get_local_ai_status(),
    )


@blueprint.route('/guided/complete_sources', methods=['POST'])
@login_required
def complete_guided_sources():
    transactions = current_app.config['transactions']
    summary = _data_source_summary(transactions)
    if not summary["transaction_count"]:
        return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1))
    if summary["input_reliability_failure_count"]:
        return redirect(url_for(
            'import_transactions_blueprint.import_wizard',
            guided=1,
            source_status='review_required',
        ))

    mark_guided_sources_complete(transactions)
    interview = build_guided_interview(transactions)
    return redirect(interview["active_stage"]["url"])


@blueprint.route('/guided/research', methods=['POST'])
@login_required
def continue_research():
    transactions = current_app.config['transactions']
    session['gainz_research_mode'] = True
    return_to = request.form.get('return_to', '')
    if return_to.startswith('/') and not return_to.startswith('//') and '\\' not in return_to:
        session['gainz_research_return'] = return_to
    session.modified = True
    destination = request.form.get('destination')
    if destination in {'evidence', 'packet', 'gaps', 'results'}:
        has_scope = any(
            row.get('evidence_type') == 'review_scope'
            for row in getattr(transactions, 'tax_evidence_records', []) or []
        )
        holdings_rows = get_multi_asset_holdings_reconciliation_table_data(transactions)
        needs_holdings = any(len(r) > 6 and r[6] == 'Needs declared holdings' for r in holdings_rows)
        if not has_scope and needs_holdings:
            transactions.set_tax_evidence_record(
                year=None,
                evidence_type='review_scope',
                evidence_label='Review year and balance cutoff',
                notes=json.dumps({
                    'target_year': None,
                    'balance_cutoff': None,
                    'balance_unverified': True,
                    'holdings_status': 'unknown',
                }),
            )
            transactions.save(description='Recorded unknown holdings status while continuing evidence review')
    if destination == 'holdings':
        return redirect(url_for('holdings_accounting_blueprint.holdings_accounting', guided=1, mode='declare'))
    if destination == 'gaps':
        return redirect(url_for('export_blueprint.review_queue', guided=1))
    if destination == 'results':
        return redirect(url_for('results_blueprint.index', guided=1))
    return redirect(url_for('export_blueprint.index' if destination == 'packet' else 'tax_filing_review_blueprint.index', guided=1))


@blueprint.route('/investigation_action', methods=['POST'])
@login_required
def investigation_action():
    """Apply a strictly research-only outcome to a grouped investigation (never classifies)."""
    transactions = current_app.config['transactions']
    group_id = str(request.form.get('group_id') or '').strip()
    action = str(request.form.get('action') or '').strip()
    allowed_actions = {
        'request_statement': ('unknown_needs_research', 'Added to your records checklist'),
        'mark_followup': ('unknown_needs_research', 'Marked group for follow-up'),
        'ask_cpa': ('sent_to_cpa', 'Added to your CPA questions'),
    }
    if not group_id or action not in allowed_actions:
        return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1))

    summary = _data_source_summary(transactions)
    plan = build_investigation_plan(transactions, summary)
    group = next((g for g in plan.get('groups', []) if g.get('group_id') == group_id), None)
    if group is None:
        return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1, changed=1))

    decision, label = allowed_actions[action]
    raw_reviews = getattr(transactions, 'import_warning_reviews', None) or []
    was_dict = isinstance(raw_reviews, dict)
    if was_dict:
        reviews_list = [{'warning': k, **(v if isinstance(v, dict) else {'decision': v})} for k, v in raw_reviews.items()]
    else:
        reviews_list = [dict(item) for item in raw_reviews if isinstance(item, dict)]
    affected = 0
    note = (
        f"{label}: {group.get('title', '')}. "
        f"Range: {group.get('earliest_date', 'unknown')} to {group.get('latest_date', 'unknown')}. "
        "No transaction was classified as a sale, income, owned transfer, or zero basis."
    )
    target_raws = [str(r) for r in (group.get('affected_warning_raws') or []) if r]
    if target_raws:
        if any(item.get('warning') in target_raws for item in reviews_list):
            return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1, changed=1))
        ts_now = datetime.utcnow().isoformat(timespec='seconds') + 'Z'
        for raw in target_raws:
            reviews_list.append({
                'warning': raw,
                'decision': decision,
                'decision_label': label,
                'note': note,
                'group_id': group_id,
                'updated_at': ts_now,
            })
            affected += 1

    if affected:
        transactions.import_warning_reviews = reviews_list
        try:
            transactions.save(description=f"Recorded research-only action ({action}) for {affected} event(s) in {group_id}")
        except Exception:
            transactions.import_warning_reviews = raw_reviews
            return 'Checklist not saved. Check local storage and return to the plan.', 500
        token = f"grp-{group_id}-{transactions.revision_num}"
        session['guided_undo_token'] = token
        session['guided_group_undo'] = {'token': token, 'group_id': group_id, 'count': affected, 'revision': transactions.revision_num}
        session['guided_saved_review'] = f"{label} ({affected} event{'s' if affected != 1 else ''}). No provider or CPA was contacted"
        session.modified = True

    return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1))


@blueprint.route('/provider_check', methods=['POST'])
@login_required
def provider_check():
    """Save optional user note on missing exchanges/wallets (never infers ownership)."""
    transactions = current_app.config['transactions']
    answer = str(request.form.get('missing_accounts_answer') or '').strip()
    note = str(request.form.get('missing_accounts_note') or '').strip()[:500]
    session['gainz_provider_check'] = {'answer': answer, 'note': note}
    session.modified = True
    if answer == 'dont_remember':
        session['guided_saved_review'] = "Noted: unsure if other accounts existed (no ownership inferred)"
    elif note:
        session['guided_saved_review'] = "Saved missing-account note for research"
    return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1))


@blueprint.route('/exit_demo', methods=['POST'])
@login_required
def exit_demo():
    """Clear demo mode cleanly and start a fresh empty workspace so real files never mix with demo records."""
    transactions = current_app.config['transactions']
    transactions.transactions = []
    transactions.import_warnings = []
    transactions.import_warning_reviews = {}
    transactions.import_receipts = []
    transactions.tax_evidence_records = []
    transactions.tax_year_records = []
    if hasattr(transactions, 'holdings'):
        transactions.holdings = {}
    transactions.save(description="Exited demo mode and started clean empty review")
    for key in ('gainz_demo_mode', 'gainz_demo_kind', 'gainz_conservative_unlocked_items', 'guided_undo_token', 'guided_group_undo'):
        session.pop(key, None)
    session.modified = True
    return redirect(url_for('import_transactions_blueprint.import_wizard', guided=1))


@blueprint.route('/mapping_preview', methods=['POST'])
@login_required
def mapping_preview():
    file_path = session.get("pending_import_file_path")
    if not file_path or not os.path.exists(file_path):
        return jsonify({"error": "Upload a CSV before mapping columns."}), 400

    data = request.get_json(silent=True) or {}
    if not session.get('pending_mapping_digest') or data.get('source_digest') != session['pending_mapping_digest']:
        return jsonify(error='Upload the current CSV again before mapping columns.'), 409
    session.pop('pending_mapping_preview', None)
    header_row = data.get("header_row") or 1
    data_start_row = data.get("data_start_row")
    service = ImportService(current_app.config['UPLOAD_FOLDER'])
    transactions = current_app.config['transactions']
    try:
        if 'column_mapping' in data:
            preview = service.review_mapped_file(file_path, transactions, header_row, data['column_mapping'],
                                                 data_start_row, data['source_digest'])
            session['pending_mapping_preview'] = preview['preview_id']
            return jsonify(preview=preview)
        analysis = service.analyze_import_file(file_path, header_row=header_row, data_start_row=data_start_row)
        if analysis.pop('_source_sha256') != data['source_digest']:
            raise MappingReviewError('The source changed. Upload it again before reviewing.')
        analysis.pop('_normalized_rows', None)
        analysis['source_digest'] = data['source_digest']
        propose_layout(transactions, analysis)
    except MappingReviewError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        return _import_error_response("CSV preview")
    return jsonify({"mapping": analysis})


@blueprint.route('/ask_movement', methods=['POST'])
@login_required
def ask_movement():
    data = request.get_json(silent=True) or {}
    question = str(data.get("question") or "").strip()
    warning_raw = str(data.get("warning_raw") or "").strip()
    if not question:
        return jsonify({
            "supported": False,
            "abstained": True,
            "answer": ABSTENTION_MESSAGE,
            "citations": [],
            "guides": [],
            "mode": "empty",
        })

    disallowed, refusal_reason = is_disallowed_tax_advice_query(question)
    if disallowed:
        return jsonify({
            "supported": False,
            "abstained": True,
            "refused": True,
            "reason": refusal_reason,
            "answer": TAX_ADVICE_REFUSAL_MESSAGE,
            "citations": [],
            "guides": [],
            "mode": "refused",
        })

    transactions = current_app.config['transactions']
    summary = _data_source_summary(transactions)
    warning_rows = summary.get("import_warning_rows") or []
    selected = None
    if warning_raw:
        selected = next((row for row in warning_rows if str(row.get("raw") or "") == warning_raw), None)
    if selected is None:
        selected = summary.get("first_import_warning")

    context_rows = []
    if isinstance(selected, dict):
        row_ctx = {
            "source_alias": selected.get("source_alias") or selected.get("source") or "Source",
            "row": selected.get("row") if selected.get("row") is not None else "unknown",
            "row_type": selected.get("row_type") or "",
            "asset": selected.get("asset") or "",
            "quantity": selected.get("quantity") or "",
            "event_day": selected.get("event_day") or "",
            "concerns": "; ".join(str(c) for c in (selected.get("concerns") or [])),
        }
        match = selected.get("transfer_match") or {}
        if match.get("match_found"):
            row_ctx["transfer_match"] = (
                f"{match.get('quantity', '')} {match.get('asset', '')} on {match.get('date', '')} "
                f"in {match.get('source', '')} (candidate_count={match.get('candidate_count', 1)})"
            )
        context_rows.append(row_ctx)

    movement_context = {
        "rows": context_rows,
        "coverage": [
            {
                "alias": src.get("alias") or "",
                "first_day": src.get("first_day") or "",
                "last_day": src.get("last_day") or "",
            }
            for src in (summary.get("sources") or [])
            if src.get("alias")
        ],
    }

    guides = retrieve_local_guide_excerpts(question, limit=2)
    if get_local_ai_status()["ready"]:
        result = answer_movement_question(question, movement_context)
        result["guides"] = guides
        result["mode"] = "local_llm"
        return jsonify(result)

    if guides:
        return jsonify({
            "supported": True,
            "abstained": False,
            "answer": guides[0]["excerpt"],
            "citations": [{"type": "guide", "ref": f"guide:{g['guide_slug']}"} for g in guides],
            "guides": guides,
            "mode": "local_guides",
        })

    return jsonify({
        "supported": False,
        "abstained": True,
        "answer": ABSTENTION_MESSAGE,
        "citations": [],
        "guides": [],
        "mode": "local_guides",
    })


@blueprint.route('/propose_mapping', methods=['POST'])
@login_required
def propose_mapping():
    file_path = session.get("pending_import_file_path")
    if not file_path or not os.path.exists(file_path):
        return jsonify({"error": "Upload a CSV before requesting a column suggestion."}), 400

    data = request.get_json(silent=True) or {}
    if not session.get('pending_mapping_digest') or data.get('source_digest') != session['pending_mapping_digest']:
        return jsonify(error='Upload the current CSV again before requesting a column suggestion.'), 409

    header_row = data.get("header_row") or 1
    data_start_row = data.get("data_start_row")
    service = ImportService(current_app.config['UPLOAD_FOLDER'])
    try:
        analysis = service.analyze_import_file(file_path, header_row=header_row, data_start_row=data_start_row)
        if analysis.get('_source_sha256') != data['source_digest']:
            raise MappingReviewError('The source changed. Upload it again before requesting a column suggestion.')
    except MappingReviewError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        return _import_error_response("CSV mapping suggestion")

    proposal = propose_unfamiliar_csv_mapping(
        analysis.get('sample_rows', []),
        analysis.get('columns', []),
    )
    return jsonify(proposal=proposal, local_ai=get_local_ai_status())


@blueprint.route('/folder_review', methods=['POST'])
@login_required
def folder_import():
    case = current_app.config['transactions']
    files = request.files.getlist('files')
    tokens = request.form.getlist('token')
    try:
        result = folder_review(files, tokens, case, current_app.config['UPLOAD_FOLDER'], current_app.secret_key)
        if tokens:
            _ensure_fifo_after_data_change(case, result, 'folder import')
            result['revision'] = case.revision_num
            # A receipt failure must not imply that the committed batch needs retrying.
            result['can_confirm_sources'] = False
            try:
                summary = _data_source_summary(case)
                result['data_summary'] = summary
                result['can_confirm_sources'] = bool(
                    summary['transaction_count'] and not summary['input_reliability_failure_count']
                )
            except Exception:
                current_app.logger.warning('Folder saved; source review required before continuing.')
        return jsonify(result)
    except BatchChanged as exc:
        return jsonify(error=str(exc)), 409
    except Exception:
        return _import_error_response('folder review')


@blueprint.route('/mapped_import', methods=['POST'])
@login_required
def mapped_import():
    file_path = session.get("pending_import_file_path")
    if not file_path or not os.path.exists(file_path):
        return jsonify({"error": "Upload a CSV before mapping columns."}), 400

    data = request.get_json(silent=True) or {}
    if (not session.get('pending_mapping_preview') or data.get('preview_id') != session['pending_mapping_preview']
            or data.get('source_digest') != session.get('pending_mapping_digest')):
        return jsonify(error='Review the interpreted rows before importing.'), 409
    header_row = data.get("header_row") or 1
    data_start_row = data.get("data_start_row")
    column_mapping = data.get("column_mapping") or {}

    transactions = current_app.config['transactions']
    try:
        result = ImportService(current_app.config['UPLOAD_FOLDER']).review_mapped_file(
            file_path,
            transactions,
            header_row=header_row,
            column_mapping=column_mapping,
            data_start_row=data_start_row,
            source_digest=data['source_digest'],
            confirmation=data['preview_id'],
        )
    except MappingReviewError as exc:
        return jsonify(error=str(exc)), 409
    except Exception:
        return _import_error_response("mapped CSV")

    if not result.get("mapping_required"):
        session.pop("pending_import_file_path", None)
        session.pop("pending_mapping_digest", None)
        session.pop("pending_mapping_preview", None)
        result = _ensure_fifo_after_data_change(
            transactions,
            result,
            "mapped import",
        )

    return jsonify(_public_import_response(transactions, result))


def _preview_id(path):
    payload = Path(path)
    return sha256(payload.name.encode() + payload.read_bytes()).hexdigest()


@blueprint.route('/cancel_native_import', methods=['POST'])
@login_required
def cancel_native_import():
    payload = session.get("pending_import_payload_path")
    data = request.get_json(silent=True) or {}
    if session.get('pending_mapping_digest') and data.get('source_digest') == session['pending_mapping_digest']:
        session.pop('pending_mapping_digest')
        session.pop('pending_mapping_preview', None)
        session.pop('pending_import_file_path', None)
        return jsonify(cancelled=True)
    if not payload or not Path(payload).is_file() or data.get("preview_id") != _preview_id(payload):
        return jsonify(error="This preview is no longer current. Refresh before continuing."), 409
    Path(payload).unlink()
    session.pop("pending_import_payload_path", None)
    session.pop("pending_import_file_path", None)
    return jsonify(cancelled=True)


@blueprint.route('/confirm_native_import', methods=['POST'])
@login_required
def confirm_native_import():
    file_path = session.get("pending_import_file_path")
    payload_path = session.get("pending_import_payload_path")
    if not file_path or not os.path.exists(file_path) or not payload_path:
        return jsonify({"error": "Upload and review the native CSV before confirming import."}), 400

    data = request.get_json(silent=True) or {}
    if not Path(payload_path).is_file() or data.get('preview_id') != _preview_id(payload_path):
        return jsonify(error="This preview changed. Review the current file before importing."), 409
    transactions = current_app.config['transactions']
    try:
        result = ImportService(current_app.config['UPLOAD_FOLDER']).import_native_payload(
            payload_path,
            transactions,
        )
    except Exception:
        return _import_error_response("reviewed native CSV")

    session.pop("pending_import_file_path", None)
    session.pop("pending_import_payload_path", None)
    result = _ensure_fifo_after_data_change(transactions, result, "native source import")
    return jsonify(_public_import_response(transactions, result))


@blueprint.route('/demo', methods=['POST'])
@login_required
def import_demo_data():
    transactions = current_app.config['transactions']
    try:
        result = ImportService(current_app.config['UPLOAD_FOLDER']).import_demo_data(
            transactions,
            repo_root=resource_dir(),
        )
    except Exception:
        return _import_error_response("demo data")
    session['gainz_demo_mode'] = True
    session['gainz_demo_kind'] = 'basic'
    session.modified = True
    result = _ensure_fifo_after_data_change(
        transactions,
        result,
        "demo data import",
    )
    return jsonify(_public_import_response(transactions, result))


@blueprint.route('/demo_missing_basis', methods=['POST'])
@login_required
def import_missing_basis_demo():
    transactions = current_app.config['transactions']
    try:
        result = ImportService(current_app.config['UPLOAD_FOLDER']).import_missing_basis_demo(
            transactions,
            repo_root=resource_dir(),
        )
    except Exception:
        return _import_error_response("missing-basis demo data")
    session['gainz_demo_mode'] = True
    session['gainz_demo_kind'] = 'missing_basis'
    session.modified = True
    result = _ensure_fifo_after_data_change(
        transactions,
        result,
        "missing-basis demo import",
    )
    return jsonify(_public_import_response(transactions, result))


@blueprint.route('/remove_source', methods=['POST'])
@login_required
def remove_source():
    data = request.get_json(silent=True) or {}
    source = data.get("source")

    if not source:
        return jsonify({"error": "Choose a data source to remove."}), 400

    transactions = current_app.config['transactions']
    result = _remove_data_source(transactions, source)

    if result["removed_count"] == 0:
        return jsonify({"error": "No transactions matched that data source."}), 404

    save_path = transactions.save(
        description=f"Removed data source {result['source_name']}"
    )
    auto_link_result = AutoLinkService().ensure_default_fifo_links(
        transactions,
        reason="source removal",
    )

    return jsonify({
        "message": (
            f"Removed {result['removed_count']} transaction"
            f"{'' if result['removed_count'] == 1 else 's'} from {result['source_name']} "
            "and saved a new revision. Prior revisions remain available in History."
        ),
        "removed_count": result["removed_count"],
        "source": result["source"],
        "source_name": result["source_name"],
        "save_path": save_path,
        "auto_link": public_auto_link_result(auto_link_result),
        "save_summary": _current_save_summary(transactions, refresh=True),
        "data_summary": _data_source_summary(transactions),
    })


def _review_fingerprint(transactions, warnings, signature):
    records = [transactions.get_import_warning_review(message) for message in warnings]
    payload = [transactions.revision_num, signature, records]
    return sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


@blueprint.route('/guided/undo_movement', methods=['POST'])
@login_required
def undo_movement():
    transactions = current_app.config['transactions']
    target = url_for('import_transactions_blueprint.import_wizard', guided=1)
    token = session.get('guided_undo_token')
    if token and request.form.get('undo_token') == token:
        group_undo = session.get('guided_group_undo') or {}
        if group_undo.get('token') == token:
            previous = list(getattr(transactions, 'import_warning_reviews', []) or [])
            if not group_undo.get('group_id') or group_undo.get('revision') != transactions.revision_num:
                return redirect(target + '&undo=failed')
            snapshot = [r for r in previous if r.get('group_id') != group_undo['group_id']]
            if len(previous) - len(snapshot) != group_undo.get('count'):
                return redirect(target + '&undo=failed')
            try:
                transactions.import_warning_reviews = snapshot
                transactions.save(description="Undid grouped research action; previous answers restored")
            except Exception:
                transactions.import_warning_reviews = previous
                return redirect(target + '&undo=failed')
            session.pop('guided_undo_token', None)
            session.pop('guided_group_undo', None)
            session.pop('guided_saved_review', None)
            session['guided_reopened_review'] = group_undo['count']
            return redirect(target)
        signature = guided_sources_signature(transactions)
        for row in import_warning_review_rows(transactions.import_warnings, transactions):
            warnings = row['raw_warnings']
            if not row['decision'] or _review_fingerprint(transactions, warnings, signature) != token:
                continue
            previous = transactions.import_warning_reviews
            transactions.import_warning_reviews = [item for item in previous if item['warning'] not in warnings]
            try:
                transactions.save(description="Reopened movement question; previous answer retained in earlier revision")
            except Exception:
                transactions.import_warning_reviews = previous
                return redirect(target + '&undo=failed')
            session.pop('guided_undo_token', None)
            session.pop('guided_saved_review', None)
            session['guided_reopened_review'] = True
            return redirect(target)
    return redirect(target + '&undo=stale')


@blueprint.route('/import_warning_review', methods=['POST'])
@login_required
def import_warning_review():
    data = request.get_json(silent=True) or {}
    warning = str(data.get("warning") or "")
    decision = str(data.get("decision") or "")
    note = str(data.get("note") or "")

    if not warning:
        return jsonify({"error": "Choose an import warning to review."}), 400

    transactions = current_app.config['transactions']
    if warning not in (getattr(transactions, "import_warnings", []) or []):
        return jsonify({"error": "That warning is not part of the current save."}), 404

    group = next(row for row in import_warning_review_rows(
        transactions.import_warnings, transactions=transactions
    ) if warning in row.get('raw_warnings', [row['raw']]))
    from app.services.import_warning_service import IMPORT_WARNING_DECISIONS
    if decision not in IMPORT_WARNING_DECISIONS or decision == 'cleared_by_source_update':
        return jsonify({'error': 'Choose one of the displayed review decisions.'}), 400
    if decision == 'true_zero_value_transfer' and group.get('row_type') != 'Send':
        return jsonify({'error': 'Only an outgoing transfer can use this decision. Incoming assets still need origin and acquisition-cost evidence.'}), 400
    previous_reviews = list(getattr(transactions, 'import_warning_reviews', []) or [])
    confirmed_receive_uid = ""
    if decision == 'incoming_other_origin' and group['row_type'] != 'Receive':
        return jsonify(error="Only an incoming movement can use this answer."), 400
    if data.get('guided_event'):
        match = group.get('transfer_match') or {}
        if 'comparison_id' in data and (not match.get('match_found')
                or data['comparison_id'] != comparison_key(transactions, group)):
            return jsonify(error="The records changed. Return to your investigation plan to compare again."), 409
        if group.get('decision') or not guided_sources_complete(transactions):
            return jsonify(error="The source list or decision changed. Refresh before saving."), 409
        if decision == 'true_zero_value_transfer':
            if match.get('candidate_count', 0) != 1:
                return jsonify(error="There is no unique candidate. Check the receiving records before confirming."), 409
            if not match.get('candidate_uid') or data.get('confirmed_receive') != str(match['candidate_uid']):
                return jsonify(error="Confirm the current receiving record or leave the match open."), 409
            confirmed_receive_uid = str(match['candidate_uid'])
            note = f"Confirmed receiving record {confirmed_receive_uid}. {note}".strip()
        if decision == 'unknown_needs_research':
            record = 'receiving wallet' if group['row_type'] == 'Send' else 'sending account or acquisition'
            note = f"Check {record} history for {group['row_date'] or 'this event'}. {note}".strip()
    try:
        for related in group.get('raw_warnings', [warning]):
            transactions.set_import_warning_review(related, decision=decision, note=note,
                                                   confirmed_receive_uid=confirmed_receive_uid)
        save_path = transactions.save(description="Reviewed source event and related import concerns")
    except Exception:
        transactions.import_warning_reviews = previous_reviews
        current_app.logger.exception('Import warning decision could not be saved')
        return jsonify({'error': 'The decision was not saved. Your note is still on this page; retry after checking local save permissions.'}), 500

    if data.get('guided_event'):
        session['guided_saved_review'] = IMPORT_WARNING_DECISIONS[decision]['label']
        session['guided_undo_token'] = _review_fingerprint(transactions, group['raw_warnings'], guided_sources_signature(transactions))
    return jsonify({
        "message": "Import warning review decision saved.",
        "save_path": save_path,
        "data_summary": _data_source_summary(transactions),
        "save_summary": _current_save_summary(transactions, refresh=True),
        "revision": transactions.revision_num,
        "concerns_reviewed": group.get('concern_count', 1),
    })


@blueprint.route('/source_repairs', methods=['GET', 'POST'])
@login_required
def source_repairs():
    from app.services.source_repair_service import source_repair_candidates, apply_source_repair
    transactions = current_app.config['transactions']
    receipt = None
    error = None
    if request.method == 'POST':
        try:
            receipt = apply_source_repair(transactions, request.form.get('repair_id'))
        except ValueError as exc:
            error = str(exc)
        except OSError:
            error = 'No correction was applied. Check local save permissions, then retry.'
    changed_sources = []
    return render_template('source_repairs.html', candidates=source_repair_candidates(transactions, changed_sources),
                           changed_sources=changed_sources,
                           receipt=receipt, error=error, guided=request.values.get('guided') == '1')


@blueprint.route('/source_controls', methods=['GET', 'POST'])
@login_required
def source_controls():
    from app.services.source_controls_service import source_coverage, duplicate_candidates, record_duplicate_decision
    transactions = current_app.config['transactions']
    receipt = None
    error = None
    if request.method == 'POST':
        try:
            receipt = record_duplicate_decision(transactions, request.form.get('item_id'),
                                                request.form.get('decision'), request.form.get('note'))
        except ValueError as exc:
            error = str(exc)
        except OSError:
            error = 'The decision was not saved. Check local save permissions, then retry.'
    return render_template('source_controls.html', coverage=source_coverage(transactions),
                           candidates=duplicate_candidates(transactions), receipt=receipt, error=error,
                           guided=request.values.get('guided') == '1', pending_note=request.form.get('note', ''))


