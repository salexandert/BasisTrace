import datetime
import re
from unittest.mock import patch

import pytest

from Tests.test_cpa_review_brief import client  # noqa: F401
from app.services.packet_plan_service import reconciliation_work_order_rows
from transaction import Receive, Send
from utils import get_audit_readiness_summary


def seed(client, ambiguous=False):
    case = client.application.config['transactions']
    with client.session_transaction() as state:
        state.pop('gainz_research_mode', None)
    case.transactions = [
        Send('BTC', .13, datetime.datetime(2021, 4, 1), 0, 'older.csv'),
        Send('ETH', .28, datetime.datetime(2024, 1, 1), 0, 'coinbase.csv'),
        Receive('ETH', .28, datetime.datetime(2024, 1, 1, 0, 5), 'ledger.csv', 0),
    ]
    if ambiguous:
        case.transactions.append(Receive('ETH', .28, datetime.datetime(2024, 1, 1, 0, 5), 'second.csv', 0))
    for tx, row in zip(case.transactions, (12, 18, 29, 38)):
        tx.source_row = row
    case.import_warnings = [f'Imported row {tx.source_row} from {tx.source} with $0 USD spot price.'
                            for tx in case.transactions[:2]]
    page = client.post('/import_transactions/guided/complete_sources', follow_redirects=True).text
    assert 'name="movement_owner"' not in page
    return case, re.search(r'compare=(pair-[a-f0-9]+)', page)[1]


@pytest.mark.parametrize('ambiguous', [False, True])
def test_comparison_is_bound_to_record_and_candidates(client, tmp_path, ambiguous):
    case, key = seed(client, ambiguous)
    url = '/import_transactions/?guided=1&compare=' + key
    for _ in range(2):
        page = client.get(url).text
        assert 'Save answer for ETH send, row 18' in page
        assert 'ledger.csv, row 29' in page
        assert ('second.csv, row 38' in page) == ambiguous
        assert 'data-warning="' + case.import_warnings[0] not in page
        assert page.count('name="movement_owner"') == 3
        case.transactions.reverse()
    assert 'Back to comparison' in client.get(url + '&add=1').text
    payload = dict(guided_event=True, comparison_id=key, decision='unknown_needs_research')
    post = '/import_transactions/import_warning_review'
    with patch('transactions.basedir', str(tmp_path)):
        assert client.post(post, json=dict(payload, warning=case.import_warnings[0])).status_code == 409
        assert client.post(post, json=dict(payload, warning=case.import_warnings[1])).status_code == 200
    assert [r['warning'] for r in case.import_warning_reviews] == case.import_warnings[1:]
    assert client.get(url).status_code == 409


def test_removed_counterpart_invalidates_comparison(client):
    case, key = seed(client)
    case.transactions.pop()
    assert client.get('/import_transactions/?guided=1&compare=' + key).status_code == 409
    response = client.post('/import_transactions/import_warning_review', json=dict(
        warning=case.import_warnings[1], guided_event=True, comparison_id=key, decision='unknown_needs_research'))
    assert response.status_code == 409
    assert not case.import_warning_reviews


def test_unanswered_questions_exit_unlocks_holdings_without_answers(client):
    case, _ = seed(client)
    for _ in range(2):
        response = client.post('/import_transactions/guided/research', data={'destination': 'holdings'},
                               follow_redirects=True)
        assert response.request.path == '/holdings_accounting/'
        assert client.get(response.request.full_path, follow_redirects=True).request.path == response.request.path
    assert not case.import_warning_reviews


def test_shortcut_form_failure_retry_and_undo(client, tmp_path):
    case = client.application.config['transactions']
    html = client.get('/export/review_queue?guided=1', follow_redirects=True).text
    form = next(f.split('</form>')[0] for f in html.split('<form') if 'value="quick_unknown"' in f)
    payload = dict(re.findall(r'input type="hidden" name="([^"]+)" value="([^"]*)"', form))
    assert 'decision' not in payload and payload['workflow_action'] == 'quick_unknown'
    post = '/export/review_queue/save'
    with patch.object(case, 'save', side_effect=OSError):
        assert client.post(post, data=payload).status_code == 500
    assert not case.get_work_order_review(payload['item_id'])
    with patch('transactions.basedir', str(tmp_path)):
        page = client.post(post, data=payload, follow_redirects=True)
        assert 'Undo retrieval task' in page.text
        assert client.post(post, data=payload).status_code == 302
        rows = reconciliation_work_order_rows(get_audit_readiness_summary(case), case)
        assert next(r for r in rows if r['item_id'] == payload['item_id'])['review_decision'] == 'needs_research'
        undo = dict(item_id=payload['item_id'], revision=str(case.revision_num))
        assert client.post('/export/review_queue/undo_retrieval', data=undo).status_code == 302
        assert client.post('/export/review_queue/undo_retrieval', data=undo).status_code == 409
    assert not case.get_work_order_review(payload['item_id'])
