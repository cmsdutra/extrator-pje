"""
OCR de páginas de PDF: orientação, cascata de estratégias e avaliação de qualidade.

Versão enxuta do módulo comum de OCR do cofre (`chaos.pdf`), sem cache.

Módulos:
    tesseract   -> localizar o programa, conferir idiomas, ler imagem (texto + confiança), OSD
    qualidade   -> métricas e aprovação do texto de OCR (inclui confiança média)
    orientacao  -> endireitar a página (OSD; reserva: teste dos 4 ângulos)
    motor       -> OCR de página com cascata de estratégias

Requisitos: PyMuPDF e Pillow + programa `tesseract` com idiomas `por` e `osd`.
O Tesseract é chamado direto (sem pytesseract): uma execução dá texto e confiança.
"""

from .motor import ESTRATEGIAS_PADRAO, Estrategia, ResultadoOCR, ocr_pagina, ocr_paginas
from .tesseract import TesseractIndisponivel

__all__ = [
    "ESTRATEGIAS_PADRAO",
    "Estrategia",
    "ResultadoOCR",
    "TesseractIndisponivel",
    "ocr_pagina",
    "ocr_paginas",
]
