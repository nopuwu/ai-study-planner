"""Testy API wgrywania plików materiałów (.pdf, .txt, .md) i ekstrakcji tekstu."""

from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from pypdf import PdfWriter

os.environ.setdefault("AI_API_KEY", "test-key")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test:test@localhost:5432/test",
)

from app.api.dependencies import get_current_user, get_db
from app.core.config import settings
from app.main import app
from app.models import Material, Subject, User


def _build_minimal_pdf(text: str | None) -> bytes:
    """Buduje poprawny jednokartkowy PDF z warstwą tekstową lub bez niej (skan)."""
    if text is None:
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        buf = BytesIO()
        writer.write(buf)
        return buf.getvalue()

    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream_bytes = f"BT /F1 12 Tf 20 100 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]
    buf = BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        buf.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    buf.write(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return buf.getvalue()


class FakeScalars:
    def __init__(self, values):
        self.values = values

    def all(self):
        return self.values

    def first(self):
        return self.values[0] if self.values else None


class FakeResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return FakeScalars(self.values)


class FakeMaterialDBSession:
    def __init__(self):
        self.subjects = [
            Subject(id=1, owner_id=7, name="Analiza matematyczna", description="Całki"),
        ]
        self.materials = []
        self._next_material_id = 10

    def add(self, instance):
        if isinstance(instance, Material) and getattr(instance, "id", None) is None:
            instance.id = self._next_material_id
            self._next_material_id += 1
        self.materials.append(instance)

    async def execute(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        if entity is Subject:
            return FakeResult([s for s in self.subjects if s.owner_id == 7])
        if entity is Material:
            for criterion in getattr(statement, "_where_criteria", ()):
                left = getattr(criterion, "left", None)
                right = getattr(criterion, "right", None)
                if getattr(left, "key", None) == "id" and hasattr(right, "value"):
                    return FakeResult([m for m in self.materials if m.id == right.value])
            return FakeResult(list(self.materials))
        return FakeResult([])

    async def commit(self):
        pass

    async def refresh(self, _instance):
        pass

    async def delete(self, instance):
        self.materials = [m for m in self.materials if m is not instance]


class TestMaterialUploadAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = FakeMaterialDBSession()
        self.user = User(id=7, email="student@example.com", password_hash="hash")

        async def override_db():
            yield self.db

        async def override_user():
            return self.user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    async def test_upload_txt_and_md_extracts_text_and_sets_flag(self):
        with patch.object(settings, "upload_dir", self.temp_dir.name):
            response = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("notatki_wyklad.md", b"# Calki\n\nCalkowanie przez czesci.", "text/markdown")},
                data={"est_minutes": "30"},
            )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["title"], "notatki_wyklad")
        self.assertEqual(body["type"], "md")
        self.assertEqual(body["est_minutes"], 30)
        self.assertTrue(body["has_extracted_text"])
        self.assertNotIn("extracted_text", body)

        saved = self.db.materials[0]
        self.assertIn("Calkowanie przez czesci.", saved.extracted_text)
        saved_file = Path(self.temp_dir.name) / saved.url_or_path
        self.assertTrue(saved_file.is_file())

    async def test_upload_pdf_extracts_text_and_rejects_scan_pdf(self):
        pdf_with_text = _build_minimal_pdf("Wyklad 1: Granice ciagow liczbowych")
        with patch.object(settings, "upload_dir", self.temp_dir.name):
            response = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("wyklad1.pdf", pdf_with_text, "application/pdf")},
                data={"title": "Wykład 1"},
            )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["title"], "Wykład 1")
        self.assertEqual(body["type"], "pdf")
        self.assertTrue(body["has_extracted_text"])
        self.assertIn("Granice ciagow", self.db.materials[0].extracted_text)

        scan_pdf = _build_minimal_pdf(None)
        with patch.object(settings, "upload_dir", self.temp_dir.name):
            scan_response = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("skan.pdf", scan_pdf, "application/pdf")},
            )
        self.assertEqual(scan_response.status_code, 422)
        self.assertEqual(len(self.db.materials), 1)

    async def test_upload_rejects_invalid_extension_bad_utf8_and_oversized_file(self):
        with patch.object(settings, "upload_dir", self.temp_dir.name):
            bad_ext = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("program.exe", b"MZ...", "application/octet-stream")},
            )
            self.assertEqual(bad_ext.status_code, 422)

            bad_utf8 = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("notatki.txt", b"\xff\xfe\x00\x01", "text/plain")},
            )
            self.assertEqual(bad_utf8.status_code, 422)

        with (
            patch.object(settings, "upload_dir", self.temp_dir.name),
            patch.object(settings, "max_upload_size_bytes", 10),
        ):
            too_big = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("duzy.txt", b"0123456789abcdef", "text/plain")},
            )
            self.assertEqual(too_big.status_code, 413)

        self.assertEqual(self.db.materials, [])

    async def test_link_material_compatibility_and_delete_file_cleanup(self):
        with patch.object(settings, "upload_dir", self.temp_dir.name):
            link_res = await self.client.post(
                "/api/subjects/1/materials",
                json={
                    "title": "Link zewnętrzny",
                    "type": "link",
                    "url_or_path": "https://example.edu/notes",
                    "est_minutes": 20,
                },
            )
            self.assertEqual(link_res.status_code, 201)
            self.assertFalse(link_res.json()["has_extracted_text"])

            upload_res = await self.client.post(
                "/api/subjects/1/materials/upload",
                files={"file": ("   .txt", b"Tresc notatek", "text/plain")},
            )
            self.assertEqual(upload_res.status_code, 201)
            self.assertEqual(upload_res.json()["title"], "Materiał")

            uploaded_material = self.db.materials[-1]
            stored_file = Path(self.temp_dir.name) / uploaded_material.url_or_path
            self.assertTrue(stored_file.is_file())

            del_res = await self.client.delete(
                f"/api/subjects/1/materials/{uploaded_material.id}"
            )
            self.assertEqual(del_res.status_code, 204)
            self.assertFalse(stored_file.exists())


if __name__ == "__main__":
    unittest.main()
