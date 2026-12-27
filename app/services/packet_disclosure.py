"""Disclosure policy shared by local preview and staged packet generation."""
from collections import Counter
from copy import copy
import hashlib
import json
from pathlib import Path

from app.services.tax_evidence_service import INTERNAL_SETTING_EVIDENCE_TYPES, tax_evidence_type_label


MODES = {
    "questions_only": "Questions only",
    "shareable_brief": "Detailed CPA workpapers",
    "full_archive": "Full local archive",
}


def export_view(case, mode):
    if mode not in MODES:
        raise ValueError("Choose a supported disclosure policy.")
    if mode == "full_archive":
        return case
    # Apply the policy to the workbook and evidence inventory without changing local choices.
    view = copy(case)
    view.tax_evidence_records = [dict(r, copy_to_packet=False) for r in
                                 getattr(case, "tax_evidence_records", []) or []]
    return view


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def delivery_inventory(case, mode):
    from app.services.packet_plan_service import transaction_source_inventory
    if mode == "questions_only":
        return []
    rows = []
    used = set()

    def add(category, role, src, status):
        dest = checksum = ""
        if status == "COPIED":
            path = Path(src)
            folder = Path("02_source_files")
            if category == "tax_evidence":
                folder /= "tax_evidence"
            name = path.name
            index = 2
            while (folder / name).as_posix().casefold() in used:
                name = f"{path.stem}_{index}{path.suffix}"
                index += 1
            dest = (folder / name).as_posix()
            used.add(dest.casefold())
            checksum = digest_file(path)
        rows.append(dict(category=category, role=role, status=status, source_path=src,
                         packet_relative_path=dest, source_sha256=checksum, packet_sha256="",
                         size_bytes="", last_write_time=""))

    for row in transaction_source_inventory(case):
        status = "MISSING" if row["status"] == "MISSING" else (
            "COPIED" if mode == "full_archive" else "EXCLUDED_FOR_SHARING")
        add("source_file", "Transaction source", row["source_path"] if mode == "full_archive" else row["name"], status)
    for record in getattr(case, "tax_evidence_records", []) or []:
        if record.get("evidence_type") in INTERNAL_SETTING_EVIDENCE_TYPES:
            continue
        path = str(record.get("evidence_path") or "")
        status = "REFERENCE_ONLY"
        if path and not Path(path).is_file():
            status = "MISSING"
        elif path and mode == "full_archive" and record.get("copy_to_packet"):
            status = "COPIED"
        role = f"Tax evidence for {record.get('year') or 'unassigned year'}: {tax_evidence_type_label(record.get('evidence_type'))}"
        add("tax_evidence", role, path, status)
    return rows


def preview_key(case, preview, output_type):
    payload = (getattr(case, "revision_num", None), preview, output_type)
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


# Never interpolate user-supplied source names, asset labels, IDs, notes, dates or amounts.
REQUESTS = {
    "Missing acquisition basis": "Can you provide earlier purchases or other acquisition records?",
    "Import warning decision": "Can you verify these movements against the original statements?",
    "Reviewed import warning blocker": "Can you supply supporting statements for the outstanding movements?",
    "Holdings explanation needed": "Can you explain the balance differences with account statements?",
    "Current holdings missing": "Can you provide dated wallet or account balances?",
    "Original source file unavailable": "Can you recover the original statements?",
    "Tax evidence review": "Which filings or payment records can you verify?",
    "Possible overlapping source files": "Can you check for overlapping statement periods?",
}


def questions_text(open_rows, assumptions, is_ready=False):
    counts = Counter(REQUESTS.get(row["blocker_type"], "What other records are needed to complete review?")
                     for row in open_rows)
    if is_ready and not open_rows:
        lines = [
            "# BasisTrace | Questions only | Consistent — CPA verification recommended",
            "",
            "Looks consistent so far — still have a CPA verify.",
            "Your imported transaction history, balances, and filed totals line up with no open gaps detected. "
            "You should still have a CPA verify these results — mistakes, unimported accounts, or tax-rule nuances are always possible.",
            "Only counts and general summary lines are included. No workbook, transactions, notes or source files. Nothing was sent.",
            f"Open items: 0. Material inputs or assumptions in the local case: {len(assumptions)}.",
            "",
            "## Records to review",
            "",
            "- No open discrepancy or missing-record requests detected. Please verify overall completeness and state/federal filing details with a CPA.",
        ]
        return "\n".join(lines) + "\n"
    lines = ["# BasisTrace | Questions only | DRAFT", "",
             "Intake questions for review, not a filing result. Nothing was sent.",
             "Only counts and general requests are included. No workbook, transactions, notes or source files.",
             f"Open items: {len(open_rows)}. Material inputs or assumptions in the local case: {len(assumptions)}.",
             "", "## Records to review", ""]
    lines.extend(f"- {request} ({count})" for request, count in counts.most_common())
    if not counts:
        lines.append("No open requests recorded. Still have a CPA verify — this does not guarantee filing accuracy.")
    return "\n".join(lines) + "\n"
