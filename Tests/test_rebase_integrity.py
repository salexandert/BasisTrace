import csv
import datetime
import io
import json
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from Tests.test_import_and_exports import empty_transactions
from app.services.auto_link_service import AutoLinkService
from app.services.import_service import ImportService
from app.services.import_warning_service import import_warning_review_rows
from app.services.input_integrity_service import input_integrity_issues
from app.services.source_repair_service import apply_source_repair, source_repair_candidates
from app.services.tax_evidence_service import get_tax_evidence_inventory_summary, infer_tax_evidence_years_from_file
from parsers import import_transactions
from transaction import Buy, Sell, Receive
from utils import get_audit_readiness_summary, get_form_8949_report_rows


RAW_HEADERS = ['Timestamp', 'Transaction Type', 'Transaction ID', 'Asset Acquired',
               'Quantity Acquired (Bought, Received, etc)', 'Cost Basis (incl. fees and/or spread) (USD)',
               'Asset Disposed (Sold, Sent, etc)', 'Quantity Disposed',
               'Proceeds (excl. fees and/or spread) (USD)', 'Notes']


def write_rows(path, headers, rows):
    with Path(path).open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(headers)
        writer.writerows(rows)


class RebaseIntegrityTests(unittest.TestCase):
    def test_readable_native_preview_to_receipt_home_and_work_order(self):
        from app.services.packet_plan_service import reconciliation_work_order_rows
        from app.services.guided_interview_service import guided_sources_signature
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            app = self.app_for(data, directory)
            app.config['UPLOAD_FOLDER'] = str(Path(directory) / 'uploads')
            source = Path(directory) / 'sample.csv'
            write_rows(source, RAW_HEADERS, [
                ['2024-03-01 10:00:00 UTC', 'Send', 'one', '', '', '', 'BTC', '.01', '600', ''],
                ['2024-03-01 10:00:08 UTC', 'Receive', 'two', 'BTC', '.01', '', '', '', '', ''],
            ])
            with app.test_client() as client:
                response = client.post('/import_transactions/', data={'file': (io.BytesIO(source.read_bytes()), source.name)})
                preview = response.json['import_preview']
                self.assertEqual({'Send': 1, 'Receive': 1}, preview['row_counts_by_type'])
                self.assertEqual(0, preview['skipped_source_rows'])
                self.assertFalse(data.transactions)
                receipt = client.post('/import_transactions/confirm_native_import', json={'preview_id': response.json['preview_id']}).json['data_summary']
                categories = 'Outgoing destination: 1 | Incoming origin: 1 | Source check: 0'
                self.assertEqual(categories, receipt['pending_questions'])
                self.assertEqual(0, receipt['row_accounting']['unresolved'])
                self.assertIn(categories, client.get('/home/').get_data(as_text=True))
                self.assertIn(categories, client.get('/import_transactions/?guided=1').get_data(as_text=True))
                rows = reconciliation_work_order_rows(get_audit_readiness_summary(data), data)
                issues = [row['suspected_issue'] for row in rows if row['blocker_type'] == 'Import warning decision']
                self.assertEqual(2, len(issues))
                for category in ('Outgoing destination', 'Incoming origin'):
                    self.assertEqual(1, sum(category in issue for issue in issues))
                initial = guided_sources_signature(data)
                data.set_import_warning_review(data.import_warnings[0], 'unknown_needs_research')
                self.assertEqual(initial, guided_sources_signature(data))
                data.import_warnings[0] += ' Changed interpretation.'
                self.assertNotEqual(initial, guided_sources_signature(data))

    def test_date_coverage_and_conflicting_receives_do_not_infer_ownership(self):
        from transaction import Send
        data = empty_transactions()
        event = datetime.datetime(2022, 12, 20)
        sent = Send('BTC', .1, event, 0, 'exchange.csv')
        sent.source_row = 4
        data.transactions = [sent,
            Receive('BTC', .1, datetime.datetime(2024, 3, 10), 'later.csv', 0),
            Receive('BTC', .1, datetime.datetime(2024, 6, 1), 'later.csv', 0)]
        warning = 'Imported row 4 from exchange.csv with $0 USD spot price.'
        data.import_warnings = [warning]
        with tempfile.TemporaryDirectory() as directory, self.app_for(data, directory).test_client() as client:
            html = client.post('/import_transactions/guided/complete_sources', follow_redirects=True).get_data(as_text=True)
            self.assertIn('File 2 starts on 2024-03-10, after this movement on 2022-12-20', html)
            self.assertIn('No recorded activity: 2024-04 to 2024-05', html)
            self.assertNotIn('id="confirm_receive"', html)
            for seconds in (2, 8):
                data.transactions.append(Receive('BTC', .1, event + datetime.timedelta(seconds=seconds), 'wallet.csv', 0))
            html = client.post('/import_transactions/guided/complete_sources', follow_redirects=True).get_data(as_text=True)
            pair = html.split('compare=', 1)[1].split('"', 1)[0]
            html = client.get('/import_transactions/?guided=1&compare=' + pair).text
            self.assertIn('There are 2 possible receives', html)
            self.assertNotIn('id="confirm_receive"', html)
            rejected = client.post('/import_transactions/import_warning_review', json={
                'warning': warning, 'guided_event': True, 'confirmed_receive': str(data.transactions[-2].uid),
                'decision': 'true_zero_value_transfer'})
            self.assertEqual(409, rejected.status_code)
            self.assertFalse(data.get_import_warning_review(warning))

    def test_support_preview_excludes_private_input_even_in_parser_and_count_fields(self):
        from app.import_transactions.routes import _support_preview
        from app_version import APP_VERSION
        secret = 'private-wallet.csv\naccount: example'
        preview = _support_preview(secret, dict(imported=secret, unresolved=2,
                                   unavailable_sources=1, notes=secret), 4, 1)
        self.assertEqual(preview.splitlines(), [
            f'BasisTrace {APP_VERSION}', 'Last parser: unknown', 'Imported source rows: unknown',
            'Unresolved source rows: 2', 'Unverified files: 1',
            'Questions awaiting answers: 4', 'Error code: INPUT_REVIEW',
        ])
        data = empty_transactions()
        data.last_import_result = {'parser': 'ledger_live', 'file_path': secret}
        with tempfile.TemporaryDirectory() as directory, self.app_for(data, directory).test_client() as client:
            html = client.get('/import_transactions/?guided=1').get_data(as_text=True)
            summary = html.split('id="support-preview">')[1].split('</pre>')[0]
            self.assertIn('Last parser: ledger_live', summary)
            self.assertNotIn('private-wallet', summary)
            self.assertLess(html.index('Why did a clean preview'), html.index('public GitHub issue'))

    def test_preview_sums_decimal_movements_without_binary_noise(self):
        import pandas as pd
        from parsers import summarize_standard_import_rows
        preview = summarize_standard_import_rows(pd.DataFrame([
            {'Transaction Type': 'Receive', 'Asset Type': 'BTC', 'Asset Amount': amount}
            for amount in ('0.1', '0.2', '1e-8')
        ]))
        self.assertEqual({'BTC:Receive': '0.30000001'}, preview['quantity_totals_by_asset_and_type'])

    def test_collect_files_before_asking_about_incoming_transfer(self):
        data = empty_transactions()
        asset = Receive('ETH', .2, datetime.datetime(2024, 2, 1), 'synthetic.csv', 0)
        asset.source_row = 9
        data.transactions = [asset]
        data.import_warnings = ['Imported row 9 from synthetic.csv with $0 USD spot price.']
        with tempfile.TemporaryDirectory() as directory, self.app_for(data, directory).test_client() as client:
            url = '/import_transactions/?guided=1'
            collection = client.get(url).get_data(as_text=True)
            self.assertIn('Do you have another source file to add?', collection)
            self.assertNotIn('Where did this deposit come from?', collection)
            response = client.post('/import_transactions/guided/complete_sources', follow_redirects=True)
            self.assertIn('Where did this deposit come from?', response.get_data(as_text=True))
            additional = client.get(url + '&add=1').get_data(as_text=True)
            self.assertIn('Which source file should BasisTrace add?', additional)
            self.assertIn('Back to File 1, row 9', additional)
            self.assertIn('#import_warning_first_panel', additional)
            self.assertNotIn('Where did this deposit come from?', additional)
            self.assertIn('Where did this deposit come from?', client.get(url).get_data(as_text=True))

    def test_candidate_requires_confirmation_and_unknown_advances_one_event(self):
        from transaction import Send
        data = empty_transactions()
        date = datetime.datetime(2024, 3, 2)
        sent = Send('BTC', .1, date, 0, 'exchange.csv')
        received = Receive('BTC', .1, date + datetime.timedelta(seconds=8), 'wallet.csv', 0)
        sent.source_row = received.source_row = 2
        data.transactions = [sent, received]
        data.import_warnings = [f'Imported row 2 from {item.source} with $0 USD spot price.' for item in data.transactions]
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            with self.app_for(data, directory).test_client() as client:
                html = client.post('/import_transactions/guided/complete_sources', follow_redirects=True).get_data(as_text=True)
                self.assertIn('Compare both records', html)
                self.assertNotIn('name="movement_owner"', html)
                pair = html.split('compare=', 1)[1].split('"', 1)[0]
                html = client.get('/import_transactions/?guided=1&compare=' + pair).text
                self.assertIn('Where did this withdrawal go?', html)
                self.assertIn('Possible receive:', html)
                self.assertEqual(3, html.count('name="movement_owner"'))
                self.assertNotIn(' checked', html.split('id="movement_choices"')[1].split('</fieldset>')[0])
                url = '/import_transactions/import_warning_review'
                payload = dict(warning=data.import_warnings[0], guided_event=True, decision='true_zero_value_transfer')
                self.assertEqual(409, client.post(url, json=payload).status_code)
                payload['decision'] = 'unknown_needs_research'
                result = client.post(url, json=payload).get_json()
                self.assertEqual(1, result['data_summary']['unreviewed_import_warning_count'])
                self.assertEqual(2, result['data_summary']['unresolved_import_warning_count'])
                self.assertIn('Check receiving wallet history', result['data_summary']['import_warning_rows'][0]['review_note'])
                html = client.get('/import_transactions/?guided=1').get_data(as_text=True)
                self.assertIn('Decision saved:', html)
                with client.session_transaction() as state:
                    old_token = state['guided_undo_token']
                pair = html.split('compare=', 1)[1].split('"', 1)[0]
                html = client.get('/import_transactions/?guided=1&compare=' + pair).text
                self.assertIn('Where did this deposit come from?', html)
                payload.update(warning=data.import_warnings[1], decision='incoming_other_origin')
                summary = client.post(url, json=payload).get_json()['data_summary']
                self.assertEqual(0, summary['unreviewed_import_warning_count'])
                self.assertEqual(2, summary['unresolved_import_warning_count'])
                self.assertEqual('incoming_other_origin', summary['import_warning_rows'][1]['decision'])
                complete = client.get('/import_transactions/?guided=1').get_data(as_text=True)
                self.assertIn('Source review complete', complete)
                self.assertIn('2 reviewed items still need evidence', complete)
                self.assertNotIn('Do you have another source file to add?', complete)
                undo = '/import_transactions/guided/undo_movement'
                stale = client.post(undo, data={'undo_token': old_token})
                self.assertIn('undo=stale', stale.location)
                with client.session_transaction() as state:
                    current_token = state['guided_undo_token']
                reopened = client.post(undo, data={'undo_token': current_token}, follow_redirects=True)
                self.assertIn('Question reopened', reopened.get_data(as_text=True))
                self.assertNotIn('Question reopened', client.get('/import_transactions/?guided=1').get_data(as_text=True))
                self.assertFalse(data.get_import_warning_review(data.import_warnings[1]))
                self.assertEqual('unknown_needs_research', data.get_import_warning_review(data.import_warnings[0])['decision'])

    def test_confirmed_receive_cannot_explain_two_sends_and_undo_releases_it(self):
        from transaction import Send
        from transactions import Transactions
        from app.services.import_warning_service import import_warning_review_rows
        date = datetime.datetime(2024, 3, 2)
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            data = Transactions()
            first = Send('BTC', .1, date, 0, 'exchange.csv')
            second = Send('BTC', .1, date + datetime.timedelta(seconds=2), 0, 'exchange.csv')
            deposit = Receive('BTC', .1, date + datetime.timedelta(seconds=8), 'wallet.csv', 0)
            first.source_row, second.source_row, deposit.source_row = 2, 3, 2
            data.transactions = [first, second, deposit]
            data.import_warnings = [f'Imported row {n} from exchange.csv with $0 USD spot price.' for n in (2, 3)]
            with self.app_for(data, directory).test_client() as client:
                client.post('/import_transactions/guided/complete_sources')
                url = '/import_transactions/import_warning_review'
                payload = dict(guided_event=True, decision='true_zero_value_transfer', confirmed_receive=deposit.uid)
                self.assertEqual(200, client.post(url, json=dict(payload, warning=data.import_warnings[0])).status_code)
                self.assertEqual(409, client.post(url, json=dict(payload, warning=data.import_warnings[1])).status_code)
                saved = Transactions()
                rows = import_warning_review_rows(saved.import_warnings, transactions=saved)
                self.assertTrue(rows[0]['transfer_match']['ownership_confirmed'])
                self.assertFalse(rows[1]['transfer_match']['match_found'])
                saved.transactions = [item for item in saved.transactions if item.trans_type != 'receive']
                self.assertFalse(import_warning_review_rows(saved.import_warnings, transactions=saved)[0]['is_resolved'])
                with client.session_transaction() as state:
                    token = state['guided_undo_token']
                client.post('/import_transactions/guided/undo_movement', data={'undo_token': token})
                self.assertEqual(200, client.post(url, json=dict(payload, warning=data.import_warnings[1])).status_code)

    def test_guided_receipt_counts_source_rows_and_requires_proof_of_duplicate(self):
        from app.services.source_controls_service import source_coverage
        from transactions import Transactions
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            source = Path(directory) / 'events.csv'
            date = '2024-04-01 10:00:00 UTC'
            buy = [date, 'Buy', 'example-buy', 'BTC', '.01', '100', '', '', '', '']
            write_rows(source, RAW_HEADERS, [
                buy, buy,
                [date, 'Convert', 'example-swap', 'ETH', '.01', '100', 'BTC', '.01', '100', ''],
                [date, 'Deposit', 'example-fiat', 'USD', '100', '100', '', '', '', ''],
                [date, 'Unknown', 'example-missing', '', '', '', '', '', '', ''],
            ])
            data = empty_transactions()
            self.assertEqual((3, 3), import_transactions(str(source), data))
            restored = empty_transactions()
            restored.transactions = restored.load(Transactions.save(data, 'Synthetic row accounting'))
            counts = {'imported': 2, 'duplicate': 1, 'intentional': 1, 'unresolved': 1}
            self.assertEqual(counts, source_coverage(restored)[0]['row_counts'])
            with self.app_for(restored, directory).test_client() as client:
                html = client.get('/import_transactions/?guided=1').get_data(as_text=True)
                for key, number in counts.items():
                    self.assertIn(f'data-row-count="{key}">{number}</span>', html)
                self.assertLess(html.index('id="source_row_counts"'), html.index("That's all I have for now"))
            duplicate = next(r for r in restored.import_receipts if r.get('duplicate_of_uid'))
            duplicate.pop('duplicate_of_uid')
            self.assertEqual({**counts, 'duplicate': 0, 'unresolved': 2}, source_coverage(restored)[0]['row_counts'])

    def test_changed_upload_name_collision_leaves_source_and_revision_intact(self):
        from hashlib import sha256

        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            app = self.app_for(data, directory)
            uploads = Path(directory) / 'uploads'
            app.config['UPLOAD_FOLDER'] = str(uploads)
            source = Path(directory) / 'export.csv'
            write_rows(source, RAW_HEADERS, [
                ['2024-04-01 10:00:04 UTC', 'Send', 'example-id', '', '', '', 'BTC', '.01', '600', 'Original']
            ])
            original = source.read_bytes()
            with app.test_client() as client:
                def upload(contents):
                    return client.post('/import_transactions/', data={'file': (io.BytesIO(contents), source.name)})

                initial = upload(original).json
                self.assertTrue(initial['native_preview_required'])
                confirm = '/import_transactions/confirm_native_import'
                cancel = '/import_transactions/cancel_native_import'
                stale = {'preview_id': initial['preview_id']}
                self.assertTrue(client.post(cancel, json=stale).json['cancelled'])
                self.assertEqual(400, client.post(confirm, json=stale).status_code)
                current = {'preview_id': upload(original).json['preview_id']}
                self.assertEqual(409, client.post(confirm, json=stale).status_code)
                self.assertEqual(409, client.post(cancel, json=stale).status_code)
                self.assertFalse(data.transactions)
                self.assertFalse(data.saved_descriptions)
                self.assertEqual(1, client.post(confirm, json=current).json['imported_count'])
                retained = uploads / source.name
                self.assertEqual(sha256(original).hexdigest(), data.import_receipts[0]['source_sha256'])
                receipts = list(data.import_receipts)
                saves = list(data.saved_descriptions)
                self.assertTrue(upload(original).json['native_preview_required'])
                conflict = upload(original.replace(b'Original', b'Correction'))
                self.assertEqual(409, conflict.status_code)
                self.assertIn('different filename', conflict.json['error'])
                self.assertEqual(original, retained.read_bytes())
                self.assertEqual(receipts, data.import_receipts)
                self.assertEqual(saves, data.saved_descriptions)
                self.assertEqual(400, client.post(confirm, json={}).status_code)
                self.assertEqual([retained], list(uploads.iterdir()))
                retry = client.post(confirm, json={'preview_id': upload(original).json['preview_id']}).json
                self.assertEqual((0, 1), (retry['imported_count'], retry['skipped_count']))

    def test_identical_events_without_ids_in_distinct_source_rows_are_preserved(self):
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'no_ids.csv'
            row = ['2024-01-01 12:00:00 UTC', 'Buy', 'BTC', '.001', '30000']
            write_rows(source, ['Date', 'Transaction Type', 'Asset Type', 'Asset Amount', 'Asset Price'], [row, row])
            self.assertEqual((2, 0), import_transactions(str(source), data))
            self.assertEqual((0, 2), import_transactions(str(source), data))

    def test_dated_holdings_ignore_later_movements_and_restore_historical_remaining_lots(self):
        from utils import get_holdings_reconciliation, get_current_holdings_lots
        data = empty_transactions()
        buy = Buy('BTC', 1, datetime.datetime(2024, 1, 1), 30000, 'synthetic.csv')
        later_sale = Sell('BTC', .4, datetime.datetime(2025, 2, 1), 50000, 'synthetic.csv')
        data.transactions = [buy, later_sale]
        later_sale.link_transaction(buy, .4)
        data.set_holdings('BTC', 1)
        data.set_tax_evidence_record(year=2024, evidence_type='review_scope', evidence_label='Synthetic cutoff',
                                     notes=json.dumps({'target_year':2024, 'balance_cutoff':'2024-12-31', 'balance_unverified':False}))
        reconciliation = get_holdings_reconciliation(data, 'BTC')
        self.assertEqual(1, reconciliation['expected_holdings'])
        self.assertEqual(0, reconciliation['sell_quantity'])
        self.assertEqual('Verified', reconciliation['status'])
        self.assertEqual(1, get_current_holdings_lots(data, 'BTC')[0]['estimated_held_quantity'])

    def app_for(self, data, directory):
        from app import create_app
        from configs.config import config_dict
        class TestConfig(config_dict['Debug']):
            TESTING = True
            WTF_CSRF_ENABLED = False
            INSTANCE_PATH = directory
            SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
        app = create_app(TestConfig, selenium=True)
        app.config['transactions'] = data
        return app

    def test_grouped_review_saves_all_concerns_and_failure_keeps_previous_decisions(self):
        data = empty_transactions()
        item = Receive('ETH', .2, datetime.datetime(2024, 2, 1), 'source.csv', 0)
        item.source_row = 9
        data.transactions = [item]
        data.import_warnings = ['Imported row 9 from source.csv with an economic-value warning: Unknown value.',
                                'Imported row 9 from source.csv with $0 USD spot price.']
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            app = self.app_for(data, directory)
            with app.test_client() as client:
                result = client.post('/import_transactions/import_warning_review', json={
                    'warning': data.import_warnings[0], 'decision': 'unknown_needs_research', 'note': 'Synthetic origin question'})
                self.assertEqual(200, result.status_code)
                self.assertEqual(2, result.json['concerns_reviewed'])
                self.assertEqual(0, result.json['data_summary']['unreviewed_import_warning_count'])
                self.assertEqual(1, result.json['data_summary']['unresolved_import_warning_count'])
                self.assertEqual(2, len(data.import_warning_reviews))
                with patch.object(data, 'save', side_effect=OSError('Synthetic save failure')):
                    failed = client.post('/import_transactions/import_warning_review', json={
                        'warning': data.import_warnings[0], 'decision': 'ignore_for_now', 'note': 'Unsaved note'})
                self.assertEqual(500, failed.status_code)
                self.assertEqual('unknown_needs_research', data.import_warning_reviews[0]['decision'])

    def test_research_path_opens_evidence_and_draft_export_without_zero_holdings(self):
        data = empty_transactions()
        data.transactions = [Buy('BTC', .1, datetime.datetime(2024, 1, 1), 30000, 'synthetic.csv')]
        data.import_warnings = ['Imported row 2 from synthetic.csv with $0 USD spot price.']
        with tempfile.TemporaryDirectory() as directory:
            app = self.app_for(data, directory)
            with app.test_client() as client:
                result = client.post('/import_transactions/guided/research', data={
                    'destination': 'evidence', 'return_to': '/import_transactions/?guided=1'})
                self.assertIn('/tax_filing_review/?guided=1', result.location)
                self.assertEqual(200, client.get(result.location).status_code)
                self.assertEqual(200, client.get('/export/?guided=1').status_code)
                self.assertIsNone(data.get_holdings('BTC'))
                self.assertFalse(get_audit_readiness_summary(data)['is_ready'])

    def test_unknown_balance_and_identical_movements_keep_distinct_draft_tasks(self):
        from transaction import Send
        from utils import get_review_balance_context
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory), \
                patch('app.export.routes._output_dir_for_location', return_value=Path(directory)):
            for number in (2, 3):
                item = Send('BTC', .01, datetime.datetime(2024, 3, 1), 0, 'synthetic.csv')
                item.source_row = number
                data.transactions.append(item)
                warning = f'Imported row {number} from synthetic.csv with $0 USD spot price.'
                data.import_warnings.append(warning)
                data.set_import_warning_review(warning, 'unknown_needs_research', 'Missing receipt')
            with self.app_for(data, directory).test_client() as client:
                client.post('/import_transactions/guided/complete_sources')
                client.post('/holdings_accounting/review_scope?guided=1', data={
                    'target_year': '2024', 'unknown_balance': '1'})
                self.assertTrue(get_review_balance_context(data)['balance_unverified'])
                preview = client.get('/export/packet_preview.json').get_json()['packet_preview']
                self.assertTrue(preview['is_draft'])
                questions = preview['open_questions']
                self.assertEqual(2, sum('Check receiving wallet' in q['next_action'] for q in questions))
                self.assertTrue(any('dated BTC balance' in q['next_action'] for q in questions))
                self.assertEqual(len(questions), len({q['item_id'] for q in questions}))
                self.assertEqual(400, client.post('/export/audit_packet', json={}).status_code)
                result = client.post('/export/audit_packet', json={'draft_acknowledged': True})
                packet = Path(result.get_json()['path'])
                self.assertIn('DRAFT', packet.name)
                with (packet / '01_reports' / 'unknown_gap_memos.csv').open(encoding='utf-8', newline='') as file:
                    memos = list(csv.DictReader(file))
                self.assertEqual([(q['item_id'], q['next_action']) for q in questions],
                                 [(m['item_id'], m['next_action']) for m in memos])
                with (packet / '01_reports' / 'holdings_reconciliation.csv').open(encoding='utf-8', newline='') as file:
                    balances = list(csv.DictReader(file))
                self.assertEqual(['N/A'], [row['declared_holdings'] for row in balances])
                self.assertEqual(['N/A'], [row['difference_vs_declared'] for row in balances])
                self.assertIsNone(data.get_holdings('BTC'))

    def test_unknown_balance_scope_records_retrieval_task_without_inventing_number(self):
        from app.services.guided_interview_service import mark_guided_sources_complete
        data = empty_transactions()
        data.transactions = [Buy('BTC', .1, datetime.datetime(2024, 1, 1), 30000, 'synthetic.csv')]
        with tempfile.TemporaryDirectory() as directory:
            app = self.app_for(data, directory)
            with app.test_client() as client:
                with client.session_transaction() as state:
                    from app.services.guided_interview_service import guided_sources_signature
                    state['gainz_guided_sources_signature'] = guided_sources_signature(data)
                page = '/holdings_accounting/?guided=1&mode=declare'
                before = client.get(page).get_data(as_text=True)
                self.assertIn('Which year and balance date', before)
                self.assertNotIn('Save 0 Holdings', before)
                response = client.post('/holdings_accounting/review_scope?guided=1', data={
                    'target_year': '2024', 'unknown_balance': '1'})
                self.assertIn('/tax_filing_review/?guided=1', response.location)
                self.assertIsNone(data.get_holdings('BTC'))
                self.assertIn('Dated balance evidence needed', data.get_basis_review_note('BTC')['note'])
                scope = next(row for row in data.tax_evidence_records if row['evidence_type'] == 'review_scope')
                self.assertTrue(json.loads(scope['notes'])['balance_unverified'])
                revisit = client.get(page).get_data(as_text=True)
                self.assertIn('Your balance is recorded as unknown', revisit)
                self.assertNotIn('Save 0 Holdings', revisit)
                client.post('/holdings_accounting/review_scope', data={'target_year': '2024', 'balance_cutoff': '2024-12-31'})
                dated = client.get(page).get_data(as_text=True)
                self.assertIn('What were your holdings on 2024-12-31?', dated)
                self.assertIn('Save 0 Holdings', dated)

    def test_rebuilt_fifo_preserves_applied_professional_links(self):
        data = empty_transactions()
        directed = Buy('BTC', 1, datetime.datetime(2024, 1, 1), 100, 'Gainz professional basis adjustment synthetic')
        sale = Sell('BTC', 1, datetime.datetime(2024, 2, 1), 200, 'synthetic.csv')
        data.transactions = [directed, sale]
        link = sale.link_transaction(directed, 1)
        link.resolution_item_id = 'synthetic-treatment'
        AutoLinkService().auto_link_unlinked_sales(data, rebuild=True)
        self.assertEqual([link], sale.links)

    def test_source_type_financial_fields_and_filed_scope_survive_revision_round_trip(self):
        from transactions import Transactions
        data = empty_transactions()
        item = Buy('BTC', .01, datetime.datetime(2024, 1, 1), 10000, 'synthetic.csv')
        item.set_economics(source_event_type='Bitcoin Buy', source_transaction_id='synthetic-id',
                           gross_usd_total=98, fee=2, net_usd_total=100)
        data.transactions = [item]
        data.import_receipts = [{'source':'synthetic.csv', 'outcome':'Imported', 'gross_usd':98,
                                 'fee_usd':2, 'net_usd':100, 'repair_receipt':'Synthetic source restoration'}]
        data.set_tax_year_record(2024, 150, 100, 50, totals_scope='all_capital_assets',
                                 reported_short_gain_loss=20, reported_long_gain_loss=30,
                                 tax_paid_scope='federal_remittance')
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            saved = Transactions.save(data, 'Synthetic provenance round trip')
            restored = Transactions.__new__(Transactions)
            restored.transactions = restored.load(saved)
        self.assertEqual('Bitcoin Buy', restored.transactions[0].source_event_type)
        self.assertEqual(2, restored.import_receipts[0]['fee_usd'])
        self.assertEqual('all_capital_assets', restored.get_tax_year_record(2024)['totals_scope'])
        self.assertEqual(30, restored.get_tax_year_record(2024)['reported_long_gain_loss'])

    def test_valued_transfers_are_not_sales_and_matching_receive_is_only_candidate(self):
        from transactions import Transactions

        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            data.save = Transactions.save.__get__(data)
            source = Path(directory) / 'native.csv'
            write_rows(source, RAW_HEADERS, [
                ['2024-04-01 10:00:04 UTC', 'Send', 'synthetic-out', '', '', '', 'XRP', '123.456', '75', 'Withdrawal'],
                ['2024-04-02 10:00:00 UTC', 'Withdrawal', 'synthetic-withdrawal', '', '', '', 'BTC', '.01', '600', ''],
                ['2024-04-03 10:00:00 UTC', 'Incoming', 'synthetic-in', 'ETH', '.4', '0', '', '', '', ''],
            ])
            service = ImportService(directory)
            preview = service.analyze_import_file(str(source))["import_preview"]
            self.assertEqual({"Send": 2, "Receive": 1}, preview["row_counts_by_type"])
            self.assertEqual(0, preview["source_reported_proceeds"])
            result = service.import_native_file(str(source), data)
            self.assertEqual(3, result['imported_count'])
            original_receipts = list(data.import_receipts)
            original_warnings = list(data.import_warnings)
            data.set_import_warning_review(original_warnings[0], 'unknown_needs_research', 'Waiting for a statement')
            original_reviews = list(data.import_warning_reviews)
            retry = service.import_native_file(str(source), data)
            self.assertFalse(retry.get('source_failure'))
            self.assertEqual((0, 3), (retry['imported_count'], retry['skipped_count']))
            self.assertEqual(original_receipts, data.import_receipts)
            self.assertEqual(original_warnings, data.import_warnings)
            self.assertEqual(original_reviews, data.import_warning_reviews)
            self.assertEqual(['send', 'send', 'receive'], [item.trans_type for item in data])
            self.assertEqual(75, data.transactions[0].net_usd_total)
            data.transactions.append(Receive('XRP', 123.456, datetime.datetime(2024, 4, 1, 10), 'wallet.csv', 0))
            warnings = import_warning_review_rows(data.import_warnings, data)
            outbound = warnings[0]
            self.assertTrue(outbound['transfer_match']['match_found'])
            self.assertEqual(4, outbound['transfer_match']['seconds_apart'])
            self.assertFalse(outbound['transfer_match']['ownership_confirmed'])
            incoming = warnings[-1]
            self.assertEqual('ETH', incoming['asset'])
            self.assertIn('come from', incoming['card_title'])
            self.assertEqual([], get_form_8949_report_rows(data))

    def test_exact_retry_after_excel_rounding_requires_original_source_bytes(self):
        from transactions import Transactions
        with tempfile.TemporaryDirectory() as directory, patch('transactions.basedir', directory):
            service = ImportService(directory)
            source = Path(directory) / 'native.csv'
            row = ['2024-01-01 10:00:00 UTC', 'Send', 'synthetic-id', '', '', '',
                   'XRP', '1', '12.345678912345678', 'Original note']
            write_rows(source, RAW_HEADERS, [row])
            first = empty_transactions()
            self.assertEqual(1, service.import_native_file(str(source), first)['imported_count'])
            restored = empty_transactions()
            restored.transactions = restored.load(Transactions.save(first, 'Synthetic precision check'))
            self.assertNotEqual(first.transactions[0].net_usd_total, restored.transactions[0].net_usd_total)
            retry = service.import_native_file(str(source), restored)
            self.assertEqual((0, 1), (retry['imported_count'], retry['skipped_count']))
            self.assertEqual('Imported', restored.import_receipts[0]['outcome'])
            row[-2] = '12.345678912345677'
            write_rows(source, RAW_HEADERS, [row])
            self.assertTrue(service.import_native_file(str(source), restored)['source_failure'])
            self.assertEqual(1, len(restored.transactions))

    def test_distinct_nearby_buys_preserve_ids_fees_and_reimport_is_idempotent(self):
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'cash_app.csv'
            write_rows(source, ['Transaction ID', 'Date', 'Transaction Type', 'Asset Type', 'Asset Amount', 'Asset Price', 'Amount', 'Fee', 'Net Amount'], [
                ['synthetic-a', '2024-02-01 12:00:00 UTC', 'Bitcoin Buy', 'BTC', '.00811111', '12000', '-97.74', '-2.26', '-100'],
                ['synthetic-b', '2024-02-01 12:00:37 UTC', 'Bitcoin Buy', 'BTC', '.00811120', '12000', '-97.75', '-2.25', '-100'],
                ['synthetic-out', '2024-02-01 13:00:00 UTC', 'Bitcoin Withdrawal', 'BTC', '.01622231', '12000', '194.67', '0', '194.67'],
            ])
            self.assertEqual((3, 0), import_transactions(str(source), data))
            self.assertEqual((0, 3), import_transactions(str(source), data))
            buys = [item for item in data if item.trans_type == 'buy']
            sends = [item for item in data if item.trans_type == 'send']
            self.assertEqual(1, len(sends))
            self.assertEqual({'synthetic-a', 'synthetic-b'}, {item.source_transaction_id for item in buys})
            self.assertAlmostEqual(sum(item.quantity for item in buys), sends[0].quantity)
            self.assertEqual(200, sum(item.net_usd_total for item in buys))
            self.assertEqual([], get_form_8949_report_rows(data))

    def test_restore_excluded_purchase_keeps_original_economics_and_rebuilds(self):
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'cash_app.csv'
            write_rows(source, ['Transaction ID', 'Date', 'Transaction Type', 'Asset Type', 'Asset Amount', 'Asset Price', 'Amount', 'Fee', 'Net Amount'], [
                ['synthetic-restore', '2024-01-01 12:00:00 UTC', 'Bitcoin Buy', 'BTC', '.01', '9800', '-98', '-2', '-100'],
            ])
            data.import_receipts = [{'source': str(source), 'source_row': 2, 'source_transaction_id': 'synthetic-restore',
                                     'outcome': 'Skipped', 'asset': 'BTC', 'reason': 'Duplicate or companion-source activity already imported.'}]
            self.assertEqual('completeness', input_integrity_issues(data)[0]['kind'])
            candidates = source_repair_candidates(data)
            self.assertEqual(1, len(candidates))
            receipt = apply_source_repair(data, candidates[0]['repair_id'])
            self.assertTrue(receipt['recalculation']['full_rebuild'])
            self.assertEqual(2, data.transactions[0].fee)
            self.assertEqual(100, data.transactions[0].net_usd_total)
            self.assertEqual('synthetic-restore', data.transactions[0].source_transaction_id)
            self.assertEqual([], source_repair_candidates(data))

    def test_legacy_transfer_correction_is_reviewable_and_protected_when_directed(self):
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'native.csv'
            write_rows(source, RAW_HEADERS, [['2024-01-01 00:00:00 UTC', 'Send', 'synthetic-old', '', '', '', 'BTC', '.1', '4000', '']])
            old = Sell('BTC', .1, datetime.datetime(2024, 1, 1), 40000, str(source))
            old.set_economics(source_row=2, source_transaction_id='synthetic-old', source_leg='disposed', economics_source='Coinbase raw proceeds excluding fees/spread')
            data.transactions = [old]
            self.assertEqual('classification', input_integrity_issues(data)[0]['kind'])
            candidates = source_repair_candidates(data)
            self.assertEqual(1, len(candidates))
            data.work_order_reviews = [{'target_transaction_uid': old.uid, 'calculation_applied': 'Yes'}]
            self.assertEqual([], source_repair_candidates(data))
            data.work_order_reviews = []
            apply_source_repair(data, candidates[0]['repair_id'])
            self.assertEqual('send', data.transactions[0].trans_type)
            self.assertEqual([], get_form_8949_report_rows(data))

    def test_legacy_repair_requires_unchanged_receipted_file_and_duplicate_reason(self):
        import hashlib
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'cash_app.csv'
            write_rows(source, ['Transaction ID', 'Date', 'Transaction Type', 'Asset Type', 'Asset Amount', 'Asset Price', 'Amount', 'Fee', 'Net Amount'], [
                ['synthetic-buy', '2024-01-01 12:00:00 UTC', 'Bitcoin Buy', 'BTC', '.01', '9800', '-98', '-2', '-100'],
            ])
            original = source.read_bytes()
            receipt = {'source': str(source), 'source_row': 2, 'source_transaction_id': 'synthetic-buy',
                       'asset': 'BTC', 'outcome': 'Skipped', 'source_sha256': hashlib.sha256(original).hexdigest(),
                       'reason': 'Excluded by reviewer'}
            data.import_receipts = [receipt]
            self.assertEqual([], source_repair_candidates(data))
            receipt['reason'] = 'Duplicate or companion-source activity already imported.'
            preview, = source_repair_candidates(data)
            source.write_bytes(original.replace(b'-98', b'-97'))
            changed = []
            self.assertEqual([], source_repair_candidates(data, changed))
            self.assertEqual([source.name], changed)
            self.assertTrue(any('saved import receipt' in issue['reason']
                                for issue in input_integrity_issues(data, asset='BTC')))
            with self.app_for(data, directory).test_client() as client:
                repair = client.get('/import_transactions/source_repairs')
                self.assertEqual(200, repair.status_code)
                self.assertIn('Correction unavailable for cash_app.csv', repair.get_data(as_text=True))
                self.assertNotIn('Apply this source correction', repair.get_data(as_text=True))
                coverage = client.get('/import_transactions/source_controls')
                self.assertEqual(200, coverage.status_code)
                self.assertIn('Source counts could not be verified.', coverage.get_data(as_text=True))
            with self.assertRaises(ValueError):
                apply_source_repair(data, preview['repair_id'])
            self.assertFalse(data.transactions)
            self.assertEqual([receipt], data.import_receipts)
            source.write_bytes(original)
            self.assertEqual(preview['repair_id'], source_repair_candidates(data)[0]['repair_id'])

    def test_related_warning_concerns_are_one_incoming_investigation(self):
        data = empty_transactions()
        item = Receive('ETH', .2, datetime.datetime(2024, 2, 1), 'source.csv', 0)
        item.source_row = 9
        data.transactions = [item]
        data.import_warnings = ['Imported row 9 from source.csv with an economic-value warning: Unknown value.',
                                'Imported row 9 from source.csv with $0 USD spot price.']
        rows = import_warning_review_rows(data.import_warnings, data)
        self.assertEqual(1, len(rows))
        self.assertEqual(2, rows[0]['concern_count'])
        self.assertEqual('ETH', rows[0]['asset'])
        self.assertIn('origin', rows[0]['current_task'])
        self.assertTrue(all('sold' not in option['label'] for option in rows[0]['decision_options']))

    def test_full_fifo_rebuild_reallocates_existing_sale_to_earlier_imported_buy(self):
        data = empty_transactions()
        later = Buy('BTC', 1, datetime.datetime(2024, 2, 1), 200, 'later.csv')
        sale = Sell('BTC', 1, datetime.datetime(2024, 3, 1), 300, 'sales.csv')
        earlier = Buy('BTC', 1, datetime.datetime(2024, 1, 1), 100, 'earlier.csv')
        data.transactions = [later, sale, earlier]
        sale.link_transaction(later, 1)
        result = AutoLinkService().auto_link_unlinked_sales(data, rebuild=True)
        self.assertEqual(1, result['links_before'])
        self.assertEqual(1, result['links_removed'])
        self.assertEqual(1, result['links_after'])
        self.assertEqual(earlier.uid, next(iter(data.links)).buy.uid)
        self.assertEqual('Recalculated', data.import_receipts[-1]['outcome'])

    def test_transcript_and_confirmed_filing_outweigh_estimate_but_do_not_invent_8949(self):
        data = empty_transactions()
        for kind in ('estimate', 'account_transcript', 'crypto_workbook'):
            data.set_tax_evidence_record(year=2024, evidence_type=kind, evidence_label='Synthetic ' + kind)
        row = get_tax_evidence_inventory_summary(data)['rows'][0]
        self.assertIn('Federal filing evidence found', row['status'])
        self.assertNotIn('when the year is filed', row['next_action'])
        data.set_tax_year_record(2024, 100, 80, 20, filing_status='Filed')
        row = get_tax_evidence_inventory_summary(data)['rows'][0]
        self.assertTrue(row['filing_facts']['federal_filing_confirmed'])
        self.assertFalse(row['filing_facts']['form_8949_detail_present'])
        self.assertIn('Form 8949 detail', row['status'])

    def test_capture_date_is_not_tax_year_and_year_folder_beats_generation_date(self):
        with tempfile.TemporaryDirectory() as directory:
            screenshot = Path(directory) / 'IRS_payments_2026-10-15.png'
            screenshot.touch()
            self.assertEqual([], infer_tax_evidence_years_from_file(screenshot))
            folder = Path(directory) / '2021' / 'workpapers'
            folder.mkdir(parents=True)
            workbook = folder / 'summary_generated_2022-02-12.csv'
            workbook.write_text('Description,Amount\nCapital gains,100\n')
            self.assertEqual([2021], infer_tax_evidence_years_from_file(workbook))
            workbook.write_text('Tax Year,Capital gain\n2022,100\n')
            assignment = infer_tax_evidence_years_from_file(workbook, return_details=True)
            self.assertTrue(assignment['needs_year_review'])
            self.assertEqual([], assignment['years'])
            self.assertEqual([2021, 2022], assignment['candidate_years'])

    def test_estimated_and_unfiled_numbers_never_count_as_confirmed_filed_totals(self):
        from utils import get_tax_filing_alignment_summary, _is_open_unfiled_tax_year
        from app.services.tax_evidence_service import tax_record_is_filed
        for status in ('Estimate', 'Not filed', 'Draft', 'Needs research', 'Filed - unconfirmed'):
            with self.subTest(status=status):
                data = empty_transactions()
                data.set_tax_year_record(2024, 100, 80, 20, filing_status=status)
                record = data.tax_year_records[0]
                self.assertFalse(tax_record_is_filed(record))
                self.assertTrue(_is_open_unfiled_tax_year(datetime.datetime.now().year, record))
                row = get_tax_filing_alignment_summary(data)['rows'][0]
                self.assertIsNone(row['difference_gain_loss'])
                inventory = get_tax_evidence_inventory_summary(data)['rows'][0]
                self.assertFalse(inventory['filing_facts']['schedule_d_totals_confirmed'])
        self.assertTrue(tax_record_is_filed({'filing_status': 'Filed - crypto totals confirmed'}))

    def test_input_defect_prioritized_before_holdings_and_withholds_affected_rows(self):
        data = empty_transactions()
        buy = Buy('BTC', 1, datetime.datetime(2024, 1, 1), 100, 'broken.csv')
        buy.economics_warning = 'Unknown net cost'
        sale = Sell('BTC', 1, datetime.datetime(2024, 2, 1), 150, 'broken.csv')
        data.transactions = [buy, sale]
        sale.link_transaction(buy, 1)
        summary = get_audit_readiness_summary(data)
        self.assertEqual('input_reliability', summary['blocker_groups'][0]['key'])
        self.assertEqual('Suppressed', summary['metrics']['form_8949_gain_loss'])
        self.assertEqual([], get_form_8949_report_rows(data))

    def test_packet_root_status_discloses_calculation_scope_and_exclusions(self):
        from app.services.audit_packet_service import AuditPacketService
        data = empty_transactions()
        sale = Sell('BTC', .1, datetime.datetime(2024, 2, 1), 150, 'synthetic.csv')
        data.transactions = [sale]
        readiness = get_audit_readiness_summary(data)
        with tempfile.TemporaryDirectory() as directory:
            AuditPacketService(directory, directory)._write_packet_status_files(Path(directory), readiness, [], data)
            status = (Path(directory) / 'PACKET_STATUS.md').read_text(encoding='utf-8')
            self.assertIn('## Calculation Scope', status)
            self.assertIn('Incomplete supported portion', status)
            self.assertIn('Sale transactions missing basis: 1', status)
            self.assertIn('"BTC": 0.1', status)

    def test_synthetic_1700_row_import_retains_coverage_and_reports_completion(self):
        data = empty_transactions()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'synthetic_large.csv'
            start = datetime.datetime(2024, 1, 1)
            write_rows(source, ['Transaction ID', 'Date', 'Transaction Type', 'Asset Type', 'Asset Amount', 'Asset Price'], [
                [f'synthetic-{index}', (start + datetime.timedelta(seconds=index)).isoformat(), 'Buy', 'BTC', '.0001', '40000']
                for index in range(1700)
            ])
            began = time.monotonic()
            self.assertEqual((1700, 0), import_transactions(str(source), data))
            elapsed = time.monotonic() - began
            self.assertEqual(1700, data.last_import_result['source_event_count'])
            self.assertEqual(1700, len(data.import_receipts))
            self.assertLess(elapsed, 30)


if __name__ == '__main__':
    unittest.main()
