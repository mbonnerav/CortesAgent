"""Acesso pelo celular: sobe o painel (porta 8766) com chave secreta + túnel Cloudflare (grátis, sem conta)."""
import logging, re, secrets, subprocess, sys, threading, time
from pathlib import Path

import requests

log = logging.getLogger("remoto")
PORTA = 8766
URL_CF = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"


def _token(base):
    f = base / "dados" / "chave_celular.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(12), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


def _painel(base, token):
    sys.path.insert(0, str(base))
    import painel
    from http.server import ThreadingHTTPServer
    painel.TOKEN = token
    srv = ThreadingHTTPServer(("127.0.0.1", PORTA), painel.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def _cloudflared(base):
    exe = base / "bin" / "cloudflared.exe"
    if not exe.exists():
        log.info("Baixando cloudflared (túnel para acesso pelo celular)...")
        exe.parent.mkdir(exist_ok=True)
        r = requests.get(URL_CF, timeout=120)
        r.raise_for_status()
        exe.write_bytes(r.content)
    return exe


def iniciar(base):
    base = Path(base)
    try:
        token = _token(base)
        _painel(base, token)
        exe = _cloudflared(base)
        p = subprocess.Popen([str(exe), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORTA}"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def ler():
            achou = False
            for linha in p.stdout:
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", linha)
                if m and not achou:
                    achou = True
                    link = f"{m.group(0)}/?k={token}"
                    (base / "dados" / "link_celular.txt").write_text(link, encoding="utf-8")
                    log.info("📱 Painel no celular: %s", link)
        threading.Thread(target=ler, daemon=True).start()
    except Exception as e:
        log.warning("Acesso pelo celular indisponível: %s", e)
