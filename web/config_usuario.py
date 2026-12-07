"""Configurações da interface, guardadas na pasta de configuração do usuário.

Windows: %APPDATA%\\Extrator PJe\\config.json
Linux:   $XDG_CONFIG_HOME/extrator-pje/config.json (padrão ~/.config)
macOS:   ~/Library/Application Support/Extrator PJe/config.json

Nunca dentro da pasta do programa (pode ser somente leitura depois de
instalado) e nunca com segredo: chaves de API, quando houver, vão para o cofre
de senhas do sistema.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def pasta_config() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Extrator PJe"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Extrator PJe"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "extrator-pje"


def _pasta_documentos() -> Path:
    """Documentos do usuário: 'Documents' no Windows/macOS; no Linux, a pasta
    XDG (que pode estar traduzida, ex.: ~/Documentos)."""
    if sys.platform.startswith("linux"):
        arquivo = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
        try:
            for linha in arquivo.read_text(encoding="utf-8").splitlines():
                if linha.startswith("XDG_DOCUMENTS_DIR="):
                    valor = linha.split("=", 1)[1].strip().strip('"').replace("$HOME", str(Path.home()))
                    if valor:
                        return Path(valor)
        except OSError:
            pass
        for nome in ("Documentos", "Documents"):
            if (Path.home() / nome).is_dir():
                return Path.home() / nome
        return Path.home()
    return Path.home() / "Documents"


def pasta_saida_padrao() -> Path:
    return _pasta_documentos() / "Extrator PJe"


@dataclass
class ConfigUsuario:
    pasta_saida: str = ""

    @property
    def saida(self) -> Path:
        return Path(self.pasta_saida) if self.pasta_saida else pasta_saida_padrao()


def carregar(arquivo: Path | None = None) -> ConfigUsuario:
    arquivo = arquivo or pasta_config() / "config.json"
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ConfigUsuario()
    conhecidos = {f.name for f in fields(ConfigUsuario)}
    return ConfigUsuario(**{k: v for k, v in dados.items() if k in conhecidos and isinstance(v, str)})


def salvar(config: ConfigUsuario, arquivo: Path | None = None) -> None:
    arquivo = arquivo or pasta_config() / "config.json"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2), encoding="utf-8")
