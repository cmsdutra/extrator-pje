"""
Extrator PJE — Ponto de entrada do pipeline

Uso:
    python main.py <pdf> [--output <pasta_base>]

Para cada execução, cria uma subpasta isolada dentro de <pasta_base>:
    <pasta_base>/<numero_processo>_<YYYYMMDD_HHMMSS>/
        index.json
        texts/
            <num>.txt ...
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
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent))

from logger import close_file_logging, configure_file_logging, get_logger
from phases.phase0_index import gerar as gerar_indice
from phases.phase1_mapping import executar as mapear
from phases.phase2_segment import segmentar
from phases.phase3_extract import extrair_peca
from phases.phase4_ocr import processar_peca_ocr
from phases.phase5_persist import gravar_peca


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
    """Cria e retorna a pasta de saída isolada para esta extração."""
    nome = f"{numero}_{timestamp}"
    output_dir = base / nome
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def executar_pipeline(pdf_path: str | Path, output_base: str | Path | None = None) -> dict:
    """
    Executa o pipeline completo sobre um PDF do PJe (ver `_executar_pipeline`).

    O log de arquivo aberto pela execução é fechado ao fim, mesmo com erro.
    Sem isso, cada PDF de um lote deixava um handler no logger raiz: os logs dos
    PDFs anteriores recebiam as mensagens dos seguintes e, no Windows, o arquivo
    ficava preso (a pasta de saída não podia ser apagada).

    Erros (arquivo ausente, nenhuma peça identificada) viram exceções:
    FileNotFoundError e RuntimeError.
    """
    handlers_antes = set(logging.getLogger().handlers)
    try:
        return _executar_pipeline(pdf_path, output_base)
    finally:
        close_file_logging(handlers_antes)


def _executar_pipeline(pdf_path: str | Path, output_base: str | Path | None = None) -> dict:
    """
    Executa o pipeline completo sobre um PDF do PJe.

    Parâmetros
    ----------
    pdf_path     : caminho para o PDF
    output_base  : pasta base onde a subpasta de saída será criada.
                   Se None, usa o diretório de trabalho atual.

    Retorno
    -------
    dict com output_dir, index_path, pecas_processadas, falhas, duracao_segundos
    """
    pdf_path = Path(pdf_path).resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {pdf_path}")

    base = Path(output_base).resolve() if output_base else Path.cwd()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    numero = _numero_processo(pdf_path)
    output_dir = _criar_output_dir(base, numero, timestamp)
    texts_dir = output_dir / "texts"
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
    pecas_meta = mapear(pdf_path)
    if not pecas_meta:
        log.critical("Pipeline abortado: nenhuma peça identificada na Fase 1.")
        raise RuntimeError(
            "Nenhuma peça identificada na Fase 1 (o PDF é uma exportação do PJe?)."
        )

    # ── Fases 2, 3, 4, 5: pipeline por peça (gerador) ────────────
    resultados_fase3 = {}
    textos_ocr = {}
    arquivos_gravados = {}
    falhas = 0

    for num, subdoc in segmentar(pdf_path, pecas_meta):
        res3 = extrair_peca(num, subdoc)
        resultados_fase3[num] = res3

        texto_ocr = ""
        if res3["paginas_ocr"]:
            texto_ocr = processar_peca_ocr(num, subdoc, res3["paginas_ocr"])
            textos_ocr[num] = texto_ocr

        path = gravar_peca(num, res3["texto_nativo"], texts_dir, texto_ocr)
        arquivos_gravados[num] = path
        if not path:
            falhas += 1

    # ── Fase 0: Índice JSON ───────────────────────────────────────
    index_path = gerar_indice(pdf_path, pecas_meta, arquivos_gravados, output_dir)

    duracao = round(time.time() - inicio, 2)
    processadas = len(pecas_meta) - falhas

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


if __name__ == "__main__":
    main()
