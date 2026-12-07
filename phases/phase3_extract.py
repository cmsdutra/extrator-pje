"""
Fase 3 — Extração Nativa de Texto e Triagem de Qualidade

Para cada sub-documento (fitz.Document), tenta extrair o texto nativo página
a página. Cada página passa por duas verificações:

  1. Volume mínimo: quantidade de caracteres alfanuméricos >= MIN_ALPHANUM_CHARS
  2. Legibilidade: proporção de caracteres alfanuméricos / total >= MIN_LEGIBLE_RATIO

Páginas aprovadas têm seu texto acumulado.
Páginas reprovadas são marcadas para OCR (Fase 4).

Retorno por peça:
  {
    "texto_nativo": str,          # texto das páginas aprovadas (pode ser parcial)
    "paginas_ocr": list[int],     # índices 0-based das páginas que precisam de OCR
    "aprovadas": int,
    "reprovadas": int,
  }
"""

import re
import sys
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import MIN_ALPHANUM_CHARS, MIN_LEGIBLE_RATIO
from logger import get_logger

log = get_logger(__name__)

_alphanum_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]")


def _avaliar_pagina(texto: str) -> tuple[bool, float]:
    """
    Retorna (aprovada, ratio_legivel).
    aprovada = True se o texto passa nos dois critérios de qualidade.
    """
    if not texto:
        return False, 0.0

    total = len(texto)
    alfanum = len(_alphanum_re.findall(texto))

    if alfanum < MIN_ALPHANUM_CHARS:
        return False, alfanum / total if total else 0.0

    ratio = alfanum / total
    return ratio >= MIN_LEGIBLE_RATIO, ratio


def extrair_peca(num: str, subdoc: fitz.Document) -> dict:
    """
    Extrai texto nativo de um sub-documento e classifica suas páginas.

    Parâmetros
    ----------
    num    : identificador da peça (para logging)
    subdoc : fitz.Document com as páginas da peça

    Retorno
    -------
    dict com texto_nativo, paginas_ocr, aprovadas, reprovadas
    """
    partes_texto = []
    paginas_ocr = []
    aprovadas = 0
    reprovadas = 0

    for idx in range(subdoc.page_count):
        page = subdoc[idx]
        texto = page.get_text("text")
        ok, ratio = _avaliar_pagina(texto)

        if ok:
            partes_texto.append(texto)
            aprovadas += 1
            log.debug(
                "Extração | Peça %s | pág. %d | APROVADA | ratio=%.2f",
                num, idx + 1, ratio,
            )
        else:
            paginas_ocr.append(idx)
            reprovadas += 1
            log.debug(
                "Extração | Peça %s | pág. %d | REPROVADA → OCR | ratio=%.2f",
                num, idx + 1, ratio,
            )

    return {
        "texto_nativo": "".join(partes_texto),
        "paginas_ocr": paginas_ocr,
        "aprovadas": aprovadas,
        "reprovadas": reprovadas,
    }


def executar(pecas_docs: dict) -> dict:
    """
    Itera sobre {num: fitz.Document} e executa a extração em cada peça.

    Parâmetros
    ----------
    pecas_docs : dict {num: fitz.Document}

    Retorno
    -------
    dict {num: resultado_extracao}
    """
    log.info("Fase 3 | Iniciando extração nativa — %d peças", len(pecas_docs))

    resultados = {}
    total_aprovadas = 0
    total_reprovadas = 0

    for num, subdoc in pecas_docs.items():
        resultado = extrair_peca(num, subdoc)
        resultados[num] = resultado
        total_aprovadas += resultado["aprovadas"]
        total_reprovadas += resultado["reprovadas"]

        if resultado["reprovadas"] > 0:
            log.warning(
                "Fase 3 | Peça %s | %d pág(s) necessitam OCR: %s",
                num,
                resultado["reprovadas"],
                resultado["paginas_ocr"],
            )

    taxa = total_aprovadas / (total_aprovadas + total_reprovadas) if (total_aprovadas + total_reprovadas) > 0 else 0
    log.info(
        "Fase 3 | Concluída — aprovadas=%d | OCR=%d | taxa_aprovação=%.1f%%",
        total_aprovadas,
        total_reprovadas,
        taxa * 100,
    )

    return resultados
