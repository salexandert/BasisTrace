"""A professional triage brief derived from existing reconciliation safeguards."""
import os
from collections import defaultdict

from app.services.packet_plan_service import (
    rank_work_order_rows,
    reconciliation_work_order_rows,
    tax_evidence_packet_counts,
    transaction_source_inventory,
    unresolved_gap_memo_rows,
)


def _source_delivery_lookup(sources):
    lookup = {}
    for row in sources or []:
        path = str(row.get("source_path") or "")
        basename = os.path.basename(path) if path else ""
        status = "COPIED" if row.get("status") == "AVAILABLE" else "MISSING"
        packet_rel = f"02_source_files/{basename}" if status == "COPIED" and basename else ""
        entry = {"status": status, "packet_relative_path": packet_rel}
        if path:
            lookup[path] = entry
        if basename and basename not in lookup:
            lookup[basename] = entry
    return lookup


def _resolve_question_evidence(row, source_lookup, transactions):
    source_file = str(row.get("source_file") or "").strip()
    if source_file:
        first_source = source_file.split(",")[0].strip()
        match = source_lookup.get(first_source) or source_lookup.get(os.path.basename(first_source))
        if match:
            return match["status"], match["packet_relative_path"]
    if row.get("blocker_type") == "Tax evidence review":
        year_str = str(row.get("year") or "")
        for rec in getattr(transactions, "tax_evidence_records", []) or []:
            if str(rec.get("tax_year") or "") == year_str:
                if str(rec.get("include_in_packet") or "").lower() in {"yes", "true", "1"}:
                    name = os.path.basename(str(rec.get("evidence_path") or ""))
                    return "COPIED", (f"02_source_files/tax_evidence/{name}" if name else "02_source_files/tax_evidence/")
                return "REFERENCE_ONLY", ""
        return "REFERENCE_ONLY", ""
    if row.get("evidence_reference"):
        return "REFERENCE_ONLY", ""
    return "NOT_ATTACHED", ""


def cpa_review_brief(transactions, readiness):
    from app.services.tax_evidence_service import get_tax_evidence_inventory_summary
    from app.services.input_integrity_service import calculation_scope
    from utils import get_tax_filing_alignment_summary

    alignment = get_tax_filing_alignment_summary(transactions)
    inventory = get_tax_evidence_inventory_summary(transactions, alignment)
    alignment_by_year = {row['year']: row for row in alignment['rows']}
    sources = transaction_source_inventory(transactions)
    source_lookup = _source_delivery_lookup(sources)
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
        elif row['status'] not in {'Ready', 'Not applicable / zero confirmed', 'Open tax year - filing not due'}:
            status = 'Evidence follow-up required'
            action = row['next_action']
        elif comparison.get('status') not in {'Aligned', 'Open tax year - filing not due'}:
            status = 'Filed comparison needs review'
            action = comparison.get('next_action') or 'Confirm the scope of filed totals before comparing them.'
        else:
            status = 'Professional review required'
            action = 'Review source completeness, classifications, lot detail, and filed scope before filing.'
        years.append({
            'year': row['year'], 'status': status, 'next_action': action,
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
        })

    work_order = reconciliation_work_order_rows(readiness, transactions)
    ranked_rows = rank_work_order_rows(
        [row for row in work_order if row['blocker_type'] != 'No open blockers'],
        transactions=transactions,
        sort_mode='leverage',
    )
    requests = []
    gap_summary_buckets = defaultdict(lambda: {'count': 0, 'assets': set(), 'years': set(), 'known_impact_usd': 0.0, 'unknown_impact_count': 0})
    for row in ranked_rows:
        delivery_status, packet_rel = _resolve_question_evidence(row, source_lookup, transactions)
        requests.append({
            'item_id': row['item_id'],
            'category': row['blocker_type'],
            'asset': row['asset'],
            'year': row['year'],
            'source': row['source_file'],
            'source_row': row.get('source_row', ''),
            'evidence_delivery_status': delivery_status,
            'evidence_packet_path': packet_rel,
            'transaction_value_usd': row.get('transaction_value_usd'),
            'estimated_impact_usd': row.get('estimated_impact_usd'),
            'impact_explanation': row.get('impact_explanation', ''),
            'question': row['suspected_issue'],
            'next_action': row['next_action'],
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
        'evidence_counts': tax_evidence_packet_counts(transactions),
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
        f"Years covered: {years_label}",
        f"Active local revision: {brief.get('revision_num', 0)}",
        '',
        brief['summary'],
        '',
        f"First action: {brief['next_action']}",
        '',
        '## Executive Gap Summary',
        '',
    ]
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

    lines.extend(['## Year-By-Year Review', ''])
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
            f"- Next action: {row['next_action']}", '',
        ])
    if not brief['years']:
        lines.extend(['No tax years are established by the current records. Import sources or assign reviewed evidence; no filing year is inferred here.', ''])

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
        for (cat, asset), bucket in top_groups:
            sample = bucket['sample']
            yrs = ', '.join(sorted(bucket['years'])) or 'undated'
            delivery = sample.get('evidence_delivery_status') or 'NOT_ATTACHED'
            lines.extend([
                f"- **{cat} — {asset}** ({bucket['count']} item{'s' if bucket['count'] != 1 else ''}; years: {yrs}; delivery: {delivery})",
                f"  Example question: {sample['question']}",
                f"  Recommended next step: {sample['next_action']}",
            ])
        if len(grouped_leads) > len(top_groups) or brief['request_count'] > len(top_groups):
            lines.append('')
            lines.append(
                f"Full row-level detail ({brief['request_count']} items) is in `01_reports/reconciliation_work_order.csv`, "
                "`01_reports/unknown_gap_memos.md`, and `03_manifests/cpa_review_brief.json`."
            )
    else:
        lines.append('- No open requests recorded.')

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
    return '\n'.join(lines) + '\n'
