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


def nichos(cfg):
    """Nichos do canal (agente.nichos). Config antigo com 'foco' vira um nicho só. Vazio = tudo vale."""
    ag = cfg.get("agente") or {}
    if ag.get("nichos"):
        return ag["nichos"]
    foco = ag.get("foco") or []
    if not foco:
        return []
    grupos = [foco] if all(isinstance(g, str) for g in foco) else [g if isinstance(g, list) else [g] for g in foco]
    return [{"nome": "Foco", "peso": 1, "grupos": grupos}]


def _tem(t, palavras):
    return any(w.lower() in t for w in palavras or [])


def nicho_de(cfg, texto):
    """Primeiro nicho cujo cada grupo de palavras aparece no texto (e nenhuma palavra de 'excluir')."""
    ns = nichos(cfg)
    if not ns:
        return {"nome": "Geral", "peso": 1}
    t = (texto or "").lower()
    for n in ns:
        if all(_tem(t, g) for g in n.get("grupos") or []) and not _tem(t, n.get("excluir")):
            return n
    return None


def no_foco(cfg, texto):
    """True se o tema pertence a algum nicho do canal."""
    return nicho_de(cfg, texto) is not None


def sortear_nicho(cfg, disponiveis, rnd=random.random):
    """Sorteia um nicho pelo peso, só entre os que têm tema disponível agora."""
    ns = [n for n in nichos(cfg) if n["nome"] in disponiveis] or \
        ([{"nome": d, "peso": 1} for d in sorted(disponiveis)] if disponiveis else [])
    if not ns:
        return None
    total = sum(float(n.get("peso", 1)) for n in ns)
    x, acc = rnd() * total, 0.0
    for n in ns:
        acc += float(n.get("peso", 1))
        if x < acc:
            return n["nome"]
    return ns[-1]["nome"]


def fonte_combina(cfg, tema, texto_fonte):
    """O vídeo-fonte é do mesmo nicho do tema? (evita vídeo de caça-fantasma num tema de GTA, e vice-versa)"""
    n = nicho_de(cfg, tema)
    if not n or not (n.get("fonte_precisa") or n.get("excluir")):
        return True, ""
    t = (texto_fonte or "").lower()
    if n.get("fonte_precisa") and not _tem(t, n["fonte_precisa"]):
        return False, f"não é sobre {n['nome']}"
    if _tem(t, n.get("excluir")):
        return False, f"não é {n['nome']}"
    return True, ""


def hashtags_do_tema(cfg, tema):
    n = nicho_de(cfg, tema)
    return (n or {}).get("hashtags") or (cfg.get("tiktok") or {}).get("hashtags_fixas", "")


def escolher_tema(db, cfg, excluir=()):
    from cortes import fontes  # evita import circular
    ag = cfg["agente"]
    temas = [t for t in db.temas_ativos() if no_foco(cfg, t["nome"]) and t["nome"] not in excluir
             and not fontes.fonte_pausada(cfg, f"youtube:{t['nome']}")]
    if not temas:
        return None
    # primeiro o nicho (pelo peso), depois o tema dentro dele — senão o nicho com mais temas engole o outro
    por_nicho = {}
    for t in temas:
        por_nicho.setdefault(nicho_de(cfg, t["nome"])["nome"], []).append(t)
    nicho = sortear_nicho(cfg, set(por_nicho))
    temas = por_nicho.get(nicho, temas)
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
