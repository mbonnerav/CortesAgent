"""AGENTE DE CORTES — roda em loop enquanto o PC estiver ligado.

Ciclo:
 1. Atualiza tendências do Brasil e adiciona como temas para testar
 2. Mede as views dos posts no TikTok e revisa temas (abandona fracos, expande fortes)
 3. Se a fila de cortes está baixa: escolhe tema -> acha vídeo -> baixa -> transcreve -> IA escolhe -> renderiza
 4. Se está no horário/limite: posta o melhor corte da fila (nunca abaixo de duracao.MIN_SEC)
 5. A cada serie.INTERVALO_VIEWS_H: corte com views >= VIEWS_PARTE2 (ou pedido nos comentários) ganha a próxima parte
"""
import sys, re, json, time, random, logging, shutil, traceback, datetime as dt
from pathlib import Path
from logging.handlers import RotatingFileHandler
import yaml

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from cortes.db import DB
from cortes import config, fontes, temas, render, postar, publicacao, duracao, serie
from cortes.ia import IA
from cortes.legenda import montar_descricao
from cortes.servicos.llm import IAEsgotada
from cortes.servicos import saude as saude_ia, avisos
from cortes.painel.acoes import Acoes
from cortes.painel.dados import Dados

PASTAS = {k: BASE / k for k in ("trabalho", "prontos", "postados", "logs", "dados")}
for p in PASTAS.values():
    p.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s", datefmt="%d/%m %H:%M",
                    handlers=[logging.StreamHandler(sys.stdout),
                              RotatingFileHandler(PASTAS["logs"] / "agente.log", maxBytes=3_000_000,
                                                  backupCount=3, encoding="utf-8")])
log = logging.getLogger("agente")


def carregar_cfg():
    cfg = config.carregar(BASE)
    cfg["_base"] = str(BASE)
    ff = shutil.which("ffmpeg") or next((str(p) for p in (BASE / "ffmpeg").rglob("ffmpeg.exe")), None)
    if not ff:
        raise SystemExit("ffmpeg não encontrado. Rode instalar.bat")
    cfg["_ffmpeg"] = ff
    cfg["_ffmpeg_dir"] = str(Path(ff).parent)
    import os
    if cfg["_ffmpeg_dir"].lower() not in os.environ.get("PATH", "").lower():
        os.environ["PATH"] = cfg["_ffmpeg_dir"] + os.pathsep + os.environ.get("PATH", "")  # yt-dlp precisa achar o ffmpeg
    config.validar(cfg)
    return cfg


def cortes_db():
    """dados/cortes.db: URL da fonte + timestamps de cada post (para a Parte 2/3)."""
    return serie.CortesDB(PASTAS["dados"] / "cortes.db")


def avisar_e_guardar(db, cfg):
    """Backup diário dos bancos e aviso no celular dos erros do painel (só se NTFY_TOPIC estiver no .env)."""
    if a_cada(db, "ult_backup", 24):
        try:
            Acoes(BASE).a_backup({})
        except Exception as e:
            log.warning("Backup automático falhou: %s", e)
    env = config.chaves_do_ambiente(BASE)
    topico, wa = env.get("NTFY_TOPIC", ""), avisos.whatsapp_do_env(env)
    if (topico or wa) and a_cada(db, "ult_avisos", 0.25):
        try:
            avisos.avisar_alertas(avisos.Avisador(db, topico, whatsapp=wa), Dados(BASE).alertas())
        except Exception as e:
            log.warning("Aviso no celular falhou: %s", e)


def a_cada(db, chave, horas):
    ult = db.get(chave, 0)
    if time.time() - ult >= horas * 3600:
        db.set(chave, time.time())
        return True
    return False


# ---------------------------------------------------------------- etapas
def atualizar_tendencias(db, cfg, ia):
    if cfg["agente"].get("foco"):
        return  # canal com foco fixo: não puxa assuntos aleatórios do Google Trends
    try:
        termos = fontes.buscar_tendencias(20)
        buscas = ia.curar_tendencias(termos)
        for t in buscas:
            db.add_tema(t, "tendencia", pai="Google Trends")
        log.info("Tendências filtradas pela IA: %s", ", ".join(buscas) or "nenhuma vale corte agora")
    except Exception as e:
        log.warning("Não consegui ler tendências: %s", e)
    # tendências velhas sem nenhum resultado saem depois de 3 dias
    limite = time.time() - 3 * 86400
    db.x("""UPDATE temas SET ativo=0, motivo_inativo='tendência expirou sem teste'
            WHERE tipo='tendencia' AND ativo=1 AND criado<?
            AND nome NOT IN (SELECT DISTINCT tema FROM cortes)""", limite)


def medir_views(db, cfg, ia):
    if not cfg["tiktok"].get("usuario") or "seu_usuario" in cfg["tiktok"]["usuario"]:
        return
    m = db.get("metricas", {}) or {}
    try:
        vids = fontes.views_tiktok(cfg)
    except Exception as e:
        m.update(erro=str(e)[:300], erro_em=time.time())
        db.set("metricas", m)
        if isinstance(e, fontes.FonteIndisponivel):
            log.info("Sem métricas do TikTok neste ciclo (o resto continua): %s", e)
        else:
            log.warning("Não consegui ler as views do TikTok: %s", e)
        return
    m.update(ok_em=time.time(), videos=len(vids))
    m.pop("erro", None)
    m.pop("erro_em", None)
    db.set("metricas", m)
    limite = time.time() - cfg["agente"]["horas_para_medir"] * 3600
    postados = db.q("SELECT * FROM cortes WHERE status='postado' AND postado<?", limite)
    usados = {r["tiktok_id"] for r in db.q("SELECT tiktok_id FROM cortes WHERE tiktok_id IS NOT NULL")}
    for c in postados:
        alvo = fontes.normalizar(c["legenda"])[:60]
        v = None
        if c["tiktok_id"]:
            v = next((x for x in vids if x["id"] == c["tiktok_id"]), None)
        if not v:
            v = next((x for x in vids if x["id"] not in usados and alvo[:40]
                      and alvo[:40] in fontes.normalizar(x["desc"])), None)
        if v and v["views"] is not None:
            usados.add(v["id"])
            db.x("UPDATE cortes SET tiktok_id=?, views=?, likes=?, medido=? WHERE id=?",
                 v["id"], v["views"], v["likes"], time.time(), c["id"])
    # re-mede os já medidos (views crescem)
    for x in vids:
        if x["id"] in usados and x["views"] is not None:
            db.x("UPDATE cortes SET views=?, likes=?, medido=? WHERE tiktok_id=?",
                 x["views"], x["likes"], time.time(), x["id"])
    # post sem confirmação que apareceu no perfil: confirma sozinho
    for c in db.q("SELECT * FROM cortes WHERE status='verificar'"):
        alvo = fontes.normalizar(c["legenda"])[:40]
        v = next((x for x in vids if x["id"] not in usados and alvo and alvo in fontes.normalizar(x["desc"])), None)
        if v:
            usados.add(v["id"])
            db.x("UPDATE cortes SET tiktok_id=?, status='confirmado' WHERE id=?", v["id"], c["id"])
    temas.revisar_temas(db, cfg, ia)
    relatorio(db)


def produzir_visual(db, cfg, ia, tema):
    """Vídeos de construção/timelapse (quase sem fala): do zero ao resultado final, acelerado."""
    try:
        cands = fontes.candidatos_por_tema(cfg, tema)
    except Exception as e:
        log.warning("Busca (visual) falhou para '%s': %s", tema, e)
        return
    vistos = {r["id"] for r in db.q("SELECT id FROM fontes")}
    cands = [c for c in cands if c["id"] not in vistos and not fontes.bloqueado(cfg, c["canal"])][:4]
    melhor, info_m, vel_m = None, None, -1
    for c in cands:
        try:
            info = fontes.info_completa(cfg, c["url"])
        except Exception:
            continue
        vel = fontes.velocidade(info)
        if vel >= cfg["agente"].get("min_views_dia", 5000) / 2 and vel > vel_m and 180 <= (info.get("duration") or 0) <= 3600:
            melhor, info_m, vel_m = c, info, vel
    if not melhor:
        log.info("Sem vídeo de construção bom para '%s'", tema)
        return
    v = melhor
    log.info("Fonte (visual): %s (%s, %.0f views/dia)", v["titulo"], v["canal"], vel_m)
    db.x("INSERT OR IGNORE INTO fontes VALUES(?,?,?,?,?,?,?,NULL)",
         v["id"], v["url"], v["titulo"], v["canal"], tema, "baixando", time.time())
    pasta = PASTAS["trabalho"] / v["id"]
    try:
        arq = fontes.baixar(cfg, v["url"], pasta)
        t = ia.titulo_visual(v["titulo"], tema)
        nome = f"{dt.datetime.now():%Y%m%d_%H%M}_{v['id']}_vis"
        saida = render.renderizar_visual(cfg["_ffmpeg"], arq, info_m.get("duration"), t.get("titulo", ""), cfg,
                                         PASTAS["prontos"], nome)
        desc = montar_descricao(t.get("legenda", ""), t.get("hashtags", ""), temas.hashtags_do_tema(cfg, tema), v["canal"])
        db.x("""INSERT INTO cortes(fonte,tema,arquivo,titulo,legenda,inicio,fim,nota,status,criado,revisao)
                VALUES(?,?,?,?,?,0,0,8,'fila',?,?)""", v["id"], tema, str(saida), t.get("titulo"), desc, time.time(),
             "modo visual (timelapse)")
        db.x("UPDATE fontes SET status='ok' WHERE id=?", v["id"])
        log.info("✅ Timelapse pronto: %s — %s", saida.name, t.get("titulo"))
    except Exception as e:
        log.error("Falha no modo visual %s: %s", v["url"], e)
        db.x("UPDATE fontes SET status='erro', erro=? WHERE id=?", str(e)[:500], v["id"])
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def produzir(db, cfg, ia):
    livre = ia.llm.livre_em("forte")
    if livre > time.time() + ia.llm.espera_max:
        if db.get("ia_aviso") != int(livre):  # avisa uma vez por pausa, não a cada minuto
            log.info("⏳ IAs fortes esgotadas até %s — produção espera (a fila continua postando)",
                     time.strftime("%H:%M", time.localtime(livre)))
            db.set("ia_aviso", int(livre))
        return
    tentados = set()
    for _ in range(3):  # se a busca de um tema falhar, segue para o próximo tema
        tema = temas.escolher_tema(db, cfg, excluir=tentados)
        if tema and tema in (cfg.get("temas_visuais") or []):
            return produzir_visual(db, cfg, ia, tema)
        if not tema:
            log.warning("Nenhum tema disponível (inativos ou pausados por falha).")
            return
        try:
            cands = fontes.candidatos_por_tema(cfg, tema)
            break
        except Exception as e:
            log.warning("Busca falhou para '%s': %s — tentando outro tema", tema, e)
            tentados.add(tema)
    else:
        log.warning("3 temas seguidos falharam na busca; tento de novo no próximo ciclo.")
        return
    vistos = {r["id"] for r in db.q("SELECT id FROM fontes")}
    cands = [c for c in cands if c["id"] not in vistos]
    if not cands:
        log.info("Sem vídeos novos para '%s'", tema)
        if not tema.startswith("http"):
            n = db.q("SELECT COUNT(*) n FROM fontes WHERE tema=?", tema)[0]["n"]
            if n == 0:
                db.x("UPDATE temas SET ativo=0, motivo_inativo='sem vídeos' WHERE nome=?", tema)
        return
    # escolhe a melhor fonte: bloqueia canais com direito de transmissão e mede a VELOCIDADE (views/dia)
    motivos = {}
    n_bloq = len(cands)
    cands = [c for c in cands if not fontes.bloqueado(cfg, c["canal"])][:6]
    if n_bloq - len(cands) > 0 and len(cands) < 6:
        motivos["canal bloqueado"] = n_bloq - len(cands)
    melhor, melhor_score, info_m = None, -1, None
    for c in cands:
        try:
            info = fontes.info_completa(cfg, c["url"])
        except Exception as e:
            log.info("Pulando %s: %s", c["url"], str(e)[:120])
            db.x("INSERT OR IGNORE INTO fontes VALUES(?,?,?,?,?,?,?,?)", c["id"], c["url"], c["titulo"],
                 c["canal"], tema, "erro", time.time(), str(e)[:300])
            motivos["erro ao abrir"] = motivos.get("erro ao abrir", 0) + 1
            continue
        if fontes.bloqueado(cfg, info.get("channel") or info.get("uploader")):
            motivos["canal bloqueado"] = motivos.get("canal bloqueado", 0) + 1
            continue
        if fontes.velocidade(info) < cfg["agente"].get("min_views_dia", 5000):
            motivos["poucas views/dia"] = motivos.get("poucas views/dia", 0) + 1
            continue  # vídeo frio: não vale cortar
        lang = (info.get("language") or "").lower()
        if lang and not lang.startswith("pt"):
            motivos["não é em português"] = motivos.get("não é em português", 0) + 1
            continue  # só vídeos falados em português
        ok, motivo = temas.fonte_combina(cfg, tema, " ".join([info.get("title") or "", (info.get("description") or "")[:600],
                                                             " ".join(info.get("tags") or [])]))
        if not ok:
            motivos[motivo] = motivos.get(motivo, 0) + 1
            continue  # vídeo de outro nicho (ex.: caça-fantasma real num tema de GTA)
        sc = fontes.velocidade(info) * (1.5 if info.get("heatmap") else 1.0)
        if sc > melhor_score:
            melhor, melhor_score, info_m = c, sc, info
    if not melhor:
        det = ", ".join(f"{n} {m}" for m, n in motivos.items())
        log.info("Nenhuma fonte boa para '%s'%s", tema, f" ({det})" if det else "")
        seca = db.get("tema_sem_fonte", {}) or {}
        seca[tema] = seca.get(tema, 0) + 1
        if seca[tema] >= 4:  # 4 buscas seguidas sem nada aproveitável: descansa o tema
            fontes.pausar(cfg, f"youtube:{tema}", 12, f"4 buscas seguidas sem vídeo bom ({det or 'sem candidatos'})")
            seca[tema] = 0
        db.set("tema_sem_fonte", seca)
        return
    seca = db.get("tema_sem_fonte", {}) or {}
    if seca.pop(tema, None) is not None:
        db.set("tema_sem_fonte", seca)
    v = melhor
    v["duracao"] = info_m.get("duration") or v["duracao"]
    if v["duracao"] and v["duracao"] > cfg["agente"]["video_fonte_max_min"] * 60 and not (fontes.picos(info_m) or fontes.picos_por_comentarios(cfg, v["url"], v["duracao"])):
        log.info("Vídeo longo demais sem mapa de replay, pulando: %s", v["titulo"])
        db.x("INSERT OR IGNORE INTO fontes VALUES(?,?,?,?,?,?,?,?)", v["id"], v["url"], v["titulo"],
             v["canal"], tema, "pulado", time.time(), "longo sem heatmap")
        return
    pk = fontes.picos(info_m)
    if not pk:
        try:
            pk = fontes.picos_por_comentarios(cfg, v["url"], v["duracao"])
            if pk:
                log.info("Melhores momentos pelos comentários com minutagem: %s",
                         ", ".join(f"{int(a // 60)}:{int(a % 60):02d}" for a, _, _ in pk))
        except Exception as e:
            log.info("Sem comentários com minutagem: %s", str(e)[:120])
    log.info("Fonte: %s (%s, %s views, %.0f views/dia, %d picos de replay)", v["titulo"], v["canal"],
             info_m.get("view_count"), melhor_score, len(pk))
    try:
        processar_fonte(db, cfg, ia, v, tema, pk)
    except IAEsgotada:
        return  # a fonte volta a ser candidata quando houver IA forte livre


def processar_fonte(db, cfg, ia, v, tema, pk):
    """Baixa, transcreve, IA escolhe, ajusta a duração, revisa e renderiza. Retorna um resumo por corte."""
    db.x("INSERT OR IGNORE INTO fontes VALUES(?,?,?,?,?,?,?,NULL)",
         v["id"], v["url"], v["titulo"], v["canal"], tema, "baixando", time.time())
    pasta = PASTAS["trabalho"] / v["id"]
    resumo = []
    try:
        try:
            arq = fontes.baixar_audio(cfg, v["url"], pasta)
            so_audio = True
        except Exception as e:
            log.info("Áudio separado falhou (%s), baixando vídeo inteiro", str(e)[:100])
            arq, so_audio = fontes.baixar(cfg, v["url"], pasta), False
        cache_video = {} if so_audio else {"full": arq}
        dur = v["duracao"] or 3600
        if pk:
            log.info("Transcrevendo só os %d trechos mais reassistidos...", len(pk))
            palavras = ia.transcrever(cfg["_ffmpeg"], arq, pasta, dur, janelas=[(a, b) for a, b, _ in pk])
        else:
            log.info("Transcrevendo (%.0f min)...", dur / 60)
            palavras = ia.transcrever(cfg["_ffmpeg"], arq, pasta, dur)
        log.info("IA escolhendo os melhores momentos...")
        cortes = ia.escolher_cortes(palavras, v["titulo"], tema, cfg["agente"]["cortes_por_video"], picos=pk)
        if not cortes:
            raise RuntimeError("IA não achou trechos bons o suficiente (nota abaixo da mínima)")
        st = "revisao" if cfg["tiktok"].get("aprovacao_manual", False) else "fila"
        V = serie.cfg_serie(cfg)[0]
        dmin = duracao.limites(cfg)[0]
        for i, c in enumerate(cortes):
            info = {"titulo": c.get("titulo"), "notas": c["notas"], "nota_ia": c["nota"],
                    "ia": c.get("ia"), "texto_topo": c.get("texto_topo")}
            resumo.append(info)
            det = " ".join(f"{k}={n:g}" for k, n in c["notas"].items())
            log.info("🧠 IA: %.1f–%.1fs nota %.1f (%s) — %s", c["inicio"], c["fim"], c["nota"], det, c.get("titulo"))
            # ----- duração: junta frases vizinhas (depois/antes, alternando) até ALVO_MIN -----
            orig_ini, orig_fim = c["inicio"], c["fim"]
            suspense = c["continua"] and serie.tem_continuacao(cfg, v["duracao"], c["fim"])
            aj = duracao.ajustar(palavras, c["inicio"], c["fim"], cfg, c["nota"])
            if not aj:
                info["resultado"] = f"descartado: não chega a {dmin}s nem juntando frases vizinhas"
                log.info("⏱️ '%s' %s", c.get("titulo"), info["resultado"])
                continue
            c["inicio"], c["fim"], dur_prev = aj
            log.info("⏱️ Duração: %.1f–%.1fs (IA) → %.1f–%.1fs (%.0fs no vídeo final)", orig_ini, orig_fim,
                     c["inicio"], c["fim"], dur_prev)
            tz = teaser_do_corte(palavras, c, orig_ini)
            abertura = " ".join(w["w"] for w in palavras if tz and tz[0] <= w["s"] and w["e"] <= tz[1] + 0.05)
            # ----- revisor de IA: só passa o que merece ir pro ar (e conserta início/fim) -----
            try:
                rv = ia.revisar(palavras, c["inicio"], c["fim"], c.get("titulo", ""), c.get("legenda", ""), tema,
                                v["titulo"], suspense, abertura)
            except IAEsgotada:
                raise  # sem IA forte para revisar: o corte espera (nunca aprova sem revisão)
            except Exception as e:
                rv = {"aprovar": False, "nota": 0, "motivo": f"revisor com erro: {e}"[:200]}
            crit = rv.get("criterios") or {}
            info["revisor"] = dict(crit, nota=rv.get("nota"))
            det = " ".join(f"{k[:3]}={v:g}" for k, v in crit.items())
            if not rv.get("aprovar"):
                info["resultado"] = f"revisor reprovou (nota {rv.get('nota')}): {rv.get('motivo')}"
                log.info("❌ Revisor reprovou '%s' (nota %s%s): %s", c.get("titulo"), rv.get("nota"),
                         f" | {det}" if det else "", rv.get("motivo"))
                continue
            if rv.get("ajustado"):
                aj = duracao.ajustar(palavras, rv["inicio"], rv["fim"], cfg, c["nota"])
                if aj:
                    log.info("✂️ Revisor ajustou o corte: %.1f–%.1fs → %.1f–%.1fs", c["inicio"], c["fim"], aj[0], aj[1])
                    c["inicio"], c["fim"], _ = aj
                    tz = teaser_do_corte(palavras, c, orig_ini)
            if (rv.get("titulo_melhor") or "").strip():
                c["titulo"] = rv["titulo_melhor"].strip().upper()
            nota = (float(rv.get("nota", c["nota"])) + c["nota"]) / 2
            a, b = c["inicio"], c["fim"]
            eh_serie = serie.tem_continuacao(cfg, v["duracao"], b)  # sobra vídeo na fonte -> "Parte 1"
            ck = dict(c, canal=v.get("canal") or "",
                      titulo=f"{c.get('titulo', '')} (PARTE 1)" if eh_serie else c.get("titulo", ""),
                      rotulo="PARTE 1" if eh_serie else "",
                      cta=serie.cta_video(cfg, 2) if eh_serie else None)
            nome = f"{dt.datetime.now():%Y%m%d_%H%M}_{v['id']}_{i}_1"
            vid, off = video_do_trecho(cfg, v, pasta, a - 1.0, b + 1.0, cache_video)
            ck2 = dict(ck, inicio=a - off, fim=b - off, teaser=(tz[0] - off, tz[1] - off) if tz else None)
            pal2 = [dict(w, s=w["s"] - off, e=w["e"] - off) for w in palavras if a - 2 <= w["s"] <= b + 2]
            saida = render.renderizar(cfg["_ffmpeg"], vid, pal2, ck2, cfg, PASTAS["prontos"], nome)
            dur_real = duracao.duracao_arquivo(cfg["_ffmpeg"], saida)
            info.update(titulo=ck["titulo"], inicio=round(a, 2), fim=round(b, 2), duracao=round(dur_real, 1),
                        teaser=bool(tz), parte1=eh_serie, arquivo=str(saida))
            if dur_real < dmin:
                saida.unlink(missing_ok=True)
                info["resultado"] = f"descartado: vídeo final com {dur_real:.0f}s (< {dmin}s)"
                log.info("⏱️ '%s' %s", ck["titulo"], info["resultado"])
                continue
            leg = c.get("legenda", "")
            if eh_serie:
                leg = f"PARTE 1 — {leg}\n{serie.chamada(cfg, 2)}"
            desc = montar_descricao(leg, c.get("hashtags", ""), temas.hashtags_do_tema(cfg, tema), v["canal"])
            (PASTAS["prontos"] / f"{nome}.txt").write_text(desc, encoding="utf-8")
            cid = db.x("""INSERT INTO cortes(fonte,tema,arquivo,titulo,legenda,inicio,fim,nota,status,criado,serie,parte,
                          total,revisao,dur_fonte,ia_modelos) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       v["id"], tema, str(saida), ck["titulo"], desc, a, b, nota, st, time.time(),
                       f"{v['id']}_{int(a)}" if eh_serie else None, 1 if eh_serie else None, 1 if eh_serie else None,
                       rv.get("motivo"), v["duracao"],
                       json.dumps({"escolha": c.get("ia"), "revisao": rv.get("ia")}))
            info.update(corte_id=cid, resultado="aprovado", nota_final=round(nota, 1), legenda=desc)
            log.info("✅ Aprovado e pronto: %s — %s (nota %.1f, %.0fs)%s", saida.name, ck["titulo"], nota, dur_real,
                     " [Parte 1]" if eh_serie else "")
        db.x("UPDATE fontes SET status='ok' WHERE id=?", v["id"])
    except IAEsgotada as e:
        if any(r.get("resultado") == "aprovado" for r in resumo):
            db.x("UPDATE fontes SET status='ok' WHERE id=?", v["id"])  # já rendeu corte: não refaz (evita duplicado)
            log.info("⏳ %s — restante de '%s' descartado", e, v["titulo"])
        else:
            db.x("DELETE FROM fontes WHERE id=?", v["id"])  # volta a ser candidata
            log.info("⏳ %s — '%s' fica para depois", e, v["titulo"])
        raise
    except Exception as e:
        log.error("Falha processando %s: %s", v["url"], e)
        db.x("UPDATE fontes SET status='erro', erro=? WHERE id=?", str(e)[:500], v["id"])
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    return resumo


def teaser_do_corte(palavras, c, orig_ini):
    """Gancho no meio vai para o começo (2-3s). Se juntamos frases ANTES do gancho, o gancho vira o teaser."""
    a, b = c["inicio"], c["fim"]
    tz = c.get("teaser")
    if tz and a + 4 <= tz[0] and tz[1] <= b:
        return tz
    if a < orig_ini - 4:
        ws = [w for w in palavras if w["s"] >= orig_ini - 0.2 and w["e"] <= orig_ini + 3.0]
        if ws and ws[-1]["e"] - ws[0]["s"] >= 1.2:
            return (ws[0]["s"] - 0.1, ws[-1]["e"] + 0.2)
    return None


def video_do_trecho(cfg, v, pasta, a, b, cache):
    """Vídeo só do trecho (rápido). Se falhar, baixa o vídeo inteiro uma vez. Retorna (arquivo, deslocamento)."""
    if "full" in cache:
        return cache["full"], 0.0
    try:
        return fontes.baixar_trecho(cfg, v["url"], pasta, a, b), max(0.0, a)
    except Exception as e:
        log.info("Download do trecho falhou (%s) — baixando vídeo inteiro", str(e)[:120])
        cache["full"] = fontes.baixar(cfg, v["url"], pasta)
        return cache["full"], 0.0


def postar_proximo(db, cfg):
    agora_id = db.get("postar_agora")
    if agora_id:
        db.set("postar_agora", None)
        fila = db.q("SELECT * FROM cortes WHERE id=? AND status IN ('fila','revisao')", agora_id)
        if fila:
            return _postar(db, cfg, fila[0], esperar=False)
    if db.get("pausar_postagem") or publicacao.em_espera(db) or not postar.pode_postar(db, cfg):
        return
    # alterna temas: pega o melhor corte do tema menos postado recentemente
    fila = db.q("SELECT * FROM cortes WHERE status='fila' ORDER BY nota DESC, criado")
    fila = [x for x in fila if temas.no_foco(cfg, x["tema"])]
    feitas = {(r["serie"], r["parte"]) for r in db.q(
        "SELECT serie, parte FROM cortes WHERE serie IS NOT NULL AND status IN ('postado','descartado')")}
    # parte N só sai depois da parte N-1
    fila = [x for x in fila if not x["serie"] or (x["parte"] or 1) == 1 or (x["serie"], x["parte"] - 1) in feitas]
    if not fila:
        return
    recentes = [r["tema"] for r in db.q("SELECT tema FROM cortes WHERE postado IS NOT NULL ORDER BY postado DESC LIMIT 2")]
    prior = [x for x in fila if x["nota"] >= 99]
    continua = sorted([x for x in fila if x["serie"] and (x["parte"] or 1) > 1], key=lambda x: x["parte"])
    ordem = prior + continua + [x for x in fila if x["tema"] not in recentes] + fila
    vistos = set()
    for c in ordem:
        if c["id"] in vistos:
            continue
        vistos.add(c["id"])
        if _postar(db, cfg, c) != "curto":  # curto demais: marca e tenta o próximo da fila
            return


def _postar(db, cfg, c, esperar=True):
    arq = Path(c["arquivo"])
    if not arq.exists():
        db.x("UPDATE cortes SET status='perdido' WHERE id=?", c["id"])
        return
    dmin = duracao.limites(cfg)[0]
    dur = duracao.duracao_arquivo(cfg["_ffmpeg"], arq)
    if dur < dmin:
        db.x("UPDATE cortes SET status='curto', erro=? WHERE id=?", f"{dur:.0f}s < {dmin}s: nunca é postado", c["id"])
        log.info("⏱️ '%s' tem %.0fs (< %ss) — nunca é postado", c["titulo"], dur, dmin)
        return "curto"
    if esperar:
        time.sleep(random.randint(0, 600))  # pequena variação para não parecer robô
    capa = None
    if (cfg.get("tiktok") or {}).get("capa", True):
        try:  # capa própria: selo "PARTE N" grande + título, legível na grade do perfil
            capa = render.gerar_capa(cfg["_ffmpeg"], arq, dur, c["titulo"], c["parte"] if c["serie"] else None)
        except Exception as e:
            log.warning("Não consegui gerar a capa (%s) — o TikTok vai usar o 1º quadro", e)
    try:
        log.info("Postando no TikTok: %s (%.0fs)%s", c["titulo"], dur, " com capa" if capa else "")
        postar.postar(cfg, arq, c["legenda"], capa=capa)
    except postar.PostagemIncerta as e:
        publicacao.registrar_incerto(db, c)
        log.warning("⚠️ '%s': %s. Marcado para VERIFICAR no painel; não vou repostar sozinho.", c["titulo"], e)
        return
    except Exception as e:
        r = publicacao.registrar_falha(db, c, e)
        log.error("Falha ao postar: %s", e)
        if r["status"] == "falhou":
            log.warning("⚠️ '%s' falhou %d vezes e saiu da fila (dá para tentar de novo no painel).",
                        c["titulo"], r["tentativas"])
        return
    finally:
        if capa:
            Path(capa).unlink(missing_ok=True)
    publicacao.zerar_espera(db)
    db.x("UPDATE cortes SET status='postado', postado=?, erro=NULL WHERE id=?", time.time(), c["id"])
    finalizar_post(db, cfg, c["id"])
    log.info("📤 Postado!")


def finalizar_post(db, cfg, corte_id):
    """Vídeo no ar: guarda os dados da série e só então apaga o arquivo do PC."""
    c = db.q("SELECT * FROM cortes WHERE id=?", corte_id)[0]
    # antes de apagar o vídeo do PC: guarda URL da fonte + timestamps (para baixar de novo e fazer a Parte 2)
    try:
        r = serie.registrar(cortes_db(), db, c, cfg)
        log.info("💾 cortes.db: %s %.1f–%.1fs parte %s%s", r["url_fonte"], r["inicio_seg"], r["fim_seg"],
                 r["parte"], f" (série {r['id_serie']})" if r["id_serie"] else "")
    except Exception as e:
        log.warning("Não salvei no cortes.db (%s) — mantendo o arquivo no PC", e)
        return
    if c["arquivo"]:  # já está no TikTok: apaga o arquivo para não ocupar espaço no PC
        arq = Path(c["arquivo"])
        for f in (arq, arq.with_suffix(".txt")):
            try:
                f.unlink()
            except OSError:
                pass
        db.x("UPDATE cortes SET arquivo=NULL WHERE id=?", c["id"])


def finalizar_confirmados(db, cfg):
    """Posts 'verificar' confirmados (pelo painel ou pelo perfil) viram 'postado'."""
    for c in db.q("SELECT id, titulo FROM cortes WHERE status='confirmado'"):
        db.x("UPDATE cortes SET status='postado', erro=NULL WHERE id=?", c["id"])
        publicacao.zerar_espera(db)
        finalizar_post(db, cfg, c["id"])
        log.info("📤 Post confirmado: %s", c["titulo"])


def relatorio(db):
    linhas = ["RELATÓRIO DE TEMAS — " + dt.datetime.now().strftime("%d/%m/%Y %H:%M"), ""]
    st = temas.stats_temas(db)
    for t in db.q("SELECT * FROM temas ORDER BY ativo DESC, nome"):
        vs = st.get(t["nome"], [])
        media = sum(vs) / len(vs) if vs else 0
        estado = "ATIVO" if t["ativo"] else f"ABANDONADO ({t['motivo_inativo']})"
        linhas.append(f"{estado:<45} | {t['tipo']:<9} | posts medidos: {len(vs):>3} | média views: {media:>9.0f} | {t['nome']}")
    (BASE / "RELATORIO.txt").write_text("\n".join(linhas), encoding="utf-8")


# ---------------------------------------------------------------- loop
def processar_pedidos(db):
    """Pedidos feitos no painel ('Cortar um vídeo'): roda o cortar_video.py, um por vez."""
    import subprocess
    lst = db.get("pedidos_corte", []) or []
    p = next((x for x in lst if x.get("status") == "aguardando"), None)
    if not p:
        return
    def salvar(**kw):
        cur = db.get("pedidos_corte", []) or []
        for x in cur:
            if x.get("id") == p["id"]:
                x.update(kw)
        db.set("pedidos_corte", cur)
    salvar(status="processando", msg="Cortando…", inicio_proc=time.time())
    log.info("🎯 Pedido do painel: %s", p["url"])
    cmd = [sys.executable, str(BASE / "cortar_video.py"), p["url"]]
    if p.get("inicio") is not None and p.get("fim") is not None:
        cmd += ["--inicio", str(p["inicio"]), "--fim", str(p["fim"])]
    if not p.get("postar", True):
        cmd.append("--so-gerar")
    try:
        r = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=1800)
        saida = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        ult = next((l for l in reversed(saida) if "✅" in l or "SystemExit" in l or "Error" in l
                    or "Não achei" in l or "Nada encontrado" in l), saida[-1] if saida else "")
        ult = re.sub(r"^\d+/\d+ \d+:\d+ \[\w+\] ", "", ult)
        if r.returncode == 0:
            salvar(status="pronto", msg=ult[:200])
        else:
            salvar(status="erro", msg=ult[:200] or f"código {r.returncode}")
            log.warning("Pedido do painel falhou: %s", ult[:200])
    except subprocess.TimeoutExpired:
        salvar(status="erro", msg="Demorou mais de 30 min — cancelado")
    except Exception as e:
        salvar(status="erro", msg=str(e)[:200])


def processar_pedidos_partes(db, cfg, ia):
    """Pedido do painel 'Fazer as próximas partes agora': gera Parte 2 (e 3) de um corte sem esperar a meta."""
    lst = db.get("pedidos_partes", []) or []
    p = next((x for x in lst if x.get("status") == "aguardando"), None)
    if not p:
        return

    def salvar(**kw):
        cur = db.get("pedidos_partes", []) or []
        for x in cur:
            if x.get("id") == p["id"]:
                x.update(kw)
        db.set("pedidos_partes", cur)
    salvar(status="processando")
    log.info("🎬 Pedido do painel: próximas partes do corte #%s até a PARTE %s", p["corte"], p.get("ate", 3))
    try:
        feitas = serie.gerar_partes(db, cortes_db(), cfg, ia, PASTAS, p["corte"], ate=p.get("ate", 3))
        salvar(status="pronto", msg=", ".join(f["titulo"] for f in feitas) or "nenhuma parte possível")
    except IAEsgotada as e:
        salvar(status="aguardando", msg=str(e))  # tenta de novo quando a IA forte voltar
        log.info("⏳ %s — próximas partes ficam para depois", e)
    except Exception as e:
        salvar(status="erro", msg=str(e)[:200])
        log.warning("Pedido de partes falhou: %s", e)


def rodar_avaliacao():
    """Teste do revisor sob demanda: existe dados/eval/RODAR_AVALIACAO -> roda avaliar_revisor.py."""
    import subprocess
    flag = PASTAS["dados"] / "eval" / "RODAR_AVALIACAO"
    if not flag.exists():
        return
    try:
        flag.unlink()
    except OSError:
        pass
    log.info("🧪 Avaliando o revisor (gabarito de cortes bons/ruins)...")
    try:
        r = subprocess.run([sys.executable, str(BASE / "avaliar_revisor.py")], cwd=str(BASE), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=1800)
        (PASTAS["dados"] / "eval" / "saida.txt").write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
        res = next((l for l in r.stdout.splitlines() if l.startswith("ACERTOS")), "terminou")
        log.info("🧪 Avaliação: %s", res)
    except Exception as e:
        log.warning("Avaliação do revisor falhou: %s", e)


def checar_ytdlp():
    """Avisa no log se o yt-dlp estiver velho (TikTok/YouTube mudam e versões antigas quebram)."""
    try:
        import yt_dlp.version as v
        ver = v.__version__
        data = dt.datetime.strptime(".".join(ver.split(".")[:3]), "%Y.%m.%d")
        idade = (dt.datetime.now() - data).days
        if idade > 30:
            log.warning("⚠️ yt-dlp %s tem %d dias — rode atualizar.bat (versão velha quebra TikTok/YouTube).", ver, idade)
        else:
            log.info("yt-dlp %s (%d dias) — ok.", ver, idade)
    except Exception as e:
        log.warning("Não consegui verificar a versão do yt-dlp: %s", e)
    if fontes.impersonate_alvo():
        log.info("Impersonate (curl_cffi) ativo nas chamadas do TikTok.")
    else:
        log.warning("curl_cffi não instalado: TikTok sem impersonate. Rode atualizar.bat.")


def auto_manutencao(db):
    """Roda ao iniciar: atualiza o downloader e reinicia o painel quando ele mudou. Sem você precisar fazer nada."""
    import subprocess, os
    # 1) yt-dlp velho ou sem curl_cffi -> atualiza (no máx. 1x a cada 12h) e reinicia para carregar
    try:
        import yt_dlp.version as v
        ver = v.__version__
        dias = (dt.datetime.now() - dt.datetime.strptime(".".join(ver.split(".")[:3]), "%Y.%m.%d")).days
    except Exception:
        ver, dias = "?", 999
    try:
        import curl_cffi  # noqa: F401
        tem_cffi = True
    except Exception:
        tem_cffi = False
    if (dias > 30 or not tem_cffi) and time.time() - (db.get("ult_auto_update", 0) or 0) > 12 * 3600:
        db.set("ult_auto_update", time.time())
        log.info("🔧 Atualizando o downloader (yt-dlp %s, %s)...", ver, "com curl_cffi" if tem_cffi else "instalando curl_cffi")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp[default,curl-cffi]"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            log.info("🔧 Downloader atualizado — reiniciando para carregar.")
            sys.exit(0)  # o iniciar.bat abre de novo em 30s
        log.warning("Não consegui atualizar o yt-dlp: %s", (r.stderr or r.stdout)[-300:])
    # 2) painel mudou desde a última vez (painel.py ou cortes/painel/*) -> reinicia o servidor do painel
    painel = BASE / "painel.py"
    versao_painel = max([painel.stat().st_mtime] + [f.stat().st_mtime for f in (BASE / "cortes" / "painel").rglob("*")
                                                     if f.is_file() and "__pycache__" not in f.parts]) \
        if painel.exists() else None
    if os.name == "nt" and painel.exists() and db.get("painel_mtime") != versao_painel:
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                 errors="replace").stdout
            pids = set()
            for l in out.splitlines():  # funciona com Windows em português (OUVINDO) ou inglês (LISTENING)
                c = l.split()
                if len(c) >= 5 and c[1].endswith(":8765") and c[2] in ("0.0.0.0:0", "[::]:0", "*:*"):
                    pids.add(c[-1])
            for pid in pids:
                if pid.isdigit() and int(pid) != os.getpid():
                    subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
            time.sleep(1)
            subprocess.Popen([sys.executable, str(painel), "--sem-abrir"], cwd=str(BASE),
                             creationflags=0x00000008 | 0x08000000,  # DETACHED_PROCESS | CREATE_NO_WINDOW
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            db.set("painel_mtime", versao_painel)
            log.info("🖥️ Painel atualizado e reiniciado: http://localhost:8765")
        except Exception as e:
            log.warning("Não consegui reiniciar o painel: %s", e)


def ligar_porta_de_ia(ia):
    """Porta única de IA (http://127.0.0.1:8767/v1) com a chave MBTAKE_API_KEY do .env. Mesmo rodízio do agente."""
    import threading
    from cortes.servicos import porta
    try:
        chave = config.garantir_chave_porta(BASE)
        srv = porta.servir(ia.llm, chave)
        threading.Thread(target=srv.serve_forever, daemon=True, name="porta-ia").start()
        log.info("🔌 Porta única de IA em http://127.0.0.1:%d/v1 (a chave está no painel, aba IAs)", porta.PORTA)
    except OSError as e:
        log.warning("Porta de IA indisponível (%s); o agente segue normalmente.", e)


def garantir_dependencias():
    import subprocess
    ok = subprocess.run([sys.executable, "-c", "import cv2; cv2.CascadeClassifier"], capture_output=True).returncode == 0
    if not ok:
        log.info("Instalando OpenCV 4 (detector de rosto)...")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--force-reinstall",
                        "opencv-python-headless>=4.9,<5"])


def main():
    garantir_dependencias()
    cfg = carregar_cfg()
    db = DB(PASTAS["dados"] / "agente.db")
    cortes_db()  # cria dados/cortes.db se não existir
    auto_manutencao(db)
    checar_ytdlp()
    ia = IA(cfg, db)
    ligar_porta_de_ia(ia)
    for t in (cfg.get("temas_iniciais") or []) + (cfg.get("temas_visuais") or []):
        db.add_tema(t, "inicial")
    for c in cfg.get("canais") or []:
        db.add_tema(c, "canal")
    db.x("UPDATE temas SET ativo=0, motivo_inativo='termo cru do Google Trends' WHERE tipo='tendencia' AND pai IS NULL AND ativo=1")
    # limpeza: vídeos já postados/descartados não precisam ficar no PC
    for pasta in (PASTAS["postados"], BASE / "descartados"):
        if pasta.exists():
            for f in pasta.iterdir():
                try:
                    f.unlink()
                except OSError:
                    pass
    flag = BASE / "LIMPAR_FILA.flag"
    if flag.exists():
        dest = BASE / "descartados"
        dest.mkdir(exist_ok=True)
        for r in db.q("SELECT id, arquivo FROM cortes WHERE status IN ('fila','revisao')"):
            for f in (Path(r["arquivo"] or ""), Path(r["arquivo"] or "").with_suffix(".txt")):
                if r["arquivo"] and f.exists():
                    shutil.move(str(f), dest / f.name)
            db.x("UPDATE cortes SET status='descartado' WHERE id=?", r["id"])
        flag.unlink()
        log.info("Fila antiga descartada (versão 2).")
    if cfg["agente"].get("foco"):
        fora = [r["id"] for r in db.q("SELECT id, tema FROM cortes WHERE status IN ('fila','revisao')")
                if not temas.no_foco(cfg, r["tema"])]
        for i in fora:
            db.x("UPDATE cortes SET status='pausado' WHERE id=?", i)
        if fora:
            log.info("Foco %s: %d cortes fora do foco saíram da fila (status 'pausado').", cfg["agente"]["foco"], len(fora))
    peds = db.get("pedidos_corte", []) or []
    for p in peds:
        if p.get("status") == "processando":
            p.update(status="aguardando", msg="")
    db.set("pedidos_corte", peds)
    log.info("🤖 Agente de cortes v2 iniciado. Encoder: %s",
             render.args_encoder(cfg["_ffmpeg"], cfg["video"]["encoder"])[1])
    once = "--uma-vez" in sys.argv
    while True:
        if (BASE / "REINICIAR.flag").exists():
            try:
                (BASE / "REINICIAR.flag").unlink()
            except OSError:
                pass
            log.info("Reiniciando para carregar atualização...")
            sys.exit(0)
        try:
            cfg = carregar_cfg()  # permite editar o config sem reiniciar
            if a_cada(db, "ult_tendencias", 6):
                atualizar_tendencias(db, cfg, ia)
            if a_cada(db, "ult_metricas", 1):
                medir_views(db, cfg, ia)
            if a_cada(db, "ult_series", (cfg.get("serie") or {}).get("INTERVALO_VIEWS_H", 2)):
                try:
                    serie.verificar(db, cortes_db(), cfg, ia, PASTAS)
                except Exception as e:
                    log.warning("Série (Parte 2/3) falhou: %s", e)
            finalizar_confirmados(db, cfg)
            if a_cada(db, "ult_saude_chaves", 24):
                try:
                    saude_ia.verificar_todas(ia.llm, db)
                except Exception as e:
                    log.warning("Não consegui conferir as chaves de IA: %s", e)
            avisar_e_guardar(db, cfg)
            processar_pedidos(db)
            rodar_avaliacao()
            postar_proximo(db, cfg)
            processar_pedidos_partes(db, cfg, ia)  # depois de postar: a Parte 1 sai antes das próximas
            fila = db.q("SELECT COUNT(*) n FROM cortes WHERE status IN ('fila','revisao')")[0]["n"]
            if fila < cfg["agente"]["fila_minima"] and not db.get("pausar_producao"):
                produzir(db, cfg, ia)
                postar_proximo(db, cfg)
            relatorio(db)
        except Exception:
            log.error("Erro no ciclo:\n%s", traceback.format_exc())
        if once:
            break
        espera = cfg["agente"]["intervalo_ciclo_min"] * 60
        fila = db.q("SELECT COUNT(*) n FROM cortes WHERE status IN ('fila','revisao')")[0]["n"]
        if fila < cfg["agente"]["fila_minima"] and not db.get("pausar_producao"):
            espera = 60  # fila baixa: continua produzindo logo
        fim_espera = time.time() + espera
        while time.time() < fim_espera and not db.get("postar_agora") and not (
                PASTAS["dados"] / "eval" / "RODAR_AVALIACAO").exists() and not any(
                p.get("status") == "aguardando" for p in (db.get("pedidos_corte", []) or []) + (db.get("pedidos_partes", []) or [])):
            if (BASE / "REINICIAR.flag").exists():
                break
            time.sleep(15)


if __name__ == "__main__":
    main()
