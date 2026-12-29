"""
Knowledge management API routes.
Endpoints for file ingestion, search, and knowledge retrieval.
"""

from uuid import UUID
from zipfile import BadZipFile

from docx import Document
from fastapi import APIRouter, Depends, File, UploadFile, Query, HTTPException, status, BackgroundTasks
from lxml.etree import XMLSyntaxError
from sqlalchemy.orm import Session
from typing import List
import logging
from pathlib import Path
import os

from app.database.connection import get_db
from app.schemas import (
    SearchRequest,
    SearchResponse,
    KnowledgeSourceResponse,
    IngestionRequest,
    IngestionResponse,
    IngestionProgress,
    GraphDataResponse,
    GraphEntityResponse,
    GraphRelationshipResponse,
)
from app.services.knowledge_service import KnowledgeService
from app.services.rag_ingestion import RAGIngestionService, ChunkingConfig
from app.core.security import verify_token
from app.models import User, GraphEntity, GraphRelationship
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge", tags=["Knowledge Management"])

from app.middleware.auth import get_current_user
@router.get(
    "/sources",
    response_model=List[KnowledgeSourceResponse],
    summary="List all knowledge sources",
    description="Get all uploaded files and sources",
)
def get_sources(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get all knowledge sources for current user.

    **Query Parameters:**
    - token: JWT access token

    **Returns:**
    - List of KnowledgeSource objects
    """
    try:
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        sources = KnowledgeService.get_knowledge_sources(db, user.id)

        return [KnowledgeSourceResponse.model_validate(s) for s in sources]

    except Exception as e:
        logger.error(f"Get sources error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch sources",
        )


@router.delete(
    "/sources/{source_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete knowledge source",
    description="Remove a file and all associated chunks",
)
def delete_source(
    source_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Delete a knowledge source and all associated data.

    **Path Parameters:**
    - source_id: UUID of source to delete

    **Query Parameters:**
    - token: JWT access token

    **Returns:**
    - Success message
    """
    try:
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        success = KnowledgeService.delete_source(db, source_id, user.id)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Source not found",
            )

        return {"message": "Source deleted successfully"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Delete source error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Delete failed",
        )


# ============================================================================
# FILE INGESTION
# ============================================================================


def validate_file_content(contents: bytes, filename: str) -> None:
    """Validate file content and signatures based on extension to prevent disguised uploads."""
    if not contents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File is empty",
        )
        
    ext = Path(filename).suffix.lower()
    
    if ext == ".pdf":
        # PDF files must start with %PDF
        if not contents.startswith(b"%PDF"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid PDF file content signature",
            )
    elif ext == ".docx":
        # DOCX files are zip packages and must start with PK\x03\x04
        if not contents.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Word document content signature",
            )
    elif ext in (".txt", ".md"):
        # Text/Markdown files must be valid UTF-8 and contain no null bytes
        try:
            decoded = contents.decode("utf-8")
            if "\x00" in decoded:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Text file contains binary null characters",
                )
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid UTF-8 text file content",
            )


def _read_docx(path: Path) -> str:
    """Put a blank line between Word paragraphs for the text splitter."""
    try:
        with path.open("rb") as file:
            document = Document(file)
        paragraphs = (paragraph.text for paragraph in document.paragraphs)
        return "\n\n".join(text for text in paragraphs if text.strip())
    except (BadZipFile, KeyError, ValueError, XMLSyntaxError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Word document",
        ) from exc


@router.post(
    "/upload",
    response_model=IngestionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and ingest file",
    description="Upload PDF, DOCX, text, or Markdown file for ingestion",
)
async def upload_file(
    file: UploadFile,
    chunk_size: int = Query(512, ge=128, le=4096),
    chunk_overlap: int = Query(0, ge=0, le=1024),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = BackgroundTasks(),
):
    """
    Upload a file for ingestion into knowledge base.

    **Form Data:**
    - file: PDF, DOCX, TXT, or Markdown file

    **Query Parameters:**
    - chunk_size: Size of text chunks (default 512)
    - chunk_overlap: Overlap between chunks (default 0)
    - token: JWT access token

    **Returns:**
    - source_id: UUID of created source
    - file_name: Name of uploaded file
    - chunks_created: Number of chunks created
    - embeddings_created: Number of embeddings generated
    - status: "complete" or "error"
    """

    try:
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        # Validate file
        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No file provided",
            )

        if chunk_overlap > chunk_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="chunk_overlap must be <= chunk_size",
            )

        # Sanitize filename to prevent path traversal
        safe_filename = os.path.basename(file.filename)
        safe_filename = safe_filename.replace("..", "").replace("/", "").replace("\\", "")
        if not safe_filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid filename",
            )

        # Check file extension
        file_ext = Path(safe_filename).suffix.lower()
        allowed_exts = [f".{ext}" for ext in settings.ALLOWED_EXTENSIONS]

        if file_ext not in allowed_exts:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File type not allowed. Allowed: {', '.join(allowed_exts)}",
            )

        # Save uploaded file temporarily
        upload_dir = Path(settings.UPLOAD_DIR)
        upload_dir.mkdir(parents=True, exist_ok=True)

        temp_path = upload_dir / f"{user.id}_{safe_filename}"

        try:
            # Write file
            contents = await file.read()
            if len(contents) > settings.MAX_FILE_SIZE:
                raise HTTPException(
                    status_code=status.HTTP_413_PAYLOAD_TOO_LARGE,
                    detail=f"File too large (max {settings.MAX_FILE_SIZE} bytes)",
                )

            # Validate actual content signatures/magic bytes
            validate_file_content(contents, safe_filename)

            with open(temp_path, "wb") as f:
                f.write(contents)

            logger.info(f"File uploaded: {temp_path}")

            # Ingest based on file type
            chunk_config = ChunkingConfig(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                strategy="recursive",
            )

            if file_ext == ".pdf":
                source, chunks, embeddings = RAGIngestionService.ingest_pdf(
                    db,
                    user.id,
                    str(temp_path),
                    safe_filename,
                    chunk_config,
                )
            else:
                if file_ext == ".docx":
                    text = _read_docx(temp_path)
                    source_type = "document"
                else:
                    with open(temp_path, "r", encoding="utf-8") as f:
                        text = f.read()
                    source_type = "markdown" if file_ext == ".md" else "text"

                source, chunks, embeddings = RAGIngestionService.ingest_text_content(
                    db,
                    user.id,
                    text,
                    safe_filename,
                    source_type=source_type,
                    chunk_config=chunk_config,
                )

            logger.info(f"Ingestion complete: {len(chunks)} chunks, {len(embeddings)} embeddings")

            return IngestionResponse(
                source_id=source.id,
                file_name=safe_filename,
                chunks_created=len(chunks),
                embeddings_created=len(embeddings),
                status="complete",
            )

        finally:
            # Clean up temp file
            if temp_path.exists():
                temp_path.unlink()

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Upload/ingestion error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Upload failed",
        )


# ============================================================================
# KNOWLEDGE GRAPH
# ============================================================================


@router.get(
    "/graph",
    response_model=GraphDataResponse,
    summary="Get knowledge graph",
    description="Retrieve entities and relationships for visualization",
)
def get_graph(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get knowledge graph data (entities and relationships).

    For Phase 1: Returns empty graph (Neo4j integration in Phase 2)

    **Query Parameters:**
    - token: JWT access token

    **Returns:**
    - entities: List of graph entities
    - relationships: List of relationships
    """
    try:
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        entities = db.query(GraphEntity).filter(GraphEntity.user_id == user.id).all()
        relationships = db.query(GraphRelationship).filter(
            GraphRelationship.user_id == user.id
        ).all()

        return GraphDataResponse(
            entities=[GraphEntityResponse.model_validate(e) for e in entities],
            relationships=[GraphRelationshipResponse.model_validate(r) for r in relationships],
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Get graph error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch graph",
        )


# ============================================================================
# KNOWLEDGE STATISTICS
# ============================================================================


@router.get(
    "/stats",
    summary="Knowledge base statistics",
    description="Get overview of ingested knowledge",
)
def get_stats(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get statistics about user's knowledge base.

    **Query Parameters:**
    - token: JWT access token

    **Returns:**
    - total_files: Number of sources
    - total_chunks: Total chunks
    - by_type: Breakdown by source type
    """
    try:
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        from app.services.rag_ingestion import RAGIngestionService

        stats = RAGIngestionService.get_ingestion_stats(db, user.id)
        return stats

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Get stats error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch stats",
        )
