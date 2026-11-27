"""Pomocnicze funkcje tekstowe i normalizacja."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from jobradar.http import HttpError, ensure_public_url
from jobradar.models import Salary, Workplace
from jobradar.normalize import (
    ascii_fold,
    detect_workplace_from_text,
    normalize_city,
    normalize_seniority,
    normalize_workplace,
)
from jobradar.utils import (
    choose_contact_email,
    find_apply_url,
    find_emails,
    format_date,
    html_links,
    is_board_email,
    parse_datetime,
    slugify,
    strip_html,
    truncate,
)


def test_find_emails_filters_boards_and_noreply():
    text = "Wyślij CV na jobs@firma.pl lub noreply@firma.pl. Portal: kontakt@nofluffjobs.com"
    assert find_emails(text) == ["jobs@firma.pl"]


def test_find_emails_deduplicates_and_strips_punctuation():
    text = "a.b@firma.pl, (a.b@firma.pl); c@firma.pl."
    assert find_emails(text) == ["a.b@firma.pl", "c@firma.pl"]


def test_is_board_email():
    assert is_board_email("kontakt@justjoin.it") is True
    assert is_board_email("hr@firma.pl") is False


def test_choose_contact_email_prefers_role_mailbox():
    text = "Kontakt RODO: radek@firma.pl. Aplikuj na career@firma.pl."
    emails = find_emails(text)
    assert choose_contact_email(emails, text) == "career@firma.pl"


def test_choose_contact_email_skips_personal_without_consent():
    text = "Administrator danych: radek@firma.pl"
    assert choose_contact_email(find_emails(text), text) is None
    assert choose_contact_email(find_emails(text), text, allow_personal=True) == "radek@firma.pl"


def test_strip_html():
    html = "<p>Hello <b>world</b></p><script>x()</script><br/>Next"
    assert strip_html(html) == "Hello world\nNext"


def test_salary_monthly_range_for_hourly():
    salary = Salary(min=100, max=150, period="hour", contract="b2b")
    assert salary.monthly_range() == (16_800, 25_200)
    assert "100–150 PLN/h B2B" in salary.describe()


def test_salary_year_to_month():
    salary = Salary(min=240_000, max=240_000, period="year")
    assert salary.monthly_range() == (20_000, 20_000)


def test_parse_datetime_formats():
    assert parse_datetime("2026-11-20").year == 2026
    assert parse_datetime(1_700_000_000_000).year == 2023
    assert parse_datetime("2026-11-20T10:00:00Z").tzinfo is not None
    assert parse_datetime("nie-data") is None


def test_format_date_none():
    assert format_date(None) == "—"


def test_slugify_polish_characters():
    assert slugify("Zażółć gęślą jaźń") == "zazolc-gesla-jazn"
    assert slugify("!!!") == "oferta"


def test_normalize_city_and_workplace():
    assert normalize_city("Gdańsk") == "gdansk"
    assert normalize_city("gdansk") == "gdansk"
    assert normalize_city("Trójmiasto") == "tricity"
    assert normalize_workplace("remote") is Workplace.REMOTE
    assert normalize_workplace("hybrydowa") is Workplace.HYBRID
    assert normalize_workplace("") is Workplace.UNKNOWN


def test_detect_workplace_from_text():
    assert detect_workplace_from_text("Praca w pełni zdalna") is Workplace.REMOTE
    assert detect_workplace_from_text("Model hybrydowy: 2 dni w biurze") is Workplace.HYBRID
    assert detect_workplace_from_text("Praca stacjonarna w Gdańsku") is Workplace.OFFICE


def test_normalize_seniority():
    assert normalize_seniority("Regular") == "mid"
    assert normalize_seniority("Senior .NET Developer") == "senior"
    assert normalize_seniority("Praktykant") == "intern"
    assert normalize_seniority("") == ""


def test_ascii_fold_and_truncate():
    assert ascii_fold("Ćma") == "cma"
    assert truncate("abcdef", 4) == "abc…"
    assert truncate("abc", 10) == "abc"


def test_datetime_is_utc():
    assert parse_datetime(datetime(2026, 1, 1)).tzinfo == UTC


def test_ensure_public_url_blocks_local_and_private():
    ensure_public_url("https://nofluffjobs.com/pl/job/x")
    ensure_public_url("https://8.8.8.8/")
    for url in (
        "http://localhost:8080/x",
        "http://127.0.0.1/x",
        "http://192.168.0.10/x",
        "http://10.0.0.1/x",
        "file:///C:/secret.txt",
        "ftp://example.com/x",
        "http://[::1]/x",
    ):
        with pytest.raises(HttpError):
            ensure_public_url(url)


def test_find_apply_url_prefers_ats_and_ignores_boards():
    text = (
        "Aplikuj: https://justjoin.it/job-offer/x oraz "
        "https://jobs.lever.co/acme/123 oraz https://acme.example/careers"
    )
    assert find_apply_url(text) == "https://jobs.lever.co/acme/123"
    assert find_apply_url("https://justjoin.it/job-offer/x") is None
    assert find_apply_url("Brak linku.") is None


def test_find_apply_url_accepts_new_tab_links_and_strips_punctuation():
    assert find_apply_url("", extra_urls=["https://jobs.smartrecruiters.com/acme/1."]) == (
        "https://jobs.smartrecruiters.com/acme/1"
    )
    assert find_apply_url("", explicit_urls=["https://acme.example/apply/123"]) == "https://acme.example/apply/123"
    assert find_apply_url("", extra_urls=["https://acme.example/o-nas"]) is None


def test_html_links_extracts_href_and_plain_urls():
    html = (
        '<p>Apply: <a href="https://jobs.lever.co/acme/1">Lever</a> '
        "or https://boards.greenhouse.io/acme/jobs/2.</p>"
    )
    assert html_links(html) == [
        "https://jobs.lever.co/acme/1",
        "https://boards.greenhouse.io/acme/jobs/2",
    ]
