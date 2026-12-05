"""PAINEL DO AGENTE DE CORTES — abra http://localhost:8765

Este arquivo só liga o servidor. O painel mora em cortes/painel/:
  dados.py (o que ele mostra) · acoes.py (o que ele muda) · servidor.py (HTTP) · static/painel.html (a tela)
Documentação: docs/etapas/painel.md
"""
import sys
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from cortes.painel import servidor  # noqa: E402

if __name__ == "__main__":
    url = f"http://localhost:{servidor.PORTA}"
    try:
        srv = servidor.servir(BASE)
    except OSError:  # já está rodando (o agente sobe o painel junto)
        if "--sem-abrir" not in sys.argv:
            webbrowser.open(url)
        sys.exit(0)
    print(f"Painel rodando em {url}")
    if "--sem-abrir" not in sys.argv:
        webbrowser.open(url)
    srv.serve_forever()
