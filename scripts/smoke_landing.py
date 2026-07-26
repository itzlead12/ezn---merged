"""Smoke test for the public landing page."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402


def main() -> None:
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    # Ensure we are logged out
    client.get("/logout", follow_redirects=True)
    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)

    for needle in [
        "EZN",
        "Sign language translation",
        "How it works",
        "Amharic",
        "Afaan Oromoo",
        "Fayda",
        "Telebirr",
        "Kaleab Mekasha",
        "Paulos Berihun",
        "Backend",
        "Business model",
        "API keys",
        "B2B",
        "B2C",
        "theme-toggle",
        "MInT",
        "Ethio Telecom",
        "Cursor",
        "Daily",
        "Enterprise",
        "FAQ",
        "Start translating",
        "landing.css",
        "img/team/paulos.png",
    ]:
        assert needle in html, f"missing: {needle}"

    assert (ROOT / "static" / "img" / "partners" / "telebirr.svg").is_file()
    assert (ROOT / "static" / "img" / "partners" / "fayda.png").is_file()
    assert (ROOT / "static" / "img" / "partners" / "cursor.svg").is_file()
    assert (ROOT / "static" / "img" / "partners" / "mint.svg").is_file()
    assert (ROOT / "static" / "img" / "partners" / "ethio-telecom.svg").is_file()
    assert (ROOT / "static" / "img" / "team" / "paulos.png").is_file()

    print("ALL LANDING SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
