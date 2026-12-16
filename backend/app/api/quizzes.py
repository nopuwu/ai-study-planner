from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_ai_client, get_current_user, get_db
from app.core.config import settings
from app.models import Material, Quiz, QuizAttempt, Subject, User
from app.schemas.quiz import (
    QuizAttemptResponse,
    QuizAttemptSubmitRequest,
    QuizAttemptSummaryResponse,
    QuizGenerateRequest,
    QuizMaterialMetadata,
    QuizPromptContext,
    QuizQuestionResponse,
    QuizResponse,
)
from app.services.ai_client import AIClient, AIClientError
from app.services.quiz_ai import QuizValidationError, generate_quiz
from app.services.quiz_attempts import (
    QuizAttemptError,
    build_attempt_response,
    build_attempt_summary,
    submit_attempt,
)

router = APIRouter(prefix="/quizzes", tags=["Quizy"])

_MAX_COMBINED_QUIZ_CONTENT_CHARS = 30_000


def _combine_quiz_content(
    materials: list[Material],
    source_text: Optional[str],
    *,
    max_chars: int = _MAX_COMBINED_QUIZ_CONTENT_CHARS,
) -> Optional[str]:
    extracted_sections = [
        (m.title, (m.extracted_text or "").strip())
        for m in materials
        if (m.extracted_text or "").strip()
    ]

    if not extracted_sections and not source_text:
        return None

    if len(extracted_sections) == 1 and not source_text:
        return extracted_sections[0][1][:max_chars].strip() or None

    if not extracted_sections and source_text:
        return source_text[:max_chars].strip() or None

    parts = [f"[Materiał: {title}]\n{text}" for title, text in extracted_sections]
    if source_text:
        parts.append(f"[Dodatkowe notatki]\n{source_text}")

    combined = "\n\n".join(parts).strip()
    return combined[:max_chars].strip() or None


@router.post(
    "/generate",
    response_model=QuizResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_quiz(
    body: QuizGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_client: AIClient = Depends(get_ai_client),
) -> QuizResponse:
    """Generuje i zapisuje quiz na podstawie przedmiotu, materiału lub wklejonego tekstu."""
    subject_result = await db.execute(
        select(Subject).where(
            Subject.id == body.subject_id,
            Subject.owner_id == current_user.id,
        )
    )
    subject = subject_result.scalars().first()
    if subject is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Przedmiot nie istnieje lub brak do niego dostępu.",
        )

    requested_material_ids: list[int] = []
    if body.material_id is not None:
        requested_material_ids.append(body.material_id)
    if body.material_ids is not None:
        requested_material_ids.extend(body.material_ids)
    requested_material_ids = list(dict.fromkeys(requested_material_ids))

    ordered_materials: list[Material] = []
    if requested_material_ids:
        material_result = await db.execute(
            select(Material).where(
                Material.id.in_(requested_material_ids),
                Material.subject_id == subject.id,
            )
        )
        found_materials = material_result.scalars().all()
        materials_by_id = {m.id: m for m in found_materials}
        if len(materials_by_id) != len(requested_material_ids):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Co najmniej jeden materiał nie istnieje lub nie należy do wskazanego przedmiotu.",
            )
        ordered_materials = [materials_by_id[mid] for mid in requested_material_ids]

    single_material = ordered_materials[0] if len(ordered_materials) == 1 else None
    combined_content = _combine_quiz_content(ordered_materials, body.source_text)

    context = QuizPromptContext(
        subject_id=subject.id,
        subject_name=subject.name,
        subject_description=subject.description,
        material_id=single_material.id if single_material is not None else None,
        material_title=single_material.title if single_material is not None else None,
        material_type=single_material.type if single_material is not None else None,
        material_url_or_path=single_material.url_or_path if single_material is not None else None,
        material_content=combined_content,
        materials=[
            QuizMaterialMetadata(
                id=m.id,
                title=m.title,
                type=m.type,
                url_or_path=m.url_or_path,
                has_extracted_text=m.has_extracted_text,
            )
            for m in ordered_materials
        ],
        question_count=body.question_count,
        difficulty=body.difficulty,
        notes=body.notes,
    )

    try:
        generation_id, quiz_record, questions = await generate_quiz(
            db,
            ai_client,
            user_id=current_user.id,
            context=context,
            model=settings.ai_model,
            input_rate=settings.ai_input_price_usd_per_1m,
            output_rate=settings.ai_output_price_usd_per_1m,
        )
    except (AIClientError, QuizValidationError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Nie udało się wygenerować poprawnego quizu.",
        ) from None

    return QuizResponse(
        id=quiz_record.id,
        subject_id=quiz_record.subject_id,
        material_id=quiz_record.material_id,
        created_by=quiz_record.created_by,
        generation_id=generation_id,
        title=quiz_record.title,
        created_at=quiz_record.created_at,
        questions=[QuizQuestionResponse.model_validate(q) for q in questions],
    )


@router.get("", response_model=list[QuizResponse])
async def list_quizzes(
    subject_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[Quiz]:
    """Zwraca listę quizów zalogowanego użytkownika (od najnowszego)."""
    stmt = (
        select(Quiz)
        .options(selectinload(Quiz.questions))
        .where(Quiz.created_by == current_user.id)
        .order_by(Quiz.id.desc())
    )
    if subject_id is not None:
        stmt = stmt.where(Quiz.subject_id == subject_id)

    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.get("/{quiz_id}", response_model=QuizResponse)
async def get_quiz(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Quiz:
    """Zwraca quiz wraz z pytaniami (bez poprawnych odpowiedzi przed rozwiązaniem)."""
    result = await db.execute(
        select(Quiz)
        .options(selectinload(Quiz.questions))
        .where(
            Quiz.id == quiz_id,
            Quiz.created_by == current_user.id,
        )
    )
    quiz = result.scalars().first()
    if quiz is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quiz nie został znaleziony.",
        )
    return quiz


async def _get_owned_quiz(db: AsyncSession, quiz_id: int, user_id: int) -> Quiz:
    result = await db.execute(
        select(Quiz)
        .options(selectinload(Quiz.questions))
        .where(
            Quiz.id == quiz_id,
            Quiz.created_by == user_id,
        )
    )
    quiz = result.scalars().first()
    if quiz is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quiz nie został znaleziony.",
        )
    return quiz


@router.post(
    "/{quiz_id}/attempts",
    response_model=QuizAttemptResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_quiz_attempt(
    quiz_id: int,
    body: QuizAttemptSubmitRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> QuizAttemptResponse:
    """Zapisuje rozwiązanie quizu; poprawność i wynik liczy serwer."""
    quiz = await _get_owned_quiz(db, quiz_id, current_user.id)
    try:
        attempt = await submit_attempt(
            db,
            quiz=quiz,
            user_id=current_user.id,
            answers=body.answers,
        )
    except QuizAttemptError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    return build_attempt_response(attempt, quiz)


@router.get("/{quiz_id}/attempts", response_model=list[QuizAttemptSummaryResponse])
async def list_quiz_attempts(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[QuizAttemptSummaryResponse]:
    """Zwraca podejścia zalogowanego użytkownika do quizu (od najnowszego)."""
    quiz = await _get_owned_quiz(db, quiz_id, current_user.id)
    result = await db.execute(
        select(QuizAttempt)
        .options(selectinload(QuizAttempt.answers))
        .where(
            QuizAttempt.quiz_id == quiz.id,
            QuizAttempt.user_id == current_user.id,
        )
        .order_by(QuizAttempt.id.desc())
    )
    return [build_attempt_summary(a, quiz) for a in result.scalars().all()]


@router.get("/{quiz_id}/attempts/{attempt_id}", response_model=QuizAttemptResponse)
async def get_quiz_attempt(
    quiz_id: int,
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> QuizAttemptResponse:
    """Zwraca podejście wraz z poprawnymi odpowiedziami i wyjaśnieniami."""
    quiz = await _get_owned_quiz(db, quiz_id, current_user.id)
    result = await db.execute(
        select(QuizAttempt)
        .options(selectinload(QuizAttempt.answers))
        .where(
            QuizAttempt.id == attempt_id,
            QuizAttempt.quiz_id == quiz.id,
            QuizAttempt.user_id == current_user.id,
        )
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Podejście do quizu nie zostało znalezione.",
        )
    return build_attempt_response(attempt, quiz)
