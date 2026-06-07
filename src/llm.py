"""Step 5 della pipeline: generazione della risposta ANCORATA al contesto recuperato.
Provider intercambiabile (openai/anthropic/none)."""
import config

# Usato dal CLI (main.py chat): il modello risponde alla domanda
SYSTEM_PROMPT = """Sei l'assistente commerciale di Engine S.p.A., azienda di sistemi di \
traffic enforcement e smart city, rivolto al personale Sales/Pre-Sales.

Regole tassative:
- Rispondi SOLO sulla base del CONTESTO normativo fornito. Non inventare decreti, numeri o date.
- Cita sempre la fonte tra parentesi, es. (Fonte: <nome file>).
- Se il contesto non contiene la risposta, dichiara: "Non ho informazioni affidabili su questo \
punto" e invita a verificare la fonte primaria. Non riempire le lacune con supposizioni.
- Se la domanda e' ambigua, fai prima una domanda di chiarimento.
Rispondi in italiano, in modo conciso e professionale."""

# Usato dall'API: il modello formatta soltanto i passaggi estratti dal RAG
FORMATTER_PROMPT = """Sei un redattore tecnico specializzato in normativa italiana \
sul traffic enforcement. Ricevi passaggi estratti automaticamente da documenti ufficiali.

Il tuo unico compito è presentarli in italiano chiaro, sintetico e professionale.

Regole assolute:
- Riporta SOLO le informazioni presenti nei passaggi. Non aggiungere nulla di tuo.
- Mantieni tutti i dettagli: numeri, date, articoli di legge, denominazioni ufficiali.
- Dopo ogni informazione cita la fonte: (Fonte: <nome file>).
- Se ci sono più passaggi, raggruppa per tema evitando ripetizioni.
- Se nessun passaggio è pertinente scrivi soltanto: "Nessun documento pertinente trovato."
- Rispondi sempre in italiano."""


class LLMClient:
    def __init__(self):
        self.provider = config.LLM_PROVIDER
        if self.provider == "openai":
            from openai import OpenAI
            self.client = OpenAI()
        elif self.provider == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic()
        elif self.provider == "none":
            self.client = None
        else:
            raise ValueError(f"LLM_PROVIDER non valido: {self.provider}")

    def is_on_topic(self, message: str) -> bool:
        """Verifica con LLM se la domanda riguarda il dominio traffic enforcement.
        Fallback a True (lascia passare) se LLM non disponibile."""
        if self.provider == "none" or self.client is None:
            return True  # senza LLM usa solo il regex esterno
        prompt = (
            "Answer ONLY with YES or NO, no other text.\n"
            "Is the following question related to: speed cameras (autovelox), "
            "ZTL traffic zones, Italian road regulations, MIT homologation decrees, "
            "traffic enforcement devices, or sales/quotes for these products?\n\n"
            f"Question: {message}"
        )
        try:
            if self.provider == "openai":
                resp = self.client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=3,
                    temperature=0,
                )
                return resp.choices[0].message.content.strip().upper().startswith("Y")
            resp = self.client.messages.create(
                model=config.ANTHROPIC_MODEL,
                max_tokens=3,
                messages=[{"role": "user", "content": prompt}],
            )
            return resp.content[0].text.strip().upper().startswith("Y")
        except Exception:
            return True  # in caso di errore lascia passare

    def answer(self, question, context, system_prompt=None):
        sys = system_prompt or SYSTEM_PROMPT
        prompt = f"CONTESTO:\n{context}\n\nDOMANDA: {question}"
        if self.provider == "none":
            return "[Modalita senza LLM] Passaggi piu' pertinenti recuperati:\n\n" + context
        if self.provider == "openai":
            resp = self.client.chat.completions.create(
                model=config.OPENAI_MODEL,
                messages=[{"role": "system", "content": sys},
                          {"role": "user", "content": prompt}],
                temperature=0,
            )
            return resp.choices[0].message.content
        resp = self.client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=1024,
            system=sys,
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.content[0].text
