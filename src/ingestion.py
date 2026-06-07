"""Step 1 della pipeline: porta i PDF (decreti + normativa) a testo affidabile e lo spezza in chunk.
PyMuPDF è il primo estrattore (qualità superiore per i decreti MIT); pypdf è il fallback.
Ogni chunk porta il tag 'categoria' (normativa | commerciale) per il filtraggio nel retrieval.
"""
from pathlib import Path
from typing import Iterator
import config


def iter_pdfs(*dirs: Path) -> Iterator[Path]:
    for d in dirs:
        if d.exists():
            yield from sorted(d.rglob("*.pdf"))


def _detect_categoria(path: Path) -> str:
    """Deduce la categoria dal percorso del file."""
    parts = {p.lower() for p in path.parts}
    if "listini" in parts or "commerciale" in parts or "listino" in parts:
        return "commerciale"
    return "normativa"   # decreti MIT e normativa sono entrambi normativa


def _ocr_pdf(path: Path) -> str:
    """OCR per i PDF senza layer di testo. Richiede tesseract + poppler installati."""
    try:
        from pdf2image import convert_from_path
        import pytesseract
    except ImportError:
        return ""
    try:
        pages = convert_from_path(str(path), dpi=200)
    except Exception:
        return ""
    return "\n".join(pytesseract.image_to_string(img, lang="ita") for img in pages)


def extract_text(path: Path) -> str:
    # 1. PyMuPDF — estrattore primario (migliore per decreti italiani, dal collega)
    try:
        import fitz  # pymupdf
        doc = fitz.open(str(path))
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
        if len(text.strip()) >= 50:
            return text
    except Exception:
        pass

    # 2. pypdf — fallback
    import io, sys
    try:
        from pypdf import PdfReader
        old_stderr = sys.stderr
        sys.stderr = io.StringIO()
        try:
            reader = PdfReader(str(path))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        finally:
            sys.stderr = old_stderr
        if len(text.strip()) >= 50:
            return text
    except Exception:
        pass

    # 3. OCR — ultimo tentativo per scansioni pre-2005
    return _ocr_pdf(path)


def chunk_text(text: str, size: int = None, overlap: int = None):
    size = size or config.CHUNK_SIZE
    overlap = overlap or config.CHUNK_OVERLAP
    text = " ".join(text.split())
    chunks, i = [], 0
    step = max(1, size - overlap)
    while i < len(text):
        chunk = text[i:i + size]
        if chunk.strip():
            chunks.append(chunk)
        i += step
    return chunks


def build_documents():
    """Ritorna una lista di chunk: {text, source, chunk, categoria}.

    Cerca in MIT Decreti PDF/ e Normativa/; se assenti, in DATA_DIR (struttura flat).
    """
    dirs = [d for d in (config.DECRETI_DIR, config.NORMATIVA_DIR) if d.exists()]
    if not dirs:
        dirs = [config.DATA_DIR]

    docs = []
    for pdf in iter_pdfs(*dirs):
        categoria = _detect_categoria(pdf)
        text = extract_text(pdf)
        for j, chunk in enumerate(chunk_text(text)):
            docs.append({
                "text": chunk,
                "source": pdf.name,
                "chunk": j,
                "categoria": categoria,
            })
    return docs
