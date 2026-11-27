"""Asystent formularzy — test na lokalnym HTML (bez sieci i bez wysyłki)."""
from __future__ import annotations

from pathlib import Path

import pytest

from jobradar.forms import _FILL_JS, _cv_input

playwright_api = pytest.importorskip("playwright.sync_api")

FORM_HTML = """
<!doctype html>
<html lang="pl"><body>
  <form>
    <label>First name <input name="first_name"></label>
    <label>Last name <input name="last_name"></label>
    <label>Email <input type="email" name="email"></label>
    <label>Phone <input type="tel" name="phone"></label>
    <label>Cover letter <textarea name="cover_letter"></textarea></label>
    <input type="file" name="resume">
  </form>
</body></html>
"""

PROFILE = {
    "name": "Jan Kowalski",
    "email": "jan@example.com",
    "phone": "+48 600 000 000",
    "links": {"github": "https://github.com/jan"},
}


def _launch(playwright):
    for channel in ("msedge", "chrome", None):
        try:
            options = {"headless": True}
            if channel:
                options["channel"] = channel
            return playwright.chromium.launch(**options)
        except Exception:
            continue
    pytest.skip("Brak przeglądarki Playwright/Edge do testu formularza")


def test_fill_local_form_and_upload_cv(tmp_path: Path):
    html = tmp_path / "form.html"
    html.write_text(FORM_HTML, encoding="utf-8")
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4 fake")

    with playwright_api.sync_playwright() as playwright:
        browser = _launch(playwright)
        page = browser.new_page()
        page.goto(html.as_uri())

        result = page.evaluate(
            _FILL_JS,
            {"profile": PROFILE, "letter": "Dzień dobry, to jest list motywacyjny."},
        )
        filled = set(result["filled"])
        assert {"first", "last", "email", "phone", "letter"} <= filled
        assert page.input_value("input[name=first_name]") == "Jan"
        assert page.input_value("input[name=last_name]") == "Kowalski"
        assert page.input_value("input[name=email]") == "jan@example.com"
        assert "list motywacyjny" in page.input_value("textarea[name=cover_letter]")

        assert _cv_input(page, cv, print) == "cv.pdf"
        browser.close()


def test_filler_skips_company_and_search_fields(tmp_path: Path):
    html = tmp_path / "form.html"
    html.write_text(
        '<label>Company name <input name="company"></label>'
        '<input type="search" placeholder="Search jobs">'
        '<label>Full name <input name="name"></label>',
        encoding="utf-8",
    )
    with playwright_api.sync_playwright() as playwright:
        browser = _launch(playwright)
        page = browser.new_page()
        page.goto(html.as_uri())
        result = page.evaluate(_FILL_JS, {"profile": PROFILE, "letter": ""})
        assert result["filled"] == ["name"]
        assert page.input_value("input[name=company]") == ""
        assert page.input_value("input[name=name]") == "Jan Kowalski"
        browser.close()
