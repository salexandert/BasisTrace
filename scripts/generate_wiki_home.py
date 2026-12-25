import argparse
import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_ROOT = REPO_ROOT / "docs"
DEFAULT_SITE_URL = "https://basistrace.app"
REPO_URL = "https://github.com/salexandert/BasisTrace"
RAW_REPO_URL = "https://raw.githubusercontent.com/salexandert/BasisTrace/main"
WEBSITE_ROUTES = {
    "/",
    "/download/",
    "/guides/",
    "/sample-packet/",
    "/user-walkthrough/",
}

SCREENSHOTS = [
    (
        "Guided Reconciliation",
        "gainz-home.jpg",
        "Start with your first transaction file. The progress line tracks six stages through export.",
    ),
    (
        "Import",
        "gainz-import-manage-data.jpg",
        "Choose a source file or explore the guided workflow with demo data.",
    ),
    (
        "Reconcile",
        "gainz-holdings-accounting.jpg",
        "Enter the balance on the review date or leave it unknown.",
    ),
    (
        "Professional treatment preview",
        "gainz-professional-resolution-preview.jpg",
        "Review source gross value, allocated fee, net proceeds, and exact before/after Form 8949 impact before applying a reversible treatment.",
    ),
    (
        "Reports and Export readiness",
        "gainz-export-audit-readiness.jpg",
        "Reports and Export summarizes readiness, output location, file generation, and collapsed review details.",
    ),
]

GENERATED_PAGES = {
    "Using-Gainz-From-Import-To-Audit-Packet.md",
    "Home.md",
    "Using-BasisTrace-From-Import-To-Audit-Packet.md",
    "Guides.md",
    "Docs-And-Website-Publishing.md",
}


def _config_value(name, default=""):
    config_path = DOCS_ROOT / "_config.yml"
    if not config_path.exists():
        return default

    prefix = f"{name}:"
    for line in config_path.read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            value = line.split(":", 1)[1].strip().strip('"').strip("'")
            return value or default
    return default


def _front_matter(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}

    metadata = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        metadata[key.strip()] = value.strip().strip('"').strip("'")
    return metadata


def _strip_front_matter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text

    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return "\n".join(lines[index + 1 :]).lstrip()
    return text


def _title_from_path(path):
    metadata = _front_matter(path)
    if metadata.get("title"):
        return metadata["title"]

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()

    return path.stem.replace("-", " ").title()


def _route_for(path):
    relative = path.relative_to(DOCS_ROOT)
    if relative.name == "index.md":
        if len(relative.parts) == 1:
            route = "/"
        else:
            route = "/" + "/".join(relative.parts[:-1]) + "/"
    else:
        route = "/" + "/".join(relative.with_suffix("").parts) + "/"
    return route


def _site_url_for(path, site_url):
    return f"{site_url.rstrip('/')}{_route_for(path)}"


def _repo_doc_url(path):
    relative = path.relative_to(REPO_ROOT).as_posix()
    return f"{REPO_URL}/blob/main/{relative}"


def _route_to_repo_doc_url(route):
    route = "/" + str(route or "").strip().strip("/") + "/"
    if route == "/":
        doc_path = DOCS_ROOT / "index.md"
    elif route == "/guides/":
        doc_path = DOCS_ROOT / "guides" / "index.md"
    elif route.startswith("/guides/"):
        doc_path = DOCS_ROOT / "guides" / f"{route.strip('/').split('/')[-1]}.md"
    else:
        doc_path = DOCS_ROOT / f"{route.strip('/')}.md"

    if doc_path.exists():
        return _repo_doc_url(doc_path)
    return ""


def _asset_url(asset_path, site_url):
    return f"{RAW_REPO_URL}/docs/assets/{asset_path.lstrip('/')}"


def _relative_url(path, site_url):
    if path.startswith("/assets/"):
        return f"{RAW_REPO_URL}/docs{path}"

    normalized = "/" + path.strip("/")
    if not normalized.endswith("/"):
        normalized += "/"
    if normalized in WEBSITE_ROUTES:
        return f"{site_url.rstrip('/')}{normalized}"

    return _route_to_repo_doc_url(normalized) or f"{site_url.rstrip('/')}{normalized}"


def _screenshot_url(filename, site_url):
    return _asset_url(f"screenshots/{filename}", site_url)


def _link_line(path, site_url, prefer_site=False):
    title = _title_from_path(path)
    if prefer_site and _route_for(path) in WEBSITE_ROUTES:
        return f"- [{title}]({_site_url_for(path, site_url)})"
    return f"- [{title}]({_repo_doc_url(path)})"


def _guide_paths():
    return sorted(
        (path for path in (DOCS_ROOT / "guides").glob("*.md") if path.name != "index.md"),
        key=lambda path: _title_from_path(path).lower(),
    )


def _generated_header(page_name):
    return "\n".join(
        [
            "<!-- This page is generated from docs/ by scripts/generate_wiki_home.py. -->",
            "<!-- Update docs/ in the main repository; do not hand-edit this generated wiki page. -->",
            f"<!-- Generated page: {page_name} -->",
            "",
        ]
    )


def _render_jekyll_markdown(text, site_url):
    def relative_url_replacement(match):
        path = match.group(1).strip()
        return _relative_url(path, site_url)

    text = re.sub(
        r"\{\{\s*['\"]([^'\"]+)['\"]\s*\|\s*relative_url\s*\}\}",
        relative_url_replacement,
        text,
    )

    site_values = {
        "version": _config_value("version", ""),
        "download_url": _config_value("download_url", ""),
        "checksum_url": _config_value("checksum_url", ""),
        "macos_download_url": _config_value("macos_download_url", ""),
        "macos_checksum_url": _config_value("macos_checksum_url", ""),
    }

    def site_value_replacement(match):
        value = site_values.get(match.group(1), "")
        return value or match.group(0)

    text = re.sub(r"\{\{\s*site\.([a-zA-Z0-9_]+)\s*\}\}", site_value_replacement, text)
    text = re.sub(r"^[ \t]*\{:\s+\.[^}]+\}[ \t]*\r?\n?", "", text, flags=re.MULTILINE)
    text = re.sub(r"[ \t]*\{:\s+\.[^}]+\}", "", text)
    return text


def _wiki_link(label, page):
    return f"[[{label}|{page}]]"


def _screenshot_block(title, filename, caption, site_url):
    return "\n".join(
        [
            f"### {title}",
            "",
            f"![{title}]({_screenshot_url(filename, site_url)})",
            "",
            caption,
            "",
        ]
    )


def build_home():
    site_url = _config_value("url", DEFAULT_SITE_URL)
    version = _config_value("version", "")
    guide_paths = _guide_paths()

    lines = [
        _generated_header("Home.md").rstrip(),
        "# BasisTrace Wiki",
        "",
        "BasisTrace is a private offline crypto tax review and audit-packet tool. The public documentation is maintained in the main repository under `docs/`, published to the website, and mirrored here as generated wiki pages.",
        "",
        f"- Public website and docs: <{site_url}>",
        f"- Main repository: <{REPO_URL}>",
        f"- Detailed walkthrough: {_wiki_link('Using BasisTrace From Import To Audit Packet', 'Using-BasisTrace-From-Import-To-Audit-Packet')}",
        f"- Guide index: {_wiki_link('Guides', 'Guides')}",
        f"- Download help: {_wiki_link('Match your release', 'Docs-And-Website-Publishing')}",
    ]
    if version:
        lines.append(f"- Current documented version: `{version}`")

    lines.extend(
        [
            "",
            "## Start Here",
            "",
            f"- [Download BasisTrace]({_site_url_for(DOCS_ROOT / 'download.md', site_url)})",
            f"- {_wiki_link('Using BasisTrace From Import To Audit Packet', 'Using-BasisTrace-From-Import-To-Audit-Packet')}",
            f"- [How BasisTrace Calculates Basis]({_repo_doc_url(DOCS_ROOT / 'how-gainz-calculates-basis.md')})",
            f"- [Importer Coverage And Economic Fields]({_repo_doc_url(DOCS_ROOT / 'importer-coverage.md')})",
            f"- [Support BasisTrace]({site_url.rstrip('/')}/#donate)",
        ]
    )

    lines.extend(
        [
            "",
            "## Visual Product Walkthrough",
            "",
            "These screenshots preview the next interface using synthetic data. Published packages may look different.",
            "",
        ]
    )
    for title, filename, caption in SCREENSHOTS:
        lines.append(_screenshot_block(title, filename, caption, site_url).rstrip())
        lines.append("")

    lines.extend(
        [
            "## Guides",
            "",
            f"- [Crypto Tax Reconciliation Guides]({site_url.rstrip('/')}/guides/)",
        ]
    )
    lines.extend(_link_line(path, site_url) for path in guide_paths)

    lines.extend(
        [
            "",
            "## Important",
            "",
            "BasisTrace is documentation support for crypto tax review. It is not tax, legal, financial, accounting, or filing advice. Review outputs with a qualified tax professional before filing.",
            "",
        ]
    )
    return "\n".join(lines)


def build_walkthrough():
    site_url = _config_value("url", DEFAULT_SITE_URL)
    source = DOCS_ROOT / "user-walkthrough.md"
    text = source.read_text(encoding="utf-8")
    text = _strip_front_matter(text)
    text = _render_jekyll_markdown(text, site_url)

    lines = [
        _generated_header("Using-BasisTrace-From-Import-To-Audit-Packet.md").rstrip(),
        text.rstrip(),
        "",
        "## Live Website Version",
        "",
        f"The website version is published at <{_site_url_for(source, site_url)}>.",
        "",
    ]
    return "\n".join(lines)


def build_guides():
    site_url = _config_value("url", DEFAULT_SITE_URL)
    guide_paths = _guide_paths()

    lines = [
        _generated_header("Guides.md").rstrip(),
        "# BasisTrace Guides",
        "",
        "Use these public guides when you want to move from exchange CSVs to reviewable crypto tax evidence. The website is the canonical rendered version; this wiki page keeps the same guide set discoverable from GitHub.",
        "",
        "## Core Flow",
        "",
        f"- {_wiki_link('Using BasisTrace From Import To Audit Packet', 'Using-BasisTrace-From-Import-To-Audit-Packet')}",
        f"- [Download BasisTrace]({_site_url_for(DOCS_ROOT / 'download.md', site_url)})",
        f"- [How BasisTrace Calculates Basis]({_repo_doc_url(DOCS_ROOT / 'how-gainz-calculates-basis.md')})",
        "",
        "## Public Guides",
        "",
        f"- [Crypto Tax Reconciliation Guides]({site_url.rstrip('/')}/guides/)",
    ]
    lines.extend(_link_line(path, site_url) for path in guide_paths)

    lines.extend(
        [
            "",
            "## Useful Screenshots",
            "",
        ]
    )
    for title, filename, caption in SCREENSHOTS[:5]:
        lines.append(_screenshot_block(title, filename, caption, site_url).rstrip())
        lines.append("")

    lines.extend(
        [
            "## Privacy Note",
            "",
            "Public guides, screenshots, and demo outputs must use synthetic data only. Do not publish real saves, exports, source tax files, wallet balances, logs, screenshots of private records, or audit packets from personal data.",
            "",
        ]
    )
    return "\n".join(lines)


def build_docs_flow():
    site_url = _config_value("url", DEFAULT_SITE_URL)
    lines = [
        _generated_header("Docs-And-Website-Publishing.md").rstrip(),
        "# Match your release",
        "",
        "BasisTrace was previously called Gainz. Earlier installers still display Gainz. Screenshots show synthetic data and may preview features beyond the stable release.",
        "",
        f"Check the [download page]({site_url.rstrip('/')}/download/) for stable and pilot options. Choose the ZIP for your operating system and compare its SHA-256 hash with the checksum for that exact file.",
        "",
        "If a screen looks different, check the version in your extracted VERSION file. When asking for help, include the version and operating system, not private transaction files.",
        "",
        "## Public Destinations",
        "",
        f"- Website: <{site_url}>",
        f"- Repository docs: <{REPO_URL}/tree/main/docs>",
        f"- Wiki home: <{REPO_URL}/wiki>",
        "",
    ]
    return "\n".join(lines)


def build_pages():
    return {
        "Home.md": build_home(),
        "Using-Gainz-From-Import-To-Audit-Packet.md": (
            _generated_header("Using-Gainz-From-Import-To-Audit-Packet.md")
            + "\n# BasisTrace walkthrough\n\n"
            + _wiki_link("Open the BasisTrace walkthrough", "Using-BasisTrace-From-Import-To-Audit-Packet")
            + "\n"
        ),
        "Using-BasisTrace-From-Import-To-Audit-Packet.md": build_walkthrough(),
        "Guides.md": build_guides(),
        "Docs-And-Website-Publishing.md": build_docs_flow(),
    }


def write_pages(output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for filename, content in build_pages().items():
        output_path = output_dir / filename
        output_path.write_text(content, encoding="utf-8")
        written.append(output_path)
    return written


def main():
    parser = argparse.ArgumentParser(description="Generate GitHub Wiki pages from docs/.")
    parser.add_argument(
        "--output",
        default=None,
        help="Compatibility output path for only the generated wiki Home.md file.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Output directory for all generated wiki Markdown pages.",
    )
    args = parser.parse_args()

    if args.output_dir:
        paths = write_pages(Path(args.output_dir))
        for path in paths:
            print(f"Wrote {path}")
        return

    output_path = Path(args.output or REPO_ROOT / "build" / "wiki" / "Home.md")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(build_home(), encoding="utf-8")
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
