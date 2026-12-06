"""Liga os avisos no celular: cria um tópico secreto no .env e diz o que fazer no celular. Rode uma vez."""
import secrets
from pathlib import Path

from cortes import config
from cortes.servicos.avisos import enviar

base = Path(__file__).resolve().parent
topico = config.chaves_do_ambiente(base).get("NTFY_TOPIC") or "mbtake-" + secrets.token_urlsafe(12).lower().replace("_", "x").replace("-", "y")
config.gravar_env(base, "NTFY_TOPIC", topico)
print("\nAvisos ligados.\n 1) Instale o app 'ntfy' (Android ou iPhone) -- é grátis.\n"
      f" 2) No app, toque em + e assine o tópico:  {topico}\n    (esse nome é o segredo: não mostre a ninguém)\n")
ok = enviar(topico, "Agente de cortes", "Teste: se você leu isso no celular, os avisos estão funcionando.")
print("Aviso de teste enviado." if ok else "Não consegui enviar o teste agora (sem internet?).")
