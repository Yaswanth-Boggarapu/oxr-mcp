"""Count pages before uploading, so an over-limit file fails with a useful message."""

from io import BytesIO
from pathlib import Path


def count_pages(data: bytes, name: str) -> int | None:
    """Pages in a PDF, 1 for a single image, None when the count isn't knowable."""
    suffix = Path(name).suffix.lower()
    if suffix in {".tif", ".tiff"}:
        return None  # may hold several frames; let the service decide
    if suffix != ".pdf":
        return 1
    try:
        from pypdf import PdfReader

        return len(PdfReader(BytesIO(data), strict=False).pages)
    except Exception:  # encrypted, damaged or odd PDFs: don't block, let the service judge
        return None
