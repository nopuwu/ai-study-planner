
"""Testy usługi rejestrowania generowań AI."""

import unittest
from decimal import Decimal

import httpx

from app.services.ai_client import (
    AIClient,
    AIClientError,
    AIResult,
)
from app.services.ai_generation import (
    estimate_cost,
    generate_and_record,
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


if __name__ == "__main__":
    unittest.main()
