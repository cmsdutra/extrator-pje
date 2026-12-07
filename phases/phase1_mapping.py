"""
Fase 1 — Mapeamento e Análise Estrutural

Responsabilidade: recebe o caminho do PDF e retorna um dicionário de peças
processuais, cada uma com seus metadados e intervalo de páginas.

Estratégia:
  1. Tenta extrair a tabela de conteúdos (bookmarks) nativa do PJE.
     a. Bookmark no formato rico "Tipo | Descrição | NUM: xxx | data" — usa
        tipo/descrição/data/num diretamente do título (metodo="toc").
     b. Bookmark só-título (ex.: "Sentença Tipo A", "Manifestação"), sem o
        formato rico — usa o título como tipo e recupera o NUM varrendo o
        cabeçalho "Documento id XXXXXXXXXX" apenas nas páginas do intervalo
        daquela entrada (metodo="toc_titulo_simples"). Data fica None.
  2. Se não houver TOC (ou nenhuma entrada com NUM resolvido), faz varredura
     textual em todas as páginas buscando o mesmo padrão de cabeçalho
     (fallback total, metodo="varredura").
  3. Se a varredura nativa não achar nada, repete a busca por OCR na faixa de
     cabeçalho de cada página (metodo="varredura_ocr"). Cobre PDF com fonte de
     encoding corrompido: o texto nativo existe, mas não corresponde aos glifos.

Páginas armazenadas em índice 0-based (padrão PyMuPDF).
"""

import re
import sys
from pathlib import Path
from typing import Optional

import pymupdf as fitz  # PyMuPDF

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

def _extrair_num_das_paginas(doc: fitz.Document, pag_ini: int, pag_fim: int) -> Optional[str]:
    """
    Busca o NUM da peça no cabeçalho "Documento id XXXX" das páginas do
    intervalo informado. Usado quando o bookmark da TOC não traz o NUM no
    próprio título (formato só-título).
    """
    for idx in range(pag_ini, pag_fim + 1):
        page = doc[idx]
        text = page.get_text("text", clip=fitz.Rect(0, 0, page.rect.width, 80))
        m = _header_re.search(text)
        if m:
            return m.group("num")
    return None


def _mapear_por_toc(doc: fitz.Document) -> Optional[dict]:
    """
    Parseia a tabela de conteúdos do PDF.
    Retorna None se a TOC estiver vazia ou sem entradas com NUM resolvido.
    """
    toc = doc.get_toc()
    if not toc:
        return None

    total_paginas = len(doc)
    entradas = []  # [(pagina_0based, tipo, descricao, data, num_ou_None, metodo)]

    for _nivel, titulo, pagina_1based in toc:
        titulo_normalizado = titulo.strip().lower()

        # Pular entradas estruturais (cabeçalho, índice, etc.)
        if titulo_normalizado in TOC_SKIP_TITLES:
            log.debug("TOC: entrada estrutural ignorada — %r", titulo)
            continue

        pagina_0based = pagina_1based - 1
        m = _toc_re.match(titulo)
        if m:
            entradas.append((
                pagina_0based, m.group("tipo"), m.group("descricao"),
                m.group("data"), m.group("num"), "toc",
            ))
        else:
            # Bookmark só-título (sem "Tipo | Descrição | NUM: x | data"):
            # usa o próprio título como tipo; NUM é resolvido por página abaixo.
            log.warning(
                "TOC: título sem formato rico, tratado como título simples — %r",
                titulo,
            )
            entradas.append((
                pagina_0based, titulo.strip(),
                "Identificado via TOC (título simples)", None, None,
                "toc_titulo_simples",
            ))

    if not entradas:
        return None

    # Calcular página final de cada peça (início da próxima - 1)
    resultado = {}
    for i, (pag_ini, tipo, descricao, data, num, metodo) in enumerate(entradas):
        if i + 1 < len(entradas):
            pag_fim = entradas[i + 1][0] - 1
        else:
            pag_fim = total_paginas - 1

        if num is None:
            num = _extrair_num_das_paginas(doc, pag_ini, pag_fim)
        if num is None:
            log.warning(
                "TOC: NUM não localizado no cabeçalho das págs. %d–%d — entrada %r ignorada",
                pag_ini + 1, pag_fim + 1, tipo,
            )
            continue
        if num in resultado:
            log.warning("TOC: NUM %s repetido — entrada %r ignorada", num, tipo)
            continue

        resultado[num] = _peca(
            num=num,
            tipo=tipo,
            descricao=descricao,
            data=data,
            pagina_inicial=pag_ini,
            pagina_final=pag_fim,
            metodo=metodo,
        )

    return resultado or None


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
# Estratégia 3: Varredura de cabeçalho via OCR (fallback do fallback)
# ---------------------------------------------------------------------------

def _mapear_por_ocr(doc: fitz.Document) -> dict:
    """
    Último recurso, usado quando a varredura por texto nativo (Estratégia 2)
    não encontra nenhuma peça. Cobre o caso de PDF com fonte de encoding
    corrompido: o texto nativo existe (page.get_text não retorna vazio) mas
    os caracteres não correspondem aos glifos renderizados, então o regex de
    cabeçalho nunca casa — mesmo a página sendo visualmente legível.

    OCRiza apenas a faixa de cabeçalho (mesmo recorte da Estratégia 2) de
    cada página em busca do padrão "Documento id XXXX". Mais lento que texto
    nativo, por isso só roda quando a Estratégia 2 já falhou por completo.
    """
    import io

    from PIL import Image

    from config import OCR_TIMEOUT_SECONDS, TESSERACT_LANG
    from ocr import tesseract

    log.warning(
        "Varredura nativa não encontrou peças — tentando varredura de "
        "cabeçalho via OCR (possível fonte com encoding corrompido)"
    )
    try:
        tesseract.exigir(TESSERACT_LANG)
    except tesseract.TesseractIndisponivel as exc:
        log.error("Varredura OCR impossível: %s", exc)
        return {}

    total_paginas = len(doc)
    ocorrencias = {}
    dpi = 200
    zoom = dpi / 72
    matrix = fitz.Matrix(zoom, zoom)

    for idx in range(total_paginas):
        page = doc[idx]
        clip = fitz.Rect(0, 0, page.rect.width, 80)
        try:
            pix = page.get_pixmap(matrix=matrix, clip=clip, alpha=False)
            imagem = Image.open(io.BytesIO(pix.tobytes("png")))
            # Faixa de cabeçalho: sem detecção de orientação (pouco texto para o OSD).
            texto = tesseract.ler(imagem, TESSERACT_LANG, 6, OCR_TIMEOUT_SECONDS).texto
        except Exception as exc:
            log.debug("Varredura OCR: falhou na página %d — %s", idx, exc)
            continue

        m = _header_re.search(texto)
        if m:
            num = m.group("num")
            if num not in ocorrencias:
                ocorrencias[num] = idx
                log.debug("Varredura OCR: encontrou NUM=%s na página %d", num, idx)

    if not ocorrencias:
        log.error("Varredura OCR: nenhuma peça identificada no documento.")
        return {}

    ordenado = sorted(ocorrencias.items(), key=lambda x: x[1])
    resultado = {}

    for i, (num, pag_ini) in enumerate(ordenado):
        pag_fim = ordenado[i + 1][1] - 1 if i + 1 < len(ordenado) else total_paginas - 1
        resultado[num] = _peca(
            num=num,
            tipo="Desconhecido",
            descricao="Identificado por varredura OCR (texto nativo corrompido)",
            data=None,
            pagina_inicial=pag_ini,
            pagina_final=pag_fim,
            metodo="varredura_ocr",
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
        # Tentativa 2: varredura de cabeçalho (texto nativo)
        log.warning("Fase 1 | TOC indisponível — usando varredura de cabeçalho")
        resultado = _mapear_por_varredura(doc)
        metodo_geral = "varredura"

        # Tentativa 3: varredura de cabeçalho via OCR (fonte corrompida)
        if not resultado:
            resultado = _mapear_por_ocr(doc)
            metodo_geral = "varredura_ocr"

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
