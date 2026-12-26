import subprocess
import sys
import hashlib
import json
import csv
import io
import re
import zipfile
from xml.etree import ElementTree
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

PRIVATE_PATH_PARTS = {
    "saves",
    "exports",
    "logs",
    "audit_packets",
    "instance",
    "uploads",
    "quarantine",
    "reconciliation",
    "local_plans",
    "CSVs",
    "App Test Data",
}

SENSITIVE_TEXT_MARKERS = (
    "C:\\Users\\",
    "OneDrive\\Taxes",
    "saved_Y",
    "Coinbase_All_Transactions",
    "transactions_2025.csv",
)

PUBLIC_CSV_PREFIXES = (
    "demo_data/",
    "Tests/fixtures/",
)


def tracked_files():
    result = subprocess.run(
        ["git", "ls-files"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def test_private_runtime_paths_are_not_tracked():
    offenders = []
    for path in tracked_files():
        parts = Path(path).parts
        if any(part in PRIVATE_PATH_PARTS for part in parts):
            offenders.append(path)

    assert offenders == []


def test_only_public_synthetic_csvs_are_tracked():
    offenders = [
        path
        for path in tracked_files()
        if path.lower().endswith(".csv")
        and not path.startswith(PUBLIC_CSV_PREFIXES)
    ]

    assert offenders == []


def test_public_text_files_do_not_reference_private_local_data():
    searchable_suffixes = {
        ".cfg",
        ".csv",
        ".css",
        ".html",
        ".js",
        ".json",
        ".md",
        ".py",
        ".toml",
        ".txt",
        ".xml",
        ".yml",
        ".yaml",
    }
    offenders = []

    for path in tracked_files():
        if path == "Tests/test_public_repo_safety.py":
            continue
        file_path = REPO_ROOT / path
        if not file_path.exists():
            continue
        if file_path.suffix.lower() not in searchable_suffixes:
            continue
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        for marker in SENSITIVE_TEXT_MARKERS:
            if marker in text:
                offenders.append(f"{path}: {marker}")

    assert offenders == []


def test_synthetic_sample_packet_brief_checksums_and_private_paths():
    sample = REPO_ROOT / 'docs/assets/downloads/gainz-synthetic-audit-packet-sample.zip'
    metadata = json.loads(sample.with_suffix('.json').read_text(encoding='utf-8'))
    assert hashlib.sha256(sample.read_bytes()).hexdigest() == metadata['sha256']
    with zipfile.ZipFile(sample) as archive:
        assert '01_reports/FORM_8949_SUPPRESSED.md' not in archive.namelist()
        totals = csv.DictReader(io.StringIO(archive.read('01_reports/form_8949_totals.csv').decode()))
        rows = {row['term']: row for row in totals}
        for field in ('proceeds', 'cost_basis', 'gain_loss'):
            assert float(rows['total'][field]) == metadata['totals'][field]
        for term in ('short', 'long'):
            assert float(rows[term]['gain_loss']) == metadata['totals'][term + '_term_gain_loss']
        [report] = [name for name in archive.namelist() if name.endswith('.xlsx')]
        with zipfile.ZipFile(io.BytesIO(archive.read(report))) as workbook:
            core = ElementTree.fromstring(workbook.read('docProps/core.xml'))
            assert core.findtext('{*}creator') == 'BasisTrace'
            assert core.findtext('{*}lastModifiedBy') == 'BasisTrace'
            for part in workbook.namelist():
                if part.endswith(('.xml', '.rels')):
                    assert not any(marker in workbook.read(part).decode() for marker in SENSITIVE_TEXT_MARKERS)
        assert 'CPA_REVIEW_BRIEF.md' in archive.namelist()
        assert '03_manifests/cpa_review_brief.json' in archive.namelist()
        for line in archive.read('03_manifests/SHA256SUMS.txt').decode().splitlines():
            digest, path = line.split('  ', 1)
            assert hashlib.sha256(archive.read(path)).hexdigest() == digest
        for name in archive.namelist():
            if name.endswith(('.md', '.txt', '.csv', '.json')):
                text = archive.read(name).decode('utf-8')
                assert not any(marker in text for marker in SENSITIVE_TEXT_MARKERS)


def test_generated_wiki_pages_use_public_docs(tmp_path):
    output_dir = tmp_path / "wiki"
    subprocess.run(
        [
            sys.executable,
            "scripts/generate_wiki_home.py",
            "--output-dir",
            str(output_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    expected_pages = {
        "Home.md",
        "Using-BasisTrace-From-Import-To-Audit-Packet.md",
        "Guides.md",
        "Docs-And-Website-Publishing.md",
    }
    generated_pages = {path.name for path in output_dir.glob("*.md")}
    assert generated_pages == expected_pages
    assert "Using-Gainz-From-Import-To-Audit-Packet.md" not in generated_pages
    assert "Using-BasisTrace-From-Import-To-Audit-Packet.md" in generated_pages
    for filename in ("Home.md", "Guides.md"):
        assert "|Using-BasisTrace-From-Import-To-Audit-Packet]]" in (output_dir / filename).read_text(encoding="utf-8")
    assert " — BasisTrace.app]" not in (output_dir / "Guides.md").read_text(encoding="utf-8")
    assert " — BasisTrace.app]" not in (output_dir / "Home.md").read_text(encoding="utf-8")

    combined_text = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(output_dir.glob("*.md"))
    )
    assert "[Download BasisTrace](https://basistrace.app/download/)" in combined_text
    assert "https://basistrace.app/user-walkthrough/" in combined_text
    assert (
        "https://raw.githubusercontent.com/salexandert/BasisTrace/main/docs/assets/screenshots/gainz-manual-batch-entry.jpg"
        in combined_text
    )
    assert "https://basistrace.app/assets/screenshots/" not in combined_text
    assert "Using BasisTrace From Import To Audit Packet" in combined_text
    assert "Crypto Tax Reconciliation Guides" in combined_text
    assert "generated from docs/" in combined_text
    assert "gainz-home.jpg" in combined_text
    assert "Match your release" in combined_text
    assert "Commit and push" not in combined_text
    assert "relative_url" not in combined_text
    assert "{{" not in combined_text
    assert "Step-1:-Import-CSV" not in combined_text

    for marker in SENSITIVE_TEXT_MARKERS:
        assert marker not in combined_text

    assert "C:\\" not in combined_text
    assert "OneDrive" not in combined_text


def test_public_markdown_docs_and_wiki_have_no_broken_liquid_or_missing_targets(tmp_path):
    docs_root = REPO_ROOT / "docs"
    jekyll_pages = {
        docs_root / "index.md",
        docs_root / "guides" / "index.md",
        docs_root / "download.md",
    }
    standalone_docs = sorted(p for p in docs_root.rglob("*.md") if p not in jekyll_pages)
    standalone_docs.append(REPO_ROOT / "README.md")

    forbidden = re.compile(r"relative_url|\{\{|\}\}|\{:\s*\.")
    repo_doc_url = re.compile(
        r"https://(?:github\.com/salexandert/BasisTrace/blob/main|raw\.githubusercontent\.com/salexandert/BasisTrace/main)/(docs/[^)\s\"'#]+)"
    )

    offenders = []
    missing_targets = []
    for path in standalone_docs:
        text = path.read_text(encoding="utf-8")
        for idx, line in enumerate(text.splitlines(), 1):
            if forbidden.search(line):
                offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()}:{idx}: {line}")
        for rel_target in repo_doc_url.findall(text):
            if not (REPO_ROOT / rel_target).exists():
                missing_targets.append(f"{path.relative_to(REPO_ROOT).as_posix()} -> {rel_target}")

    assert offenders == []
    assert missing_targets == []

    output_dir = tmp_path / "wiki"
    subprocess.run(
        [
            sys.executable,
            "scripts/generate_wiki_home.py",
            "--output-dir",
            str(output_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wiki_offenders = []
    wiki_missing = []
    for path in sorted(output_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for idx, line in enumerate(text.splitlines(), 1):
            if forbidden.search(line):
                wiki_offenders.append(f"{path.name}:{idx}: {line}")
        assert "docs/guides/index.md" not in text
        for rel_target in repo_doc_url.findall(text):
            if not (REPO_ROOT / rel_target).exists():
                wiki_missing.append(f"{path.name} -> {rel_target}")

    assert wiki_offenders == []
    assert wiki_missing == []


def test_github_issue_templates_are_valid_yaml():
    template_dir = REPO_ROOT / ".github" / "ISSUE_TEMPLATE"
    templates = sorted(template_dir.glob("*.yml")) + sorted(template_dir.glob("*.yaml"))
    assert templates
    unquoted_field = re.compile(r'^\s+(?:name|description|label|placeholder|title):\s+([^"\'\n|>].*)$')
    for path in templates:
        text = path.read_text(encoding="utf-8")
        if path.name == "config.yml":
            assert re.search(r"^blank_issues_enabled:\s*(?:true|false)\s*$", text, re.MULTILINE), (
                f"{path.name} missing blank_issues_enabled boolean"
            )
        else:
            assert re.search(r"^name:\s+\S+", text, re.MULTILINE), f"{path.name} missing name"
            assert re.search(r"^description:\s+\S+", text, re.MULTILINE), f"{path.name} missing description"
            assert re.search(r"^body:\s*$", text, re.MULTILINE), f"{path.name} missing body list"
        for idx, line in enumerate(text.splitlines(), 1):
            match = unquoted_field.match(line)
            if match:
                value = match.group(1).strip()
                assert ": " not in value, (
                    f"{path.name}:{idx} has unquoted ': ' inside YAML scalar: {value!r}"
                )
