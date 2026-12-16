"""Testy API generowania i odczytu quizów."""

from datetime import datetime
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
from app.models import Material, Quiz, QuizQuestion, Subject, User
from app.services.ai_client import AIClientError
from app.services.quiz_ai import QuizValidationError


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


class FakeQuizDBSession:
    def __init__(self):
        self.subjects = [
            Subject(id=1, owner_id=7, name="Analiza matematyczna", description="Całki"),
        ]
        self.materials = [
            Material(
                id=20,
                subject_id=1,
                title="Wykład 3: Całki",
                type="pdf",
                url_or_path="https://example.edu/calki.pdf",
                est_minutes=45,
            )
        ]
        self.quizzes = []

    async def execute(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        rows_by_entity = {
            Subject: [s for s in self.subjects if s.owner_id == 7],
            Material: self.materials,
            Quiz: [q for q in self.quizzes if q.created_by == 7],
        }
        return FakeResult(rows_by_entity[entity])


class TestQuizzesAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = FakeQuizDBSession()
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

    def _make_quiz_and_questions(self, *, material_id: int | None = 20):
        quiz = Quiz(
            id=100,
            subject_id=1,
            material_id=material_id,
            created_by=7,
            generation_id=55,
            title="Quiz z analizy",
            created_at=datetime(2026, 12, 13, 12, 0),
        )
        question = QuizQuestion(
            id=200,
            quiz_id=100,
            position=1,
            question_text="Jaka jest pochodna sin(x)?",
            options={"A": "cos(x)", "B": "-cos(x)", "C": "sin(x)", "D": "-sin(x)"},
            correct_option="A",
            explanation="Pochodna funkcji sin(x) to cos(x).",
        )
        return quiz, [question]

    async def test_generate_quiz_from_material_and_source_text_hides_answers(self):
        quiz, questions = self._make_quiz_and_questions(material_id=20)
        generate = AsyncMock(return_value=(55, quiz, questions))

        with patch("app.api.quizzes.generate_quiz", generate):
            response = await self.client.post(
                "/api/quizzes/generate",
                json={
                    "subject_id": 1,
                    "material_id": 20,
                    "source_text": "Pochodna sin(x) to cos(x).",
                    "question_count": 3,
                    "difficulty": "hard",
                    "notes": "Skupić się na funkcjach trygonometrycznych",
                },
            )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["id"], 100)
        self.assertEqual(body["material_id"], 20)
        self.assertEqual(len(body["questions"]), 1)
        self.assertNotIn("correct_option", body["questions"][0])
        self.assertNotIn("explanation", body["questions"][0])

        context = generate.await_args.kwargs["context"]
        self.assertEqual(context.subject_id, 1)
        self.assertEqual(context.material_id, 20)
        self.assertEqual(context.material_url_or_path, "https://example.edu/calki.pdf")
        self.assertEqual(context.material_content, "Pochodna sin(x) to cos(x).")
        self.assertEqual(context.question_count, 3)
        self.assertEqual(context.difficulty, "hard")

    async def test_generate_quiz_from_subject_only_normalizes_whitespace_source_text(self):
        quiz, questions = self._make_quiz_and_questions(material_id=None)
        generate = AsyncMock(return_value=(55, quiz, questions))

        with patch("app.api.quizzes.generate_quiz", generate):
            response = await self.client.post(
                "/api/quizzes/generate",
                json={
                    "subject_id": 1,
                    "source_text": "   \n\t  ",
                },
            )

        self.assertEqual(response.status_code, 201)
        context = generate.await_args.kwargs["context"]
        self.assertIsNone(context.material_id)
        self.assertIsNone(context.material_content)
        self.assertEqual(context.question_count, 5)
        self.assertEqual(context.difficulty, "medium")

    async def test_missing_subject_or_material_returns_404(self):
        self.db.subjects = []
        response = await self.client.post(
            "/api/quizzes/generate",
            json={"subject_id": 999},
        )
        self.assertEqual(response.status_code, 404)

        self.db.subjects = [
            Subject(id=1, owner_id=7, name="Analiza matematyczna", description="Całki"),
        ]
        self.db.materials = []
        response = await self.client.post(
            "/api/quizzes/generate",
            json={"subject_id": 1, "material_id": 999},
        )
        self.assertEqual(response.status_code, 404)

    async def test_invalid_request_parameters_return_422(self):
        for payload in (
            {"subject_id": True},
            {"subject_id": 1, "material_id": True},
            {"subject_id": 1, "question_count": True},
            {"subject_id": 1, "question_count": 0},
            {"subject_id": 1, "question_count": 21},
            {"subject_id": 1, "difficulty": "extreme"},
        ):
            with self.subTest(payload=payload):
                response = await self.client.post("/api/quizzes/generate", json=payload)
                self.assertEqual(response.status_code, 422)

    async def test_ai_and_validation_errors_return_502_and_missing_config_returns_503(self):
        for error in (
            AIClientError("Dostawca AI niedostępny"),
            QuizValidationError("Niepoprawny format quizu"),
        ):
            with self.subTest(error=type(error).__name__):
                with patch(
                    "app.api.quizzes.generate_quiz",
                    new=AsyncMock(side_effect=error),
                ):
                    response = await self.client.post(
                        "/api/quizzes/generate",
                        json={"subject_id": 1},
                    )
                self.assertEqual(response.status_code, 502)

        app.dependency_overrides.pop(get_ai_client, None)
        with patch(
            "app.api.dependencies.AIClient.from_settings",
            side_effect=ValueError("Brak klucza AI_API_KEY"),
        ):
            response = await self.client.post(
                "/api/quizzes/generate",
                json={"subject_id": 1},
            )
        self.assertEqual(response.status_code, 503)

    async def test_list_and_get_quiz_hide_answers_and_reject_foreign_quiz(self):
        quiz, questions = self._make_quiz_and_questions(material_id=20)
        quiz.questions = questions
        self.db.quizzes = [quiz]

        response = await self.client.get("/api/quizzes?subject_id=1")
        self.assertEqual(response.status_code, 200)
        listed = response.json()
        self.assertEqual([item["id"] for item in listed], [100])
        self.assertNotIn("correct_option", listed[0]["questions"][0])
        self.assertNotIn("explanation", listed[0]["questions"][0])

        response = await self.client.get("/api/quizzes/100")
        self.assertEqual(response.status_code, 200)
        detail = response.json()
        self.assertEqual(detail["id"], 100)
        self.assertNotIn("correct_option", detail["questions"][0])
        self.assertNotIn("explanation", detail["questions"][0])

        foreign_quiz = Quiz(
            id=101,
            subject_id=1,
            material_id=None,
            created_by=8,
            generation_id=None,
            title="Cudzy quiz",
            created_at=datetime(2026, 12, 13, 12, 0),
        )
        self.db.quizzes = [foreign_quiz]
        response = await self.client.get("/api/quizzes/101")
        self.assertEqual(response.status_code, 404)

    async def test_generate_quiz_uses_extracted_text_and_multiple_materials(self):
        self.db.materials = [
            Material(
                id=20,
                subject_id=1,
                title="Wykład 1",
                type="pdf",
                url_or_path="subjects/1/a.pdf",
                est_minutes=30,
                extracted_text="Treść wykładu pierwszego o granicach.",
            ),
            Material(
                id=21,
                subject_id=1,
                title="Wykład 2",
                type="md",
                url_or_path="subjects/1/b.md",
                est_minutes=20,
                extracted_text=None,
            ),
        ]
        quiz, questions = self._make_quiz_and_questions(material_id=None)
        generate = AsyncMock(return_value=(55, quiz, questions))

        with patch("app.api.quizzes.generate_quiz", generate):
            response = await self.client.post(
                "/api/quizzes/generate",
                json={
                    "subject_id": 1,
                    "material_id": 20,
                    "material_ids": [20, 21],
                    "source_text": "Dodatkowe notatki studenta.",
                },
            )

        self.assertEqual(response.status_code, 201)
        context = generate.await_args.kwargs["context"]
        self.assertIsNone(context.material_id)
        self.assertEqual([m.id for m in context.materials], [20, 21])
        self.assertEqual([m.title for m in context.materials], ["Wykład 1", "Wykład 2"])
        self.assertEqual([m.has_extracted_text for m in context.materials], [True, False])
        self.assertIn("Treść wykładu pierwszego o granicach.", context.material_content)
        self.assertIn("Dodatkowe notatki studenta.", context.material_content)


if __name__ == "__main__":
    unittest.main()
