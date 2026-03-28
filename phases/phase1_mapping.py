"""
Fase 1 — Mapeamento e Análise Estrutural

Responsabilidade: recebe o caminho do PDF e retorna um dicionário de peças
processuais, cada uma com seus metadados e intervalo de páginas.

Estratégia:
  1. Tenta extrair a tabela de conteúdos (bookmarks) nativa do PJE.
  2. Se não houver TOC, faz varredura textual nas páginas buscando o padrão
     "Documento id XXXXXXXXXX" no cabeçalho de cada página (fallback).

Páginas armazenadas em índice 0-based (padrão PyMuPDF).
"""

import re
import sys
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import (
    MIN_ALPHANUM_CHARS,
    PAGE_HEADER_PATTERN,
    TOC_SKIP_TITLES,
    TOC_TITLE_PATTERN,
)
from logger import get_logger

log = get_logger(__name__)

_toc_re = re.compile(TOC_TITLE_PATTERN)
_header_re = re.compile(PAGE_HEADER_PATTERN)


# ---------------------------------------------------------------------------
# Tipos de retorno
# ---------------------------------------------------------------------------

def _peca(
    num: str,
    tipo: str,
    descricao: str,
    data: Optional[str],
    pagina_inicial: int,
    pagina_final: int,
    metodo: str,
) -> dict:
    """Cria o dicionário de uma peça processual."""
    return {
        "num": num,
        "tipo": tipo.strip(),
        "descricao": descricao.strip(),
        "data": data,
        "pagina_inicial": pagina_inicial,   # 0-based, inclusivo
        "pagina_final": pagina_final,       # 0-based, inclusivo
        "num_paginas": pagina_final - pagina_inicial + 1,
        "metodo_identificacao": metodo,
    }


# ---------------------------------------------------------------------------
# Estratégia 1: TOC nativo
# ---------------------------------------------------------------------------

def _mapear_por_toc(doc: fitz.Document) -> Optional[dict]:
    """
    Parseia a tabela de conteúdos do PDF.
    Retorna None se a TOC estiver vazia ou sem entradas válidas.
    """
    toc = doc.get_toc()
    if not toc:
        return None

    total_paginas = len(doc)
    pecas_raw = []  # [(pagina_0based, match_grupos)]

    for _nivel, titulo, pagina_1based in toc:
        titulo_normalizado = titulo.strip().lower()

        # Pular entradas estruturais (cabeçalho, índice, etc.)
        if titulo_normalizado in TOC_SKIP_TITLES:
            log.debug("TOC: entrada estrutural ignorada — %r", titulo)
            continue

        m = _toc_re.match(titulo)
        if not m:
            log.warning("TOC: título sem match no padrão esperado — %r", titulo)
            continue

        pagina_0based = pagina_1based - 1
        pecas_raw.append((pagina_0based, m.groupdict()))

    if not pecas_raw:
        return None

    # Calcular página final de cada peça (início da próxima - 1)
    resultado = {}
    for i, (pag_ini, grupos) in enumerate(pecas_raw):
        if i + 1 < len(pecas_raw):
            pag_fim = pecas_raw[i + 1][0] - 1
        else:
            pag_fim = total_paginas - 1

        num = grupos["num"]
        resultado[num] = _peca(
            num=num,
            tipo=grupos["tipo"],
            descricao=grupos["descricao"],
            data=grupos["data"],
            pagina_inicial=pag_ini,
            pagina_final=pag_fim,
            metodo="toc",
        )

    return resultado


# ---------------------------------------------------------------------------
# Estratégia 2: Varredura de cabeçalho (fallback)
# ---------------------------------------------------------------------------

def _mapear_por_varredura(doc: fitz.Document) -> dict:
    """
    Percorre as páginas do documento buscando o padrão 'Documento id XXXX'
    no texto de cada página. Usa iterador para não carregar o PDF inteiro.
    """
    log.info("Varredura: iniciando leitura página a página (fallback)...")

    total_paginas = len(doc)
    ocorrencias = {}  # num -> primeira página em que aparece

    for idx in range(total_paginas):
        page = doc[idx]
        # Lê apenas as primeiras linhas para economizar tempo
        text = page.get_text("text", clip=fitz.Rect(0, 0, page.rect.width, 80))
        m = _header_re.search(text)
        if m:
            num = m.group("num")
            if num not in ocorrencias:
                ocorrencias[num] = idx
                log.debug("Varredura: encontrou NUM=%s na página %d", num, idx)

    if not ocorrencias:
        log.error("Varredura: nenhuma peça identificada no documento.")
        return {}

    # Ordenar por página de início e calcular finais
    ordenado = sorted(ocorrencias.items(), key=lambda x: x[1])
    resultado = {}

    for i, (num, pag_ini) in enumerate(ordenado):
        pag_fim = ordenado[i + 1][1] - 1 if i + 1 < len(ordenado) else total_paginas - 1
        resultado[num] = _peca(
            num=num,
            tipo="Desconhecido",
            descricao="Identificado por varredura",
            data=None,
            pagina_inicial=pag_ini,
            pagina_final=pag_fim,
            metodo="varredura",
        )

    return resultado


# ---------------------------------------------------------------------------
# Ponto de entrada da fase
# ---------------------------------------------------------------------------

def executar(pdf_path: str | Path) -> dict:
    """
    Executa a Fase 1: mapeamento estrutural do PDF.

    Parâmetros
    ----------
    pdf_path : caminho para o arquivo PDF do PJE

    Retorno
    -------
    dict  {num_peça: {num, tipo, descricao, data, pagina_inicial,
                      pagina_final, num_paginas, metodo_identificacao}}
    """
    pdf_path = Path(pdf_path)
    log.info("Fase 1 | Iniciando mapeamento — arquivo: %s", pdf_path.name)

    if not pdf_path.exists():
        log.critical("Fase 1 | Arquivo não encontrado: %s", pdf_path)
        raise FileNotFoundError(f"PDF não encontrado: {pdf_path}")

    doc = fitz.open(str(pdf_path))
    total_paginas = len(doc)
    log.info("Fase 1 | Total de páginas: %d", total_paginas)

    # Tentativa 1: TOC nativo
    resultado = _mapear_por_toc(doc)
    if resultado:
        metodo_geral = "toc"
        log.info(
            "Fase 1 | TOC nativa utilizada — %d peças identificadas", len(resultado)
        )
    else:
        # Tentativa 2: varredura de cabeçalho
        log.warning("Fase 1 | TOC indisponível — usando varredura de cabeçalho")
        resultado = _mapear_por_varredura(doc)
        metodo_geral = "varredura"

    doc.close()

    # Log de resumo
    log.info(
        "Fase 1 | Concluída — método=%s | peças=%d | páginas=%d",
        metodo_geral,
        len(resultado),
        total_paginas,
    )
    for num, peca in resultado.items():
        log.debug(
            "  [%s] %s | págs %d–%d (%d pág.)",
            num,
            peca["tipo"],
            peca["pagina_inicial"] + 1,  # exibir 1-based no log
            peca["pagina_final"] + 1,
            peca["num_paginas"],
        )

    return resultado
