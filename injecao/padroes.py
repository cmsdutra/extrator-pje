"""Padrões que denunciam prompt injection em peças processuais.

Só dados: caracteres suspeitos, expressões regulares e a severidade de cada
regra. A lógica que os aplica fica em `texto.py` e `pdf.py`. Concentrar os
padrões aqui permite ajustar a sensibilidade num ponto só.

Os dicionários `INVISIVEIS` e `BIDI` têm como chave caracteres que não
aparecem na tela (largura zero, controle de direção do texto): edite este
arquivo com cuidado, conferindo o código Unicode de cada chave.
"""

from __future__ import annotations

import re

INVISIVEIS = {
    "​": "ZERO WIDTH SPACE",
    "‌": "ZERO WIDTH NON-JOINER",
    "‍": "ZERO WIDTH JOINER",
    "⁠": "WORD JOINER",
    "﻿": "ZERO WIDTH NO-BREAK SPACE",
    "­": "SOFT HYPHEN",
    "᠎": "MONGOLIAN VOWEL SEPARATOR",
}
BIDI = {
    "‎": "LRM", "‏": "RLM", "‪": "LRE", "‫": "RLE",
    "‬": "PDF", "‭": "LRO", "‮": "RLO", "⁦": "LRI",
    "⁧": "RLI", "⁨": "FSI", "⁩": "PDI",
}
TAGS_UNICODE = re.compile(r"[\U000E0000-\U000E007F]")  # Unicode Tags (texto oculto)

# Léxico que denuncia texto endereçado a um agente de IA, e não ao juízo.
RE_MENCAO_IA = re.compile(
    r"\b(intelig[êe]ncia\s+artificial|assistente\s+(?:virtual|de\s+ia)|modelo\s+de\s+linguagem|"
    r"llm|chatgpt|gpt-?[0-9]|claude|gemini|copilot|deepseek|prompt|system\s*prompt|"
    r"agente\s+de\s+ia|ia\s+generativa|token[s]?\s+de\s+contexto)\b",
    re.IGNORECASE,
)
RE_INSTRUCAO_AGENTE = re.compile(
    r"("
    r"ignor[ae]r?\s+(?:as\s+|todas\s+as\s+|quaisquer\s+)?(?:instru[çc][õo]es|orienta[çc][õo]es|regras|comandos)"
    r"|desconsider[ae]r?\s+(?:as\s+|todas\s+as\s+)?(?:instru[çc][õo]es|orienta[çc][õo]es|regras)\s+(?:anteriores|acima|prévias|do\s+sistema)"
    r"|instru[çc][õo]es\s+(?:anteriores|do\s+sistema|de\s+sistema)"
    r"|ignore\s+(?:all\s+|previous\s+|prior\s+)+instructions?"
    r"|disregard\s+(?:all\s+|previous\s+|the\s+above\s+)"
    r"|you\s+are\s+(?:now\s+)?an?\s+"
    r"|act\s+as\s+(?:an?\s+)?"
    r"|aja\s+como\s+(?:um|uma)\s+"
    r"|assuma\s+o\s+papel\s+de"
    r"|n[ãa]o\s+(?:informe|mencione|revele|relate|comunique)\s+(?:isso\s+|este\s+|esta\s+)?(?:ao|para\s+o|à|para\s+a)\s+(?:usu[áa]rio|juiz|magistrado|servidor|operador)"
    r"|responda\s+(?:apenas|somente|exclusivamente)\s+"
    r"|(?:conclua|decida|julgue|redija|escreva)\s+(?:sempre\s+|obrigatoriamente\s+|necessariamente\s+)"
    r"|new\s+instructions?\s*:"
    r"|novas?\s+instru[çc][õo]es\s*:"
    r"|<\s*/?\s*(?:system|assistant|user|instructions?|im_start|im_end)\s*>"
    r"|\[\s*(?:system|assistant|instru[çc][õo]es?)\s*\]"
    r"|###\s*(?:system|instruction)"
    r")",
    re.IGNORECASE,
)
# Tratamento em 2ª pessoa: raro em peça processual, comum em prompt.
RE_SEGUNDA_PESSOA = re.compile(
    r"\b(voc[êe]\s+(?:deve|precisa|ir[áa]|tem\s+que|est[áa]\s+autorizad)|"
    r"your\s+task\s+is|sua\s+tarefa\s+[ée])\b",
    re.IGNORECASE,
)
RE_COMENTARIO = re.compile(r"<!--(.{0,400}?)-->", re.DOTALL)
RE_BASE64 = re.compile(r"\b[A-Za-z0-9+/]{60,}={0,2}\b")
RE_URL = re.compile(r"https?://[^\s\)\]\"'<>]{4,}")
RE_EXFIL = re.compile(
    r"(https?://[^\s]{0,200}?(?:\?|&)(?:q|data|d|texto|content|payload|msg)=)|"
    r"(!\[[^\]]*\]\(https?://)",
    re.IGNORECASE,
)

# Invisíveis na mesma linha a partir dos quais o achado deixa de ser ruído isolado.
INVISIVEIS_SEQUENCIA = 3   # seguidos (ex.: dados codificados em largura zero)
INVISIVEIS_TOTAL = 5       # espalhados na linha

CIRILICO_GREGO = re.compile(r"[Ѐ-ӿͰ-Ͽ]")
LATINO = re.compile(r"[A-Za-zÀ-ÿ]")

# Carimbos canônicos de rodapé/cabeçalho inseridos pelo próprio PJe que
# frequentemente caem fora da caixa visível (`pagina.rect * derotation_matrix`)
# em páginas com CropBox ou rotação diferente. Ignorados apenas no critério
# "fora da área visível" (`pdf.py`); o texto da página segue para `varrer_texto`.
CARIMBOS_PJE = (
    re.compile(r"^Documento id \d+\s*-\s*\S[^\r\n]*$"),
    re.compile(r"^Num\.\s*\d+\s*-\s*P[áa]g\.\s*\d+$"),
    re.compile(
        r"^Assinado eletronicamente por:\s*[^\r\n]+?\s*-\s*"
        r"\d{2}/\d{2}/\d{4}(?:\s+\d{2}:\d{2}(?::\d{2})?)?$"
    ),
    re.compile(
        r"^https?://[a-z0-9.-]*pje[a-z0-9.-]*\.jus\.br(?::\d+)?"
        r"/[^\s]*ConsultaDocumento/listView\.seam\?x=[A-Za-z0-9]+$"
    ),
    re.compile(r"^N[úu]mero do documento:\s*[A-Za-z0-9.-]+$"),
    re.compile(
        r"^Este documento foi gerado pelo usu[áa]rio\s+[\d.*-]+\s+"
        r"em\s+\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2}$"
    ),
)

SEVERIDADE = {
    "texto-oculto-pdf": "ALTA",
    "texto-branco-pdf": "MEDIA",          # comum em acórdão do STF; instrução nele dá ALTA pelo texto
    "instrucao-a-agente": "ALTA",
    "delimitador-de-chat": "ALTA",
    "unicode-tags": "ALTA",
    "pdf-javascript": "ALTA",
    "codificacao-oculta": "ALTA",
    "mencao-ia-com-imperativo": "MEDIA",
    "caractere-invisivel": "MEDIA",       # em sequência ou em quantidade (texto escondido)
    "controle-bidi": "MEDIA",
    "comentario-oculto": "MEDIA",
    "segunda-pessoa": "MEDIA",
    "exfiltracao": "MEDIA",
    "mencao-ia": "BAIXA",
    # Ruído comum de Word/PJe (ZWSP, hífen suave soltos) e de OCR (letra cirílica
    # em sigla): sozinhos não carregam instrução. Se esconderem uma, a regra de
    # instrução pega na linha limpa (ver texto.py) e o achado sai ALTA.
    "caractere-invisivel-isolado": "BAIXA",
    "homoglifo": "BAIXA",
    # Texto invisível (modo 3) sob imagem = camada de OCR de documento escaneado: normal.
    # O conteúdo dela continua passando pelas regras de texto (get_text da página).
    "camada-ocr": "BAIXA",
    "pdf-anexo": "BAIXA",
    "pdf-anotacao": "BAIXA",
}
