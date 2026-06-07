"""Esperienza AI: l'assistente non risponde solo, RACCOGLIE.
Il Deal Canvas e' la scheda dei campi da riempire con domande mirate.
Il campo 'tipo_trattativa' biforca il comportamento (gara vs privato)."""
from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class DealCanvas:
    cliente: Optional[str] = None
    tipo_trattativa: Optional[str] = None    # "gara" | "privato"
    soluzione: Optional[str] = None          # velocita | ztl | semaforico | smart city
    quantita: Optional[int] = None
    contesto: Optional[str] = None           # tipo strada, limite, presidiato...
    servizi: Optional[str] = None
    tempistiche: Optional[str] = None
    capitolato: Optional[str] = None         # solo gara
    scadenza: Optional[str] = None           # solo gara

    def missing(self):
        base = ["cliente", "tipo_trattativa", "soluzione", "quantita", "contesto"]
        m = [f for f in base if getattr(self, f) in (None, "")]
        if self.tipo_trattativa == "gara":
            m += [f for f in ("capitolato", "scadenza") if getattr(self, f) in (None, "")]
        return m

    def is_complete(self):
        return not self.missing()

    def to_dict(self):
        return asdict(self)


QUESTIONS = {
    "cliente": "Di quale cliente si tratta (Comune / ente)?",
    "tipo_trattativa": "E' una gara d'appalto o un'offerta privata / affidamento diretto?",
    "soluzione": "Che soluzione serve: controllo velocita, ZTL, semaforico o smart city?",
    "quantita": "Quanti dispositivi sono previsti?",
    "contesto": "Dove vanno installati (tipo di strada, limite, presidiato o non presidiato)?",
    "servizi": "Servono anche manutenzione, taratura, software verbali o formazione?",
    "tempistiche": "Ci sono vincoli di tempistica?",
    "capitolato": "E' disponibile il capitolato di gara da analizzare?",
    "scadenza": "Qual e' la scadenza per la presentazione dell'offerta?",
}


def next_question(canvas: DealCanvas):
    m = canvas.missing()
    if not m:
        return None
    field = m[0]
    return field, QUESTIONS[field]
