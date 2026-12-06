"""Roteador: ordem das vagas, pontuação por desempenho e o que cabe no contexto."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.servicos.roteador import Desempenho, cabe, ordenar  # noqa: E402


@pytest.fixture
def desemp(tmp_path):
    return Desempenho(DB(tmp_path / "a.db"), agora=lambda: 1000.0)


def vaga(prov, modelo="m", prioridade=0, forte=True, contexto=None):
    return {"prov": prov, "modelo": modelo, "prioridade": prioridade, "forte": forte, "contexto": contexto}


def test_ordena_por_prioridade(desemp):
    r = ordenar([vaga("b", prioridade=1), vaga("a", prioridade=0)], desemp)
    assert [v["prov"] for v in r] == ["a", "b"]


def test_fortes_vem_antes_dos_fracos_mesmo_com_prioridade_pior(desemp):
    r = ordenar([vaga("a", forte=False, prioridade=0), vaga("b", forte=True, prioridade=5)], desemp)
    assert [v["prov"] for v in r] == ["b", "a"]


def test_empate_vai_para_quem_acertou_mais(desemp):
    for _ in range(5):
        desemp.registrar("a:m", False, 100)
        desemp.registrar("b:m", True, 100)
    r = ordenar([vaga("a"), vaga("b")], desemp)
    assert [v["prov"] for v in r] == ["b", "a"]


def test_sem_historico_mantem_a_ordem_original(desemp):
    r = ordenar([vaga("a"), vaga("b"), vaga("c")], desemp)
    assert [v["prov"] for v in r] == ["a", "b", "c"]


def test_pontuacao_sem_historico_e_neutra_e_lentidao_desconta(desemp):
    assert desemp.pontuacao("x:m") == 0.5
    for _ in range(3):
        desemp.registrar("x:m", True, 30_000)
        desemp.registrar("y:m", True, 500)
    assert desemp.pontuacao("x:m") == pytest.approx(0.9)
    assert desemp.pontuacao("y:m") == pytest.approx(1.0)


def test_so_as_ultimas_20_chamadas_contam(desemp):
    for _ in range(30):
        desemp.registrar("x:m", False, 10)
    for _ in range(20):
        desemp.registrar("x:m", True, 10)
    assert desemp.pontuacao("x:m") == pytest.approx(1.0)


def test_cabe_respeita_contexto_e_aceita_desconhecido():
    assert cabe(vaga("a", contexto=1000), 900)
    assert not cabe(vaga("a", contexto=1000), 1001)
    assert cabe(vaga("a", contexto=None), 10**9)
