"""Step 2-3 della pipeline: embedding dei chunk e ricerca semantica.
Vector store basato su ChromaDB (HNSW, cosine) — persistente e scalabile.
Embedding model: BAAI/bge-m3 (1024-dim, SOTA multilingua, dal collega).
"""
# Workaround per compatibilità sentence-transformers / torch
try:
    import torch
    if not hasattr(torch, "float8_e8m0fnu"):
        torch.float8_e8m0fnu = torch.float32
except ImportError:
    pass

import config


class Embedder:
    def __init__(self):
        self.provider = config.EMBEDDING_PROVIDER
        if self.provider == "local":
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(config.LOCAL_EMBED_MODEL)
        elif self.provider == "openai":
            from openai import OpenAI
            self.client = OpenAI()
        else:
            raise ValueError(f"EMBEDDING_PROVIDER non valido: {self.provider}")

    def encode(self, texts):
        import numpy as np
        if self.provider == "local":
            vecs = self.model.encode(list(texts), show_progress_bar=False, normalize_embeddings=True)
            return np.asarray(vecs, dtype="float32")
        out = self.client.embeddings.create(model=config.OPENAI_EMBED_MODEL, input=list(texts))
        import numpy as np
        return np.asarray([d.embedding for d in out.data], dtype="float32")


class VectorStore:
    """ChromaDB-backed vector store con ricerca HNSW cosine e supporto filtro categoria."""

    def __init__(self):
        import chromadb
        self._client = chromadb.PersistentClient(path=config.CHROMA_DB_PATH)
        self._col = None

    def _collection(self, create: bool = False):
        if self._col is None:
            if create:
                self._col = self._client.get_or_create_collection(
                    name=config.CHROMA_COLLECTION,
                    metadata={"hnsw:space": "cosine"},
                )
            else:
                self._col = self._client.get_collection(config.CHROMA_COLLECTION)
        return self._col

    def build(self, documents, embedder, batch: int = 32):
        """Costruisce l'indice da zero (ricrea la collection se esiste già)."""
        try:
            self._client.delete_collection(config.CHROMA_COLLECTION)
        except Exception:
            pass
        self._col = self._client.create_collection(
            name=config.CHROMA_COLLECTION,
            metadata={"hnsw:space": "cosine"},
        )

        texts  = [d["text"]   for d in documents]
        metas  = [{"source": d["source"], "chunk": d["chunk"],
                   "categoria": d.get("categoria", "normativa")}
                  for d in documents]

        total = len(texts)
        for i in range(0, total, batch):
            batch_texts = texts[i:i + batch]
            batch_metas = metas[i:i + batch]
            batch_ids   = [f"chunk_{i + j}" for j in range(len(batch_texts))]
            vecs = embedder.encode(batch_texts)
            self._col.add(
                ids=batch_ids,
                embeddings=vecs.tolist(),
                documents=batch_texts,
                metadatas=batch_metas,
            )
            done = min(i + batch, total)
            if done % 500 == 0 or done == total:
                print(f"  {done}/{total} chunk indicizzati...")

    def save(self, index_dir=None):
        pass  # ChromaDB persiste automaticamente

    def load(self, index_dir=None):
        self._collection(create=False)
        return self

    def count(self) -> int:
        try:
            return self._collection().count()
        except Exception:
            return 0

    def search(self, query_vec, k: int = 5, categoria: str = None):
        """Ritorna lista di (metadata_dict, score). metadata include 'text'."""
        col   = self._collection()
        where = {"categoria": categoria} if categoria else None
        res   = col.query(
            query_embeddings=[query_vec.tolist()],
            n_results=k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        out = []
        for idx in range(len(res["ids"][0])):
            meta = dict(res["metadatas"][0][idx])
            meta["text"] = res["documents"][0][idx]
            score = 1.0 - res["distances"][0][idx]   # distanza cosine -> similarità
            out.append((meta, score))
        return out
