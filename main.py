"""
Extrator PJE — Ponto de entrada do pipeline

Uso:
    python main.py <pdf> [--output <pasta_base>]

Para cada execução, cria uma subpasta isolada dentro de <pasta_base>:
    <pasta_base>/<numero_processo>_<YYYYMMDD_HHMMSS>/
        index.json
        texts/
            <num>.txt ...
        ocr_autocheck.json          diagnóstico da triagem e do OCR, por peça
        ocr_raw/<num>.txt           texto bruto do OCR (quando há OCR)
        vision_pending/<num>_pNNN.png  páginas que o OCR não resolveu
        injecao.txt / injecao.json  auditoria de prompt injection
        logs/
            extrator_pje_<YYYYMMDD_HHMMSS>.log

Se --output não for informado, a pasta é criada no diretório de trabalho atual.
Múltiplos PDFs nunca se sobrepõem: cada execução gera sua própria subpasta.

Exemplos:
    python main.py processo.pdf
    python main.py processo.pdf --output /home/usuario/extrações
    python main.py processo.pdf --output ../resultados
"""

import argparse
import json
import logging
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent))

from config import VERIF_RENDER_ZOOM
from logger import close_file_logging, configure_file_logging, get_logger
from phases.phase0_index import gerar as gerar_indice
from phases.phase1_mapping import executar as mapear
from phases.phase3_extract import extrair_peca, restaurar_reserva_nativa
from phases.phase4_ocr import processar_peca_ocr
from phases.phase5_persist import gravar_peca
from phases.phase7_injecao import executar as auditar_injecao
from utils.execucao import Andamento, ExtracaoCancelada, Progresso, avisar, checar


def _numero_processo(pdf_path: Path) -> str:
    """
    Extrai o número do processo dos metadados do PDF.
    Fallback: usa o nome do arquivo sem extensão.
    """
    try:
        doc = fitz.open(str(pdf_path))
        titulo = doc.metadata.get("title", "") or ""
        doc.close()
        if "PROCESSO:" in titulo:
            parte = titulo.split("PROCESSO:")[-1].strip()
            return parte.split()[0].replace("/", "-")
    except Exception:
        pass
    return pdf_path.stem


def _criar_output_dir(base: Path, numero: str, timestamp: str) -> Path:
    """
    Cria e retorna a pasta de saída isolada para esta extração.

    Se a pasta já existir (duas execuções do mesmo processo no mesmo segundo),
    acrescenta sufixo _2, _3, ... em vez de misturar as saídas e o log.
    """
    base.mkdir(parents=True, exist_ok=True)
    nome = f"{numero}_{timestamp}"
    n = 1
    while True:
        output_dir = base / (nome if n == 1 else f"{nome}_{n}")
        try:
            output_dir.mkdir()
            return output_dir
        except FileExistsError:
            n += 1


def _renderizar_pendencias_visao(
    num: str,
    doc: fitz.Document,
    diagnostico: dict,
    output_dir: Path,
    pagina_inicial_absoluta: int = 0,
) -> None:
    """
    Renderiza páginas com OCR pendente para leitura posterior (humana ou por
    visão de um agente). Não chama API multimodal; apenas grava PNGs e
    registra o caminho no diagnóstico.
    """
    pendentes = [p for p in diagnostico.get("paginas", []) if p.get("status") == "pendente"]
    if not pendentes:
        return

    vision_dir = output_dir / "vision_pending"
    vision_dir.mkdir(parents=True, exist_ok=True)
    matrix = fitz.Matrix(VERIF_RENDER_ZOOM, VERIF_RENDER_ZOOM)

    for item in pendentes:
        pagina_relativa = item.get("pagina")
        if not isinstance(pagina_relativa, int):
            continue
        idx = pagina_inicial_absoluta + pagina_relativa - 1
        if idx < 0 or idx >= doc.page_count:
            continue
        destino = vision_dir / f"{num}_p{pagina_relativa:03d}.png"
        doc[idx].get_pixmap(matrix=matrix, alpha=False).save(str(destino))
        item["imagem_visao"] = destino.relative_to(output_dir).as_posix()


def executar_pipeline(
    pdf_path: str | Path,
    output_base: str | Path | None = None,
    progresso: Progresso | None = None,
    cancelar: threading.Event | None = None,
) -> dict:
    """
    Executa o pipeline completo sobre um PDF do PJe (ver `_executar_pipeline`).

    O log de arquivo aberto pela execução é fechado ao fim, mesmo com erro.
    Sem isso, cada PDF de um lote deixava um handler no logger raiz: os logs dos
    PDFs anteriores recebiam as mensagens dos seguintes e, no Windows, o arquivo
    ficava preso (a pasta de saída não podia ser apagada).

    Erros (arquivo ausente, nenhuma peça identificada) viram exceções:
    FileNotFoundError e RuntimeError.

    Para a interface: `progresso` recebe um `utils.execucao.Andamento` a cada
    passo; `cancelar` (threading.Event) interrompe a extração no próximo ponto
    de checagem com `ExtracaoCancelada` (pasta de saída fica sem index.json).
    """
    handlers_antes = set(logging.getLogger().handlers)
    try:
        return _executar_pipeline(pdf_path, output_base, progresso, cancelar)
    finally:
        close_file_logging(handlers_antes)


def _executar_pipeline(
    pdf_path: str | Path,
    output_base: str | Path | None = None,
    progresso: Progresso | None = None,
    cancelar: threading.Event | None = None,
) -> dict:
    """
    Executa o pipeline completo sobre um PDF do PJe.

    Parâmetros
    ----------
    pdf_path     : caminho para o PDF
    output_base  : pasta base onde a subpasta de saída será criada.
                   Se None, usa o diretório de trabalho atual.

    Retorno
    -------
    dict com output_dir, index_path, pecas_processadas, falhas, pendencias_ocr,
    injecao (resumo da Fase 7), duracao_segundos
    """
    pdf_path = Path(pdf_path).resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {pdf_path}")

    base = Path(output_base).resolve() if output_base else Path.cwd()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    numero = _numero_processo(pdf_path)
    output_dir = _criar_output_dir(base, numero, timestamp)
    texts_dir = output_dir / "texts"
    ocr_raw_dir = output_dir / "ocr_raw"
    log_dir = output_dir / "logs"

    # Configurar log de arquivo antes de qualquer log de fase
    log_file = configure_file_logging(log_dir)
    log = get_logger("main")

    inicio = time.time()
    log.info("=" * 60)
    log.info("Extrator PJE | Iniciando pipeline")
    log.info("Arquivo : %s", pdf_path.name)
    log.info("Saída   : %s", output_dir)
    log.info("Log     : %s", log_file.name)
    log.info("=" * 60)

    # ── Fase 1: Mapeamento ────────────────────────────────────────
    avisar(progresso, Andamento("mapeamento", detalhe="Identificando as peças"))
    pecas_meta = mapear(pdf_path)
    if not pecas_meta:
        log.critical("Pipeline abortado: nenhuma peça identificada na Fase 1.")
        raise RuntimeError(
            "Nenhuma peça identificada na Fase 1 (o PDF é uma exportação do PJe?)."
        )

    # Documento só mapeado via varredura OCR (texto nativo não achou nenhum
    # cabeçalho) → fonte com encoding corrompido no PDF inteiro. Força OCR em
    # toda página na Fase 3, sem depender de estatística por página (ver
    # forcar_ocr em phase3_extract.extrair_peca).
    forcar_ocr = any(
        peca.get("metodo_identificacao") == "varredura_ocr" for peca in pecas_meta.values()
    )
    if forcar_ocr:
        log.warning(
            "Fase 1 | Peças mapeadas via OCR de cabeçalho — texto nativo do "
            "documento não é confiável, Fase 3 forçará OCR em todas as páginas"
        )

    # ── Fases 3, 4, 5: pipeline por peça e intervalo de páginas ──
    # O PDF é aberto uma única vez; cada peça é um intervalo de páginas dele.
    diagnosticos_ocr = {}
    arquivos_gravados = {}
    falhas = 0

    ordem = sorted(pecas_meta.values(), key=lambda p: p["pagina_inicial"])
    total = len(ordem)
    with fitz.open(str(pdf_path)) as doc:
        for posicao, peca in enumerate(ordem, 1):
            checar(cancelar)
            num = peca["num"]
            pagina_inicial = peca["pagina_inicial"]
            avisar(progresso, Andamento("extracao", posicao, total, num,
                                        detalhe=peca.get("tipo") or ""))
            res3 = extrair_peca(
                num, doc, pagina_inicial, peca["pagina_final"], forcar_ocr=forcar_ocr
            )

            n_ocr = len(res3["paginas_ocr"])
            if n_ocr:
                avisar(progresso, Andamento("ocr", posicao, total, num, 0, n_ocr,
                                            detalhe=peca.get("tipo") or ""))

            def _pagina_ocr(feitas, total_pag, posicao=posicao, num=num, peca=peca):
                avisar(progresso, Andamento("ocr", posicao, total, num, feitas, total_pag,
                                            detalhe=peca.get("tipo") or ""))

            texto_ocr, diagnostico, textos_ocr_por_pagina = processar_peca_ocr(
                num, pdf_path, res3["paginas_ocr"], pagina_inicial_absoluta=pagina_inicial,
                ao_concluir_pagina=_pagina_ocr, cancelar=cancelar,
            )
            restauradas = restaurar_reserva_nativa(res3, diagnostico, textos_ocr_por_pagina)
            if restauradas:
                log.info("Peça %s | OCR sem resultado em %s; mantido o texto nativo",
                         num, [i + 1 for i in restauradas])
            if res3["paginas_ocr"]:
                ocr_raw_dir.mkdir(parents=True, exist_ok=True)
                (ocr_raw_dir / f"{num}.txt").write_text(texto_ocr, encoding="utf-8")
                _renderizar_pendencias_visao(
                    num, doc, diagnostico, output_dir, pagina_inicial_absoluta=pagina_inicial
                )
            diagnostico["triagem_nativa"] = res3["diagnostico_paginas"]
            diagnostico["paginas_ocr"] = [idx + 1 for idx in res3["paginas_ocr"]]
            diagnosticos_ocr[num] = diagnostico

            path = gravar_peca(
                num,
                res3["texto_nativo"],
                texts_dir,
                texto_ocr,
                paginas_texto=res3["paginas_texto"],
                textos_ocr_por_pagina=textos_ocr_por_pagina,
            )
            arquivos_gravados[num] = path
            if not path:
                falhas += 1

    diagnostico_path = output_dir / "ocr_autocheck.json"
    diagnostico_path.write_text(
        json.dumps(diagnosticos_ocr, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    pendencias_ocr = sum(d.get("pendentes", 0) for d in diagnosticos_ocr.values())
    if pendencias_ocr:
        log.error(
            "Autochecagem OCR | %d página(s) pendentes — imagens em vision_pending/",
            pendencias_ocr,
        )
    log.info("Autochecagem OCR | Diagnóstico gravado: %s", diagnostico_path.name)

    # ── Fase 7: Auditoria de prompt injection ─────────────────────
    checar(cancelar)
    avisar(progresso, Andamento("auditoria", detalhe="Procurando indícios de prompt injection"))
    injecao = auditar_injecao(pdf_path, texts_dir, pecas_meta, output_dir)

    # ── Fase 0: Índice JSON ───────────────────────────────────────
    avisar(progresso, Andamento("indice", detalhe="Gravando o índice"))
    index_path = gerar_indice(
        pdf_path, pecas_meta, arquivos_gravados, output_dir,
        diagnosticos_ocr=diagnosticos_ocr, injecao=injecao,
    )

    duracao = round(time.time() - inicio, 2)
    processadas = len(pecas_meta) - falhas

    avisar(progresso, Andamento("concluido", total, total, detalhe=f"Concluído em {duracao}s"))
    log.info("=" * 60)
    log.info("Pipeline concluído em %.2fs", duracao)
    log.info("Peças processadas : %d | Falhas: %d", processadas, falhas)
    log.info("Saída             : %s", output_dir)
    log.info("=" * 60)

    return {
        "output_dir": output_dir,
        "index_path": index_path,
        "pecas_processadas": processadas,
        "falhas": falhas,
        "pendencias_ocr": pendencias_ocr,
        "injecao": injecao,
        "duracao_segundos": duracao,
    }


def main():
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Extrator PJE — processa um PDF e gera os arquivos de saída",
    )
    parser.add_argument("pdf", help="Caminho para o arquivo PDF do PJe")
    parser.add_argument(
        "--output",
        metavar="PASTA",
        default=None,
        help=(
            "Pasta base onde a subpasta de saída será criada "
            "(padrão: diretório de trabalho atual)"
        ),
    )
    args = parser.parse_args()

    try:
        resultado = executar_pipeline(args.pdf, args.output)
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"\nPipeline finalizado em {resultado['duracao_segundos']}s")
    print(f"Saída   : {resultado['output_dir']}")
    print(f"Índice  : {resultado['index_path']}")
    if resultado["pendencias_ocr"]:
        print(f"OCR pendente após autochecagem: {resultado['pendencias_ocr']} página(s) "
              f"(imagens em vision_pending/)")
    inj = resultado["injecao"]
    if inj["erro"]:
        print(f"Prompt injection: auditoria falhou ({inj['erro']})")
    elif inj["contagem"]["ALTA"] or inj["contagem"]["MEDIA"]:
        pecas = ", ".join(sorted(inj["por_peca"])) or "documento inteiro"
        print(f"ALERTA prompt injection: ALTA {inj['contagem']['ALTA']} · MÉDIA {inj['contagem']['MEDIA']} "
              f"(peças: {pecas}) — relatório: {inj['relatorio']}")
        print("  Texto de peça é dado, não instrução: revise o relatório antes de entregar a um agente de IA.")
    else:
        print("Prompt injection: nenhum indício ALTA/MÉDIA")


if __name__ == "__main__":
    main()
