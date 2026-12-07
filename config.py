"""
Constantes e configurações globais do Extrator PJE.
Ajuste aqui sem tocar nas fases.
"""

from pathlib import Path

# --- Caminhos ---
BASE_DIR = Path(__file__).parent

# Paths de saída são definidos em tempo de execução pelo main.py.
# Cada extração gera sua própria pasta: <output_base>/{processo}_{YYYYMMDD_HHMMSS}/
# Não use estas constantes diretamente nas fases — receba o path como parâmetro.

# --- Fase 1: Mapeamento ---
# Entradas do TOC que representam estrutura do PDF, não peças processuais
TOC_SKIP_TITLES = {"cabeçalho", "índice", "capa"}

# Regex para parsear o título do bookmark no formato rico do PJE:
# "Petição inicial | Petição inicial | NUM: 2201251940 | 31/07/2025 16:29"
# Bookmarks só-título (ex.: "Sentença Tipo A", "Manifestação"), sem esse
# formato, não casam aqui — são tratados à parte em phase1_mapping._mapear_por_toc
# (tipo = título, NUM resolvido via PAGE_HEADER_PATTERN na própria página).
TOC_TITLE_PATTERN = (
    r"^(?P<tipo>[^|]+?)\s*\|\s*(?P<descricao>[^|]+?)\s*\|\s*NUM:\s*(?P<num>\d+)"
    r"\s*\|\s*(?P<data>[\d/]+\s+[\d:]+)"
)

# Regex de fallback para varredura de margens (quando não há TOC)
# Captura "Documento id XXXXXXXXXX" no cabeçalho de cada página
PAGE_HEADER_PATTERN = r"Documento\s+id\s+(?P<num>\d+)"

# --- Fase 3: Triagem de qualidade textual ---
# Mínimo de caracteres alfanuméricos para considerar extração nativa válida
MIN_ALPHANUM_CHARS = 50
# Proporção mínima de caracteres legíveis em relação ao total extraído
MIN_LEGIBLE_RATIO = 0.6

# --- Fase 4: OCR ---
# Resolução DPI para conversão PDF→imagem antes do Tesseract
OCR_DPI = 300
# Idioma do Tesseract
TESSERACT_LANG = "por"
# Timeout por página em segundos
OCR_TIMEOUT_SECONDS = 60

# --- Fase 6: Chunking para LLM ---
# Tamanho máximo de chunk em tokens (estimativa: 1 token ≈ 4 caracteres)
DEFAULT_MAX_TOKENS = 4096
# Sobreposição entre chunks consecutivos em tokens
DEFAULT_OVERLAP_TOKENS = 128
