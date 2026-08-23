"""Embedder — builds sentence-transformer embeddings and FAISS index.

Uses all-MiniLM-L6-v2 (free, local) to embed document chunks and
stores the index to data/processed/ for reuse.
"""

from __future__ import annotations

import os
import json
import sqlite3
from typing import List, Optional

import numpy as np

# Lazy imports to avoid slow startup when not needed
_model = None


def _get_model():
    """Lazy-load the sentence-transformer model."""
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer('all-MiniLM-L6-v2')
    return _model


def embed_texts(texts: List[str]) -> np.ndarray:
    """Embed a list of texts using all-MiniLM-L6-v2.

    Returns a numpy array of shape (len(texts), embedding_dim).
    """
    model = _get_model()
    embeddings = model.encode(texts, show_progress_bar=False, convert_to_numpy=True)
    return embeddings


def build_index(
    conn: sqlite3.Connection,
    processed_dir: str,
) -> str:
    """Build FAISS index from document chunks in the database.

    Saves the index and chunk ID mapping to processed_dir.
    Returns the path to the saved index.
    """
    import faiss

    # Load all chunks from DB
    rows = conn.execute(
        "SELECT chunk_id, text FROM document_chunks ORDER BY chunk_id"
    ).fetchall()

    if not rows:
        raise ValueError("No document chunks found in database")

    chunk_ids = [row['chunk_id'] for row in rows]
    texts = [row['text'] for row in rows]

    # Embed
    embeddings = embed_texts(texts)

    # Build FAISS index
    dim = embeddings.shape[1]
    index = faiss.IndexFlatIP(dim)  # Inner product (cosine after normalization)

    # Normalize for cosine similarity
    faiss.normalize_L2(embeddings)
    index.add(embeddings)

    # Save
    os.makedirs(processed_dir, exist_ok=True)
    index_path = os.path.join(processed_dir, "faiss_index.bin")
    faiss.write_index(index, index_path)

    # Save chunk ID mapping
    mapping_path = os.path.join(processed_dir, "chunk_ids.json")
    with open(mapping_path, 'w') as f:
        json.dump(chunk_ids, f)

    return index_path


def load_index(processed_dir: str):
    """Load a pre-built FAISS index and chunk ID mapping.

    Returns (faiss_index, chunk_ids_list).
    """
    import faiss

    index_path = os.path.join(processed_dir, "faiss_index.bin")
    mapping_path = os.path.join(processed_dir, "chunk_ids.json")

    index = faiss.read_index(index_path)
    with open(mapping_path, 'r') as f:
        chunk_ids = json.load(f)

    return index, chunk_ids
