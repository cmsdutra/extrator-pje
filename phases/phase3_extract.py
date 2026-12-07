"""
Fase 3 — Extração Nativa de Texto e Triagem de Qualidade

Para cada peça (intervalo de páginas do PDF aberto), tenta extrair o texto
nativo página a página. Cada página passa pelas verificações abaixo:

  1. Volume mínimo: quantidade de caracteres alfanuméricos >= MIN_ALPHANUM_CHARS
  2. Legibilidade: proporção de caracteres alfanuméricos / total >= MIN_LEGIBLE_RATIO
  3. Texto útil: volume mínimo após remover ruído típico de PJe/Supersapiens e
     as linhas que se repetem nas páginas da peça (cabeçalho, rodapé, carimbo
     de documento digital, como a certidão da junta comercial)
  4. Falso positivo: pouco texto útil + presença relevante de imagem
  5. Imagem não lida: imagem cobrindo a página sem palavras nativas sobre ela
     (o texto nativo é só carimbo ou margem; o conteúdo está na imagem)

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
    "reserva_nativa": dict[int, str],   # idx 0-based → texto nativo de página que foi
                                        # ao OCR só por imagem não lida; volta se o OCR falhar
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
    MIN_PALAVRAS_SOBRE_IMAGEM,
    MIN_USEFUL_ALPHANUM_CHARS,
    MIN_USEFUL_WORDS,
    REPETICAO_MIN_FRACAO,
)
from logger import get_logger
from utils.ruido_pje import linhas_repetidas, remover_ruido_pje

log = get_logger(__name__)

_alphanum_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]")
_word_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]{2,}")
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


#: Imagem menor que isto (fração da página) não conta como "conteúdo em
#: imagem": logotipo, brasão, QR code, selo.
_FRACAO_IMAGEM_CONTEUDO = 0.05


def _palavras_sobre_imagem(page: fitz.Page) -> int:
    """Palavras nativas que ficam sobre imagens de conteúdo (≥ 5% da página).

    PDF escaneado com OCR embutido tem a camada de texto em cima da imagem;
    página escaneada com carimbo digital tem o texto fora dela (margem) ou
    nenhum. Conta a palavra cuja caixa fica majoritariamente dentro da imagem.
    """
    area_pagina = max(page.rect.get_area(), 1.0)
    rects = []
    try:
        for image in page.get_images(full=True):
            for r in page.get_image_rects(image[0]):
                r = r & page.rect
                if r.get_area() / area_pagina >= _FRACAO_IMAGEM_CONTEUDO:
                    rects.append(r)
    except Exception:  # noqa: BLE001
        return 0
    if not rects:
        return 0
    total = 0
    for w in page.get_text("words"):
        caixa = fitz.Rect(w[:4])
        area = caixa.get_area()
        if area and any((caixa & r).get_area() > 0.5 * area for r in rects):
            total += 1
    return total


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


def _avaliar_pagina(texto: str, page: fitz.Page, forcar_ocr: bool = False,
                    repetidas: frozenset[str] = frozenset()) -> dict:
    """
    Retorna diagnóstico de qualidade da extração nativa.

    Regra de ouro: **texto nativo bom nunca é descartado.** O OCR é um
    fallback para páginas sem camada de texto aproveitável, não um
    segundo parecer sobre páginas que já extraíram bem.

    A página só é reprovada (→ OCR) quando:
      - não há texto nativo algum; ou
      - o texto nativo é insuficiente/ilegível E há evidência de que o
        conteúdo real está em imagem (falso positivo de extração nativa); ou
      - uma imagem cobre a página e quase nenhuma palavra nativa fica sobre
        ela: o texto nativo é carimbo/margem e o conteúdo da imagem nunca
        foi lido (ex.: contrato social escaneado com a certidão da junta); ou
      - `forcar_ocr` foi sinalizado (fonte com encoding corrompido no
        documento inteiro — ver `forcar_ocr` em `extrair_peca`).
    """
    texto = texto or ""
    total = len(texto)
    alfanum = len(_alphanum_re.findall(texto))
    ratio = alfanum / total if total else 0.0
    texto_util = remover_ruido_pje(texto, repetidas)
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
    # Exceção: `forcar_ocr` — aí sabe-se, por evidência de documento inteiro
    # (Fase 1 só achou peças via varredura OCR), que o texto nativo não é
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
        elif imagem_relevante and _palavras_sobre_imagem(page) < MIN_PALAVRAS_SOBRE_IMAGEM:
            motivos.append("imagem_sem_texto_nativo")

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
                     das estatísticas de texto nativo. Usado quando a Fase 1
                     só identificou peças via varredura OCR (`metodo_identificacao
                     == "varredura_ocr"`): nesse caso já há evidência, para o
                     documento inteiro, de que a fonte tem encoding corrompido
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
    reserva_nativa = {}
    aprovadas = 0
    reprovadas = 0

    textos = [doc[p].get_text("text") for p in range(pagina_inicial, pagina_final + 1)]
    repetidas = linhas_repetidas(textos, REPETICAO_MIN_FRACAO)
    if repetidas:
        log.debug("Extração | Peça %s | %d linha(s) repetida(s) nas páginas (cabeçalho/rodapé/carimbo)",
                  num, len(repetidas))

    for pagina_absoluta in range(pagina_inicial, pagina_final + 1):
        idx = pagina_absoluta - pagina_inicial
        page = doc[pagina_absoluta]
        texto = textos[idx]
        diagnostico = _avaliar_pagina(texto, page, forcar_ocr=forcar_ocr, repetidas=repetidas)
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
            if diagnostico["motivos"] == ["imagem_sem_texto_nativo"]:
                reserva_nativa[idx] = texto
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
        "reserva_nativa": reserva_nativa,
    }


def restaurar_reserva_nativa(res3: dict, diagnostico_ocr: dict, textos_ocr: dict[int, str]) -> list[int]:
    """Páginas que foram ao OCR só por imagem não lida e cujo OCR falhou voltam
    ao texto nativo (que era suficiente): melhor o texto digitado sem o
    conteúdo da imagem do que um marcador de erro. Ex.: relatório com fotos
    em que o OCR desiste da foto. Devolve os índices restaurados (0-based).
    Altera res3, diagnostico_ocr e textos_ocr no lugar."""
    restauradas = []
    for diag in diagnostico_ocr.get("paginas", []):
        idx = diag.get("pagina", 0) - 1
        if idx not in res3.get("reserva_nativa", {}):
            continue
        texto_ocr = textos_ocr.get(idx, "")
        if diag.get("status") != "pendente" and not texto_ocr.startswith("[ERRO"):
            continue
        res3["paginas_texto"][idx] = {"pagina": idx + 1, "texto": res3["reserva_nativa"][idx], "fonte": "nativo"}
        textos_ocr.pop(idx, None)
        diag["status"] = "nativo_mantido"
        restauradas.append(idx)
    if restauradas:
        diagnostico_ocr["pendentes"] = sum(1 for d in diagnostico_ocr["paginas"] if d.get("status") == "pendente")
        diagnostico_ocr["status"] = "pendente" if diagnostico_ocr["pendentes"] else "resolvido"
    return restauradas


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
