"""
Fase 4 — Reconhecimento Óptico de Caracteres (OCR)

Processa as páginas marcadas pela Fase 3 como digitalizadas, pelo pacote
local `ocr/`: cada página é endireitada (OSD do Tesseract), lida com a cascata
de estratégias abaixo e avaliada (volume, legibilidade e confiança média do
Tesseract), já sem o cabeçalho e o rodapé do PJe impressos sobre a página.
A primeira estratégia aprovada vence; nenhuma aprovada → página
"pendente", com a melhor tentativa precedida de um marcador [ALERTA OCR ...].
Páginas pendentes são renderizadas pelo main.py em vision_pending/.

Por que a confiança entrou na avaliação: página escaneada de lado ou foto sem
texto saía "resolvida" com texto lixo, porque a avaliação só contava
caracteres.

Páginas são processadas em paralelo (threads; o trabalho pesado é o processo
externo do Tesseract). Retorno: texto por página, na ordem, e o diagnóstico
da autochecagem. O texto é depois mesclado com o texto nativo pela Fase 5.
"""

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import (
    OCR_PREPROCESSING_MODES,
    OCR_RETRY_DPI_VALUES,
    OCR_TESSERACT_PSM_VALUES,
    OCR_TIMEOUT_SECONDS,
    TESSERACT_LANG,
)
from logger import get_logger
from ocr import Estrategia, TesseractIndisponivel, ocr_pagina
from ocr import tesseract
from utils.execucao import ExtracaoCancelada, checar
from utils.ruido_pje import remover_ruido_pje

log = get_logger(__name__)

#: Cascata: DPI × pré-processamento × modo de segmentação (ordem de config.py).
ESTRATEGIAS = tuple(
    Estrategia(dpi, modo, psm)
    for dpi in OCR_RETRY_DPI_VALUES
    for modo in OCR_PREPROCESSING_MODES
    for psm in OCR_TESSERACT_PSM_VALUES
)


def _pendente_por_erro(idx: int, erro: str) -> tuple[str, dict]:
    """Página que nem chegou a ser lida (Tesseract ausente, falha de execução)."""
    texto = f"[ERRO OCR pág {idx+1}: {erro}]"
    diagnostico = {"pagina": idx + 1, "status": "pendente", "estrategia": None,
                   "qualidade": {}, "erro": erro, "tentativas": 0}
    return texto, diagnostico


def _ocr_pagina(pdf_path: str, idx: int, pagina_absoluta: int,
                cancelar: threading.Event | None = None) -> tuple[int, str, dict]:
    """OCR de uma página da peça (`idx` relativo à peça, 0-based) → (idx, texto, diagnóstico)."""
    checar(cancelar)
    try:
        r = ocr_pagina(pdf_path, pagina_absoluta, idioma=TESSERACT_LANG,
                       estrategias=ESTRATEGIAS, timeout=OCR_TIMEOUT_SECONDS,
                       limpar=remover_ruido_pje)
    except Exception as exc:  # noqa: BLE001 — falha numa página não derruba a peça
        return (idx, *_pendente_por_erro(idx, f"{type(exc).__name__}: {exc}"))

    diagnostico = {
        "pagina": idx + 1,
        "status": "resolvido" if r.aprovado else "pendente",
        "estrategia": asdict(r.estrategia),
        "qualidade": r.qualidade.como_dict(),
        "tentativas": r.tentativas,
        "angulo": r.angulo,
        "metodo_angulo": r.metodo_angulo,
        "desistiu": r.desistiu,  # True = sem texto reconhecível: cascata interrompida cedo
        "erro": None,
    }
    if r.aprovado:
        return idx, r.texto, diagnostico

    if r.texto.strip():
        motivos = ", ".join(r.qualidade.motivos) or "qualidade_insuficiente"
        texto = (f"[ALERTA OCR pág {idx+1}: autochecagem não aprovou o texto; "
                 f"motivos={motivos}]\n{r.texto}")
    else:
        texto = f"[ERRO OCR pág {idx+1}: nenhuma tentativa gerou texto aproveitável]"
    return idx, texto, diagnostico


def processar_peca_ocr(
    num: str,
    pdf_path: str | Path,
    paginas_ocr: list[int],
    pagina_inicial_absoluta: int = 0,
    ao_concluir_pagina: Callable[[int, int], None] | None = None,
    cancelar: threading.Event | None = None,
) -> tuple[str, dict, dict[int, str]]:
    """
    Aplica OCR nas páginas indicadas de uma peça.

    Parâmetros
    ----------
    num                     : ID da peça (para logging)
    pdf_path                : caminho do PDF (cada thread abre o seu: o
                              PyMuPDF não compartilha documento entre threads)
    paginas_ocr             : índices 0-based das páginas, relativos à peça
    pagina_inicial_absoluta : índice 0-based da 1ª página da peça no PDF
    ao_concluir_pagina      : chamado com (concluídas, total) a cada página
    cancelar                : Event; ligado → páginas ainda não iniciadas não
                              rodam e ExtracaoCancelada é lançada

    Retorno
    -------
    (texto_concatenado, diagnostico, {idx_relativo: texto_da_pagina})

    diagnostico = {"status": "resolvido"|"pendente"|"nao_necessario",
                   "pendentes": int, "paginas": [ {pagina, status, ...} ]}
    """
    if not paginas_ocr:
        return "", {"status": "nao_necessario", "pendentes": 0, "paginas": []}, {}

    log.info("Fase 4 | Peça %s | OCR em %d página(s): %s",
             num, len(paginas_ocr), [p + 1 for p in paginas_ocr])

    pdf_arg = str(Path(pdf_path).resolve())
    try:
        tesseract.exigir(TESSERACT_LANG)
        indisponivel = None
    except TesseractIndisponivel as exc:
        indisponivel = str(exc)
        log.error("Fase 4 | Peça %s | OCR indisponível: %s", num, indisponivel)

    if indisponivel:
        resultados = [(idx, *_pendente_por_erro(idx, indisponivel)) for idx in paginas_ocr]
    else:
        workers = min(len(paginas_ocr), os.cpu_count() or 1)
        resultados = []
        with ThreadPoolExecutor(workers) as pool:
            futuros = [pool.submit(_ocr_pagina, pdf_arg, idx, pagina_inicial_absoluta + idx, cancelar)
                       for idx in paginas_ocr]
            try:
                for futuro in as_completed(futuros):
                    resultados.append(futuro.result())
                    if ao_concluir_pagina:
                        ao_concluir_pagina(len(resultados), len(paginas_ocr))
            except ExtracaoCancelada:
                pool.shutdown(wait=True, cancel_futures=True)
                raise

    textos: dict[int, str] = {}
    diagnosticos: dict[int, dict] = {}
    for idx, texto, diagnostico in resultados:
        if texto.startswith("[ERRO"):
            log.error("Fase 4 | Peça %s | pág. %d | %s", num, idx + 1, texto)
        elif diagnostico["status"] == "pendente":
            log.error("Fase 4 | Peça %s | pág. %d | OCR pendente após autochecagem | motivos=%s",
                      num, idx + 1, diagnostico["qualidade"].get("motivos"))
        else:
            log.debug("Fase 4 | Peça %s | pág. %d | %d palavras | %s | girada %s° (%s)",
                      num, idx + 1, len(texto.split()), diagnostico["estrategia"],
                      diagnostico["angulo"], diagnostico["metodo_angulo"])
        textos[idx] = texto
        diagnosticos[idx] = diagnostico

    ordem = sorted(textos)
    pendentes = sum(1 for d in diagnosticos.values() if d["status"] == "pendente")
    diagnostico_peca = {
        "status": "pendente" if pendentes else "resolvido",
        "pendentes": pendentes,
        "paginas": [diagnosticos[idx] for idx in ordem],
    }
    return "\n".join(textos[idx] for idx in ordem), diagnostico_peca, textos
