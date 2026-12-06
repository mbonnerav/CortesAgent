"""Saúde das chaves: 1 chamada barata por chave, uma vez por dia, para saber cedo se alguma foi recusada.

Estados: valida · recusada (401/403) · limite (429) · sem_rede · desconhecida (o provedor não lista modelos e não
há modelo fixo para testar). Só "recusada" tira o provedor do rodízio. A chave nunca aparece no resultado.
"""
import time

import requests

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
        return {"ok": True, "estado": "valida", "detalhe": ""}
    if st in (401, 403):
        return {"ok": False, "estado": "recusada", "detalhe": f"o provedor recusou a chave (HTTP {st})"}
    if st == 429:
        return {"ok": None, "estado": "limite", "detalhe": "no limite agora; a chave em si não foi recusada"}
    if st in (404, 405):
        return {"ok": None, "estado": "desconhecida", "detalhe": "o provedor não lista modelos"}
    return {"ok": None, "estado": "sem_rede", "detalhe": f"resposta inesperada (HTTP {st})"}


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
