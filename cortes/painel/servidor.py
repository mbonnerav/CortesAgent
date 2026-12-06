"""Servidor HTTP do painel (só biblioteca padrão). Rotas numa tabela: GET /api/<nome> → Dados.<metodo>.

Abra http://localhost:8765. Acesso pelo celular: cortes/remoto.py define TOKEN (chave secreta na URL/cookie).
"""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from cortes.painel.acoes import Acoes
from cortes.painel.dados import Dados

PORTA = 8765
TOKEN = None
HOSTS_LOCAIS = {"localhost", "127.0.0.1", "::1"}
ESTATICO = Path(__file__).resolve().parent / "static"

ROTAS = {  # /api/<chave> -> (método de Dados, parâmetros aceitos da URL)
    "resumo": ("resumo", ()), "hoje": ("hoje", ()), "fila": ("fila", ()), "pedidos": ("pedidos", ()),
    "postados": ("postados", ()), "resultados": ("resultados", ()), "temas": ("temas", ()),
    "ias": ("ias", ()), "saude": ("saude", ()), "agenda": ("agenda", ()), "alertas": ("alertas", ()),
    "backups": ("backups", ()), "configuracoes": ("configuracoes", ()),
    "eventos": ("eventos", ("etapa", "so_importantes")),
}


def criar_handler(base):
    dados, acoes = Dados(base), Acoes(base)
    base = Path(base)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj, ensure_ascii=False, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _mesma_origem(self):
            """Barra comando vindo de outro site aberto no navegador (CSRF)."""
            origem = self.headers.get("Origin")
            if origem and urlparse(origem).netloc != self.headers.get("Host"):
                return False
            return (self.headers.get("Content-Type") or "").split(";")[0].strip() == "application/json"

        def _autorizado(self, u):
            if not TOKEN:  # sem chave, só vale o endereço do próprio PC (barra DNS rebinding)
                return urlparse("//" + (self.headers.get("Host") or "")).hostname in HOSTS_LOCAIS
            k = parse_qs(u.query).get("k", [""])[0]
            return k == TOKEN or f"k={TOKEN}" in (self.headers.get("Cookie") or "")

        def _bytes(self, b, tipo, extra=None):
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(b)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urlparse(self.path)
            if not self._autorizado(u):
                return self.send_error(403, "Acesso negado")
            try:
                if u.path == "/":
                    extra = {"Set-Cookie": f"k={TOKEN}; Max-Age=31536000; Path=/; SameSite=Lax"} if TOKEN else {}
                    return self._bytes((ESTATICO / "painel.html").read_bytes(), "text/html; charset=utf-8", extra)
                if u.path == "/logo":
                    f = base / "logo_mbtake.png"
                    return self._bytes(f.read_bytes(), "image/png") if f.exists() else self.send_error(404)
                if u.path == "/video":
                    f = dados.arquivo_corte(parse_qs(u.query).get("id", [""])[0])
                    return self._video(f) if f else self.send_error(404)
                m = re.match(r"^/api/(\w+)$", u.path)
                if m and m.group(1) in ROTAS:
                    metodo, params = ROTAS[m.group(1)]
                    qs = parse_qs(u.query)
                    kw = {p: qs[p][0] for p in params if p in qs and qs[p][0]}
                    if "so_importantes" in kw:
                        kw["so_importantes"] = kw["so_importantes"] == "1"
                    res = getattr(dados, metodo)(**kw)
                    if TOKEN and isinstance(res, dict) and isinstance(res.get("porta"), dict):
                        res["porta"] = dict(res["porta"], chave="")  # acesso remoto nunca recebe a chave da porta
                    return self._json(res)
                self.send_error(404)
            except (ConnectionError, BrokenPipeError):
                pass
            except Exception as e:
                self._json({"erro": str(e)}, 500)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not (self._autorizado(urlparse(self.path)) and self._mesma_origem()):
                self.rfile.read(min(n, 65536))  # esvazia o pedido antes de recusar
                return self._json({"ok": False, "erro": "acesso negado"}, 403)
            try:
                self._json(acoes.executar(json.loads(self.rfile.read(n) or b"{}")))
            except Exception as e:
                self._json({"ok": False, "erro": str(e)}, 500)

        def _video(self, f):
            tam = f.stat().st_size
            ini, fim = 0, tam - 1
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m:
                ini = int(m.group(1) or 0)
                fim = int(m.group(2)) if m.group(2) else tam - 1
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(fim - ini + 1))
            self.end_headers()
            with open(f, "rb") as fh:
                fh.seek(ini)
                resta = fim - ini + 1
                while resta > 0:
                    bloco = fh.read(min(256 * 1024, resta))
                    if not bloco:
                        break
                    self.wfile.write(bloco)
                    resta -= len(bloco)

    return H


def servir(base, porta=PORTA, host="127.0.0.1"):
    return ThreadingHTTPServer((host, porta), criar_handler(base))
