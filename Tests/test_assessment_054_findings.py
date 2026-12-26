"""Regression tests for BasisTrace 0.2.54 assessment findings (synthetic data only)."""
import csv
import datetime
import io
import json
from pathlib import Path
import tempfile

from openpyxl import load_workbook
from werkzeug.datastructures import FileStorage

from Tests.test_cpa_review_brief import client  # noqa: F401
from Tests.test_import_and_exports import empty_transactions
from app.services.audit_packet_service import AuditPacketService
from app.services.cpa_review_service import cpa_review_brief, cpa_review_markdown
from app.services.folder_import_service import folder_review
from app.services.investigation_plan_service import build_investigation_plan
from app.services.packet_plan_service import reconciliation_work_order_rows, tax_evidence_packet_counts
from app.services.synthetic_fixture_service import build_synthetic_fixture
from app.services.tax_evidence_service import get_tax_evidence_inventory_summary
from transaction import Buy, Receive, Sell, Send
from utils import get_audit_readiness_summary, get_current_holdings_lots, get_tax_filing_alignment_summary


def _make_coinbase_standard_csv(rows):
    header = "Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Spot Price at Transaction,Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes\n"
    return (header + "".join(rows)).encode("utf-8")


def _file_storage(name, payload):
    return FileStorage(stream=io.BytesIO(payload), filename=name, content_type="text/csv")


def test_2a_folder_overlap_parity_existing_source_and_order_independence(tmp_path):
    # Synthetic overlapping Coinbase exports A (primary, 3 rows) and B (alternate, 2 overlapping rows)
    rows_a = [
        "2024-01-10T10:00:00Z,Buy,BTC,0.10,USD,40000.00,4000.00,4010.00,10.00,Buy 1\n",
        "2024-01-11T10:00:00Z,Buy,BTC,0.10,USD,40000.00,4000.00,4010.00,10.00,Distinct same-amount buy\n",
        "2024-03-01T12:00:00Z,Send,BTC,0.05,USD,50000.00,2500.00,2500.00,0.00,Send\n",
    ]
    rows_b = [
        "2024-01-10T10:00:00Z,Buy,BTC,0.10,USD,40000.00,4000.00,4010.00,10.00,Alt export row 1\n",
        "2024-02-01T12:00:00Z,Buy,BTC,0.02,USD,45000.00,900.00,905.00,5.00,Alt export row 2\n",
    ]
    rows_later = [
        "2025-01-15T10:00:00Z,Buy,BTC,0.01,USD,90000.00,900.00,905.00,5.00,Non-overlapping later export\n",
    ]
    data_a = _make_coinbase_standard_csv(rows_a)
    data_b = _make_coinbase_standard_csv(rows_b)
    data_later = _make_coinbase_standard_csv(rows_later)

    # Order 1: A + B together -> only one Ready
    case1 = empty_transactions()
    res_ab = folder_review(
        [_file_storage("cb_a.csv", data_a), _file_storage("cb_b.csv", data_b)],
        [],
        case1,
        str(tmp_path / "u1"),
        "secret",
    )
    assert [f["status"] == "Ready" for f in res_ab["files"]].count(True) == 1

    # Order 2: B + A together -> identical winner (cb_a wins by span/rows regardless of upload order)
    case2 = empty_transactions()
    res_ba = folder_review(
        [_file_storage("cb_b.csv", data_b), _file_storage("cb_a.csv", data_a)],
        [],
        case2,
        str(tmp_path / "u2"),
        "secret",
    )
    statuses_ba = {name: f["status"] for name, f in zip(("cb_b.csv", "cb_a.csv"), res_ba["files"])}
    assert statuses_ba["cb_a.csv"] == "Ready"
    assert "Possible overlap" in statuses_ba["cb_b.csv"]

    # Commit A first, then preview A + B again (byte-identical A excluded, B MUST still be blocked!)
    tokens_a = [res_ba["files"][1]["token"]]
    case_seq = empty_transactions()
    prev_a = folder_review([_file_storage("cb_a.csv", data_a)], [], case_seq, str(tmp_path / "u3"), "secret")
    folder_review(
        [_file_storage("cb_a.csv", data_a)],
        [prev_a["files"][0]["token"]],
        case_seq,
        str(tmp_path / "u3"),
        "secret",
    )
    assert tokens_a
    rev_before = case_seq.revision_num

    # Preview renamed A + B + later non-overlapping export
    mixed = folder_review(
        [
            _file_storage("cb_a_renamed.csv", data_a),
            _file_storage("cb_b.csv", data_b),
            _file_storage("cb_2025_later.csv", data_later),
        ],
        [],
        case_seq,
        str(tmp_path / "u3"),
        "secret",
    )
    assert mixed["files"][0]["status"] == "Already imported in this case"
    assert "Possible overlap with existing" in mixed["files"][1]["status"]
    assert "token" not in mixed["files"][1]
    assert mixed["files"][1]["source_rows"] == 2
    assert mixed["files"][1]["outgoing"] == 0
    assert mixed["files"][1]["incoming"] == 0
    assert mixed["files"][2]["status"] == "Ready"
    # Cancel (no tokens committed) leaves revision unchanged
    assert case_seq.revision_num == rev_before


def test_2a_disjoint_asset_same_provider_not_blocked_and_overlap_keeps_row_counts(tmp_path):
    cb_bch = _make_coinbase_standard_csv([
        "2021-03-15T12:00:00Z,Buy,BCH,0.20,USD,125.00,25.00,25.50,0.50,Synthetic BCH buy\n",
        "2024-02-01T12:00:00Z,Sell,BCH,0.50,USD,1000.00,500.00,495.00,5.00,Synthetic BCH sell\n",
    ])
    cb_xrp_raw = (
        "Timestamp,Transaction Type,Transaction ID,Asset Acquired,"
        "Quantity Acquired (Bought; Received; etc),Cost Basis (incl. fees and/or spread) (USD),"
        "Asset Disposed (Sold; Sent; etc),Quantity Disposed,Proceeds (excl. fees and/or spread) (USD),Notes\n"
        "2023-12-01 09:59:56 UTC,Send,syn-xrp-out,,,,XRP,2.25,12.34,Synthetic XRP send\n"
    ).encode("utf-8")
    cb_bch_alt = _make_coinbase_standard_csv([
        "2023-06-01T12:00:00Z,Buy,BCH,0.10,USD,150.00,15.00,15.25,0.25,Overlapping BCH export\n",
    ])

    # Existing BCH span (2021-2024) must NOT block disjoint XRP raw Send (2023-12-01)
    case = empty_transactions()
    prev = folder_review([_file_storage("coinbase_bch.csv", cb_bch)], [], case, str(tmp_path / "u1"), "secret")
    folder_review(
        [_file_storage("coinbase_bch.csv", cb_bch)],
        [prev["files"][0]["token"]],
        case,
        str(tmp_path / "u1"),
        "secret",
    )
    res_existing = folder_review(
        [_file_storage("coinbase_xrp.csv", cb_xrp_raw), _file_storage("coinbase_bch_alt.csv", cb_bch_alt)],
        [],
        case,
        str(tmp_path / "u1"),
        "secret",
    )
    xrp_item, bch_alt_item = res_existing["files"]
    assert xrp_item["status"] == "Ready"
    assert "token" in xrp_item
    assert (xrp_item["source_rows"], xrp_item["outgoing"], xrp_item["incoming"]) == (1, 1, 0)
    assert "Possible overlap with existing" in bch_alt_item["status"]
    assert "token" not in bch_alt_item
    assert (bch_alt_item["source_rows"], bch_alt_item["outgoing"], bch_alt_item["incoming"]) == (1, 0, 0)

    # In-batch parity: BCH + XRP raw stays Ready for both; overlapping BCH keeps row counts
    case_batch = empty_transactions()
    res_batch = folder_review(
        [
            _file_storage("coinbase_bch.csv", cb_bch),
            _file_storage("coinbase_xrp.csv", cb_xrp_raw),
            _file_storage("coinbase_bch_alt.csv", cb_bch_alt),
        ],
        [],
        case_batch,
        str(tmp_path / "u2"),
        "secret",
    )
    bch_b, xrp_b, bch_alt_b = res_batch["files"]
    assert bch_b["status"] == "Ready"
    assert xrp_b["status"] == "Ready"
    assert (xrp_b["source_rows"], xrp_b["outgoing"], xrp_b["incoming"]) == (1, 1, 0)
    assert "Possible overlap" in bch_alt_b["status"]
    assert (bch_alt_b["source_rows"], bch_alt_b["outgoing"], bch_alt_b["incoming"]) == (1, 0, 0)


def test_2a_legacy_workpaper_csv_routed_as_evidence(tmp_path):
    case = empty_transactions()
    workpaper = (
        "Year,Short-term Gain,Long-term Gain,Realized Total,Cost Basis Notes\n"
        "2019,100.00,200.00,300.00,Prior worksheet\n"
    ).encode("utf-8")
    res = folder_review([_file_storage("Cost Basis Workpaper 2019.csv", workpaper)], [], case, str(tmp_path), "secret")
    assert "prior calculation" in res["files"][0]["status"].lower()
    assert res["files"][0]["route_to"] == "tax_evidence"
    assert "token" not in res["files"][0]


def test_2b_quick_unknown_works_without_radio_and_ignores_conflicting_choice(client):
    transactions = client.application.config["transactions"]
    sell = Sell("BCH", 0.5, datetime.datetime(2024, 6, 1, 12, 0), 1000.0, "demo_bch.csv")
    transactions.transactions = [sell]
    transactions.set_holdings("BCH", 0)
    readiness = get_audit_readiness_summary(transactions)
    rows = reconciliation_work_order_rows(readiness, transactions)
    target = next(r for r in rows if r["blocker_type"] == "Missing acquisition basis")

    # 1. Submit quick_unknown with NO decision radio selected
    save_calls = []
    orig_save = transactions.save

    def _counting_save(*args, **kwargs):
        save_calls.append((args, kwargs))
        return orig_save(*args, **kwargs)

    transactions.save = _counting_save
    resp = client.post(
        "/export/review_queue/save",
        data={
            "guided": "1",
            "item_id": target["item_id"],
            "workflow_action": "quick_unknown",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "saved=1" in resp.headers["Location"]
    assert len(save_calls) == 1
    assert transactions.get_work_order_review(target["item_id"])["decision"] == "needs_research"

    # 2. Submit quick_unknown with a CONFLICTING decision radio -> MUST still force needs_research
    resp2 = client.post(
        "/export/review_queue/save",
        data={
            "guided": "1",
            "item_id": target["item_id"],
            "decision": "resolved",
            "workflow_action": "quick_unknown",
        },
        follow_redirects=False,
    )
    assert resp2.status_code == 302
    assert "saved=1" in resp2.headers["Location"]
    assert transactions.get_work_order_review(target["item_id"])["decision"] == "needs_research"

    # 3. Normal configure without decision shows explicit 400 error
    resp3 = client.post(
        "/export/review_queue/save",
        data={
            "guided": "1",
            "item_id": target["item_id"],
            "workflow_action": "configure",
        },
        follow_redirects=False,
    )
    assert resp3.status_code == 400
    assert "Choose an outcome" in resp3.get_data(as_text=True)


def test_2c_2d_2e_partial_subtotals_movement_years_and_lot_provenance(tmp_path):
    transactions = empty_transactions()
    buy = Buy("BCH", 0.2, datetime.datetime(2023, 1, 10, 12, 0), 127.50, "demo_cb.csv")
    sell = Sell("BCH", 0.5, datetime.datetime(2024, 6, 10, 12, 0), 990.00, "demo_cb.csv")
    sell.link_transaction(buy, 0.2)
    # Movement-only year: 2016 Send (no sale)
    old_send = Send(
        symbol="BTC",
        quantity=0.05,
        time_stamp=datetime.datetime(2016, 12, 31, 23, 59, tzinfo=datetime.timezone.utc),
        usd_spot=0.0,
        source="old_wallet.csv",
    )
    # Unconfirmed incoming receive with quoted spot price (MUST keep known cost blank, NOT 0.00!)
    recv = Receive(
        symbol="BTC",
        quantity=0.25,
        time_stamp=datetime.datetime(2024, 2, 1, 10, 0),
        usd_spot=42000.0,
        source="ledger.csv",
    )
    transactions.transactions = [old_send, buy, sell, recv]
    transactions.import_warnings = [
        "File: old_wallet.csv | Row: 1 | Date: 2016-12-31T23:59:00Z | Type: Send | Asset: BTC | Quantity: 0.05 | Concern: Check destination"
    ]
    transactions.set_tax_year_record(
        2024,
        reported_proceeds=500.0,
        reported_cost_basis=50.0,
        reported_gain_loss=450.0,
        filing_status="Filed",
    )

    # 2C: Partial subtotal qualifier in inventory + alignment suppression
    alignment = get_tax_filing_alignment_summary(transactions)
    row_2024_align = next(r for r in alignment["rows"] if r["year"] == 2024)
    assert row_2024_align["status"] == "Needs basis review"
    assert "Partial calculation only" in row_2024_align["scope_warning"]
    assert row_2024_align["difference_gain_loss"] is None

    inventory = get_tax_evidence_inventory_summary(transactions, alignment)
    by_year = {r["year"]: r for r in inventory["rows"]}
    assert by_year[2024]["is_partial_support"] is True
    assert "Supported portion only: 0.2 of 0.5 BCH" in by_year[2024]["calculated_totals"]
    assert "Excluded: 0.3 BCH" in by_year[2024]["calculated_totals"]
    assert "supported-portion totals only" in by_year[2024]["what_basistrace_found"]

    # 2D: Movement-only 2016 year is included & work order has no blank year for dated warning
    assert 2016 in by_year
    assert by_year[2016]["movements_only"] is True
    assert by_year[2016]["status"] == "Activity to check; no supported sale identified"

    readiness = get_audit_readiness_summary(transactions)
    wo_rows = reconciliation_work_order_rows(readiness, transactions)
    for row in wo_rows:
        if row["blocker_type"] in {"Import warning decision", "Reviewed import warning blocker"} and row.get("date"):
            assert row["year"] == "2016"

    # 2E: Lot provenance separates modeled ledger inventory and blanks unknown receive basis
    lots = get_current_holdings_lots(transactions, "BTC")
    recv_lot = next(l for l in lots if l["type"] == "receive")
    assert recv_lot["holdings_scope"] == "modeled_ledger_inventory"
    assert recv_lot["unknown_cost_basis"] is True
    assert recv_lot["known_acquisition_cost_usd"] == ""
    assert recv_lot["observed_transfer_value_usd"] == "10500.00"

    # Verify exported current_holdings_lots.csv blanks basis on unconfirmed receive
    packet_dir = Path(AuditPacketService(str(tmp_path / "pkts"), str(tmp_path / "exports")).create_packet(transactions))
    with (packet_dir / "01_reports" / "current_holdings_lots.csv").open(newline="", encoding="utf-8") as fh:
        csv_lots = list(csv.DictReader(fh))
    csv_recv = next(r for r in csv_lots if r["type"] == "receive")
    assert csv_recv["estimated_basis"] == ""
    assert csv_recv["original_basis"] == ""
    assert csv_recv["unknown_cost_basis"] == "true"

    # 3.1: Excel opens on Packet Status & worksheets carry DRAFT header
    [xlsx] = list((packet_dir / "01_reports").glob("*.xlsx"))
    wb = load_workbook(xlsx)
    assert wb.active.title == "Packet Status"
    assert "DRAFT" in (wb.active.oddHeader.center.text or "")
    wb.close()

    with (packet_dir / "01_reports" / "form_8949_totals.csv").open(newline="", encoding="utf-8") as fh:
        f8949_totals = list(csv.DictReader(fh))
    assert f8949_totals[0]["packet_status"] == "DRAFT"
    assert "scope_qualification" in f8949_totals[0]


def test_3_2_shareable_brief_omits_source_copies_and_local_paths(tmp_path):
    sentinel = "SentinelUserXYZ"
    fake_source_dir = tmp_path / "Users" / sentinel / "tax_csvs"
    fake_source_dir.mkdir(parents=True)
    fake_csv = fake_source_dir / "synthetic_source.csv"
    fake_csv.write_text("Date,Type,Asset,Quantity\n2024-01-01,Buy,BTC,0.1\n", encoding="utf-8")

    transactions = empty_transactions()
    transactions.transactions = [
        Buy("BTC", 0.1, datetime.datetime(2024, 1, 1, 10, 0), 4000.0, str(fake_csv)),
        Sell("BTC", 0.1, datetime.datetime(2024, 2, 1, 10, 0), 4500.0, str(fake_csv)),
    ]
    packet_dir = Path(
        AuditPacketService(str(tmp_path / "pkts"), str(tmp_path / "exports")).create_packet(
            transactions,
            packet_mode="shareable_brief",
            include_source_copies=False,
        )
    )
    assert "SHAREABLE" in packet_dir.name
    # Raw CSV copy must NOT be inside 02_source_files/
    assert not list((packet_dir / "02_source_files").glob("*.csv"))
    # Sentinel user profile path must NOT appear in any text/structured output
    for path in packet_dir.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".md", ".txt", ".csv", ".json"}:
            assert sentinel not in path.read_text(encoding="utf-8"), f"Found sentinel in {path.name}"


def test_3_3_internal_review_scope_not_counted_as_supporting_document():
    transactions = empty_transactions()
    transactions.set_tax_evidence_record(
        year=2024,
        evidence_type="review_scope",
        evidence_label="Review year and balance cutoff",
    )
    counts = tax_evidence_packet_counts(transactions)
    assert counts["supporting_documents"] == 0
    assert counts["reference_only"] == 0
    assert counts["review_settings_count"] == 1
    inv = get_tax_evidence_inventory_summary(transactions)
    assert inv["metrics"]["evidence_items"] == 0
    assert inv["metrics"]["review_settings_count"] == 1


def test_1_and_3_4_investigation_plan_and_concise_brief():
    transactions = empty_transactions()
    send = Send(
        symbol="BTC",
        quantity=0.04,
        time_stamp=datetime.datetime(2024, 5, 4, 10, 0),
        usd_spot=2500.0,
        source="cashapp_sample.csv",
    )
    recv = Receive(
        symbol="BTC",
        quantity=0.04,
        time_stamp=datetime.datetime(2024, 5, 4, 10, 2),
        usd_spot=2500.0,
        source="ledger_sample.csv",
    )
    transactions.transactions = [send, recv]
    warning_rows = [
        {
            "raw": "cashapp_sample.csv row 2: send BTC 0.04",
            "source": "cashapp_sample.csv",
            "source_alias": "File 1",
            "row": 2,
            "row_type": "Send",
            "raw_row_type": "Bitcoin Withdrawal",
            "asset": "BTC",
            "quantity": "0.04",
            "event_day": "2024-05-04",
            "row_date": "2024-05-04T10:00:00Z",
            "transfer_match": {
                "match_found": True,
                "source": "ledger_sample.csv",
                "source_row": 7,
                "asset": "BTC",
                "quantity": "0.04",
                "date": "2024-05-04T10:02:00Z",
                "window_days": 7,
                "candidate_count": 1,
            },
        }
    ]
    for idx in range(30):
        warning_rows.append({
            "raw": f"coinbase_sample.csv row {idx + 2}: staking ETH 0.001",
            "source": "coinbase_sample.csv",
            "source_alias": "File 2",
            "row": idx + 2,
            "row_type": "Receive",
            "raw_row_type": "Staking Income",
            "asset": "ETH",
            "quantity": "0.001",
            "event_day": f"2024-06-{(idx % 28) + 1:02d}",
            "row_date": f"2024-06-{(idx % 28) + 1:02d}T10:00:00Z",
        })
    for idx in range(24):
        warning_rows.append({
            "raw": f"coinbase_sample.csv row {idx + 40}: send BTC 0.01",
            "source": "coinbase_sample.csv",
            "source_alias": "File 2",
            "row": idx + 40,
            "row_type": "Send",
            "raw_row_type": "Send",
            "asset": "BTC",
            "quantity": "0.01",
            "event_day": f"2019-03-{(idx % 28) + 1:02d}",
            "row_date": f"2019-03-{(idx % 28) + 1:02d}T10:00:00Z",
        })
    transactions.import_warnings = [row["raw"] for row in warning_rows]
    data_summary = {
        "sources": [
            {"alias": "File 1", "source": "cashapp_sample.csv", "first_day": "2024-01-01", "last_day": "2024-12-31", "rows": 1},
            {"alias": "File 2", "source": "coinbase_sample.csv", "first_day": "2019-01-01", "last_day": "2024-12-31", "rows": 54},
            {"alias": "File 3", "source": "ledger_sample.csv", "first_day": "2024-01-01", "last_day": "2024-12-31", "rows": 1},
        ],
        "import_warning_rows": warning_rows,
        "input_reliability_failure_count": 0,
    }

    plan = build_investigation_plan(transactions, data_summary)
    assert len(plan["recommended"]) <= 3
    assert plan["reconciled_counts"]["open_questions_total"] == 55
    assert plan["reconciled_counts"]["needs_answer"] == 55
    assert any(g["kind"] == "candidate_transfer_pair" for g in plan["recommended"])
    assert any("Staking Income" in g["title"] for g in plan["recommended"])

    readiness = get_audit_readiness_summary(transactions)
    brief = cpa_review_brief(transactions, readiness)
    md = cpa_review_markdown(brief)
    assert "## Top Grouped Investigations (One-Page Triage)" in md
    assert len(md.splitlines()) < 100


def test_4_4_synthetic_fixture_preserves_coinbase_raw_headers():
    raw_csv = (
        "ID,Timestamp,Transaction Type,Asset,Quantity Transacted,Spot Price Currency,Spot Price at Transaction,Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes\n"
        "TX1,2024-01-15T10:00:00Z,Buy,BTC,0.10000000,USD,40000.00,4000.00,4010.00,10.00,Secret note\n"
        "TX2,2024-01-20T12:00:00Z,Send,BTC,0.05000000,USD,42000.00,2100.00,2100.00,0.00,Private wallet\n"
    ).encode("utf-8")
    result = build_synthetic_fixture(raw_csv)
    assert result["ok"] is True
    assert "Column_" not in result["csv_text"]
    assert "Secret note" not in result["csv_text"]
    assert "TX1" not in result["csv_text"]
    assert result["reproduction_verified"] is True
    assert result["detected_parser"] in {"coinbase", "coinbase_raw"}

    coinbase_raw_csv = (
        "Date & time,Transaction Type,Asset Acquired,Quantity Acquired,Asset Disposed,Quantity Disposed,Proceeds (USD),Cost Basis (USD),Fees (USD),Notes\n"
        "2024-01-15T10:00:00Z,Buy,BTC,0.10000000,,,0.00,4000.00,10.00,Secret note\n"
        "2024-01-20T12:00:00Z,Send,,,BTC,0.05000000,2100.00,0.00,0.00,Private wallet\n"
    ).encode("utf-8")
    raw_result = build_synthetic_fixture(coinbase_raw_csv)
    assert raw_result["ok"] is True
    assert "Column_" not in raw_result["csv_text"]
    assert "Secret note" not in raw_result["csv_text"]
