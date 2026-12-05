import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.servicos.cota_db import CotaDB  # noqa: E402

V = "groq:openai/gpt-oss-120b"


def _cota(tmp_path, dia="2026-12-01"):
    estado = {"dia": dia}
    return CotaDB(DB(tmp_path / "a.db"), hoje=lambda: estado["dia"]), estado


def test_pausa_sobrevive_a_nova_instancia(tmp_path):
    c1, _ = _cota(tmp_path)
    c1.pausar(V, 5000.0, "limite")
    c2, _ = _cota(tmp_path)
    assert c2.pausa_ate(V) == 5000.0


def test_vaga_desconhecida_nao_pausada(tmp_path):
    c, _ = _cota(tmp_path)
    assert c.pausa_ate("x:y") == 0


def test_uso_acumula_no_dia(tmp_path):
    c, _ = _cota(tmp_path)
    c.registrar_uso(V, "groq", "openai/gpt-oss-120b", 1000)
    c.registrar_uso(V, "groq", "openai/gpt-oss-120b", 500)
    r = c.resumo()[0]
    assert (r["usos_dia"], r["tokens_dia"]) == (2, 1500)


def test_uso_zera_no_dia_seguinte(tmp_path):
    c, estado = _cota(tmp_path)
    c.registrar_uso(V, "groq", "openai/gpt-oss-120b", 1000)
    estado["dia"] = "2026-12-02"
    c.registrar_uso(V, "groq", "openai/gpt-oss-120b", 10)
    r = c.resumo()[0]
    assert (r["usos_dia"], r["tokens_dia"]) == (1, 10)


def test_400_conta_e_zera_com_sucesso(tmp_path):
    c, _ = _cota(tmp_path)
    assert c.registrar_400(V) == 1
    assert c.registrar_400(V) == 2
    c.registrar_uso(V, "groq", "openai/gpt-oss-120b", 1)
    assert c.registrar_400(V) == 1


def test_resumo_sem_chave(tmp_path):
    c, _ = _cota(tmp_path)
    c.pausar(V, 10.0, "limite")
    c.registrar_uso(V, "groq", "openai/gpt-oss-120b", 1)
    assert "gsk_SEGREDO" not in repr(c.resumo())
    assert set(c.resumo()[0]) == {"vaga", "prov", "modelo", "pausa_ate", "motivo", "usos_dia", "tokens_dia"}
