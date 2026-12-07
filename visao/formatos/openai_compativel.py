"""Formato compatível com OpenAI: POST {base_url}/chat/completions.

Cobre OpenAI, Azure OpenAI (base_url com a implantação + api-version na URL),
o endpoint de compatibilidade do Gemini, Mistral, OpenRouter e servidores
locais (Ollama, LM Studio, vLLM). A imagem vai como data URL em `image_url`.
"""

from __future__ import annotations

import base64

from visao.formatos import INSTRUCAO, PEDIDO, ErroLeitura, Resultado
from visao.formatos._http import montar_url, postar


def transcrever(imagem: bytes, mime: str, perfil, chave: str | None) -> Resultado:
    url = montar_url(perfil.base_url, "chat/completions", perfil.parametros_url)
    corpo = {
        "model": perfil.modelo,
        "messages": [
            {"role": "system", "content": INSTRUCAO},
            {"role": "user", "content": [
                {"type": "text", "text": PEDIDO},
                {"type": "image_url", "image_url": {
                    "url": f"data:{mime};base64,{base64.b64encode(imagem).decode('ascii')}"}},
            ]},
        ],
        **perfil.parametros_corpo,
    }
    resposta = postar(url, corpo, perfil.cabecalhos(chave))
    escolhas = resposta.get("choices") or []
    if not escolhas:
        raise ErroLeitura("o provedor respondeu sem conteúdo")
    escolha = escolhas[0]
    mensagem = escolha.get("message") or {}
    uso = resposta.get("usage") or {}
    base = dict(modelo=resposta.get("model"), tokens_entrada=uso.get("prompt_tokens"),
                tokens_saida=uso.get("completion_tokens"))
    if mensagem.get("refusal"):
        return Resultado(recusa=str(mensagem["refusal"])[:300], **base)
    if escolha.get("finish_reason") == "content_filter":
        return Resultado(recusa="bloqueado pelo filtro de conteúdo do provedor", **base)
    if escolha.get("finish_reason") == "length":
        raise ErroLeitura("a resposta foi cortada pelo limite de tokens (aumente max_tokens nos parâmetros)")
    texto = _texto(mensagem.get("content"))
    if not texto.strip():
        raise ErroLeitura("o provedor respondeu com texto vazio")
    return Resultado(texto=texto, **base)


def _texto(conteudo) -> str:
    if isinstance(conteudo, str):
        return conteudo
    if isinstance(conteudo, list):  # alguns servidores devolvem partes
        return "".join(p.get("text", "") for p in conteudo if isinstance(p, dict))
    return ""
