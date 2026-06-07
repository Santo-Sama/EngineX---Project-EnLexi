"""Orchestratore: collega i tre rami (RAG normativo, dati strutturati CSV, listino)
e produce il Quadro Affare finale partendo dal Deal Canvas."""
import config
from src.retriever import Retriever
from src.csv_query import AutoveloxDB
from src.pricing import quote, load_listino
from src.deal_canvas import DealCanvas
from src.llm import LLMClient

# Mappa indicativa soluzione -> codice dispositivo a listino (default per il preventivo).
SOLUZIONE_DEFAULT = {
    "velocita": "AV-FIX",
    "ztl": "ZTL-VARCO",
    "semaforico": "SEM-RED",
    "smart city": "SMART-AN",
}


class SalesAssistant:
    def __init__(self):
        self.retriever = Retriever()
        self.db = AutoveloxDB()
        self.listino = load_listino()
        self.llm = LLMClient()

    # 1. Risposta normativa con RAG + citazioni
    def chiedi_normativa(self, domanda, k=None, system_prompt=None):
        context, results = self.retriever.context(domanda, k=k)
        risposta = self.llm.answer(domanda, context, system_prompt=system_prompt)
        fonti = sorted({m["source"] for m, _ in results})
        return {"risposta": risposta, "fonti": fonti}

    # 2. Dati strutturati: installato per modello/comune
    def installato_per_modello(self, modello):
        return self.db.decreti_per_modello(modello)

    # 3. Preventivo da listino
    def preventivo(self, codice, qta):
        return quote(codice, qta, self.listino)

    # 4. Quadro affare finale (combina canvas + preventivo + nota gara/privato)
    def quadro_affare(self, canvas: DealCanvas, codice_dispositivo=None):
        quadro = {
            "cliente": canvas.cliente,
            "tipo_trattativa": canvas.tipo_trattativa,
            "soluzione": canvas.soluzione,
            "quantita": canvas.quantita,
            "contesto": canvas.contesto,
            "servizi": canvas.servizi,
        }
        codice = codice_dispositivo or SOLUZIONE_DEFAULT.get(
            (canvas.soluzione or "").lower().strip())
        if codice and canvas.quantita:
            quadro["preventivo"] = self.preventivo(codice, int(canvas.quantita))
        if canvas.tipo_trattativa == "gara":
            quadro["nota_prezzo"] = "Prezzo base; finale soggetto a capitolato e ribasso d'asta."
            quadro["scadenza"] = canvas.scadenza
        else:
            quadro["nota_prezzo"] = "Sconto volume applicato direttamente al listino."
        return quadro
