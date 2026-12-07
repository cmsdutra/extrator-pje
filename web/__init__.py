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
  /configuracoes/visao           leitura por IA: perfis de provedor, chave, opções
  /nova                          envio do PDF e fila de extrações
  /tarefa/<id>                   andamento de uma extração (consulta /estado)
"""

from __future__ import annotations

import json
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
from visao import fluxo as visao_fluxo  # noqa: E402
from visao import formatos as visao_formatos  # noqa: E402
from visao import perfis  # noqa: E402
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
        INSTANCIA=seguranca.novo_token()[:16],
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

    def arquivo_visao() -> Path:
        base = app.config["ARQUIVO_CONFIG"]
        return (Path(base).parent if base else config_usuario.pasta_config()) / "config-visao.json"

    def cfg_visao() -> perfis.ConfigVisao:
        return perfis.carregar(arquivo_visao())

    def perfil_pronto(perfil: perfis.Perfil | None) -> tuple[str | None, str | None]:
        """(chave, problema). problema None = pronto para ler."""
        if perfil is None:
            return None, "a leitura por IA está desligada"
        if perfil.problemas():
            return None, f"o perfil {perfil.nome} está incompleto: {', '.join(perfil.problemas())}"
        chave = perfis.obter_chave(perfil)
        if perfil.precisa_chave and not chave:
            return None, f"o perfil {perfil.nome} está sem chave de API"
        return chave, None

    def enfileirar_leitura(id_: str, pasta_ext: Path, alvos: list, perfil, chave, destino: str | None):
        processo = extracoes.resumir(pasta_ext).processo
        nome = f"Leitura por IA · {processo} ({len(alvos)} pág.)"

        def trabalho(progresso, cancelar):
            return visao_fluxo.ler_varias(pasta_ext, alvos, perfil, chave, progresso=progresso, cancelar=cancelar)
        return fila.enfileirar_trabalho(nome, id_, trabalho, destino)

    def leitura_automatica(tarefa) -> None:
        """Após uma extração: lê as pendentes por IA, se a pessoa ligou isso."""
        cv = cfg_visao()
        perfil = cv.perfil()
        if not cv.automatico or perfil is None or not (perfil.envio_confirmado or perfil.local):
            return
        chave, problema = perfil_pronto(perfil)
        if problema:
            return
        pasta_ext = config().saida / tarefa.extracao
        alvos = visao_fluxo.paginas_pendentes(pasta_ext)[: cv.limite_paginas]
        if alvos:
            with app.test_request_context():
                destino = url_for("revisao_inicio", id_=tarefa.extracao)
            enfileirar_leitura(tarefa.extracao, pasta_ext, alvos, perfil, chave, destino)

    fila.ao_concluir = leitura_automatica

    def pasta(id_: str) -> Path:
        try:
            return extracoes.pasta_da_extracao(config().saida, id_)
        except ExtracaoNaoEncontrada:
            abort(404)

    @app.template_filter("data_hora")
    def _data_hora(valor):
        return valor.strftime("%d/%m/%Y %H:%M") if valor else "—"

    @app.context_processor
    def _leitura_ia():
        perfil = cfg_visao().perfil()
        return {"leitura_ia": perfil}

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
        leitura = fila.obter(request.args.get("leitura", ""))
        if leitura is not None and leitura.extracao == id_ and leitura.estado == "concluida":
            c = leitura.resultado
            partes = [f"{c.get('gravada', 0)} gravada(s)"]
            if c.get("bloqueada"):
                partes.append(f"{c['bloqueada']} não gravada(s) por indício de prompt injection")
            if c.get("recusada"):
                partes.append(f"{c['recusada']} recusada(s) pelo modelo")
            if c.get("erro"):
                partes.append(f"{c['erro']} com erro")
            texto = "Leitura por IA: " + ", ".join(partes) + "."
            if c.get("interrompida"):
                texto += f" Interrompida após erros seguidos: {c['interrompida']}."
            flash(texto, "erro" if c.get("interrompida") else "ok")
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
        leitura = visao_fluxo.ultima_por_pagina(p).get((num, pagina))
        cv = cfg_visao()
        _, problema_ia = perfil_pronto(cv.perfil())
        a_ler = [x for x in paginas if "ia_nao_revisada" not in x["motivos"]]
        return render_template("revisao.html", resumo=extracoes.resumir(p), peca=entrada, pagina=pagina,
                               atual=atual, item=item, pos=pos, total=len(paginas),
                               anterior=anterior, seguinte=seguinte, indice_pdf=indice_pdf, tem_pdf=tem_pdf,
                               leitura=leitura, perfil_ia=cv.perfil(), problema_ia=problema_ia,
                               a_ler=min(len(a_ler), cv.limite_paginas), limite_ia=cv.limite_paginas,
                               total_a_ler=len(a_ler), media_tokens=visao_fluxo.media_tokens(p))

    def _confirmar_envio(perfil) -> bool:
        """A primeira leitura com um provedor externo exige a confirmação explícita."""
        if perfil.envio_confirmado or perfil.local:
            return True
        if request.form.get("confirmo") != "1":
            flash(f"Para ler com IA, confirme que as imagens das páginas podem ser enviadas a {perfil.nome}.", "erro")
            return False
        cv = cfg_visao()
        alvo = cv.perfil(perfil.id)
        if alvo is not None:
            alvo.envio_confirmado = True
            perfis.salvar(cv, arquivo_visao())
        return True

    @app.post("/extracao/<id_>/revisao/<num>/<int:pagina>/ia")
    def revisao_ler_ia(id_, num, pagina):
        p = _pasta_completa(id_)
        volta = url_for("revisao_pagina", id_=id_, num=num, pagina=pagina)
        perfil = cfg_visao().perfil()
        chave, problema = perfil_pronto(perfil)
        if problema:
            flash(f"Não dá para ler com IA: {problema}.", "erro")
            return redirect(volta)
        if not _confirmar_envio(perfil):
            return redirect(volta)
        tarefa = enfileirar_leitura(id_, p, [(num, pagina)], perfil, chave, volta)
        return redirect(url_for("tarefa", id_=tarefa.id))

    @app.post("/extracao/<id_>/revisao/ia")
    def revisao_ler_todas(id_):
        p = _pasta_completa(id_)
        cv = cfg_visao()
        perfil = cv.perfil()
        chave, problema = perfil_pronto(perfil)
        if problema:
            flash(f"Não dá para ler com IA: {problema}.", "erro")
            return redirect(url_for("revisao_inicio", id_=id_))
        if not _confirmar_envio(perfil):
            return redirect(request.referrer or url_for("revisao_inicio", id_=id_))
        alvos = visao_fluxo.paginas_pendentes(p)[: cv.limite_paginas]
        if not alvos:
            flash("Nenhuma página pendente para ler.", "ok")
            return redirect(url_for("revisao_inicio", id_=id_))
        tarefa = enfileirar_leitura(id_, p, alvos, perfil, chave, None)
        tarefa.destino = url_for("revisao_inicio", id_=id_, leitura=tarefa.id)
        return redirect(url_for("tarefa", id_=tarefa.id))

    @app.post("/extracao/<id_>/revisao/<num>/<int:pagina>/aceitar")
    def revisao_aceitar(id_, num, pagina):
        p = _pasta_completa(id_)
        antes, _ = revisao.pendencias(p)
        ordem = [(x["num"], x["pagina"]) for x in antes]
        if visao_fluxo.marcar_revisada(p, num, pagina):
            flash(f"Leitura por IA da página {pagina} da peça {num} aceita.", "ok")
        depois, _ = revisao.pendencias(p)
        prox = revisao.proxima(depois, (num, pagina), ordem)
        if prox is None:
            return redirect(url_for("revisao_inicio", id_=id_))
        return redirect(url_for("revisao_pagina", id_=id_, num=prox["num"], pagina=prox["pagina"]))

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

    # --- leitura por IA ---------------------------------------------------

    @app.route("/configuracoes/visao", methods=["GET", "POST"])
    def configuracoes_visao():
        cv = cfg_visao()
        if request.method == "POST":
            ativo = request.form.get("ativo", "")
            cv.ativo = ativo if cv.perfil(ativo) else ""
            try:
                cv.limite_paginas = max(1, min(1000, int(request.form.get("limite_paginas", cv.limite_paginas))))
            except ValueError:
                flash("Limite de páginas inválido.", "erro")
                return redirect(url_for("configuracoes_visao"))
            cv.automatico = request.form.get("automatico") == "1"
            perfis.salvar(cv, arquivo_visao())
            flash("Leitura por IA " + ("ligada." if cv.ativo else "desligada."), "ok")
            return redirect(url_for("configuracoes_visao"))
        linhas = []
        for perfil in cv.perfis:
            chave, problema = perfil_pronto(perfil)
            linhas.append({"perfil": perfil, "problema": problema, "chave": perfis.final_da_chave(chave)})
        return render_template("configuracoes_visao.html", cv=cv, linhas=linhas,
                               predefinicoes=perfis.PREDEFINICOES, arquivo=arquivo_visao())

    def _json_do_form(nome: str, rotulo: str) -> dict:
        bruto = request.form.get(nome, "").strip()
        if not bruto:
            return {}
        try:
            valor = json.loads(bruto)
        except ValueError as exc:
            raise ValueError(f"{rotulo}: JSON inválido ({exc.msg}, linha {exc.lineno})") from None
        if not isinstance(valor, dict):
            raise ValueError(f"{rotulo}: use um objeto JSON, ex.: {{\"temperature\": 0}}")
        return valor

    @app.route("/configuracoes/visao/perfil", methods=["GET", "POST"])
    def perfil_visao():
        cv = cfg_visao()
        existentes = {p.id for p in cv.perfis}
        id_ = request.values.get("id", "")
        perfil = cv.perfil(id_) if id_ else None
        if id_ and perfil is None:
            abort(404)
        if request.method == "GET":
            if perfil is None:
                perfil = perfis.de_predefinicao(request.args.get("predefinicao", "personalizado"), existentes)
            chave = perfis.obter_chave(perfil) if id_ else None
            return render_template("perfil_visao.html", perfil=perfil, novo=not id_,
                                   formatos=visao_formatos.ROTULOS, autenticacoes=perfis.AUTENTICACOES,
                                   chave=perfis.final_da_chave(chave),
                                   variavel=perfis.variavel_ambiente(perfil.id),
                                   json_=lambda d: json.dumps(d, ensure_ascii=False) if d else "")
        novo = perfil is None
        if novo:
            perfil = perfis.Perfil(id=perfis.novo_id(request.form.get("nome", "") or "perfil", existentes), nome="")
        try:
            perfil.nome = request.form.get("nome", "").strip() or perfil.id
            perfil.formato = request.form.get("formato", "openai")
            if perfil.formato not in visao_formatos.ROTULOS:
                raise ValueError("formato de API desconhecido")
            perfil.base_url = request.form.get("base_url", "").strip()
            perfil.modelo = request.form.get("modelo", "").strip()
            perfil.autenticacao = request.form.get("autenticacao", "bearer")
            if perfil.autenticacao not in perfis.AUTENTICACOES:
                raise ValueError("autenticação desconhecida")
            perfil.nome_cabecalho = request.form.get("nome_cabecalho", "").strip()
            perfil.cabecalhos_extras = {str(k): str(v) for k, v in
                                        _json_do_form("cabecalhos_extras", "Cabeçalhos extras").items()}
            perfil.parametros_corpo = _json_do_form("parametros_corpo", "Parâmetros do corpo")
            perfil.parametros_url = {str(k): str(v) for k, v in
                                     _json_do_form("parametros_url", "Parâmetros da URL").items()}
            perfil.lado_maximo = max(500, min(8000, int(request.form.get("lado_maximo") or perfis.LADO_MAXIMO)))
            if perfil.base_url and not perfil.base_url.startswith(("https://", "http://")):
                raise ValueError("o endereço da API deve começar com https:// (ou http:// para servidor local)")
        except ValueError as exc:
            flash(f"Perfil não salvo: {exc}", "erro")
            return redirect(url_for("perfil_visao", id=id_) if id_ else
                            url_for("perfil_visao", predefinicao="personalizado"))
        chave = request.form.get("chave", "").strip()
        if chave:
            try:
                perfis.gravar_chave(perfil, chave)
            except perfis.SemCofre as exc:
                flash(f"Chave não gravada: {exc}. Defina a variável de ambiente "
                      f"{perfis.variavel_ambiente(perfil.id)} antes de abrir o programa.", "erro")
        if request.form.get("apagar_chave") == "1":
            perfis.apagar_chave(perfil)
        if novo:
            cv.perfis.append(perfil)
            if not cv.ativo:
                cv.ativo = perfil.id
        perfis.salvar(cv, arquivo_visao())
        flash(f"Perfil {perfil.nome} salvo.", "ok")
        return redirect(url_for("configuracoes_visao"))

    @app.post("/configuracoes/visao/perfil/<pid>/excluir")
    def perfil_visao_excluir(pid):
        cv = cfg_visao()
        perfil = cv.perfil(pid)
        if perfil is None:
            abort(404)
        perfis.apagar_chave(perfil)
        cv.perfis = [p for p in cv.perfis if p.id != pid]
        if cv.ativo == pid:
            cv.ativo = ""
        perfis.salvar(cv, arquivo_visao())
        flash(f"Perfil {perfil.nome} excluído (e a chave apagada do cofre).", "ok")
        return redirect(url_for("configuracoes_visao"))

    @app.post("/configuracoes/visao/perfil/<pid>/testar")
    def perfil_visao_testar(pid):
        perfil = cfg_visao().perfil(pid)
        if perfil is None:
            abort(404)
        chave, problema = perfil_pronto(perfil)
        if problema:
            flash(f"Teste não feito: {problema}.", "erro")
            return redirect(url_for("configuracoes_visao"))
        imagem = _imagem_de_teste()
        try:
            r = visao_formatos.obter(perfil.formato)(imagem, "image/png", perfil, chave)
        except visao_formatos.ErroLeitura as exc:
            flash(f"Falhou: {exc}.", "erro")
            return redirect(url_for("configuracoes_visao"))
        if r.recusa:
            flash(f"O provedor respondeu, mas recusou: {r.recusa}.", "erro")
        elif "4821" in (r.texto or ""):
            flash(f"Conexão ok: {perfil.modelo} leu a imagem de teste.", "ok")
        else:
            flash(f"O provedor respondeu, mas a leitura não confere (veio: {(r.texto or '')[:80]!r}). "
                  "O modelo tem visão?", "erro")
        return redirect(url_for("configuracoes_visao"))

    return app


def _imagem_de_teste() -> bytes:
    """PNG pequeno com um texto conhecido, para o "Testar conexão"."""
    import pymupdf
    doc = pymupdf.open()
    pagina = doc.new_page(width=420, height=120)
    pagina.insert_text((20, 70), "Processo de teste 4821", fontsize=26)
    png = pagina.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5)).tobytes("png")
    doc.close()
    return png
