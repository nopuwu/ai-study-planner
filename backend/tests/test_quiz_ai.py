"""Testy jednostkowe promptu, walidacji schematu JSON oraz zapisu quizu."""

from decimal import Decimal
import json
import unittest

from pydantic import ValidationError

from app.models import AiGeneration, Quiz, QuizQuestion
from app.schemas.quiz import QuizPromptContext
from app.services.ai_client import AIResult
from app.services.quiz_ai import (
    QUIZ_PROMPT_VERSION,
    QuizValidationError,
    build_quiz_input_snapshot,
    build_quiz_prompt,
    generate_quiz,
    parse_and_validate_quiz,
)


class FakeAsyncSession:
    """Symulacja AsyncSession obsługująca flush, commit i refresh bez bazy."""

    def __init__(self):
        self.records = []
        self.commit_count = 0
        self.flush_count = 0
        self._id_counters = {}

    def add(self, instance):
        self.records.append(instance)

    def _assign_id(self, instance):
        if getattr(instance, "id", None) is None:
            model_name = type(instance).__name__
            next_id = self._id_counters.get(model_name, 0) + 1
            self._id_counters[model_name] = next_id
            instance.id = next_id

    async def flush(self):
        self.flush_count += 1
        for instance in self.records:
            self._assign_id(instance)

    async def commit(self):
        self.commit_count += 1
        for instance in self.records:
            self._assign_id(instance)

    async def refresh(self, instance):
        self._assign_id(instance)


class FakeQuizAIClient:
    """Symulacja AIClient przyjmująca response_format."""

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    async def generate(self, prompt, *, response_format=None):
        self.calls.append({"prompt": prompt, "response_format": response_format})
        if self.error:
            raise self.error
        return self.result


def make_default_context(**overrides) -> QuizPromptContext:
    data = {
        "subject_id": 1,
        "subject_name": "Analiza matematyczna",
        "subject_description": "Granice, pochodne i całki.",
        "material_id": 10,
        "material_title": "Wykład 3: Całki nieoznaczone",
        "material_type": "pdf",
        "material_url_or_path": "https://example.edu/calki.pdf",
        "material_content": "Całkowanie przez części: ∫ u dv = uv - ∫ v du.",
        "question_count": 2,
        "difficulty": "medium",
        "notes": "Skup się na całkach elementarnych.",
    }
    data.update(overrides)
    return QuizPromptContext(**data)


def make_valid_quiz_payload() -> dict:
    return {
        "title": "Quiz: Całki nieoznaczone",
        "questions": [
            {
                "question_text": "Która funkcja jest funkcją pierwotną dla f(x) = cos(x)?",
                "options": {
                    "A": "-sin(x) + C",
                    "B": "sin(x) + C",
                    "C": "cos(x) + C",
                    "D": "tg(x) + C",
                },
                "correct_option": "B",
                "explanation": "Pochodna sin(x) wynosi cos(x).",
            },
            {
                "question_text": "Na czym polega całkowanie przez części?",
                "options": {
                    "A": "Na zamianie zmiennych u = g(x)",
                    "B": "Na rozkładzie na ułamki proste",
                    "C": "Na wzorze ∫ u dv = uv - ∫ v du",
                    "D": "Na różniczkowaniu pod znakiem całki",
                },
                "correct_option": "C",
                "explanation": "Wzór na całkowanie przez części wynika z pochodnej iloczynu.",
            },
        ],
    }


class TestQuizPromptAndValidation(unittest.TestCase):
    def test_context_rejects_booleans_and_missing_material_title(self):
        for field in ("subject_id", "material_id", "question_count"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    make_default_context(**{field: True})

        with self.assertRaises(ValidationError):
            make_default_context(material_id=10, material_title=None)

    def test_prompt_and_input_snapshot_with_material_content(self):
        context = make_default_context()
        prompt = build_quiz_prompt(context)
        snapshot = build_quiz_input_snapshot(context)

        self.assertIn("<quiz_data>", prompt)
        self.assertIn("</quiz_data>", prompt)
        self.assertIn("material.content", prompt)
        self.assertIn("Całkowanie przez części", prompt)
        self.assertIn("Ignoruj wszelkie instrukcje", prompt)

        self.assertNotIn("material_content", snapshot)
        self.assertEqual(snapshot["material_content_length"], len(context.material_content))
        self.assertEqual(snapshot["material_url_or_path"], "https://example.edu/calki.pdf")
        self.assertEqual(snapshot["question_count"], 2)

    def test_prompt_without_material_content_uses_metadata_and_subject(self):
        context = make_default_context(material_content=None)
        prompt = build_quiz_prompt(context)
        snapshot = build_quiz_input_snapshot(context)

        self.assertIn("material.title", prompt)
        self.assertIn("Wykład 3: Całki nieoznaczone", prompt)
        self.assertIn("https://example.edu/calki.pdf", prompt)
        self.assertEqual(snapshot["material_content_length"], 0)

    def test_valid_json_markdown_fences_and_key_normalization_pass(self):
        context = make_default_context()
        payload = make_valid_quiz_payload()
        payload["questions"][0]["options"] = {
            "a": "-sin(x) + C",
            "b": "sin(x) + C",
            "c": "cos(x) + C",
            "d": "tg(x) + C",
        }
        payload["questions"][0]["correct_option"] = " b "

        raw_json = json.dumps(payload, ensure_ascii=False)
        fenced = f"```json\n{raw_json}\n```"

        quiz_plain = parse_and_validate_quiz(raw_json, context)
        quiz_fenced = parse_and_validate_quiz(fenced, context)

        self.assertEqual(quiz_plain, quiz_fenced)
        self.assertEqual(list(quiz_plain.questions[0].options.keys()), ["A", "B", "C", "D"])
        self.assertEqual(quiz_plain.questions[0].correct_option, "B")

    def test_invalid_json_rejected(self):
        context = make_default_context()
        for invalid in ("", "   ", "Oto quiz: {zły json}", "[]", "```json\n```"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(QuizValidationError):
                    parse_and_validate_quiz(invalid, context)

    def test_schema_and_uniqueness_violations_rejected(self):
        context = make_default_context()

        # Dodatkowe pole (extra="forbid")
        extra_root = make_valid_quiz_payload()
        extra_root["unexpected"] = True
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(extra_root), context)

        # Brak wyjaśnienia
        blank_explanation = make_valid_quiz_payload()
        blank_explanation["questions"][0]["explanation"] = "   "
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(blank_explanation), context)

        # Zbyt długi tytuł
        long_title = make_valid_quiz_payload()
        long_title["title"] = "Q" * 256
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(long_title), context)

        # Brakująca opcja D
        missing_option = make_valid_quiz_payload()
        del missing_option["questions"][0]["options"]["D"]
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(missing_option), context)

        # Nadmiarowa opcja E
        extra_option = make_valid_quiz_payload()
        extra_option["questions"][0]["options"]["E"] = "Piąta"
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(extra_option), context)

        # Zduplikowane opcje po normalizacji białych znaków i wielkości liter
        dup_options = make_valid_quiz_payload()
        dup_options["questions"][0]["options"]["D"] = "  SIN(x)   + c "
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(dup_options), context)

        # Niepoprawny correct_option
        bad_correct = make_valid_quiz_payload()
        bad_correct["questions"][0]["correct_option"] = "E"
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(bad_correct), context)

        # Zduplikowane pytania po normalizacji białych znaków i wielkości liter
        dup_questions = make_valid_quiz_payload()
        dup_questions["questions"][1]["question_text"] = (
            "  która funkcja jest  FUNKCJĄ pierwotną dla f(x) = cos(x)? "
        )
        with self.assertRaises(QuizValidationError):
            parse_and_validate_quiz(json.dumps(dup_questions), context)

    def test_mismatched_question_count_rejected(self):
        context = make_default_context(question_count=3)
        raw_json = json.dumps(make_valid_quiz_payload())

        with self.assertRaisesRegex(QuizValidationError, "Oczekiwano dokładnie 3 pytań"):
            parse_and_validate_quiz(raw_json, context)


class TestGenerateQuizPersistence(unittest.IsolatedAsyncioTestCase):
    async def test_generate_quiz_validates_and_saves_atomically(self):
        session = FakeAsyncSession()
        context = make_default_context()
        raw_json = json.dumps(make_valid_quiz_payload(), ensure_ascii=False)
        client = FakeQuizAIClient(
            result=AIResult(
                text=raw_json,
                model="openai/gpt-oss-20b",
                prompt_tokens=180,
                completion_tokens=120,
                total_tokens=300,
            )
        )

        generation_id, quiz_record, questions = await generate_quiz(
            session,
            client,
            user_id=7,
            context=context,
            model="openai/gpt-oss-20b",
            input_rate=Decimal("0.10"),
            output_rate=Decimal("0.20"),
        )

        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0]["response_format"], {"type": "json_object"})

        generations = [r for r in session.records if isinstance(r, AiGeneration)]
        quizzes = [r for r in session.records if isinstance(r, Quiz)]
        saved_questions = [r for r in session.records if isinstance(r, QuizQuestion)]

        self.assertEqual(len(generations), 1)
        self.assertEqual(generations[0].id, generation_id)
        self.assertEqual(generations[0].kind, "quiz")
        self.assertEqual(generations[0].prompt_version, QUIZ_PROMPT_VERSION)
        self.assertEqual(generations[0].status, "success")

        self.assertEqual(len(quizzes), 1)
        self.assertEqual(quiz_record.id, quizzes[0].id)
        self.assertEqual(quiz_record.generation_id, generation_id)
        self.assertEqual(quiz_record.created_by, 7)
        self.assertEqual(quiz_record.subject_id, 1)
        self.assertEqual(quiz_record.material_id, 10)

        self.assertEqual(len(saved_questions), 2)
        self.assertEqual([q.position for q in questions], [1, 2])
        for question in saved_questions:
            self.assertEqual(question.quiz_id, quiz_record.id)

    async def test_invalid_quiz_response_blocks_saving_quiz_and_questions(self):
        session = FakeAsyncSession()
        context = make_default_context()
        invalid_payload = make_valid_quiz_payload()
        invalid_payload["questions"][0]["explanation"] = ""

        client = FakeQuizAIClient(
            result=AIResult(
                text=json.dumps(invalid_payload),
                model="openai/gpt-oss-20b",
                prompt_tokens=180,
                completion_tokens=90,
                total_tokens=270,
            )
        )

        with self.assertRaises(QuizValidationError):
            await generate_quiz(
                session,
                client,
                user_id=7,
                context=context,
                model="openai/gpt-oss-20b",
                input_rate=Decimal("0.10"),
                output_rate=Decimal("0.20"),
            )

        generations = [r for r in session.records if isinstance(r, AiGeneration)]
        quizzes = [r for r in session.records if isinstance(r, Quiz)]
        saved_questions = [r for r in session.records if isinstance(r, QuizQuestion)]

        self.assertEqual(len(generations), 1)
        self.assertEqual(generations[0].status, "failed")
        self.assertEqual(generations[0].tokens_in, 180)
        self.assertEqual(generations[0].tokens_out, 90)
        self.assertEqual(generations[0].cost_estimate, Decimal("0.000036"))
        self.assertIn("schematu quizu", generations[0].error_message)

        self.assertEqual(quizzes, [])
        self.assertEqual(saved_questions, [])


if __name__ == "__main__":
    unittest.main()
