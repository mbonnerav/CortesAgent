"""Série Parte 1 / 2 / 3 automática.

dados/cortes.db guarda um registro por vídeo postado, gravado ANTES de apagar o arquivo do PC
(URL da fonte + timestamps), para baixar de novo e fazer a continuação.
A cada INTERVALO_VIEWS_H, por até JANELA_H depois de postar: views >= VIEWS_PARTE2, ou comentário pedindo
("parte N" / "continua") -> gera a próxima parte a partir de fim_seg e coloca na frente da fila.
parte2_feita = a PRÓXIMA parte desta já foi gerada (na Parte 2 significa "Parte 3 feita").
"""
import sqlite3, time, re, logging, shutil, datetime as dt
from pathlib import Path
from cortes import fontes, render, duracao
from cortes.legenda import montar_descricao
from cortes.servicos.llm import IAEsgotada

log = logging.getLogger("serie")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cortes(
  id INTEGER PRIMARY KEY, url_fonte TEXT, inicio_seg REAL, fim_seg REAL, parte INTEGER, id_serie TEXT,
  link_tiktok TEXT, data_post REAL, views INTEGER, parte2_feita INTEGER DEFAULT 0,
  corte_id INTEGER UNIQUE, tiktok_id TEXT, titulo TEXT, tema TEXT, canal TEXT, dur_fonte REAL,
  tentativas INTEGER DEFAULT 0, obs TEXT, verificado_em REAL);
"""


class CortesDB:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)
        self.c.commit()

    def q(self, sql, *a):
        return self.c.execute(sql, a).fetchall()

    def x(self, sql, *a):
        cur = self.c.execute(sql, a)
        self.c.commit()
        return cur.lastrowid


def cfg_serie(cfg):
    s = cfg.get("serie") or {}
    return (s.get("VIEWS_PARTE2", 250), s.get("MAX_PARTES", 3), s.get("JANELA_H", 72), s.get("RECAP_SEC", 2.5),
            s.get("RESTANTE_MIN_SEC", 61))


def chamada(cfg, parte_seguinte):
    """Frase da legenda que promete a próxima parte. A meta é em curtidas: curtida pesa mais no algoritmo
    e é algo que o público consegue fazer na hora (ver docs/decisoes/ADR-005)."""
    n = (cfg.get("serie") or {}).get("CURTIDAS_PARTE2", 10)
    return f"❤️ Bateu {n} curtidas, sai a PARTE {parte_seguinte}!"


def cta_video(cfg, parte_seguinte):
    """Texto que aparece DENTRO do vídeo no fim (mesma meta da legenda)."""
    n = (cfg.get("serie") or {}).get("CURTIDAS_PARTE2", 10)
    return f"{n} CURTIDAS = PARTE {parte_seguinte}"


def gerar_partes(db, cdb, cfg, ia, pastas, corte_id, ate=3):
    """Gera AGORA as próximas partes de um corte (sem esperar a meta), uma depois da outra, até a parte 'ate'.
    Cada parte continua de onde a anterior terminou. Para na primeira que não der (vídeo acabou, curta demais)."""
    feitas = []
    while True:
        c = db.q("SELECT * FROM cortes WHERE id=?", corte_id)
        if not c:
            break
        r = registrar(cdb, db, c[0], cfg)
        if (r["parte"] or 1) >= ate:
            break
        g = gerar_proxima(db, cdb, cfg, ia, r, pastas, "pedido no painel")
        if not g:
            break
        feitas.append(g)
        corte_id = g["corte_id"]
    return feitas


def motivo_meta(cfg, views, likes):
    """A próxima parte sai quando bate a meta de curtidas (prometida na legenda) ou a de views."""
    s = cfg.get("serie") or {}
    L, V = s.get("CURTIDAS_PARTE2", 10), s.get("VIEWS_PARTE2", 250)
    if (likes or 0) >= L:
        return f"{likes} curtidas (meta {L})"
    if (views or 0) >= V:
        return f"{views} views (meta {V})"
    return None


def tem_continuacao(cfg, dur_fonte, fim):
    """Sobra vídeo suficiente na fonte depois do corte para uma próxima parte?"""
    return bool(dur_fonte) and dur_fonte - fim >= cfg_serie(cfg)[4]


def link(cfg, tiktok_id):
    return f"https://www.tiktok.com/@{cfg['tiktok']['usuario'].lstrip('@')}/video/{tiktok_id}" if tiktok_id else None


def registrar(cdb, db, c, cfg, data_post=None):
    """Salva URL da fonte + timestamps do corte c (linha de agente.db). Chamado antes de apagar o vídeo."""
    f = db.q("SELECT * FROM fontes WHERE id=?", c["fonte"])
    f = f[0] if f else None
    cdb.x("INSERT OR IGNORE INTO cortes(corte_id) VALUES(?)", c["id"])
    cdb.x("""UPDATE cortes SET url_fonte=?, inicio_seg=?, fim_seg=?, parte=?, id_serie=?, data_post=?, titulo=?,
             tema=?, canal=?, dur_fonte=?, tiktok_id=COALESCE(?, tiktok_id), link_tiktok=COALESCE(?, link_tiktok)
             WHERE corte_id=?""",
          f["url"] if f else None, c["inicio"], c["fim"], c["parte"] or 1, c["serie"],
          data_post or time.time(), c["titulo"], c["tema"], f["canal"] if f else None, c["dur_fonte"],
          c["tiktok_id"], link(cfg, c["tiktok_id"]), c["id"])
    return cdb.q("SELECT * FROM cortes WHERE corte_id=?", c["id"])[0]


def sincronizar(cdb, db, cfg):
    """Copia views/tiktok_id que o medir_views leu do perfil (agente.db) para o cortes.db."""
    for r in cdb.q("SELECT id, corte_id FROM cortes WHERE corte_id IS NOT NULL"):
        c = db.q("SELECT tiktok_id, views FROM cortes WHERE id=?", r["corte_id"])
        if c and c[0]["tiktok_id"]:
            cdb.x("UPDATE cortes SET tiktok_id=?, link_tiktok=?, views=COALESCE(?, views) WHERE id=?",
                  c[0]["tiktok_id"], link(cfg, c[0]["tiktok_id"]), c[0]["views"], r["id"])


def pedidos(cfg, tiktok_id, prox):
    """Comentários pedindo a próxima parte ('parte 2', 'continua'...)."""
    pede = re.compile(rf"parte\s*{prox}|part\s*{prox}|continua|cad[eê] o resto|quero ver o resto|"
                      rf"{'segunda' if prox == 2 else 'terceira'} parte", re.I)
    coms = fontes.comentarios_tiktok(cfg, tiktok_id, 200)
    return sum(1 for c in coms if pede.search(c.get("text") or ""))


def verificar(db, cdb, cfg, ia, pastas, ler_comentarios=True):
    """Roda a cada INTERVALO_VIEWS_H. Retorna a lista de partes geradas."""
    V, max_p, janela, _, _ = cfg_serie(cfg)
    sincronizar(cdb, db, cfg)
    rows = cdb.q("""SELECT * FROM cortes WHERE id_serie IS NOT NULL AND parte2_feita=0 AND parte<? AND data_post>?
                    AND tentativas<3 ORDER BY COALESCE(views, 0) DESC""", max_p, time.time() - janela * 3600)
    geradas = []
    for r in rows:
        if not tem_continuacao(cfg, r["dur_fonte"], r["fim_seg"]):
            continue
        origem = db.q("SELECT likes FROM cortes WHERE id=?", r["corte_id"]) if r["corte_id"] else []
        likes = origem[0]["likes"] if origem else None
        motivo = motivo_meta(cfg, r["views"], likes)
        if not motivo and ler_comentarios and r["tiktok_id"]:
            try:
                n = pedidos(cfg, r["tiktok_id"], r["parte"] + 1)
                if n:
                    motivo = f"{n} comentário(s) pedindo a parte {r['parte'] + 1}"
            except Exception as e:
                log.info("Comentários do TikTok %s indisponíveis: %s", r["tiktok_id"], str(e)[:150])
        cdb.x("UPDATE cortes SET verificado_em=? WHERE id=?", time.time(), r["id"])
        if not motivo:
            continue
        log.info("🔥 '%s' (parte %d) — %s: gerando a PARTE %d a partir de %.1fs", r["titulo"], r["parte"], motivo,
                 r["parte"] + 1, r["fim_seg"])
        try:
            g = gerar_proxima(db, cdb, cfg, ia, r, pastas, motivo)
        except IAEsgotada:
            raise  # não conta como tentativa: a parte é gerada quando houver IA forte
        except Exception as e:
            cdb.x("UPDATE cortes SET tentativas=tentativas+1, obs=? WHERE id=?", f"erro: {e}"[:300], r["id"])
            log.warning("Parte %d falhou (tentativa %d/3): %s", r["parte"] + 1, r["tentativas"] + 1, e)
            continue
        if g:
            geradas.append(g)
        if len(geradas) >= 2:  # cada parte é pesada (download + transcrição); o resto fica para a próxima rodada
            break
    return geradas


def gerar_proxima(db, cdb, cfg, ia, r, pastas, motivo):
    V, max_p, _, recap, _ = cfg_serie(cfg)
    dmin, _, _, dmax, _ = duracao.limites(cfg)
    parte = r["parte"] + 1
    c = db.q("SELECT * FROM cortes WHERE id=?", r["corte_id"])
    c = c[0] if c else None
    ini = r["fim_seg"]
    a = max(0.0, ini - recap - 3)
    b = ini + dmax * 1.5 + 20  # sobra para a IA e para os silêncios que saem
    if r["dur_fonte"]:
        b = min(b, r["dur_fonte"])
    pasta = Path(pastas["trabalho"]) / f"parte{parte}_{r['id']}"
    try:
        try:
            arq, off = fontes.baixar_trecho(cfg, r["url_fonte"], pasta, a, b), a
        except Exception as e:
            log.info("Download do trecho falhou (%s) — baixando vídeo inteiro", str(e)[:120])
            arq, off = fontes.baixar(cfg, r["url_fonte"], pasta), 0.0
        pal = ia.transcrever(cfg["_ffmpeg"], arq, pasta, b - off, janelas=[(a - off, b - off)])
        pal = [dict(w, s=w["s"] + off, e=w["e"] + off) for w in pal]  # tempos absolutos da fonte
        titulo_fonte = (db.q("SELECT titulo FROM fontes WHERE url=?", r["url_fonte"]) or [{"titulo": ""}])[0]["titulo"]
        ks = ia.escolher_cortes(pal, titulo_fonte or "", r["tema"] or "", 1, inicio_fixo=ini, parte=parte)
        if not ks:
            raise RuntimeError("IA não devolveu a continuação")
        k = ks[0]
        aj = duracao.ajustar(pal, ini, k["fim"], cfg, nota=k["nota"], fixo_inicio=True)
        if not aj:
            cdb.x("UPDATE cortes SET tentativas=3, obs=? WHERE id=?",
                  f"parte {parte}: continuação não chega a {dmin}s", r["id"])
            log.info("Parte %d descartada: continuação não chega a %ss", parte, dmin)
            return None
        _, fim, _ = aj
        # recapitulação: começa com as últimas palavras da parte anterior (2-3s)
        rs = [w for w in pal if w["s"] >= ini - recap - 0.3 and w["e"] <= ini + 0.1]
        inicio = max(0.0, rs[0]["s"] - 0.1) if rs else max(0.0, ini - recap)
        tz = k.get("teaser")
        mais = parte < max_p and tem_continuacao(cfg, r["dur_fonte"], fim)
        base = re.sub(r"\s*\(PARTE \d+\)$", "", (c["titulo"] if c else r["titulo"]) or "")
        titulo = f"{base} (PARTE {parte})"
        corte = {"inicio": inicio - off, "fim": fim - off, "titulo": titulo, "rotulo": f"PARTE {parte}",
                 "texto_topo": k.get("texto_topo") or "O QUE ACONTECEU DEPOIS...",
                 "teaser": (tz[0] - off, tz[1] - off) if tz else None,
                 "destaques": k.get("destaques") or [], "nicho": k.get("nicho"), "canal": r["canal"] or "",
                 "cta": cta_video(cfg, parte + 1) if mais else None}
        pal2 = [dict(w, s=w["s"] - off, e=w["e"] - off) for w in pal]
        nome = f"{dt.datetime.now():%Y%m%d_%H%M}_{(c['fonte'] if c else 'x')}_parte{parte}"
        saida = render.renderizar(cfg["_ffmpeg"], arq, pal2, corte, cfg, pastas["prontos"], nome)
        dur_real = duracao.duracao_arquivo(cfg["_ffmpeg"], saida)
        if dur_real < dmin:
            saida.unlink(missing_ok=True)
            cdb.x("UPDATE cortes SET tentativas=3, obs=? WHERE id=?", f"parte {parte}: {dur_real:.0f}s < {dmin}s", r["id"])
            return None
        anteriores = "Parte 1" if parte == 2 else " e ".join(f"Parte {n}" for n in range(1, parte))
        leg = f"PARTE {parte} — {k.get('legenda', '')}\n👆 {anteriores} no perfil"
        if mais:
            leg += "\n" + chamada(cfg, parte + 1)
        from cortes.temas import hashtags_do_tema
        desc = montar_descricao(leg, k.get("hashtags", ""), hashtags_do_tema(cfg, r["tema"] or ""), r["canal"])
        (Path(pastas["prontos"]) / f"{nome}.txt").write_text(desc, encoding="utf-8")
        st = "revisao" if cfg["tiktok"].get("aprovacao_manual", False) else "fila"
        novo_id = db.x("""INSERT INTO cortes(fonte,tema,arquivo,titulo,legenda,inicio,fim,nota,status,criado,serie,parte,
                          total,revisao,dur_fonte) VALUES(?,?,?,?,?,?,?,99,?,?,?,?,?,?,?)""",
                       c["fonte"] if c else None, r["tema"], str(saida), titulo, desc, inicio, fim, st, time.time(),
                       r["id_serie"], parte, parte, f"parte {parte} automática ({motivo})", r["dur_fonte"])
        cdb.x("UPDATE cortes SET parte2_feita=1, obs=? WHERE id=?", f"parte {parte} gerada: {motivo}", r["id"])
        log.info("✅ PARTE %d pronta e na frente da fila: %s (%.0fs, começa em %.1fs com recap, continua de %.1fs)",
                 parte, titulo, dur_real, inicio, ini)
        return {"corte_id": novo_id, "parte": parte, "titulo": titulo, "inicio_render": inicio, "continua_de": ini,
                "fim": fim, "duracao": dur_real, "notas": k["notas"], "nota": k["nota"], "arquivo": str(saida),
                "legenda": desc, "teaser": bool(tz)}
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
