"""Monta o pacote do Extrator PJe (pasta pronta + ZIP portátil).

    python empacotamento/construir.py --tesseract "C:\\Program Files\\Tesseract-OCR"

Passos:
  1. ícone (Pillow) e PyInstaller (empacotamento/extrator_pje.spec);
  2. Tesseract: executável, bibliotecas e só os idiomas usados (por, osd) e as
     configurações (txt, tsv), em `tesseract/` ao lado dos executáveis;
  3. licenças (GPL do projeto, componentes Python via pip-licenses, Tesseract);
  4. diagnóstico do pacote pronto (`extrator-pje --diagnostico`), exigindo que
     use o Tesseract embutido, não o do sistema;
  5. ZIP portátil.

Roda no Windows (CI: .github/workflows/windows.yml) e no Linux (só para
conferir o pacote: no Linux o Tesseract copiado ainda usa as bibliotecas do
sistema). O instalador (Inno Setup) é gerado depois, a partir da pasta pronta.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
AQUI = RAIZ / "empacotamento"
NOME = "Extrator PJe"
WINDOWS = sys.platform == "win32"
IDIOMAS = ("por", "osd")
REPOSITORIO = "https://github.com/cmsdutra/extrator-pje"

sys.path.insert(0, str(RAIZ))
from versao import VERSAO  # noqa: E402


if hasattr(sys.stdout, "reconfigure"):  # log do CI no Windows (cp1252)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def passo(texto: str) -> None:
    print(f"\n== {texto}", flush=True)


def gerar_icone(destino: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    destino.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 248, 248), radius=44, fill=(30, 94, 192, 255))
    try:
        fonte = ImageFont.load_default(size=96)
    except TypeError:  # Pillow antigo
        fonte = ImageFont.load_default()
    d.text((128, 132), "PJe", font=fonte, fill="white", anchor="mm")
    img.save(destino, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def pyinstaller() -> Path:
    gerar_icone(AQUI / "build" / "icone.ico")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(RAIZ / "dist"), "--workpath", str(AQUI / "build" / "pyinstaller"),
                    str(AQUI / "extrator_pje.spec")], check=True, cwd=RAIZ)
    return RAIZ / "dist" / NOME


def copiar_tesseract(origem: Path, pacote: Path, tessdata_extra: list[Path]) -> None:
    exe = "tesseract.exe" if WINDOWS else "tesseract"
    binario = origem / exe if (origem / exe).is_file() else Path(shutil.which("tesseract") or "")
    if not binario.is_file():
        sys.exit(f"Tesseract não encontrado em {origem}")
    destino = pacote / "tesseract"
    if destino.exists():
        shutil.rmtree(destino)
    (destino / "tessdata").mkdir(parents=True)
    shutil.copy2(binario, destino / exe)
    if WINDOWS:
        for dll in binario.parent.glob("*.dll"):
            shutil.copy2(dll, destino / dll.name)
    tessdata = next((p for p in (origem / "tessdata", origem.parent / "share" / "tessdata",
                                 Path("/usr/share/tesseract-ocr/5/tessdata"),
                                 Path("/usr/share/tesseract-ocr/4.00/tessdata")) if p.is_dir()), None)
    if tessdata is None:
        sys.exit("pasta tessdata não encontrada")
    for pasta in ("configs", "tessconfigs"):
        if (tessdata / pasta).is_dir():
            shutil.copytree(tessdata / pasta, destino / "tessdata" / pasta)
    for idioma in IDIOMAS:
        arquivo = next((p for p in [*tessdata_extra, tessdata / f"{idioma}.traineddata"]
                        if p.name == f"{idioma}.traineddata" and p.is_file()), None)
        if arquivo is None:
            sys.exit(f"{idioma}.traineddata não encontrado (use --tessdata)")
        shutil.copy2(arquivo, destino / "tessdata" / arquivo.name)
    for nome in ("LICENSE", "COPYING", "doc/LICENSE", "doc/COPYING"):
        if (origem / nome).is_file():
            shutil.copy2(origem / nome, destino / "LICENSE.txt")
            break
    tamanho = sum(p.stat().st_size for p in destino.rglob("*") if p.is_file()) / 1e6
    print(f"Tesseract copiado de {origem} ({tamanho:.0f} MB, idiomas: {', '.join(IDIOMAS)})")
    maiores = sorted((p for p in destino.rglob("*") if p.is_file()), key=lambda p: -p.stat().st_size)[:8]
    print("  maiores: " + ", ".join(f"{p.name} {p.stat().st_size / 1e6:.0f} MB" for p in maiores))


def licencas(pacote: Path) -> None:
    destino = pacote / "licencas"
    destino.mkdir(exist_ok=True)
    shutil.copy2(RAIZ / "LICENSE", destino / "Extrator PJe - GPL-3.0.txt")
    terceiros = subprocess.run(
        [sys.executable, "-m", "piplicenses", "--from=mixed", "--with-urls", "--with-license-file",
         "--no-license-path", "--format=plain-vertical",
         "--ignore-packages", "pyinstaller", "pyinstaller-hooks-contrib", "pip-licenses", "prettytable",
         "altgraph", "pefile", "pywin32-ctypes", "macholib", "setuptools", "wheel", "pip", "packaging",
         "wcwidth", "tomli"],
        capture_output=True, text=True, encoding="utf-8", check=True).stdout
    (destino / "componentes-python.txt").write_text(
        "Componentes Python distribuídos com o Extrator PJe e suas licenças.\n"
        "PyMuPDF é AGPL-3.0, compatível com a GPL-3.0 do Extrator PJe na distribuição conjunta.\n\n"
        + terceiros, encoding="utf-8")
    tesseract = pacote / "tesseract" / "LICENSE.txt"
    (destino / "Tesseract.txt").write_text(
        "Tesseract OCR — Apache License 2.0 — https://github.com/tesseract-ocr/tesseract\n"
        "Dados de idioma (tessdata) — Apache License 2.0 — https://github.com/tesseract-ocr/tessdata_fast\n\n"
        + (tesseract.read_text(encoding="utf-8", errors="replace") if tesseract.is_file() else ""),
        encoding="utf-8")
    (pacote / "LEIA-ME.txt").write_text(
        f"Extrator PJe {VERSAO}\n\n"
        f"Abra \"{NOME}\" para usar. A interface abre no navegador; a janelinha do programa\n"
        "reabre o navegador, abre a pasta de saída e encerra.\n\n"
        "Os resultados ficam em Documentos\\Extrator PJe (configurável na interface).\n"
        "Problemas: rode \"extrator-pje --diagnostico\" num terminal nesta pasta.\n\n"
        "Software livre (GPL-3.0). Código-fonte e licenças dos componentes:\n"
        f"{REPOSITORIO}\n"
        "pasta licencas\\\n", encoding="utf-8")


def diagnosticar(pacote: Path) -> None:
    exe = pacote / ("extrator-pje.exe" if WINDOWS else "extrator-pje")
    # Sem o Tesseract do sistema à vista: o pacote tem de achar o seu.
    env = {k: v for k, v in os.environ.items() if k not in ("EXTRATOR_TESSERACT", "TESSDATA_PREFIX")}
    r = subprocess.run([str(exe), "--diagnostico"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, cwd=pacote.parent)
    linhas = [l for l in (r.stdout + r.stderr).splitlines() if " | " not in l]  # sem o log do pipeline
    print("\n".join(linhas))
    tesseract = next((l for l in linhas if l.startswith("Tesseract:")), "")
    if r.returncode != 0:
        sys.exit("diagnóstico do pacote falhou")
    if str(pacote / "tesseract") not in tesseract:
        sys.exit(f"o pacote não usou o Tesseract embutido: {tesseract}")


def zipar(pacote: Path) -> Path:
    sufixo = "windows" if WINDOWS else sys.platform
    destino = RAIZ / "dist" / f"ExtratorPJe-{VERSAO}-{sufixo}-portatil.zip"
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for arquivo in sorted(pacote.rglob("*")):
            if arquivo.is_file():
                z.write(arquivo, Path(NOME) / arquivo.relative_to(pacote))
    print(f"{destino.name}: {destino.stat().st_size / 1e6:.0f} MB")
    return destino


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tesseract", type=Path, required=True,
                    help="pasta do Tesseract instalado (com tesseract[.exe] e tessdata/)")
    ap.add_argument("--tessdata", type=Path, action="append", default=[],
                    help="arquivo .traineddata a usar no lugar do da instalação (repetível)")
    ap.add_argument("--sem-zip", action="store_true")
    args = ap.parse_args()

    passo(f"PyInstaller ({NOME} {VERSAO})")
    pacote = pyinstaller()
    passo("Tesseract")
    copiar_tesseract(args.tesseract, pacote, args.tessdata)
    passo("Licenças")
    licencas(pacote)
    passo("Diagnóstico do pacote")
    diagnosticar(pacote)
    if not args.sem_zip:
        passo("ZIP portátil")
        zipar(pacote)
    tamanho = sum(p.stat().st_size for p in pacote.rglob("*") if p.is_file()) / 1e6
    print(f"\nPronto: {pacote} ({tamanho:.0f} MB)")


if __name__ == "__main__":
    main()
