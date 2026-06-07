"""Ramo dati strutturati: il CSV degli autovelox installati NON va nel RAG,
si interroga come tabella (pandas). Risponde a domande tipo:
'quali Comuni usano il modello X e con quale decreto?'."""
import pandas as pd
import config


_REQUIRED_COLS = {"Comune (provincia)", "Marca", "Modello", "Decreto", "Data Decreto", "Tipo"}

def load_autovelox():
    try:
        df = pd.read_csv(config.CSV_AUTOVELOX, sep=";", dtype=str, encoding="utf-8-sig")
        df.columns = [c.strip() for c in df.columns]
        if not _REQUIRED_COLS.issubset(set(df.columns)):
            raise ValueError(f"Colonne attese non trovate. Trovate: {list(df.columns)[:5]}")
        return df.fillna("")
    except Exception as exc:
        print(f"[WARN] CSV autovelox non leggibile ({exc}). Database installato disabilitato.")
        return pd.DataFrame(columns=list(_REQUIRED_COLS))


class AutoveloxDB:
    def __init__(self):
        self.df = load_autovelox()

    def by_comune(self, comune):
        m = self.df["Comune (provincia)"].str.contains(comune, case=False, na=False)
        return self.df[m]

    def by_modello(self, testo):
        m = (self.df["Marca"].str.contains(testo, case=False, na=False) |
             self.df["Modello"].str.contains(testo, case=False, na=False))
        return self.df[m]

    def decreti_per_modello(self, modello):
        sub = self.by_modello(modello)
        return sub[["Marca", "Modello", "Decreto", "Data Decreto"]].drop_duplicates()

    def riepilogo_tipi(self):
        return self.df["Tipo"].value_counts()
