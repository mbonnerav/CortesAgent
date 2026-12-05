"""Monta a descrição do post do TikTok num lugar só: legenda + hashtags (sem repetir) + crédito do canal."""


def _tags(*grupos):
    vistas, out = set(), []
    for g in grupos:
        for t in (g or "").split():
            t = t if t.startswith("#") else "#" + t
            if len(t) > 1 and t.lower() not in vistas:
                vistas.add(t.lower())
                out.append(t)
    return out


def montar_descricao(legenda, hashtags_ia, hashtags_fixas, canal):
    desc = (legenda or "").strip()
    tags = _tags(hashtags_ia, hashtags_fixas)
    if tags:
        desc += "\n\n" + " ".join(tags)
    if canal:
        desc += f"\n📺 Crédito: {canal}"
    return desc
