import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
DECRETI_DIR = DATA_DIR / "MIT Decreti PDF"
NORMATIVA_DIR = DATA_DIR / "Normativa"
CSV_AUTOVELOX = DATA_DIR / "Elenco autovelox MIT.csv"
LISTINO_PATH = DATA_DIR / "Listino_Engine_indicativo.xlsx"
INDEX_DIR = Path(os.getenv("INDEX_DIR", BASE_DIR / "index"))

# --- Chunking ---
CHUNK_SIZE = 1000        # caratteri per blocco
CHUNK_OVERLAP = 150      # sovrapposizione tra blocchi consecutivi

# --- Embedding: "local" (offline, multilingua) | "openai" ---
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "local")
LOCAL_EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"  # 384-dim, veloce su CPU
OPENAI_EMBED_MODEL = "text-embedding-3-small"

# --- Vector store: ChromaDB (persistente, HNSW) ---
CHROMA_DB_PATH = str(BASE_DIR / "chroma_db")
CHROMA_COLLECTION = "engine_knowledge_base"

# --- LLM: "openai" | "anthropic" | "none" (solo retrieval, nessuna generazione) ---
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "none")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest")

TOP_K = 8

# --- Sconti volume: unica fonte di verita, allineata al listino xlsx ---
# (quantita_minima, sconto). Lo sconto scatta oltre i 5 dispositivi.
DISCOUNT_TIERS = [
    (1, 0.00),
    (6, 0.08),
    (16, 0.12),
    (31, 0.15),
    (51, 0.20),
]
