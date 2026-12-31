"""Exercise Word uploads through the API and read back the saved passages."""

from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.config import settings
from app.database.connection import SessionLocal
from app.main import app
from app.models import KnowledgeChunk, KnowledgeSource, SourceType
from app.services.embedding_service import EmbeddingService


@pytest.fixture
def client():
    client = TestClient(app)
    registration = client.post(
        "/auth/register",
        json={
            "email": f"word_{uuid4().hex}@example.com",
            "password": f"Notes1{uuid4().hex}",
        },
    )
    assert registration.status_code == 201
    token = registration.json()["data"]["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def test_docx_upload_preserves_paragraphs(client):
    document = Document()
    document.add_paragraph("Team meeting")
    paragraph = document.add_paragraph("Meet at the ")
    paragraph.add_run("café.").bold = True
    document.add_paragraph()
    document.add_paragraph("Bring the project notes.")
    file = BytesIO()
    document.save(file)

    with patch.object(EmbeddingService, "encode_passages", return_value=[]):
        response = client.post(
            "/knowledge/upload",
            files={"file": ("notes.docx", file.getvalue())},
        )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["chunks_created"] == 1
    with SessionLocal() as db:
        source = db.get(KnowledgeSource, data["source_id"])
        assert source.source_type == SourceType.DOCUMENT
        chunk = db.query(KnowledgeChunk).filter_by(source_id=source.id).one()
        assert chunk.chunk_text == (
            "Team meeting\n\nMeet at the café.\n\nBring the project notes."
        )


def test_docx_upload_rejects_broken_package(client):
    response = client.post(
        "/knowledge/upload",
        files={"file": ("broken.docx", b"PK\x03\x04truncated")},
    )
    assert response.status_code == 400


def test_upload_rejects_file_over_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "MAX_FILE_SIZE", 10)
    response = client.post(
        "/knowledge/upload",
        files={"file": ("big.txt", b"more than ten bytes")},
    )
    assert response.status_code == 413
