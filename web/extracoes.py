"""Leitura das extrações já feitas na pasta de saída (sem alterar nada).

Uma extração é uma subpasta `<processo>_<AAAAMMDD_HHMMSS>[_n]` da pasta de
saída. Com `index.json` está completa; sem ele, foi interrompida (erro ou
cancelamento) e só o log interessa.

Toda extração e peça é identificada pelo nome (pasta) e NUM, nunca por
caminho vindo do navegador: `pasta_da_extracao` recusa qualquer nome que
saia da pasta de saída.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from verificar_textos import _RE_MARCADOR, _fonte

_RE_NOME = re.compile(r"^[^/\\:*?\"<>|]+$")
_RE_DATA_PASTA = re.compile(r"_(\d{8}_\d{6})(?:_\d+)?$")
_RE_NUM = re.compile(r"^\d{1,30}$")

ROTULOS_FONTE = {
    "nativo": "Texto do PDF",
    "ocr": "OCR",
    "visão": "Lida por IA",
    "manual": "Transcrição manual",
    "pendente": "Pendente",
}


class ExtracaoNaoEncontrada(LookupError):
    pass


@dataclass
class Resumo:
    id: str                       # nome da pasta
    processo: str
    criada_em: datetime | None
    completa: bool
    total_pecas: int = 0
    pendencias_ocr: int = 0
    injecao: dict = field(default_factory=dict)   # {"ALTA": n, "MEDIA": n} ou {}
    erro_leitura: str | None = None

    @property
    def alerta_injecao(self) -> bool:
        return bool(self.injecao.get("ALTA") or self.injecao.get("MEDIA"))


def _ler_json(caminho: Path) -> dict | None:
    try:
        return json.loads(caminho.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def pasta_da_extracao(base: Path, id_: str) -> Path:
    """Pasta da extração `id_` dentro de `base`, ou ExtracaoNaoEncontrada."""
    if not id_ or id_ in (".", "..") or not _RE_NOME.match(id_):
        raise ExtracaoNaoEncontrada(id_)
    base = base.resolve()
    pasta = (base / id_).resolve()
    if pasta.parent != base or not pasta.is_dir():
        raise ExtracaoNaoEncontrada(id_)
    return pasta


def _criada_em(pasta: Path) -> datetime | None:
    m = _RE_DATA_PASTA.search(pasta.name)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(pasta.stat().st_mtime)
    except OSError:
        return None


def pendencias_por_peca(pasta: Path) -> dict[str, list[int]]:
    """Páginas (relativas à peça) que o OCR deixou pendentes e que ainda não
    foram transcritas. O ocr_autocheck.json é o retrato da extração; uma
    transcrição posterior (marcador VISÃO ou TRANSCRIÇÃO MANUAL no .txt) resolve
    a página."""
    auto = _ler_json(pasta / "ocr_autocheck.json") or {}
    dados = _ler_json(pasta / "index.json") or {}
    entradas = {p.get("num"): p for p in dados.get("pecas", [])}
    resultado = {}
    for num, diag in auto.items():
        if not isinstance(diag, dict):
            continue
        paginas_pend = [pg.get("pagina") for pg in diag.get("paginas", [])
                        if isinstance(pg, dict) and pg.get("status") == "pendente"]
        if not paginas_pend:
            continue
        transcritas = set()
        arquivo = arquivo_texto(pasta, entradas.get(num) or {})
        if arquivo:
            texto = arquivo.read_text(encoding="utf-8", errors="replace")
            transcritas = {int(m.group("pagina")) for m in _RE_MARCADOR.finditer(texto)
                           if _fonte(m) in ("visão", "manual")}
        restantes = [n for n in paginas_pend if n not in transcritas]
        if restantes:
            resultado[num] = restantes
    return resultado


def _pendencias(pasta: Path) -> int:
    return sum(len(v) for v in pendencias_por_peca(pasta).values())


def resumir(pasta: Path) -> Resumo:
    indice = pasta / "index.json"
    processo = _RE_DATA_PASTA.sub("", pasta.name)
    if not indice.is_file():
        return Resumo(pasta.name, processo, _criada_em(pasta), completa=False)
    dados = _ler_json(indice)
    if dados is None:
        return Resumo(pasta.name, processo, _criada_em(pasta), completa=True,
                      erro_leitura="index.json ilegível")
    contagem = ((dados.get("injecao") or {}).get("contagem") or {})
    return Resumo(
        id=pasta.name,
        processo=dados.get("processo") or processo,
        criada_em=_criada_em(pasta),
        completa=True,
        total_pecas=dados.get("total_pecas") or len(dados.get("pecas", [])),
        pendencias_ocr=_pendencias(pasta),
        injecao={k: contagem.get(k, 0) for k in ("ALTA", "MEDIA")},
    )


def listar(base: Path) -> list[Resumo]:
    """Extrações da pasta de saída, da mais recente para a mais antiga."""
    if not base.is_dir():
        return []
    resumos = [resumir(p) for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")]
    # Só pastas que parecem extrações: têm índice, log ou o sufixo de data.
    resumos = [r for r in resumos
               if r.completa or (base / r.id / "logs").is_dir() or _RE_DATA_PASTA.search(r.id)]
    return sorted(resumos, key=lambda r: r.criada_em or datetime.min, reverse=True)


def indice(pasta: Path) -> dict:
    dados = _ler_json(pasta / "index.json")
    if dados is None:
        raise ExtracaoNaoEncontrada(pasta.name)
    return dados


def peca(pasta: Path, num: str) -> dict:
    if not _RE_NUM.match(num or ""):
        raise ExtracaoNaoEncontrada(num)
    entrada = next((p for p in indice(pasta).get("pecas", []) if p.get("num") == num), None)
    if entrada is None:
        raise ExtracaoNaoEncontrada(num)
    return entrada


def arquivo_texto(pasta: Path, entrada: dict) -> Path | None:
    """Arquivo .txt da peça, confinado à pasta da extração."""
    rel = (entrada.get("caminho_txt") or "").replace("\\", "/")
    if not rel:
        return None
    caminho = (pasta / rel).resolve()
    if pasta.resolve() not in caminho.parents or not caminho.is_file():
        return None
    return caminho


def paginas(texto: str) -> list[dict]:
    """Divide o .txt pelos marcadores de página: [{pagina, fonte, rotulo, texto}].

    Texto antes do primeiro marcador (arquivos antigos) vira um bloco sem página.
    """
    marcadores = list(_RE_MARCADOR.finditer(texto))
    blocos = []
    inicio_livre = marcadores[0].start() if marcadores else len(texto)
    if texto[:inicio_livre].strip():
        blocos.append({"pagina": None, "fonte": "nativo", "rotulo": "", "texto": texto[:inicio_livre].strip()})
    for i, m in enumerate(marcadores):
        fim = marcadores[i + 1].start() if i + 1 < len(marcadores) else len(texto)
        fonte = _fonte(m)
        blocos.append({
            "pagina": int(m.group("pagina")),
            "fonte": fonte,
            "rotulo": ROTULOS_FONTE.get(fonte, fonte),
            "texto": texto[m.end():fim].strip(),
        })
    return blocos


def achados_injecao(pasta: Path) -> list[dict]:
    dados = _ler_json(pasta / "injecao.json") or {}
    ordem = {"ALTA": 0, "MEDIA": 1, "BAIXA": 2}
    return sorted(dados.get("achados", []),
                  key=lambda a: (ordem.get(a.get("severidade"), 3), a.get("peca") or "", a.get("arquivo", "")))
