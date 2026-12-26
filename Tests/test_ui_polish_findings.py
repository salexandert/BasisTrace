from decimal import Decimal
from pathlib import Path
import re

from Tests.test_cpa_review_brief import client
from utils import currency

REPO_ROOT = Path(__file__).resolve().parents[1]
CUSTOM_CSS = REPO_ROOT / "app" / "base" / "static" / "assets" / "css" / "custom.css"


def test_currency_negative_and_edge_formatting():
    assert currency(-12.34) == "-$12.34"
    assert currency(12.34) == "$12.34"
    assert currency(0) == "$0.00"
    assert currency(-0.0) == "$0.00"
    assert currency(-0.001) == "$0.00"
    assert currency(-1234.5) == "-$1,234.50"
    assert currency(Decimal("-12.34")) == "-$12.34"


def test_sidebar_results_link_active_state_and_placement(client):
    app = client.application
    with app.test_request_context("/results/"):
        rendered = app.jinja_env.get_template("site_template/sidebar.html").render()

    assert "nc-icon nc-single-copy-04" in rendered
    assert "<p>Results</p>" in rendered
    assert rendered.index("Reconcile") < rendered.index("Results") < rendered.index("Tax Evidence")
    assert re.search(
        r'<li class="active">\s*<a href="/results/"\s+aria-current="page">',
        rendered,
    )

    with app.test_request_context("/home/"):
        other = app.jinja_env.get_template("site_template/sidebar.html").render()
    assert not re.search(
        r'<li class="active">\s*<a href="/results/"',
        other,
    )


def test_custom_css_polish_rules():
    css = CUSTOM_CSS.read_text(encoding="utf-8")

    # Dark amber accessible outline warning button
    assert ".btn-outline-warning" in css
    assert "#8a5300" in css
    assert re.search(
        r"\.btn-outline-warning:hover[^{]*\{[^}]*background-color:\s*#8a5300[^}]*color:\s*#fff",
        css,
        re.DOTALL,
    )

    # DataTables length label stays on one horizontal line
    assert re.search(
        r"div\.dataTables_wrapper\s+div\.dataTables_length\s+label\s*\{[^}]*display:\s*inline-flex[^}]*white-space:\s*nowrap",
        css,
        re.DOTALL,
    )

    # Custody & Transfer Map Year column does not wrap mid-number
    assert re.search(
        r"\.custody-map-year-col\s*\{[^}]*min-width:\s*4\.5rem[^}]*white-space:\s*nowrap",
        css,
        re.DOTALL,
    )

    # Upload picker button alignment
    assert re.search(
        r"\.gainz-upload-picker-buttons\s*\{[^}]*align-items:\s*center[^}]*display:\s*inline-flex[^}]*gap:\s*0\.5rem",
        css,
        re.DOTALL,
    )

    # Mint banner link contrast
    assert re.search(
        r"#add-source-return\s+a,[^{]*\{[^}]*color:\s*#0f5132",
        css,
        re.DOTALL,
    )

    # Work order input minimum widths
    assert re.search(
        r'\.work-order-table\s+select\[name="decision"\]\s*\{[^}]*min-width:\s*150px',
        css,
        re.DOTALL,
    )
    assert re.search(
        r'\.work-order-table\s+input\[name="note"\][^{]*\{[^}]*min-width:\s*160px',
        css,
        re.DOTALL,
    )

    # Single-line hero action buttons
    assert re.search(
        r"\.gainz-hero-action\s*\{[^}]*flex-shrink:\s*0[^}]*white-space:\s*nowrap",
        css,
        re.DOTALL,
    )

    # Styled synthetic CSV file input button
    assert "#synthetic_source_csv::file-selector-button" in css


def test_templates_structure_polish():
    holdings_tpl = (
        REPO_ROOT / "app/holdings_accounting/templates/holdings_accounting.html"
    ).read_text(encoding="utf-8")
    assert "'Unknown' if row['holdings'] in ['N/A', 'Not declared', '--', '', none] else row['holdings']" in holdings_tpl
    assert 'class="table-responsive {% if guided_mode %}holdings-data-source-only{% endif %}"' in holdings_tpl
    assert '<div class="table-responsive">\n                <table id="holdings_classification_review_datatable"' in holdings_tpl

    import_tpl = (
        REPO_ROOT / "app/import_transactions/templates/import_transactions.html"
    ).read_text(encoding="utf-8")
    assert '<th class="custody-map-year-col">Year</th>' in import_tpl
    assert '<td class="custody-map-year-col">{{ row.year }}</td>' in import_tpl
    assert 'class="gainz-upload-picker-buttons"' in import_tpl
    assert '<div class="table-responsive gainz-import-detail-body">\n            <table\n              id="import_warning_workflow_table"' in import_tpl

    export_tpl = (REPO_ROOT / "app/export/templates/export.html").read_text(encoding="utf-8")
    assert "gainz-hero-action" in export_tpl
    assert "audit-next-action-row" in export_tpl
    assert 'table-sm table-striped work-order-table' in export_tpl
    assert '<div class="table-responsive gainz-import-detail-body">\n            <table class="table table-sm table-striped work-order-table">' in export_tpl


def test_privacy_page_local_ai_status_and_file_input(client):
    response = client.get("/privacy/")
    assert response.status_code == 200
    body = response.data.decode("utf-8")
    assert "Optional Local AI Status" in body
    assert "Off / Not installed (zero network activity)" in body
    assert "offline_subprocess_only" in body
    assert "never calls cloud LLMs or downloads models automatically" in body
    assert 'id="synthetic_source_csv"' in body
    assert "gainz-hero-action" in body

    app = client.application
    with app.test_request_context("/privacy/"):
        ready_html = app.jinja_env.get_template("privacy.html").render(
            storage_rows=[],
            opened=None,
            local_ai={"ready": True, "network_policy": "offline_subprocess_only"},
        )
    assert "Ready (offline subprocess)" in ready_html
    assert "offline_subprocess_only" in ready_html
