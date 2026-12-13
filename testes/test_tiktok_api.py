import json

import pytest

from cortes import postar
from cortes.servicos import tiktok_api as T

MB = 1024 * 1024


class Resp:
    def __init__(self, dados=None, status=200):
        self._d, self.status_code = dados or {}, status

    def json(self):
        return self._d


def cfg_base(tmp_path):
    return {"_base": str(tmp_path), "tiktok": {"client_key": "ck", "client_secret": "cs",
                                               "redirect_uri": "https://x/cb.html"}}


def test_url_autorizacao_tem_escopos_e_redirect(tmp_path):
    url, state = T.url_autorizacao(cfg_base(tmp_path), state="abc")
    assert "client_key=ck" in url and "video.upload" in url and "state=abc" in url
    assert "redirect_uri=https%3A%2F%2Fx%2Fcb.html" in url


def test_falta_credencial(tmp_path):
    cfg = cfg_base(tmp_path)
    cfg["tiktok"]["client_secret"] = ""
    with pytest.raises(T.ErroTikTok):
        T.credenciais(cfg)


def test_trocar_codigo_salva_token(tmp_path):
    cfg = cfg_base(tmp_path)
    enviado = {}

    def post(url, data=None, **k):
        enviado.update(data)
        return Resp({"access_token": "A", "refresh_token": "R", "expires_in": 86400,
                     "refresh_expires_in": 31536000, "open_id": "o", "scope": "video.upload"})

    T.trocar_codigo(cfg, "abc%2A", post=post, agora=1000)
    assert enviado["code"] == "abc*" and enviado["grant_type"] == "authorization_code"
    tok = json.loads(T.arquivo_token(cfg).read_text())
    assert tok["expira"] == 1000 + 86400 and tok["access_token"] == "A"


def test_token_renova_perto_de_vencer(tmp_path):
    cfg = cfg_base(tmp_path)
    T.arquivo_token(cfg).parent.mkdir(parents=True)
    T.arquivo_token(cfg).write_text(json.dumps({"access_token": "velho", "refresh_token": "R",
                                                "expira": 1100, "refresh_expira": 99999}))

    def post(url, data=None, **k):
        assert data["grant_type"] == "refresh_token" and data["refresh_token"] == "R"
        return Resp({"access_token": "novo", "refresh_token": "R2", "expires_in": 86400,
                     "refresh_expires_in": 31536000})

    assert T.token_valido(cfg, post=post, agora=1000) == "novo"
    assert T.token_valido(cfg, post=None, agora=2000) == "novo"  # ainda válido: não chama o TikTok


def test_sem_conexao(tmp_path):
    with pytest.raises(T.ErroTikTok, match="conectar_tiktok"):
        T.token_valido(cfg_base(tmp_path))


def test_plano_pedacos():
    assert T.plano_pedacos(3 * MB) == (3 * MB, 1)
    assert T.plano_pedacos(64 * MB) == (64 * MB, 1)
    tam, n = T.plano_pedacos(105 * MB)
    assert tam == 10 * MB and n == 10  # o último leva os 15 MB restantes


def _preparar(tmp_path, tamanho):
    cfg = cfg_base(tmp_path)
    T.arquivo_token(cfg).parent.mkdir(parents=True)
    T.arquivo_token(cfg).write_text(json.dumps({"access_token": "A", "refresh_token": "R",
                                                "expira": 9e12, "refresh_expira": 9e12}))
    v = tmp_path / "v.mp4"
    v.write_bytes(b"x" * tamanho)
    return cfg, v


def test_enviar_rascunho_ok(tmp_path):
    cfg, v = _preparar(tmp_path, 1000)
    chamadas, puts = [], []
    status = iter(["PROCESSING_UPLOAD", "SEND_TO_USER_INBOX"])

    def post(url, json=None, **k):
        chamadas.append((url, json))
        if url.endswith("/init/"):
            return Resp({"data": {"publish_id": "p1", "upload_url": "https://up"}, "error": {"code": "ok"}})
        return Resp({"data": {"status": next(status)}, "error": {"code": "ok"}})

    def put(url, data=None, headers=None, **k):
        puts.append(headers["Content-Range"])
        return Resp(status=201)

    assert T.enviar_rascunho(cfg, v, post=post, put=put, dormir=lambda s: None) == "p1"
    assert chamadas[0][1]["source_info"] == {"source": "FILE_UPLOAD", "video_size": 1000,
                                             "chunk_size": 1000, "total_chunk_count": 1}
    assert puts == ["bytes 0-999/1000"]


def test_enviar_rascunho_recusado(tmp_path):
    cfg, v = _preparar(tmp_path, 10)

    def post(url, json=None, **k):
        if url.endswith("/init/"):
            return Resp({"data": {}, "error": {"code": "spam_risk_too_many_pending_share", "message": "x"}})

    with pytest.raises(T.ErroTikTok, match="spam_risk"):
        T.enviar_rascunho(cfg, v, post=post, put=None)


def test_postar_modo_api_avisa_legenda(tmp_path, monkeypatch):
    cfg = cfg_base(tmp_path)
    cfg["tiktok"]["modo_postagem"] = "api_rascunho"
    enviados, avisos = [], []
    monkeypatch.setattr(T, "enviar_rascunho", lambda c, a: enviados.append(a) or "p")
    postar._postar_api(cfg, "v.mp4", "Legenda #cortes", avisar=lambda t, x: avisos.append(x))
    assert enviados == ["v.mp4"] and "Legenda #cortes" in avisos[0]


def test_postar_escolhe_modo_api(tmp_path, monkeypatch):
    cfg = cfg_base(tmp_path)
    cfg["tiktok"]["modo_postagem"] = "api_rascunho"
    chamou = []
    monkeypatch.setattr(postar, "_postar_api", lambda c, a, d: chamou.append(d))
    postar.postar(cfg, "v.mp4", "Oi #a #a")
    assert chamou == ["Oi\n\n#a"]


def test_tempos_destaque_espacados():
    from cortes import render
    pal = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate("oi glitch de 20 mil glitch dólares fim".split())]
    pecas = [(0.0, 4.0, [(0.0, 4.0)])]
    ts = render.tempos_destaque(pal, pecas, ["glitch", "20 mil"], espaco=1.0, inicio_min=0.3)
    assert ts and all(b - a >= 1.0 for a, b in zip(ts, ts[1:]))
