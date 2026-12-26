from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from Tests.test_cpa_review_brief import client
from scripts.build_synthetic_audit_packet_sample import empty_transactions, import_transactions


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
    assert preview[2] == {'status': 'Exact copy of history.csv in this batch'}
    assert 'token' not in preview[3]
    assert preview[0]['coverage'].startswith('2024-12-01')
    tokens = [item['token'] for item in preview[:2]]
    assert batch(client, [ledger(1), ledger(3)], tokens).status_code == 409
    assert len(case.transactions) == before
    saved = batch(client, sources, tokens)
    assert saved.status_code == 200, saved.json
    assert saved.json['imported_count'] == 2
    assert saved.json['can_confirm_sources'] is True
    assert len({r['retained_name'] for r in saved.json['files']}) == 2
    assert all('token' not in r for r in saved.json['files'])
    assert batch(client, sources).json['files'] == [
        {'status': 'Already imported in this case'} for _ in sources]
    assert len(case.transactions) == before + 2
    assert batch(client, sources, tokens).status_code == 409
    assert len(case.transactions) == before + 2


def test_folder_receipt_requires_reliable_sources(client):
    sources = [ledger(1)]
    token = batch(client, sources).json['files'][0]['token']
    with patch('app.import_transactions.routes._data_source_summary', return_value={
            'transaction_count': 1, 'input_reliability_failure_count': 1}):
        saved = batch(client, sources, [token]).json
        assert saved['imported_count'] == 1
        assert saved['can_confirm_sources'] is False
        response = client.post('/import_transactions/guided/complete_sources')
        assert 'source_status=review_required' in response.location


def test_folder_preview_does_not_retain_files_or_allow_stale_case(client):
    folder = Path(client.application.config['UPLOAD_FOLDER'])
    case = client.application.config['transactions']
    before = list(case.transactions)
    preview = batch(client, [ledger(1)]).json
    assert not list(folder.glob('history-*.csv'))
    non_csv_resp = client.post('/import_transactions/folder_review', data={
        'files': (BytesIO(b'not a transaction'), 'return.pdf')})
    assert non_csv_resp.status_code == 200
    assert 'token' not in non_csv_resp.json['files'][0]
    assert 'PDF' in non_csv_resp.json['files'][0]['status']
    assert not list(folder.glob('*.pdf'))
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


def test_folder_matches_individual_exchange_imports(client, tmp_path):
    cash = (
        b'Transaction ID,Date,Transaction Type,Asset Type,Asset Amount,Asset Price,Amount,Fee,Net Amount\n'
        b'qa-a,2024-02-01 12:00:00 UTC,Bitcoin Buy,BTC,.00811111,12000,-97.74,-2.26,-100\n'
        b'qa-b,2024-02-01 12:00:37 UTC,Bitcoin Buy,BTC,.00811120,12000,-97.75,-2.25,-100\n'
    )
    coinbase = (
        b'Timestamp,Transaction Type,Transaction ID,Asset Acquired,Quantity Acquired (Bought; Received; etc),'
        b'Cost Basis (incl. fees and/or spread) (USD),Asset Disposed (Sold; Sent; etc),Quantity Disposed,'
        b'Proceeds (excl. fees and/or spread) (USD),Notes\n'
        b'2024-12-01 09:59:56 UTC,Send,qa-out,,,,XRP,1.25,12.34,Synthetic send\n'
    )
    sources = [cash, coinbase, ledger(1)]
    individual = empty_transactions()
    grouped = empty_transactions()
    client.application.config['transactions'] = grouped
    for index, content in enumerate(sources):
        path = tmp_path / f'export-{index}.csv'
        path.write_bytes(content)
        import_transactions(str(path), individual)
    preview = batch(client, sources).json['files']
    assert [r['status'] for r in preview] == ['Ready'] * 3, preview
    assert [(r['source_rows'], r['outgoing'], r['incoming']) for r in preview] == [
        (2, 0, 0), (1, 1, 0), (1, 0, 1)]
    saved = batch(client, sources, [r['token'] for r in preview])
    assert saved.json['imported_count'] == 4
    assert sorted(t.trans_type for t in grouped) == ['buy', 'buy', 'receive', 'send']
    assert not grouped.import_warning_reviews
    fields = ('source_sha256', 'source_row', 'source_transaction_id', 'imported_type',
              'asset', 'quantity', 'gross_usd', 'fee_usd', 'net_usd')
    def receipts(case):
        return sorted(tuple(r.get(field) for field in fields) for r in case.import_receipts)
    assert len(grouped.import_receipts) == 4
    assert receipts(grouped) == receipts(individual)
