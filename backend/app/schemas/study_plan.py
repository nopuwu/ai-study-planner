"""Schematy Pydantic dla kontekstu promptu i walidacji odpowiedzi planu nauki."""

from datetime import date, datetime, time, timezone
from typing import Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)


def _strip_non_empty(value: str, field_label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Pole {field_label} nie może być puste.")
    return cleaned


def exam_at_to_date(exam_at: datetime, timezone_name: str | None = None) -> date:
    """Konwertuje datę egzaminu na date w spójnej strefie czasowej."""
    if exam_at.tzinfo is None:
        return exam_at.date()
    if timezone_name is not None:
        return exam_at.astimezone(ZoneInfo(timezone_name)).date()
    return exam_at.astimezone(timezone.utc).date()


class PlanSubjectInput(BaseModel):
    """Przedmiot przekazywany do kontekstu generowania planu."""

    id: int = Field(..., ge=1)
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return _strip_non_empty(v, "name")


class PlanMaterialInput(BaseModel):
    """Materiał dydaktyczny przypisany do przedmiotu."""

    id: int = Field(..., ge=1)
    subject_id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=255)
    type: str = Field(..., min_length=1, max_length=50)
    est_minutes: Optional[int] = Field(default=None, ge=1)

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        return _strip_non_empty(v, "title")

    @field_validator("type")
    @classmethod
    def validate_type(cls, v: str) -> str:
        return _strip_non_empty(v, "type")


class PlanExamInput(BaseModel):
    """Egzamin powiązany z przedmiotem."""

    id: int = Field(..., ge=1)
    subject_id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=255)
    exam_at: datetime

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        return _strip_non_empty(v, "title")


class PlanAvailabilityInput(BaseModel):
    """Przedział dostępności czasowej studenta w wybranym dniu tygodnia."""

    weekday: int = Field(..., ge=0, le=6, description="0=Poniedziałek, 6=Niedziela")
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def validate_time_range(self) -> "PlanAvailabilityInput":
        if self.start_time >= self.end_time:
            raise ValueError("start_time musi być wcześniejszy niż end_time.")
        return self


class StudyPlanGenerateRequest(BaseModel):
    """Parametry żądania generowania planu nauki."""

    exam_ids: list[StrictInt] | None = Field(default=None, min_length=1)
    period_start: date | None = None
    period_end: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    timezone_name: str = Field(
        default="Europe/Warsaw",
        description="Nazwa strefy czasowej IANA używana do wyznaczenia dat planu.",
    )

    @field_validator("exam_ids")
    @classmethod
    def validate_exam_ids(cls, value: list[StrictInt] | None) -> list[StrictInt] | None:
        if value is None:
            return None
        if any(isinstance(exam_id, bool) or exam_id < 1 for exam_id in value):
            raise ValueError("Identyfikatory egzaminów muszą być dodatnimi liczbami całkowitymi.")
        if len(set(value)) != len(value):
            raise ValueError("Lista exam_ids nie może zawierać duplikatów.")
        return value

    @field_validator("timezone_name", mode="before")
    @classmethod
    def validate_timezone_name(cls, value: str | None) -> str:
        if value is None:
            cleaned = "Europe/Warsaw"
        elif isinstance(value, str):
            cleaned = _strip_non_empty(value, "timezone_name")
        else:
            raise ValueError("timezone_name musi być tekstem.")
        try:
            ZoneInfo(cleaned)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Nieznana strefa czasowa: {cleaned}") from exc
        return cleaned

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class StudyPlanTaskResponse(BaseModel):
    """Zadanie zapisane w ramach planu nauki."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    subject_id: int
    plan_id: int | None
    material_id: int | None
    title: str
    scheduled_date: date
    duration_min: int
    status: str
    completed_at: datetime | None


class StudyPlanResponse(BaseModel):
    """Plan nauki wraz z zadaniami."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    generation_id: int | None
    period_start: date
    period_end: date
    explanation: str | None
    status: str
    tasks: list[StudyPlanTaskResponse] = Field(default_factory=list)


class TaskStatusUpdate(BaseModel):
    """Aktualizacja statusu pojedynczego zadania w planie nauki."""

    status: Literal["planned", "completed", "skipped"]


class StudyPlanPromptContext(BaseModel):
    """Kompletny kontekst wejściowy do budowy promptu i walidacji planu."""

    period_start: date
    period_end: date
    subjects: list[PlanSubjectInput] = Field(..., min_length=1)
    exams: list[PlanExamInput] = Field(default_factory=list)
    materials: list[PlanMaterialInput] = Field(default_factory=list)
    availability: list[PlanAvailabilityInput] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=2000)
    timezone_name: Optional[str] = Field(
        default=None,
        description="Opcjonalna nazwa strefy IANA (np. 'Europe/Warsaw') do konwersji dat egzaminów.",
    )

    @field_validator("timezone_name")
    @classmethod
    def validate_timezone_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = _strip_non_empty(v, "timezone_name")
        try:
            ZoneInfo(cleaned)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Nieznana strefa czasowa: {cleaned}") from exc
        return cleaned

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_context_consistency(self) -> "StudyPlanPromptContext":
        if self.period_start > self.period_end:
            raise ValueError("period_start nie może być późniejszy niż period_end.")

        subject_ids = [s.id for s in self.subjects]
        if len(set(subject_ids)) != len(subject_ids):
            raise ValueError("Lista subjects zawiera zduplikowane identyfikatory.")

        subject_id_set = set(subject_ids)
        material_ids = [m.id for m in self.materials]
        if len(set(material_ids)) != len(material_ids):
            raise ValueError("Lista materials zawiera zduplikowane identyfikatory.")

        for material in self.materials:
            if material.subject_id not in subject_id_set:
                raise ValueError(
                    f"Materiał id={material.id} odwołuje się do nieznanego przedmiotu subject_id={material.subject_id}."
                )

        exam_ids = [e.id for e in self.exams]
        if len(set(exam_ids)) != len(exam_ids):
            raise ValueError("Lista exams zawiera zduplikowane identyfikatory.")

        for exam in self.exams:
            if exam.subject_id not in subject_id_set:
                raise ValueError(
                    f"Egzamin id={exam.id} odwołuje się do nieznanego przedmiotu subject_id={exam.subject_id}."
                )

        return self


class GeneratedPlanTask(BaseModel):
    """Pojedyncze zadanie w odpowiedzi JSON wygenerowanej przez model AI."""

    model_config = ConfigDict(extra="forbid")

    subject_id: int = Field(..., ge=1)
    material_id: Optional[int] = Field(default=None, ge=1)
    title: str = Field(..., min_length=1, max_length=255)
    scheduled_date: date
    duration_min: int = Field(..., ge=1, le=1440)

    @field_validator("subject_id", "material_id", "duration_min", mode="before")
    @classmethod
    def reject_bool_for_int(cls, v):
        if isinstance(v, bool):
            raise ValueError("Wartość logiczna nie jest poprawną liczbą całkowitą.")
        return v

    @field_validator("scheduled_date", mode="before")
    @classmethod
    def require_iso_date_string(cls, v):
        if isinstance(v, date) and not isinstance(v, datetime):
            return v
        if not isinstance(v, str):
            raise ValueError("Data zadania musi być tekstem w formacie YYYY-MM-DD.")
        return v

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        cleaned = _strip_non_empty(v, "title")
        if len(cleaned) > 255:
            raise ValueError("Pole title nie może przekraczać 255 znaków.")
        return cleaned


class GeneratedStudyPlan(BaseModel):
    """Ścisły schemat JSON odpowiedzi modelu AI dla planu nauki."""

    model_config = ConfigDict(extra="forbid")

    explanation: str = Field(..., min_length=1)
    tasks: list[GeneratedPlanTask] = Field(..., min_length=1)

    @field_validator("explanation")
    @classmethod
    def validate_explanation(cls, v: str) -> str:
        return _strip_non_empty(v, "explanation")
