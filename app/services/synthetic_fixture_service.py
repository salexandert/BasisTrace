"""Allowlist-based local synthetic CSV fixture generator for safe bug reports.

Extracts only structural/schema characteristics (delimiter, recognized column roles,
date format pattern, decimal precision pattern, and parsing failure shapes) and
replaces all real dates, quantities, balances, USD values, IDs, addresses, and
free-text notes with deterministic invented values. Original filenames, paths,
and metadata are excluded by default. Falls back to a blank template if safe
reproduction fails.
"""
import csv
import io
import re
from datetime import datetime, timedelta


MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_SYNTHETIC_ROWS = 10

BLANK_TEMPLATE_CSV = (
    "Date,Transaction Type,Asset Type,Asset Amount,Asset Price,Subtotal,Fee,Net Amount,Transaction ID\n"
    "2024-01-15 10:00:00 UTC,Buy,BTC,0.10000000,40000.00,4000.00,10.00,4010.00,SYNTH-1\n"
    "2024-02-20 14:30:00 UTC,Send,BTC,0.05000000,0.00,0.00,0.00,0.00,SYNTH-2\n"
)

ALLOWED_HEADERS = {
    "date",
    "date & time",
    "created at",
    "timestamp",
    "operation date",
    "transaction type",
    "operation type",
    "type",
    "side",
    "product",
    "asset",
    "asset type",
    "currency",
    "currency ticker",
    "size unit",
    "price/fee/total unit",
    "asset acquired",
    "asset disposed",
    "asset disposed (sold; sent; etc)",
    "asset amount",
    "quantity",
    "quantity transacted",
    "operation amount",
    "quantity acquired",
    "quantity acquired (bought; received; etc)",
    "quantity disposed",
    "size",
    "asset price",
    "spot price at transaction",
    "spot price currency",
    "price",
    "amount",
    "subtotal",
    "total",
    "total (inclusive of fees and/or spread)",
    "fee",
    "fee (usd)",
    "fees (usd)",
    "fees and/or spread",
    "operation fees",
    "net amount",
    "cost basis (usd)",
    "cost basis (incl. fees and/or spread) (usd)",
    "proceeds (usd)",
    "proceeds (excl. fees and/or spread) (usd)",
    "id",
    "trade id",
    "transaction id",
    "operation hash",
    "account name",
    "account xpub",
    "notes",
    "status",
    "data source",
    "transaction hash",
}

ALLOWED_TYPES = {
    "buy": "Buy",
    "sell": "Sell",
    "send": "Send",
    "receive": "Receive",
    "convert": "Convert",
    "bitcoin buy": "Bitcoin Buy",
    "bitcoin sale": "Bitcoin Sale",
    "bitcoin withdrawal": "Bitcoin Withdrawal",
    "bitcoin deposit": "Bitcoin Deposit",
    "withdrawal": "Withdrawal",
    "deposit": "Deposit",
    "in": "IN",
    "out": "OUT",
    "match": "match",
    "fee": "fee",
    "transfer": "Transfer",
    "staking income": "Staking Income",
    "reward": "Reward",
}

ALLOWED_ASSETS = {
    "BTC",
    "ETH",
    "LTC",
    "XRP",
    "SOL",
    "ADA",
    "DOT",
    "USDC",
    "USDT",
    "USD",
    "EUR",
}

DATE_PATTERNS = [
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"), "%Y-%m-%dT%H:%M:%SZ"),
    (re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC$"), "%Y-%m-%d %H:%M:%S UTC"),
    (re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"), "%Y-%m-%d %H:%M:%S"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
    (re.compile(r"^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}:\d{2}$"), "%m/%d/%Y %H:%M:%S"),
    (re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$"), "%m/%d/%Y"),
]

NUMERIC_RE = re.compile(r"^\s*([+-]?)\s*(\$?)\s*(\d[\d,]*(?:\.(\d+))?)\s*$")


def _header_role(header):
    norm = str(header or "").strip().lower()
    if any(k in norm for k in ("date", "timestamp")):
        return "date"
    if any(k in norm for k in ("asset", "ticker", "currency")) and not any(k in norm for k in ("amount", "price", "quantity")):
        return "asset"
    if "type" in norm:
        return "type"
    if any(k in norm for k in ("quantity", "asset amount", "operation amount")):
        return "quantity"
    if any(k in norm for k in ("price", "subtotal", "total", "fee", "net amount", "amount", "proceeds", "cost basis")):
        return "money"
    if any(k in norm for k in ("id", "hash", "xpub", "address")):
        return "identifier"
    if "account" in norm:
        return "account"
    if "note" in norm:
        return "notes"
    if "status" in norm:
        return "status"
    return "other"


def _synthetic_date(raw_value, row_index):
    text = str(raw_value or "").strip()
    if not text:
        return ""
    base = datetime(2024, 1, 15, 10, 0, 0) + timedelta(days=row_index * 7, minutes=row_index * 13)
    for pattern, fmt in DATE_PATTERNS:
        if pattern.match(text):
            return base.strftime(fmt)
    return "INVALID-DATE-SYNTH"


def _synthetic_number(raw_value, row_index, is_money=False):
    text = str(raw_value or "").strip()
    if not text:
        return ""
    match = NUMERIC_RE.match(text)
    if not match:
        return "INVALID-NUMBER-SYNTH"
    sign, dollar, _digits, decimals = match.groups()
    dec_places = len(decimals) if decimals is not None else (2 if is_money else 0)
    dec_places = min(dec_places, 8)
    base_value = (100.0 + row_index * 25.0) if is_money else (0.125 + row_index * 0.05)
    formatted = f"{base_value:.{dec_places}f}" if dec_places else str(int(base_value))
    return f"{sign}{dollar}{formatted}"


def _synthetic_cell(role, raw_value, row_index):
    text = str(raw_value or "").strip()
    if role == "date":
        return _synthetic_date(text, row_index)
    if role == "type":
        if not text:
            return ""
        return ALLOWED_TYPES.get(text.lower(), "UnknownType")
    if role == "asset":
        if not text:
            return ""
        upper = text.upper()
        return upper if upper in ALLOWED_ASSETS else "ASSET1"
    if role == "quantity":
        return _synthetic_number(text, row_index, is_money=False)
    if role == "money":
        return _synthetic_number(text, row_index, is_money=True)
    if role == "identifier":
        return f"SYNTH-ID-{row_index}" if text else ""
    if role == "account":
        return "Synthetic Account" if text else ""
    if role == "status":
        return "COMPLETE" if text else ""
    if role == "notes":
        return ""
    # Exclude arbitrary free text by default; keep only empty vs placeholder marker
    return ""


def _fallback(reason):
    return {
        "ok": False,
        "fallback_to_blank_template": True,
        "reason": reason,
        "csv_text": BLANK_TEMPLATE_CSV,
        "row_count": 2,
        "column_count": 9,
        "delimiter": ",",
        "redacted_fields": [
            "All real dates, quantities, balances, USD values, IDs, addresses, notes, filenames, and paths excluded.",
            "Using a clean blank BasisTrace synthetic template instead of the original file.",
        ],
    }


def build_synthetic_fixture(file_bytes):
    """Create an allowlist-sanitized synthetic CSV preserving schema & parsing shape."""
    if not file_bytes or len(file_bytes) > MAX_INPUT_BYTES or b"\x00" in file_bytes:
        return _fallback("File was empty, binary, or exceeded the 2 MB local fixture limit.")

    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _fallback("File was not readable UTF-8 CSV text.")

    sample = text[:4096]
    delimiter = ","
    for candidate in (",", ";", "\t"):
        if sample.count(candidate) > sample.count(delimiter):
            delimiter = candidate

    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    except csv.Error:
        return _fallback("CSV quoting or delimiters could not be parsed safely.")

    non_empty = [row for row in rows if any(cell.strip() for cell in row)]
    if len(non_empty) < 2:
        return _fallback("CSV did not contain a header row and at least one data row.")

    # Locate the first row that looks like a header (multiple non-empty cells)
    header_idx = 0
    for idx, row in enumerate(non_empty[:10]):
        if sum(1 for cell in row if cell.strip()) >= 3:
            header_idx = idx
            break

    raw_headers = non_empty[header_idx]
    safe_headers = []
    roles = []
    anonymized_header_count = 0
    for idx, cell in enumerate(raw_headers, start=1):
        cleaned = cell.strip()
        if cleaned.lower() in ALLOWED_HEADERS:
            safe_headers.append(cleaned)
            roles.append(_header_role(cleaned))
        else:
            safe_headers.append(f"Column_{idx}")
            roles.append(_header_role(cleaned))
            anonymized_header_count += 1

    data_rows = non_empty[header_idx + 1 : header_idx + 1 + MAX_SYNTHETIC_ROWS]
    if not data_rows:
        return _fallback("No data rows found after the detected header row.")

    output = io.StringIO()
    writer = csv.writer(output, delimiter=delimiter, lineterminator="\n")
    writer.writerow(safe_headers)
    for row_index, raw_row in enumerate(data_rows, start=1):
        padded = list(raw_row[: len(roles)]) + [""] * max(0, len(roles) - len(raw_row))
        synth_row = [_synthetic_cell(role, cell, row_index) for role, cell in zip(roles, padded)]
        writer.writerow(synth_row)

    redactions = [
        "Dates replaced with invented sequential 2024 dates preserving your date format pattern.",
        "Quantities, balances, prices, fees, and USD amounts replaced with invented numbers preserving decimal precision and parse-error shapes.",
        "Transaction IDs, hashes, account names, addresses, free-text notes, original filename, and file paths excluded.",
    ]
    if anonymized_header_count:
        redactions.append(f"{anonymized_header_count} unrecognized column header(s) renamed to Column_N.")

    csv_text = output.getvalue()
    detected_parser = "unknown"
    reproduction_verified = False
    try:
        from tempfile import NamedTemporaryFile
        from pathlib import Path
        from app.services.import_service import ImportService

        with NamedTemporaryFile(suffix=".csv", delete=False, mode="w", encoding="utf-8", newline="") as tmp:
            tmp.write(csv_text)
            tmp_path = Path(tmp.name)
        try:
            analysis = ImportService(str(tmp_path.parent)).analyze_import_file(str(tmp_path))
            detected_parser = str(analysis.get("detected_format") or "unknown")
            reproduction_verified = detected_parser not in {"", "unknown", "generic"}
        finally:
            tmp_path.unlink(missing_ok=True)
    except Exception:
        detected_parser = "unknown"
        reproduction_verified = False

    if not reproduction_verified:
        redactions.append("Parser round-trip could not confirm the exact native format — labeled as a generic synthetic example, not a verified reproduction.")

    return {
        "ok": True,
        "fallback_to_blank_template": False,
        "reason": "",
        "csv_text": csv_text,
        "row_count": len(data_rows),
        "column_count": len(safe_headers),
        "delimiter": delimiter,
        "detected_parser": detected_parser,
        "reproduction_verified": reproduction_verified,
        "redacted_fields": redactions,
    }
