"""
Ruído típico de páginas do PJe/Supersapiens: cabeçalho "Documento id",
rodapé "Num. X - Pág. Y", assinatura eletrônica, URLs e carimbos.

Usado para medir o texto ÚTIL de uma página, tanto na triagem do texto nativo
(Fase 3) quanto na avaliação do OCR (Fase 4). Nesta última, sem a limpeza, uma
foto sem texto "passava" com alta confiança: o Tesseract lia o cabeçalho e o
rodapé do PJe impressos sobre a imagem, e a cascata nunca desistia.
"""

import re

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


def remover_ruido_pje(texto: str) -> str:
    """Remove linhas que normalmente são cabeçalho/rodapé, não conteúdo da peça."""
    linhas_uteis = []
    for linha in (texto or "").splitlines():
        stripped = linha.strip()
        if not stripped:
            continue
        if any(pattern.search(stripped) for pattern in _PADROES_RUIDO):
            continue
        linhas_uteis.append(stripped)
    return "\n".join(linhas_uteis)
