"""Rozwiązywanie quizu: ocena odpowiedzi po stronie serwera i zapis podejścia (issue #25)."""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.schemas.quiz import (
    QuizAnswerResultResponse,
    QuizAnswerSubmission,
    QuizAttemptResponse,
    QuizAttemptSummaryResponse,
)


class QuizAttemptError(ValueError):
    """Przesłane odpowiedzi nie pasują do pytań quizu."""


@dataclass(frozen=True)
class GradedAnswer:
    question_id: int
    chosen_option: str
    is_correct: bool


def calculate_score(correct_count: int, total_questions: int) -> float:
    """Wynik procentowy 0–100 zaokrąglony do dwóch miejsc po przecinku."""
    if total_questions <= 0:
        raise QuizAttemptError("Quiz nie zawiera pytań.")
    return round(correct_count * 100 / total_questions, 2)


def grade_answers(
    questions: list[QuizQuestion],
    answers: list[QuizAnswerSubmission],
) -> list[GradedAnswer]:
    """Ocenia odpowiedzi; wymaga odpowiedzi na każde pytanie quizu i tylko na nie.

    Poprawność ustala wyłącznie serwer na podstawie zapisanego correct_option.
    """
    if not questions:
        raise QuizAttemptError("Quiz nie zawiera pytań.")

    questions_by_id = {q.id: q for q in questions}
    answered_ids = {a.question_id for a in answers}

    unknown = sorted(answered_ids - questions_by_id.keys())
    if unknown:
        raise QuizAttemptError(f"Odpowiedzi dotyczą pytań spoza quizu: {unknown}.")

    missing = sorted(questions_by_id.keys() - answered_ids)
    if missing:
        raise QuizAttemptError(f"Brak odpowiedzi na pytania: {missing}.")

    graded: list[GradedAnswer] = []
    for answer in answers:
        question = questions_by_id[answer.question_id]
        if answer.chosen_option not in (question.options or {}):
            raise QuizAttemptError(
                f"Opcja {answer.chosen_option} nie istnieje w pytaniu {question.id}."
            )
        graded.append(
            GradedAnswer(
                question_id=question.id,
                chosen_option=answer.chosen_option,
                is_correct=answer.chosen_option == question.correct_option.strip().upper(),
            )
        )
    return graded


async def submit_attempt(
    session: AsyncSession,
    *,
    quiz: Quiz,
    user_id: int,
    answers: list[QuizAnswerSubmission],
) -> QuizAttempt:
    """Ocenia odpowiedzi i zapisuje podejście wraz z odpowiedziami w jednej transakcji."""
    graded = grade_answers(list(quiz.questions), answers)
    correct_count = sum(1 for g in graded if g.is_correct)

    attempt = QuizAttempt(
        quiz_id=quiz.id,
        user_id=user_id,
        score=calculate_score(correct_count, len(quiz.questions)),
        finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
        # Odpowiedzi zapisują się kaskadowo razem z podejściem (jedna transakcja).
        answers=[
            QuizAnswer(
                question_id=g.question_id,
                chosen_option=g.chosen_option,
                is_correct=g.is_correct,
            )
            for g in sorted(graded, key=lambda item: item.question_id)
        ],
    )
    session.add(attempt)
    await session.commit()
    # Odświeżamy tylko kolumny (id, started_at); kolekcja answers zostaje w pamięci,
    # więc nie ma leniwego doczytywania poza kontekstem asynchronicznym.
    await session.refresh(attempt, attribute_names=["id", "started_at", "finished_at", "score"])
    return attempt


def build_attempt_summary(attempt: QuizAttempt, quiz: Quiz) -> QuizAttemptSummaryResponse:
    answers = list(attempt.answers or [])
    return QuizAttemptSummaryResponse(
        id=attempt.id,
        quiz_id=attempt.quiz_id,
        score=attempt.score if attempt.score is not None else 0.0,
        correct_count=sum(1 for a in answers if a.is_correct),
        total_questions=len(quiz.questions),
        started_at=attempt.started_at,
        finished_at=attempt.finished_at,
    )


def build_attempt_response(attempt: QuizAttempt, quiz: Quiz) -> QuizAttemptResponse:
    summary = build_attempt_summary(attempt, quiz)
    answers_by_question = {a.question_id: a for a in (attempt.answers or [])}
    results = [
        QuizAnswerResultResponse(
            question_id=q.id,
            position=q.position,
            question_text=q.question_text,
            options=q.options,
            chosen_option=answers_by_question[q.id].chosen_option,
            correct_option=q.correct_option,
            is_correct=answers_by_question[q.id].is_correct,
            explanation=q.explanation,
        )
        for q in sorted(quiz.questions, key=lambda item: item.position)
        if q.id in answers_by_question
    ]
    return QuizAttemptResponse(**summary.model_dump(), answers=results)
