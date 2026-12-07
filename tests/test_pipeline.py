"""Testes do extrator PJe (adaptados de tests/test_pje.py do cofre).

Rodar, na raiz do repositório:
    python3 -m unittest discover -s tests -v

Gera um PDF no formato de exportação do PJe (sumário "Tipo | Descrição | NUM: n | data")
com peça nativa, peça escaneada girada 90°, "foto" sem texto e uma certidão com
bookmark só-título, e roda o pipeline inteiro. Os testes do pipeline exigem
`tesseract` com os idiomas `por` e `osd`; sem eles, são pulados.
"""

from __future__ import annotations

import io
import json
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import pymupdf  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

import cli  # noqa: E402
import main  # noqa: E402
import verificar_textos  # noqa: E402
from ocr import tesseract  # noqa: E402
from phases.phase6_agent_api import chunkar_peca, obter_peca  # noqa: E402

try:
    tesseract.exigir("por")
    OCR_OK = tesseract.tem_osd()
except tesseract.TesseractIndisponivel:
    OCR_OK = False

PROCESSO = "1000001-01.2026.4.01.4300"
PETICAO = ["EXCELENTISSIMO SENHOR JUIZ FEDERAL DA VARA FEDERAL", "FULANO DE TAL, brasileiro, vem propor a presente acao",
           "em face do INSTITUTO NACIONAL DO SEGURO SOCIAL, pelos fatos", "e fundamentos a seguir expostos. Requer a concessao",
           "do beneficio previdenciario desde a data do requerimento.", "Termos em que pede deferimento. Palmas, 10 de marco."]
LAUDO = ["LAUDO MEDICO PERICIAL", "O periciando apresenta incapacidade parcial e permanente",
         "para o exercicio de atividades que exijam esforco fisico.", "Data de inicio da incapacidade fixada em janeiro.",
         "Resposta aos quesitos do juizo conforme abaixo indicado.", "Perito medico nomeado pelo juizo federal."]
CERTIDAO = ["Documento id 1004 - Certidao", "CERTIDAO", "Certifico que decorreu o prazo sem manifestacao."]


def _pagina_texto(linhas, y0=90):
    doc = pymupdf.open()
    pagina = doc.new_page()
    for i, linha in enumerate(linhas):
        pagina.insert_text((60, y0 + 28 * i), linha, fontsize=13)
    return doc


def _imagem(linhas, angulo=0):
    img = Image.open(io.BytesIO(_pagina_texto(linhas)[0].get_pixmap(dpi=150).tobytes("png"))).convert("L")
    return img.rotate(angulo, expand=True, fillcolor=255)


def _foto():
    rnd = random.Random(7)
    img = Image.new("L", (900, 1200), 200)
    px = img.load()
    for _ in range(300000):
        px[rnd.randrange(900), rnd.randrange(1200)] = rnd.randrange(256)
    return img.filter(ImageFilter.GaussianBlur(2))


def gerar_pdf_pje(destino: Path) -> Path:
    """1001 nativa · 1002 escaneada girada 90° · 1003 foto sem texto · 1004 bookmark só-título."""
    pecas = [("Petição inicial", "txt", PETICAO), ("Laudo pericial", "img", _imagem(LAUDO, 90)),
             ("Documento", "img", _foto())]
    doc, toc = pymupdf.open(), []
    for n, (tipo, kind, conteudo) in enumerate(pecas, 1):
        toc.append([1, f"{tipo} | {tipo} | NUM: {1000 + n} | 0{n}/03/2026 10:00", len(doc) + 1])
        if kind == "txt":
            doc.insert_pdf(_pagina_texto(conteudo))
        else:
            buf = io.BytesIO()
            conteudo.save(buf, "PNG")
            w, h = conteudo.size
            pg = doc.new_page(width=w * 72 / 150, height=h * 72 / 150)
            pg.insert_image(pg.rect, stream=buf.getvalue())
    toc.append([1, "Certidão", len(doc) + 1])
    doc.insert_pdf(_pagina_texto(CERTIDAO, y0=40))  # cabeçalho nos 80 pt do topo
    doc.set_toc(toc)
    doc.set_metadata({"title": f"PROCESSO: {PROCESSO} - PROCEDIMENTO COMUM"})
    doc.save(destino)
    return destino


def rodar(funcao, *argv) -> tuple[object, str, str]:
    saida, erro = io.StringIO(), io.StringIO()
    with redirect_stdout(saida), redirect_stderr(erro):
        retorno = funcao(list(argv))
    return retorno, saida.getvalue(), erro.getvalue()


@unittest.skipUnless(OCR_OK, "Tesseract com por+osd indisponível")
class TestePipeline(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.pasta = Path(cls._tmp.name)
        pdf = gerar_pdf_pje(cls.pasta / f"{PROCESSO}.pdf")
        cls.resultado = main.executar_pipeline(pdf, cls.pasta / "saida")
        cls.out = cls.resultado["output_dir"]
        cls.indice_path = cls.out / "index.json"
        cls.indice = json.loads(cls.indice_path.read_text(encoding="utf-8"))
        cls.auto = json.loads((cls.out / "ocr_autocheck.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def texto(self, num):
        return (self.out / "texts" / f"{num}.txt").read_text(encoding="utf-8")

    def test_indice_com_as_quatro_pecas(self):
        self.assertEqual([p["num"] for p in self.indice["pecas"]], ["1001", "1002", "1003", "1004"])
        self.assertEqual(self.indice["pecas"][1]["tipo"], "Laudo pericial")
        self.assertEqual(self.indice["processo"], PROCESSO)  # número CNJ completo
        self.assertTrue(self.out.name.startswith(f"{PROCESSO}_"))
        for peca in self.indice["pecas"]:
            self.assertNotIn("\\", peca["caminho_txt"])  # separador "/" em qualquer SO
            self.assertTrue((self.out / peca["caminho_txt"]).is_file())

    def test_bookmark_so_titulo_vira_peca(self):
        peca = self.indice["pecas"][3]
        self.assertEqual((peca["tipo"], peca["metodo_identificacao"]), ("Certidão", "toc_titulo_simples"))
        self.assertIn("Certifico que decorreu o prazo", self.texto("1004"))

    def test_peca_nativa_sem_ocr_e_com_marcador(self):
        self.assertEqual(self.auto["1001"]["status"], "nao_necessario")
        texto = self.texto("1001")
        self.assertTrue(texto.startswith("[--- PÁG. 1 ---]"))
        self.assertIn("INSTITUTO NACIONAL DO SEGURO SOCIAL", texto)

    def test_pagina_girada_e_endireitada_e_lida(self):
        pagina = self.auto["1002"]["paginas"][0]
        self.assertEqual((pagina["status"], pagina["angulo"]), ("resolvido", 270))
        self.assertGreaterEqual(pagina["qualidade"]["confianca"], 60)
        self.assertIn("LAUDO MEDICO PERICIAL", self.texto("1002"))
        self.assertTrue((self.out / "ocr_raw" / "1002.txt").is_file())

    def test_foto_sem_texto_vira_pendencia_para_visao(self):
        pagina = self.auto["1003"]["paginas"][0]
        self.assertEqual(pagina["status"], "pendente")
        self.assertTrue(pagina["desistiu"])
        self.assertLessEqual(pagina["tentativas"], 5)  # desistência cedo, não a cascata inteira
        self.assertTrue((self.out / pagina["imagem_visao"]).is_file())
        self.assertEqual(self.resultado["pendencias_ocr"], 1)

    def test_cli_obter(self):
        _, saida, _ = rodar(cli.main, "--indice", str(self.indice_path), "obter", "1001")
        self.assertIn("INSTITUTO NACIONAL", saida)

    def test_verificar_aponta_so_a_foto(self):
        relatorio = self.pasta / "verificacao.json"
        codigo, _, _ = rodar(verificar_textos.main, "--indice", str(self.indice_path), "--json", str(relatorio))
        self.assertEqual(codigo, 1)  # 1 = há páginas para visão
        pendencias = json.loads(relatorio.read_text(encoding="utf-8"))["pendencias"]
        self.assertEqual([(p["num"], p["pagina"]) for p in pendencias], [("1003", 1)])


class TesteErros(unittest.TestCase):

    def test_pdf_ausente(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                main.executar_pipeline(Path(d) / "nao-existe.pdf", d)

    def test_pdf_sem_pecas(self):
        with tempfile.TemporaryDirectory() as d:
            vazio = Path(d) / "vazio.pdf"
            doc = pymupdf.open()
            doc.new_page()
            doc.save(vazio)
            with self.assertRaisesRegex(RuntimeError, "Nenhuma peça"):
                main.executar_pipeline(vazio, d)


class TestePastaDeSaida(unittest.TestCase):

    def test_mesmo_segundo_nao_colide(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "saida"
            pastas = [main._criar_output_dir(base, PROCESSO, "20261207_100000") for _ in range(3)]
            self.assertEqual([p.name for p in pastas], [f"{PROCESSO}_20261207_100000",
                                                        f"{PROCESSO}_20261207_100000_2",
                                                        f"{PROCESSO}_20261207_100000_3"])


class TesteIndiceEntreSistemas(unittest.TestCase):
    """Índice gravado no Windows (BOM, `texts\\n.txt`) precisa abrir no Linux."""

    def test_obter_e_chunkar_com_barra_invertida_e_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / "texts").mkdir()
            (source / "texts/1001.txt").write_text("Texto da peça.\n\nSegundo parágrafo.", encoding="utf-8")
            indice = source / "index.json"
            indice.write_text(json.dumps({"pecas": [{"num": "1001", "tipo": "Petição",
                                                     "caminho_txt": "texts\\1001.txt"}]}), encoding="utf-8-sig")
            self.assertTrue(obter_peca("1001", indice).startswith("Texto da peça."))
            self.assertTrue(chunkar_peca("1001", indice))


if __name__ == "__main__":
    unittest.main()
