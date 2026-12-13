"""Conecta a conta do TikTok ao agente (uma vez). Precisa de TIKTOK_CLIENT_KEY e TIKTOK_CLIENT_SECRET no .env."""
import sys
import urllib.parse
import webbrowser
from pathlib import Path

from cortes import config
from cortes.servicos import tiktok_api

BASE = Path(__file__).resolve().parent


CHAVE_SANDBOX = "sbawmlc2nj64j2blfu"


def _garantir_credenciais():
    """Se faltar no .env, pergunta e grava (o segredo é digitado aqui, nunca vai para o Git)."""
    env = config.ler_env(BASE / ".env")
    if not (env.get("TIKTOK_CLIENT_KEY") or "").strip():
        k = input(f"Client key do app (Enter = {CHAVE_SANDBOX}): ").strip() or CHAVE_SANDBOX
        config.gravar_env(BASE, "TIKTOK_CLIENT_KEY", k)
    if not (env.get("TIKTOK_CLIENT_SECRET") or "").strip():
        print("Cole o Client secret (TikTok for Developers > Mb Take Studio > Sandbox > Credentials, no olhinho).")
        sec = input("Client secret: ").strip()
        if not sec:
            sys.exit("Sem o Client secret não dá para conectar.")
        config.gravar_env(BASE, "TIKTOK_CLIENT_SECRET", sec)


def main():
    _garantir_credenciais()
    cfg = config.carregar(BASE)
    cfg["_base"] = str(BASE)
    url, state = tiktok_api.url_autorizacao(cfg)
    print("1) Abra este link, entre com a conta do canal e clique em Autorizar:\n")
    print(url, "\n")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    print("2) A página de retorno mostra um código. Cole aqui o código (ou o endereço inteiro da página):")
    resp = input("> ").strip()
    if "code=" in resp:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(resp).query)
        if q.get("state", [state])[0] != state:
            sys.exit("O endereço colado é de outro login (state diferente). Rode de novo.")
        resp = q["code"][0]
    tok = tiktok_api.trocar_codigo(cfg, resp)
    print(f"\nPronto: TikTok conectado (escopos: {tok.get('scope')}). O token fica em dados/tiktok_token.json.")


if __name__ == "__main__":
    main()
