"""
Extrator PJE — Interface de linha de comando para consulta

Uso:
    python cli.py --indice <caminho/index.json> listar
    python cli.py --indice <caminho/index.json> obter <num>
    python cli.py --indice <caminho/index.json> buscar [--tipo TIPO] [--de DD/MM/AAAA] [--ate DD/MM/AAAA]
    python cli.py --indice <caminho/index.json> chunkar <num> [--max-tokens N]

O caminho do índice é obrigatório e deve apontar para o index.json
gerado pelo main.py dentro da pasta de saída da extração.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from phases.phase6_agent_api import (
    buscar_pecas,
    chunkar_peca,
    listar_pecas,
    obter_peca,
)


def _resolver_indice(args) -> Path:
    indice = getattr(args, "indice", None)
    if not indice:
        print("Erro: informe o caminho do índice com --indice <caminho/index.json>")
        sys.exit(1)
    path = Path(indice).resolve()
    if not path.exists():
        print(f"Erro: índice não encontrado: {path}")
        print("Execute primeiro: python main.py <arquivo.pdf> --output <pasta>")
        sys.exit(1)
    return path


# ---------------------------------------------------------------------------
# Subcomandos
# ---------------------------------------------------------------------------

def cmd_listar(args):
    idx = _resolver_indice(args)
    pecas = listar_pecas(idx)
    if not pecas:
        print("Nenhuma peça encontrada.")
        return

    print(f"\n{'NUM':<15} {'TIPO':<45} {'PÁGS':>5}  {'DATA'}")
    print("─" * 80)
    for p in pecas:
        print(
            f"{p['num']:<15} {p['tipo']:<45} {p['num_paginas']:>4}p  {p['data'] or '—'}"
        )
    print(f"\nTotal: {len(pecas)} peças")


def cmd_obter(args):
    idx = _resolver_indice(args)
    texto = obter_peca(args.num, idx)
    print(texto)


def cmd_buscar(args):
    idx = _resolver_indice(args)
    pecas = buscar_pecas(
        index_path=idx,
        tipo=args.tipo,
        data_inicio=args.de,
        data_fim=args.ate,
    )
    if not pecas:
        print("Nenhuma peça encontrada com os filtros informados.")
        return

    print(f"\n{'NUM':<15} {'TIPO':<45} {'PÁGS':>5}  {'DATA'}")
    print("─" * 80)
    for p in pecas:
        print(
            f"{p['num']:<15} {p['tipo']:<45} {p['num_paginas']:>4}p  {p['data'] or '—'}"
        )
    print(f"\nTotal: {len(pecas)} peças")


def cmd_chunkar(args):
    idx = _resolver_indice(args)
    chunks = chunkar_peca(args.num, idx, max_tokens=args.max_tokens)
    if not chunks:
        print("Nenhum chunk gerado.")
        return

    total = chunks[0]["total_chunks"]
    print(f"\nPeça {args.num} — {total} chunk(s) de até {args.max_tokens} tokens\n")
    for c in chunks:
        print(f"{'─'*60}")
        print(f"  Chunk {c['chunk_index'] + 1}/{total}  ({len(c['texto'])} chars)\n")
        print(c["texto"])
    print(f"{'─'*60}")


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Extrator PJE — consulta de peças processuais",
    )
    parser.add_argument(
        "--indice",
        metavar="CAMINHO",
        required=True,
        help="Caminho para o index.json gerado pelo main.py",
    )

    sub = parser.add_subparsers(dest="comando", required=True)

    # listar
    p_listar = sub.add_parser("listar", help="Lista todas as peças do processo")
    p_listar.set_defaults(func=cmd_listar)

    # obter
    p_obter = sub.add_parser("obter", help="Exibe o texto completo de uma peça")
    p_obter.add_argument("num", help="ID numérico da peça")
    p_obter.set_defaults(func=cmd_obter)

    # buscar
    p_buscar = sub.add_parser("buscar", help="Filtra peças por tipo e/ou data")
    p_buscar.add_argument("--tipo", metavar="TIPO", help="Filtro de tipo (parcial)")
    p_buscar.add_argument("--de", metavar="DD/MM/AAAA", help="Data inicial")
    p_buscar.add_argument("--ate", metavar="DD/MM/AAAA", help="Data final")
    p_buscar.set_defaults(func=cmd_buscar)

    # chunkar
    p_chunkar = sub.add_parser("chunkar", help="Exibe uma peça dividida em chunks")
    p_chunkar.add_argument("num", help="ID numérico da peça")
    p_chunkar.add_argument(
        "--max-tokens", type=int, default=4096, metavar="N",
        help="Tamanho máximo de cada chunk em tokens (padrão: 4096)",
    )
    p_chunkar.set_defaults(func=cmd_chunkar)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
