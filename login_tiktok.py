"""Abre o Chrome para voce entrar no TikTok UMA vez e salva o login completo."""
import json, time, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
PERFIL = BASE / "perfil_tiktok"
SAIDA = BASE / "cookies_tiktok.json"

with sync_playwright() as p:
    try:
        ctx = p.chromium.launch_persistent_context(str(PERFIL), channel="chrome", headless=False)
    except Exception:
        ctx = p.chromium.launch_persistent_context(str(PERFIL), headless=False)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto("https://www.tiktok.com/login")
    print("\n>>> Entre na conta do canal na janela que abriu (pode ser QR code pelo celular).")
    print(">>> Esta janela fecha sozinha quando o login for detectado.\n")
    for _ in range(600):  # ate 10 min
        cks = ctx.cookies("https://www.tiktok.com")
        if any(c["name"] == "sessionid" and c["value"] for c in cks) and \
           any(c["name"] == "sid_tt" for c in cks):
            time.sleep(5)
            page.goto("https://www.tiktok.com/tiktokstudio/upload")
            time.sleep(8)
            cks = ctx.cookies()
            cks = [c for c in cks if "tiktok" in c.get("domain", "")]
            SAIDA.write_text(json.dumps(cks, indent=1), encoding="utf-8")
            print(f"OK! Login salvo ({len(cks)} cookies). Pode fechar.")
            break
        time.sleep(1)
    else:
        print("Tempo esgotado sem login.")
    ctx.close()
