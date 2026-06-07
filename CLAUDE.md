# CLAUDE.md — Engine AI Sales Assistant

Contesto di progetto per Claude Code. Leggi questo file prima di lavorare sul repo.

## Obiettivo

Prototipo di **AI Sales Assistant** per **Engine S.p.A.** (gruppo Zenita), settore
Traffic Enforcement e Smart City. Nasce per la "Challenge AI – Intelligent Sales Assistant".
Target scelto: **Livello Avanzato** (prototipo tecnico con RAG + dati strutturati).

Non è "solo un chatbot": deve recuperare informazioni affidabili **con la fonte citata**,
supportare la configurazione delle soluzioni e ridurre errori e tempi di risposta del
team commerciale.

## Problema e utente (gia' decisi — non riaprire)

**Utente unico: il Consulente Commerciale Engine** (accorpa Sales e Pre-Sales). Segue la
trattativa col Comune dall'esigenza alla proposta. Non è un legale né un tecnico normativo.

**Problem statement:** quando prepara una proposta per un Comune, deve verificare quale
dispositivo è omologato/approvato, con quale decreto, e quali vincoli normativi si applicano
alla configurazione; oggi cerca a mano tra centinaia di decreti, rischiando di citare la norma
sbagliata o superata. **Costo dell'errore:** proposta non conforme → sanzioni annullate in
tribunale, contenzioso, commessa persa. L'assistente recupera la risposta corretta in secondi,
**con fonte citata**, e dichiara "non ho informazioni" invece di inventare.

## Dati (cartella `data/`)

L'utente deve scompattare qui i materiali della challenge. Natura dei dati:

- `MIT Decreti PDF/` — ~350 decreti MIT di approvazione/omologazione autovelox (1988–2026).
  Misti: dal ~2005 hanno layer di testo estraibile; i piu' vecchi sono **scansioni → servono OCR**.
- `Normativa/` — Codice della Strada, DM 282/2017 (tarature), Direttiva Minniti, Linee guida ZTL,
  L. 120/2010, L. 177/2024 (riforma CdS), ecc. **Sono i documenti piu' utili** per le risposte.
- `Elenco autovelox MIT.csv` — 3.918 righe, separatore `;`, encoding `utf-8-sig`. Colonne:
  `Codice Accertatore; Denominazione; Codice Catastale; Comune (provincia); Decreto; Data Decreto; Tipo; Marca; Modello`.
  **Dato strutturato → si interroga come tabella (pandas), NON va nel RAG.**
- `Listino_Engine_indicativo.xlsx` — listino **sintetico** (incluso nel repo). Fogli: dispositivi,
  servizi/canoni, sconti volume.

## Architettura (3 fonti + governance)

1. **RAG normativo** (testi non strutturati): la domanda → recupero passaggi → risposta con fonte.
2. **Dati strutturati** (CSV): query "quanti / quali Comuni / con quale decreto" → pandas.
3. **Prezzi** (listino): preventivo con sconto volume. Lo sconto scatta **oltre i 5 dispositivi**.
   Fasce (`config.DISCOUNT_TIERS`): 1–5 → 0%, 6–15 → 8%, 16–30 → 12%, 31–50 → 15%, oltre 50 → 20%.
4. **Governance (3 regole non negoziabili):** cita sempre la fonte; se il contesto non basta dichiara
   "non ho informazioni affidabili"; se la domanda è ambigua chiedi chiarimento. È un **criterio di
   valutazione** della challenge, non un dettaglio.

## Stato attuale del codice

- `chatbot.py` — RAG conversazionale, file singolo. Recupero BM25 in puro Python.
- `main.py` — entry point unificato: `python main.py` avvia l'API REST su :8000.
- `api.py` — server FastAPI con auto-build dell'indice, RAG + GPT formatter + pricing.
- `src/` — pipeline RAG semantica completa (embedding + vector store numpy).
- `src/pricing.py`, `src/csv_query.py`, `src/deal_canvas.py` — moduli testati.

## Come eseguire

```bash
pip install -r requirements.txt
python main.py          # avvia API su http://localhost:8000
                        # al primo avvio costruisce l'indice automaticamente
```

## Convenzioni

- Lingua: **italiano** (codice e output). Termini tecnici/normativi invariati.
- Dipendenze leggere di default; il cloud (OpenAI/Anthropic) è opt-in via variabili d'ambiente.
- Mai inventare decreti, numeri o date: la risposta esce solo dal contesto recuperato, con fonte.

## TODO / Roadmap

1. **Unificare le 3 fonti in un'unica chat** con *tool calling*: l'LLM decide se la domanda va al
   RAG normativo, alla query CSV o al listino. È il salto che rende l'assistente davvero autonomo.
2. **Tracciabilità CSV↔decreto:** dal numero `Decreto` nel CSV linkare al PDF del decreto corrispondente.
3. **OCR opzionale** per i decreti scansionati pre-2005 (pytesseract + poppler), già abbozzato in `src/ingestion.py`.
4. **UI web** per la demo live (Streamlit o Gradio).
5. **Mini valutazione:** set di 8–10 domande con risposta/fonte attesa per misurare la qualità del retrieval.

## Vincoli della challenge (da ricordare nel pitch)

- I dati possono essere sintetici/modificati: governance, affidabilità delle fonti e tracciabilità
  sono parte del punteggio.
- Pitch 5 min: problema, contesto/utenti, soluzione, demo, valore business, **rischi e limiti**, roadmap.
- Non vince la demo piu' complessa, ma chi dimostra comprensione del problema, prioritizzazione e
  visione di prodotto. Meglio una feature fatta benissimo che dieci a metà.
