# Backend

API aplikacji SPL: FastAPI (Python, asynchroniczne), PostgreSQL, SQLAlchemy 2.0 (async) i migracje Alembic.

## Zakres

- endpointy i walidacja żądań,
- logika biznesowa: plany, zadania, quizy, postępy,
- serwis generowania AI: prompty, wywołanie modelu, walidacja odpowiedzi schematem, limity i rejestr kosztów,
- dostęp do bazy danych i migracje.

## Zasady

- Model AI wywołuje wyłącznie backend. Klucz API jest tylko w zmiennych środowiskowych i nie trafia do repozytorium.
- Generowanie planu jest wieloetapowe, dlatego mieszka w osobnym serwisie, który da się później przenieść za kolejkę zdarzeń.
- Schemat bazy powstaje z migracji na podstawie diagramu ERD (zob. `docs/`).

## Struktura katalogów

Układ aplikacji bazuje na architekturze warstwowej wewnątrz modułu `app/`:

```text
backend/
├── app/
│   ├── api/            # endpointy i routery FastAPI (np. health, plany, quizy)
│   │   └── health.py
│   ├── core/           # konfiguracja (Pydantic Settings), stałe, zabezpieczenia
│   │   └── config.py
│   ├── db/             # [planowane] konfiguracja sesji bazy danych i Alembic
│   ├── models/         # [planowane] modele tabel SQLAlchemy
│   ├── schemas/        # [planowane] schematy walidacji danych (Pydantic DTO)
│   ├── services/       # [planowane] logika biznesowa i integracja z LLM
│   └── main.py         # punkt startowy aplikacji FastAPI
├── .env.example        # wzorzec zmiennych środowiskowych
├── requirements.txt    # zależności projektu
└── README.md
```

## Uruchomienie lokalne
[uzupełnić po issue #6]

1. **Przygotowanie środowiska wirtualnego:**
   ```bash
   cd backend
   python -m venv venv
   source venv/bin/activate       # Linux / macOS
   # venv\Scripts\activate        # Windows
   ```

2. **Instalacja zależności:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Konfiguracja zmiennych środowiskowych:**
   ```bash
   cp .env.example .env
   # W pliku .env uzupełnij brakujące wartości (np. AI_API_KEY)
   ```

4. **Uruchomienie serwera deweloperskiego:**
   ```bash
   uvicorn app.main:app --reload
   ```

Aplikacja będzie dostępna pod adresem: `http://127.0.0.1:8000`  
Interaktywna dokumentacja OpenAPI (Swagger UI): `http://127.0.0.1:8000/docs`

## Plany nauki

- `POST /api/plans/generate` generuje plan z wybranych egzaminów (`exam_ids`) lub wszystkich nadchodzących egzaminów użytkownika. Opcjonalne `period_start`, `period_end`, `notes` i `timezone_name` pozwalają doprecyzować zakres; domyślną strefą czasową jest `Europe/Warsaw`.
- `GET /api/plans` zwraca plany zalogowanego użytkownika od najnowszego wraz z zadaniami.
- `GET /api/plans/{plan_id}` zwraca szczegóły planu użytkownika wraz z zadaniami.

Nowy plan archiwizuje wcześniejsze aktywne plany użytkownika dopiero po poprawnej walidacji odpowiedzi AI. Brak zdefiniowanej dostępności tygodniowej nie blokuje generowania.

## Quizy

- `POST /api/quizzes/generate` generuje quiz dla przedmiotu (`subject_id`) na podstawie opcjonalnego materiału z bazy (`material_id`), wklejonego tekstu (`source_text`) lub samych metadanych przedmiotu.
- `GET /api/quizzes` zwraca quizy zalogowanego użytkownika (z opcjonalnym filtrem `subject_id`).
- `GET /api/quizzes/{quiz_id}` zwraca quiz wraz z pytaniami (bez `correct_option` i `explanation` przed rozwiązaniem podejścia).
- `POST /api/quizzes/{quiz_id}/attempts` zapisuje podejście i odpowiedzi użytkownika; poprawność i wynik procentowy liczy serwer, a odpowiedź zwraca `correct_option` i `explanation`.
- `GET /api/quizzes/{quiz_id}/attempts` zwraca listę podejść zalogowanego użytkownika do quizu (od najnowszego).
- `GET /api/quizzes/{quiz_id}/attempts/{attempt_id}` zwraca szczegóły podejścia wraz z poprawnymi odpowiedziami i wyjaśnieniami.

