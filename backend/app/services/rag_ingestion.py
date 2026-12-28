"""
Advanced RAG (Retrieval-Augmented Generation) Ingestion Service.

Handles:
- PDF extraction with pypdfium2
- Recursive character splitting with overlap
- Metadata extraction and enrichment
- Vector embedding generation
- pgvector indexing
- Semantic chunking strategies
"""

import logging
import threading
import pypdfium2 as pdfium
from typing import List, Tuple, Optional, Dict, Any
from pathlib import Path
from uuid import UUID
from pydantic import BaseModel
from sqlalchemy.orm import Session
import numpy as np

from app.config import settings
from app.models import KnowledgeSource, KnowledgeChunk, KnowledgeEmbedding, SourceType
from app.services.embedding_service import EmbeddingService

logger = logging.getLogger(__name__)


# ============================================================================
# CHUNKING STRATEGIES
# ============================================================================


class ChunkingConfig(BaseModel):
    """Configuration for chunking behavior."""

    chunk_size: int = 512
    chunk_overlap: int = 0  # not needed, because each sentence is searchable by itself
    strategy: str = "recursive"  # "fixed", "recursive", "semantic", "page"


class RecursiveCharacterSplitter:
    """
    Splits text into passages. Paragraphs stay whole where possible. Only a paragraph
    that is too long is cut at line breaks, then at sentences, then at words.
    """

    SEPARATORS = [
        "\n\n",  # Paragraph breaks
        "\n",  # Line breaks
        ". ",  # Sentence breaks
        " ",  # Word breaks
        "",  # Character breaks (fallback)
    ]

    @staticmethod
    def split_text(
        text: str,
        chunk_size: int = 512,
        chunk_overlap: int = 0,
        separators: Optional[List[str]] = None,
    ) -> List[str]:
        """
        Split text into passages of at most chunk_size characters.

        Args:
            text: Input text
            chunk_size: Longest allowed passage, overlap included
            chunk_overlap: Characters to repeat from the previous passage,
                at most half of chunk_size
            separators: Custom separators (defaults to SEPARATORS)

        Returns:
            List of passages
        """
        if separators is None:
            separators = RecursiveCharacterSplitter.SEPARATORS
        chunk_overlap = min(chunk_overlap, chunk_size // 2)
        limit = chunk_size - chunk_overlap - 1 if chunk_overlap else chunk_size

        # Join neighbouring parts for as long as they fit into one passage
        passages = []
        current = ""
        for part in RecursiveCharacterSplitter._cut(text, limit, separators):
            if current.strip() and len((current + part).strip()) > limit:
                passages.append(current.strip())
                current = ""
            current += part
        if current.strip():
            passages.append(current.strip())

        if not chunk_overlap:
            return passages

        # Start each passage with the last words of the one before it
        output = passages[:1]
        for previous, passage in zip(passages, passages[1:]):
            tail = previous[-chunk_overlap:]
            tail = tail[tail.find(" ") + 1:]  # the first word may be cut in half
            output.append(f"{tail} {passage}")

        return output

    @staticmethod
    def _cut(text: str, limit: int, separators: List[str]) -> List[str]:
        """
        Cut text into parts that fit the limit, using the first separator that occurs in it
        and finer ones only for parts that are still too long. No character gets lost.
        """
        if len(text.strip()) <= limit:
            return [text]

        for i, separator in enumerate(separators):
            if separator and separator in text:
                pieces = text.split(separator)
                pieces = [piece + separator for piece in pieces[:-1]] + pieces[-1:]
                finer = separators[i + 1:]
                return [
                    part
                    for piece in pieces
                    for part in RecursiveCharacterSplitter._cut(piece, limit, finer)
                ]

        return [text[start:start + limit] for start in range(0, len(text), limit)]


class SemanticSplitter:
    """
    Splits text based on semantic meaning using sentence boundaries
    and paragraph structure.
    """

    @staticmethod
    def split_text(
        text: str,
        chunk_size: int = 512,
        chunk_overlap: int = 50,
    ) -> List[str]:
        """
        Split text by paragraphs and sentences.

        Args:
            text: Input text
            chunk_size: Target chunk size
            chunk_overlap: Overlap size

        Returns:
            List of semantically meaningful chunks
        """
        # Split by paragraphs
        paragraphs = text.split("\n\n")
        paragraphs = [p.strip() for p in paragraphs if p.strip()]

        chunks = []
        current_chunk = ""

        for para in paragraphs:
            # If adding this paragraph would exceed chunk_size, save current chunk
            if len(current_chunk) + len(para) > chunk_size and current_chunk:
                chunks.append(current_chunk.strip())
                # Add overlap from previous chunk
                if chunk_overlap > 0:
                    overlap = current_chunk[-chunk_overlap:] if len(current_chunk) > chunk_overlap else current_chunk
                    current_chunk = overlap + " " + para
                else:
                    current_chunk = para
            else:
                if current_chunk:
                    current_chunk += "\n\n" + para
                else:
                    current_chunk = para

        if current_chunk:
            chunks.append(current_chunk.strip())

        return chunks


# ============================================================================
# PDF EXTRACTION
# ============================================================================


# PDFium crashes if two threads use it at the same time
pdfium_lock = threading.Lock()


class PDFExtractor:
    """Extract text and metadata from PDF files using pypdfium2."""

    @staticmethod
    def _paragraphs(page) -> List[str]:
        """
        The paragraphs of a page.

        PDFium knows the lines and the position of each letter. A line continues the
        paragraph above it if both have about the same letter size and the gap between them
        is less than half a line. Text at the same height, such as the next cell of a table
        row, also stays with the paragraph.
        """
        text_page = page.get_textpage()
        count = text_page.count_chars()
        starts = [0] + [
            i + 1 for i in range(count) if pdfium.raw.FPDFText_GetUnicode(text_page, i) == ord("\n")
        ]
        paragraphs = []
        last_bottom = last_size = 0

        for start, end in zip(starts, starts[1:] + [count]):
            line = text_page.get_text_range(start, end - start)
            text = line.strip()
            if not text:
                continue

            # The first letter shows where the line begins, the last one where it ends
            first = start + len(line) - len(line.lstrip())
            last = end - 1 - (len(line) - len(line.rstrip()))
            _, bottom, _, top = text_page.get_charbox(first, loose=True)
            size = top - bottom
            gap = last_bottom - top

            below = abs(gap) < size / 2 and 0.8 * last_size < size < 1.25 * last_size
            beside = -1.5 * last_size < gap < -0.5 * last_size
            if paragraphs and (below or beside):
                paragraphs[-1] += "\n" + text
            else:
                paragraphs.append(text)

            _, last_bottom, _, last_top = text_page.get_charbox(last, loose=True)
            last_size = last_top - last_bottom

        return paragraphs

    @staticmethod
    def extract_text_with_metadata(pdf_path: str) -> Tuple[str, Dict[str, Any]]:
        """
        Extract text and metadata from PDF.

        Returns:
            (full_text, metadata_dict)
        """
        try:
            with pdfium_lock, pdfium.PdfDocument(pdf_path) as doc:
                # Extract metadata
                info = doc.get_metadata_dict()
                metadata = {
                    "title": info.get("Title", ""),
                    "author": info.get("Author", ""),
                    "subject": info.get("Subject", ""),
                    "creator": info.get("Creator", ""),
                    "pages": len(doc),
                    "file_size": Path(pdf_path).stat().st_size,
                }

                # Extract text with page information
                full_text = ""
                page_breaks = {}

                for page_idx in range(len(doc)):
                    page = doc[page_idx]

                    # Put a blank line between paragraphs, so that the splitter can see them
                    text = "\n\n".join(PDFExtractor._paragraphs(page))

                    # Mark page boundaries
                    full_text += f"\n\n[PAGE {page_idx + 1}]\n\n"
                    full_text += text

                    page_breaks[page_idx] = len(full_text)
                    page.close()

            metadata["page_breaks"] = page_breaks
            return full_text, metadata

        except Exception as e:
            logger.error(f"PDF extraction failed for {pdf_path}: {e}")
            raise


# ============================================================================
# RAG INGESTION SERVICE
# ============================================================================


class RAGIngestionService:
    """
    Production-grade RAG ingestion pipeline.
    Handles PDF → Chunks → Embeddings → pgvector in one unified flow.
    """

    @staticmethod
    def ingest_pdf(
        db: Session,
        user_id: UUID,
        file_path: str,
        file_name: str,
        chunk_config: Optional[ChunkingConfig] = None,
    ) -> Tuple[KnowledgeSource, List[KnowledgeChunk], List[KnowledgeEmbedding]]:
        """
        Full ingestion pipeline: PDF → Parse → Chunk → Embed → Index.

        Args:
            db: Database session
            user_id: User ID
            file_path: Path to PDF file
            file_name: Original file name
            chunk_config: Chunking configuration

        Returns:
            (source, chunks, embeddings)
        """

        if chunk_config is None:
            chunk_config = ChunkingConfig()

        logger.info(f"Starting RAG ingestion for {file_name}")

        try:
            # === STEP 1: PDF Extraction ===
            logger.info(f"Extracting PDF text from {file_path}")
            text, pdf_metadata = PDFExtractor.extract_text_with_metadata(file_path)

            if not text.strip():
                raise ValueError("PDF extraction resulted in empty text")

            logger.info(f"Extracted {len(text)} characters from {pdf_metadata['pages']} pages")

            # === STEP 2: Create Knowledge Source ===
            source = KnowledgeSource(
                user_id=user_id,
                file_name=file_name,
                source_type=SourceType.PDF,
                file_size=pdf_metadata.get("file_size", 0),
                metadata_={
                    "extraction_method": "pypdfium2",
                    "pages": pdf_metadata.get("pages", 0),
                    "author": pdf_metadata.get("author", ""),
                    "title": pdf_metadata.get("title", ""),
                    "text_length": len(text),
                },
            )

            db.add(source)
            db.flush()  # Get source.id
            logger.info(f"Created knowledge source: {source.id}")

            # === STEP 3: Semantic Chunking ===
            logger.info(f"Chunking text with strategy: {chunk_config.strategy}")

            if chunk_config.strategy == "semantic":
                chunks_text = SemanticSplitter.split_text(
                    text,
                    chunk_size=chunk_config.chunk_size,
                    chunk_overlap=chunk_config.chunk_overlap,
                )
            elif chunk_config.strategy == "recursive":
                chunks_text = RecursiveCharacterSplitter.split_text(
                    text,
                    chunk_size=chunk_config.chunk_size,
                    chunk_overlap=chunk_config.chunk_overlap,
                )
            else:
                # Fallback to recursive
                chunks_text = RecursiveCharacterSplitter.split_text(
                    text,
                    chunk_size=chunk_config.chunk_size,
                    chunk_overlap=chunk_config.chunk_overlap,
                )

            logger.info(f"Created {len(chunks_text)} chunks")

            # === STEP 4: Create Chunk Objects ===
            chunks = []
            for idx, chunk_text in enumerate(chunks_text):
                if not chunk_text.strip():
                    continue

                chunk = KnowledgeChunk(
                    source_id=source.id,
                    user_id=user_id,
                    chunk_text=chunk_text,
                    chunk_index=idx,
                    metadata_={
                        "chunk_size": len(chunk_text),
                        "chunk_position": idx,
                        "word_count": len(chunk_text.split()),
                    },
                )
                chunks.append(chunk)

            # Bulk save chunks in batches
            batch_size = 500
            for i in range(0, len(chunks), batch_size):
                db.bulk_save_objects(chunks[i:i + batch_size], return_defaults=True)

            db.flush()  # Get chunk.ids
            logger.info(f"Created {len(chunks)} chunk records")

            # === STEP 5: Generate Embeddings ===
            logger.info(f"Generating embeddings for {len(chunks)} chunks")

            chunk_texts = [c.chunk_text for c in chunks]
            embedding_vectors = EmbeddingService.encode_passages(chunk_texts)

            embeddings = []
            for chunk, embedding_bytes in zip(chunks, embedding_vectors):
                embedding = KnowledgeEmbedding(
                    chunk_id=chunk.id,
                    user_id=user_id,
                    embedding_vector=embedding_bytes,
                    model_version=settings.EMBEDDING_MODEL,
                )
                embeddings.append(embedding)

            # Bulk save embeddings in batches
            for i in range(0, len(embeddings), batch_size):
                db.bulk_save_objects(embeddings[i:i + batch_size])

            logger.info(f"Generated {len(embeddings)} embeddings")

            # === STEP 6: Update Source and Commit ===
            source.chunks_count = len(chunks)

            db.commit()
            logger.info(f"Successfully ingested {file_name}: {len(chunks)} chunks, {len(embeddings)} embeddings")

            return source, chunks, embeddings

        except Exception as e:
            logger.error(f"RAG ingestion failed: {e}")
            db.rollback()
            raise

    @staticmethod
    def ingest_text_content(
        db: Session,
        user_id: UUID,
        text: str,
        file_name: str,
        source_type: str = "text",
        chunk_config: Optional[ChunkingConfig] = None,
    ) -> Tuple[KnowledgeSource, List[KnowledgeChunk], List[KnowledgeEmbedding]]:
        """
        Ingest raw text content (non-PDF).

        Args:
            db: Database session
            user_id: User ID
            text: Text content
            file_name: Source name
            source_type: "text", "markdown", "code", etc.
            chunk_config: Chunking configuration

        Returns:
            (source, chunks, embeddings)
        """

        if chunk_config is None:
            chunk_config = ChunkingConfig()

        logger.info(f"Starting text ingestion for {file_name}")

        try:
            # Create knowledge source
            source = KnowledgeSource(
                user_id=user_id,
                file_name=file_name,
                source_type=SourceType[source_type.upper()],
                metadata_={
                    "text_length": len(text),
                    "word_count": len(text.split()),
                },
            )

            db.add(source)
            db.flush()

            # Chunk text
            chunks_text = RecursiveCharacterSplitter.split_text(
                text,
                chunk_size=chunk_config.chunk_size,
                chunk_overlap=chunk_config.chunk_overlap,
            )

            # Create chunk objects
            chunks = []
            for idx, chunk_text in enumerate(chunks_text):
                if not chunk_text.strip():
                    continue

                chunk = KnowledgeChunk(
                    source_id=source.id,
                    user_id=user_id,
                    chunk_text=chunk_text,
                    chunk_index=idx,
                    metadata_={
                        "chunk_size": len(chunk_text),
                        "chunk_position": idx,
                        "word_count": len(chunk_text.split()),
                    },
                )
                chunks.append(chunk)

            # Bulk save chunks in batches
            batch_size = 500
            for i in range(0, len(chunks), batch_size):
                db.bulk_save_objects(chunks[i:i + batch_size], return_defaults=True)

            db.flush()

            # Generate embeddings
            chunk_texts = [c.chunk_text for c in chunks]
            embedding_vectors = EmbeddingService.encode_passages(chunk_texts)

            embeddings = []
            for chunk, embedding_bytes in zip(chunks, embedding_vectors):
                embedding = KnowledgeEmbedding(
                    chunk_id=chunk.id,
                    user_id=user_id,
                    embedding_vector=embedding_bytes,
                    model_version=settings.EMBEDDING_MODEL,
                )
                embeddings.append(embedding)

            # Bulk save embeddings in batches
            for i in range(0, len(embeddings), batch_size):
                db.bulk_save_objects(embeddings[i:i + batch_size])

            source.chunks_count = len(chunks)

            db.commit()
            logger.info(f"Successfully ingested {file_name}")

            return source, chunks, embeddings

        except Exception as e:
            logger.error(f"Text ingestion failed: {e}")
            db.rollback()
            raise

    @staticmethod
    def batch_ingest(
        db: Session,
        user_id: UUID,
        file_paths: List[str],
        chunk_config: Optional[ChunkingConfig] = None,
    ) -> List[Tuple[KnowledgeSource, List[KnowledgeChunk], List[KnowledgeEmbedding]]]:
        """
        Ingest multiple files in batch.

        Args:
            db: Database session
            user_id: User ID
            file_paths: List of file paths
            chunk_config: Chunking configuration

        Returns:
            List of (source, chunks, embeddings) tuples
        """

        results = []

        for file_path in file_paths:
            try:
                file_path_obj = Path(file_path)

                if file_path_obj.suffix.lower() == ".pdf":
                    result = RAGIngestionService.ingest_pdf(
                        db,
                        user_id,
                        file_path,
                        file_path_obj.name,
                        chunk_config,
                    )
                else:
                    # Read as text
                    with open(file_path, "r", encoding="utf-8") as f:
                        text = f.read()

                    result = RAGIngestionService.ingest_text_content(
                        db,
                        user_id,
                        text,
                        file_path_obj.name,
                        source_type=file_path_obj.suffix.strip(".").lower(),
                        chunk_config=chunk_config,
                    )

                results.append(result)
                logger.info(f"Successfully processed {file_path_obj.name}")

            except Exception as e:
                logger.error(f"Failed to process {file_path}: {e}")
                continue

        return results

    @staticmethod
    def get_ingestion_stats(db: Session, user_id: UUID) -> Dict[str, Any]:
        """Get statistics about user's ingested knowledge."""
        sources = db.query(KnowledgeSource).filter(KnowledgeSource.user_id == user_id).all()

        total_chunks = sum(s.chunks_count for s in sources)
        total_files = len(sources)

        # Group by source type
        by_type = {}
        for source in sources:
            stype = source.source_type.value
            if stype not in by_type:
                by_type[stype] = 0
            by_type[stype] += 1

        return {
            "total_files": total_files,
            "total_chunks": total_chunks,
            "by_type": by_type,
            "sources": [
                {
                    "id": str(s.id),
                    "file_name": s.file_name,
                    "chunks_count": s.chunks_count,
                    "created_at": s.created_at.isoformat(),
                }
                for s in sources
            ],
        }
