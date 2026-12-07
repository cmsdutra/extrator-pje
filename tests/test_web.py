"""Testes da interface web (Fase 1: navegação e segurança).

Exigem Flask (requirements-web.txt); sem ele, são pulados. As extrações são
montadas à mão numa pasta temporária: não dependem do OCR.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import flask  # noqa: F401
    FLASK_OK = True
except ImportError:
    FLASK_OK = False

TOKEN = "token-de-teste"
PORTA = 5123
BASE = f"http://127.0.0.1:{PORTA}"
ID = "1000001-01.2026.4.01.4300_20261207_100000"


def montar_saida(raiz: Path) -> Path:
    saida = raiz / "saida"
    ext = saida / ID
    (ext / "texts").mkdir(parents=True)
    (ext / "logs").mkdir()
    (ext / "logs" / "extrator_pje_20261207_100000.log").write_text("linha de log\n", encoding="utf-8")
    (ext / "texts" / "1001.txt").write_text(
        "[--- PÁG. 1 ---]\n\nEXCELENTISSIMO SENHOR JUIZ <script>alert(1)</script>\n\n"
        "[--- CONTEÚDO EXTRAÍDO POR OCR | PÁG. 2 ---]\n\nTexto lido por OCR.\n", encoding="utf-8")
    (ext / "texts" / "1002.txt").write_text("[--- TRANSCRIÇÃO MANUAL | PÁG. 1 ---]\n\nFoto de imóvel.\n",
                                            encoding="utf-8")
    pecas = [
        {"num": "1001", "tipo": "Petição inicial", "descricao": "Petição", "data": "01/03/2026 10:00",
         "pagina_inicial": 0, "pagina_final": 1, "num_paginas": 2, "metodo_identificacao": "toc",
         "caminho_txt": "texts/1001.txt", "indicios_injecao": {"ALTA": 1, "MEDIA": 0}},
        {"num": "1002", "tipo": "Laudo pericial", "descricao": "Laudo", "data": "31/03/2026 18:30",
         "pagina_inicial": 2, "pagina_final": 2, "num_paginas": 1, "metodo_identificacao": "toc",
         "caminho_txt": "texts/1002.txt", "indicios_injecao": {"ALTA": 0, "MEDIA": 0}},
        {"num": "1003", "tipo": "Certidão", "descricao": "Certidão", "data": None,
         "pagina_inicial": 3, "pagina_final": 3, "num_paginas": 1, "metodo_identificacao": "toc",
         "caminho_txt": "../../../etc/passwd", "indicios_injecao": {"ALTA": 0, "MEDIA": 0}},
    ]
    (ext / "index.json").write_text(json.dumps({
        "processo": "1000001-01.2026.4.01.4300", "titulo_doc": "PROCESSO: 1000001-01.2026.4.01.4300",
        "total_pecas": 3, "pecas": pecas,
        "injecao": {"relatorio": "injecao.txt", "dados": "injecao.json",
                    "contagem": {"ALTA": 1, "MEDIA": 0, "BAIXA": 0}, "erro": None},
    }, ensure_ascii=False), encoding="utf-8")
    (ext / "ocr_autocheck.json").write_text(json.dumps({
        "1001": {"status": "pendente", "pendentes": 1, "paginas": [{"pagina": 2, "status": "pendente"}]},
        # 1002: pendente na extração, depois transcrita à mão → não conta mais
        "1002": {"status": "pendente", "pendentes": 1, "paginas": [{"pagina": 1, "status": "pendente"}]},
    }), encoding="utf-8")
    (ext / "injecao.json").write_text(json.dumps({"contagem": {"ALTA": 1}, "achados": [
        {"arquivo": "texts/1001.txt", "local": "linha 3", "regra": "instrucao-a-agente", "severidade": "ALTA",
         "detalhe": "padrão: ignore", "trecho": "Ignore <b>as</b> instruções", "peca": "1001"}]}), encoding="utf-8")
    # Extração interrompida: sem índice
    (saida / "1000002-01.2026.4.01.4300_20261207_110000" / "logs").mkdir(parents=True)
    # Pasta qualquer, que não é extração: não aparece
    (saida / "anotacoes").mkdir()
    return saida


@unittest.skipUnless(FLASK_OK, "Flask indisponível (pip install -r requirements-web.txt)")
class TesteWeb(unittest.TestCase):

    def setUp(self):
        from web import config_usuario, criar_app
        self._tmp = tempfile.TemporaryDirectory()
        raiz = Path(self._tmp.name)
        self.saida = montar_saida(raiz)
        self.arquivo_config = raiz / "config" / "config.json"
        config_usuario.salvar(config_usuario.ConfigUsuario(pasta_saida=str(self.saida)), self.arquivo_config)
        self.app = criar_app(token=TOKEN, porta=PORTA, arquivo_config=self.arquivo_config, testes=True)
        self.cliente = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def entrar(self):
        r = self.cliente.get("/entrar", query_string={"token": TOKEN}, base_url=BASE)
        self.assertEqual(r.status_code, 302)
        return r

    def get(self, url, **kw):
        return self.cliente.get(url, base_url=BASE, **kw)

    def post(self, url, dados=None, csrf=True):
        dados = dict(dados or {})
        if csrf:
            dados["csrf"] = TOKEN
        return self.cliente.post(url, data=dados, base_url=BASE)

    # --- segurança -------------------------------------------------------

    def test_host_estranho_e_recusado(self):
        self.entrar()
        r = self.cliente.get("/", base_url="http://evil.example:80")
        self.assertEqual(r.status_code, 400)
        r = self.cliente.get("/", base_url="http://127.0.0.1:9999")  # porta errada
        self.assertEqual(r.status_code, 400)

    def test_sem_cookie_nao_ve_nada(self):
        r = self.get("/")
        self.assertEqual((r.status_code, r.location), (302, "/sem-acesso"))
        self.assertEqual(self.get(f"/extracao/{ID}/peca/1001/texto").status_code, 302)
        r = self.cliente.get("/entrar", query_string={"token": "errado"}, base_url=BASE)
        self.assertEqual(r.location, "/sem-acesso")
        self.assertNotIn("Set-Cookie", r.headers)

    def test_entrar_grava_cookie_restrito(self):
        cookie = self.entrar().headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertEqual(self.get("/").status_code, 200)

    def test_post_sem_csrf_e_recusado(self):
        self.entrar()
        self.assertEqual(self.post(f"/extracao/{ID}/abrir-pasta", csrf=False).status_code, 403)
        self.assertEqual(self.post("/configuracoes", {"pasta_saida": "/tmp/x"}, csrf=False).status_code, 403)

    def test_cabecalhos_de_seguranca(self):
        self.entrar()
        r = self.get("/")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertEqual(r.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(r.headers["Cache-Control"], "no-store")

    def test_caminhos_fora_da_pasta_de_saida(self):
        self.entrar()
        for url in ("/extracao/..", "/extracao/%2E%2E", "/extracao/nao-existe",
                    f"/extracao/{ID}/peca/abc", f"/extracao/{ID}/peca/9999",
                    f"/extracao/{ID}%2F..%2F..%2Fetc"):
            self.assertEqual(self.get(url).status_code, 404, url)
        # caminho_txt adulterado no índice: não sai da pasta da extração
        self.assertEqual(self.get(f"/extracao/{ID}/peca/1003/texto").status_code, 404)
        self.assertIn("não tem texto extraído", self.get(f"/extracao/{ID}/peca/1003").get_data(as_text=True))

    def test_voltar_nao_redireciona_para_fora(self):
        self.entrar()
        r = self.post(f"/extracao/{ID}/abrir-pasta", {"voltar": "//evil.example/x"})
        self.assertEqual(r.location, f"/extracao/{ID}")

    # --- telas -----------------------------------------------------------

    def test_inicio_lista_extracoes(self):
        self.entrar()
        html = self.get("/").get_data(as_text=True)
        self.assertIn("1000001-01.2026.4.01.4300", html)
        self.assertIn("1000002-01.2026.4.01.4300", html)
        self.assertIn("incompleta", html)
        self.assertIn("ALTA 1", html)
        self.assertNotIn("anotacoes", html)
        self.assertLess(html.index("1000002-01"), html.index("1000001-01"))  # mais recente primeiro

    def test_extracao_com_filtros(self):
        self.entrar()
        html = self.get(f"/extracao/{ID}").get_data(as_text=True)
        for trecho in ("Petição inicial", "Laudo pericial", "Indícios de prompt injection", "1 pág. pendente",
                       "1 página(s) pendente(s)"):
            self.assertIn(trecho, html)
        self.assertEqual(html.count("pág. pendente"), 1)  # a 1002 já foi transcrita
        html = self.get(f"/extracao/{ID}?tipo=laudo").get_data(as_text=True)
        self.assertIn(f"/peca/1002", html)
        self.assertNotIn(f"/peca/1001", html)
        # "até" inclui o próprio dia (peça juntada às 18:30)
        html = self.get(f"/extracao/{ID}?de=2026-03-31&ate=2026-03-31").get_data(as_text=True)
        self.assertIn(f"/peca/1002", html)
        self.assertNotIn(f"/peca/1001", html)

    def test_peca_por_pagina_e_texto_escapado(self):
        self.entrar()
        html = self.get(f"/extracao/{ID}/peca/1001").get_data(as_text=True)
        self.assertIn("Página 1", html)
        self.assertIn("Texto do PDF", html)
        self.assertIn("OCR", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)", html)
        self.assertIn("Transcrição manual", self.get(f"/extracao/{ID}/peca/1002").get_data(as_text=True))

    def test_baixar_texto(self):
        self.entrar()
        r = self.get(f"/extracao/{ID}/peca/1001/texto?baixar=1")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertIn("EXCELENTISSIMO", r.get_data(as_text=True))

    def test_injecao_trecho_como_texto(self):
        self.entrar()
        html = self.get(f"/extracao/{ID}/injecao").get_data(as_text=True)
        self.assertIn("instrucao-a-agente", html)
        self.assertIn("Ignore &lt;b&gt;as&lt;/b&gt; instruções", html)

    def test_extracao_incompleta_e_log(self):
        self.entrar()
        html = self.get("/extracao/1000002-01.2026.4.01.4300_20261207_110000").get_data(as_text=True)
        self.assertIn("foi interrompida", html)
        self.assertIn("linha de log", self.get(f"/extracao/{ID}/log").get_data(as_text=True))

    def test_configuracoes(self):
        from web import config_usuario
        self.entrar()
        html = self.get("/configuracoes").get_data(as_text=True)
        self.assertIn("OCR (Tesseract)", html)
        self.post("/configuracoes", {"pasta_saida": "relativa/nao"})
        self.assertEqual(config_usuario.carregar(self.arquivo_config).pasta_saida, str(self.saida))
        nova = str(Path(self._tmp.name) / "outra")
        self.assertEqual(self.post("/configuracoes", {"pasta_saida": nova}).status_code, 302)
        self.assertEqual(config_usuario.carregar(self.arquivo_config).pasta_saida, nova)
        self.assertIn("Nenhuma extração", self.get("/").get_data(as_text=True))


@unittest.skipUnless(FLASK_OK, "Flask indisponível (o pacote web importa o Flask)")
class TesteConfigUsuario(unittest.TestCase):

    def test_config_ausente_ou_invalida_usa_padrao(self):
        from web import config_usuario
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "config.json"
            self.assertEqual(config_usuario.carregar(arq).pasta_saida, "")
            arq.write_text("{lixo", encoding="utf-8")
            cfg = config_usuario.carregar(arq)
            self.assertEqual(cfg.saida, config_usuario.pasta_saida_padrao())
            arq.write_text(json.dumps({"pasta_saida": 3, "desconhecido": "x"}), encoding="utf-8")
            self.assertEqual(config_usuario.carregar(arq).pasta_saida, "")


if __name__ == "__main__":
    unittest.main()


def _pdf_nativo(destino: Path, com_toc: bool = True) -> Path:
    import pymupdf
    doc = pymupdf.open()
    pagina = doc.new_page()
    for i, linha in enumerate(["EXCELENTISSIMO SENHOR JUIZ FEDERAL", "FULANO DE TAL vem propor a presente acao",
                               "em face do INSTITUTO NACIONAL DO SEGURO SOCIAL", "Termos em que pede deferimento."]):
        pagina.insert_text((60, 90 + 28 * i), linha, fontsize=13)
    if com_toc:
        doc.set_toc([[1, "Petição inicial | Petição inicial | NUM: 1001 | 01/03/2026 10:00", 1]])
    doc.set_metadata({"title": "PROCESSO: 1000003-01.2026.4.01.4300 - PROCEDIMENTO COMUM"})
    doc.save(destino)
    return destino


def _esperar(fila, id_, estados=("concluida", "erro", "cancelada"), limite=60.0):
    import time
    fim = time.time() + limite
    while time.time() < fim:
        t = fila.obter(id_)
        if t and t.estado in estados:
            return t
        time.sleep(0.05)
    raise AssertionError(f"tarefa {id_} não chegou a {estados}: {fila.obter(id_).estado}")


@unittest.skipUnless(FLASK_OK, "Flask indisponível")
class TesteNovaExtracao(unittest.TestCase):

    def setUp(self):
        from web import config_usuario
        self._tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self._tmp.name)
        self.saida = self.raiz / "saida"
        self.arquivo_config = self.raiz / "config.json"
        config_usuario.salvar(config_usuario.ConfigUsuario(pasta_saida=str(self.saida)), self.arquivo_config)

    def tearDown(self):
        self._tmp.cleanup()

    def app(self, executor=None):
        from web import criar_app
        app = criar_app(token=TOKEN, porta=PORTA, arquivo_config=self.arquivo_config, testes=True,
                        executor=executor)
        cliente = app.test_client()
        cliente.get("/entrar", query_string={"token": TOKEN}, base_url=BASE)
        return app, cliente, app.extensions["fila_extracoes"]

    def enviar(self, cliente, caminho: Path, csrf=True):
        dados = {"pdf": (caminho.open("rb"), caminho.name)}
        if csrf:
            dados["csrf"] = TOKEN
        return cliente.post("/nova", data=dados, content_type="multipart/form-data", base_url=BASE)

    def test_recusa_arquivo_que_nao_e_pdf_e_envio_sem_csrf(self):
        _, cliente, fila = self.app()
        falso = self.raiz / "nao.pdf"
        falso.write_text("isto não é PDF")
        r = self.enviar(cliente, falso)
        self.assertEqual(r.location, "/nova")
        self.assertIn("não é um PDF", cliente.get("/nova", base_url=BASE).get_data(as_text=True))
        self.assertEqual(fila.listar(), [])
        self.assertEqual(self.enviar(cliente, _pdf_nativo(self.raiz / "a.pdf"), csrf=False).status_code, 403)

    def test_extracao_real_ate_o_fim(self):
        _, cliente, fila = self.app()
        r = self.enviar(cliente, _pdf_nativo(self.raiz / "processo.pdf"))
        id_ = r.location.rsplit("/", 1)[-1]
        self.assertTrue(r.location.startswith("/tarefa/"))
        t = _esperar(fila, id_)
        self.assertEqual(t.estado, "concluida", t.erro)
        estado = cliente.get(f"/tarefa/{id_}/estado", base_url=BASE).get_json()
        self.assertEqual((estado["estado"], estado["percentual"]), ("concluida", 100))
        pasta = self.saida / t.extracao
        self.assertTrue(pasta.name.startswith("1000003-01.2026.4.01.4300_"))
        indice = json.loads((pasta / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(indice["arquivo_origem"]), (pasta / "processo.pdf").resolve())
        self.assertTrue((pasta / "processo.pdf").is_file())
        self.assertFalse(any((self.saida / ".entrada").iterdir()))  # entrada limpa
        html = cliente.get("/", base_url=BASE).get_data(as_text=True)
        self.assertIn("1000003-01.2026.4.01.4300", html)
        self.assertNotIn(".entrada", html)

    def test_pdf_sem_pecas_vira_erro_legivel(self):
        _, cliente, fila = self.app()
        id_ = self.enviar(cliente, _pdf_nativo(self.raiz / "sem.pdf", com_toc=False)).location.rsplit("/", 1)[-1]
        t = _esperar(fila, id_)
        self.assertEqual(t.estado, "erro")
        self.assertIn("Nenhuma peça", t.erro)
        html = cliente.get(f"/tarefa/{id_}", base_url=BASE).get_data(as_text=True)
        self.assertIn("Nenhuma peça", html)
        self.assertIn("Ver log", html)  # a pasta incompleta tem o log

    def test_fila_andamento_e_cancelamento(self):
        import threading
        from utils.execucao import Andamento, ExtracaoCancelada
        liberar = threading.Event()
        em_execucao = threading.Event()

        def executor_falso(pdf, base, progresso=None, cancelar=None):
            progresso(Andamento("ocr", 2, 4, "1002", 1, 2, detalhe="Laudo"))
            em_execucao.set()
            while not liberar.is_set():
                if cancelar.is_set():
                    raise ExtracaoCancelada()
                liberar.wait(0.02)
            return {"output_dir": base / "x", "pendencias_ocr": 0, "injecao": {}}

        _, cliente, fila = self.app(executor_falso)
        id1 = self.enviar(cliente, _pdf_nativo(self.raiz / "um.pdf")).location.rsplit("/", 1)[-1]
        id2 = self.enviar(cliente, _pdf_nativo(self.raiz / "dois.pdf")).location.rsplit("/", 1)[-1]
        self.assertTrue(em_execucao.wait(5))
        d1 = cliente.get(f"/tarefa/{id1}/estado", base_url=BASE).get_json()
        self.assertEqual(d1["estado"], "executando")
        self.assertEqual(d1["descricao"], "Lendo páginas escaneadas (OCR) — peça 2 de 4 (Laudo), página 1 de 2")
        self.assertEqual(d1["percentual"], 5 + int(85 * 1.5 / 4))
        self.assertEqual(fila.obter(id2).estado, "na_fila")
        self.assertIn("Na fila", cliente.get("/", base_url=BASE).get_data(as_text=True))

        # cancelar na fila: sai sem rodar e apaga a entrada
        cliente.post(f"/tarefa/{id2}/cancelar", data={"csrf": TOKEN}, base_url=BASE)
        self.assertEqual(fila.obter(id2).estado, "cancelada")
        self.assertFalse((self.saida / ".entrada" / id2).exists())
        # cancelar em execução: o pipeline para no próximo ponto de checagem
        self.assertEqual(cliente.post(f"/tarefa/{id1}/cancelar", base_url=BASE).status_code, 403)  # sem csrf
        cliente.post(f"/tarefa/{id1}/cancelar", data={"csrf": TOKEN}, base_url=BASE)
        self.assertEqual(_esperar(fila, id1).estado, "cancelada")
        self.assertEqual(cliente.get("/tarefa/naoexiste/estado", base_url=BASE).status_code, 404)


@unittest.skipUnless(FLASK_OK, "Flask indisponível")
class TesteAndamento(unittest.TestCase):

    def test_percentual_e_descricao(self):
        from utils.execucao import Andamento
        from web.tarefas import descrever, percentual
        self.assertEqual(percentual(None), 0)
        self.assertEqual(percentual(Andamento("mapeamento")), 2)
        self.assertEqual(percentual(Andamento("extracao", 1, 10, "1")), 5)
        self.assertEqual(percentual(Andamento("extracao", 10, 10, "1")), 5 + int(85 * 9 / 10))
        self.assertEqual(percentual(Andamento("concluido", 10, 10)), 100)
        self.assertEqual(descrever(Andamento("extracao", 3, 12, "1", detalhe="Decisão")),
                         "Extraindo o texto — peça 3 de 12 (Decisão)")
