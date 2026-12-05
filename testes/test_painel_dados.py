"""Painel contra uma cópia dos bancos reais (testes/dados_amostra) — pega SQL quebrado e campo faltando."""
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes.painel.acoes import Acoes  # noqa: E402
from cortes.painel.dados import Dados  # noqa: E402


AMOSTRA = RAIZ / "testes" / "dados_amostra"
pytestmark = pytest.mark.skipif(not (AMOSTRA / "agente.db").exists(),
                                reason="sem cópia dos bancos em testes/dados_amostra (fica fora do Git)")


@pytest.fixture
def base(tmp_path):
    (tmp_path / "dados").mkdir()
    (tmp_path / "logs").mkdir()
    for f in ("agente.db", "cortes.db"):
        shutil.copy(RAIZ / "testes" / "dados_amostra" / f, tmp_path / "dados" / f)
    shutil.copy(RAIZ / "testes" / "dados_amostra" / "agente.log", tmp_path / "logs" / "agente.log")
    shutil.copy(RAIZ / "config.yaml", tmp_path / "config.yaml")
    (tmp_path / ".env").write_text("GROQ_API_KEY=gk\n", encoding="utf-8")
    return tmp_path


def test_todas_as_leituras_viram_json(base):
    d = Dados(base)
    for nome in ("resumo", "hoje", "fila", "pedidos", "postados", "resultados", "temas", "ias", "saude",
                 "eventos", "configuracoes"):
        json.dumps(getattr(d, nome)(), default=str)


def test_resumo_tem_etapa_e_controles(base):
    r = Dados(base).resumo()
    assert r["etapa"]["etapa"] != "desconhecida"
    assert set(r) >= {"producao", "postagem", "aprovacao_manual", "proximo_post", "numeros"}


def test_resultados_reais(base):
    r = Dados(base).resultados()
    assert r["total"]["posts"] > 0 and r["por_tema"] and r["series"]


def test_postados_tem_link(base):
    p = Dados(base).postados()
    assert any(x["link"] and "mbtake99" in x["link"] for x in p)


def test_eventos_filtrados_por_etapa(base):
    ev = Dados(base).eventos(etapa="fonte")
    assert ev and all(e["etapa"] == "fonte" for e in ev)


def test_acao_config_grava_e_guarda_anterior(base):
    r = Acoes(base).executar({"acao": "config", "mudancas": {"tiktok.max_posts_por_dia": 4}})
    assert r["ok"]
    assert yaml.safe_load((base / "config.yaml").read_text(encoding="utf-8"))["tiktok"]["max_posts_por_dia"] == 4
    assert (base / "tmp" / "config.anterior.yaml").exists()


def test_acao_config_invalida_nao_mexe_no_arquivo(base):
    antes = (base / "config.yaml").read_text(encoding="utf-8")
    r = Acoes(base).executar({"acao": "config", "mudancas": {"tiktok.max_posts_por_dia": 99}})
    assert not r["ok"] and "Posts por dia" in r["erro"]
    assert (base / "config.yaml").read_text(encoding="utf-8") == antes


def test_acao_config_reinicio_avisado(base):
    r = Acoes(base).executar({"acao": "config", "mudancas": {"ia.espera_max_s": 60}})
    assert r["ok"] and r["reinicio"]


def test_producao_e_postagem(base):
    a, d = Acoes(base), Dados(base)
    a.executar({"acao": "producao", "ligado": False})
    a.executar({"acao": "postagem", "ligado": False})
    r = d.resumo()
    assert r["producao"] is False and r["postagem"] is False
    a.executar({"acao": "producao", "ligado": True})
    assert d.resumo()["producao"] is True


def test_reiniciar_cria_flag(base):
    assert Acoes(base).executar({"acao": "reiniciar"})["ok"]
    assert (base / "REINICIAR.flag").exists()


def test_editar_legenda(base):
    i = Dados(base).fila()[0]["id"]
    Acoes(base).executar({"acao": "editar", "id": i, "titulo": "NOVO", "legenda": "leg"})
    f = [x for x in Dados(base).fila() if x["id"] == i][0]
    assert (f["titulo"], f["legenda"]) == ("NOVO", "leg")


def test_temas_fora_do_foco(base):
    r = Acoes(base).executar({"acao": "temas_fora_do_foco"})
    assert r["ok"]
    ativos = [t for t in Dados(base).temas() if t["ativo"]]
    assert ativos and all(t["no_foco"] for t in ativos)


def test_acao_desconhecida(base):
    assert Acoes(base).executar({"acao": "apagar_tudo"})["ok"] is False
