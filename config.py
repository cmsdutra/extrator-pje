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
# Mínimo de caracteres alfanuméricos úteis após remover cabeçalhos, rodapés,
# URLs e assinaturas repetitivas do PJe/Supersapiens.
MIN_USEFUL_ALPHANUM_CHARS = 120
# Mínimo de palavras úteis após a limpeza leve de ruído.
MIN_USEFUL_WORDS = 20
# Cobertura aproximada de imagem acima da qual uma página com pouco texto útil
# deve ser tratada como falso positivo de extração nativa e enviada para OCR.
MIN_IMAGE_COVERAGE_FOR_OCR = 0.25
# Linha repetida (dígitos ignorados) em pelo menos esta fração das páginas de
# uma peça é cabeçalho/rodapé/carimbo de documento digital (ex.: certidão da
# junta comercial, "documento gerado pelo usuário...") e não conta como texto
# útil na triagem. Só vale para peças com 2+ páginas e linhas com 8+ caracteres.
REPETICAO_MIN_FRACAO = 0.6
# Imagem cobrindo a página (>= MIN_IMAGE_COVERAGE_FOR_OCR) com menos que isto
# de palavras nativas SOBRE ela: o conteúdo da imagem nunca foi lido (o texto
# nativo é só carimbo/margem). A página vai para OCR mesmo com texto suficiente.
MIN_PALAVRAS_SOBRE_IMAGEM = 20

# --- Fase 4: OCR (pacote local ocr/) ---
# Cascata = DPI × pré-processamento × psm, nesta ordem. A primeira estratégia
# aprovada vence. Os critérios de aprovação (volume, legibilidade, confiança
# média do Tesseract) e a desistência antecipada ficam em ocr/qualidade.py e
# ocr/motor.py, calibrados com PDFs reais.
OCR_RETRY_DPI_VALUES = (300, 400, 250)
OCR_PREPROCESSING_MODES = ("original", "grayscale_autocontrast", "binary")
OCR_TESSERACT_PSM_VALUES = (6, 3, 11)
# Idioma do Tesseract (a detecção de orientação usa também o idioma "osd")
TESSERACT_LANG = "por"
# Timeout por execução do Tesseract, em segundos
OCR_TIMEOUT_SECONDS = 60

# --- Verificação pós-extração (verificar_textos.py) ---
# Os critérios de OCR (Fases 3 e 4) medem volume de caracteres,
# não língua: texto fluente pode ter dados corrompidos, e vice-versa.
# Os limiares abaixo medem LÍNGUA e decidem o acionamento do fallback de visão.

# Abaixo disto o trecho é considerado vazio/mínimo, sem análise adicional.
VERIF_MIN_CHARS_UTEIS = 80
# Proporção mínima de tokens que são palavras plausíveis (>= 4 letras, com vogal).
VERIF_MIN_RATIO_LEXICAL = 0.30
# Proporção mínima de palavras funcionais do português no trecho.
VERIF_MIN_RATIO_STOPWORDS = 0.02
# Proporção máxima de tokens de 1-2 caracteres (ruído típico de OCR degenerado).
VERIF_MAX_RATIO_CURTOS = 0.45
# Proporção máxima de símbolos soltos entre os caracteres visíveis.
VERIF_MAX_RATIO_SIMBOLOS = 0.12
# Zoom aplicado ao renderizar páginas pendentes para leitura por visão.
VERIF_RENDER_ZOOM = 2

# Palavras funcionais/frequentes do português (sem acento) usadas como prova
# de que o trecho é texto de verdade, e não sopa de caracteres.
VERIF_STOPWORDS_PT = frozenset(
    """
    a o as os um uma uns umas de do da dos das em no na nos nas por para com sem sob
    e ou que se ao aos as pelo pela pelos pelas este esta esse essa aquele aquela isso
    nao sim mais menos como quando onde qual quais entre ate apos antes sobre
    ser sao foi era esta estao tem ter haver havia deve pode
    conta valor data hora nome banco agencia deposito credito debito
    autor reu juiz processo peticao decisao art lei
    """.split()
)

# --- Fase 6: Chunking para LLM ---
# Tamanho máximo de chunk em tokens (estimativa: 1 token ≈ 4 caracteres)
DEFAULT_MAX_TOKENS = 4096
# Sobreposição entre chunks consecutivos em tokens
DEFAULT_OVERLAP_TOKENS = 128
