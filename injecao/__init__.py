"""Varredura determinística de prompt injection (trazida de `chaos.trabalho.injecao`, no cofre).

Localiza padrões e devolve trechos higienizados; não interpreta o conteúdo. A
classificação final (é ataque ou é texto legítimo da peça?) é de quem lê o
relatório: pessoa ou agente.

Módulos:
    padroes    -> caracteres, expressões regulares e severidade de cada regra
    achado     -> `Achado` e higienização do trecho
    texto      -> varredura de texto
    pdf        -> varredura de PDF (PyMuPDF)
    varredura  -> escolha dos arquivos, `varrer()` e relatório em texto

Uso avulso: `python auditar_injecao.py <arquivos ou pastas>`. No pipeline:
`phases/phase7_injecao.py`.
"""

from injecao.achado import Achado
from injecao.varredura import contagem, relatorio_texto, varrer

__all__ = ["Achado", "contagem", "relatorio_texto", "varrer"]
