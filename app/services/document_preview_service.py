"""Read-only, local document hints. No extracted value becomes a filing fact."""
import csv
import io
import re
from pathlib import Path
from zipfile import ZipFile

from app.services.tax_total_extraction_service import _read_pdf_pages, _read_xlsx_sheets, MAX_TEXT_ROWS


class PreviewError(ValueError):
    pass


_DASH_TRANSLATION = str.maketrans({
    '\u2010': '-',
    '\u2011': '-',
    '\u2012': '-',
    '\u2013': '-',
    '\u2014': '-',
    '\u2015': '-',
    '\u2212': '-',
})


_MARKERS = {
    'form_8949': r'\bform\s*8949\b',
    'schedule_d': r'\bschedule\s+d\b',
    'broker_form': r'\b(?:(?:form\s*|broker\s+)1099(?:[- ](?:da|b|misc|int))?|1099[- ](?:da|b|misc|int)|broker summary)\b',
    'filed_return': r'\b(?:form\s*1040|individual income tax return)\b',
    'wage_income_transcript': r'\b(?:wage\s+and\s+income\s+transcript|wage\s*&\s*income\s+transcript)\b',
    'account_transcript': r'\b(?:account transcript|record of account)\b',
    'payment_receipt': r'\b(?:payment confirmation|payment receipt|eftps)\b',
    'estimate': r'\b(?:draft|estimate|projection)\b',
}


def _rows(stream, suffix):
    if suffix == '.pdf':
        pages, error = _read_pdf_pages(stream)
        if error:
            raise PreviewError(error)
        for page, lines in enumerate(pages, 1):
            for number, line in enumerate(lines, 1):
                yield f'Page {page}, text line {number}', line
    elif suffix == '.xlsx':
        # Python 3.10's spooled uploads lack seekable(), required by ZipExtFile.
        raw = stream.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024:
            raise PreviewError('Use a smaller workbook or record a local reference.')
        stream = io.BytesIO(raw)
        with ZipFile(stream) as archive:
            if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
                raise PreviewError('Workbook is too large to inspect. Use a local reference instead.')
        stream.seek(0)
        for sheet, rows in _read_xlsx_sheets(stream):
            for number, row in enumerate(rows, 1):
                yield f'{sheet}, row {number}', ' | '.join(str(cell) if cell is not None else '' for cell in row)
    elif suffix in {'.csv', '.txt'}:
        content = stream.read(2 * 1024 * 1024 + 1)
        if len(content) > 2 * 1024 * 1024 or b'\0' in content:
            raise PreviewError('Use a smaller UTF-8 document or record a local reference.')
        text = content.decode('utf-8-sig')
        if suffix == '.csv':
            for number, row in enumerate(csv.reader(io.StringIO(text), strict=True), 1):
                yield f'CSV record {number}', ' | '.join(row)
        else:
            for number, line in enumerate(text.splitlines(), 1):
                yield f'Line {number}', line
    else:
        raise PreviewError('No local text reader for this format. Use a searchable PDF, XLSX or text file, or record a local reference.')


def preview_document(stream, name):
    hits = {}
    has_text = False
    suffix = Path(name).suffix.lower()
    try:
        for index, (location, line) in enumerate(_rows(stream, suffix)):
            if index >= MAX_TEXT_ROWS:
                raise PreviewError('The document exceeds the preview limit. Use Import for transaction files or record a local reference.')
            if not line.strip(' |'):
                continue
            has_text = True
            normalized_line = line.translate(_DASH_TRANSLATION)
            for kind, pattern in _MARKERS.items():
                match = re.search(pattern, normalized_line, re.IGNORECASE)
                if match:
                    hits.setdefault(kind, f'{location}: {match.group(0)}')
            if (re.search(r'\b(?:transaction type|operation type|txid)\b', normalized_line, re.I)
                    and re.search(r'\b(?:asset|currency|quantity|amount)\b', normalized_line, re.I)):
                hits.setdefault('transaction_csv', f'{location}: transaction and asset columns')
            if suffix in {'.csv', '.xlsx'}:
                has_st_proceeds = bool(re.search(r'\bshort[- ]term\s+proceeds\b', normalized_line, re.I))
                has_lt_proceeds = bool(re.search(r'\blong[- ]term\s+proceeds\b', normalized_line, re.I))
                has_tax_year = bool(re.search(r'\btax\s+year\b', normalized_line, re.I))
                has_st_summary = bool(re.search(
                    r'\bshort[- ]term\s+(?:proceeds|cost\s+basis|basis|gain(?:\s*(?:/|or)\s*loss)?)\b',
                    normalized_line,
                    re.I,
                ))
                has_lt_summary = bool(re.search(
                    r'\blong[- ]term\s+(?:proceeds|cost\s+basis|basis|gain(?:\s*(?:/|or)\s*loss)?)\b',
                    normalized_line,
                    re.I,
                ))
                has_tx_level_col = bool(re.search(
                    r'\b(?:timestamp|operation type|transaction type|asset amount)\b',
                    normalized_line,
                    re.I,
                ))
                if not has_tx_level_col and (
                    (has_st_proceeds and has_lt_proceeds)
                    or (has_tax_year and has_st_summary and has_lt_summary)
                ):
                    hits.setdefault('schedule_d', f'{location}: annual short-term/long-term tax summary columns')
    except PreviewError:
        raise
    except Exception as exc:
        raise PreviewError('Cannot read this document. Check its format and encoding or use a local reference.') from exc
    finally:
        stream.seek(0)
    if not has_text:
        raise PreviewError('No readable text. Choose a searchable document or use a local reference.')
    if hits:
        filename = Path(name).stem.replace('_', ' ').translate(_DASH_TRANSLATION)
        for kind, pattern in _MARKERS.items():
            match = re.search(pattern, filename, re.I)
            if match:
                hits.setdefault(kind, f'Filename: {match.group(0)}')
    if len(hits) > 1:
        return 'other', 'Multiple document types found. Check the original. ' + '; '.join(hits.values())
    if hits:
        return next(iter(hits.items()))
    return 'other', 'No clear document type in the content. Check the original'
