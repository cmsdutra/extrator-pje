"""Formato Gemini nativo: POST {base_url}/models/{modelo}:generateContent.

A chave vai no cabeçalho `x-goog-api-key` (nunca na URL, que pode aparecer em
log de proxy). A imagem vai como `inline_data`.
"""

from __future__ import annotations

import base64
import urllib.parse

from visao.formatos import INSTRUCAO, PEDIDO, ErroLeitura, Resultado
from visao.formatos._http import montar_url, postar

BLOQUEIOS = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY"}


def transcrever(imagem: bytes, mime: str, perfil, chave: str | None) -> Resultado:
    modelo = urllib.parse.quote(perfil.modelo.removeprefix("models/"), safe="-._")
    url = montar_url(perfil.base_url, f"models/{modelo}:generateContent", perfil.parametros_url)
    corpo = {
        "systemInstruction": {"parts": [{"text": INSTRUCAO}]},
        "contents": [{"role": "user", "parts": [
            {"text": PEDIDO},
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(imagem).decode("ascii")}},
        ]}],
        **perfil.parametros_corpo,
    }
    resposta = postar(url, corpo, perfil.cabecalhos(chave))
    uso = resposta.get("usageMetadata") or {}
    base = dict(modelo=resposta.get("modelVersion"), tokens_entrada=uso.get("promptTokenCount"),
                tokens_saida=uso.get("candidatesTokenCount"))
    bloqueio = (resposta.get("promptFeedback") or {}).get("blockReason")
    candidatos = resposta.get("candidates") or []
    if bloqueio or not candidatos:
        return Resultado(recusa=f"bloqueado pelo provedor ({bloqueio or 'sem resposta'})", **base)
    candidato = candidatos[0]
    fim = candidato.get("finishReason")
    if fim in BLOQUEIOS:
        return Resultado(recusa=f"bloqueado pelo provedor ({fim})", **base)
    if fim == "MAX_TOKENS":
        raise ErroLeitura("a resposta foi cortada pelo limite de tokens (aumente maxOutputTokens)")
    partes = (candidato.get("content") or {}).get("parts") or []
    texto = "".join(p.get("text", "") for p in partes if not p.get("thought"))
    if not texto.strip():
        raise ErroLeitura("o provedor respondeu com texto vazio")
    return Resultado(texto=texto, **base)
