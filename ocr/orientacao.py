"""Orientação da página antes do OCR.

Página girada vira lixo no OCR e, sem a nota de confiança, passava como lida.

Método
------
1. OSD do Tesseract, aceito se a confiança for >= `MIN_CONFIANCA_OSD`
   (calibração: páginas com texto 7,5 a 15; lixo/foto <= 1,1).
2. Senão, testa os quatro ângulos e fica com o de maior confiança média de OCR
   (com um mínimo de palavras). Mais caro, mas não depende de palavra-chave de
   um tipo de documento.

Ângulos no padrão do Pillow (`Image.rotate`, anti-horário). O OSD informa o
giro horário (`Rotate`); por isso a conversão 360 - giro.
"""

from __future__ import annotations

from PIL import Image

from . import tesseract

MIN_CONFIANCA_OSD = 2.0
#: Maior lado da cópia reduzida usada no teste dos 4 ângulos (~150 DPI numa A4): basta para
#: decidir a orientação e corta o custo do teste pela metade ou mais.
LADO_MAXIMO_TESTE = 1800
MIN_PALAVRAS_TESTE = 8
ANGULOS = (0, 90, 180, 270)


def girar(img: Image.Image, angulo: int) -> Image.Image:
    """Gira no sentido anti-horário, ampliando a tela e preenchendo de branco."""
    return img.rotate(angulo, expand=True, fillcolor="white") if angulo % 360 else img


def detectar(img: Image.Image, idioma: str = "por", psm: int = 6) -> tuple[int, str]:
    """Ângulo (Pillow) que endireita a página e o método usado: "osd", "teste" ou "indefinido"."""
    resultado = tesseract.osd(img)
    if resultado and resultado[1] >= MIN_CONFIANCA_OSD:
        return (360 - resultado[0]) % 360, "osd"
    melhor, melhor_conf = 0, -1.0
    reduzida = img.copy()
    reduzida.thumbnail((LADO_MAXIMO_TESTE, LADO_MAXIMO_TESTE))
    for angulo in ANGULOS:
        leitura = tesseract.ler(girar(reduzida, angulo), idioma, psm)
        if leitura.palavras >= MIN_PALAVRAS_TESTE and leitura.confianca > melhor_conf:
            melhor, melhor_conf = angulo, leitura.confianca
    return (melhor, "teste") if melhor_conf >= 0 else (0, "indefinido")
