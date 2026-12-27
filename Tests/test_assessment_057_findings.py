"""Synthetic regression tests for BasisTrace v0.2.57 assessment findings (P0-A, P0-B, P1-A..C, P2-A..B)."""
import datetime
import io
import json
import subprocess
import sys
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader, PdfWriter
import pytest

from app import create_app
from app.services.audit_packet_service import AuditPacketService
from app.services.cpa_review_service import cpa_review_brief, cpa_review_markdown
from app.services.guided_interview_service import guided_sources_signature
from app.services.tax_total_extraction_service import (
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


def test_p0_a_gain_loss_only_irs_transcript_entry_computes_diff_and_fifo_clues(client):
    case = client.application.config["transactions"]
    # 2024: buy 0.20 BTC at $20,000/BTC, unclassified Send of 0.10 BTC
    buy_early = Buy("BTC", 0.2, datetime.datetime(2024, 1, 10), 20000.0, "synthetic.csv")
    send_unclassified = Send("BTC", 0.1, datetime.datetime(2024, 5, 1), 30000.0, "synthetic.csv")
    # 2025: sell 0.10 BTC at $55,000/BTC (LT gain $3,500 vs. hypothetical ST $1,200)
    sell_2025 = Sell("BTC", 0.1, datetime.datetime(2025, 3, 15), 55000.0, "synthetic.csv")
    sell_2025.link_transaction(buy_early, 0.1)
    case.transactions = [buy_early, send_unclassified, sell_2025]
    case.set_holdings("BTC", 0.1)

    # 1. Expert POST with blank proceeds & cost basis succeeds and computes diff + FIFO clues
    resp = client.post(
        "/tax_filing_review/save",
        data={
            "year": "2025",
            "reported_proceeds": "",
            "reported_cost_basis": "",
            "reported_gain_loss": "1200.00",
            "reported_short_gain_loss": "1200.00",
            "reported_long_gain_loss": "0.00",
            "totals_scope": "all_capital_assets",
            "filing_status": "Filed",
            "evidence_reference": "Synthetic IRS 2025 Record of Account",
        },
    )
    assert resp.status_code == 302
    assert "evidence_error" not in resp.headers.get("Location", "")

    alignment = get_tax_filing_alignment_summary(case)
    row_2025 = next(r for r in alignment["rows"] if r["year"] == 2025)
    assert row_2025["is_transcript_only"] is True
    assert row_2025["reported_proceeds"] is None
    assert row_2025["reported_cost_basis"] is None
    assert row_2025["reported_proceeds_display"] == "Not on transcript — retrieve Form 8949"
    assert row_2025["reported_cost_basis_display"] == "Not on transcript — retrieve Form 8949"
    assert row_2025["difference_gain_loss"] == 2300.00
    assert row_2025["short_term_comparison"]["difference"] == -1200.00
    assert row_2025["long_term_comparison"]["difference"] == 3500.00
    assert any("Unclassified withdrawals (Sends) remain unconsumed in universal FIFO" in c for c in row_2025["discrepancy_clues"])

    # Visible on Expert Tax Evidence (open details), Stage 5 Results, and CPA_REVIEW_BRIEF.md
    tax_html = client.get("/tax_filing_review/?expert=1").get_data(as_text=True)
    assert "Not on transcript — retrieve Form 8949" in tax_html
    assert "Unclassified withdrawals (Sends) remain unconsumed in universal FIFO" in tax_html
    assert "discrepancy clues" in tax_html.lower()

    # Check Results with declared holdings & skipped price
    with client.session_transaction() as sess:
        sess["gainz_guided_sources_signature"] = guided_sources_signature(case)
        sess["gainz_skip_current_values"] = True
        sess["gainz_research_mode"] = True
    results_html = client.get("/results/?guided=1").get_data(as_text=True)
    assert "Unclassified withdrawals (Sends) remain unconsumed in universal FIFO" in results_html

    brief = cpa_review_brief(case, get_audit_readiness_summary(case))
    md = cpa_review_markdown(brief)
    assert "Unclassified withdrawals (Sends) remain unconsumed in universal FIFO" in md

    # 2. Guided totals POST with ST + LT only (blank total gain/loss, blank proceeds/basis)
    resp_t = client.post(
        "/tax_filing_review/guided/question",
        data={
            "guided": "1",
            "year": "2024",
            "question": "totals",
            "answer": "enter_totals",
            "reported_proceeds": "",
            "reported_cost_basis": "",
            "reported_gain_loss": "",
            "reported_short_gain_loss": "300.00",
            "reported_long_gain_loss": "200.00",
            "totals_scope": "all_capital_assets",
        },
    )
    assert resp_t.status_code == 302
    assert "question=payment" in resp_t.headers.get("Location", "")
    # Complete receipt step so guided values persist to tax_year_records
    client.post(
        "/tax_filing_review/guided/question",
        data={"guided": "1", "year": "2024", "question": "filing", "answer": "filed"},
    )
    # Re-enter totals after setting filing=filed, then payment, then receipt
    client.post(
        "/tax_filing_review/guided/question",
        data={
            "guided": "1",
            "year": "2024",
            "question": "totals",
            "answer": "enter_totals",
            "reported_proceeds": "",
            "reported_cost_basis": "",
            "reported_gain_loss": "",
            "reported_short_gain_loss": "300.00",
            "reported_long_gain_loss": "200.00",
            "totals_scope": "all_capital_assets",
        },
    )
    client.post(
        "/tax_filing_review/guided/question",
        data={"guided": "1", "year": "2024", "question": "payment", "answer": "no_separate_payment"},
    )
    client.post(
        "/tax_filing_review/guided/question",
        data={"guided": "1", "year": "2024", "question": "receipt", "answer": "complete"},
    )
    rec_2024 = case.get_tax_year_record(2024)
    assert rec_2024["reported_gain_loss"] == 500.00
    assert rec_2024["reported_short_gain_loss"] == 300.00
    assert rec_2024["reported_long_gain_loss"] == 200.00
    assert rec_2024["totals_scope"] == "all_capital_assets"


def test_p0_b_1099_da_rejects_box_label_1f_and_extracts_multiline_proceeds(tmp_path):
    da_pdf = tmp_path / "Synthetic_1099-DA_2025.pdf"
    synthetic_pdf(
        da_pdf,
        pages=[
            [
                "Form 1099-DA Digital Asset Proceeds From Broker Transactions",
                "Tax Year 2025",
                "Noncovered - basis is not reported to the IRS",
                "1f Proceeds 1g Cost or other basis",
                "$4,250.00",
            ]
        ],
    )
    review = get_pdf_totals_review({"evidence_path": str(da_pdf), "year": 2025, "evidence_type": "broker_form"})
    cand = review["candidate"]
    assert cand is not None
    assert cand["reported_proceeds"] == 4250.00
    assert cand["reported_cost_basis"] is None
    assert "noncovered" in review["note"].lower()


def test_p0_b_irs_transcript_read_only_extraction_and_multipage_schedule_d(tmp_path):
    # 1. Owner-locked synthetic IRS Record of Account PDF
    plain = tmp_path / "irs_plain.pdf"
    synthetic_pdf(
        plain,
        pages=[[
            "IRS Record of Account Transcript",
            "Tax Year 2024",
            "SHORT-TERM CAPITAL GAIN OR LOSS: $500.00",
            "LONG-TERM CAPITAL GAIN OR LOSS: $1,200.00",
            "ACCOUNT BALANCE: $0.00",
        ]],
    )
    reader = PdfReader(str(plain))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password="", owner_password="synthetic_owner_only")
    locked = tmp_path / "IRS_2024_Record_of_Account_Transcript.pdf"
    with locked.open("wb") as fh:
        writer.write(fh)

    review = get_pdf_totals_review({"evidence_path": str(locked), "year": 2024, "evidence_type": "account_transcript"})
    cand = review["candidate"]
    assert cand is not None
    assert cand["review_only"] is True
    assert cand["reported_short_gain_loss"] == 500.00
    assert cand["reported_long_gain_loss"] == 1200.00
    assert cand["reported_gain_loss"] == 1700.00
    assert cand["tax_paid"] is None
    assert any(clue["label"] == "Account balance" and clue["value"] == 0.0 for clue in review["transcript_clues"])

    # 2. 25-page filed return PDF inheriting page-1 tax year onto Schedule D on page 18
    pages_25 = [["Form 1040 U.S. Individual Income Tax Return", "2023"]] + [
        [f"Supplemental statement page {i}"] for i in range(2, 18)
    ] + [
        [
            "Schedule D (Form 1040) Capital Gains and Losses",
            "Total proceeds: $8,500.00",
            "Total cost basis: $6,000.00",
            "Total gain/loss: $2,500.00",
        ]
    ] + [[f"Trailing attachment page {i}"] for i in range(19, 26)]
    ret_pdf = tmp_path / "SyntheticReturn2023.pdf"
    synthetic_pdf(ret_pdf, pages=pages_25)
    ret_review = get_pdf_totals_review({"evidence_path": str(ret_pdf), "year": 2023, "evidence_type": "filed_return"})
    assert ret_review["candidate"] is not None
    assert ret_review["candidate"]["reported_proceeds"] == 8500.00
    assert ret_review["candidate"]["reported_cost_basis"] == 6000.00
    assert ret_review["candidate"]["reported_gain_loss"] == 2500.00
    assert any("Page 18:" in p for p in ret_review["candidate"]["field_provenance"]["reported_gain_loss"])


def test_p0_b_upload_local_copy_csv_simple_and_unicode_hyphen_split_st_lt(client):
    case = client.application.config["transactions"]

    # 1. Simple tax_year,proceeds,cost_basis,gain_loss,tax_paid via Upload Local Copy
    simple_csv = "tax_year,proceeds,cost_basis,gain_loss,tax_paid\n2024,5990.00,4010.00,1980.00,150.00\n"
    r1 = client.post(
        "/tax_filing_review/evidence",
        data={
            "evidence_type": "auto",
            "evidence_year": "",
            "evidence_file": (io.BytesIO(simple_csv.encode("utf-8")), "synthetic_filed_totals.csv"),
        },
        content_type="multipart/form-data",
    )
    assert r1.status_code == 302

    # 2. Multi-year split ST/LT with Unicode non-breaking hyphens (\u2011)
    nbh = "\u2011"
    split_csv = (
        f"Tax Year,Short{nbh}term Proceeds,Short{nbh}term Cost Basis,Short{nbh}term Gain,"
        f"Long{nbh}term Proceeds,Long{nbh}term Cost Basis,Long{nbh}term Gain\n"
        "2023,1200.00,1000.00,200.00,5000.00,3500.00,1500.00\n"
        "2024,2000.00,1500.00,500.00,1000.00,400.00,600.00\n"
    )
    r2 = client.post(
        "/tax_filing_review/evidence",
        data={
            "evidence_type": "auto",
            "evidence_year": "",
            "evidence_file": (io.BytesIO(split_csv.encode("utf-8")), "synthetic_crypto_taxes_paid.csv"),
        },
        content_type="multipart/form-data",
    )
    assert r2.status_code == 302

    suggestions = get_suggested_filed_totals(case)
    by_label_yr = {(s["source_label"], s["year"]): s for s in suggestions}

    simple_s = by_label_yr[("synthetic_filed_totals.csv", 2024)]
    assert simple_s["reported_proceeds"] == 5990.00
    assert simple_s["reported_cost_basis"] == 4010.00
    assert simple_s["reported_gain_loss"] == 1980.00
    assert simple_s["tax_paid"] is None

    split_2023 = by_label_yr[("synthetic_crypto_taxes_paid.csv", 2023)]
    assert split_2023["reported_proceeds"] == 6200.00
    assert split_2023["reported_cost_basis"] == 4500.00
    assert split_2023["reported_gain_loss"] == 1700.00
    assert split_2023["reported_short_gain_loss"] == 200.00
    assert split_2023["reported_long_gain_loss"] == 1500.00
    assert split_2023["tax_paid"] is None
    assert split_2023["summary_not_tax_paid_warning"] == "Filed-gain summary clue — not proof of tax paid"

    split_2024 = by_label_yr[("synthetic_crypto_taxes_paid.csv", 2024)]
    assert split_2024["reported_gain_loss"] == 1100.00


def test_p1_a_and_p1_b_clean_questions_only_for_cpas_and_stage2_routing(client, tmp_path):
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
    case.set_tax_evidence_record(year=2024, evidence_type="no_separate_payment", evidence_label="2024 payment confirmation")
    case.set_tax_evidence_record(year=2024, evidence_type="guided_year_complete", evidence_label="2024 guided review")

    with client.session_transaction() as sess:
        sess["gainz_guided_sources_signature"] = guided_sources_signature(case)
    client.post("/results/continue")

    # Export Q5 for clean Questions only has data-ready="1" and NO forced draft checkbox
    q5_html = client.get(
        "/export/?guided=1&question=generate&output_location=audit_packets&output_type=packet&packet_mode=questions_only"
    ).get_data(as_text=True)
    assert 'data-ready="1"' in q5_html
    assert 'id="draft_export_ack"' not in q5_html
    assert "Looks consistent so far — still have a CPA verify." in q5_html

    # Clean Questions only packet folder name has NO DRAFT
    q_dir = Path(
        AuditPacketService(tmp_path / "packets", tmp_path / "exports").create_packet(
            case, packet_mode="questions_only"
        )
    )
    assert q_dir.name.startswith("basistrace_audit_packet_QUESTIONS_")
    assert "DRAFT" not in q_dir.name
    q_readme = (q_dir / "README_FIRST.md").read_text(encoding="utf-8")
    assert "Consistent — CPA verification recommended" in q_readme

    # Clean SHAREABLE_BRIEF FOR_CPAS.md uses Verification Checklist For The CPA
    s_dir = Path(
        AuditPacketService(tmp_path / "packets", tmp_path / "exports").create_packet(
            case, packet_mode="shareable_brief"
        )
    )
    for_cpas = (s_dir / "FOR_CPAS.md").read_text(encoding="utf-8")
    assert "## Verification Checklist For The CPA" in for_cpas
    assert "missing acquisition-basis rows" not in for_cpas

    # Unknown-holdings WITH a missing-basis sale routes to Stage 3 with confirmation banner
    gap_case = empty_transactions()
    gap_case.transactions = [Sell("ETH", 1.0, datetime.datetime(2024, 5, 1), 3000.0, "synthetic.csv")]
    client.application.config["transactions"] = gap_case
    with client.session_transaction() as sess:
        sess["gainz_guided_sources_signature"] = guided_sources_signature(gap_case)
    scope_resp = client.post(
        "/holdings_accounting/review_scope",
        data={"target_year": "", "balance_cutoff": "", "unknown_balance": "1"},
    )
    assert scope_resp.status_code == 302
    assert "/export/review_queue?guided=1&holdings_unknown=1" in scope_resp.headers["Location"]
    queue_html = client.get(scope_resp.headers["Location"]).get_data(as_text=True)
    assert "Current holdings saved as unknown (not assumed zero)." in queue_html


def test_p2_a_cpa_attribution_footer_and_p2_b_wiki_donations_link(tmp_path):
    attribution = (
        "Generated offline with BasisTrace. If this packet was helpful and you want to know more, "
        "visit https://basistrace.app."
    )
    case = empty_transactions()
    buy = Buy("BTC", 0.1, datetime.datetime(2024, 1, 1), 40000.0, "synthetic.csv")
    sell = Sell("BTC", 0.1, datetime.datetime(2024, 6, 1), 50000.0, "synthetic.csv")
    sell.link_transaction(buy, 0.1)
    case.transactions = [buy, sell]

    for mode in ("shareable_brief", "full_archive"):
        p_dir = Path(
            AuditPacketService(tmp_path / f"packets_{mode}", tmp_path / f"exports_{mode}").create_packet(
                case, packet_mode=mode
            )
        )
        for doc in ("FOR_CPAS.md", "CPA_REVIEW_BRIEF.md", "README_FIRST.md"):
            text = (p_dir / doc).read_text(encoding="utf-8")
            assert attribution in text
            assert "utm_" not in text.lower()
        # Never inside Form 8949 CSVs, JSON/CSV manifests, or Excel workbook sheets
        for rel in p_dir.rglob("*"):
            if not rel.is_file():
                continue
            if rel.suffix.lower() in {".csv", ".json"}:
                assert "visit https://basistrace.app" not in rel.read_text(encoding="utf-8", errors="replace")
            elif rel.suffix.lower() == ".xlsx":
                wb = load_workbook(rel, read_only=True, data_only=True)
                try:
                    for ws in wb.worksheets:
                        for row in ws.iter_rows(values_only=True):
                            for val in row:
                                if isinstance(val, str):
                                    assert "visit https://basistrace.app" not in val
                finally:
                    wb.close()

    # Wiki Home links to /donations/ (no /#donate)
    wiki_dir = tmp_path / "wiki"
    subprocess.run(
        [sys.executable, "scripts/generate_wiki_home.py", "--output-dir", str(wiki_dir)],
        check=True,
        capture_output=True,
        text=True,
    )
    home_md = (wiki_dir / "Home.md").read_text(encoding="utf-8")
    assert "[Support BasisTrace](https://basistrace.app/donations/)" in home_md
    assert "/#donate" not in home_md
