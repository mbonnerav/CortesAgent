"""Tudo que o painel LÊ: estado do agente, fila, resultados, temas, IAs, saúde, registro.

Só leitura (as mudanças ficam em acoes.py). Cada função devolve dados prontos para virar JSON.
O banco é o mesmo do agente (dados/agente.db) + dados/cortes.db (séries).
"""
import datetime as dt
import json
import re
import sqlite3
import statistics
import time
from pathlib import Path

import yaml

from cortes import config as cfg_mod
from cortes.painel import config_editor
from cortes.painel.etapa import ETAPAS, etapa_atual
from cortes.painel.resultados import por_ia, series


class Dados:
    def __init__(self, base):
        self.base = Path(base)
        self.db = self.base / "dados" / "agente.db"
        self.cdb = self.base / "dados" / "cortes.db"
        self.log_path = self.base / "logs" / "agente.log"

    # ------------------------------------------------------------ base
    def cfg(self):
        try:
            from cortes import config
            return config.carregar(self.base)
        except Exception:
            try:
                return yaml.safe_load((self.base / "config.yaml").read_text(encoding="utf-8")) or {}
            except Exception:
                return {}

    def q(self, sql, *a, banco=None):
        con = sqlite3.connect(banco or self.db, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, a).fetchall()]
        finally:
            con.close()

    def um(self, sql, *a):
        r = self.q(sql, *a)
        return next(iter(r[0].values())) if r else None

    def estado_db(self, k, padrao=None):
        r = self.q("SELECT valor FROM estado WHERE chave=?", k)
        return json.loads(r[0]["valor"]) if r else padrao

    def linhas_log(self, n=3000):
        if not self.log_path.exists():
            return []
        ls = self.log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-n:]
        return [re.sub(r"\x1b\[[0-9;]*m", "", l) for l in ls]

    # ------------------------------------------------------------ topo e "Agora"
    def hoje_iso(self):
        return dt.date.today().isoformat()

    def agente_vivo(self):
        if not self.log_path.exists():
            return False
        return time.time() - self.log_path.stat().st_mtime < 45 * 60

    def resumo(self):
        """Barra do topo: está rodando? em que etapa? controles ligados?"""
        c = self.cfg()
        tk = c.get("tiktok") or {}
        e = etapa_atual(self.linhas_log(400), time.time())
        hoje = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
        return {
            "vivo": self.agente_vivo(), "etapa": e, "etapas": ETAPAS,
            "usuario": tk.get("usuario", ""),
            "producao": not bool(self.estado_db("pausar_producao")),
            "postagem": not bool(self.estado_db("pausar_postagem")) and bool(tk.get("postar_automatico", True)),
            "postar_automatico": bool(tk.get("postar_automatico", True)),
            "aprovacao_manual": bool(tk.get("aprovacao_manual", False)),
            "proximo_post": self.proximo_post(c),
            "numeros": {
                "fila": self.um("SELECT COUNT(*) FROM cortes WHERE status='fila'"),
                "revisao": self.um("SELECT COUNT(*) FROM cortes WHERE status='revisao'"),
                "hoje": self.um("SELECT COUNT(*) FROM cortes WHERE postado>=?", hoje),
                "max_dia": tk.get("max_posts_por_dia", 3),
                "postados": self.um("SELECT COUNT(*) FROM cortes WHERE status='postado'"),
                "media_views": round(self.um("SELECT AVG(views) FROM cortes WHERE views IS NOT NULL") or 0),
            },
        }

    def proximo_post(self, c):
        tk = c.get("tiktok") or {}
        if not tk.get("postar_automatico", True) or self.estado_db("pausar_postagem"):
            return {"quando": None, "motivo": "Postagem desligada"}
        agora = dt.datetime.now()
        hoje = dt.datetime.combine(agora.date(), dt.time()).timestamp()
        n_hoje = self.um("SELECT COUNT(*) FROM cortes WHERE postado>=?", hoje)
        ult = self.um("SELECT MAX(postado) FROM cortes") or 0
        cand = max(agora.timestamp(), ult + tk.get("intervalo_min_entre_posts_h", 3) * 3600)
        d = dt.datetime.fromtimestamp(cand)
        ini, fim = tk.get("horario_inicio", 9), tk.get("horario_fim", 23)
        if n_hoje >= tk.get("max_posts_por_dia", 3) or d.hour >= fim:
            amanha = dt.datetime.combine(agora.date() + dt.timedelta(days=1), dt.time(ini))
            d = max(amanha, d)
        elif d.hour < ini:
            d = d.replace(hour=ini, minute=0)
        motivo = ""
        if not self.um("SELECT 1 FROM cortes WHERE status='fila' LIMIT 1"):
            motivo = "Esperando você aprovar um corte" if self.um(
                "SELECT 1 FROM cortes WHERE status='revisao' LIMIT 1") else "Fila vazia — esperando cortes"
        prox = self.q("SELECT id, titulo FROM cortes WHERE status='fila' ORDER BY nota DESC, criado LIMIT 1")
        return {"quando": d.timestamp(), "motivo": motivo, "corte": prox[0] if prox else None}

    def hoje(self):
        tk = self.cfg().get("tiktok") or {}
        ini0 = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
        return {"inicio": tk.get("horario_inicio", 9), "fim": tk.get("horario_fim", 23),
                "max": tk.get("max_posts_por_dia", 3),
                "posts": self.q("SELECT id,titulo,postado,views FROM cortes WHERE postado>=? ORDER BY postado", ini0)}

    # ------------------------------------------------------------ fila
    def fila(self):
        rows = self.q("""SELECT id, tema, titulo, legenda, nota, inicio, fim, criado, erro, status, serie, parte,
                                ia_modelos, revisao FROM cortes WHERE status IN ('fila','revisao','verificar','falhou')
                         ORDER BY status IN ('verificar','falhou') DESC, status='revisao' DESC, nota DESC, criado""")
        for r in rows:
            r["ia"] = _json(r.pop("ia_modelos"))
            r["duracao"] = round((r["fim"] or 0) - (r["inicio"] or 0))
        return rows

    def pedidos(self):
        return list(reversed(self.estado_db("pedidos_corte", []) or []))[:15]

    # ------------------------------------------------------------ resultados
    def postados(self, n=60):
        rows = self.q("""SELECT id, tema, titulo, postado, views, likes, tiktok_id, nota, parte, ia_modelos
                         FROM cortes WHERE status='postado' ORDER BY postado DESC LIMIT ?""", n)
        usuario = (self.cfg().get("tiktok") or {}).get("usuario", "")
        for r in rows:
            r["ia"] = _json(r.pop("ia_modelos"))
            r["link"] = f"https://www.tiktok.com/@{usuario}/video/{r['tiktok_id']}" if r["tiktok_id"] else None
        return rows

    def resultados(self):
        medidos = self.q("SELECT tema, views, postado, ia_modelos FROM cortes WHERE views IS NOT NULL")
        por_tema = {}
        por_hora = {}
        for r in medidos:
            por_tema.setdefault(r["tema"], []).append(r["views"])
            if r["postado"]:
                por_hora.setdefault(dt.datetime.fromtimestamp(r["postado"]).hour, []).append(r["views"])
        try:
            ser = series(self.q("SELECT * FROM cortes", banco=self.cdb)) if self.cdb.exists() else []
        except sqlite3.Error:
            ser = []
        vs = [r["views"] for r in medidos]
        return {
            "total": {"posts": len(vs), "views": sum(vs), "media": round(statistics.mean(vs)) if vs else 0,
                      "melhor": max(vs) if vs else 0,
                      "acima_250": sum(v >= 250 for v in vs)},
            "por_tema": sorted([{"tema": t, "posts": len(v), "media": round(statistics.mean(v))}
                                for t, v in por_tema.items()], key=lambda x: -x["media"]),
            "por_hora": [{"hora": h, "posts": len(v), "media": round(statistics.mean(v))}
                         for h, v in sorted(por_hora.items())],
            "por_ia": por_ia(medidos),
            "series": ser[:15],
            "por_dia": self.por_dia(),
        }

    def por_dia(self, dias=30):
        """Posts medidos por dia de postagem: quantos, views somadas e média (últimos `dias`)."""
        corte = time.time() - dias * 86400
        acc = {}
        for r in self.q("SELECT postado, views FROM cortes WHERE views IS NOT NULL AND postado>=?", corte):
            d = dt.date.fromtimestamp(r["postado"]).isoformat()
            acc.setdefault(d, []).append(r["views"])
        return [{"dia": d, "posts": len(v), "views": sum(v), "media": round(sum(v) / len(v))}
                for d, v in sorted(acc.items())]

    # ------------------------------------------------------------ agenda, alertas, backups
    def agenda(self, dias=5):
        """Horários previstos dos próximos posts (mesma regra do agente) com o corte que sairia em cada um."""
        c = self.cfg().get("tiktok") or {}
        if not c.get("postar_automatico", True) or self.estado_db("pausar_postagem"):
            return {"ligada": False, "slots": []}
        ini, fim = c.get("horario_inicio", 9), c.get("horario_fim", 23)
        por_dia, gap = c.get("max_posts_por_dia", 3), c.get("intervalo_min_entre_posts_h", 3) * 3600
        fila = self.q("SELECT id, titulo, tema FROM cortes WHERE status='fila' ORDER BY nota DESC, criado")
        agora = dt.datetime.now()
        hoje0 = dt.datetime.combine(agora.date(), dt.time()).timestamp()
        feitos = {agora.date(): self.um("SELECT COUNT(*) FROM cortes WHERE postado>=?", hoje0) or 0}
        t = max(agora.timestamp(), (self.um("SELECT MAX(postado) FROM cortes") or 0) + gap)
        slots = []
        limite = agora + dt.timedelta(days=dias)
        while len(slots) < 40:
            d = dt.datetime.fromtimestamp(t)
            if d > limite:
                break
            if d.hour < ini:
                d = d.replace(hour=ini, minute=0, second=0)
            if d.hour >= fim or feitos.get(d.date(), 0) >= por_dia:
                t = dt.datetime.combine(d.date() + dt.timedelta(days=1), dt.time(ini)).timestamp()
                continue
            slots.append({"quando": d.timestamp(), "corte": fila[len(slots)] if len(slots) < len(fila) else None})
            feitos[d.date()] = feitos.get(d.date(), 0) + 1
            t = d.timestamp() + gap
        return {"ligada": True, "slots": slots, "cortes_sem_horario": max(0, len(fila) - len(slots))}

    def alertas(self):
        """O que precisa de você agora, mais grave primeiro. Vazio = tudo certo."""
        out = []
        for c in self.saude():
            if c["nivel"] != "ok":
                out.append({"nivel": c["nivel"], "titulo": c["nome"], "texto": c["texto"], "dica": c.get("dica"),
                            "aba": "ias" if c["id"] in ("ia", "chaves_ia") else "agora"})
        n = {s: self.um("SELECT COUNT(*) FROM cortes WHERE status=?", s) or 0 for s in ("verificar", "falhou", "revisao")}
        if n["verificar"]:
            out.append({"nivel": "erro", "titulo": "Postagem sem confirmação",
                        "texto": f"{n['verificar']} corte(s) clicaram em Publicar mas o TikTok não confirmou",
                        "dica": "Confira o perfil e use \"foi postado\" ou \"voltar para a fila\" na aba Fila.", "aba": "fila"})
        if n["falhou"]:
            out.append({"nivel": "erro", "titulo": "Postagem falhou", "texto": f"{n['falhou']} corte(s) falharam 3 vezes",
                        "dica": "Veja o motivo na aba Fila.", "aba": "fila"})
        if n["revisao"]:
            out.append({"nivel": "aviso", "titulo": "Esperando você", "texto": f"{n['revisao']} corte(s) para aprovar", "aba": "fila"})
        return sorted(out, key=lambda a: a["nivel"] != "erro")

    def backups(self):
        pasta = self.base / "backups"
        itens = sorted(pasta.glob("backup_*"), reverse=True) if pasta.exists() else []
        return [{"nome": p.name, "quando": p.stat().st_mtime,
                 "mb": round(sum(f.stat().st_size for f in p.glob("*")) / 1e6, 1)} for p in itens if p.is_dir()][:14]

    # ------------------------------------------------------------ assuntos
    def _falhas_fontes(self):
        try:
            return json.loads((self.base / "dados" / "fontes_falhas.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def temas(self):
        st = {}
        for r in self.q("SELECT tema, views FROM cortes WHERE views IS NOT NULL"):
            st.setdefault(r["tema"], []).append(r["views"])
        cnt = {r["tema"]: r["n"] for r in self.q("SELECT tema, COUNT(*) n FROM cortes GROUP BY tema")}
        c = self.cfg()
        falhas = self._falhas_fontes()
        from cortes.temas import nicho_de
        out = []
        for t in self.q("SELECT * FROM temas ORDER BY ativo DESC, criado DESC"):
            vs = st.get(t["nome"], [])
            f = falhas.get(f"youtube:{t['nome']}") or {}
            pausa = f.get("pausada_ate") if (f.get("pausada_ate") or 0) > time.time() else None
            out.append({**t, "medidos": len(vs), "media": round(statistics.mean(vs)) if vs else None,
                        "cortes": cnt.get(t["nome"], 0), "pausado_ate": pausa, "motivo_pausa": f.get("ultimo_erro"),
                        "nicho": (nicho_de(c, t["nome"]) or {}).get("nome"),
                        "no_foco": nicho_de(c, t["nome"]) is not None})
        out.sort(key=lambda t: (-t["ativo"], not t["no_foco"], t["nicho"] or "", -(t["media"] or -1), -t["cortes"]))
        return out

    # ------------------------------------------------------------ IAs
    def ias(self):
        from cortes.servicos.llm import estado_vagas
        try:
            linhas = self.q("SELECT vaga, modelo, pausa_ate, motivo, usos_dia, tokens_dia, dia FROM ia_cota")
        except sqlite3.OperationalError:
            linhas = []
        out = estado_vagas(self.cfg(), linhas, time.time(), hoje=dt.date.today().isoformat())
        for o in out:
            o["volta_hora"] = time.strftime("%H:%M", time.localtime(o["volta_em"])) if o["volta_em"] else ""
        provs = [{"nome": p.get("nome"), "tem_chave": bool((p.get("chave") or "").strip())
                  or (p.get("nome") == "groq" and bool((self.cfg().get("groq_api_key") or "").strip()))}
                 for p in ((self.cfg().get("ia") or {}).get("provedores") or [])]
        from cortes.servicos.porta import PORTA
        chave = cfg_mod.chaves_do_ambiente(self.base).get("MBTAKE_API_KEY") or ""
        return {"vagas": out, "provedores": provs, "catalogo": self._catalogo_ias(),
                "porta": {"url": f"http://127.0.0.1:{PORTA}/v1", "chave": chave},
                "qualidade": por_ia(self.q("SELECT views, ia_modelos FROM cortes WHERE views IS NOT NULL"))}

    def _catalogo_ias(self):
        """Um cartão por provedor do catálogo: estado de cada chave (nunca o valor), modelos e uso de hoje."""
        from cortes.servicos.catalogo import carregar_catalogo, catalogo_velho
        cat = carregar_catalogo()
        velhos = set(catalogo_velho(cat, self.hoje_iso()))
        env = cfg_mod.chaves_do_ambiente(self.base)
        saude = self.estado_db("saude_chaves") or {}
        try:
            nmod = {r["prov"]: r["n"] for r in self.q("SELECT prov, COUNT(*) n FROM ia_modelos GROUP BY prov")}
            uso = self.q("SELECT prov, usos_dia, tokens_dia, dia FROM ia_cota")
        except sqlite3.OperationalError:
            nmod, uso = {}, []
        hoje = self.hoje_iso()
        out = []
        for nome, p in cat.items():
            chaves = []
            for i in range(1, 10):
                var = p.env if i == 1 else f"{p.env}_{i}"
                tem = bool(env.get(var))
                if i > 1 and not tem:
                    continue
                prov = nome if i == 1 else f"{nome}#{i}"
                chaves.append({"indice": i, "variavel": var, "preenchida": tem, "modelos": nmod.get(prov, 0),
                               "estado": ((saude.get(prov) or {}).get("estado") or "nao_testada") if tem else "sem_chave"})
            proximo = next((c["indice"] for c in chaves if c["estado"] == "recusada"), None) or \
                next((i for i in range(1, 10) if i not in {c["indice"] for c in chaves if c["preenchida"]}), 9)
            mine = [u for u in uso if u["prov"] == nome or str(u["prov"]).startswith(nome + "#")]
            out.append({"nome": nome, "link_chave": p.link_chave, "aviso": p.aviso, "verificado_em": p.verificado_em,
                        "velho": nome in velhos, "chaves": chaves, "proximo_indice": proximo,
                        "usos_dia": sum(u["usos_dia"] or 0 for u in mine if u["dia"] == hoje),
                        "tokens_dia": sum(u["tokens_dia"] or 0 for u in mine if u["dia"] == hoje)})
        return out

    # ------------------------------------------------------------ saúde
    def saude(self):
        c = self.cfg()
        out = []
        linhas = self.linhas_log()
        vivo = self.agente_vivo()
        out.append({"id": "agente", "nome": "Agente", "nivel": "ok" if vivo else "erro",
                    "texto": "Rodando" if vivo else "Parado — abra o iniciar.bat no PC"})
        fortes = [v for v in self.ias()["vagas"] if v["forte"]]
        if fortes and not any(v["livre"] for v in fortes):
            volta = min(fortes, key=lambda v: v["volta_em"])["volta_hora"]
            out.append({"id": "ia", "nome": "IAs fortes", "nivel": "aviso",
                        "texto": f"Todas no limite até {volta}. Produção pausada; a fila continua postando.",
                        "dica": "Mais chaves no .env (Cerebras, Gemini) = menos espera."})
        else:
            livres = sum(v["livre"] for v in fortes)
            out.append({"id": "ia", "nome": "IAs fortes", "nivel": "ok",
                        "texto": f"{livres} de {len(fortes)} livres" if fortes else "Nenhuma chamada ainda hoje"})
        chaves = self.estado_db("saude_chaves") or {}
        recusadas = sorted(p for p, v in chaves.items() if v.get("estado") == "recusada")
        if recusadas:
            out.append({"id": "chaves_ia", "nome": "Chaves de IA", "nivel": "erro",
                        "texto": "Chave recusada: " + ", ".join(recusadas),
                        "dica": "Crie uma chave nova no site do provedor e cole na aba IAs (ou no .env)."})
        elif chaves:
            out.append({"id": "chaves_ia", "nome": "Chaves de IA", "nivel": "ok",
                        "texto": f"{len(chaves)} chave(s) conferida(s), nenhuma recusada"})
        m = self.estado_db("metricas") or {}
        if m.get("ok_em") and time.time() - m["ok_em"] < 3 * 3600:
            out.append({"id": "metricas", "nome": "Views do TikTok", "nivel": "ok",
                        "texto": f"Lidas {_idade(m['ok_em'])} ({m.get('videos', 0)} vídeos)"})
        else:
            out.append({"id": "metricas", "nome": "Views do TikTok", "nivel": "aviso" if not m.get("erro_em") else "erro",
                        "texto": f"Falhou {_idade(m['erro_em'])}" if m.get("erro_em") else "Não lidas nas últimas 3 h",
                        "dica": "Sem views o agente não aprende. Rode o atualizar.bat; se continuar, faça login de novo."})
        ok_post = _ult(r"📤 Postado!", linhas)
        err_post = _ult(r"Falha ao postar", linhas)
        t_ok, t_err = _ts(ok_post), _ts(err_post)
        if t_err and (not t_ok or t_err > t_ok):
            out.append({"id": "postagem", "nome": "Postagem", "nivel": "erro", "texto": "Última tentativa falhou " + _idade(t_err),
                        "dica": re.sub(r"^.*Falha ao postar:\s*", "", err_post)[:160]})
        else:
            out.append({"id": "postagem", "nome": "Postagem", "nivel": "ok" if t_ok else "aviso",
                        "texto": ("Último post " + _idade(t_ok)) if t_ok else "Nenhum post no log"})
        paus = [k.split(":", 1)[-1] for k, v in self._falhas_fontes().items() if (v.get("pausada_ate") or 0) > time.time()]
        out.append({"id": "fontes", "nome": "Busca no YouTube", "nivel": "aviso" if paus else "ok",
                    "texto": f"{len(paus)} tema(s) sem vídeo bom, descansando 12 h" if paus else "Achando vídeos",
                    "dica": ", ".join(paus[:4]) if paus else None})
        fila = self.um("SELECT COUNT(*) FROM cortes WHERE status='fila'") or 0
        ppd = (c.get("tiktok") or {}).get("max_posts_por_dia", 3) or 1
        out.append({"id": "estoque", "nome": "Estoque", "nivel": "ok" if fila >= ppd else ("aviso" if fila else "erro"),
                    "texto": f"{fila} corte(s) prontos = {fila / ppd:.1f} dia(s) de posts"})
        return out

    # ------------------------------------------------------------ registro
    def eventos(self, n=200, etapa=None, so_importantes=False):
        out = []
        for l in self.linhas_log(n * 6):
            m = re.match(r"(\d+/\d+ \d+:\d+) \[([\w.]+)\] (.*)", l)
            if not m or "HTTP Request" in l:
                continue
            t, mod, msg = m.groups()
            if msg.startswith("[upload]"):
                mod, msg = "upload", msg[8:].strip()
            tipo = _tipo(msg, mod)
            if so_importantes and tipo in ("detalhe", "info"):
                continue
            et = etapa_atual([l], None)["etapa"]
            if etapa and et != etapa:
                continue
            out.append({"t": t, "mod": mod, "msg": msg, "tipo": tipo, "etapa": et})
        return out[-n:]

    # ------------------------------------------------------------ configurações
    def configuracoes(self):
        return {"campos": config_editor.CAMPOS, "valores": config_editor.valores(self.cfg())}

    def arquivo_corte(self, i):
        r = self.q("SELECT arquivo FROM cortes WHERE id=?", i)
        f = Path(r[0]["arquivo"]) if r and r[0]["arquivo"] else None
        return f if f and f.exists() else None


def _json(t):
    try:
        return json.loads(t) if t else None
    except ValueError:
        return None


def _idade(ts):
    if not ts:
        return "nunca"
    m = (time.time() - ts) / 60
    if m < 1:
        return "agora"
    if m < 60:
        return f"há {m:.0f} min"
    if m < 48 * 60:
        return f"há {m / 60:.0f} h"
    return f"há {m / 1440:.0f} dias"


def _ult(padrao, linhas):
    return next((l for l in reversed(linhas) if re.search(padrao, l)), None)


def _ts(l):
    m = re.match(r"(\d+)/(\d+) (\d+):(\d+)", l or "")
    if not m:
        return None
    d, mo, h, mi = map(int, m.groups())
    agora = dt.datetime.now()
    t = dt.datetime(agora.year, mo, d, h, mi)
    if t > agora + dt.timedelta(days=1):
        t = t.replace(year=agora.year - 1)
    return t.timestamp()


def _tipo(msg, mod):
    if re.search(r"📤 Postado|Postando no TikTok", msg):
        return "post"
    if re.search(r"✅|Pronto|pronta", msg):
        return "corte"
    if re.search(r"Falha|Erro|falhou|Traceback|[Nn]ão consegui|ERROR", msg):
        return "erro"
    if re.search(r"⏸️|⏳|pausad|⚠️|Nenhuma fonte|Sem vídeos|reprovou|esgotad", msg):
        return "aviso"
    if mod in ("upload", "httpx", "faster_whisper") or mod.startswith("tiktok_uploader"):
        return "detalhe"
    return "info"
