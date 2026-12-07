"""Controle de uma execução do pipeline: andamento e cancelamento.

Usado pela interface (e por quem mais chamar `executar_pipeline`):

- `progresso`: callable que recebe um `Andamento` a cada passo (fase, peça,
  página de OCR). Exceção no callback não derruba a extração.
- `cancelar`: `threading.Event`; quando ligado, o pipeline para no próximo
  ponto de checagem (entre peças e entre páginas de OCR) com
  `ExtracaoCancelada`. A pasta de saída fica incompleta, sem `index.json`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

from logger import get_logger

log = get_logger(__name__)


class ExtracaoCancelada(Exception):
    """A extração foi cancelada a pedido."""


@dataclass(frozen=True)
class Andamento:
    fase: str                     # mapeamento | extracao | ocr | auditoria | indice | concluido
    peca: int = 0                 # posição da peça atual (1-based); 0 = fora das peças
    total_pecas: int = 0
    num: str | None = None        # NUM da peça atual
    pagina: int = 0               # páginas de OCR concluídas na peça
    total_paginas: int = 0        # páginas de OCR da peça
    detalhe: str = ""


Progresso = Callable[[Andamento], None]


def avisar(progresso: Progresso | None, andamento: Andamento) -> None:
    if progresso is None:
        return
    try:
        progresso(andamento)
    except Exception as exc:  # noqa: BLE001 — falha de quem acompanha não para a extração
        log.warning("Callback de andamento falhou: %s", exc)


def checar(cancelar: threading.Event | None) -> None:
    if cancelar is not None and cancelar.is_set():
        raise ExtracaoCancelada("Extração cancelada.")
