# Engine AI Sales Assistant — prototipo (livello Avanzato)

Assistente commerciale per Engine S.p.A. (traffic enforcement / smart city) che:
- risponde a domande normative recuperando i passaggi dai decreti MIT e dalla normativa,
  **citando sempre la fonte** e dichiarando quando non sa (RAG anti-allucinazione);
- interroga il **CSV** degli autovelox installati (es. quali Comuni usano un modello e con quale decreto);
- costruisce un **preventivo** dal listino con la logica di sconto volume;
- conduce la **trattativa** con domande di qualificazione (Deal Canvas) e distingue
  gara d'appalto da offerta privata, restituendo alla fine un **Quadro Affare**.

## Struttura (ogni file = un concetto)

```
engine_sales_assistant/
├── config.py            # percorsi, provider, parametri di chunking, fasce di sconto
├── main.py              # CLI: 'index' (costruisce l'indice) e 'chat' (assistente)
├── requirements.txt
├── .env.example
├── data/                # (da popolare) i decreti, la normativa, il CSV e il listino
├── index/               # (generato) embeddings.npy + metadata.json
└── src/
    ├── ingestion.py     # 1. PDF -> testo (con OCR di fallback) -> chunk
    ├── vector_store.py  # 2-3. embedding + ricerca semantica (cosine, numpy)
    ├── retriever.py     # 4. recupera i chunk pertinenti con le fonti
    ├── llm.py           # 5. generazione ancorata al contesto (regole anti-allucinazione)
    ├── csv_query.py     # ramo dati strutturati (pandas sul CSV autovelox)
    ├── pricing.py       # ramo prezzi (sconto volume + preventivo dal listino)
    ├── deal_canvas.py   # domande di qualificazione + bivio gara/privato
    └── assistant.py     # orchestratore + Quadro Affare
```

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # opzionale: per usare provider cloud o cambiare DATA_DIR
```

Popola la cartella `data/` con:
- `MIT Decreti PDF/` e `Normativa/` (i PDF della challenge)
- `Elenco autovelox MIT.csv`
- `Listino_Engine_indicativo.xlsx`

## Uso

```bash
python main.py index        # costruisce l'indice vettoriale (una volta)
python main.py chat         # avvia l'assistente
```

Nella chat:
- scrivi una domanda normativa, es. *"un autovelox puo' funzionare non presidiato?"*
- scrivi `trattativa` per avviare la qualifica guidata (i 3 esempi: 50 autovelox a Padova,
  una ZTL, 3 autovelox)

## Note di progetto

- Gira **senza chiavi API**: `EMBEDDING_PROVIDER=local` (sentence-transformers, multilingua)
  e `LLM_PROVIDER=none` (restituisce i passaggi recuperati). Per la demo "parlata" passa a
  `LLM_PROVIDER=openai` o `anthropic`.
- L'OCR (`pytesseract`+`pdf2image`) serve solo per i decreti scansionati piu' vecchi e richiede
  i pacchetti di sistema `tesseract` e `poppler`. Senza, quei pochi PDF vengono semplicemente saltati.
- Le fasce di sconto sono in un solo punto (`config.DISCOUNT_TIERS`) e rispecchiano il listino xlsx.
