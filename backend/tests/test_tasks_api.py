"""Testy API aktualizacji statusu zadań planu nauki."""

from datetime import date, datetime
import os
import unittest

import httpx

os.environ.setdefault("AI_API_KEY", "test-key")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test:test@localhost:5432/test",
)

from app.api.dependencies import get_current_user, get_db
from app.main import app
from app.models import Task, User


class FakeScalars:
    def __init__(self, values):
        self.values = values

    def first(self):
        return self.values[0] if self.values else None


class FakeResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return FakeScalars(self.values)


class FakeTaskSession:
    def __init__(self, tasks):
        self.tasks = tasks
        self.commit_count = 0
        self.refresh_count = 0

    async def execute(self, _statement):
        # Symulacja odczytu zadania należącego do zalogowanego użytkownika (id=7).
        return FakeResult([task for task in self.tasks if task.user_id == 7])

    async def commit(self):
        self.commit_count += 1

    async def refresh(self, _instance):
        self.refresh_count += 1


class TestTasksAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.task = Task(
            id=50,
            user_id=7,
            subject_id=1,
            plan_id=40,
            material_id=20,
            title="Powtórka całek",
            scheduled_date=date(2026, 12, 8),
            duration_min=60,
            status="planned",
            completed_at=None,
        )
        self.db = FakeTaskSession([self.task])
        self.user = User(id=7, email="student@example.com", password_hash="hash")

        async def override_db():
            yield self.db

        async def override_user():
            return self.user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()

    async def test_mark_completed_skipped_and_planned(self):
        response = await self.client.patch(
            "/api/tasks/50",
            json={"status": "completed"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "completed")
        self.assertIsNotNone(body["completed_at"])

        response = await self.client.patch(
            "/api/tasks/50",
            json={"status": "skipped"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "skipped")
        self.assertIsNone(body["completed_at"])

        response = await self.client.patch(
            "/api/tasks/50",
            json={"status": "planned"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "planned")
        self.assertIsNone(body["completed_at"])
        self.assertEqual(self.db.commit_count, 3)

    async def test_invalid_status_returns_422(self):
        response = await self.client.patch(
            "/api/tasks/50",
            json={"status": "in_progress"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.db.commit_count, 0)

    async def test_missing_or_foreign_task_returns_404(self):
        self.db.tasks = [
            Task(
                id=51,
                user_id=8,
                subject_id=1,
                plan_id=41,
                material_id=None,
                title="Cudze zadanie",
                scheduled_date=date(2026, 12, 8),
                duration_min=30,
                status="planned",
                completed_at=datetime(2026, 12, 8, 12, 0),
            )
        ]
        response = await self.client.patch(
            "/api/tasks/51",
            json={"status": "completed"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.db.commit_count, 0)


if __name__ == "__main__":
    unittest.main()
