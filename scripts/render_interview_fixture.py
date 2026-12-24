"""Run a synthetic guided interview on loopback with no existing saves or real imports."""
import datetime
import tempfile
import secrets
from flask import request, abort, session
from werkzeug.serving import make_server
from unittest.mock import patch

from Tests.test_rebase_integrity import RebaseIntegrityTests, empty_transactions
from transaction import Receive, Sell, Send


def render():
    data = empty_transactions()
    date = datetime.datetime(2024, 1, 1, 10, 20)
    source = "exchange-" + "long-name-" * 12 + ".csv"
    sent = Send("BTC", .12345678, date, 0, source)
    sent.source_row = 3
    received = Receive("BTC", .12345678, date + datetime.timedelta(seconds=10), "wallet.csv", 0)
    received.source_row = 5
    data.transactions = [sent, received, Sell('BTC', .025, datetime.datetime(2024, 6, 1), 100, 'Gainz App Manual Add')]
    data.import_warnings = [
        f"Imported row {item.source_row} from {item.source} with $0 USD spot price."
        for item in (sent, received)
    ]
    with tempfile.TemporaryDirectory() as instance, patch("transactions.basedir", instance):
        app = RebaseIntegrityTests().app_for(data, instance)
        app.config.update(SESSION_COOKIE_NAME="gainz_synthetic", SECRET_KEY=secrets.token_hex(32))

        @app.url_value_preprocessor
        def enable_synthetic_research(endpoint, values):
            if request.path == '/tax_filing_review/':
                session['gainz_research_mode'] = True

        @app.before_request
        def restrict_routes():
            if request.host != '127.0.0.1:5000':
                abort(400)
            if request.method == 'GET' and (request.endpoint == 'static' or request.path in {
                '/home/', '/import_transactions/', '/tax_filing_review/'
            }):
                return
            if request.method == 'POST' and request.path in {
                '/import_transactions/guided/complete_sources', '/import_transactions/import_warning_review',
                '/import_transactions/guided/undo_movement', '/tax_filing_review/guided/document-preview'
            }:
                return
            abort(404)

        with make_server('127.0.0.1', 5000, app) as server:
            server.serve_forever()


if __name__ == "__main__":
    render()
