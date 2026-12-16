"""Schematy Pydantic dla kontekstu promptu i walidacji odpowiedzi quizu."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

QUIZ_OPTION_KEYS = ("A", "B", "C", "D")
QUIZ_OPTION_KEY_SET = frozenset(QUIZ_OPTION_KEYS)


def _strip_non_empty(value: str, field_label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Pole {field_label} nie może być puste.")
    return cleaned


def _normalize_optional_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _normalize_for_uniqueness(value: str) -> str:
    return " ".join(value.split()).casefold()


class QuizMaterialMetadata(BaseModel):
    """Metadane materiału przekazywanego do promptu i snapshotu generowania quizu."""

    id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=255)
    type: str = Field(..., min_length=1, max_length=50)
    url_or_path: Optional[str] = Field(default=None, max_length=2000)
    has_extracted_text: bool = False


class QuizPromptContext(BaseModel):
    """Kontekst wejściowy do budowy promptu i walidacji wygenerowanego quizu."""

    subject_id: int = Field(..., ge=1)
    subject_name: str = Field(..., min_length=1, max_length=255)
    subject_description: Optional[str] = None
    material_id: Optional[int] = Field(default=None, ge=1)
    material_title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    material_type: Optional[str] = Field(default=None, min_length=1, max_length=50)
    material_url_or_path: Optional[str] = Field(default=None, max_length=2000)
    material_content: Optional[str] = Field(default=None, max_length=30000)
    materials: list[QuizMaterialMetadata] = Field(default_factory=list)
    question_count: int = Field(default=5, ge=1, le=20)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("subject_id", "material_id", "question_count", mode="before")
    @classmethod
    def reject_bool_for_int(cls, v):
        if isinstance(v, bool):
            raise ValueError("Wartość logiczna nie jest poprawną liczbą całkowitą.")
        return v

    @field_validator("subject_name")
    @classmethod
    def validate_subject_name(cls, v: str) -> str:
        return _strip_non_empty(v, "subject_name")

    @field_validator(
        "subject_description",
        "material_title",
        "material_type",
        "material_url_or_path",
        "material_content",
        "notes",
    )
    @classmethod
    def normalize_optional_fields(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_optional_text(v)

    @model_validator(mode="after")
    def validate_material_consistency(self) -> "QuizPromptContext":
        if self.material_id is not None and self.material_title is None:
            raise ValueError("Jeśli podano material_id, wymagane jest także pole material_title.")
        return self


class GeneratedQuizQuestion(BaseModel):
    """Pojedyncze pytanie quizowe w odpowiedzi JSON z modelu AI."""

    model_config = ConfigDict(extra="forbid")

    question_text: str = Field(..., min_length=1)
    options: dict[str, str]
    correct_option: str = Field(..., min_length=1, max_length=255)
    explanation: str = Field(..., min_length=1)

    @field_validator("question_text")
    @classmethod
    def validate_question_text(cls, v: str) -> str:
        return _strip_non_empty(v, "question_text")

    @field_validator("explanation")
    @classmethod
    def validate_explanation(cls, v: str) -> str:
        return _strip_non_empty(v, "explanation")

    @field_validator("options")
    @classmethod
    def validate_options(cls, v: dict[str, str]) -> dict[str, str]:
        if not isinstance(v, dict):
            raise ValueError("Pole options musi być obiektem JSON.")

        normalized: dict[str, str] = {}
        seen_texts: set[str] = set()

        for raw_key, raw_text in v.items():
            if not isinstance(raw_key, str) or not isinstance(raw_text, str):
                raise ValueError("Klucze i treści opcji muszą być tekstem.")

            key = raw_key.strip().upper()
            if key not in QUIZ_OPTION_KEY_SET:
                raise ValueError("Klucze opcji muszą należeć do zbioru A, B, C, D.")
            if key in normalized:
                raise ValueError(f"Zduplikowany klucz opcji: {key}.")

            text = _strip_non_empty(raw_text, f"options.{key}")
            norm_text = _normalize_for_uniqueness(text)
            if norm_text in seen_texts:
                raise ValueError("Opcje odpowiedzi w pytaniu muszą być unikalne.")
            seen_texts.add(norm_text)
            normalized[key] = text

        if set(normalized.keys()) != QUIZ_OPTION_KEY_SET:
            raise ValueError("Pytanie musi zawierać dokładnie 4 opcje o kluczach A, B, C, D.")

        return {key: normalized[key] for key in QUIZ_OPTION_KEYS}

    @field_validator("correct_option")
    @classmethod
    def validate_correct_option(cls, v: str) -> str:
        key = _strip_non_empty(v, "correct_option").upper()
        if key not in QUIZ_OPTION_KEY_SET:
            raise ValueError("Pole correct_option musi wskazywać jeden z kluczy A, B, C, D.")
        return key

    @model_validator(mode="after")
    def validate_correct_option_in_options(self) -> "GeneratedQuizQuestion":
        if self.correct_option not in self.options:
            raise ValueError("Poprawna opcja musi znajdować się w słowniku options.")
        return self


class GeneratedQuiz(BaseModel):
    """Ścisły schemat JSON odpowiedzi modelu AI dla quizu."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=255)
    questions: list[GeneratedQuizQuestion] = Field(..., min_length=1)

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        cleaned = _strip_non_empty(v, "title")
        if len(cleaned) > 255:
            raise ValueError("Pole title nie może przekraczać 255 znaków.")
        return cleaned

    @model_validator(mode="after")
    def validate_unique_questions(self) -> "GeneratedQuiz":
        seen: set[str] = set()
        for idx, question in enumerate(self.questions, start=1):
            normalized = _normalize_for_uniqueness(question.question_text)
            if normalized in seen:
                raise ValueError(f"Pytanie #{idx} powiela treść wcześniejszego pytania.")
            seen.add(normalized)
        return self


class QuizGenerateRequest(BaseModel):
    """Parametry żądania wygenerowania quizu z przedmiotu lub materiału."""

    subject_id: StrictInt = Field(..., ge=1)
    material_id: Optional[StrictInt] = Field(default=None, ge=1)
    material_ids: Optional[list[StrictInt]] = Field(default=None, min_length=1)
    source_text: Optional[str] = Field(default=None, max_length=12000)
    question_count: StrictInt = Field(default=5, ge=1, le=20)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("material_ids")
    @classmethod
    def validate_material_ids(cls, v: Optional[list[int]]) -> Optional[list[int]]:
        if v is None:
            return None
        if any(item < 1 for item in v):
            raise ValueError("Identyfikatory materiałów muszą być dodatnie.")
        return list(dict.fromkeys(v))

    @field_validator("source_text", "notes")
    @classmethod
    def normalize_optional_inputs(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_optional_text(v)


class QuizQuestionResponse(BaseModel):
    """Pytanie quizowe zwracane przez API (bez odpowiedzi i wyjaśnienia przed rozwiązaniem)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    quiz_id: int
    position: int
    question_text: str
    options: dict[str, str]


class QuizResponse(BaseModel):
    """Quiz wraz z listą pytań zwracany przez API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    subject_id: int
    material_id: Optional[int]
    created_by: int
    generation_id: Optional[int]
    title: str
    created_at: datetime
    questions: list[QuizQuestionResponse] = Field(default_factory=list)


class QuizAnswerSubmission(BaseModel):
    """Odpowiedź użytkownika na jedno pytanie quizu."""

    question_id: StrictInt = Field(..., ge=1)
    chosen_option: str = Field(..., min_length=1, max_length=255)

    @field_validator("chosen_option")
    @classmethod
    def normalize_chosen_option(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if cleaned not in QUIZ_OPTION_KEYS:
            raise ValueError("Pole chosen_option musi wskazywać jeden z kluczy A, B, C, D.")
        return cleaned


class QuizAttemptSubmitRequest(BaseModel):
    """Komplet odpowiedzi przesyłany po rozwiązaniu quizu."""

    answers: list[QuizAnswerSubmission] = Field(..., min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_unique_questions(self) -> "QuizAttemptSubmitRequest":
        seen: set[int] = set()
        for answer in self.answers:
            if answer.question_id in seen:
                raise ValueError(f"Pytanie {answer.question_id} ma więcej niż jedną odpowiedź.")
            seen.add(answer.question_id)
        return self


class QuizAnswerResultResponse(BaseModel):
    """Wynik pojedynczego pytania po rozwiązaniu (z poprawną odpowiedzią i wyjaśnieniem)."""

    question_id: int
    position: int
    question_text: str
    options: dict[str, str]
    chosen_option: str
    correct_option: str
    is_correct: bool
    explanation: Optional[str]


class QuizAttemptSummaryResponse(BaseModel):
    """Podsumowanie podejścia do quizu."""

    id: int
    quiz_id: int
    score: float
    correct_count: int
    total_questions: int
    started_at: datetime
    finished_at: Optional[datetime]


class QuizAttemptResponse(QuizAttemptSummaryResponse):
    """Podejście do quizu wraz z wynikami poszczególnych pytań."""

    answers: list[QuizAnswerResultResponse] = Field(default_factory=list)
