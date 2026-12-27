"""A professional triage brief derived from existing reconciliation safeguards."""
import ntpath
import os
from collections import Counter, defaultdict

from app.services.import_warning_service import is_reward_label
from app.services.investigation_plan_service import readable_provider_name

from app.services.packet_plan_service import (
    rank_work_order_rows,
    reconciliation_work_order_rows,
    transaction_source_inventory,
    unresolved_gap_memo_rows,
)
from app.services.tax_evidence_service import INTERNAL_SETTING_EVIDENCE_TYPES, tax_evidence_type_label


_SETTING_ROLES = tuple(': ' + tax_evidence_type_label(key) for key in INTERNAL_SETTING_EVIDENCE_TYPES)


def _is_setting(entry):
    return (entry.get('evidence_type') in INTERNAL_SETTING_EVIDENCE_TYPES
            or str(entry.get('role') or '').endswith(_SETTING_ROLES))


def _delivery(entry):
    status = entry.get('status') or 'NOT_ATTACHED'
    if status == 'COPIED':
        path = str(entry.get('packet_relative_path') or '').strip()
        if not path or ntpath.isabs(path) or ntpath.splitdrive(path)[0] or '..' in path.replace('\\', '/').split('/'):
            return 'NOT_ATTACHED', ''
        return status, path.replace('\\', '/')
    return ('REFERENCE_ONLY' if status == 'REFERENCE' else status), ''


def evidence_link(row, manifest_rows):
    """Link one question to one delivered file, never just the first matching name."""
    source = str(row.get('source_file') or '').strip().replace('\\', '/')
    year = str(row.get('year') or '')
    tax_review = row.get('blocker_type') == 'Tax evidence review'
    matches = []
    for entry in manifest_rows or ():
        category = entry.get('category')
        if category not in {'source_file', 'tax_evidence'} or _is_setting(entry):
            continue
        if tax_review and category != 'tax_evidence':
            continue
        if source:
            path = str(entry.get('source_path') or '').replace('\\', '/')
            # Shareable manifests retain only the basename of excluded files.
            if '/' not in source:
                path = ntpath.basename(path)
            elif entry.get('status') == 'EXCLUDED_FOR_SHARING' and path == ntpath.basename(source):
                return 'EXCLUDED_FOR_SHARING', ''
            if path == source:
                matches.append(entry)
        elif tax_review and year and (str(entry.get('year') or '') == year
                                     or str(entry.get('role') or '').startswith(f'Tax evidence for {year}:')):
            matches.append(entry)
    if len(matches) > 1 or (',' in source and not matches):
        return 'AMBIGUOUS', ''
    if matches:
        return _delivery(matches[0])
    return ('REFERENCE_ONLY' if row.get('evidence_reference') else 'NOT_ATTACHED'), ''


def _preview_manifest(transactions):
    """Project delivery for the preview only. A supplied manifest supersedes it entirely."""
    for source in transaction_source_inventory(transactions):
        yield {
            'category': 'source_file', 'source_path': source['source_path'],
            'status': 'COPIED' if source['status'] == 'AVAILABLE' else 'MISSING',
            'packet_relative_path': os.path.join('02_source_files', source['name']),
        }
    for record in getattr(transactions, 'tax_evidence_records', []) or ():
        path = str(record.get('evidence_path') or '')
        status = 'REFERENCE_ONLY'
        if path and not os.path.isfile(path):
            status = 'MISSING'
        elif path and record.get('copy_to_packet'):
            status = 'COPIED'
        yield {
            'category': 'tax_evidence', 'year': record.get('year'),
            'evidence_type': record.get('evidence_type'), 'status': status,
            'source_path': path or record.get('evidence_label', ''),
            'packet_relative_path': os.path.join('02_source_files', 'tax_evidence', ntpath.basename(path)),
        }


def _evidence_counts(manifest):
    documents = [entry for entry in manifest if entry.get('category') == 'tax_evidence' and not _is_setting(entry)]
    counts = Counter(_delivery(entry)[0] for entry in documents)
    return {
        'copied': counts['COPIED'], 'reference_only': counts['REFERENCE_ONLY'],
        'missing': counts['MISSING'], 'total': len(documents), 'supporting_documents': len(documents),
        'review_settings_count': sum(_is_setting(entry) for entry in manifest if entry.get('category') == 'tax_evidence'),
    }


def cpa_review_brief(transactions, readiness, manifest_rows=None):
    from app.services.tax_evidence_service import get_tax_evidence_inventory_summary
    from app.services.input_integrity_service import calculation_scope
    from utils import get_tax_filing_alignment_summary

    alignment = get_tax_filing_alignment_summary(transactions)
    inventory = get_tax_evidence_inventory_summary(transactions, alignment)
    alignment_by_year = {row['year']: row for row in alignment['rows']}
    manifest = list(_preview_manifest(transactions) if manifest_rows is None else manifest_rows)
    sources = []
    for entry in manifest:
        if entry.get('category') == 'source_file':
            path = str(entry.get('source_path') or '')
            status, _ = _delivery(entry)
            sources.append({'source_path': path, 'name': ntpath.basename(path),
                            'status': 'AVAILABLE' if status == 'COPIED' else status})
    missing_sources = [row for row in sources if row['status'] == 'MISSING']
    years = []
    for row in sorted(inventory['rows'], key=lambda item: item['year']):
        scope = calculation_scope(transactions, year=row['year'])
        comparison = alignment_by_year.get(row['year'], {})
        if scope['source_issue_count']:
            status = 'Source correction required'
            action = 'Correct source interpretation, values, or missing rows before relying on calculations.'
        elif missing_sources:
            status = 'Source documents unavailable'
            action = 'Restore the original imported files so the calculations can be independently checked.'
        elif scope['sales_missing_basis_count']:
            status = 'Acquisition support incomplete'
            action = 'Find acquisition records or record a supported professional-directed treatment for each affected sale.'
        elif row.get('movements_only'):
            status = 'Movement review only'
            action = row['next_action']
        elif row['status'] not in {'Ready', 'Not applicable / zero confirmed', 'Open tax year - filing not due'}:
            status = 'Evidence follow-up required'
            action = row['next_action']
        elif comparison.get('status') not in {'Aligned', 'Open tax year - filing not due', 'Movement review only'}:
            status = 'Filed comparison needs review'
            action = comparison.get('next_action') or 'Confirm the scope of filed totals before comparing them.'
        else:
            status = 'Looks consistent so far — still have a CPA verify'
            action = (
                'Looks aligned with filed totals — still have a CPA verify, and attach full Form 8949 / state returns when available.'
                if not row['filing_facts'].get('form_8949_detail_present')
                else 'Review source completeness, classifications, lot detail, and filed scope with a CPA before relying on filing results.'
            )
        years.append({
            'year': row['year'], 'status': status, 'next_action': action,
            'year_verdict': row.get('year_verdict', status),
            'calculation_scope': scope['status'],
            'sale_transaction_count': scope['sale_transaction_count'],
            'sales_missing_basis_count': scope['sales_missing_basis_count'],
            'excluded_quantities': scope['excluded_quantities'],
            'is_partial_support': bool(row.get('is_partial_support')),
            'support_qualifier': row.get('support_qualifier', ''),
            'excluded_summary': row.get('excluded_summary', ''),
            'has_disposals': bool(row.get('has_disposal')),
            'movements_only': bool(row.get('movements_only')),
            'movement_count': int(row.get('movement_count') or 0),
            'filing_facts': row['filing_facts'],
            'filed_comparison': comparison.get('status', 'Not compared'),
            'filed_totals_scope': comparison.get('totals_scope', 'Not confirmed'),
            'discrepancy_clues': comparison.get('discrepancy_clues') or [],
        })

    work_order = reconciliation_work_order_rows(readiness, transactions)
    ranked_rows = rank_work_order_rows(
        [row for row in work_order if row['blocker_type'] != 'No open blockers'],
        transactions=transactions,
        sort_mode='leverage',
    )
    is_shareable_manifest = any(
        entry.get('category') == 'source_file' and entry.get('status') == 'EXCLUDED_FOR_SHARING'
        for entry in manifest
    )
    if is_shareable_manifest:
        from app.services.audit_packet_service import AuditPacketService
        scrub = AuditPacketService._sanitize_local_paths_text
    else:
        scrub = lambda value: value

    requests = []
    gap_summary_buckets = defaultdict(lambda: {'count': 0, 'assets': set(), 'years': set(), 'known_impact_usd': 0.0, 'unknown_impact_count': 0})
    for row in ranked_rows:
        delivery_status, packet_rel = evidence_link(row, manifest)
        src_display = ntpath.basename(row['source_file']) if (is_shareable_manifest and row.get('source_file')) else row['source_file']
        requests.append({
            'item_id': row['item_id'],
            'category': row['blocker_type'],
            'asset': row['asset'],
            'year': row['year'],
            'source': scrub(src_display),
            'source_row': row.get('source_row', ''),
            'evidence_delivery_status': delivery_status,
            'evidence_packet_path': packet_rel,
            'transaction_value_usd': row.get('transaction_value_usd'),
            'estimated_impact_usd': row.get('estimated_impact_usd'),
            'impact_explanation': scrub(row.get('impact_explanation', '')),
            'question': scrub(row['suspected_issue']),
            'next_action': scrub(row['next_action']),
            'decision': row.get('review_decision_label') or row['status'],
        })
        bucket = gap_summary_buckets[row['blocker_type']]
        bucket['count'] += 1
        if row.get('asset'):
            bucket['assets'].add(row['asset'])
        if row.get('year'):
            bucket['years'].add(str(row['year']))
        if row.get('impact_known') and row.get('estimated_impact_usd') is not None:
            bucket['known_impact_usd'] += float(row['estimated_impact_usd'])
        else:
            bucket['unknown_impact_count'] += 1

    executive_gap_summary = [
        {
            'category': category,
            'count': bucket['count'],
            'assets': sorted(bucket['assets']),
            'years': sorted(bucket['years']),
            'known_impact_usd': round(bucket['known_impact_usd'], 2),
            'unknown_impact_count': bucket['unknown_impact_count'],
        }
        for category, bucket in sorted(gap_summary_buckets.items(), key=lambda item: (-item[1]['count'], item[0]))
    ]
    open_gap_memos = unresolved_gap_memo_rows(work_order)

    return {
        'schema_version': '1.1',
        'status': 'Draft - not filing ready' if not readiness['is_ready'] else 'Professional filing review required',
        'verdict_is_consistent': bool(readiness.get('verdict_is_consistent', readiness.get('is_ready'))),
        'verdict_headline': readiness.get('verdict_headline') or (
            'Looks consistent so far — still have a CPA verify.'
            if readiness['is_ready']
            else 'CPA review needed — open items explain why'
        ),
        'verdict_detail': readiness.get('verdict_detail') or readiness['summary'],
        'cpa_needed_categories': readiness.get('cpa_needed_categories') or [],
        'summary': readiness['summary'],
        'next_action': readiness['next_action'],
        'years': years,
        'years_covered': [row['year'] for row in years],
        'taxpayer_requests': requests,
        'request_count': len(requests),
        'open_questions_count': len(open_gap_memos),
        'executive_gap_summary': executive_gap_summary,
        'sources': sources,
        'missing_source_count': len(missing_sources),
        'evidence_counts': _evidence_counts(manifest),
        'revision_num': getattr(transactions, 'revision_num', 0),
        'limitations': [
            'This brief is a review workpaper, not a filing approval, tax calculation certification, or estimate of tax due.',
            'A filing transcript, payment, or zero account balance does not prove crypto acquisition basis or that reconstructed totals are correct.',
            'Reference-only evidence is not included in this packet. Local paths may not be accessible on the receiving computer; arrange a separate secure handoff.',
            'Professional direction is recorded by the user; BasisTrace does not verify credentials or independently approve the treatment.',
        ],
    }


def cpa_review_markdown(brief):
    years_label = ', '.join(str(y) for y in brief.get('years_covered') or []) or 'None established yet'
    lines = [
        '# CPA Review Brief',
        '',
        f"Status: {brief['status']}",
        f"Verdict: {brief.get('verdict_headline', brief['status'])}",
        f"Years covered: {years_label}",
        f"Active local revision: {brief.get('revision_num', 0)}",
        '',
        brief.get('verdict_detail') or brief['summary'],
        '',
        f"First action: {brief['next_action']}",
        '',
    ]
    if brief.get('cpa_needed_categories'):
        lines.extend(['## Why a CPA Is Needed', ''])
        for cat in brief['cpa_needed_categories']:
            lines.append(f"- **{cat['title']}**: {cat['explanation']}")
        lines.append('')
    lines.extend([
        '## Executive Gap Summary',
        '',
    ])
    if brief.get('executive_gap_summary'):
        lines.append('| Category | Items | Assets | Years | Known Calc-Change Estimate (Not Tax Owed) | Unknown Impact Items |')
        lines.append('|---|---:|---|---|---:|---:|')
        for item in brief['executive_gap_summary']:
            impact_text = f"${item['known_impact_usd']:,.2f}" if item['known_impact_usd'] > 0 else 'N/A'
            lines.append(
                f"| {item['category']} | {item['count']} | {', '.join(item['assets']) or '—'} | "
                f"{', '.join(item['years']) or '—'} | {impact_text} | {item['unknown_impact_count']} |"
            )
        lines.append('')
    else:
        lines.extend(['No open gaps recorded.', ''])

    lines.extend([
        '## Top Grouped Investigations (One-Page Triage)',
        '',
        f"Total row-level requests: {brief['request_count']} (open gap memos: {brief.get('open_questions_count', brief['request_count'])}). "
        "Decision states do not establish that the underlying record exists.",
        '',
    ])
    grouped_leads = defaultdict(lambda: {'count': 0, 'assets': set(), 'years': set(), 'sample': None})
    for row in brief['taxpayer_requests']:
        key = (row.get('category', 'Review'), row.get('asset') or 'General')
        bucket = grouped_leads[key]
        bucket['count'] += 1
        if row.get('asset'):
            bucket['assets'].add(row['asset'])
        if row.get('year'):
            bucket['years'].add(str(row['year']))
        if bucket['sample'] is None:
            bucket['sample'] = row

    top_groups = sorted(grouped_leads.items(), key=lambda item: (-item[1]['count'], item[0]))[:6]
    if top_groups:
        for idx, ((cat, asset), bucket) in enumerate(top_groups, start=1):
            sample = bucket['sample']
            yrs = ', '.join(sorted(bucket['years'])) or 'undated'
            delivery = sample.get('evidence_delivery_status') or 'NOT_ATTACHED'
            lines.extend([
                f"{idx}. **{cat} — {asset}** ({bucket['count']} item{'s' if bucket['count'] != 1 else ''}; years: {yrs}; delivery: {delivery})",
                f"   Example question: {sample['question']}",
                f"   Recommended next step: {sample['next_action']}",
            ])
        if len(grouped_leads) > len(top_groups) or brief['request_count'] > len(top_groups):
            lines.append('')
            lines.append(
                f"Full row-level detail ({brief['request_count']} items) is in `01_reports/reconciliation_work_order.csv`, "
                "`01_reports/unknown_gap_memos.md`, and `03_manifests/cpa_review_brief.json`."
            )
    else:
        lines.append('- No open requests recorded.')

    lines.extend(['', '## Year-By-Year Review (Reference Appendix)', ''])
    for row in brief['years']:
        facts = row['filing_facts']
        scope_note = row['calculation_scope']
        if row.get('is_partial_support') and row.get('support_qualifier'):
            scope_note = f"{row['support_qualifier']}. {row.get('excluded_summary', '')}"
        year_flags = []
        if row.get('movements_only'):
            year_flags.append('Activity to check; no supported sale identified')
        if row.get('is_partial_support'):
            year_flags.append('Partial calculation only')
        flag_suffix = f" ({'; '.join(year_flags)})" if year_flags else ''
        lines.extend([
            f"### {row['year']}: {row['status']}{flag_suffix}", '',
            f"- Calculation scope: {scope_note}",
            f"- Sale transactions: {row['sale_transaction_count']}; sales missing basis: {row['sales_missing_basis_count']}; movements: {row.get('movement_count', 0)}",
            f"- Unsupported quantities: {row['excluded_quantities'] or 'None identified'}",
            f"- Federal filing confirmed: {'Yes' if facts['federal_filing_confirmed'] else 'Not confirmed'}",
            f"- Form 8949 detail present: {'Yes' if facts['form_8949_detail_present'] else 'Not confirmed'}",
            f"- Filed comparison: {row['filed_comparison']}; scope: {row['filed_totals_scope']}",
            *[f"- Discrepancy clue: {clue}" for clue in (row.get('discrepancy_clues') or [])],
            f"- Next action: {row['next_action']}", '',
        ])
    if not brief['years']:
        lines.extend(['No tax years are established by the current records. Import sources or assign reviewed evidence; no filing year is inferred here.', ''])

    lines.extend(['', '## Missing Original Source Files', ''])
    lines.extend([f"- {os.path.basename(row['source_path']) or row['source_path']}" for row in brief['sources'] if row['status'] == 'MISSING'] or ['- None identified'])
    evidence = brief['evidence_counts']
    settings_count = evidence.get('review_settings_count', 0)
    lines.extend([
        '',
        '## Evidence Delivery',
        '',
        f"Supporting documents — copied: {evidence['copied']}; reference-only (listed, not copied): {evidence['reference_only']}; missing paths: {evidence['missing']}. "
        f"Internal review settings (not supporting documents): {settings_count}.",
        '',
        '## Review Limits',
        '',
    ])
    lines.extend(f'- {line}' for line in brief['limitations'])
    lines.extend([
        '',
        '---',
        '',
        'Generated offline with BasisTrace. If this packet was helpful and you want to know more, visit https://basistrace.app.',
    ])
    return '\n'.join(lines) + '\n'
