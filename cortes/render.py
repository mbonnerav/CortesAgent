"""Gera o corte vertical 1080x1920.

Layouts automáticos:
 - ROSTO: detecta rostos (OpenCV) e faz crop 9:16 em tela cheia seguindo quem fala (troca de câmera acompanha)
 - SPLIT: gameplay com facecam pequena no canto (streamer): rosto em cima, jogo embaixo (formato clássico de cortes)
 - ZOOM:  sem rosto (gameplay, jogo, tela): vídeo grande ampliado no centro + fundo desfocado
O teaser usa sempre o mesmo layout do corte (sem "pulo" de enquadramento no começo).
Legenda: 2 a 4 palavras por vez, grande, centralizada, com contorno, "pop" e palavra falada em amarelo.
Topo: pergunta/mistério nos 3 primeiros segundos, depois o título. Teaser opcional (2-3s do gancho) no começo.
"""
import subprocess, logging, functools, statistics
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
    ps, linhas, atual = t.split(), [], ""
    for p in ps:
        if len(atual) + len(p) + 1 > max_c and atual:
            linhas.append(atual)
            atual = p
        else:
            atual = (atual + " " + p).strip()
    if atual:
        linhas.append(atual)
    return "\\N".join(linhas[:3])


LEG_MAX_CHARS = 16  # cabe numa linha em 1080px com a fonte da legenda


def _grupos_legenda(ws):
    """2 a 4 palavras por vez (menos só quando a frase acaba ou a palavra é longa demais)."""
    grupos, g = [], []
    for w in ws:
        txt = " ".join(x["w"] for x in g + [w])
        if g and (len(g) >= 4 or (len(g) >= 2 and len(txt) > LEG_MAX_CHARS)):
            grupos.append(g)
            g = []
        g.append(w)
        if len(g) >= 2 and w["w"].endswith((".", "?", "!", ",")):
            grupos.append(g)
            g = []
    if g:
        grupos.append(g)
    return grupos


def gerar_ass(palavras, pecas, titulo, cor, destino, y_legenda=1290, gancho="", cta=None, texto_topo="", rotulo="",
              y_titulo=250):
    """pecas = [(ini, fim, segs), ...] na ordem em que aparecem no vídeo final (teaser, corte)."""
    linhas = []
    pos = f"\\an5\\pos({W // 2},{y_legenda})"
    off = 0.0
    for ini, fim, segs in pecas:
        M = lambda t, ini=ini, segs=segs, off=off: off + mapear(t - ini, segs)
        ws = [w for w in palavras if w["s"] >= ini - 0.05 and w["e"] <= fim + 0.05]
        grupos = _grupos_legenda(ws)
        for gi, grupo in enumerate(grupos):
            fim_grupo = grupos[gi + 1][0]["s"] if gi + 1 < len(grupos) else grupo[-1]["e"] + 0.3
            for i, w in enumerate(grupo):
                a = M(w["s"])
                b = M(min(grupo[i + 1]["s"] if i + 1 < len(grupo) else fim_grupo, fim))
                if b - a < 0.06:
                    b = a + 0.06
                pop = "\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)" if i == 0 else ""
                txt = " ".join(
                    (f"{{\\c{cor}}}{_esc(x['w']).upper()}{{\\c&H00FFFFFF}}" if j == i else _esc(x["w"]).upper())
                    for j, x in enumerate(grupo))
                linhas.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Legenda,,0,0,0,,{{{pos}{pop}}}{txt}")
        off += duracao_final(segs)
    dur = off
    t_topo = min(3.0, dur) if texto_topo else 0.0
    if texto_topo:
        # pergunta/mistério fixa no topo nos 3 primeiros segundos
        linhas.append(f"Dialogue: 1,{_ts(0)},{_ts(t_topo)},Topo,,0,0,0,,"
                      f"{{\\an8\\pos({W // 2},{y_titulo - 20})\\fscx80\\fscy80\\t(0,150,\\fscx100\\fscy100)}}"
                      f"{_quebrar_titulo(_esc(texto_topo).upper(), 18)}")
        if rotulo:
            linhas.append(f"Dialogue: 1,{_ts(0)},{_ts(t_topo)},Gancho,,0,0,0,,"
                          f"{{\\an8\\pos({W // 2},{max(40, y_titulo - 105)})}}{_esc(rotulo).upper()}")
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
                      f"{{\\an5\\pos({W // 2},{y_legenda - 190})\\fad(150,0)}}{_quebrar_titulo(_esc(cta).upper(), 24)}")
    cab = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Legenda,Arial Black,90,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,1,0,1,7,4,5,40,40,0,1
Style: Gancho,Arial Black,58,&H0000E5FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,6,3,5,40,40,0,1
Style: Titulo,Arial Black,76,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,20,0,8,60,60,0,1
Style: Topo,Arial Black,78,&H0000E5FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,20,0,8,60,60,0,1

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
FG_ZOOM = 1300            # altura do jogo no layout ZOOM (antes 1180: sobrava fundo desfocado demais)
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
    if pts and achou / len(pts) >= 0.35 and vw / vh > 1.2:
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


def _filtro_base(i, layout, dados):
    """Imagem 9:16 da entrada i (sem rótulo de saída)."""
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
    return (f"[{i}:v]split=2[a{i}][b{i}];"
            f"[a{i}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:5,eq=brightness=-0.25[bg{i}];"
            f"[b{i}]scale=-2:{FG_ZOOM}:flags=lanczos,crop={W}:{FG_ZOOM},eq=contrast=1.06:saturation=1.12,"
            f"unsharp=5:5:0.4[fg{i}];"
            f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2+60")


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
    entradas, cadeias, layouts = [], [], []
    principal, dados_p = _layout(video, ini, fim)
    for i, (a, b, segs) in enumerate(pecas):
        if i == len(pecas) - 1 or principal != "rosto":
            layout, dados = principal, dados_p  # teaser = mesmo enquadramento do corte (split/zoom são fixos)
        else:
            layout, dados = _layout(video, a, b, forcar="rosto")
        layouts.append(layout)
        sel = "+".join(f"between(t,{x:.3f},{y:.3f})" for x, y in segs)
        entradas += ["-ss", f"{a:.2f}", "-to", f"{b:.2f}", "-i", str(Path(video).resolve())]
        cadeias.append(f"{_filtro_base(i, layout, dados)},select='{sel}',setpts=N/FRAME_RATE/TB,"
                       f"setpts=PTS/{VELOC},fps=30,setsar=1[v{i}];"
                       f"[{i}:a]aselect='{sel}',asetpts=N/SR/TB,atempo={VELOC},aresample=48000[a{i}]")
    y_tit, y_leg = POSICOES.get(principal, (250, 1480))
    dur_f = sum(duracao_final(s) for _, _, s in pecas)
    gerar_ass(palavras, pecas, corte.get("titulo", ""), cfg["video"]["cor_legenda"], ass, y_leg,
              gancho=corte.get("gancho", ""), cta=corte.get("cta"), texto_topo=corte.get("texto_topo", ""),
              rotulo=corte.get("rotulo", ""), y_titulo=y_tit)
    # punch-in: trechos alternados ficam 7% mais próximos (efeito de corte frequente)
    zs, acc, j = [], 0.0, 0
    for _, _, segs in pecas:
        for a, b in segs:
            d = (b - a) / VELOC
            if j % 2 == 1 and d > 0.6:
                zs.append(f"between(t,{acc:.3f},{acc + d:.3f})")
            acc += d
            j += 1
    zexp = "+".join(zs[:60]) or "0"
    fator = f"(1+0.07*({zexp})+0.14*max(0,1-t/0.35))"  # início com "soco" de zoom que assenta
    zoom = (f"scale=w='trunc({W}*{fator}/2)*2':h='trunc({H}*{fator}/2)*2':eval=frame,"
            f"crop={W}:{H}:(iw-{W})/2:(ih-{H})/2")
    barra = (f"color=c=0xFE2C55:s={W}x14:d={dur_f + 1:.2f}[pb];"
             f"[vs][pb]overlay=x='-{W}+{W}*t/{dur_f:.3f}':y={H - 14}:shortest=1")
    juntar = "".join(f"[v{i}][a{i}]" for i in range(len(pecas))) + f"concat=n={len(pecas)}:v=1:a=1[vc][ac]"
    filtro = (";".join(cadeias) + ";" + juntar + ";"
              f"[vc]{zoom},subtitles={ass.name}[vs];{barra},format=yuv420p[v];"
              f"[ac]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    saida = pasta_saida / f"{nome}.mp4"
    cmd = [ffmpeg, "-y", "-loglevel", "error", *entradas, "-filter_complex", filtro, "-map", "[v]", "-map", "[a]",
           *args_encoder(ffmpeg, cfg["video"]["encoder"]), "-r", "30",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", saida.name]
    # roda dentro da pasta para o caminho da legenda não ter "C:" (quebra o filtro no Windows)
    r = subprocess.run(cmd, cwd=pasta_saida, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg falhou: {r.stderr[-800:]}")
    ass.unlink(missing_ok=True)
    log.info("Layout usado: %s%s (%.0fs)", layouts[-1].upper(), " + teaser" if len(pecas) > 1 else "", dur_f)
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
