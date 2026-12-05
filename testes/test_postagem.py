"""Postagem: confirmação incerta nunca vira "postado" nem repost; falha repetida tem limite e espera."""
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes import postar, publicacao  # noqa: E402
from cortes.db import DB  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "agente.db")


def _corte(db):
    cid = db.x("INSERT INTO cortes(titulo,legenda,status,nota,criado) VALUES('t','l','fila',8,?)", time.time())
    return db.q("SELECT * FROM cortes WHERE id=?", cid)[0]


def _linha(db, c):
    return db.q("SELECT * FROM cortes WHERE id=?", c["id"])[0]


def test_falha_mantem_na_fila_e_cria_espera(db):
    c = _corte(db)
    publicacao.registrar_falha(db, c, "sem internet", agora=1000)
    assert _linha(db, c)["status"] == "fila"
    assert _linha(db, c)["tentativas"] == 1
    assert publicacao.em_espera(db, agora=1000 + 60)
    assert not publicacao.em_espera(db, agora=1000 + 31 * 60)


def test_terceira_falha_tira_da_fila(db):
    c = _corte(db)
    for _ in range(publicacao.MAX_TENTATIVAS):
        publicacao.registrar_falha(db, _linha(db, c), "x", agora=1000)
    assert _linha(db, c)["status"] == "falhou"


def test_espera_cresce_com_falhas_seguidas_e_tem_teto(db):
    c = _corte(db)
    esperas = []
    for _ in range(8):
        publicacao.registrar_falha(db, c, "x", agora=0)
        esperas.append(db.get("postagem_espera_ate"))
    assert esperas[1] > esperas[0]
    assert esperas[-1] == publicacao.ESPERA_MAX_S


def test_sucesso_zera_a_espera(db):
    c = _corte(db)
    publicacao.registrar_falha(db, c, "x", agora=1000)
    publicacao.zerar_espera(db)
    assert not publicacao.em_espera(db, agora=1001)


def test_incerto_vai_para_verificar_e_conta_no_limite(db):
    c = _corte(db)
    publicacao.registrar_incerto(db, c, agora=5000)
    r = _linha(db, c)
    assert r["status"] == "verificar"
    assert r["postado"] == 5000


@pytest.mark.parametrize("clicou,confirmou,falhas,esperado", [
    (True, True, [], None),
    (True, True, ["x"], None),
    (True, False, [], postar.PostagemIncerta),
    (True, False, ["x"], postar.PostagemIncerta),
    (False, False, ["x"], RuntimeError),
    (False, False, [], None),
])
def test_veredito(clicou, confirmou, falhas, esperado):
    if esperado is None:
        postar.veredito(clicou, confirmou, falhas)
        return
    with pytest.raises(esperado) as e:
        postar.veredito(clicou, confirmou, falhas)
    assert type(e.value) is esperado
