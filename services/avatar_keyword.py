"""
Speech keyword → EthSL avatar clip resolver / player.

Drop sign clips into ``static/avatar_clips/`` named after the keyword:
  yes.mp4, no.mp4, hello.webm, thank_you.mp4

Hearing users speak → we match keywords → play / return that clip for Deaf peers.

CLI demo (mic listen + OpenCV playback)::

    python -m services.avatar_keyword
    python -m services.avatar_keyword --text "yes please"
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
CLIPS_DIR = ROOT / "static" / "avatar_clips"
CLIP_EXTENSIONS = (".mp4", ".webm", ".mov", ".gif")

# Aliases → clip stem. Expand as the vocabulary grows.
KEYWORD_ALIASES: dict[str, str] = {
    "yes": "yes",
    "yeah": "yes",
    "yep": "yes",
    "ok": "yes",
    "okay": "yes",
    "no": "no",
    "nope": "no",
    "hello": "hello",
    "hi": "hello",
    "hey": "hello",
    "thanks": "thank_you",
    "thank": "thank_you",
    "thankyou": "thank_you",
    "thank_you": "thank_you",
}


def normalize_keyword(raw: str) -> str:
    text = (raw or "").strip().lower()
    text = text.replace("-", "_").replace(" ", "_")
    text = re.sub(r"[^a-z0-9_]", "", text)
    return text


def clips_dir() -> Path:
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    return CLIPS_DIR


def list_available_clips() -> list[dict[str, str]]:
    """Return clip stems present on disk."""
    out: list[dict[str, str]] = []
    folder = clips_dir()
    for path in sorted(folder.iterdir()) if folder.exists() else []:
        if path.is_file() and path.suffix.lower() in CLIP_EXTENSIONS:
            out.append(
                {
                    "keyword": path.stem.lower(),
                    "filename": path.name,
                    "url": f"/static/avatar_clips/{path.name}",
                }
            )
    return out


def resolve_clip(keyword: str) -> Path | None:
    """Find a video file whose stem matches the keyword (or alias)."""
    stem = normalize_keyword(keyword)
    if not stem:
        return None
    stem = KEYWORD_ALIASES.get(stem, stem)
    folder = clips_dir()
    for ext in CLIP_EXTENSIONS:
        candidate = folder / f"{stem}{ext}"
        if candidate.is_file():
            return candidate
    # Fallback: any file whose stem equals stem (case-insensitive)
    if folder.exists():
        for path in folder.iterdir():
            if (
                path.is_file()
                and path.suffix.lower() in CLIP_EXTENSIONS
                and path.stem.lower() == stem
            ):
                return path
    return None


def clip_public_url(path: Path) -> str:
    return f"/static/avatar_clips/{path.name}"


def match_keywords(text: str) -> list[dict[str, Any]]:
    """
    Scan spoken / typed text for known keywords that have clips on disk.

    Returns matches in order of first appearance (deduped).
    """
    raw = (text or "").strip().lower()
    if not raw:
        return []

    # Tokenize + keep multi-word phrases from aliases
    tokens = re.findall(r"[a-z0-9_]+", raw.replace("-", " "))
    candidates: list[str] = []
    for i, tok in enumerate(tokens):
        candidates.append(tok)
        if i + 1 < len(tokens):
            candidates.append(f"{tok}_{tokens[i + 1]}")

    seen: set[str] = set()
    matches: list[dict[str, Any]] = []
    for cand in candidates:
        normalized = normalize_keyword(cand)
        stem = KEYWORD_ALIASES.get(normalized, normalized)
        if not stem or stem in seen:
            continue
        path = resolve_clip(stem)
        if path is None:
            continue
        seen.add(stem)
        matches.append(
            {
                "keyword": stem,
                "matched": cand,
                "path": str(path),
                "url": clip_public_url(path),
                "filename": path.name,
            }
        )
    return matches


def process_utterance(text: str) -> dict[str, Any]:
    """API helper: resolve all clips for one utterance."""
    matches = match_keywords(text)
    return {
        "ok": True,
        "text": (text or "").strip(),
        "matches": matches,
        "primary": matches[0] if matches else None,
        "available": list_available_clips(),
    }


def _play_clip_os(path: Path) -> bool:
    """Fallback: open the video with the system default player."""
    import os
    import subprocess

    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
        print(f"Opened in system player: {path.name}")
        return True
    except OSError as exc:
        logger.error("Could not open clip with system player: %s", exc)
        return False


def play_clip(path: Path, *, window_name: str = "EZN Avatar") -> bool:
    """Render a clip in an OpenCV window, or fall back to the OS player."""
    try:
        import cv2
    except ImportError:
        print("OpenCV missing — opening with system player instead.")
        print("(Install with: pip install opencv-python)")
        return _play_clip_os(path)

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        logger.error("Could not open clip with OpenCV: %s", path)
        return _play_clip_os(path)

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    delay = max(1, int(1000 / fps))
    print(f"Playing {path.name} (press q to close)")

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        cv2.imshow(window_name, frame)
        if cv2.waitKey(delay) & 0xFF == ord("q"):
            break

    cap.release()
    try:
        cv2.destroyWindow(window_name)
    except Exception:
        cv2.destroyAllWindows()
    return True


def listen_and_render(*, phrase_time_limit: int = 4) -> None:
    """
    Mic loop: speech → keyword → play matching avatar clip.

    Requires ``SpeechRecognition`` + a microphone. Keywords still come from
    filenames in ``static/avatar_clips/``.
    """
    try:
        import speech_recognition as sr
    except ImportError as exc:
        raise SystemExit(
            "Install SpeechRecognition for mic mode: pip install SpeechRecognition pyaudio"
        ) from exc

    recognizer = sr.Recognizer()
    clips_dir()
    available = list_available_clips()
    print(f"Clips folder: {CLIPS_DIR}")
    print(
        "Available clips:",
        ", ".join(c["keyword"] for c in available) or "(none yet — drop yes.mp4 etc.)",
    )
    print("Listening… say a keyword. Ctrl+C to stop.\n")

    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.6)
            while True:
                print("Speak…")
                try:
                    audio = recognizer.listen(
                        source, timeout=8, phrase_time_limit=phrase_time_limit
                    )
                except sr.WaitTimeoutError:
                    print("(no speech)")
                    continue

                try:
                    text = recognizer.recognize_google(audio)
                except sr.UnknownValueError:
                    print("(unclear)")
                    continue
                except sr.RequestError as exc:
                    print(f"Speech API error: {exc}")
                    time.sleep(1)
                    continue
                except KeyboardInterrupt:
                    raise
                except Exception as exc:  # network blips, etc.
                    print(f"(recognize failed: {exc})")
                    continue

                print(f"Heard: {text}")
                result = process_utterance(text)
                primary = result.get("primary")
                if not primary:
                    print("No matching clip found.")
                    continue
                path = Path(primary["path"])
                print(f"→ {primary['keyword']} ({path.name})")
                play_clip(path)
    except KeyboardInterrupt:
        print("\nStopped.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EZN keyword → avatar clip")
    parser.add_argument(
        "--text",
        help="Resolve keywords from text instead of listening on the mic",
    )
    parser.add_argument(
        "--play",
        action="store_true",
        help="Play the first matched clip (with --text)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List clips in static/avatar_clips",
    )
    args = parser.parse_args(argv)

    if args.list:
        for clip in list_available_clips():
            print(f"{clip['keyword']}: {clip['filename']}")
        return 0

    if args.text is not None:
        result = process_utterance(args.text)
        print(result)
        if not result.get("matches"):
            print(
                f"\nNo clip matched. Put videos in:\n  {CLIPS_DIR}\n"
                "Named like yes.mp4 / no.mp4 / hello.mp4"
            )
        if args.play and result.get("primary"):
            play_clip(Path(result["primary"]["path"]))
        return 0 if result.get("matches") else 1

    listen_and_render()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
