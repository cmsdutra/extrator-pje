"""Proteções do servidor local (ver "Segurança" em docs/plano-interface.md).

Mesmo escutando só em 127.0.0.1, o servidor pode ser alcançado por:
  - outra página aberta no navegador da pessoa (requisição forjada, DNS
    rebinding: um domínio externo que passa a apontar para 127.0.0.1);
  - outro usuário do mesmo computador, que também alcança 127.0.0.1.

Defesas:
  1. Host permitido: só `127.0.0.1:<porta>` e `localhost:<porta>`.
  2. Token de acesso, novo a cada inicialização: o navegador é aberto em
     /entrar?token=..., que grava um cookie HttpOnly + SameSite=Strict e
     redireciona. Toda página exige o cookie: sem ele, nem leitura.
  3. Toda requisição que altera algo (POST) exige também o campo `csrf`.
  4. Cabeçalhos: CSP só com recursos próprios (sem script inline), sem
     iframe, sem referer, nosniff, sem cache das páginas dos autos.
"""

from __future__ import annotations

import hmac
import secrets

from flask import Flask, abort, current_app, redirect, render_template, request, url_for

COOKIE = "extrator_pje_acesso"
LIVRES = {"entrar", "static", "sem_acesso", "saude"}


def novo_token() -> str:
    return secrets.token_urlsafe(32)


def _confere(recebido: str | None) -> bool:
    esperado = current_app.config["TOKEN_ACESSO"]
    return bool(recebido) and hmac.compare_digest(recebido, esperado)


def instalar(app: Flask) -> None:
    @app.before_request
    def _verificar():
        hosts = current_app.config["HOSTS_PERMITIDOS"]
        if request.host not in hosts:
            abort(400, "Endereço não permitido.")
        if request.endpoint in LIVRES:
            return None
        if not _confere(request.cookies.get(COOKIE)):
            return redirect(url_for("sem_acesso"))
        if request.method not in ("GET", "HEAD") and not _confere(request.form.get("csrf")):
            abort(403, "Requisição sem o código de segurança.")
        return None

    @app.after_request
    def _cabecalhos(resposta):
        resposta.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        resposta.headers["X-Content-Type-Options"] = "nosniff"
        resposta.headers["X-Frame-Options"] = "DENY"
        resposta.headers["Referrer-Policy"] = "no-referrer"
        if request.endpoint != "static":
            resposta.headers["Cache-Control"] = "no-store"
        return resposta

    @app.get("/entrar")
    def entrar():
        if not _confere(request.args.get("token")):
            return redirect(url_for("sem_acesso"))
        resposta = redirect(url_for("inicio"))
        resposta.set_cookie(COOKIE, current_app.config["TOKEN_ACESSO"],
                            httponly=True, samesite="Strict", secure=False, path="/")
        return resposta

    @app.get("/saude")
    def saude():
        """Para uma segunda cópia do programa saber que esta já está aberta.
        Só o identificador aleatório desta execução, nada dos autos."""
        return {"app": "extrator-pje", "instancia": current_app.config.get("INSTANCIA", "")}

    @app.get("/sem-acesso")
    def sem_acesso():
        return render_template("sem_acesso.html"), 403

    @app.context_processor
    def _csrf():
        return {"csrf": current_app.config["TOKEN_ACESSO"]}
