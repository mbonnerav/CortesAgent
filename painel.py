"""PAINEL DO AGENTE DE CORTES — abra http://localhost:8765
Servidor 100% Python padrão (sem instalar nada)."""
import json, sqlite3, time, statistics, re, shutil, webbrowser, datetime as dt, sys
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "dados" / "agente.db"
PORTA = 8765
TOKEN = None  # quando definido (acesso pelo celular), exige a chave secreta


def cfg():
    try:
        sys.path.insert(0, str(BASE))
        from cortes import config
        return config.carregar(BASE)
    except Exception:
        return {}


def con():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def q(sql, *a):
    with con() as c:
        return [dict(r) for r in c.execute(sql, a).fetchall()]


def x(sql, *a):
    with con() as c:
        c.execute(sql, a)
        c.commit()


def get_estado(k, padrao=None):
    r = q("SELECT valor FROM estado WHERE chave=?", k)
    return json.loads(r[0]["valor"]) if r else padrao


def set_estado(k, v):
    x("INSERT OR REPLACE INTO estado VALUES(?,?)", k, json.dumps(v))


# ------------------------------------------------------------ inteligência
def proximo_post(c):
    tk = c.get("tiktok", {})
    if not tk.get("postar_automatico", True) or get_estado("pausar_postagem"):
        return None, "Postagem pausada"
    agora = dt.datetime.now()
    hoje = dt.datetime.combine(agora.date(), dt.time()).timestamp()
    n_hoje = q("SELECT COUNT(*) n FROM cortes WHERE postado>=?", hoje)[0]["n"]
    ult = q("SELECT MAX(postado) m FROM cortes")[0]["m"] or 0
    cand = max(agora.timestamp(), ult + tk.get("intervalo_min_entre_posts_h", 3) * 3600)
    d = dt.datetime.fromtimestamp(cand)
    ini, fim = tk.get("horario_inicio", 9), tk.get("horario_fim", 23)
    if n_hoje >= tk.get("max_posts_por_dia", 3) or d.hour >= fim:
        d = dt.datetime.combine(agora.date() + dt.timedelta(days=1), dt.time(ini))
        if dt.datetime.fromtimestamp(cand) > d:
            d = dt.datetime.fromtimestamp(cand)
    elif d.hour < ini:
        d = d.replace(hour=ini, minute=0)
    if not q("SELECT 1 FROM cortes WHERE status='fila' LIMIT 1"):
        if q("SELECT 1 FROM cortes WHERE status='revisao' LIMIT 1"):
            return d.timestamp(), "Esperando você aprovar algum corte"
        return d.timestamp(), "Aguardando cortes na fila"
    return d.timestamp(), ""


def insights(c):
    out = []
    med = [r["views"] for r in q("SELECT views FROM cortes WHERE views IS NOT NULL")]
    por_tema = {}
    for r in q("SELECT tema, views FROM cortes WHERE views IS NOT NULL"):
        por_tema.setdefault(r["tema"], []).append(r["views"])
    medios = {t: statistics.mean(v) for t, v in por_tema.items() if len(v) >= 2}
    if medios:
        top = max(medios, key=medios.get)
        out.append({"tipo": "bom", "titulo": "Tema campeão",
                    "texto": f"“{top}” tem média de {medios[top]:,.0f} views. O agente já está priorizando e criando subtemas parecidos.".replace(",", ".")})
        if len(medios) > 1:
            pior = min(medios, key=medios.get)
            out.append({"tipo": "ruim", "titulo": "Tema fraco",
                        "texto": f"“{pior}” está com só {medios[pior]:,.0f} views em média. Se continuar, vai ser abandonado automaticamente.".replace(",", ".")})
    hrs = {}
    for r in q("SELECT postado, views FROM cortes WHERE views IS NOT NULL AND postado IS NOT NULL"):
        hrs.setdefault(dt.datetime.fromtimestamp(r["postado"]).hour, []).append(r["views"])
    hrs = {h: statistics.mean(v) for h, v in hrs.items() if len(v) >= 2}
    if len(hrs) >= 2:
        h = max(hrs, key=hrs.get)
        out.append({"tipo": "info", "titulo": "Melhor horário",
                    "texto": f"Posts feitos por volta das {h}h estão rendendo mais ({hrs[h]:,.0f} views em média).".replace(",", ".")})
    rev = q("SELECT COUNT(*) n FROM cortes WHERE status='revisao'")[0]["n"]
    if rev:
        out.insert(0, {"tipo": "bom", "titulo": f"{rev} corte(s) aguardando aprovação",
                       "texto": "Abra a Fila de cortes, assista e aprove. 'Aprovar e postar' sobe na hora."})
    fila = q("SELECT COUNT(*) n FROM cortes WHERE status='fila'")[0]["n"]
    ppd = c.get("tiktok", {}).get("max_posts_por_dia", 3) or 1
    if fila:
        out.append({"tipo": "info", "titulo": "Estoque",
                    "texto": f"{fila} cortes na fila = {fila / ppd:.1f} dia(s) de postagem garantida."})
    erros = q("SELECT COUNT(*) n FROM cortes WHERE status='fila' AND erro IS NOT NULL")[0]["n"]
    if erros:
        out.append({"tipo": "ruim", "titulo": "Falha ao postar",
                    "texto": "Algum corte falhou ao subir. Se repetir, exporte de novo o cookies_tiktok.txt do Chrome."})
    if not med:
        out.append({"tipo": "info", "titulo": "Aprendendo",
                    "texto": "Ainda não há views medidas. O agente mede cada post 24h depois e começa a decidir quais temas valem a pena."})
    return out


def status_agente():
    log = BASE / "logs" / "agente.log"
    if not log.exists():
        return "parado", None
    idade = time.time() - log.stat().st_mtime
    linhas = log.read_text(encoding="utf-8", errors="ignore").splitlines()[-40:]
    ult = next((l for l in reversed(linhas) if "[agente]" in l or "[temas]" in l), "")
    ult = re.sub(r"^\d+/\d+ \d+:\d+ \[\w+\] ", "", ult)
    if idade < 45 * 60:
        return "ativo", ult
    return "parado", ult


def estado():
    c = cfg()
    st, ult = status_agente()
    nxt, motivo = proximo_post(c)
    hoje = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    v = [r["views"] for r in q("SELECT views FROM cortes WHERE views IS NOT NULL")]
    return {
        "status": st, "ultima_acao": ult,
        "pausar_postagem": bool(get_estado("pausar_postagem")),
        "pausar_producao": bool(get_estado("pausar_producao")),
        "postar_agora": get_estado("postar_agora"),
        "proximo_post": nxt, "proximo_motivo": motivo,
        "usuario": c.get("tiktok", {}).get("usuario", ""),
        "max_dia": c.get("tiktok", {}).get("max_posts_por_dia", 3),
        "kpi": {
            "fila": q("SELECT COUNT(*) n FROM cortes WHERE status IN ('fila','revisao')")[0]["n"],
            "revisao": q("SELECT COUNT(*) n FROM cortes WHERE status='revisao'")[0]["n"],
            "postados": q("SELECT COUNT(*) n FROM cortes WHERE status='postado'")[0]["n"],
            "hoje": q("SELECT COUNT(*) n FROM cortes WHERE postado>=?", hoje)[0]["n"],
            "views": sum(v), "media": (sum(v) / len(v)) if v else 0,
            "temas_ativos": q("SELECT COUNT(*) n FROM temas WHERE ativo=1")[0]["n"],
            "fontes": q("SELECT COUNT(*) n FROM fontes WHERE status='ok'")[0]["n"],
        },
        "insights": insights(c),
    }


# ------------------------------------------------------------ saúde do sistema
def _falhas_fontes():
    try:
        return json.loads((BASE / "dados" / "fontes_falhas.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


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


def _ult_linha(padrao, linhas):
    for l in reversed(linhas):
        if re.search(padrao, l):
            return l
    return None


def _ts_linha(l):
    m = re.match(r"(\d+)/(\d+) (\d+):(\d+)", l or "")
    if not m:
        return None
    d, mo, h, mi = map(int, m.groups())
    agora = dt.datetime.now()
    t = dt.datetime(agora.year, mo, d, h, mi)
    if t > agora + dt.timedelta(days=1):
        t = t.replace(year=agora.year - 1)
    return t.timestamp()


def saude():
    """Lista de verificações: nivel ok | aviso | erro."""
    c = cfg()
    out = []
    lp = BASE / "logs" / "agente.log"
    linhas = lp.read_text(encoding="utf-8", errors="ignore").splitlines()[-3000:] if lp.exists() else []

    idade = (time.time() - lp.stat().st_mtime) / 60 if lp.exists() else 1e9
    if idade < 45:
        out.append({"id": "agente", "nome": "Agente", "nivel": "ok", "texto": "Rodando normalmente"})
    else:
        out.append({"id": "agente", "nome": "Agente", "nivel": "erro",
                    "texto": "Parado. Abra o iniciar.bat no PC." if idade < 1e8 else "Nunca rodou neste PC."})

    m = get_estado("metricas") or {}
    if m.get("ok_em") and time.time() - m["ok_em"] < 3 * 3600:
        out.append({"id": "metricas", "nome": "Views do TikTok", "nivel": "ok",
                    "texto": f"Lidas {_idade(m['ok_em'])} ({m.get('videos', 0)} vídeos)"})
    elif m.get("erro_em"):
        out.append({"id": "metricas", "nome": "Views do TikTok", "nivel": "erro",
                    "texto": f"Falhou {_idade(m['erro_em'])}: {m.get('erro', '')[:120]}",
                    "dica": "Sem views o agente não aprende quais temas funcionam. Rode o atualizar.bat; se continuar, "
                            "preencha cookies_navegador no config."})
    else:
        out.append({"id": "metricas", "nome": "Views do TikTok", "nivel": "aviso",
                    "texto": "Ainda não leu nenhuma vez", "dica": "A leitura roda a cada 1 h."})

    ok_post = _ult_linha(r"📤 Postado!", linhas)
    erro_post = _ult_linha(r"Falha ao postar", linhas)
    t_ok, t_err = _ts_linha(ok_post), _ts_linha(erro_post)
    if t_err and (not t_ok or t_err > t_ok):
        out.append({"id": "postagem", "nome": "Postagem", "nivel": "erro",
                    "texto": "Última tentativa falhou " + _idade(t_err),
                    "dica": re.sub(r"^.*Falha ao postar:\s*", "", erro_post)[:160]})
    elif t_ok:
        out.append({"id": "postagem", "nome": "Postagem", "nivel": "ok", "texto": "Último post " + _idade(t_ok)})
    else:
        out.append({"id": "postagem", "nome": "Postagem", "nivel": "aviso", "texto": "Nenhum post registrado no log"})

    try:
        import yt_dlp.version as v
        ver = v.__version__
        dias = (dt.datetime.now() - dt.datetime.strptime(".".join(ver.split(".")[:3]), "%Y.%m.%d")).days
        try:
            import curl_cffi  # noqa
            imp = True
        except Exception:
            imp = False
        if dias > 30 or not imp:
            out.append({"id": "ytdlp", "nome": "Downloader", "nivel": "aviso",
                        "texto": f"yt-dlp {ver} ({dias} dias)" + ("" if imp else " · sem impersonate"),
                        "dica": "Feche o agente e rode o atualizar.bat."})
        else:
            out.append({"id": "ytdlp", "nome": "Downloader", "nivel": "ok", "texto": f"yt-dlp {ver}, atualizado"})
    except Exception:
        out.append({"id": "ytdlp", "nome": "Downloader", "nivel": "erro", "texto": "yt-dlp não encontrado"})

    ia_ruim = _ult_linha(r"\[ia\].*(todos os modelos falharam|ocupadas por tempo)", linhas[-400:])
    ia_ok = _ult_linha(r"IA escolhendo|Revisor|Aprovado e pronto", linhas[-400:])
    if ia_ruim and (_ts_linha(ia_ruim) or 0) >= (_ts_linha(ia_ok) or 0):
        out.append({"id": "ia", "nome": "IA", "nivel": "erro", "texto": "Todas as IAs falharam na última tentativa",
                    "dica": "Confira as chaves em ia.provedores no config."})
    else:
        out.append({"id": "ia", "nome": "IA", "nivel": "ok", "texto": "Respondendo"})

    paus = [(k, v) for k, v in _falhas_fontes().items() if (v.get("pausada_ate") or 0) > time.time()]
    if paus:
        out.append({"id": "fontes", "nome": "Fontes", "nivel": "aviso",
                    "texto": f"{len(paus)} pausada(s) por falhas seguidas",
                    "dica": ", ".join(k.split(":", 1)[-1] for k, _ in paus[:4])})
    else:
        out.append({"id": "fontes", "nome": "Fontes", "nivel": "ok", "texto": "Nenhuma pausada"})

    fila = q("SELECT COUNT(*) n FROM cortes WHERE status='fila'")[0]["n"]
    ppd = (c.get("tiktok") or {}).get("max_posts_por_dia", 3) or 1
    nv = "ok" if fila >= ppd else ("aviso" if fila else "erro")
    out.append({"id": "estoque", "nome": "Estoque", "nivel": nv,
                "texto": f"{fila} corte(s) prontos, {fila / ppd:.1f} dia(s) de posts"})
    return out


def proximo_corte():
    c = cfg()
    foco = (c.get("agente") or {}).get("foco")
    fila = q("SELECT id,tema,titulo,legenda,nota,inicio,fim,status FROM cortes WHERE status='fila' "
             "ORDER BY nota DESC, criado")
    if foco:
        sys.path.insert(0, str(BASE))
        try:
            from cortes.temas import no_foco
            fila = [f for f in fila if no_foco(c, f["tema"])]
        except Exception:
            pass
    return fila[0] if fila else None


def hoje():
    """Linha do dia: horários possíveis e o que já saiu."""
    c = cfg().get("tiktok", {})
    ini0 = dt.datetime.combine(dt.date.today(), dt.time())
    posts = q("SELECT id,titulo,postado,views FROM cortes WHERE postado>=? ORDER BY postado", ini0.timestamp())
    return {"inicio": c.get("horario_inicio", 9), "fim": c.get("horario_fim", 23),
            "max": c.get("max_posts_por_dia", 3), "posts": posts}


def pedidos():
    return list(reversed(get_estado("pedidos_corte", []) or []))[:15]


def temas():
    st = {}
    for r in q("SELECT tema, views FROM cortes WHERE views IS NOT NULL"):
        st.setdefault(r["tema"], []).append(r["views"])
    cnt = {r["tema"]: r["n"] for r in q("SELECT tema, COUNT(*) n FROM cortes GROUP BY tema")}
    out = []
    c = cfg()
    falhas = _falhas_fontes()
    try:
        sys.path.insert(0, str(BASE))
        from cortes.temas import no_foco
    except Exception:
        no_foco = lambda _c, _t: True  # noqa: E731
    for t in q("SELECT * FROM temas ORDER BY ativo DESC, criado DESC"):
        vs = st.get(t["nome"], [])
        f = falhas.get(f"youtube:{t['nome']}") or {}
        pausa = f.get("pausada_ate") if (f.get("pausada_ate") or 0) > time.time() else None
        out.append({**t, "medidos": len(vs), "media": (sum(vs) / len(vs)) if vs else None,
                    "cortes": cnt.get(t["nome"], 0), "pausado_ate": pausa,
                    "no_foco": bool(no_foco(c, t["nome"]))})
    out.sort(key=lambda t: (-t["ativo"], -(t["media"] or -1), -t["cortes"]))
    return out


def log(n=80):
    p = BASE / "logs" / "agente.log"
    if not p.exists():
        return []
    ls = p.read_text(encoding="utf-8", errors="ignore").splitlines()[-4000:]
    ls = [re.sub(r"\x1b\[[0-9;]*m", "", l) for l in ls if not l.startswith(("    ", "  -", "Call log"))]
    ls = [l for l in ls if "HTTP Request" not in l]
    return ls[-n:]


def _tipo_evento(msg, mod):
    if re.search(r"📤 Postado|Postando no TikTok", msg):
        return "post"
    if re.search(r"✅|Pronto", msg):
        return "corte"
    if re.search(r"Falha|Erro|falhou|Traceback|não consegui|Não consegui|indisponível|ERROR", msg):
        return "erro"
    if re.search(r"⏸️|pausad|aviso|⚠️|Nenhuma fonte|Sem vídeos|reprovou", msg):
        return "aviso"
    if mod in ("upload", "httpx", "tiktok_uploader", "tiktok_uploader.upload"):
        return "detalhe"
    return "info"


def eventos(n=150, so_importantes=False):
    out = []
    for l in log(n * 4):
        m = re.match(r"(\d+/\d+ \d+:\d+) \[([\w.]+)\] (.*)", l)
        if not m:
            continue
        t, mod, msg = m.groups()
        if msg.startswith("[upload]"):
            mod, msg = "upload", msg[8:].strip()
        tipo = _tipo_evento(msg, mod)
        if so_importantes and tipo in ("detalhe", "info"):
            continue
        out.append({"t": t, "mod": mod, "msg": msg, "tipo": tipo})
    return out[-n:]


def acao(d):
    a, i = d.get("acao"), d.get("id")
    if a == "pausar_postagem":
        set_estado("pausar_postagem", bool(d.get("valor")))
    elif a == "pausar_producao":
        set_estado("pausar_producao", bool(d.get("valor")))
    elif a == "priorizar":
        x("UPDATE cortes SET nota=99 WHERE id=?", i)
    elif a == "postar_agora":
        x("UPDATE cortes SET status='fila' WHERE id=? AND status='revisao'", i)
        set_estado("postar_agora", i)
    elif a == "aprovar":
        x("UPDATE cortes SET status='fila' WHERE id=?", i)
    elif a == "aprovar_todos":
        x("UPDATE cortes SET status='fila' WHERE status='revisao'")
    elif a == "descartar":
        r = q("SELECT arquivo FROM cortes WHERE id=?", i)
        if r and r[0]["arquivo"]:
            for f in (Path(r[0]["arquivo"]), Path(r[0]["arquivo"]).with_suffix(".txt")):
                try:
                    f.unlink()
                except OSError:
                    pass
        x("UPDATE cortes SET status='descartado' WHERE id=?", i)
    elif a == "legenda":
        x("UPDATE cortes SET legenda=? WHERE id=?", d.get("texto", ""), i)
    elif a == "tema_toggle":
        x("UPDATE temas SET ativo=?, motivo_inativo=? WHERE id=?", 1 if d.get("valor") else 0,
          None if d.get("valor") else "desativado no painel", i)
    elif a == "tema_add":
        nome = (d.get("nome") or "").strip()
        if nome:
            x("INSERT OR IGNORE INTO temas(nome,tipo,criado) VALUES(?,?,?)", nome, "manual", time.time())
            x("UPDATE temas SET ativo=1 WHERE nome=?", nome)
    elif a == "cortar_link":
        url = (d.get("url") or "").strip()
        if not url:
            return {"ok": False, "erro": "Cole um link do YouTube ou um texto de busca."}
        lst = get_estado("pedidos_corte", []) or []
        def num(v):
            try:
                return float(str(v).replace(",", ".")) if str(v).strip() != "" else None
            except ValueError:
                return None
        lst.append({"id": int(time.time() * 1000), "url": url, "inicio": num(d.get("inicio")), "fim": num(d.get("fim")),
                    "postar": bool(d.get("postar", True)), "status": "aguardando", "msg": "", "criado": time.time()})
        set_estado("pedidos_corte", lst[-30:])
    elif a == "tema_reativar":
        f = BASE / "dados" / "fontes_falhas.json"
        st = _falhas_fontes()
        nome = (q("SELECT nome FROM temas WHERE id=?", i) or [{}])[0].get("nome")
        if nome and st.pop(f"youtube:{nome}", None) is not None:
            f.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        x("UPDATE temas SET ativo=1, motivo_inativo=NULL WHERE id=?", i)
    else:
        return {"ok": False, "erro": "ação desconhecida"}
    return {"ok": True}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _autorizado(self, u):
        if not TOKEN:
            return True
        k = parse_qs(u.query).get("k", [""])[0]
        ck = self.headers.get("Cookie") or ""
        return k == TOKEN or f"k={TOKEN}" in ck

    def _negar(self):
        self.send_response(403)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("Acesso negado".encode())

    def do_GET(self):
        u = urlparse(self.path)
        if not self._autorizado(u):
            return self._negar()
        try:
            if u.path == "/":
                b = (BASE / "painel.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                if TOKEN:
                    self.send_header("Set-Cookie", f"k={TOKEN}; Max-Age=31536000; Path=/; SameSite=Lax")
                self.end_headers()
                self.wfile.write(b)
            elif u.path == "/logo":
                f = BASE / "logo_mbtake.png"
                b = f.read_bytes() if f.exists() else b""
                self.send_response(200 if b else 404)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(b)
            elif u.path == "/api/estado":
                self._json(estado())
            elif u.path == "/api/fila":
                self._json(q("SELECT id,tema,titulo,legenda,nota,inicio,fim,criado,erro,status FROM cortes WHERE status IN ('fila','revisao') ORDER BY status='revisao' DESC, nota DESC, criado"))
            elif u.path == "/api/postados":
                self._json(q("SELECT id,tema,titulo,postado,views,likes,tiktok_id,arquivo,nota FROM cortes WHERE status='postado' ORDER BY postado DESC LIMIT 60"))
            elif u.path == "/api/temas":
                self._json(temas())
            elif u.path == "/api/log":
                self._json(log())
            elif u.path == "/api/eventos":
                imp = parse_qs(u.query).get("imp", ["0"])[0] == "1"
                self._json(eventos(200, imp))
            elif u.path == "/api/saude":
                self._json(saude())
            elif u.path == "/api/proximo":
                self._json(proximo_corte())
            elif u.path == "/api/hoje":
                self._json(hoje())
            elif u.path == "/api/pedidos":
                self._json(pedidos())
            elif u.path == "/video":
                i = parse_qs(u.query).get("id", [""])[0]
                r = q("SELECT arquivo FROM cortes WHERE id=?", i)
                f = Path(r[0]["arquivo"]) if r else None
                if not f or not f.exists():
                    self.send_error(404)
                    return
                self._arquivo(f)
            else:
                self.send_error(404)
        except (ConnectionError, BrokenPipeError):
            pass

    def _arquivo(self, f):
        tam = f.stat().st_size
        rg = self.headers.get("Range")
        ini, fim = 0, tam - 1
        if rg:
            m = re.match(r"bytes=(\d*)-(\d*)", rg)
            if m:
                ini = int(m.group(1) or 0)
                fim = int(m.group(2)) if m.group(2) else tam - 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fim - ini + 1))
        self.end_headers()
        with open(f, "rb") as fh:
            fh.seek(ini)
            resta = fim - ini + 1
            while resta > 0:
                bloco = fh.read(min(256 * 1024, resta))
                if not bloco:
                    break
                self.wfile.write(bloco)
                resta -= len(bloco)

    def do_POST(self):
        if not self._autorizado(urlparse(self.path)):
            return self._negar()
        n = int(self.headers.get("Content-Length") or 0)
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
            self._json(acao(d))
        except Exception as e:
            self._json({"ok": False, "erro": str(e)}, 500)


if __name__ == "__main__":
    url = f"http://localhost:{PORTA}"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORTA), H)
    except OSError:  # já está rodando (iniciado junto com o agente)
        webbrowser.open(url)
        sys.exit(0)
    print(f"Painel rodando em {url}")
    if "--sem-abrir" not in sys.argv:
        webbrowser.open(url)
    srv.serve_forever()
