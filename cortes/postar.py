"""Postagem no TikTok via navegador automatizado (tiktok-uploader + cookies exportados do Chrome)."""
import logging, time, datetime as dt, json, re, sys, subprocess, tempfile, unicodedata
from pathlib import Path

log = logging.getLogger("postar")

CODIGO_INCERTO = 3          # código de saída do processo de upload quando não há confirmação
MARCA_CLIQUE = "Clicou em Publicar"
_estado = {"clicou": False, "confirmou": False}


class PostagemIncerta(RuntimeError):
    """O botão Publicar foi clicado, mas não dá para saber se o vídeo foi ao ar."""


def veredito(clicou, confirmou, falhas):
    """Decide o resultado do upload: retorna (postou), PostagemIncerta ou RuntimeError (não postou)."""
    if confirmou:
        return
    if clicou:
        raise PostagemIncerta("sem confirmação do TikTok depois do clique em Publicar")
    if falhas:
        raise RuntimeError("upload falhou (veja o log acima)")


def pode_postar(db, cfg):
    tk = cfg["tiktok"]
    if not tk.get("postar_automatico"):
        return False
    agora = dt.datetime.now()
    if not (tk["horario_inicio"] <= agora.hour < tk["horario_fim"]):
        return False
    hoje = dt.datetime.combine(agora.date(), dt.time()).timestamp()
    n_hoje = db.q("SELECT COUNT(*) n FROM cortes WHERE postado>=?", hoje)[0]["n"]
    if n_hoje >= tk["max_posts_por_dia"]:
        return False
    ult = db.q("SELECT MAX(postado) m FROM cortes")[0]["m"]
    if ult and agora.timestamp() - ult < tk["intervalo_min_entre_posts_h"] * 3600:
        return False
    return True


JS_LIMPA = """() => {
  document.querySelectorAll('#react-joyride-portal, .react-joyride__overlay, .react-joyride__spotlight, [class*="joyride"]').forEach(e => e.remove());
  for (const b of document.querySelectorAll('button')) {
    const t = (b.innerText || '').trim().toLowerCase();
    if (['pular','skip','entendi','got it','ok','fechar','close','agora não','not now'].includes(t) && b.closest('[role=dialog], [class*=joyride], [class*=tooltip], [class*=Tour], [class*=tour]')) b.click();
  }
}"""


def limpar_overlays(page):
    """Remove tutoriais/tours e pop-ups que o TikTok Studio coloca por cima da página."""
    try:
        page.keyboard.press("Escape")
        page.evaluate(JS_LIMPA)
    except Exception:
        pass


def _com_limpeza(fn):
    def w(page, *a, **k):
        limpar_overlays(page)
        r = fn(page, *a, **k)
        limpar_overlays(page)
        return r
    return w


def _post_video_robusto(page):
    """Substitui o clique do tiktok-uploader: acha o botão Publicar/Post em PT ou EN e confirma."""
    seletores = [
        "xpath=//button[@data-e2e='post_video_button']",
        "xpath=//button[normalize-space()='Publicar' or .//*[normalize-space()='Publicar']]",
        "xpath=//button[normalize-space()='Post' or .//*[normalize-space()='Post']]",
    ]
    btn, fim = None, time.time() + 420  # espera o upload/processamento terminar (até 7 min)
    while time.time() < fim and btn is None:
        limpar_overlays(page)
        for s in seletores:
            try:
                loc = page.locator(s).last
                if loc.count() and loc.is_visible():
                    dis = (loc.get_attribute("data-disabled") or loc.get_attribute("aria-disabled") or "").lower()
                    if dis != "true" and loc.is_enabled():
                        btn = loc
                        break
            except Exception:
                pass
        if btn is None:
            time.sleep(3)
    if btn is None:
        raise RuntimeError("botão Publicar não ficou disponível")
    limpar_overlays(page)
    btn.scroll_into_view_if_needed()
    _estado["clicou"] = True  # antes do clique: se o clique der erro no meio, o vídeo pode ter ido
    btn.click()
    log.info(MARCA_CLIQUE)
    for txt in ("Publicar agora", "Post now"):
        try:
            b = page.locator(f"xpath=//button[normalize-space()='{txt}' or .//*[normalize-space()='{txt}']]")
            if b.first.is_visible(timeout=4000):
                b.first.click()
                break
        except Exception:
            pass
    for _ in range(45):
        try:
            if "/content" in page.url or "/manage" in page.url:
                _estado["confirmou"] = True
                return
            if page.locator("xpath=//*[contains(.,'foi publicado') or contains(.,'been uploaded') or "
                            "contains(.,'Video published') or contains(.,'Vídeo publicado')]").count():
                _estado["confirmou"] = True
                return
        except Exception:
            pass
        time.sleep(2)
    log.warning("Não vi a confirmação depois do clique em Publicar.")


def _postar_direto(cfg, arquivo, descricao, capa=None):
    import tiktok_uploader.upload as U
    if not getattr(U, "_mbtake_patch", False):
        for nome in ("_remove_split_window", "_set_interactivity", "_set_description", "_set_cover"):
            setattr(U, nome, _com_limpeza(getattr(U, nome)))
        U._post_video = _post_video_robusto
        U._mbtake_patch = True
    tk = cfg["tiktok"]
    base = Path(cfg["_base"])
    txt, js = base / "cookies_tiktok.txt", base / "cookies_tiktok.json"
    if txt.exists():
        auth = {"cookies": str(txt)}
    elif js.exists():
        auth = {"cookies_list": json.loads(js.read_text(encoding="utf-8"))}
    else:
        auth = {"sessionid": tk["sessionid"]}
    extra = {"cover": str(capa)} if capa and Path(capa).exists() else {}  # se a capa falhar, posta assim mesmo
    falhas = U.upload_video(str(arquivo), description=descricao[:2000], **extra,
                            browser=tk.get("navegador", "chrome"), headless=False, **auth)
    veredito(_estado["clicou"], _estado["confirmou"], falhas)


# ------------------------------------------------------------ hashtags
def _sem_acento(t):
    return "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn")


def limpar_hashtags(descricao, maximo=6):
    """Junta todas as hashtags numa linha só, sem repetidas, sem acento e separadas por espaço."""
    tags, vistas = [], set()
    for t in re.findall(r"#(\w+)", descricao):
        t = _sem_acento(t)
        if t and t.lower() not in vistas:
            vistas.add(t.lower())
            tags.append("#" + t)
    linhas = []
    for ln in descricao.splitlines():
        ln = re.sub(r"\s*#\w+", "", ln).rstrip()
        linhas.append(ln)
    credito = [ln for ln in linhas if "Crédito" in ln]
    corpo = [ln for ln in linhas if "Crédito" not in ln]
    texto = "\n".join(corpo).strip()
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    partes = [texto] if texto else []
    if tags:
        partes.append(" ".join(tags[:maximo]))
    partes += [c.strip() for c in credito]
    return "\n\n".join(partes)


# ------------------------------------------------------------ postagem
def postar(cfg, arquivo, descricao, capa=None):
    """Posta em um processo separado: o Playwright só funciona 1 vez por processo,
    então cada upload ganha um Python novo (corrige o erro 'Sync API inside the asyncio loop')."""
    descricao = limpar_hashtags(descricao)
    if (cfg.get("tiktok") or {}).get("modo_postagem", "navegador") == "api_rascunho":
        return _postar_api(cfg, arquivo, descricao)
    base = Path(cfg["_base"])
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8", dir=base / "tmp") as f:
        json.dump({"cfg": cfg, "arquivo": str(arquivo), "descricao": descricao,
                   "capa": str(capa) if capa else None}, f, default=str, ensure_ascii=False)
        payload = f.name
    try:
        r = subprocess.run([sys.executable, "-m", "cortes.postar", payload], cwd=str(base),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
    except subprocess.TimeoutExpired as e:
        saida = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "")
                        for x in (e.stdout, e.stderr))
        if MARCA_CLIQUE in saida:
            raise PostagemIncerta("o upload travou depois do clique em Publicar") from e
        raise RuntimeError("upload passou de 20 min sem chegar a publicar") from e
    finally:
        try:
            Path(payload).unlink()
        except OSError:
            pass
    for ln in (r.stdout + r.stderr).splitlines()[-25:]:
        if ln.strip():
            log.info("[upload] %s", ln.strip())
    if r.returncode == CODIGO_INCERTO:
        raise PostagemIncerta("sem confirmação do TikTok depois do clique em Publicar")
    if r.returncode != 0:
        raise RuntimeError(f"upload falhou (código {r.returncode}) — veja as linhas [upload] acima")


def _postar_api(cfg, arquivo, descricao, avisar=None):
    """Modo oficial: manda para os rascunhos do TikTok e avisa no celular com a legenda pronta para colar."""
    from cortes.servicos import tiktok_api
    tiktok_api.enviar_rascunho(cfg, arquivo)  # ErroTikTok = não chegou ao TikTok; o agente tenta de novo depois
    log.info("📥 Enviado para os rascunhos do TikTok — publique pelo app")
    if avisar is None:
        from cortes.config import chaves_do_ambiente
        from cortes.servicos import avisos
        avisar = lambda t, x: avisos.enviar_todos(chaves_do_ambiente(cfg["_base"]), t, x)
    try:
        avisar("Vídeo novo nos rascunhos do TikTok", "Abra o TikTok e publique. Legenda:\n\n" + descricao)
    except Exception as e:
        log.warning("Aviso da legenda não enviado: %s", type(e).__name__)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    dados = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        _postar_direto(dados["cfg"], dados["arquivo"], dados["descricao"], dados.get("capa"))
    except Exception as e:
        print(f"ERRO: {e}", file=sys.stderr)
        incerto = isinstance(e, PostagemIncerta) or (_estado["clicou"] and not _estado["confirmou"])
        sys.exit(CODIGO_INCERTO if incerto else 1)
