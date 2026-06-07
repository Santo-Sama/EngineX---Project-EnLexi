"""
Aggiunge nuovi file PDF all'indice ChromaDB esistente senza ricostruirlo.

NOTA: CSV e XLSX non vanno qui — vengono letti automaticamente dal server all'avvio.
      Questo script è solo per documenti PDF (decreti, normativa, linee guida...).

Uso:
    py add_docs.py "data\nuovo file.pdf"
    py add_docs.py data\file1.pdf data\file2.pdf
    py add_docs.py data\MIA_CARTELLA\          # indicizza tutti i PDF in una cartella
"""
import sys
from pathlib import Path

import config
from src.ingestion import extract_text, chunk_text, _detect_categoria
from src.vector_store import Embedder, VectorStore


def add_files(paths: list[Path]):
    store   = VectorStore()
    embedder = Embedder()

    try:
        store.load()
    except Exception:
        print("ERRORE: indice ChromaDB non trovato. Avvia prima 'py main.py' per costruirlo.")
        sys.exit(1)

    import chromadb
    client = chromadb.PersistentClient(path=config.CHROMA_DB_PATH)
    col    = client.get_collection(config.CHROMA_COLLECTION)

    # ID progressivo basato sul numero di chunk già presenti
    next_id = col.count()

    total_added = 0
    for path in paths:
        path = Path(path)
        if not path.exists():
            print(f"[SKIP] File non trovato: {path}")
            continue

        print(f"[+] Estrazione testo: {path.name} ...")
        text = extract_text(path)
        if not text.strip():
            print(f"[WARN] Testo vuoto (scansione non OCR?): {path.name} — saltato")
            continue

        chunks    = chunk_text(text)          # lista di stringhe
        categoria = _detect_categoria(path)
        source    = path.name

        texts  = chunks
        metas  = [{"source": source, "chunk": i, "categoria": categoria} for i in range(len(chunks))]
        ids    = [f"chunk_{next_id + i}" for i in range(len(chunks))]

        print(f"    {len(texts)} chunk — embedding in corso...")
        vecs = embedder.encode(texts)
        col.add(ids=ids, embeddings=vecs.tolist(), documents=texts, metadatas=metas)

        next_id    += len(texts)
        total_added += len(texts)
        print(f"    [OK] {len(texts)} chunk aggiunti (totale indice: {col.count()})")

    print(f"\nFatto. {total_added} chunk aggiunti. Riavvia il server per applicare le modifiche al BM25.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    targets: list[Path] = []
    for arg in sys.argv[1:]:
        p = Path(arg)
        if p.is_dir():
            targets.extend(p.rglob("*.pdf"))
        elif p.suffix.lower() != ".pdf":
            print(f"[SKIP] {p.name} — solo PDF accettati (CSV/XLSX vanno in data/ e vengono letti dal server)")
        else:
            targets.append(p)

    if not targets:
        print("Nessun file PDF trovato.")
        sys.exit(1)

    print(f"File da indicizzare: {len(targets)}")
    add_files(targets)
