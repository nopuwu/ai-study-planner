
"""Testy usługi rejestrowania generowań AI."""

import unittest
from decimal import Decimal

import httpx
from pydantic import BaseModel

from app.services.ai_client import (
    AIClient,
    AIClientError,
    AIResult,
)
from app.services.ai_generation import (
    estimate_cost,
    generate_and_record,
    generate_validated_and_record,
)


class FakeAsyncSession:
    """Symulacja AsyncSession bez połączenia z bazą danych."""

    def __init__(self):
        self.records = []
        self.commit_count = 0

    def add(self, instance):
        self.records.append(instance)

    async def commit(self):
        self.commit_count += 1

    async def refresh(self, instance):
        instance.id = len(self.records)


class FakeAIClient:
    """Symulacja klienta AI."""

    def __init__(self, result=None, error=None, on_generate=None):
        self.result = result
        self.error = error
        self.on_generate = on_generate
        self.calls = []

    async def generate(self, prompt):
        self.calls.append(prompt)

        if self.on_generate:
            self.on_generate()

        if self.error:
            raise self.error

        return self.result


class TestAIGeneration(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.session = FakeAsyncSession()

    def generation_kwargs(self):
        return {
            "user_id": 1,
            "kind": "study_plan",
            "prompt": "Utwórz plan nauki",
            "prompt_version": "v1",
            "model": "mock-model",
            "input_snapshot": {
                "subject_id": 10,
                "exam_id": 20,
            },
        }

    async def execute_generation(self, client, **overrides):
        kwargs = self.generation_kwargs()
        kwargs.update(overrides)

        return await generate_and_record(
            self.session,
            client,
            **kwargs,
        )

    # TEST 1: Rekord pending przed wywołaniem API

    async def test_pending_generation(self):
        def check_pending():
            self.assertEqual(len(self.session.records), 1)
            self.assertEqual(self.session.commit_count, 1)
            self.assertEqual(
                self.session.records[0].status,
                "pending",
            )

        client = FakeAIClient(
            result=AIResult(
                text="Wygenerowany plan",
                model="mock-model",
            ),
            on_generate=check_pending,
        )

        generation_id, result = await self.execute_generation(client)

        self.assertEqual(generation_id, 1)
        self.assertEqual(result.text, "Wygenerowany plan")
        self.assertEqual(
            self.session.records[0].status,
            "success",
        )

    # TEST 2: Poprawne zapisanie udanego generowania

    async def test_successful_generation(self):
        client = FakeAIClient(
            result=AIResult(
                text="Wygenerowany plan nauki",
                model="llama-3.3-70b-versatile",
                prompt_tokens=100,
                completion_tokens=50,
                total_tokens=150,
            )
        )

        generation_id, result = await self.execute_generation(
            client,
            input_rate=Decimal("0.10"),
            output_rate=Decimal("0.20"),
        )

        record = self.session.records[0]

        self.assertEqual(generation_id, 1)
        self.assertEqual(record.status, "success")
        self.assertEqual(record.ai_model, "llama-3.3-70b-versatile")
        self.assertEqual(record.tokens_in, 100)
        self.assertEqual(record.tokens_out, 50)
        self.assertEqual(
            record.cost_estimate,
            Decimal("0.000020"),
        )
        self.assertIsNotNone(record.finished_at)
        self.assertEqual(result.text, "Wygenerowany plan nauki")

    # TEST 3: Poprawne zapisanie nieudanego generowania

    async def test_failed_generation(self):
        client = FakeAIClient(
            error=AIClientError(
                "Dostawca AI odrzucił żądanie: HTTP 401"
            )
        )

        with self.assertRaises(AIClientError):
            await self.execute_generation(client)

        record = self.session.records[0]

        self.assertEqual(record.status, "failed")
        self.assertEqual(
            record.error_message,
            "Dostawca AI odrzucił żądanie: HTTP 401",
        )
        self.assertIsNotNone(record.finished_at)
        self.assertEqual(self.session.commit_count, 2)

    # TEST 4: Poprawność obliczania szacunkowego kosztu

    async def test_cost_calculation(self):
        cost = estimate_cost(
            tokens_in=1_000_000,
            tokens_out=500_000,
            input_rate=Decimal("0.10"),
            output_rate=Decimal("0.20"),
        )

        self.assertEqual(cost, Decimal("0.200000"))

    # TEST 5: Brak informacji o wykorzystaniu tokenów

    async def test_missing_usage(self):
        client = FakeAIClient(
            result=AIResult(
                text="Wygenerowany plan",
                model="mock-model",
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
            )
        )

        await self.execute_generation(
            client,
            input_rate=Decimal("0.10"),
            output_rate=Decimal("0.20"),
        )

        record = self.session.records[0]

        self.assertEqual(record.status, "success")
        self.assertIsNone(record.tokens_in)
        self.assertIsNone(record.tokens_out)
        self.assertIsNone(record.cost_estimate)

    # TEST 6: Ponowienia żądania nie tworzą dodatkowych rekordów

    async def test_single_record_after_retries(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1

            if attempts == 1:
                return httpx.Response(503)

            return httpx.Response(
                200,
                json={
                    "model": "mock-model",
                    "choices": [
                        {
                            "message": {
                                "content": "Wygenerowany plan"
                            }
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 20,
                        "total_tokens": 30,
                    },
                },
            )

        async def fake_sleep(_delay):
            pass

        client = AIClient(
            api_key="FAKE_KEY_FOR_TESTS",
            model="mock-model",
            base_url="https://mock.example/v1",
            max_retries=1,
            transport=httpx.MockTransport(handler),
            sleeper=fake_sleep,
        )

        generation_id, result = await self.execute_generation(client)

        self.assertEqual(attempts, 2)
        self.assertEqual(len(self.session.records), 1)
        self.assertEqual(generation_id, 1)
        self.assertEqual(result.text, "Wygenerowany plan")
        self.assertEqual(
            self.session.records[0].status,
            "success",
        )
        self.assertEqual(self.session.records[0].tokens_in, 10)
        self.assertEqual(self.session.records[0].tokens_out, 20)

    # TEST 7: Walidator zwraca obiekt bez podwójnego parsowania i oznacza sukces

    async def test_validated_generation_success(self):
        client = FakeAIClient(
            result=AIResult(
                text='{"ok": true}',
                model="mock-model",
                prompt_tokens=20,
                completion_tokens=10,
                total_tokens=30,
            )
        )
        validator_calls = []

        def validator(raw_text):
            validator_calls.append(raw_text)
            return {"parsed": True}

        kwargs = self.generation_kwargs()
        generation_id, result, validated = await generate_validated_and_record(
            self.session,
            client,
            validator=validator,
            **kwargs,
        )

        record = self.session.records[0]
        self.assertEqual(generation_id, 1)
        self.assertEqual(result.text, '{"ok": true}')
        self.assertEqual(validated, {"parsed": True})
        self.assertEqual(validator_calls, ['{"ok": true}'])
        self.assertEqual(record.status, "success")
        self.assertIsNone(record.error_message)

    # TEST 8: Błąd walidacji zapisuje status failed, tokeny/koszt i przycina komunikat

    async def test_validated_generation_failure_preserves_usage_and_sanitizes_error(self):
        client = FakeAIClient(
            result=AIResult(
                text="niepoprawny json",
                model="mock-model",
                prompt_tokens=1000,
                completion_tokens=500,
                total_tokens=1500,
            )
        )
        long_error = "Błąd walidacji:\n\t" + ("x" * 700)

        def failing_validator(_raw_text):
            raise ValueError(long_error)

        kwargs = self.generation_kwargs()
        with self.assertRaises(ValueError):
            await generate_validated_and_record(
                self.session,
                client,
                validator=failing_validator,
                input_rate=Decimal("0.10"),
                output_rate=Decimal("0.20"),
                **kwargs,
            )

        record = self.session.records[0]
        self.assertEqual(record.status, "failed")
        self.assertEqual(record.tokens_in, 1000)
        self.assertEqual(record.tokens_out, 500)
        self.assertEqual(record.cost_estimate, Decimal("0.000200"))
        self.assertIsNotNone(record.finished_at)
        self.assertLessEqual(len(record.error_message), 500)
        self.assertNotIn("\n", record.error_message)
        self.assertTrue(record.error_message.endswith("..."))

    async def test_pydantic_validation_error_does_not_leak_input_value(self):
        class SampleSchema(BaseModel):
            count: int

        client = FakeAIClient(
            result=AIResult(
                text='{"count": "SECRET_STUDENT_DATA"}',
                model="mock-model",
                prompt_tokens=10,
                completion_tokens=10,
                total_tokens=20,
            )
        )

        with self.assertRaises(ValueError):
            await generate_validated_and_record(
                self.session,
                client,
                validator=SampleSchema.model_validate_json,
                **self.generation_kwargs(),
            )

        record = self.session.records[0]
        self.assertEqual(record.status, "failed")
        self.assertNotIn("SECRET_STUDENT_DATA", record.error_message)

    async def test_unexpected_cost_error_marks_generation_failed(self):
        client = FakeAIClient(
            result=AIResult(
                text="OK",
                model="x" * 150,
                prompt_tokens=10,
                completion_tokens=10,
                total_tokens=20,
            )
        )

        with self.assertRaises(TypeError):
            await self.execute_generation(
                client,
                input_rate="bad-rate",
                output_rate=Decimal("0.20"),
            )

        record = self.session.records[0]
        self.assertEqual(record.status, "failed")
        self.assertEqual(len(record.ai_model), 100)
        self.assertEqual(record.error_message, "Nieoczekiwany błąd generowania AI")


if __name__ == "__main__":
    unittest.main()
