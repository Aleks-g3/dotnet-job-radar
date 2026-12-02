"""Interfejs CLI: skanowanie, raport, przygotowanie i wysyłka aplikacji."""
from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

import requests

from .applications import ApplicationService
from .config import AppContext, ConfigError, load_context, validate_profile
from .db import RadarDB
from .emailer import EmailConfig, EmailError, build_message, send_message, validate_recipient
from .filters import FilterRules
from .labels import channel_label, status_label
from .letters import LlmError, LlmLetter
from .notify import send_digest, send_email_digest
from .report import print_summary, render_report
from .scanner import Scanner
from .utils import find_apply_url


def _setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _context(args: argparse.Namespace) -> AppContext:
    return load_context(config_file=args.config)


def _open(path: Path) -> None:
    webbrowser.open(path.as_uri())


def _refresh_report(ctx: AppContext, db: RadarDB) -> Path:
    rules = FilterRules.from_config(ctx.config.get("filters"), ctx.profile)
    records = db.report_rows()
    last_run = db.last_run()
    new_keys = (
        {record.offer.key for record in records if record.first_seen >= str(last_run["started_at"])}
        if last_run
        else set()
    )
    return render_report(
        records,
        db.stats(),
        output=ctx.paths.reports / "latest.html",
        onsite_cities=rules.location.onsite_cities,
        new_keys=new_keys,
    )


def cmd_scan(args: argparse.Namespace) -> int:
    ctx = _context(args)
    problems = validate_profile(ctx.profile, ctx.paths.cv)
    if problems:
        print("Uwaga — profil wymaga uzupełnienia:")
        for problem in problems:
            print(f"  • {problem}")

    db = RadarDB(ctx.paths.db)
    try:
        result = Scanner(ctx, db).scan()
        new_keys = set(result.new_accepted_keys)
        new_records = [record for record in result.accepted_records if record.offer.key in new_keys]
        if new_records:
            print_summary(new_records, heading="Nowe trafione oferty w tym skanie")
        else:
            print_summary(result.accepted_records)
        print(
            f"\nPodsumowanie: znaleziono {result.found}, trafnych {result.accepted}, "
            f"nowych trafnych {len(new_records)}, odrzuconych {result.rejected}, "
            f"wygasłych {result.expired}, nowych w bazie {result.new}, duplikatów {result.duplicates}"
        )
        if result.errors:
            print("\nBłędy źródeł:")
            for error in result.errors:
                print(f"  • {error}")
        if result.report_path:
            print(f"\nRaport: {result.report_path}")

        if not args.no_notify:
            if send_digest(ctx.env, new_records):
                print("Wysłano digest na Telegram.")
            if ctx.section("notifications").get("email_digest", True):
                if send_email_digest(ctx, new_records):
                    print("Wysłano digest e-mail.")

        if not args.no_prepare and ctx.section("application").get("auto_prepare", True):
            service = ApplicationService(ctx, db)
            to_prepare = db.offers_for_application(limit=int(ctx.section("application").get("auto_prepare_limit", 5)))
            if to_prepare:
                print(f"\nPrzygotowuję {len(to_prepare)} paczek aplikacyjnych…")
                for record in to_prepare:
                    try:
                        prepared = service.prepare(record)
                    except (EmailError, ValueError) as exc:
                        print(f"  BŁĄD {record.offer.key}: {exc}")
                        continue
                    print(f"  {record.offer.title[:55]} — {channel_label(prepared.channel)} → {prepared.package_dir}")
                _refresh_report(ctx, db)
                print(f"Raport zaktualizowany: {ctx.paths.reports / 'latest.html'}")

        if args.open and result.report_path:
            _open(result.report_path)
        return 0
    finally:
        db.close()


def cmd_report(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    try:
        path = _refresh_report(ctx, db)
        print(f"Raport: {path}")
        if args.open:
            _open(path)
        return 0
    finally:
        db.close()


def cmd_list(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    try:
        statuses = [args.status] if args.status else (None if args.all else ["new", "accepted", "prepared", "approved"])
        records = db.offers(statuses=statuses, limit=args.limit)
        if not records:
            print("Brak ofert spełniających kryteria.")
            return 0
        for record in records:
            offer = record.offer
            print(f"{record.score:3d} | {record.status:<10} | {offer.source:<11} | {offer.title[:55]} @ {offer.company[:25]}")
            print(f"      {offer.location_label} | {offer.salary.describe() if offer.salary else 'brak widełek'}")
            print(f"      id: {offer.key}")
            print(f"      {offer.url}")
        return 0
    finally:
        db.close()


def cmd_prepare(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    service = ApplicationService(ctx, db)
    try:
        if args.id:
            offer_id = db.find_offer_id(args.id)
            if not offer_id:
                print(f"Nie znaleziono jednoznacznie oferty dla: {args.id}")
                return 1
            record = db.get_offer(offer_id)
            if not record:
                print(f"Brak oferty {offer_id}")
                return 1
            if record.status == "sent":
                print("Ta oferta została już wysłana.")
                return 1
            records = [record]
        else:
            records = db.offers_for_application(limit=args.limit)
        if not records:
            print("Brak nowych ofert do przygotowania. Uruchom najpierw: python main.py scan")
            return 0

        for record in records:
            try:
                prepared = service.prepare(record)
            except (EmailError, ValueError) as exc:
                print(f"BŁĄD {record.offer.key}: {exc}")
                continue
            print(f"\n{record.offer.title} — {record.offer.company}")
            print(f"  kanał: {channel_label(prepared.channel)} | list: {prepared.letter.mode} | wynik: {record.score}/100")
            print(f"  paczka: {prepared.package_dir}")
            if prepared.channel == "email":
                application = db.application(prepared.offer_id) or {}
                print(f"  odbiorca: {application.get('recipient')}")
                print(f"  temat: {application.get('subject')}")
                print(f"  zatwierdź: python main.py approve {prepared.offer_id}")
            else:
                print(f"  aplikuj ręcznie: {record.offer.apply_url or record.offer.url}")
        _refresh_report(ctx, db)
        return 0
    finally:
        db.close()


def cmd_approve(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    service = ApplicationService(ctx, db)
    try:
        if args.all:
            applications = db.applications("prepared") + db.applications("failed")
            if not applications:
                print("Brak przygotowanych aplikacji do zatwierdzenia.")
                return 0
            ids = [application["offer_id"] for application in applications]
        else:
            ids = []
            for query in args.id:
                offer_id = db.find_offer_id(query)
                if not offer_id:
                    print(f"Pominięto (brak jednoznacznego dopasowania): {query}")
                    continue
                ids.append(offer_id)
        if not ids:
            print("Nie wskazano żadnej aplikacji. Podaj ID lub użyj --all.")
            return 1
        approved = 0
        for offer_id in ids:
            if service.approve(offer_id):
                print(f"Zatwierdzono: {offer_id}")
                approved += 1
            else:
                print(f"Pominięto (status inny niż 'prepared'/'failed'): {offer_id}")
        print(f"\nZatwierdzono {approved}. Wysyłka: python main.py send --limit {max(approved, 1)}")
        _refresh_report(ctx, db)
        return 0
    finally:
        db.close()


def cmd_send(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    service = ApplicationService(ctx, db)
    try:
        results = service.send_batch(args.limit, assume_yes=args.yes, dry_run=args.dry_run)
        if not results:
            return 0
        if args.dry_run:
            print(f"\nDry-run: przygotowano {len(results)} wiadomości, nic nie wysłano.")
            return 0
        sent = sum(1 for _, outcome in results if outcome and not outcome.startswith("błąd"))
        failed = len(results) - sent
        print(f"\nWynik: wysłano {sent}, błędów {failed}.")
        _refresh_report(ctx, db)
        if failed:
            return 1
        return 0
    except EmailError as exc:
        print(f"Nie można wysłać: {exc}")
        return 1
    finally:
        db.close()


def cmd_mark(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    try:
        marked = 0
        for query in args.id:
            offer_id = db.find_offer_id(query)
            if not offer_id:
                print(f"Pominięto (brak jednoznacznego dopasowania): {query}")
                continue
            if not db.application(offer_id):
                db.save_application(offer_id, status="sent", channel="manual")
            db.mark_applied_manually(offer_id)
            print(f"Oznaczono jako wysłaną ręcznie: {offer_id}")
            marked += 1
        _refresh_report(ctx, db)
        return 0 if marked else 1
    finally:
        db.close()


def cmd_smtp_test(args: argparse.Namespace) -> int:
    ctx = _context(args)
    cfg = EmailConfig.from_env(ctx.env, ctx.profile)
    if not cfg.enabled:
        print("Brak konfiguracji SMTP: uzupełnij SMTP_HOST, SMTP_USER i SMTP_PASSWORD w .env.")
        return 1
    try:
        recipient = validate_recipient(args.to or str(ctx.profile.get("email") or ""))
    except EmailError as exc:
        print(f"Niepoprawny odbiorca testu: {exc}")
        return 1

    body = (
        "To wiadomość testowa z radaru ofert .NET.\n\n"
        "Jeśli ją widzisz, konfiguracja SMTP działa i radar może wysyłać aplikacje "
        "po Twoim zatwierdzeniu."
    )
    try:
        message = build_message(
            cfg,
            recipient=recipient,
            subject="Radar .NET — test SMTP",
            body=body,
        )
    except EmailError as exc:
        print(f"Nie udało się zbudować wiadomości: {exc}")
        return 1

    if not args.yes:
        if not sys.stdin.isatty():
            print("Brak interaktywnej konsoli — dodaj --yes, aby potwierdzić wysyłkę testu.")
            return 1
        answer = input(f"Wysłać testową wiadomość na {recipient}? [y/N]: ").strip().lower()
        if answer != "y":
            print("Anulowano.")
            return 0

    try:
        message_id = send_message(cfg, message)
    except EmailError as exc:
        print(f"Test SMTP nieudany: {exc}")
        return 1
    print(f"Test SMTP OK — wiadomość wysłana na {recipient}.")
    print(f"  Message-ID: {message_id}")
    print(f"  Serwer: {cfg.host}:{cfg.port} ({cfg.security})")
    return 0


def cmd_form(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    service = ApplicationService(ctx, db)
    try:
        offer_id = db.find_offer_id(args.id)
        if not offer_id:
            print(f"Nie znaleziono jednoznacznie oferty dla: {args.id}")
            return 1
        record = db.get_offer(offer_id)
        if not record:
            print(f"Brak oferty {offer_id}")
            return 1
        if record.status == "rejected":
            print("Ta oferta została odrzucona przez filtry — nie otwieram formularza.")
            return 1
        application = db.application(offer_id)
        if application and application.get("status") == "sent":
            print("Ta aplikacja została już oznaczona jako wysłana.")
            return 1

        if not application or not application.get("body"):
            prepared = service.prepare(record)
            print(f"Przygotowano list i paczkę: {prepared.package_dir}")
            application = db.application(offer_id) or {}

        url = args.url or record.offer.apply_url or record.offer.url
        letter = str(application.get("body") or "")
        try:
            cv_path = service.cv_path()
        except EmailError as exc:
            print(f"Brak CV: {exc}")
            return 1

        print(f"\nFormularz: {record.offer.title} — {record.offer.company}")
        print(f"  URL: {url}")
        print("  Wypełniam rozpoznane pola i CV; nic nie zostanie wysłane automatycznie.\n")

        from .forms import BrowserUnavailable, run_form_session

        try:
            result = run_form_session(
                url=url,
                ctx=ctx,
                offer=record.offer,
                letter=letter,
                cv_path=cv_path,
                log=print,
                headless=args.headless,
                screenshot_dir=ctx.paths.db.parent / "forms",
                wait_for_user=not args.no_wait and not args.headless,
            )
        except BrowserUnavailable as exc:
            print(f"Nie mogę otworzyć przeglądarki: {exc}")
            return 1

        if result.filled or result.uploaded:
            db.update_application(offer_id, channel="form")
            db.set_status(offer_id, "manual")

        if result.final_url and result.final_url != url:
            ats_url = find_apply_url("", extra_urls=[result.final_url])
            if ats_url and ats_url != record.offer.apply_url:
                record.offer.apply_url = ats_url
                record.offer.apply_method = "external"
                db.upsert_offer(
                    record.offer,
                    score=record.score,
                    accepted=True,
                    reasons=record.reasons,
                    matched_skills=record.matched_skills,
                )
                print(f"Zapisano bezpośredni link ATS: {ats_url}")

        if result.filled or result.uploaded:
            if sys.stdin.isatty() and not args.no_wait and not args.headless:
                answer = input("Czy wysłałeś aplikację? [y/N]: ").strip().lower()
                if answer == "y":
                    db.mark_applied_manually(offer_id, channel="form")
                    print("Oznaczono jako wysłaną (formularz).")
            else:
                print(f"Po wysłaniu oznacz: python main.py mark {offer_id}")
        _refresh_report(ctx, db)
        return 0
    finally:
        db.close()


def cmd_enrich(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    service = ApplicationService(ctx, db)
    try:
        records = db.offers(statuses=["accepted", "manual", "prepared", "approved"])
        records.sort(key=lambda record: (bool(record.offer.apply_url), bool(record.offer.description)))
        records = records[: args.limit]
        if not records:
            print("Brak ofert do wzbogacenia.")
            return 0

        found = 0
        for record in records:
            before = record.offer.apply_url
            offer = service.enrich_record(record)
            if offer.apply_url and not before:
                found += 1
                print(f"  ATS: {offer.apply_url}")
                print(f"       {offer.title[:55]} @ {offer.company[:30]}")
        print(f"\nSprawdzono {len(records)} ofert, nowych linków ATS: {found}.")
        if found:
            print("Otwórz formularz: python main.py form <id>")
        _refresh_report(ctx, db)
        return 0
    finally:
        db.close()


def cmd_llm_test(args: argparse.Namespace) -> int:
    ctx = _context(args)
    cfg = ctx.section("letter").get("llm") or {}
    llm = LlmLetter(cfg, ctx.env)
    print(f"LLM: {llm.base_url}")
    print(f"  model: {llm.model}")
    if llm.fallbacks:
        print(f"  fallback: {', '.join(llm.fallbacks)}")
    if "openrouter.ai" in llm.base_url:
        try:
            response = requests.get(
                "https://openrouter.ai/api/v1/credits",
                headers={"Authorization": f"Bearer {llm.api_key}"},
                timeout=20,
            )
            if response.status_code == 200:
                data = response.json().get("data", {})
                print(f"  konto: credits={data.get('total_credits')} usage={data.get('total_usage')}")
        except requests.RequestException:
            pass
    try:
        text = llm.ping()
    except LlmError as exc:
        print(f"Test LLM nieudany: {exc}")
        return 1
    model = llm.last_model or llm.model
    print(f"Test LLM OK — model: {model} | odpowiedź: {text[:80]!r}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    ctx = _context(args)
    db = RadarDB(ctx.paths.db)
    try:
        stats = db.stats()
        last_run = db.last_run()
        print("Stan radaru")
        print(f"  baza: {ctx.paths.db}")
        print(f"  trafione ogółem: {stats.get('matched', 0)}")
        for key in ("new", "accepted", "prepared", "approved", "manual", "sent", "expired", "rejected", "failed"):
            print(f"  {status_label(key):<14}: {stats.get(key, 0)}")
        print(f"  aplikacje wysłane: {stats.get('applications_sent', 0)}")
        print(f"  aplikacje oczekujące: {stats.get('applications_pending', 0)}")
        if last_run:
            print(f"  ostatni skan: {last_run['started_at']} (znaleziono {last_run['offers_found']}, trafnych {last_run['offers_accepted']})")
        email_ready = bool(ctx.env.get("SMTP_HOST") and (ctx.env.get("SMTP_FROM") or ctx.profile.get("email")))
        print(f"  SMTP: {'skonfigurowany' if email_ready else 'brak (tylko paczki ręczne)'}")
        pending = db.applications("approved")
        if pending:
            print("\nZatwierdzone do wysłania:")
            for application in pending:
                print(f"  • {application['offer_id']} → {application['recipient']}")
        return 0
    finally:
        db.close()


def cmd_profile(args: argparse.Namespace) -> int:
    ctx = _context(args)
    problems = validate_profile(ctx.profile, ctx.paths.cv)
    print(f"Profil: {ctx.paths.profile}")
    print(f"  imię i nazwisko: {ctx.profile.get('name', '—')}")
    print(f"  e-mail: {ctx.profile.get('email', '—')}")
    print(f"  CV: {ctx.profile.get('cv_path', '—')}")
    print(f"  umiejętności: {len(ctx.profile.get('skills') or [])}")
    if problems:
        print("\nDo uzupełnienia:")
        for problem in problems:
            print(f"  • {problem}")
        return 1
    print("\nProfil wygląda kompletnie.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Radar ofert .NET / full-stack .NET z modułem aplikowania")
    parser.add_argument("--config", help="ścieżka do config.yaml (domyślnie w katalogu projektu)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan = subparsers.add_parser("scan", help="skanuj portale i przygotuj paczki dla trafionych ofert")
    scan.add_argument("--no-notify", action="store_true", help="nie wysyłaj digestu na Telegram")
    scan.add_argument("--no-prepare", action="store_true", help="tylko skan, bez generowania paczek")
    scan.add_argument("--open", action="store_true", help="otwórz raport HTML po zakończeniu")
    scan.set_defaults(func=cmd_scan)

    run = subparsers.add_parser("run", help="skan + przygotowanie paczek (bez wysyłki)")
    run.add_argument("--no-notify", action="store_true")
    run.add_argument("--open", action="store_true")
    run.set_defaults(func=cmd_scan, no_prepare=False)

    report = subparsers.add_parser("report", help="wygeneruj raport HTML z bazy")
    report.add_argument("--open", action="store_true")
    report.set_defaults(func=cmd_report)

    list_cmd = subparsers.add_parser("list", help="pokaż oferty z bazy")
    list_cmd.add_argument("--status", help="np. accepted, prepared, approved, sent")
    list_cmd.add_argument("--limit", type=int, default=20)
    list_cmd.add_argument("--all", action="store_true", help="włącz też odrzucone")
    list_cmd.set_defaults(func=cmd_list)

    prepare = subparsers.add_parser("prepare", help="przygotuj paczki aplikacyjne")
    prepare.add_argument("--limit", type=int, default=5)
    prepare.add_argument("--id", help="konkretna oferta (fragment ID)")
    prepare.set_defaults(func=cmd_prepare)

    approve = subparsers.add_parser("approve", help="zatwierdź aplikacje do wysłania")
    approve.add_argument("id", nargs="*", help="fragment ID oferty")
    approve.add_argument("--all", action="store_true", help="zatwierdź wszystkie przygotowane")
    approve.set_defaults(func=cmd_approve)

    send = subparsers.add_parser("send", help="wyślij zatwierdzone aplikacje e-mail")
    send.add_argument("--limit", type=int, default=5)
    send.add_argument("--yes", action="store_true", help="nie pytaj o potwierdzenie każdej wysyłki")
    send.add_argument("--dry-run", action="store_true", help="zbuduj wiadomości, ale nic nie wysyłaj")
    send.set_defaults(func=cmd_send)

    status = subparsers.add_parser("status", help="podsumowanie stanu bazy i wysyłek")
    status.set_defaults(func=cmd_status)

    mark = subparsers.add_parser("mark", help="oznacz aplikację wysłaną ręcznie (portal/ATS)")
    mark.add_argument("id", nargs="+", help="fragment ID oferty")
    mark.set_defaults(func=cmd_mark)

    smtp_test = subparsers.add_parser("smtp-test", help="wyślij testową wiadomość przez SMTP z .env")
    smtp_test.add_argument("--to", help="odbiorca testu (domyślnie Twój e-mail z profilu)")
    smtp_test.add_argument("--yes", action="store_true", help="nie pytaj o potwierdzenie")
    smtp_test.set_defaults(func=cmd_smtp_test)

    form = subparsers.add_parser("form", help="otwórz formularz oferty i wypełnij go (bez wysyłki)")
    form.add_argument("id", help="fragment ID oferty")
    form.add_argument("--url", help="własny adres formularza (np. link ATS)")
    form.add_argument("--headless", action="store_true", help="uruchom bez okna (tylko test)")
    form.add_argument("--no-wait", action="store_true", help="nie czekaj na Enter po wypełnieniu")
    form.set_defaults(func=cmd_form)

    enrich = subparsers.add_parser("enrich", help="dociągnij opisy, e-maile i linki ATS do ofert")
    enrich.add_argument("--limit", type=int, default=10)
    enrich.set_defaults(func=cmd_enrich)

    llm_test = subparsers.add_parser("llm-test", help="sprawdź konfigurację LLM/OpenRouter")
    llm_test.set_defaults(func=cmd_llm_test)

    profile = subparsers.add_parser("profile", help="sprawdź kompletność profile.yaml")
    profile.set_defaults(func=cmd_profile)
    return parser


def main(argv: list[str] | None = None) -> int:
    _setup_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as exc:
        print(f"Konfiguracja: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nPrzerwano.")
        return 130
