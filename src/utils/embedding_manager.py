"""
Track A: Semantic Embeddings Manager

Singleton manager for sentence-transformers model with caching.
Provides semantic similarity computation to replace token-based Jaccard.

Usage:
    from src.utils.embedding_manager import EmbeddingManager

    # Get singleton instance
    mgr = EmbeddingManager.get_instance()

    # Check availability
    if mgr.is_available():
        similarity = mgr.compute_similarity("cargo boxes", "moving services")
        # Returns 0.0-1.0 cosine similarity

    # Batch encoding
    embeddings = mgr.encode(["keyword1", "keyword2", "keyword3"])

    # Clear cache between sessions
    mgr.clear_cache()
"""

import threading
import logging
from typing import Optional, List, Dict
import numpy as np

logger = logging.getLogger(__name__)


class EmbeddingManager:
    """
    Thread-safe singleton for sentence-transformers model.

    Design:
    - Loads model once on first access (lazy initialization)
    - Caches embeddings per text to avoid redundant encoding
    - Gracefully degrades if model fails to load
    - Thread-safe singleton pattern
    """

    _instance: Optional['EmbeddingManager'] = None
    _lock = threading.Lock()

    def __init__(self):
        """Private constructor - use get_instance() instead."""
        self._model: Optional[object] = None  # SentenceTransformer model
        self._embedding_cache: Dict[str, np.ndarray] = {}
        self._model_loaded = False
        self._load_failed = False

    @classmethod
    def get_instance(cls) -> 'EmbeddingManager':
        """
        Get or create the singleton instance.

        Returns:
            EmbeddingManager singleton instance
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
                    cls._instance._initialize_model()
        return cls._instance

    def _initialize_model(self):
        """
        Lazy-load the sentence-transformer model.

        Uses: paraphrase-multilingual-MiniLM-L12-v2
        - Optimized for: 50+ languages (English, Farsi, Arabic, Kurdish, etc.)
        - Size: ~120MB
        - Dimensions: 384
        - Max sequence: 128 tokens

        Gracefully fails if model can't load.
        """
        if self._model_loaded or self._load_failed:
            return

        try:
            from sentence_transformers import SentenceTransformer

            logger.info("[EMBEDDINGS] Loading multilingual model (paraphrase-multilingual-MiniLM-L12-v2)...")
            self._model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
            self._model_loaded = True
            logger.info("[EMBEDDINGS] Model loaded successfully")

        except ImportError:
            logger.warning(
                "[EMBEDDINGS] sentence-transformers not installed. "
                "Falling back to Jaccard matching. "
                "Install with: pip install sentence-transformers"
            )
            self._load_failed = True
            self._model = None

        except Exception as e:
            logger.error(f"[EMBEDDINGS] Failed to load model: {e}. Falling back to Jaccard.")
            self._load_failed = True
            self._model = None

    def is_available(self) -> bool:
        """
        Check if embeddings are available.

        Returns:
            True if model loaded successfully, False otherwise
        """
        return self._model_loaded and self._model is not None

    def encode(self, texts: List[str], normalize_embeddings: bool = True) -> Optional[List[np.ndarray]]:
        """
        Encode texts to embeddings.

        Args:
            texts: List of strings to encode
            normalize_embeddings: Normalize to unit vectors (for cosine similarity)

        Returns:
            List of embeddings (384-dim vectors) or None if model unavailable
        """
        if not self.is_available():
            return None

        if not texts:
            return []

        try:
            # Check cache first
            uncached_texts = []
            uncached_indices = []
            results = [None] * len(texts)

            for i, text in enumerate(texts):
                if text in self._embedding_cache:
                    results[i] = self._embedding_cache[text]
                else:
                    uncached_texts.append(text)
                    uncached_indices.append(i)

            # Encode uncached texts
            if uncached_texts:
                embeddings = self._model.encode(
                    uncached_texts,
                    normalize_embeddings=normalize_embeddings,
                    show_progress_bar=False
                )

                # Cache and populate results
                for i, (text, embedding) in enumerate(zip(uncached_texts, embeddings)):
                    self._embedding_cache[text] = embedding
                    results[uncached_indices[i]] = embedding

            return results

        except Exception as e:
            logger.error(f"[EMBEDDINGS] Encoding failed: {e}")
            return None

    def compute_similarity(self, text1: str, text2: str) -> Optional[float]:
        """
        Compute cosine similarity between two texts.

        Args:
            text1: First text
            text2: Second text

        Returns:
            Cosine similarity (0.0-1.0) or None if model unavailable
        """
        if not self.is_available():
            return None

        try:
            embeddings = self.encode([text1, text2])
            if embeddings is None or len(embeddings) != 2:
                return None

            # Cosine similarity (dot product of normalized vectors)
            similarity = float(np.dot(embeddings[0], embeddings[1]))

            # Clamp to [0, 1] range (float precision can cause slight overflow)
            return max(0.0, min(1.0, similarity))

        except Exception as e:
            logger.error(f"[EMBEDDINGS] Similarity computation failed: {e}")
            return None

    def clear_cache(self):
        """
        Clear embedding cache.

        Call this between sessions to free memory.
        """
        self._embedding_cache.clear()
        logger.info(f"[EMBEDDINGS] Cache cleared")

    def get_cache_size(self) -> int:
        """Get number of cached embeddings."""
        return len(self._embedding_cache)
