"""Step 4 della pipeline: dato un quesito, recupera i chunk piu' pertinenti
e li impacchetta in un contesto con le fonti citate."""
import config
from src.vector_store import VectorStore, Embedder


class Retriever:
    def __init__(self):
        self.embedder = Embedder()
        self.store = VectorStore().load()

    def retrieve(self, query, k=None):
        k = k or config.TOP_K
        qv = self.embedder.encode([query])[0]
        return self.store.search(qv, k=k)

    def context(self, query, k=None):
        results = self.retrieve(query, k=k)
        blocks = [f"[Fonte: {meta['source']}]\n{meta['text']}" for meta, _ in results]
        return "\n\n---\n\n".join(blocks), results
