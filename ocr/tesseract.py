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

Onde o programa é procurado, nesta ordem (`localizar`):
  1. variável de ambiente `EXTRATOR_TESSERACT` (caminho do executável);
  2. pasta `tesseract/` ao lado do executável empacotado (PyInstaller), ou da
     raiz do projeto: é o Tesseract embutido no instalador do Windows. Os
     idiomas dela (`tesseract/tessdata/`) são usados via `TESSDATA_PREFIX`;
  3. `PATH`;
  4. instalações padrão do Windows.

No Windows, toda execução usa `CREATE_NO_WINDOW`: num programa sem console (a
interface empacotada), cada chamada abriria uma janela de terminal.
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


#: Flags de subprocess: sem janela de console no Windows.
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _pasta_do_programa() -> Path:
    """Pasta do executável empacotado (PyInstaller) ou raiz do projeto."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _embutido() -> Path | None:
    """Executável do Tesseract embutido em `tesseract/`, se houver."""
    nome = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    candidato = _pasta_do_programa() / "tesseract" / nome
    return candidato if candidato.is_file() else None


def caminho_para_tesseract(caminho: Path | str) -> str:
    """Caminho que o Tesseract do Windows consegue abrir.

    O Tesseract do Windows abre arquivos e lista pastas pela página de código
    ANSI, não por Unicode: um caminho com acento (pasta "Ação", usuário
    "João" na pasta temporária ou na instalação em AppData) some para ele.
    Usa o nome curto 8.3 (só ASCII) que o Windows mantém para esses caminhos;
    fora do Windows, ou sem acento, devolve o caminho como está.
    """
    texto = str(caminho)
    if sys.platform != "win32" or texto.isascii():
        return texto
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetShortPathNameW(texto, buffer, len(buffer))
    return buffer.value if 0 < n < len(buffer) else texto


def _ambiente() -> dict[str, str]:
    """Ambiente das execuções: 1 thread por execução e, no embutido, os idiomas dele."""
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    embutido = _embutido()
    if embutido and localizar() == str(embutido) and "TESSDATA_PREFIX" not in os.environ:
        env["TESSDATA_PREFIX"] = caminho_para_tesseract(embutido.parent / "tessdata")
    return env


def _rodar(argumentos: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run([localizar(), *argumentos], capture_output=True, text=True,
                          timeout=timeout, env=_ambiente(), creationflags=_FLAGS)


@lru_cache(maxsize=None)
def localizar() -> str:
    """Caminho do executável do Tesseract (ver ordem de busca no topo do módulo)."""
    informado = os.environ.get("EXTRATOR_TESSERACT")
    if informado:
        if Path(informado).is_file():
            return informado
        raise TesseractIndisponivel(f"EXTRATOR_TESSERACT aponta para arquivo inexistente: {informado}")
    embutido = _embutido()
    if embutido:
        return str(embutido)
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
    saida = _rodar(["--list-langs"], 30)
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
    # 1 thread por execução (_ambiente): o paralelismo vem de rodar várias páginas ao mesmo tempo.
    pasta_curta = Path(caminho_para_tesseract(pasta.name))  # a saída não existe ainda: encurta a pasta
    proc = _rodar([caminho_para_tesseract(png), str(pasta_curta / base.name), *argumentos], timeout)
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
