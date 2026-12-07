"""Programa do Windows (aplicativo.py): uma cópia só e diagnóstico."""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aplicativo  # noqa: E402


class TesteUmaCopiaSo(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        pasta = Path(self._tmp.name)
        self.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(pasta), "APPDATA": str(pasta)})
        self.env.start()
        self.servidor = None

    def tearDown(self):
        if self.servidor:
            self.servidor.shutdown()
            self.servidor.server_close()
        self.env.stop()
        self._tmp.cleanup()

    def responder(self, corpo: dict) -> int:
        class Tratador(BaseHTTPRequestHandler):
            def do_GET(self):
                dados = json.dumps(corpo).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)

            def log_message(self, *a):
                pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Tratador)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        return self.servidor.server_address[1]

    def test_reabre_a_copia_aberta(self):
        porta = self.responder({"app": "extrator-pje", "instancia": "abc"})
        arquivo = aplicativo._registrar_instancia(porta, "tok", "abc")
        if sys.platform != "win32":
            self.assertEqual(arquivo.stat().st_mode & 0o777, 0o600)
        self.assertEqual(aplicativo._instancia_viva(), f"http://127.0.0.1:{porta}/entrar?token=tok")
        aplicativo._remover_instancia("outra")  # de outra execução: não apaga
        self.assertTrue(arquivo.exists())
        aplicativo._remover_instancia("abc")
        self.assertFalse(arquivo.exists())

    def test_ignora_copia_encerrada_ou_porta_de_outro_programa(self):
        self.assertIsNone(aplicativo._instancia_viva())  # sem arquivo
        porta = self.responder({"app": "outro"})
        aplicativo._registrar_instancia(porta, "tok", "abc")
        self.assertIsNone(aplicativo._instancia_viva())
        self.servidor.shutdown()
        self.servidor.server_close()
        self.servidor = None
        self.assertIsNone(aplicativo._instancia_viva())  # porta fechada (programa morto)

    def test_rota_de_saude_sem_login_e_sem_dados(self):
        try:
            from web import criar_app
        except ImportError:
            self.skipTest("Flask indisponível")
        app = criar_app(token="t", porta=5123, arquivo_config=Path(self._tmp.name) / "c.json")
        r = app.test_client().get("/saude", base_url="http://127.0.0.1:5123")
        self.assertEqual(r.get_json(), {"app": "extrator-pje", "instancia": app.config["INSTANCIA"]})
        self.assertNotEqual(app.config["INSTANCIA"], app.config["TOKEN_ACESSO"])


if __name__ == "__main__":
    unittest.main()
