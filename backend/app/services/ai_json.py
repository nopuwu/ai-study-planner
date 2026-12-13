"""Wspólne narzędzia do bezpiecznej ekstrakcji i walidacji odpowiedzi JSON z modeli AI."""

import json
import re
from typing import Any

from pydantic import ValidationError

_MARKDOWN_FENCE_RE = re.compile(
    r"^```(?:json)?\s*\n?(.*?)\n?```$",
    re.DOTALL | re.IGNORECASE,
)


def extract_json_text(raw_text: str, error_cls: type[Exception]) -> str:
    """Usuwa opcjonalne ogrodzenie markdown wokół JSON i odrzuca puste odpowiedzi."""
    if not isinstance(raw_text, str):
        raise error_cls("Odpowiedź modelu AI musi być tekstem.")

    cleaned = raw_text.strip()
    if not cleaned:
        raise error_cls("Odpowiedź modelu AI jest pusta.")

    fence_match = _MARKDOWN_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
        if not cleaned:
            raise error_cls("Odpowiedź modelu AI zawiera pusty blok JSON.")

    return cleaned


def parse_json_object(raw_text: str, error_cls: type[Exception]) -> dict[str, Any]:
    """Parsuje odpowiedź modelu AI do słownika JSON lub rzuca wskazany wyjątek."""
    json_text = extract_json_text(raw_text, error_cls)

    try:
        payload = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise error_cls(
            f"Odpowiedź modelu AI nie jest poprawnym JSON-em (linia {exc.lineno}, kolumna {exc.colno})."
        ) from None

    if not isinstance(payload, dict):
        raise error_cls("Odpowiedź modelu AI musi być obiektem JSON.")

    return payload


def format_pydantic_errors(exc: ValidationError) -> str:
    """Formatuje zwięzłe podsumowanie błędów Pydantic bez surowych danych wejściowych."""
    parts: list[str] = []
    for err in exc.errors()[:3]:
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "root"
        msg = err.get("msg", "niepoprawna wartość")
        parts.append(f"{loc}: {msg}")
    summary = "; ".join(parts)
    if exc.error_count() > 3:
        summary += f" (+{exc.error_count() - 3} więcej)"
    return summary
