"""Faz UM corte agora de um nicho escolhido e manda para os rascunhos do TikTok (teste de edição).

Uso: python gerar_um.py "Mistérios"   (o nome do nicho como está no config.yaml)
Tudo vai para logs/agente.log, como no agente normal.
"""
import sys
import agente
from agente import DB, IA, PASTAS, log, temas

nome = sys.argv[1] if len(sys.argv) > 1 else "Mistérios"
agente.garantir_dependencias()
cfg = agente.carregar_cfg()
from cortes.render import _norm
ns = [n for n in temas.nichos(cfg) if _norm(n["nome"]) == _norm(nome)]  # sem acento: "misterios" serve
if not ns:
    sys.exit(f"Nicho '{nome}' não existe. Nichos: {[n['nome'] for n in temas.nichos(cfg)]}")
cfg["agente"]["nichos"] = [dict(ns[0], peso=1.0)]  # só esse nicho neste teste
db = DB(PASTAS["dados"] / "agente.db")
agente.cortes_db()
ia = IA(cfg, db)
for t in cfg.get("temas_iniciais") or []:
    db.add_tema(t, "inicial")
ult = db.q("SELECT MAX(id) m FROM cortes")[0]["m"] or 0
log.info("🧪 Teste manual: gerar 1 corte do nicho %s e mandar para os rascunhos", ns[0]["nome"])
novo = None
for tentativa in range(4):
    agente.produzir(db, cfg, ia)
    novos = db.q("SELECT * FROM cortes WHERE id>? AND status='fila' ORDER BY nota DESC", ult)
    if novos:
        novo = novos[0]
        break
    log.info("Tentativa %d sem corte aprovado; tentando outro vídeo", tentativa + 1)
if not novo:
    log.warning("🧪 Nenhum corte aprovado em 4 tentativas.")
    sys.exit(1)
log.info("🧪 Corte pronto: %s (nota %.1f) — enviando", novo["titulo"], novo["nota"] or 0)
import shutil
from pathlib import Path
copia = agente.BASE / "teste" / Path(novo["arquivo"]).name
copia.parent.mkdir(exist_ok=True)
shutil.copy2(novo["arquivo"], copia)  # o agente apaga o vídeo depois de postar: guarda uma cópia para conferir
log.info("🧪 Cópia para conferir: %s", copia)
agente._postar(db, cfg, novo, esperar=False)
log.info("🧪 Fim do teste manual.")
