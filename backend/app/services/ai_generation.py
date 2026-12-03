
from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AiGeneration
from app.services.ai_client import AIClient, AIClientError, AIResult


def estimate_cost(
    tokens_in: int | None,
    tokens_out: int | None,
    input_rate: Decimal | None,
    output_rate: Decimal | None,
) -> Decimal | None:
    """Szacuje koszt USD według cen za milion tokenów."""

    values = (tokens_in, tokens_out, input_rate, output_rate)

    if any(value is None for value in values):
        return None

    if any(value < 0 for value in values):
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


async def generate_and_record(
    session: AsyncSession,
    client: AIClient,
    *,
    user_id: int,
    kind: str,
    prompt: str,
    prompt_version: str,
    model: str,
    input_snapshot: dict,
    input_rate: Decimal | None = None,
    output_rate: Decimal | None = None,
) -> tuple[int, AIResult]:
    """Wywołuje AI i zapisuje wynik generowania w bazie."""

    generation = AiGeneration(
        user_id=user_id,
        kind=kind,
        status="pending",
        ai_model=model,
        prompt_version=prompt_version,
        input_snapshot=input_snapshot,
    )

    session.add(generation)
    await session.commit()
    await session.refresh(generation)

    try:
        result = await client.generate(prompt)

    except Exception as exc:
        generation.status = "failed"
        generation.error_message = (
            str(exc)
            if isinstance(exc, AIClientError)
            else "Nieoczekiwany błąd generowania AI"
        )
        generation.finished_at = utc_now_naive()

        await session.commit()
        raise

    generation.status = "success"
    generation.ai_model = result.model
    generation.tokens_in = result.prompt_tokens
    generation.tokens_out = result.completion_tokens

    generation.cost_estimate = estimate_cost(
        result.prompt_tokens,
        result.completion_tokens,
        input_rate,
        output_rate,
    )

    generation.finished_at = utc_now_naive()

    await session.commit()

    return generation.id, result
