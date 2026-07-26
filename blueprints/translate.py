"""In-call sign→text API + speech keyword→avatar clip lookup."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from services import avatar_keyword, translate_service
from utils.decorators import email_verified_required

translate_bp = Blueprint("translate", __name__)


def _user_role() -> str | None:
    user = g.get("user")
    if not user:
        return None
    try:
        return user["role"]
    except (KeyError, IndexError, TypeError):
        return None


@translate_bp.route("/api/translate/predict", methods=["POST"])
@email_verified_required
def predict():
    role = _user_role()
    if role == "hearing":
        return jsonify(
            {
                "ok": False,
                "error": "Sign recognition is for Deaf users. Use speech→avatar instead.",
            }
        ), 403

    image = request.files.get("frame") or request.files.get("image")
    if image:
        raw = image.read()
    else:
        raw = request.get_data(cache=False)
    if not raw:
        return jsonify({"ok": False, "error": "No image frame provided."}), 400
    if len(raw) > 4_000_000:
        return jsonify({"ok": False, "error": "Frame too large."}), 400

    model = request.form.get("model") or request.args.get("model")
    result = translate_service.predict_from_image_bytes(raw, model=model)
    status = 200 if result.get("ok") else 503
    return jsonify(result), status


@translate_bp.route("/api/avatar/resolve", methods=["POST"])
@email_verified_required
def avatar_resolve():
    """Match spoken/typed text to avatar clips in static/avatar_clips/."""
    role = _user_role()
    if role == "deaf":
        return jsonify(
            {
                "ok": False,
                "error": "Speech→avatar is for Hearing users. Use hand recognition instead.",
            }
        ), 403

    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or request.form.get("text") or "").strip()
    if not text:
        return jsonify({"ok": False, "error": "No text provided."}), 400
    if len(text) > 2000:
        return jsonify({"ok": False, "error": "Text too long."}), 400

    result = avatar_keyword.process_utterance(text)
    return jsonify(result)


@translate_bp.route("/api/avatar/clips", methods=["GET"])
@email_verified_required
def avatar_clips():
    return jsonify({"ok": True, "clips": avatar_keyword.list_available_clips()})


@translate_bp.route("/api/translate/models", methods=["GET", "POST"])
@email_verified_required
def models():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        model_id = str(data.get("model") or request.form.get("model") or "")
        ok, err = translate_service.set_active_model(model_id)
        if not ok:
            return jsonify({"ok": False, "error": err}), 400
    return jsonify(
        {
            "ok": True,
            "active": translate_service.get_active_model(),
            "models": translate_service.list_models(),
            "ready": translate_service.available(),
        }
    )


@translate_bp.route("/api/translate/status")
@email_verified_required
def status():
    ok, err = translate_service.ensure_ready()
    return jsonify(
        {
            "ok": ok,
            "error": err,
            "active": translate_service.get_active_model(),
            "models": translate_service.list_models(),
        }
    )
