from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.models import Task, User
from app.schemas.study_plan import StudyPlanTaskResponse, TaskStatusUpdate
from app.services.ai_generation import utc_now_naive

router = APIRouter(prefix="/tasks", tags=["Zadania"])


@router.patch("/{task_id}", response_model=StudyPlanTaskResponse)
async def update_task_status(
    task_id: int,
    body: TaskStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Task:
    """Zmienia status zadania (zaplanowane, wykonane lub pominięte)."""
    result = await db.execute(
        select(Task).where(
            Task.id == task_id,
            Task.user_id == current_user.id,
        )
    )
    task = result.scalars().first()
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Zadanie nie zostało znalezione.",
        )

    task.status = body.status
    task.completed_at = utc_now_naive() if body.status == "completed" else None

    await db.commit()
    await db.refresh(task)
    return task
