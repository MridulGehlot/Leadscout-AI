import hashlib
import math
import re
from collections import Counter
from datetime import datetime, timezone

from database import get_connection


RAG_SCHEMA = """
CREATE TABLE IF NOT EXISTS company_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    observed_at TEXT,
    UNIQUE(lead_id, chunk_index)
);
"""

_DENSE_DIMENSIONS = 384
_BM25_WEIGHT = 0.65
_DENSE_WEIGHT = 1 - _BM25_WEIGHT


def init_rag():
    conn = get_connection()
    conn.executescript(RAG_SCHEMA)
    conn.commit()
    conn.close()


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def split_text(text: str, chunk_size: int = 700, overlap: int = 140) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def _dense_embedding(text: str) -> list[float]:
    """Create a stable local dense subword vector without a model download."""
    vector = [0.0] * _DENSE_DIMENSIONS
    for token in _tokens(text):
        features = [(f"token:{token}", 1.0)]
        padded = f"^{token}$"
        features.extend(
            (f"char:{padded[index:index + 3]}", 0.35)
            for index in range(max(1, len(padded) - 2))
        )
        for feature, weight in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % _DENSE_DIMENSIONS
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign * weight

    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def _bm25_scores(query_tokens: list[str], documents: list[list[str]]) -> list[float]:
    if not query_tokens or not documents:
        return [0.0] * len(documents)

    document_counts = [Counter(document) for document in documents]
    document_frequency = Counter(
        token for counts in document_counts for token in counts.keys()
    )
    average_length = sum(map(len, documents)) / len(documents) or 1.0
    query_counts = Counter(query_tokens)
    scores = []
    for tokens, counts in zip(documents, document_counts):
        score = 0.0
        length_factor = 1.5 * (1 - 0.75 + 0.75 * len(tokens) / average_length)
        for term, query_frequency in query_counts.items():
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            frequency_in_docs = document_frequency[term]
            inverse_frequency = math.log(
                1 + (len(documents) - frequency_in_docs + 0.5)
                / (frequency_in_docs + 0.5)
            )
            score += (
                inverse_frequency
                * frequency
                * 2.5
                / (frequency + length_factor)
                * query_frequency
            )
        scores.append(score)
    return scores


def _hybrid_rank(query: str, chunks: list[str], limit: int) -> list[tuple[float, int]]:
    if not chunks or limit <= 0:
        return []

    query_tokens = _tokens(query)
    chunk_tokens = [_tokens(chunk) for chunk in chunks]
    bm25_scores = _bm25_scores(query_tokens, chunk_tokens)
    maximum_bm25 = max(bm25_scores, default=0.0)
    query_vector = _dense_embedding(query)
    dense_scores = []
    for chunk in chunks:
        vector = _dense_embedding(chunk)
        dense_scores.append(max(0.0, sum(a * b for a, b in zip(query_vector, vector))))

    scored = []
    for index, (bm25_score, dense_score) in enumerate(zip(bm25_scores, dense_scores)):
        normalized_bm25 = bm25_score / maximum_bm25 if maximum_bm25 else 0.0
        combined_score = (
            _BM25_WEIGHT * normalized_bm25 + _DENSE_WEIGHT * dense_score
        )
        scored.append((combined_score, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[:limit]


def index_company_content(lead_id: int, text: str, source: str) -> int:
    init_rag()
    chunks = split_text(text)
    conn = get_connection()
    conn.execute("DELETE FROM company_chunks WHERE lead_id=?", (lead_id,))
    observed_at = datetime.now(timezone.utc).isoformat()
    for index, chunk in enumerate(chunks):
        conn.execute(
            """INSERT INTO company_chunks
               (lead_id, chunk_index, content, source, observed_at)
               VALUES (?, ?, ?, ?, ?)""",
            (lead_id, index, chunk, source, observed_at),
        )
    conn.commit()
    conn.close()
    return len(chunks)


def retrieve_company_context(lead_id: int, query: str, limit: int = 4) -> list[dict]:
    init_rag()
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM company_chunks WHERE lead_id=? ORDER BY chunk_index",
        (lead_id,),
    ).fetchall()
    conn.close()
    if not rows:
        return []

    chunk_texts = [row["content"] for row in rows]
    ranked = _hybrid_rank(query, chunk_texts, limit)
    return [dict(rows[index]) for _, index in ranked]


def retrieve_relevant_chunks(text: str, query: str, limit: int = 4) -> list[str]:
    chunks = split_text(text)
    ranked = _hybrid_rank(query, chunks, limit)
    return [chunks[index] for _, index in ranked]
