"""Conecta a conta do TikTok ao agente (uma vez). Precisa de TIKTOK_CLIENT_KEY e TIKTOK_CLIENT_SECRET no .env."""
import sys
import urllib.parse
import webbrowser
from pathlib import Path

from cortes import config
from cortes.servicos import tiktok_api

BASE = Path(__file__).resolve().parent


def main():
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
