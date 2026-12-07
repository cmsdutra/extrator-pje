"""Perfis de leitura por visão, predefinições e chaves.

Um perfil diz como falar com um provedor: formato da API, endereço, modelo,
autenticação e parâmetros extras. Os perfis e as opções gerais ficam em
`config-visao.json` na pasta de configuração do usuário, **sem a chave**.

A chave fica no cofre de senhas do sistema (Gerenciador de Credenciais do
Windows, Keychain, Secret Service) via `keyring`. Sem cofre disponível, vale a
variável de ambiente EXTRATOR_VISAO_CHAVE_<ID DO PERFIL> (ou
EXTRATOR_VISAO_CHAVE, para qualquer perfil).
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
import urllib.parse
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from utils.pastas import pasta_config

SERVICO_COFRE = "Extrator PJe"
AUTENTICACOES = ("bearer", "cabecalho", "nenhuma")
LADO_MAXIMO = 2000   # px no lado maior: legível para página A4 e dentro do limite dos provedores


@dataclass
class Perfil:
    id: str
    nome: str
    formato: str = "openai"
    base_url: str = ""
    modelo: str = ""
    autenticacao: str = "bearer"            # bearer | cabecalho | nenhuma
    nome_cabecalho: str = ""                # quando autenticacao == "cabecalho"
    cabecalhos_extras: dict = field(default_factory=dict)
    parametros_corpo: dict = field(default_factory=dict)
    parametros_url: dict = field(default_factory=dict)
    lado_maximo: int = LADO_MAXIMO
    envio_confirmado: bool = False          # a pessoa já confirmou o envio de imagens a este provedor

    @property
    def local(self) -> bool:
        """Servidor na própria máquina (nada sai dela): decidido pelo endereço, nunca por marcação."""
        return (urllib.parse.urlsplit(self.base_url).hostname or "") in ("localhost", "127.0.0.1", "::1")

    def cabecalhos(self, chave: str | None) -> dict:
        cab = {str(k): str(v) for k, v in self.cabecalhos_extras.items()}
        if self.autenticacao == "bearer" and chave:
            cab["Authorization"] = f"Bearer {chave}"
        elif self.autenticacao == "cabecalho" and chave and self.nome_cabecalho:
            cab[self.nome_cabecalho] = chave
        return cab

    @property
    def precisa_chave(self) -> bool:
        return self.autenticacao != "nenhuma"

    def problemas(self) -> list[str]:
        """O que falta para o perfil funcionar (sem olhar a chave)."""
        from visao.formatos import ROTULOS
        faltas = []
        if self.formato not in ROTULOS and not self.formato.startswith("teste"):
            faltas.append("formato de API desconhecido")
        if not self.base_url and self.formato in ("openai", "gemini"):
            faltas.append("endereço da API")
        if not self.modelo:
            faltas.append("modelo")
        if self.autenticacao == "cabecalho" and not self.nome_cabecalho:
            faltas.append("nome do cabeçalho de autenticação")
        if "<" in self.base_url:
            faltas.append("endereço da API (substitua o que está entre < >)")
        if any("<" in str(v) for v in self.parametros_url.values()):
            faltas.append("parâmetros da URL (substitua o que está entre < >)")
        return faltas


# Predefinições: formato, endereço e autenticação dos provedores mais comuns.
# Modelo em branco onde o catálogo muda com frequência: a pessoa informa.
PREDEFINICOES: dict[str, dict] = {
    "anthropic": dict(nome="Anthropic (Claude)", formato="anthropic", base_url="https://api.anthropic.com",
                      modelo="claude-opus-5-5",
                      parametros_corpo={"output_config": {"effort": "medium"}, "fallbacks": "default"}),
    "openai": dict(nome="OpenAI", formato="openai", base_url="https://api.openai.com/v1"),
    "azure": dict(nome="Azure OpenAI", formato="openai",
                  base_url="https://<recurso>.openai.azure.com/openai/deployments/<implantação>",
                  autenticacao="cabecalho", nome_cabecalho="api-key",
                  parametros_url={"api-version": "<versão>"}),
    "gemini": dict(nome="Google Gemini", formato="gemini",
                   base_url="https://generativelanguage.googleapis.com/v1beta",
                   autenticacao="cabecalho", nome_cabecalho="x-goog-api-key"),
    "mistral": dict(nome="Mistral", formato="openai", base_url="https://api.mistral.ai/v1"),
    "openrouter": dict(nome="OpenRouter", formato="openai", base_url="https://openrouter.ai/api/v1"),
    "ollama": dict(nome="Ollama (local)", formato="openai", base_url="http://localhost:11434/v1",
                   autenticacao="nenhuma"),
    "lmstudio": dict(nome="LM Studio (local)", formato="openai", base_url="http://localhost:1234/v1",
                     autenticacao="nenhuma"),
    "personalizado": dict(nome="Personalizado", formato="openai"),
}


def novo_id(nome: str, existentes: set[str]) -> str:
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:30] or "perfil"
    candidato, n = base, 2
    while candidato in existentes:
        candidato, n = f"{base}-{n}", n + 1
    return candidato


def de_predefinicao(chave: str, existentes: set[str] = frozenset()) -> Perfil:
    dados = dict(PREDEFINICOES.get(chave) or PREDEFINICOES["personalizado"])
    return Perfil(id=novo_id(dados["nome"], set(existentes)), **dados)


def _perfil_de_dict(d: dict) -> Perfil | None:
    conhecidos = {f.name for f in fields(Perfil)}
    if not isinstance(d.get("id"), str) or not d["id"] or not isinstance(d.get("nome"), str):
        return None
    try:
        perfil = Perfil(**{k: v for k, v in d.items() if k in conhecidos})
    except TypeError:
        return None
    for nome in ("cabecalhos_extras", "parametros_corpo", "parametros_url"):
        if not isinstance(getattr(perfil, nome), dict):
            setattr(perfil, nome, {})
    try:
        perfil.lado_maximo = max(500, min(8000, int(perfil.lado_maximo)))
    except (TypeError, ValueError):
        perfil.lado_maximo = LADO_MAXIMO
    return perfil


@dataclass
class ConfigVisao:
    ativo: str = ""                     # id do perfil em uso; vazio = leitura por visão desligada
    perfis: list[Perfil] = field(default_factory=list)
    limite_paginas: int = 50            # por extração (por pedido de "ler todas")
    automatico: bool = False            # ler as pendentes logo após a extração

    def perfil(self, id_: str | None = None) -> Perfil | None:
        id_ = self.ativo if id_ is None else id_
        return next((p for p in self.perfis if p.id == id_), None)

    @property
    def ligada(self) -> bool:
        return self.perfil() is not None


def arquivo_padrao() -> Path:
    return pasta_config() / "config-visao.json"


def carregar(arquivo: Path | None = None) -> ConfigVisao:
    arquivo = arquivo or arquivo_padrao()
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ConfigVisao()
    if not isinstance(dados, dict):
        return ConfigVisao()
    perfis = [p for p in (_perfil_de_dict(d) for d in dados.get("perfis", []) if isinstance(d, dict)) if p]
    try:
        limite = max(1, int(dados.get("limite_paginas", 50)))
    except (TypeError, ValueError):
        limite = 50
    cfg = ConfigVisao(ativo=str(dados.get("ativo") or ""), perfis=perfis, limite_paginas=limite,
                      automatico=bool(dados.get("automatico")))
    if cfg.ativo and cfg.perfil() is None:
        cfg.ativo = ""
    return cfg


def salvar(cfg: ConfigVisao, arquivo: Path | None = None) -> None:
    arquivo = arquivo or arquivo_padrao()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    dados = {"ativo": cfg.ativo, "limite_paginas": cfg.limite_paginas, "automatico": cfg.automatico,
             "perfis": [asdict(p) for p in cfg.perfis]}
    arquivo.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


# --- chaves --------------------------------------------------------------


class SemCofre(RuntimeError):
    """Não há cofre de senhas utilizável neste computador."""


class CofreSistema:
    """Chaves no cofre de senhas do sistema, via keyring."""

    def _kr(self):
        try:
            import keyring
            from keyring.errors import NoKeyringError  # noqa: F401
        except ImportError:
            raise SemCofre("biblioteca 'keyring' não instalada") from None
        return keyring

    def obter(self, usuario: str) -> str | None:
        try:
            return self._kr().get_password(SERVICO_COFRE, usuario)
        except SemCofre:
            return None
        except Exception:  # noqa: BLE001 — sem backend (Linux sem Secret Service etc.)
            return None

    def gravar(self, usuario: str, chave: str) -> None:
        kr = self._kr()
        try:
            kr.set_password(SERVICO_COFRE, usuario, chave)
        except Exception as exc:  # noqa: BLE001
            raise SemCofre(f"cofre de senhas indisponível ({type(exc).__name__})") from None

    def apagar(self, usuario: str) -> None:
        try:
            self._kr().delete_password(SERVICO_COFRE, usuario)
        except Exception:  # noqa: BLE001 — já não existe, ou sem cofre
            pass


#: Trocado nos testes por um dicionário em memória.
COFRE = CofreSistema()


def _usuario(perfil_id: str) -> str:
    return f"visao:{perfil_id}"


def variavel_ambiente(perfil_id: str) -> str:
    return "EXTRATOR_VISAO_CHAVE_" + re.sub(r"[^A-Z0-9]", "_", perfil_id.upper())


def obter_chave(perfil: Perfil) -> str | None:
    if not perfil.precisa_chave:
        return None
    return (COFRE.obter(_usuario(perfil.id)) or os.environ.get(variavel_ambiente(perfil.id))
            or os.environ.get("EXTRATOR_VISAO_CHAVE") or None)


def gravar_chave(perfil: Perfil, chave: str) -> None:
    COFRE.gravar(_usuario(perfil.id), chave.strip())


def apagar_chave(perfil: Perfil) -> None:
    COFRE.apagar(_usuario(perfil.id))


def final_da_chave(chave: str | None) -> str:
    """Só os 4 últimos caracteres, para a tela."""
    return f"…{chave[-4:]}" if chave and len(chave) >= 8 else ("definida" if chave else "")
