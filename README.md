# DockFlow

System awizacji dostaw i automatycznego przydziału ramp dla centrum dystrybucyjnego.

## Uruchomienie

Wymagany Python 3.12. Pierwsze uruchomienie instaluje biblioteki i przygotowuje dane (około minuty).

```bash
python3.12 start.py
```

Aplikacja: http://localhost:8000. Dokumentacja API (Swagger): http://localhost:8000/api/docs/. Na stronie logowania są konta demonstracyjne wszystkich ról. `--reset` odtwarza dane.

Wersja w kontenerach (PostgreSQL 16 + aplikacja), adres http://localhost:8080:

```bash
docker compose up --build
```

## Struktura

| Katalog | Zawartość |
|---|---|
| `db/01_schema.sql` | tabele, klucze, ograniczenia (CHECK, UNIQUE, EXCLUDE) |
| `db/02_logic.sql` | funkcje, wyzwalacze, widoki, zadania pg_cron |
| `db/03_security.sql` | role, uprawnienia, Row-Level Security |
| `db/04_application.sql` | konta, ustawienia, wolne okna, wskaźniki raportu |
| `backend/` | API: Django REST Framework, logowanie, raport PDF, e-mail |
| `frontend/` | interfejs: React (gotowa wersja w `frontend/dist`) |
| `simulator/generate_history.py` | dane z 3 miesięcy pracy centrum (etap 1) |
| `simulator/engine.py` | symulacja pracy placu minuta po minucie (etap 2) |
| `simulator/comparison.py` | porównanie: kolejka bez systemu i DockFlow |
| `tests/` | testy bazy, API i interfejsu wraz z wynikami |
| `docs/` | zrzuty ekranu i przykładowy raport PDF |
| `figures/` | model konceptualny, ERD, diagram sekwencji, makiety |

## Testy

```bash
.venv/bin/python tests/test_database.py
.venv/bin/python tests/test_api.py
.venv/bin/pip install playwright && .venv/bin/python tests/test_e2e.py
```

Test interfejsu wymaga zainstalowanej przeglądarki Google Chrome.
