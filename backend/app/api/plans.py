from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_ai_client, get_current_user, get_db
from app.core.config import settings
from app.models import Exam, Material, StudyAvailability, StudyPlan, Subject, User
from app.schemas.study_plan import (
    PlanAvailabilityInput,
    PlanExamInput,
    PlanMaterialInput,
    PlanSubjectInput,
    StudyPlanGenerateRequest,
    StudyPlanPromptContext,
    StudyPlanResponse,
    StudyPlanTaskResponse,
    exam_at_to_date,
)
from app.services.ai_client import AIClient, AIClientError
from app.services.study_plan_ai import StudyPlanValidationError, generate_study_plan

router = APIRouter(prefix="/plans", tags=["Plany nauki"])


@router.post(
    "/generate",
    response_model=StudyPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_study_plan(
    body: StudyPlanGenerateRequest = Body(default_factory=StudyPlanGenerateRequest),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_client: AIClient = Depends(get_ai_client),
) -> StudyPlanResponse:
    """Generuje i zapisuje plan nauki na podstawie egzaminów użytkownika."""
    timezone = ZoneInfo(body.timezone_name)
    period_start = body.period_start or datetime.now(timezone).date()

    exams_query = select(Exam).where(Exam.created_by == current_user.id)
    if body.exam_ids is not None:
        exams_query = exams_query.where(Exam.id.in_(body.exam_ids))

    result = await db.execute(exams_query)
    exams = result.scalars().all()
    if body.exam_ids is not None and len(exams) != len(body.exam_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Co najmniej jeden egzamin nie istnieje lub nie należy do użytkownika.",
        )

    if body.exam_ids is None:
        exams = [
            exam
            for exam in exams
            if exam_at_to_date(exam.exam_at, body.timezone_name) >= period_start
        ]
    if not exams:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Brak nadchodzących egzaminów do wygenerowania planu.",
        )

    period_end = body.period_end or max(
        exam_at_to_date(exam.exam_at, body.timezone_name) for exam in exams
    )
    if period_start > period_end:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="period_start nie może być późniejszy niż period_end.",
        )

    subject_ids = {exam.subject_id for exam in exams}
    subjects_result = await db.execute(
        select(Subject).where(
            Subject.owner_id == current_user.id,
            Subject.id.in_(subject_ids),
        )
    )
    subjects = subjects_result.scalars().all()
    subjects_by_id = {subject.id: subject for subject in subjects}
    if subject_ids != subjects_by_id.keys():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nie znaleziono przedmiotu powiązanego z wybranym egzaminem.",
        )

    materials_result = await db.execute(
        select(Material).where(Material.subject_id.in_(subject_ids))
    )
    materials = materials_result.scalars().all()

    availability_result = await db.execute(
        select(StudyAvailability).where(
            StudyAvailability.user_id == current_user.id
        )
    )
    availability = availability_result.scalars().all()

    context = StudyPlanPromptContext(
        period_start=period_start,
        period_end=period_end,
        subjects=[
            PlanSubjectInput(
                id=subject.id,
                name=subject.name,
                description=subject.description,
            )
            for subject in subjects
        ],
        exams=[
            PlanExamInput(
                id=exam.id,
                subject_id=exam.subject_id,
                title=exam.title,
                exam_at=exam.exam_at,
            )
            for exam in exams
        ],
        materials=[
            PlanMaterialInput(
                id=material.id,
                subject_id=material.subject_id,
                title=material.title,
                type=material.type,
                est_minutes=material.est_minutes,
            )
            for material in materials
        ],
        availability=[
            PlanAvailabilityInput(
                weekday=slot.weekday,
                start_time=slot.start_time,
                end_time=slot.end_time,
            )
            for slot in availability
        ],
        notes=body.notes,
        timezone_name=body.timezone_name,
    )

    try:
        generation_id, plan, tasks = await generate_study_plan(
            db,
            ai_client,
            user_id=current_user.id,
            context=context,
            model=settings.ai_model,
            input_rate=settings.ai_input_price_usd_per_1m,
            output_rate=settings.ai_output_price_usd_per_1m,
        )
    except (AIClientError, StudyPlanValidationError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Nie udało się wygenerować poprawnego planu nauki.",
        ) from None

    return StudyPlanResponse(
        id=plan.id,
        user_id=plan.user_id,
        generation_id=generation_id,
        period_start=plan.period_start,
        period_end=plan.period_end,
        explanation=plan.explanation,
        status=plan.status,
        tasks=[StudyPlanTaskResponse.model_validate(task) for task in tasks],
    )


@router.get("", response_model=list[StudyPlanResponse])
async def list_study_plans(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[StudyPlan]:
    """Zwraca plany zalogowanego użytkownika od najnowszego."""
    result = await db.execute(
        select(StudyPlan)
        .options(selectinload(StudyPlan.tasks))
        .where(StudyPlan.user_id == current_user.id)
        .order_by(StudyPlan.id.desc())
    )
    return result.scalars().all()


@router.get("/{plan_id}", response_model=StudyPlanResponse)
async def get_study_plan(
    plan_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StudyPlan:
    """Zwraca plan wraz z zadaniami, jeśli należy do zalogowanego użytkownika."""
    result = await db.execute(
        select(StudyPlan)
        .options(selectinload(StudyPlan.tasks))
        .where(
            StudyPlan.id == plan_id,
            StudyPlan.user_id == current_user.id,
        )
    )
    plan = result.scalars().first()
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Plan nauki nie został znaleziony.",
        )
    return plan