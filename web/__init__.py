"""Interface web local do Extrator PJe (Flask).

Criada por `criar_app()`; servida pelo `web.py` da raiz (waitress em
127.0.0.1). Só lê e apresenta o que o motor gera; não copia lógica do motor.

Telas desta fase:
  /                              extrações já feitas na pasta de saída
  /extracao/<id>                 peças, com filtro por tipo e período
  /extracao/<id>/peca/<num>      texto da peça, por página
  /extracao/<id>/injecao         achados da auditoria de prompt injection
  /configuracoes                 pasta de saída, Tesseract, versão
  /extracao/<id>/revisao         revisão das páginas pendentes, uma por vez
  /nova                          envio do PDF e fila de extrações
  /tarefa/<id>                   andamento de uma extração (consulta /estado)
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template, request, send_file,
                   url_for)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from phases.phase6_agent_api import buscar_pecas  # noqa: E402
from versao import VERSAO  # noqa: E402
from web import config_usuario, extracoes, revisao, seguranca, tarefas  # noqa: E402
from web.extracoes import ExtracaoNaoEncontrada  # noqa: E402


def _data_br(valor: str | None) -> str | None:
    """'2026-03-01' (input date do HTML) → '01/03/2026'; vazio → None."""
    if not valor:
        return None
    try:
        return datetime.strptime(valor, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return None


def _abrir_no_sistema(pasta: Path) -> None:
    """Abre a pasta no gerenciador de arquivos do sistema."""
    if sys.platform == "win32":
        os.startfile(str(pasta))  # noqa: S606 — pasta validada por pasta_da_extracao
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(pasta)])
    else:
        subprocess.Popen(["xdg-open", str(pasta)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def diagnostico_tesseract() -> dict:
    from ocr import tesseract
    try:
        caminho = tesseract.localizar()
        idiomas = sorted(tesseract.idiomas())
    except tesseract.TesseractIndisponivel as exc:
        return {"ok": False, "caminho": None, "idiomas": [], "mensagem": str(exc)}
    except Exception as exc:  # noqa: BLE001 — diagnóstico não pode derrubar a tela
        return {"ok": False, "caminho": None, "idiomas": [], "mensagem": f"{type(exc).__name__}: {exc}"}
    faltam = [i for i in ("por", "osd") if i not in idiomas]
    mensagem = ("Pronto para OCR." if not faltam else
                f"Faltam os idiomas: {', '.join(faltam)}. Instale: {tesseract.INSTALACAO}")
    return {"ok": not faltam, "caminho": caminho, "idiomas": idiomas, "mensagem": mensagem}


#: Maior PDF aceito no envio. Exportações do PJe com centenas de páginas
#: escaneadas passam de 500 MB.
LIMITE_PDF = 2 * 1024 ** 3


def criar_app(
    *,
    token: str | None = None,
    porta: int = 0,
    arquivo_config: Path | None = None,
    testes: bool = False,
    executor: tarefas.Executor | None = None,
) -> Flask:
    app = Flask(__name__)
    app.config.update(
        TOKEN_ACESSO=token or seguranca.novo_token(),
        HOSTS_PERMITIDOS={f"127.0.0.1:{porta}", f"localhost:{porta}"},
        ARQUIVO_CONFIG=arquivo_config,
        SECRET_KEY=os.urandom(32),   # só para as mensagens de flash
        TESTING=testes,
        MAX_CONTENT_LENGTH=LIMITE_PDF,
    )
    seguranca.instalar(app)

    def config() -> config_usuario.ConfigUsuario:
        return config_usuario.carregar(app.config["ARQUIVO_CONFIG"])

    fila = tarefas.Fila(lambda: config().saida, executor=executor)
    app.extensions["fila_extracoes"] = fila

    def pasta(id_: str) -> Path:
        try:
            return extracoes.pasta_da_extracao(config().saida, id_)
        except ExtracaoNaoEncontrada:
            abort(404)

    @app.template_filter("data_hora")
    def _data_hora(valor):
        return valor.strftime("%d/%m/%Y %H:%M") if valor else "—"

    @app.context_processor
    def _globais():
        return {"versao": VERSAO}

    @app.errorhandler(404)
    def _nao_encontrado(_):
        return render_template("erro.html", titulo="Não encontrado",
                               mensagem="A extração ou peça não existe na pasta de saída."), 404

    @app.errorhandler(400)
    @app.errorhandler(403)
    def _recusado(erro):
        return render_template("erro.html", titulo="Requisição recusada",
                               mensagem=getattr(erro, "description", "")), erro.code

    @app.errorhandler(RequestEntityTooLarge)
    def _grande_demais(_):
        flash(f"Arquivo grande demais (limite de {LIMITE_PDF // 1024 ** 3} GB).", "erro")
        return redirect(url_for("nova"))

    @app.get("/")
    def inicio():
        cfg = config()
        ativas = [t for t in fila.listar() if t.ativa]
        return render_template("inicio.html", extracoes=extracoes.listar(cfg.saida), pasta_saida=cfg.saida,
                               ativas=ativas)

    @app.get("/nova")
    def nova():
        return render_template("nova.html", tarefas=fila.listar(), pasta_saida=config().saida)

    @app.post("/nova")
    def nova_enviar():
        arquivo = request.files.get("pdf")
        if arquivo is None or not arquivo.filename:
            flash("Escolha o arquivo PDF do processo.", "erro")
            return redirect(url_for("nova"))
        nome = secure_filename(arquivo.filename) or "processo.pdf"
        if not nome.lower().endswith(".pdf"):
            nome += ".pdf"
        if arquivo.stream.read(5) != b"%PDF-":
            flash(f"“{arquivo.filename}” não é um PDF.", "erro")
            return redirect(url_for("nova"))
        arquivo.stream.seek(0)
        try:
            entrada = fila.entrada()
            destino = entrada / nome
            arquivo.save(destino)
        except OSError as exc:
            flash(f"Não foi possível gravar o PDF na pasta de saída: {exc}", "erro")
            return redirect(url_for("nova"))
        tarefa = fila.enfileirar(destino, arquivo.filename)
        return redirect(url_for("tarefa", id_=tarefa.id))

    def obter_tarefa(id_: str) -> tarefas.Tarefa:
        tarefa = fila.obter(id_)
        if tarefa is None:
            abort(404)
        return tarefa

    @app.get("/tarefa/<id_>")
    def tarefa(id_):
        return render_template("tarefa.html", t=obter_tarefa(id_).como_dict())

    @app.get("/tarefa/<id_>/estado")
    def tarefa_estado(id_):
        return jsonify(obter_tarefa(id_).como_dict())

    @app.post("/tarefa/<id_>/cancelar")
    def tarefa_cancelar(id_):
        obter_tarefa(id_)
        if fila.cancelar(id_):
            flash("Cancelamento pedido. A extração para no próximo ponto seguro.", "ok")
        return redirect(url_for("tarefa", id_=id_))

    @app.get("/extracao/<id_>")
    def extracao(id_):
        p = pasta(id_)
        resumo = extracoes.resumir(p)
        if not resumo.completa:
            return render_template("incompleta.html", resumo=resumo)
        try:
            dados = extracoes.indice(p)
        except ExtracaoNaoEncontrada:
            abort(404)
        filtro = {"tipo": request.args.get("tipo", "").strip(),
                  "de": request.args.get("de", ""), "ate": request.args.get("ate", "")}
        pecas = buscar_pecas(p / "index.json", tipo=filtro["tipo"] or None,
                             data_inicio=_data_br(filtro["de"]), data_fim=_data_br(filtro["ate"]))
        pendentes = {num: len(pgs) for num, pgs in extracoes.pendencias_por_peca(p).items()}
        tipos = sorted({pc.get("tipo") for pc in dados.get("pecas", []) if pc.get("tipo")})
        a_revisar, _ = revisao.pendencias(p)
        return render_template("extracao.html", resumo=resumo, dados=dados, pecas=pecas,
                               filtro=filtro, tipos=tipos, pendentes=pendentes, a_revisar=len(a_revisar))

    # --- revisão de páginas ----------------------------------------------

    def _pasta_completa(id_: str) -> Path:
        p = pasta(id_)
        if not (p / "index.json").is_file():
            abort(404)
        return p

    @app.get("/extracao/<id_>/revisao")
    def revisao_inicio(id_):
        p = _pasta_completa(id_)
        paginas, pecas_erro = revisao.pendencias(p)
        if paginas:
            return redirect(url_for("revisao_pagina", id_=id_, num=paginas[0]["num"], pagina=paginas[0]["pagina"]))
        return render_template("revisao_vazia.html", resumo=extracoes.resumir(p), pecas_erro=pecas_erro)

    @app.get("/extracao/<id_>/revisao/<num>/<int:pagina>")
    def revisao_pagina(id_, num, pagina):
        p = _pasta_completa(id_)
        try:
            entrada = extracoes.peca(p, num)
        except ExtracaoNaoEncontrada:
            abort(404)
        atual = revisao.texto_da_pagina(p, entrada, pagina)
        if atual is None:
            abort(404)
        paginas, _ = revisao.pendencias(p)
        pos = revisao.posicao(paginas, num, pagina)
        item = paginas[pos] if pos is not None else None
        anterior = paginas[pos - 1] if pos else None
        seguinte = paginas[pos + 1] if pos is not None and pos + 1 < len(paginas) else None
        if pos is None and paginas:
            seguinte = paginas[0]
        indice_pdf = (entrada.get("pagina_inicial") or 0) + pagina - 1
        tem_pdf = revisao.pdf_da_extracao(p, extracoes.indice(p)) is not None
        return render_template("revisao.html", resumo=extracoes.resumir(p), peca=entrada, pagina=pagina,
                               atual=atual, item=item, pos=pos, total=len(paginas),
                               anterior=anterior, seguinte=seguinte, indice_pdf=indice_pdf, tem_pdf=tem_pdf)

    @app.post("/extracao/<id_>/revisao/<num>/<int:pagina>")
    def revisao_gravar(id_, num, pagina):
        p = _pasta_completa(id_)
        antes, _ = revisao.pendencias(p)
        ordem = [(x["num"], x["pagina"]) for x in antes]
        try:
            revisao.gravar(p, num, pagina, request.form.get("texto", ""))
        except revisao.ErroVerificacao as exc:
            flash(f"Não foi possível gravar: {exc}", "erro")
            return redirect(url_for("revisao_pagina", id_=id_, num=num, pagina=pagina))
        flash(f"Página {pagina} da peça {num} gravada como transcrição manual.", "ok")
        if request.form.get("depois") == "ficar":
            return redirect(url_for("revisao_pagina", id_=id_, num=num, pagina=pagina))
        depois, _ = revisao.pendencias(p)
        prox = revisao.proxima(depois, (num, pagina), ordem)
        if prox is None:
            return redirect(url_for("revisao_inicio", id_=id_))
        return redirect(url_for("revisao_pagina", id_=id_, num=prox["num"], pagina=prox["pagina"]))

    @app.get("/extracao/<id_>/pagina/<int:indice>.png")
    def pagina_imagem(id_, indice):
        p = _pasta_completa(id_)
        pdf = revisao.pdf_da_extracao(p, extracoes.indice(p))
        if pdf is None:
            abort(404)
        try:
            png = revisao.renderizar(pdf, indice)
        except Exception:  # noqa: BLE001 — PDF ilegível/movido: sem imagem, a tela avisa
            png = None
        if png is None:
            abort(404)
        return Response(png, mimetype="image/png")

    @app.get("/extracao/<id_>/peca/<num>")
    def peca(id_, num):
        p = pasta(id_)
        try:
            entrada = extracoes.peca(p, num)
        except ExtracaoNaoEncontrada:
            abort(404)
        arquivo = extracoes.arquivo_texto(p, entrada)
        texto = arquivo.read_text(encoding="utf-8", errors="replace") if arquivo else None
        return render_template("peca.html", resumo=extracoes.resumir(p), peca=entrada,
                               paginas=extracoes.paginas(texto) if texto else [], tem_texto=texto is not None)

    @app.get("/extracao/<id_>/peca/<num>/texto")
    def peca_texto(id_, num):
        p = pasta(id_)
        try:
            entrada = extracoes.peca(p, num)
        except ExtracaoNaoEncontrada:
            abort(404)
        arquivo = extracoes.arquivo_texto(p, entrada)
        if arquivo is None:
            abort(404)
        baixar = request.args.get("baixar") == "1"
        return send_file(arquivo, mimetype="text/plain; charset=utf-8", as_attachment=baixar,
                         download_name=f"{num}.txt")

    @app.get("/extracao/<id_>/injecao")
    def injecao(id_):
        p = pasta(id_)
        return render_template("injecao.html", resumo=extracoes.resumir(p), achados=extracoes.achados_injecao(p))

    @app.get("/extracao/<id_>/log")
    def log(id_):
        p = pasta(id_)
        logs = sorted((p / "logs").glob("*.log")) if (p / "logs").is_dir() else []
        if not logs:
            abort(404)
        return send_file(logs[-1], mimetype="text/plain; charset=utf-8")

    @app.post("/extracao/<id_>/abrir-pasta")
    def abrir_pasta(id_):
        p = pasta(id_)
        if not app.config["TESTING"]:
            try:
                _abrir_no_sistema(p)
            except OSError as exc:
                flash(f"Não foi possível abrir a pasta: {exc}", "erro")
        return redirect(request.form.get("voltar") if request.form.get("voltar", "").startswith("/")
                        and not request.form.get("voltar", "").startswith("//")
                        else url_for("extracao", id_=id_))

    @app.route("/configuracoes", methods=["GET", "POST"])
    def configuracoes():
        cfg = config()
        if request.method == "POST":
            nova = request.form.get("pasta_saida", "").strip()
            if nova and not Path(nova).is_absolute():
                flash("Informe o caminho completo da pasta (ex.: C:\\Users\\voce\\Documents\\Extrator PJe).", "erro")
            else:
                cfg.pasta_saida = nova
                try:
                    config_usuario.salvar(cfg, app.config["ARQUIVO_CONFIG"])
                    flash("Configurações salvas.", "ok")
                except OSError as exc:
                    flash(f"Não foi possível salvar: {exc}", "erro")
            return redirect(url_for("configuracoes"))
        return render_template("configuracoes.html", cfg=cfg, padrao=config_usuario.pasta_saida_padrao(),
                               arquivo_config=app.config["ARQUIVO_CONFIG"] or config_usuario.pasta_config() / "config.json",
                               tesseract=diagnostico_tesseract())

    return app
