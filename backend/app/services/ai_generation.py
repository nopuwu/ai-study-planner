from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable, TypeVar, cast

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AiGeneration
from app.services.ai_client import AIClient, AIClientError, AIResult

T = TypeVar("T")
MAX_ERROR_MESSAGE_LENGTH = 500
MAX_AI_MODEL_LENGTH = 100
_UNSET = object()


def estimate_cost(
    tokens_in: int | None,
    tokens_out: int | None,
    input_rate: Decimal | None,
    output_rate: Decimal | None,
) -> Decimal | None:
    """Szacuje koszt USD według cen za milion tokenów."""

    if tokens_in is None or tokens_out is None or input_rate is None or output_rate is None:
        return None

    if isinstance(tokens_in, bool) or isinstance(tokens_out, bool):
        return None

    if not isinstance(input_rate, Decimal) or not isinstance(output_rate, Decimal):
        raise TypeError("Stawki kosztu muszą być typu Decimal")

    if not input_rate.is_finite() or not output_rate.is_finite():
        return None

    if tokens_in < 0 or tokens_out < 0 or input_rate < 0 or output_rate < 0:
        return None

    cost = (
        Decimal(tokens_in) * input_rate
        + Decimal(tokens_out) * output_rate
    ) / Decimal("1000000")

    return cost.quantize(
        Decimal("0.000001"),
        rounding=ROUND_HALF_UP,
    )


def utc_now_naive() -> datetime:
    # Aktualny schemat używa timestamp bez strefy czasowej.
    return datetime.now(UTC).replace(tzinfo=None)


def sanitize_error_message(
    message: str,
    *,
    max_length: int = MAX_ERROR_MESSAGE_LENGTH,
) -> str:
    """Oczyszcza i skraca komunikat błędu przed zapisem do bazy danych."""
    if max_length < 1:
        return ""
    collapsed = " ".join(message.split())
    if not collapsed:
        return "Nieprawidłowa odpowiedź modelu AI"[:max_length]
    if len(collapsed) <= max_length:
        return collapsed
    if max_length <= 3:
        return collapsed[:max_length]
    return collapsed[: max_length - 3].rstrip() + "..."


def _format_error_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "Odpowiedź modelu AI nie spełnia oczekiwanego schematu"
    if isinstance(exc, (AIClientError, ValueError)):
        return sanitize_error_message(str(exc))
    return "Nieoczekiwany błąd generowania AI"


async def _run_generation_and_record(
    session: AsyncSession,
    client: AIClient,
    *,
    user_id: int,
    kind: str,
    prompt: str,
    prompt_version: str,
    model: str,
    input_snapshot: dict[str, Any],
    input_rate: Decimal | None = None,
    output_rate: Decimal | None = None,
    response_format: dict[str, Any] | None = None,
    validator: Callable[[str], T] | None = None,
) -> tuple[int, AIResult, T | object]:
    generation = AiGeneration(
        user_id=user_id,
        kind=kind,
        status="pending",
        ai_model=model[:MAX_AI_MODEL_LENGTH],
        prompt_version=prompt_version,
        input_snapshot=input_snapshot,
    )

    session.add(generation)
    await session.commit()
    await session.refresh(generation)
    generation_id = generation.id

    try:
        if response_format is None:
            result = await client.generate(prompt)
        else:
            result = await client.generate(
                prompt,
                response_format=response_format,
            )
    except Exception as exc:
        generation.status = "failed"
        generation.error_message = _format_error_message(exc)
        generation.finished_at = utc_now_naive()

        await session.commit()
        raise

    try:
        generation.ai_model = (result.model or model)[:MAX_AI_MODEL_LENGTH]
        generation.tokens_in = result.prompt_tokens
        generation.tokens_out = result.completion_tokens
        generation.cost_estimate = estimate_cost(
            result.prompt_tokens,
            result.completion_tokens,
            input_rate,
            output_rate,
        )

        validated: T | object = _UNSET
        if validator is not None:
            validated = validator(result.text)
    except Exception as exc:
        generation.status = "failed"
        generation.error_message = _format_error_message(exc)
        generation.finished_at = utc_now_naive()

        await session.commit()
        raise

    generation.status = "success"
    generation.finished_at = utc_now_naive()

    await session.commit()

    return generation_id, result, validated


async def generate_and_record(
    session: AsyncSession,
    client: AIClient,
    *,
    user_id: int,
    kind: str,
    prompt: str,
    prompt_version: str,
    model: str,
    input_snapshot: dict[str, Any],
    input_rate: Decimal | None = None,
    output_rate: Decimal | None = None,
    response_format: dict[str, Any] | None = None,
    validator: Callable[[str], Any] | None = None,
) -> tuple[int, AIResult]:
    """Wywołuje AI, opcjonalnie waliduje odpowiedź i zapisuje rejestr generowania."""

    generation_id, result, _ = await _run_generation_and_record(
        session,
        client,
        user_id=user_id,
        kind=kind,
        prompt=prompt,
        prompt_version=prompt_version,
        model=model,
        input_snapshot=input_snapshot,
        input_rate=input_rate,
        output_rate=output_rate,
        response_format=response_format,
        validator=validator,
    )
    return generation_id, result


async def generate_validated_and_record(
    session: AsyncSession,
    client: AIClient,
    *,
    user_id: int,
    kind: str,
    prompt: str,
    prompt_version: str,
    model: str,
    input_snapshot: dict[str, Any],
    validator: Callable[[str], T],
    input_rate: Decimal | None = None,
    output_rate: Decimal | None = None,
    response_format: dict[str, Any] | None = None,
) -> tuple[int, AIResult, T]:
    """Wywołuje AI, waliduje odpowiedź i zwraca także wynik walidacji."""

    generation_id, result, validated = await _run_generation_and_record(
        session,
        client,
        user_id=user_id,
        kind=kind,
        prompt=prompt,
        prompt_version=prompt_version,
        model=model,
        input_snapshot=input_snapshot,
        input_rate=input_rate,
        output_rate=output_rate,
        response_format=response_format,
        validator=validator,
    )
    return generation_id, result, cast(T, validated)
