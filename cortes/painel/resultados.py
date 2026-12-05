"""Números da aba Resultados: desempenho por IA e as séries Parte 1/2/3."""
import json
import re
import statistics


def por_ia(cortes):
    """cortes: linhas com 'views' e 'ia_modelos' (JSON {"escolha","revisao"}). Média de views por modelo que escolheu."""
    grupos = {}
    for c in cortes:
        if c.get("views") is None:
            continue
        try:
            m = (json.loads(c.get("ia_modelos") or "{}") or {}).get("escolha")
        except ValueError:
            m = None
        grupos.setdefault(m or "sem registro", []).append(c["views"])
    out = [{"modelo": m, "posts": len(v), "media": round(statistics.mean(v), 1)} for m, v in grupos.items()]
    return sorted(out, key=lambda r: (r["modelo"] == "sem registro", -r["media"]))


def series(linhas):
    """linhas da tabela cortes de dados/cortes.db. Só séries (id_serie preenchido), mais recentes primeiro."""
    gs = {}
    for r in linhas:
        if r.get("id_serie"):
            gs.setdefault(r["id_serie"], []).append(r)
    out = []
    for sid, ps in gs.items():
        ps.sort(key=lambda p: p.get("parte") or 0)
        titulo = re.sub(r"\s*\(PARTE \d+\)$", "", ps[0].get("titulo") or "")
        out.append({"id": sid, "titulo": titulo, "ultimo": max(p.get("data_post") or 0 for p in ps),
                    "partes": [{"parte": p.get("parte"), "views": p.get("views"), "link": p.get("link_tiktok")}
                               for p in ps]})
    return sorted(out, key=lambda s: -s["ultimo"])
