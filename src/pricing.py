"""Ramo prezzi: applica la logica di sconto volume e costruisce il preventivo
leggendo il listino xlsx. Le fasce di sconto vivono in config.DISCOUNT_TIERS."""
from pathlib import Path
import config

try:
    from openpyxl import load_workbook
except ImportError:
    load_workbook = None


def discount_for_qty(qty: int) -> float:
    rate = 0.0
    for min_qty, r in config.DISCOUNT_TIERS:
        if qty >= min_qty:
            rate = r
    return rate


def load_listino(path: Path = None):
    """Ritorna {codice: {prodotto, categoria, prezzo}}."""
    path = path or config.LISTINO_PATH
    listino = {}
    if load_workbook is None or not Path(path).exists():
        return listino
    wb = load_workbook(path, data_only=True)
    ws = wb["Listino dispositivi"]
    seen_header = False
    for row in ws.iter_rows(values_only=True):
        if row and row[0] == "Codice":
            seen_header = True
            continue
        if seen_header and row and row[0] and row[3] is not None:
            listino[str(row[0])] = {"prodotto": row[1], "categoria": row[2], "prezzo": row[3]}
    return listino


def quote(device_code, qty, listino=None):
    listino = listino if listino is not None else load_listino()
    item = listino.get(device_code)
    if item is None:
        return {"errore": f"codice '{device_code}' non a listino"}
    unit = float(item["prezzo"])
    rate = discount_for_qty(int(qty))
    unit_disc = unit * (1 - rate)
    return {
        "prodotto": item["prodotto"],
        "quantita": int(qty),
        "prezzo_unitario": unit,
        "sconto": rate,
        "prezzo_unitario_scontato": round(unit_disc, 2),
        "totale": round(unit_disc * int(qty), 2),
    }
