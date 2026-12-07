"""
Fase 4 — Reconhecimento Óptico de Caracteres (OCR)

Processa as páginas marcadas pela Fase 3 como digitalizadas.
Pipeline por página: PDF → imagem (pdf2image) → texto (pytesseract).

Para evitar gargalos, o processamento é paralelo via multiprocessing.Pool.
Arquivos temporários de imagem são limpos após cada página.

Retorno: dict {num: texto_ocr} — apenas para peças que tinham páginas OCR.
O texto é depois mesclado com o texto nativo pela Fase 5.
"""

import sys
import tempfile
from multiprocessing import Pool, cpu_count
from pathlib import Path

import pymupdf as fitz  # PyMuPDF
import pytesseract
from pdf2image import convert_from_bytes

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import OCR_DPI, OCR_TIMEOUT_SECONDS, TESSERACT_LANG
from logger import get_logger

log = get_logger(__name__)


def _ocr_pagina(args: tuple) -> tuple[int, str]:
    """
    Função worker para multiprocessing.
    Recebe (idx_pagina, bytes_pdf_pagina_unica) e retorna (idx, texto).
    Executada em processo separado — não usar o logger diretamente aqui.
    """
    idx, pdf_bytes = args
    try:
        imagens = convert_from_bytes(pdf_bytes, dpi=OCR_DPI)
        if not imagens:
            return idx, ""
        texto = pytesseract.image_to_string(
            imagens[0],
            lang=TESSERACT_LANG,
            timeout=OCR_TIMEOUT_SECONDS,
        )
        return idx, texto
    except Exception as exc:  # noqa: BLE001
        return idx, f"[ERRO OCR pág {idx+1}: {exc}]"


def _extrair_pagina_bytes(subdoc: fitz.Document, idx: int) -> bytes:
    """Cria um PDF de página única em bytes para enviar ao worker."""
    temp = fitz.open()
    temp.insert_pdf(subdoc, from_page=idx, to_page=idx)
    data = temp.tobytes()
    temp.close()
    return data


def processar_peca_ocr(num: str, subdoc: fitz.Document, paginas_ocr: list[int]) -> str:
    """
    Aplica OCR nas páginas indicadas de um sub-documento.
    Usa Pool com até cpu_count() workers.

    Retorna o texto concatenado das páginas OCR, na ordem original.
    """
    if not paginas_ocr:
        return ""

    log.info(
        "Fase 4 | Peça %s | OCR em %d página(s): %s",
        num,
        len(paginas_ocr),
        [p + 1 for p in paginas_ocr],
    )

    # Preparar argumentos: serializar cada página como bytes antes do fork
    args = [
        (idx, _extrair_pagina_bytes(subdoc, idx))
        for idx in paginas_ocr
    ]

    workers = min(len(paginas_ocr), cpu_count())
    resultados_pagina = {}

    with Pool(processes=workers) as pool:
        for idx, texto in pool.imap_unordered(_ocr_pagina, args):
            palavras = len(texto.split()) if texto else 0
            if texto.startswith("[ERRO"):
                log.error("Fase 4 | Peça %s | pág. %d | %s", num, idx + 1, texto)
            else:
                log.debug(
                    "Fase 4 | Peça %s | pág. %d | %d palavras extraídas",
                    num, idx + 1, palavras,
                )
            resultados_pagina[idx] = texto

    # Reordenar pelo índice original da página
    texto_final = "\n".join(resultados_pagina[idx] for idx in sorted(resultados_pagina))
    return texto_final


def executar(pecas_docs: dict, resultados_fase3: dict) -> dict:
    """
    Para cada peça com páginas OCR pendentes, aplica o processamento visual.

    Parâmetros
    ----------
    pecas_docs      : dict {num: fitz.Document}
    resultados_fase3: dict retornado pela Fase 3

    Retorno
    -------
    dict {num: texto_ocr}  — apenas peças com páginas OCR
    """
    pecas_com_ocr = {
        num: res
        for num, res in resultados_fase3.items()
        if res["paginas_ocr"]
    }

    if not pecas_com_ocr:
        log.info("Fase 4 | Nenhuma página requer OCR — fase ignorada.")
        return {}

    log.info(
        "Fase 4 | Iniciando OCR — %d peça(s) com páginas digitalizadas",
        len(pecas_com_ocr),
    )

    textos_ocr = {}
    for num, res in pecas_com_ocr.items():
        subdoc = pecas_docs[num]
        textos_ocr[num] = processar_peca_ocr(num, subdoc, res["paginas_ocr"])

    log.info("Fase 4 | OCR concluído — %d peça(s) processadas", len(textos_ocr))
    return textos_ocr
