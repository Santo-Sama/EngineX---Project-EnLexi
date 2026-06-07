from ddgs import DDGS

queries = [
    "autovelox fisso gara appalto comune Bari bando fornitura 2024 2025",
    "autovelox rilevazione velocita azienda Italia sicurezza stradale sistema fornitura comune",
]

JUNK = {"treccani.it", "dizionari.corriere.it", "wikipedia.org", "shopify.com"}

with DDGS() as ddgs:
    for q in queries:
        print(f"\nQuery: {q[:70]}")
        hits = list(ddgs.text(q, max_results=4))
        for h in hits:
            url = h.get("href", "")
            skip = any(d in url for d in JUNK)
            mark = "[SKIP]" if skip else "[OK]  "
            print(f"  {mark} {h.get('title','')[:75]}")
            print(f"         {url}")
