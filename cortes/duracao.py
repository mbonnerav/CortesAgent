"""Regras de duração do vídeo FINAL (depois do jump cut e da aceleração).

- abaixo de MIN_SEC: nunca é postado
- ideal: ALVO_MIN a ALVO_MAX
- até MAX_SEC só quando a nota da IA é alta (NOTA_PARA_LONGO)
Corte curto é estendido juntando frases INTEIRAS vizinhas (antes e depois), nunca no meio de uma frase.
"""
import logging, subprocess, re
from pathlib import Path
from cortes import render

log = logging.getLogger("duracao")
VAO_MAX = 15  # frases separadas por mais que isso não são "vizinhas" (outro trecho transcrito)


def limites(cfg):
    d = cfg.get("duracao") or {}
    return (d.get("MIN_SEC", 40), d.get("ALVO_MIN", 61), d.get("ALVO_MAX", 90), d.get("MAX_SEC", 180),
            d.get("NOTA_PARA_LONGO", 8))


def final(palavras, ini, fim, cfg):
    """Duração (s) que o vídeo terá depois de tirar os silêncios."""
    return render.duracao_final(render.segmentos(palavras, ini, fim, cfg))


def _frases(palavras):
    """Frases [(ini, fim)] terminando em . ? ! (ou numa pausa longa)."""
    out, a, ult = [], None, None
    for w in palavras:
        if a is not None and w["s"] - ult["e"] > 2.5:
            out.append((a, ult["e"]))
            a = None
        if a is None:
            a = w["s"]
        ult = w
        if w["w"].endswith((".", "?", "!")):
            out.append((a, w["e"]))
            a = None
    if a is not None:
        out.append((a, ult["e"]))
    return out


def ajustar(palavras, ini, fim, cfg, nota=0.0, fixo_inicio=False, preferir_antes=False):
    """Devolve (ini, fim, duracao_final) dentro das regras, ou None se não dá para chegar a MIN_SEC.
    fixo_inicio: continuação (só cresce para depois). preferir_antes: série que termina em suspense
    (cresce primeiro para trás, para não passar do ponto de suspense)."""
    dmin, amin, amax, dmax, nota_longo = limites(cfg)
    teto = dmax if nota >= nota_longo else amax
    frs = _frases(palavras)
    if not frs:
        return None
    dentro = [i for i, (a, b) in enumerate(frs) if b > ini + 0.1 and a < fim - 0.1]
    if not dentro:
        return None
    i0, i1 = dentro[0], dentro[-1]
    D = lambda a, b: final(palavras, a, b, cfg)
    a, b = (ini if fixo_inicio else max(0.0, frs[i0][0] - 0.15)), frs[i1][1] + 0.35
    lado = "antes" if preferir_antes else "depois"
    while D(a, b) < amin:
        pode_antes = not fixo_inicio and i0 > 0 and frs[i0][0] - frs[i0 - 1][1] < VAO_MAX
        pode_depois = i1 + 1 < len(frs) and frs[i1 + 1][0] - frs[i1][1] < VAO_MAX
        opcoes = {"antes": (max(0.0, frs[i0 - 1][0] - 0.15), b) if pode_antes else None,
                  "depois": (a, frs[i1 + 1][1] + 0.35) if pode_depois else None}
        ordem = [lado, "depois" if lado == "antes" else "antes"]
        escolha = next((k for k in ordem if opcoes[k] and D(*opcoes[k]) <= teto), None)
        if not escolha:
            break
        a, b = opcoes[escolha]
        if escolha == "antes":
            i0 -= 1
        else:
            i1 += 1
        if not preferir_antes:
            lado = "antes" if escolha == "depois" else "depois"  # alterna: antes e depois
    # passou do teto: tira frases do fim (o começo é o gancho)
    while D(a, b) > teto and i1 > i0:
        i1 -= 1
        b = frs[i1][1] + 0.35
    dur = D(a, b)
    if dur < dmin:
        return None
    return a, b, dur


def duracao_arquivo(ffmpeg, arquivo):
    """Duração real do .mp4 (s), lida pelo ffprobe/ffmpeg."""
    ffprobe = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
    if ffprobe.exists():
        r = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "format=duration", "-of",
                            "default=nw=1:nk=1", str(arquivo)], capture_output=True, text=True)
        try:
            return float(r.stdout.strip())
        except ValueError:
            pass
    r = subprocess.run([ffmpeg, "-i", str(arquivo)], capture_output=True, text=True, errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
