"""Acesso ao Tesseract: localizar o programa, conferir idiomas, ler imagem e orientação.

Por que chamar o binário direto (sem pytesseract)
-------------------------------------------------
Uma só execução do Tesseract pode gravar o texto (`txt`) e a tabela de
palavras com confiança (`tsv`). O pytesseract obriga a duas execuções para ter
os dois, ou não aceita `--psm` na função que junta as saídas. O texto `txt` é
o mesmo que o `image_to_string` devolveria.

Requisitos de sistema
---------------------
Binário `tesseract` com os idiomas `por` (texto) e `osd` (orientação). Na
falta, é lançado `TesseractIndisponivel` com a instrução de instalação: OCR
sem esses dados daria texto errado em silêncio.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image

#: Onde o instalador do Windows costuma pôr o Tesseract quando ele não está no PATH.
CAMINHOS_WINDOWS = [
    Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")),
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
]

INSTALACAO = (
    "Linux: sudo apt install tesseract-ocr tesseract-ocr-por tesseract-ocr-osd. "
    "Windows: winget install UB-Mannheim.TesseractOCR, marcando o idioma Portuguese no instalador."
)

#: Tempo máximo de uma execução do Tesseract, em segundos.
TIMEOUT_PADRAO = 60


class TesseractIndisponivel(RuntimeError):
    """Programa ou idioma do Tesseract ausente nesta máquina."""


@lru_cache(maxsize=None)
def localizar() -> str:
    """Caminho do executável do Tesseract (PATH ou instalação padrão do Windows)."""
    no_path = shutil.which("tesseract")
    if no_path:
        return no_path
    if sys.platform == "win32":
        for candidato in CAMINHOS_WINDOWS:
            if candidato.is_file():
                return str(candidato)
    raise TesseractIndisponivel(f"Tesseract não encontrado. Instale: {INSTALACAO}")


@lru_cache(maxsize=None)
def idiomas() -> frozenset[str]:
    """Idiomas instalados (inclui `osd`, se houver)."""
    saida = subprocess.run([localizar(), "--list-langs"], capture_output=True, text=True, timeout=30)
    linhas = (saida.stdout + saida.stderr).splitlines()
    return frozenset(l.strip() for l in linhas if l.strip() and " " not in l.strip())


def exigir(idioma: str = "por") -> None:
    """Confere programa e idioma(s) (ex.: "por" ou "por+eng"); erro com instrução se faltar."""
    faltam = [i for i in idioma.split("+") if i not in idiomas()]
    if faltam:
        raise TesseractIndisponivel(f"Idioma(s) do Tesseract ausente(s): {', '.join(faltam)}. Instale: {INSTALACAO}")


def tem_osd() -> bool:
    """True se a detecção de orientação (idioma `osd`) está disponível."""
    try:
        return "osd" in idiomas()
    except TesseractIndisponivel:
        return False


@dataclass(frozen=True)
class Leitura:
    """Resultado de uma execução de OCR sobre uma imagem."""

    texto: str
    confianca: float          # média da confiança (0–100) das palavras reconhecidas
    palavras_confiaveis: int  # palavras com confiança >= 80
    palavras: int             # palavras reconhecidas (com confiança válida)


def _executar(img: Image.Image, argumentos: list[str], timeout: int) -> tuple[Path, subprocess.CompletedProcess, tempfile.TemporaryDirectory]:
    """Grava a imagem num PNG temporário e roda o Tesseract; devolve a base dos arquivos de saída."""
    pasta = tempfile.TemporaryDirectory(prefix="extrator-pje-ocr-")
    png = Path(pasta.name) / "pagina.png"
    img.save(png)
    base = Path(pasta.name) / "saida"
    # 1 thread por execução: o paralelismo vem de rodar várias páginas ao mesmo tempo.
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    proc = subprocess.run([localizar(), str(png), str(base), *argumentos],
                          capture_output=True, text=True, timeout=timeout, env=env)
    return base, proc, pasta


def _confiancas(tsv: str) -> list[float]:
    """Confiança de cada palavra da tabela `tsv` (ignora linhas de estrutura, conf -1)."""
    valores = []
    for linha in tsv.splitlines()[1:]:
        col = linha.split("\t")
        if len(col) > 11 and col[11].strip():
            try:
                conf = float(col[10])
            except ValueError:
                continue
            if conf >= 0:
                valores.append(conf)
    return valores


def ler(img: Image.Image, idioma: str = "por", psm: int = 6, timeout: int = TIMEOUT_PADRAO) -> Leitura:
    """OCR de uma imagem: texto e confiança numa só execução."""
    base, proc, pasta = _executar(img, ["-l", idioma, "--psm", str(psm), "txt", "tsv"], timeout)
    with pasta:
        if proc.returncode != 0:
            raise RuntimeError(f"Tesseract falhou (código {proc.returncode}): {proc.stderr.strip()[:300]}")
        texto = base.with_suffix(".txt").read_text(encoding="utf-8")
        confs = _confiancas(base.with_suffix(".tsv").read_text(encoding="utf-8"))
    media = sum(confs) / len(confs) if confs else 0.0
    return Leitura(texto, round(media, 1), sum(c >= 80 for c in confs), len(confs))


def osd(img: Image.Image, timeout: int = TIMEOUT_PADRAO) -> tuple[int, float] | None:
    """Orientação pelo OSD: (giro horário que endireita a página, confiança) ou None se falhar.

    Falha típica: pouco texto na página ("Too few characters"), ou idioma `osd` ausente.
    """
    if not tem_osd():
        return None
    base, proc, pasta = _executar(img, ["--psm", "0"], timeout)
    with pasta:
        arquivo = base.with_suffix(".osd")
        if proc.returncode != 0 or not arquivo.is_file():
            return None
        dados = dict(l.split(":", 1) for l in arquivo.read_text(encoding="utf-8").splitlines() if ":" in l)
    try:
        return int(dados["Rotate"].strip()), float(dados["Orientation confidence"].strip())
    except (KeyError, ValueError):
        return None
