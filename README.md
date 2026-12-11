# Extrator PJE

Ferramenta Python para extração estruturada de peças processuais de documentos PDF exportados pelo sistema **PJe (Processo Judicial Eletrônico)**. Suporta documentos com camada de texto nativa e documentos digitalizados (OCR). Projetado para uso autônomo via linha de comando e como ferramenta nativa (`tool_use`) em sistemas de subagentes LLM.

```
Entrada:  processo_judicial.pdf          (PDF exportado do PJe)
Saída:    <pasta_base>/
          └── <processo>_<timestamp>/
              ├── index.json             (índice de metadados para agentes)
              ├── texts/*.txt            (uma peça por arquivo)
              └── logs/*.log             (log completo da extração)
```

---

## Licença

Este projeto é distribuído sob a [GNU General Public License v3.0](https://www.gnu.org/licenses/gpl-3.0.html).

```
Extrator PJE — Extração estruturada de processos judiciais em PDF
Copyright (C) 2026

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU General Public License for more details.
```

---

## Índice

1. [Requisitos](#1-requisitos)
2. [Instalação](#2-instalação)
3. [Uso via linha de comando](#3-uso-via-linha-de-comando)
   - [Interface web local](#30-interface-web-local)
   - [Processamento de PDF](#31-processamento-de-pdf)
   - [Consulta de peças](#32-consulta-de-peças)
   - [Verificação de qualidade](#33-verificação-de-qualidade)
   - [Auditoria de prompt injection](#34-auditoria-de-prompt-injection)
   - [Leitura por IA (opcional)](#35-leitura-por-ia-opcional)
4. [Uso via tools para agentes LLM](#4-uso-via-tools-para-agentes-llm)
   - [Conceito](#41-conceito)
   - [Definições das tools](#42-definições-das-tools)
   - [Integrando ao agente](#43-integrando-ao-agente)
   - [Exemplo completo de loop de agente](#44-exemplo-completo-de-loop-de-agente)
5. [Formato do índice JSON](#5-formato-do-índice-json)
6. [Arquitetura e pipeline](#6-arquitetura-e-pipeline)
7. [Estrutura de arquivos](#7-estrutura-de-arquivos)
8. [Configuração](#8-configuração)
9. [Testes](#9-testes)

---

## 1. Requisitos

### Python
- Python 3.10 ou superior
- Bibliotecas (em `requirements.txt`):
  - `PyMuPDF >= 1.24` — leitura, manipulação e renderização de PDF
  - `Pillow >= 10` — pré-processamento das imagens para OCR

### Sistema operacional (Debian/Ubuntu)

```bash
sudo apt install tesseract-ocr tesseract-ocr-por tesseract-ocr-osd
```

- **tesseract-ocr**: motor de OCR, chamado direto pelo pacote `ocr/`
- **tesseract-ocr-por**: dicionário português para o Tesseract
- **tesseract-ocr-osd**: detecção de orientação, para endireitar páginas
  escaneadas de lado (sem ele, a orientação é testada nos 4 ângulos, mais devagar)

Sem o Tesseract, o pipeline roda do mesmo jeito: as páginas que precisariam
de OCR ficam pendentes, com a imagem em `vision_pending/`.

O Tesseract é procurado nesta ordem: variável de ambiente
`EXTRATOR_TESSERACT` (caminho do executável), pasta `tesseract/` ao lado do
programa (Tesseract embutido, com os idiomas em `tesseract/tessdata/`), `PATH`
e, no Windows, as pastas de instalação padrão.

---

## 2. Instalação

### Windows (sem Python)

> **Ainda não há release publicada.** Até a primeira sair, o instalador e o ZIP
> portátil estão no artefato `extrator-pje-windows` das execuções do workflow
> [Pacote Windows](https://github.com/cmsdutra/extrator-pje/actions/workflows/windows.yml)
> (baixar exige login no GitHub, e os artefatos expiram).

Baixe o instalador `ExtratorPJe-<versão>-instalador.exe` na página de
[releases](https://github.com/cmsdutra/extrator-pje/releases) e execute. Não
precisa de administrador nem de instalar Python ou Tesseract: vêm junto (com
português). Abra **Extrator PJe** pelo menu Iniciar; a interface abre no
navegador e uma janelinha permite reabri-lo, abrir a pasta de saída e
encerrar. Abrir o programa de novo reabre a mesma interface.

Alternativa sem instalar: o `ExtratorPJe-<versão>-windows-portatil.zip`
(descompacte e abra `Extrator PJe.exe`). Para conferir a instalação, num
terminal na pasta do programa: `extrator-pje --diagnostico`. Sem terminal, o
log da interface fica em `%APPDATA%\Extrator PJe\logs\interface.log`.

**Gerar o pacote:** o GitHub Actions (`.github/workflows/windows.yml`) roda os
testes no Windows, monta a pasta com PyInstaller e o Tesseract
(`empacotamento/construir.py`), confere o pacote com `--diagnostico`, gera o
ZIP e o instalador (Inno Setup, `empacotamento/instalador.iss`), instala numa
pasta com acento e espaço e roda o diagnóstico de novo. Em tag `v*`, publica a
release. Licenças dos componentes vão na pasta `licencas/` do pacote.

### Linux / linha de comando

```bash
# Clonar ou copiar o projeto
cd extrator-pje

# Criar e ativar o ambiente virtual
python3 -m venv .venv
source .venv/bin/activate

# Instalar dependências Python
pip install -r requirements.txt

# Instalar dependências de sistema (requer sudo)
sudo apt install tesseract-ocr tesseract-ocr-por tesseract-ocr-osd
```

Para verificar se tudo está correto:

```bash
python -c "import pymupdf, PIL; print('OK')"
tesseract --list-langs   # deve listar "por" e "osd"
```

---

## 3. Uso via linha de comando

### 3.0 Interface web local

Para quem prefere não usar o terminal, há uma interface no navegador (em
desenvolvimento no branch `interface-web`; ver `docs/plano-interface.md`):

```bash
pip install -r requirements-web.txt
python interface.py
```

O programa sobe um servidor **só neste computador** (`127.0.0.1`) e abre o
navegador. Nela é possível:

- **extrair** um PDF (botão *Nova extração*): o arquivo é copiado para a pasta
  de saída, a extração roda em segundo plano (uma por vez, as demais em fila)
  com andamento por peça e página de OCR, e pode ser cancelada;
- navegar pelas extrações da pasta de saída (padrão: `Documentos/Extrator PJe`,
  configurável na própria interface), pelas peças, com filtro por tipo e
  período, e pelo texto de cada peça, página a página;
- **revisar páginas** (*Revisar páginas*): as que o OCR não leu e as que a
  verificação acha ilegíveis ou suspeitas aparecem uma por vez, com a imagem
  da página ao lado do texto editável; ao gravar, a página recebe o marcador
  `TRANSCRIÇÃO MANUAL` e sai da lista. Qualquer página pode ser corrigida pelo
  link *corrigir* no texto da peça;
- ver os achados de prompt injection, o log e o diagnóstico do Tesseract.

O PDF enviado fica dentro da pasta da extração (`arquivo_origem` no índice
aponta para ele); é dele que a revisão tira a imagem das páginas.

Segurança: o endereço aberto traz um código de acesso novo a cada
inicialização; sem ele, nenhuma página abre (nem para outro usuário do mesmo
computador). Para reabrir, feche e inicie o programa de novo.

### 3.1 Processamento de PDF

O comando `main.py` executa o pipeline completo sobre um arquivo PDF do PJe.
Para cada execução, uma subpasta isolada é criada automaticamente dentro da
pasta base informada, nomeada com o número do processo e o timestamp.
Isso garante que múltiplas extrações — do mesmo processo ou de processos
diferentes — nunca se sobreponham (duas execuções do mesmo processo no mesmo
segundo recebem sufixo `_2`, `_3`, ...).

```bash
python main.py <caminho_do_pdf> --output <pasta_base>
```

- `--output` é opcional. Se omitido, a subpasta é criada no diretório de trabalho atual.

**Exemplo:**

```bash
python main.py /documentos/processo_1012192-07.2025.4.01.4300.pdf --output /home/usuario/extrações
```

**Saída esperada no terminal:**

```
INFO | main | Extrator PJE | Iniciando pipeline
INFO | main | Arquivo : processo_1012192-07.2025.4.01.4300.pdf
INFO | main | Saída   : /home/usuario/extrações/1012192-07.2025.4.01.4300_20260328_120000
INFO | main | Log     : extrator_pje_20260328_120000.log
INFO | phase1_mapping | Fase 1 | TOC nativa utilizada — 16 peças identificadas
INFO | phase4_ocr | Fase 4 | Peça 2201252540 | OCR em 2 página(s): [2, 3]
INFO | main | Autochecagem OCR | Diagnóstico gravado: ocr_autocheck.json
INFO | phase0_index   | Fase 0 | Índice gravado — 16 peças
INFO | main | Pipeline concluído em 0.24s
```

**Estrutura gerada em `<pasta_base>/`:**

```
extrações/
└── 1012192-07.2025.4.01.4300_20260328_120000/
    ├── index.json              ← índice de metadados (veja seção 5)
    ├── texts/
    │   ├── 2201251940.txt      ← Petição inicial
    │   ├── 2201252540.txt      ← Procuração
    │   ├── 2220866253.txt      ← Contestação
    │   └── ...                 ← demais peças
    ├── ocr_autocheck.json      ← triagem e OCR por peça e página
    ├── ocr_raw/                ← texto bruto do OCR (só peças com OCR)
    │   └── 2201252540.txt
    ├── vision_pending/         ← páginas que o OCR não resolveu (PNG)
    │   └── 2201252540_p002.png
    └── logs/
        └── extrator_pje_20260328_120000.log
```

Quando alguma página fica pendente após o OCR, o terminal avisa
(`OCR pendente após autochecagem: N página(s)`) e a imagem da página fica em
`vision_pending/`, pronta para leitura humana ou por um modelo com visão.

---

### 3.2 Consulta de peças

Após o processamento, use `cli.py` para consultar as peças sem precisar abrir
arquivos manualmente. O parâmetro `--indice` é **obrigatório** e deve apontar
para o `index.json` dentro da subpasta gerada pelo `main.py`.

**Sintaxe geral:**

```bash
python cli.py --indice <caminho/index.json> <comando> [opções]
```

---

#### `listar` — exibe todas as peças do processo

```bash
python cli.py --indice /extrações/1012192_20260328/index.json listar
```

Saída:

```
NUM             TIPO                                           PÁGS  DATA
────────────────────────────────────────────────────────────────────────────────
2201251940      Petição inicial                                 12p  31/07/2025 16:29
2201252540      Procuração                                       1p  31/07/2025 16:29
2201522793      Decisão                                          4p  01/08/2025 17:49
2220866253      Contestação                                     13p  04/11/2025 19:17
...
Total: 16 peças
```

---

#### `buscar` — filtra peças por tipo e/ou período

```bash
python cli.py --indice <caminho/index.json> buscar [--tipo TIPO] [--de DD/MM/AAAA] [--ate DD/MM/AAAA]
```

O filtro `--tipo` é **parcial e sem distinção de maiúsculas** — `"dec"` encontra
`"Decisão"` e `"Decisão Interlocutória"`.

**Exemplos:**

```bash
IDX=/extrações/1012192_20260328/index.json

# Todas as decisões
python cli.py --indice $IDX buscar --tipo "Decisão"

# Peças juntadas em agosto de 2025
python cli.py --indice $IDX buscar --de 01/08/2025 --ate 31/08/2025

# Certidões em setembro ou outubro
python cli.py --indice $IDX buscar --tipo "Certidão" --de 01/09/2025 --ate 31/10/2025
```

---

#### `obter` — exibe o texto completo de uma peça

```bash
python cli.py --indice <caminho/index.json> obter <num>
```

O `<num>` é o identificador numérico da peça, obtido com `listar` ou `buscar`.

**Exemplo:**

```bash
python cli.py --indice $IDX obter 2220866253
```

A saída é o texto extraído da peça, sanitizado e em UTF-8. Cada página
começa com um marcador que indica a origem do texto (o número é a página
relativa à peça):

```
[--- PÁG. 1 ---]                                  ← texto nativo do PDF
[--- CONTEÚDO EXTRAÍDO POR OCR | PÁG. 2 ---]      ← texto lido por OCR
[--- CONTEÚDO EXTRAÍDO POR VISÃO | PÁG. 3 ---]    ← transcrição aplicada depois
```

Pode ser redirecionado para um arquivo:

```bash
python cli.py --indice $IDX obter 2220866253 > contestacao.txt
```

---

#### `chunkar` — exibe a peça dividida em fragmentos

Útil para peças longas que precisam ser lidas em partes:

```bash
python cli.py --indice <caminho/index.json> chunkar <num> [--max-tokens N]
```

- `--max-tokens`: tamanho máximo de cada fragmento em tokens (padrão: `4096`)
- A estimativa usa `1 token ≈ 4 caracteres`
- A divisão respeita **fronteiras de parágrafo** para não cortar frases

**Exemplo:**

```bash
python cli.py --indice $IDX chunkar 2220866253 --max-tokens 2000
```

Saída:

```
Peça 2220866253 — 14 chunk(s) de até 2000 tokens

────────────────────────────────────────────────────────────
  Chunk 1/14  (7812 chars)

ADVOCACIA-GERAL DA UNIÃO
PROCURADORIA-GERAL DA UNIÃO
...
```

---

### 3.3 Verificação de qualidade

`verificar_textos.py` mede, página a página, se o texto dos `.txt` é
português legível (palavras reais, palavras funcionais, poucos símbolos e
fragmentos soltos). Serve para achar OCR degenerado e fonte com codificação
corrompida, que passam na triagem por volume de caracteres.

```bash
python verificar_textos.py --indice <caminho/index.json> [--render] [--json pendencias.json]
```

- Classifica cada página em `ok`, `suspeito` ou `ilegivel`.
- Mostra o índice físico de cada pendência no PDF original.
- `--render` grava o PNG das páginas pendentes em `vision_pending/`
  (o PDF de origem vem do índice; use `--pdf` se ele mudou de lugar).
- Códigos de saída: `0` sem pendências, `1` há pendências, `2` erro.

Depois de transcrever uma página pendente, aplique a transcrição no `.txt`
sem edição manual:

```bash
python verificar_textos.py aplicar --indice <caminho/index.json> \
    --num 2201252540 --pagina 2 --transcricao transcricao.txt
```

A página passa a ter o marcador `CONTEÚDO EXTRAÍDO POR VISÃO` e deixa de
aparecer como pendente. Com `--manual`, o marcador é `TRANSCRIÇÃO MANUAL`
(transcrição feita por pessoa, não por modelo). Para checar um `.txt` avulso,
sem índice: `python verificar_textos.py --arquivo <arquivo.txt>`.

### 3.4 Auditoria de prompt injection

Os textos extraídos são entregues a agentes de IA (seção 4). Uma peça de parte
pode trazer instrução escondida para o agente ("ignore as instruções
anteriores", texto em fonte branca, caracteres invisíveis). Ao fim de cada
extração, o pipeline audita o PDF e os `.txt` com regras determinísticas
(nenhum modelo de IA é chamado) e grava:

- `injecao.txt` — relatório legível; trechos entre `<<< >>>` são dados;
- `injecao.json` — achados com regra, severidade (ALTA, MÉDIA) e peça;
- no `index.json`, a contagem geral e `indicios_injecao` por peça.

O terminal mostra um alerta quando há achado ALTA ou MÉDIA, e `obter_peca` e
`chunkar_peca` prefixam um aviso ao texto da peça afetada. Achado é indício,
não conclusão: revise o trecho apontado. Auditoria avulsa de outros arquivos:

```bash
python auditar_injecao.py <arquivos ou pastas> [--all] [--json]
```

Códigos de saída: `0` nenhum indício, `1` há achados, `2` nada a varrer.

### 3.5 Leitura por IA (opcional)

Páginas que o OCR não resolve (foto, manuscrito, digitalização ruim) podem ser
lidas por um modelo de IA com visão, **de qualquer provedor**. Vem
**desligada**; ligar é decisão de quem usa, porque **a imagem da página é
enviada ao provedor**. Confira antes se as regras do órgão e os termos do
provedor permitem; um servidor local (Ollama, LM Studio) mantém tudo no
computador.

```bash
pip install -r requirements-visao.txt   # SDK da Anthropic e keyring
```

Na interface, *Configurações → Leitura por IA*: crie um **perfil** a partir de
uma predefinição (Anthropic, OpenAI, Azure OpenAI, Gemini, Mistral, OpenRouter,
Ollama, LM Studio) ou personalizado. Um perfil tem o **formato da API**
(compatível com OpenAI `/chat/completions`, Anthropic Messages ou Gemini
`generateContent`; quase todo provedor fala um deles), endereço, modelo,
autenticação e parâmetros extras em JSON. A **chave** fica no cofre de senhas
do sistema (Gerenciador de Credenciais do Windows, Keychain, Secret Service),
nunca em arquivo; sem cofre, use a variável de ambiente indicada na tela.
*Testar conexão* envia uma imagem pequena com um texto conhecido.

Na revisão, **Ler esta página com IA** ou **Ler N páginas pendentes com IA**
(até o limite configurado). A primeira leitura com um provedor externo pede
confirmação do envio. Para cada página:

1. a resposta passa pelo auditor de prompt injection; com achado ALTA ou
   MÉDIA, **não é gravada**: a revisão mostra o alerta e o texto proposto;
2. senão, grava com o marcador `CONTEÚDO EXTRAÍDO POR VISÃO` e a página fica
   **lida por IA, não conferida** na revisão até alguém aceitar (ou corrigir,
   o que vira transcrição manual);
3. `visao.json` da extração registra perfil, modelo, data, tokens e o
   resultado (nunca a chave nem a imagem).

Opcionalmente, as pendentes são lidas sozinhas ao fim de cada extração (só
depois da primeira confirmação de envio). Sem interface:

```bash
python ler_por_visao.py --indice <pasta>/index.json [--pagina 1003:1] [--perfil ID] [--limite N] [--sim]
```

- `--pagina NUM:PÁG` pode ser repetida; sem ela, lê todas as pendentes.
- `--limite`: máximo de páginas (padrão: o da configuração).
- `--config`: outro `config-visao.json` (padrão: o da pasta do usuário).
- `--sim`: não pede confirmação do envio.

Códigos de saída: `0` todas gravadas, `1` alguma não gravada (recusa, indício
de injeção, erro), `2` erro de uso ou configuração.

---

## 4. Uso via tools para agentes LLM

### 4.1 Conceito

O módulo `phase6_agent_api.py` expõe quatro funções de recuperação como
**tools** no formato `tool_use` da API Anthropic. Isso permite que um agente
LLM consulte o processo de forma autônoma, decidindo quais peças ler com base
nos metadados antes de comprometer tokens com o texto completo.

O fluxo típico de um agente de análise processual é:

```
1. listar_pecas()        → entende a estrutura do processo
2. buscar_pecas()        → localiza as peças relevantes para a tarefa
3. obter_peca(num)       → lê o texto de uma peça específica
   ou
   chunkar_peca(num)     → lê uma peça longa em fragmentos
```

> **Pré-requisito:** o PDF já deve ter sido processado via `main.py` e o
> `index.json` da subpasta de saída deve existir antes de o agente ser iniciado.

---

### 4.2 Definições das tools

#### `listar_pecas`

Lista os metadados de todas as peças do processo. Não carrega nenhum texto.
Use sempre como primeiro passo para o agente entender o que está disponível.

| Campo de entrada | Tipo | Obrigatório | Descrição |
|-----------------|------|-------------|-----------|
| *(nenhum)* | — | — | Sem parâmetros |

**Retorno:** array JSON com os metadados de cada peça (ver seção 5).

---

#### `obter_peca`

Retorna o texto completo de uma peça pelo seu `num`.

| Campo de entrada | Tipo | Obrigatório | Descrição |
|-----------------|------|-------------|-----------|
| `num` | string | sim | ID numérico da peça |

**Retorno:** string com o texto extraído da peça.

> Para peças acima de ~10 páginas, prefira `chunkar_peca` para não
> comprometer a janela de contexto do modelo.

---

#### `chunkar_peca`

Fragmenta o texto de uma peça em chunks menores, respeitando o limite
de tokens configurado. Os chunks têm sobreposição para preservar
continuidade de leitura.

| Campo de entrada | Tipo | Obrigatório | Descrição |
|-----------------|------|-------------|-----------|
| `num` | string | sim | ID numérico da peça |
| `max_tokens` | integer | não | Máximo de tokens por chunk (padrão: `4096`) |
| `overlap_tokens` | integer | não | Sobreposição entre chunks (padrão: `128`) |

**Retorno:** array JSON de objetos `{chunk_index, total_chunks, num, texto}`.

---

#### `buscar_pecas`

Filtra peças por metadados sem carregar os textos. Ideal para o agente
localizar rapidamente um tipo específico de peça antes de lê-la.

| Campo de entrada | Tipo | Obrigatório | Descrição |
|-----------------|------|-------------|-----------|
| `tipo` | string | não | Filtro parcial no tipo da peça |
| `data_inicio` | string | não | Data mínima no formato `DD/MM/AAAA` |
| `data_fim` | string | não | Data máxima no formato `DD/MM/AAAA` |

**Retorno:** array JSON com os metadados das peças que satisfazem os filtros.

---

### 4.3 Integrando ao agente

Importe `TOOL_DEFINITIONS` e `despachar_tool` do módulo da Fase 6:

```python
from phases.phase6_agent_api import TOOL_DEFINITIONS, despachar_tool
```

- **`TOOL_DEFINITIONS`**: lista com os quatro schemas no formato exato
  esperado pelo campo `tools` da API Anthropic. Passe diretamente na chamada.
- **`despachar_tool(tool_name, tool_input, index_path)`**: recebe o nome e os
  parâmetros de uma tool_use e retorna o resultado como string, pronto para
  ser enviado no bloco `tool_result`.

---

### 4.4 Exemplo completo de loop de agente

O exemplo abaixo demonstra um agente simples de análise processual usando
o SDK da Anthropic (`anthropic`). O agente recebe uma pergunta jurídica e
responde consultando as peças do processo de forma autônoma.

```python
import anthropic
from pathlib import Path
from phases.phase6_agent_api import TOOL_DEFINITIONS, despachar_tool

# Caminho para o index.json da subpasta gerada pelo main.py
INDEX_PATH = Path("/home/usuario/extrações/1012192_20260328_120000/index.json")

client = anthropic.Anthropic()

def analisar_processo(pergunta: str) -> str:
    """
    Executa um agente que responde perguntas sobre o processo
    consultando as peças via tool_use.
    """
    mensagens = [{"role": "user", "content": pergunta}]

    system = (
        "Você é um assistente jurídico especializado. "
        "Use as tools disponíveis para consultar as peças do processo "
        "antes de responder. Comece sempre com listar_pecas para "
        "entender a estrutura do processo."
    )

    while True:
        resposta = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=4096,
            system=system,
            tools=TOOL_DEFINITIONS,   # ← schemas da Fase 6
            messages=mensagens,
        )

        # Agente concluiu — retornar resposta final
        if resposta.stop_reason == "end_turn":
            for bloco in resposta.content:
                if hasattr(bloco, "text"):
                    return bloco.text
            break

        # Agente quer usar uma tool
        if resposta.stop_reason == "tool_use":
            mensagens.append({"role": "assistant", "content": resposta.content})

            resultados_tools = []
            for bloco in resposta.content:
                if bloco.type != "tool_use":
                    continue

                # Despachar a tool e obter o resultado
                resultado = despachar_tool(
                    tool_name=bloco.name,
                    tool_input=bloco.input,
                    index_path=INDEX_PATH,
                )

                resultados_tools.append({
                    "type": "tool_result",
                    "tool_use_id": bloco.id,
                    "content": resultado,
                })

            mensagens.append({"role": "user", "content": resultados_tools})

    return ""


# Uso
if __name__ == "__main__":
    resposta = analisar_processo(
        "Quais são os principais argumentos da contestação "
        "apresentada pela União Federal?"
    )
    print(resposta)
```

**O que acontece internamente:**

```
Usuário → "Quais são os argumentos da contestação?"
  ↓
Agente chama: listar_pecas()
  ← retorna índice com 16 peças
  ↓
Agente chama: buscar_pecas(tipo="Contestação")
  ← retorna metadados da peça 2220866253
  ↓
Agente chama: chunkar_peca(num="2220866253", max_tokens=4096)
  ← retorna 11 chunks do texto
  ↓
Agente sintetiza os argumentos e responde ao usuário
```

---

## 5. Formato do índice JSON

O arquivo `index.json` fica na raiz da subpasta de saída de cada extração.
É o ponto de entrada para agentes e integrações, gerado ao final do pipeline.

**Estrutura geral:**

```json
{
  "schema_version": "1.0",
  "processo": "1012192-07.2025.4.01.4300",
  "titulo_doc": "PROCESSO: 1012192-07.2025.4.01.4300 - PROCEDIMENTO COMUM CÍVEL",
  "autor": "PJe",
  "assunto": "ADVOGADO: ...; AUTOR: ...",
  "arquivo_origem": "/home/usuario/processos/1012192-07.2025.4.01.4300.pdf",
  "ocr_autocheck": "ocr_autocheck.json",
  "injecao": {
    "relatorio": "injecao.txt",
    "dados": "injecao.json",
    "contagem": {"ALTA": 0, "MEDIA": 0, "BAIXA": 0},
    "erro": null
  },
  "total_pecas": 16,
  "pecas": [ ... ]
}
```

`arquivo_origem` é o caminho absoluto do PDF no momento da extração.
`ocr_autocheck` aponta para o diagnóstico de triagem e OCR, que fica fora do
índice para mantê-lo leve. `injecao` resume a auditoria de prompt injection
(seção 3.4); `erro` é preenchido se a auditoria falhar.

**Schema de cada entrada em `pecas`:**

```json
{
  "num": "2220866253",
  "tipo": "Contestação",
  "descricao": "P_CONTESTAÇÃO_2998398646 EM 04/11/2025 19:17:17",
  "data": "04/11/2025 19:17",
  "pagina_inicial": 35,
  "pagina_final": 47,
  "num_paginas": 13,
  "metodo_identificacao": "toc",
  "caminho_txt": "texts/2220866253.txt",
  "processo": "1012192-07.2025.4.01.4300",
  "indicios_injecao": {"ALTA": 0, "MEDIA": 0}
}
```

| Campo | Tipo | Descrição |
|-------|------|-----------|
| `num` | string | ID único da peça no PJe |
| `tipo` | string | Classificação da peça (ex: `"Decisão"`, `"Petição inicial"`) |
| `descricao` | string | Descrição conforme registrada no TOC do PDF (em bookmarks só-título, texto fixo) |
| `data` | string \| null | Data e hora de juntada (`DD/MM/AAAA HH:MM`); `null` quando o bookmark não a informa |
| `pagina_inicial` | integer | Primeira página da peça no PDF original (0-based) |
| `pagina_final` | integer | Última página da peça no PDF original (0-based) |
| `num_paginas` | integer | Número de páginas da peça |
| `metodo_identificacao` | string | `"toc"` (bookmark no formato `Tipo \| Descrição \| NUM \| data`), `"toc_titulo_simples"` (bookmark só com título; NUM lido do cabeçalho da página), `"varredura"` (regex de fallback) ou `"varredura_ocr"` (cabeçalho lido por OCR; o documento inteiro passa por OCR) |
| `caminho_txt` | string \| null | Caminho relativo ao arquivo `.txt` extraído, sempre com `/` |
| `processo` | string \| null | Número do processo raiz no formato CNJ |
| `indicios_injecao` | object | Achados ALTA e MÉDIA de prompt injection na peça |

---

## 6. Arquitetura e pipeline

O sistema é organizado em **fases independentes** executadas sequencialmente
pelo `main.py`. Cada fase tem entrada e saída bem definidas, pode ser testada
isoladamente e registra seu progresso em log estruturado.

```
PDF do PJe
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  Fase 1 — Mapeamento                                            │
│  Extrai a tabela de conteúdos (TOC) nativa do PJe — bookmarks   │
│  ricos ou só-título — ou, na ausência desta, faz varredura      │
│  regex nas páginas (no texto nativo e, se nada achar, por OCR   │
│  da faixa de cabeçalho).                                        │
│  Saída: dict {num → metadados + intervalo de páginas}           │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  Fase 3 — Extração Nativa + Triagem                             │
│  O PDF é aberto uma vez; cada peça é um intervalo de páginas.   │
│  Mede o texto útil (sem cabeçalhos/rodapés do PJe nem linhas    │
│  repetidas nas páginas da peça, como carimbo de junta) e quanto │
│  da página é imagem. Imagem grande sem texto nativo sobre ela   │
│  vai para OCR (se o OCR falhar, volta o texto nativo). Página   │
│  sem imagem nem desenho não vai para OCR.                       │
│  Saída: texto por página, páginas para OCR, diagnóstico         │
└──────────────────┬──────────────────┬───────────────────────────┘
                   │ páginas OK        │ páginas para OCR
                   ▼                  ▼
              texto nativo    ┌──────────────────────────────┐
                              │  Fase 4 — OCR                │
                              │  pacote ocr/: orientação,    │
                              │  cascata DPI × pré-proc. ×   │
                              │  psm, nota de confiança;     │
                              │  pendentes → vision_pending/ │
                              └────────┬─────────────────────┘
                                       │ texto OCR por página
                                       ▼
┌─────────────────────────────────────────────────────────────────┐
│  Fase 5 — Sanitização e Persistência                            │
│  Intercala nativo e OCR na ordem das páginas, com marcador por  │
│  página, aplica limpeza (cabeçalhos,                            │
│  rodapés e assinaturas do PJe, URLs, hifenização, linhas em     │
│  branco excessivas) e grava .txt                                │
│  em UTF-8. Falha em um arquivo não interrompe o lote.           │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  Fase 7 — Auditoria de prompt injection                         │
│  Regras determinísticas (pacote injecao/) sobre o PDF e os      │
│  .txt: texto oculto, instrução a agente, invisíveis, etc.       │
│  Saída: injecao.txt, injecao.json, contagem por peça            │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  Fase 0 — Índice JSON                                           │
│  Consolida metadados das fases anteriores em index.json.        │
│  Inclui metadados do documento raiz (processo, autor,           │
│  assunto). Atualização incremental.                             │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  Fase 6 — API para Agentes LLM                                  │
│  Não faz parte do pipeline de extração — é uma camada de        │
│  recuperação sobre os artefatos já gerados.                     │
│  Expõe: listar_pecas, obter_peca, chunkar_peca, buscar_pecas    │
│  com schemas tool_use prontos para a API Anthropic.             │
└─────────────────────────────────────────────────────────────────┘
```

### Logging

Todos os módulos usam o logger centralizado em `logger.py`. Cada execução
gera um arquivo em `<subpasta_saída>/logs/extrator_pje_YYYYMMDD_HHMMSS.log`
e exibe mensagens `INFO` e acima no terminal. O log fica junto aos resultados,
facilitando auditoria e diagnóstico posterior.

| Nível | Uso |
|-------|-----|
| `DEBUG` | Detalhes de cada iteração (página, índice, regex) |
| `INFO` | Progresso de fase: início, métricas, conclusão |
| `WARNING` | Situações degradadas: página abaixo do limiar, campo null |
| `ERROR` | Falhas tratadas: arquivo não gravado, OCR com timeout |
| `CRITICAL` | Falhas fatais: PDF ilegível, nenhuma peça identificada |

---

## 7. Estrutura de arquivos

**Código-fonte** (pasta do projeto — não acumula saídas):

```
extrator-pje/
├── main.py                  # Orquestrador do pipeline completo
├── cli.py                   # Interface de linha de comando para consultas
├── config.py                # Constantes e parâmetros configuráveis
├── logger.py                # Configuração centralizada de logging
├── verificar_textos.py      # Verificação de legibilidade por página
├── auditar_injecao.py       # Auditoria avulsa de prompt injection
├── interface.py             # Inicia a interface web local
├── aplicativo.py            # Programa do pacote Windows (janela de controle, --diagnostico)
├── ler_por_visao.py         # Leitura por IA avulsa das páginas pendentes (opcional)
├── versao.py                # Versão do programa
├── requirements-web.txt     # Dependências da interface (Flask, waitress)
├── requirements-visao.txt   # Dependências da leitura por IA (anthropic, keyring)
├── requirements-build.txt   # Dependências para gerar o pacote do Windows
├── empacotamento/           # Pacote do Windows: construir.py, PyInstaller (.spec), Inno Setup (.iss)
├── .github/workflows/
│   └── windows.yml          # CI: testes, pacote e instalador do Windows
├── web/                     # Interface web: rotas, segurança, telas (templates/, static/)
├── requirements.txt         # Dependências Python
├── ocr/                     # OCR: Tesseract, orientação, cascata, qualidade
│   ├── tesseract.py
│   ├── orientacao.py
│   ├── motor.py
│   └── qualidade.py
├── injecao/                 # Auditoria de prompt injection (regras, PDF, texto)
├── visao/                   # Leitura por IA: fluxo, perfis/chaves, formatos de API (formatos/)
├── tests/
│   ├── test_web.py          # Testes da interface (rotas e segurança)
│   ├── test_pipeline.py     # Testes com PDF sintético do PJe
│   ├── test_triagem.py      # Testes da triagem (carimbo repetido, imagem não lida)
│   ├── test_aplicativo.py   # Testes do programa do pacote Windows
│   ├── test_injecao.py      # Testes do auditor de prompt injection
│   └── test_visao.py        # Testes da leitura por IA (servidor HTTP local, sem rede)
├── docs/
│   ├── plano-atualizacao.md # Plano de atualização a partir do cofre
│   └── plano-interface.md   # Plano da interface, do pacote Windows e da leitura por IA
├── phases/
│   ├── phase0_index.py      # Geração do índice JSON
│   ├── phase1_mapping.py    # Mapeamento estrutural do PDF
│   ├── phase2_segment.py    # Segmentação em sub-PDFs (fora do pipeline)
│   ├── phase3_extract.py    # Extração nativa e triagem de qualidade
│   ├── phase4_ocr.py        # OCR para páginas digitalizadas
│   ├── phase5_persist.py    # Sanitização e gravação em .txt
│   ├── phase6_agent_api.py  # Tools e dispatcher para agentes LLM
│   └── phase7_injecao.py    # Auditoria de prompt injection no pipeline
└── utils/
    ├── execucao.py          # Andamento e cancelamento (para a interface)
    ├── pastas.py            # Pasta de configuração do usuário
    └── ruido_pje.py         # Cabeçalhos/rodapés do PJe (triagem e OCR)
```

**Saída gerada** (fora do projeto, em `--output <pasta_base>`):

```
<pasta_base>/
└── <processo>_<YYYYMMDD_HHMMSS>/   ← subpasta isolada por extração (_2, _3... se repetir)
    ├── index.json                   ← índice de metadados
    ├── texts/
    │   └── <num>.txt ...            ← uma peça por arquivo
    ├── ocr_autocheck.json           ← diagnóstico de triagem e OCR
    ├── ocr_raw/<num>.txt            ← texto bruto do OCR
    ├── vision_pending/*.png         ← páginas pendentes para leitura
    ├── injecao.txt / injecao.json   ← auditoria de prompt injection
    ├── visao.json                   ← leituras por IA (quando usada)
    └── logs/
        └── extrator_pje_*.log       ← log completo da execução
```

---

## 8. Configuração

Todos os parâmetros ajustáveis ficam em `config.py`. Não é necessário editar
os módulos de fase para calibrar o comportamento do sistema.

| Parâmetro | Padrão | Descrição |
|-----------|--------|-----------|
| `TOC_SKIP_TITLES` | `{"cabeçalho", "índice", "capa"}` | Entradas do TOC ignoradas no mapeamento |
| `MIN_ALPHANUM_CHARS` | `50` | Mínimo de caracteres alfanuméricos para aprovar extração nativa |
| `MIN_LEGIBLE_RATIO` | `0.6` | Proporção mínima de texto legível em relação ao total da página |
| `MIN_USEFUL_ALPHANUM_CHARS` | `120` | Mínimo de caracteres úteis, sem cabeçalhos/rodapés, para texto nativo sólido |
| `MIN_USEFUL_WORDS` | `20` | Mínimo de palavras úteis para texto nativo sólido |
| `MIN_IMAGE_COVERAGE_FOR_OCR` | `0.25` | Fração da página coberta por imagem a partir da qual pouco texto indica página escaneada |
| `REPETICAO_MIN_FRACAO` | `0.6` | Linha presente nesta fração das páginas da peça é cabeçalho/rodapé/carimbo e não conta como texto útil |
| `MIN_PALAVRAS_SOBRE_IMAGEM` | `20` | Abaixo disto de palavras nativas sobre a imagem, o conteúdo da imagem é tido como não lido e a página vai para OCR |
| `OCR_RETRY_DPI_VALUES` | `(300, 400, 250)` | Resoluções testadas na cascata de OCR, em ordem |
| `OCR_PREPROCESSING_MODES` | `("original", "grayscale_autocontrast", "binary")` | Pré-processamentos testados em cada resolução |
| `OCR_TESSERACT_PSM_VALUES` | `(6, 3, 11)` | Modos de segmentação do Tesseract testados |
| `TESSERACT_LANG` | `"por"` | Idioma do Tesseract |
| `OCR_TIMEOUT_SECONDS` | `60` | Timeout por execução do Tesseract |
| `VERIF_MIN_CHARS_UTEIS` | `80` | Abaixo disto, página de OCR é tratada como vazia na verificação |
| `VERIF_MIN_RATIO_LEXICAL` | `0.30` | Proporção mínima de palavras plausíveis (≥ 4 letras, com vogal) |
| `VERIF_MIN_RATIO_STOPWORDS` | `0.02` | Proporção mínima de palavras funcionais do português |
| `VERIF_MAX_RATIO_CURTOS` | `0.45` | Proporção máxima de tokens de 1–2 caracteres |
| `VERIF_MAX_RATIO_SIMBOLOS` | `0.12` | Proporção máxima de símbolos soltos |
| `VERIF_RENDER_ZOOM` | `2` | Zoom dos PNGs de páginas pendentes |
| `DEFAULT_MAX_TOKENS` | `4096` | Tamanho padrão de chunk para `chunkar_peca` |
| `DEFAULT_OVERLAP_TOKENS` | `128` | Sobreposição padrão entre chunks |

> **Dica:** Em cartórios com digitalização de baixa qualidade, reduza
> `MIN_ALPHANUM_CHARS` para `20` e `MIN_LEGIBLE_RATIO` para `0.4` para
> evitar que o sistema tente OCR em páginas que já têm texto utilizável.

---

## 9. Testes

```bash
python -m unittest discover -s tests -v
```

Os testes geram um PDF sintético no formato de exportação do PJe (peça nativa
com instrução escondida em fonte branca, peça escaneada girada 90°, foto sem
texto e certidão com bookmark só-título) e rodam o pipeline inteiro, além de
`cli.py`, `verificar_textos.py` e do auditor de prompt injection. Levam cerca
de 30 s. Os testes do pipeline exigem o Tesseract com `por` e `osd`; sem ele,
são pulados e os demais continuam rodando.
