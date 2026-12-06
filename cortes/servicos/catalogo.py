"""Catálogo de provedores de IA com plano gratuito (dados em catalogo_ia.yaml).

Só descreve o provedor: endereço, nome da chave no .env, onde criar a chave, o que se sabe dos limites.
Quem decide qual modelo usar é o roteador (roteador.py); quem pergunta os modelos é a descoberta (descoberta.py).
Todo valor do catálogo foi conferido na página oficial do provedor na data de `verificado_em`.
"""
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ARQUIVO = Path(__file__).with_name("catalogo_ia.yaml")
OBRIGATORIOS = ("url", "env", "link_chave", "verificado_em")


@dataclass(frozen=True)
class Provedor:
    nome: str
    url: str                          # base OpenAI-compatível, sem barra no fim
    env: str                          # nome da variável da chave no .env (a 2ª chave é ENV_2, a 3ª ENV_3...)
    link_chave: str                   # onde criar a chave grátis
    verificado_em: str                # AAAA-MM-DD
    aviso: str = ""                   # termos de uso, dados usados para treino, limites incertos
    gratis_regex: str | None = None   # só os ids que casam são gratuitos (ex.: ":free$" no OpenRouter)
    modelos_fixos: tuple = ()         # usados quando o provedor não lista modelos
    contexto_padrao: int | None = None
    max_modelos: int = 6              # quantos modelos entram no rodízio por chave
    limites: dict = field(default_factory=dict)   # rpm, rpd, tpm, tpd (os que o provedor publica)


def carregar_catalogo(caminho: Path | None = None) -> dict:
    dados = yaml.safe_load(Path(caminho or ARQUIVO).read_text(encoding="utf-8")) or {}
    out = {}
    for nome, d in dados.items():
        d = d or {}
        faltam = [c for c in OBRIGATORIOS if not d.get(c)]
        if faltam:
            raise ValueError(f"catálogo: provedor '{nome}' sem {', '.join(faltam)}")
        out[nome] = Provedor(
            nome=nome, url=str(d["url"]).rstrip("/"), env=d["env"], link_chave=d["link_chave"],
            verificado_em=str(d["verificado_em"]), aviso=(d.get("aviso") or "").strip(),
            gratis_regex=d.get("gratis_regex"), modelos_fixos=tuple(d.get("modelos_fixos") or ()),
            contexto_padrao=d.get("contexto_padrao"), max_modelos=int(d.get("max_modelos", 6)),
            limites=dict(d.get("limites") or {}))
    return out


def catalogo_velho(cat: dict, hoje: str, dias: int = 60) -> list:
    """Nomes dos provedores conferidos há mais de `dias` dias."""
    h = dt.date.fromisoformat(hoje)
    return [n for n, p in cat.items() if (h - dt.date.fromisoformat(p.verificado_em)).days > dias]
