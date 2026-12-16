"""Testy rozwiązywania quizu: ocena po stronie serwera i API podejść (issue #25)."""

from datetime import datetime
import os
import unittest

import httpx
from pydantic import ValidationError

os.environ.setdefault("AI_API_KEY", "test-key")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test:test@localhost:5432/test",
)

from app.api.dependencies import get_current_user, get_db
from app.main import app
from app.models import Quiz, QuizAnswer, QuizAttempt, QuizQuestion, User
from app.schemas.quiz import QuizAnswerSubmission, QuizAttemptSubmitRequest
from app.services.quiz_attempts import QuizAttemptError, calculate_score, grade_answers


def make_questions():
    return [
        QuizQuestion(
            id=201,
            quiz_id=100,
            position=1,
            question_text="Pochodna sin(x)?",
            options={"A": "cos(x)", "B": "-cos(x)", "C": "sin(x)", "D": "-sin(x)"},
            correct_option="A",
            explanation="(sin x)' = cos x.",
        ),
        QuizQuestion(
            id=202,
            quiz_id=100,
            position=2,
            question_text="Całka z 2x?",
            options={"A": "x", "B": "x^2 + C", "C": "2", "D": "2x^2"},
            correct_option="B",
            explanation="∫2x dx = x² + C.",
        ),
        QuizQuestion(
            id=203,
            quiz_id=100,
            position=3,
            question_text="Granica 1/x przy x→∞?",
            options={"A": "1", "B": "∞", "C": "0", "D": "brak"},
            correct_option="C",
            explanation="1/x dąży do 0.",
        ),
    ]


def make_quiz(owner_id=7):
    quiz = Quiz(
        id=100,
        subject_id=1,
        material_id=None,
        created_by=owner_id,
        generation_id=55,
        title="Quiz z analizy",
        created_at=datetime(2026, 12, 13, 12, 0),
    )
    quiz.questions = make_questions()
    return quiz


def answers(*pairs):
    return [QuizAnswerSubmission(question_id=q, chosen_option=o) for q, o in pairs]


class TestGrading(unittest.TestCase):
    def test_score_is_percentage_rounded(self):
        self.assertEqual(calculate_score(2, 3), 66.67)
        self.assertEqual(calculate_score(0, 4), 0.0)
        self.assertEqual(calculate_score(5, 5), 100.0)

    def test_grades_using_stored_correct_option(self):
        graded = grade_answers(make_questions(), answers((201, "A"), (202, "C"), (203, "C")))
        self.assertEqual([g.is_correct for g in graded], [True, False, True])

    def test_missing_answer_is_rejected(self):
        with self.assertRaisesRegex(QuizAttemptError, "Brak odpowiedzi na pytania: \\[203\\]"):
            grade_answers(make_questions(), answers((201, "A"), (202, "B")))

    def test_answer_for_foreign_question_is_rejected(self):
        with self.assertRaisesRegex(QuizAttemptError, "spoza quizu: \\[999\\]"):
            grade_answers(make_questions(), answers((201, "A"), (202, "B"), (203, "C"), (999, "A")))

    def test_option_missing_in_question_is_rejected(self):
        questions = make_questions()
        questions[0].options = {"A": "cos(x)", "B": "-cos(x)"}
        with self.assertRaises(QuizAttemptError):
            grade_answers(questions, answers((201, "D"), (202, "B"), (203, "C")))

    def test_quiz_without_questions_is_rejected(self):
        with self.assertRaises(QuizAttemptError):
            grade_answers([], answers((201, "A")))

    def test_request_normalizes_and_validates_options(self):
        body = QuizAttemptSubmitRequest(answers=[{"question_id": 201, "chosen_option": " b "}])
        self.assertEqual(body.answers[0].chosen_option, "B")
        with self.assertRaises(ValidationError):
            QuizAttemptSubmitRequest(answers=[{"question_id": 201, "chosen_option": "E"}])
        with self.assertRaises(ValidationError):
            QuizAttemptSubmitRequest(answers=[
                {"question_id": 201, "chosen_option": "A"},
                {"question_id": 201, "chosen_option": "B"},
            ])
        with self.assertRaises(ValidationError):
            QuizAttemptSubmitRequest(answers=[])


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


class FakeAttemptDBSession:
    def __init__(self):
        self.quizzes = [make_quiz(owner_id=7)]
        self.attempts = []
        self.added = []
        self.commits = 0
        self._next_id = 500

    async def execute(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        params = statement.compile().params
        if entity is Quiz:
            rows = [q for q in self.quizzes if q.id == params.get("id_1") and q.created_by == params.get("created_by_1")]
            return FakeResult(rows)
        if entity is QuizAttempt:
            rows = [a for a in self.attempts if a.user_id == 7 and a.quiz_id == 100]
            if "id_1" in params:
                rows = [a for a in rows if a.id == params["id_1"]]
            return FakeResult(sorted(rows, key=lambda a: a.id, reverse=True))
        raise AssertionError(f"Nieoczekiwane zapytanie: {entity}")

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1
        for obj in self.added:
            if isinstance(obj, QuizAttempt) and obj not in self.attempts:
                obj.id = self._next_id
                self._next_id += 1
                for answer in obj.answers:
                    answer.attempt_id = obj.id
                self.attempts.append(obj)

    async def refresh(self, obj, attribute_names=None):
        if isinstance(obj, QuizAttempt) and obj.started_at is None:
            obj.started_at = datetime(2026, 12, 16, 20, 0)


class TestQuizAttemptsAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = FakeAttemptDBSession()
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

    async def submit(self, pairs, quiz_id=100):
        return await self.client.post(
            f"/api/quizzes/{quiz_id}/attempts",
            json={"answers": [{"question_id": q, "chosen_option": o} for q, o in pairs]},
        )

    async def test_submit_scores_on_server_and_reveals_answers(self):
        response = await self.submit([(201, "A"), (202, "c"), (203, "C")])

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["id"], 500)
        self.assertEqual(body["score"], 66.67)
        self.assertEqual(body["correct_count"], 2)
        self.assertEqual(body["total_questions"], 3)
        self.assertIsNotNone(body["finished_at"])
        self.assertEqual([a["question_id"] for a in body["answers"]], [201, 202, 203])
        second = body["answers"][1]
        self.assertEqual(second["chosen_option"], "C")
        self.assertEqual(second["correct_option"], "B")
        self.assertFalse(second["is_correct"])
        self.assertEqual(second["explanation"], "∫2x dx = x² + C.")

        saved_attempts = [o for o in self.db.added if isinstance(o, QuizAttempt)]
        self.assertEqual(len(saved_attempts), 1)
        saved_answers = saved_attempts[0].answers
        self.assertTrue(all(isinstance(a, QuizAnswer) for a in saved_answers))
        self.assertEqual(len(saved_answers), 3)
        self.assertTrue(all(a.attempt_id == 500 for a in saved_answers))
        self.assertEqual(self.db.commits, 1)

    async def test_client_cannot_send_is_correct_or_score(self):
        response = await self.client.post(
            "/api/quizzes/100/attempts",
            json={
                "score": 100,
                "answers": [
                    {"question_id": 201, "chosen_option": "B", "is_correct": True},
                    {"question_id": 202, "chosen_option": "A", "is_correct": True},
                    {"question_id": 203, "chosen_option": "A", "is_correct": True},
                ],
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["score"], 0.0)

    async def test_incomplete_answers_return_400_and_save_nothing(self):
        response = await self.submit([(201, "A")])

        self.assertEqual(response.status_code, 400)
        self.assertIn("Brak odpowiedzi", response.json()["detail"])
        self.assertEqual(self.db.added, [])
        self.assertEqual(self.db.commits, 0)

    async def test_other_users_quiz_returns_404(self):
        self.db.quizzes = [make_quiz(owner_id=8)]
        response = await self.submit([(201, "A"), (202, "B"), (203, "C")])
        self.assertEqual(response.status_code, 404)

    async def test_invalid_option_returns_422(self):
        response = await self.submit([(201, "Z"), (202, "B"), (203, "C")])
        self.assertEqual(response.status_code, 422)

    async def test_duplicate_question_id_returns_422_and_saves_nothing(self):
        response = await self.submit([(201, "A"), (201, "B"), (202, "B")])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.db.added, [])
        self.assertEqual(self.db.commits, 0)

    async def test_list_and_get_attempts(self):
        await self.submit([(201, "A"), (202, "B"), (203, "C")])
        await self.submit([(201, "B"), (202, "B"), (203, "A")])

        listed = await self.client.get("/api/quizzes/100/attempts")
        self.assertEqual(listed.status_code, 200)
        items = listed.json()
        self.assertEqual([i["id"] for i in items], [501, 500])
        self.assertEqual([i["score"] for i in items], [33.33, 100.0])
        self.assertEqual(items[0]["correct_count"], 1)
        self.assertNotIn("answers", items[0])

        detail = await self.client.get("/api/quizzes/100/attempts/500")
        self.assertEqual(detail.status_code, 200)
        detail_answers = detail.json()["answers"]
        self.assertTrue(all(a["is_correct"] for a in detail_answers))
        self.assertEqual(detail_answers[0]["correct_option"], "A")
        self.assertEqual(detail_answers[0]["explanation"], "(sin x)' = cos x.")

        missing = await self.client.get("/api/quizzes/100/attempts/999")
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
