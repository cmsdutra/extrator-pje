"""
Auditoria avulsa de prompt injection em peças processuais.

Uso:
    python auditar_injecao.py <arquivos ou pastas> [--all] [--json] [--max-snippet N]

Varre .pdf, .txt, .md e .json (pastas recursivamente). O pipeline (main.py)
já roda esta auditoria ao fim de cada extração; este comando serve para
auditar outros arquivos ou repetir a auditoria.

Código de saída: 0 = nenhum indício; 1 = há achados; 2 = nada a varrer.
--json devolve {"contagem": {ALTA, MEDIA, BAIXA}, "achados": [...]}.
"""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from injecao import contagem, relatorio_texto, varrer
from injecao.varredura import coletar


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="auditar_injecao.py",
                                     description="Localiza indícios de prompt injection (.pdf .txt .md .json).")
    parser.add_argument("caminhos", nargs="+", help="arquivos e/ou pastas (pastas são varridas recursivamente)")
    parser.add_argument("--json", action="store_true", help="saída JSON")
    parser.add_argument("--max-snippet", type=int, default=200, help="tamanho do trecho (padrão 200)")
    parser.add_argument("--all", action="store_true", help="inclui achados de severidade BAIXA")
    args = parser.parse_args(argv)

    if not coletar(args.caminhos):
        print("ERRO: nenhum arquivo .pdf, .txt, .md ou .json encontrado.", file=sys.stderr)
        return 2
    achados = varrer(args.caminhos, args.max_snippet, args.all)
    c = contagem(achados)
    if args.json:
        print(json.dumps({"contagem": c, "achados": [asdict(a) for a in achados]},
                         ensure_ascii=False, indent=2))
    else:
        print(relatorio_texto(achados))
        print(f"Contagem: ALTA {c['ALTA']} · MÉDIA {c['MEDIA']}" + (f" · BAIXA {c['BAIXA']}" if args.all else ""))
    return 1 if achados else 0


if __name__ == "__main__":
    sys.exit(main())
