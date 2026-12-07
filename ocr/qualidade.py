"""Avaliação do texto saído do OCR: aproveitável ou não.

Critérios
---------
Os três primeiros medem volume e legibilidade (como a triagem da Fase 3). O
quarto, confiança média do Tesseract, foi acrescentado porque texto girado ou
"lido" de uma foto passa nos três primeiros (é cheio de letras) e era aprovado
como se fosse a peça. Calibração (2026-11-20, corpus de PDFs reais do PJe e do CNIS):
texto bom teve confiança média de 88 a 96; lixo, de 13 a 40. Limite: 60.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

MIN_ALFANUM = 50
MIN_PALAVRAS = 8
MIN_RATIO_LEGIVEL = 0.55
MIN_CONFIANCA = 60.0

_ALFANUM = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]")


@dataclass(frozen=True)
class Qualidade:
    """Métricas do texto e o veredito."""

    aprovado: bool
    motivos: tuple[str, ...]
    caracteres: int
    alfanum: int
    palavras: int
    ratio_legivel: float
    confianca: float
    score: float  # para escolher a melhor tentativa quando nenhuma é aprovada

    def como_dict(self) -> dict:
        dados = asdict(self)
        dados["motivos"] = list(self.motivos)
        return dados


def avaliar(texto: str, confianca: float) -> Qualidade:
    """Avalia um texto de OCR com a confiança média devolvida pelo Tesseract."""
    texto = texto or ""
    total = len(texto)
    alfanum = len(_ALFANUM.findall(texto))
    palavras = len(texto.split())
    ratio = alfanum / total if total else 0.0
    motivos = []
    if alfanum < MIN_ALFANUM:
        motivos.append("poucos_caracteres")
    if palavras < MIN_PALAVRAS:
        motivos.append("poucas_palavras")
    if ratio < MIN_RATIO_LEGIVEL:
        motivos.append("baixa_legibilidade")
    if confianca < MIN_CONFIANCA:
        motivos.append("baixa_confianca")
    score = ((alfanum * ratio) + (palavras * 5)) * (confianca / 100)
    return Qualidade(not motivos, tuple(motivos), total, alfanum, palavras,
                     round(ratio, 3), confianca, round(score, 1))
