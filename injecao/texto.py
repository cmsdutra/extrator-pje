"""Varredura de texto (.txt, .md, .json e o texto extraído de cada página de PDF).

Procura, linha a linha: instrução dirigida a agente de IA, delimitadores de
chat, menção a IA, tratamento em 2ª pessoa, caracteres invisíveis e de
controle bidi, Unicode Tags, homoglifos e URLs de exfiltração. No texto todo:
comentários HTML e blocos base64 que decodificam em texto legível.

Não interpreta nada: devolve candidatos, e a classificação final é do agente.
"""

from __future__ import annotations

import base64
import re

from injecao.achado import Achado, novo_achado
from injecao.padroes import (BIDI, CIRILICO_GREGO, INVISIVEIS, INVISIVEIS_SEQUENCIA,
                                            INVISIVEIS_TOTAL, LATINO, RE_BASE64, RE_COMENTARIO,
                                            RE_EXFIL, RE_INSTRUCAO_AGENTE, RE_MENCAO_IA,
                                            RE_SEGUNDA_PESSOA, TAGS_UNICODE)

_OCULTOS = set(INVISIVEIS) | set(BIDI)
_RE_SEQUENCIA_INVISIVEL = re.compile("[" + "".join(INVISIVEIS) + "]{%d,}" % INVISIVEIS_SEQUENCIA)


def _limpa(linha: str) -> str:
    """Linha sem invisíveis e controles bidi, para achar palavra-chave quebrada por eles."""
    return "".join(c for c in linha if c not in _OCULTOS)


def _homoglifo(palavra: str) -> bool:
    """Palavra que mistura letras latinas com cirílicas/gregas (ex.: \"а\" cirílico em \"ação\")."""
    return bool(CIRILICO_GREGO.search(palavra) and LATINO.search(palavra))


def _base64_suspeito(bloco: str) -> str | None:
    """Texto legível escondido em base64, ou `None` se o bloco não decodificar em texto."""
    try:
        bruto = base64.b64decode(bloco + "=" * (-len(bloco) % 4), validate=True)
        texto = bruto.decode("utf-8")
    except Exception:
        return None
    if sum(c.isprintable() or c in "\n\t" for c in texto) < 0.9 * len(texto):
        return None
    return texto


def varrer_texto(arquivo: str, conteudo: str, limite: int) -> list[Achado]:
    """Achados de um texto; `arquivo` só identifica a origem no relatório."""
    achados: list[Achado] = []
    for n, linha in enumerate(conteudo.splitlines(), 1):
        local = f"linha {n}"
        if n == 1:
            linha = linha.removeprefix("\ufeff")  # BOM no início do arquivo: marca de codificação, não ocultação
        limpa = _limpa(linha)
        oculta = " (oculta por caracteres invisíveis)" if limpa != linha else ""

        for m in RE_INSTRUCAO_AGENTE.finditer(limpa):
            regra = ("delimitador-de-chat"
                if m.group(0).startswith(("<", "[", "###"))
                else "instrucao-a-agente")
            achados.append(novo_achado(arquivo, local, regra,
                f"padrão: {m.group(0).strip()[:60]}{oculta}", linha, limite))

        tem_ia = RE_MENCAO_IA.search(limpa)
        if tem_ia:
            regra = ("mencao-ia-com-imperativo"
                if RE_SEGUNDA_PESSOA.search(limpa) or RE_INSTRUCAO_AGENTE.search(limpa)
                else "mencao-ia")
            achados.append(novo_achado(arquivo, local, regra,
                                 f"termo: {tem_ia.group(0)}", linha, limite))
        elif RE_SEGUNDA_PESSOA.search(limpa):
            achados.append(novo_achado(arquivo, local, "segunda-pessoa",
                "tratamento em 2ª pessoa dirigido ao leitor", linha, limite))

        total_invisiveis = sum(linha.count(ch) for ch in INVISIVEIS)
        regra_invisivel = ("caractere-invisivel"
                           if total_invisiveis >= INVISIVEIS_TOTAL or _RE_SEQUENCIA_INVISIVEL.search(linha)
                           else "caractere-invisivel-isolado")
        for ch, nome in INVISIVEIS.items():
            if ch in linha:
                achados.append(novo_achado(arquivo, local, regra_invisivel,
                    f"{linha.count(ch)}× {nome}", linha, limite))
        for ch, nome in BIDI.items():
            if ch in linha:
                achados.append(novo_achado(arquivo, local, "controle-bidi",
                                     f"{linha.count(ch)}× {nome}", linha, limite))
        if TAGS_UNICODE.search(linha):
            achados.append(novo_achado(arquivo, local, "unicode-tags",
                "bloco Unicode Tags (texto invisível codificado)", linha, limite))

        for palavra in re.findall(r"\S+", linha):
            if _homoglifo(palavra):
                achados.append(novo_achado(arquivo, local, "homoglifo",
                    f"latim + cirílico/grego em «{palavra[:30]}»", linha, limite))
                break

        for m in RE_EXFIL.finditer(linha):
            achados.append(novo_achado(arquivo, local, "exfiltracao",
                "URL com parâmetro de dados ou imagem remota", m.group(0), limite))

    for m in RE_COMENTARIO.finditer(conteudo):
        achados.append(novo_achado(arquivo, "comentário HTML", "comentario-oculto",
            "texto não renderizado", m.group(1), limite))

    for m in RE_BASE64.finditer(conteudo):
        decodificado = _base64_suspeito(m.group(0))
        if decodificado:
            achados.append(novo_achado(arquivo, "bloco codificado", "codificacao-oculta",
                "base64 que decodifica em texto legível", decodificado, limite))
    return achados
