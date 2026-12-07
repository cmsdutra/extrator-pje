"""
Fase 4 — Reconhecimento Óptico de Caracteres (OCR)

Processa as páginas marcadas pela Fase 3 como digitalizadas.
Pipeline por página: PDF → imagem (pdf2image) → texto (pytesseract).

Para evitar gargalos, o processamento é paralelo via multiprocessing.Pool.

Cada página passa por uma autochecagem simples (volume e legibilidade, os
mesmos critérios da triagem nativa): aprovada → "resolvido"; reprovada →
"pendente", com o texto obtido precedido de um marcador [ALERTA OCR ...].
Páginas pendentes são renderizadas pelo main.py para leitura por visão.

Retorno: texto por página (na ordem) e o diagnóstico da autochecagem.
O texto é depois mesclado com o texto nativo pela Fase 5.
"""

import re
import sys
from multiprocessing import Pool, cpu_count
from pathlib import Path

import pymupdf as fitz  # PyMuPDF
import pytesseract
from pdf2image import convert_from_bytes

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import (
    MIN_ALPHANUM_CHARS,
    MIN_LEGIBLE_RATIO,
    OCR_DPI,
    OCR_TIMEOUT_SECONDS,
    TESSERACT_LANG,
)
from logger import get_logger

log = get_logger(__name__)

_alphanum_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]")


def _ocr_pagina(args: tuple) -> tuple[int, str, str | None]:
    """
    Função worker para multiprocessing.
    Recebe (idx_pagina, bytes_pdf_pagina_unica) e retorna (idx, texto, erro).
    Executada em processo separado — não usar o logger diretamente aqui.
    """
    idx, pdf_bytes = args
    try:
        imagens = convert_from_bytes(pdf_bytes, dpi=OCR_DPI)
        if not imagens:
            return idx, "", None
        texto = pytesseract.image_to_string(
            imagens[0],
            lang=TESSERACT_LANG,
            timeout=OCR_TIMEOUT_SECONDS,
        )
        return idx, texto, None
    except Exception as exc:  # noqa: BLE001
        return idx, "", f"{type(exc).__name__}: {exc}"


def _extrair_pagina_bytes(doc: fitz.Document, pagina_absoluta: int) -> bytes:
    """Cria um PDF de página única em bytes para enviar ao worker."""
    temp = fitz.open()
    temp.insert_pdf(doc, from_page=pagina_absoluta, to_page=pagina_absoluta)
    data = temp.tobytes()
    temp.close()
    return data


def _avaliar_ocr(texto: str) -> dict:
    """Métricas e motivos de reprovação do texto de OCR de uma página."""
    total = len(texto)
    alfanum = len(_alphanum_re.findall(texto))
    ratio = alfanum / total if total else 0.0
    motivos = []
    if alfanum < MIN_ALPHANUM_CHARS:
        motivos.append("poucos_caracteres")
    if total and ratio < MIN_LEGIBLE_RATIO:
        motivos.append("baixa_legibilidade")
    return {
        "chars": total,
        "alfanum": alfanum,
        "ratio_legivel": round(ratio, 3),
        "motivos": motivos,
    }


def _resultado_pagina(idx: int, texto: str, erro: str | None) -> tuple[str, dict]:
    """Aplica a autochecagem e devolve (texto_final, diagnóstico) da página."""
    if erro:
        return (
            f"[ERRO OCR pág {idx+1}: {erro}]",
            {"pagina": idx + 1, "status": "pendente", "qualidade": {}, "erro": erro},
        )

    qualidade = _avaliar_ocr(texto)
    diagnostico = {
        "pagina": idx + 1,
        "status": "pendente" if qualidade["motivos"] else "resolvido",
        "qualidade": qualidade,
        "erro": None,
    }
    if not qualidade["motivos"]:
        return texto, diagnostico
    if texto.strip():
        motivos = ", ".join(qualidade["motivos"])
        return (
            f"[ALERTA OCR pág {idx+1}: autochecagem não aprovou o texto; "
            f"motivos={motivos}]\n{texto}",
            diagnostico,
        )
    return f"[ERRO OCR pág {idx+1}: nenhum texto reconhecido]", diagnostico


def processar_peca_ocr(
    num: str,
    doc: fitz.Document,
    paginas_ocr: list[int],
    pagina_inicial_absoluta: int = 0,
) -> tuple[str, dict, dict[int, str]]:
    """
    Aplica OCR nas páginas indicadas de uma peça.

    Parâmetros
    ----------
    num                     : ID da peça (para logging)
    doc                     : PDF completo, já aberto
    paginas_ocr             : índices 0-based das páginas, relativos à peça
    pagina_inicial_absoluta : índice 0-based da 1ª página da peça no PDF

    Retorno
    -------
    (texto_concatenado, diagnostico, {idx_relativo: texto_da_pagina})

    diagnostico = {"status": "resolvido"|"pendente"|"nao_necessario",
                   "pendentes": int, "paginas": [ {pagina, status, ...} ]}
    """
    if not paginas_ocr:
        return "", {"status": "nao_necessario", "pendentes": 0, "paginas": []}, {}

    log.info(
        "Fase 4 | Peça %s | OCR em %d página(s): %s",
        num,
        len(paginas_ocr),
        [p + 1 for p in paginas_ocr],
    )

    # Preparar argumentos: serializar cada página como bytes antes do fork
    args = [
        (idx, _extrair_pagina_bytes(doc, pagina_inicial_absoluta + idx))
        for idx in paginas_ocr
    ]

    workers = min(len(paginas_ocr), cpu_count())
    textos: dict[int, str] = {}
    diagnosticos: dict[int, dict] = {}

    with Pool(processes=workers) as pool:
        for idx, texto, erro in pool.imap_unordered(_ocr_pagina, args):
            texto_final, diagnostico = _resultado_pagina(idx, texto, erro)
            textos[idx] = texto_final
            diagnosticos[idx] = diagnostico
            if diagnostico["status"] == "pendente":
                log.error("Fase 4 | Peça %s | pág. %d | %s", num, idx + 1,
                          texto_final.splitlines()[0])
            else:
                log.debug(
                    "Fase 4 | Peça %s | pág. %d | %d palavras extraídas",
                    num, idx + 1, len(texto_final.split()),
                )

    ordem = sorted(textos)
    pendentes = sum(1 for d in diagnosticos.values() if d["status"] == "pendente")
    diagnostico = {
        "status": "pendente" if pendentes else "resolvido",
        "pendentes": pendentes,
        "paginas": [diagnosticos[idx] for idx in ordem],
    }
    texto_final = "\n".join(textos[idx] for idx in ordem)
    return texto_final, diagnostico, textos
