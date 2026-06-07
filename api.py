"""API REST per Engine Sales Assistant.

Avvio:  python main.py   (oppure uvicorn api:app --reload --port 8000)

3 fonti unificate in un'unica chat (come da CLAUDE.md):
  1. RAG normativo  — decreti e normativa, risposta con fonte citata
  2. CSV strutturato — autovelox installati, query pandas su Elenco autovelox MIT.csv
  3. Listino prezzi — preventivo con sconto volume da Listino_Engine_indicativo.xlsx

Governance (regole non negoziabili della challenge):
  - Cita sempre la fonte
  - Se il contesto non basta: "Non ho informazioni affidabili su questo punto"
  - Se la domanda è ambigua: chiede chiarimento (gestito dal FORMATTER_PROMPT)
"""
import re
import json as _json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

_TEMPLATES = Path(__file__).parent / "templates"
_sessions: dict = {}   # session_id -> {"history": [...], "last_intent": str}

_state: dict = {}

RAG_K = 12  # chunk recuperati per query normativa


# ── Intent detection ────────────────────────────────────────────────────────

_PRICING_RE = re.compile(
    r"gara|preventivo|offerta|fornitura|vendita|vendere|acquisto|comprare|quotazione"
    r"|montar[ei]|installar[ei]|installazione|acquisir[ei]|fornir[ei]"
    r"|vuole\s+mont|deve\s+mont"
    r"|proposta|sto\s+preparando|preparo\s+(?:una|la)|devo\s+presentare"
    r"|trattativa|negoziazione|contratto|aggiudicazion",
    re.IGNORECASE,
)
# Numero esplicito OPPURE articolo indefinito ("un", "una", "1") + nome prodotto
_QTY_PRODUCT_RE = re.compile(
    r"(?:\d+|un[ao]?|qualche|alcuni|diverse?|nuov[oi])\s*"
    r"(?:autovelox|ztl|varco|semaforico|tutor|lettore|dispositiv|varchi|postazion)",
    re.IGNORECASE,
)
_CSV_RE = re.compile(
    r"installat|presenti|in uso|quali comuni|dove vengono|quanti\s+comuni"
    r"|quante\s+(?:unit|autovelox)|modelli?\s+approvati|marca|modello\s+\w"
    r"|lista\s+(?:dei?\s+)?(?:autovelox|dispositiv|prodott|nostri)"
    r"|elenco\s+(?:dei?\s+)?(?:autovelox|dispositiv|prodott|nostri)"
    r"|nostri\s+autovelox|nostri\s+dispositiv|nostri\s+prodott",
    re.IGNORECASE,
)
_ENTE_PUBBLICO_RE = re.compile(
    r"\bcomune\b|municipio|citt[aà]\b|provincia\b|regione\b|ente\s+pubblico|pubblica\s+amministrazione",
    re.IGNORECASE,
)
# Parole chiave di dominio: se la domanda non ne contiene nemmeno una → fuori scope
_ON_TOPIC_RE = re.compile(
    # Dispositivi e prodotti
    r"autovelox|velox\b|radar\b|tutor\b|semafor|ztl\b|varco\b|targ[ahe]|telecamer"
    r"|dispositiv|postazion|misuratore|prototipo|impianto"
    # Normativa
    r"|decreto|omolog|approvaz|taratur|sanzione|multa|infrazion|accertament"
    r"|violazion|accertar|rilevar|autorizzazion|autorizzat"
    r"|codice\s+della\s+strada|normativa|legge|articolo|circolare|direttiva|dpr\b"
    # Dati e privacy
    r"|registrat|immagin|conservat|\bdati\b|trattamento|banca.dati|banche.dati|archivio"
    r"|interconness|segnaletic|percorso"
    # Installazione e territorio
    r"|installaz|rilevament|velocit|limite|comune|provincia|municipio"
    # Commerciale
    r"|appalto|gara|preventivo|listino|prezzo|fornitura|prodott|catalogo"
    r"|competitor|concorrent|nostri|offriamo|vendiamo|engine\s+s",
    re.IGNORECASE,
)

# Domande sui competitor in chat
_COMPETITOR_RE = re.compile(
    r"competitor|concorrent|altri\s+fornitor|chi\s+vende|altre\s+aziende|mercato",
    re.IGNORECASE,
)
# Domande sui prodotti Engine in chat
_PRODOTTI_RE = re.compile(
    r"nostri\s+prodott|vostri\s+prodott|cosa\s+vendet|cosa\s+offrit|catalogo|gamma\s+prodott",
    re.IGNORECASE,
)

_OUT_OF_SCOPE = {
    "risposta": (
        "Sono l'assistente commerciale di Engine S.p.A., specializzato in "
        "Traffic Enforcement e Smart City.\n\n"
        "Non posso rispondere a domande fuori dal mio ambito. "
        "Prova a chiedermi:\n"
        "• Normativa e decreti su autovelox o varchi ZTL\n"
        "• Quali comuni hanno installato un certo dispositivo\n"
        "• Un preventivo per una fornitura"
    ),
    "fonti": [],
    "intent": "out_of_scope",
    "mode": "rag",
    "chunks": [],
}

# Pattern strutturali di domanda normativa — bypass del guardrail topic
_NORMATIVE_QUESTION_RE = re.compile(
    r"\bin\s+quali\s+casi\b|\bcome\s+funziona\b|\bquando\s+(?:è|si\s+può|si\s+deve)\b"
    r"|\bè\s+consentit|\bè\s+obbligatori|\bè\s+vietat|\bè\s+necessario\b|\bè\s+possibile\b"
    r"|\bsenza\s+(?:la\s+)?presenza\b|\bmodalit[aà]\s+automatica\b"
    r"|\barticolo\b|\bart\.\s*\d|\bdecreto\s+n\b|\bnormativa\b|\blegge\s+\d"
    r"|\brequisit\b|\bomologazion\b|\bapprovazion\b"
    r"|\bdevono\s+essere\b|\bpossono\s+essere\b|\bvengono\s+\w+"
    r"|\bchi\s+è\s+responsabile\b|\bper\s+quanto\s+tempo\b|\bquale\s+\w+\s+deve\b"
    r"|\bquanti\s+sistem\b|\bquali\s+sistem\b",
    re.IGNORECASE,
)


def _detect_intent(text: str) -> str:
    if _CSV_RE.search(text):
        return "csv"
    # Domande normative/tecniche esplicite: hanno precedenza su tutto
    if _NORMATIVE_QUESTION_RE.search(text):
        return "normative"
    # Keyword commerciali esplicite (vendita, gara, preventivo...)
    if _PRICING_RE.search(text):
        return "pricing"
    # Qty+prodotto senza contesto normativo
    if _QTY_PRODUCT_RE.search(text):
        return "pricing"
    return "normative"


# ── Startup ─────────────────────────────────────────────────────────────────

def _chroma_has_data() -> bool:
    """Ritorna True se ChromaDB ha già i chunk indicizzati."""
    try:
        from src.vector_store import VectorStore
        return VectorStore().count() > 0
    except Exception:
        return False


def _build_vector_index() -> bool:
    import config
    from src.ingestion import build_documents
    from src.vector_store import VectorStore, Embedder

    print("[INFO] Costruzione indice ChromaDB+bge-m3 (solo al primo avvio)...")
    docs = build_documents()
    if not docs:
        print(f"[WARN] Nessun PDF trovato in {config.DATA_DIR}.")
        return False
    print(f"[INFO] {len(docs)} chunk da {len({d['source'] for d in docs})} PDF.")
    print(f"[INFO] Caricamento modello embedding ({config.LOCAL_EMBED_MODEL})...")
    store = VectorStore()
    store.build(docs, Embedder())
    store.save()
    print(f"[OK] Indice ChromaDB pronto ({len(docs)} chunk).")
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    import sys
    import config
    import chatbot as _chatbot
    from chatbot import load_index, _load_listino

    # Il cache BM25 è stato creato eseguendo chatbot.py come __main__,
    # quindi pickle cerca __main__.BM25. Lo rendiamo trovabile.
    sys.modules["__main__"].BM25 = _chatbot.BM25

    # Indice BM25 + listino (zero dipendenze pesanti, partono sempre)
    _state["listino_bm25"] = _load_listino()
    _state["bm25_idx"] = load_index()

    # CSV strutturato (pandas)
    try:
        from src.csv_query import AutoveloxDB
        _state["csv_db"] = AutoveloxDB()
        print("[OK] CSV autovelox caricato.")
    except Exception as exc:
        print(f"[WARN] CSV non disponibile: {exc}")

    # Indice vettoriale: auto-build se ChromaDB è vuoto
    index_ok = _chroma_has_data()
    if not index_ok:
        index_ok = _build_vector_index()

    if index_ok:
        try:
            from src.assistant import SalesAssistant
            _state["assistant"] = SalesAssistant()
            print("[OK] SalesAssistant (RAG vettoriale + GPT) pronto.")
        except Exception as exc:
            print(f"[WARN] SalesAssistant non caricato: {exc}")
    else:
        print("[INFO] Modalità BM25 attiva.")

    yield
    _state.clear()


# ── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="EnLexi API",
    description="RAG normativo + CSV installato + listino prezzi — Engine S.p.A.",
    version="1.3.0",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")


# ── Schema ───────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


class ChatResponse(BaseModel):
    risposta: str
    fonti: list[str]
    intent: str
    mode: str   # "rag" | "bm25" | "csv" | "pricing"
    chunks: list[dict] = []  # paragrafi esatti estratti (trasparenza, dal collega)


class QuoteRequest(BaseModel):
    codice: str
    quantita: int


class EmailRequest(BaseModel):
    risposta: str  # testo dell'ultima risposta da trasformare in email formale


# ── Handlers ─────────────────────────────────────────────────────────────────

_FORMATTER_NORMATIVE = """Sei un redattore tecnico specializzato in normativa italiana \
sul traffic enforcement per Engine S.p.A. Ricevi passaggi estratti da documenti ufficiali.

Produci una risposta articolata e completa seguendo questo formato:

Risposta:
[Paragrafo introduttivo che risponde direttamente alla domanda]

[Sviluppa tutti i dettagli rilevanti presenti nei passaggi: requisiti, procedure, \
eccezioni, riferimenti normativi specifici (articoli, commi, decreti). \
Usa elenchi puntati se ci sono più elementi. Sii esaustivo: il consulente \
commerciale deve poter usare questa risposta direttamente con il cliente.]

Fonte:
• [Art. X, D.Lgs./DPR/Decreto specifico citato nei passaggi]
• [nome esatto del file PDF sorgente]

Regole assolute:
- Riporta SOLO informazioni presenti nei passaggi forniti. Vietato aggiungere o dedurre.
- Non inventare MAI numeri, date, articoli, decreti o nomi di dispositivi.
- Cita ogni riferimento normativo (articolo, comma, decreto) che trovi nei passaggi.
- Se ci sono più passaggi pertinenti, integrali in una risposta coerente senza ripetizioni.
- Se i passaggi non contengono informazioni pertinenti scrivi SOLO:
  "Non ho informazioni affidabili su questo punto. Verificare la fonte primaria."
- CONDIZIONI SPECIFICHE: se un passaggio usa "nel caso di", "solo quando", "qualora", \
  "nel caso in cui la ZTL sia variabile" o simili, riporta ESATTAMENTE quella condizione \
  senza ampliarla. Non generalizzare mai una regola valida per un caso specifico a una \
  categoria più ampia (es. "ZTL variabile" NON diventa "tutte le ZTL").
- DISTINZIONI OBBLIGATORIO/OPZIONALE: se il testo distingue tra casi obbligatori e casi \
  opzionali/facoltativi, esplicitali entrambi nella risposta.
- Rispondi sempre in italiano."""

_FORMATTER_CSV = """Sei un assistente commerciale. Ricevi dati tabulari estratti dal \
database degli autovelox installati in Italia (fonte: Elenco autovelox MIT.csv).

Il tuo compito è presentare questi dati in italiano chiaro e professionale.

Regole:
- Riporta SOLO i dati presenti. Non aggiungere supposizioni.
- Cita la fonte: (Fonte: Elenco autovelox MIT.csv).
- Se i dati sono una tabella, riassumila in modo leggibile.
- Se non ci sono risultati scrivi: "Nessun dato trovato per questa ricerca."
- Rispondi in italiano."""


def _cited_sources(risposta: str, all_fonti: list[str]) -> list[str]:
    """Restituisce solo le fonti che il LLM ha effettivamente citato nel testo.
    Fallback: tutte le fonti recuperate se nessuna corrispondenza trovata."""
    cited = [f for f in all_fonti if f in risposta]
    return cited if cited else all_fonti


def _rag_answer(message: str) -> dict:
    """Retrieval ibrido: vettoriale (semantico) + BM25 (lessicale).
    Il BM25 cattura query su articoli specifici, numeri di decreto e termini esatti
    che la ricerca semantica spesso manca."""
    from chatbot import tokenize

    assistant = _state["assistant"]
    bm25_idx  = _state["bm25_idx"]
    k_each    = max(RAG_K // 2, 4)

    # 1. Vector search
    context_v, results_v = assistant.retriever.context(message, k=k_each)
    fonti = {m["source"] for m, _ in results_v}

    # 2. BM25 keyword search
    tokens   = tokenize(message)
    bm25_ids = bm25_idx["bm25"].top(tokens, k_each)
    bm25_chunks = [(bm25_idx["meta"][i], bm25_idx["chunks"][i]) for i in bm25_ids]
    context_b   = "\n\n---\n\n".join(f"[Fonte: {s}]\n{c}" for s, c in bm25_chunks)
    fonti.update(s for s, _ in bm25_chunks)

    # 3. Contesto unificato per il LLM
    combined = context_v + ("\n\n---\n\n" + context_b if context_b else "")
    risposta = assistant.llm.answer(message, combined, system_prompt=_FORMATTER_NORMATIVE)

    # Chunk restituiti per la trasparenza UI (paragrafi esatti, dal collega)
    chunks = [{"source": m["source"], "text": m["text"][:400]}
              for m, _ in results_v]
    chunks += [{"source": s, "text": c[:400]} for s, c in bm25_chunks]

    # Mostra solo le fonti effettivamente citate nel testo, non tutti i chunk recuperati
    return {"risposta": risposta, "fonti": _cited_sources(risposta, sorted(fonti)),
            "mode": "rag", "chunks": chunks}


def _bm25_answer(message: str) -> dict:
    from chatbot import answer, format_source
    risposta, fonti = answer(message, _state["bm25_idx"])
    return {"risposta": risposta, "fonti": [format_source(f) for f in fonti], "mode": "bm25"}


def _csv_answer(message: str) -> dict:
    """Query sul CSV strutturato: cerca per modello, comune o restituisce statistiche."""
    if "csv_db" not in _state:
        return {"risposta": "Database installato non disponibile.", "fonti": [], "mode": "csv"}

    db = _state["csv_db"]

    # Prova prima ricerca per modello/marca (termini presenti nella query)
    results = db.by_modello(message)

    # Se vuoto prova per comune (estrae la prima parola maiuscola che sembra un toponimo)
    if results.empty:
        m = re.search(r"\b([A-ZÀÈÉÌÒÙ][a-zàèéìòù]{2,}(?:\s+[A-ZÀÈÉÌÒÙ][a-zàèéìòù]{2,})?)\b",
                      message)
        if m:
            results = db.by_comune(m.group(1))

    if results.empty:
        # Statistiche generali
        totale = len(db.df)
        per_tipo = db.riepilogo_tipi().head(8).to_string()
        raw = (f"Totale autovelox installati: {totale}\n\n"
               f"Distribuzione per tipo:\n{per_tipo}")
        fonti_csv = ["Elenco autovelox MIT.csv"]
    else:
        # Limita a 20 righe per leggibilità
        subset = results[["Marca", "Modello", "Comune (provincia)", "Decreto",
                           "Data Decreto", "Tipo"]].head(20)
        raw = f"Risultati trovati: {len(results)}\n\n{subset.to_string(index=False)}"
        fonti_csv = ["Elenco autovelox MIT.csv"]

    # GPT formatta i dati grezzi in italiano leggibile
    if "assistant" in _state:
        risposta = _state["assistant"].llm.answer(
            message, raw, system_prompt=_FORMATTER_CSV
        )
    else:
        risposta = raw  # fallback senza LLM

    return {"risposta": risposta, "fonti": fonti_csv, "mode": "csv"}


_NO_INFO_MARKER = "Non ho informazioni affidabili"

# ── Canvas di sessione ────────────────────────────────────────────────────────

_CANVAS_PROMPT = """Sei un estrattore di dati commerciali. Analizza la conversazione \
e restituisci SOLO un oggetto JSON con questi campi (null se non menzionato):

{
  "location": "nome città/comune o null",
  "qty": numero intero o null,
  "product_code": "AV-FIX|AV-MOB|AV-MED|ZTL-VARCO|SEM-RED|LPR-OCR|SMART-AN o null",
  "is_gara": true|false|null,
  "modalita": "presidiato"|"non_presidiato"|null,
  "contesto_viario": "autostrada"|"extraurbana"|"urbana"|"centro_abitato"|null,
  "scadenza": "testo descrittivo o null",
  "supporto_installazione": true|false|null,
  "supporto_capitolato": true|false|null
}

Mappatura product_code: AV-FIX=autovelox fisso, AV-MOB=mobile/portatile, \
AV-MED=tutor/velocità media, ZTL-VARCO=ZTL/varco, SEM-RED=semaforico/rosso, \
LPR-OCR=lettore targhe/LPR, SMART-AN=smart city/analytics.
is_gara=true se il cliente è un comune/provincia/regione/ente pubblico.
ATTENZIONE: date come "14 del mese" sono scadenze, NON quantità.
Restituisci SOLO il JSON grezzo, senza markdown né spiegazioni."""

_PROD_LABELS = {
    "AV-FIX": "autovelox fisso", "AV-MOB": "autovelox mobile",
    "AV-MED": "tutor (velocità media)", "ZTL-VARCO": "varco ZTL",
    "SEM-RED": "rilevatore rosso semaforico", "LPR-OCR": "lettore targhe",
    "SMART-AN": "analytics smart city",
}


def _extract_canvas(session_id: str, current_message: str) -> dict:
    """LLM legge l'intera conversazione ed estrae il canvas strutturato."""
    if "assistant" not in _state:
        return {}
    sess    = _sessions.get(session_id, {})
    history = sess.get("history", [])
    lines   = [f"{'Utente' if m['role']=='user' else 'Assistente'}: {m['content']}"
               for m in history]
    lines.append(f"Utente: {current_message}")
    raw = _state["assistant"].llm.answer(
        "\n".join(lines), "", system_prompt=_CANVAS_PROMPT)
    raw = re.sub(r"```(?:json)?|```", "", raw).strip()
    try:
        return _json.loads(raw)
    except Exception:
        return {}


def _installato_in_zona(canvas: dict) -> str:
    """Dispositivi già presenti nella zona — dati ufficiali MIT (CSV interno)."""
    if "csv_db" not in _state:
        return ""
    location = canvas.get("location")
    if not location:
        return ""

    db = _state["csv_db"]
    df = db.by_comune(location)
    if df.empty:
        return f"Nessun dispositivo censito nel database MIT per la zona di {location}."

    per_tipo = df["Tipo"].value_counts().head(5)
    lines = [f"INSTALLATO IN ZONA {location.upper()} — Fonte: Elenco autovelox MIT.csv (dato interno)"]
    lines.append(f"Totale dispositivi censiti: {len(df)}")
    lines.append("Distribuzione per tipo:")
    for tipo, cnt in per_tipo.items():
        lines.append(f"  • {tipo}: {cnt}")
    return "\n".join(lines)


_JUNK_DOMAINS = {"treccani.it", "dizionari.corriere.it", "wikipedia.org", "wiktionary.org",
                  "wikizionario.org", "shopify.com", "businesscode.it", "hoepli.it",
                  "garzantilinguistica.it"}
_JUNK_TITLES  = re.compile(
    r"\bsignificato\b|\bdefinizione\b|\betimologia\b|\bvocabolario\b|\bdizionario\b",
    re.IGNORECASE)


def _web_competitor_search(canvas: dict) -> str:
    """Ricerca di mercato online: gare d'appalto e aziende concorrenti.
    Usa due query complementari; filtra risultati di dizionario inutili.
    NON è un dato interno: risultati non verificati, usare come spunto di analisi."""
    location = canvas.get("location")
    prod_code = canvas.get("product_code") or "AV-FIX"
    product   = _PROD_LABELS.get(prod_code, "autovelox")

    # Parola chiave tecnica più corta e mirata (evita query tipo "fornitore X")
    _PROD_KEYWORDS = {
        "AV-FIX": "autovelox fisso rilevazione velocità",
        "AV-MOB": "autovelox mobile rilevazione velocità",
        "AV-MED": "tutor velocità media rilevazione",
        "ZTL-VARCO": "varco ZTL accesso controllo",
        "SEM-RED": "semaforico rosso rilevatore",
        "LPR-OCR": "lettore targhe LPR OCR",
        "SMART-AN": "smart city analytics traffico",
    }
    kw = _PROD_KEYWORDS.get(prod_code, "autovelox")

    queries = [
        # Query 1: gare appalto — trova bandi pubblici con altri fornitori
        f'{kw} gara appalto comune {location} bando fornitura 2023 2024 2025',
        # Query 2: mercato italia — trova aziende del settore
        f'{kw} azienda Italia sicurezza stradale sistema fornitura comune',
    ]

    all_results = []
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            for q in queries:
                hits = ddgs.text(q, max_results=4)
                all_results.extend(list(hits) if hits else [])
    except Exception as exc:
        return f"Ricerca online non disponibile: {exc}"

    # Filtra risultati di dizionario/Wikipedia completamente irrilevanti
    def _is_useful(r):
        url   = r.get("href", "")
        title = r.get("title", "")
        for domain in _JUNK_DOMAINS:
            if domain in url:
                return False
        if _JUNK_TITLES.search(title):
            return False
        return True

    results = [r for r in all_results if _is_useful(r)]

    # Deduplica per URL
    seen, unique = set(), []
    for r in results:
        u = r.get("href", "")
        if u not in seen:
            seen.add(u)
            unique.append(r)

    if not unique:
        loc_txt = f" per la zona di {location}" if location else ""
        return (f"Nessun risultato utile trovato online per competitor di {product}{loc_txt}.\n"
                f"Suggerimento: cerca su contratti.gov.it o albo pretorio del comune.")

    lines = [
        f"RICERCA DI MERCATO ONLINE — {product.upper()}" + (f" · {location.upper()}" if location else ""),
        "[ATTENZIONE] Fonte: ricerca web (DuckDuckGo) — dato non verificato, usare come spunto di analisi.",
        "",
    ]
    for r in unique[:5]:
        title   = r.get("title", "").strip()
        snippet = r.get("body", "").strip()[:220]
        url     = r.get("href", "")
        lines.append(f"  ▸ {title}")
        if snippet:
            lines.append(f"    {snippet}...")
        if url:
            lines.append(f"    {url}")
        lines.append("")
    return "\n".join(lines)


def _normativa_per_vendita(canvas: dict) -> dict:
    """Query RAG mirata: recupera normativa utile per la vendita del prodotto specifico."""
    prod   = _PROD_LABELS.get(canvas.get("product_code") or "AV-FIX", "autovelox")
    viario = (canvas.get("contesto_viario") or "").replace("_", " ")
    query  = f"{prod} {viario} decreto omologazione requisiti installazione normativa".strip()
    return _rag_answer(query) if "assistant" in _state else _bm25_answer(query)


def _quote_from_canvas(canvas: dict) -> str:
    """Genera il preventivo dal canvas estratto dal LLM."""
    from chatbot import _discount_for_qty
    listino = _state["listino_bm25"]
    code    = canvas.get("product_code") or "AV-FIX"
    qty     = canvas.get("qty")
    is_gara = canvas.get("is_gara") or False
    item    = listino.get(code)
    if not item:
        return f"Prodotto non trovato in listino: {code}"

    unit  = float(item["prezzo"])
    lines = ["PREVENTIVO COMMERCIALE", ""]
    if canvas.get("location"):
        lines.append(f"  Zona:              {canvas['location']}")
    lines.append(f"  Tipo trattativa:   {'Gara d' + chr(39) + 'appalto' if is_gara else 'Offerta privata'}")
    if canvas.get("contesto_viario"):
        lines.append(f"  Contesto viario:   {canvas['contesto_viario'].replace('_',' ').title()}")
    if canvas.get("modalita"):
        lines.append(f"  Modalità:          {canvas['modalita'].replace('_',' ').title()}")
    if canvas.get("scadenza"):
        lines.append(f"  Scadenza offerta:  {canvas['scadenza']}")
    lines.append(f"  Prodotto:          {item['prodotto']}  [{code}]")
    lines.append(f"  Listino unitario:  € {unit:>10,.0f}")

    if qty:
        rate      = _discount_for_qty(qty)
        unit_disc = unit * (1 - rate)
        total     = unit_disc * qty
        lines.append(f"  Quantità:          {qty} pz")
        if rate > 0:
            lines.append(f"  Sconto volume:     {int(rate * 100)}%")
            lines.append(f"  Prezzo scontato:   € {unit_disc:>10,.0f}")
        lines.append(f"  {'TOTALE':18} € {total:>10,.0f}")
    else:
        lines.append("  (Specifica la quantità per calcolare il totale.)")

    lines.append("")
    if is_gara:
        lines.append("  Prezzo base — soggetto a capitolato e ribasso d'asta.")
    elif qty and _discount_for_qty(qty) > 0:
        lines.append("  Sconto volume applicato direttamente al listino.")
    if canvas.get("supporto_installazione"):
        lines.append("  Nota: incluso supporto all'installazione e messa in servizio.")
    return "\n".join(lines)


def _followup_from_canvas(canvas: dict) -> str:
    """Chiede solo i campi ancora mancanti nel canvas."""
    missing = []
    if not canvas.get("location"):
        missing.append("• Per quale comune o zona è destinato l'intervento?")
    if not canvas.get("qty"):
        missing.append("• Quante unità sono previste?")
    if not canvas.get("modalita"):
        prod = _PROD_LABELS.get(canvas.get("product_code") or "AV-FIX", "dispositivo")
        missing.append(f"• Modalità per il {prod}: presidiato (con agente) o non presidiato (automatico)?")
    if not canvas.get("contesto_viario"):
        missing.append("• Contesto viario: autostrada, extraurbana, urbana o centro abitato?")
    if not canvas.get("scadenza"):
        missing.append("• C'è una scadenza per la presentazione dell'offerta?")
    if canvas.get("is_gara") and canvas.get("supporto_capitolato") is None:
        missing.append("• Il comune ha già un capitolato tecnico o serve supporto nella redazione?")

    if not missing:
        return "Quadro completo — posso procedere con l'offerta definitiva."
    return "Per completare l'offerta:\n" + "\n".join(missing) + \
           "\n\nCon queste info verifico anche i decreti di omologazione applicabili."


def _pricing_answer(message: str, session_id: str = None) -> dict:
    """Preventivo con canvas di sessione: il LLM accumula i dati su più messaggi."""
    canvas = _extract_canvas(session_id, message) if session_id else {}

    # Fallback regex se l'estrazione LLM fallisce
    if not canvas:
        from chatbot import handle_pricing, _detect_location, _extract_qty, _detect_product
        canvas = {
            "location": _detect_location(message),
            "qty": _extract_qty(message),
            "product_code": _detect_product(message),
            "is_gara": bool(_ENTE_PUBBLICO_RE.search(message)),
        }

    quote_text  = _quote_from_canvas(canvas)
    followup    = _followup_from_canvas(canvas)
    is_complete = "Quadro completo" in followup

    # Normativa mirata sul prodotto/contesto
    norm     = _normativa_per_vendita(canvas)
    has_norm = _NO_INFO_MARKER not in norm["risposta"]

    # Installato in zona (dato interno MIT)
    installato_text = _installato_in_zona(canvas)
    # Competitor (ricerca web)
    competitor_text = _web_competitor_search(canvas)

    parts = [quote_text]
    if has_norm:
        parts.append("NORMATIVA APPLICABILE — utile per la trattativa\n" + norm["risposta"])
    if installato_text:
        parts.append(installato_text)
    if competitor_text:
        parts.append(competitor_text)
    if not is_complete:
        parts.append(followup)

    return {
        "risposta": ("\n\n" + "─" * 52 + "\n").join(parts),
        "fonti":    norm["fonti"] if has_norm else [],
        "mode":     "pricing",
    }


def _pricing_ack(message: str) -> dict:
    """Per richieste commerciali: conferma il prodotto rilevato e risponde con
    normativa + requisiti chiave del prodotto. Il preventivo resta nel bottone dedicato."""
    from chatbot import _detect_location, _detect_product
    location = _detect_location(message)
    code     = _detect_product(message)
    prod     = _PROD_LABELS.get(code, "dispositivo")
    is_gara  = bool(_ENTE_PUBBLICO_RE.search(message))

    # Riga di contesto rilevata
    ctx = []
    if location:
        ctx.append(f"Zona: {location}")
    if is_gara:
        ctx.append("Trattativa: gara d'appalto")
    ctx_str = " · ".join(ctx)

    header = (f"Prodotto rilevato: {prod}"
              + (f"  |  {ctx_str}" if ctx_str else "")
              + "\nPremi Preventivo in alto a destra per la quotazione.\n")

    # RAG normativo mirato sul prodotto
    canvas = {"product_code": code, "location": location, "contesto_viario": None}
    norm   = _normativa_per_vendita(canvas)
    has_norm = _NO_INFO_MARKER not in norm["risposta"]

    if has_norm:
        separator = "\n" + "─" * 52 + "\n"
        risposta = header + separator + "NORMATIVA E REQUISITI CHIAVE\n\n" + norm["risposta"]
    else:
        risposta = header + "\nNon ho trovato normativa specifica per questo prodotto nel database."

    return {
        "risposta": risposta,
        "fonti":    norm["fonti"] if has_norm else [],
        "mode":     "pricing",
        "chunks":   norm.get("chunks", []),
    }


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index():
    return (_TEMPLATES / "chat.html").read_text(encoding="utf-8")


@app.get("/pdf/{filename:path}")
def serve_pdf(filename: str):
    """Serve un PDF dalla cartella data/ cercandolo ricorsivamente per nome file."""
    from fastapi.responses import FileResponse
    import config
    # Sicurezza: solo file .pdf dentro DATA_DIR
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Solo file PDF")
    direct = config.DATA_DIR / filename
    if direct.exists():
        return FileResponse(str(direct), media_type="application/pdf")
    matches = [p for p in config.DATA_DIR.rglob(filename) if p.suffix.lower() == ".pdf"]
    if not matches:
        raise HTTPException(404, f"File non trovato: {filename}")
    return FileResponse(str(matches[0]), media_type="application/pdf")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "mode": "rag" if "assistant" in _state else "bm25",
        "csv_loaded": "csv_db" in _state,
        "rag_k": RAG_K,
    }


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    if "bm25_idx" not in _state:
        raise HTTPException(503, "Assistente non ancora pronto")

    # Guardrail: domanda fuori dominio → risposta immediata senza RAG
    # Passa se: contiene keyword di dominio OPPURE è chiaramente una domanda normativa
    if not _ON_TOPIC_RE.search(req.message) and not _NORMATIVE_QUESTION_RE.search(req.message):
        return ChatResponse(**_OUT_OF_SCOPE)

    intent = _detect_intent(req.message)
    sid    = req.session_id

    # Domande sui competitor → web search
    if _COMPETITOR_RE.search(req.message):
        from chatbot import _detect_location, _detect_product
        canvas = {"product_code": _detect_product(req.message), "location": _detect_location(req.message)}
        testo  = _web_competitor_search(canvas)
        result = {"risposta": testo, "fonti": [], "mode": "rag", "chunks": []}

    # Domande sui prodotti Engine → listino
    elif _PRODOTTI_RE.search(req.message):
        listino = _state.get("listino", {})
        if listino:
            righe = "\n".join(f"• {v['prodotto']} [{k}] — € {v['prezzo']:,.0f}" for k, v in listino.items())
            result = {
                "risposta": f"Gamma prodotti Engine S.p.A.:\n\n{righe}\n\nPremi Preventivo per una quotazione personalizzata.",
                "fonti": ["Listino_Engine_indicativo.xlsx"],
                "mode": "pricing",
                "chunks": [],
            }
        else:
            result = {"risposta": "Listino non disponibile. Verifica che Listino_Engine_indicativo.xlsx sia in data/.", "fonti": [], "mode": "pricing", "chunks": []}

    # Il preventivo NON viene mai mostrato in chat: l'utente deve premere
    # il bottone "Preventivo" in alto a destra per visualizzarlo.
    elif intent == "pricing":
        result = _pricing_ack(req.message)
    elif intent == "csv":
        result = _csv_answer(req.message)
    else:
        result = _rag_answer(req.message) if "assistant" in _state else _bm25_answer(req.message)

    # Aggiorna history di sessione (il canvas si costruisce da qui)
    if sid:
        sess = _sessions.setdefault(sid, {"history": [], "last_intent": intent})
        sess["last_intent"] = intent
        sess["history"].append({"role": "user",     "content": req.message})
        sess["history"].append({"role": "assistant", "content": result["risposta"]})
        sess["history"] = sess["history"][-20:]

    return ChatResponse(
        risposta=result["risposta"],
        fonti=result["fonti"],
        intent=intent,
        mode=result["mode"],
        chunks=result.get("chunks", []),
    )


class PreventivoRequest(BaseModel):
    session_id: str


@app.post("/preventivo")
def get_preventivo(req: PreventivoRequest):
    """Genera il preventivo on-demand dal bottone dedicato.
    Usa la history della sessione corrente per estrarre il canvas."""
    if "bm25_idx" not in _state:
        raise HTTPException(503, "Assistente non ancora pronto")
    result = _pricing_answer("", session_id=req.session_id)
    return {"risposta": result["risposta"], "fonti": result["fonti"]}


@app.post("/quote")
def quote(req: QuoteRequest):
    if "assistant" not in _state:
        raise HTTPException(503, "Indice non disponibile")
    try:
        return _state["assistant"].preventivo(req.codice, req.quantita)
    except Exception as exc:
        raise HTTPException(400, str(exc))


_EMAIL_PROMPT = """Sei un assistente commerciale di Engine S.p.A.
Scrivi un'email formale da inviare a un funzionario di una Pubblica Amministrazione.
Basati ESCLUSIVAMENTE sulla risposta dell'assistente fornita.
- Tono: professionale, istituzionale, cordiale.
- Struttura: oggetto, saluto, corpo (cita le fonti normative se presenti), chiusura, firma.
- Firma con: "Team Commerciale Engine S.p.A. — Traffic Enforcement & Smart City"
- Rispondi in italiano."""


@app.post("/email")
def genera_email(req: EmailRequest):
    """Genera una bozza di email formale a partire dall'ultima risposta dell'assistente."""
    if "assistant" not in _state:
        raise HTTPException(503, "LLM non disponibile")
    try:
        email_text = _state["assistant"].llm.answer(
            "Genera l'email formale basata su questa risposta.",
            req.risposta,
            system_prompt=_EMAIL_PROMPT,
        )
        return {"email": email_text}
    except Exception as exc:
        raise HTTPException(500, str(exc))
