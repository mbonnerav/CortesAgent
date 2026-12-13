"""Teste da API oficial: manda UM vídeo para os rascunhos do TikTok (padrão: o mais novo da pasta prontos)."""
import logging
import sys
from pathlib import Path

from cortes import config, postar

BASE = Path(__file__).resolve().parent
logging.basicConfig(level=logging.INFO, format="%(message)s")

cfg = config.carregar(BASE)
cfg["_base"] = str(BASE)
video = Path(sys.argv[1]) if len(sys.argv) > 1 else max((BASE / "prontos").glob("*.mp4"), key=lambda p: p.stat().st_mtime)
legenda_txt = video.with_suffix(".txt")
legenda = legenda_txt.read_text(encoding="utf-8") if legenda_txt.exists() else video.stem
print(f"Enviando {video.name} ({video.stat().st_size / 1e6:.0f} MB) para os rascunhos do TikTok...")
try:
    postar._postar_api(cfg, video, postar.limpar_hashtags(legenda))
    print("\nOK! Abra o TikTok no celular: deve chegar uma notificação com o vídeo para você publicar.")
except Exception as e:
    print(f"\nERRO: {e}")
