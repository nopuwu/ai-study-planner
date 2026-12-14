"""Walidacja, zapis i ekstrakcja tekstu z wgranych plików materiałów (.pdf, .txt, .md)."""

from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError

ALLOWED_EXTENSIONS = {
    ".pdf": "pdf",
    ".txt": "txt",
    ".md": "md",
}

_READ_CHUNK_SIZE = 64 * 1024


class MaterialFileError(ValueError):
    """Błąd walidacji lub przetwarzania wgranego pliku materiału."""

    def __init__(self, message: str, *, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> None:
        super().__init__(message)
        self.status_code = status_code


def resolve_material_title(raw_title: str | None, filename: str | None) -> str:
    """Wyznacza tytuł materiału z formularza lub nazwy pliku (max 255 znaków)."""
    if raw_title is not None:
        cleaned = raw_title.strip()
        if cleaned:
            return cleaned[:255]

    stem = Path(filename or "").stem.strip()
    if stem:
        return stem[:255]
    return "Materiał"


async def _read_upload_bytes(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0

    while True:
        chunk = await upload.read(_READ_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise MaterialFileError(
                f"Plik przekracza maksymalny rozmiar {max_bytes // (1024 * 1024)} MB.",
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            )
        chunks.append(chunk)

    raw_bytes = b"".join(chunks)
    if not raw_bytes:
        raise MaterialFileError("Przesłany plik jest pusty.")
    return raw_bytes


def extract_text_from_bytes(
    raw_bytes: bytes,
    *,
    extension: str,
    max_chars: int,
) -> str:
    """Ekstrahuje czysty tekst z pliku .txt, .md (UTF-8) lub .pdf."""
    if extension in (".txt", ".md"):
        try:
            decoded = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise MaterialFileError(
                "Plik tekstowy musi być zakodowany w UTF-8."
            ) from None

        cleaned = "\n".join(line.rstrip() for line in decoded.splitlines()).strip()
        if not cleaned:
            raise MaterialFileError("Przesłany plik nie zawiera żadnego tekstu.")
        return cleaned[:max_chars].strip()

    if extension == ".pdf":
        try:
            reader = PdfReader(BytesIO(raw_bytes))
            if reader.is_encrypted:
                try:
                    decrypted = reader.decrypt("")
                except Exception:
                    decrypted = 0
                if not decrypted:
                    raise MaterialFileError("Zaszyfrowany plik PDF nie jest obsługiwany.")

            parts: list[str] = []
            collected_len = 0
            for page in reader.pages:
                page_text = (page.extract_text() or "").strip()
                if not page_text:
                    continue
                parts.append(page_text)
                collected_len += len(page_text) + 1
                if collected_len >= max_chars:
                    break
        except MaterialFileError:
            raise
        except (PdfReadError, Exception):
            raise MaterialFileError("Nie udało się odczytać zawartości pliku PDF.") from None

        combined = "\n".join(parts).strip()
        if not combined:
            raise MaterialFileError(
                "Przesłany plik PDF nie zawiera warstwy tekstowej (np. jest skanem)."
            )
        return combined[:max_chars].strip()

    raise MaterialFileError("Nieobsługiwany format pliku. Dozwolone: .pdf, .txt, .md.")


async def extract_and_save_material_file(
    upload: UploadFile,
    *,
    subject_id: int,
    upload_dir: str,
    max_bytes: int,
    max_chars: int,
) -> tuple[str, str, str]:
    """Waliduje plik, ekstrahuje tekst i zapisuje go na dysku.

    Zwraca krotkę: (material_type, relative_path, extracted_text).
    """
    extension = Path(upload.filename or "").suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise MaterialFileError("Nieobsługiwany format pliku. Dozwolone: .pdf, .txt, .md.")

    raw_bytes = await _read_upload_bytes(upload, max_bytes)
    extracted_text = extract_text_from_bytes(
        raw_bytes,
        extension=extension,
        max_chars=max_chars,
    )

    relative_path = (Path("subjects") / str(subject_id) / f"{uuid4().hex}{extension}").as_posix()
    base_dir = Path(upload_dir).resolve()
    target_path = (base_dir / relative_path).resolve()
    if not target_path.is_relative_to(base_dir):
        raise MaterialFileError("Nieprawidłowa ścieżka zapisu pliku.")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(raw_bytes)

    return ALLOWED_EXTENSIONS[extension], relative_path, extracted_text


def delete_uploaded_file(url_or_path: str, *, upload_dir: str) -> None:
    """Bezpiecznie usuwa lokalnie wgrany plik z upload_dir (ignoruje zewnętrzne URL-e)."""
    if not url_or_path or url_or_path.startswith(("http://", "https://")):
        return

    candidate = Path(url_or_path)
    if candidate.is_absolute():
        return

    base_dir = Path(upload_dir).resolve()
    target_path = (base_dir / candidate).resolve()
    if target_path == base_dir or not target_path.is_relative_to(base_dir):
        return

    if target_path.is_file():
        target_path.unlink()
