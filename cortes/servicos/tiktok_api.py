"""Envio oficial para o TikTok: Login Kit + Content Posting API, modo RASCUNHO (Upload to inbox).

O vídeo vai para a caixa de entrada do app do TikTok; você toca na notificação, confere e publica.
Nada é publicado sozinho, então não precisa da auditoria do Direct Post e não usa navegador nem cookies.

Fluxo:
  1. `python conectar_tiktok.py` (uma vez): abre o login do TikTok, você autoriza e cola o código.
     O token fica em dados/tiktok_token.json e se renova sozinho (refresh vale ~1 ano).
  2. O agente chama `enviar_rascunho(cfg, arquivo)` a cada post.
"""
import json
import logging
import secrets
import time
import urllib.parse
from pathlib import Path

import requests

log = logging.getLogger("tiktok_api")

API = "https://open.tiktokapis.com"
AUTORIZAR = "https://www.tiktok.com/v2/auth/authorize/"
ESCOPOS = "user.info.basic,video.upload"
MB = 1024 * 1024
MIN_PEDACO, MAX_PEDACO = 5 * MB, 64 * MB
FOLGA_TOKEN = 600  # renova 10 min antes de vencer


class ErroTikTok(RuntimeError):
    pass


# ------------------------------------------------------------ configuração
def credenciais(cfg) -> dict:
    tk = cfg.get("tiktok") or {}
    c = {"client_key": (tk.get("client_key") or "").strip(),
         "client_secret": (tk.get("client_secret") or "").strip(),
         "redirect_uri": (tk.get("redirect_uri") or "").strip()}
    falta = [k for k, v in c.items() if not v]
    if falta:
        raise ErroTikTok("Falta no config/.env: " + ", ".join(falta) +
                         " (TIKTOK_CLIENT_KEY e TIKTOK_CLIENT_SECRET no .env, redirect_uri no config.yaml)")
    return c


def arquivo_token(cfg) -> Path:
    return Path(cfg["_base"]) / "dados" / "tiktok_token.json"


# ------------------------------------------------------------ login (uma vez)
def url_autorizacao(cfg, state=None) -> tuple:
    c = credenciais(cfg)
    state = state or secrets.token_urlsafe(16)
    q = {"client_key": c["client_key"], "scope": ESCOPOS, "response_type": "code",
         "redirect_uri": c["redirect_uri"], "state": state}
    return AUTORIZAR + "?" + urllib.parse.urlencode(q), state


def _salvar_token(cfg, dados, agora):
    tok = {"access_token": dados["access_token"], "refresh_token": dados["refresh_token"],
           "open_id": dados.get("open_id"), "scope": dados.get("scope"),
           "expira": agora + int(dados.get("expires_in", 0)),
           "refresh_expira": agora + int(dados.get("refresh_expires_in", 0))}
    arq = arquivo_token(cfg)
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(tok, indent=1), encoding="utf-8")
    tmp.replace(arq)
    return tok


def _pedir_token(cfg, campos, post, agora):
    c = credenciais(cfg)
    corpo = {"client_key": c["client_key"], "client_secret": c["client_secret"], **campos}
    r = post(API + "/v2/oauth/token/", data=corpo, timeout=30,
             headers={"Content-Type": "application/x-www-form-urlencoded"})
    d = r.json()
    if "access_token" not in d:
        raise ErroTikTok(f"TikTok recusou o token: {d.get('error') or d.get('message')} "
                         f"{d.get('error_description') or ''}".strip())
    return _salvar_token(cfg, d, agora)


def trocar_codigo(cfg, codigo, post=requests.post, agora=None):
    codigo = urllib.parse.unquote(codigo.strip())
    c = credenciais(cfg)
    return _pedir_token(cfg, {"code": codigo, "grant_type": "authorization_code",
                              "redirect_uri": c["redirect_uri"]}, post, agora or time.time())


def token_valido(cfg, post=requests.post, agora=None) -> str:
    """Access token pronto para usar; renova pelo refresh_token quando está perto de vencer."""
    agora = agora or time.time()
    arq = arquivo_token(cfg)
    if not arq.exists():
        raise ErroTikTok("TikTok não conectado: rode `python conectar_tiktok.py` uma vez")
    tok = json.loads(arq.read_text(encoding="utf-8"))
    if tok.get("expira", 0) - FOLGA_TOKEN > agora:
        return tok["access_token"]
    if tok.get("refresh_expira", 0) <= agora:
        raise ErroTikTok("A conexão com o TikTok venceu: rode `python conectar_tiktok.py` de novo")
    log.info("Renovando o token do TikTok")
    return _pedir_token(cfg, {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]},
                        post, agora)["access_token"]


# ------------------------------------------------------------ envio
def plano_pedacos(tamanho: int) -> tuple:
    """(chunk_size, total) segundo o Media Transfer Guide: < 5 MB vai inteiro; senão pedaços de 5–64 MB,
    e o último absorve o resto (pode passar de 64 MB, até 128 MB)."""
    if tamanho <= 0:
        raise ErroTikTok("arquivo vazio")
    if tamanho <= MAX_PEDACO:
        return tamanho, 1
    pedaco = 10 * MB
    return pedaco, tamanho // pedaco


def _cabecalho(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}


def _checar(r):
    d = r.json()
    err = d.get("error") or {}
    if err.get("code") not in (None, "", "ok"):
        raise ErroTikTok(f"{err.get('code')}: {err.get('message')}")
    return d.get("data") or {}


def enviar_rascunho(cfg, arquivo, post=requests.post, put=requests.put, dormir=time.sleep,
                    esperar_s=300) -> str:
    """Manda o vídeo para a caixa de entrada do TikTok. Devolve o publish_id quando o TikTok confirma."""
    arquivo = Path(arquivo)
    tamanho = arquivo.stat().st_size
    pedaco, total = plano_pedacos(tamanho)
    token = token_valido(cfg, post)
    d = _checar(post(API + "/v2/post/publish/inbox/video/init/", headers=_cabecalho(token), timeout=30,
                     json={"source_info": {"source": "FILE_UPLOAD", "video_size": tamanho,
                                           "chunk_size": pedaco, "total_chunk_count": total}}))
    pub, url = d.get("publish_id"), d.get("upload_url")
    if not pub or not url:
        raise ErroTikTok("TikTok não devolveu publish_id/upload_url")
    with arquivo.open("rb") as f:
        for i in range(total):
            ini = i * pedaco
            fim = tamanho - 1 if i == total - 1 else ini + pedaco - 1
            f.seek(ini)
            bloco = f.read(fim - ini + 1)
            r = put(url, data=bloco, timeout=300, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(bloco)),
                "Content-Range": f"bytes {ini}-{fim}/{tamanho}"})
            if r.status_code not in (200, 201, 206):
                raise ErroTikTok(f"upload do pedaço {i + 1}/{total} falhou (HTTP {r.status_code})")
    log.info("Vídeo enviado ao TikTok (%d pedaço(s)); aguardando processar", total)
    limite = time.time() + esperar_s
    while True:
        s = _checar(post(API + "/v2/post/publish/status/fetch/", headers=_cabecalho(token), timeout=30,
                         json={"publish_id": pub}))
        st = s.get("status")
        if st in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return pub
        if st == "FAILED":
            raise ErroTikTok(f"TikTok recusou o vídeo: {s.get('fail_reason') or 'sem motivo'}")
        if time.time() > limite:
            raise ErroTikTok(f"TikTok ainda processando depois de {esperar_s}s (status {st})")
        dormir(5)
