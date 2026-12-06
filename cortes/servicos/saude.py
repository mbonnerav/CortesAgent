"""Saúde das chaves: 1 chamada barata por chave, uma vez por dia, para saber cedo se alguma foi recusada.

Estados: valida · recusada (401/403) · limite (429) · sem_rede · desconhecida (o provedor não lista modelos e não
há modelo fixo para testar). Só "recusada" tira o provedor do rodízio. A chave nunca aparece no resultado.
"""
import time

import requests

from cortes.servicos.descoberta import NAO_E_CHAT

PAUSA_CHAVE = 86400


def _limpo(texto, chave):
    return str(texto).replace(chave, "***") if chave else str(texto)


def testar_chave(prov, chave: str, post=requests.post, get=requests.get) -> dict:
    """prov: Provedor do catálogo ou dict com 'url' (e opcionalmente 'modelos_fixos')."""
    url = (prov["url"] if isinstance(prov, dict) else prov.url).rstrip("/")
    fixos = (prov.get("modelos_fixos") if isinstance(prov, dict) else prov.modelos_fixos) or ()
    hdr = {"Authorization": f"Bearer {chave}"}
    try:
        r = get(url + "/models", headers=hdr, timeout=20)
        st = r.status_code
        if st in (404, 405) and fixos:
            r = post(url + "/chat/completions", headers=hdr, timeout=30,
                     json={"model": fixos[0], "max_tokens": 1, "messages": [{"role": "user", "content": "oi"}]})
            st = r.status_code
    except Exception as e:
        return {"ok": None, "estado": "sem_rede", "detalhe": _limpo(e, chave)[:120]}
    if st == 200:
        # Alguns provedores (NVIDIA, OpenRouter) listam modelos sem exigir chave: 200 ali não prova nada.
        # Se uma chave inválida de propósito também passa, confirma com uma chamada de chat mínima.
        try:
            if get(url + "/models", headers={"Authorization": "Bearer chave-invalida-de-proposito"}, timeout=20).status_code == 200:
                return _confirmar_no_chat(url, hdr, chave, fixos, r, post)
        except Exception as e:
            return {"ok": None, "estado": "sem_rede", "detalhe": _limpo(e, chave)[:120]}
        return {"ok": True, "estado": "valida", "detalhe": ""}
    if st in (401, 403):
        return {"ok": False, "estado": "recusada", "detalhe": f"o provedor recusou a chave (HTTP {st})"}
    if st == 429:
        return {"ok": None, "estado": "limite", "detalhe": "no limite agora; a chave em si não foi recusada"}
    if st in (404, 405):
        return {"ok": None, "estado": "desconhecida", "detalhe": "o provedor não lista modelos"}
    return {"ok": None, "estado": "sem_rede", "detalhe": f"resposta inesperada (HTTP {st})"}


def _modelos_para_teste(fixos, resposta, n=4):
    """Até `n` candidatos de chat: os fixos do catálogo ou os da lista (":free" primeiro, sem embedding/áudio/etc.)."""
    if fixos:
        return list(fixos)[:n]
    try:
        ids = [m["id"] for m in resposta.json().get("data", []) if isinstance(m, dict) and m.get("id")]
    except Exception:
        return []
    ids = [i for i in ids if not NAO_E_CHAT.search(i)]
    return (sorted(ids, key=lambda i: not i.endswith(":free")))[:n]


def _confirmar_no_chat(url, hdr, chave, fixos, resposta, post) -> dict:
    candidatos = _modelos_para_teste(fixos, resposta)
    if not candidatos:
        return {"ok": None, "estado": "desconhecida", "detalhe": "a lista de modelos é pública e não deu modelo para testar"}
    st = None
    for modelo in candidatos:
        try:
            st = post(url + "/chat/completions", headers=hdr, timeout=30,
                      json={"model": modelo, "max_tokens": 1, "messages": [{"role": "user", "content": "oi"}]}).status_code
        except Exception as e:
            return {"ok": None, "estado": "sem_rede", "detalhe": _limpo(e, chave)[:120]}
        if st == 200:
            return {"ok": True, "estado": "valida", "detalhe": ""}
        if st in (401, 403):
            return {"ok": False, "estado": "recusada", "detalhe": f"o provedor recusou a chave (HTTP {st})"}
        if st == 429:
            return {"ok": None, "estado": "limite", "detalhe": "no limite agora; a chave em si não foi recusada"}
    return {"ok": None, "estado": "desconhecida", "detalhe": f"não deu para confirmar (HTTP {st})"}


def verificar_todas(llm, db, agora=time.time, get=requests.get, post=requests.post) -> dict:
    """Testa cada chave em uso (uma vez por provedor), grava o estado e tira do rodízio a que foi recusada."""
    estado, vistos = {}, set()
    for v in llm.vagas():
        if v["prov"] in vistos:
            continue
        vistos.add(v["prov"])
        r = testar_chave({"url": v["url"]}, v["chave"], post=post, get=get)
        estado[v["prov"]] = {"estado": r["estado"], "detalhe": r["detalhe"], "quando": agora()}
        if r["estado"] == "recusada":
            llm._pausar_provedor(v["prov"], agora() + PAUSA_CHAVE, "chave recusada")
    db.set("saude_chaves", estado)
    return estado
