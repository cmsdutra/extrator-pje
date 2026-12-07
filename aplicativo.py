"""Extrator PJe — programa para quem não usa terminal (o executável do Windows).

    Extrator PJe.exe                 abre a interface e uma janelinha de controle
    extrator-pje.exe --diagnostico   confere a instalação (Tesseract, OCR, telas)

Diferenças para `interface.py` (que continua servindo a quem usa terminal):

- **Janela de controle** (tkinter): o executável não tem terminal, então é por
  ela que a pessoa reabre o navegador, abre a pasta de saída e encerra.
  Fechar com extração em andamento pede confirmação.
- **Uma cópia só:** abrir o programa de novo reabre o navegador na cópia que já
  está rodando (o endereço e o token ficam em `instancia.json` na pasta de
  configuração do usuário, legível só por ele). Duas cópias teriam duas filas
  gravando na mesma pasta de saída.
- **Log em arquivo:** sem terminal, a saída vai para `logs/interface.log` na
  pasta de configuração do usuário.
- **--diagnostico:** extrai um PDF sintético com uma página digitada e outra
  escaneada e confere o texto lido pelo OCR. É o teste do instalador no CI.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler  # noqa: F401 — usado em _log_em_arquivo
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils.pastas import pasta_config  # noqa: E402

ARQUIVO_INSTANCIA = "instancia.json"
PALAVRA_DIAGNOSTICO = "PERICIANDO"


# --- saída sem terminal --------------------------------------------------


def _log_em_arquivo() -> Path | None:
    """No executável sem terminal, sys.stdout/stderr são None: manda para arquivo.

    Precisa rodar antes de importar os módulos do extrator, que criam seus
    handlers de log apontando para o sys.stdout do momento.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return None
    pasta = pasta_config() / "logs"
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = pasta / "interface.log"
    if arquivo.exists() and arquivo.stat().st_size > 5 * 1024 * 1024:
        arquivo.replace(pasta / "interface.log.1")
    fluxo = open(arquivo, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 — vive até o fim do processo
    sys.stdout = sys.stdout or fluxo
    sys.stderr = sys.stderr or fluxo
    return arquivo


# --- uma cópia só --------------------------------------------------------


def _instancia_viva() -> str | None:
    """Endereço de entrada da cópia já aberta, se houver e responder."""
    arquivo = pasta_config() / ARQUIVO_INSTANCIA
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        porta, token, instancia = int(dados["porta"]), str(dados["token"]), str(dados["instancia"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/saude", timeout=2) as r:
            resposta = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if resposta.get("app") != "extrator-pje" or resposta.get("instancia") != instancia:
        return None  # porta reaproveitada por outro programa
    return f"http://127.0.0.1:{porta}/entrar?token={token}"


def _registrar_instancia(porta: int, token: str, instancia: str) -> Path:
    arquivo = pasta_config() / ARQUIVO_INSTANCIA
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    conteudo = json.dumps({"porta": porta, "token": token, "instancia": instancia, "pid": os.getpid()})
    # 0600: o token dá acesso à interface; só o próprio usuário lê.
    fd = os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(conteudo)
    return arquivo


def _remover_instancia(instancia: str) -> None:
    arquivo = pasta_config() / ARQUIVO_INSTANCIA
    try:
        if json.loads(arquivo.read_text(encoding="utf-8")).get("instancia") == instancia:
            arquivo.unlink()
    except (OSError, ValueError):
        pass


# --- janela de controle ----------------------------------------------------


def _abrir_pasta(caminho: Path) -> None:
    caminho.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(caminho)  # noqa: S606
    else:
        import subprocess
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(caminho)])


def _janela(endereco: str, app, ao_fechar) -> None:
    import tkinter as tk
    from tkinter import messagebox

    from versao import VERSAO
    from web import config_usuario

    raiz = tk.Tk()
    raiz.title("Extrator PJe")
    raiz.resizable(False, False)
    quadro = tk.Frame(raiz, padx=20, pady=16)
    quadro.pack()
    tk.Label(quadro, text="Extrator PJe está aberto", font=("Segoe UI", 12, "bold")).pack(anchor="w")
    tk.Label(quadro, justify="left", text=(
        "A interface abre no navegador. Mantenha esta janela aberta\n"
        "enquanto usa; fechá-la encerra o programa.")).pack(anchor="w", pady=(4, 12))
    situacao = tk.Label(quadro, text="", fg="#555")
    situacao.pack(anchor="w", pady=(0, 12))
    botoes = tk.Frame(quadro)
    botoes.pack(fill="x")
    tk.Button(botoes, text="Abrir no navegador", command=lambda: webbrowser.open(endereco)).pack(side="left")
    tk.Button(botoes, text="Pasta de saída",
              command=lambda: _abrir_pasta(config_usuario.carregar().saida)).pack(side="left", padx=8)
    fila = app.extensions["fila_extracoes"]

    def encerrar():
        ativas = [t for t in fila.listar() if t.ativa]
        if ativas and not messagebox.askyesno(
                "Extrator PJe", f"Há {len(ativas)} tarefa(s) em andamento ou na fila.\n"
                                "Encerrar mesmo assim? O que estiver em andamento será perdido."):
            return
        raiz.destroy()

    tk.Button(botoes, text="Encerrar", command=encerrar).pack(side="right")
    tk.Label(quadro, text=f"versão {VERSAO}", fg="#888").pack(anchor="e", pady=(12, 0))

    def atualizar():
        ativas = [t for t in fila.listar() if t.ativa]
        situacao.config(text=f"Em andamento: {ativas[0].nome_arquivo}" + (f" (+{len(ativas) - 1} na fila)"
                        if len(ativas) > 1 else "") if ativas else "Nenhuma extração em andamento.")
        raiz.after(1500, atualizar)

    atualizar()
    raiz.protocol("WM_DELETE_WINDOW", encerrar)
    raiz.mainloop()
    ao_fechar()


# --- diagnóstico -------------------------------------------------------------


def _pdf_de_teste(destino: Path) -> Path:
    import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page()
    for i, linha in enumerate(["EXCELENTISSIMO SENHOR JUIZ FEDERAL", "FULANO DE TAL vem propor a presente acao",
                               "em face do INSTITUTO NACIONAL DO SEGURO SOCIAL"]):
        pg.insert_text((60, 90 + 28 * i), linha, fontsize=13)
    rascunho = pymupdf.open()
    folha = rascunho.new_page()
    for i, linha in enumerate([f"LAUDO MEDICO PERICIAL - {PALAVRA_DIAGNOSTICO}", "O periciando apresenta lesao no joelho",
                               "direito com limitacao funcional moderada."]):
        folha.insert_text((60, 100 + 34 * i), linha, fontsize=16)
    imagem = folha.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    doc.new_page().insert_image(pymupdf.Rect(0, 0, 612, 792), stream=imagem)
    doc.set_toc([[1, "Petição inicial | Petição inicial | NUM: 1001 | 01/03/2026 10:00", 1],
                 [1, "Laudo pericial | Laudo pericial | NUM: 1002 | 02/03/2026 10:00", 2]])
    doc.set_metadata({"title": "PROCESSO: 1000009-01.2026.4.01.4300 - PROCEDIMENTO COMUM"})
    doc.save(destino)
    return destino


def diagnostico() -> int:
    """Confere a instalação; imprime o resultado e devolve 0 (ok) ou 1."""
    from versao import VERSAO
    print(f"Extrator PJe {VERSAO} · Python {sys.version.split()[0]} · {sys.platform}"
          f"{' · empacotado' if getattr(sys, 'frozen', False) else ''}")
    falhas = []

    from ocr import tesseract
    try:
        caminho = tesseract.localizar()
        idiomas = sorted(tesseract.idiomas())
        print(f"Tesseract: {caminho} · idiomas: {', '.join(idiomas)}")
        for lang in ("por", "osd"):
            if lang not in idiomas:
                falhas.append(f"idioma {lang} do Tesseract ausente")
    except Exception as exc:  # noqa: BLE001
        falhas.append(f"Tesseract: {exc}")

    try:
        from web import criar_app
        app = criar_app(token="diagnostico", porta=1)
        cliente = app.test_client()
        cliente.get("/entrar?token=diagnostico", base_url="http://127.0.0.1:1")
        for rota in ("/", "/configuracoes", "/configuracoes/visao", "/nova", "/static/estilo.css"):
            r = cliente.get(rota, base_url="http://127.0.0.1:1")
            if r.status_code != 200:
                falhas.append(f"interface: {rota} respondeu {r.status_code}")
        if not any("interface" in f for f in falhas):
            print("Interface: telas e arquivos estáticos ok")
    except Exception as exc:  # noqa: BLE001
        falhas.append(f"interface: {type(exc).__name__}: {exc}")

    try:
        import keyring
        print(f"Cofre de senhas: {type(keyring.get_keyring()).__name__}")
        from visao import formatos
        formatos._carregar()
        print(f"Leitura por IA: formatos {', '.join(sorted(formatos.FORMATOS))}")
    except Exception as exc:  # noqa: BLE001
        falhas.append(f"leitura por IA: {type(exc).__name__}: {exc}")

    if not any("Tesseract" in f or "idioma" in f for f in falhas):
        from main import executar_pipeline
        with tempfile.TemporaryDirectory() as d:
            pdf = _pdf_de_teste(Path(d) / "diagnostico.pdf")
            inicio = time.time()
            r = executar_pipeline(pdf, output_base=Path(d) / "saida")
            laudo = (Path(r["output_dir"]) / "texts" / "1002.txt").read_text(encoding="utf-8")
            if PALAVRA_DIAGNOSTICO not in laudo.upper():
                falhas.append(f"OCR não leu a página escaneada de teste: {laudo[:200]!r}")
            else:
                print(f"Extração de teste: ok ({time.time() - inicio:.1f} s, OCR leu a página escaneada)")

    for f in falhas:
        print(f"FALHA: {f}")
    print("Diagnóstico: " + ("tudo certo." if not falhas else f"{len(falhas)} problema(s)."))
    return 1 if falhas else 0


# --- principal -----------------------------------------------------------------


def _saida_utf8() -> None:
    """Saída redirecionada (pipe, arquivo) em UTF-8, também no Windows.

    No terminal o Python já escreve Unicode; redirecionado, o Windows usaria a
    página de código (cp1252), que não tem todos os caracteres dos nomes de
    peças e quebraria o programa.
    """
    for fluxo in (sys.stdout, sys.stderr):
        if fluxo is not None and hasattr(fluxo, "reconfigure") and not fluxo.isatty():
            fluxo.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="Extrator PJe", description="Interface do Extrator PJe")
    ap.add_argument("--diagnostico", action="store_true", help="confere a instalação e sai")
    ap.add_argument("--porta", type=int, default=0)
    ap.add_argument("--sem-navegador", action="store_true")
    ap.add_argument("--sem-janela", action="store_true", help="sem a janela de controle (Ctrl+C encerra)")
    args = ap.parse_args(argv)

    arquivo_log = _log_em_arquivo()
    _saida_utf8()
    if args.diagnostico:
        return diagnostico()

    ja_aberta = _instancia_viva()
    if ja_aberta:
        webbrowser.open(ja_aberta)
        return 0

    import interface
    from waitress.server import create_server
    from web import criar_app
    from web.seguranca import novo_token

    interface.preparar_log()
    porta = args.porta or interface._porta_livre()
    token = novo_token()
    app = criar_app(token=token, porta=porta)
    instancia = app.config["INSTANCIA"]
    endereco = f"http://127.0.0.1:{porta}/entrar?token={token}"
    servidor = create_server(app, host="127.0.0.1", port=porta, threads=4, ident="Extrator PJe")
    _registrar_instancia(porta, token, instancia)
    print(f"Extrator PJe — {endereco}" + (f" · log em {arquivo_log}" if arquivo_log else ""), flush=True)
    if not args.sem_navegador:
        threading.Timer(0.8, webbrowser.open, args=(endereco,)).start()

    try:
        usar_janela = not args.sem_janela
        if usar_janela:
            try:
                import tkinter  # noqa: F401
            except ImportError:
                usar_janela = False
        if usar_janela:
            threading.Thread(target=servidor.run, name="servidor", daemon=True).start()
            _janela(endereco, app, servidor.close)
        else:
            print("Ctrl+C para encerrar.", flush=True)
            try:
                servidor.run()
            except KeyboardInterrupt:
                pass
    finally:
        _remover_instancia(instancia)
    return 0


if __name__ == "__main__":
    sys.exit(main())
