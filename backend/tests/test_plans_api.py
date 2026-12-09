"""Testy API planów nauki."""

from datetime import date, datetime, time, timezone
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

os.environ.setdefault("AI_API_KEY", "test-key")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test:test@localhost:5432/test",
)

from app.api.dependencies import get_ai_client, get_current_user, get_db
from app.main import app
from app.models import Exam, Material, StudyAvailability, StudyPlan, Subject, Task, User
from app.schemas.study_plan import StudyPlanGenerateRequest
from app.services.ai_client import AIClientError
from app.services.study_plan_ai import StudyPlanValidationError


class FakeScalars:
    def __init__(self, values):
        self.values = values

    def all(self):
        return self.values

    def first(self):
        return self.values[0] if self.values else None


class FakeResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return FakeScalars(self.values)


class FakeAsyncSession:
    def __init__(self):
        self.executed_statements = []
        self.exams = [
            Exam(
                id=10,
                subject_id=1,
                created_by=7,
                title="Egzamin z analizy",
                exam_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
            )
        ]
        self.subjects = [
            Subject(id=1, owner_id=7, name="Analiza", description="Całki")
        ]
        self.materials = [
            Material(
                id=20,
                subject_id=1,
                title="Notatki",
                type="pdf",
                est_minutes=60,
            )
        ]
        self.availability = [
            StudyAvailability(
                id=30,
                user_id=7,
                weekday=0,
                start_time=time(16),
                end_time=time(18),
            )
        ]
        self.plans = []

    async def execute(self, statement):
        self.executed_statements.append(statement)
        entity = statement.column_descriptions[0]["entity"]
        rows_by_entity = {
            Exam: [exam for exam in self.exams if exam.created_by == 7],
            Subject: [subject for subject in self.subjects if subject.owner_id == 7],
            Material: self.materials,
            StudyAvailability: [
                slot for slot in self.availability if slot.user_id == 7
            ],
            StudyPlan: [plan for plan in self.plans if plan.user_id == 7],
        }
        return FakeResult(rows_by_entity[entity])


class TestPlansAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = FakeAsyncSession()
        self.user = User(id=7, email="student@example.com", password_hash="hash")

        async def override_db():
            yield self.db

        async def override_user():
            return self.user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        app.dependency_overrides[get_ai_client] = lambda: object()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()

    async def test_generate_returns_saved_plan_and_uses_related_context(self):
        plan = StudyPlan(
            id=40,
            user_id=7,
            generation_id=39,
            period_start=datetime(2026, 12, 1).date(),
            period_end=datetime(2026, 12, 10).date(),
            explanation="Priorytet dla najbliższego egzaminu.",
            status="active",
        )
        task = Task(
            id=50,
            user_id=7,
            subject_id=1,
            plan_id=40,
            material_id=20,
            title="Powtórka notatek",
            scheduled_date=datetime(2026, 12, 8).date(),
            duration_min=60,
            status="planned",
            completed_at=None,
        )
        generate = AsyncMock(return_value=(39, plan, [task]))

        with patch("app.api.plans.generate_study_plan", generate):
            response = await self.client.post(
                "/api/plans/generate",
                json={
                    "exam_ids": [10],
                    "period_start": "2026-12-01",
                    "timezone_name": "Europe/Warsaw",
                    "notes": "Powtórzyć całki",
                },
            )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["period_end"], "2026-12-10")
        self.assertEqual(body["explanation"], "Priorytet dla najbliższego egzaminu.")
        self.assertEqual(body["tasks"][0]["id"], 50)

        context = generate.await_args.kwargs["context"]
        self.assertEqual([subject.id for subject in context.subjects], [1])
        self.assertEqual([exam.id for exam in context.exams], [10])
        self.assertEqual([material.id for material in context.materials], [20])
        self.assertEqual(len(context.availability), 1)
        self.assertEqual(context.notes, "Powtórzyć całki")

    async def test_generate_allows_empty_availability(self):
        self.db.availability = []
        plan = StudyPlan(
            id=40,
            user_id=7,
            generation_id=39,
            period_start=datetime(2026, 12, 1).date(),
            period_end=datetime(2026, 12, 10).date(),
            explanation="Plan",
            status="active",
        )
        task = Task(
            id=50,
            user_id=7,
            subject_id=1,
            plan_id=40,
            material_id=None,
            title="Powtórka",
            scheduled_date=datetime(2026, 12, 8).date(),
            duration_min=300,
            status="planned",
            completed_at=None,
        )
        generate = AsyncMock(return_value=(39, plan, [task]))

        with patch("app.api.plans.generate_study_plan", generate):
            response = await self.client.post(
                "/api/plans/generate",
                json={
                    "exam_ids": [10],
                    "period_start": "2026-12-01",
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(generate.await_args.kwargs["context"].availability, [])

    async def test_ai_and_validation_errors_return_502(self):
        for error in (
            AIClientError("Dostawca AI niedostępny"),
            StudyPlanValidationError("Niepoprawna odpowiedź AI"),
        ):
            with self.subTest(error=type(error).__name__):
                with patch(
                    "app.api.plans.generate_study_plan",
                    new=AsyncMock(side_effect=error),
                ):
                    response = await self.client.post(
                        "/api/plans/generate",
                        json={
                            "exam_ids": [10],
                            "period_start": "2026-12-01",
                        },
                    )

                self.assertEqual(response.status_code, 502)

    async def test_unknown_timezone_returns_422(self):
        self.assertEqual(
            StudyPlanGenerateRequest(timezone_name=None).timezone_name,
            "Europe/Warsaw",
        )
        response = await self.client.post(
            "/api/plans/generate",
            json={"timezone_name": "Not/A_Timezone"},
        )

        self.assertEqual(response.status_code, 422)

    async def test_exam_ids_reject_booleans_and_empty_lists(self):
        for exam_ids in ([True], []):
            with self.subTest(exam_ids=exam_ids):
                response = await self.client.post(
                    "/api/plans/generate",
                    json={"exam_ids": exam_ids},
                )
                self.assertEqual(response.status_code, 422)

    async def test_missing_exam_and_invalid_period_return_client_errors(self):
        self.db.exams = []
        response = await self.client.post(
            "/api/plans/generate",
            json={
                "exam_ids": [99],
                "period_start": "2026-12-01",
            },
        )
        self.assertEqual(response.status_code, 404)

        response = await self.client.post(
            "/api/plans/generate",
            json={"period_start": "2026-12-01"},
        )
        self.assertEqual(response.status_code, 400)

        self.db.exams = [
            Exam(
                id=10,
                subject_id=1,
                created_by=7,
                title="Egzamin z analizy",
                exam_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
            )
        ]
        response = await self.client.post(
            "/api/plans/generate",
            json={
                "exam_ids": [10],
                "period_start": "2026-12-11",
                "period_end": "2026-12-10",
            },
        )
        self.assertEqual(response.status_code, 400)

    async def test_get_plan_includes_tasks_and_rejects_another_users_plan(self):
        plan = StudyPlan(
            id=40,
            user_id=7,
            generation_id=39,
            period_start=datetime(2026, 12, 1).date(),
            period_end=datetime(2026, 12, 10).date(),
            explanation="Plan",
            status="active",
        )
        plan.tasks = [
            Task(
                id=50,
                user_id=7,
                subject_id=1,
                plan_id=40,
                material_id=None,
                title="Powtórka",
                scheduled_date=datetime(2026, 12, 8).date(),
                duration_min=30,
                status="planned",
                completed_at=None,
            )
        ]
        self.db.plans = [plan]

        response = await self.client.get("/api/plans")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()], [40])

        response = await self.client.get("/api/plans/40")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["tasks"][0]["id"], 50)

        self.db.plans = [
            StudyPlan(
                id=41,
                user_id=8,
                generation_id=None,
                period_start=datetime(2026, 12, 1).date(),
                period_end=datetime(2026, 12, 10).date(),
                explanation="Prywatny plan",
                status="active",
            )
        ]
        response = await self.client.get("/api/plans/41")
        self.assertEqual(response.status_code, 404)

    async def test_generate_without_body_filters_past_exams(self):
        self.db.exams = [
            Exam(
                id=9,
                subject_id=1,
                created_by=7,
                title="Przeszły egzamin",
                exam_at=datetime(2020, 1, 10, 10, tzinfo=timezone.utc),
            ),
            Exam(
                id=10,
                subject_id=1,
                created_by=7,
                title="Przyszły egzamin",
                exam_at=datetime(2099, 12, 20, 10, tzinfo=timezone.utc),
            ),
        ]
        plan = StudyPlan(
            id=40,
            user_id=7,
            generation_id=39,
            period_start=date(2099, 12, 1),
            period_end=date(2099, 12, 20),
            explanation="Plan",
            status="active",
        )
        task = Task(
            id=50,
            user_id=7,
            subject_id=1,
            plan_id=40,
            material_id=None,
            title="Powtórka",
            scheduled_date=date(2099, 12, 15),
            duration_min=60,
            status="planned",
            completed_at=None,
        )
        generate = AsyncMock(return_value=(39, plan, [task]))

        with patch("app.api.plans.generate_study_plan", generate):
            response = await self.client.post("/api/plans/generate")

        self.assertEqual(response.status_code, 201)
        context = generate.await_args.kwargs["context"]
        self.assertEqual([exam.id for exam in context.exams], [10])
        self.assertEqual(context.period_end, date(2099, 12, 20))

    async def test_missing_ai_config_returns_503(self):
        app.dependency_overrides.pop(get_ai_client, None)
        with patch(
            "app.api.dependencies.AIClient.from_settings",
            side_effect=ValueError("Brak klucza AI_API_KEY"),
        ):
            response = await self.client.post("/api/plans/generate", json={})

        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
