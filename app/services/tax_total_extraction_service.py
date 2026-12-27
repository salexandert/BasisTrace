import csv
from contextlib import nullcontext
import math
import os
import re
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.services.tax_evidence_service import (
    tax_evidence_type_label,
)
from app.services.evidence_provenance_service import document_hash
from utils import currency


MAX_TEXT_ROWS = 250
MAX_PDF_PAGES = 20
MAX_RETURN_PDF_PAGES = 80
MAX_RETURN_TEXT_ROWS = 2500
MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_WORKBOOK_ROWS = 250
MAX_WORKBOOK_SHEETS = 8

_DASH_TRANSLATION = str.maketrans({
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
})
STRICT_MONEY_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(\(?-?(?:\$(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{2})?|(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\.[0-9]{2})\)?)"
    r"(?![A-Za-z0-9])"
)
TARGETED_TAX_FORM_RE = re.compile(
    r"\b(?:form\s*1040|schedule\s+d|form\s*8949|form\s*1099[- ]?da|record\s+of\s+account|wage\s+and\s+income\s+transcript)\b",
    re.IGNORECASE,
)
FORM_1099_DA_RE = re.compile(r"\b(?:form\s*)?1099[- ]?da\b|digital\s+asset\s+proceeds", re.IGNORECASE)
NONCOVERED_RE = re.compile(r"\b(?:noncovered|non-covered|basis\s+(?:is\s+)?not\s+reported|not\s+reported\s+to\s+the\s+irs)\b", re.IGNORECASE)
PROCEEDS_LABEL_RE = re.compile(r"\b(?:box\s*1f|1f\s+proceeds|gross\s+proceeds|total\s+proceeds)\b", re.IGNORECASE)
BASIS_LABEL_RE = re.compile(r"\b(?:box\s*1g|1g\s+cost(?:\s+or\s+other\s+basis)?|cost\s+or\s+other\s+basis|cost\s+basis|total\s+cost\s+basis)\b", re.IGNORECASE)
DATE_LINE_RE = re.compile(r"^\s*(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\s*$")
TRANSCRIPT_GAIN_RES = (
    ("reported_short_gain_loss", re.compile(r"(?:net\s+)?short[- ]term\s+capital\s+gain(?:\s+or\s+\(?loss\)?)?", re.IGNORECASE)),
    ("reported_long_gain_loss", re.compile(r"(?:net\s+)?long[- ]term\s+capital\s+gain(?:\s+or\s+\(?loss\)?)?", re.IGNORECASE)),
    ("reported_gain_loss", re.compile(r"(?:schedule\s+d\s+)?(?:net|total)\s+capital\s+gain(?:\s+or\s+\(?loss\)?)?", re.IGNORECASE)),
)
TRANSCRIPT_CLUE_RES = (
    ("Tax per return", re.compile(r"\btax\s+per\s+return\b", re.IGNORECASE)),
    ("Total tax", re.compile(r"\btotal\s+tax\b", re.IGNORECASE)),
    ("Account balance", re.compile(r"\baccount\s+balance\b", re.IGNORECASE)),
    ("Balance due", re.compile(r"\bbalance\s+due\b", re.IGNORECASE)),
    ("Payment", re.compile(r"\bpayment(?:\s+received|\s+amount)?\b", re.IGNORECASE)),
    ("Withholding", re.compile(r"\bwithholding\b|\btax\s+withheld\b", re.IGNORECASE)),
)
SCHEDULE_D_HEADING_RE = re.compile(r"\bschedule\s+d\b|capital\s+gains\s+and\s+losses", re.IGNORECASE)
FORM_1040_HEADING_RE = re.compile(r"\bform\s*1040\b|individual\s+income\s+tax\s+return", re.IGNORECASE)
CAPTURE_YEAR_WORDS_RE = re.compile(r"\b(?:captured|printed|generated|downloaded|saved|scanned|exported)\b", re.IGNORECASE)
STANDALONE_YEAR_RE = re.compile(r"\b(20\d{2})\b")
SCHEDULE_D_SUMMARY_RES = (
    ("reported_short_gain_loss", re.compile(r"net\s+short[- ]term\s+capital\s+gain\s+or\s+\(?loss\)?", re.IGNORECASE)),
    ("reported_long_gain_loss", re.compile(r"net\s+long[- ]term\s+capital\s+gain\s+or\s+\(?loss\)?", re.IGNORECASE)),
    ("reported_gain_loss", re.compile(r"combine\s+lines\s+7\s+and\s+15", re.IGNORECASE)),
)

MONEY_RE = re.compile(r"-?\$?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?")
PDF_YEAR_RE = re.compile(r"(?:tax|filing|reporting) year\s*:?\s*(20\d{2})", re.IGNORECASE)
PDF_PAGE_RE = re.compile(r"page\s+(\d{1,5})\s*(?:of|/)\s*(\d{1,5})", re.IGNORECASE)
PDF_TOTAL_FIELDS = {
    'total proceeds': 'reported_proceeds', 'reported proceeds': 'reported_proceeds',
    'total cost basis': 'reported_cost_basis', 'reported cost basis': 'reported_cost_basis',
    'total gain/loss': 'reported_gain_loss', 'reported gain/loss': 'reported_gain_loss',
    'total gain or loss': 'reported_gain_loss', 'net gain/loss': 'reported_gain_loss',
}
PDF_TOTAL_RE = re.compile(
    r"(" + "|".join(map(re.escape, PDF_TOTAL_FIELDS)) + r")\s*:\s*"
    r"(\(?-?\$?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?\)?)",
    re.IGNORECASE,
)

FIELD_KEYWORDS = {
    "reported_proceeds": (
        "proceeds",
        "sales proceeds",
        "gross proceeds",
        "total proceeds",
        "amount realized",
    ),
    "reported_cost_basis": (
        "cost basis",
        "basis",
        "cost or other basis",
        "total cost",
        "adjusted basis",
    ),
    "reported_gain_loss": (
        "gain/loss",
        "gain or loss",
        "capital gain",
        "net gain",
        "net loss",
        "gain loss",
        "total gain",
        "total gain/loss",
        "total",
        "realized gain",
        "realized gain/loss",
    ),
    "reported_short_gain_loss": (
        "short-term",
        "short term",
        "short-term gain",
        "short term gain",
        "short-term gain/loss",
        "short term gain/loss",
        "short-term gain loss",
        "short term gain loss",
        "short-term net gain",
        "short term net gain",
        "st gain",
        "st gain/loss",
    ),
    "reported_long_gain_loss": (
        "long-term",
        "long term",
        "long-term gain",
        "long term gain",
        "long-term gain/loss",
        "long term gain/loss",
        "long-term gain loss",
        "long term gain loss",
        "long-term net gain",
        "long term net gain",
        "lt gain",
        "lt gain/loss",
    ),
    "_split_st_proceeds": (
        "short-term proceeds",
        "short term proceeds",
        "st proceeds",
    ),
    "_split_lt_proceeds": (
        "long-term proceeds",
        "long term proceeds",
        "lt proceeds",
    ),
    "_split_st_basis": (
        "short-term cost basis",
        "short term cost basis",
        "short-term basis",
        "short term basis",
        "st cost basis",
        "st basis",
    ),
    "_split_lt_basis": (
        "long-term cost basis",
        "long term cost basis",
        "long-term basis",
        "long term basis",
        "lt cost basis",
        "lt basis",
    ),
    "tax_paid": (
        "tax paid",
        "amount paid",
        "balance paid",
    ),
}

HIGH_CONFIDENCE_TYPES = {"filed_return", "form_8949", "schedule_d", "crypto_workbook"}
REVIEWABLE_TOTAL_TYPES = set(HIGH_CONFIDENCE_TYPES) | {"broker_form"}
GENERATED_OUTPUT_TERMS = {
    "audit packet",
    "cpa handoff",
    "gainz product review",
    "inventory",
    "manifest",
    "packet status",
    "readme first",
    "reconciliation work order",
    "suggested filed totals",
}


def _empty_candidate(record):
    evidence_path = str(record.get("evidence_path") or "")
    evidence_label = record.get("evidence_label") or (Path(evidence_path).name if evidence_path else "Evidence item")
    return {
        "year": record.get("year"),
        "evidence_id": record.get("evidence_id", ""),
        "source_label": evidence_label,
        "source_path": evidence_path,
        "evidence_type": record.get("evidence_type", "other"),
        "evidence_type_label": tax_evidence_type_label(record.get("evidence_type")),
        "reported_proceeds": None,
        "reported_cost_basis": None,
        "reported_gain_loss": None,
        "reported_short_gain_loss": None,
        "reported_long_gain_loss": None,
        "tax_paid": None,
        "reported_proceeds_display": "",
        "reported_cost_basis_display": "",
        "reported_gain_loss_display": "",
        "reported_short_gain_loss_display": "",
        "reported_long_gain_loss_display": "",
        "tax_paid_display": "",
        "summary_not_tax_paid_warning": "",
        "confidence": "Low",
        "confidence_class": "status-needs-review",
        "notes": "",
        "combined_suggestions_count": 1,
        "duplicate_count": 1,
        "_conflict_counts": {},
        "_has_conflicts": False,
        "matched_fields": [],
        "field_provenance": {},
    }


def _normalize_text(value):
    return re.sub(r"\s+", " ", str(value or "").translate(_DASH_TRANSLATION).strip().lower())


def _normalize_header(value):
    text = str(value or "").translate(_DASH_TRANSLATION).replace("_", " ").strip().lower()
    return re.sub(r"\s+", " ", text).rstrip(":")


def parse_document_amount(value):
    text = str(value).strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
        if text.startswith("-"):
            return None
    if not MONEY_RE.fullmatch(text):
        return None
    amount = Decimal(text.replace("$", "").replace(",", ""))
    parsed = float(-amount if negative else amount)
    if not math.isfinite(parsed) or Decimal(str(parsed)) != (-amount if negative else amount):
        return None
    return parsed


def _merge_candidate_value(candidate, field, value, source_note):
    if value is None:
        return

    provenance = candidate.setdefault("field_provenance", {}).setdefault(field, [])
    source_note = str(source_note or "source value").strip()
    if source_note and source_note not in provenance:
        provenance.append(source_note)

    current = candidate.get(field)
    if current is None:
        candidate[field] = value
        candidate["matched_fields"].append(field)
        return

    if round(float(current), 2) == round(float(value), 2):
        return

    conflict_counts = candidate.setdefault("_conflict_counts", {})
    conflict_counts[field] = conflict_counts.get(field, 1) + 1
    candidate["_has_conflicts"] = True


def _finalize_candidate_notes(candidate):
    notes = []
    for note in str(candidate.get("notes") or "").split(";"):
        note = note.strip()
        if note and note not in notes:
            notes.append(note)

    for field, count in sorted(candidate.get("_conflict_counts", {}).items()):
        label = field.replace("_", " ")
        notes.append(f"Multiple {label} values found ({count} candidates); review source.")

    candidate["notes"] = "; ".join(notes)
    candidate["_has_conflicts"] = bool(candidate.get("_conflict_counts"))
    candidate.pop("_conflict_counts", None)


def _allowed_fields_for_candidate(candidate):
    evidence_type = str(candidate.get("evidence_type") or "other")
    if evidence_type == "payment_receipt":
        return {"tax_paid"}
    if evidence_type in {"account_transcript", "wage_income_transcript"}:
        return set()
    if evidence_type in REVIEWABLE_TOTAL_TYPES:
        return {
            "reported_proceeds",
            "reported_cost_basis",
            "reported_gain_loss",
            "reported_short_gain_loss",
            "reported_long_gain_loss",
            "_split_st_proceeds",
            "_split_lt_proceeds",
            "_split_st_basis",
            "_split_lt_basis",
        }
    return set()


def _scan_rows_for_totals(rows, candidate, sheet_name=""):
    allowed = _allowed_fields_for_candidate(candidate)
    if not allowed:
        return
    labels = {
        prefix + keyword: field
        for field in allowed
        for keyword in FIELD_KEYWORDS[field]
        for prefix in (("",) if field.startswith("_split_") else ("", "reported ", "total "))
    }
    columns = {}
    year_column = currency_column = None
    for number, row in enumerate(rows, 1):
        cells = [_normalize_header(cell) for cell in row]
        detected = [(labels[cell], index) for index, cell in enumerate(cells) if cell in labels]
        if detected:
            years = [i for i, name in enumerate(cells) if name in {"year", "tax year", "filing year"}]
            currencies = [i for i, name in enumerate(cells) if name in {"currency", "currency code"}]
            if len(dict(detected)) != len(detected) or len(years) > 1 or len(currencies) > 1:
                raise ValueError("Ambiguous total columns.")
            if years or len(detected) > 1:
                columns = dict(detected)
                year_column = years[0] if years else None
                currency_column = currencies[0] if currencies else None
                continue
            # Only a literal label/value pair, never the last number in arbitrary text.
            if columns or len(row) != 2 or detected[0][1] != 0:
                raise ValueError("Ambiguous labeled amount.")
            positions = {detected[0][0]: 1}
        elif columns:
            if year_column is not None and (year_column >= len(row) or cells[year_column] != str(candidate["year"])):
                continue
            if currency_column is not None and (currency_column >= len(row) or cells[currency_column] != "usd"):
                continue
            positions = columns
        else:
            continue
        location = f"{sheet_name}!row {number}" if sheet_name else f"row {number}"
        row_values = {}
        row_cols = {}
        for field, index in positions.items():
            if index >= len(row) or row[index] in (None, ""):
                continue
            amount = parse_document_amount(row[index])
            if amount is None:
                raise ValueError("Check the original currency, sign and decimal point.")
            row_values[field] = amount
            row_cols[field] = (get_column_letter(index + 1), row[index])
            if not field.startswith("_split_"):
                _merge_candidate_value(
                    candidate,
                    field,
                    amount,
                    f"{location}, column {get_column_letter(index + 1)}: {row[index]}",
                )
        # Synthesize combined totals from split ST/LT columns when combined columns are absent
        for target_field, st_key, lt_key in (
            ("reported_proceeds", "_split_st_proceeds", "_split_lt_proceeds"),
            ("reported_cost_basis", "_split_st_basis", "_split_lt_basis"),
            ("reported_gain_loss", "reported_short_gain_loss", "reported_long_gain_loss"),
        ):
            if target_field in row_values:
                continue
            present = [(k, row_values[k]) for k in (st_key, lt_key) if k in row_values]
            if not present:
                continue
            combined = round(sum(val for _, val in present), 2)
            col_desc = " + ".join(f"column {row_cols[k][0]}" for k, _ in present)
            _merge_candidate_value(
                candidate,
                target_field,
                combined,
                f"{location}, {col_desc} (ST + LT)",
            )


def _read_csv_rows(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = csv.reader(file)
        for index, row in enumerate(reader):
            if index >= MAX_TEXT_ROWS:
                raise ValueError("CSV exceeds the local evidence scan limit.")
            rows.append(row)
    return rows


def _read_xlsx_sheets(path):
    sheets = []
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False, keep_vba=False)
    try:
        for sheet_index, sheet in enumerate(workbook.worksheets):
            if sheet_index >= MAX_WORKBOOK_SHEETS:
                raise ValueError("Workbook exceeds the local sheet limit.")
            rows = []
            for row_index, row in enumerate(sheet.iter_rows(values_only=True)):
                if row_index >= MAX_WORKBOOK_ROWS:
                    raise ValueError("Worksheet exceeds the local evidence scan limit.")
                rows.append(list(row))
            sheets.append((sheet.title, rows))
    finally:
        workbook.close()
    return sheets


def _read_pdf_pages(path, evidence_type=None):
    reader_class = None
    try:
        from pypdf import PdfReader  # type: ignore

        reader_class = PdfReader
    except Exception:
        try:
            from PyPDF2 import PdfReader  # type: ignore

            reader_class = PdfReader
        except Exception:
            return [], "PDF text extraction is not available in this environment."

    pages = []
    blank_pages = False
    allow_extended = str(evidence_type or "") in {
        "filed_return",
        "broker_form",
        "account_transcript",
        "wage_income_transcript",
    }
    try:
        with (nullcontext(path) if hasattr(path, 'read') else Path(path).open('rb')) as stream:
            if stream.seek(0, os.SEEK_END) > MAX_PDF_BYTES:
                return [], 'The PDF is too large for local text extraction. Review it manually.'
            stream.seek(0)
            reader = reader_class(stream)
            if reader.is_encrypted:
                try:
                    decrypted = reader.decrypt("")
                except Exception:
                    decrypted = 0
                if not decrypted:
                    return [], "Encrypted PDF. Use an unlocked local copy or review the original manually."
            page_count = len(reader.pages)
            # Detect IRS form headings on early pages so multi-page returns/transcripts use the targeted limit
            if not allow_extended and page_count > MAX_PDF_PAGES:
                probe_count = min(page_count, 5)
                for p_idx in range(probe_count):
                    sample_text = reader.pages[p_idx].extract_text() or ""
                    if TARGETED_TAX_FORM_RE.search(sample_text):
                        allow_extended = True
                        break
            max_pages = MAX_RETURN_PDF_PAGES if allow_extended else MAX_PDF_PAGES
            remaining_lines = MAX_RETURN_TEXT_ROWS if allow_extended else MAX_TEXT_ROWS
            truncated = page_count > max_pages
            for index in range(min(page_count, max_pages)):
                text = reader.pages[index].extract_text() or ""
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                blank_pages |= not lines
                truncated |= len(lines) > remaining_lines
                pages.append(lines[:remaining_lines])
                remaining_lines -= len(pages[-1])
                if truncated and not remaining_lines:
                    break
    except Exception:
        return [], "Could not read PDF text; review this evidence manually."

    if truncated:
        limit_label = (
            f"{MAX_RETURN_PDF_PAGES} pages or {MAX_RETURN_TEXT_ROWS} text lines"
            if allow_extended
            else "20 pages or 250 text lines"
        )
        return pages, f"The PDF exceeds the local scan limit ({limit_label}). Review the full document manually."
    if not any(pages):
        return [], "No searchable text was found in this PDF. It may be scanned or image-only; review the evidence manually."
    if blank_pages:
        return pages, "Some pages have no searchable text. Review the full document manually."
    return pages, ""


def _read_pdf_lines(path, evidence_type=None):
    pages, note = _read_pdf_pages(path, evidence_type=evidence_type)
    return [[line] for lines in pages for line in lines], note


def _extract_strict_amount(text):
    match = STRICT_MONEY_RE.search(str(text or "").translate(_DASH_TRANSLATION))
    if not match:
        return None
    raw = match.group(1)
    if raw.startswith("(") != raw.endswith(")") or raw.startswith("(-"):
        return None
    return parse_document_amount(raw)


def _next_line_strict_amount(lines, start_idx, max_lookahead=2):
    for offset in range(1, max_lookahead + 1):
        idx = start_idx + offset
        if idx >= len(lines):
            break
        nxt = str(lines[idx] or "").translate(_DASH_TRANSLATION).strip()
        if not nxt or DATE_LINE_RE.match(nxt):
            continue
        # Stop if next line is another box header with no dollar amount
        if (PROCEEDS_LABEL_RE.search(nxt) or BASIS_LABEL_RE.search(nxt)) and not STRICT_MONEY_RE.search(nxt):
            break
        val = _extract_strict_amount(nxt)
        if val is not None:
            return val, nxt
    return None, ""


def _extract_1099_da_candidate(record, pages, year):
    joined = "\n".join(line for lines in pages for line in lines)
    if not FORM_1099_DA_RE.search(joined):
        return None
    is_noncovered = bool(NONCOVERED_RE.search(joined))
    candidate = _empty_candidate(record)
    candidate["review_only"] = True
    for page_num, lines in enumerate(pages, start=1):
        for idx, raw_line in enumerate(lines):
            line = str(raw_line or "").translate(_DASH_TRANSLATION)
            p_label = PROCEEDS_LABEL_RE.search(line)
            if p_label:
                tail = line[p_label.end():]
                b_in_tail = BASIS_LABEL_RE.search(tail)
                proceeds_slice = tail[:b_in_tail.start()] if b_in_tail else tail
                val = _extract_strict_amount(proceeds_slice)
                src_line = raw_line
                if val is None:
                    val, nxt_line = _next_line_strict_amount(lines, idx)
                    if val is not None:
                        src_line = f"{raw_line} -> {nxt_line}"
                if val is not None:
                    _merge_candidate_value(candidate, "reported_proceeds", val, f"Page {page_num}: {src_line}")
            if not is_noncovered:
                b_label = BASIS_LABEL_RE.search(line)
                if b_label:
                    tail = line[b_label.end():]
                    val = _extract_strict_amount(tail)
                    src_line = raw_line
                    if val is None and not p_label:
                        val, nxt_line = _next_line_strict_amount(lines, idx)
                        if val is not None:
                            src_line = f"{raw_line} -> {nxt_line}"
                    if val is not None:
                        _merge_candidate_value(candidate, "reported_cost_basis", val, f"Page {page_num}: {src_line}")
    if not candidate["matched_fields"]:
        return None
    candidate["matched_fields"] = sorted(set(candidate["matched_fields"]))
    _finalize_candidate_notes(candidate)
    if is_noncovered:
        note = "Form 1099-DA noncovered digital asset proceeds (basis not reported to IRS — basis left blank, not $0). Review against original."
    else:
        note = "Form 1099-DA broker summary suggestion only. Verify covered/noncovered basis and tax year against original."
    candidate["notes"] = f"{note} {candidate['notes']}".strip()
    _apply_confidence(candidate)
    candidate.update(confidence="Review required", confidence_class="status-needs-review")
    return {"candidate": candidate, "note": candidate["notes"]}


def _extract_irs_transcript_review(record, pages, year):
    candidate = _empty_candidate(record)
    candidate["review_only"] = True
    clues = []
    for page_num, lines in enumerate(pages, start=1):
        for idx, raw_line in enumerate(lines):
            line = str(raw_line or "").translate(_DASH_TRANSLATION)
            for field, pattern in TRANSCRIPT_GAIN_RES:
                match = pattern.search(line)
                if not match:
                    continue
                tail = line[match.end():]
                val = _extract_strict_amount(tail)
                src_line = raw_line
                if val is None:
                    val, nxt_line = _next_line_strict_amount(lines, idx, max_lookahead=1)
                    if val is not None:
                        src_line = f"{raw_line} -> {nxt_line}"
                if val is not None:
                    _merge_candidate_value(candidate, field, val, f"Page {page_num}: {src_line}")
                break
            for label, pattern in TRANSCRIPT_CLUE_RES:
                match = pattern.search(line)
                if not match:
                    continue
                val = _extract_strict_amount(line[match.end():])
                if val is not None:
                    clues.append({
                        "label": label,
                        "value": val,
                        "value_display": currency(val),
                        "provenance": f"Page {page_num}: {raw_line}",
                    })
                break

    if (
        record.get("evidence_type") == "wage_income_transcript"
        and "reported_proceeds" not in candidate["matched_fields"]
    ):
        da_review = _extract_1099_da_candidate(record, pages, year)
        if da_review and da_review.get("candidate"):
            da_cand = da_review["candidate"]
            for field in ("reported_proceeds", "reported_cost_basis"):
                if da_cand.get(field) is not None:
                    for prov in (da_cand.get("field_provenance") or {}).get(field, []):
                        _merge_candidate_value(candidate, field, da_cand[field], prov)

    if (
        candidate.get("reported_gain_loss") is None
        and candidate.get("reported_short_gain_loss") is not None
        and candidate.get("reported_long_gain_loss") is not None
    ):
        combined = round(
            float(candidate["reported_short_gain_loss"]) + float(candidate["reported_long_gain_loss"]),
            2,
        )
        _merge_candidate_value(
            candidate,
            "reported_gain_loss",
            combined,
            "Sum of extracted Schedule D short-term + long-term clues",
        )

    if not candidate["matched_fields"]:
        return {
            "candidate": None,
            "note": "This document type has no automatic PDF totals. Review the original to record specific facts.",
            "transcript_clues": clues,
        }

    candidate["matched_fields"] = sorted(set(candidate["matched_fields"]))
    _finalize_candidate_notes(candidate)
    note = (
        "IRS transcript read-only clues only (not auto-confirmed). "
        "Schedule D totals may include non-crypto assets; retrieve Form 8949 for lot detail."
    )
    candidate["notes"] = f"{note} {candidate['notes']}".strip()
    _apply_confidence(candidate)
    candidate.update(confidence="Review required", confidence_class="status-needs-review")
    return {"candidate": candidate, "note": candidate["notes"], "transcript_clues": clues}


def _detect_filed_return_doc_year(pages):
    for lines in pages[:3]:
        has_1040 = any(FORM_1040_HEADING_RE.search(line) for line in lines)
        if not has_1040:
            continue
        for line in lines:
            match = PDF_YEAR_RE.search(line)
            if match:
                return match.group(1)
        for line in lines:
            if CAPTURE_YEAR_WORDS_RE.search(line):
                continue
            match = STANDALONE_YEAR_RE.search(line)
            if match and 2009 <= int(match.group(1)) <= 2100:
                return match.group(1)
    return None


def get_pdf_totals_review(record):
    """Return read-only PDF findings; only manually reviewed facts can be recorded."""
    path = Path(record.get('evidence_path') or '')
    if path.suffix.lower() != '.pdf':
        return None
    review = {'candidate': None, 'note': ''}

    def withhold(note):
        return {**review, 'note': note}

    if not path.is_file():
        return withhold('The source PDF is unavailable. Restore the original before recording document facts.')
    evidence_type = record.get('evidence_type')
    pages, note = _read_pdf_pages(path, evidence_type=evidence_type)
    if note:
        return withhold(note)
    # Only explicit page markers are evidence of a missing or reordered page.
    for index, lines in enumerate(pages, 1):
        for line in lines:
            marker = PDF_PAGE_RE.fullmatch(line)
            if marker and (int(marker[1]) != index or int(marker[2]) != len(pages)):
                return withhold("Printed page numbers do not match the PDF. Check for missing or reordered pages.")
    year = str(record.get('year') or '')
    if evidence_type in {'account_transcript', 'wage_income_transcript'}:
        if not year:
            return withhold('The tax year is not assigned. Check the original before recording a fact and its year.')
        return _extract_irs_transcript_review(record, pages, year)
    if evidence_type not in REVIEWABLE_TOTAL_TYPES:
        return withhold('This document type has no automatic PDF totals. Review the original to record specific facts.')
    if not year:
        return withhold('The tax year is not assigned. Check the original before recording a fact and its year.')
    if evidence_type == 'broker_form':
        da_review = _extract_1099_da_candidate(record, pages, year)
        if da_review is not None:
            return da_review
        return withhold('This broker form has no clearly labeled Form 1099-DA totals. Review the original to record specific facts.')

    doc_year = _detect_filed_return_doc_year(pages) if evidence_type == 'filed_return' else None
    blocks = []
    for page, lines in enumerate(pages, start=1):
        headers = [(index, match[1]) for index, line in enumerate(lines)
                   if (match := PDF_YEAR_RE.fullmatch(line))]
        has_explicit_year = year in {value for _, value in headers}
        inherited_schedule_d = (
            evidence_type == 'filed_return'
            and not headers
            and doc_year == year
            and any(SCHEDULE_D_HEADING_RE.search(line) for line in lines)
        )
        if not has_explicit_year and not inherited_schedule_d:
            continue
        if has_explicit_year and any(value != year for _, value in headers):
            return withhold('A page lists multiple tax years. Review each amount in its original section.')
        start_idx = (headers[0][0] + 1) if headers else 0
        block = {}
        for idx in range(start_idx, len(lines)):
            line = lines[idx]
            match = PDF_TOTAL_RE.fullmatch(line)
            if not match:
                if line.partition(':')[0].strip().lower() in PDF_TOTAL_FIELDS:
                    return withhold(f"No clearly labeled single amount for a total on page {page}. Check the original digits and decimal point.")
                if inherited_schedule_d:
                    norm_line = line.translate(_DASH_TRANSLATION)
                    for sd_field, sd_pat in SCHEDULE_D_SUMMARY_RES:
                        sd_match = sd_pat.search(norm_line)
                        if sd_match:
                            sd_val = _extract_strict_amount(norm_line[sd_match.end():])
                            if sd_val is not None:
                                if sd_field in block and block[sd_field][0] != sd_val:
                                    return withhold('Conflicting amounts appear for the same field. Check the original sections before recording totals.')
                                block[sd_field] = (sd_val, f'Page {page}: {line}')
                            break
                if block and not inherited_schedule_d:
                    blocks.append(block)
                    block = {}
                continue
            field = PDF_TOTAL_FIELDS[match[1].lower()]
            amount = match[2]
            if amount.startswith('(') != amount.endswith(')') or amount.startswith('(-'):
                return withhold(f"Ambiguous sign on page {page}. Verify the original amount.")
            value = parse_document_amount(amount)
            if value is None or not math.isfinite(value):
                return withhold(f"Unreadable total on page {page}. Verify the original amount.")
            if field in block and block[field][0] != value:
                return withhold('Conflicting amounts appear for the same field. Check the original sections before recording totals.')
            block[field] = (value, f'Page {page}: {line}')
        if block:
            blocks.append(block)

    if not blocks:
        return withhold('No clearly labeled amounts were found beneath an explicit tax year on the same page. Review the source manually.')
    fields = {field: value for field, (value, _) in blocks[0].items()}
    if any(fields != {field: value for field, (value, _) in block.items()} for block in blocks[1:]):
        return withhold('The PDF contains separate or conflicting amounts. BasisTrace did not combine them into one set of totals.')
    if {'reported_proceeds', 'reported_cost_basis', 'reported_gain_loss'} <= fields.keys():
        if (Decimal(str(fields['reported_proceeds'])) - Decimal(str(fields['reported_cost_basis']))
                != Decimal(str(fields['reported_gain_loss']))):
            return withhold("The totals do not reconcile. Check the decimal points, adjustments and reporting scope manually.")

    candidate = _empty_candidate(record)
    candidate['review_only'] = True
    for block in blocks:
        for field, (value, source) in block.items():
            _merge_candidate_value(candidate, field, value, source)
    candidate['matched_fields'].sort()
    candidate['notes'] = 'PDF suggestion only. Check page, tax year, filing status, and scope against the original.'
    _apply_confidence(candidate)
    candidate.update(confidence='Review required', confidence_class='status-needs-review')
    return {'candidate': candidate, 'note': candidate['notes']}


def _apply_confidence(candidate):
    matched = set(candidate["matched_fields"])
    totals_complete = {
        "reported_proceeds",
        "reported_cost_basis",
        "reported_gain_loss",
    }.issubset(matched)
    evidence_type = candidate.get("evidence_type")
    gain_consistent = False
    if totals_complete:
        expected = round(candidate["reported_proceeds"] - candidate["reported_cost_basis"], 2)
        reported = round(candidate["reported_gain_loss"], 2)
        gain_consistent = expected == reported

    nonzero_totals = [
        round(float(candidate.get(field) or 0), 2)
        for field in ("reported_proceeds", "reported_cost_basis", "reported_gain_loss")
    ]
    suspicious_equal_totals = totals_complete and nonzero_totals[0] != 0 and len(set(nonzero_totals)) == 1
    has_conflicts = bool(candidate.get("_has_conflicts"))

    if (
        totals_complete
        and gain_consistent
        and not suspicious_equal_totals
        and not has_conflicts
        and evidence_type in HIGH_CONFIDENCE_TYPES
    ):
        candidate["confidence"] = "High"
        candidate["confidence_class"] = "status-verified"
    elif len(matched) >= 2 and evidence_type in REVIEWABLE_TOTAL_TYPES and not suspicious_equal_totals:
        candidate["confidence"] = "Medium"
        candidate["confidence_class"] = "status-unlinked-sales"
    elif len(matched) >= 1:
        candidate["confidence"] = "Low"
        candidate["confidence_class"] = "status-needs-review"

    for field in (
        "reported_proceeds",
        "reported_cost_basis",
        "reported_gain_loss",
        "reported_short_gain_loss",
        "reported_long_gain_loss",
        "tax_paid",
    ):
        value = candidate.get(field)
        candidate[f"{field}_display"] = currency(value) if value is not None else ""

    searchable_label = _normalize_header(
        f"{Path(str(candidate.get('source_path') or '')).name} {candidate.get('source_label') or ''}"
    )
    has_gain_fields = bool(
        {"reported_gain_loss", "reported_short_gain_loss", "reported_long_gain_loss"} & matched
    )
    if (
        has_gain_fields
        and candidate.get("evidence_type") != "payment_receipt"
        and any(token in searchable_label for token in ("tax", "paid"))
    ):
        candidate["summary_not_tax_paid_warning"] = "Filed-gain summary clue — not proof of tax paid"
        if "Filed-gain summary clue" not in str(candidate.get("notes") or ""):
            existing_notes = str(candidate.get("notes") or "").strip()
            prefix = "Filed-gain summary clue — not proof of tax paid."
            candidate["notes"] = f"{prefix} {existing_notes}".strip()


def _discover_tabular_years(path):
    suffix = Path(path).suffix.lower()
    years = set()
    try:
        rows_groups = [_read_csv_rows(path)] if suffix == ".csv" else [rows for _, rows in _read_xlsx_sheets(path)]
    except Exception:
        return []
    for rows in rows_groups:
        year_col = None
        for row in rows:
            cells = [_normalize_header(c) for c in row]
            if year_col is None:
                for idx, cell in enumerate(cells):
                    if cell in {"year", "tax year", "filing year"}:
                        year_col = idx
                        break
                continue
            if year_col < len(row):
                text = str(row[year_col] or "").strip()
                if re.fullmatch(r"(?:19|20)\d{2}(?:\.0+)?", text):
                    years.add(int(float(text)))
    return sorted(years)


def _candidates_from_record(record):
    path_str = str(record.get('evidence_path') or '')
    suffix = Path(path_str).suffix.lower()
    if suffix not in {'.pdf', '.csv', '.xlsx'}:
        return []
    digest = document_hash(record)
    if not digest:
        return []
    if record.get("year") in (None, "") and suffix in {'.csv', '.xlsx'}:
        found_years = _discover_tabular_years(path_str)
        out = []
        for yr in found_years:
            scoped = dict(record, year=yr)
            cand = _extract_candidate(scoped)
            if cand and document_hash(record) == digest:
                cand['source_sha256'] = digest
                out.append(cand)
        return out
    candidate = _extract_candidate(record)
    if not candidate or document_hash(record) != digest:
        return []
    candidate['source_sha256'] = digest
    return [candidate]


def _candidate_from_record(record):
    candidates = _candidates_from_record(record)
    return candidates[0] if candidates else None


def _extract_candidate(record):
    candidate = _empty_candidate(record)
    if candidate.get("year") in (None, ""):
        return None

    path = str(record.get("evidence_path") or "")
    if not path or not os.path.exists(path):
        candidate["notes"] = "Evidence path is not available on disk."
        return None

    searchable_name = _normalize_text(f"{Path(path).name} {record.get('evidence_label') or ''}")
    if any(term in searchable_name for term in GENERATED_OUTPUT_TERMS):
        return None
    allowed_evidence_types = REVIEWABLE_TOTAL_TYPES | {"payment_receipt", "account_transcript", "wage_income_transcript"}
    if str(record.get("evidence_type") or "") not in allowed_evidence_types:
        return None

    suffix = Path(path).suffix.lower()
    if suffix == '.pdf':
        return get_pdf_totals_review(record)['candidate']
    try:
        if suffix == ".csv":
            _scan_rows_for_totals(_read_csv_rows(path), candidate)
        elif suffix == ".xlsx":
            # Header mappings are local to a sheet. Never compose one set of totals across sheets.
            for title, rows in _read_xlsx_sheets(path):
                current = _empty_candidate(record)
                _scan_rows_for_totals(rows, current, title)
                if not current["matched_fields"]:
                    continue
                if candidate["matched_fields"]:
                    return None
                candidate = current
        else:
            candidate["notes"] = "This evidence type is listed but not parsed for totals yet."
            return None
    except Exception as exc:
        candidate["notes"] = f"Could not scan this file for totals: {exc}"
        return None

    if not candidate["matched_fields"]:
        return None

    candidate["matched_fields"] = sorted(set(candidate["matched_fields"]))
    _finalize_candidate_notes(candidate)
    if not candidate["notes"]:
        candidate["notes"] = "Review source before confirming; extracted values are suggestions."
    _apply_confidence(candidate)
    return candidate


def _candidate_dedupe_key(candidate):
    return (
        candidate.get("year"),
        candidate.get("source_sha256"),
        str(candidate.get("source_label") or "").strip().lower(),
        str(candidate.get("evidence_type") or "").strip().lower(),
        tuple(candidate.get("matched_fields") or []),
        (candidate.get('evidence_id') or candidate.get('source_path')) if candidate.get('review_only') else None,
    )


def _split_notes(notes):
    parts = []
    for note in str(notes or "").split(";"):
        note = note.strip()
        if note and note not in parts:
            parts.append(note)
    return parts


def _merge_unique_values(candidates, field):
    values = []
    for candidate in candidates:
        value = candidate.get(field)
        if value is None:
            continue
        rounded = round(float(value), 2)
        if all(round(float(existing), 2) != rounded for existing in values):
            values.append(value)
    return values


def _merge_candidate_group(candidates):
    if len(candidates) == 1:
        return candidates[0]

    confidence_rank = {"High": 0, "Medium": 1, "Low": 2}
    ordered = sorted(
        candidates,
        key=lambda item: (
            confidence_rank.get(item.get("confidence"), 9),
            str(item.get("source_path") or ""),
            str(item.get("evidence_id") or ""),
        ),
    )
    merged = dict(ordered[0])
    merged["combined_suggestions_count"] = len(candidates)
    merged["duplicate_count"] = len(candidates)

    notes = []
    for candidate in candidates:
        for note in _split_notes(candidate.get("notes")):
            if note not in notes:
                notes.append(note)

    for field in ("reported_proceeds", "reported_cost_basis", "reported_gain_loss", "tax_paid"):
        values = _merge_unique_values(candidates, field)
        if not values:
            merged[field] = None
            continue
        merged[field] = values[0]
        if len(values) > 1:
            merged["_has_conflicts"] = True
            label = field.replace("_", " ")
            notes.append(
                f"Multiple {label} values found across duplicate evidence rows "
                f"({len(values)} values); review source."
            )

    source_paths = []
    evidence_ids = []
    for candidate in candidates:
        source_path = str(candidate.get("source_path") or "").strip()
        if source_path and source_path not in source_paths:
            source_paths.append(source_path)
        evidence_id = str(candidate.get("evidence_id") or "").strip()
        if evidence_id and evidence_id not in evidence_ids:
            evidence_ids.append(evidence_id)

    if len(source_paths) == 1:
        merged["source_path"] = source_paths[0]
    elif source_paths:
        merged["source_path"] = "; ".join(source_paths)

    if len(evidence_ids) == 1:
        merged["evidence_id"] = evidence_ids[0]
    elif evidence_ids:
        merged["evidence_id"] = "; ".join(evidence_ids)

    merged_provenance = {}
    for candidate in candidates:
        for field, sources in (candidate.get("field_provenance") or {}).items():
            target = merged_provenance.setdefault(field, [])
            for source in sources:
                if source not in target:
                    target.append(source)
    merged["field_provenance"] = merged_provenance

    if "Similar suggestions were combined for this source." not in notes:
        notes.append("Similar suggestions were combined for this source.")
    merged["notes"] = "; ".join(note for note in notes if note)
    _apply_confidence(merged)
    return merged


def _dedupe_candidates(candidates):
    grouped = {}
    for candidate in candidates:
        grouped.setdefault(_candidate_dedupe_key(candidate), []).append(candidate)
    return [_merge_candidate_group(group) for group in grouped.values()]


def get_suggested_filed_totals(transactions):
    candidates = []
    records_by_key = {}
    for record in getattr(transactions, "tax_evidence_records", []) or []:
        key = record.get("evidence_id") or (
            record.get("year"),
            record.get("evidence_type"),
            record.get("evidence_label"),
            record.get("evidence_path"),
        )
        records_by_key[key] = record

    for record in records_by_key.values():
        candidates.extend(_candidates_from_record(record))

    confidence_rank = {"High": 0, "Medium": 1, "Low": 2}
    candidates = _dedupe_candidates(candidates)
    return sorted(
        candidates,
        key=lambda item: (
            -(int(item["year"]) if item.get("year") else 0),
            confidence_rank.get(item["confidence"], 9),
            item["source_label"],
        ),
    )
