"""Fila de extrações da interface: uma por vez, numa thread de fundo.

Uma extração por vez porque o OCR já usa todos os núcleos (páginas em
paralelo); duas ao mesmo tempo só disputariam CPU, e o log de arquivo do
pipeline é um handler no logger raiz.

Ciclo de uma tarefa:
  na_fila → executando → concluida | erro | cancelada
Cancelar na fila: sai da fila sem rodar. Cancelar executando: liga o Event
que o pipeline checa entre peças e entre páginas de OCR.

O PDF enviado fica em <pasta de saída>/.entrada/<id>/ enquanto espera e
roda; ao fim, vai para dentro da pasta da extração (o `arquivo_origem` do
index.json é atualizado), para a revisão poder renderizar as páginas.
Extração sem pasta (erro antes de criá-la) apaga a entrada.

Além de extrações, a fila roda *trabalhos* (leitura por IA de páginas de uma
extração já feita): `enfileirar_trabalho` com uma função
`trabalho(progresso, cancelar) -> dict`. Passam pela mesma fila para nunca
gravar no texto de uma extração ao mesmo tempo que outra tarefa.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
import traceback
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from logger import get_logger
from utils.execucao import Andamento, ExtracaoCancelada

log = get_logger(__name__)

ROTULOS_FASE = {
    "mapeamento": "Identificando as peças",
    "extracao": "Extraindo o texto",
    "ocr": "Lendo páginas escaneadas (OCR)",
    "auditoria": "Procurando indícios de prompt injection",
    "indice": "Gravando o índice",
    "visao": "Lendo com IA",
    "concluido": "Concluído",
}

Executor = Callable[..., dict]  # assinatura de main.executar_pipeline


def _executor_padrao(*args, **kwargs) -> dict:
    from main import executar_pipeline
    return executar_pipeline(*args, **kwargs)


def percentual(a: Andamento | None) -> int:
    """Estimativa do avanço total (0–100) a partir do andamento."""
    if a is None:
        return 0
    if a.fase == "mapeamento":
        return 2
    if a.fase == "visao" and a.total_pecas:
        return int(100 * (a.peca - 1) / a.total_pecas)
    if a.fase in ("extracao", "ocr") and a.total_pecas:
        dentro = (a.pagina / a.total_paginas) if (a.fase == "ocr" and a.total_paginas) else 0.0
        return int(5 + 85 * ((a.peca - 1) + dentro) / a.total_pecas)
    return {"auditoria": 92, "indice": 97, "concluido": 100}.get(a.fase, 0)


def descrever(a: Andamento | None) -> str:
    if a is None:
        return "Preparando"
    texto = ROTULOS_FASE.get(a.fase, a.fase)
    if a.fase == "visao" and a.total_pecas:
        return f"{texto} — página {a.peca} de {a.total_pecas}" + (f" ({a.detalhe})" if a.detalhe else "")
    if a.fase in ("extracao", "ocr") and a.total_pecas:
        texto += f" — peça {a.peca} de {a.total_pecas}"
        if a.detalhe:
            texto += f" ({a.detalhe})"
        if a.fase == "ocr" and a.total_paginas:
            texto += f", página {a.pagina} de {a.total_paginas}"
    return texto


@dataclass
class Tarefa:
    id: str
    nome_arquivo: str
    pdf: Path | None = None
    tipo: str = "extracao"           # extracao | visao
    trabalho: Callable[..., dict] | None = None
    destino: str | None = None       # para onde a tela de andamento vai ao concluir
    resultado: dict = field(default_factory=dict)
    estado: str = "na_fila"
    andamento: Andamento | None = None
    criada: float = field(default_factory=time.time)
    inicio: float | None = None
    fim: float | None = None
    extracao: str | None = None      # nome da pasta da extração (concluída ou incompleta)
    erro: str | None = None
    pendencias_ocr: int = 0
    injecao: dict = field(default_factory=dict)
    cancelar: threading.Event = field(default_factory=threading.Event)

    @property
    def ativa(self) -> bool:
        return self.estado in ("na_fila", "executando")

    def como_dict(self) -> dict:
        return {
            "id": self.id, "nome_arquivo": self.nome_arquivo, "estado": self.estado,
            "percentual": 100 if self.estado == "concluida" else percentual(self.andamento),
            "descricao": descrever(self.andamento) if self.estado == "executando" else "",
            "extracao": self.extracao, "erro": self.erro, "tipo": self.tipo, "destino": self.destino,
            "resultado": self.resultado,
            "pendencias_ocr": self.pendencias_ocr, "injecao": self.injecao,
            "cancelamento_pedido": self.cancelar.is_set(),
            "duracao": round((self.fim or time.time()) - self.inicio) if self.inicio else None,
        }


class Fila:
    def __init__(self, pasta_saida: Callable[[], Path], executor: Executor | None = None,
                 guardar: int = 20, ao_concluir: Callable[[Tarefa], None] | None = None):
        self._pasta_saida = pasta_saida
        self._executor = executor or _executor_padrao
        self.ao_concluir = ao_concluir  # chamado após cada extração concluída (leitura automática por IA)
        self._tarefas: dict[str, Tarefa] = {}
        self._ordem: deque[str] = deque()
        self._guardar = guardar
        self._limpar_entradas_antigas()
        self._lock = threading.Lock()
        self._sinal = threading.Condition(self._lock)
        self._thread = threading.Thread(target=self._trabalhar, name="fila-extracoes", daemon=True)
        self._thread.start()

    def _limpar_entradas_antigas(self) -> None:
        """PDFs de tarefas de uma execução anterior do programa (fechado no meio)."""
        try:
            shutil.rmtree(self._pasta_saida() / ".entrada", ignore_errors=True)
        except OSError:
            pass

    # --- consulta ---------------------------------------------------------

    def obter(self, id_: str) -> Tarefa | None:
        with self._lock:
            return self._tarefas.get(id_)

    def listar(self) -> list[Tarefa]:
        with self._lock:
            return sorted(self._tarefas.values(), key=lambda t: t.criada, reverse=True)

    # --- ações ------------------------------------------------------------

    def entrada(self) -> Path:
        """Pasta para o PDF de uma nova tarefa (dentro da pasta de saída)."""
        pasta = self._pasta_saida() / ".entrada" / uuid.uuid4().hex
        pasta.mkdir(parents=True, exist_ok=False)
        return pasta

    def enfileirar(self, pdf: Path, nome_arquivo: str) -> Tarefa:
        return self._incluir(Tarefa(id=pdf.parent.name, nome_arquivo=nome_arquivo, pdf=pdf))

    def enfileirar_trabalho(self, nome: str, extracao: str, trabalho: Callable[..., dict],
                            destino: str | None = None) -> Tarefa:
        return self._incluir(Tarefa(id=uuid.uuid4().hex, nome_arquivo=nome, tipo="visao", trabalho=trabalho,
                                    extracao=extracao, destino=destino))

    def _incluir(self, tarefa: Tarefa) -> Tarefa:
        with self._sinal:
            self._tarefas[tarefa.id] = tarefa
            self._ordem.append(tarefa.id)
            self._descartar_antigas()
            self._sinal.notify()
        return tarefa

    def cancelar(self, id_: str) -> bool:
        with self._lock:
            tarefa = self._tarefas.get(id_)
            if tarefa is None or not tarefa.ativa:
                return False
            tarefa.cancelar.set()
            if tarefa.estado == "na_fila":
                self._ordem.remove(id_)
                tarefa.estado, tarefa.fim = "cancelada", time.time()
                if tarefa.pdf is not None:
                    shutil.rmtree(tarefa.pdf.parent, ignore_errors=True)
            return True

    def _descartar_antigas(self) -> None:
        terminadas = sorted((t for t in self._tarefas.values() if not t.ativa), key=lambda t: t.criada)
        for t in terminadas[: max(0, len(self._tarefas) - self._guardar)]:
            del self._tarefas[t.id]

    # --- execução ---------------------------------------------------------

    def _trabalhar(self) -> None:
        while True:
            with self._sinal:
                while not self._ordem:
                    self._sinal.wait()
                tarefa = self._tarefas[self._ordem.popleft()]
                tarefa.estado, tarefa.inicio = "executando", time.time()
            self._executar(tarefa)

    def _executar(self, tarefa: Tarefa) -> None:
        if tarefa.trabalho is not None:
            self._executar_trabalho(tarefa)
            return
        base = self._pasta_saida()
        antes = {p.name for p in base.iterdir() if p.is_dir()} if base.is_dir() else set()

        def progresso(a: Andamento) -> None:
            tarefa.andamento = a

        try:
            resultado = self._executor(tarefa.pdf, base, progresso=progresso, cancelar=tarefa.cancelar)
        except ExtracaoCancelada:
            tarefa.estado, tarefa.erro = "cancelada", None
            tarefa.extracao = self._pasta_nova(base, antes)
        except (FileNotFoundError, RuntimeError) as exc:
            tarefa.estado, tarefa.erro = "erro", str(exc)
            tarefa.extracao = self._pasta_nova(base, antes)
        except Exception as exc:  # noqa: BLE001 — a fila não pode morrer
            log.error("Extração %s falhou: %s\n%s", tarefa.id, exc, traceback.format_exc())
            tarefa.estado, tarefa.erro = "erro", f"Erro inesperado: {type(exc).__name__}: {exc}"
            tarefa.extracao = self._pasta_nova(base, antes)
        else:
            out = Path(resultado["output_dir"])
            tarefa.estado, tarefa.extracao = "concluida", out.name
            tarefa.pendencias_ocr = resultado.get("pendencias_ocr", 0)
            tarefa.injecao = (resultado.get("injecao") or {}).get("contagem") or {}
        finally:
            tarefa.fim = time.time()
            self._guardar_pdf(tarefa, base)
        if tarefa.estado == "concluida" and self.ao_concluir is not None:
            try:
                self.ao_concluir(tarefa)
            except Exception as exc:  # noqa: BLE001 — a fila não pode morrer
                log.error("Após a extração %s: %s", tarefa.id, exc)

    def _executar_trabalho(self, tarefa: Tarefa) -> None:
        def progresso(a: Andamento) -> None:
            tarefa.andamento = a

        try:
            tarefa.resultado = tarefa.trabalho(progresso, tarefa.cancelar) or {}
            tarefa.estado = "concluida"
        except ExtracaoCancelada:
            tarefa.estado = "cancelada"
        except Exception as exc:  # noqa: BLE001
            log.error("Tarefa %s falhou: %s\n%s", tarefa.id, exc, traceback.format_exc())
            tarefa.estado, tarefa.erro = "erro", f"Erro inesperado: {type(exc).__name__}: {exc}"
        finally:
            tarefa.fim = time.time()

    @staticmethod
    def _pasta_nova(base: Path, antes: set[str]) -> str | None:
        if not base.is_dir():
            return None
        novas = [p for p in base.iterdir() if p.is_dir() and p.name not in antes and not p.name.startswith(".")]
        return max(novas, key=lambda p: p.stat().st_mtime).name if novas else None

    @staticmethod
    def _guardar_pdf(tarefa: Tarefa, base: Path) -> None:
        """Move o PDF para a pasta da extração (e atualiza o índice); sem pasta, apaga."""
        entrada = tarefa.pdf.parent
        try:
            if tarefa.extracao and tarefa.pdf.is_file():
                destino = base / tarefa.extracao / tarefa.pdf.name
                shutil.move(str(tarefa.pdf), destino)
                indice = base / tarefa.extracao / "index.json"
                if indice.is_file():
                    dados = json.loads(indice.read_text(encoding="utf-8"))
                    dados["arquivo_origem"] = str(destino.resolve())
                    indice.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        except (OSError, ValueError) as exc:
            log.error("Extração %s: não foi possível guardar o PDF: %s", tarefa.id, exc)
        finally:
            shutil.rmtree(entrada, ignore_errors=True)
