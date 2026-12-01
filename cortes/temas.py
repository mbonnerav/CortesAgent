"""Escolha adaptativa de temas: insiste no que dá view, abandona o que não dá."""
import math, random, statistics, logging

log = logging.getLogger("temas")


def stats_temas(db):
    """views medidas por tema -> {tema: [views,...]}"""
    out = {}
    for r in db.q("SELECT tema, views FROM cortes WHERE views IS NOT NULL"):
        out.setdefault(r["tema"], []).append(r["views"])
    return out


def mediana_canal(st):
    todas = [v for vs in st.values() for v in vs]
    return statistics.median(todas) if todas else 0


def no_foco(cfg, texto):
    """True se o texto bate com o foco do canal (agente.foco no config). Sem foco = tudo vale."""
    foco = cfg.get("agente", {}).get("foco") or []
    t = (texto or "").lower()
    grupos = [g if isinstance(g, list) else [g] for g in foco]
    if foco and all(isinstance(g, str) for g in foco):
        grupos = [foco]  # lista simples: basta uma palavra
    # lista de listas: precisa bater uma palavra de CADA grupo
    return all(any(w.lower() in t for w in g) for g in grupos)


def escolher_tema(db, cfg, excluir=()):
    from cortes import fontes  # evita import circular
    ag = cfg["agente"]
    temas = [t for t in db.temas_ativos() if no_foco(cfg, t["nome"]) and t["nome"] not in excluir
             and not fontes.fonte_pausada(cfg, f"youtube:{t['nome']}")]
    if not temas:
        return None
    st = stats_temas(db)
    novos = [t for t in temas if len(st.get(t["nome"], [])) < ag["posts_para_julgar_tema"]]
    # temas com posts ainda não medidos também contam como "em teste"
    pend = {r["tema"]: r["n"] for r in db.q(
        "SELECT tema, COUNT(*) n FROM cortes WHERE views IS NULL AND status IN ('fila','postado') GROUP BY tema")}

    if novos and (random.random() < ag["chance_explorar"] or len(st) == 0):
        # prioriza temas em teste que não têm muitos cortes pendentes ainda
        novos.sort(key=lambda t: (pend.get(t["nome"], 0), t["tipo"] != "tendencia", random.random()))
        escolhido = novos[0]["nome"]
        log.info("Explorando tema: %s", escolhido)
        return escolhido

    # UCB sobre log(views): equilibra "o que funciona" com "dar chance"
    total = sum(len(v) for v in st.values()) or 1
    melhor, melhor_score = None, -1
    for t in temas:
        vs = st.get(t["nome"])
        if not vs:
            continue
        media = sum(math.log1p(v) for v in vs) / len(vs)
        score = media + 1.2 * math.sqrt(math.log(total + 1) / len(vs))
        if score > melhor_score:
            melhor, melhor_score = t["nome"], score
    if melhor is None:
        melhor = random.choice(temas)["nome"]
    log.info("Insistindo no tema que performa: %s", melhor)
    return melhor


def revisar_temas(db, cfg, ia=None):
    """Desativa temas fracos e expande temas fortes em subtemas."""
    ag = cfg["agente"]
    st = stats_temas(db)
    med = mediana_canal(st)
    if med <= 0:
        return
    ja_expandidos = set(db.get("expandidos", []))
    for t in db.temas_ativos():
        vs = st.get(t["nome"], [])
        if len(vs) < ag["posts_para_julgar_tema"]:
            continue
        media = statistics.mean(vs[-6:])  # olha os mais recentes
        if media < 0.4 * med and t["tipo"] != "canal":
            db.x("UPDATE temas SET ativo=0, motivo_inativo=? WHERE id=?",
                 f"média {media:.0f} views vs mediana {med:.0f}", t["id"])
            log.info("Abandonando tema fraco: %s (%.0f views médias)", t["nome"], media)
        elif media > 1.5 * med and t["nome"] not in ja_expandidos and ia:
            try:
                subs = ia.subtemas(t["nome"])
                for s in subs:
                    db.add_tema(s, "derivado", pai=t["nome"])
                ja_expandidos.add(t["nome"])
                db.set("expandidos", sorted(ja_expandidos))
                log.info("Tema forte '%s' -> novos subtemas: %s", t["nome"], subs)
            except Exception as e:
                log.warning("Falha ao expandir tema: %s", e)
