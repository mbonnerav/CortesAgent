import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes import config  # noqa: E402


def _projeto(tmp_path, yaml_txt, env_txt=None, env_bytes=None):
    (tmp_path / "config.yaml").write_text(yaml_txt, encoding="utf-8")
    if env_bytes is not None:
        (tmp_path / ".env").write_bytes(env_bytes)
    elif env_txt is not None:
        (tmp_path / ".env").write_text(env_txt, encoding="utf-8")
    return tmp_path


@pytest.fixture(autouse=True)
def _sem_ambiente(monkeypatch):
    for v in ("GROQ_API_KEY", "GROQ2_API_KEY", "CEREBRAS_API_KEY"):
        monkeypatch.delenv(v, raising=False)


def test_substitui_placeholder_do_env(tmp_path):
    p = _projeto(tmp_path, 'groq_api_key: "${GROQ_API_KEY}"\n', "GROQ_API_KEY=abc\n")
    assert config.carregar(p)["groq_api_key"] == "abc"


def test_substitui_dentro_de_listas(tmp_path):
    y = 'ia:\n  provedores:\n    - nome: groq\n    - nome: groq2\n      chave: "${GROQ2_API_KEY}"\n'
    p = _projeto(tmp_path, y, "GROQ2_API_KEY=gsk_x\n")
    assert config.carregar(p)["ia"]["provedores"][1]["chave"] == "gsk_x"


def test_variavel_ausente_vira_vazio(tmp_path):
    p = _projeto(tmp_path, 'chave: "${CEREBRAS_API_KEY}"\n', "GROQ_API_KEY=abc\n")
    assert config.carregar(p)["chave"] == ""


def test_env_com_bom_e_crlf(tmp_path):
    p = _projeto(tmp_path, 'groq_api_key: "${GROQ_API_KEY}"\n',
                 env_bytes="﻿GROQ_API_KEY=abc\r\n# comentario\r\n\r\n".encode("utf-8"))
    assert config.carregar(p)["groq_api_key"] == "abc"


def test_env_com_aspas(tmp_path):
    p = _projeto(tmp_path, 'groq_api_key: "${GROQ_API_KEY}"\n', 'GROQ_API_KEY="abc"\n')
    assert config.carregar(p)["groq_api_key"] == "abc"


def test_ambiente_tem_prioridade(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    p = _projeto(tmp_path, 'groq_api_key: "${GROQ_API_KEY}"\n', "GROQ_API_KEY=abc\n")
    assert config.carregar(p)["groq_api_key"] == "x"


def test_sem_env_nao_quebra(tmp_path):
    p = _projeto(tmp_path, "agente:\n  nota_minima: 7\n")
    assert config.carregar(p)["agente"]["nota_minima"] == 7


def test_validar_sem_chave():
    with pytest.raises(config.ConfigInvalida) as e:
        config.validar({"groq_api_key": ""})
    assert "GROQ_API_KEY" in str(e.value)


def test_validar_chave_cole():
    with pytest.raises(config.ConfigInvalida):
        config.validar({"groq_api_key": "COLE_AQUI"})


def test_validar_ok():
    config.validar({"groq_api_key": "gsk_abc"})
