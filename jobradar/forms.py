"""Asystent formularzy aplikacyjnych (Playwright) — wypełnia, nie wysyła."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .models import Offer

FORM_CHANNELS = ("msedge", "chrome", None)

_FILL_JS = r"""
(args) => {
  const profile = args.profile || {};
  const letter = args.letter || "";
  const links = profile.links || {};
  const fullName = (profile.name || "").trim();
  const parts = fullName.split(/\s+/);
  const first = parts.shift() || "";
  const last = parts.join(" ");
  const values = {
    first: first,
    last: last,
    name: fullName,
    email: profile.email || "",
    phone: profile.phone || "",
    linkedin: links.linkedin || "",
    github: links.github || "",
    website: links.website || "",
    letter: letter,
  };

  const visible = (el) => {
    if (el.disabled || el.readOnly) return false;
    if (el.type === "hidden" || el.type === "password" || el.type === "search") return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 1 && rect.height > 1 && style.visibility !== "hidden" && style.display !== "none";
  };

  const labelText = (el) => {
    const bits = [el.getAttribute("aria-label"), el.getAttribute("placeholder"), el.name, el.id];
    if (el.labels) for (const label of el.labels) bits.push(label.innerText);
    const wrapping = el.closest("label");
    if (wrapping) bits.push(wrapping.innerText);
    return bits.filter(Boolean).join(" ").toLowerCase().replace(/\s+/g, " ");
  };

  const has = (text, words) => words.some((word) => text.includes(word));
  const SKIP = ["search", "newsletter", "subscribe", "captcha", "password", "confirm", "repeat",
    "company", "firma", "organization", "organisation", "username", "user name", "login"];
  const LETTER_HINTS = ["cover letter", "motywacyjn", "message", "wiadomość", "comments",
    "additional information", "additional info", "tell us", "o sobie"];

  const used = new Set();
  const filled = [];
  const inputs = [...document.querySelectorAll("input, textarea")].filter(visible);

  const setValue = (el, value) => {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
    descriptor.set.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
    el.style.outline = "2px solid #0f766e";
    el.dataset.radarFilled = "1";
  };

  const tryField = (kind, matcher) => {
    if (used.has(kind) || !values[kind]) return false;
    for (const el of inputs) {
      if (el.dataset.radarFilled) continue;
      if (el.value && el.value.trim()) continue;
      const text = labelText(el);
      if (SKIP.some((word) => text.includes(word))) continue;
      if (!matcher(el, text)) continue;
      setValue(el, values[kind]);
      used.add(kind);
      filled.push(kind);
      return true;
    }
    return false;
  };

  const isText = (el) => el.tagName === "TEXTAREA" || ["text", "email", "tel", "url", ""].includes(el.type);

  tryField("email", (el, text) => el.type === "email" || has(text, ["e-mail", "email", "mail"]));
  tryField("phone", (el, text) => el.type === "tel" || has(text, ["phone", "telefon", "mobile", "tel."]));
  tryField("first", (el, text) => isText(el) && has(text, ["first name", "firstname", "given name", "imię", "imie"]));
  tryField("last", (el, text) => isText(el) && has(text, ["last name", "lastname", "surname", "family name", "nazwisko"]));
  tryField("name", (el, text) => isText(el) && (has(text, ["full name", "your name", "imię i nazwisko", "imie i nazwisko"]) || el.name === "name"));
  tryField("linkedin", (el, text) => has(text, ["linkedin"]));
  tryField("github", (el, text) => has(text, ["github"]));
  tryField("website", (el, text) => has(text, ["portfolio", "website", "strona www", "personal site"]));
  tryField("letter", (el, text) => el.tagName === "TEXTAREA" && has(text, LETTER_HINTS));

  return { filled: filled, count: filled.length };
}
"""


@dataclass(slots=True)
class FillResult:
    filled: list[str] = field(default_factory=list)
    uploaded: str | None = None
    notes: list[str] = field(default_factory=list)


class BrowserUnavailable(RuntimeError):
    pass


def _launch(p, user_data_dir: Path, headless: bool):
    errors: list[str] = []
    for channel in FORM_CHANNELS:
        try:
            options = {
                "user_data_dir": str(user_data_dir),
                "headless": headless,
                "viewport": {"width": 1280, "height": 900},
            }
            if channel:
                options["channel"] = channel
            return p.chromium.launch_persistent_context(**options)
        except Exception as exc:  # pierwszy dostępny browser wygrywa
            errors.append(f"{channel or 'chromium'}: {type(exc).__name__}")
            continue
    raise BrowserUnavailable(
        "Nie znaleziono przeglądarki. Zainstaluj Edge/Chrome albo uruchom: "
        "python -m playwright install chromium. Szczegóły: " + ", ".join(errors)
    )


def _cv_input(page, cv_path: Path, log) -> str | None:
    candidates = []
    for frame in page.frames:
        try:
            inputs = frame.locator("input[type=file]")
            for index in range(inputs.count()):
                element = inputs.nth(index)
                name = " ".join(
                    filter(None, [element.get_attribute("name"), element.get_attribute("id"), element.get_attribute("accept")])
                )
                try:
                    visible = element.is_visible()
                except Exception:
                    visible = False
                candidates.append((name.lower(), visible, element))
        except Exception:
            continue
    if not candidates:
        return None
    visible_candidates = [item for item in candidates if item[1]] or candidates
    preferred = next(
        (item for item in visible_candidates if any(word in item[0] for word in ("cv", "resume", "curriculum"))),
        None,
    )
    _, _, element = preferred or visible_candidates[0]
    try:
        element.set_input_files(str(cv_path))
        return cv_path.name
    except Exception as exc:
        log(f"  [form] nie udało się wgrać CV: {exc}")
        return None


def _accept_cookies(page) -> None:
    pattern = re.compile(r"(accept all|akceptuj wszystkie|akceptuję|akceptuje|zgadzam się|zgadzam sie)", re.I)
    try:
        buttons = page.get_by_role("button", name=pattern)
        for index in range(min(buttons.count(), 3)):
            element = buttons.nth(index)
            if element.is_visible():
                element.click(timeout=2000)
                time.sleep(0.5)
                return
    except Exception:
        return


def _click_apply(page, log) -> bool:
    pattern = re.compile(r"^(apply|apply now|apply for this job|aplikuj|aplikuj teraz|złóż aplikację|zloz aplikacje)$", re.I)
    for role in ("button", "link"):
        try:
            elements = page.get_by_role(role, name=pattern)
            for index in range(min(elements.count(), 4)):
                element = elements.nth(index)
                try:
                    if element.is_visible():
                        element.click(timeout=3000)
                        log("  [form] klikam „Aplikuj”…")
                        time.sleep(1.8)
                        return True
                except Exception:
                    continue
        except Exception:
            continue
    return False


def _looks_blocked(page) -> str | None:
    try:
        body = page.locator("body").inner_text(timeout=3000).lower()
    except Exception:
        return None
    for marker, message in (
        ("just a moment", "strona jest chroniona przez Cloudflare"),
        ("verify you are human", "na stronie jest weryfikacja anty-bot"),
        ("i'm not a robot", "na stronie jest CAPTCHA"),
        ("sign in to apply", "formularz wymaga zalogowania"),
        ("zaloguj się, aby aplikować", "formularz wymaga zalogowania"),
    ):
        if marker in body:
            return message
    return None


def run_form_session(
    *,
    url: str,
    ctx,
    offer: Offer,
    letter: str,
    cv_path: Path,
    log=print,
    headless: bool = False,
    screenshot_dir: Path | None = None,
    wait_for_user: bool = True,
) -> FillResult:
    from playwright.sync_api import sync_playwright

    profile_dir = ctx.paths.db.parent / "browser-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    result = FillResult()

    with sync_playwright() as p:
        context = _launch(p, profile_dir, headless=headless)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            log(f"  [form] otwieram {url}")
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass

            blockage = _looks_blocked(page)
            if blockage:
                result.notes.append(f"Uwaga: {blockage}. Wypełnij formularz ręcznie w otwartej przeglądarce.")
            else:
                _accept_cookies(page)
                payload = {"profile": ctx.profile, "letter": letter}
                for frame in page.frames:
                    try:
                        frame_result = frame.evaluate(_FILL_JS, payload)
                        for kind in frame_result.get("filled", []):
                            if kind not in result.filled:
                                result.filled.append(kind)
                    except Exception:
                        continue

                if not result.filled:
                    pages_before = len(context.pages)
                    if _click_apply(page, log):
                        page = context.pages[-1] if len(context.pages) > pages_before else page
                        try:
                            page.wait_for_load_state("domcontentloaded", timeout=10000)
                        except Exception:
                            pass
                        time.sleep(1.0)
                        for frame in page.frames:
                            try:
                                frame_result = frame.evaluate(_FILL_JS, payload)
                                for kind in frame_result.get("filled", []):
                                    if kind not in result.filled:
                                        result.filled.append(kind)
                            except Exception:
                                continue

                uploaded = _cv_input(page, cv_path, log)
                if uploaded:
                    result.uploaded = uploaded

            if screenshot_dir:
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                shot = screenshot_dir / f"form-{offer.source}-{offer.external_id[:40]}.png"
                try:
                    page.screenshot(path=str(shot), full_page=True)
                    result.notes.append(f"zrzut ekranu: {shot}")
                except Exception:
                    pass

            log("")
            if result.filled:
                log("  [form] wypełniono: " + ", ".join(result.filled))
            else:
                log("  [form] nie rozpoznano pól — wypełnij formularz ręcznie.")
            if result.uploaded:
                log(f"  [form] wgrano CV: {result.uploaded}")
            for note in result.notes:
                log(f"  [form] {note}")
            log("  [form] Sprawdź dane i kliknij „Wyślij” w przeglądarce. Nic nie zostało wysłane automatycznie.")

            if wait_for_user and not headless:
                try:
                    input("  Naciśnij Enter, aby zamknąć przeglądarkę…")
                except EOFError:
                    pass
        finally:
            context.close()
    return result
