"""Descoberta de modelos: pergunta ao provedor quais modelos existem e guarda a resposta por um dia.

Nunca levanta exceção: se o provedor não responde ou responde algo estranho, usa `modelos_fixos` do catálogo
(ou nada). Assim um provedor fora do ar não derruba o agente.
"""
import re
import time
from dataclasses import dataclass

import requests

from cortes.servicos.catalogo import Provedor

NAO_E_CHAT = re.compile(r"whisper|guard|safeguard|tts|embed|vision|audio|image|moderation|rerank|orpheus|"
                        r"distil|transcri|speech|gliner|detector|safety|nvclip|riva|decider|starcoder|calibration|"
                        r"nemoretriever|topic-control", re.I)


@dataclass(frozen=True)
class ModeloInfo:
    id: str
    contexto: int | None = None


def _contexto(m: dict):
    for c in (m.get("context_length"), m.get("context_window"), m.get("inputTokenLimit"),
              (m.get("top_provider") or {}).get("context_length") if isinstance(m.get("top_provider"), dict) else None):
        if isinstance(c, int) and c > 0:
            return c
    return None


def _fixos(prov: Provedor) -> list:
    return [ModeloInfo(i, prov.contexto_padrao) for i in prov.modelos_fixos]


def descobrir(prov: Provedor, chave: str, get=requests.get) -> list:
    try:
        r = get(prov.url + "/models", headers={"Authorization": f"Bearer {chave}"}, timeout=20)
        if getattr(r, "status_code", 200) != 200:
            return _fixos(prov)
        lista = r.json().get("data")
        if not isinstance(lista, list):
            return _fixos(prov)
    except Exception:
        return _fixos(prov)
    gratis = re.compile(prov.gratis_regex, re.I) if prov.gratis_regex else None
    out, vistos = [], set()
    for m in lista:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str):
            continue
        mid = m["id"].removeprefix("models/")
        if mid in vistos or NAO_E_CHAT.search(mid) or (gratis and not gratis.search(mid)):
            continue
        vistos.add(mid)
        out.append(ModeloInfo(mid, _contexto(m) or prov.contexto_padrao))
    return out or _fixos(prov)


class ModelosDB:
    """Guarda no banco o que a descoberta achou (tabela ia_modelos), para não perguntar a cada chamada."""

    def __init__(self, db, agora=time.time):
        self.db, self.agora = db, agora

    def salvar(self, prov: str, modelos: list) -> None:
        self.db.x("DELETE FROM ia_modelos WHERE prov=?", prov)
        for m in modelos:
            self.db.x("INSERT OR REPLACE INTO ia_modelos(prov, modelo, contexto, visto) VALUES(?,?,?,?)",
                      prov, m.id, m.contexto, self.agora())

    def ler(self, prov: str, max_idade_s: int = 86400):
        rows = self.db.q("SELECT modelo, contexto, visto FROM ia_modelos WHERE prov=? ORDER BY rowid", prov)
        if not rows or self.agora() - max(r["visto"] for r in rows) > max_idade_s:
            return None
        return [ModeloInfo(r["modelo"], r["contexto"]) for r in rows]
