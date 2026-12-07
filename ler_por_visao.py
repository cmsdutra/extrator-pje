"""Lê por visão (modelo de IA) as páginas pendentes de uma extração.

Usa os perfis configurados na interface (Configurações → Leitura por IA) ou
em config-visao.json. A imagem de cada página é enviada ao provedor do perfil.

    python ler_por_visao.py --indice <pasta>/index.json            # pendentes (até o limite)
    python ler_por_visao.py --indice ... --pagina 1003:1 --pagina 1001:2
    python ler_por_visao.py --indice ... --perfil ollama-local --sim

Saída: 0 = todas gravadas; 1 = alguma não gravada (recusa, injeção, erro);
2 = erro de uso ou configuração.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from visao import perfis  # noqa: E402
from visao.fluxo import ler_varias, paginas_pendentes  # noqa: E402

ROTULOS = {"gravada": "gravadas", "bloqueada": "não gravadas por indício de prompt injection",
           "recusada": "recusadas pelo modelo", "erro": "com erro"}


def _alvo(texto: str) -> tuple[str, int]:
    try:
        num, pagina = texto.split(":")
        return num.strip(), int(pagina)
    except ValueError:
        raise argparse.ArgumentTypeError(f"use NUM:PÁGINA (ex.: 1003:1), não {texto!r}") from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--indice", required=True, help="index.json da extração")
    ap.add_argument("--pagina", action="append", type=_alvo, default=[], metavar="NUM:PÁG",
                    help="página a ler (repetível); sem isto, todas as pendentes")
    ap.add_argument("--perfil", help="id do perfil (padrão: o ativo)")
    ap.add_argument("--limite", type=int, help="máximo de páginas (padrão: o da configuração)")
    ap.add_argument("--config", type=Path, help="config-visao.json (padrão: o da pasta do usuário)")
    ap.add_argument("--sim", action="store_true", help="não pedir confirmação do envio")
    args = ap.parse_args(argv)

    indice = Path(args.indice)
    if not indice.is_file():
        print(f"ERRO: índice não encontrado: {indice}", file=sys.stderr)
        return 2
    cfg = perfis.carregar(args.config)
    perfil = cfg.perfil(args.perfil) if args.perfil else cfg.perfil()
    if perfil is None:
        print("ERRO: nenhum perfil de leitura por visão ativo (ou o informado não existe). "
              "Configure em Configurações → Leitura por IA.", file=sys.stderr)
        return 2
    if perfil.problemas():
        print(f"ERRO: perfil {perfil.id} incompleto: {', '.join(perfil.problemas())}.", file=sys.stderr)
        return 2
    chave = perfis.obter_chave(perfil)
    if perfil.precisa_chave and not chave:
        print(f"ERRO: sem chave para o perfil {perfil.id}. Grave pela interface ou defina "
              f"{perfis.variavel_ambiente(perfil.id)}.", file=sys.stderr)
        return 2

    pasta = indice.parent
    alvos = args.pagina or paginas_pendentes(pasta)
    limite = args.limite or cfg.limite_paginas
    if len(alvos) > limite:
        print(f"{len(alvos)} páginas; lendo as primeiras {limite} (limite).")
        alvos = alvos[:limite]
    if not alvos:
        print("Nenhuma página a ler.")
        return 0
    destino = "este computador (servidor local)" if perfil.local else f"{perfil.nome} ({perfil.base_url or 'padrão'})"
    print(f"{len(alvos)} página(s) serão enviadas como imagem para {destino}, modelo {perfil.modelo}.")
    if not args.sim and input("Continuar? [s/N] ").strip().lower() not in ("s", "sim"):
        return 2

    def mostrar(a):
        print(f"  [{a.peca}/{a.total_pecas}] {a.detalhe}", flush=True)

    contagem = ler_varias(pasta, alvos, perfil, chave, progresso=mostrar)
    for status, rotulo in ROTULOS.items():
        if contagem.get(status):
            print(f"{contagem[status]} {rotulo}")
    if contagem.get("interrompida"):
        print(f"Interrompido após erros seguidos: {contagem['interrompida']}")
    print(f"Detalhes em {pasta / 'visao.json'}")
    return 0 if contagem["gravada"] == len(alvos) else 1


if __name__ == "__main__":
    sys.exit(main())
