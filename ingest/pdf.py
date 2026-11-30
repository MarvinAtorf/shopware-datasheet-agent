"""Turn a datasheet PDF into plain text."""

from pathlib import Path

import pdfplumber


class IngestError(RuntimeError):
    """Raised when a PDF cannot be read as text."""


def extract_text(path: Path) -> str:
    """Return the text of every page, in page order."""
    try:
        with pdfplumber.open(path) as pdf:
            pages = [(page.extract_text() or "") for page in pdf.pages]
    except Exception as exc:
        # pdfminer raises several parser errors for a file that is not a PDF.
        raise IngestError(f"Cannot read PDF {path}: {exc}") from exc
    text = "\n\n".join(page.strip() for page in pages if page.strip()).strip()
    if not text:
        raise IngestError(f"PDF {path} contains no extractable text.")
    return text
