from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from Tests.test_cpa_review_brief import client


def ledger(n):
    return (b'Operation Date,Currency Ticker,Operation Type,Operation Amount,Operation Fees,'
            b'Operation Hash,Account Name,Account xpub\n' +
            f'2024-12-0{n}T10:00:00Z,XRP,IN,1.25,0,qa-{n},Wallet A,synthetic\n'.encode())


def batch(client, sources, tokens=()):
    return client.post('/import_transactions/folder_review', data={
        'files': [(BytesIO(data), 'history.csv') for data in sources], 'token': list(tokens)})


def test_folder_review(client):
    case = client.application.config['transactions']
    before = len(case.transactions)
    sources = [ledger(1), ledger(2)]
    preview = batch(client, sources + [ledger(1), b'invalid']).json['files']
    assert [item['status'] for item in preview[:2]] == ['Ready', 'Ready'], preview
    assert 'repeated' in preview[2]['status']
    assert 'token' not in preview[3]
    assert preview[0]['coverage'].startswith('2024-12-01')
    tokens = [item['token'] for item in preview[:2]]
    assert batch(client, [ledger(1), ledger(3)], tokens).status_code == 409
    assert len(case.transactions) == before
    saved = batch(client, sources, tokens)
    assert saved.status_code == 200, saved.json
    assert saved.json['imported_count'] == 2
    assert len(case.transactions) == before + 2
    assert batch(client, sources, tokens).status_code == 409
    assert len(case.transactions) == before + 2


def test_folder_preview_does_not_retain_files_or_allow_stale_case(client):
    folder = Path(client.application.config['UPLOAD_FOLDER'])
    case = client.application.config['transactions']
    before = list(case.transactions)
    preview = batch(client, [ledger(1)]).json
    assert not list(folder.glob('history-*.csv'))
    assert client.post('/import_transactions/folder_review', data={
        'files': (BytesIO(b'not a transaction'), 'return.pdf')}).status_code == 409
    case.revision_num = (case.revision_num or 0) + 1
    assert batch(client, [ledger(1)], [preview['files'][0]['token']]).status_code == 409
    assert not list(folder.glob('history-*.csv'))
    assert case.transactions == before


def test_folder_save_failure_rolls_back(client):
    case = client.application.config['transactions']
    before = list(case.transactions)
    sources = [ledger(1), ledger(2)]
    tokens = [item['token'] for item in batch(client, sources).json['files']]
    with patch.object(case, 'save', side_effect=OSError('synthetic disk failure')):
        assert batch(client, sources, tokens).status_code == 400
    assert case.transactions == before
    assert not list(Path(client.application.config['UPLOAD_FOLDER']).glob('history-*.csv'))
