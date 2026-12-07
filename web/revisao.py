"""Revisão de páginas: o que precisa ser conferido, o texto atual e a imagem.

A lista de páginas a revisar vem de `verificar_textos.verificar_indice`: as
pendentes do OCR (marcador de erro/alerta) e as que a verificação linguística
acha ilegíveis ou suspeitas (fonte corrompida, OCR com lixo). Página transcrita
(VISÃO ou TRANSCRIÇÃO MANUAL) sai da lista, exceto a lida por IA que ninguém
conferiu ainda ("lida por IA, não revisada"), que volta para a lista até ser
aceita ou corrigida.

A gravação usa `verificar_textos.aplicar_transcricao(..., origem="manual")`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from verificar_textos import ErroVerificacao, aplicar_transcricao, segmentar, verificar_indice
from visao import fluxo as visao_fluxo
from web import extracoes

MOTIVOS = {
    "marcador_erro_ocr": "o OCR não conseguiu ler a página",
    "texto_vazio_ou_minimo": "pouco ou nenhum texto",
    "poucas_palavras_reais": "poucas palavras reconhecíveis",
    "sem_palavras_funcionais": "faltam palavras comuns do português",
    "excesso_tokens_curtos": "muitos fragmentos soltos",
    "excesso_simbolos": "muitos símbolos",
    "txt_ausente": "a peça não tem arquivo de texto",
    "txt_vazio": "o arquivo de texto está vazio",
    "ia_nao_revisada": "lida por IA, ainda não conferida",
}

_RE_LINHA_ERRO_OCR = re.compile(r"^\[(?:ERRO|ALERTA) OCR[^\n]*\]\s*$", re.MULTILINE)

#: Zoom da imagem da página (2 = 144 dpi): legível sem pesar.
ZOOM = 2


def motivos_legiveis(motivos: list[str]) -> list[str]:
    return [MOTIVOS.get(m, m.replace("_", " ")) for m in motivos]


def pendencias(pasta: Path) -> tuple[list[dict], list[dict]]:
    """(páginas a revisar, peças com problema sem página definida), na ordem do índice."""
    resultado = verificar_indice(pasta / "index.json")
    entradas = {p.get("num"): p for p in resultado["dados"].get("pecas", [])}
    ordem = {num: i for i, num in enumerate(entradas)}
    leituras = visao_fluxo.ultima_por_pagina(pasta)
    paginas, pecas = [], []
    for p in resultado["pendencias"]:
        item = {**p, "tipo": (entradas.get(p["num"]) or {}).get("tipo"),
                "motivos_legiveis": motivos_legiveis(p["motivos"]),
                "leitura": leituras.get((p["num"], p["pagina"])) if p["pagina"] is not None else None}
        (paginas if p["pagina"] is not None else pecas).append(item)
    ja = {(p["num"], p["pagina"]) for p in paginas}
    for (num, pagina), leitura in leituras.items():
        if (num, pagina) in ja or leitura.get("status") != "gravada" or leitura.get("revisada"):
            continue
        atual = texto_da_pagina(pasta, entradas.get(num) or {}, pagina) if num in entradas else None
        if atual and atual["fonte"] == "visão":  # corrigida depois (manual): já foi conferida
            paginas.append({"num": num, "pagina": pagina, "pdf_indice": None, "veredito": "ia",
                            "motivos": ["ia_nao_revisada"], "tipo": entradas[num].get("tipo"),
                            "motivos_legiveis": motivos_legiveis(["ia_nao_revisada"]), "leitura": leitura})
    paginas.sort(key=lambda p: (ordem.get(p["num"], len(ordem)), p["pagina"]))
    return paginas, pecas


def posicao(lista: list[dict], num: str, pagina: int) -> int | None:
    return next((i for i, p in enumerate(lista) if p["num"] == num and p["pagina"] == pagina), None)


def proxima(lista: list[dict], depois_de: tuple[str, int], ordem: list[tuple[str, int]]) -> dict | None:
    """Próxima pendência depois de `depois_de` na ordem original; senão, a primeira que restar."""
    if not lista:
        return None
    try:
        corte = ordem.index(depois_de)
    except ValueError:
        return lista[0]
    seguintes = set(ordem[corte + 1:])
    return next((p for p in lista if (p["num"], p["pagina"]) in seguintes), lista[0])


def texto_da_pagina(pasta: Path, entrada: dict, pagina: int) -> dict | None:
    """Texto atual da página (sem marcador nem linhas [ERRO/ALERTA OCR]) e sua fonte."""
    arquivo = extracoes.arquivo_texto(pasta, entrada)
    if arquivo is None:
        return None
    texto = arquivo.read_text(encoding="utf-8", errors="replace")
    segmentos, modo = segmentar(texto, entrada.get("num_paginas") or 1, num_peca=entrada.get("num"))
    alvo = next((s for s in segmentos if s["pagina"] == pagina), None)
    if alvo is None:
        return None
    limpo = _RE_LINHA_ERRO_OCR.sub("", alvo["texto"]).strip()
    return {"texto": limpo, "fonte": alvo["fonte"], "segmentacao": modo,
            "rotulo": extracoes.ROTULOS_FONTE.get(alvo["fonte"], alvo["fonte"])}


pdf_da_extracao = visao_fluxo.pdf_da_extracao


def renderizar(pdf: Path, indice: int, zoom: int = ZOOM) -> bytes | None:
    """PNG da página `indice` (0-based) do PDF, ou None fora do intervalo."""
    with pymupdf.open(pdf) as doc:
        if not 0 <= indice < len(doc):
            return None
        return doc[indice].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def gravar(pasta: Path, num: str, pagina: int, texto: str) -> None:
    """Grava a transcrição feita na interface; lança ErroVerificacao com mensagem legível."""
    aplicar_transcricao(pasta / "index.json", num, pagina, texto, origem="manual")


__all__ = ["ErroVerificacao", "gravar", "pendencias", "pdf_da_extracao", "posicao", "proxima",
           "renderizar", "texto_da_pagina", "motivos_legiveis"]
