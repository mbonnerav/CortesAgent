"""Aba IAs: cadastrar e testar chaves sem nunca devolver o valor da chave."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes import config  # noqa: E402
from cortes.db import DB  # noqa: E402
from cortes.painel.acoes import Acoes  # noqa: E402
from cortes.painel.dados import Dados  # noqa: E402

SEGREDO = "SEGREDO-ZYX-123456"


@pytest.fixture
def base(tmp_path, monkeypatch):
    for k in [k for k in __import__("os").environ if k.endswith("_API_KEY") or "_API_KEY_" in k]:
        monkeypatch.delenv(k)
    DB(tmp_path / "dados" / "agente.db").c.close()
    return tmp_path


def test_chave_salvar_grava_no_env_e_nao_devolve_o_valor(base):
    r = Acoes(base).executar({"acao": "chave_salvar", "provedor": "groq", "valor": SEGREDO})
    assert r["ok"] and SEGREDO not in json.dumps(r)
    assert config.ler_env(base / ".env")["GROQ_API_KEY"] == SEGREDO


def test_chave_salvar_indice_2_vai_para_a_segunda_variavel(base):
    Acoes(base).executar({"acao": "chave_salvar", "provedor": "groq", "valor": "a", "indice": 2})
    assert config.ler_env(base / ".env")["GROQ_API_KEY_2"] == "a"


@pytest.mark.parametrize("d", [{"provedor": "nao-existe", "valor": "v"}, {"provedor": "groq", "valor": "a\nB=1"},
                               {"provedor": "groq", "valor": ""}, {"provedor": "groq", "valor": "v", "indice": 99},
                               {"provedor": "groq", "valor": "v", "indice": "x"}])
def test_chave_salvar_recusa_pedido_ruim_sem_tocar_no_env(base, d):
    r = Acoes(base).executar(dict(d, acao="chave_salvar"))
    assert r["ok"] is False and not (base / ".env").exists()


def test_chave_salvar_tira_a_pausa_do_provedor(base):
    db = DB(base / "dados" / "agente.db")
    db.x("INSERT INTO ia_cota(vaga, prov, modelo, pausa_ate, motivo) VALUES('groq:m','groq','m',9e12,'chave recusada')")
    db.x("INSERT INTO ia_cota(vaga, prov, modelo, pausa_ate, motivo) VALUES('cerebras:m','cerebras','m',9e12,'limite')")
    Acoes(base).executar({"acao": "chave_salvar", "provedor": "groq", "valor": "nova"})
    r = {x["vaga"]: x["pausa_ate"] for x in db.q("SELECT vaga, pausa_ate FROM ia_cota")}
    assert r["groq:m"] == 0 and r["cerebras:m"] == 9e12


def test_chave_testar_grava_estado_e_nao_devolve_a_chave(base):
    config.gravar_env(base, "GROQ_API_KEY", SEGREDO)
    a = Acoes(base)
    a.testador = lambda prov, chave, **k: {"ok": False, "estado": "recusada", "detalhe": f"recusou {chave[:3]}"[:0]}
    r = a.executar({"acao": "chave_testar", "provedor": "groq"})
    assert r["ok"] and SEGREDO not in json.dumps(r)
    assert DB(base / "dados" / "agente.db").get("saude_chaves")["groq"]["estado"] == "recusada"


def test_chave_testar_sem_chave_avisa(base):
    r = Acoes(base).executar({"acao": "chave_testar", "provedor": "groq"})
    assert r["ok"] is False


def test_ias_mostra_provedor_sem_chave_com_link(base):
    cat = {c["nome"]: c for c in Dados(base).ias()["catalogo"]}
    assert cat["groq"]["link_chave"].startswith("https://")
    assert cat["groq"]["chaves"][0]["preenchida"] is False and cat["groq"]["chaves"][0]["estado"] == "sem_chave"
    assert cat["groq"]["proximo_indice"] == 1


def test_ias_mostra_estado_da_chave_e_proximo_indice(base):
    config.gravar_env(base, "GROQ_API_KEY", SEGREDO)
    DB(base / "dados" / "agente.db").set("saude_chaves", {"groq": {"estado": "recusada", "detalhe": "", "quando": 1.0}})
    g = {c["nome"]: c for c in Dados(base).ias()["catalogo"]}["groq"]
    assert g["chaves"][0]["estado"] == "recusada" and g["proximo_indice"] == 1       # substitui a recusada
    config.gravar_env(base, "GROQ_API_KEY_2", "outra")
    g = {c["nome"]: c for c in Dados(base).ias()["catalogo"]}["groq"]
    assert [c["indice"] for c in g["chaves"]] == [1, 2]


def test_ias_marca_catalogo_velho(base, monkeypatch):
    monkeypatch.setattr(Dados, "hoje_iso", lambda self: "2027-03-01")
    assert all(c["velho"] for c in Dados(base).ias()["catalogo"])


def test_ias_nunca_contem_a_chave(base):
    config.gravar_env(base, "GROQ_API_KEY", SEGREDO)
    config.gravar_env(base, "GROQ_API_KEY_2", SEGREDO + "2")
    assert SEGREDO not in json.dumps(Dados(base).ias(), default=str)


def test_porta_aparece_no_painel_local_com_a_chave(base):
    config.gravar_env(base, "MBTAKE_API_KEY", "chave-da-porta")
    p = Dados(base).ias()["porta"]
    assert p["url"].endswith(":8767/v1") and p["chave"] == "chave-da-porta"


def test_acesso_remoto_nao_recebe_a_chave_da_porta(base):
    import http.client, threading
    from cortes.painel import servidor
    config.gravar_env(base, "MBTAKE_API_KEY", "chave-da-porta")
    servidor.TOKEN = "token-remoto"
    try:
        s = servidor.servir(base, porta=0)
        threading.Thread(target=lambda: s.serve_forever(poll_interval=0.02), daemon=True).start()
        c = http.client.HTTPConnection("127.0.0.1", s.server_address[1], timeout=10)
        c.request("GET", "/api/ias?k=token-remoto", headers={"Host": "x.trycloudflare.com"})
        corpo = c.getresponse().read().decode()
        s.shutdown()
    finally:
        servidor.TOKEN = None
    assert "chave-da-porta" not in corpo
