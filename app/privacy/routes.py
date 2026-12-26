import os
import subprocess
import sys
from pathlib import Path

from flask import Response, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import login_required

from app.services.local_ai_service import (
    ABSTENTION_MESSAGE,
    TAX_ADVICE_REFUSAL_MESSAGE,
    answer_movement_question,
    get_local_ai_status,
    is_disallowed_tax_advice_query,
    retrieve_local_guide_excerpts,
)
from app.services.synthetic_fixture_service import BLANK_TEMPLATE_CSV, build_synthetic_fixture
from runtime_paths import data_dir

from . import blueprint


def _path_for_display(path):
    return str(Path(path).expanduser().resolve())


def _local_storage_rows():
    return [
        {
            "label": "Local data folder",
            "path": _path_for_display(data_dir()),
            "detail": "Runtime data location for packaged or source-run BasisTrace.",
        },
        {
            "label": "Database",
            "path": _path_for_display(Path(current_app.config["INSTANCE_PATH"]) / "database.db"),
            "detail": "Local users and app metadata. The UI password is hashed here.",
        },
        {
            "label": "Imported file copies",
            "path": _path_for_display(current_app.config["UPLOAD_FOLDER"]),
            "detail": "CSV uploads copied for local import review.",
        },
        {
            "label": "Revision saves",
            "path": _path_for_display(data_dir() / "saves"),
            "detail": "Human-readable xlsx save revisions.",
        },
        {
            "label": "Workbook exports",
            "path": _path_for_display(current_app.config["EXPORT_FOLDER"]),
            "detail": "Generated Excel workbooks.",
        },
        {
            "label": "Audit packets",
            "path": _path_for_display(current_app.config["AUDIT_PACKET_FOLDER"]),
            "detail": "Generated packet folders, reports, manifests, and selected source copies.",
        },
    ]


def _open_folder(path):
    path = Path(path).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)

    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
        return

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)])


@blueprint.route('/', methods=['GET'])
@login_required
def index():
    return render_template(
        'privacy.html',
        storage_rows=_local_storage_rows(),
        opened=request.args.get("opened"),
        local_ai=get_local_ai_status(),
    )


@blueprint.route('/open_data_folder', methods=['POST'])
@login_required
def open_data_folder():
    _open_folder(data_dir())
    return redirect(url_for('privacy_blueprint.index', opened=1))


@blueprint.route('/synthetic_fixture/preview', methods=['POST'])
@login_required
def synthetic_fixture_preview():
    upload = request.files.get('source_csv')
    raw = upload.read(2 * 1024 * 1024 + 1) if upload else b""
    fixture = build_synthetic_fixture(raw)
    return render_template(
        'privacy.html',
        storage_rows=_local_storage_rows(),
        opened=None,
        synthetic_fixture=fixture,
        local_ai=get_local_ai_status(),
    )


@blueprint.route('/synthetic_fixture/download', methods=['POST'])
@login_required
def synthetic_fixture_download():
    csv_text = str(request.form.get('csv_text') or '').strip()
    if not csv_text:
        csv_text = BLANK_TEMPLATE_CSV
    return Response(
        csv_text + ("\n" if not csv_text.endswith("\n") else ""),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="basistrace-synthetic-support-fixture.csv"'
        },
    )


@blueprint.route('/local_ai_ask', methods=['POST'])
@login_required
def local_ai_ask():
    data = request.get_json(silent=True) or {}
    question = str(data.get('question') if isinstance(data, dict) and 'question' in data else (request.form.get('question') or '')).strip()
    if not question:
        return jsonify({
            "supported": False,
            "abstained": True,
            "answer": ABSTENTION_MESSAGE,
            "citations": [],
            "guides": [],
            "mode": "empty",
        })

    disallowed, refusal_reason = is_disallowed_tax_advice_query(question)
    if disallowed:
        return jsonify({
            "supported": False,
            "abstained": True,
            "refused": True,
            "reason": refusal_reason,
            "answer": TAX_ADVICE_REFUSAL_MESSAGE,
            "citations": [],
            "guides": [],
            "mode": "refused",
        })

    guides = retrieve_local_guide_excerpts(question, limit=3)
    if get_local_ai_status()["ready"]:
        result = answer_movement_question(question, {})
        result["guides"] = guides
        result["mode"] = "local_llm"
        return jsonify(result)

    if guides:
        return jsonify({
            "supported": True,
            "abstained": False,
            "answer": f"Matched {len(guides)} local offline guide(s). Optional local LLM synthesis is off.",
            "citations": [{"type": "guide", "ref": f"guide:{g['guide_slug']}"} for g in guides],
            "guides": guides,
            "mode": "local_guides",
        })

    return jsonify({
        "supported": False,
        "abstained": True,
        "answer": ABSTENTION_MESSAGE,
        "citations": [],
        "guides": [],
        "mode": "local_guides",
    })
