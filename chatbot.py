"""Chatbot RAG per Engine - file singolo.
Uso:  python chatbot.py
Scrivi una domanda e risponde recuperando dai documenti in data/ (decreti + normativa),
citando la fonte. Ricerca testuale BM25 in puro Python: nessuna libreria pesante.
Al primo avvio costruisce l'indice e lo mette in cache; dai successivi parte subito.

Generazione:
- Se imposti OPENAI_API_KEY o ANTHROPIC_API_KEY, sintetizza una risposta in linguaggio naturale.
- Altrimenti restituisce il passaggio piu' pertinente con la fonte (modalita estrattiva).
"""
import os
import re
import math
import pickle
from pathlib import Path
from collections import Counter

BASE = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE / "data"))
CACHE = BASE / "index_cache.pkl"
CHUNK_SIZE = 900
CHUNK_OVERLAP = 150
TOP_K = 4

_WORD = re.compile(r"[a-zàèéìòùç0-9]+", re.IGNORECASE)
STOP = set("il lo la i gli le un uno una di a da in con su per tra fra e o ed ad del della "
           "dei delle al alla ai alle che non si come dal dei nel nella sono essere viene".split())


def tokenize(s):
    return [w for w in _WORD.findall(s.lower()) if w not in STOP and len(w) > 2]


def extract_text(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise SystemExit("Manca pypdf. Installa con:  pip install pypdf")
    import io
    import sys
    try:
        old_stderr = sys.stderr
        sys.stderr = io.StringIO()
        try:
            reader = PdfReader(str(path))
            return "\n".join((p.extract_text() or "") for p in reader.pages)
        finally:
            sys.stderr = old_stderr
    except Exception:
        return ""


def chunk(text):
    text = " ".join(text.split())
    step = CHUNK_SIZE - CHUNK_OVERLAP
    return [text[i:i + CHUNK_SIZE] for i in range(0, len(text), step)
            if text[i:i + CHUNK_SIZE].strip()]


class BM25:
    def __init__(self, docs):
        self.docs = docs
        self.N = len(docs)
        self.avgdl = (sum(len(d) for d in docs) / self.N) if self.N else 0
        df = Counter()
        for d in docs:
            df.update(set(d))
        self.idf = {w: math.log(1 + (self.N - f + 0.5) / (f + 0.5)) for w, f in df.items()}
        self.tf = [Counter(d) for d in docs]

    def score(self, q, i, k1=1.5, b=0.75):
        dl = len(self.docs[i])
        s = 0.0
        for w in q:
            f = self.tf[i].get(w, 0)
            if not f:
                continue
            s += self.idf.get(w, 0) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / self.avgdl))
        return s

    def top(self, q, k):
        return sorted(range(self.N), key=lambda i: self.score(q, i), reverse=True)[:k]


def signature():
    files = sorted(DATA_DIR.rglob("*.pdf"))
    return [(p.name, p.stat().st_size) for p in files]


def build_index():
    pdfs = sorted(DATA_DIR.rglob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"Nessun PDF in {DATA_DIR}. Aggiungi 'MIT Decreti PDF/' e 'Normativa/'.")
    print(f"Indicizzo {len(pdfs)} PDF (solo al primo avvio)...")
    chunks, meta = [], []
    for n, pdf in enumerate(pdfs, 1):
        for c in chunk(extract_text(pdf)):
            chunks.append(c)
            meta.append(pdf.name)
        if n % 25 == 0:
            pct = int(n / len(pdfs) * 100)
            print(f"  {pct}% ({n}/{len(pdfs)})")
    idx = {"chunks": chunks, "meta": meta, "bm25": BM25([tokenize(c) for c in chunks]),
           "sig": signature()}
    CACHE.write_bytes(pickle.dumps(idx))
    print(f"Indice pronto: {len(chunks)} passaggi.\n")
    return idx


def load_index():
    if CACHE.exists():
        idx = pickle.loads(CACHE.read_bytes())
        if idx.get("sig") == signature():
            return idx
    return build_index()


def llm_answer(question, context):
    sys = ("Sei l'assistente commerciale di Engine S.p.A. (traffic enforcement). "
           "Rispondi SOLO usando il CONTESTO. Non inventare decreti, numeri o date. "
           "Cita la fonte tra parentesi (Fonte: <file>). Se il contesto non basta, di' "
           "'Non ho informazioni affidabili su questo punto'. Italiano, conciso.")
    user = f"CONTESTO:\n{context}\n\nDOMANDA: {question}"
    if os.getenv("ANTHROPIC_API_KEY"):
        try:
            import anthropic
            r = anthropic.Anthropic().messages.create(
                model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest"),
                max_tokens=700, system=sys, messages=[{"role": "user", "content": user}])
            return r.content[0].text
        except Exception as e:
            return f"(LLM Anthropic non disponibile: {e})"
    if os.getenv("OPENAI_API_KEY"):
        try:
            from openai import OpenAI
            r = OpenAI().chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"), temperature=0,
                messages=[{"role": "system", "content": sys}, {"role": "user", "content": user}])
            return r.choices[0].message.content
        except Exception as e:
            return f"(LLM OpenAI non disponibile: {e})"
    return None


# --- Listino e sconti (standalone, nessun import da src/) ---
_DISCOUNT_TIERS = [(1, 0.00), (6, 0.08), (16, 0.12), (31, 0.15), (51, 0.20)]


def _discount_for_qty(qty):
    rate = 0.0
    for min_qty, r in _DISCOUNT_TIERS:
        if qty >= min_qty:
            rate = r
    return rate


def _load_listino():
    path = BASE / "data" / "Listino_Engine_indicativo.xlsx"
    if not path.exists():
        return {}
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=True)
        ws = wb["Listino dispositivi"]
        listino, seen_header = {}, False
        for row in ws.iter_rows(values_only=True):
            if row and row[0] == "Codice":
                seen_header = True
                continue
            if seen_header and row and row[0] and row[3] is not None:
                listino[str(row[0])] = {"prodotto": row[1], "categoria": row[2], "prezzo": row[3]}
        return listino
    except Exception:
        return {}


# --- Intent detection ---
_PRICING_RE = re.compile(
    r"gara|preventivo|offerta|fornitura|vendita|vendere|acquisto|comprare|quotazione"
    r"|montar[ei]|installar[ei]|acquisir[ei]|fornir[ei]|vuole\s+mont|deve\s+mont",
    re.IGNORECASE)
_QTY_PRODUCT_RE = re.compile(
    r"(?:\d+|un[ao]?|qualche|alcuni|diverse?|nuov[oi])\s*"
    r"(?:autovelox|ztl|varco|semaforico|tutor|lettore|dispositiv|varchi|postazion)",
    re.IGNORECASE)
_CSV_RE = re.compile(
    r"installat|gi[àa]\s+present|in uso|quali comuni|dove vengono|quant[ei]\s+(?:sono|ci sono)",
    re.IGNORECASE)
_PRODUCT_MAP = [
    ("AV-MOB", re.compile(r"mobile|portatile|istantaneo", re.IGNORECASE)),
    ("AV-MED", re.compile(r"tutor|velocit[àa]\s+media|tratta", re.IGNORECASE)),
    ("ZTL-VARCO", re.compile(r"ztl|varco|zona\s+traffico", re.IGNORECASE)),
    ("SEM-RED", re.compile(r"semaforico|semaforo|passaggio.*rosso", re.IGNORECASE)),
    ("LPR-OCR", re.compile(r"lettore|targa|lpr", re.IGNORECASE)),
    ("SMART-AN", re.compile(r"smart.?city|analytics", re.IGNORECASE)),
    ("AV-FIX", re.compile(r"autovelox|velocit[àa]|fisso", re.IGNORECASE)),
]


def detect_intent(text):
    if _PRICING_RE.search(text) or _QTY_PRODUCT_RE.search(text):
        return "pricing"
    if _CSV_RE.search(text):
        return "csv"
    return "normative"


_WORD_NUMS = {"un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5,
              "sei": 6, "sette": 7, "otto": 8, "nove": 9, "dieci": 10}

def _extract_qty(text):
    m = re.search(r"(\d+)", text)
    if m:
        return int(m.group(1))
    for word, val in _WORD_NUMS.items():
        if re.search(rf"\b{word}\b", text, re.IGNORECASE):
            return val
    return None


def _detect_product(text):
    for code, pat in _PRODUCT_MAP:
        if pat.search(text):
            return code
    return "AV-FIX"


_LOC_EXCLUDE = {
    "fare", "montare", "installare", "vendere", "comprare", "acquisire",
    "dovere", "volere", "potere", "essere", "avere", "deve", "vuole",
    "questo", "quello", "mia", "mio", "loro", "caso", "modo", "tempo",
    "fine", "volta", "parte", "uso", "base", "gara", "norma", "legge",
    "decreto", "ente", "zona", "area", "posto", "luogo", "sede",
    "italiano", "italiana", "nazionale", "locale", "regionale",
    "quali", "quale", "quanto", "quanta", "quanti", "quante",
    "cosa", "come", "quando", "dove", "perché", "perche", "chi",
    "attenzione", "riferimento", "conformità", "conformita",
}

def _detect_location(text):
    # Priorità 1: "comune di X", "città di X" — cattura solo la prima parola del nome città
    m = re.search(
        r"(?:comune|citt[aà]|municipio|provincia)\s+(?:di\s+)?([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ]{2,})",
        text, re.IGNORECASE)
    if m:
        return m.group(1).strip().title()
    # Priorità 2: "nella zona di X", "nel comune di X"
    m = re.search(
        r"(?:zona\s+di|nell[ae]?\s+(?:zona\s+di\s+)?|nel\s+comune\s+di|nella\s+citt[aà]\s+di)"
        r"([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ]{2,})",
        text, re.IGNORECASE)
    if m:
        return m.group(1).strip().title()
    # Priorità 3: "a X" / "in X" — esclude verbi e parole comuni
    m = re.search(r"\b(?:a|in)\s+([A-Za-zÀ-ÿ]{3,})\b", text, re.IGNORECASE)
    if m and m.group(1).lower() not in _LOC_EXCLUDE:
        return m.group(1).strip().title()
    return None


_ENTE_PUBBLICO_RE = re.compile(
    r"\bcomune\b|municipio|citt[aà]\b|provincia\b|regione\b|ente\s+pubblico|pubblica\s+amministrazione",
    re.IGNORECASE)


def handle_pricing(text, listino):
    if not listino:
        return ("Listino non disponibile.\n"
                "Verifica che Listino_Engine_indicativo.xlsx sia in data/.")
    qty = _extract_qty(text)
    code = _detect_product(text)
    location = _detect_location(text)
    # Gara d'appalto: esplicita OPPURE ente pubblico (comuni, province, ecc. sono obbligati per legge)
    is_gara = bool(re.search(r"gara", text, re.IGNORECASE)) or bool(_ENTE_PUBBLICO_RE.search(text))
    item = listino.get(code)
    if not item:
        return f"Prodotto non trovato in listino: {code}"
    unit = float(item["prezzo"])
    lines = ["PREVENTIVO COMMERCIALE", ""]
    if location:
        lines.append(f"  Zona:              {location}")
    lines.append(f"  Tipo trattativa:   {'Gara d' + chr(39) + 'appalto' if is_gara else 'Offerta privata'}")
    lines.append(f"  Prodotto:          {item['prodotto']}  [{code}]")
    lines.append(f"  Listino unitario:  € {unit:>10,.0f}")
    if qty:
        rate = _discount_for_qty(qty)
        unit_disc = unit * (1 - rate)
        total = unit_disc * qty
        lines.append(f"  Quantità:          {qty} pz")
        if rate > 0:
            lines.append(f"  Sconto volume:     {int(rate * 100)}%")
            lines.append(f"  Prezzo scontato:   € {unit_disc:>10,.0f}")
        lines.append(f"  {'TOTALE':18} € {total:>10,.0f}")
    else:
        lines.append("  (Indica la quantità per il calcolo del totale e dello sconto.)")
    lines.append("")
    if is_gara:
        lines.append("  Prezzo base — soggetto a capitolato e ribasso d'asta.")
    elif qty and rate > 0:
        lines.append("  Sconto volume applicato direttamente al listino.")
    return "\n".join(lines)


def format_source(filename):
    name = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE)
    name = re.sub(r"^\d{8}-", "", name)
    name = name.replace("_", " ").replace("-", " ")
    name = re.sub(r"\s+", " ", name).strip()
    return name[:90] + ("..." if len(name) > 90 else "")


def answer(question, idx):
    ids = idx["bm25"].top(tokenize(question), TOP_K)
    passages = [(idx["meta"][i], idx["chunks"][i]) for i in ids]
    fonti = sorted({s for s, _ in passages})
    context = "\n\n".join(f"[Fonte: {s}]\n{c}" for s, c in passages)
    out = llm_answer(question, context)
    if out:
        return out, fonti
    lines = []
    for src, txt in passages[:3]:
        clean = " ".join(txt.split())
        excerpt = clean[:450] + ("..." if len(clean) > 450 else "")
        lines.append(f"[{format_source(src)}]\n{excerpt}")
    return "\n\n".join(lines), fonti


def main():
    idx = load_index()
    listino = _load_listino()
    mode = "LLM" if (os.getenv("ANTHROPIC_API_KEY") or os.getenv("OPENAI_API_KEY")) else "estrattiva"
    print(f"Chatbot RAG Engine pronto (modalita: {mode}). Scrivi una domanda, 'exit' per uscire.")
    print("Esempi: preventivo 30 autovelox | domanda normativa | 'exit' per uscire.")
    while True:
        try:
            q = input("\nTu: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            continue
        if q.lower() in ("exit", "quit"):
            break
        intent = detect_intent(q)
        print("\n" + "-" * 60)
        if intent == "pricing":
            print(handle_pricing(q, listino))
        else:
            risposta, fonti = answer(q, idx)
            print(risposta)
            print("\nFonti:")
            for f in fonti:
                print(f"  • {format_source(f)}")
        print("-" * 60)


if __name__ == "__main__":
    main()
