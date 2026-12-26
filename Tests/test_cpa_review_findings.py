import csv
import datetime
from io import BytesIO
import json
from pathlib import Path
import tempfile

from Tests.test_cpa_review_brief import client
from Tests.test_import_and_exports import empty_transactions
from app.services.audit_packet_service import AuditPacketService
from app.services.custody_map_service import build_custody_transfer_map
from app.services.guided_interview_service import build_guided_interview
from app.services.import_warning_service import import_warning_review_rows
from app.services.packet_plan_service import (
    build_lot_evidence_checklist,
    rank_work_order_rows,
    reconciliation_work_order_rows,
)
from app.services.synthetic_fixture_service import BLANK_TEMPLATE_CSV, build_synthetic_fixture
from parsers import import_transactions
from transaction import Buy, Receive, Sell, Send
from utils import get_audit_readiness_summary

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_rebrand_docs_packaging_and_offline_error_pages():
    assert (REPO_ROOT / "docs/CNAME").read_text(encoding="utf-8").strip() == "basistrace.app"
    assert "https://basistrace.app/sitemap.xml" in (REPO_ROOT / "docs/robots.txt").read_text(encoding="utf-8")
    assert "https://basistrace.app/donations/" in (REPO_ROOT / ".github/FUNDING.yml").read_text(encoding="utf-8")
    assert "basistrace.com" not in (REPO_ROOT / "docs/_layouts/default.html").read_text(encoding="utf-8").lower()
    assert "We track these errors automatically" not in (
        REPO_ROOT / "app/base/templates/errors/page_500.html"
    ).read_text(encoding="utf-8")
    assert "--name BasisTrace" in (REPO_ROOT / "scripts/build_windows_exe.ps1").read_text(encoding="utf-8")
    assert "--name BasisTrace" in (REPO_ROOT / "scripts/build_macos_app.sh").read_text(encoding="utf-8")
    spec_path = REPO_ROOT / "Gainz.spec"
    if spec_path.is_file():
        spec = spec_path.read_text(encoding="utf-8")
        assert "name='BasisTrace'" in spec
        assert "C:/Development/Gainz" not in spec
    assert (REPO_ROOT / "packaging/BasisTrace.wxs").is_file()
    assert (REPO_ROOT / "packaging/macos_entitlements.plist").is_file()


def test_folder_import_accepts_fiat_exclusions_and_rejects_tax_documents(client):
    coinbase_with_fiat = (
        b"Timestamp,Transaction Type,Transaction ID,Asset Acquired,Quantity Acquired (Bought; Received; etc),"
        b"Cost Basis (incl. fees and/or spread) (USD),Asset Disposed (Sold; Sent; etc),Quantity Disposed,"
        b"Proceeds (excl. fees and/or spread) (USD),Notes\n"
        b"2024-02-01 10:00:00 UTC,Deposit,qa-fiat-1,USD,500,500,,,,Fiat deposit\n"
        b"2024-02-01 12:00:00 UTC,Buy,qa-btc-1,BTC,0.01,500,,,,Crypto buy\n"
    )
    tax_summary_csv = (
        b"Form 8949,Description,Date Acquired,Date Sold,Proceeds,Cost Basis,Gain or Loss\n"
        b"Part I,0.1 BTC,2024-01-01,2024-06-01,5000,4000,1000\n"
    )
    preview = client.post(
        "/import_transactions/folder_review",
        data={
            "files": [
                (BytesIO(coinbase_with_fiat), "coinbase_2024.csv"),
                (BytesIO(tax_summary_csv), "form_8949_summary.csv"),
            ]
        },
    )
    assert preview.status_code == 200
    items = preview.json["files"]
    assert items[0]["status"] == "Ready"
    assert items[0]["fiat_excluded"] == 1
    assert "token" in items[0]
    assert "Tax document" in items[1]["status"]
    assert "token" not in items[1]

    saved = client.post(
        "/import_transactions/folder_review",
        data={
            "files": [(BytesIO(coinbase_with_fiat), "coinbase_2024.csv")],
            "token": [items[0]["token"]],
        },
    )
    assert saved.status_code == 200
    assert saved.json["imported_count"] == 1
    assert "data_summary" in saved.json
    assert "custody_map" in saved.json["data_summary"]
    case = client.application.config["transactions"]
    assert (case.last_import_result or {}).get("parser") == "coinbase_raw"


def test_bidirectional_matching_and_custody_transfer_map_gaps():
    data = empty_transactions()
    send_tx = Send("BTC", 0.25, datetime.datetime(2024, 3, 14, 15, 0, 0), 0.0, "coinbase.csv")
    send_tx.source_row = 12
    recv_tx = Receive("BTC", 0.25, datetime.datetime(2024, 3, 14, 15, 5, 0), "ledger.csv", 0.0)
    recv_tx.source_row = 4
    early_send = Send("BTC", 0.10, datetime.datetime(2021, 5, 1, 10, 0, 0), 0.0, "coinbase.csv")
    early_send.source_row = 3
    data.transactions = [early_send, send_tx, recv_tx]
    data.import_warnings = [
        "Imported row 3 from coinbase.csv with $0 USD spot price.",
        "Imported row 12 from coinbase.csv with $0 USD spot price.",
        "Imported row 4 from ledger.csv with $0 USD spot price.",
    ]

    rows = import_warning_review_rows(data.import_warnings, transactions=data)
    recv_row = next(r for r in rows if r["source"] == "ledger.csv" and str(r["row"]) == "4")
    assert recv_row["transfer_match"]["match_found"] is True
    assert recv_row["transfer_match"]["direction"] == "incoming_from_send"
    assert recv_row["transfer_match"]["source"] == "coinbase.csv"

    sources = [
        {"alias": "File 1", "name": "coinbase.csv", "source": "coinbase.csv", "first_day": "2021-05-01", "last_day": "2024-03-14", "date_range": "2021-05-01 to 2024-03-14"},
        {"alias": "File 2", "name": "ledger.csv", "source": "ledger.csv", "first_day": "2024-01-01", "last_day": "2024-03-14", "date_range": "2024-01-01 to 2024-03-14"},
    ]
    cmap = build_custody_transfer_map(data, sources, rows)
    assert cmap["status_counts"]["possible_matches"] == 2
    assert cmap["status_counts"]["unmatched"] == 1
    assert any(gap["kind"] == "starts_after" and "Look for an earlier statement" in gap["message"] for gap in cmap["coverage_gaps"])
    assert len(cmap["account_year_rows"]) >= 2


def test_queue_ranking_lot_checklist_unknown_persistence_and_lead_route(client):
    case = client.application.config["transactions"]
    sale_high = Sell("BTC", 0.5, datetime.datetime(2024, 6, 1), 30000.0, "coinbase.csv")
    sale_high.source_row = 42
    sale_low = Sell("ETH", 0.01, datetime.datetime(2023, 4, 1), 20.0, "coinbase.csv")
    sale_low.source_row = 7
    case.transactions = [sale_high, sale_low]
    case.set_tax_evidence_record(
        evidence_type="review_scope",
        evidence_label="Unknown holdings scope",
        notes=json.dumps({"balance_unverified": True}),
    )
    readiness = get_audit_readiness_summary(case)
    work_order = reconciliation_work_order_rows(readiness, case)

    # Source row propagated to missing basis rows
    btc_row = next(r for r in work_order if r["blocker_type"] == "Missing acquisition basis" and r["asset"] == "BTC")
    assert str(btc_row["source_row"]) == "42"

    # Leverage ranking keeps unknown impact ahead of low-impact items and explains why
    ranked = rank_work_order_rows(work_order, transactions=case, sort_mode="leverage")
    assert ranked[0]["ranking_reason"]
    assert any("Neither figure is tax owed" in r["impact_explanation"] for r in ranked if r["impact_known"])
    assert any("never ranked as $0" in r["impact_explanation"] or "not ranked as $0" in r["impact_explanation"] for r in ranked if not r["impact_known"])

    # Filtering by tax year works
    only_2024 = rank_work_order_rows(work_order, transactions=case, year_filter="2024")
    assert all(str(r.get("year")) == "2024" for r in only_2024)

    # Lot-specific checklist order & lead persistence via route
    leads = build_lot_evidence_checklist(btc_row, transactions=case)
    assert [lead["lead_key"] for lead in leads] == [
        "trade_confirmations",
        "email_receipts",
        "legacy_statements",
        "prior_form_8949",
        "schedule_d_summary",
    ]
    lead_resp = client.post(
        "/export/review_queue/lead",
        data={
            "guided": "1",
            "item_id": btc_row["item_id"],
            "lead_key": "trade_confirmations",
            "lead_label": "Trade confirmations",
            "lead_status": "ask_cpa",
        },
    )
    assert lead_resp.status_code == 302
    assert case.get_evidence_leads(btc_row["item_id"])["trade_confirmations"]["status"] == "ask_cpa"

    # Persistent unknown-holdings unlock survives without session flag
    with client.application.test_request_context("/"):
        interview = build_guided_interview(case)
        assert interview["facts"]["has_unknown_holdings"] is True
        assert interview["max_accessible_stage"] == 6


def test_synthetic_fixture_generator_redacts_private_data_and_falls_back(client):
    sensitive_csv = (
        b"Date,Transaction Type,Asset Type,Asset Amount,Asset Price,Fee,Net Amount,Transaction ID,Account Name,Notes\n"
        b"2021-11-09 18:22:11 UTC,Bitcoin Buy,BTC,3.14159265,67500.12,99.99,212157.88,TX-SECRET-998877,John Doe Private Vault,Bought for house downpayment\n"
        b"not-a-date,UnknownCustomAction,MYPRIVATECOIN,abc,10.00,0,0,TX-SECRET-2,Jane Account,bc1qsecretaddress12345\n"
    )
    result = build_synthetic_fixture(sensitive_csv)
    assert result["ok"] is True
    assert result["fallback_to_blank_template"] is False
    text = result["csv_text"]
    for secret in ("John Doe", "TX-SECRET", "212157.88", "3.14159265", "67500.12", "MYPRIVATECOIN", "house downpayment", "bc1qsecretaddress", "2021-11-09"):
        assert secret not in text
    assert "INVALID-DATE-SYNTH" in text
    assert "INVALID-NUMBER-SYNTH" in text
    assert "ASSET1" in text

    # Binary input falls back to clean blank template
    fallback = build_synthetic_fixture(b"\x00\x01\x02binary-garbage")
    assert fallback["ok"] is False
    assert fallback["fallback_to_blank_template"] is True
    assert fallback["csv_text"] == BLANK_TEMPLATE_CSV

    # Global diagnostic preview appears on /privacy/ and synthetic preview route works
    privacy_page = client.get("/privacy/")
    assert privacy_page.status_code == 200
    assert b"support-preview" in privacy_page.data
    preview_resp = client.post(
        "/privacy/synthetic_fixture/preview",
        data={"source_csv": (BytesIO(sensitive_csv), "my_real_private_taxes.csv")},
        content_type="multipart/form-data",
    )
    assert preview_resp.status_code == 200
    assert b"my_real_private_taxes" not in preview_resp.data
    assert b"TX-SECRET" not in preview_resp.data
    assert b"INVALID-DATE-SYNTH" in preview_resp.data


def test_consolidated_cpa_packet_cover_revision_history_and_holdings_separation():
    data = empty_transactions()
    buy = Buy("BTC", 0.5, datetime.datetime(2024, 1, 10), 20000.0, "synthetic.csv")
    buy.source_row = 2
    sell = Sell("BTC", 0.75, datetime.datetime(2024, 6, 15), 45000.0, "synthetic.csv")
    sell.source_row = 9
    sell.link_transaction(buy, 0.5)
    eth_buy = Buy("ETH", 1.0, datetime.datetime(2024, 2, 1), 2500.0, "synthetic.csv")
    eth_buy.source_row = 3
    data.transactions = [buy, sell, eth_buy]
    data.set_holdings("ETH", 0.0)
    data.set_tax_evidence_record(
        evidence_type="review_scope",
        evidence_label="Holdings scope",
        notes=json.dumps({"balance_cutoff": "2024-12-31", "balance_unverified": True}),
    )

    with tempfile.TemporaryDirectory() as tmp:
        packet = Path(AuditPacketService(tmp, tmp).create_packet(data))
        readme = (packet / "README_FIRST.md").read_text(encoding="utf-8")
        assert "What Still Needs Judgment" in readme
        assert "Highest-Impact Open Questions" in readme
        assert "Executive Gap Summary" in readme
        assert "01_reports/revision_history.csv" in readme
        assert (packet / "01_reports" / "revision_history.csv").is_file()

        with (packet / "01_reports" / "holdings_reconciliation.csv").open(encoding="utf-8", newline="") as handle:
            rows = {row["asset"]: row for row in csv.DictReader(handle)}
        assert rows["BTC"]["balance_status"] == "Unknown (retrieval task open)"

        with (packet / "01_reports" / "missing_basis_review.csv").open(encoding="utf-8", newline="") as handle:
            mb_rows = list(csv.DictReader(handle))
        assert mb_rows and str(mb_rows[0]["source_row"]) == "9"

        summary = json.loads((packet / "03_manifests" / "audit_packet_summary.json").read_text(encoding="utf-8"))
        assert "open_questions_count" in summary
        assert "cpa_request_count" in summary
        assert "revision_num" in summary


def test_docs_guides_hub_download_chooser_and_browser_demo():
    layout = (REPO_ROOT / "docs/_layouts/default.html").read_text(encoding="utf-8")
    assert '"@type": "Organization"' in layout
    assert '"@type": "SoftwareApplication"' in layout
    assert "BasisTrace.app" in layout

    download = (REPO_ROOT / "docs/download.md").read_text(encoding="utf-8")
    assert "release-chooser" in download
    assert "Stable 0.2.51" in download
    assert "Why am I seeing a SmartScreen warning?" in download
    assert "BasisTrace was previously called" in download

    guides = (REPO_ROOT / "docs/guides/index.md").read_text(encoding="utf-8")
    assert "Choose your path" in guides
    assert "Search guides or paste an error message" in guides
    assert "Not ready means there are questions to review. It doesn't mean your import failed." in guides
    assert "guides-search.js" in guides

    demo = (REPO_ROOT / "docs/demo/index.html").read_text(encoding="utf-8")
    assert 'type="file"' not in demo
    assert "Add simulated Ledger wallet export" in demo
    assert "demo-step-confirmed" in demo
    assert "Before confirming" in demo
    assert "Resolved now" in demo
    assert "Still open for your CPA" in demo
    assert "What Still Needs Judgment" in demo

    start_here = (REPO_ROOT / "docs/start-here.md").read_text(encoding="utf-8")
    assert "Why did a clean preview produce hundreds of questions?" in start_here
    assert "Bring your CPA a list of open questions, not a pile of CSVs." in start_here


def test_folder_review_blocks_overlapping_coinbase_exports(client):
    coinbase_generic = (
        b"Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Spot Price at Transaction,"
        b"Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes\n"
        b"2024-03-01 10:00:00 UTC,Buy,BTC,0.01,USD,60000,600,605,5,Synthetic generic buy\n"
    )
    coinbase_raw = (
        b"Timestamp,Transaction Type,Transaction ID,Asset Acquired,Quantity Acquired (Bought; Received; etc),"
        b"Cost Basis (incl. fees and/or spread) (USD),Asset Disposed (Sold; Sent; etc),Quantity Disposed,"
        b"Proceeds (excl. fees and/or spread) (USD),Notes\n"
        b"2024-03-01 10:00:00 UTC,Buy,syn-cb-1,BTC,0.01,605,,,,Synthetic raw buy\n"
    )
    preview = client.post(
        "/import_transactions/folder_review",
        data={
            "files": [
                (BytesIO(coinbase_generic), "coinbase_generic.csv"),
                (BytesIO(coinbase_raw), "coinbase_raw_export.csv"),
            ]
        },
    )
    assert preview.status_code == 200
    items = preview.json["files"]
    assert "Possible overlap with coinbase_raw_export.csv" in items[0]["status"]
    assert items[0]["overlap_with"] == "coinbase_raw_export.csv"
    assert "token" not in items[0]
    assert items[1]["status"] == "Ready"
    assert "token" in items[1]
    assert preview.json["total_warnings"] == 1


def test_folder_review_rejects_unicode_dash_annual_tax_summary_csv(client):
    annual_summary = (
        "Tax Year,Short\u2011Term Proceeds,Short\u2011Term Cost Basis,Long\u2011Term Proceeds,Long\u2011Term Cost Basis\n"
        "2024,1200.00,1000.00,3400.00,2500.00\n"
    ).encode("utf-8")
    preview = client.post(
        "/import_transactions/folder_review",
        data={"files": [(BytesIO(annual_summary), "annual_summary.csv")]},
    )
    assert preview.status_code == 200
    item = preview.json["files"][0]
    assert item["status"].startswith("Tax document (")
    assert "not a transaction history" in item["status"]
    assert "token" not in item


def test_custody_map_includes_non_warning_movements_and_deduplicates_gaps():
    data = empty_transactions()
    ca_send_1 = Send("BTC", 0.05, datetime.datetime(2016, 4, 1, 10, 0, 0), 0.0, "cashapp.csv")
    ca_send_1.source_row = 2
    ca_send_2 = Send("BTC", 0.07, datetime.datetime(2017, 5, 1, 10, 0, 0), 0.0, "cashapp.csv")
    ca_send_2.source_row = 3
    cb_recv = Receive("BTC", 0.25, datetime.datetime(2024, 3, 14, 15, 0, 0), "coinbase.csv", 0.0)
    cb_recv.source_row = 8
    ledger_send = Send("BTC", 0.25, datetime.datetime(2024, 3, 14, 15, 5, 0), 0.0, "ledger.csv")
    ledger_send.source_row = 4
    data.transactions = [ca_send_1, ca_send_2, cb_recv, ledger_send]

    sources = [
        {
            "alias": "File 1",
            "name": "coinbase.csv",
            "source": "coinbase.csv",
            "first_day": "2019-10-17",
            "last_day": "2024-12-31",
            "date_range": "2019-10-17 to 2024-12-31",
        },
        {
            "alias": "File 2",
            "name": "cashapp.csv",
            "source": "cashapp.csv",
            "first_day": "2016-04-01",
            "last_day": "2017-05-01",
            "date_range": "2016-04-01 to 2017-05-01",
        },
        {
            "alias": "File 3",
            "name": "ledger.csv",
            "source": "ledger.csv",
            "first_day": "2024-03-14",
            "last_day": "2024-03-14",
            "date_range": "2024-03-14 to 2024-03-14",
        },
    ]

    cmap = build_custody_transfer_map(data, sources, warning_rows=[])
    counts = cmap["status_counts"]
    assert counts["possible_matches"] == 2
    assert counts["unmatched"] == 2
    assert counts["confirmed_transfers"] == 0
    assert sum(counts.values()) == 4

    matching_gap = next(
        g for g in cmap["coverage_gaps"]
        if g["source_alias"] == "File 2" and g["other_alias"] == "File 1" and g["kind"] == "starts_after"
    )
    assert matching_gap["affected_count"] == 2
    assert matching_gap["earliest_day"] == "2016-04-01"
    assert matching_gap["latest_day"] == "2017-05-01"
    assert "File 1 starts on 2019-10-17, after 2 sends in File 2 (2016-04-01 to 2017-05-01)." in matching_gap["message"]


def test_audit_packet_uses_basistrace_folder_prefix():
    data = empty_transactions()
    buy = Buy("BTC", 0.5, datetime.datetime(2024, 1, 10), 20000.0, "synthetic.csv")
    sell = Sell("BTC", 0.5, datetime.datetime(2024, 6, 15), 30000.0, "synthetic.csv")
    sell.link_transaction(buy, 0.5)
    data.transactions = [buy, sell]
    with tempfile.TemporaryDirectory() as tmp:
        packet = Path(AuditPacketService(tmp, tmp).create_packet(data))
        assert packet.name.startswith("basistrace_audit_packet")
        assert "gainz_audit_packet" not in packet.name
