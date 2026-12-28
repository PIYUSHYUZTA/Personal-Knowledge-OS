"""
Embedding service: generate embeddings using sentence-transformers.
Handles vector generation for semantic search.
"""

from typing import List
import numpy as np
import logging
import os
import re
import asyncio

os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
os.environ['TF_ENABLE_ONEDNN_OPTS'] = '0'

from app.config import settings
from app.core.circuit_breaker import get_circuit_breaker, CircuitBreakerError

logger = logging.getLogger(__name__)

# Circuit breaker for embedding model: trip if model loading or encoding fails
_embedding_breaker = get_circuit_breaker(
    name="embedding-model",
    failure_threshold=3,
    recovery_timeout=30.0,
    slow_call_threshold=10.0,
    max_concurrent_requests=2,
)

# A sentence ends at a full stop, question mark or exclamation mark, or at a blank line
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n\s*\n")

_SentenceTransformer = None

def _get_sentence_transformer():
    """Lazy import of sentence_transformers to speed up startup."""
    global _SentenceTransformer
    if _SentenceTransformer is None:
        try:
            from sentence_transformers import SentenceTransformer as ST
            _SentenceTransformer = ST
        except ImportError:
            raise ImportError("sentence-transformers not installed. Run: pip install sentence-transformers")
    return _SentenceTransformer

class EmbeddingService:
    """Generates and manages embeddings for semantic search."""

    _model = None

    @classmethod
    def load_model(cls):
        """Lazy load embedding model."""
        if cls._model is None:
            logger.info(f"Loading embedding model: {settings.EMBEDDING_MODEL}")
            ST = _get_sentence_transformer()
            cls._model = ST(settings.EMBEDDING_MODEL)
            logger.info("Embedding model loaded successfully")
        return cls._model

    @classmethod
    def encode(cls, texts: List[str]) -> np.ndarray:
        """
        Encode texts into embeddings, protected by circuit breaker.

        Args:
            texts: List of text strings to encode

        Returns:
            numpy array of shape (len(texts), embedding_dimension)
        """
        def _do_encode():
            model = cls.load_model()
            return model.encode(texts, convert_to_numpy=True)

        try:
            return _embedding_breaker.sync_call(_do_encode)
        except CircuitBreakerError as e:
            logger.error(f"Embedding circuit breaker open: {e}")
            # Return zero embeddings as safe fallback (search will return no results)
            dim = settings.EMBEDDING_DIMENSION
            return np.zeros((len(texts), dim), dtype=np.float32)
        except Exception as e:
            logger.error(f"Embedding encode error: {e}")
            dim = settings.EMBEDDING_DIMENSION
            return np.zeros((len(texts), dim), dtype=np.float32)

    @classmethod
    def encode_single(cls, text: str) -> np.ndarray:
        """Encode a single text string."""
        return cls.encode([text])[0]

    @staticmethod
    def split_sentences(passage: str) -> List[str]:
        """Split a passage into sentences, leaving out scraps such as a page number."""
        sentences = (sentence.strip() for sentence in _SENTENCE_END.split(passage))
        return [sentence for sentence in sentences if len(sentence) > 12]

    @classmethod
    def encode_passages(cls, passages: List[str], batch_size: int = 64) -> List[bytes]:
        """
        Encode passages for storage.

        The vector of a passage is an average of everything in it, so a single fitting
        sentence hardly shows. That is why each sentence gets a vector of its own as well.

        Returns:
            For each passage its own vector followed by those of its sentences, as bytes
        """
        stored = []
        # Small batches, because the circuit breaker counts a call over 10 seconds as a failure
        for start in range(0, len(passages), batch_size):
            groups = [
                [passage] + cls.split_sentences(passage)
                for passage in passages[start:start + batch_size]
            ]
            vectors = cls.encode([text for group in groups for text in group])
            for group in groups:
                stored.append(vectors[:len(group)].astype("float32").tobytes())
                vectors = vectors[len(group):]
        return stored

    @classmethod
    def best_similarity(cls, question: np.ndarray, stored: bytes) -> float:
        """Similarity between a question and a stored passage or its most similar sentence."""
        vectors = np.frombuffer(stored, dtype=np.float32).reshape(-1, len(question))
        return max(cls.cosine_similarity(question, vector) for vector in vectors)

    @classmethod
    def cosine_similarity(cls, embedding1: np.ndarray, embedding2: np.ndarray) -> float:
        """
        Compute cosine similarity between two embeddings.

        Returns:
            float between -1 and 1, where 1 means identical
        """
        norm1 = np.linalg.norm(embedding1)
        norm2 = np.linalg.norm(embedding2)

        if norm1 == 0 or norm2 == 0:
            return 0.0

        return float(np.dot(embedding1, embedding2) / (norm1 * norm2))

    @classmethod
    def get_dimension(cls) -> int:
        """Get embedding dimension."""
        return settings.EMBEDDING_DIMENSION
