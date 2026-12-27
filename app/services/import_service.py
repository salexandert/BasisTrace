import copy
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

from werkzeug.utils import secure_filename

from app.services.import_warning_service import clear_import_warnings_for_source
from app.services.mapping_review_service import MappingReviewError, check_layout, propose_layout, review_rows
from date_parsing import parse_gainz_datetime
from parsers import (
    _file_sha256,
    analyze_csv_import,
    import_transactions,
    normalize_asset_symbol,
    parse_quantity_value,
    standardize_transaction_type,
)
from runtime_paths import resource_dir


class SourceFilenameConflict(ValueError):
    pass


class ImportService:
    DEMO_FILES = [
        "cash_app_sample.csv",
        "coinbase_sample.csv",
        "coinbase_convert_sample.csv",
    ]
    MISSING_BASIS_DEMO_FILES = [
        "coinbase_partial_basis_fee_sample.csv",
    ]

    def __init__(self, upload_folder):
        self.upload_folder = upload_folder

    def import_upload(self, file_storage, transactions, review_columns=False):
        filename = secure_filename(file_storage.filename)
        if not filename:
            raise ValueError("Upload is missing a filename.")

        os.makedirs(self.upload_folder, exist_ok=True)
        file_path = os.path.join(self.upload_folder, filename)

        if not filename.lower().endswith(".csv"):
            warning = "BasisTrace currently imports CSV files. Export or save this file as CSV and try again."
            clear_import_warnings_for_source(transactions, filename)
            transactions.last_import_result = {
                "file_path": file_path,
                "imported_count": 0,
                "skipped_count": 0,
                "warnings": [warning],
            }
            transactions.import_warnings = getattr(transactions, "import_warnings", []) + [warning]
            return {
                "file_path": file_path,
                "imported_count": 0,
                "skipped_count": 0,
                "warnings": [warning],
            }

        self._retain_source(file_storage, file_path)
        analysis = self.analyze_import_file(file_path)
        if analysis.get("detected_format") in {"coinbase_raw", "ledger_live"}:
            overlap = self._detect_precommit_overlap(file_path, analysis, transactions)
            return self._native_preview_required_result(file_path, analysis, overlap_warning=overlap)
        propose_layout(transactions, analysis)
        if analysis.get('reused_layout'):
            return self._mapping_required_result(file_path, analysis, "Check the column choices from this case before importing.")
        if review_columns:
            return self._mapping_required_result(
                file_path,
                analysis,
                "Review the detected header row, first data row, and column choices before importing.",
            )

        if not analysis["can_import"]:
            return self._mapping_required_result(file_path, analysis)

        if not analysis["has_pricing"]:
            return self._mapping_required_result(
                file_path,
                analysis,
                (
                    "Column review needed. BasisTrace found transaction columns but not a "
                    "USD spot price or total USD value column. Map a USD value column "
                    "before importing."
                ),
            )

        overlap, preview_summary = self._detect_precommit_overlap(
            file_path, analysis, transactions, return_preview=True
        )
        if overlap:
            enriched_analysis = dict(analysis)
            if preview_summary and not enriched_analysis.get("import_preview"):
                enriched_analysis["import_preview"] = preview_summary
            return self._native_preview_required_result(
                file_path,
                enriched_analysis,
                overlap_warning=overlap,
                standard_preview=True,
            )

        result = self._transactional_import(
            file_path,
            transactions,
            header_row=analysis["header_row"],
            data_start_row=analysis["data_start_row"],
        )
        return {
            **result,
            "header_row_used": analysis["header_row"],
            "data_start_row_used": analysis["data_start_row"],
            "import_preview": analysis.get("import_preview", {}),
        }

    def _retain_source(self, upload, file_path):
        # Install only complete files without replacing evidence used by earlier revisions.
        with tempfile.TemporaryDirectory(dir=self.upload_folder, prefix=".gainz-upload-") as staging:
            incoming = Path(staging) / "incoming"
            upload.save(str(incoming))
            try:
                if os.name == "nt":
                    os.rename(incoming, file_path)  # Windows rename refuses an existing destination.
                else:
                    os.link(incoming, file_path)
            except FileExistsError:
                if _file_sha256(incoming) != _file_sha256(file_path):
                    raise SourceFilenameConflict(
                        "BasisTrace already has a different CSV with this name. Nothing was imported or replaced. "
                        "Give the new CSV a different filename, then review any overlapping rows before continuing."
                    ) from None

    def review_mapped_file(self, file_path, transactions, header_row, column_mapping, data_start_row,
                           source_digest, confirmation=None):
        analysis = self.analyze_import_file(file_path, header_row=header_row, data_start_row=data_start_row)
        if analysis['_source_sha256'] != source_digest:
            raise MappingReviewError('The source changed. Upload it again before reviewing.')
        count = check_layout(file_path, analysis, column_mapping)
        return self._transactional_import(
            file_path, transactions, header_row=analysis['header_row'], data_start_row=analysis['data_start_row'],
            column_mapping=column_mapping, mapping_review=(analysis, count, confirmation))

    def import_mapped_file(self, file_path, transactions, header_row, column_mapping, data_start_row=None):
        analysis = self.analyze_import_file(
            file_path,
            header_row=header_row,
            column_mapping=column_mapping,
            data_start_row=data_start_row,
        )
        if not analysis["can_import"]:
            return self._mapping_required_result(file_path, analysis)

        result = self._transactional_import(
            file_path,
            transactions,
            header_row=header_row,
            column_mapping=column_mapping,
            data_start_row=analysis["data_start_row"],
        )
        return {
            **result,
            "header_row_used": int(header_row or 1),
            "data_start_row_used": analysis["data_start_row"],
            "import_preview": analysis.get("import_preview", {}),
        }

    def import_native_file(self, file_path, transactions, header_row=1, data_start_row=None):
        analysis = self.analyze_import_file(
            file_path,
            header_row=header_row,
            data_start_row=data_start_row,
        )
        rows = analysis.get("_normalized_rows") or []
        return self._transactional_import(
            file_path,
            transactions,
            header_row=analysis.get("header_row", header_row),
            data_start_row=analysis.get("data_start_row", data_start_row),
            prepared_rows=rows,
            prepared_format=analysis.get("detected_format"),
            expected_output_rows=(analysis.get("import_preview") or {}).get("output_rows"),
        )

    def import_native_payload(self, payload_path, transactions):
        payload_path = Path(payload_path)
        if not payload_path.is_file():
            raise ValueError("The reviewed import preview expired. Upload the source CSV again.")

        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        source_path = Path(payload.get("source_path") or "")
        if not source_path.is_file():
            payload_path.unlink(missing_ok=True)
            raise ValueError("The reviewed source file is no longer available. Upload it again.")
        if _file_sha256(source_path) != payload.get("source_sha256"):
            payload_path.unlink(missing_ok=True)
            raise ValueError("The source CSV changed after preview. Upload and review it again.")
        if payload.get("is_standard_overlap_preview"):
            result = self._transactional_import(
                str(source_path),
                transactions,
                header_row=payload.get("header_row", 1),
                data_start_row=payload.get("data_start_row", 2),
            )
        else:
            result = self._transactional_import(
                str(source_path),
                transactions,
                header_row=payload.get("header_row", 1),
                data_start_row=payload.get("data_start_row", 2),
                prepared_rows=payload.get("rows") or [],
                prepared_format=payload.get("detected_format"),
                expected_output_rows=payload.get("expected_output_rows"),
            )
        payload_path.unlink(missing_ok=True)
        return result

    def analyze_import_file(self, file_path, header_row=None, column_mapping=None, data_start_row=None):
        if not str(file_path).lower().endswith(".csv"):
            return {
                "can_import": False,
                "has_pricing": False,
                "header_row": 1,
                "data_start_row": 2,
                "columns": [],
                "suggested_mapping": {},
                "mapping_fields": [],
                "missing_required": ["date", "transaction_type", "asset_type", "asset_amount"],
                "header_candidates": [],
                "sample_rows": [],
            }

        return analyze_csv_import(
            file_path,
            header_row=header_row,
            column_mapping=column_mapping,
            data_start_row=data_start_row,
        )

    def import_demo_data(self, transactions, repo_root=None):
        return self._import_demo_files(
            transactions,
            self.DEMO_FILES,
            repo_root=repo_root,
            demo_kind="basic",
        )

    def import_missing_basis_demo(self, transactions, repo_root=None):
        result = self._import_demo_files(
            transactions,
            self.MISSING_BASIS_DEMO_FILES,
            repo_root=repo_root,
            demo_kind="missing_basis",
        )
        result["demo_profile"] = {
            "name": "Missing-basis professional review",
            "asset": "BCH",
            "declared_holdings": "0",
            "guidance": (
                "Next: declare BCH holdings as 0, then continue to Reconcile to review "
                "the partially supported sale and its professional treatment options."
            ),
        }
        return result

    def _import_demo_files(self, transactions, demo_files, repo_root=None, demo_kind="basic"):
        repo_root = Path(repo_root) if repo_root else resource_dir()
        demo_root = repo_root / "demo_data"
        results = []
        total_imported = 0
        total_skipped = 0
        warnings = []

        for demo_file in demo_files:
            source = demo_root / demo_file
            # Bundled resources disappear when the packaged process exits.
            retained_root = Path(self.upload_folder) / "demo_data"
            retained_root.mkdir(parents=True, exist_ok=True)
            retained_source = retained_root / demo_file
            if retained_source.exists() and retained_source.read_bytes() != source.read_bytes():
                retained_source = retained_root / f"{uuid.uuid4().hex}_{demo_file}"
            if not retained_source.exists():
                shutil.copy2(source, retained_source)
            source = retained_source
            import_result = self._transactional_import(str(source), transactions)
            imported_count = import_result.get("imported_count", 0)
            skipped_count = import_result.get("skipped_count", 0)
            result_warnings = import_result.get("warnings", [])
            results.append({
                "file_path": str(source),
                "filename": demo_file,
                "imported_count": imported_count,
                "skipped_count": skipped_count,
                "warnings": result_warnings,
            })
            total_imported += imported_count
            total_skipped += skipped_count
            warnings.extend(result_warnings)

        return {
            "imported_count": total_imported,
            "skipped_count": total_skipped,
            "warnings": warnings,
            "files": results,
            "demo": True,
            "demo_kind": demo_kind,
        }

    def _mapping_required_result(self, file_path, analysis, message=None):
        return {
            "file_path": file_path,
            "imported_count": 0,
            "skipped_count": 0,
            "warnings": [
                message or (
                    "Column review needed. BasisTrace could not confidently identify the "
                    "required import columns. Choose the header row and map the "
                    "columns below."
                )
            ],
            "mapping_required": True,
            "mapping": analysis,
        }

    def _detect_precommit_overlap(self, file_path, analysis, transactions, return_preview=False):
        from collections import Counter
        from app.services.folder_import_service import (
            _assets_overlap,
            _event_multiset_key,
            _exchange_family,
            _existing_source_profiles,
            _ranges_overlap,
        )
        from date_parsing import parse_gainz_datetime

        profiles = _existing_source_profiles(transactions)
        if not profiles:
            return (None, None) if return_preview else None

        fmt = str(analysis.get("detected_format") or "").strip().lower()
        family = _exchange_family(fmt)
        if not family:
            return (None, None) if return_preview else None

        same_family_profiles = [
            p for p in profiles
            if p["family"] == family and Path(p["source"]).name.lower() != Path(str(file_path)).name.lower()
        ]
        if not same_family_profiles:
            return (None, None) if return_preview else None

        candidate_dates = []
        candidate_assets = set()
        candidate_keys = Counter()
        preview_summary = None

        normalized_rows = analysis.get("_normalized_rows")
        if normalized_rows:
            for row in normalized_rows:
                sym = str(row.get("symbol") or "").strip().upper()
                if sym:
                    candidate_assets.add(sym)
                raw_ts = row.get("time_stamp")
                try:
                    ts = raw_ts if hasattr(raw_ts, "date") else parse_gainz_datetime(str(raw_ts or ""))
                except Exception:
                    ts = None
                if ts is not None:
                    candidate_dates.append(ts.date())
                    key = _event_multiset_key(ts, sym, row.get("quantity", 0))
                    if key is not None:
                        candidate_keys[key] += 1
        else:
            staged = copy.copy(transactions)
            staged.transactions = []
            staged.import_warnings = []
            staged.import_warning_reviews = []
            staged.import_receipts = []
            staged.last_import_result = {}
            staged.save = lambda description=None: None
            try:
                imported_count, skipped_count = import_transactions(
                    str(file_path),
                    staged,
                    header_row=analysis.get("header_row", 1),
                    data_start_row=analysis.get("data_start_row"),
                )
            except Exception:
                return (None, None) if return_preview else None
            type_counts = Counter()
            qty_totals = {}
            for tx in staged.transactions:
                sym = str(getattr(tx, "symbol", "") or "").strip().upper()
                ttype = str(getattr(tx, "trans_type", "") or "").strip().capitalize()
                if sym:
                    candidate_assets.add(sym)
                if ttype:
                    type_counts[ttype] += 1
                qty_key = f"{sym}:{ttype}"
                qty_totals[qty_key] = round(qty_totals.get(qty_key, 0.0) + float(getattr(tx, "quantity", 0.0) or 0.0), 8)
                ts = getattr(tx, "time_stamp", None)
                if ts is not None:
                    candidate_dates.append(ts.date())
                    key = _event_multiset_key(ts, sym, getattr(tx, "quantity", 0))
                    if key is not None:
                        candidate_keys[key] += 1
            preview_summary = {
                "source_format": fmt,
                "source_rows": imported_count + skipped_count,
                "skipped_source_rows": skipped_count,
                "output_rows": imported_count,
                "row_counts_by_type": dict(type_counts),
                "quantity_totals_by_asset_and_type": qty_totals,
                "warning_count": len(staged.import_warnings),
            }

        if not candidate_dates:
            return (None, preview_summary) if return_preview else None

        bounds = (min(candidate_dates), max(candidate_dates))
        match = next(
            (
                p for p in same_family_profiles
                if _ranges_overlap(bounds, p["bounds"]) and _assets_overlap(candidate_assets, p.get("assets"))
            ),
            None,
        )
        if match is None:
            return (None, preview_summary) if return_preview else None

        coincidences = sum(min(count, match["keys"].get(k, 0)) for k, count in candidate_keys.items())
        overlap_info = {
            "existing_label": match["label"],
            "candidate_label": Path(str(file_path)).name,
            "candidate_coverage": f"{bounds[0].isoformat()} to {bounds[1].isoformat()}",
            "existing_coverage": f"{match['bounds'][0].isoformat()} to {match['bounds'][1].isoformat()}",
            "candidate_coincidences": coincidences,
            "message": (
                f"Possible overlap with already-imported {match['label']} "
                f"({match['bounds'][0].isoformat()} to {match['bounds'][1].isoformat()}). "
                + (f"Found {coincidences} candidate timing/asset/quantity coincidence(s). " if coincidences else "")
                + "Importing overlapping exports from the same exchange can double-count transactions. "
                "Review carefully before confirming, or click Cancel to leave your active revision unchanged."
            ),
        }
        return (overlap_info, preview_summary) if return_preview else overlap_info

    def _native_preview_required_result(self, file_path, analysis, overlap_warning=None, standard_preview=False):
        payload_path = self._write_native_payload(
            file_path,
            analysis,
            is_standard_overlap_preview=standard_preview,
        )
        result = {
            "file_path": file_path,
            "imported_count": 0,
            "skipped_count": 0,
            "warnings": [],
            "native_preview_required": True,
            "detected_format": analysis.get("detected_format"),
            "header_row": analysis.get("header_row", 1),
            "data_start_row": analysis.get("data_start_row", 2),
            "import_preview": analysis.get("import_preview", {}),
            "_prepared_payload_path": str(payload_path),
        }
        if overlap_warning:
            result["overlap_warning"] = overlap_warning
        return result

    def _write_native_payload(self, file_path, analysis, is_standard_overlap_preview=False):
        os.makedirs(self.upload_folder, exist_ok=True)
        payload_path = Path(self.upload_folder) / f".gainz-import-preview-{uuid.uuid4().hex}.json"
        payload = {
            "source_path": str(Path(file_path).resolve()),
            "source_sha256": analysis.get("_source_sha256") or _file_sha256(file_path),
            "detected_format": analysis.get("detected_format"),
            "header_row": analysis.get("header_row", 1),
            "data_start_row": analysis.get("data_start_row", 2),
            "expected_output_rows": (analysis.get("import_preview") or {}).get("output_rows", 0),
            "rows": analysis.get("_normalized_rows") or [],
            "is_standard_overlap_preview": bool(is_standard_overlap_preview),
        }
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=True, default=str, allow_nan=False),
            encoding="utf-8",
        )
        return payload_path

    def _transactional_import(
        self,
        file_path,
        transactions,
        *,
        header_row=1,
        column_mapping=None,
        data_start_row=None,
        prepared_rows=None,
        prepared_format=None,
        expected_output_rows=None,
        mapping_review=None,
    ):
        """Stage an import and publish it only when the normalized rows commit cleanly."""
        if prepared_rows is not None:
            preflight_error = self._prepared_rows_preflight_error(prepared_rows)
            if preflight_error:
                result = self._source_failure_result(
                    file_path,
                    expected_output_rows,
                    preflight_error,
                )
                transactions.last_import_result = result
                return result

        staged = copy.copy(transactions)
        staged.transactions = list(getattr(transactions, "transactions", []) or [])
        staged.import_warnings = list(getattr(transactions, "import_warnings", []) or [])
        staged.import_warning_reviews = list(
            getattr(transactions, "import_warning_reviews", []) or []
        )
        staged.import_receipts = list(getattr(transactions, "import_receipts", []) or [])
        staged.last_import_result = dict(getattr(transactions, "last_import_result", {}) or {})
        staged.save = lambda description=None: None

        clear_import_warnings_for_source(staged, file_path)
        imported_count, skipped_count = import_transactions(
            file_path,
            staged,
            header_row=header_row,
            column_mapping=column_mapping,
            data_start_row=data_start_row,
            prepared_rows=prepared_rows,
            prepared_format=prepared_format,
        )
        staged_result = dict(getattr(staged, "last_import_result", {}) or {})
        if mapping_review:
            analysis, count, confirmation = mapping_review
            preview = review_rows(file_path, transactions, analysis, column_mapping, staged_result, count, confirmation)
            if preview is not None:
                return preview
        skipped_rows = staged_result.get("skipped_rows", []) or []
        fatal_rows = [row for row in skipped_rows if row.get("affects_calculations")]
        duplicate_rows = [
            row for row in skipped_rows
            if str(row.get("reason") or "").startswith("Duplicate or companion-source")
        ]
        committed_or_duplicate = imported_count + len(duplicate_rows)
        preview_mismatch = (
            expected_output_rows is not None
            and committed_or_duplicate != int(expected_output_rows)
        )
        zero_row_failure = (
            imported_count == 0
            and not duplicate_rows
            and (fatal_rows or staged_result.get("warnings"))
        )

        strict_preview_failure = prepared_rows is not None and (fatal_rows or preview_mismatch)
        if strict_preview_failure or zero_row_failure:
            detail = (
                "The reviewed preview could not be committed without parse or row-count differences."
                if strict_preview_failure
                else "The source did not produce any valid transactions."
            )
            result = self._source_failure_result(
                file_path,
                expected_output_rows,
                detail,
            )
            transactions.last_import_result = result
            return result

        retry_receipts = staged_result.get("import_receipts") or []
        prior_receipts = [
            row for row in getattr(transactions, "import_receipts", []) or []
            if Path(row.get("source") or "") == Path(file_path)
        ]
        def source_settings(rows):
            return {
                (row.get("source_sha256"), str(row.get("header_row")), str(row.get("data_start_row")),
                 row.get("column_mapping_json"))
                for row in rows
            }

        # A retry receipt describes this attempt, not the original import or its review decisions.
        unchanged_retry = (not imported_count and duplicate_rows and not fatal_rows
                           and retry_receipts and retry_receipts[0].get("source_sha256")
                           and source_settings(prior_receipts) == source_settings(retry_receipts))
        if not unchanged_retry:
            for attribute in ("transactions", "import_warnings", "import_warning_reviews", "import_receipts"):
                setattr(transactions, attribute, getattr(staged, attribute))
        transactions.last_import_result = staged_result

        if imported_count:
            transactions.save(description=f"Imported from {os.path.basename(str(file_path))}")

        result = dict(getattr(transactions, "last_import_result", {}) or {})
        result.setdefault("file_path", str(file_path))
        result.setdefault("imported_count", imported_count)
        result.setdefault("skipped_count", skipped_count)
        result["transactional_commit"] = True
        result["rollback_complete"] = False
        return result

    @staticmethod
    def _prepared_rows_preflight_error(rows):
        for index, row in enumerate(rows, start=1):
            if str(row.get("Skip Reason") or "").strip():
                continue
            source_row = row.get("Source Row") or index
            asset = normalize_asset_symbol(row.get("Asset Type"))
            transaction_type = standardize_transaction_type(row.get("Transaction Type"))
            quantity = abs(parse_quantity_value(row.get("Asset Amount")))
            if not asset:
                return f"Reviewed row {source_row} has no crypto asset."
            if transaction_type not in {"Buy", "Sell", "Send", "Receive"}:
                return f"Reviewed row {source_row} has unsupported type '{row.get('Transaction Type')}'."
            if quantity <= 0:
                return f"Reviewed row {source_row} has no positive asset quantity."
            try:
                parse_gainz_datetime(row.get("Date"))
            except (TypeError, ValueError, OverflowError):
                return f"Reviewed row {source_row} has an invalid date/time value."
        return ""

    @staticmethod
    def _source_failure_result(file_path, expected_output_rows, detail):
        source_name = os.path.basename(str(file_path))
        warning = (
            f"BasisTrace did not import {source_name}. {detail} No transactions, row warnings, "
            "or revision were saved. Review the source format and retry."
        )
        return {
            "file_path": str(file_path),
            "imported_count": 0,
            "skipped_count": 0,
            "warnings": [warning],
            "source_failure": True,
            "rollback_complete": True,
            "persistent_warnings_added": 0,
            "expected_output_rows": expected_output_rows,
        }
