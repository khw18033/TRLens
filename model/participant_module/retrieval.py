"""Dense retrieval (bge-base-en-v1.5) and cross-encoder reranking (ms-marco-MiniLM-L6-v2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .pdftext import Passage

_BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Retriever:
    def __init__(self, store: Path, embedder_path: str, reranker_path: str, device: str) -> None:
        from sentence_transformers import CrossEncoder, SentenceTransformer

        self.device = device
        self.embedder = SentenceTransformer(
            str(store / embedder_path), device=device, local_files_only=True
        )
        self.embedder.max_seq_length = 256
        self.reranker = CrossEncoder(
            str(store / reranker_path), device=device, local_files_only=True, max_length=384
        )

    def encode_passages(self, passages: list[Passage]) -> Any:
        return self.embedder.encode(
            [p.text for p in passages],
            batch_size=64,
            convert_to_tensor=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

    def search(
        self,
        queries: list[str],
        passages: list[Passage],
        passage_embeddings: Any,
        dense_k: int,
        final_k: int,
    ) -> list[list[tuple[Passage, float]]]:
        """For each query: the final_k best passages, best first, with reranker scores."""
        import torch

        if not passages:
            return [[] for _ in queries]
        query_embeddings = self.embedder.encode(
            [_BGE_QUERY_PREFIX + q for q in queries],
            convert_to_tensor=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        similarity = query_embeddings @ passage_embeddings.T
        k = min(dense_k, len(passages))
        top = torch.topk(similarity, k=k, dim=1).indices.tolist()

        pairs: list[tuple[str, str]] = []
        owners: list[tuple[int, int]] = []
        for qi, indices in enumerate(top):
            for pi in indices:
                pairs.append((queries[qi], passages[pi].text))
                owners.append((qi, pi))
        scores = self.reranker.predict(pairs, batch_size=64, show_progress_bar=False)
        ranked: list[list[tuple[Passage, float]]] = [[] for _ in queries]
        for (qi, pi), score in zip(owners, scores):
            ranked[qi].append((passages[pi], float(score)))
        results = []
        for items in ranked:
            items.sort(key=lambda item: item[1], reverse=True)
            results.append(items[:final_k])
        return results
