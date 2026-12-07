"""
Configuração centralizada de logging para o Extrator PJE.

Uso em qualquer módulo:
    from logger import get_logger
    log = get_logger(__name__)

O handler de arquivo deve ser configurado uma única vez pelo main.py,
chamando configure_file_logging(log_dir) antes de iniciar o pipeline.
"""

import logging
import sys
from datetime import datetime
from pathlib import Path


def get_logger(name: str) -> logging.Logger:
    """
    Retorna um logger com handler de stdout (INFO+).
    O handler de arquivo é adicionado separadamente via configure_file_logging().
    """
    logger = logging.getLogger(name)

    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(logging.INFO)
    stdout_handler.setFormatter(formatter)
    logger.addHandler(stdout_handler)

    return logger


def configure_file_logging(log_dir: Path) -> Path:
    """
    Adiciona um handler de arquivo ao logger raiz.
    Deve ser chamado uma única vez no início do pipeline, após o output_dir ser conhecido.

    Retorna o Path do arquivo de log criado.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"extrator_pje_{timestamp}.log"

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    # Adiciona ao logger raiz para capturar todos os módulos
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(file_handler)

    return log_file


def close_file_logging(handlers_antes: set[logging.Handler]) -> None:
    """
    Remove e fecha os handlers de arquivo do logger raiz criados depois de `handlers_antes`.

    Chamado ao fim de cada execução do pipeline (main.executar_pipeline).
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler not in handlers_antes and isinstance(handler, logging.FileHandler):
            root.removeHandler(handler)
            handler.close()
