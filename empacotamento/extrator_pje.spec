# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller: pasta única (--onedir) com dois executáveis que dividem as bibliotecas.

  Extrator PJe(.exe)   sem terminal: interface + janela de controle (aplicativo.py)
  extrator-pje(.exe)   com terminal: mesmo programa, para --diagnostico e suporte

Gerado por empacotamento/construir.py, que depois copia o Tesseract para
`tesseract/` ao lado dos executáveis (onde ocr/tesseract.py o procura).
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

RAIZ = Path(SPECPATH).parent
ICONE = Path(SPECPATH) / "build" / "icone.ico"

datas = [
    (str(RAIZ / "web" / "templates"), "web/templates"),
    (str(RAIZ / "web" / "static"), "web/static"),
]
# keyring acha o cofre do sistema por entry points (metadados do pacote).
datas += copy_metadata("keyring")
hiddenimports = collect_submodules("keyring.backends") + [
    "visao.formatos.anthropic_messages", "visao.formatos.gemini", "visao.formatos.openai_compativel",
]

a = Analysis(
    [str(RAIZ / "aplicativo.py")],
    pathex=[str(RAIZ)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "IPython", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icone = [str(ICONE)] if ICONE.exists() else None

janela = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Extrator PJe", console=False,
             icon=icone, upx=False)
terminal = EXE(pyz, a.scripts, [], exclude_binaries=True, name="extrator-pje", console=True,
               icon=icone, upx=False)
COLLECT(janela, terminal, a.binaries, a.datas, name="Extrator PJe", upx=False)
