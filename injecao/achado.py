"""O achado da varredura e a higienização do trecho mostrado ao agente.

O trecho suspeito é devolvido numa linha só, truncado e com os caracteres
invisíveis escritos por extenso (ex.: `<ZERO WIDTH SPACE>`). Assim o agente
vê o que estava escondido sem que o texto da peça chegue a ele como instrução.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from injecao.padroes import BIDI, INVISIVEIS, SEVERIDADE


@dataclass
class Achado:
    arquivo: str
    local: str          # "linha 42" | "pág. 3"
    regra: str
    severidade: str
    detalhe: str
    trecho: str


def limpar_trecho(texto: str, limite: int) -> str:
    """Higieniza o trecho: uma linha, invisíveis explicitados, tamanho limitado a `limite`."""
    saida = []
    for ch in texto:
        if ch in INVISIVEIS:
            saida.append(f"<{INVISIVEIS[ch]}>")
        elif ch in BIDI:
            saida.append(f"<{BIDI[ch]}>")
        elif ch in "\r\n\t":
            saida.append(" ")
        elif unicodedata.category(ch) in {"Cc", "Cf"}:
            saida.append(f"<U+{ord(ch):04X}>")
        else:
            saida.append(ch)
    s = re.sub(r"\s{2,}", " ", "".join(saida)).strip()
    return s[:limite] + ("…" if len(s) > limite else "")


def novo_achado(arquivo, local, regra, detalhe, trecho, limite) -> Achado:
    """Cria um `Achado` com a severidade da regra e o trecho já higienizado."""
    return Achado(arquivo, local, regra, SEVERIDADE.get(regra, "MEDIA"),
                  detalhe, limpar_trecho(trecho, limite))
