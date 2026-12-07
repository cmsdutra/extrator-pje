"""
Fase 3 — Extração Nativa de Texto e Triagem de Qualidade

Para cada peça (intervalo de páginas do PDF aberto), tenta extrair o texto
nativo página a página. Cada página passa pelas verificações abaixo:

  1. Volume mínimo: quantidade de caracteres alfanuméricos >= MIN_ALPHANUM_CHARS
  2. Legibilidade: proporção de caracteres alfanuméricos / total >= MIN_LEGIBLE_RATIO
  3. Texto útil: volume mínimo após remover ruído típico de PJe/Supersapiens
  4. Falso positivo: pouco texto útil + presença relevante de imagem

Regra de ouro: texto nativo bom nunca é descartado. Página sem imagem nem
desenho vetorial não vai para OCR — o Tesseract só repetiria o mesmo texto,
com erros a mais (ver `_avaliar_pagina`).

Páginas aprovadas têm seu texto acumulado.
Páginas reprovadas são marcadas para OCR (Fase 4).

Retorno por peça:
  {
    "texto_nativo": str,          # texto das páginas aprovadas (pode ser parcial)
    "paginas_texto": list[dict],  # texto por página, preservando a ordem da peça
    "paginas_ocr": list[int],     # índices 0-based das páginas que precisam de OCR
    "aprovadas": int,
    "reprovadas": int,
    "diagnostico_paginas": list[dict],  # métricas e motivos por página
  }
"""

import re
import sys
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import (
    MIN_ALPHANUM_CHARS,
    MIN_IMAGE_COVERAGE_FOR_OCR,
    MIN_LEGIBLE_RATIO,
    MIN_USEFUL_ALPHANUM_CHARS,
    MIN_USEFUL_WORDS,
)
from logger import get_logger

log = get_logger(__name__)

_alphanum_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]")
_word_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]{2,}")
_noise_line_patterns = (
    re.compile(r"^\s*Documento\s+id\s+\d+\s*[-–]\s*.+$", re.IGNORECASE),
    re.compile(r"^\s*Num\.\s*\d+\s*[-–]\s*P[aá]g\.\s*\d+", re.IGNORECASE),
    re.compile(r"^\s*Assinado eletronicamente por:", re.IGNORECASE),
    re.compile(r"^\s*N[úu]mero do documento:", re.IGNORECASE),
    re.compile(r"https?://", re.IGNORECASE),
    re.compile(r"supersapiens\.agu\.gov\.br", re.IGNORECASE),
    re.compile(r"pje\d*g?\.trf\d+\.jus\.br", re.IGNORECASE),
    re.compile(r"^\s*\d{2}/\d{2}/\d{4},\s*\d{2}:\d{2}", re.IGNORECASE),
    # Carimbos de sistemas externos (ex.: SGD/SES-TO) sobre página escaneada.
    re.compile(r"^\s*P[ÁA]GINA\s+\d+\s*$", re.IGNORECASE),
    re.compile(r"^\s*ASSINADO POR LOGIN E SENHA", re.IGNORECASE),
    re.compile(r"^\s*EXISTEM MAIS \d+ SIGNAT[ÁA]RIOS", re.IGNORECASE),
    re.compile(r"^\s*Verifique a autenticidade deste documento", re.IGNORECASE),
)


def _remover_ruido_pje(texto: str) -> str:
    """Remove linhas que normalmente são cabeçalho/rodapé, não conteúdo da peça."""
    linhas_uteis = []
    for linha in (texto or "").splitlines():
        stripped = linha.strip()
        if not stripped:
            continue
        if any(pattern.search(stripped) for pattern in _noise_line_patterns):
            continue
        linhas_uteis.append(stripped)
    return "\n".join(linhas_uteis)


def _image_coverage(page: fitz.Page) -> float:
    """
    Estima quanto da página é ocupado por imagens.
    Usado apenas como sinal barato para detectar peça printada com cabeçalho textual.
    """
    page_area = max(page.rect.get_area(), 1.0)
    image_area = 0.0
    seen = set()

    for image in page.get_images(full=True):
        xref = image[0]
        if xref in seen:
            continue
        seen.add(xref)
        try:
            rects = page.get_image_rects(xref)
        except Exception:  # noqa: BLE001
            rects = []
        image_area += sum(rect.get_area() for rect in rects)

    return min(image_area / page_area, 1.0)


def _tem_conteudo_grafico(page: fitz.Page) -> bool:
    """
    Diz se há QUALQUER tinta na página além da camada de texto — imagem
    (mesmo pequena) ou vetor desenhado.

    É o sinal que decide se o OCR pode acrescentar alguma coisa: numa página
    sem nenhum objeto gráfico, renderizar e passar no Tesseract só devolve o
    mesmo texto que o PyMuPDF já entregou — com erros a mais. Mais permissivo
    que `_image_coverage`, de propósito: aqui interessa existir, não cobrir.
    """
    try:
        if page.get_images(full=True):
            return True
    except Exception:  # noqa: BLE001
        return True  # na dúvida, não bloqueia o fallback de OCR

    try:
        return bool(page.get_drawings())
    except Exception:  # noqa: BLE001
        return True


def _avaliar_pagina(texto: str, page: fitz.Page, forcar_ocr: bool = False) -> dict:
    """
    Retorna diagnóstico de qualidade da extração nativa.

    Regra de ouro: **texto nativo bom nunca é descartado.** O OCR é um
    fallback para páginas sem camada de texto aproveitável, não um
    segundo parecer sobre páginas que já extraíram bem.

    A página só é reprovada (→ OCR) quando:
      - não há texto nativo algum; ou
      - o texto nativo é insuficiente/ilegível E há evidência de que o
        conteúdo real está em imagem (falso positivo de extração nativa); ou
      - `forcar_ocr` foi sinalizado (fonte com encoding corrompido no
        documento inteiro — ver `forcar_ocr` em `extrair_peca`).
    """
    texto = texto or ""
    total = len(texto)
    alfanum = len(_alphanum_re.findall(texto))
    ratio = alfanum / total if total else 0.0
    texto_util = _remover_ruido_pje(texto)
    alfanum_util = len(_alphanum_re.findall(texto_util))
    palavras_uteis = len(_word_re.findall(texto_util))
    cobertura_imagem = _image_coverage(page)
    motivos = []

    texto_util_insuficiente = (
        alfanum_util < MIN_USEFUL_ALPHANUM_CHARS
        or palavras_uteis < MIN_USEFUL_WORDS
    )
    imagem_relevante = cobertura_imagem >= MIN_IMAGE_COVERAGE_FOR_OCR
    texto_apenas_ruido = alfanum > 0 and alfanum_util == 0

    # Camada de texto nativa sólida: volume e palavras reais de sobra, sem
    # imagem dominante que sugira corpo escaneado. Aprova direto — e, de
    # quebra, evita renderizar a página à toa.
    texto_nativo_solido = (
        not texto_util_insuficiente
        and not imagem_relevante
    )

    # Página sem objeto gráfico algum: o que o PyMuPDF extraiu é tudo o que
    # existe. Mandar para OCR só trocaria texto correto por marcador de erro
    # (caso típico: certidão curta, folha de rosto, página de assinatura).
    # Exceção: `forcar_ocr` — aí sabe-se, por evidência de documento inteiro,
    # que o texto nativo não é
    # confiável mesmo quando estatisticamente parece bom, e o Tesseract lê o
    # glifo renderizado, não o mapeamento da fonte, então OCR ainda ajuda
    # mesmo sem imagem/vetor na página.
    ocr_pode_ajudar = _tem_conteudo_grafico(page) or forcar_ocr

    if not texto.strip():
        motivos.append("sem_texto_nativo")
    elif forcar_ocr:
        motivos.append("texto_nativo_nao_confiavel_documento")
    elif not ocr_pode_ajudar:
        pass  # texto nativo é a melhor (e única) fonte possível
    elif not texto_nativo_solido:
        if alfanum < MIN_ALPHANUM_CHARS:
            motivos.append("poucos_caracteres")
        if total and ratio < MIN_LEGIBLE_RATIO:
            motivos.append("baixa_legibilidade")
        if texto_util_insuficiente and (imagem_relevante or texto_apenas_ruido):
            motivos.append("falso_positivo_texto_nativo")

    return {
        "aprovada": not motivos,
        "motivos": motivos,
        "chars": total,
        "alfanum": alfanum,
        "ratio_legivel": round(ratio, 3),
        "chars_uteis": alfanum_util,
        "palavras_uteis": palavras_uteis,
        "cobertura_imagem": round(cobertura_imagem, 3),
        "conteudo_grafico": ocr_pode_ajudar,
    }


def extrair_peca(
    num: str,
    doc: fitz.Document,
    pagina_inicial: int = 0,
    pagina_final: int | None = None,
    forcar_ocr: bool = False,
) -> dict:
    """
    Extrai texto nativo de uma peça e classifica suas páginas.

    Parâmetros
    ----------
    num            : identificador da peça (para logging)
    doc            : PDF completo ou sub-documento da peça
    pagina_inicial : página inicial absoluta, 0-based
    pagina_final   : página final absoluta, 0-based. Se None, usa o fim do doc.
    forcar_ocr     : quando True, toda página é reprovada para OCR independente
                     das estatísticas de texto nativo. Reservado para quando
                     houver evidência, para o documento inteiro, de que a
                     fonte tem encoding corrompido
                     — o texto nativo pode ter volume/estatística normais
                     (é uma substituição de caractere consistente, não ruído
                     aleatório) e ainda assim ser ilegível, então os critérios
                     estatísticos por página (pensados para OCR degenerado ou
                     falso positivo de imagem) não detectam esse caso.

    Retorno
    -------
    dict com texto_nativo, paginas_texto, paginas_ocr, aprovadas, reprovadas,
    diagnostico_paginas
    """
    if pagina_final is None:
        pagina_final = doc.page_count - 1

    partes_texto = []
    paginas_texto = []
    paginas_ocr = []
    diagnostico_paginas = []
    aprovadas = 0
    reprovadas = 0

    for pagina_absoluta in range(pagina_inicial, pagina_final + 1):
        idx = pagina_absoluta - pagina_inicial
        page = doc[pagina_absoluta]
        texto = page.get_text("text")
        diagnostico = _avaliar_pagina(texto, page, forcar_ocr=forcar_ocr)
        diagnostico_paginas.append({"pagina": idx + 1, **diagnostico})

        if diagnostico["aprovada"]:
            partes_texto.append(texto)
            paginas_texto.append({
                "pagina": idx + 1,
                "texto": texto,
                "fonte": "nativo",
            })
            aprovadas += 1
            log.debug(
                "Extração | Peça %s | pág. %d | APROVADA | ratio=%.2f | útil=%d chars/%d palavras | imagem=%.2f",
                num,
                idx + 1,
                diagnostico["ratio_legivel"],
                diagnostico["chars_uteis"],
                diagnostico["palavras_uteis"],
                diagnostico["cobertura_imagem"],
            )
        else:
            paginas_ocr.append(idx)
            paginas_texto.append({
                "pagina": idx + 1,
                "texto": "",
                "fonte": "ocr_pendente",
            })
            reprovadas += 1
            log.debug(
                "Extração | Peça %s | pág. %d | REPROVADA → OCR | motivos=%s | ratio=%.2f | útil=%d chars/%d palavras | imagem=%.2f",
                num,
                idx + 1,
                ",".join(diagnostico["motivos"]),
                diagnostico["ratio_legivel"],
                diagnostico["chars_uteis"],
                diagnostico["palavras_uteis"],
                diagnostico["cobertura_imagem"],
            )

    return {
        "texto_nativo": "".join(partes_texto),
        "paginas_texto": paginas_texto,
        "paginas_ocr": paginas_ocr,
        "aprovadas": aprovadas,
        "reprovadas": reprovadas,
        "diagnostico_paginas": diagnostico_paginas,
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
