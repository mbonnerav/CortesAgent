"""Liga os avisos no seu WhatsApp (CallMeBot, grátis). Uso:  python ativar_whatsapp.py 5511999998888 SUA_APIKEY

Antes, uma vez: no WhatsApp, salve o contato +34 644 51 95 23 e mande a ele a mensagem
    I allow callmebot to send me messages
Ele responde com a sua apikey (confira o número atual em https://www.callmebot.com/blog/free-api-whatsapp-messages/).
O número vai com DDI+DDD, só dígitos (Brasil: 55 + DDD + número).
"""
import re
import sys
from pathlib import Path

from cortes import config
from cortes.servicos.avisos import enviar_whatsapp

base = Path(__file__).resolve().parent
if len(sys.argv) != 3:
    sys.exit(__doc__)
numero, chave = re.sub(r"\D", "", sys.argv[1]), sys.argv[2].strip()
if not 10 <= len(numero) <= 15 or not chave:
    sys.exit("Número inválido (use DDI+DDD+número, só dígitos) ou apikey vazia.")
config.gravar_env(base, "WHATSAPP_NUMERO", "+" + numero)
config.gravar_env(base, "WHATSAPP_APIKEY", chave)
ok = enviar_whatsapp("+" + numero, chave, "Agente de cortes", "Teste: se você leu isso no WhatsApp, os avisos estão funcionando.")
print("Aviso de teste enviado. Confira o WhatsApp." if ok else "Salvei no .env, mas o teste falhou (apikey errada ou sem internet?).")
