"""CORTE SOB DEMANDA — corta um vídeo específico, sem passar pelos filtros do agente.

Uso (pelo cortar_video.bat ou no terminal da pasta):
  venv\\Scripts\\python.exe cortar_video.py "LINK ou texto de busca" [opções]

Opções:
  --palavras "roub,steal,keep,vida real"  palavras que marcam o momento que você quer (o corte começa nelas)
  --inicio 12 --fim 58                     ou diga o trecho exato em segundos (pula a busca por palavras)
  --janela 240                             quantos segundos do começo do vídeo analisar (padrão 240)
  --titulo "TEXTO NA TELA"                 título fixo (senão a IA cria)
  --so-gerar                               só gera o vídeo em 'prontos' (não entra na fila de postagem)

Prefere o áudio DUBLADO em português quando o vídeo tem (MrBeast tem); senão usa o original.
"""
import sys, re, time, shutil, argparse, datetime as dt
from pathlib import Path

import agente  # reaproveita config, log, pastas e banco do agente
from agente import BASE, PASTAS, carregar_cfg, log
from cortes import fontes, render, duracao
from cortes.db import DB
from cortes.ia import IA

PADRAO_BUSCA = "MrBeast Gaming Whatever You Steal in GTA 6, You Keep"
PADRAO_PALAVRAS = "roub,steal,keep,ficar com,fica com,vida real,real life,de verdade,pagar,pay"


def resolver(cfg, alvo):
    if alvo.startswith("http"):
        return fontes.info_completa(cfg, alvo)
    info = fontes.extrair(cfg, f"busca:{alvo}", f"ytsearch1:{alvo}",
                          fontes._opts(cfg, extract_flat=True), contar=False)
    ents = [e for e in (info.get("entries") or []) if e and e.get("id")]
    if not ents:
        raise SystemExit(f"Nada encontrado para: {alvo}")
    return fontes.info_completa(cfg, f"https://www.youtube.com/watch?v={ents[0]['id']}")


def tem_audio_pt(info):
    return any((f.get("language") or "").lower().startswith("pt") and f.get("acodec") not in (None, "none")
               for f in info.get("formats") or [])


def baixar_inicio(cfg, url, pasta, ini, fim, pt):
    from yt_dlp.utils import download_range_func
    h = cfg["video"]["qualidade_fonte"]
    aud = "ba[language^=pt]" if pt else "ba"
    fmt = f"bv*[height<={h}][ext=mp4]+{aud}/bv*[height<={h}]+{aud}/bv*[height<={h}]+ba/b[height<={h}]/b"
    o = fontes._opts(cfg, outtmpl=str(Path(pasta) / "trecho.%(ext)s"), format=fmt, merge_output_format="mp4",
                     ignoreerrors=False, download_ranges=download_range_func(None, [(ini, fim)]),
                     force_keyframes_at_cuts=True)
    fontes.extrair(cfg, f"download:{url}", url, o, download=True, contar=False)
    arqs = [p for p in Path(pasta).glob("trecho*") if p.suffix in (".mp4", ".mkv", ".webm")]
    if not arqs:
        raise SystemExit("O download do trecho não gerou arquivo.")
    return max(arqs, key=lambda p: p.stat().st_size)


def achar_momento(palavras, chaves, dmin, dmax):
    """Primeira frase que contém uma das palavras-chave -> corte de dmin..dmax s terminando em fim de frase."""
    texto = [(i, w["w"].lower()) for i, w in enumerate(palavras)]
    hit = next((i for i, t in texto if any(k in t or k in " ".join(x["w"].lower() for x in palavras[max(0, i - 2):i + 1])
                                            for k in chaves)), None)
    if hit is None:
        return None
    # volta até o começo da frase (palavra anterior termina com . ? !) no máximo 8s
    i0 = hit
    while i0 > 0 and not palavras[i0 - 1]["w"].endswith((".", "?", "!")) and palavras[hit]["s"] - palavras[i0 - 1]["s"] < 8:
        i0 -= 1
    ini = max(0.0, palavras[i0]["s"] - 0.15)
    # termina no primeiro fim de frase depois de dmin; se não houver, corta em dmax
    fim = ini + dmax
    for w in palavras[i0:]:
        if w["e"] - ini >= dmin and w["w"].endswith((".", "!", "?")):
            fim = w["e"] + 0.35
            break
        if w["e"] - ini > dmax:
            break
    return ini, min(fim, ini + dmax)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("alvo", nargs="?", default=PADRAO_BUSCA)
    ap.add_argument("--palavras", default=None)
    ap.add_argument("--inicio", type=float)
    ap.add_argument("--fim", type=float)
    ap.add_argument("--janela", type=float, default=240)
    ap.add_argument("--titulo")
    ap.add_argument("--tema", default="GTA 6 curiosidades")  # precisa bater com o 'foco' do config
    ap.add_argument("--so-gerar", action="store_true")
    a = ap.parse_args()

    cfg = carregar_cfg()
    db = DB(PASTAS["dados"] / "agente.db")
    ia = IA(cfg)

    log.info("🎯 Corte sob demanda: %s", a.alvo)
    info = resolver(cfg, a.alvo)
    vid, url = info["id"], info.get("webpage_url") or f"https://www.youtube.com/watch?v={info['id']}"
    canal = info.get("channel") or info.get("uploader") or ""
    dur = info.get("duration") or a.janela
    pt = tem_audio_pt(info)
    log.info("Vídeo: %s (%s, %.0f min) — áudio %s", info.get("title"), canal, dur / 60,
             "DUBLADO em português ✅" if pt else "original (sem dublagem pt)")

    manual = a.inicio is not None and a.fim is not None
    modo_palavras = bool(a.palavras) or a.alvo == PADRAO_BUSCA
    if manual:
        ini_j, fim_j = max(0.0, a.inicio - 5), min(dur, a.fim + 5)
    elif modo_palavras:
        ini_j, fim_j = 0.0, min(dur, a.janela)
    else:
        # automático: trecho mais reassistido do vídeo (mapa do YouTube); sem mapa, o começo
        pk = fontes.picos(info, n=1, janela=150)
        if pk:
            ini_j, fim_j = max(0.0, pk[0][0] - 15), min(dur, pk[0][1] + 15)
            log.info("Trecho mais reassistido: %d:%02d", int(pk[0][0] // 60), int(pk[0][0] % 60))
        else:
            ini_j, fim_j = 0.0, min(dur, a.janela)
    pasta = PASTAS["trabalho"] / f"manual_{vid}"
    try:
        arq = baixar_inicio(cfg, url, pasta, ini_j, fim_j, pt)
        if not pt:
            cfg["agente"]["idioma"] = "en"  # transcreve no idioma falado
        palavras = ia.transcrever(cfg["_ffmpeg"], arq, pasta, fim_j - ini_j)
        if not palavras:
            raise SystemExit("Transcrição veio vazia.")

        dmin, amin, amax, dmax, _ = duracao.limites(cfg)
        ia_titulo = ia_topo = None
        if manual:
            ini, fim = a.inicio - ini_j, a.fim - ini_j
        else:
            m = None
            if not modo_palavras:
                cfg["agente"]["nota_minima"] = 0  # pedido manual: sempre entrega o melhor que achar
                try:
                    cs = ia.escolher_cortes(palavras, info.get("title") or "", a.tema, 1,
                                            picos=[(0, fim_j - ini_j, 1.0)])
                    if cs:
                        m = (cs[0]["inicio"], cs[0]["fim"])
                        ia_titulo = cs[0].get("titulo")
                        ia_topo = cs[0].get("texto_topo")
                except Exception as e:
                    log.info("IA não escolheu o trecho (%s) — usando palavras-chave", e)
            if not m:
                chaves = [k.strip().lower() for k in (a.palavras or PADRAO_PALAVRAS).split(",") if k.strip()]
                m = achar_momento(palavras, chaves, amin, amax)
            if not m:  # último recurso: o começo do trecho analisado
                ws = palavras[0]["s"]
                m = (ws, min(ws + amax, palavras[-1]["e"]))
            ini, fim = m
            aj = duracao.ajustar(palavras, ini, fim, cfg)  # mesmas regras do agente (sem silêncios, frases inteiras)
            if aj:
                ini, fim, _ = aj
            else:
                log.warning("⚠️ Trecho não chega a %ss mesmo juntando frases vizinhas: não será postado", dmin)
        trecho_txt = " ".join(w["w"] for w in palavras if ini <= w["s"] <= fim)
        log.info("Trecho escolhido %.1fs–%.1fs do vídeo: %s", ini + ini_j, fim + ini_j, trecho_txt[:200])

        t = {}
        try:
            t = ia.titulo_visual(f"{info.get('title')} — fala: {trecho_txt[:300]}", a.tema) or {}
        except Exception as e:
            log.info("IA do título indisponível (%s) — usando título padrão", e)
        titulo = (a.titulo or ia_titulo or t.get("titulo") or "VOCÊ PRECISA VER ISSO").upper()
        corte = {"inicio": ini, "fim": fim, "titulo": titulo, "gancho": "ESPERA O FINAL", "texto_topo": ia_topo or ""}
        nome = f"{dt.datetime.now():%Y%m%d_%H%M}_{vid}_manual"
        saida = render.renderizar(cfg["_ffmpeg"], arq, palavras, corte, cfg, PASTAS["prontos"], nome)
        leg = t.get("legenda") or "Você roubaria o quê? 👀"
        desc = f"{leg}\n\n{t.get('hashtags', '')} {cfg['tiktok']['hashtags_fixas']}".strip()
        if canal:
            desc += f"\n📺 Crédito: {canal}"
        (PASTAS["prontos"] / f"{nome}.txt").write_text(desc, encoding="utf-8")

        if not a.so_gerar:
            db.x("INSERT OR IGNORE INTO fontes VALUES(?,?,?,?,?,?,?,NULL)",
                 vid, url, info.get("title"), canal, a.tema, "ok", time.time())
            st = "revisao" if cfg["tiktok"].get("aprovacao_manual", False) else "fila"
            db.x("""INSERT INTO cortes(fonte,tema,arquivo,titulo,legenda,inicio,fim,nota,status,criado,revisao)
                    VALUES(?,?,?,?,?,?,?,99,?,?,?)""",
                 vid, a.tema, str(saida), titulo, desc, ini + ini_j, fim + ini_j, st, time.time(), "corte sob demanda")
            log.info("✅ Pronto e na FRENTE da fila (posta no próximo horário liberado): %s", saida.name)
        else:
            log.info("✅ Pronto (só gerado, fora da fila): %s", saida)
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


if __name__ == "__main__":
    main()
