"""POST de JSON pela biblioteca padrão, com repetição e erros legíveis.

Usado pelos formatos que não têm SDK (compatível com OpenAI, Gemini nativo).
Nada aqui registra cabeçalhos: é onde a chave passa.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from visao.formatos import ErroLeitura

TIMEOUT = 300          # segundos; modelos com raciocínio demoram em página densa
TENTATIVAS = 3
ESPERA_BASE = 2.0      # segundos; dobra a cada tentativa (ou o Retry-After)

MENSAGENS = {
    400: "o provedor recusou o pedido",
    401: "chave de API inválida ou ausente",
    403: "acesso negado (a chave não tem acesso a este modelo, ou o provedor bloqueou)",
    404: "endereço ou modelo não encontrado (confira o endereço da API e o nome do modelo)",
    413: "imagem grande demais para o provedor (reduza o lado máximo no perfil)",
    429: "limite de uso do provedor atingido; tente mais tarde",
}


def montar_url(base: str, caminho: str, parametros: dict | None = None) -> str:
    url = base.rstrip("/") + "/" + caminho.lstrip("/")
    if parametros:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(parametros)
    return url


def _detalhe(corpo: bytes) -> str:
    """Mensagem de erro do provedor, se o corpo for JSON com uma."""
    try:
        dados = json.loads(corpo.decode("utf-8", errors="replace"))
    except ValueError:
        return ""
    if isinstance(dados, list) and dados:
        dados = dados[0]
    erro = dados.get("error") if isinstance(dados, dict) else None
    if isinstance(erro, dict):
        return str(erro.get("message") or "")[:300]
    if isinstance(erro, str):
        return erro[:300]
    return str(dados.get("message") or "")[:300] if isinstance(dados, dict) else ""


def postar(url: str, corpo: dict, cabecalhos: dict, *, timeout: float | None = None,
           tentativas: int | None = None, espera: float | None = None) -> dict:
    timeout = TIMEOUT if timeout is None else timeout
    tentativas = TENTATIVAS if tentativas is None else tentativas
    espera = ESPERA_BASE if espera is None else espera
    dados = json.dumps(corpo).encode("utf-8")
    cab = {"Content-Type": "application/json", "Accept": "application/json",
           "User-Agent": "extrator-pje", **cabecalhos}
    ultimo = ""
    for tentativa in range(tentativas):
        pedido = urllib.request.Request(url, data=dados, headers=cab, method="POST")
        try:
            with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
                return json.loads(resposta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            corpo_erro = exc.read()
            detalhe = _detalhe(corpo_erro)
            ultimo = MENSAGENS.get(exc.code, f"erro {exc.code} do provedor")
            if detalhe:
                ultimo += f": {detalhe}"
            if exc.code == 429 or exc.code >= 500:
                if tentativa + 1 < tentativas:
                    time.sleep(_retry_after(exc.headers.get("Retry-After"), espera * 2 ** tentativa))
                    continue
                if exc.code >= 500:
                    ultimo = f"o provedor está com problema (erro {exc.code}); tente mais tarde"
            raise ErroLeitura(ultimo) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            motivo = getattr(exc, "reason", exc)
            ultimo = f"sem conexão com o provedor ({motivo})"
            if tentativa + 1 < tentativas:
                time.sleep(espera * 2 ** tentativa)
                continue
            raise ErroLeitura(ultimo) from None
        except ValueError:
            raise ErroLeitura("o provedor respondeu algo que não é JSON (confira o endereço da API)") from None
    raise ErroLeitura(ultimo or "falha desconhecida")


def _retry_after(valor: str | None, padrao: float) -> float:
    try:
        return min(30.0, max(0.0, float(valor)))
    except (TypeError, ValueError):
        return padrao
