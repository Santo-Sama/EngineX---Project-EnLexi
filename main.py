"""Entry point CLI.
  python main.py index   -> costruisce l'indice vettoriale dai PDF in DATA_DIR
  python main.py chat    -> assistente interattivo (domande normative + 'trattativa')
"""
import argparse
import config
from src.deal_canvas import DealCanvas, next_question


def cmd_index(_args):
    from src.ingestion import build_documents
    from src.vector_store import VectorStore, Embedder
    print("Estrazione e chunking dei PDF (puo' richiedere qualche minuto)...")
    docs = build_documents()
    if not docs:
        print(f"Nessun PDF trovato. Controlla DATA_DIR ({config.DATA_DIR}).")
        return
    print(f"{len(docs)} chunk. Calcolo embedding (provider={config.EMBEDDING_PROVIDER})...")
    store = VectorStore()
    store.build(docs, Embedder())
    store.save()
    print(f"Indice salvato in {config.INDEX_DIR}")


def run_trattativa(assistant):
    canvas = DealCanvas()
    while True:
        nxt = next_question(canvas)
        if nxt is None:
            break
        field, question = nxt
        ans = input(f"  {question}\n  > ").strip()
        if field == "quantita":
            digits = "".join(ch for ch in ans if ch.isdigit())
            ans = int(digits) if digits else None
        elif field == "tipo_trattativa":
            ans = "gara" if "gar" in ans.lower() else "privato"
        setattr(canvas, field, ans)
    print("\n=== QUADRO AFFARE ===")
    for k, v in assistant.quadro_affare(canvas).items():
        print(f"- {k}: {v}")


def cmd_chat(_args):
    from src.assistant import SalesAssistant
    assistant = SalesAssistant()
    print("Assistant pronto. Scrivi una domanda normativa, 'trattativa' per la qualifica, "
          "'exit' per uscire.")
    while True:
        try:
            u = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not u:
            continue
        if u.lower() in ("exit", "quit"):
            break
        if u.lower() == "trattativa":
            run_trattativa(assistant)
            continue
        out = assistant.chiedi_normativa(u)
        print("\n" + out["risposta"])
        print("\nFonti:", ", ".join(out["fonti"]))


def cmd_api(_args):
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=False)


def main():
    p = argparse.ArgumentParser(description="TrafficIQ")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("api", help="Avvia il server API (default)")
    sub.add_parser("index", help="Costruisce l'indice vettoriale dai PDF")
    sub.add_parser("chat", help="Avvia l'assistente interattivo da terminale")
    args = p.parse_args()
    {"api": cmd_api, "index": cmd_index, "chat": cmd_chat}.get(args.cmd or "api", cmd_api)(args)


if __name__ == "__main__":
    main()
