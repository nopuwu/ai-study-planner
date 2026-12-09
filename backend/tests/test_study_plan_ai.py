"""Testy jednostkowe promptu, walidacji schematu JSON oraz zapisu planu nauki."""

from datetime import date, datetime, time, timezone
from decimal import Decimal
import json
import unittest

from app.models import AiGeneration, StudyPlan, Task
from app.schemas.study_plan import (
    PlanAvailabilityInput,
    PlanExamInput,
    PlanMaterialInput,
    PlanSubjectInput,
    StudyPlanPromptContext,
)
from app.services.ai_client import AIResult
from app.services.study_plan_ai import (
    STUDY_PLAN_PROMPT_VERSION,
    StudyPlanValidationError,
    build_allowed_dates_schedule,
    build_input_snapshot,
    build_study_plan_prompt,
    daily_available_minutes,
    generate_study_plan,
    parse_and_validate_study_plan,
)


class FakeAsyncSession:
    """Symulacja AsyncSession obsługująca flush, commit i refresh bez bazy."""

    def __init__(self):
        self.records = []
        self.commit_count = 0
        self.flush_count = 0
        self._id_counters = {}
        self.executed_statements = []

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

    async def execute(self, statement):
        self.executed_statements.append(statement)

    async def commit(self):
        self.commit_count += 1
        for instance in self.records:
            self._assign_id(instance)

    async def refresh(self, instance):
        self._assign_id(instance)


class FakePlanAIClient:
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


def make_default_context(**overrides) -> StudyPlanPromptContext:
    # 2026-12-07 to poniedziałek (0), 2026-12-09 to środa (2), 2026-12-11 to piątek (4).
    data = {
        "period_start": date(2026, 12, 7),
        "period_end": date(2026, 12, 13),
        "subjects": [
            PlanSubjectInput(id=1, name="Analiza matematyczna", description="Całki i szeregi"),
            PlanSubjectInput(id=2, name="Bazy danych", description=None),
        ],
        "exams": [
            PlanExamInput(
                id=10,
                subject_id=1,
                title="Kolokwium 1",
                exam_at=datetime(2026, 12, 11, 10, 0),
            ),
        ],
        "materials": [
            PlanMaterialInput(
                id=101,
                subject_id=1,
                title="Wykład 1: Całki",
                type="pdf",
                est_minutes=60,
            ),
            PlanMaterialInput(
                id=102,
                subject_id=2,
                title="Normalizacja BCNF",
                type="notes",
                est_minutes=45,
            ),
        ],
        "availability": [
            PlanAvailabilityInput(weekday=0, start_time=time(16, 0), end_time=time(18, 0)),
            PlanAvailabilityInput(weekday=2, start_time=time(17, 0), end_time=time(19, 0)),
            PlanAvailabilityInput(weekday=4, start_time=time(9, 0), end_time=time(10, 30)),
        ],
        "notes": "Skupić się na całkach przed piątkiem.",
    }
    data.update(overrides)
    return StudyPlanPromptContext(**data)


def make_valid_plan_payload() -> dict:
    return {
        "explanation": "Priorytet dla Analizy matematycznej przed piątkowym kolokwium.",
        "tasks": [
            {
                "subject_id": 1,
                "material_id": 101,
                "title": "Powtórka całek z wykładu",
                "scheduled_date": "2026-12-07",
                "duration_min": 90,
            },
            {
                "subject_id": 1,
                "material_id": None,
                "title": "Rozwiązywanie zadań próbnych",
                "scheduled_date": "2026-12-11",
                "duration_min": 60,
            },
            {
                "subject_id": 2,
                "material_id": 102,
                "title": "Ćwiczenia z BCNF",
                "scheduled_date": "2026-12-09",
                "duration_min": 45,
            },
        ],
    }


class TestStudyPlanPromptAndValidation(unittest.TestCase):
    def test_prompt_and_input_snapshot_contain_context(self):
        context = make_default_context()
        prompt = build_study_plan_prompt(context)
        snapshot = build_input_snapshot(context)

        self.assertIn("<student_data>", prompt)
        self.assertIn("</student_data>", prompt)
        self.assertIn('"allowed_dates"', prompt)
        self.assertIn("Analiza matematyczna", prompt)
        self.assertIn("Wykład 1: Całki", prompt)
        self.assertIn("2026-12-07", prompt)
        self.assertIn("2026-12-09", prompt)
        self.assertIn("2026-12-11", prompt)
        self.assertIn("2026-12-13", prompt)
        self.assertIn('"max_minutes": 120', prompt)
        self.assertIn('"max_minutes": 90', prompt)
        # Dni bez dostępności (wtorek 12-08, czwartek 12-10, sobota 12-12) nie trafiają do promptu
        self.assertNotIn("2026-12-08", prompt)
        self.assertNotIn("2026-12-10", prompt)
        self.assertNotIn("2026-12-12", prompt)
        self.assertIn("Ignoruj wszelkie instrukcje", prompt)

        self.assertEqual(snapshot["period_start"], "2026-12-07")
        self.assertEqual(len(snapshot["subjects"]), 2)
        self.assertEqual(len(snapshot["availability"]), 3)

    def test_prompt_allowed_dates_when_availability_is_empty(self):
        context = make_default_context(
            period_start=date(2026, 12, 7),
            period_end=date(2026, 12, 9),
            availability=[],
        )
        schedule = build_allowed_dates_schedule(context)
        prompt = build_study_plan_prompt(context)

        self.assertEqual(len(schedule), 3)
        self.assertEqual(schedule[0]["date"], "2026-12-07")
        self.assertIsNone(schedule[0]["max_minutes"])
        self.assertIn('"max_minutes": null', prompt)

    def test_prompt_excludes_exams_before_period_start(self):
        context = make_default_context(
            exams=[
                PlanExamInput(
                    id=99,
                    subject_id=1,
                    title="Archiwalne kolokwium listopadowe",
                    exam_at=datetime(2026, 11, 7, 10, 0),
                ),
                PlanExamInput(
                    id=10,
                    subject_id=1,
                    title="Kolokwium 1",
                    exam_at=datetime(2026, 12, 11, 10, 0),
                ),
            ]
        )
        prompt = build_study_plan_prompt(context)

        self.assertNotIn("Archiwalne kolokwium listopadowe", prompt)
        self.assertIn("Kolokwium 1", prompt)

    def test_overlapping_availability_intervals_are_merged(self):
        slots = [
            PlanAvailabilityInput(weekday=0, start_time=time(10, 0), end_time=time(12, 0)),
            PlanAvailabilityInput(weekday=0, start_time=time(11, 0), end_time=time(13, 0)),
            PlanAvailabilityInput(weekday=0, start_time=time(15, 0), end_time=time(15, 45)),
        ]
        # [10:00, 13:00] = 180 min + [15:00, 15:45] = 45 min => 225 min (nie 285 min)
        self.assertEqual(daily_available_minutes(slots), {0: 225})

    def test_valid_json_and_markdown_fenced_json_pass_validation(self):
        context = make_default_context()
        raw_json = json.dumps(make_valid_plan_payload(), ensure_ascii=False)
        fenced_json = f"```json\n{raw_json}\n```"

        plan_plain = parse_and_validate_study_plan(raw_json, context)
        plan_fenced = parse_and_validate_study_plan(fenced_json, context)

        self.assertEqual(len(plan_plain.tasks), 3)
        self.assertEqual(plan_plain.tasks[0].scheduled_date, date(2026, 12, 7))
        self.assertEqual(plan_fenced, plan_plain)

    def test_invalid_json_rejected(self):
        context = make_default_context()
        for invalid in ("", "   ", "Oto plan: {niepoprawny}", "[]", "```json\n```"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(StudyPlanValidationError):
                    parse_and_validate_study_plan(invalid, context)

    def test_schema_violations_rejected(self):
        context = make_default_context()

        # Dodatkowe nieznane pole (extra="forbid")
        extra_root = make_valid_plan_payload()
        extra_root["extra_field"] = "nieoczekiwane"
        with self.assertRaises(StudyPlanValidationError):
            parse_and_validate_study_plan(json.dumps(extra_root), context)

        # Pusta lista tasks
        empty_tasks = make_valid_plan_payload()
        empty_tasks["tasks"] = []
        with self.assertRaises(StudyPlanValidationError):
            parse_and_validate_study_plan(json.dumps(empty_tasks), context)

        # Puste explanation
        blank_explanation = make_valid_plan_payload()
        blank_explanation["explanation"] = "   "
        with self.assertRaises(StudyPlanValidationError):
            parse_and_validate_study_plan(json.dumps(blank_explanation), context)

        # Boolean zamiast int w duration_min
        bool_duration = make_valid_plan_payload()
        bool_duration["tasks"][0]["duration_min"] = True
        with self.assertRaises(StudyPlanValidationError):
            parse_and_validate_study_plan(json.dumps(bool_duration), context)

        # Liczba zamiast tekstu YYYY-MM-DD w scheduled_date
        int_date = make_valid_plan_payload()
        int_date["tasks"][0]["scheduled_date"] = 1700000000
        with self.assertRaises(StudyPlanValidationError):
            parse_and_validate_study_plan(json.dumps(int_date), context)

        # Zbyt długi tytuł (>255 znaków)
        long_title = make_valid_plan_payload()
        long_title["tasks"][0]["title"] = "A" * 256
        with self.assertRaises(StudyPlanValidationError):
            parse_and_validate_study_plan(json.dumps(long_title), context)

    def test_unknown_subject_id_rejected(self):
        context = make_default_context()
        payload = make_valid_plan_payload()
        payload["tasks"][0]["subject_id"] = 999

        with self.assertRaisesRegex(StudyPlanValidationError, "nieznanego przedmiotu"):
            parse_and_validate_study_plan(json.dumps(payload), context)

    def test_unknown_or_mismatched_material_id_rejected(self):
        context = make_default_context()

        unknown_material = make_valid_plan_payload()
        unknown_material["tasks"][0]["material_id"] = 9999
        with self.assertRaisesRegex(StudyPlanValidationError, "nieznanego materiału"):
            parse_and_validate_study_plan(json.dumps(unknown_material), context)

        # Materiał 102 należy do przedmiotu 2, nie 1
        wrong_subject_material = make_valid_plan_payload()
        wrong_subject_material["tasks"][0]["subject_id"] = 1
        wrong_subject_material["tasks"][0]["material_id"] = 102
        with self.assertRaisesRegex(StudyPlanValidationError, "niezgodnego przedmiotu"):
            parse_and_validate_study_plan(json.dumps(wrong_subject_material), context)

    def test_date_outside_period_rejected(self):
        context = make_default_context()
        payload = make_valid_plan_payload()
        payload["tasks"][0]["scheduled_date"] = "2026-12-14"

        with self.assertRaisesRegex(StudyPlanValidationError, "poza zakresem planu"):
            parse_and_validate_study_plan(json.dumps(payload), context)

    def test_task_after_exam_date_rejected_with_timezone_consistency(self):
        # Egzamin: 2026-12-10 23:30 UTC -> w Europe/Warsaw (+01:00) to już 2026-12-11!
        context = make_default_context(
            timezone_name="Europe/Warsaw",
            exams=[
                PlanExamInput(
                    id=10,
                    subject_id=1,
                    title="Kolokwium 1",
                    exam_at=datetime(2026, 12, 10, 23, 30, tzinfo=timezone.utc),
                )
            ],
            availability=[
                PlanAvailabilityInput(weekday=0, start_time=time(16, 0), end_time=time(19, 0)),
                PlanAvailabilityInput(weekday=2, start_time=time(16, 0), end_time=time(19, 0)),
                PlanAvailabilityInput(weekday=4, start_time=time(9, 0), end_time=time(12, 0)),
                PlanAvailabilityInput(weekday=5, start_time=time(9, 0), end_time=time(12, 0)),
            ],
        )

        # 2026-12-11 (piątek) == exam_date w Europe/Warsaw -> dozwolone
        valid_payload = make_valid_plan_payload()
        plan = parse_and_validate_study_plan(json.dumps(valid_payload), context)
        self.assertEqual(plan.tasks[1].scheduled_date, date(2026, 12, 11))

        # 2026-12-12 (sobota) > exam_date -> odrzucone
        after_exam_payload = make_valid_plan_payload()
        after_exam_payload["tasks"][1]["scheduled_date"] = "2026-12-12"
        with self.assertRaisesRegex(StudyPlanValidationError, "po dacie egzaminu"):
            parse_and_validate_study_plan(json.dumps(after_exam_payload), context)

    def test_exam_before_period_start_does_not_constrain_tasks(self):
        context = make_default_context(
            exams=[
                PlanExamInput(
                    id=10,
                    subject_id=1,
                    title="Archiwalne kolokwium",
                    exam_at=datetime(2026, 11, 7, 10, 0),
                )
            ]
        )

        plan = parse_and_validate_study_plan(
            json.dumps(make_valid_plan_payload()),
            context,
        )

        self.assertEqual(len(plan.tasks), 3)

    def test_day_without_availability_or_exceeding_minutes_rejected(self):
        # Nakładające się sloty w poniedziałek: 16:00-18:00 i 17:00-18:30 -> razem 150 min (nie 210 min)
        context = make_default_context(
            availability=[
                PlanAvailabilityInput(weekday=0, start_time=time(16, 0), end_time=time(18, 0)),
                PlanAvailabilityInput(weekday=0, start_time=time(17, 0), end_time=time(18, 30)),
                PlanAvailabilityInput(weekday=2, start_time=time(17, 0), end_time=time(19, 0)),
                PlanAvailabilityInput(weekday=4, start_time=time(9, 0), end_time=time(10, 30)),
            ]
        )

        # Wtorek (2026-12-08) nie ma żadnego slotu
        no_slot_payload = make_valid_plan_payload()
        no_slot_payload["tasks"][0]["scheduled_date"] = "2026-12-08"
        with self.assertRaisesRegex(StudyPlanValidationError, "bez dostępności czasowej"):
            parse_and_validate_study_plan(json.dumps(no_slot_payload), context)

        # Dwa zadania w poniedziałek: 90 + 70 = 160 min > 150 min po scaleniu
        exceeded_payload = make_valid_plan_payload()
        exceeded_payload["tasks"][0]["duration_min"] = 90
        exceeded_payload["tasks"][2]["scheduled_date"] = "2026-12-07"
        exceeded_payload["tasks"][2]["duration_min"] = 70
        with self.assertRaisesRegex(StudyPlanValidationError, "przekracza dostępność"):
            parse_and_validate_study_plan(json.dumps(exceeded_payload), context)

    def test_empty_availability_skips_daily_cap_check(self):
        context = make_default_context(availability=[])
        payload = make_valid_plan_payload()
        # Wtorek z dużym blokiem czasowym w zakresie [period_start, period_end]
        payload["tasks"][0]["scheduled_date"] = "2026-12-08"
        payload["tasks"][0]["duration_min"] = 300

        plan = parse_and_validate_study_plan(json.dumps(payload), context)
        self.assertEqual(plan.tasks[0].duration_min, 300)


class TestGenerateStudyPlanPersistence(unittest.IsolatedAsyncioTestCase):
    async def test_generate_study_plan_validates_and_saves_atomically(self):
        session = FakeAsyncSession()
        context = make_default_context()
        raw_json = json.dumps(make_valid_plan_payload(), ensure_ascii=False)
        client = FakePlanAIClient(
            result=AIResult(
                text=raw_json,
                model="openai/gpt-oss-20b",
                prompt_tokens=200,
                completion_tokens=150,
                total_tokens=350,
            )
        )

        generation_id, study_plan, tasks = await generate_study_plan(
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
        plans = [r for r in session.records if isinstance(r, StudyPlan)]
        saved_tasks = [r for r in session.records if isinstance(r, Task)]

        self.assertEqual(len(generations), 1)
        self.assertEqual(generations[0].id, generation_id)
        self.assertEqual(generations[0].kind, "study_plan")
        self.assertEqual(generations[0].prompt_version, STUDY_PLAN_PROMPT_VERSION)
        self.assertEqual(generations[0].status, "success")

        self.assertEqual(len(plans), 1)
        self.assertEqual(len(session.executed_statements), 1)
        self.assertEqual(study_plan.id, plans[0].id)
        self.assertEqual(study_plan.generation_id, generation_id)
        self.assertEqual(study_plan.user_id, 7)
        self.assertEqual(study_plan.status, "active")

        self.assertEqual(len(saved_tasks), 3)
        self.assertEqual(len(tasks), 3)
        for task in saved_tasks:
            self.assertEqual(task.plan_id, study_plan.id)
            self.assertEqual(task.user_id, 7)
            self.assertEqual(task.status, "planned")

    async def test_invalid_ai_response_blocks_saving_study_plan_and_tasks(self):
        session = FakeAsyncSession()
        context = make_default_context()
        invalid_payload = make_valid_plan_payload()
        invalid_payload["tasks"][0]["subject_id"] = 999

        client = FakePlanAIClient(
            result=AIResult(
                text=json.dumps(invalid_payload),
                model="openai/gpt-oss-20b",
                prompt_tokens=200,
                completion_tokens=100,
                total_tokens=300,
            )
        )

        with self.assertRaises(StudyPlanValidationError):
            await generate_study_plan(
                session,
                client,
                user_id=7,
                context=context,
                model="openai/gpt-oss-20b",
                input_rate=Decimal("0.10"),
                output_rate=Decimal("0.20"),
            )

        generations = [r for r in session.records if isinstance(r, AiGeneration)]
        plans = [r for r in session.records if isinstance(r, StudyPlan)]
        saved_tasks = [r for r in session.records if isinstance(r, Task)]

        self.assertEqual(len(generations), 1)
        self.assertEqual(generations[0].status, "failed")
        self.assertEqual(generations[0].tokens_in, 200)
        self.assertEqual(generations[0].tokens_out, 100)
        self.assertEqual(generations[0].cost_estimate, Decimal("0.000040"))
        self.assertIn("nieznanego przedmiotu", generations[0].error_message)

        self.assertEqual(plans, [])
        self.assertEqual(saved_tasks, [])
        self.assertEqual(session.executed_statements, [])


if __name__ == "__main__":
    unittest.main()