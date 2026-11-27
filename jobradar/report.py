"""Raport HTML (self-contained) oraz tekstowe podsumowanie w konsoli."""
from __future__ import annotations

import os
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from .db import OfferRecord
from .labels import status_label, workplace_label
from .models import Workplace
from .normalize import normalize_city
from .utils import fold_pl, relative_days

_APPLICATION_STATUSES = ("prepared", "approved", "sent", "manual", "failed")


def _status_chip(status: str) -> str:
    label = status_label(status)
    return f'<span class="chip chip-{escape(status)}">{escape(label)}</span>'


def _score_badge(record: OfferRecord) -> str:
    if record.status == "rejected":
        return '<span class="muted" title="Oferta odrzucona przez filtry — nie liczono dopasowania">—</span>'
    tier = "high" if record.score >= 80 else "mid" if record.score >= 65 else "low"
    title = (
        "Oferta wygasła — nie ma jej już na portalu"
        if record.status == "expired"
        else f"Dopasowanie do profilu: {record.score}/100"
    )
    return (
        f'<span class="score-badge" data-tier="{tier}" '
        f'title="{title}">{record.score}</span>'
    )


def _salary(record: OfferRecord) -> str:
    salary = record.offer.salary
    return escape(salary.describe()) if salary else '<span class="muted">—</span>'


def _published(record: OfferRecord) -> str:
    published = record.offer.published_at
    if not published:
        return '<span class="muted">—</span>'
    iso = published.strftime("%Y-%m-%d")
    days = relative_days(published)
    if days == 0:
        label = "dzisiaj"
    elif days == 1:
        label = "wczoraj"
    elif days is not None and days < 7:
        label = f"{days} dni temu"
    else:
        label = iso
    return f'<time datetime="{iso}" title="{iso}">{escape(label)}</time>'


def _application_status(record: OfferRecord) -> str:
    application = record.application or {}
    return str(application.get("status") or "")


def _location_cell(record: OfferRecord, onsite_cities: list[str]) -> str:
    offer = record.offer
    cities = list(dict.fromkeys(city for city in [*offer.cities, offer.city] if city))
    physical = [city for city in cities if city.lower() not in {"remote", "zdalnie", "zdalna"}]
    allowed_keys = {normalize_city(city) for city in onsite_cities}
    matched_city = next((city for city in physical if normalize_city(city) in allowed_keys), "")
    workplace = workplace_label(offer.workplace.value)
    rejected_by_location = record.status == "rejected" and any(
        "lokalizacj" in reason for reason in record.reasons
    )

    if rejected_by_location:
        where = ", ".join(physical[:3]) or "brak miasta"
        allowed = ", ".join(onsite_cities)
        return (
            f'<span class="loc loc-bad"><span aria-hidden="true">✗</span> {escape(where)}</span>'
            f'<div class="muted">poza dozwoloną lokalizacją ({escape(allowed)})</div>'
        )
    if offer.workplace == Workplace.REMOTE:
        note = f"miasto firmy: {escape(physical[0])}" if physical else "bez ograniczeń"
        return (
            f'<span class="loc loc-ok"><span aria-hidden="true">✓</span> zdalnie</span>'
            f'<div class="muted">{note}</div>'
        )
    if matched_city:
        return (
            f'<span class="loc loc-ok"><span aria-hidden="true">✓</span> {escape(matched_city)}</span>'
            f'<div class="muted">{escape(workplace)}</div>'
        )
    where = ", ".join(physical[:2]) or "brak miasta"
    return (
        f'<span class="loc loc-bad"><span aria-hidden="true">✗</span> {escape(where)}</span>'
        f'<div class="muted">{escape(workplace)} — poza dozwoloną lokalizacją</div>'
    )


def _package_button(record: OfferRecord, report_dir: Path) -> str:
    application = record.application or {}
    package = application.get("package_dir")
    if not package:
        return ""
    try:
        relative = os.path.relpath(package, report_dir)
        href = quote(Path(relative).as_posix())
    except ValueError:
        try:
            href = Path(package).as_uri()
        except ValueError:
            return ""
    return f'<a class="btn btn-ghost" href="{escape(href)}" title="Otwórz paczkę z listem i CV">paczka aplikacyjna</a>'


def _row(
    record: OfferRecord,
    *,
    show_email: bool,
    onsite_cities: list[str],
    report_dir: Path,
    is_new: bool = False,
) -> str:
    offer = record.offer
    application = record.application or {}
    status = _application_status(record)
    decision = "expired" if record.status == "expired" else "rejected" if record.status == "rejected" else "accepted"
    reasons = " • ".join(record.reasons)
    matched = ", ".join(record.matched_skills)
    details = " · ".join(
        part
        for part in (
            f"dlaczego: {reasons}" if reasons else "",
            f"wspólne technologie: {matched}" if matched else "",
        )
        if part
    )
    email = application.get("recipient") or offer.contact_email or ""
    search_blob = fold_pl(
        " ".join(
            [
                offer.title,
                offer.company,
                offer.city,
                " ".join(offer.cities),
                workplace_label(offer.workplace.value),
                offer.source,
                " ".join(offer.skills),
                " ".join(record.reasons),
                status_label(decision),
                status_label(status),
            ]
        )
    )
    email_cell = ""
    if show_email:
        email_cell = (
            f'<td data-label="E-mail"><a href="mailto:{escape(email)}">{escape(email)}</a></td>'
            if email
            else '<td data-label="E-mail"><span class="muted">—</span></td>'
        )
    package = _package_button(record, report_dir)
    package_row = f'<div class="row-actions">{package}</div>' if package else ""

    return f"""
    <tr class="offer-row" data-decision="{decision}" data-status="{escape(record.status)}"
        data-app-status="{escape(status)}" data-source="{escape(offer.source)}"
        data-workplace="{escape(offer.workplace.value)}" data-score="{record.score if decision == 'accepted' else -1}"
        data-date="{offer.published_at.strftime('%Y-%m-%d') if offer.published_at else ''}"
        data-search="{escape(search_blob)}"{'' if decision == 'accepted' else ' hidden'}>
      <td class="score" data-label="Dopasowanie">{_score_badge(record)}</td>
      <td data-label="Oferta">
        <a class="title" href="{escape(offer.url)}" target="_blank" rel="noopener noreferrer">{escape(offer.title)}</a>
        <div class="company">{escape(offer.company)}</div>
        {f'<div class="details" title="{escape(details)}">{escape(details)}</div>' if details else ''}
        {package_row}
      </td>
      <td data-label="Lokalizacja">{_location_cell(record, onsite_cities)}</td>
      <td class="salary" data-label="Widełki">{_salary(record)}</td>
      <td class="date" data-label="Publikacja">{_published(record)}</td>
      <td data-label="Źródło"><span class="source">{escape(offer.source)}</span></td>
      <td data-label="Status">
        {_status_chip("new") if is_new else ''}
        {_status_chip(decision)}
        {_status_chip(status) if status else ''}
      </td>
      {email_cell}
    </tr>"""


def _styles() -> str:
    return """
    :root {
      color-scheme: light dark;
      --bg: #f6f7fb; --panel: #ffffff; --text: #16202c; --muted: #5b6a7d;
      --line: #e2e8f0; --accent: #0f766e; --accent-soft: #ccfbf1;
      --good: #15803d; --good-soft: #dcfce7; --warn: #b45309; --warn-soft: #fef3c7;
      --bad: #b91c1c; --bad-soft: #fee2e2; --neutral-soft: #e2e8f0;
      --shadow: 0 1px 2px rgba(15, 23, 42, .06), 0 8px 24px rgba(15, 23, 42, .06);
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --bg: #0b1220; --panel: #111a2b; --text: #e5e9f0; --muted: #9aa8bd;
        --line: #243147; --accent: #2dd4bf; --accent-soft: #123a38;
        --good: #4ade80; --good-soft: #14351f; --warn: #fbbf24; --warn-soft: #3a2c0f;
        --bad: #f87171; --bad-soft: #3b1414; --neutral-soft: #1f2a3d;
        --shadow: 0 1px 2px rgba(0, 0, 0, .4), 0 12px 32px rgba(0, 0, 0, .35);
      }
    }
    * { box-sizing: border-box; }
    html, body { max-width: 100%; }
    [hidden] { display: none !important; }
    .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
      overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
    body {
      margin: 0; background: var(--bg); color: var(--text);
      font: 15px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif;
    }
    a { color: var(--accent); text-decoration: none; }
    a:hover { text-decoration: underline; }
    a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible {
      outline: 3px solid var(--accent); outline-offset: 2px; border-radius: 6px;
    }
    header { padding: 28px 20px 8px; max-width: 1400px; margin: 0 auto; }
    h1 { margin: 0 0 4px; font-size: 1.7rem; letter-spacing: -.02em; }
    .subtitle { color: var(--muted); margin: 0; max-width: 80ch; }
    .stats { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
    .stat {
      background: transparent; border: 1px solid var(--line); border-radius: 999px;
      padding: 3px 11px; font-size: .84rem; color: var(--muted);
    }
    .stat b { color: var(--text); font-variant-numeric: tabular-nums; }
    main { max-width: 1400px; margin: 0 auto; padding: 12px 20px 48px; }
    .toolbar {
      display: flex; flex-wrap: wrap; gap: 10px; align-items: end;
      background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
      padding: 14px; box-shadow: var(--shadow); margin-bottom: 14px;
    }
    .field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
    .field > label, .seg-label {
      font-size: .72rem; text-transform: uppercase; letter-spacing: .06em; color: var(--muted);
      padding: 0; margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    input, select, button {
      font: inherit; color: var(--text); background: var(--bg);
      border: 1px solid var(--line); border-radius: 9px; padding: 8px 10px;
      min-width: 0; max-width: 100%;
    }
    .search { min-width: 240px; flex: 1; }
    #toggle-filters.mobile-only { display: none; }
    .advanced-filters { display: contents; }
    .seg {
      display: flex; flex-direction: row; flex-wrap: wrap; align-items: center;
      border: 1px solid var(--line); border-radius: 10px; padding: 3px; gap: 2px;
      max-width: 100%;
    }
    .seg label {
      display: flex; align-items: center; gap: 6px; padding: 5px 9px; border-radius: 7px;
      font-size: .84rem; cursor: pointer; color: var(--muted); white-space: nowrap;
      min-width: 0;
    }
    .seg input { position: absolute; opacity: 0; pointer-events: none; }
    .seg label:has(input:checked) { background: var(--accent-soft); color: var(--accent); font-weight: 600; }
    .seg label:has(input:focus-visible) { outline: 3px solid var(--accent); outline-offset: 1px; }
    .seg b { font-variant-numeric: tabular-nums; }
    .toolbar .counter { margin-left: auto; color: var(--muted); font-size: .86rem; }
    .table-wrap {
      background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
      overflow: hidden; box-shadow: var(--shadow);
    }
    table { width: 100%; border-collapse: collapse; }
    thead th {
      text-align: left; font-size: .72rem; text-transform: uppercase; letter-spacing: .07em;
      color: var(--muted); padding: 10px 12px; border-bottom: 1px solid var(--line);
      background: var(--panel); position: sticky; top: 0; z-index: 2;
    }
    .sort {
      all: unset; cursor: pointer; color: inherit; font: inherit; white-space: nowrap;
      text-transform: inherit; letter-spacing: inherit;
    }
    .sort:hover { color: var(--text); }
    .sort:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
    tbody td { padding: 12px; border-bottom: 1px solid var(--line); vertical-align: top; }
    tbody tr:last-child td { border-bottom: none; }
    tbody tr:hover { background: color-mix(in srgb, var(--accent) 8%, transparent); box-shadow: inset 3px 0 0 var(--accent); }
    .title { font-weight: 600; overflow-wrap: anywhere; }
    .company { color: var(--muted); font-size: .88rem; overflow-wrap: anywhere; }
    .details { color: var(--muted); font-size: .78rem; margin-top: 4px; max-width: 520px; overflow-wrap: anywhere;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    .salary { white-space: nowrap; }
    .date { white-space: nowrap; font-variant-numeric: tabular-nums; }
    td[data-label="Status"] { min-width: 160px; }
    .sort-field { display: none; }
    .row-actions { margin-top: 8px; display: flex; gap: 8px; flex-wrap: wrap; }
    .muted { color: var(--muted); }
    .loc { font-weight: 600; white-space: nowrap; }
    .loc-ok { color: var(--good); }
    .loc-bad { color: var(--bad); }
    .score-badge {
      display: inline-grid; place-items: center; min-width: 38px; padding: 4px 8px;
      border-radius: 9px; font-weight: 700; font-variant-numeric: tabular-nums;
      background: var(--neutral-soft); color: var(--text);
    }
    .score-badge[data-tier="high"] { background: var(--good-soft); color: var(--good); }
    .score-badge[data-tier="mid"] { background: var(--accent-soft); color: var(--accent); }
    .source { font-size: .8rem; color: var(--muted); }
    .chip {
      display: inline-block; padding: 3px 9px; border-radius: 999px;
      font-size: .76rem; font-weight: 600; white-space: nowrap;
      background: var(--neutral-soft); color: var(--text);
    }
    .chip + .chip { margin-left: 4px; }
    .chip-accepted, .chip-sent { background: var(--good-soft); color: var(--good); }
    .chip-prepared, .chip-approved { background: var(--warn-soft); color: var(--warn); }
    .chip-rejected, .chip-failed { background: var(--bad-soft); color: var(--bad); }
    .chip-manual { background: var(--accent-soft); color: var(--accent); }
    .chip-expired { background: var(--neutral-soft); color: var(--text); }
    .btn {
      display: inline-block; padding: 6px 10px; border-radius: 8px; font-size: .82rem;
      background: var(--accent-soft); color: var(--accent); font-weight: 600;
    }
    .btn:hover { text-decoration: none; filter: brightness(.97); }
    .btn-ghost { background: transparent; border: 1px solid var(--line); color: var(--text); }
    .empty { padding: 40px; text-align: center; color: var(--muted); }
    .empty .btn { margin-top: 12px; }
    footer { max-width: 1400px; margin: 0 auto; padding: 0 20px 32px; color: var(--muted); font-size: .8rem; }
    @media (min-width: 901px) {
      .toolbar { position: sticky; top: 8px; z-index: 3; }
      .table-wrap { overflow: auto; max-height: calc(100vh - 250px); }
    }
    @media (max-width: 900px) {
      thead { display: none; }
      table, tbody, tr { display: block; width: 100%; }
      .toolbar { padding: 12px; }
      .field { flex: 1 1 calc(50% - 8px); }
      .field.search, .field.scope-field { flex-basis: 100%; }
      .field select, .field input[type="search"] { width: 100%; }
      tbody tr {
        border-bottom: 1px solid var(--line); padding: 12px;
        display: grid; grid-template-columns: 46px 1fr; gap: 6px 10px;
      }
      tbody td { border: none; padding: 2px 0; grid-column: 2; }
      tbody td.score { grid-column: 1; grid-row: 1 / span 2; align-self: start; }
      tbody td::before {
        content: attr(data-label) ": "; color: var(--muted); font-size: .72rem;
        text-transform: uppercase; letter-spacing: .05em; display: block;
      }
      td.score::before { display: none; }
      td[data-label="Źródło"] { display: none; }
      td[data-label="Status"] { min-width: 0; }
      .salary { white-space: normal; }
      .date { white-space: normal; }
      .toolbar .counter { margin-left: 0; width: 100%; }
      .seg { width: 100%; }
      .seg label { flex: 1 1 auto; justify-content: center; padding: 5px 6px; min-height: 40px; }
      .seg b { font-size: .78rem; }
      .toolbar .btn { min-height: 40px; }
      .sort-field { display: flex; }
      .mobile-only { display: inline-flex; align-items: center; justify-content: center; }
      #toggle-filters.mobile-only { display: inline-flex; }
      .advanced-filters { display: none; }
      .advanced-filters.open { display: contents; }
    }
    """


def _script() -> str:
    return """
    const rows = [...document.querySelectorAll('tbody .offer-row')];
    const tbody = document.querySelector('tbody');
    const el = (id) => document.getElementById(id);
    const scopeRadios = [...document.querySelectorAll('input[name="scope"]')];
    const counter = el('counter');
    const announcer = el('announcer');
    const empty = el('empty');

    const fold = (value) => value
      .toLowerCase()
      .normalize('NFD')
      .replace(/[\\u0300-\\u036f]/g, '')
      .replace(/ł/g, 'l')
      .trim();

    function activeScope() {
      const checked = scopeRadios.find((radio) => radio.checked);
      return checked ? checked.value : 'accepted';
    }

    function apply() {
      const query = fold(el('search').value);
      const scope = activeScope();
      const source = el('source').value;
      const workplace = el('workplace').value;
      const status = el('status') ? el('status').value : '';
      const minScore = Number(el('min-score').value || 0);
      let visible = 0;

      for (const row of rows) {
        const matchesScope = scope === 'all' || row.dataset.decision === scope;
        const matchesSearch = !query || row.dataset.search.includes(query);
        const matchesSource = !source || row.dataset.source === source;
        const matchesWorkplace = !workplace || row.dataset.workplace === workplace;
        const matchesStatus = !status || row.dataset.appStatus === status;
        const matchesScore = minScore === 0 || (row.dataset.decision === 'accepted' && Number(row.dataset.score) >= minScore);
        const show = matchesScope && matchesSearch && matchesSource && matchesWorkplace && matchesStatus && matchesScore;
        row.hidden = !show;
        if (show) visible += 1;
      }
      counter.textContent = `Widoczne: ${visible} z ${rows.length}`;
      empty.hidden = visible !== 0;
      clearTimeout(announcer._timer);
      announcer._timer = setTimeout(() => { announcer.textContent = `Widoczne: ${visible} z ${rows.length}`; }, 350);
    }

    function resetFilters() {
      el('search').value = '';
      scopeRadios.forEach((radio) => { radio.checked = radio.value === 'accepted'; });
      el('source').value = '';
      el('workplace').value = '';
      if (el('status')) el('status').value = '';
      el('min-score').value = '0';
      apply();
    }

    for (const control of ['search', 'source', 'workplace', 'status', 'min-score']) {
      if (el(control)) el(control).addEventListener('input', apply);
    }
    scopeRadios.forEach((radio) => radio.addEventListener('change', apply));
    el('reset').addEventListener('click', resetFilters);
    el('reset-empty').addEventListener('click', resetFilters);

    let sortKey = 'score';
    let direction = -1;
    function sortRows(key) {
      direction = sortKey === key ? -direction : -1;
      sortKey = key;
      rows.sort((a, b) => {
        if (key === 'score') {
          return direction * (Number(a.dataset.score) - Number(b.dataset.score));
        }
        const left = a.dataset.date || '0000-00-00';
        const right = b.dataset.date || '0000-00-00';
        return direction * left.localeCompare(right);
      });
      rows.forEach((row) => tbody.appendChild(row));
      document.querySelectorAll('th').forEach((th) => th.removeAttribute('aria-sort'));
      const button = document.querySelector(`.sort[data-sort="${key}"]`);
      if (button) button.closest('th').setAttribute('aria-sort', direction === -1 ? 'descending' : 'ascending');
    }
    document.querySelectorAll('.sort').forEach((button) => {
      button.addEventListener('click', () => sortRows(button.dataset.sort));
    });
    if (el('sort')) {
      el('sort').addEventListener('change', () => sortRows(el('sort').value));
    }
    if (el('toggle-filters')) {
      el('toggle-filters').addEventListener('click', () => {
        const advanced = el('advanced-filters');
        const open = advanced.classList.toggle('open');
        el('toggle-filters').setAttribute('aria-expanded', String(open));
        el('toggle-filters').textContent = open ? 'Ukryj filtry' : 'Filtry';
      });
    }

    apply();
    """


def render_report(
    rows: list[OfferRecord],
    stats: dict[str, int],
    *,
    output: Path,
    onsite_cities: list[str] | None = None,
    new_keys: set[str] | None = None,
    generated_at: datetime | None = None,
) -> Path:
    generated_at = generated_at or datetime.now()
    onsite = list(onsite_cities or ["Gdańsk", "Sopot"])
    onsite_label = " i ".join(onsite) if len(onsite) <= 2 else ", ".join(onsite)
    new_keys = new_keys or set()
    sources = sorted({row.offer.source for row in rows})
    workplaces = sorted({row.offer.workplace.value for row in rows})
    total = len(rows)
    accepted = sum(1 for row in rows if row.status not in {"rejected", "expired"})
    rejected = sum(1 for row in rows if row.status == "rejected")
    expired_count = sum(1 for row in rows if row.status == "expired")
    has_email = any((row.application or {}).get("recipient") or row.offer.contact_email for row in rows)

    source_options = "".join(f'<option value="{escape(item)}">{escape(item)}</option>' for item in sources)
    workplace_options = "".join(
        f'<option value="{escape(item)}">{escape(workplace_label(item))}</option>' for item in workplaces
    )
    app_counts = {status: sum(1 for row in rows if _application_status(row) == status) for status in _APPLICATION_STATUSES}
    present_statuses = [status for status in _APPLICATION_STATUSES if app_counts[status]]
    status_options = "".join(
        f'<option value="{status}">{escape(status_label(status))} ({app_counts[status]})</option>'
        for status in present_statuses
    )
    status_field = (
        f'<div class="field"><label for="status">Status</label>'
        f'<select id="status"><option value="">wszystkie</option>{status_options}</select></div>'
        if present_statuses
        else ""
    )

    body_rows = "".join(
        _row(
            row,
            show_email=has_email,
            onsite_cities=onsite,
            report_dir=output.parent,
            is_new=row.offer.key in new_keys,
        )
        for row in rows
    )
    email_header = '<th scope="col">E-mail</th>' if has_email else ""
    submitted = stats.get("applications_pending", 0)
    header_stats = [
        f'<span class="stat">Trafione <b>{accepted}</b></span>',
        f'<span class="stat">Odrzucone <b>{rejected}</b></span>',
    ]
    if expired_count:
        header_stats.append(f'<span class="stat">Wygasłe <b>{expired_count}</b></span>')
    new_count = sum(1 for row in rows if row.offer.key in new_keys and row.status not in {"rejected", "expired"})
    if new_count:
        header_stats.append(f'<span class="stat">Nowe trafione <b>{new_count}</b></span>')
    if stats.get("applications_sent"):
        header_stats.append(f'<span class="stat">Aplikacje wysłane <b>{stats["applications_sent"]}</b></span>')
    if submitted:
        header_stats.append(f'<span class="stat">Czeka na wysyłkę <b>{submitted}</b></span>')

    html_doc = f"""<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Radar ofert .NET</title>
  <meta name="robots" content="noindex, nofollow">
  <style>{_styles()}</style>
</head>
<body>
<header>
  <h1>Radar ofert .NET</h1>
  <p class="subtitle">Stacjonarnie i hybrydowo wyłącznie {escape(onsite_label)}, poza tym zdalnie. Wygenerowano {escape(generated_at.strftime('%Y-%m-%d %H:%M'))}.</p>
  <div class="stats">{''.join(header_stats)}</div>
</header>
<main>
  <div class="toolbar" role="search">
    <div class="field search">
      <label for="search">Szukaj</label>
      <input id="search" type="search" placeholder="firma, stanowisko, technologia…" autocomplete="off">
    </div>
    <div class="field scope-field">
      <span class="seg-label">Zakres</span>
      <div class="seg" role="group" aria-label="Zakres ofert">
        <label><input type="radio" name="scope" value="accepted" checked> Trafione <b>{accepted}</b></label>
        <label><input type="radio" name="scope" value="all"> Wszystkie <b>{total}</b></label>
        <label><input type="radio" name="scope" value="rejected"> Odrzucone <b>{rejected}</b></label>
        {f'<label><input type="radio" name="scope" value="expired"> Wygasłe <b>{expired_count}</b></label>' if expired_count else ''}
      </div>
    </div>
    <button id="toggle-filters" type="button" class="btn btn-ghost mobile-only" aria-expanded="false" aria-controls="advanced-filters">Filtry</button>
    <div id="advanced-filters" class="advanced-filters">
      <div class="field">
        <label for="source">Źródło</label>
        <select id="source"><option value="">wszystkie</option>{source_options}</select>
      </div>
      <div class="field">
        <label for="workplace">Forma pracy</label>
        <select id="workplace"><option value="">wszystkie</option>{workplace_options}</select>
      </div>
      {status_field}
      <div class="field">
        <label for="min-score">Min. dopasowanie</label>
        <select id="min-score">
          <option value="0">dowolne</option>
          <option value="65">65+</option>
          <option value="80">80+</option>
        </select>
      </div>
      <div class="field sort-field">
        <label for="sort">Sortowanie</label>
        <select id="sort">
          <option value="score">dopasowanie</option>
          <option value="date">najnowsze</option>
        </select>
      </div>
      <button id="reset" type="button" class="btn btn-ghost">wyczyść</button>
    </div>
    <span id="counter" class="counter">Widoczne: {accepted} z {total}</span>
    <span id="announcer" class="sr-only" aria-live="polite"></span>
  </div>

  <div class="table-wrap">
    <table>
      <caption class="sr-only">Lista ofert pracy z oceną dopasowania i statusem aplikacji</caption>
      <thead>
        <tr>
          <th scope="col" aria-sort="descending"><button class="sort" type="button" data-sort="score">Dopasowanie <span aria-hidden="true">▾</span></button></th>
          <th scope="col">Oferta</th>
          <th scope="col">Lokalizacja</th>
          <th scope="col">Widełki</th>
          <th scope="col"><button class="sort" type="button" data-sort="date">Publikacja</button></th>
          <th scope="col">Źródło</th>
          <th scope="col">Status</th>
          {email_header}
        </tr>
      </thead>
      <tbody>{body_rows}</tbody>
    </table>
    <div id="empty" class="empty" hidden>
      Brak ofert spełniających wybrane filtry.
      <div><button id="reset-empty" type="button" class="btn">Wyczyść filtry</button></div>
    </div>
  </div>
</main>
<footer>
  Dane pochodzą z publicznych ogłoszeń NoFluffJobs, JustJoin.it i Bulldogjob. Plik lokalny — nie publikuj go, zawiera dane rekrutacyjne.
</footer>
<script>{_script()}</script>
</body>
</html>"""

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html_doc, encoding="utf-8")
    return output


def print_summary(rows: list[OfferRecord], *, limit: int = 10, heading: str = "Trafione oferty") -> None:
    accepted = [row for row in rows if row.status not in {"rejected", "expired"}]
    print(f"\n=== {heading}: {len(accepted)} ===")
    for record in accepted[:limit]:
        offer = record.offer
        salary = offer.salary.describe() if offer.salary else "brak widełek"
        print(f"  {record.score:3d} | {offer.title[:60]} @ {offer.company[:28]}")
        print(f"      {offer.location_label} | {salary} | {offer.source}")
        print(f"      {offer.url}")
    if len(accepted) > limit:
        print(f"  … i {len(accepted) - limit} więcej (pełna lista w raporcie HTML)")
    rejected = [row for row in rows if row.status == "rejected"]
    if rejected:
        print(f"\nOdrzucone: {len(rejected)} (powody w raporcie HTML)")
