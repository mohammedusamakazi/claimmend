"""Text from PDF notes: the embedded text layer first, OCR (Tesseract, Arabic + English) for scans.

Imports are lazy so the core and its tests run without PyMuPDF or Tesseract installed.
"""

from __future__ import annotations

MIN_TEXT_CHARS = 20  # a page with less text than this is treated as a scan


def pdf_pages(data: bytes, ocr_languages: str = "ara+eng") -> list[str]:
    import fitz  # PyMuPDF

    pages: list[str] = []
    with fitz.open(stream=data, filetype="pdf") as document:
        for page in document:
            text = page.get_text("text").strip()
            if len(text) < MIN_TEXT_CHARS:
                text = _ocr(page, ocr_languages)
            pages.append(text)
    return pages


def _ocr(page: object, languages: str) -> str:
    import io

    import pytesseract
    from PIL import Image

    pixmap = page.get_pixmap(dpi=300)  # type: ignore[attr-defined]
    image = Image.open(io.BytesIO(pixmap.tobytes("png")))
    return str(pytesseract.image_to_string(image, lang=languages)).strip()
