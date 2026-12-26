import datetime
import io
import subprocess
import sys
import time
from pathlib import Path

from openpyxl import Workbook
from werkzeug.datastructures import FileStorage

from Tests.test_import_and_exports import empty_transactions
from app.import_transactions.routes import _data_source_summary
from app.services.folder_import_service import folder_review
from app.services.import_warning_service import import_warning_review_rows
from scripts.synthetic_evidence_pdf import synthetic_pdf
from transaction import Receive, Send

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_xlsx_bytes(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def test_data_source_summary_caching_and_sequential_alias_order():
    data = empty_transactions()
    # Add sources with later timestamps first to verify sequential File 1..N ordering
    t1 = Receive("BTC", 0.1, datetime.datetime(2024, 5, 1, 10, 0), "alpha.csv", 0.0)
    t1.source_row = 2
    t2 = Send("BTC", 0.05, datetime.datetime(2023, 3, 1, 10, 0), 0.0, "beta.csv")
    t2.source_row = 2
    t3 = Receive("BTC", 0.05, datetime.datetime(2023, 3, 1, 10, 5), "gamma.csv", 0.0)
    t3.source_row = 2
    t4 = Send("BTC", 0.02, datetime.datetime(2022, 1, 1, 10, 0), 0.0, "delta.csv")
    t4.source_row = 2
    data.transactions = [t1, t2, t3, t4]
    data.import_warnings = [
        "Imported row 2 from alpha.csv with $0 USD spot price.",
        "Imported row 2 from beta.csv with $0 USD spot price.",
    ]

    first = _data_source_summary(data)
    second = _data_source_summary(data)
    assert second is first
    aliases = [s["alias"] for s in first["sources"]]
    assert aliases == [f"File {i}" for i in range(1, len(aliases) + 1)]

    # Mutating warning list invalidates cache cleanly
    data.import_warnings.append("Imported row 2 from gamma.csv with $0 USD spot price.")
    third = _data_source_summary(data)
    assert third is not first


def test_import_warning_matching_is_fast_on_large_synthetic_dataset():
    data = empty_transactions()
    txs = []
    warnings = []
    base = datetime.datetime(2024, 1, 1, 12, 0, 0)
    for i in range(1, 751):
        s = Send("BTC", 0.01, base + datetime.timedelta(hours=i), 0.0, "wallet_a.csv")
        s.source_row = i
        r = Receive("BTC", 0.01, base + datetime.timedelta(hours=i, minutes=5), "wallet_b.csv", 0.0)
        r.source_row = i
        txs.extend((s, r))
        if i <= 250:
            warnings.append(f"Imported row {i} from wallet_a.csv with $0 USD spot price.")
    data.transactions = txs
    data.import_warnings = warnings

    start = time.perf_counter()
    rows = import_warning_review_rows(warnings, transactions=data)
    elapsed = time.perf_counter() - start
    assert len(rows) == 250
    assert rows[0]["transfer_match"]["match_found"] is True
    assert elapsed < 3.0


def test_folder_review_classifies_non_csv_files_read_only_without_retaining(tmp_path):
    pdf_path = tmp_path / "broker_1099k.pdf"
    synthetic_pdf(pdf_path, ["Form 1099-K", "Tax Year 2024", "Synthetic broker summary"])
    pdf_bytes = pdf_path.read_bytes()

    xlsx_summary = _make_xlsx_bytes(
        ["Tax Year", "Short-term Proceeds", "Long-term Proceeds"],
        [[2024, 5000.0, 2000.0]],
    )
    xlsx_tx = _make_xlsx_bytes(
        ["Date", "Type", "Asset", "Quantity", "Price"],
        [["2024-01-01", "Buy", "BTC", 0.1, 40000]],
    )
    coinbase_csv = (
        b"Timestamp,Transaction Type,Transaction ID,Asset Acquired,Quantity Acquired (Bought; Received; etc),"
        b"Cost Basis (incl. fees and/or spread) (USD),Asset Disposed (Sold; Sent; etc),Quantity Disposed,"
        b"Proceeds (excl. fees and/or spread) (USD),Notes\n"
        b"2024-02-01 12:00:00 UTC,Buy,syn-1,BTC,0.01,500,,,,Synthetic buy\n"
    )
    uploads_dir = tmp_path / "uploads"
    case = empty_transactions()

    def make_batch():
        return [
            FileStorage(stream=io.BytesIO(coinbase_csv), filename="coinbase_2024.csv"),
            FileStorage(stream=io.BytesIO(pdf_bytes), filename="broker_1099k.pdf"),
            FileStorage(stream=io.BytesIO(xlsx_summary), filename="annual_summary.xlsx"),
            FileStorage(stream=io.BytesIO(xlsx_tx), filename="exchange_copy.xlsx"),
            FileStorage(stream=io.BytesIO(b"\xff\xd8\xff\xe0synthetic-jpg"), filename="deposits.JPG"),
        ]

    preview = folder_review(make_batch(), [], case, uploads_dir, "test-secret")
    statuses = [f["status"] for f in preview["files"]]
    assert statuses[0] == "Ready"
    assert "token" in preview["files"][0]
    assert "Tax document" in statuses[1]
    assert "token" not in preview["files"][1]
    assert preview["files"][1]["route_to"] == "tax_evidence"
    assert "Tax document" in statuses[2]
    assert "token" not in preview["files"][2]
    assert "Spreadsheet (.xlsx)" in statuses[3]
    assert "token" not in preview["files"][3]
    assert "Image evidence" in statuses[4]
    assert "token" not in preview["files"][4]
    assert not uploads_dir.exists()

    # Confirm step succeeds with only the Ready CSV token while non-CSVs remain unretained
    saved = folder_review(make_batch(), [preview["files"][0]["token"]], case, uploads_dir, "test-secret")
    assert saved["imported_count"] == 1
    retained = [p.name for p in uploads_dir.iterdir()]
    assert len(retained) == 1
    assert retained[0].endswith(".csv")


def test_validate_release_version_accepts_pilot_tag():
    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    result = subprocess.run(
        [sys.executable, "scripts/validate_release_version.py", "--expected-tag", f"pilot-v{version}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
