"""OCR de páginas de PDF com orientação, cascata de estratégias e avaliação.

Para cada página: renderiza, endireita (uma vez, `orientacao.detectar`), e tenta
as estratégias em ordem (DPI × pré-processamento × modo de segmentação) até a
primeira aprovada por `qualidade.avaliar`. Nenhuma aprovada → devolve a melhor
tentativa com `aprovado=False`: quem chama decide (ex.: pendência para leitura
visual do agente).

Desistência antecipada: página sem texto reconhecível (foto, documento de
identidade, ruído) reprovaria em todas as 27 estratégias, ao custo de ~100 s.
Se a melhor confiança ainda está abaixo de `LIMITE_DESISTENCIA`, ou o melhor
texto útil tem menos de `MIN_ALFANUM_DESISTENCIA` caracteres, a cascata para:
depois das 3 primeiras tentativas quando o OSD falhou (indício de pouco texto),
ou depois do primeiro grupo de DPI quando o OSD reconheceu texto. Calibração
(2026-11-20): foto ≤ 31 em todas as 27; página de baixa qualidade legível chega
a 68 já na 3ª tentativa.

Texto útil: com `limpar`, a avaliação usa o texto sem o ruído informado
(ex.: cabeçalho e rodapé do PJe impressos sobre a página). Sem isso, uma foto
com cabeçalho do PJe tinha confiança alta (o cabeçalho é lido com nitidez) e
nunca disparava a desistência; o texto devolvido continua sendo o lido.

A cascata padrão é DPI 300/400/250 × 3 pré-processamentos × psm 6/3/11. A Fase 4
monta a sua a partir de config.py e a passa em `estrategias`.

Várias páginas → `ocr_paginas`, em paralelo por threads: o trabalho pesado
roda no processo externo do Tesseract (limitado a 1 thread cada, ver
`tesseract._executar`), então threads bastam e evitam o `multiprocessing`, que
no Python 3.14 (forkserver/spawn) quebra fora de script com guarda `__main__`.
"""

from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import pymupdf
from PIL import Image, ImageFilter, ImageOps

from . import orientacao, tesseract
from .qualidade import Qualidade, avaliar

PREPROCESSAMENTOS = ("original", "grayscale_autocontrast", "binary")

#: Confiança média abaixo da qual a página é dada como sem texto reconhecível (ver docstring).
LIMITE_DESISTENCIA = 35.0
#: Caracteres alfanuméricos úteis abaixo dos quais a página é dada como sem texto (ver docstring).
MIN_ALFANUM_DESISTENCIA = 15
#: Tentativas antes de desistir quando o OSD falhou.
TENTATIVAS_ANTES_DE_DESISTIR_SEM_OSD = 3


@dataclass(frozen=True)
class Estrategia:
    """Uma combinação de resolução, pré-processamento e modo de segmentação do Tesseract."""

    dpi: int
    preprocessamento: str
    psm: int


#: DPI 300/400/250 × 3 pré-processamentos × psm 6/3/11.
ESTRATEGIAS_PADRAO = tuple(Estrategia(d, p, s) for d in (300, 400, 250) for p in PREPROCESSAMENTOS for s in (6, 3, 11))


@dataclass
class ResultadoOCR:
    """Melhor leitura de uma página."""

    texto: str
    aprovado: bool
    qualidade: Qualidade
    estrategia: Estrategia
    angulo: int
    metodo_angulo: str
    tentativas: int
    desistiu: bool = False  # cascata interrompida por falta de texto reconhecível

    def como_dict(self) -> dict:
        return {"texto": self.texto, "aprovado": self.aprovado, "qualidade": self.qualidade.como_dict(),
                "estrategia": asdict(self.estrategia), "angulo": self.angulo,
                "metodo_angulo": self.metodo_angulo, "tentativas": self.tentativas, "desistiu": self.desistiu}


def renderizar(pagina: pymupdf.Page, dpi: int) -> Image.Image:
    """Imagem RGB da página na resolução pedida."""
    return Image.open(io.BytesIO(pagina.get_pixmap(dpi=dpi).tobytes("png"))).convert("RGB")


def preprocessar(img: Image.Image, modo: str) -> Image.Image:
    """Transformações simples antes do OCR."""
    if modo == "original":
        return img
    cinza = ImageOps.autocontrast(ImageOps.grayscale(img))
    if modo == "grayscale_autocontrast":
        return cinza.filter(ImageFilter.SHARPEN)
    if modo == "binary":
        return cinza.point(lambda px: 255 if px > 180 else 0, mode="1")
    raise ValueError(f"Pré-processamento desconhecido: {modo!r} (aceitos: {', '.join(PREPROCESSAMENTOS)})")


def ocr_pagina(caminho: str | Path, indice: int, idioma: str = "por",
               estrategias: tuple[Estrategia, ...] = ESTRATEGIAS_PADRAO, angulo: int | None = None,
               timeout: int = tesseract.TIMEOUT_PADRAO,
               limpar: Callable[[str], str] | None = None) -> ResultadoOCR:
    """OCR de uma página (`indice` começa em 0).

    `angulo` fixa a orientação (pula a detecção); None = detectar.
    `timeout` limita cada execução do Tesseract, em segundos.
    `limpar` remove ruído do texto antes da avaliação (ver docstring do módulo).
    """
    if not estrategias:
        raise ValueError("Informe ao menos uma estratégia de OCR.")
    with pymupdf.open(caminho) as doc:
        pagina = doc[indice]
        renders: dict[int, Image.Image] = {}
        metodo = "informado"
        melhor: ResultadoOCR | None = None
        for n, est in enumerate(estrategias, 1):
            sem_texto = melhor is not None and (
                melhor.qualidade.confianca < LIMITE_DESISTENCIA
                or melhor.qualidade.alfanum < MIN_ALFANUM_DESISTENCIA)
            if sem_texto and (
                    (metodo != "osd" and n > TENTATIVAS_ANTES_DE_DESISTIR_SEM_OSD)
                    or (est.dpi not in renders and len(renders) >= 1)):
                melhor.tentativas, melhor.desistiu = n - 1, True
                return melhor
            if est.dpi not in renders:
                img = renderizar(pagina, est.dpi)
                if angulo is None:
                    angulo, metodo = orientacao.detectar(img, idioma, est.psm)
                renders[est.dpi] = orientacao.girar(img, angulo)
            leitura = tesseract.ler(preprocessar(renders[est.dpi], est.preprocessamento), idioma, est.psm, timeout)
            q = avaliar(limpar(leitura.texto) if limpar else leitura.texto, leitura.confianca)
            atual = ResultadoOCR(leitura.texto, q.aprovado, q, est, angulo, metodo, n)
            if q.aprovado:
                return atual
            if melhor is None or q.score > melhor.qualidade.score:
                melhor = atual
        melhor.tentativas = len(estrategias)
        return melhor


def _tarefa(args: tuple) -> tuple[int, ResultadoOCR]:
    caminho, indice, kwargs = args
    return indice, ocr_pagina(caminho, indice, **kwargs)


def ocr_paginas(caminho: str | Path, indices: list[int], processos: int | None = None, **kwargs) -> dict[int, ResultadoOCR]:
    """OCR de várias páginas (índices a partir de 0), em paralelo quando há mais de uma.

    `processos` = execuções simultâneas do Tesseract (None = nº de CPUs; 1 = sequencial).

    `kwargs` vão para `ocr_pagina` (idioma, estrategias, angulo, timeout, limpar).
    """
    tarefas = [(str(caminho), i, kwargs) for i in indices]
    if len(tarefas) <= 1 or processos == 1:
        return dict(map(_tarefa, tarefas))
    with ThreadPoolExecutor(min(processos or os.cpu_count() or 1, len(tarefas))) as pool:
        return dict(pool.map(_tarefa, tarefas))
