"""Vigia independente: se o agente parou de escrever no log, avisa no celular. Rodado a cada 10 min (instalar_autostart.bat).
Não reinicia nada: só avisa. Se o PC inteiro estiver desligado, nada aqui consegue avisar (use um servidor sempre ligado)."""
import json
import time
from pathlib import Path

from cortes import config
from cortes.servicos.avisos import enviar_todos, whatsapp_do_env

base = Path(__file__).resolve().parent
LIMITE_S, COOLDOWN_S = 25 * 60, 3 * 3600


def main(agora=time.time, enviar_fn=enviar_todos):
    env = config.chaves_do_ambiente(base)
    topico = env.get("NTFY_TOPIC", "") or whatsapp_do_env(env)
    log = base / "logs" / "agente.log"
    estado = base / "tmp" / "vigia.json"
    if not topico or not log.exists():
        return "desligado"
    parado = agora() - log.stat().st_mtime > LIMITE_S
    ult = json.loads(estado.read_text()) if estado.exists() else {"ultimo": 0, "parado": False}
    if parado and agora() - ult["ultimo"] > COOLDOWN_S:
        if enviar_fn(env, "Agente de cortes parou", "O agente não escreve no log há mais de 25 minutos. Abra o iniciar.bat no PC.", 5):
            estado.parent.mkdir(exist_ok=True)
            estado.write_text(json.dumps({"ultimo": agora(), "parado": True}))
        return "avisou"
    if not parado and ult.get("parado"):
        enviar_fn(env, "Agente de cortes voltou", "O agente está rodando de novo.", 3)
        estado.write_text(json.dumps({"ultimo": 0, "parado": False}))
        return "voltou"
    return "parado" if parado else "ok"


if __name__ == "__main__":
    print(main())
