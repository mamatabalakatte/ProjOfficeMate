"""
Knowledge-Base Semantic Retrieval Engine for OfficeMate 2.0
CSE472 Deep Learning for NLP - Project 20 Knowledge Retrieval
Performs passage chunking, dense neural embedding representation
(SentenceTransformers all-MiniLM-L6-v2) fused with TF-IDF lexical scoring,
cosine similarity ranking, source citation, and confidence thresholding.
"""

import re
import numpy as np
from typing import List, Dict, Any, Optional
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from db.database import get_knowledge_docs
from nlp.preprocessor import clean_text

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"


def _load_embedding_model():
    """Load SentenceTransformer embedding model (prefer local cache to avoid offline hangs)."""
    try:
        from sentence_transformers import SentenceTransformer

        try:
            return SentenceTransformer(EMBEDDING_MODEL_NAME, local_files_only=True)
        except Exception:
            return SentenceTransformer(EMBEDDING_MODEL_NAME)
    except Exception:
        return None


class SemanticSearchEngine:
    def __init__(self, confidence_threshold: float = 0.15):
        self.confidence_threshold = confidence_threshold
        self.chunks: List[Dict[str, Any]] = []
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        self.tfidf_matrix = None
        self.embedding_model = _load_embedding_model()
        self.dense_matrix: Optional[np.ndarray] = None
        self.retrieval_backend = (
            f"Dense Embeddings ({EMBEDDING_MODEL_NAME}) + TF-IDF Hybrid"
            if self.embedding_model is not None
            else "TF-IDF Cosine Similarity"
        )
        self._build_index()

    def _build_index(self):
        """Indexes knowledge base documents into semantic passages using dense embeddings + TF-IDF."""
        docs = get_knowledge_docs()
        self.chunks = []
        for doc in docs:
            sentences = re.split(r"(?<=[.!?])\s+", doc["content"])
            for i, sent in enumerate(sentences):
                s = sent.strip()
                if not s or len(s) < 15:
                    continue
                self.chunks.append({
                    "doc_id": doc["id"],
                    "title": doc["title"],
                    "category": doc["category"],
                    "department_id": doc["department_id"],
                    "chunk_id": f"{doc['id']}_{i}",
                    "text": s,
                    "clean_text": clean_text(s),
                })

        if self.chunks:
            corpus = [c["clean_text"] for c in self.chunks]
            self.tfidf_matrix = self.vectorizer.fit_transform(corpus)
            if self.embedding_model is not None:
                raw_texts = [f"{c['title']}: {c['text']}" for c in self.chunks]
                self.dense_matrix = self.embedding_model.encode(
                    raw_texts, normalize_embeddings=True, show_progress_bar=False
                )
            else:
                self.dense_matrix = None

    def reload(self):
        self._build_index()

    def search(self, query: str, category: Optional[str] = None, top_k: int = 3) -> List[Dict[str, Any]]:
        """Searches indexed passages using dense embedding + TF-IDF cosine similarity."""
        if not self.chunks or self.tfidf_matrix is None:
            self._build_index()
            if not self.chunks:
                return []

        q_clean = clean_text(query)
        if not q_clean:
            return []

        q_vec = self.vectorizer.transform([q_clean])
        tfidf_sims = cosine_similarity(q_vec, self.tfidf_matrix)[0]

        if self.embedding_model is not None and self.dense_matrix is not None:
            q_emb = self.embedding_model.encode(
                [query], normalize_embeddings=True, show_progress_bar=False
            )[0]
            dense_sims = np.dot(self.dense_matrix, q_emb)
            # Calibrate dense MiniLM cosine similarity (unrelated background ~0.20-0.32)
            calibrated_dense = np.clip((dense_sims - 0.20) / 0.80, 0.0, 1.0)
            combined_sims = 0.75 * calibrated_dense + 0.25 * tfidf_sims
        else:
            dense_sims = np.zeros_like(tfidf_sims)
            combined_sims = tfidf_sims

        ranked_indices = np.argsort(combined_sims)[::-1]
        results = []

        for idx in ranked_indices:
            score = float(combined_sims[idx])
            chunk = self.chunks[idx]

            if category and category != "All" and chunk["category"].upper() != category.upper():
                continue

            if q_clean in chunk["clean_text"]:
                score = min(1.0, score + 0.25)

            if score >= self.confidence_threshold:
                results.append({
                    "score": round(score, 4),
                    "dense_score": round(float(dense_sims[idx]), 4),
                    "tfidf_score": round(float(tfidf_sims[idx]), 4),
                    "title": chunk["title"],
                    "category": chunk["category"],
                    "department_id": chunk["department_id"],
                    "text": chunk["text"],
                    "chunk_id": chunk["chunk_id"],
                })

            if len(results) >= top_k:
                break

        return results


# Global engine instance
_engine = None


def get_engine() -> SemanticSearchEngine:
    global _engine
    if _engine is None:
        _engine = SemanticSearchEngine()
    return _engine


def search_knowledge_base(query: str, category: Optional[str] = None, top_k: int = 3) -> Dict[str, Any]:
    eng = get_engine()
    matches = eng.search(query, category=category, top_k=top_k)
    is_reliable = len(matches) > 0 and matches[0]["score"] >= 0.22
    return {
        "query": query,
        "reliable": is_reliable,
        "top_score": matches[0]["score"] if matches else 0.0,
        "retrieval_backend": eng.retrieval_backend,
        "results": matches,
    }


if __name__ == "__main__":
    q = "What is the policy for sick leave and doctor note?"
    r = search_knowledge_base(q)
    print(f"Backend: {r['retrieval_backend']}")
    print(f"Query: '{q}' -> Reliable: {r['reliable']} (Score: {r['top_score']})")
    for res in r["results"]:
        print(f" - [{res['title']}] ({res['score']:.2f}, dense={res['dense_score']:.2f}): {res['text']}")
