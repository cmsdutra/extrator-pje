"""
Verificação de qualidade dos .txt gerados pelo extrator.

Objetivo: decidir de forma determinística, página a página, quais trechos
ficaram ilegíveis (falha de extração nativa ou OCR degenerado) e, portanto,
precisam do fallback de visão do agente.

O script NÃO chama modelo multimodal. Ele apenas:
  1. segmenta cada .txt por página;
  2. mede a qualidade linguística de cada segmento;
  3. classifica em ok | suspeito | ilegivel;
  4. resolve o índice físico da página no PDF (mapeamento propenso a erro
     quando feito à mão) e, com --render, grava o PNG pronto para leitura;
  5. emite relatório legível e JSON de pendências.

Ao agente sobra a decisão estratégica (a página pendente importa para a
tarefa?), a leitura por visão e a reinserção via subcomando `aplicar`.

Uso:
    python verificar_textos.py --indice <saida>/index.json [--render]
    python verificar_textos.py --indice <saida>/index.json --json pendencias.json
    python verificar_textos.py --arquivo <um.txt>            # checagem avulsa
    python verificar_textos.py aplicar --indice <...> --num <peça> --pagina <n> \
        --transcricao <arquivo.txt>

Com --render, o PDF de origem é o registrado no índice (`arquivo_origem`),
ou o informado em --pdf. Com `aplicar --manual`, a transcrição é marcada como
feita por pessoa ([--- TRANSCRIÇÃO MANUAL | PÁG. N ---]) em vez de visão.

Uso como biblioteca (interface web): `verificar_indice()` e
`aplicar_transcricao()`, que devolvem dados e lançam `ErroVerificacao`.

Códigos de saída:
    0  nenhuma pendência
    1  há páginas ilegíveis/suspeitas para fallback de visão
    2  erro de execução (índice/PDF ausente, .txt faltando)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent))
import config  # noqa: E402

# --- Marcadores gravados pela Fase 5 -------------------------------------

# Toda página do .txt começa com um marcador: "[--- PÁG. N ---]" (texto nativo),
# "[--- CONTEÚDO EXTRAÍDO POR OCR|VISÃO | PÁG. N ---]" ou, para transcrição feita
# por pessoa na interface, "[--- TRANSCRIÇÃO MANUAL | PÁG. N ---]". Arquivos
# antigos só marcavam páginas de OCR; para eles a segmentação é aproximada.
_RE_MARCADOR = re.compile(
    r"^\[---\s*(?:(?:CONTEÚDO EXTRAÍDO POR\s+(?P<fonte>OCR|VISÃO)|(?P<pendente>PENDENTE PARA VISÃO)"
    r"|(?P<manual>TRANSCRIÇÃO MANUAL))\s*\|\s*)?"
    r"P[ÁA]G\.\s*(?P<pagina>\d+)\s*---\]\s*$",
    re.MULTILINE,
)

#: Marcador gravado por `aplicar_transcricao`, conforme a origem.
MARCADORES_TRANSCRICAO = {
    "visao": "CONTEÚDO EXTRAÍDO POR VISÃO",
    "manual": "TRANSCRIÇÃO MANUAL",
}


class ErroVerificacao(Exception):
    """Índice, peça, página ou arquivo inválido para verificar/aplicar."""


def caminho_do_texto(base: Path, caminho_txt: str | None) -> Path | None:
    """Arquivo .txt de uma peça, só se ficar dentro da pasta do índice.

    O índice é editável à mão; um `caminho_txt` como "../../x" faria a
    verificação ler (e o `aplicar`, gravar) fora da pasta da extração.
    Aceita "\\" de índices gravados no Windows.
    """
    if not caminho_txt:
        return None
    base = Path(base).resolve()
    caminho = (base / caminho_txt.replace("\\", "/")).resolve()
    return caminho if base in caminho.parents else None


def _fonte(m: re.Match) -> str:
    """Fonte do texto da página conforme o marcador: nativo, ocr, visão, manual ou pendente."""
    if m.group("fonte"):
        return m.group("fonte").lower()
    if m.group("pendente"):
        return "pendente"
    if m.group("manual"):
        return "manual"
    return "nativo"

# Rodapé do PJe: "... Num. 2280928265 - Pág. 3". Fecha a página em que aparece.
_RE_RODAPE = re.compile(
    r"^.*?Num\.\s*(?P<num>\d+)\s*[-–]\s*P[áa]g\.?\s*(?P<pagina>\d+)\s*$",
    re.MULTILINE,
)
_RE_ERRO_OCR = re.compile(r"\[(?:ERRO|ALERTA) OCR", re.IGNORECASE)

# Linhas de boilerplate que não contam como conteúdo útil.
_RE_LINHA_RUIDO = re.compile(
    r"("
    r"^Num\.\s*\d+\s*[-–]\s*P[aá]g\."
    r"|Assinado eletronicamente por:"
    r"|N[úu]mero do documento"
    r"|Este documento foi gerado pelo usu[áa]rio"
    r"|https?://"
    r"|camscanner"
    r"|scanned with"
    r"|^\[---"
    r"|^P[ÁA]GINA\s+\d+\s*$"
    r"|ASSINADO POR LOGIN E SENHA"
    r"|EXISTEM MAIS \d+ SIGNAT[ÁA]RIOS"
    r"|Verifique a autenticidade deste documento"
    r")",
    re.IGNORECASE,
)

_RE_TOKEN = re.compile(r"[0-9A-Za-zÀ-ÿ]+")
_VOGAIS = set("aeiouáàâãéêíóôõúü")


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _limpar(texto: str) -> str:
    """Remove linhas de boilerplate antes de medir qualidade."""
    return "\n".join(
        linha for linha in texto.splitlines() if linha.strip() and not _RE_LINHA_RUIDO.search(linha)
    )


def medir(texto: str) -> dict:
    """
    Calcula os indicadores de legibilidade de um trecho.

    A intuição: OCR degenerado passa nos testes de volume (muitos caracteres
    alfanuméricos) mas falha nos de língua — quase não produz palavras longas
    com vogais nem palavras funcionais do português, e produz muito token de
    1-2 caracteres e muito símbolo solto.
    """
    util = _limpar(texto)
    tokens = _RE_TOKEN.findall(util)
    total = len(tokens)

    if total == 0:
        return {
            "chars_uteis": len(util.strip()),
            "palavras": 0,
            "ratio_lexical": 0.0,
            "ratio_curtos": 1.0,
            "ratio_stopwords": 0.0,
            "ratio_simbolos": 1.0,
        }

    lexicais = 0
    curtos = 0
    stopwords = 0
    for token in tokens:
        if len(token) <= 2:
            curtos += 1
        baixo = _sem_acento(token.lower())
        if baixo in config.VERIF_STOPWORDS_PT:
            stopwords += 1
        if len(token) >= 4 and token.isalpha() and any(c in _VOGAIS for c in token.lower()):
            lexicais += 1

    visiveis = [c for c in util if not c.isspace()]
    simbolos = [c for c in visiveis if not c.isalnum() and c not in ".,;:!?()-/%$ºª"]

    return {
        "chars_uteis": len(util.strip()),
        "palavras": total,
        "ratio_lexical": round(lexicais / total, 3),
        "ratio_curtos": round(curtos / total, 3),
        "ratio_stopwords": round(stopwords / total, 3),
        "ratio_simbolos": round(len(simbolos) / len(visiveis), 3) if visiveis else 1.0,
    }


def classificar(metricas: dict, tem_marcador_erro: bool, fonte: str = "") -> tuple[str, list[str]]:
    """
    Traduz os indicadores em veredito + motivos legíveis.

    Texto nativo curto não é pendência: a Fase 3 só aprova texto nativo
    insuficiente quando a página não tem imagem relevante, ou seja, o texto
    curto é tudo o que a página contém (certidão, página de assinatura).
    """
    motivos: list[str] = []

    if tem_marcador_erro:
        return "ilegivel", ["marcador_erro_ocr"]

    if metricas["chars_uteis"] < config.VERIF_MIN_CHARS_UTEIS:
        if fonte == "nativo" and metricas["chars_uteis"] > 0:
            return "ok", ["texto_curto_nativo"]
        return "ilegivel", ["texto_vazio_ou_minimo"]

    if metricas["ratio_lexical"] < config.VERIF_MIN_RATIO_LEXICAL:
        motivos.append("poucas_palavras_reais")
    if metricas["ratio_stopwords"] < config.VERIF_MIN_RATIO_STOPWORDS:
        motivos.append("sem_palavras_funcionais")
    if metricas["ratio_curtos"] > config.VERIF_MAX_RATIO_CURTOS:
        motivos.append("excesso_tokens_curtos")
    if metricas["ratio_simbolos"] > config.VERIF_MAX_RATIO_SIMBOLOS:
        motivos.append("excesso_simbolos")

    if "poucas_palavras_reais" in motivos and len(motivos) >= 2:
        return "ilegivel", motivos
    if motivos:
        return "suspeito", motivos
    return "ok", []


# --- Segmentação por página ---------------------------------------------


def segmentar(texto: str, num_paginas: int, num_peca: str | None = None) -> tuple[list[dict], str]:
    """
    Divide o .txt em blocos por página.

    Estratégia primária: marcadores de página gravados pela Fase 5. Quando
    todas as páginas da peça têm marcador, a segmentação é exata ("marcador").

    Para .txt antigos (sem marcador nas páginas nativas): rodapés do PJe
    ("Num. X - Pág. N"), quando não foram removidos pela sanitização; senão,
    os marcadores de OCR/visão existentes — nesse caso um bloco pode arrastar
    o texto nativo da página seguinte, e a segmentação é reportada como
    aproximada ("marcador_aproximado").

    Quando `num_peca` é informado, rodapés de OUTRO documento (`Num.` que
    não é o da própria peça) são ignorados: peças que reproduzem cópia de
    outro processo/documento (comum em anexos, ofícios, cópias de autos)
    trazem o rodapé de paginação do documento original dentro do próprio
    texto, com número de página absoluto que nada tem a ver com a página
    relativa desta peça — contá-los infla `paginas_rodape` e pode até trocar
    o modo de segmentação para "rodape" usando números de página errados.
    """
    marcadores = list(_RE_MARCADOR.finditer(texto))
    fontes = {int(m.group("pagina")): _fonte(m) for m in marcadores}
    paginas_marcadas = set(fontes)
    marcacao_completa = bool(marcadores) and paginas_marcadas >= set(range(1, num_paginas + 1))

    todos_rodapes = list(_RE_RODAPE.finditer(texto))
    rodapes = (
        [m for m in todos_rodapes if m.group("num") == num_peca]
        if num_peca is not None
        else todos_rodapes
    )
    paginas_rodape = {int(m.group("pagina")) for m in rodapes}
    if not marcacao_completa and rodapes and len(paginas_rodape) >= max(1, int(num_paginas * 0.8)):
        segmentos = []
        inicio = 0
        for m in rodapes:
            pagina = int(m.group("pagina"))
            segmentos.append(
                {
                    "pagina": pagina,
                    "fonte": fontes.get(pagina, "nativo"),
                    "texto": texto[inicio : m.start()],
                    "inicio": inicio,
                    "fim": m.end(),
                    "sufixo": m.group(0),
                }
            )
            inicio = m.end()
        resto = texto[inicio:]
        if _limpar(resto).strip():
            segmentos.append(
                {
                    "pagina": None,
                    "fonte": "indefinido",
                    "texto": resto,
                    "inicio": inicio,
                    "fim": len(texto),
                    "sufixo": "",
                }
            )
        return segmentos, "rodape"

    if not marcadores:
        return (
            [
                {
                    "pagina": None,
                    "fonte": "nativo",
                    "texto": texto,
                    "inicio": 0,
                    "fim": len(texto),
                    "sufixo": "",
                }
            ],
            "peca_inteira",
        )

    segmentos = []
    if texto[: marcadores[0].start()].strip():
        segmentos.append(
            {
                "pagina": None,
                "fonte": "nativo",
                "texto": texto[: marcadores[0].start()],
                "inicio": 0,
                "fim": marcadores[0].start(),
                "sufixo": "",
            }
        )
    for i, m in enumerate(marcadores):
        fim = marcadores[i + 1].start() if i + 1 < len(marcadores) else len(texto)
        segmentos.append(
            {
                "pagina": int(m.group("pagina")),
                "fonte": _fonte(m),
                "texto": texto[m.end() : fim],
                "inicio": m.start(),
                "fim": fim,
                "sufixo": "",
            }
        )
    return segmentos, "marcador" if marcacao_completa else "marcador_aproximado"


# --- Verificação ---------------------------------------------------------


def verificar_peca(peca: dict, base: Path) -> dict:
    """Analisa uma peça do índice e devolve o resultado por página."""
    # Peça sem texto gravado (Fase 5 não gravou: texto vazio) tem caminho_txt null.
    caminho = caminho_do_texto(base, peca.get("caminho_txt"))
    resultado = {
        "num": peca["num"],
        "tipo": peca.get("tipo", ""),
        "descricao": peca.get("descricao", ""),
        "pagina_inicial": peca.get("pagina_inicial"),
        "num_paginas": peca.get("num_paginas"),
        "arquivo": str(caminho) if caminho else None,
        "segmentacao": None,
        "paginas": [],
        "erro": None,
    }

    if caminho is None or not caminho.is_file():
        resultado["erro"] = "txt_ausente"
        return resultado

    texto = caminho.read_text(encoding="utf-8", errors="replace")
    if not texto.strip():
        resultado["erro"] = "txt_vazio"
        return resultado

    segmentos, modo = segmentar(texto, peca.get("num_paginas") or 1, num_peca=peca.get("num"))
    resultado["segmentacao"] = modo

    for seg in segmentos:
        # Página já transcrita (visão ou pessoa) não volta para a fila.
        if seg["fonte"] in ("visão", "manual"):
            fonte = "visao" if seg["fonte"] == "visão" else "manual"
            resultado["paginas"].append(
                {
                    "pagina": seg["pagina"],
                    "fonte": fonte,
                    "veredito": "ok",
                    "motivos": [f"transcrito_{fonte}" if fonte == "manual" else "transcrito_por_visao"],
                    "metricas": {},
                }
            )
            continue

        metricas = medir(seg["texto"])
        veredito, motivos = classificar(
            metricas, bool(_RE_ERRO_OCR.search(seg["texto"])), seg["fonte"]
        )
        item = {
            "pagina": seg["pagina"],
            "fonte": seg["fonte"],
            "veredito": veredito,
            "motivos": motivos,
            "metricas": metricas,
        }
        if seg["pagina"] is not None and resultado["pagina_inicial"] is not None:
            # Mapeamento físico: índice fitz 0-based da página no PDF.
            item["pdf_indice"] = resultado["pagina_inicial"] + seg["pagina"] - 1
        resultado["paginas"].append(item)

    return resultado


def localizar_pdf(dados_indice: dict, informado: str | None) -> Path | None:
    """PDF de origem: o informado em --pdf ou o registrado no índice."""
    candidato = informado or dados_indice.get("arquivo_origem")
    if not candidato:
        return None
    p = Path(candidato)
    return p if p.is_file() else None


def renderizar(pdf: Path, destino: Path, pendencias: list[dict], zoom: int) -> list[str]:
    """Renderiza as páginas pendentes como PNG para leitura por visão."""
    import pymupdf as fitz  # PyMuPDF

    destino.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf)
    gerados = []
    try:
        for item in pendencias:
            idx = item.get("pdf_indice")
            if idx is None or not (0 <= idx < doc.page_count):
                continue
            pix = doc[idx].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            saida = destino / f"{item['num']}_p{item['pagina']:03d}.png"
            pix.save(saida)
            item["imagem"] = str(saida)
            gerados.append(str(saida))
    finally:
        doc.close()
    return gerados


def _ler_indice(indice: Path) -> dict:
    if not indice.is_file():
        raise ErroVerificacao(f"índice não encontrado: {indice}")
    return json.loads(indice.read_text(encoding="utf-8-sig"))


def verificar_indice(indice: str | Path) -> dict:
    """
    Verifica todas as peças de um índice.

    Retorno: {"dados": <index.json>, "relatorio": [por peça], "pendencias": [
    {num, pagina, pdf_indice, veredito, motivos}]}. Lança ErroVerificacao se o
    índice não existir.
    """
    indice = Path(indice)
    dados = _ler_indice(indice)
    relatorio = [verificar_peca(p, indice.parent) for p in dados.get("pecas", [])]

    pendencias = []
    for peca in relatorio:
        if peca["erro"]:
            pendencias.append(
                {
                    "num": peca["num"],
                    "pagina": None,
                    "pdf_indice": None,
                    "veredito": "ilegivel",
                    "motivos": [peca["erro"]],
                }
            )
            continue
        for pag in peca["paginas"]:
            if pag["veredito"] in ("ilegivel", "suspeito"):
                pendencias.append(
                    {
                        "num": peca["num"],
                        "pagina": pag["pagina"],
                        "pdf_indice": pag.get("pdf_indice"),
                        "veredito": pag["veredito"],
                        "motivos": pag["motivos"],
                    }
                )
    return {"dados": dados, "relatorio": relatorio, "pendencias": pendencias}


def cmd_verificar(args) -> int:
    if args.arquivo:
        caminho = Path(args.arquivo)
        if not caminho.is_file():
            print(f"ERRO: arquivo não encontrado: {caminho}", file=sys.stderr)
            return 2
        texto = caminho.read_text(encoding="utf-8", errors="replace")
        segmentos, modo = segmentar(texto, 1)
        print(f"Arquivo: {caminho}  | segmentação: {modo}")
        for seg in segmentos:
            metricas = medir(seg["texto"])
            veredito, motivos = classificar(
                metricas, bool(_RE_ERRO_OCR.search(seg["texto"])), seg["fonte"]
            )
            print(
                f"  pág {str(seg['pagina'] or '?'):>3}  {veredito:<9} "
                f"lex={metricas['ratio_lexical']:<6} stop={metricas['ratio_stopwords']:<6} "
                f"curt={metricas['ratio_curtos']:<6} simb={metricas['ratio_simbolos']:<6} "
                f"{','.join(motivos)}"
            )
        return 0

    indice = Path(args.indice)
    try:
        resultado = verificar_indice(indice)
    except ErroVerificacao as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 2
    dados, relatorio, pendencias = resultado["dados"], resultado["relatorio"], resultado["pendencias"]
    base = indice.parent

    # --- Relatório legível ---
    print(f"Índice   : {indice}")
    print(f"Peças    : {len(relatorio)}")
    print()
    print(f"{'NUM':<14} {'PÁG':>4} {'FONTE':<8} {'VEREDITO':<9} {'LEX':>6} {'STOP':>6} MOTIVOS")
    print("─" * 88)
    for peca in relatorio:
        if peca["erro"]:
            print(f"{peca['num']:<14} {'—':>4} {'—':<8} {'ilegivel':<9} {'—':>6} {'—':>6} {peca['erro']}")
            continue
        for pag in peca["paginas"]:
            m = pag["metricas"]
            print(
                f"{peca['num']:<14} {str(pag['pagina'] or '?'):>4} {pag['fonte']:<8} "
                f"{pag['veredito']:<9} {m.get('ratio_lexical', 0):>6} {m.get('ratio_stopwords', 0):>6} "
                f"{','.join(pag['motivos'])}"
            )
        if peca["segmentacao"] == "marcador_aproximado":
            print(f"{'':<14} AVISO: segmentação aproximada (sem rodapés de página)")

    print()
    if not pendencias:
        print("Nenhuma pendência: todas as páginas passaram na verificação.")
        return 0

    print(f"PENDÊNCIAS PARA VISÃO: {len(pendencias)}")
    for p in pendencias:
        idx = p["pdf_indice"]
        alvo = f"PDF idx {idx} (página física {idx + 1})" if idx is not None else "peça inteira"
        print(f"  - {p['num']} pág. {p['pagina']}: {p['veredito']} [{','.join(p['motivos'])}] → {alvo}")

    if args.render:
        pdf = localizar_pdf(dados, args.pdf)
        if pdf is None:
            print("\nAVISO: PDF não localizado automaticamente — use --pdf.", file=sys.stderr)
        else:
            gerados = renderizar(pdf, base / "vision_pending", pendencias, args.zoom)
            print(f"\nImagens renderizadas ({len(gerados)}) em {base / 'vision_pending'}:")
            for g in gerados:
                print(f"  {g}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {"indice": str(indice), "pendencias": pendencias, "relatorio": relatorio},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nJSON gravado: {args.json}")

    return 1


def aplicar_transcricao(
    indice: str | Path,
    num: str,
    pagina: int,
    transcricao: str,
    origem: str = "visao",
) -> dict:
    """
    Substitui o trecho de uma página pela transcrição, reescrevendo o marcador
    conforme a origem ("visao": leitura por modelo; "manual": feita por pessoa).
    Evita edição manual do .txt, onde é fácil colar o conteúdo na página errada.

    Retorno: {"caminho": Path do .txt, "segmentacao": modo}. Lança
    ErroVerificacao se índice, peça ou página não existirem, se a transcrição
    estiver vazia, ou se a substituição apagaria texto de outra página.
    """
    if origem not in MARCADORES_TRANSCRICAO:
        raise ErroVerificacao(f"origem inválida: {origem!r} (use {', '.join(MARCADORES_TRANSCRICAO)})")
    transcricao = transcricao.strip()
    if not transcricao:
        raise ErroVerificacao("transcrição vazia.")

    indice = Path(indice)
    dados = _ler_indice(indice)
    peca = next((p for p in dados.get("pecas", []) if p["num"] == num), None)
    if peca is None:
        raise ErroVerificacao(f"peça {num} não está no índice.")
    caminho = caminho_do_texto(indice.parent, peca.get("caminho_txt"))
    if caminho is None:
        raise ErroVerificacao(f"peça {num} não tem arquivo de texto (ou o caminho sai da pasta da extração).")
    if not caminho.is_file():
        raise ErroVerificacao(f"arquivo não encontrado: {caminho}")
    texto = caminho.read_text(encoding="utf-8", errors="replace")

    segmentos, modo = segmentar(texto, peca.get("num_paginas") or 1, num_peca=peca.get("num"))
    alvo = next((s for s in segmentos if s["pagina"] == pagina), None)
    if alvo is None:
        raise ErroVerificacao(f"página {pagina} não encontrada em {caminho.name}.")

    # Em modo marcador, o bloco só termina onde começa o marcador seguinte.
    # Se a página posterior não tiver marcador próprio, seu texto nativo está
    # dentro deste bloco e a substituição apagaria conteúdo alheio.
    if modo == "marcador_aproximado":
        paginas_com_marcador = {s["pagina"] for s in segmentos if s["pagina"] is not None}
        ultima = peca.get("num_paginas") or max(paginas_com_marcador)
        if pagina != ultima and (pagina + 1) not in paginas_com_marcador:
            raise ErroVerificacao(
                f"o bloco da página {pagina} arrasta o texto da página {pagina + 1} "
                "(sem marcador próprio). Substituição recusada — edite manualmente "
                "para não apagar conteúdo alheio."
            )

    sufixo = f"\n{alvo['sufixo']}\n" if alvo["sufixo"] else "\n"
    novo_bloco = f"[--- {MARCADORES_TRANSCRICAO[origem]} | PÁG. {pagina} ---]\n\n{transcricao}\n{sufixo}"
    novo_texto = texto[: alvo["inicio"]] + novo_bloco + texto[alvo["fim"] :]
    caminho.write_text(novo_texto.rstrip() + "\n", encoding="utf-8")
    return {"caminho": caminho, "segmentacao": modo}


def cmd_aplicar(args) -> int:
    """Subcomando `aplicar`: lê a transcrição de arquivo e chama aplicar_transcricao."""
    try:
        transcricao = Path(args.transcricao).read_text(encoding="utf-8")
        r = aplicar_transcricao(args.indice, args.num, args.pagina, transcricao,
                                origem="manual" if args.manual else "visao")
    except (ErroVerificacao, OSError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 2
    print(f"OK: peça {args.num}, página {args.pagina} substituída pela transcrição.")
    print(f"    {r['caminho']}  (segmentação: {r['segmentacao']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="verificar_textos.py", description="Verifica os .txt do extrator PJe.")
    sub = parser.add_subparsers(dest="comando")

    p_ver = sub.add_parser("verificar", help="analisa os .txt (padrão)")
    p_ver.add_argument("--indice", help="caminho do index.json da extração")
    p_ver.add_argument("--arquivo", help="verifica um .txt avulso, sem índice")
    p_ver.add_argument("--render", action="store_true", help="renderiza PNG das pendências")
    p_ver.add_argument("--pdf", help="PDF de origem (padrão: arquivo_origem do índice)")
    p_ver.add_argument("--zoom", type=int, default=config.VERIF_RENDER_ZOOM)
    p_ver.add_argument("--json", help="grava o relatório completo em JSON")

    p_apl = sub.add_parser("aplicar", help="insere transcrição de visão no .txt")
    p_apl.add_argument("--indice", required=True)
    p_apl.add_argument("--num", required=True, help="ID da peça")
    p_apl.add_argument("--pagina", required=True, type=int, help="página relativa da peça")
    p_apl.add_argument("--transcricao", required=True, help="arquivo com o texto lido por visão")
    p_apl.add_argument("--manual", action="store_true",
                       help="transcrição feita por pessoa (marcador TRANSCRIÇÃO MANUAL)")

    # Sem subcomando explícito, reaproveita os flags de `verificar`.
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] not in {"verificar", "aplicar", "-h", "--help"}:
        argv = ["verificar", *argv]
    args = parser.parse_args(argv)

    if args.comando == "aplicar":
        return cmd_aplicar(args)
    if not args.indice and not args.arquivo:
        parser.error("informe --indice ou --arquivo")
    return cmd_verificar(args)


if __name__ == "__main__":
    sys.exit(main())
