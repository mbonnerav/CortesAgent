"""Painel: alertas, agenda, evolução por dia e backup (banco novo, sem depender da amostra)."""
import sqlite3
import sys
import time
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.painel.acoes import Acoes  # noqa: E402
from cortes.painel.dados import Dados  # noqa: E402


@pytest.fixture
def base(tmp_path, monkeypatch):
    for k in [k for k in __import__("os").environ if k.endswith("_API_KEY") or "_API_KEY_" in k]:
        monkeypatch.delenv(k)
    DB(tmp_path / "dados" / "agente.db").c.close()
    (tmp_path / "logs").mkdir()
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"tiktok": {
        "usuario": "u", "postar_automatico": True, "max_posts_por_dia": 2, "horario_inicio": 0, "horario_fim": 24,
        "intervalo_min_entre_posts_h": 1}}), encoding="utf-8")
    return tmp_path


def _corte(base, status, titulo="T", nota=8, postado=None, views=None):
    con = sqlite3.connect(base / "dados" / "agente.db")
    con.execute("INSERT INTO cortes(tema,titulo,status,nota,postado,views,criado) VALUES('t',?,?,?,?,?,?)",
                (titulo, status, nota, postado, views, time.time()))
    con.commit()
    con.close()


def test_alertas_vazio_sem_problema_de_fila(base):
    nomes = {a["titulo"] for a in Dados(base).alertas()}
    assert "Postagem sem confirmação" not in nomes and "Postagem falhou" not in nomes


def test_alertas_apontam_verificar_falhou_e_revisao(base):
    _corte(base, "verificar"); _corte(base, "falhou"); _corte(base, "revisao")
    por = {a["titulo"]: a for a in Dados(base).alertas()}
    assert por["Postagem sem confirmação"]["nivel"] == "erro" and por["Postagem sem confirmação"]["aba"] == "fila"
    assert por["Postagem falhou"]["nivel"] == "erro"
    assert por["Esperando você"]["nivel"] == "aviso"


def test_alertas_erro_vem_antes_de_aviso(base):
    _corte(base, "revisao"); _corte(base, "verificar")
    niveis = [a["nivel"] for a in Dados(base).alertas()]
    assert niveis.index("erro") < niveis.index("aviso")


def test_agenda_respeita_limite_por_dia_e_atribui_cortes(base):
    for i, n in enumerate((9, 8, 7)):
        _corte(base, "fila", f"C{i}", nota=n)
    ag = Dados(base).agenda(dias=3)
    assert ag["ligada"] and ag["slots"]
    assert [s["corte"]["titulo"] for s in ag["slots"][:3]] == ["C0", "C1", "C2"]
    import datetime as dt
    por_dia = {}
    for s in ag["slots"]:
        d = dt.date.fromtimestamp(s["quando"])
        por_dia[d] = por_dia.get(d, 0) + 1
    assert max(por_dia.values()) <= 2
    qs = [s["quando"] for s in ag["slots"]]
    assert qs == sorted(qs)


def test_agenda_desligada_quando_postagem_pausada(base):
    DB(base / "dados" / "agente.db")  # garante tabela estado
    con = sqlite3.connect(base / "dados" / "agente.db")
    con.execute("INSERT OR REPLACE INTO estado(chave,valor) VALUES('pausar_postagem','true')")
    con.commit(); con.close()
    assert Dados(base).agenda() == {"ligada": False, "slots": []}


def test_por_dia_soma_views_e_ignora_nao_medidos(base):
    agora = time.time()
    _corte(base, "postado", postado=agora, views=100)
    _corte(base, "postado", postado=agora, views=300)
    _corte(base, "postado", postado=agora, views=None)
    _corte(base, "postado", postado=agora - 90 * 86400, views=999)   # fora dos 30 dias
    d = Dados(base).por_dia()
    assert len(d) == 1 and d[0]["posts"] == 2 and d[0]["views"] == 400 and d[0]["media"] == 200


def test_backup_copia_bancos_sem_env_e_guarda_so_14(base):
    (base / ".env").write_text("GROQ_API_KEY=segredo\n", encoding="utf-8")
    _corte(base, "fila", "guardado")
    a = Acoes(base)
    for i in range(16):
        (base / "backups" / f"backup_2000-01-{i + 1:02d}_000000").mkdir(parents=True, exist_ok=True)
    r = a.executar({"acao": "backup"})
    assert r["ok"]
    pastas = sorted((base / "backups").glob("backup_*"))
    assert len(pastas) == 14
    novo = pastas[-1]
    assert not (novo / ".env").exists()
    con = sqlite3.connect(novo / "agente.db")
    assert con.execute("SELECT titulo FROM cortes").fetchone()[0] == "guardado"
    con.close()
    lista = Dados(base).backups()
    assert lista[0]["nome"] == novo.name and lista[0]["mb"] >= 0
