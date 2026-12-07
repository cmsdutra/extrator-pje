"""Fluxo da leitura por visão de uma página.

1. Renderiza a página do PDF da extração (lado maior ≤ perfil.lado_maximo).
2. Envia ao formato de API do perfil, com a instrução fixa de transcrição.
3. Audita a resposta com o auditor de prompt injection: achado ALTA/MÉDIA
   → **não grava**; a página continua pendente, com o texto proposto e o
   alerta no registro, para a pessoa decidir na revisão.
4. Grava com o marcador `CONTEÚDO EXTRAÍDO POR VISÃO`.
5. Registra em `visao.json` da extração: perfil, modelo, página, data,
   tokens, resultado da auditoria. Nunca a chave, nunca a imagem.

Página gravada fica "lida por IA, não revisada" até alguém aceitar (ou
corrigir, o que vira transcrição manual) na tela de revisão.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

import pymupdf

from injecao.texto import varrer_texto
from utils.execucao import Andamento, ExtracaoCancelada
from verificar_textos import ErroVerificacao, aplicar_transcricao, verificar_indice
from visao import formatos
from visao.formatos import ErroLeitura, Resultado
from visao.perfis import Perfil

REGISTRO = "visao.json"
LIMITE_BYTES = 3_500_000   # acima disso, JPEG (provedores limitam ~4–5 MB por imagem, já em base64 cresce 1/3)

_trava = threading.Lock()


# --- PDF e imagem --------------------------------------------------------


def pdf_da_extracao(pasta: Path, dados: dict | None = None) -> Path | None:
    """PDF de origem: o guardado na pasta da extração (interface) ou o do índice (linha de comando)."""
    na_pasta = sorted(pasta.glob("*.pdf"))
    if na_pasta:
        return na_pasta[0]
    if dados is None:
        try:
            dados = json.loads((pasta / "index.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
    origem = dados.get("arquivo_origem")
    if origem and Path(origem).suffix.lower() == ".pdf" and Path(origem).is_file():
        return Path(origem)
    return None


def imagem_da_pagina(pdf: Path, indice: int, lado_maximo: int) -> tuple[bytes, str]:
    """(bytes, mime) da página `indice` (0-based), com o lado maior ≤ lado_maximo."""
    with pymupdf.open(pdf) as doc:
        if not 0 <= indice < len(doc):
            raise ErroLeitura(f"a página {indice + 1} não existe no PDF")
        pagina = doc[indice]
        lado = max(pagina.rect.width, pagina.rect.height) or 1
        zoom = min(4.0, lado_maximo / lado)
        pix = pagina.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        png = pix.tobytes("png")
        if len(png) <= LIMITE_BYTES:
            return png, "image/png"
        return pix.tobytes("jpeg", jpg_quality=85), "image/jpeg"


# --- registro ------------------------------------------------------------


def _ler_registro(pasta: Path) -> dict:
    try:
        dados = json.loads((pasta / REGISTRO).read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def leituras(pasta: Path) -> list[dict]:
    return [r for r in _ler_registro(pasta).get("leituras", []) if isinstance(r, dict)]


def _acrescentar(pasta: Path, registro: dict) -> None:
    with _trava:
        dados = _ler_registro(pasta)
        dados.setdefault("leituras", []).append(registro)
        (pasta / REGISTRO).write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def ultima_por_pagina(pasta: Path) -> dict[tuple[str, int], dict]:
    ultimas = {}
    for r in leituras(pasta):
        ultimas[(str(r.get("num")), int(r.get("pagina") or 0))] = r
    return ultimas


def marcar_revisada(pasta: Path, num: str, pagina: int) -> bool:
    """A pessoa conferiu a leitura gravada e aceitou o texto como está."""
    with _trava:
        dados = _ler_registro(pasta)
        alvo = None
        for r in dados.get("leituras", []):
            if str(r.get("num")) == num and r.get("pagina") == pagina:
                alvo = r
        if not alvo or alvo.get("status") != "gravada":
            return False
        alvo["revisada"] = True
        alvo["revisada_em"] = datetime.now().isoformat(timespec="seconds")
        (pasta / REGISTRO).write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        return True


def media_tokens(pasta: Path) -> tuple[int, int] | None:
    """Média de tokens (entrada, saída) por página nas leituras anteriores, para estimar custo."""
    medidas = [(r["tokens_entrada"], r["tokens_saida"]) for r in leituras(pasta)
               if isinstance(r.get("tokens_entrada"), int) and isinstance(r.get("tokens_saida"), int)]
    if not medidas:
        return None
    return (sum(m[0] for m in medidas) // len(medidas), sum(m[1] for m in medidas) // len(medidas))


# --- leitura -------------------------------------------------------------


def paginas_pendentes(pasta: Path) -> list[tuple[str, int]]:
    """Páginas que a verificação aponta (pendentes do OCR, ilegíveis, suspeitas)."""
    return [(p["num"], p["pagina"]) for p in verificar_indice(pasta / "index.json")["pendencias"]
            if p["pagina"] is not None]


def _auditar(texto: str) -> list[dict]:
    achados = varrer_texto("leitura por visão", texto, 200)
    return [{"regra": a.regra, "severidade": a.severidade, "detalhe": a.detalhe, "trecho": a.trecho}
            for a in achados if a.severidade in ("ALTA", "MEDIA")]


def ler_pagina(pasta: Path, num: str, pagina: int, perfil: Perfil, chave: str | None) -> dict:
    """Lê uma página, audita e grava. Devolve o registro (também gravado em visao.json)."""
    registro = {
        "num": num, "pagina": pagina, "data": datetime.now().isoformat(timespec="seconds"),
        "perfil": perfil.nome, "formato": perfil.formato, "modelo_pedido": perfil.modelo,
        "status": "erro", "revisada": False,
    }
    try:
        dados = json.loads((pasta / "index.json").read_text(encoding="utf-8-sig"))
        entrada = next((p for p in dados.get("pecas", []) if p.get("num") == num), None)
        if entrada is None or entrada.get("pagina_inicial") is None:
            raise ErroLeitura(f"peça {num} não está no índice")
        if not 1 <= pagina <= (entrada.get("num_paginas") or 1):
            raise ErroLeitura(f"a peça {num} não tem página {pagina}")
        pdf = pdf_da_extracao(pasta, dados)
        if pdf is None:
            raise ErroLeitura("PDF de origem não encontrado (movido ou apagado)")
        imagem, mime = imagem_da_pagina(pdf, entrada["pagina_inicial"] + pagina - 1, perfil.lado_maximo)
        resultado: Resultado = formatos.obter(perfil.formato)(imagem, mime, perfil, chave)
        registro.update(modelo=resultado.modelo, tokens_entrada=resultado.tokens_entrada,
                        tokens_saida=resultado.tokens_saida)
        if resultado.recusa:
            registro.update(status="recusada", motivo=resultado.recusa)
        else:
            texto = (resultado.texto or "").strip()
            achados = _auditar(texto)
            if achados:
                registro.update(status="bloqueada", achados=achados, texto_proposto=texto,
                                motivo="a resposta tem indício de prompt injection; não foi gravada")
            else:
                aplicar_transcricao(pasta / "index.json", num, pagina, texto, origem="visao")
                registro.update(status="gravada", caracteres=len(texto))
    except (ErroLeitura, ErroVerificacao) as exc:
        registro["motivo"] = str(exc)
    except (OSError, RuntimeError, ValueError) as exc:  # PDF ilegível etc.
        registro["motivo"] = f"{type(exc).__name__}: {exc}"
    _acrescentar(pasta, registro)
    return registro


def ler_varias(
    pasta: Path,
    alvos: list[tuple[str, int]],
    perfil: Perfil,
    chave: str | None,
    *,
    progresso: Callable[[Andamento], None] | None = None,
    cancelar: threading.Event | None = None,
) -> dict:
    """Lê as páginas em sequência; devolve a contagem por status."""
    contagem = {"gravada": 0, "bloqueada": 0, "recusada": 0, "erro": 0}
    seguidos = 0
    for i, (num, pagina) in enumerate(alvos, 1):
        if cancelar is not None and cancelar.is_set():
            raise ExtracaoCancelada()
        if progresso:
            progresso(Andamento("visao", i, len(alvos), num, detalhe=f"peça {num}, pág. {pagina}"))
        r = ler_pagina(pasta, num, pagina, perfil, chave)
        contagem[r["status"]] = contagem.get(r["status"], 0) + 1
        # Mesmo erro de conexão/chave em sequência: não adianta insistir em todas.
        seguidos = seguidos + 1 if r["status"] == "erro" else 0
        if seguidos >= 3:
            contagem["interrompida"] = r.get("motivo")
            break
    return contagem
