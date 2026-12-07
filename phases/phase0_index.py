"""
Fase 0 — Geração do Índice JSON de Metadados

Produz output/index.json combinando:
  - Metadados estruturais da Fase 1 (tipo, descrição, data, páginas)
  - Caminhos dos arquivos .txt gravados pela Fase 5
  - Metadados do documento raiz (número do processo, partes, assunto)
  - Referência ao arquivo ocr_autocheck.json, quando houver diagnóstico de OCR
  - Caminho do PDF de origem (usado por verificar_textos.py --render)

O índice é a "porta de entrada" para agentes LLM: permite listar e filtrar
peças sem abrir nenhum arquivo de texto.
Diagnósticos técnicos de OCR não são incorporados ao índice; ficam em
ocr_autocheck.json para evitar duplicação e manter o índice leve.

Schema de cada entrada:
{
  "num":                 str,   // ID único da peça
  "tipo":                str,   // tipo processual (ex: "Petição inicial")
  "descricao":           str,   // descrição conforme TOC
  "data":                str | null,
  "pagina_inicial":      int,   // 0-based
  "pagina_final":        int,   // 0-based
  "num_paginas":         int,
  "metodo_identificacao": str,  // "toc" | "varredura"
  "caminho_txt":         str | null,  // relativo ao diretório do índice
  "processo":            str | null,  // número do processo raiz
  "indicios_injecao":    {"ALTA": int, "MEDIA": int}  // achados de prompt injection
}

O índice é atualizado incrementalmente: re-execuções preservam entradas
existentes e sobrescrevem apenas as afetadas.
"""

import json
import re
import sys
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent.parent))
from logger import get_logger

log = get_logger(__name__)

INDEX_SCHEMA_VERSION = "1.0"
CNJ_RE = re.compile(r"\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}")


def _extrair_metadados_doc(pdf_path: Path) -> dict:
    """Extrai metadados do documento raiz (título, autor, assunto)."""
    doc = fitz.open(str(pdf_path))
    meta = doc.metadata
    doc.close()

    numero = None
    titulo = meta.get("title", "") or ""
    # Formato PJE: "PROCESSO: 1012192-07.2025.4.01.4300 - CLASSE"
    if "PROCESSO:" in titulo:
        parte = titulo.split("PROCESSO:")[-1].strip()
        match = CNJ_RE.search(parte)
        numero = match.group(0) if match else parte.split()[0]

    return {
        "processo": numero,
        "titulo_doc": titulo or None,
        "autor": meta.get("author") or None,
        "assunto": meta.get("subject") or None,
        "palavras_chave": meta.get("keywords") or None,
    }


def gerar(
    pdf_path: str | Path,
    pecas_meta: dict,
    arquivos_gravados: dict,
    output_dir: Path,
    diagnosticos_ocr: dict | None = None,
    injecao: dict | None = None,
) -> Path:
    """
    Gera ou atualiza index.json no diretório de saída da extração.

    Parâmetros
    ----------
    pdf_path         : caminho do PDF original
    pecas_meta       : dict retornado pela Fase 1
    arquivos_gravados: dict {num: Path | None} retornado pela Fase 5
    output_dir       : diretório raiz desta extração (ex: /saidas/1012192_20260327/)
    diagnosticos_ocr : dict opcional com a autochecagem de OCR por peça; usado
                       apenas para registrar a referência a ocr_autocheck.json
    injecao          : resumo da Fase 7 (auditoria de prompt injection)

    Retorno
    -------
    Path do index.json gravado
    """
    pdf_path = Path(pdf_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    index_path = output_dir / "index.json"

    log.info("Fase 0 | Gerando índice — %d peças", len(pecas_meta))

    meta_doc = _extrair_metadados_doc(pdf_path)
    log.info("Fase 0 | Processo identificado: %s", meta_doc["processo"])

    # Carregar índice existente para atualização incremental
    indice_existente = {}
    if index_path.exists():
        try:
            with index_path.open(encoding="utf-8") as f:
                dados = json.load(f)
                indice_existente = {e["num"]: e for e in dados.get("pecas", [])}
            log.info("Fase 0 | Índice existente carregado — %d entradas", len(indice_existente))
        except (json.JSONDecodeError, KeyError) as exc:
            log.warning("Fase 0 | Índice existente inválido, será recriado: %s", exc)

    # Montar entradas — caminho_txt relativo ao output_dir
    nulos = 0
    for num, peca in pecas_meta.items():
        path_txt = arquivos_gravados.get(num)
        caminho_relativo = None
        if path_txt:
            try:
                # Sempre com "/": o índice gerado no Windows precisa abrir no Linux e vice-versa.
                caminho_relativo = path_txt.relative_to(output_dir).as_posix()
            except ValueError:
                caminho_relativo = Path(path_txt).as_posix()

        entrada = {
            "num": num,
            "tipo": peca.get("tipo"),
            "descricao": peca.get("descricao"),
            "data": peca.get("data"),
            "pagina_inicial": peca.get("pagina_inicial"),
            "pagina_final": peca.get("pagina_final"),
            "num_paginas": peca.get("num_paginas"),
            "metodo_identificacao": peca.get("metodo_identificacao"),
            "caminho_txt": caminho_relativo,
            "processo": meta_doc["processo"],
            # Achados ALTA/MÉDIA de prompt injection nesta peça (Fase 7); a Fase 6
            # prefixa um aviso ao texto entregue ao agente quando há algum.
            "indicios_injecao": (injecao or {}).get("por_peca", {}).get(num, {"ALTA": 0, "MEDIA": 0}),
        }

        for campo in ("tipo", "data", "caminho_txt"):
            if entrada[campo] is None:
                nulos += 1

        indice_existente[num] = entrada

    pecas_indexadas = list(indice_existente.values())

    payload = {
        "schema_version": INDEX_SCHEMA_VERSION,
        "processo": meta_doc["processo"],
        "titulo_doc": meta_doc["titulo_doc"],
        "autor": meta_doc["autor"],
        "assunto": meta_doc["assunto"],
        "arquivo_origem": str(Path(pdf_path).resolve()),
        "ocr_autocheck": "ocr_autocheck.json" if diagnosticos_ocr else None,
        "injecao": ({k: injecao[k] for k in ("relatorio", "dados", "contagem", "erro")}
                    if injecao else None),
        "total_pecas": len(pecas_indexadas),
        "pecas": pecas_indexadas,
    }

    index_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if nulos:
        log.warning("Fase 0 | %d campo(s) com valor null no índice", nulos)

    log.info(
        "Fase 0 | Índice gravado — %d peças | %d bytes | %s",
        len(pecas_indexadas),
        index_path.stat().st_size,
        index_path,
    )
    return index_path
