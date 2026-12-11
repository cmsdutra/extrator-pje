# Plano de atualização a partir da versão do cofre

**Origem:** `~/chaos/.__lib/src/chaos/trabalho/pje/` (versão de 2026-11-21)
**Destino:** este repositório (`extrator-pje`), versão autônoma
**Criado em:** 2026-12-07

## Contexto

O extrator continuou evoluindo dentro do cofre `~/chaos`, onde virou o pacote
`chaos.trabalho.pje`. Lá ele ganhou correções e melhorias de qualidade, mas
também passou a depender de módulos do cofre (`chaos.pdf`, `chaos.nucleo`,
`chaos.trabalho.injecao`) e do fluxo de tarefas (`raw/` → `source/`).

Este plano traz para cá o que é útil fora do cofre, mantendo o repositório
**autônomo**: imports locais (`from config import ...`), execução por
`python main.py` e `python cli.py`, e nenhuma dependência de `chaos.*`.

## Fase 1 — Correções diretas ✅ concluída em 2026-12-07

Mudanças pequenas e de baixo risco, sem alterar o formato de saída.
Validada com PDF sintético (TOC rica + só-título, rodapés do PJe), índice com
BOM e `\\`, erros de entrada e duas execuções seguidas no mesmo processo.
Diferença em relação ao cofre: NUM repetido na TOC gera aviso e mantém a
primeira entrada, em vez de sobrescrever em silêncio.

| # | Mudança | Arquivos |
|---|---------|----------|
| 1.1 | **Número do processo truncado no índice.** `split("-")[0]` reduzia `1012192-07.2025.4.01.4300` a `1012192`. Usar regex do número CNJ. | `phases/phase0_index.py` |
| 1.2 | **Log que vaza entre PDFs.** Fechar o handler de arquivo ao fim de cada execução (`close_file_logging` + `try/finally`). | `logger.py`, `main.py` |
| 1.3 | **Bookmarks só-título.** Entradas como "Sentença Tipo A" deixam de ser descartadas: o título vira o tipo e o NUM é buscado no cabeçalho das páginas da entrada (`metodo="toc_titulo_simples"`). | `phases/phase1_mapping.py`, `config.py` |
| 1.4 | **Remoção de ruído na sanitização.** Linhas `Num. X - Pág. Y`, "Assinado eletronicamente por", "Número do documento", URLs do PJe/Supersapiens. | `phases/phase5_persist.py` |
| 1.5 | **Índice portável entre SOs.** `caminho_txt` sempre com `/`; leitura tolera BOM (`utf-8-sig`) e `\` de índices antigos. | `phases/phase0_index.py`, `phases/phase6_agent_api.py` |
| 1.6 | **Erros como exceções.** `executar_pipeline` lança `FileNotFoundError`/`RuntimeError` em vez de `sys.exit`; o `main()` traduz para mensagem e código 1. | `main.py` |
| 1.7 | **`cli.main(argv)`** aceita argumentos, para uso programático e testes. | `cli.py` |
| 1.8 | **`import pymupdf as fitz`.** O nome `fitz` está obsoleto e emite `FutureWarning` no PyMuPDF atual. | todos os módulos que usam PyMuPDF |

## Fase 2 — Qualidade da extração (sem dependências novas)

✅ Concluída em 2026-12-07. Validada com PDF sintético (página nativa, página
escaneada com cabeçalho nativo, foto sem texto, certidão curta sem imagem) e
com o ciclo `verificar_textos.py` → `aplicar` → nova verificação.

Diferenças em relação ao cofre:

- **Marcador em toda página** (`[--- PÁG. N ---]` nas nativas). No cofre só as
  páginas de OCR tinham marcador e a sanitização remove os rodapés
  `Num. X - Pág. N`, então a verificação não conseguia separar as páginas
  nativas (segmentação sempre aproximada). Aqui a segmentação é exata.
- **Texto nativo curto não é pendência** em `verificar_textos.py`: a triagem
  só aprova texto nativo curto em página sem imagem relevante.
- **Autochecagem da Fase 4 simplificada** (volume e legibilidade), até a
  cascata de OCR da Fase 3 deste plano. Sem detecção de manuscrito (Fase 4).
- **`arquivo_origem` no índice**, usado por `verificar_textos.py --render`
  no lugar da convenção `<tarefa>/raw/*.pdf` do cofre.

| # | Mudança | Observação |
|---|---------|------------|
| 2.1 | **Nova triagem da Fase 3:** texto útil após remover ruído, cobertura de imagem, conteúdo gráfico. Regra: texto nativo bom nunca é descartado. | Novos limiares em `config.py` |
| 2.2 | **Mesclagem por página:** nativo e OCR intercalados na ordem física, com marcador por página OCR. | Depende de 2.1 (`paginas_texto`) |
| 2.3 | **Pipeline por intervalo de páginas:** o `main.py` percorre o PDF aberto uma vez, em vez de gerar sub-documentos. | `phase2_segment.py` deixa de ser usado |
| 2.4 | **Autochecagem:** `ocr_autocheck.json`, `ocr_raw/<num>.txt` e PNGs de páginas pendentes em `vision_pending/`; referência no `index.json`. | |
| 2.5 | **`verificar_textos.py`:** verificação linguística por página dos `.txt` gerados, com subcomando `aplicar` para reinserir transcrições. | Ajustar imports |

## Fase 3 — OCR robusto (versão enxuta do `chaos.pdf`)

✅ Concluída em 2026-12-07. Pacote local `ocr/` (`tesseract`, `qualidade`,
`orientacao`, `motor`), sem `cache` nem `chaos.nucleo`. Validada com página
escaneada, página girada 90° (OSD → 270°), foto sem texto, documento sem
cabeçalho no texto nativo (varredura OCR + OCR forçado) e máquina sem
Tesseract (páginas pendentes com PNG, sem quebrar).

Diferenças em relação ao cofre:

- **Avaliação do OCR sobre o texto útil** (`limpar=remover_ruido_pje`) e
  **desistência por pouco texto útil** (`MIN_ALFANUM_DESISTENCIA = 15`). No
  cofre, uma foto com o cabeçalho/rodapé do PJe impresso tinha confiança alta
  (o Tesseract lê o cabeçalho com nitidez) e nunca desistia: 27 tentativas,
  ~29 s por página. Aqui: 3 tentativas, ~8 s. Vale levar ao cofre.
- Filtro de ruído do PJe movido para `utils/ruido_pje.py` (Fases 3 e 4).
- `timeout` repassado da config a cada execução do Tesseract.
- `requirements.txt` criado (PyMuPDF, Pillow); `jsonschema`, `pdf2image`,
  `pytesseract` e `poppler-utils` saíram dos requisitos (nenhum era mais usado).

| # | Mudança | Observação |
|---|---------|------------|
| 3.1 | **Cascata de OCR:** DPI × pré-processamento × `psm`, com avaliação por volume, legibilidade e confiança média do Tesseract. | Trazer `tesseract`, `qualidade`, `orientacao`, `ocr` para `ocr/` local, sem `cache` nem `chaos.nucleo` |
| 3.2 | **Correção de orientação** (OSD do Tesseract) para páginas escaneadas de lado. | Requer `tesseract-ocr-osd` |
| 3.3 | **Remover `pdf2image`/`poppler`:** renderização passa a ser pelo PyMuPDF. | Atualizar README |
| 3.4 | **Fonte com encoding corrompido:** varredura de cabeçalho por OCR na Fase 1 e `forcar_ocr` na Fase 3. | Depende de 3.1 |

## Fase 4 — Opcionais

Testes e pasta de saída ✅ concluídos em 2026-12-07.

- ✅ **Testes automatizados** (`tests/test_pipeline.py`, `unittest`, sem
  dependência nova): adaptados de `tests/test_pje.py` do cofre, sem os testes
  de consolidação, injeção e repasse pelo `cli.py` do cofre. Acrescentados:
  bookmark só-título, marcador por página, desistência cedo do OCR na foto,
  pendência única em `verificar_textos.py` e colisão da pasta de saída. Os
  testes do pipeline são pulados quando não há Tesseract com `por` e `osd`.
- ✅ **Pasta de saída colidindo no mesmo segundo** (problema também do cofre):
  `_criar_output_dir` acrescenta `_2`, `_3`, ... quando a pasta já existe; o
  log fica dentro da pasta e deixa de colidir junto.
- **Detecção de manuscrito** (`utils/detectar_manuscrito.py`), não feita:
  roteia páginas manuscritas para leitura por visão. Acrescenta
  `opencv-python` e `numpy`, e o próprio cofre registra que o detector é
  enviesado para cima em impresso nítido. Hoje a página manuscrita que o OCR
  não aprova já vira pendência com PNG em `vision_pending/`.

## Fora do escopo

Específico do fluxo do cofre, não será trazido:

- `comandos.py` (registro no `cli.py` do cofre)
- `consolidar.py` (layout `raw/` → `source/` das tarefas)
- varredura de prompt injection (`chaos.trabalho.injecao`). Feita depois, como
  pacote local `injecao/`, na Fase 0 de `docs/plano-interface.md`
- cache de OCR em `.__tmp/` (`chaos.pdf.cache`)

## Validação de cada fase

1. Rodar o pipeline num PDF sintético com TOC rica e TOC só-título.
2. Conferir `index.json` (número CNJ completo, caminhos com `/`).
3. Conferir `cli.py listar/obter` sobre o índice gerado.
4. Para as fases 2 e 3: PDF com página escaneada e página girada.
