"""Limites por chave: estimar o pedido antes de enviar e saber se a vaga tem folga agora."""
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes.db import DB  # noqa: E402
from cortes.servicos.limites import Limites, estimar_tokens, nunca_cabe  # noqa: E402


@pytest.fixture
def lim(tmp_path):
    t = [10_000.0]
    L = Limites(DB(tmp_path / "a.db"), agora=lambda: t[0])
    L.t = t
    return L


def test_estimativa_cresce_com_o_texto():
    assert estimar_tokens("a" * 300, "b" * 300, saida_max=0) == 200
    assert estimar_tokens("a", "b" * 3000) > estimar_tokens("a", "b" * 30)
    assert estimar_tokens("", "", saida_max=1500) == 1500


def test_folga_por_minuto_e_volta_depois_de_60s(lim):
    lim.registrar("g:m", 5000)
    assert not lim.tem_folga("g:m", {"tpm": 8000}, 4000)       # 5000 + 4000 > 8000
    assert lim.tem_folga("g:m", {"tpm": 8000}, 3000)
    lim.t[0] += 61
    assert lim.tem_folga("g:m", {"tpm": 8000}, 4000)


def test_requisicoes_por_minuto(lim):
    for _ in range(2):
        lim.registrar("g:m", 10)
    assert not lim.tem_folga("g:m", {"rpm": 2}, 10)
    assert lim.tem_folga("g:m", {"rpm": 3}, 10)


def test_folga_por_dia(lim):
    lim.registrar("g:m", 900)
    lim.t[0] += 3600
    assert not lim.tem_folga("g:m", {"tpd": 1000}, 200)
    assert lim.tem_folga("g:m", {"tpd": 1000}, 100)
    lim.t[0] += 86400
    assert lim.tem_folga("g:m", {"tpd": 1000}, 1000)


def test_limite_ausente_nao_bloqueia(lim):
    lim.registrar("g:m", 10**6)
    assert lim.tem_folga("g:m", {}, 10**6)


def test_registrar_apaga_o_que_passou_de_24h(lim):
    lim.registrar("g:m", 1)
    lim.t[0] += 86401
    lim.registrar("g:m", 1)
    assert lim.db.q("SELECT COUNT(*) n FROM ia_uso")[0]["n"] == 1


def test_vagas_diferentes_nao_se_misturam(lim):
    lim.registrar("a:m", 8000)
    assert lim.tem_folga("b:m", {"tpm": 8000}, 8000)
    assert lim.uso("a:m")["tpm"] == 8000 and lim.uso("b:m")["tpm"] == 0


def test_espera_ate_diz_quando_libera(lim):
    lim.registrar("g:m", 7000)
    lim.t[0] += 20
    assert lim.espera_ate("g:m", {"tpm": 8000}, 3000) == pytest.approx(10_000 + 60)
    assert lim.espera_ate("g:m", {"tpm": 8000}, 500) == 0          # já tem folga


def test_pedido_maior_que_o_limite_nunca_cabe():
    assert nunca_cabe({"tpm": 8000}, 9000)
    assert nunca_cabe({"tpd": 1000}, 2000)
    assert not nunca_cabe({"tpm": 8000}, 8000)
    assert not nunca_cabe({}, 10**9)
