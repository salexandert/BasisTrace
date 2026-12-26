"""Preview a folder without retaining its contents. Only reviewed CSVs may be saved."""
import copy
import datetime
import logging
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from itsdangerous import BadSignature, URLSafeSerializer
from werkzeug.utils import secure_filename

from app.services.document_preview_service import PreviewError, preview_document
from app.services.import_service import ImportService
from parsers import FIAT_EXCLUSION_REASON, _file_sha256


class BatchChanged(ValueError):
    pass


_commit_lock = Lock()
_fields = ('transactions', 'import_warnings', 'import_warning_reviews', 'import_receipts')
_TAX_DOCUMENT_TYPES = {
    'form_8949': 'Form 8949 summary',
    'schedule_d': 'Schedule D summary',
    'broker_form': 'Broker tax form (1099)',
    'filed_return': 'Filed tax return',
    'account_transcript': 'Tax account transcript',
    'payment_receipt': 'Tax payment receipt',
}


def _stage(case):
    staged = copy.copy(case)
    for field in _fields:
        setattr(staged, field, list(getattr(case, field, []) or []))
    staged.save = lambda description=None: None
    return staged


def _classify_non_transaction_csv(path):
    try:
        with Path(path).open('rb') as stream:
            doc_type, detail = preview_document(stream, Path(path).name)
    except PreviewError:
        return None
    except Exception:
        return None
    if doc_type in _TAX_DOCUMENT_TYPES:
        return dict(
            status=f"Tax document ({_TAX_DOCUMENT_TYPES[doc_type]}), not a transaction history",
            document_type=doc_type,
            reason='Upload tax summaries, filed returns, or payment evidence in Tax Evidence rather than Import.',
            detail=detail,
        )
    return None


def _looks_like_legacy_workpaper(path):
    name_lower = Path(path).name.lower()
    markers = ('cost basis', 'cost_basis', 'workpaper', 'short-term', 'short term', 'long-term', 'long term', 'realized')
    if any(marker in name_lower for marker in markers):
        return True
    try:
        with Path(path).open('r', encoding='utf-8-sig', errors='replace') as stream:
            sample = stream.read(4096).lower()
    except OSError:
        return False
    return sum(1 for marker in markers if marker in sample) >= 2


def _read(path, staged):
    tax_doc = _classify_non_transaction_csv(path)
    if tax_doc is not None:
        return tax_doc

    service = ImportService(str(path.parent))
    analysis = service.analyze_import_file(str(path))
    fmt = analysis['detected_format']
    if fmt not in {'ledger_live', 'coinbase_raw', 'cashapp', 'coinbase', 'gdax'}:
        if _looks_like_legacy_workpaper(path):
            return dict(
                status='May be a prior calculation; compare as evidence first',
                route_to='tax_evidence',
                reason='Prior cost-basis workpapers should be compared as evidence rather than imported as raw trades.',
            )
        return dict(status='Needs mapping')
    options = dict(header_row=analysis['header_row'], data_start_row=analysis['data_start_row'])
    if fmt in {'coinbase_raw', 'ledger_live'}:
        result = service.import_native_file(str(path), staged, **options)
    elif analysis['can_import'] and analysis['has_pricing']:
        result = service._transactional_import(str(path), staged, **options)
    else:
        return dict(status='Needs mapping', source=fmt)

    count = result.get('imported_count', 0)
    skipped_rows = result.get('skipped_rows') or []
    non_fiat_skipped = [
        row for row in skipped_rows
        if row.get('reason') != FIAT_EXCLUSION_REASON
    ]
    fiat_skipped_count = len(skipped_rows) - len(non_fiat_skipped)
    summary = dict(source=fmt, rows=count + len(non_fiat_skipped))
    if result.get('source_failure') or result.get('input_reliability_failed'):
        return dict(summary, status='Check source values')
    if not count:
        return dict(summary, status='Possible overlap or skipped rows' if result.get('skipped_count') else 'No usable rows')
    if result.get('skipped_count', 0) and (non_fiat_skipped or fiat_skipped_count != result.get('skipped_count', 0)):
        return dict(summary, status='Possible overlap or skipped rows')

    receipts = result.get('import_receipts') or []
    imported_receipts = [r for r in receipts if r.get('outcome') == 'Imported']
    fiat_receipts = [
        r for r in receipts
        if r.get('outcome') in ('Excluded', 'Skipped')
        and r.get('reason') == FIAT_EXCLUSION_REASON
        and not r.get('affects_calculations')
    ]
    if (
        len(imported_receipts) != count
        or len(imported_receipts) + len(fiat_receipts) != len(receipts)
        or any(
            not r.get('source_row') or r.get('source_sha256') != analysis['_source_sha256']
            for r in receipts
        )
    ):
        return dict(summary, status='Check source row receipts')

    kinds = Counter(str(r['imported_type']).lower() for r in imported_receipts)
    dates = [t.time_stamp.date().isoformat() for t in staged.transactions if str(t.source) == str(path)]
    ready = dict(
        summary,
        rows=count,
        status='Ready',
        coverage=f'{min(dates)} to {max(dates)}' if dates else '',
        source_rows=len({r['source_row'] for r in imported_receipts}),
        outgoing=kinds['send'],
        incoming=kinds['receive'],
        parsing_problems=0,
    )
    fiat_excluded_total = max(fiat_skipped_count, len(fiat_receipts))
    if fiat_excluded_total:
        ready['fiat_excluded'] = fiat_excluded_total
    return ready


def _exchange_family(fmt):
    normalized = str(fmt or '').strip().lower()
    if normalized in {'coinbase', 'coinbase_raw'}:
        return 'coinbase'
    return normalized


def _coverage_bounds(coverage):
    text = str(coverage or '').strip()
    if ' to ' not in text:
        return None
    start_raw, end_raw = text.split(' to ', 1)
    try:
        return (
            datetime.date.fromisoformat(start_raw.strip()),
            datetime.date.fromisoformat(end_raw.strip()),
        )
    except ValueError:
        return None


def _ranges_overlap(bounds_a, bounds_b):
    if not bounds_a or not bounds_b:
        return False
    return bounds_a[0] <= bounds_b[1] and bounds_b[0] <= bounds_a[1]


def _assets_overlap(assets_a, assets_b):
    if not assets_a or not assets_b:
        return True
    return bool(assets_a & assets_b)


def _overlap_rank(entry):
    info = entry['info']
    fmt = str(info.get('source') or '').strip().lower()
    fmt_rank = 2 if fmt == 'coinbase_raw' else (1 if fmt == 'coinbase' else 0)
    bounds = _coverage_bounds(info.get('coverage'))
    span_days = (bounds[1] - bounds[0]).days if bounds else -1
    rows = int(info.get('rows') or 0)
    return (-fmt_rank, -span_days, -rows, str(entry.get('digest') or ''), entry['index'])


def _infer_family_from_source(source_path, receipt_fmt=''):
    fmt = str(receipt_fmt or '').strip().lower()
    if fmt in {'coinbase', 'coinbase_raw'}:
        return 'coinbase'
    if fmt in {'cashapp', 'ledger_live', 'gdax'}:
        return fmt
    lower = Path(str(source_path or '')).name.lower()
    if 'coinbase' in lower:
        return 'coinbase'
    if 'cashapp' in lower or 'cash_app' in lower or 'cash app' in lower:
        return 'cashapp'
    if 'ledger' in lower:
        return 'ledger_live'
    if 'gdax' in lower:
        return 'gdax'
    return ''


def _event_multiset_key(ts, asset, qty):
    if ts is None:
        return None
    try:
        if getattr(ts, 'tzinfo', None) is not None:
            norm = ts.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        else:
            norm = ts
        sec = norm.strftime('%Y-%m-%dT%H:%M:%S')
        return (sec, str(asset or '').strip().upper(), round(abs(float(qty or 0.0)), 8))
    except (TypeError, ValueError):
        return None


def _existing_source_profiles(case):
    receipt_fmts = {}
    for receipt in getattr(case, 'import_receipts', []) or []:
        if receipt.get('outcome') != 'Imported':
            continue
        fmt = receipt.get('detected_format') or receipt.get('parser') or receipt.get('source_format') or ''
        if not fmt:
            continue
        for key in (
            str(receipt.get('source') or ''),
            str(receipt.get('source_file') or ''),
            Path(str(receipt.get('source') or receipt.get('source_file') or '')).name,
        ):
            if key and key not in receipt_fmts:
                receipt_fmts[key] = fmt

    by_source = defaultdict(lambda: {'dates': [], 'keys': Counter(), 'assets': set(), 'fmt': ''})
    for tx in getattr(case, 'transactions', []) or []:
        src = str(getattr(tx, 'source', '') or '')
        if not src:
            continue
        profile = by_source[src]
        if not profile['fmt']:
            profile['fmt'] = receipt_fmts.get(src) or receipt_fmts.get(Path(src).name, '')
        sym = str(getattr(tx, 'symbol', '') or '').strip().upper()
        if sym:
            profile['assets'].add(sym)
        ts = getattr(tx, 'time_stamp', None)
        if ts is not None:
            profile['dates'].append(ts.date())
            key = _event_multiset_key(ts, getattr(tx, 'symbol', ''), getattr(tx, 'quantity', 0))
            if key is not None:
                profile['keys'][key] += 1

    profiles = []
    for src, data in sorted(by_source.items()):
        family = _infer_family_from_source(src, data['fmt'])
        if not family or not data['dates']:
            continue
        profiles.append({
            'source': src,
            'label': Path(src).name,
            'family': family,
            'bounds': (min(data['dates']), max(data['dates'])),
            'keys': data['keys'],
            'assets': data['assets'],
        })
    return profiles


def _mark_overlapping_existing_sources(entries, case):
    profiles = _existing_source_profiles(case)
    if not profiles:
        return 0
    overlap_count = 0
    for entry in entries:
        if entry['info'].get('status') != 'Ready':
            continue
        family = _exchange_family(entry['info'].get('source'))
        bounds = _coverage_bounds(entry['info'].get('coverage'))
        if not family or not bounds:
            continue
        match = next(
            (
                p for p in profiles
                if p['family'] == family
                and _ranges_overlap(bounds, p['bounds'])
                and _assets_overlap(entry.get('assets'), p.get('assets'))
            ),
            None,
        )
        if match is None:
            continue
        candidate_keys = entry.get('event_keys') or Counter()
        coincidences = sum(min(count, match['keys'].get(k, 0)) for k, count in candidate_keys.items())
        existing_label = match['label']
        prev_info = entry['info']
        entry['info'] = {
            'source': prev_info.get('source'),
            'rows': prev_info.get('rows'),
            'source_rows': prev_info.get('source_rows'),
            'outgoing': prev_info.get('outgoing'),
            'incoming': prev_info.get('incoming'),
            'coverage': prev_info.get('coverage'),
            'status': f"Possible overlap with existing {existing_label}",
            'overlap_with': existing_label,
            'candidate_coincidences': coincidences,
            'reason': (
                f"This file covers an overlapping date range from the same exchange as already-imported {existing_label}"
                + (f" ({coincidences} candidate timing/asset/quantity coincidence(s)). " if coincidences else ". ")
                + "It was not preselected; import separately only after verifying it contains distinct activity."
            ),
        }
        entry['keep'] = False
        overlap_count += 1
    return overlap_count


def _mark_overlapping_batch_files(candidates):
    by_family = defaultdict(list)
    for entry in candidates:
        if entry['info'].get('status') != 'Ready':
            continue
        family = _exchange_family(entry['info'].get('source'))
        if not family:
            continue
        by_family[family].append(entry)

    overlap_count = 0
    for family_entries in by_family.values():
        if len(family_entries) < 2:
            continue
        ordered = sorted(family_entries, key=_overlap_rank)
        kept = []
        for entry in ordered:
            bounds = _coverage_bounds(entry['info'].get('coverage'))
            primary = next(
                (
                    item for item in kept
                    if _ranges_overlap(bounds, _coverage_bounds(item['info'].get('coverage')))
                    and _assets_overlap(entry.get('assets'), item.get('assets'))
                ),
                None,
            )
            if primary is not None:
                primary_name = primary['name']
                prev_info = entry['info']
                entry['info'] = {
                    'source': prev_info.get('source'),
                    'rows': prev_info.get('rows'),
                    'source_rows': prev_info.get('source_rows'),
                    'outgoing': prev_info.get('outgoing'),
                    'incoming': prev_info.get('incoming'),
                    'coverage': prev_info.get('coverage'),
                    'status': f"Possible overlap with {primary_name} in this batch",
                    'overlap_with': primary_name,
                    'reason': (
                        'This file covers an overlapping date range from the same exchange. '
                        'Confirm the primary export first or import separately after reviewing.'
                    ),
                }
                entry['keep'] = False
                overlap_count += 1
            else:
                kept.append(entry)
    return overlap_count


def _classify_non_csv_document(stream, name, suffix):
    try:
        stream.seek(0)
    except Exception:
        pass
    try:
        doc_type, detail = preview_document(stream, name)
    except PreviewError as exc:
        if suffix == '.xls':
            return dict(
                status='Legacy spreadsheet (.xls) — save as CSV to import transactions or add as Tax Evidence',
                route_to='export_csv',
                detail=str(exc),
            )
        if suffix == '.xlsx':
            return dict(
                status='Spreadsheet (.xlsx) — export as CSV to import transactions (check for CSV overlap)',
                route_to='export_csv',
                detail=str(exc),
            )
        return dict(
            status='PDF document — add in Tax Evidence (local OCR planned)',
            route_to='tax_evidence',
            reason='PDF files are not imported as transactions.',
            detail=str(exc),
        )
    except Exception:
        logging.getLogger(__name__).warning('Folder non-CSV document could not be previewed', exc_info=True)
        if suffix == '.xls':
            return dict(
                status='Legacy spreadsheet (.xls) — save as CSV to import transactions or add as Tax Evidence',
                route_to='export_csv',
            )
        if suffix == '.xlsx':
            return dict(
                status='Spreadsheet (.xlsx) — export as CSV to import transactions (check for CSV overlap)',
                route_to='export_csv',
            )
        return dict(
            status='PDF document — add in Tax Evidence (local OCR planned)',
            route_to='tax_evidence',
            reason='PDF files are not imported as transactions.',
        )
    if doc_type in _TAX_DOCUMENT_TYPES:
        return dict(
            status=f"Tax document ({_TAX_DOCUMENT_TYPES[doc_type]}), route to Tax Evidence",
            document_type=doc_type,
            route_to='tax_evidence',
            reason='Add tax summaries, broker forms, filed returns, or payment evidence in Tax Evidence rather than Import.',
            detail=detail,
        )
    if suffix == '.xlsx':
        return dict(
            status='Spreadsheet (.xlsx) — export as CSV to import transactions (check for CSV overlap)',
            route_to='export_csv',
            detail=detail,
        )
    if suffix == '.xls':
        return dict(
            status='Legacy spreadsheet (.xls) — save as CSV to import transactions or add as Tax Evidence',
            route_to='export_csv',
            detail=detail,
        )
    return dict(
        status='PDF document — review and add in Tax Evidence if relevant',
        route_to='tax_evidence',
        reason='PDF files are not imported as transactions.',
        detail=detail,
    )


def _classify_non_csv_file(upload, name, suffix):
    if suffix in {'.pdf', '.xlsx', '.xls'}:
        return _classify_non_csv_document(upload.stream, name, suffix)
    if suffix in {'.jpg', '.jpeg', '.png'}:
        return dict(
            status='Image evidence — add in Tax Evidence (local OCR planned)',
            route_to='tax_evidence',
            reason='Screenshots and photos are not imported as transactions.',
        )
    return dict(status='Unsupported file type (excluded)')


def folder_review(files, tokens, case, destination, secret):
    if not files:
        raise BatchChanged('Choose CSV files and review the batch first.')
    signer = URLSafeSerializer(secret, salt='folder-import-v1')
    with _commit_lock, TemporaryDirectory() as temp:
        revision = getattr(case, 'revision_num', None)
        imported = {r.get('source_sha256') for r in getattr(case, 'import_receipts', []) or []
                    if r.get('outcome') == 'Imported'}
        batch_files = {}
        entries = []
        for index, upload in enumerate(files):
            raw_name = upload.filename or ''
            name = secure_filename(raw_name)
            suffix = Path(name or raw_name).suffix.lower()
            if suffix != '.csv':
                info = _classify_non_csv_file(upload, name or raw_name, suffix)
                entries.append(dict(index=index, name=name or raw_name, is_csv=False, keep=False, info=info))
                continue
            path = Path(temp) / str(index) / name[:110]
            path.parent.mkdir()
            upload.save(path)
            digest = _file_sha256(path)
            target = Path(destination) / (name[:-4][:90] + '-' + digest[:20] + '.csv')
            path = path.rename(path.with_name(target.name))
            entry = dict(index=index, name=name, path=path, target=target, digest=digest, is_csv=True, keep=False)
            if digest in imported:
                entry['info'] = dict(status='Already imported in this case')
            elif digest in batch_files:
                entry['info'] = dict(status=f"Exact copy of {batch_files[digest]} in this batch")
            else:
                candidate = _stage(case)
                try:
                    info = _read(path, candidate)
                except Exception:
                    logging.getLogger(__name__).warning('Folder CSV could not be interpreted', exc_info=True)
                    info = dict(status='Unreadable CSV')
                entry['info'] = info
                if info['status'] == 'Ready':
                    batch_files[digest] = name
                    entry['keep'] = True
                    entry['event_keys'] = Counter(
                        k for k in (
                            _event_multiset_key(t.time_stamp, t.symbol, t.quantity)
                            for t in candidate.transactions
                            if str(t.source) == str(path)
                        )
                        if k is not None
                    )
                    entry['assets'] = {
                        str(getattr(t, 'symbol', '') or '').strip().upper()
                        for t in candidate.transactions
                        if str(t.source) == str(path) and str(getattr(t, 'symbol', '') or '').strip()
                    }
            entries.append(entry)

        overlap_warnings = _mark_overlapping_existing_sources(entries, case)
        overlap_warnings += _mark_overlapping_batch_files(entries)
        inventory, selected, ready_entries = [], [], []
        for entry in entries:
            info = entry['info']
            if entry.get('is_csv') and entry['keep'] and info.get('status') == 'Ready':
                selected.append((entry['path'], entry['target'], entry['digest'], info.copy(), info))
                info['token'] = signer.dumps([revision, entry['name'], entry['digest'], info])
                ready_entries.append(entry)
            inventory.append(info)
        if not tokens:
            return dict(files=inventory, revision=revision, total_warnings=overlap_warnings)

        non_csv_indices = {entry['index'] for entry in entries if not entry.get('is_csv')}
        if len(tokens) == len(files):
            token_pairs = []
            for entry in entries:
                submitted = tokens[entry['index']]
                if not entry.get('is_csv'):
                    if submitted:
                        raise BatchChanged('Non-CSV files cannot be imported from a folder batch.')
                    continue
                token_pairs.append((entry, submitted))
        elif non_csv_indices and len(tokens) == len(ready_entries):
            token_pairs = list(zip(ready_entries, tokens))
        else:
            raise BatchChanged('Choose CSV files and review the batch first.')

        if not selected or not token_pairs:
            raise BatchChanged('Choose CSV files and review the batch first.')

        for entry, submitted in token_pairs:
            info = entry['info']
            try:
                if not submitted or 'token' not in info or signer.loads(submitted) != signer.loads(info['token']):
                    raise BatchChanged('The file, revision or row counts changed. Review the folder again.')
            except BadSignature as exc:
                raise BatchChanged('Review this folder again before saving.') from exc

        Path(destination).mkdir(parents=True, exist_ok=True)
        staged = _stage(case)
        created = []
        try:
            for path, target, digest, info, _ in selected:
                if not target.exists():
                    with target.open('xb') as dest, path.open('rb') as src:
                        created.append(target)
                        shutil.copyfileobj(src, dest)
                if _file_sha256(target) != digest or _read(target, staged) != info:
                    raise BatchChanged('The retained file differs from the preview. Review the batch again.')
                for receipt in getattr(staged, 'import_receipts', []) or []:
                    if receipt.get('source_sha256') == digest and info.get('source'):
                        receipt['detected_format'] = info['source']
            if getattr(case, 'revision_num', None) != revision:
                raise BatchChanged('The active revision changed. Review the folder again.')
            prior = {key: getattr(case, key, None) for key in _fields}
            prior_last = getattr(case, 'last_import_result', None)
            try:
                for key in _fields:
                    setattr(case, key, getattr(staged, key))
                last_parser = selected[-1][3].get('source') if selected else 'unknown'
                case.last_import_result = {
                    'parser': last_parser,
                    'imported_count': sum(info['rows'] for _, _, _, info, _ in selected),
                    'skipped_count': sum(info.get('fiat_excluded', 0) for _, _, _, info, _ in selected),
                    'error_code': 'NONE',
                }
                case.save(description=f'Imported {len(selected)} reviewed CSV files from folders')
            except Exception:
                for key, value in prior.items():
                    setattr(case, key, value)
                case.last_import_result = prior_last
                raise
        except Exception:
            for target in created:
                target.unlink(missing_ok=True)
            raise
        for _, target, _, _, entry_info in selected:
            entry_info.pop('token', None)
            entry_info['retained_name'] = target.name
        return dict(
            files=inventory,
            previous_revision=revision,
            revision=case.revision_num,
            imported_count=sum(info['rows'] for _, _, _, info, _ in selected),
            outgoing_count=sum(info.get('outgoing', 0) for _, _, _, info, _ in selected),
            incoming_count=sum(info.get('incoming', 0) for _, _, _, info, _ in selected),
            parsing_problems=0,
        )
