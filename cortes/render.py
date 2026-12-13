"""Gera o corte vertical 1080x1920.

Layouts automáticos:
 - ROSTO: detecta rostos (OpenCV) e faz crop 9:16 em tela cheia seguindo quem fala (troca de câmera acompanha)
 - SPLIT: gameplay com facecam pequena no canto (streamer): rosto em cima, jogo embaixo (formato clássico de cortes)
 - ZOOM:  sem rosto (gameplay, jogo, tela): vídeo grande ampliado no centro + fundo desfocado
O teaser usa sempre o mesmo layout do corte (sem "pulo" de enquadramento no começo).
Legenda: 2 a 4 palavras por vez, grande, centralizada, com contorno, "pop" e palavra falada em amarelo.
Topo: pergunta/mistério nos 3 primeiros segundos, depois o título. Teaser opcional (2-3s do gancho) no começo.
"""
import re, subprocess, logging, functools, statistics
from pathlib import Path

log = logging.getLogger("render")
W, H = 1080, 1920


def _ts(t):
    t = max(0, t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


# ------------------------------------------------------------------ ritmo (corta silêncios + acelera)
VELOC = 1.08


def segmentos_fala(palavras, ini, fim, gap=0.45):
    """Trechos com fala (tempos relativos ao início do corte). Pausas > gap são removidas."""
    ws = [w for w in palavras if ini - 0.05 <= w["s"] and w["e"] <= fim + 0.05]
    if not ws:
        return [(0.0, fim - ini)]
    segs, a, b = [], max(0, ws[0]["s"] - ini - 0.12), ws[0]["e"] - ini
    for w in ws[1:]:
        s_, e_ = w["s"] - ini, w["e"] - ini
        if s_ - b > gap:
            segs.append((a, b + 0.18))
            a = max(b + 0.18, s_ - 0.12)
        b = max(b, e_)
    segs.append((a, min(fim - ini, b + 0.35)))
    return [(x, y) for x, y in segs if y - x > 0.05]


def mapear(t, segs):
    """tempo original (relativo) -> tempo no vídeo final; None se caiu num silêncio removido"""
    acc = 0.0
    for a, b in segs:
        if t < a:
            return acc / VELOC
        if t <= b:
            return (acc + t - a) / VELOC
        acc += b - a
    return acc / VELOC


ENFASE_MAX = 3      # palavras de ênfase por clipe: a ênfase só funciona porque é rara (Edit Labs: ~2 por clipe)
ENFASE_ESPACO = 3.0


def palavras_enfase(palavras, pecas, destaques, maximo=ENFASE_MAX, espaco=ENFASE_ESPACO, inicio_min=0.6):
    """[(tempo no vídeo final, índice da peça, início original da palavra)] das palavras de ênfase."""
    dest = {_norm(x) for d in (destaques or []) for x in str(d).split() if len(_norm(x)) >= 2}
    achadas, off = [], 0.0
    for k, (ini, fim, segs) in enumerate(pecas):
        for w in palavras:
            if ini - 0.05 <= w["s"] and w["e"] <= fim + 0.05 and _norm(w["w"]) in dest:
                t = off + mapear(w["s"] - ini, segs)
                if t >= inicio_min and all(abs(t - x[0]) >= espaco for x in achadas):
                    achadas.append((round(t, 3), k, w["s"]))
        off += duracao_final(segs)
    return sorted(achadas)[:maximo]


def tempos_destaque(palavras, pecas, destaques, **kw):
    """Momentos (s, no vídeo final) das palavras de ênfase: onde entram o punch-in e o som."""
    return [t for t, _, _ in palavras_enfase(palavras, pecas, destaques, **kw)]


def duracao_final(segs):
    return sum(b - a for a, b in segs) / VELOC


def segmentos(palavras, ini, fim, cfg):
    """segmentos_fala com as regras do config (jump cut em pausas maiores que video.silencio_max_s)."""
    v = cfg.get("video") or {}
    if not v.get("cortar_silencios", True):
        return [(0.0, fim - ini)]
    return segmentos_fala(palavras, ini, fim, gap=v.get("silencio_max_s", 0.6))


# ------------------------------------------------------------------ legenda
def _quebrar_titulo(t, max_c=22):
    ps, linhas, atual = [], [], ""
    for p in t.split():  # "(PARTE 2)" nunca quebra no meio
        if ps and ps[-1].upper() == "(PARTE":
            ps[-1] += " " + p
        else:
            ps.append(p)
    for p in ps:
        if len(atual) + len(p) + 1 > max_c and atual:
            linhas.append(atual)
            atual = p
        else:
            atual = (atual + " " + p).strip()
    if atual:
        linhas.append(atual)
    return "\\N".join(linhas[:3])


LEG_MAX_CHARS = 14     # uma linha em 1080px no corpo da legenda
LEG_MAX_PALAVRAS = 2   # medido na referência do Edit Labs: ~1,7 palavra por bloco, troca seca


def _grupos_legenda(ws, enfase=frozenset(), seg_de=lambda w: 0):
    """Blocos de 1-2 palavras. A palavra de ênfase vai sozinha no bloco; bloco nunca atravessa um corte."""
    grupos, g = [], []
    for w in ws:
        so = w["s"] in enfase
        txt = " ".join(x["w"] for x in g + [w])
        if g and (so or g[-1]["s"] in enfase or len(g) >= LEG_MAX_PALAVRAS or len(txt) > LEG_MAX_CHARS
                  or seg_de(w) != seg_de(g[-1])):
            grupos.append(g)
            g = []
        g.append(w)
        if w["w"].endswith((".", "?", "!", ",")):
            grupos.append(g)
            g = []
    if g:
        grupos.append(g)
    return grupos


def _norm(p):
    """palavra sem acento/pontuação, minúscula (para casar destaques com a fala)."""
    import unicodedata
    p = unicodedata.normalize("NFKD", str(p)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", p.lower())


VERMELHO = "&H003C3CFF"  # destaque das palavras-chave (BGR)


def gerar_ass(palavras, pecas, titulo, cor, destino, y_legenda=1290, gancho="", cta=None, texto_topo="", rotulo="",
              y_titulo=250, y_cta=None, destaques=None, y_gancho=None, caixa_gancho="&H00000000",
              cor_gancho="&H0000E5FF", credito="", marca=None):
    """pecas = [(ini, fim, segs), ...] na ordem em que aparecem no vídeo final (teaser, corte).
    Legenda no padrão medido (Edit Labs / motion-vox): blocos curtos trocando a seco no tempo da palavra, branca com
    sombra, e a ênfase (no máximo 3 por clipe) sozinha, maior, em itálico serifado; só ela leva cor."""
    linhas = []
    pos = f"\\an5\\pos({W // 2},{y_legenda})"
    enf = palavras_enfase(palavras, pecas, destaques)
    off = 0.0
    for k, (ini, fim, segs) in enumerate(pecas):
        M = lambda t, ini=ini, segs=segs, off=off: off + mapear(t - ini, segs)
        enf_aqui = {s0 for _, kk, s0 in enf if kk == k}
        cores = {s0 for _, kk, s0 in enf[:2] if kk == k}  # cor só nas 2 primeiras ênfases do clipe

        def seg_de(w, ini=ini, segs=segs):
            t = w["s"] - ini
            return next((j for j, (a, b) in enumerate(segs) if a - 0.05 <= t <= b + 0.05), -1)

        ws = [w for w in palavras if w["s"] >= ini - 0.05 and w["e"] <= fim + 0.05]
        grupos = _grupos_legenda(ws, enf_aqui, seg_de)
        for gi, grupo in enumerate(grupos):
            prox = grupos[gi + 1][0]["s"] if gi + 1 < len(grupos) else grupo[-1]["e"] + 0.3
            a = M(grupo[0]["s"])
            b = M(min(prox, grupo[-1]["e"] + 0.35, fim))
            if b - a < 0.12:
                b = a + 0.12
            if grupo[0]["s"] in enf_aqui:
                t = _esc(grupo[0]["w"]).upper()
                c = f"\\c{cor}" if grupo[0]["s"] in cores else ""
                linhas.append(f"Dialogue: 1,{_ts(a)},{_ts(b)},Enfase,,0,0,0,,{{{pos}{c}}}{t}")
            else:
                txt = " ".join(_esc(x["w"]).upper() for x in grupo)
                linhas.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Legenda,,0,0,0,,{{{pos}}}{txt}")
        off += duracao_final(segs)
    dur = off
    t_topo = min(3.0, dur) if texto_topo else 0.0
    if texto_topo:
        # GANCHO GRANDE: a frase de impacto nos 3 primeiros segundos, entra com "soco" (cresce e assenta)
        tq = _quebrar_titulo(_esc(texto_topo).upper(), 14)
        n_l = tq.count("\\N") + 1
        anima = "\\fscx55\\fscy55\\t(0,160,\\fscx110\\fscy110)\\t(160,260,\\fscx100\\fscy100)"
        if y_gancho:  # ancorado por baixo, logo acima do vídeo
            pos, y_rot = f"\\an2\\pos({W // 2},{y_gancho})", y_gancho - n_l * 122 - 40
        else:
            pos, y_rot = f"\\an8\\pos({W // 2},{y_titulo - 20})", y_titulo - 105
        linhas.append(f"Dialogue: 1,{_ts(0)},{_ts(t_topo)},Topo,,0,0,0,,{{{pos}{anima}}}{tq}")
        if rotulo:
            linhas.append(f"Dialogue: 1,{_ts(0)},{_ts(t_topo)},Gancho,,0,0,0,,"
                          f"{{\\an2\\pos({W // 2},{max(90, y_rot)})}}{_esc(rotulo).upper()}")
    if titulo:
        t = _quebrar_titulo(_esc(titulo).upper(), 18)
        # entra com "pop" (cresce e assenta) depois do texto do topo
        linhas.append(f"Dialogue: 1,{_ts(t_topo)},{_ts(dur)},Titulo,,0,0,0,,"
                      f"{{\\an8\\pos({W // 2},{y_titulo})\\fscx70\\fscy70\\t(0,180,\\fscx106\\fscy106)\\t(180,300,\\fscx100\\fscy100)}}{t}")
    if gancho and not texto_topo:
        linhas.append(f"Dialogue: 2,{_ts(0.2)},{_ts(min(3.2, dur))},Gancho,,0,0,0,,"
                      f"{{\\an5\\pos({W // 2},{y_legenda - 170})\\fad(120,200)}}{_esc(gancho).upper()}")
    cta = cta or ("SEGUE PRA VER A PRÓXIMA PARTE" if "(PARTE" in (titulo or "") else "SEGUE O @MBTAKE99 PRA MAIS")
    if dur > 8:
        linhas.append(f"Dialogue: 2,{_ts(dur - 2.2)},{_ts(dur)},Gancho,,0,0,0,,"
                      f"{{\\an5\\pos({W // 2},{y_cta or y_legenda - 190})\\fad(150,0)}}{_quebrar_titulo(_esc(cta).upper(), 24)}")
    if credito:  # crédito do canal gravado no vídeo: vale mesmo quando a legenda do post não leva o texto
        fim_cred = dur - 2.2 if dur > 8 else dur  # some quando entra a chamada final
        linhas.append(f"Dialogue: 0,{_ts(0)},{_ts(fim_cred)},Credito,,0,0,0,,"
                      f"{{\\an2\\pos({W // 2},{min(1420, y_legenda + 130)})}}CRÉDITO: {_esc(credito).upper()}")
    if marca:  # assinatura do canal no canto do card (marca d'água discreta)
        mx, my, txt = marca
        linhas.append(f"Dialogue: 0,{_ts(0)},{_ts(dur)},Marca,,0,0,0,,{{\\an7\\pos({mx},{my})}}{_esc(txt)}")
    cab = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Legenda,Arial Black,80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H61000000,1,0,0,0,100,100,1,0,1,2.5,5,5,80,80,0,1
Style: Enfase,Georgia,165,&H00FFFFFF,&H00FFFFFF,&H00000000,&H61000000,1,1,0,0,100,100,0,0,1,3,6,5,80,80,0,1
Style: Gancho,Arial Black,58,&H0000E5FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,6,3,5,40,40,0,1
Style: Titulo,Arial Black,76,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,20,0,8,60,60,0,1
Style: Marca,Arial Black,34,&H60FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,2,0,7,40,40,0,1
Style: Credito,Arial,40,&H30FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,3,0,8,40,40,0,1
Style: Topo,Arial Black,100,{cor_gancho},&H00FFFFFF,{caixa_gancho},&H00000000,1,0,0,0,100,100,0,0,3,22,0,8,50,50,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    Path(destino).write_text(cab + "\n".join(linhas) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ rosto
def _rastrear_rostos(video, ini, fim, passo=0.5):
    """Retorna (largura, altura, [(t, x_centro ou None)], [(cx, cy, larg_rosto)]) ou None sem OpenCV."""
    try:
        import cv2
    except ImportError:
        log.info("OpenCV não instalado (rode atualizar.bat) — usando layout ZOOM")
        return None
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        return None
    vw = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    vh = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    pts, caixas = [], []
    t = ini
    while t < fim:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok:
            break
        esc = 640 / fr.shape[1]
        peq = cv2.resize(fr, None, fx=esc, fy=esc)
        cinza = cv2.equalizeHist(cv2.cvtColor(peq, cv2.COLOR_BGR2GRAY))
        fs = casc.detectMultiScale(cinza, 1.15, 6, minSize=(int(640 * 0.045),) * 2)
        if len(fs):
            x, y, w, h = max(fs, key=lambda f: f[2] * f[3])
            pts.append((t - ini, (x + w / 2) / esc))
            caixas.append(((x + w / 2) / esc, (y + h / 2) / esc, w / esc))
        else:
            pts.append((t - ini, None))
        t += passo
    cap.release()
    return vw, vh, pts, caixas


def _expr_crop(pts, vw, vh, dur):
    """Monta expressão de x para o filtro crop do ffmpeg (por trechos, segue cortes de câmera)."""
    cw = vh * 9 / 16
    xs, ult = [], None
    for _, x in pts:
        if x is not None:
            ult = x
        xs.append(ult)
    prim = next((x for x in xs if x is not None), vw / 2)
    xs = [prim if x is None else x for x in xs]
    # mediana móvel para tirar tremedeira
    suav = [statistics.median(xs[max(0, i - 2):i + 3]) for i in range(len(xs))]
    runs = []  # (t_inicio, x)
    for i, x in enumerate(suav):
        t = pts[i][0]
        if not runs or abs(x - runs[-1][1]) > cw * 0.18:
            runs.append((t, x))
    runs = runs[:45]
    def clamp(x):
        return int(min(max(x - cw / 2, 0), vw - cw))
    expr = str(clamp(runs[-1][1]))
    for k in range(len(runs) - 2, -1, -1):
        prox = runs[k + 1][0]
        expr = f"if(lt(t\\,{prox:.2f})\\,{clamp(runs[k][1])}\\,{expr})"
    return int(cw) // 2 * 2, expr


TOPO_SPLIT = 640          # altura da facecam no layout SPLIT (o jogo fica com o resto)
# Layout ZOOM: quanto ampliar o jogo em relação à largura da tela. 1.0 = quadro 16:9 inteiro (nada cortado nas
# laterais). O valor antigo (altura fixa 1300px) mostrava só ~47% da largura de um vídeo 16:9 — zoom demais,
# cortava textos e deixava a cena ilegível. Ajustável em config.yaml -> video.zoom_jogo.
ZOOM_JOGO = 1.0
PUNCH_IN = 0.03           # zoom extra nos trechos alternados (antes 0.07)
PUNCH_INICIO = 0.05       # "soco" de zoom no começo do vídeo (antes 0.14)
# onde ficam título e legenda em cada layout (y em pixels, tela 1080x1920)
POSICOES = {"rosto": (250, 1300), "zoom": (120, 1500), "split": (TOPO_SPLIT + 30, 1520)}


def _caixa_split(caixas, vw, vh, n):
    """Facecam pequena e parada num canto → retângulo (w, h, x, y) para recortar só a câmera.
    O detector erra bastante (rosto de lado, olho fechado), então basta achar a câmera em ~12% das amostras,
    desde que seja sempre no mesmo lugar."""
    if len(caixas) < 3:
        return None
    mx = statistics.median(c[0] for c in caixas)
    my = statistics.median(c[1] for c in caixas)
    grupo = [c for c in caixas if abs(c[0] - mx) < vw * 0.08 and abs(c[1] - my) < vh * 0.12]
    if len(grupo) < max(3, 0.12 * n):
        return None
    cx = statistics.median(c[0] for c in grupo)
    cy = statistics.median(c[1] for c in grupo)
    fw = statistics.median(c[2] for c in grupo)
    pequeno = fw < vw * 0.13
    na_borda = cx < vw * 0.33 or cx > vw * 0.67 or cy > vh * 0.62 or cy < vh * 0.3
    if not (pequeno and na_borda):
        return None
    w = min(max(fw * 2.4, vw * 0.18), vw * 0.45)  # um pouco por dentro da câmera: melhor que pegar jogo junto
    h = w * TOPO_SPLIT / W
    x = min(max(cx - w / 2, 0), vw - w)
    y = min(max(cy - h * 0.45, 0), vh - h)
    return int(w) // 2 * 2, int(h) // 2 * 2, int(x), int(y)


def escolher_layout(video, ini, fim, forcar=None):
    """forcar: usa esse layout (o teaser segue o layout do corte principal)."""
    if forcar == "zoom":
        return "zoom", None
    r = _rastrear_rostos(video, ini, fim)
    if not r:
        return "zoom", None
    vw, vh, pts, caixas = r
    if forcar == "rosto":
        cw, expr = _expr_crop(pts, vw, vh, fim - ini)
        return "rosto", (cw, int(vh) // 2 * 2, expr)
    if vw / vh > 1.2:
        split = _caixa_split(caixas, vw, vh, len(pts))
        if split:
            return "split", split
    achou = sum(1 for _, x in pts if x is not None)
    # ROSTO recorta só ~32% da largura de um vídeo 16:9. Em gameplay (GTA) o detector acha "rostos" de
    # personagens e cai nesse layout à toa, então exige rosto na maioria das amostras.
    if pts and achou / len(pts) >= 0.6 and vw / vh > 1.2:
        cw, expr = _expr_crop(pts, vw, vh, fim - ini)
        return "rosto", (cw, int(vh) // 2 * 2, expr)
    return "zoom", None


# ------------------------------------------------------------------ encoder
@functools.lru_cache(maxsize=None)
def _encoder_ok(ffmpeg, enc):
    r = subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.5",
                        "-c:v", enc, "-f", "null", "-"], capture_output=True)
    return r.returncode == 0


def args_encoder(ffmpeg, pref):
    if pref in ("auto", "h264_amf") and _encoder_ok(ffmpeg, "h264_amf"):
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]


def _layout(video, ini, fim, forcar=None):
    try:
        return escolher_layout(video, ini, fim, forcar)
    except Exception as e:
        log.warning("Detector de rosto falhou (%s) — usando layout ZOOM", e)
        return "zoom", None


# ------------------------------------------------------------------ acabamento profissional
MARGEM_CARD = 24          # no ZOOM o jogo vira um "card" com margem, cantos arredondados e sombra
RAIO_CARD = 34
SOMBRA = 36               # tamanho da sombra em volta do card (px)
PUSH = 0.035              # zoom lento e contínuo dentro de cada trecho (sensação de câmera viva)
EXT_AUDIO = (".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac")


def _par(x):
    return int(x) // 2 * 2


def _mascaras(ffmpeg, pasta, w, h):
    """PNG da máscara de cantos arredondados (w x h) e da sombra (RGBA, maior). Gera uma vez e reaproveita."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    masc, somb = pasta / f"mascara_{w}x{h}.png", pasta / f"sombra_{w}x{h}.png"
    if masc.exists() and somb.exists():
        return masc, somb
    r = RAIO_CARD
    dx = f"max(max({r}-X\\,X-{w - 1 - r})\\,0)"
    dy = f"max(max({r}-Y\\,Y-{h - 1 - r})\\,0)"
    lum = f"255*clip({r}+0.5-hypot({dx}\\,{dy})\\,0\\,1)"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=black:s={w}x{h}:d=0.04",
                    "-vf", f"format=gray,geq=lum='{lum}'", "-frames:v", "1", str(masc)], check=True)
    p = SOMBRA
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(masc), "-f", "lavfi",
                    "-i", f"color=black:s={w + 2 * p}x{h + 2 * p}:d=0.04", "-filter_complex",
                    f"[0]pad={w + 2 * p}:{h + 2 * p}:{p}:{p}:black,boxblur={p // 2}:3,"
                    f"colorlevels=romax=0.65:gomax=0.65:bomax=0.65,format=gray[a];[1]format=rgba[c];[c][a]alphamerge",
                    "-frames:v", "1", str(somb)], check=True)
    return masc, somb


def _slug(t):
    return _norm(t or "")


def nicho_cfg(cfg, nome):
    """Config do nicho pelo nome (agente.nichos)."""
    for n in (cfg.get("agente") or {}).get("nichos") or []:
        if nome and _slug(n.get("nome")) == _slug(nome):
            return n
    return {}


# "visual" do nicho: correção de cor/clima aplicada no vídeo inteiro (antes do zoom e dos textos)
VISUAIS = {
    # mistério: vinheta escura, cor mais fria e dessaturada, granulado leve de filme
    "misterio": "vignette=angle=PI/4.3,eq=saturation=0.86:gamma=0.97:contrast=1.04,"
                "colorbalance=rs=-0.04:bs=0.07:bm=0.03,noise=alls=7:allf=t+u,",
}
# caixa e texto do gancho grande por visual (cores ASS em BGR)
GANCHO_CORES = {"misterio": ("&H00FFFFFF", "&H001A14B4")}  # texto branco, caixa vermelho-escuro


def _musica(cfg, nicho=None):
    """Música de fundo opcional (use só música livre de direitos).
    Primeiro procura em musicas/<nicho> (ex.: musicas/misterios), depois em musicas/."""
    import random
    v = cfg.get("video") or {}
    if not v.get("musica", True) or not cfg.get("_base"):
        return None
    raiz = Path(cfg["_base"]) / "musicas"
    for pasta in ([raiz / _slug(nicho)] if nicho else []) + [raiz]:
        arqs = [a for a in pasta.glob("*") if a.suffix.lower() in EXT_AUDIO] if pasta.is_dir() else []
        if arqs:
            return random.choice(arqs)
    return None


def _whoosh(cfg):
    """Efeito sonoro da transição: efeitos/whoosh.* se existir; senão um whoosh sintetizado."""
    if cfg.get("_base"):
        for a in sorted((Path(cfg["_base"]) / "efeitos").glob("whoosh*")):
            if a.suffix.lower() in EXT_AUDIO:
                return a
    return None


def _filtro_base(i, layout, dados, zoom_jogo=ZOOM_JOGO, card=None):
    """Imagem 9:16 da entrada i (sem rótulo de saída). card = (w, h, idx_mascara, idx_sombra) no ZOOM."""
    if layout == "rosto":
        cw, ch, expr = dados
        return (f"[{i}:v]crop={cw}:{ch}:x='{expr}':y=0,scale={W}:{H}:flags=lanczos,"
                f"eq=contrast=1.04:saturation=1.08,unsharp=5:5:0.6")
    if layout == "split":
        cw, ch, cx, cy = dados
        baixo = H - TOPO_SPLIT
        return (f"[{i}:v]split=2[t{i}][g{i}];"
                f"[t{i}]crop={cw}:{ch}:{cx}:{cy},scale={W}:{TOPO_SPLIT}:flags=lanczos,"
                f"eq=contrast=1.05:saturation=1.1,unsharp=5:5:0.5,setsar=1[top{i}];"
                f"[g{i}]scale=-2:{baixo}:flags=lanczos,crop={W}:{baixo},eq=contrast=1.06:saturation=1.12,"
                f"unsharp=5:5:0.4,setsar=1[bot{i}];"
                f"[top{i}][bot{i}]vstack=inputs=2,drawbox=x=0:y={TOPO_SPLIT - 3}:w={W}:h=6:color=0xFE2C55:t=fill")
    # desfoque feito em 1/4 da resolução e ampliado: mesmo visual, bem mais rápido (importante no servidor)
    fundo = (f"[a{i}]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
             f"boxblur=8:3,scale={W}:{H}:flags=bicubic,eq=brightness=-0.14:saturation=1.25[bg{i}];")
    if card:
        cw, ch, im, isb = card
        return (f"[{i}:v]split=2[a{i}][b{i}];" + fundo +
                f"[b{i}]scale={_par(cw * zoom_jogo)}:{ch}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={cw}:{ch},eq=contrast=1.06:saturation=1.12,unsharp=5:5:0.4,format=rgba[fr{i}];"
                f"[{im}:v]loop=loop=-1:size=1:start=0,format=gray[m{i}];[fr{i}][m{i}]alphamerge=shortest=1[fg{i}];"
                f"[{isb}:v]loop=loop=-1:size=1:start=0[sb{i}];[bg{i}][sb{i}]overlay=(W-w)/2:(H-h)/2+72:shortest=1[bs{i}];"
                f"[bs{i}][fg{i}]overlay=(W-w)/2:(H-h)/2+60:format=auto,format=yuv420p")
    return (f"[{i}:v]split=2[a{i}][b{i}];" + fundo +
            f"[b{i}]scale=trunc({W}*{zoom_jogo:.3f}/2)*2:-2:flags=lanczos,crop=min(iw\\,{W}):ih,"
            f"eq=contrast=1.06:saturation=1.12,unsharp=5:5:0.4[fg{i}];"
            f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2+60")


def _audio_pecas(i, segs):
    """Áudio do trecho i só com as falas, cada pedaço com micro fade (sem 'estalo' nos jump cuts)."""
    k = len(segs)
    f = 0.012
    partes = [f"[{i}:a]asplit={k}" + "".join(f"[s{i}_{j}]" for j in range(k)) + ";" if k > 1 else ""]
    nomes = []
    for j, (a, b) in enumerate(segs):
        ent = f"[s{i}_{j}]" if k > 1 else f"[{i}:a]"
        d = b - a
        partes.append(f"{ent}atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,aformat=channel_layouts=stereo,"
                      f"afade=t=in:d={f}:curve=qsin,afade=t=out:st={max(0, d - f):.3f}:d={f}:curve=qsin[p{i}_{j}];")
        nomes.append(f"[p{i}_{j}]")
    partes.append("".join(nomes) + f"concat=n={k}:v=0:a=1,atempo={VELOC},aresample=48000[a{i}]")
    return "".join(partes)


def renderizar(ffmpeg, video, palavras, corte, cfg, pasta_saida, nome):
    """corte: inicio, fim, titulo e opcionais texto_topo, teaser=(a, b), rotulo, cta, gancho."""
    pasta_saida = Path(pasta_saida)
    pasta_saida.mkdir(parents=True, exist_ok=True)
    ini, fim = corte["inicio"], corte["fim"]
    pecas = []
    tz = corte.get("teaser")
    if tz and cfg["video"].get("teaser", True):
        pecas.append((tz[0], tz[1], segmentos(palavras, tz[0], tz[1], cfg)))
    pecas.append((ini, fim, segmentos(palavras, ini, fim, cfg)))
    ass = pasta_saida / f"{nome}.ass"
    v = cfg.get("video") or {}
    if v.get("layout", "auto") == "inteiro":
        principal, dados_p = "zoom", None  # mostra o quadro inteiro da fonte num card (sem recortar rosto/jogo)
    else:
        principal, dados_p = _layout(video, ini, fim)
    nicho = nicho_cfg(cfg, corte.get("nicho"))
    visual = nicho.get("visual") if v.get("visual_por_nicho", True) else None
    zoom_jogo = max(1.0, float(v.get("zoom_jogo", ZOOM_JOGO)))
    punch = float(v.get("punch_in", PUNCH_IN))
    punch_ini = float(v.get("punch_inicio", PUNCH_INICIO))
    push = float(v.get("zoom_suave", PUSH))
    if principal == "rosto":
        punch, punch_ini = 0.0, 0.0  # ROSTO já é um recorte bem fechado: zoom extra fica exagerado
    card = None
    if principal == "zoom" and v.get("moldura", True):
        cw = _par(W - 2 * MARGEM_CARD)
        ch = _par(cw * zoom_jogo * 9 / 16)
        try:
            base_cache = Path(cfg["_base"]) / "cache" if cfg.get("_base") else pasta_saida
            card = (cw, ch, *_mascaras(ffmpeg, base_cache, cw, ch))
        except Exception as e:
            log.warning("Moldura do card falhou (%s) — sem cantos arredondados", e)
    entradas, cadeias, layouts, dadoss = [], [], [], []
    # entradas: um vídeo por trecho; depois máscara/sombra do card; depois música/whoosh
    n = len(pecas)
    extra = n
    for i, (a, b, segs) in enumerate(pecas):
        if i == n - 1 or principal != "rosto":
            layout, dados = principal, dados_p  # teaser = mesmo enquadramento do corte (split/zoom são fixos)
        else:
            layout, dados = _layout(video, a, b, forcar="rosto")
        layouts.append(layout)
        dadoss.append(dados)
        entradas += ["-ss", f"{a:.2f}", "-to", f"{b:.2f}", "-i", str(Path(video).resolve())]
    entradas_audio = list(entradas)  # o áudio sai numa passada própria (ver "som" abaixo)
    extra_a = n
    cards = []
    for i in range(n):
        if card and layouts[i] == "zoom":
            # imagem lida 1x e repetida DENTRO do filtro (loop): "-loop 1" na entrada enchia a memória (>6 GB)
            entradas += ["-i", str(Path(card[2]).resolve()), "-i", str(Path(card[3]).resolve())]
            cards.append((card[0], card[1], extra, extra + 1))
            extra += 2
        else:
            cards.append(None)
    for i, (a, b, segs) in enumerate(pecas):
        sel = "+".join(f"between(t,{x:.3f},{y:.3f})" for x, y in segs)
        cadeias.append(f"{_filtro_base(i, layouts[i], dadoss[i], zoom_jogo, cards[i])},"
                       f"select='{sel}',setpts=N/FRAME_RATE/TB,"
                       f"setpts=PTS/{VELOC},fps=30,setsar=1[v{i}]")
    cadeias_a = [_audio_pecas(i, segs) for i, (a, b, segs) in enumerate(pecas)]
    y_tit, y_leg = POSICOES.get(principal, (250, 1480))
    y_cta = y_gancho = None
    if principal == "zoom" and not card:
        alt = _par(W * zoom_jogo * 9 / 16)  # altura do vídeo na tela
        topo_v = (H - alt) // 2 + 60
        y_tit = max(200, topo_v - 260)
        y_leg = min(topo_v + alt - 30, 1300)  # na borda de baixo do vídeo e dentro da margem segura (y ≤ 1420)
        y_gancho = topo_v - 30
    if any(cards):
        # textos colados no card: título logo acima, legenda logo abaixo, chamada final embaixo da legenda
        topo_card = (H - card[1]) // 2 + 60
        base_card = topo_card + card[1]
        y_tit = max(330, topo_card - 330)
        y_leg = base_card + 150
        y_cta = min(H - 150, y_leg + 190)
        y_gancho = topo_card - 40
    pos_marca = ((MARGEM_CARD + 22, topo_card + 18) if any(cards) else
                 (30, topo_v + 16) if principal == "zoom" and not card else None)
    dur_f = sum(duracao_final(s) for _, _, s in pecas)
    t_corte = duracao_final(pecas[0][2]) if n > 1 else None  # momento em que o teaser vira o corte
    gerar_ass(palavras, pecas, corte.get("titulo", ""), cfg["video"]["cor_legenda"], ass, y_leg,
              gancho=corte.get("gancho", ""), cta=corte.get("cta"), texto_topo=corte.get("texto_topo", ""),
              rotulo=corte.get("rotulo", ""), y_titulo=y_tit, y_cta=y_cta, destaques=corte.get("destaques"),
              y_gancho=y_gancho, credito=corte.get("canal") or "",
              marca=((pos_marca[0], pos_marca[1], v.get("marca", "@mbtake99"))
                     if pos_marca and v.get("marca", "@mbtake99") else None), **({"cor_gancho": GANCHO_CORES[visual][0], "caixa_gancho": GANCHO_CORES[visual][1]}
                                    if visual in GANCHO_CORES else {}))
    # zoom: empurrão lento dentro de cada trecho + punch-in nos trechos alternados + "soco" no começo
    zs, ps, acc, j = [], [], 0.0, 0
    for _, _, segs in pecas:
        for a, b in segs:
            d = (b - a) / VELOC
            if d > 0.4:
                ps.append(f"between(t,{acc:.3f},{acc + d:.3f})*(t-{acc:.3f})/{d:.3f}")
            if j % 2 == 1 and d > 0.6:
                zs.append(f"between(t,{acc:.3f},{acc + d:.3f})")
            acc += d
            j += 1
    zexp = "+".join(zs[:60]) or "0"
    pexp = "+".join(ps[:60]) or "0"
    impactos = tempos_destaque(palavras, pecas, corte.get("destaques")) if v.get("impacto", True) else []
    imp = float(v.get("impacto_zoom", 0.10))
    # punch-in na palavra de ênfase: aproxima em 0,3 s, SEGURA ~1,4 s e volta em 0,4 s. Zoom-relâmpago de 0,3 s
    # lê como tique (regra do Edit Labs: punch-in de 1,05-1,15 com no mínimo 1,2 s, só em número/revelação/reação)
    iexp = "+".join(f"min(1,max(0,(t-{x:.3f})/0.3))*min(1,max(0,({x + 2.1:.3f}-t)/0.4))" for x in impactos) or "0"
    fator = (f"(1+{push:.3f}*({pexp})+{punch:.3f}*({zexp})+{punch_ini:.3f}*max(0,1-t/0.35)+{imp:.3f}*({iexp}))")
    # tremida curta (câmera) no começo e nas 2 primeiras palavras-chave; só existe quando há zoom sobrando
    tremer = [0.0] if v.get("tremida", True) else []  # tremida só no impacto do gancho, nunca nas falas
    sexp = "+".join(f"between(t,{x:.3f},{x + 0.28:.3f})" for x in tremer) or "0"
    dx = f"14*sin(t*83)*({sexp})"
    dy = f"10*cos(t*67)*({sexp})"
    zoom = (f"scale=w='trunc({W}*{fator}/2)*2':h='trunc({H}*{fator}/2)*2':eval=frame:flags=bicubic,"
            f"crop={W}:{H}:'max(0,min(iw-{W},(iw-{W})/2+{dx}))':'max(0,min(ih-{H},(ih-{H})/2+{dy}))'")
    flash = (f",eq=brightness='0.28*max(0\\,1-abs(t-{t_corte:.3f})/0.09)':eval=frame"
             if t_corte and v.get("efeitos", True) else "")
    barra = (f"color=c=0xFE2C55:s={W}x12:d={dur_f + 1:.2f}[pb];"
             f"[vs][pb]overlay=x='-{W}+{W}*t/{dur_f:.3f}':y=0:shortest=1"
             if v.get("barra_progresso", False) else "[vs]null")
    juntar = "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]"
    juntar_a = "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[ac]"
    # ----- som: voz + música com ducking (abaixa sozinha quando tem fala) + whoosh na transição
    audio, fonte_voz = [], "[ac]"
    mus = _musica(cfg, corte.get("nicho"))
    if mus:
        vol = float(v.get("musica_volume", 0.22))
        entradas_audio += ["-stream_loop", "-1", "-i", str(Path(mus).resolve())]
        audio.append(f"[{extra_a}:a]atrim=0:{dur_f:.3f},asetpts=PTS-STARTPTS,aresample=48000,"
                     f"aformat=channel_layouts=stereo,volume={vol:.2f},afade=t=in:d=1.2,"
                     f"afade=t=out:st={max(0, dur_f - 1.5):.3f}:d=1.5[mus];"
                     f"[ac]asplit=2[voz][chave];"
                     f"[mus][chave]sidechaincompress=threshold=0.02:ratio=9:attack=15:release=400[mduck];"
                     f"[voz][mduck]amix=inputs=2:duration=first:normalize=0[am]")
        fonte_voz = "[am]"
        extra_a += 1
        log.info("🎵 Música de fundo: %s", Path(mus).name)
    if t_corte and t_corte > 0.4 and v.get("efeitos", True):
        pico = 0.36
        atraso = int(max(0, t_corte - pico) * 1000)
        wh = _whoosh(cfg)
        if wh:
            entradas_audio += ["-i", str(Path(wh).resolve())]
            src = f"[{extra_a}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.6"
            extra_a += 1
        else:
            src = (f"anoisesrc=d=0.5:c=pink:a=0.5:r=48000,highpass=f=350,lowpass=f=4500,"
                   f"afade=t=in:d={pico}:curve=exp,afade=t=out:st={pico}:d=0.14,"
                   f"aformat=channel_layouts=stereo,volume=0.45")
        audio.append(f"{src},adelay={atraso}|{atraso}[wh];"
                     f"{fonte_voz}[wh]amix=inputs=2:duration=first:normalize=0[aw]")
        fonte_voz = "[aw]"
    if v.get("sfx", True):
        sons = []
        if corte.get("texto_topo") or corte.get("gancho"):
            sons.append("aevalsrc='0.9*sin(2*PI*(70-40*t)*t)*exp(-6*t)':s=48000:d=0.6")  # boom grave do gancho
        for x in impactos:
            ms = int(x * 1000)
            sons.append(f"aevalsrc='0.5*sin(2*PI*1150*t)*exp(-38*t)+0.25*sin(2*PI*2300*t)*exp(-55*t)':s=48000:d=0.12,"
                        f"adelay={ms}|{ms}")
        if sons:
            rot = "".join(f"[sx{j}]" for j in range(len(sons)))
            audio.append(";".join(f"{x},aformat=channel_layouts=stereo,volume=0.16[sx{j}]" for j, x in enumerate(sons)) +
                         f";{fonte_voz}{rot}amix=inputs={len(sons) + 1}:duration=first:normalize=0[asx]")
            fonte_voz = "[asx]"
    filtro = (";".join(cadeias) + ";" + juntar + ";"
              f"[vc]{VISUAIS.get(visual, '')}{zoom}{flash},subtitles={ass.name}[vs];{barra},format=yuv420p[v]")
    filtro_a = (";".join(cadeias_a) + ";" + juntar_a + ";" + ("".join(x + ";" for x in audio)) +
                f"{fonte_voz}loudnorm=I=-14:TP=-1.2:LRA=11,aresample=48000,"
                f"afade=t=out:st={max(0.0, dur_f - 0.1):.3f}:d=0.1[a]")
    saida = pasta_saida / f"{nome}.mp4"
    som = pasta_saida / f"{nome}.som.wav"
    # Áudio e vídeo em passadas separadas: no mesmo filtro o ffmpeg lia o áudio adiantado e guardava os quadros
    # de vídeo na memória enquanto o vídeo (lento) era processado — passava de 6 GB num corte de 25s.
    # Roda dentro da pasta para o caminho da legenda não ter "C:" (quebra o filtro no Windows).
    r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", *entradas_audio, "-filter_complex", filtro_a,
                        "-map", "[a]", "-c:a", "pcm_s16le", "-t", f"{dur_f:.3f}", som.name],
                       cwd=pasta_saida, capture_output=True, text=True)
    if r.returncode != 0:
        som.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg (áudio) falhou: {r.stderr[-800:]}")
    entradas += ["-i", som.name]
    cmd = [ffmpeg, "-y", "-loglevel", "error", *entradas, "-filter_complex", filtro, "-map", "[v]",
           "-map", f"{extra}:a", *args_encoder(ffmpeg, cfg["video"]["encoder"]), "-r", "30",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{dur_f:.3f}", saida.name]
    r = subprocess.run(cmd, cwd=pasta_saida, capture_output=True, text=True)
    som.unlink(missing_ok=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg falhou: {r.stderr[-800:]}")
    ass.unlink(missing_ok=True)
    log.info("Layout usado: %s%s%s%s (%.0fs)", layouts[-1].upper(), " + card" if any(cards) else "",
             " + teaser" if n > 1 else "", f" + visual {visual}" if visual in VISUAIS else "", dur_f)
    return saida


# ------------------------------------------------------------------ MODO VISUAL (construção / timelapse, sem fala)
def renderizar_visual(ffmpeg, video, dur_video, titulo, cfg, pasta_saida, nome, n=14, trecho=7.0, veloc=2.0):
    """Do começo ao fim da obra: n trechos espalhados pelo vídeo, acelerados, terminando na revelação final."""
    pasta_saida = Path(pasta_saida)
    pasta_saida.mkdir(parents=True, exist_ok=True)
    ini, fim = dur_video * 0.03, dur_video * 0.985 - trecho
    pontos = [ini + (fim - ini) * i / (n - 1) for i in range(n)]
    entradas = []
    for p in pontos:
        entradas += ["-ss", f"{p:.2f}", "-t", f"{trecho:.2f}", "-i", str(Path(video).resolve())]
    dur_f = n * trecho / veloc
    ass = pasta_saida / f"{nome}.ass"
    gerar_ass([], [(0.0, dur_f * VELOC, [(0.0, dur_f * VELOC)])], titulo, cfg["video"]["cor_legenda"], ass, 1560,
              gancho="ESPERA O FINAL")
    partes_v = "".join(f"[{i}:v]setpts=PTS-STARTPTS,setpts=PTS/{veloc},fps=30,"
                       f"scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[v{i}];"
                       f"[{i}:a]asetpts=PTS-STARTPTS,atempo={veloc},aresample=44100[a{i}];" for i in range(n))
    concat = "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca];"
    filtro = (partes_v + concat +
              "[cv]split=2[a][b];"
              f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:5,eq=brightness=-0.18[bg];"
              f"[b]scale=-2:1180,crop={W}:1180,eq=contrast=1.06:saturation=1.12[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2+40,subtitles={ass.name}[vs];"
              f"color=c=0xFE2C55:s={W}x14:d={dur_f + 1:.2f}[pb];"
              f"[vs][pb]overlay=x='-{W}+{W}*t/{dur_f:.3f}':y={H - 14}:shortest=1,format=yuv420p[v];"
              "[ca]loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
    saida = pasta_saida / f"{nome}.mp4"
    cmd = [ffmpeg, "-y", "-loglevel", "error", *entradas, "-filter_complex", filtro,
           "-map", "[v]", "-map", "[aout]", *args_encoder(ffmpeg, cfg["video"]["encoder"]),
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", saida.name]
    r = subprocess.run(cmd, cwd=pasta_saida, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg (visual) falhou: {r.stderr[-800:]}")
    ass.unlink(missing_ok=True)
    log.info("Layout usado: VISUAL (timelapse)")
    return saida


# ------------------------------------------------------------------ CAPA (thumbnail do post)
# A grade do perfil do TikTok mostra a capa cortada em 3:4: some ~240px em cima e embaixo.
# Por isso o selo da parte e o título ficam dentro da faixa y=240..1680, grandes e com fundo sólido.
FAIXA_CAPA = (560, 1290)  # (fim da faixa de cima, começo da faixa de baixo)


def _quadro_mais_nitido(video, dur):
    """Escolhe o quadro mais nítido entre 20% e 70% do vídeo (fora do 'soco' de zoom do começo)."""
    tempos = [dur * f for f in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7)]
    try:
        import cv2
    except ImportError:
        return dur * 0.35
    cap = cv2.VideoCapture(str(video))
    melhor, nota_m = dur * 0.35, -1.0
    for t in tempos:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok:
            continue
        cinza = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        luz = float(cinza.mean())
        if luz < 35 or luz > 225:  # quadro escuro/estourado não serve de capa
            continue
        nota = float(cv2.Laplacian(cinza, cv2.CV_64F).var())
        if nota > nota_m:
            melhor, nota_m = t, nota
    cap.release()
    return melhor


def gerar_capa(ffmpeg, video, dur, titulo, parte=None, destino=None):
    """Gera um .jpg 1080x1920 com selo 'PARTE N' grande e o título em destaque. Retorna o caminho."""
    import re
    video = Path(video)
    destino = Path(destino or video.with_suffix(".capa.jpg"))
    base = re.sub(r"\s*\(PARTE \d+\)\s*$", "", titulo or "", flags=re.I).strip()
    linhas = []
    if parte:
        # selo vermelho no topo da área visível da grade
        linhas.append(f"Dialogue: 1,0:00:00.00,0:00:05.00,Selo,,0,0,0,,{{\\an5\\pos({W // 2},400)}}PARTE {int(parte)}")
    if base:
        # título inteiro, sem cortar palavras: diminui a fonte até caber em 3 linhas
        for tam, max_c in ((108, 14), (92, 17), (80, 20), (68, 24)):
            txt = _quebrar_titulo(_esc(base).upper(), max_c)
            if len(" ".join(_esc(base).split())) <= sum(len(x) + 1 for x in txt.split("\\N")):
                break
        linhas.append(f"Dialogue: 1,0:00:00.00,0:00:05.00,Capa,,0,0,0,,{{\\an5\\pos({W // 2},1480)\\fs{tam}}}{txt}")
    ass = destino.with_suffix(".ass")
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Selo,Arial Black,150,&H00FFFFFF,&H00FFFFFF,&H00552CFE,&H00000000,1,0,0,0,100,100,2,0,3,28,0,8,40,40,0,1
Style: Capa,Arial Black,108,&H0000E5FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,6,0,5,50,50,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(linhas) + "\n", encoding="utf-8")
    t = _quadro_mais_nitido(video, dur)
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video.resolve()), "-frames:v", "1",
           "-vf", f"scale={W}:{H},eq=contrast=1.08:saturation=1.2,unsharp=5:5:0.6,"
           # faixas pretas escondem o título/legenda que já estão gravados no vídeo
           f"drawbox=x=0:y=0:w=iw:h={FAIXA_CAPA[0]}:color=black:t=fill,"
           f"drawbox=x=0:y={FAIXA_CAPA[1]}:w=iw:h=ih-{FAIXA_CAPA[1]}:color=black:t=fill,"
           f"subtitles={ass.name}",
           "-q:v", "2", destino.name]
    # roda dentro da pasta para o caminho da legenda não ter "C:" (quebra o filtro no Windows)
    r = subprocess.run(cmd, cwd=destino.parent, capture_output=True, text=True)
    ass.unlink(missing_ok=True)
    if r.returncode != 0 or not destino.exists():
        raise RuntimeError(f"ffmpeg (capa) falhou: {r.stderr[-400:]}")
    return destino
