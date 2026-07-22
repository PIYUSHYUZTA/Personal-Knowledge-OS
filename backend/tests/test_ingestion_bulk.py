import pytest
import numpy as np
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import text

from app.database.connection import SessionLocal
from app.models import User, KnowledgeSource, KnowledgeChunk, KnowledgeEmbedding, SourceType
from app.services.rag_ingestion import RAGIngestionService, ChunkingConfig
from app.services.web_ingestion_bridge import WebIngestionBridge
from app.services.ingestion_service import IngestionService

# Mock EmbeddingService.encode to avoid running/downloading the real ML model
@pytest.fixture(autouse=True)
def mock_embedding_encode():
    with patch("app.services.embedding_service.EmbeddingService.encode") as mock:
        def encode_mock(texts):
            # return mock 384-dimensional vectors for each text chunk
            return np.random.rand(len(texts), 384).astype(np.float32)
        mock.side_effect = encode_mock
        yield mock

@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

@pytest.fixture
def test_user(db):
    # Get or create a test user
    user = db.query(User).filter(User.email == "bulk_test@example.com").first()
    if not user:
        user = User(
            id=str(uuid4()),
            email="bulk_test@example.com",
            username="bulk_tester",
            password_hash="$argon2id$v=19$m=65536,t=3,p=4$abc$xyz",
            full_name="Bulk Tester"
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user

def test_rag_ingestion_bulk(db, test_user):
    """
    Test that RAGIngestionService.ingest_text correctly performs bulk inserts.
    We ingest a very large text to ensure it creates > 500 chunks,
    which will test the batching/chunking boundary of 500.
    """
    # Create a dummy large text (about 350,000 characters)
    # Using chunk_size of 512, this will yield ~700 chunks
    large_text = "FastAPI is a modern web framework. " * 10000
    
    file_name = "test_bulk_rag.txt"
    chunk_config = ChunkingConfig(chunk_size=512, chunk_overlap=50)
    
    # Ingest the text
    source, chunks, embeddings = RAGIngestionService.ingest_text_content(
        db=db,
        user_id=test_user.id,
        text=large_text,
        file_name=file_name,
        source_type="text",
        chunk_config=chunk_config,
    )
    
    # Assertions
    assert source.id is not None
    assert len(chunks) > 500
    assert len(embeddings) == len(chunks)
    assert source.chunks_count == len(chunks)
    
    # Verify records exist in DB and relations are correct
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).first()
    assert db_source is not None
    assert db_source.chunks_count == len(chunks)
    
    db_chunks = db.query(KnowledgeChunk).filter(KnowledgeChunk.source_id == source.id).all()
    assert len(db_chunks) == len(chunks)
    
    # Check that chunk primary keys got populated in bulk save
    for chunk in db_chunks:
        assert chunk.id is not None
        assert chunk.user_id == test_user.id
        
    # Check that embeddings were saved with correct chunk foreign key
    chunk_ids = {c.id for c in db_chunks}
    db_embeddings = db.query(KnowledgeEmbedding).filter(KnowledgeEmbedding.user_id == test_user.id).all()
    
    # Filter embeddings for our source
    source_embeddings = [e for e in db_embeddings if e.chunk_id in chunk_ids]
    assert len(source_embeddings) == len(chunks)
    for embedding in source_embeddings:
        assert embedding.id is not None
        assert len(embedding.embedding_vector) > 0

def test_ingestion_service_bulk(db, test_user):
    """
    Test that IngestionService.ingest_text batching works.
    """
    text_content = "This is ingestion service bulk write test. " * 600 # creates > 500 chunks
    file_name = "test_bulk_service.txt"
    
    source, chunks, embeddings = IngestionService.ingest_text(
        db=db,
        user_id=test_user.id,
        text=text_content,
        file_name=file_name,
        chunk_size=50,
        chunk_overlap=5
    )
    
    assert source.id is not None
    assert len(chunks) > 500
    assert len(embeddings) == len(chunks)
    
    # Verify in db
    db_chunks = db.query(KnowledgeChunk).filter(KnowledgeChunk.source_id == source.id).all()
    assert len(db_chunks) == len(chunks)

@pytest.mark.asyncio
async def test_web_ingestion_bridge_bulk(db, test_user):
    """
    Test that WebIngestionBridge.ingest_web_content batching works.
    """
    from app.models import WebContent, VerificationStatus
    
    # Create WebContent object
    web_content = WebContent(
        user_id=test_user.id,
        source_url=f"https://example.com/bulk-web-test-{uuid4()}",
        content_hash=f"mock_hash_bulk_{uuid4().hex}",
        title="Bulk Web Ingestion Test",
        domain="example.com",
        content_text="Web scraping data. " * 1200, # creates > 500 chunks
        verification_status=VerificationStatus.VERIFIED,
        code_blocks_json=[
            {"code": "print('hello bulk')", "language": "python", "valid": True, "index": 0}
        ],
        metadata_={}
    )
    db.add(web_content)
    db.commit()
    db.refresh(web_content)
    
    chunk_config = ChunkingConfig(chunk_size=50, chunk_overlap=5)
    
    source, chunks, embeddings = await WebIngestionBridge.ingest_web_content(
        db=db,
        web_content=web_content,
        chunk_config=chunk_config,
        extract_entities=False
    )
    
    assert source.id is not None
    assert len(chunks) > 500
    assert len(embeddings) == len(chunks)
    
    # Verify in db
    db_chunks = db.query(KnowledgeChunk).filter(KnowledgeChunk.source_id == source.id).all()
    assert len(db_chunks) == len(chunks)
