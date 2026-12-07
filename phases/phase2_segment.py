"""
Fase 2 — Segmentação e Particionamento Lógico

Responsabilidade: recebe o PDF original e o dicionário de peças gerado pela
Fase 1 e produz sub-documentos (fitz.Document em memória) para cada peça.

Os objetos retornados ficam em memória — não são gravados em disco nesta fase.
A gravação de texto acontece na Fase 5.

Cuidados:
- Índices de página são 0-based (padrão PyMuPDF).
- Peças de página única são tratadas normalmente (pag_ini == pag_fim).
- Validação garante que não há sobreposição nem lacuna entre peças consecutivas.

Não é mais usada pelo pipeline (main.py): desde a atualização da Fase 2 do
plano (docs/plano-atualizacao.md), as Fases 3 e 4 trabalham sobre o PDF
aberto uma única vez, por intervalo de páginas. Mantida para uso avulso.
"""

import sys
from pathlib import Path
from typing import Iterator

import pymupdf as fitz  # PyMuPDF

sys.path.insert(0, str(Path(__file__).parent.parent))
from logger import get_logger

log = get_logger(__name__)


def _validar_cobertura(pecas: dict, total_paginas: int) -> None:
    """
    Verifica se as peças cobrem as páginas sem sobreposição.
    Emite WARNING para lacunas e ERROR para sobreposições.
    """
    ordenadas = sorted(pecas.values(), key=lambda p: p["pagina_inicial"])
    esperada = ordenadas[0]["pagina_inicial"]

    for peca in ordenadas:
        ini = peca["pagina_inicial"]
        fim = peca["pagina_final"]

        if ini > esperada:
            log.warning(
                "Segmentação | Lacuna detectada: páginas %d–%d sem cobertura",
                esperada + 1,
                ini,
            )
        elif ini < esperada:
            log.error(
                "Segmentação | Sobreposição detectada na peça %s (página %d já coberta)",
                peca["num"],
                ini + 1,
            )

        if fim < ini:
            log.error(
                "Segmentação | Peça %s tem página_final (%d) menor que página_inicial (%d)",
                peca["num"],
                fim + 1,
                ini + 1,
            )

        esperada = fim + 1

    if esperada - 1 < total_paginas - 1:
        log.warning(
            "Segmentação | Páginas %d–%d do PDF não estão cobertas por nenhuma peça",
            esperada + 1,
            total_paginas,
        )


def segmentar(
    pdf_path: str | Path,
    pecas: dict,
) -> Iterator[tuple[str, fitz.Document]]:
    """
    Gerador que produz (num_peça, fitz.Document) para cada peça.
    Usa iterador para não materializar todos os sub-documentos de uma vez.

    Parâmetros
    ----------
    pdf_path : caminho para o PDF original
    pecas    : dicionário retornado pela Fase 1

    Yields
    ------
    (num: str, subdoc: fitz.Document)
        O subdoc é um novo Document em memória com as páginas da peça.
        O chamador é responsável por fechá-lo após o uso.
    """
    pdf_path = Path(pdf_path)
    doc = fitz.open(str(pdf_path))
    total_paginas = len(doc)

    log.info(
        "Fase 2 | Iniciando segmentação — %d peças | %d páginas",
        len(pecas),
        total_paginas,
    )

    _validar_cobertura(pecas, total_paginas)

    ordenadas = sorted(pecas.values(), key=lambda p: p["pagina_inicial"])

    for peca in ordenadas:
        num = peca["num"]
        ini = peca["pagina_inicial"]
        fim = peca["pagina_final"]

        # Garantia defensiva: nunca ultrapassar os limites do documento
        ini_safe = max(0, ini)
        fim_safe = min(total_paginas - 1, fim)

        if ini_safe != ini or fim_safe != fim:
            log.warning(
                "Fase 2 | Peça %s: intervalo ajustado de %d–%d para %d–%d",
                num, ini + 1, fim + 1, ini_safe + 1, fim_safe + 1,
            )

        subdoc = fitz.open()  # documento vazio em memória
        subdoc.insert_pdf(doc, from_page=ini_safe, to_page=fim_safe)

        tamanho_bytes = len(subdoc.tobytes())
        log.debug(
            "Fase 2 | Peça %s (%s) | págs %d–%d | %d pág. | %.1f KB",
            num,
            peca["tipo"],
            ini_safe + 1,
            fim_safe + 1,
            fim_safe - ini_safe + 1,
            tamanho_bytes / 1024,
        )

        yield num, subdoc
        subdoc.close()

    doc.close()
    log.info("Fase 2 | Segmentação concluída — %d peças processadas", len(pecas))


def executar(pdf_path: str | Path, pecas: dict) -> dict:
    """
    Versão não-geradora: materializa todos os sub-documentos em memória.
    Use apenas para processos pequenos ou testes.
    Para produção, prefira o gerador `segmentar()`.

    Retorna dict {num: fitz.Document} — fechar cada Document após o uso.
    """
    log.warning(
        "Fase 2 | executar() carrega todas as peças em memória. "
        "Para processos grandes, use o gerador segmentar()."
    )
    return {num: subdoc for num, subdoc in segmentar(pdf_path, pecas)}
