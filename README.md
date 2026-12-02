# .NET Job Radar

Lokalny radar ofert pracy dla stanowisk **.NET Developer** i **Full Stack Developer (.NET)**.
Zbiera ogłoszenia z NoFluffJobs, JustJoin.it i Bulldogjob, filtruje je według Twoich zasad
lokalizacji, ocenia dopasowanie, generuje list motywacyjny i przygotowuje paczkę aplikacyjną.
Potrafi też wysłać aplikację e-mailem — ale tylko na adres opublikowany w ogłoszeniu i tylko
po Twoim zatwierdzeniu.

## Zasada lokalizacji

| Forma pracy w ofercie | Decyzja |
|---|---|
| zdalna | przyjęta niezależnie od miasta |
| stacjonarna | przyjęta tylko dla **Gdańska i Sopatu** |
| hybrydowa | przyjęta tylko dla **Gdańska i Sopatu** (opcjonalnie Trójmiasto) |
| nieoznaczona | przyjęta, gdy miasto to Gdańsk/Sopot, albo opis wskazuje pracę zdalną |

Reguły są w `config.yaml` → `filters.location`. `allow_tricity: true` dopuszcza też Gdynię.

## Szybki start

```powershell
cd <ścieżka do projektu>
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item config.example.yaml config.yaml   # jeśli nie istnieje
Copy-Item .env.example .env                 # SMTP/Telegram — opcjonalnie

python main.py profile                      # sprawdź profil i CV
python main.py scan --open                  # skan + paczki + raport HTML
```


## Komendy

| Komenda | Co robi |
|---|---|
| `python main.py scan` | skanuje portale, filtruje, zapisuje nowe oferty, generuje raport i paczki dla najlepszych trafień; wysyła digest e-mail/Telegram, jeśli są nowe oferty |
| `python main.py run` | to samo co `scan` (czytelny alias do codziennego uruchomienia) |
| `python main.py list` | lista ofert z bazy (`--status accepted`, `--all`, `--limit 50`) |
| `python main.py prepare --limit 5` | przygotowuje paczki dla kolejnych trafionych ofert |
| `python main.py prepare --id <id>` | przygotowuje konkretną ofertę (fragment ID wystarczy) |
| `python main.py approve --all` | zatwierdza przygotowane aplikacje e-mail do wysyłki |
| `python main.py send --limit 3` | wysyła zatwierdzone aplikacje (pyta o każdą; `--yes` pomija pytania) |
| `python main.py send --dry-run` | buduje wiadomości i sprawdza załączniki, nic nie wysyła |
| `python main.py mark <id>` | oznacza aplikację wysłaną ręcznie przez portal/ATS |
| `python main.py form <id>` | otwiera formularz oferty w przeglądarce, wypełnia pola i CV (bez wysyłki) |
| `python main.py enrich --limit 10` | dociąga opisy, e-maile i bezpośrednie linki ATS do ofert |
| `python main.py llm-test` | sprawdza OpenRouter/LLM (model, fallback, konto, testowe zapytanie) |
| `python main.py smtp-test` | wysyła testową wiadomość, żeby sprawdzić SMTP z `.env` |
| `python main.py status` | liczby ze bazy, ostatni skan, stan SMTP |
| `python main.py report --open` | regeneruje i otwiera raport HTML |

Flagi `scan`: `--no-prepare` (tylko skan), `--no-notify` (bez Telegrama), `--open`.

Raport (`data/reports/latest.html`) domyślnie pokazuje tylko trafione oferty. Przełącznik
„Zakres” odsłania wszystkie lub wyłącznie odrzucone, a filtry pozwalają zawęzić listę po
źródle, formie pracy, statusie aplikacji i minimalnym dopasowaniu. Wyszukiwarka ignoruje
polskie znaki („gdansk” znajdzie „Gdańsk”). Kliknięcie „Dopasowanie” lub „Publikacja”
sortuje tabelę.

## Przepływ aplikowania

1. `scan` znajduje oferty i tworzy katalog w `data/outbox/<data>/<firma>-<stanowisko>-<hash>/`:
   - `list-motywacyjny.txt` — gotowa treść wiadomości,
   - `cv-*.pdf` — Twoje CV,
   - `oferta.md` — kopia opisu (gdy ogłoszenie zniknie),
   - `aplikacja.eml` — gotowy szkic e-maila z CV (kanał e-mail),
   - `PRZECZYTAJ.txt` — instrukcja dla danej oferty.
2. **Kanał e-mail** włącza się wyłącznie wtedy, gdy w treści ogłoszenia jest opublikowany
   adres do aplikowania (`hr@`, `jobs@`, `career@`, `rekrutacja@` itp.). Adresy osobiste
   (np. kontakt RODO) są domyślnie pomijane — włączasz je świadomie przez
   `application.allow_personal_emails: true`.
3. `approve` jest wymagane przed wysyłką (`application.require_approval: true`).
4. `send` wysyła przez SMTP z CV w załączniku, respektuje dzienny limit i zapisuje
   `Message-ID` w bazie.
5. Oferty bez adresu e-mail zostają jako **manual** — aplikujesz przez link z paczki
   i oznaczasz `python main.py mark <id>`.

### SMTP (Gmail)

1. Włącz uwierzytelnianie dwuetapowe.
2. Wygeneruj **hasło aplikacji** (Google → Bezpieczeństwo → Hasła aplikacji).
3. Uzupełnij `.env`:

```dotenv
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USER=twoj.adres@gmail.com
SMTP_PASSWORD=haslo-aplikacji
SMTP_FROM=twoj.adres@gmail.com
```

Test bez wysyłki: `python main.py send --dry-run`.

Test samego SMTP (wysyła krótką wiadomość na Twój adres): `python main.py smtp-test`.
Gmail wymaga **16-znakowego hasła aplikacji** (bez spacji) i włączonego 2FA — zwykłe hasło
do konta nie zadziała.

Jeśli nie chcesz konfigurować SMTP, otwórz `aplikacja.eml` z paczki — mail klient otworzy
gotowy szkic z adresatem, tematem, listem i CV w załączniku; wystarczy kliknąć „Wyślij”.

### Formularze (tryb assisted)

```powershell
python main.py form <id>                  # otwiera stronę oferty / ATS i wypełnia formularz
python main.py form <id> --url https://...  # wskaż bezpośredni link do formularza
```

Radar uruchamia widoczną przeglądarkę (Edge/Chrome przez Playwright) i próbuje wypełnić:
imię i nazwisko, e-mail, telefon, LinkedIn, GitHub, portfolio, list motywacyjny oraz CV.
Jeśli oferta prowadzi przez przycisk „Aplikuj” i ekran rejestracji, asystent klika „Apply”
i „Skip”, a gdy pojawi się formularz logowania — czeka, aż zalogujesz się ręcznie (sesja
zostaje zapisana). Pola są podświetlane, wymagane zgody oznaczane na pomarańczowo (zaznaczasz
je sam), a zrzut ekranu trafia do `data/forms/`. **Nic nie jest wysyłane automatycznie** —
sprawdzasz dane i klikasz „Wyślij” sam. Po powrocie do konsoli możesz od razu oznaczyć
aplikację jako wysłaną (`y`).

Asystent zapamiętuje też bezpośredni link ATS, do którego prowadziła aplikacja (np. Recruitify,
Lever, Greenhouse) i zapisuje go w bazie — kolejne `form <id>` otworzy już właściwy formularz,
z pominięciem portalu. Linki z opisów ofert dociąga `python main.py enrich`.

- Brak logowania, obchodzenia CAPTCHA i auto-submit — to świadome ograniczenia.
- Profil przeglądarki jest trwały (`data/browser-profile`), więc możesz ręcznie zalogować się
  na portal i skorzystać z niego przy kolejnych ofertach.
- Jeśli nie masz Edge/Chrome: `python -m playwright install chromium`.
- Formularze portalowe (JustJoin/NoFluffJobs) często wymagają logowania — wtedy otwiera się
  strona oferty, a resztę kończysz ręcznie; linki ATS wypełnią się automatycznie.
- Uzupełnij `profile.links.linkedin` / `github`, jeśli chcesz, żeby asystent wypełniał też te pola.

### Co chroni Cię przed masową wysyłką

- wysyłka tylko na adresy **opublikowane w konkretnym ogłoszeniu**;
- brak logowania do portali i brak obchodzenia CAPTCHA;
- `require_approval`, `daily_limit` (domyślnie 5) i pytanie o zgodę przy każdej wysyłce;
- blokada adresów portali (`justjoin.it`, `nofluffjobs.com`, `pracuj.pl`…);
- brak danych uwierzytelniających w repozytorium — tylko `.env`.

## Konfiguracja

Najważniejsze sekcje `config.yaml`:

| Sekcja | Znaczenie |
|---|---|
| `filters.role` | słowa decydujące, że oferta jest rolą deweloperską i zawiera .NET/C# |
| `filters.location` | `onsite_cities`, `allow_tricity`, `accept_remote`, `accept_hybrid` |
| `filters.seniority.blocked` | np. `[intern, junior]` |
| `filters.min_monthly_salary` | 0 = bez filtra |
| `expire_after_days` | po ilu dniach nieobecności na portalach oferta staje się „wygasła” (domyślnie 3) |
| `sources.*.searches` | adresy listingów; możesz dodać własne zapytania |
| `application.*` | e-mail, zgoda, dzienny limit, auto-przygotowanie paczek |
| `letter.mode` | `template` (domyślnie, bez chmury), `llm`, `auto` |

`config.yaml`, `profile.yaml`, `.env` i `data/` są w `.gitignore` — nie trafią do repo.

### List motywacyjny i LLM

Domyślnie list powstaje z szablonu i faktów z `profile.yaml` + treści oferty (bez wysyłania
danych gdziekolwiek). Opcjonalnie możesz włączyć lokalne Ollama:

```powershell
ollama pull qwen2.5:7b
```

```yaml
letter:
  mode: auto
  llm:
    enabled: true
    base_url: http://localhost:11434/v1
    model: qwen2.5:7b
    allow_cloud: false
```

Chmurowy dostawca (OpenAI/OpenRouter) wymaga `allow_cloud: true` — to świadoma zgoda na
przekazanie CV do procesora poza EOG (RODO art. 28/46) i zapoznanie się z jego DPA.

### OpenRouter

```dotenv
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL=openai/gpt-4o-mini
LLM_API_KEY=sk-or-v1-...
```

W `config.yaml` ustaw `letter.mode: auto`, `letter.llm.enabled: true` oraz
`letter.llm.allow_cloud: true`. Nagłówki `HTTP-Referer`/`X-Title` są wysyłane automatycznie
(możesz je nadpisać przez `letter.llm.referer` i `letter.llm.title`).

**Ważne:** płatne modele wymagają środków/limitu w panelu OpenRouter. Przy limicie `0`
API zwraca 403 — radar próbuje wtedy modeli zapasowych, a ostatecznie wraca do szablonu
z komunikatem „limit/środki klucza OpenRouter wyczerpane”. Modele `:free` działają przy
zerowym saldzie, ale bywają rate-limitowane po stronie dostawcy, dlatego warto ustawić
`fallback_models`.

Sprawdzenie konfiguracji i salda:

```powershell
python main.py llm-test
```

Aktualna konfiguracja lokalna używa darmowego `particle-ai/particle-1:free` z fallbackami
(`nvidia/nemotron-3-ultra-550b-a55b:free`, `google/gemma-4-26b-a4b-it:free`). Darmowe
warianty mogą przetwarzać dane inaczej niż płatne — przed wysłaniem CV sprawdź politykę
dostawcy. List motywacyjny z LLM dostaje automatycznie stopkę z danymi kontaktowymi
i klauzulą RODO, jeśli model ich nie dodał.

## Automatyzacja

### Windows (zalecane)

Gotowy runner i instalator zadania:

```powershell
# codziennie o 08:00; uruchamia się też po obudzeniu, jeśli godzina została pominięta
powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Time 08:00
```

Co robi zadanie `DotNetJobRadar`:
1. `main.py scan` — pobiera oferty, filtruje, oznacza wygasłe,
2. generuje raport HTML i do 5 paczek aplikacyjnych (`auto_prepare_limit`),
3. wysyła digest e-mail na Twój adres (SMTP z `.env`) oraz Telegram, jeśli skonfigurowany,
4. loguje przebieg do `data/logs/radar-YYYY-MM-DD.log`.

Ręczne uruchomienie tego samego przebiegu:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_daily.ps1
```

Zadanie działa w kontekście zalogowanego użytkownika. Sprawdzenie:

```powershell
Get-ScheduledTask -TaskName DotNetJobRadar
Get-ScheduledTaskInfo -TaskName DotNetJobRadar
```

### macOS (launchd)

```bash
cd ~/dotnet-job-radar
./scripts/install_launchd.sh 8      # codziennie o 08:00
```

Zadanie `com.aleksander.dotnetjobradar` działa jako LaunchAgent zalogowanego użytkownika;
jeśli Mac był uśpiony, system uruchomi je po wybudzeniu. Logi: `data/logs/`.
Ręczne uruchomienie: `./scripts/run_daily.sh` lub
`launchctl kickstart -k gui/$(id -u)/com.aleksander.dotnetjobradar`.

### Co jest automatyczne, a co nie

- **Automatyczne:** skanowanie, filtry, deduplikacja, wygaszanie, raport, paczki, listy (LLM lub szablon), digest e-mail/Telegram.
- **Wymaga Twojej decyzji:** zatwierdzenie i wysyłka e-maila (`require_approval: true`, `daily_limit: 5`) oraz kliknięcie „Wyślij” w formularzu. To celowe: chroni przed błędnymi aplikacjami, CAPTCHA i łamaniem regulaminów portali.
- **Formularze:** asystent (`form <id>`) wypełnia dane i CV, ale nie klika „Wyślij”.

### GitHub Actions

Workflow `.github/workflows/scan.yml` uruchamia się ręcznie (`workflow_dispatch`).
Wymaga sekretów `PROFILE_YAML` (treść `profile.yaml`) i opcjonalnie `CV_BASE64`
(zawartość PDF w base64). Używaj go wyłącznie w **prywatnym** repozytorium — baza i raport
zawierają dane osobowe. Wysyłka e-mail pozostaje lokalna.

## Źródła i etyka

- NoFluffJobs: publiczne strony wyników; `robots.txt` zabrania `/api/`, więc API nie jest używane.
- JustJoin.it: publiczne listingi i dane JSON-LD ofert.
- Bulldogjob: publiczne listingi i JSON-LD.
- Klient HTTP ma 1,5 s przerwy na host, cache 15 min, retry z backoffem i respektuje `robots.txt`.
- Nie buduj z tego bazy kontaktów ani nie wysyłaj ofert masowo — to zmienia narzędzie
  osobiste w spam i narusza regulaminy portali.

## Rozwiązywanie problemów

| Objaw | Przyczyna / rozwiązanie |
|---|---|
| `HTTP 403` / „Just a moment…” | Cloudflare zablokował request — odczekaj, zwiększ `request_delay_seconds`, sprawdź `user_agent` |
| `robots.txt nie zezwala` | źródło zmieniło politykę; użyj innego adresu listingu lub wyłącz źródło |
| 0 ofert z danego portalu | zmieniła się struktura HTML — zobacz `tests/test_sources.py`, popraw parser |
| List nie zawiera adresu e-mail | oferta nie publikuje adresu; skorzystaj z paczki manualnej |
| Brak paczek po skanie | sprawdź `application.auto_prepare` i czy profil ma `cv_path` |
| `Brak interaktywnej konsoli` | użyj `send --yes` w zadaniu automatycznym |

## Rozwój

```
jobradar/
  cli.py          # komendy
  scanner.py      # pipeline: źródła → filtry → SQLite → raport
  sources/        # adaptery portali (NoFluffJobs, JustJoin, Bulldogjob)
  filters.py      # reguły roli i lokalizacji
  letters.py      # szablon + opcjonalny LLM
  applications.py # paczki, zatwierdzanie, wysyłka
  forms.py        # asystent formularzy Playwright (wypełnianie, bez wysyłki)
  db.py           # repozytorium SQLite
  report.py       # raport HTML
tests/            # 103 testy offline (parsery, filtry, paczki, SMTP, formularze, raport)
```

Nowe źródło = klasa z `collect()` i `enrich()` + wpis w `jobradar/sources/__init__.py`.
Testy: `pip install -r requirements-dev.txt && python -m pytest -q`.

## Weryfikacja profilu

Dane w `profile.yaml` pochodzą z Twojego CV. Obecny pracodawca jest podany w `profile.yaml`
(do potwierdzenia). Przed pierwszym `send` sprawdź też okresy zatrudnienia oraz
— jeśli chcesz je podawać — oczekiwania finansowe i dostępność.

`profile.yaml` jest lokalny i wpisany do `.gitignore`; nie trafia do repozytorium.

## Uwaga prawna

Narzędzie automatyzuje Twoje własne aplikacje. To Ty pozostajesz nadawcą każdego e-maila
i administratorem przetwarzanych danych. Asystent formularzy tylko wypełnia pola w Twojej
przeglądarce — wysyłkę zatwierdzasz kliknięciem i ponosisz odpowiedzialność za zgodność
z regulaminem portalu. Kontaktuje się wyłącznie z adresami opublikowanymi w wybranych
ofertach i tylko po Twoim zatwierdzeniu. Respektuj regulaminy i `robots.txt` portali;
nie pozyskuj danych masowo i nie redystrybuuj ogłoszeń. Jeśli korzystasz z chmurowego
LLM, sprawdź jego warunki przetwarzania danych (RODO art. 28/46). To nie jest porada prawna.

`data/radar.sqlite3` i paczki zawierają dane osobowe (CV, listy, adresy rekruterów) w formie
niezaszyfrowanej. Profil przeglądarki (`data/browser-profile`) zawiera ciasteczka sesji portali.
Włącz szyfrowanie dysku (BitLocker/FileVault), nie synchronizuj katalogu `data/` do chmury
i trzymaj repozytorium jako prywatne.
