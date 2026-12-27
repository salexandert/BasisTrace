"""Synthetic regression tests for BasisTrace v0.2.56 assessment findings (P0-1..P0-4, P1-1..P1-5)."""
import datetime
import io
import json
from pathlib import Path

from pypdf import PdfWriter
import pytest

from app import create_app
from app.services.audit_packet_service import AuditPacketService
from app.services.cpa_review_service import cpa_review_brief, cpa_review_markdown
from app.services.document_preview_service import preview_document
from app.services.guided_interview_service import guided_sources_signature
from app.services.packet_plan_service import rank_work_order_rows, reconciliation_work_order_rows
from app.services.tax_evidence_service import (
    classify_tax_evidence,
    get_tax_evidence_inventory_summary,
)
from app.services.tax_total_extraction_service import (
    _read_pdf_lines,
    get_pdf_totals_review,
    get_suggested_filed_totals,
)
from configs.config import config_dict
from scripts.synthetic_evidence_pdf import synthetic_pdf
from Tests.test_import_and_exports import empty_transactions
from transaction import Buy, Sell, Send
from utils import get_audit_readiness_summary, get_tax_filing_alignment_summary


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BASISTRACE_DATA_DIR", str(tmp_path))
    app = create_app(config_dict["Debug"], selenium=True)
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    app.config["EXPORT_FOLDER"] = str(tmp_path / "exports")
    app.config["AUDIT_PACKET_FOLDER"] = str(tmp_path / "packets")
    app.config["INSTANCE_PATH"] = str(tmp_path / "instance")
    app.config["transactions"] = empty_transactions()
    return app.test_client()


def test_p0_1_clean_synthetic_case_reaches_consistent_verdict_with_cpa_caveat(client, tmp_path):
    case = client.application.config["transactions"]
    buy = Buy("BTC", 0.1, datetime.datetime(2024, 2, 1), 40100.0, "synthetic_clean_2024.csv")
    sell = Sell("BTC", 0.1, datetime.datetime(2024, 8, 1), 59900.0, "synthetic_clean_2024.csv")
    sell.link_transaction(buy, 0.1)
    case.transactions = [buy, sell]
    case.set_holdings("BTC", 0.0)
    case.set_tax_year_record(
        2024,
        reported_proceeds=5990.00,
        reported_cost_basis=4010.00,
        reported_gain_loss=1980.00,
        tax_paid=None,
        filing_status="Filed",
        evidence_reference="Synthetic 2024 filed totals",
    )

    # Guided "No separate payment evidence applies" clears payment blocker without inventing $0 tax paid
    resp = client.post(
        "/tax_filing_review/guided/payment",
        data={"year": "2024", "payment_decision": "no_separate_payment"},
    )
    assert resp.status_code == 302

    alignment = get_tax_filing_alignment_summary(case)
    assert alignment["overall_status"] == "Aligned"
    assert alignment["metrics"]["aligned_years"] == 1
    assert alignment["rows"][0]["status"] == "Aligned"
    assert alignment["rows"][0]["tax_paid"] is None

    inventory = get_tax_evidence_inventory_summary(case, alignment)
    assert inventory["metrics"]["years_needing_review"] == 0
    assert inventory["rows"][0]["status"] == "Ready"
    assert "Looks consistent so far" in inventory["rows"][0]["year_verdict"]

    readiness = get_audit_readiness_summary(case)
    assert readiness["is_ready"] is True
    assert readiness["verdict_is_consistent"] is True
    assert readiness["verdict_headline"] == "Looks consistent so far — still have a CPA verify."
    assert "mistakes, unimported accounts, or tax-rule nuances" in readiness["verdict_detail"]
    assert readiness["cpa_needed_categories"] == []

    # Stage 5 Results & Stage 6 Export surface clean verdict + Schedule D vs Form 1040 panel
    case.set_tax_evidence_record(year=2024, evidence_type="guided_year_complete", evidence_label="2024 guided review")
    with client.session_transaction() as sess:
        sess["gainz_guided_sources_signature"] = guided_sources_signature(case)
    results_html = client.get("/results/?guided=1").get_data(as_text=True)
    assert "Looks consistent so far — still have a CPA verify." in results_html
    assert "How crypto gains compare to taxes paid" in results_html

    client.post("/results/continue")
    export_html = client.get("/export/?guided=1&question=readiness").get_data(as_text=True)
    assert "Looks consistent so far — still have a CPA verify." in export_html
    assert "Consistent — CPA verification recommended" in export_html

    # Questions-only packet cover reflects clean verification status with mandatory CPA caveat
    packet_dir = Path(
        AuditPacketService(tmp_path / "packets", tmp_path / "exports").create_packet(
            case, packet_mode="questions_only"
        )
    )
    readme = (packet_dir / "README_FIRST.md").read_text(encoding="utf-8")
    assert "Consistent — CPA verification recommended" in readme
    assert "Looks consistent so far — still have a CPA verify." in readme


def test_p0_1_mixed_case_four_cpa_categories_discrepancy_clues_dust_and_movement_year():
    case = empty_transactions()
    # 2016: movement-only year (must appear in Year Alignment as Movement review only)
    s2016 = Send("BTC", 0.05, datetime.datetime(2016, 5, 1), 450.0, "synthetic.csv")

    # 2022: sub-cent satoshi dust unlinked (0.00000003 BTC / $0.00) -> NOT partial support
    b2022 = Buy("BTC", 0.09999997, datetime.datetime(2022, 1, 1), 40000.0, "synthetic.csv")
    sell2022 = Sell("BTC", 0.1, datetime.datetime(2022, 6, 1), 30000.0, "synthetic.csv")
    sell2022.link_transaction(b2022, 0.09999997)

    # 2023: unclassified Send + missing basis sale + filed total mismatch
    b2023 = Buy("BTC", 0.2, datetime.datetime(2023, 1, 10), 20000.0, "synthetic.csv")
    send2023 = Send("BTC", 0.1, datetime.datetime(2023, 4, 1), 28000.0, "synthetic.csv")
    sell2023_unlinked = Sell("ETH", 1.0, datetime.datetime(2023, 9, 1), 1600.0, "synthetic.csv")
    sell2023_btc = Sell("BTC", 0.1, datetime.datetime(2023, 10, 1), 30000.0, "synthetic.csv")
    sell2023_btc.link_transaction(b2023, 0.1)

    # 2024: aligned within $1.50 whole-dollar IRS rounding tolerance
    b2024 = Buy("LTC", 10.0, datetime.datetime(2024, 1, 5), 70.0, "synthetic.csv")
    sell2024 = Sell("LTC", 10.0, datetime.datetime(2024, 7, 5), 100.0, "synthetic.csv")
    sell2024.link_transaction(b2024, 10.0)

    case.transactions = [s2016, b2022, sell2022, b2023, send2023, sell2023_unlinked, sell2023_btc, b2024, sell2024]
    case.import_warnings = ["Row 2: Send 0.1 BTC on 2023-04-01 requires transfer verification."]
    case.set_tax_year_record(
        2024,
        reported_proceeds=1001.00,
        reported_cost_basis=700.00,
        reported_gain_loss=301.00,
        tax_paid=None,
        filing_status="Filed",
    )
    case.set_tax_evidence_record(year=2024, evidence_type="no_separate_payment", evidence_label="2024 payment confirmation")
    case.set_tax_year_record(
        2023,
        reported_proceeds=3000.00,
        reported_cost_basis=2500.00,
        reported_gain_loss=500.00,
        tax_paid=100.00,
        filing_status="Filed",
    )

    alignment = get_tax_filing_alignment_summary(case)
    by_year = {row["year"]: row for row in alignment["rows"]}
    assert 2016 in by_year
    assert by_year[2016]["status"] == "Movement review only"

    # 2022 dust is NOT partial support
    assert by_year[2022]["is_partial_support"] is False
    assert "Dust / rounding tolerance" in by_year[2022]["dust_note"]

    # 2024 is Aligned with Rounded match note
    assert by_year[2024]["status"] == "Aligned"
    assert by_year[2024]["is_rounded_match"] is True

    # Inventory also does not flag 2022 dust or zero-excluded 2024 as partial support
    inv = get_tax_evidence_inventory_summary(case, alignment)
    inv_by_year = {r["year"]: r for r in inv["rows"]}
    assert inv_by_year[2022]["is_partial_support"] is False
    assert inv_by_year[2024]["is_partial_support"] is False

    # Readiness lists all 4 concrete CPA-needed categories
    readiness = get_audit_readiness_summary(case)
    assert readiness["is_ready"] is False
    cat_keys = {c["key"] for c in readiness["cpa_needed_categories"]}
    assert cat_keys == {
        "missing_history_basis",
        "tax_reporting_discrepancy",
        "unverified_transfers_events",
        "unverified_holdings",
    }

    # Verify FIFO lot-queue drift clue when a year with complete links has a filed mismatch + prior Send
    case2 = empty_transactions()
    case2.transactions = [b2023, send2023, sell2023_btc]
    case2.set_tax_year_record(2023, 3000.0, 2600.0, 400.0, tax_paid=50.0, filing_status="Filed")
    align2 = get_tax_filing_alignment_summary(case2)
    clues = align2["rows"][0]["discrepancy_clues"]
    assert any("Unclassified withdrawals (Sends) remain unconsumed in universal FIFO" in c for c in clues)

    # CPA_REVIEW_BRIEF.md includes Why a CPA Is Needed and separates 2024 aligned from 2023 issues
    brief = cpa_review_brief(case, readiness)
    md = cpa_review_markdown(brief)
    assert "## Why a CPA Is Needed" in md
    assert "Looks consistent so far — still have a CPA verify" in md


def test_p0_2_unknown_target_year_and_results_unblock(client):
    case = client.application.config["transactions"]
    buy = Buy("BTC", 0.5, datetime.datetime(2024, 1, 1), 40000.0, "synthetic.csv")
    sell = Sell("BTC", 0.2, datetime.datetime(2024, 6, 1), 60000.0, "synthetic.csv")
    sell.link_transaction(buy, 0.2)
    case.transactions = [buy, sell]

    # Submit blank year + blank cutoff with unknown_balance=1 -> must succeed without inventing a year
    resp = client.post(
        "/holdings_accounting/review_scope",
        data={"target_year": "", "balance_cutoff": "", "unknown_balance": "1"},
    )
    assert resp.status_code == 302
    assert "scope_error" not in resp.headers.get("Location", "")

    # Stage 5 Results renders full summary with holdings marked Unknown — skipped (no deadlock)
    results_html = client.get("/results/?guided=1").get_data(as_text=True)
    assert "Current holdings are not available yet" not in results_html
    assert "Unknown — skipped" in results_html
    assert "Year-by-year calculated activity" in results_html
    assert "2024" in results_html


def test_p0_3_single_file_overlapping_csv_shows_precommit_preview_and_cancel_keeps_revision(client, tmp_path):
    csv_a = (
        "Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Spot Price at Transaction,Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes\n"
        "2024-01-15T10:00:00Z,Buy,BTC,0.1,USD,42000,4200,4210,10,Bought 0.1 BTC\n"
    )
    csv_b = (
        "Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Spot Price at Transaction,Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes\n"
        "2024-01-15T10:00:00Z,Buy,BTC,0.1,USD,42000,4200,4210,10,Bought 0.1 BTC\n"
        "2024-02-01T12:00:00Z,Sell,BTC,0.05,USD,44000,2200,2195,5,Sold 0.05 BTC\n"
    )
    r1 = client.post(
        "/import_transactions/",
        data={"file": (io.BytesIO(csv_a.encode("utf-8")), "coinbase_primary_2024.csv")},
        content_type="multipart/form-data",
    )
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["imported_count"] == 1
    rev_before = client.application.config["transactions"].revision_num
    count_before = len(client.application.config["transactions"].transactions)

    # Uploading an overlapping alternate Coinbase CSV must NOT auto-commit
    r2 = client.post(
        "/import_transactions/",
        data={"file": (io.BytesIO(csv_b.encode("utf-8")), "coinbase_alternate_2024.csv")},
        content_type="multipart/form-data",
    )
    assert r2.status_code == 200
    d2 = r2.get_json()
    assert d2.get("native_preview_required") is True
    assert d2.get("imported_count") == 0
    assert d2.get("overlap_warning")
    assert "coinbase_primary_2024.csv" in d2["overlap_warning"]["existing_label"]
    assert client.application.config["transactions"].revision_num == rev_before
    assert len(client.application.config["transactions"].transactions) == count_before

    # Canceling leaves active revision intact
    rc = client.post("/import_transactions/cancel_native_import", json={"preview_id": d2["preview_id"]})
    assert rc.status_code == 200
    assert rc.get_json()["cancelled"] is True
    assert client.application.config["transactions"].revision_num == rev_before
    assert len(client.application.config["transactions"].transactions) == count_before


def test_p0_4_empty_password_irs_pdf_multipage_return_1099da_and_summary_csv(tmp_path):
    # 1. Empty-password owner-locked IRS-style PDF unlocks locally
    plain_pdf = tmp_path / "irs_plain.pdf"
    synthetic_pdf(plain_pdf, ["IRS Record of Account Transcript", "Tax Year 2024", "Wage and Income Transcript"])
    from pypdf import PdfReader

    reader = PdfReader(str(plain_pdf))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password="", owner_password="synthetic_owner_only")
    owner_locked = tmp_path / "IRS_2024_Wage_and_Income_Transcript.pdf"
    with owner_locked.open("wb") as fh:
        writer.write(fh)

    lines, note = _read_pdf_lines(owner_locked, evidence_type="wage_income_transcript")
    assert not note
    assert any("Wage and Income Transcript" in row[0] for row in lines)
    assert classify_tax_evidence(str(owner_locked)) == "wage_income_transcript"
    with owner_locked.open("rb") as fh:
        doc_kind, _ = preview_document(fh, owner_locked.name)
    assert doc_kind in ("wage_income_transcript", "other")

    # 2. 25-page filed return PDF with Schedule D on page 18 extracts totals cleanly
    pages_25 = [["Form 1040 Individual Income Tax Return", "Tax Year 2023"]] + [
        [f"Supplemental schedule page {i}"] for i in range(2, 18)
    ] + [
        [
            "Schedule D Capital Gains and Losses",
            "Tax Year 2023",
            "Total proceeds: $5,000.00",
            "Total cost basis: $3,200.00",
            "Total gain/loss: $1,800.00",
        ]
    ] + [[f"Trailing statement page {i}"] for i in range(19, 26)]
    ret_pdf = tmp_path / "TaxReturn2023.pdf"
    synthetic_pdf(ret_pdf, pages=pages_25)
    ret_review = get_pdf_totals_review({"evidence_path": str(ret_pdf), "year": 2023, "evidence_type": "filed_return"})
    assert ret_review["candidate"] is not None
    assert ret_review["candidate"]["reported_gain_loss"] == 1800.00
    assert any("Page 18:" in p for p in ret_review["candidate"]["field_provenance"]["reported_gain_loss"])

    # 3. Noncovered Form 1099-DA extracts proceeds and keeps basis blank (never $0)
    da_pdf = tmp_path / "Broker_1099-DA_2025.pdf"
    synthetic_pdf(
        da_pdf,
        pages=[[
            "Form 1099-DA Digital Asset Proceeds From Broker Transactions",
            "Tax Year 2025",
            "Noncovered security - basis is not reported to the IRS",
            "Box 1f Gross proceeds: $4,250.00",
        ]],
    )
    da_review = get_pdf_totals_review({"evidence_path": str(da_pdf), "year": 2025, "evidence_type": "broker_form"})
    assert da_review["candidate"] is not None
    assert da_review["candidate"]["reported_proceeds"] == 4250.00
    assert da_review["candidate"]["reported_cost_basis"] is None
    assert "noncovered" in da_review["note"].lower()

    # 4. Multi-year unassigned Crypto_Taxes_Paid.csv extracts per-year suggestions with warning badge
    summary_csv = tmp_path / "Crypto_Taxes_Paid.csv"
    summary_csv.write_text(
        "Year,Short-Term,Long-Term,Total\n"
        "2023,250.00,1250.00,1500.00\n"
        "2024,400.00,600.00,1000.00\n",
        encoding="utf-8",
    )
    case = empty_transactions()
    case.set_tax_evidence_record(
        year=None,
        evidence_type="crypto_workbook",
        evidence_label=summary_csv.name,
        evidence_path=str(summary_csv),
    )
    suggestions = get_suggested_filed_totals(case)
    assert len(suggestions) == 2
    by_yr = {s["year"]: s for s in suggestions}
    assert by_yr[2023]["reported_gain_loss"] == 1500.00
    assert by_yr[2024]["reported_short_gain_loss"] == 400.00
    assert by_yr[2024]["tax_paid"] is None
    assert by_yr[2024]["summary_not_tax_paid_warning"] == "Filed-gain summary clue — not proof of tax paid"


def test_p1_2_ranking_material_disposal_above_deferred_rewards_and_filter_preserved(client):
    case = client.application.config["transactions"]
    sale_big = Sell("BCH", 5.0, datetime.datetime(2023, 5, 1), 300.0, "coinbase.csv")
    sale_big.source_row = 10
    case.transactions = [sale_big]
    # Add 25 deferred tiny ATOM reward warnings (reviewed as waiting/unknown_needs_research)
    case.import_warnings = [
        f"Row {i}: Receive 0.01 ATOM reward on 2023-06-{(i % 28) + 1:02d} requires review."
        for i in range(1, 26)
    ]
    case.import_warning_reviews = [
        {
            "warning": w,
            "decision": "unknown_needs_research",
            "decision_label": "Added to your records checklist",
            "note": "Deferred tiny reward",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        for w in case.import_warnings
    ]
    readiness = get_audit_readiness_summary(case)
    work_order = reconciliation_work_order_rows(readiness, case)
    ranked = rank_work_order_rows(work_order, transactions=case, sort_mode="leverage")
    assert ranked[0]["blocker_type"] == "Missing acquisition basis"
    assert ranked[0]["asset"] == "BCH"

    # Preserve &impact=known filter on quick_unknown redirect
    case.set_holdings("BCH", 0.0)
    with client.session_transaction() as sess:
        sess["gainz_guided_sources_signature"] = guided_sources_signature(case)
        sess["gainz_research_mode"] = True
    resp = client.post(
        "/export/review_queue/save",
        data={
            "guided": "1",
            "item_id": ranked[0]["item_id"],
            "workflow_action": "quick_unknown",
            "impact": "known",
            "sort": "leverage",
        },
    )
    assert resp.status_code == 302
    assert "impact=known" in resp.headers["Location"]


def test_p1_3_questions_only_assumption_parity_and_shareable_folder_map(client, tmp_path):
    case = client.application.config["transactions"]
    buy = Buy("BTC", 0.1, datetime.datetime(2024, 1, 1), 40000.0, "coinbase.csv")
    buy.fee_usd = 10.0
    sell = Sell("BTC", 0.1, datetime.datetime(2024, 6, 1), 50000.0, "coinbase.csv")
    sell.fee_usd = 10.0
    sell.link_transaction(buy, 0.1)
    case.transactions = [buy, sell]

    # Mode 1: Questions only assumption count parity on packet_success + inline README preview
    q_dir = Path(
        AuditPacketService(tmp_path / "packets", tmp_path / "exports").create_packet(
            case, packet_mode="questions_only"
        )
    )
    summary_json = json.loads((q_dir / "03_manifests" / "audit_packet_summary.json").read_text(encoding="utf-8"))
    with client.session_transaction() as sess:
        sess["last_packet_path"] = str(q_dir)
        sess["gainz_guided_sources_signature"] = guided_sources_signature(case)
    success_html = client.get("/export/packet_success?guided=1").get_data(as_text=True)
    assert "Preview README_FIRST.md inline" in success_html
    assert "DRAFT PACKET Draft packet" not in success_html
    if summary_json["material_assumptions_count"] > 0:
        assert "No material calculation assumptions were recorded." not in success_html
        assert "details are intentionally omitted in Questions only mode" in success_html

    # Mode 2: SHAREABLE_BRIEF README_FIRST Folder Map marks 02_source_files/ as empty
    s_dir = Path(
        AuditPacketService(tmp_path / "packets", tmp_path / "exports").create_packet(
            case, packet_mode="shareable_brief"
        )
    )
    s_readme = (s_dir / "README_FIRST.md").read_text(encoding="utf-8")
    assert "(empty in Detailed CPA workpapers — original source CSVs omitted for sharing)" in s_readme
