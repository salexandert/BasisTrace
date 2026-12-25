"""Preview a folder without retaining its contents. Only reviewed CSVs may be saved."""
import copy
import logging
import shutil
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from itsdangerous import BadSignature, URLSafeSerializer
from werkzeug.utils import secure_filename

from app.services.import_service import ImportService
from parsers import _file_sha256


class BatchChanged(ValueError):
    pass


_commit_lock = Lock()
_fields = ('transactions', 'import_warnings', 'import_warning_reviews', 'import_receipts')


def _stage(case):
    staged = copy.copy(case)
    for field in _fields:
        setattr(staged, field, list(getattr(case, field, []) or []))
    staged.save = lambda description=None: None
    return staged


def _read(path, staged):
    service = ImportService(str(path.parent))
    analysis = service.analyze_import_file(str(path))
    fmt = analysis['detected_format']
    if fmt not in {'ledger_live', 'coinbase_raw', 'cashapp', 'coinbase', 'gdax'}:
        return dict(status='Needs mapping')
    options = dict(header_row=analysis['header_row'], data_start_row=analysis['data_start_row'])
    if fmt in {'coinbase_raw', 'ledger_live'}:
        result = service.import_native_file(str(path), staged, **options)
    elif analysis['can_import'] and analysis['has_pricing']:
        result = service._transactional_import(str(path), staged, **options)
    else:
        return dict(status='Needs mapping', source=fmt)
    count = result.get('imported_count', 0)
    summary = dict(source=fmt, rows=count + result.get('skipped_count', 0))
    if result.get('source_failure') or result.get('input_reliability_failed'):
        return dict(summary, status='Check source values')
    if result.get('skipped_count') or not count:
        return dict(summary, status='Possible overlap or skipped rows' if result.get('skipped_count') else 'No usable rows')
    receipts = result.get('import_receipts') or []
    if (len(receipts) != count or any(r.get('outcome') != 'Imported' or not r.get('source_row')
                                     or r.get('source_sha256') != analysis['_source_sha256']
                                     for r in receipts)):
        return dict(summary, status='Check source row receipts')
    kinds = Counter(str(r['imported_type']).lower() for r in receipts)
    dates = [t.time_stamp.date().isoformat() for t in staged.transactions if str(t.source) == str(path)]
    return dict(summary, status='Ready', coverage=f'{min(dates)} to {max(dates)}' if dates else '',
                source_rows=len({r['source_row'] for r in receipts}),
                outgoing=kinds['send'], incoming=kinds['receive'])


def folder_review(files, tokens, case, destination, secret):
    if not files or (tokens and len(tokens) != len(files)):
        raise BatchChanged('Choose CSV files and review the batch first.')
    signer = URLSafeSerializer(secret, salt='folder-import-v1')
    with _commit_lock, TemporaryDirectory() as temp:
        revision = getattr(case, 'revision_num', None)
        imported = {r.get('source_sha256') for r in getattr(case, 'import_receipts', []) or []
                    if r.get('outcome') == 'Imported'}
        batch_files = {}
        staged = _stage(case)
        inventory, selected = [], []
        for index, upload in enumerate(files):
            name = secure_filename(upload.filename or '')
            if not name.lower().endswith('.csv'):
                raise BatchChanged('Only transaction CSVs can be reviewed.')
            path = Path(temp) / str(index) / name[:110]
            path.parent.mkdir()
            upload.save(path)
            digest = _file_sha256(path)
            target = Path(destination) / (name[:-4][:90] + '-' + digest[:20] + '.csv')
            path = path.rename(path.with_name(target.name))
            if digest in imported:
                info = dict(status='Already imported in this case')
            elif digest in batch_files:
                info = dict(status=f"Exact copy of {batch_files[digest]} in this batch")
            else:
                candidate = _stage(staged)
                try:
                    info = _read(path, candidate)
                except Exception:
                    logging.getLogger(__name__).warning('Folder CSV could not be interpreted', exc_info=True)
                    info = dict(status='Unreadable CSV')
                if info['status'] == 'Ready':
                    staged = candidate
                    batch_files[digest] = name
                    selected.append((path, target, digest, info.copy()))
                    info['token'] = signer.dumps([revision, name, digest, info])
            inventory.append(info)
            if tokens:
                try:
                    if 'token' not in info or signer.loads(tokens[index]) != signer.loads(info['token']):
                        raise BatchChanged('The file, revision or row counts changed. Review the folder again.')
                except BadSignature as exc:
                    raise BatchChanged('Review this folder again before saving.') from exc
        if not tokens:
            return dict(files=inventory, revision=revision)

        Path(destination).mkdir(parents=True, exist_ok=True)
        staged = _stage(case)
        created = []
        try:
            for path, target, digest, info in selected:
                if not target.exists():
                    with target.open('xb') as dest, path.open('rb') as src:
                        created.append(target)
                        shutil.copyfileobj(src, dest)
                if _file_sha256(target) != digest or _read(target, staged) != info:
                    raise BatchChanged('The retained file differs from the preview. Review the batch again.')
            if getattr(case, 'revision_num', None) != revision:
                raise BatchChanged('The active revision changed. Review the folder again.')
            prior = {key: getattr(case, key, None) for key in _fields}
            try:
                for key in _fields:
                    setattr(case, key, getattr(staged, key))
                case.save(description=f'Imported {len(files)} reviewed CSV files from folders')
            except Exception:
                for key, value in prior.items():
                    setattr(case, key, value)
                raise
        except Exception:
            for target in created:
                target.unlink(missing_ok=True)
            raise
        for entry, (_, target, _, _) in zip(inventory, selected):
            entry.pop('token', None)
            entry['retained_name'] = target.name
        return dict(files=inventory, previous_revision=revision, revision=case.revision_num,
                    imported_count=sum(info['rows'] for info in inventory))
