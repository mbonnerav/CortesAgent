"""Tendências (Google Trends BR) e busca/download de vídeos no YouTube via yt-dlp."""
import logging, time, re, json, shutil, xml.etree.ElementTree as ET
from pathlib import Path
import requests
import yt_dlp

log = logging.getLogger("fontes")
TRENDS_RSS = "https://trends.google.com/trending/rss?geo=BR"

# ------------------------------------------------------------------ proteção das chamadas ao yt-dlp
FALHAS_PARA_PAUSAR = 3   # falhas seguidas da mesma fonte...
HORAS_PAUSA = 6          # ...deixam ela de molho por este tempo


class FonteIndisponivel(RuntimeError):
    """A fonte falhou (ou está pausada). Quem chamou deve pular para a próxima."""


class _LogYtdlp:
    """Manda as mensagens do yt-dlp para o log do agente, com o nome da fonte (em vez de 'ERROR:' solto na tela)."""
    def __init__(self, fonte):
        self.fonte = fonte

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        log.debug("yt-dlp [%s] aviso: %s", self.fonte, msg)

    def error(self, msg):
        msg = re.sub(r"^ERROR:\s*", "", str(msg))
        msg = re.sub(r";?\s*please report this issue.*$", "", msg, flags=re.S)
        log.info("yt-dlp [%s]: %s", self.fonte, msg[:300])


def _arq_falhas(cfg):
    return Path(cfg["_base"]) / "dados" / "fontes_falhas.json"


def _ler_falhas(cfg):
    try:
        return json.loads(_arq_falhas(cfg).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _salvar_falhas(cfg, st):
    try:
        a = _arq_falhas(cfg)
        a.parent.mkdir(parents=True, exist_ok=True)
        a.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        log.debug("Não salvei o estado de falhas: %s", e)


def fonte_pausada(cfg, fonte):
    """Segundos que faltam para a fonte voltar (0 = liberada)."""
    e = _ler_falhas(cfg).get(fonte) or {}
    return max(0.0, (e.get("pausada_ate") or 0) - time.time())


def registrar_falha(cfg, fonte, erro):
    st = _ler_falhas(cfg)
    e = st.get(fonte) or {"falhas": 0}
    if (e.get("pausada_ate") or 0) and e["pausada_ate"] < time.time():
        e = {"falhas": 0}  # pausa anterior já venceu: recomeça a contagem
    e["falhas"] = e.get("falhas", 0) + 1
    e["ultimo_erro"] = str(erro)[:300]
    e["quando"] = time.strftime("%d/%m %H:%M")
    if e["falhas"] >= FALHAS_PARA_PAUSAR:
        e["pausada_ate"] = time.time() + HORAS_PAUSA * 3600
        log.warning("⏸️ Fonte '%s' falhou %d vezes seguidas — pausada por %dh. Último erro: %s",
                    fonte, e["falhas"], HORAS_PAUSA, str(erro)[:200])
        e["falhas"] = 0
    else:
        log.warning("Fonte '%s' falhou (%d/%d): %s", fonte, e["falhas"], FALHAS_PARA_PAUSAR, str(erro)[:200])
    st[fonte] = e
    _salvar_falhas(cfg, st)


def pausar(cfg, fonte, horas, motivo):
    st = _ler_falhas(cfg)
    st[fonte] = {"falhas": 0, "pausada_ate": time.time() + horas * 3600, "ultimo_erro": motivo[:300],
                 "quando": time.strftime("%d/%m %H:%M")}
    _salvar_falhas(cfg, st)
    log.info("⏸️ '%s' pausado por %dh: %s", fonte.split(":", 1)[-1], horas, motivo)


def registrar_sucesso(cfg, fonte):
    st = _ler_falhas(cfg)
    if fonte in st:
        del st[fonte]
        _salvar_falhas(cfg, st)


def extrair(cfg, fonte, alvo, opts, download=False, contar=True):
    """Única porta de entrada para o yt-dlp.
    - registra no log qual fonte falhou;
    - contar=True: conta falhas seguidas e pausa a fonte (perfis, canais, buscas);
    - sempre lança FonteIndisponivel em caso de falha, para o chamador seguir para a próxima fonte."""
    if contar:
        resto = fonte_pausada(cfg, fonte)
        if resto:
            raise FonteIndisponivel(f"fonte '{fonte}' pausada por mais {resto / 3600:.1f}h")
    o = dict(opts)
    o["logger"] = _LogYtdlp(fonte)
    try:
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(alvo, download=download)
        if info is None:
            raise RuntimeError("yt-dlp não retornou dados (bloqueio, captcha ou mudança no site)")
    except Exception as e:
        msg = re.sub(r";?\s*please report this issue.*$", "", str(e), flags=re.S).replace("ERROR: ", "")
        if contar:
            registrar_falha(cfg, fonte, msg)
        else:
            log.debug("yt-dlp falhou em [%s]: %s", fonte, msg[:200])
        raise FonteIndisponivel(f"[{fonte}] {msg[:200]}") from e
    if contar:
        registrar_sucesso(cfg, fonte)
    return info


# ------------------------------------------------------------------ TikTok: cookies + impersonate
_IMPERSONATE = "nao_testado"


def impersonate_alvo():
    """ImpersonateTarget('chrome') se o curl_cffi estiver instalado; senão None."""
    global _IMPERSONATE
    if _IMPERSONATE == "nao_testado":
        try:
            import curl_cffi  # noqa: F401
            from yt_dlp.networking.impersonate import ImpersonateTarget
            _IMPERSONATE = ImpersonateTarget.from_str("chrome")
        except Exception:
            _IMPERSONATE = None
    return _IMPERSONATE


def _cookie_netscape_valido(arq):
    try:
        linhas = Path(arq).read_text(encoding="utf-8", errors="ignore").splitlines()[:50]
    except OSError:
        return False
    if any(l.startswith(("# Netscape", "# HTTP Cookie")) for l in linhas):
        return True
    return any(len(l.split("\t")) == 7 for l in linhas if l and not l.startswith("#"))


def _cookies_tiktok(cfg):
    """Opções de cookie para o yt-dlp, na ordem: navegador > cookies.txt > sessionid do config."""
    tk = cfg.get("tiktok") or {}
    nav = (tk.get("cookies_navegador") or "").strip().lower()
    if nav:
        return {"cookiesfrombrowser": (nav,)}
    dados = Path(cfg["_base"]) / "dados"
    dados.mkdir(parents=True, exist_ok=True)
    copia = dados / "_cookies_ytdlp_tiktok.txt"  # o yt-dlp regrava o arquivo: usa cópia p/ não mexer no do uploader
    arq = (tk.get("cookies_arquivo") or "").strip()
    if arq:
        arq = Path(arq) if Path(arq).is_absolute() else Path(cfg["_base"]) / arq
        if arq.exists() and _cookie_netscape_valido(arq):
            shutil.copyfile(arq, copia)
            return {"cookiefile": str(copia)}
        if arq.exists():
            log.debug("cookies_arquivo '%s' não está no formato cookies.txt (Netscape) — ignorando", arq.name)
    sid = (tk.get("sessionid") or "").strip()
    if sid:
        exp = int(time.time()) + 30 * 86400
        copia.write_text("# Netscape HTTP Cookie File\n"
                         f".tiktok.com\tTRUE\t/\tTRUE\t{exp}\tsessionid\t{sid}\n"
                         f".tiktok.com\tTRUE\t/\tTRUE\t{exp}\tsessionid_ss\t{sid}\n", encoding="utf-8")
        return {"cookiefile": str(copia)}
    return {}


def opts_tiktok(cfg, **extra):
    o = {"quiet": True, "no_warnings": True, "ignoreerrors": False}
    o.update(_cookies_tiktok(cfg))
    imp = impersonate_alvo()
    if imp:
        o["impersonate"] = imp
    o.update(extra)
    return o


def buscar_tendencias(limite=15):
    r = requests.get(TRENDS_RSS, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    termos = [i.findtext("title") for i in root.iter("item")]
    return [t for t in termos if t][:limite]


def _opts(cfg, **extra):
    o = {"quiet": True, "no_warnings": True, "ignoreerrors": True,
         "ffmpeg_location": cfg["_ffmpeg_dir"]}
    ck = Path(cfg["_base"]) / "cookies_youtube.txt"
    if ck.exists():
        o["cookiefile"] = str(ck)
    o.update(extra)
    return o


def candidatos_por_tema(cfg, tema, n=15):
    ag = cfg["agente"]
    if tema.startswith("http"):
        alvo = tema.rstrip("/") + ("/videos" if "/@" in tema and not tema.endswith("/videos") else "")
        alvo = f"{alvo}"
    else:
        from urllib.parse import quote_plus
        # mais vistos, só vídeos (não shorts/lives), publicados na última semana ou mês
        sp = {"semana": "CAMSBAgDEAE%3D", "mes": "CAMSBAgEEAE%3D", "ano": "CAMSBAgFEAE%3D"}.get(
            ag.get("recencia", "mes"), "CAMSBAgEEAE%3D")
        alvo = f"https://www.youtube.com/results?search_query={quote_plus(tema)}&sp={sp}"
    fonte = f"youtube:{tema}"
    info = extrair(cfg, fonte, alvo, _opts(cfg, extract_flat=True, playlistend=n))
    out = []
    for e in info.get("entries") or []:
        if not e or not e.get("id"):
            continue
        dur = e.get("duration") or 0
        if dur and not (ag["video_fonte_min_min"] * 60 <= dur <= ag["video_fonte_max_min"] * 60):
            continue
        if "/shorts/" in (e.get("url") or ""):
            continue
        out.append({"id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}",
                    "titulo": e.get("title") or "", "canal": e.get("channel") or e.get("uploader") or "",
                    "views": e.get("view_count") or 0, "duracao": dur})
    # canais: mais recentes primeiro (já vem assim); busca: mais vistos primeiro
    if not tema.startswith("http"):
        out.sort(key=lambda x: x["views"], reverse=True)
    return out


def baixar(cfg, url, pasta):
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    h = cfg["video"]["qualidade_fonte"]
    o = _opts(cfg, outtmpl=str(pasta / "fonte.%(ext)s"),
              format=f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/b",
              merge_output_format="mp4", ignoreerrors=False)
    extrair(cfg, f"download:{url}", url, o, download=True, contar=False)
    arqs = sorted(pasta.glob("fonte.*"), key=lambda p: p.stat().st_size, reverse=True)
    arqs = [a for a in arqs if a.suffix in (".mp4", ".mkv", ".webm")]
    if not arqs:
        raise RuntimeError("download não gerou arquivo de vídeo")
    return arqs[0]


def views_tiktok(cfg):
    """Lê views/likes dos vídeos do perfil. Retorna lista de dicts.
    Tenta pelo sec_uid e, se falhar, pela URL do perfil. Lança FonteIndisponivel se tudo falhar."""
    user = cfg["tiktok"]["usuario"].lstrip("@")
    fonte = f"tiktok:@{user}"
    resto = fonte_pausada(cfg, fonte)
    if resto:
        raise FonteIndisponivel(f"perfil '{fonte}' pausado por mais {resto / 3600:.1f}h")
    alvos = []
    if cfg["tiktok"].get("sec_uid"):
        alvos.append(f"tiktokuser:{cfg['tiktok']['sec_uid']}")
    alvos.append(f"https://www.tiktok.com/@{user}")
    erros = []
    for alvo in alvos:
        try:
            info = extrair(cfg, fonte, alvo, opts_tiktok(cfg, extract_flat=True, playlistend=60), contar=False)
        except FonteIndisponivel as e:
            erros.append(str(e))
            continue
        out = []
        for e in info.get("entries") or []:
            if not e:
                continue
            out.append({"id": str(e.get("id")), "desc": (e.get("description") or e.get("title") or ""),
                        "views": e.get("view_count"), "likes": e.get("like_count"),
                        "ts": e.get("timestamp")})
        if out:
            registrar_sucesso(cfg, fonte)
            return out
        erros.append(f"{alvo}: perfil veio sem vídeos")
    registrar_falha(cfg, fonte, " | ".join(erros))
    raise FonteIndisponivel(f"[{fonte}] " + " | ".join(erros)[:300])


def comentarios_tiktok(cfg, tiktok_id, maximo=200):
    user = cfg["tiktok"]["usuario"].lstrip("@")
    o = opts_tiktok(cfg, skip_download=True, getcomments=True,
                    extractor_args={"tiktok": {"max_comments": [str(maximo)]}})
    info = extrair(cfg, f"tiktok:comentarios:{tiktok_id}",
                   f"https://www.tiktok.com/@{user}/video/{tiktok_id}", o, contar=False)
    return info.get("comments") or []


def normalizar(t):
    return re.sub(r"[^a-z0-9à-ú]+", " ", (t or "").lower()).strip()


# ------------------------------------------------------------------ v2: inteligência de fonte
BLOQ_PADRAO = ["cazétv", "cazetv", "ge", "globo", "sportv", "espn", "tnt sports", "premiere", "band", "dazn",
               "record", "sbt", "fifa", "conmebol", "uefa", "nba", "vevo"]


def bloqueado(cfg, canal):
    c = (canal or "").lower().strip()
    if "corte" in c or " cuts" in c or c.endswith("cuts"):
        return True  # canais de cortes = repost de repost (risco de strike e conteúdo repetido)
    lst = [b.lower() for b in (cfg.get("canais_bloqueados") or [])] + BLOQ_PADRAO
    return any(c == b or c.startswith(b + " ") for b in lst)


def heatmap_pagina(video_id):
    """Lê o gráfico 'mais repetidos' direto da página do YouTube (quando o yt-dlp não traz)."""
    r = requests.get(f"https://www.youtube.com/watch?v={video_id}", timeout=20,
                     headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
                              "Accept-Language": "pt-BR,pt;q=0.9"}, cookies={"CONSENT": "YES+1"})
    html = r.text
    i = html.find("macroMarkersListEntity")
    if i < 0:
        return []
    trecho = html[i:i + 200000]
    ms = re.findall(r'"startMillis":"(\d+)","durationMillis":"(\d+)","intensityScoreNormalized":([\d.eE-]+)', trecho)
    return [{"start_time": int(a) / 1000, "end_time": (int(a) + int(b)) / 1000, "value": float(v)} for a, b, v in ms]


def info_completa(cfg, url):
    info = extrair(cfg, f"info:{url}", url, _opts(cfg, skip_download=True), contar=False)
    if not info.get("heatmap") and info.get("id"):
        try:
            info["heatmap"] = heatmap_pagina(info["id"])
        except Exception as e:
            log.info("Sem heatmap: %s", e)
    return info


def velocidade(info):
    """views por dia desde a publicação"""
    import datetime as _dt
    ud = info.get("upload_date")
    v = info.get("view_count") or 0
    if not ud:
        return v / 30
    dias = max(0.5, (_dt.datetime.now() - _dt.datetime.strptime(ud, "%Y%m%d")).total_seconds() / 86400)
    return v / dias


def picos(info, n=5, janela=150):
    """Trechos mais REASSISTIDOS (heatmap do YouTube). Retorna [(ini, fim, intensidade 0-1)]."""
    hm = info.get("heatmap") or []
    dur = info.get("duration") or 0
    if len(hm) < 20 or not dur:
        return []
    vals = [h["value"] for h in hm]
    uteis = [h["value"] for h in hm if 45 <= (h["start_time"] + h["end_time"]) / 2 <= dur - 20] or vals
    mx = max(uteis) or 1
    corte = max(statistics_quantile(uteis, 0.75), 0.45 * mx)
    # ignora o comecinho (intro) e o finalzinho
    marc = []
    for i, h in enumerate(hm):
        c = (h["start_time"] + h["end_time"]) / 2
        if c < 45 or c > dur - 20:
            continue
        viz = vals[max(0, i - 2):i + 3]
        if h["value"] == max(viz) and h["value"] >= corte:
            marc.append((h["value"], c))
    marc.sort(reverse=True)
    out = []
    for val, c in marc:
        a, b = max(0, c - janela * 0.55), min(dur, c + janela * 0.45)
        if all(b <= x[0] or a >= x[1] for x in out):
            out.append((a, b, round(val / mx, 3)))
        if len(out) >= n:
            break
    return sorted(out)


def statistics_quantile(vals, q):
    s = sorted(vals)
    return s[int(q * (len(s) - 1))]


def picos_por_comentarios(cfg, url, dur, n=5, janela=150):
    """Melhores momentos segundo o PÚBLICO: comentários com minutagem (ex.: '12:34 kkkk'), pesados pelos likes."""
    o = _opts(cfg, skip_download=True, getcomments=True,
              extractor_args={"youtube": {"max_comments": ["300", "300", "0", "0"], "comment_sort": ["top"]}})
    try:
        info = extrair(cfg, f"comentarios:{url}", url, o, contar=False)
    except FonteIndisponivel:
        return []  # comentários são opcionais
    dur = dur or info.get("duration") or 0
    if not dur:
        return []
    bins = [0.0] * (int(dur // 30) + 1)
    total = 0
    for c in info.get("comments") or []:
        txt = c.get("text") or ""
        for m in re.finditer(r"(?<![\d:])(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?![\d:])", txt):
            h, mi, s = int(m.group(1) or 0), int(m.group(2)), int(m.group(3))
            t = h * 3600 + mi * 60 + s
            if 30 <= t < dur - 10 and s < 60:
                bins[int(t // 30)] += 1 + (c.get("like_count") or 0) ** 0.5
                total += 1
    if total < 3:
        return []
    mx = max(bins)
    ordem = sorted(range(len(bins)), key=lambda i: bins[i], reverse=True)
    out = []
    for i in ordem:
        if bins[i] <= 0 or bins[i] < 0.12 * mx:
            break
        c = i * 30 + 15
        a, b = max(0, c - 40), min(dur, c - 40 + janela)
        if all(b <= x[0] or a >= x[1] for x in out):
            out.append((a, b, round(bins[i] / mx, 3)))
        if len(out) >= n:
            break
    return sorted(out)


# ------------------------------------------------------------------ downloads rápidos
def baixar_audio(cfg, url, pasta):
    """Só o áudio (poucos MB) — suficiente para transcrever e a IA escolher os momentos."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    o = _opts(cfg, outtmpl=str(pasta / "audio.%(ext)s"), format="bestaudio[ext=m4a]/bestaudio/best",
              ignoreerrors=False)
    extrair(cfg, f"audio:{url}", url, o, download=True, contar=False)
    arqs = sorted(pasta.glob("audio.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not arqs:
        raise RuntimeError("áudio não baixou")
    return arqs[0]


def baixar_trecho(cfg, url, pasta, a, b):
    """Baixa em vídeo SÓ o trecho [a, b] (segundos)."""
    from yt_dlp.utils import download_range_func
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"trecho_{int(a)}_{int(b)}"
    h = cfg["video"]["qualidade_fonte"]
    o = _opts(cfg, outtmpl=str(pasta / f"{nome}.%(ext)s"),
              format=f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/b",
              merge_output_format="mp4", ignoreerrors=False,
              download_ranges=download_range_func(None, [(max(0, a), b)]), force_keyframes_at_cuts=True)
    extrair(cfg, f"trecho:{url}", url, o, download=True, contar=False)
    arqs = [p for p in pasta.glob(f"{nome}*") if p.suffix in (".mp4", ".mkv", ".webm")]
    if not arqs:
        raise RuntimeError("trecho não baixou")
    return max(arqs, key=lambda p: p.stat().st_size)
