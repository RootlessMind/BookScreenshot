"""Optional OCR module: reads the text of captured pages (printed Persian books).

Nothing here is bundled with the program. The packages and models are downloaded on request
into `Modules/ocr`, and the reading runs in a separate process (see `worker.py`), so a heavy
or failing OCR job can never take the program down and can always be canceled.
"""

from .module import OcrModule

__all__ = ["OcrModule"]
