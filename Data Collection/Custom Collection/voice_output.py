"""
Text-to-speech for offline EthSL detection demos.

Uses pyttsx3 when installed; falls back to Windows SAPI via PowerShell.
"""

from __future__ import annotations

import subprocess
import sys
import threading

_lock = threading.Lock()
_engine = None
_engine_failed = False


def label_to_speech(label: str) -> str:
    """Map a classifier / Gemini label to a short spoken phrase."""
    text = (label or "").strip()
    if not text:
        return ""
    key = text.upper()
    phrases = {
        "YES": "Yes",
        "NO": "No",
        "UNKNOWN": "",
        "NO POSE": "",
        "...": "",
        "WAITING...": "",
        "THINKING...": "",
        "API ERROR": "API error",
        "PARSE ERROR": "Parse error",
        "ERROR": "Error",
    }
    if key in phrases:
        return phrases[key]
    # Gemini may return natural words — speak them as-is
    if key.isalpha() and len(text) <= 40:
        return text.title() if text.isupper() else text
    return text


def _init_pyttsx3():
    global _engine, _engine_failed
    if _engine is not None or _engine_failed:
        return _engine
    try:
        import pyttsx3

        _engine = pyttsx3.init()
        _engine.setProperty("rate", 175)
        return _engine
    except Exception:
        _engine_failed = True
        return None


def _speak_windows_sapi(text: str) -> bool:
    if sys.platform != "win32":
        return False
    # Escape for PowerShell single-quoted string
    safe = text.replace("'", "''")
    cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{safe}')"
    )
    flags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        flags = subprocess.CREATE_NO_WINDOW
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            check=False,
            timeout=30,
            creationflags=flags,
        )
        return True
    except Exception:
        return False


def _speak_blocking(text: str) -> bool:
    with _lock:
        engine = _init_pyttsx3()
        if engine is not None:
            try:
                engine.say(text)
                engine.runAndWait()
                return True
            except Exception:
                pass
        return _speak_windows_sapi(text)


def speak(text: str, *, block: bool = False) -> bool:
    """Speak text aloud. Non-blocking by default so the camera loop stays smooth."""
    phrase = label_to_speech(text)
    if not phrase:
        return False

    if block:
        return _speak_blocking(phrase)

    threading.Thread(target=_speak_blocking, args=(phrase,), daemon=True).start()
    return True
