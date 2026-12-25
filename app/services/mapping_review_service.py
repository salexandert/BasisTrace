"""Deterministic local CSV proposals. A saved layout is never permission to import."""
import csv
import hashlib
import json
import math
import re
from datetime import datetime, timedelta
from pathlib import Path

from date_parsing import GAINZ_TZINFOS, parse_gainz_datetime
from parsers import IMPORT_MAPPING_FIELDS, REQUIRED_IMPORT_FIELDS, _file_sha256


class MappingReviewError(ValueError):
    pass


_NUMBER = re.compile(r'(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_USD_FIELDS = {'asset_price', 'fiat_amount', 'subtotal', 'total', 'net_amount'}


def _review_date(value, number):
    text = value.strip()
    if re.match(r'^(?:0?[1-9]|1[012])[/.-](?:0?[1-9]|1[012])[/.-]\d{2,4}(?=\D|$)', text):
        raise MappingReviewError(f'Row {number} has an ambiguous date. Use YYYY-MM-DD with the time and time zone.')
    zone = re.search(r'(?<=\d)\s*([A-Za-z]+)(?=\s*(?:[+-]\d|$))', text)
    if zone and zone[1] not in (*GAINZ_TZINFOS, 'Z', 'z', 'AM', 'PM', 'am', 'pm'):
        raise MappingReviewError(f'Row {number} has an unknown time zone. Use UTC or a numeric offset.')
    offset = re.search(r'([+-])(\d{1,2}):?(\d{2})$', text) if ':' in text else None
    if offset and (zone or int(offset[2]) >= 24 or int(offset[3]) >= 60):
        raise MappingReviewError(f'Row {number} needs one valid time zone. Use UTC or an offset such as -05:00.')
    try:
        # The parser otherwise silently fills missing calendar fields from the host clock.
        first = parse_gainz_datetime(text, default=datetime(2000, 1, 1))
        second = parse_gainz_datetime(text, default=datetime(2001, 2, 2))
        if first != second or not re.search(rf'(?<!\d){first.year:04d}(?!\d)', text):
            raise ValueError
        if offset:
            expected = timedelta(hours=int(offset[2]), minutes=int(offset[3]))
            if first.utcoffset() != (-expected if offset[1] == '-' else expected):
                raise ValueError
        return first.isoformat(sep=' ')
    except (ValueError, OverflowError) as exc:
        raise MappingReviewError(f'Row {number} needs a complete date. Use YYYY-MM-DD and check the time zone.') from exc


def _check_amount(raw, number, column, *, usd):
    text = raw.strip()
    if not text:
        return
    if text.startswith('(') and text.endswith(')'):
        text = text[1:-1].strip()
    elif text.startswith(('+', '-')):
        text = text[1:].strip()
    if usd:
        text = text.removeprefix('$').strip()
    if not _NUMBER.fullmatch(text) or not math.isfinite(float(text.replace(',', ''))):
        unit = 'USD ' if usd else ''
        raise MappingReviewError(f'Row {number}, column {column}: check the {unit}amount and decimal point.')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def layout_id(analysis):
    return fingerprint(['mapped-v1', analysis['columns'], analysis['header_row'], analysis['data_start_row']])


def propose_layout(transactions, analysis):
    key = layout_id(analysis)
    for receipt in reversed(getattr(transactions, 'import_receipts', []) or []):
        if receipt.get('mapping_schema') != key or receipt.get('outcome') != 'Imported':
            continue
        try:
            mapping = json.loads(receipt['column_mapping_json'])
            validate_roles(mapping, analysis['columns'])
        except (KeyError, ValueError, TypeError):
            return
        analysis.update(suggested_mapping=mapping, reused_layout=True)
        return


def validate_roles(mapping, columns):
    allowed = {item['field'] for item in IMPORT_MAPPING_FIELDS}
    if not isinstance(mapping, dict) or not set(REQUIRED_IMPORT_FIELDS).issubset(mapping):
        raise MappingReviewError('Choose the date, transaction type, symbol and quantity columns.')
    if any(key not in allowed or not isinstance(value, str) or value not in columns
           for key, value in mapping.items()):
        raise MappingReviewError('Use only the columns shown in this preview.')
    if len(set(mapping.values())) != len(mapping):
        raise MappingReviewError('Each source column can have only one role. Check the USD value and fee columns.')


def check_layout(path, analysis, mapping):
    if analysis['detected_format'] in {'coinbase_raw', 'ledger_live'}:
        raise MappingReviewError('Use the native source preview for this file.')
    validate_roles(mapping, analysis['columns'])
    header, start = analysis['header_row'], analysis['data_start_row']
    if not 1 <= header < start:
        raise MappingReviewError('The first transaction must follow the header.')
    count = 0
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        for number, row in enumerate(csv.reader(stream, strict=True), 1):
            if number == header:
                if (row != analysis['columns'] or any(not c.strip() for c in row)
                        or len(set(c.strip().casefold() for c in row)) != len(row)):
                    raise MappingReviewError('Use unique, nonempty column headers before importing.')
                date_index = row.index(mapping['date'])
                quantity_index = row.index(mapping['asset_amount'])
                amounts = [(row.index(column), column, role) for role, column in mapping.items()
                           if role in _USD_FIELDS or role == 'fee']
                fee_currency = row.index(mapping['fee_currency']) if 'fee_currency' in mapping else None
            if number < start:
                continue
            if len(row) != len(analysis['columns']):
                raise MappingReviewError(f'Check the number of columns on row {number}.')
            _review_date(row[date_index], number)
            quantity = row[quantity_index].strip()
            if not re.fullmatch(r'[+-]?' + _NUMBER.pattern, quantity) or not math.isfinite(float(quantity.replace(',', ''))):
                raise MappingReviewError(f'Check the exact quantity and decimal point on row {number}.')
            for index, column, role in amounts:
                usd = role != 'fee' or fee_currency is None or row[fee_currency].strip().upper() in ('', 'USD')
                _check_amount(row[index], number, column, usd=usd)
            count += 1
    if not count:
        raise MappingReviewError('No transaction rows found. Check the first data row.')
    return count


def review_rows(path, transactions, analysis, mapping, result, expected_count, confirmation):
    receipts = result.get('import_receipts') or []
    digest = analysis['_source_sha256']
    if digest != _file_sha256(path) or any(row.get('source_sha256') != digest for row in receipts):
        raise MappingReviewError('The source changed. Upload it again before reviewing.')
    start = analysis['data_start_row']
    expected_rows = {str(i) for i in range(start, start + expected_count)}
    if (len(receipts) != expected_count
            or {str(row.get('source_row')) for row in receipts} != expected_rows
            or result.get('input_reliability_failed')
            or any(row.get('outcome') != 'Imported' and row.get('affects_calculations') for row in receipts)):
        raise MappingReviewError('Not all source rows could be accounted for safely. Check the mapping and original file.')
    key = layout_id(analysis)
    token = fingerprint([str(path), digest, transactions.revision_num, key, mapping, receipts])
    if confirmation is not None:
        if confirmation != token:
            raise MappingReviewError('The source, mapping or revision changed. Review the rows again.')
        for row in receipts:
            row['mapping_schema'] = key
        return
    fields = ('source_row', 'original_type', 'imported_type', 'asset', 'source_quantity',
              'quantity', 'gross_usd', 'fee_usd', 'net_usd', 'outcome')
    preview = [{k: str(row[k]) if row.get(k) is not None else '' for k in fields}
               for row in receipts[:5]]
    by_number = {int(row['source_row']): row for row in preview}
    roles = [(item['label'], mapping[item['field']]) for item in IMPORT_MAPPING_FIELDS
             if item['field'] in mapping]
    # Read literal cells, not normalized parser values. Exclude unmapped columns.
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        for number, cells in enumerate(csv.reader(stream, strict=True), 1):
            if number not in by_number:
                continue
            source = dict(zip(analysis['columns'], cells))
            item = by_number.pop(number)
            item['interpreted_date'] = _review_date(source[mapping['date']], number)
            item['source_cells'] = [
                dict(role=role, column=column, literal=source[column]) for role, column in roles]
            if not by_number:
                break
    if by_number or digest != _file_sha256(path):
        raise MappingReviewError('The source changed. Upload it again before reviewing.')
    outgoing_count = sum(1 for row in receipts if str(row.get('imported_type') or '').lower() == 'send')
    incoming_count = sum(1 for row in receipts if str(row.get('imported_type') or '').lower() == 'receive')
    return dict(
        preview_id=token,
        count=len(receipts),
        imported=result['imported_count'],
        parsing_problems=0,
        outgoing=outgoing_count,
        incoming=incoming_count,
        source_digest=digest,
        rows=preview,
    )
