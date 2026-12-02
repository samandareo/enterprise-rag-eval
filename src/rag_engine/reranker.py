from sentence_transformers import CrossEncoder
from rag_engine.retriever import RetrievedChunk


class MultilingualReranker:
    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3", device: str = "cpu"):
        print(f"Loading reranker model: {model_name} on {device}...")
        self.model = CrossEncoder(model_name, device=device)

    def rerank(
        self, query: str, candidates: list[RetrievedChunk], top_k: int = 5
    ) -> list[RetrievedChunk]:
        if not candidates:
            return []

        pairs = [(query, c.content) for c in candidates]
        scores = self.model.predict(pairs)

        scored = sorted(zip(candidates, scores), key=lambda x: float(x[1])), reverse=True)[:top_k]
        return [
            RetrievedChunk(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                filename=c.filename,
                department=c.department,
                section_header=c.section_header,
                content=c.content,
                score=float(s),
            )
            for c, s in scored
        ]
