"""
Sign → text for in-call translation.

Uses Data Collection Custom Collection landmark + RF pipeline by default.
Optional Gemini vision model when GEMINI_API_KEY is set.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import logging
import os
import sys
import threading
from collections import Counter, deque
from pathlib import Path
from typing import Any

import numpy as np
import requests

logger = logging.getLogger(__name__)

COLLECTION_DIR = (
    Path(__file__).resolve().parent.parent
    / "Data Collection"
    / "Custom Collection"
)

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
]

# Match detect.py smoothing; short window suits ~750ms call polls.
_SMOOTH_WINDOW = 5
_MIN_SMOOTH_CONF = 0.45

_lock = threading.Lock()
_ready = False
_error: str | None = None
_clf = None
_pose_detector = None
_hand_detector = None
_normalize_vector = None
_extract_features = None
_label_to_speech = None
_current_model = "rf"
_pred_buffer: deque[str] = deque(maxlen=_SMOOTH_WINDOW)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    if str(COLLECTION_DIR) not in sys.path:
        sys.path.insert(0, str(COLLECTION_DIR))
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def list_models() -> list[dict[str, Any]]:
    models = [
        {
            "id": "rf",
            "name": "Local RF (YES / NO)",
            "description": "On-device EthSL recognition from pose + hand landmarks",
            "available": True,
            "preview": False,
        }
    ]
    gemini_ok = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    models.append(
        {
            "id": "gemini",
            "name": "Gemini EthSL",
            "description": "Cloud vision assist for broader sign coverage",
            "available": gemini_ok,
            "preview": False,
        }
    )
    return models


def get_active_model() -> str:
    return _current_model


def set_active_model(model_id: str) -> tuple[bool, str | None]:
    global _current_model
    model_id = (model_id or "rf").strip().lower()
    allowed = {m["id"]: m for m in list_models()}
    if model_id not in allowed:
        return False, "Unknown model."
    if not allowed[model_id]["available"]:
        return False, "Model unavailable. Set GEMINI_API_KEY for Gemini."
    _current_model = model_id
    _pred_buffer.clear()
    return True, None


def ensure_ready() -> tuple[bool, str | None]:
    """Lazy-load OpenCV detectors + RF model from Data Collection."""
    global _ready, _error, _clf, _pose_detector, _hand_detector
    global _normalize_vector, _extract_features, _label_to_speech

    if _ready:
        return True, None
    if _error:
        return False, _error

    with _lock:
        if _ready:
            return True, None
        if _error:
            return False, _error
        try:
            if str(COLLECTION_DIR) not in sys.path:
                sys.path.insert(0, str(COLLECTION_DIR))

            for key in ("pose_estimation", "voice_output", "detect"):
                if key in sys.modules:
                    mod_file = getattr(sys.modules[key], "__file__", "") or ""
                    if "Custom Collection" not in mod_file.replace("\\", "/"):
                        del sys.modules[key]

            detect_mod = _load_module(
                "ezn_collection_detect", COLLECTION_DIR / "detect.py"
            )
            pose_mod = sys.modules.get("pose_estimation")
            voice_mod = sys.modules.get("voice_output")
            if pose_mod is None:
                pose_mod = _load_module(
                    "pose_estimation", COLLECTION_DIR / "pose_estimation.py"
                )
            if voice_mod is None:
                voice_mod = _load_module(
                    "voice_output", COLLECTION_DIR / "voice_output.py"
                )

            _normalize_vector = detect_mod.normalize_vector
            _extract_features = pose_mod.extract_features
            _label_to_speech = voice_mod.label_to_speech

            model_path = COLLECTION_DIR / "rf_model.pkl"
            csv_path = COLLECTION_DIR / "dataset.csv"
            detect_mod.MODEL_FILE = str(model_path)
            detect_mod.CSV_FILE = str(csv_path)
            _clf = detect_mod.load_or_train_model()
            if _clf is None:
                raise RuntimeError("Could not load or train RF model.")

            from cvzone.HandTrackingModule import HandDetector
            from cvzone.PoseModule import PoseDetector

            _pose_detector = PoseDetector(
                staticMode=True,
                modelComplexity=1,
                smoothLandmarks=False,
                detectionCon=0.5,
                trackCon=0.5,
                useThread=False,
                skipFrames=1,
            )
            _hand_detector = HandDetector(
                staticMode=True,
                maxHands=2,
                modelComplexity=1,
                detectionCon=0.5,
                minTrackCon=0.5,
            )
            _ready = True
            logger.info("Translate service ready (Data Collection RF model).")
            return True, None
        except Exception as exc:
            _error = str(exc)
            logger.exception("Translate service failed to initialize")
            return False, _error


def _serialize_hands(
    hands: list,
    *,
    frame_width: int | None = None,
    unflip_x: bool = False,
) -> list[dict[str, Any]]:
    """Serialize landmarks. If unflip_x, map coords back to the unmirrored capture."""
    out = []
    for hand in hands or []:
        lm = hand.get("lmList") or []
        pts = []
        for p in lm:
            if len(p) < 2:
                continue
            x = float(p[0])
            y = float(p[1])
            z = float(p[2]) if len(p) > 2 else 0.0
            if unflip_x and frame_width:
                x = float(frame_width - 1) - x
            pts.append([x, y, z])
        out.append(
            {
                "type": hand.get("type") or "",
                "points": pts,
                "connections": HAND_CONNECTIONS,
            }
        )
    return out


def _smooth_label(raw_label: str, confidence: float) -> tuple[str | None, float]:
    """Majority-vote recent RF labels (same idea as detect.py)."""
    if confidence < _MIN_SMOOTH_CONF:
        _pred_buffer.clear()
        return None, confidence

    _pred_buffer.append(raw_label)
    if len(_pred_buffer) < max(3, _SMOOTH_WINDOW // 2 + 1):
        return None, confidence

    label, votes = Counter(_pred_buffer).most_common(1)[0]
    need = max(2, (len(_pred_buffer) + 1) // 2)
    if votes < need:
        return None, confidence
    return str(label), confidence


def _predict_rf(frame) -> dict[str, Any]:
    import cv2

    # Collection + detect.py always mirror before landmarks/features.
    # Browser capture is unmirrored; flip here so RF sees matching coords.
    h, w = frame.shape[:2]
    frame = cv2.flip(frame, 1)

    pose_out = _pose_detector.findPose(frame, draw=False)
    frame = pose_out[0] if isinstance(pose_out, tuple) else pose_out
    pose_lmList, _ = _pose_detector.findPosition(frame, draw=False)
    hands, _ = _hand_detector.findHands(frame, draw=False, flipType=False)
    features = _extract_features(pose_lmList, hands)
    # Overlay sits on CSS-mirrored local video → send unmirrored landmark x.
    hand_payload = _serialize_hands(hands, frame_width=w, unflip_x=True)

    is_active = any(v != 0.0 for v in features[:99])
    if not is_active or len(features) != 225:
        _pred_buffer.clear()
        return {
            "ok": True,
            "model": "rf",
            "label": None,
            "text": "",
            "confidence": 0.0,
            "hands": len(hands),
            "pose": bool(pose_lmList),
            "tracking": {"hands": hand_payload},
        }

    normalized = _normalize_vector(features)
    proba = _clf.predict_proba([normalized])[0]
    pred_idx = int(np.argmax(proba))
    raw_label = str(_clf.classes_[pred_idx])
    confidence = float(proba[pred_idx])
    label, confidence = _smooth_label(raw_label, confidence)
    text = (_label_to_speech(label) or label) if label else ""

    return {
        "ok": True,
        "model": "rf",
        "label": label,
        "text": text,
        "confidence": round(confidence, 4),
        "raw_label": raw_label,
        "hands": len(hands),
        "pose": True,
        "tracking": {"hands": hand_payload},
    }


def _predict_gemini(frame, image_bytes: bytes) -> dict[str, Any]:
    import cv2

    # Still run hand tracking for overlay even when classifying with Gemini.
    # Mirror like the RF path so landmark geometry matches the training view;
    # unflip x for the CSS-mirrored local preview overlay.
    h, w = frame.shape[:2]
    frame = cv2.flip(frame, 1)
    pose_out = _pose_detector.findPose(frame, draw=False)
    frame = pose_out[0] if isinstance(pose_out, tuple) else pose_out
    pose_lmList, _ = _pose_detector.findPosition(frame, draw=False)
    hands, _ = _hand_detector.findHands(frame, draw=False, flipType=False)
    hand_payload = _serialize_hands(hands, frame_width=w, unflip_x=True)

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {"ok": False, "error": "GEMINI_API_KEY is not set."}

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    prompt = (
        "You are an expert in Ethiopian Sign Language (EthSL). "
        "Identify the sign and return ONLY JSON: "
        '{"sign":"YES","confidence":"0.92","description":"..."} '
        "If unclear use UNKNOWN."
    )
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                    {"text": prompt},
                ],
            }
        ]
    }
    try:
        response = requests.post(url, json=payload, timeout=20)
        response.raise_for_status()
        data = response.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        parsed = json.loads(text.strip())
        sign = str(parsed.get("sign") or "UNKNOWN")
        conf_raw = str(parsed.get("confidence") or "0")
        conf = conf_raw.replace("%", "").strip()
        try:
            confidence = float(conf)
            if confidence > 1:
                confidence = confidence / 100.0
        except ValueError:
            confidence = 0.0
        spoken = _label_to_speech(sign) or sign
        if sign.upper() == "UNKNOWN":
            spoken = ""
        return {
            "ok": True,
            "model": "gemini",
            "label": sign,
            "text": spoken,
            "confidence": round(confidence, 4),
            "description": parsed.get("description") or "",
            "hands": len(hands),
            "pose": bool(pose_lmList),
            "tracking": {"hands": hand_payload},
        }
    except Exception as exc:
        logger.warning("Gemini predict failed: %s", exc)
        return {
            "ok": False,
            "error": f"Gemini error: {exc}",
            "tracking": {"hands": hand_payload},
            "hands": len(hands),
        }


def predict_from_image_bytes(
    image_bytes: bytes,
    *,
    model: str | None = None,
) -> dict[str, Any]:
    ok, err = ensure_ready()
    if not ok:
        return {"ok": False, "error": err or "Translate service unavailable."}

    try:
        import cv2
    except ImportError:
        return {"ok": False, "error": "OpenCV is not installed on the server."}

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        return {"ok": False, "error": "Could not decode image."}

    model_id = (model or _current_model or "rf").strip().lower()
    if model_id == "gemini":
        with _lock:
            return _predict_gemini(frame, image_bytes)

    with _lock:
        return _predict_rf(frame)


def available() -> bool:
    ok, _ = ensure_ready()
    return ok
