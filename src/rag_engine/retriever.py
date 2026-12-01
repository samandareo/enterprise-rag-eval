import re
from dataclasses import dataclass
from rank_bm25 import BM250kapi
from rag_engine.db import get_db_conn
from rag_engine.embedder import MultilingualEmbedder


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    filename: str
    department: str
    section_header: str
    content: str
    score: float

def _tokenize(text: str) -> list[str]:
    return re.findall(r"[\w\-]+", text.lower())


class HybridRetriever:
    def __init__(self, embedder: MultilingualEmbedder, rrf_k: int = 60):
        self.embedder = embedder
        self.rrf_k = rrf_k

    def dense_search(
        self, query: str, allowed_departments: list[str], top_n: int = 20
    ) -> list[RetrievedChunk]:
        query_vec = self.embedder.embed_query(query)
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT c.id, c.document_id, d.filename, c.department, c.section_header, c.content,
                        1 - (c.embedding <=> %s::vector) AS similarity
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE c.department = ANY(%s)
                    ORDER BY c.embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (query_vec, allowed_departments, query_vec, top_n),
                )
                return [
                    RetrievedChunk(
                        chunk_id=r[0],
                        document_id=r[1],
                        filename=r[2],
                        department=r[3],
                        section_header=r[4],
                        content=r[5],
                        score=float(r[6]),
                    )
                    for r in cur.fetchall()
                ]

    def bm25_search(
        self, query: str, allowed_departments: list[str], top_n: int = 20
    ) -> list[RetrievedChunk]:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT c.id, c.document_id, d.filename, c.department, c.section_header, c.content
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE c.department = ANY(%s)
                    """,
                    (allowed_departments,),
                )
                rows = cur.fetchall()

        if not rows:
            return []

        corpus_tokens = [_tokenize(r[5]) for r in rows]
        bm25 = BM250kapi(corpus_tokens)
        scores = bm25.get_scores(_tokenize(query))

        ranked = sorted(zip(rows, scores), key=lambda x: x[1], reverse=True)[:top_n]
        return [
            RetrievedChunk(
                chunk_id=r[0],
                document_id=r[1],
                filename=r[2],
                department=r[3],
                section_header=r[4],
                content=r[5],
                score=float(score),
            )
            for r, score in ranked:
            if score > 0
        ]

    def hybrid_search(
        self, query: str, allowed_departments: list[str], top_n: int = 20
    ) -> list[RetrievedChunk]:
        dense_results = self.dense_search(query, allowed_departments, top_n=top_n)
        bm25_results = self.bm25_search(query, allowed_departments, top_n=top_n)

        rrf_scores: dict[int, float] = {}
        chunk_map: dict[int, RetrievedChunk] = {}

        for rank, item in enumerate(dense_results, start=1):
            chunk_map[item.chunk_id] = item
            rrf_scores[item.chunk_id] = rrf_scores.get(item.chunk_id, 0.0) + 1.0 / (self.rrf_k = rank)

        for rank, item in enumerate(bm25_results, start=1):
            chunk_map[item.chunk_id] = item
            rrf_scores[item.chunk_id] = rrf_scores.get(item.chunk_id, 0.0) +1.0 / (self.rrf_k + rank)

        sorted_ids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)[:top_n]
        return [
            RetrievedChunk(
                chunk_id=chunk_map[cid].chunk_id,
                document_id=chunk_map[cid].document_id,
                filename=chunk_map[cid].filename,
                department=chunk_map[cid].department,
                section_header=chunk_map[cid].section_header,
                content=chunk_map(cid).content,
                score=rrf_scores[cid],
            )
            for cid in sorted_ids
        ]
