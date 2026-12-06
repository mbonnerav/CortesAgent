"""Avisos no celular pelo ntfy.sh (grátis, sem cadastro): o agente conta quando algo precisa de você.

Só liga se NTFY_TOPIC estiver no .env (rode `python ativar_avisos.py`). O tópico é um nome secreto: quem souber
o nome lê os avisos, por isso ele é aleatório. Os textos são só de estado do agente (nada de chave, perfil ou link).
Cada aviso igual só é repetido depois de `cooldown_h` horas, para não encher o celular.
"""
import logging
import time

import requests

log = logging.getLogger("avisos")
SERVIDOR = "https://ntfy.sh"


def enviar(topico: str, titulo: str, texto: str, prioridade: int = 4, post=requests.post, servidor: str = SERVIDOR) -> bool:
    """Publica no tópico (JSON, aceita acentos). Devolve False em qualquer falha; nunca levanta."""
    if not topico:
        return False
    try:
        r = post(servidor, json={"topic": topico, "title": titulo, "message": texto, "priority": prioridade, "tags": ["robot"]},
                 timeout=15)
        return 200 <= r.status_code < 300
    except Exception as e:
        log.warning("Aviso não enviado: %s", type(e).__name__)
        return False


SERVIDOR_WHATSAPP = "https://api.callmebot.com/whatsapp.php"


def enviar_whatsapp(numero: str, chave: str, titulo: str, texto: str, get=requests.get, servidor: str = SERVIDOR_WHATSAPP) -> bool:
    """Manda para o SEU WhatsApp pelo CallMeBot (grátis, só para o próprio número cadastrado). Nunca levanta."""
    numero, chave = (numero or "").strip(), (chave or "").strip()
    if not numero or not chave:
        return False
    try:
        r = get(servidor, params={"phone": numero, "apikey": chave, "text": f"*{titulo}*\n{texto}"}, timeout=20)
        return 200 <= r.status_code < 300
    except Exception as e:
        log.warning("WhatsApp não enviado: %s", type(e).__name__)   # sem o texto do erro: a URL leva a chave
        return False


def whatsapp_do_env(env: dict):
    """(numero, chave) se WHATSAPP_NUMERO e WHATSAPP_APIKEY estiverem no .env; senão None."""
    n, k = (env.get("WHATSAPP_NUMERO") or "").strip(), (env.get("WHATSAPP_APIKEY") or "").strip()
    return (n, k) if n and k else None


def enviar_todos(env: dict, titulo: str, texto: str, prioridade: int = 4, post=requests.post, get=requests.get) -> bool:
    """Manda por todos os canais ligados no .env (ntfy e/ou WhatsApp). True se pelo menos um entregou."""
    ok = False
    if (env.get("NTFY_TOPIC") or "").strip():
        ok = enviar(env["NTFY_TOPIC"].strip(), titulo, texto, prioridade, post) or ok
    wa = whatsapp_do_env(env)
    if wa:
        ok = enviar_whatsapp(wa[0], wa[1], titulo, texto, get) or ok
    return ok


class Avisador:
    def __init__(self, db, topico, post=requests.post, agora=time.time, cooldown_h=6, whatsapp=None, get=requests.get):
        self.db, self.topico, self.post, self.agora, self.cooldown = db, (topico or "").strip(), post, agora, cooldown_h * 3600
        self.whatsapp, self.get = whatsapp, get

    @property
    def ligado(self):
        return bool(self.topico or self.whatsapp)

    def avisar(self, chave: str, titulo: str, texto: str, prioridade: int = 4) -> bool:
        if not self.ligado:
            return False
        vistos = self.db.get("avisos_enviados", {}) or {}
        agora = self.agora()
        ult = vistos.get(chave)
        if ult is not None and agora - ult < self.cooldown:
            return False
        entregou = enviar(self.topico, titulo, texto, prioridade, self.post)
        if self.whatsapp:
            entregou = enviar_whatsapp(self.whatsapp[0], self.whatsapp[1], titulo, texto, self.get) or entregou
        if not entregou:
            return False                                 # não marca como enviado: tenta no próximo ciclo
        vistos[chave] = agora
        self.db.set("avisos_enviados", {k: v for k, v in vistos.items() if agora - v < 7 * 86400})
        return True


def avisar_alertas(av: Avisador, alertas: list) -> int:
    """Manda os alertas de erro do painel (menos 'agente parado': quem está rodando não pode avisar isso)."""
    n = 0
    for a in alertas:
        if a.get("nivel") == "erro" and a.get("titulo") != "Agente":
            n += av.avisar(f"{a['titulo']}|{a['texto']}", f"Agente de cortes: {a['titulo']}", a["texto"])
    return n
