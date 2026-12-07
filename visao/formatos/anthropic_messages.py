"""Formato Anthropic (Messages API), pelo SDK oficial `anthropic`.

- Thinking não é configurado: nos modelos atuais (Opus 5.5) é sempre
  adaptativo; a profundidade vem de `output_config.effort`, que a
  predefinição envia explícito nos parâmetros do perfil.
- `fallbacks` nos parâmetros (a predefinição usa "default") liga a
  repetição no servidor quando o modelo recusa; exige o beta
  `server-side-fallback-2026-07-01`, adicionado aqui só nesse caso.
- `stop_reason == "refusal"` vira Resultado.recusa; a página fica pendente.
- Autenticação: a chave vai ao SDK, que escolhe o cabeçalho.
"""

from __future__ import annotations

import base64

from visao.formatos import INSTRUCAO, PEDIDO, ErroLeitura, Resultado

BETA_FALLBACK = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
TIMEOUT = 300.0


def transcrever(imagem: bytes, mime: str, perfil, chave: str | None) -> Resultado:
    try:
        import anthropic
    except ImportError:
        raise ErroLeitura("biblioteca 'anthropic' não instalada (pip install -r requirements-visao.txt)") from None

    opcoes = dict(base_url=perfil.base_url or None, timeout=TIMEOUT, max_retries=2,
                  default_headers=perfil.cabecalhos_extras or None)
    # O SDK decide o cabeçalho (a versão 2.x manda a chave como Bearer).
    opcoes.update(api_key=chave or "sem-chave")
    cliente = anthropic.Anthropic(**opcoes)

    parametros = dict(perfil.parametros_corpo)
    parametros.setdefault("max_tokens", MAX_TOKENS)
    if perfil.parametros_url:
        parametros["extra_query"] = dict(perfil.parametros_url)
    if "fallbacks" in parametros:
        parametros["betas"] = sorted(set(parametros.get("betas") or []) | {BETA_FALLBACK})
    conteudo = [
        {"type": "image", "source": {"type": "base64", "media_type": mime,
                                      "data": base64.standard_b64encode(imagem).decode("ascii")}},
        {"type": "text", "text": PEDIDO},
    ]
    try:
        criar = cliente.beta.messages.create if "betas" in parametros else cliente.messages.create
        resposta = criar(model=perfil.modelo, system=INSTRUCAO,
                         messages=[{"role": "user", "content": conteudo}], **parametros)
    except anthropic.AuthenticationError:
        raise ErroLeitura("chave de API inválida ou ausente") from None
    except anthropic.PermissionDeniedError:
        raise ErroLeitura("acesso negado (a chave não tem acesso a este modelo)") from None
    except anthropic.NotFoundError:
        raise ErroLeitura("endereço ou modelo não encontrado (confira o nome do modelo)") from None
    except anthropic.RateLimitError:
        raise ErroLeitura("limite de uso do provedor atingido; tente mais tarde") from None
    except anthropic.BadRequestError as exc:
        raise ErroLeitura(f"o provedor recusou o pedido: {_mensagem(exc)}") from None
    except anthropic.APIStatusError as exc:
        raise ErroLeitura(f"o provedor está com problema (erro {exc.status_code}); tente mais tarde") from None
    except anthropic.APITimeoutError:
        raise ErroLeitura("o provedor demorou demais para responder") from None
    except anthropic.APIConnectionError:
        raise ErroLeitura("sem conexão com o provedor") from None

    uso = getattr(resposta, "usage", None)
    base = dict(modelo=getattr(resposta, "model", None),
                tokens_entrada=getattr(uso, "input_tokens", None),
                tokens_saida=getattr(uso, "output_tokens", None))
    if resposta.stop_reason == "refusal":
        detalhes = getattr(resposta, "stop_details", None)
        motivo = getattr(detalhes, "explanation", None) or getattr(detalhes, "category", None)
        return Resultado(recusa=f"o modelo recusou{f' ({motivo})' if motivo else ''}", **base)
    if resposta.stop_reason == "max_tokens":
        raise ErroLeitura("a resposta foi cortada pelo limite de tokens (aumente max_tokens nos parâmetros)")
    texto = "".join(b.text for b in resposta.content if getattr(b, "type", None) == "text")
    if not texto.strip():
        raise ErroLeitura("o provedor respondeu com texto vazio")
    return Resultado(texto=texto, **base)


def _mensagem(exc) -> str:
    corpo = getattr(exc, "body", None)
    if isinstance(corpo, dict):
        erro = corpo.get("error")
        if isinstance(erro, dict) and erro.get("message"):
            return str(erro["message"])[:300]
    return str(getattr(exc, "message", "") or exc)[:300]
