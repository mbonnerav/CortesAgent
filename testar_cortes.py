"""TESTE SEM POSTAR: roda o pipeline novo num vídeo e simula a série Parte 1 -> Parte 2.

Uso:  venv\\Scripts\\python.exe testar_cortes.py [LINK] [--picos 2] [--sem-parte2]
Tudo vai para a pasta teste\\ (bancos de teste, vídeos gerados, teste.log).
O banco real (dados\\agente.db / dados\\cortes.db) e o log do painel não são tocados.
"""
import sys, time, argparse, logging
from pathlib import Path

import agente  # reaproveita config, pastas e o pipeline do agente
from agente import BASE, PASTAS, carregar_cfg, log
from cortes import fontes, serie
from cortes.db import DB
from cortes.ia import IA

TESTE = BASE / "teste"
PADRAO = "https://www.youtube.com/watch?v=teU0CBc7-cQ"  # DodoGTA: easter eggs bizarros do GTA 6


def preparar():
    for k in ("trabalho", "prontos"):
        (TESTE / k).mkdir(parents=True, exist_ok=True)
    for f in ("agente_teste.db", "cortes.db"):
        (TESTE / f).unlink(missing_ok=True)
    PASTAS.update(trabalho=TESTE / "trabalho", prontos=TESTE / "prontos", dados=TESTE)
    raiz = logging.getLogger()
    fmt = raiz.handlers[0].formatter
    for h in list(raiz.handlers):
        if isinstance(h, logging.FileHandler):  # tira o agente.log (painel) do teste
            raiz.removeHandler(h)
    fh = logging.FileHandler(TESTE / "teste.log", encoding="utf-8")
    fh.setFormatter(fmt)
    raiz.addHandler(fh)


def titulo(t):
    print("\n" + "=" * 78 + f"\n {t}\n" + "=" * 78)


def mostrar_linha(r):
    for k in ("id", "url_fonte", "inicio_seg", "fim_seg", "parte", "id_serie", "link_tiktok", "data_post", "views",
              "parte2_feita", "dur_fonte", "titulo", "obs"):
        v = r[k]
        if k == "data_post" and v:
            v = time.strftime("%d/%m %H:%M", time.localtime(v))
        print(f"   {k:<13} {v}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("alvo", nargs="?", default=PADRAO)
    ap.add_argument("--picos", type=int, default=2, help="quantos trechos mais reassistidos analisar")
    ap.add_argument("--tema", default="GTA 6 mistérios")
    ap.add_argument("--sem-parte2", action="store_true")
    a = ap.parse_args()

    cfg = carregar_cfg()
    preparar()
    db = DB(TESTE / "agente_teste.db")
    cdb = serie.CortesDB(TESTE / "cortes.db")
    ia = IA(cfg)
    d, s = cfg["duracao"], cfg["serie"]
    titulo("CONFIG")
    print(f"   MIN_SEC={d['MIN_SEC']} ALVO_MIN={d['ALVO_MIN']} ALVO_MAX={d['ALVO_MAX']} MAX_SEC={d['MAX_SEC']} "
          f"| VIEWS_PARTE2={s['VIEWS_PARTE2']} MAX_PARTES={s['MAX_PARTES']} | silêncio > {cfg['video']['silencio_max_s']}s "
          f"| Whisper local={cfg['whisper']['local']} ({cfg['whisper']['modelo']}, {cfg['whisper']['dispositivo']})")

    info = fontes.info_completa(cfg, a.alvo)
    v = {"id": info["id"], "url": info.get("webpage_url") or a.alvo, "titulo": info.get("title") or "",
         "canal": info.get("channel") or info.get("uploader") or "", "duracao": info.get("duration")}
    pk = fontes.picos(info) or fontes.picos_por_comentarios(cfg, v["url"], v["duracao"])
    pk = sorted(sorted(pk, key=lambda x: -x[2])[:a.picos])
    titulo(f"FONTE: {v['titulo']} ({v['canal']}, {v['duracao'] / 60:.0f} min)")
    print("   trechos analisados: " + ", ".join(f"{int(x // 60)}:{int(x % 60):02d}-{int(y // 60)}:{int(y % 60):02d}"
                                                 for x, y, _ in pk))
    t0 = time.time()
    resumo = agente.processar_fonte(db, cfg, ia, v, a.tema, pk)
    titulo(f"CORTES GERADOS ({time.time() - t0:.0f}s de processamento) — IA: {getattr(ia, 'ultimo_modelo', '?')}")
    for i, r in enumerate(resumo, 1):
        n = r["notas"]
        print(f"\n [{i}] {r.get('titulo')}")
        print(f"     notas LLM: gancho={n['gancho']:g} curiosidade={n['curiosidade']:g} virada={n['virada']:g} "
              f"final_suspense={n['final_suspense']:g}  -> nota {r['nota_ia']:g}")
        if r.get("revisor"):
            print(f"     revisor:   " + " ".join(f"{k}={x:g}" for k, x in r["revisor"].items() if x is not None))
        if r.get("duracao") is not None:
            print(f"     trecho da fonte {r['inicio']:.1f}s–{r['fim']:.1f}s  ->  VÍDEO FINAL {r['duracao']:.1f}s"
                  f"  | teaser: {'sim' if r['teaser'] else 'não'} | Parte 1: {'sim' if r['parte1'] else 'não'}")
        print(f"     texto do topo: {r.get('texto_topo')!r}")
        print(f"     resultado: {r.get('resultado')}")
        if r.get("arquivo") and r.get("resultado") == "aprovado":
            print(f"     arquivo: {r['arquivo']}")
            print("     legenda do post:\n       " + r["legenda"].replace("\n", "\n       "))

    fila = db.q("SELECT * FROM cortes WHERE status IN ('fila','revisao') ORDER BY id")
    titulo("O QUE FICARIA SALVO NO cortes.db (simulando o post, sem postar)")
    if not fila:
        print("   nenhum corte aprovado — nada seria postado nem salvo.")
        return
    for c in fila:
        r = serie.registrar(cdb, db, c, cfg)
        print()
        mostrar_linha(r)

    if a.sem_parte2:
        return
    titulo(f"SIMULAÇÃO: um corte com 300 views (VIEWS_PARTE2={s['VIEWS_PARTE2']})")
    alvo = cdb.q("SELECT * FROM cortes WHERE id_serie IS NOT NULL ORDER BY id LIMIT 1")
    if not alvo:
        alvo = cdb.q("SELECT * FROM cortes ORDER BY id LIMIT 1")
        print("   (nenhum corte tinha continuação suficiente na fonte; forçando o 1º como série para o teste)")
        cdb.x("UPDATE cortes SET id_serie=? WHERE id=?", f"teste_{alvo[0]['id']}", alvo[0]["id"])
    p1 = alvo[0]
    cdb.x("UPDATE cortes SET views=300 WHERE id=?", p1["id"])
    print(f"   Parte 1: '{p1['titulo']}' terminou em fim_seg = {p1['fim_seg']:.2f}s da fonte")
    geradas = serie.verificar(db, cdb, cfg, ia, PASTAS, ler_comentarios=False)
    if not geradas:
        print("   ❌ Parte 2 não foi gerada:")
        mostrar_linha(cdb.q("SELECT * FROM cortes WHERE id=?", p1["id"])[0])
        return
    g = geradas[0]
    print(f"\n   ✅ PARTE {g['parte']} gerada")
    print(f"     continua de      {g['continua_de']:.2f}s  (= fim_seg da Parte 1: "
          f"{'OK' if abs(g['continua_de'] - p1['fim_seg']) < 0.01 else 'ERRADO'})")
    print(f"     vídeo começa em  {g['inicio_render']:.2f}s  ({g['continua_de'] - g['inicio_render']:.1f}s de recapitulação)")
    print(f"     termina em       {g['fim']:.2f}s  ->  VÍDEO FINAL {g['duracao']:.1f}s | teaser: {'sim' if g['teaser'] else 'não'}")
    n = g["notas"]
    print(f"     notas LLM: gancho={n['gancho']:g} curiosidade={n['curiosidade']:g} virada={n['virada']:g} "
          f"final_suspense={n['final_suspense']:g}")
    print(f"     título: {g['titulo']}\n     arquivo: {g['arquivo']}")
    print("     legenda do post:\n       " + g["legenda"].replace("\n", "\n       "))
    c2 = db.q("SELECT status, nota, serie, parte FROM cortes WHERE id=?", g["corte_id"])[0]
    print(f"     fila: status={c2['status']} nota={c2['nota']:g} (prioridade) série={c2['serie']} parte={c2['parte']}")
    print("\n   cortes.db da Parte 1 depois:")
    mostrar_linha(cdb.q("SELECT * FROM cortes WHERE id=?", p1["id"])[0])

    titulo("GATILHO POR COMENTÁRIO (abaixo de 250 views)")
    falsos = [{"text": "kkkk muito bom"}, {"text": "cadê a parte 2??"}, {"text": "continua por favor"}]
    original = fontes.comentarios_tiktok
    fontes.comentarios_tiktok = lambda *x, **k: falsos
    try:
        print(f"   comentários {[c['text'] for c in falsos]} -> {serie.pedidos(cfg, 'teste', 2)} pedido(s): "
              "libera a Parte 2 mesmo com menos de 250 views")
    finally:
        fontes.comentarios_tiktok = original


if __name__ == "__main__":
    main()
