"""
Fase 5 — Sanitização e Persistência de Dados

Consolida o texto de cada peça (nativo + OCR), aplica limpeza e grava
em output/texts/<num>.txt com codificação UTF-8.

Quando a Fase 3 entrega o texto por página (`paginas_texto`), nativo e OCR são
intercalados na ordem física, e cada página começa com um marcador:
  [--- PÁG. N ---]                                 texto nativo
  [--- CONTEÚDO EXTRAÍDO POR OCR | PÁG. N ---]     texto de OCR
N é a página relativa à peça (1-based). Os marcadores permitem citar a página
e são a base da verificação por página (verificar_textos.py), já que os
rodapés "Num. X - Pág. N" do PJe são removidos na sanitização.

Rotinas de sanitização:
  - Remove cabeçalhos de navegação ("Documento id XXXX - Tipo")
  - Remove rodapés e carimbos do PJe/Supersapiens ("Num. X - Pág. Y",
    "Assinado eletronicamente por", "Número do documento", URLs)
  - Colapsa sequências de linhas em branco (> 2 consecutivas → 1)
  - Remove hifenização de quebra de linha (palavra- \n palavra)
  - Strip de espaços no início e fim de cada linha

Falha na gravação de um arquivo não interrompe o lote.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from logger import get_logger

log = get_logger(__name__)

# Regex de sanitização
_re_cabecalho = re.compile(r"Documento\s+id\s+\d+\s*[-–]\s*.+", re.IGNORECASE)
_re_hifenizacao = re.compile(r"(\w)-\s*\n\s*(\w)")
_re_linhas_vazias = re.compile(r"\n{3,}")
_re_marcador_pagina = re.compile(r"^\[---.*PÁG\.\s*\d+\s*---\]$", re.MULTILINE)
_re_ruido_linha = re.compile(
    r"("
    r"^Num\.\s*\d+\s*[-–]\s*P[aá]g\.\s*\d+"
    r"|^Assinado eletronicamente por:"
    r"|^N[úu]mero do documento:"
    r"|https?://"
    r"|supersapiens\.agu\.gov\.br"
    r"|pje\d*g?\.trf\d+\.jus\.br"
    r")",
    re.IGNORECASE,
)


def _sanitizar(texto: str) -> str:
    """Aplica as rotinas de limpeza ao texto bruto."""
    # Remove cabeçalhos repetidos de página
    texto = _re_cabecalho.sub("", texto)
    # Reconecta palavras hifenizadas na quebra de linha
    texto = _re_hifenizacao.sub(r"\1\2", texto)
    # Normaliza espaços em cada linha
    # Linhas de rodapé/carimbo viram linha em branco (colapsada logo abaixo)
    linhas = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if _re_ruido_linha.search(linha):
            linha = ""
        linhas.append(linha)
    texto = "\n".join(linhas)
    # Colapsa excesso de linhas em branco
    texto = _re_linhas_vazias.sub("\n\n", texto)
    return texto.strip()


def _mesclar_textos(texto_nativo: str, texto_ocr: str) -> str:
    """
    Combina texto nativo com texto OCR.
    O texto OCR é acrescentado após o nativo, separado por marcador.
    """
    partes = []
    if texto_nativo.strip():
        partes.append(texto_nativo)
    if texto_ocr.strip():
        partes.append("\n\n[--- CONTEÚDO EXTRAÍDO POR OCR ---]\n\n")
        partes.append(texto_ocr)
    return "".join(partes)


def _mesclar_paginas(paginas_texto: list[dict], textos_ocr_por_pagina: dict[int, str]) -> str:
    """Combina texto nativo e OCR preservando a ordem física das páginas."""
    partes = []
    for pagina in sorted(paginas_texto, key=lambda item: item["pagina"]):
        n = pagina["pagina"]
        if pagina.get("fonte") == "ocr_pendente":
            texto = textos_ocr_por_pagina.get(n - 1, "")
            partes.append(f"[--- CONTEÚDO EXTRAÍDO POR OCR | PÁG. {n} ---]\n\n")
        else:
            texto = pagina.get("texto") or ""
            partes.append(f"[--- PÁG. {n} ---]\n\n")
        partes.append(texto)
        partes.append("\n\n")
    return "".join(partes)


def gravar_peca(
    num: str,
    texto_nativo: str,
    texts_dir: Path,
    texto_ocr: str = "",
    paginas_texto: list[dict] | None = None,
    textos_ocr_por_pagina: dict[int, str] | None = None,
) -> Path | None:
    """
    Sanitiza e grava o texto de uma peça em <texts_dir>/<num>.txt.

    Parâmetros
    ----------
    num         : ID da peça
    texto_nativo: texto extraído nativamente
    texts_dir   : diretório de destino dos arquivos .txt
    texto_ocr   : texto extraído por OCR (opcional)
    paginas_texto: texto por página da Fase 3; quando informado, a mesclagem é
                   por página (com marcadores) e texto_nativo/texto_ocr são ignorados
    textos_ocr_por_pagina: {idx_relativo_0based: texto} da Fase 4

    Retorna o Path do arquivo gravado, ou None em caso de erro.
    """
    texts_dir.mkdir(parents=True, exist_ok=True)
    if paginas_texto is not None:
        texto_bruto = _mesclar_paginas(paginas_texto, textos_ocr_por_pagina or {})
    else:
        texto_bruto = _mesclar_textos(texto_nativo, texto_ocr)
    texto_limpo = _sanitizar(texto_bruto)

    if not _re_marcador_pagina.sub("", texto_limpo).strip():
        log.warning("Fase 5 | Peça %s | Texto vazio após sanitização — arquivo não gravado", num)
        return None

    destino = texts_dir / f"{num}.txt"
    try:
        destino.write_text(texto_limpo, encoding="utf-8")
        log.debug(
            "Fase 5 | Peça %s | Gravado: %s | %d bytes",
            num,
            destino.name,
            destino.stat().st_size,
        )
        return destino
    except OSError as exc:
        log.error("Fase 5 | Peça %s | Falha na gravação: %s", num, exc)
        return None


def executar(
    resultados_fase3: dict,
    textos_ocr: dict,
    texts_dir: Path,
) -> dict:
    """
    Persiste todas as peças em disco.

    Parâmetros
    ----------
    resultados_fase3 : dict {num: {texto_nativo, paginas_ocr, ...}}
    textos_ocr       : dict {num: texto_ocr}  (pode ser vazio)
    texts_dir        : diretório de destino dos arquivos .txt

    Retorno
    -------
    dict {num: Path | None}
    """
    log.info("Fase 5 | Iniciando persistência — %d peças", len(resultados_fase3))

    arquivos = {}
    gravados = 0
    falhas = 0

    for num, res in resultados_fase3.items():
        ocr = textos_ocr.get(num, "")
        path = gravar_peca(num, res["texto_nativo"], texts_dir, ocr)
        arquivos[num] = path
        if path:
            gravados += 1
        else:
            falhas += 1

    log.info(
        "Fase 5 | Concluída — gravados=%d | falhas=%d | diretório=%s",
        gravados,
        falhas,
        texts_dir,
    )
    return arquivos
