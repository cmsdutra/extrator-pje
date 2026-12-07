"""
Ruído típico de páginas do PJe/Supersapiens: cabeçalho "Documento id",
rodapé "Num. X - Pág. Y", assinatura eletrônica, URLs e carimbos.

Usado para medir o texto ÚTIL de uma página, tanto na triagem do texto nativo
(Fase 3) quanto na avaliação do OCR (Fase 4). Nesta última, sem a limpeza, uma
foto sem texto "passava" com alta confiança: o Tesseract lia o cabeçalho e o
rodapé do PJe impressos sobre a imagem, e a cascata nunca desistia.
"""

import math
import re
from collections import Counter

_PADROES_RUIDO = (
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


_RE_DIGITOS = re.compile(r"\d+")
_RE_ESPACOS = re.compile(r"\s+")

#: Linhas mais curtas que isto (normalizadas) não contam como repetição:
#: "Ementa", "1", "Página" repetem por acaso.
REPETICAO_MIN_CARACTERES = 8


def normalizar_linha(linha: str) -> str:
    """Forma comparável de uma linha: minúsculas, números trocados por #, espaços únicos."""
    return _RE_ESPACOS.sub(" ", _RE_DIGITOS.sub("#", linha.lower())).strip()


def linhas_repetidas(textos: list[str], fracao: float = 0.6) -> frozenset[str]:
    """Linhas (normalizadas) presentes em pelo menos `fracao` das páginas.

    Cabeçalho, rodapé e carimbo de documento digital se repetem página a
    página; conteúdo, não. Peça de uma página só: nada a comparar.
    """
    if len(textos) < 2:
        return frozenset()
    minimo = max(2, math.ceil(fracao * len(textos)))
    contagem: Counter[str] = Counter()
    for texto in textos:
        contagem.update({n for n in (normalizar_linha(l) for l in (texto or "").splitlines())
                         if len(n) >= REPETICAO_MIN_CARACTERES})
    return frozenset(linha for linha, n in contagem.items() if n >= minimo)


def remover_ruido_pje(texto: str, repetidas: frozenset[str] = frozenset()) -> str:
    """Remove linhas que normalmente são cabeçalho/rodapé, não conteúdo da peça.

    `repetidas`: linhas normalizadas que se repetem nas páginas da peça
    (ver `linhas_repetidas`), também removidas.
    """
    linhas_uteis = []
    for linha in (texto or "").splitlines():
        stripped = linha.strip()
        if not stripped:
            continue
        if any(pattern.search(stripped) for pattern in _PADROES_RUIDO):
            continue
        if repetidas and normalizar_linha(stripped) in repetidas:
            continue
        linhas_uteis.append(stripped)
    return "\n".join(linhas_uteis)
