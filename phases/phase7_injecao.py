"""
Fase 7 — Auditoria de prompt injection

Roda o auditor determinístico (pacote `injecao/`) sobre o PDF original e os
.txt gerados, logo após a persistência e antes do índice. Os textos deste
extrator são entregues a agentes de IA (Fase 6); uma peça de parte com
instrução escondida para o agente ("ignore as instruções anteriores", texto em
fonte branca, caracteres invisíveis) precisa ser apontada antes da leitura.

Saídas na pasta da extração:
  injecao.txt   relatório legível (trechos entre <<< >>> são dados)
  injecao.json  {"contagem": {...}, "achados": [{..., "peca": num|null}]}

Cada achado é atribuído a uma peça: pelo nome do .txt, ou pela página do PDF
(intervalo de páginas da Fase 1). Achados do catálogo do PDF (JavaScript,
anexos) ficam com peca=null: valem para o documento inteiro.

Achados de severidade BAIXA ficam de fora (ruído comum de Word/PJe/OCR), como
no padrão do auditor. Falha na auditoria não derruba o pipeline: o resumo
registra o erro.
"""

import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from injecao import contagem, relatorio_texto, varrer
from logger import get_logger

log = get_logger(__name__)

_RE_PAGINA = re.compile(r"pág\. (\d+)")


def _peca_da_pagina(pagina_0based: int, pecas_meta: dict) -> str | None:
    for num, peca in pecas_meta.items():
        if peca["pagina_inicial"] <= pagina_0based <= peca["pagina_final"]:
            return num
    return None


def _localizar(achado, pdf: str, texts_dir: str, pecas_meta: dict) -> tuple[str, str | None]:
    """(arquivo relativo à pasta da extração, NUM da peça ou None)."""
    arquivo = achado.arquivo
    if arquivo.startswith(texts_dir):
        nome = Path(arquivo).name
        return f"texts/{nome}", Path(nome).stem
    if arquivo.startswith(pdf):
        # "x.pdf" (local "pág. N" ou "catálogo") ou "x.pdf (pág. N)" (texto da página)
        rotulo = Path(pdf).name + arquivo[len(pdf):]
        m = _RE_PAGINA.search(arquivo[len(pdf):]) or _RE_PAGINA.search(achado.local)
        return rotulo, _peca_da_pagina(int(m.group(1)) - 1, pecas_meta) if m else None
    return arquivo, None


def executar(pdf_path: Path, texts_dir: Path, pecas_meta: dict, output_dir: Path) -> dict:
    """
    Audita PDF e textos; grava injecao.txt e injecao.json.

    Retorno (gravado no index.json):
      {"relatorio": "injecao.txt", "dados": "injecao.json",
       "contagem": {"ALTA": n, "MEDIA": n, "BAIXA": n},
       "por_peca": {num: {"ALTA": n, "MEDIA": n}},   # só peças com achado
       "erro": str | None}
    """
    log.info("Fase 7 | Auditoria de prompt injection")
    pdf = str(Path(pdf_path).resolve())
    texts = str(Path(texts_dir).resolve())
    alvos = [pdf] + ([texts] if Path(texts).is_dir() else [])
    try:
        achados = varrer(alvos)
    except Exception as exc:  # noqa: BLE001 — auditoria não derruba a extração
        log.error("Fase 7 | Falha na auditoria: %s", exc)
        return {"relatorio": None, "dados": None, "contagem": None, "por_peca": {},
                "erro": f"{type(exc).__name__}: {exc}"}

    registros = []
    por_peca: dict[str, dict[str, int]] = {}
    for a in achados:
        a.arquivo, num = _localizar(a, pdf, texts, pecas_meta)
        registros.append({**asdict(a), "peca": num})
        if num and a.severidade in ("ALTA", "MEDIA"):
            por_peca.setdefault(num, {"ALTA": 0, "MEDIA": 0})[a.severidade] += 1

    c = contagem(achados)
    (output_dir / "injecao.txt").write_text(relatorio_texto(achados) + "\n", encoding="utf-8")
    (output_dir / "injecao.json").write_text(
        json.dumps({"contagem": c, "achados": registros}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if c["ALTA"] or c["MEDIA"]:
        log.warning("Fase 7 | Indícios de prompt injection: ALTA %d · MÉDIA %d | peças: %s",
                    c["ALTA"], c["MEDIA"], sorted(por_peca) or "documento inteiro")
    else:
        log.info("Fase 7 | Nenhum indício ALTA/MÉDIA de prompt injection")
    if any(a.regra == "dependencia-ausente" for a in achados):
        log.error("Fase 7 | PyMuPDF ausente: o PDF não foi auditado")

    return {"relatorio": "injecao.txt", "dados": "injecao.json", "contagem": c,
            "por_peca": por_peca, "erro": None}
