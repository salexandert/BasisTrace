from io import BytesIO
from hashlib import sha256

import pytest

from Tests.test_cpa_review_brief import client
from app.services.mapping_review_service import MappingReviewError, _review_date, check_layout, review_rows


@pytest.mark.parametrize('raw', [
    '09:00 UTC', '2024-05', '2024', 'Feb 29', '2024-02-30', '02/03/2024T12:00',
    '2024-02-01 09:00 XYZ', '2024-02-01 09:00 +2700', '02/19/24 10:00 +0500',
    '2024-02-01 09:00 +05:60', '2024-02-01 09:00 UTC-0500', '2024-02-01 09:00 GMT+05:00',
])
def test_uncertain_dates_cannot_inherit_the_clock_or_drop_the_zone(raw):
    with pytest.raises(MappingReviewError, match='Row 17'):
        _review_date(raw, 17)


def test_mapped_dates_preserve_source_offsets():
    assert _review_date('2024-02-29T23:45:00-05:00', 2) == '2024-02-29 23:45:00-05:00'
    assert _review_date('2024-02-29', 2) == '2024-02-29 00:00:00'
    assert _review_date('29-02-2024', 2) == '2024-02-29 00:00:00'


@pytest.mark.parametrize('value', ['350 or 400', 'EUR 350', '3O0', '1e999', '"3,50"', '$'])
def test_invalid_mapped_usd_stops_before_numeric_extraction(tmp_path, value):
    path = tmp_path / 'amounts.csv'
    header = 'When,Kind,Thing,Units,Value'
    path.write_text(f'{header}\n2024-01-01,Buy,SOL,5,"$1,000.00"\n2024-01-02,Sell,SOL,2,{value}\n')
    roles = dict(date='When', transaction_type='Kind', asset_type='Thing', asset_amount='Units', fiat_amount='Value')
    analysis = dict(columns=header.split(','), detected_format='generic', header_row=1, data_start_row=2)
    with pytest.raises(MappingReviewError, match='Row 3, column Value'):
        check_layout(path, analysis, roles)


@pytest.mark.parametrize('confirmation', [None, 'prior-preview'])
def test_repeated_receipt_cannot_hide_missing_row(tmp_path, confirmation):
    path = tmp_path / 'rows.csv'
    path.write_bytes(b'Units\n3.5\n3.6\n')
    digest = sha256(path.read_bytes()).hexdigest()
    receipt = dict(source_sha256=digest, source_row=2, outcome='Imported')
    with pytest.raises(MappingReviewError, match='accounted for'):
        review_rows(path, None, dict(_source_sha256=digest, data_start_row=2), {},
                    dict(import_receipts=[receipt, receipt.copy()]), 2, confirmation)


def test_mapping_review(client):
    data = client.application.config['transactions']
    before = list(data.transactions)
    root = '/import_transactions/'

    def upload(name, extra=''):
        content = f'When,Kind,Thing,Units,Value{extra}\n2024-02-01 09:00:00 UTC,Acquire,SOL,3.5,350{extra}\n'
        response = client.post(root, data={'file': (BytesIO(content.encode()), name), 'review_columns': '1'})
        assert response.status_code == 200, response.json
        return response.json['mapping']

    mapping = upload('first.csv')
    roles = dict(date='When', transaction_type='Kind', asset_type='Thing', asset_amount='Units', fiat_amount='Value')
    body = dict(header_row=1, data_start_row=2, source_digest=mapping['source_digest'], column_mapping=roles)
    assert client.post(root+'mapped_import', json=body).status_code == 409
    result = client.post(root+'mapping_preview', json=body)
    assert result.status_code == 200, result.json
    preview = result.json['preview']
    assert preview['rows'][0]['asset'] == 'SOL'
    assert preview['rows'][0]['original_type'] == 'Acquire'
    assert preview['rows'][0]['interpreted_date'] == '2024-02-01 09:00:00+00:00'
    assert preview['source_digest'] == mapping['source_digest']
    assert {cell['column']: cell['literal'] for cell in preview['rows'][0]['source_cells']} == {
        'When': '2024-02-01 09:00:00 UTC', 'Kind': 'Acquire', 'Thing': 'SOL',
        'Units': '3.5', 'Value': '350'}
    body['preview_id'] = preview['preview_id']
    assert client.post(root+'cancel_native_import', json=body).status_code == 200
    assert client.post(root+'mapped_import', json=body).status_code == 400
    assert data.transactions == before
    upload('first.csv')
    body['preview_id'] = client.post(root+'mapping_preview', json=body).json['preview']['preview_id']
    changed = dict(body, column_mapping=dict(roles, fiat_amount='Units', asset_amount='Value'))
    assert client.post(root+'mapped_import', json=changed).status_code == 409
    assert data.transactions == before
    result = client.post(root+'mapped_import', json=body)
    assert result.status_code == 200, result.json
    assert len(data.transactions) == len(before) + 1
    assert upload('second.csv')['reused_layout']
    assert not upload('different.csv', ',Extra').get('reused_layout')
