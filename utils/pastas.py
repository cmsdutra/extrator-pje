"""Pasta de configuração do usuário (sem depender da interface web).

Windows: %APPDATA%\\Extrator PJe
Linux:   $XDG_CONFIG_HOME/extrator-pje (padrão ~/.config/extrator-pje)
macOS:   ~/Library/Application Support/Extrator PJe
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def pasta_config() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Extrator PJe"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Extrator PJe"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "extrator-pje"
