"""Regression tests for BasisTrace 0.2.55 disclosure modes, single-truth manifests, and triage order."""
import csv
import datetime
import hashlib
import json
from pathlib import Path
import re

from Tests.test_cpa_review_brief import client  # noqa: F401
from Tests.test_import_and_exports import empty_transactions
from app.services.audit_packet_service import AuditPacketService
from app.services.packet_plan_service import get_packet_preview
from transaction import Receive, Sell, Send
from utils import get_audit_readiness_summary


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().lower()


def _verify_sums(packet_dir):
    sums_path = packet_dir / "03_manifests" / "SHA256SUMS.txt"
    declared = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        digest, rel = line.split("  ", 1)
        declared[rel] = digest.lower()
    actual = {
        p.relative_to(packet_dir).as_posix(): _sha256(p)
        for p in packet_dir.rglob("*")
        if p.is_file() and p != sums_path
    }
    assert actual and actual == declared


def _seed_sentinel_case(tmp_path):
    src = tmp_path / "sentinel_exchange_2024.csv"
    src.write_text(
        "Timestamp,Transaction Type,Asset,Quantity,Notes,ID\n"
        "2024-03-01T10:00:00Z,Staking Reward,ATOM,1.5,SENTINEL-NOTE-PRIVATE,SENTINEL-TX-998877\n",
        encoding="utf-8",
    )
    case = empty_transactions()
    reward = Receive(
        symbol="ATOM",
        quantity=1.5,
        time_stamp=datetime.datetime(2024, 3, 1, 10, 0, tzinfo=datetime.timezone.utc),
        usd_spot=10.0,
        source=str(src),
    )
    reward.source_row = 2
    reward.source_transaction_id = "SENTINEL-TX-998877"
    reward.source_event_type = "Staking Reward"
    reward.notes = "SENTINEL-NOTE-PRIVATE"

    send = Send(
        symbol="BTC",
        quantity=0.05,
        time_stamp=datetime.datetime(2024, 4, 1, 10, 0, tzinfo=datetime.timezone.utc),
        usd_spot=0.0,
        source=str(src),
    )
    send.source_row = 3
    send.source_transaction_id = "SENTINEL-SEND-112233"
    send.notes = "SENTINEL-NOTE-PRIVATE"

    sell = Sell("ETH", 0.4, datetime.datetime(2024, 6, 1, 12, 0), 1200.0, str(src))
    sell.source_row = 4
    sell.source_transaction_id = "SENTINEL-SELL-445566"

    case.transactions = [reward, send, sell]
    case.import_warnings = [
        f"File: {src} | Row: 2 | Date: 2024-03-01T10:00:00Z | Type: Staking Reward | Asset: ATOM | Quantity: 1.5 | Concern: Review reward statement",
        f"File: {src} | Row: 3 | Date: 2024-04-01T10:00:00Z | Type: Send | Asset: BTC | Quantity: 0.05 | Concern: Check transfer destination",
    ]
    return case, src


def test_consecutive_three_modes_from_same_revision_and_zero_sentinel_leaks(tmp_path):
    case, src = _seed_sentinel_case(tmp_path)
    readiness = get_audit_readiness_summary(case)
    svc = AuditPacketService(str(tmp_path / "packets"), str(tmp_path / "exports"))

    # 1. Questions only: zero sentinel leaks across every file in the packet
    q_preview = get_packet_preview(case, readiness, str(tmp_path / "packets"), packet_mode="questions_only")
    assert q_preview["copied_files_count"] == 0
    assert q_preview["audience"] == "Questions only"
    assert "Questions only" in q_preview["questions_text"]

    q_packet = Path(
        svc.create_packet(
            case,
            packet_mode="questions_only",
            expected_inventory=q_preview["delivery_inventory"],
        )
    )
    _verify_sums(q_packet)
    assert not (q_packet / "01_reports").exists()
    assert not (q_packet / "02_source_files").exists()
    sentinels = ("SENTINEL-TX-998877", "SENTINEL-NOTE-PRIVATE", "sentinel_exchange_2024.csv", "ATOM", str(tmp_path))
    for path in q_packet.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            for sentinel in sentinels:
                assert sentinel not in text, f"Questions-only leaked {sentinel} in {path.name}"

    # 2. Detailed CPA workpapers (shareable_brief): no copied CSVs, no false COPIED claims, triage before year appendix
    s_preview = get_packet_preview(case, readiness, str(tmp_path / "packets"), packet_mode="shareable_brief")
    assert s_preview["copied_files_count"] == 0
    s_packet = Path(
        svc.create_packet(
            case,
            packet_mode="shareable_brief",
            expected_inventory=s_preview["delivery_inventory"],
        )
    )
    _verify_sums(s_packet)
    assert not list((s_packet / "02_source_files").rglob("*.csv"))
    readme = (s_packet / "README_FIRST.md").read_text(encoding="utf-8")
    brief_md = (s_packet / "CPA_REVIEW_BRIEF.md").read_text(encoding="utf-8")
    handoff_md = (s_packet / "CPA_HANDOFF.md").read_text(encoding="utf-8")
    assert "[COPIED" not in readme
    assert "delivery: COPIED" not in brief_md
    assert "were excluded from `02_source_files/`" in handoff_md
    assert brief_md.index("## Top Grouped Investigations (One-Page Triage)") < brief_md.index("## Year-By-Year Review")
    assert "CSV columns or transaction types may need mapping" not in brief_md
    stored_brief = json.loads((s_packet / "03_manifests" / "cpa_review_brief.json").read_text(encoding="utf-8"))
    assert stored_brief == s_preview["cpa_review_brief"]

    # 3. Full local archive from the exact same revision: original CSV copied with matching SHA-256
    f_preview = get_packet_preview(case, readiness, str(tmp_path / "packets"), packet_mode="full_archive")
    assert f_preview["copied_files_count"] == 1
    f_packet = Path(
        svc.create_packet(
            case,
            packet_mode="full_archive",
            expected_inventory=f_preview["delivery_inventory"],
        )
    )
    _verify_sums(f_packet)
    copied_csv = f_packet / "02_source_files" / src.name
    assert copied_csv.is_file()
    assert _sha256(copied_csv) == _sha256(src)
    with (f_packet / "03_manifests" / "evidence_manifest.csv").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    copied_rows = [r for r in rows if r["status"] == "COPIED"]
    assert len(copied_rows) == 1
    assert (f_packet / copied_rows[0]["packet_relative_path"]).is_file()


def test_guided_export_selects_audience_before_preview_and_rejects_stale_preview(client, tmp_path):
    case, src = _seed_sentinel_case(tmp_path)
    client.application.config["transactions"] = case
    client.application.config["AUDIT_PACKET_FOLDER"] = str(tmp_path / "out_packets")

    # Stage indicator uses "Available for research" once sources are imported (before entering research mode)
    with client.session_transaction() as state:
        state.pop("gainz_research_mode", None)
    imp_html = client.get("/import_transactions/?guided=1").text
    assert "Available for research" in imp_html
    with client.session_transaction() as state:
        state["gainz_research_mode"] = True

    # Step 3 (type) offers all 3 modes with questions_only default in guided flow
    type_html = client.get("/export/?guided=1&question=type&draft=1&output_location=audit_packets").text
    assert 'id="packet_mode_questions"' in type_html
    assert 'value="questions_only" checked' in type_html
    assert "Detailed CPA workpapers" in type_html
    assert "Full local archive" in type_html

    # Step 4 (contents) previews exact questions_only text
    q_contents = client.get(
        "/export/?guided=1&question=contents&draft=1&output_location=audit_packets&output_type=packet&packet_mode=questions_only"
    ).text
    assert 'id="questions_only_preview"' in q_contents
    assert "SENTINEL-TX-998877" not in q_contents

    # Step 4/5 for shareable_brief displays explicit disclosure reminder and preview_key
    s_gen = client.get(
        "/export/?guided=1&question=generate&draft=1&output_location=audit_packets&output_type=packet&packet_mode=shareable_brief"
    ).text
    assert "This includes transaction-level records and notes, even though the original CSVs are excluded." in s_gen
    key_match = re.search(r'data-preview-key="([a-f0-9]+)"', s_gen)
    assert key_match
    stale_key = key_match.group(1)

    # Changing the mode or case revision after preview returns 409 when submitting the stale preview_key
    wrong_mode_resp = client.post(
        "/export/audit_packet",
        json={
            "output_location": "audit_packets",
            "draft_acknowledged": True,
            "guided": "1",
            "packet_mode": "full_archive",
            "include_source_copies": True,
            "preview_key": stale_key,
        },
    )
    assert wrong_mode_resp.status_code == 409

    case.revision_num = (case.revision_num or 0) + 1
    stale_rev_resp = client.post(
        "/export/audit_packet",
        json={
            "output_location": "audit_packets",
            "draft_acknowledged": True,
            "guided": "1",
            "packet_mode": "shareable_brief",
            "include_source_copies": False,
            "preview_key": stale_key,
        },
    )
    assert stale_rev_resp.status_code == 409

    # In full_archive mode, modifying an original source file on disk after preview returns 409
    f_gen = client.get(
        "/export/?guided=1&question=generate&draft=1&output_location=audit_packets&output_type=packet&packet_mode=full_archive"
    ).text
    full_key = re.search(r'data-preview-key="([a-f0-9]+)"', f_gen).group(1)
    src.write_text(src.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    stale_file_resp = client.post(
        "/export/audit_packet",
        json={
            "output_location": "audit_packets",
            "draft_acknowledged": True,
            "guided": "1",
            "packet_mode": "full_archive",
            "include_source_copies": True,
            "preview_key": full_key,
        },
    )
    assert stale_file_resp.status_code == 409

    # Fresh preview + generate in questions_only succeeds and renders packet_success cleanly
    q_gen = client.get(
        "/export/?guided=1&question=generate&draft=1&output_location=audit_packets&output_type=packet&packet_mode=questions_only"
    ).text
    fresh_key = re.search(r'data-preview-key="([a-f0-9]+)"', q_gen).group(1)
    ok_resp = client.post(
        "/export/audit_packet",
        json={
            "output_location": "audit_packets",
            "draft_acknowledged": True,
            "guided": "1",
            "packet_mode": "questions_only",
            "include_source_copies": False,
            "preview_key": fresh_key,
        },
    )
    assert ok_resp.status_code == 200
    success_html = client.get(ok_resp.json["success_url"]).text
    assert "Questions only" in success_html
    assert "FOR_CPAS.md" not in success_html
