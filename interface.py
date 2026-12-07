"""
Extrator PJe — interface web local.

Uso:
    python interface.py [--porta N] [--sem-navegador]

Sobe um servidor só neste computador (127.0.0.1), numa porta livre, e abre o
navegador já autenticado. Feche a janela do programa (ou Ctrl+C) para encerrar.

Requer as dependências de requirements-web.txt (Flask, waitress).
"""

import argparse
import socket
import sys
import threading
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def _porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="interface.py", description="Interface web local do Extrator PJe")
    parser.add_argument("--porta", type=int, default=0, help="porta (padrão: uma livre)")
    parser.add_argument("--sem-navegador", action="store_true", help="não abre o navegador")
    args = parser.parse_args(argv)

    try:
        from waitress import serve
        from web import criar_app
        from web.seguranca import novo_token
    except ImportError as exc:
        print(f"Erro: dependência ausente ({exc.name}). Instale: pip install -r requirements-web.txt",
              file=sys.stderr)
        return 1

    porta = args.porta or _porta_livre()
    token = novo_token()
    app = criar_app(token=token, porta=porta)
    endereco = f"http://127.0.0.1:{porta}/entrar?token={token}"

    print("Extrator PJe — interface local")
    print(f"Endereço: {endereco}")
    print("Mantenha esta janela aberta enquanto usa. Ctrl+C para encerrar.")
    if not args.sem_navegador:
        threading.Timer(0.8, webbrowser.open, args=(endereco,)).start()
    serve(app, host="127.0.0.1", port=porta, threads=4, ident="Extrator PJe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
