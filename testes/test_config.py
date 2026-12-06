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


def test_gravar_env_preserva_as_outras_linhas_e_comentarios(tmp_path):
    (tmp_path / ".env").write_text("# segredos\nGROQ_API_KEY=antiga\nOUTRA=1\n", encoding="utf-8")
    config.gravar_env(tmp_path, "GROQ_API_KEY", "nova")
    config.gravar_env(tmp_path, "GEMINI_API_KEY", "g")
    linhas = (tmp_path / ".env").read_text(encoding="utf-8").splitlines()
    assert linhas == ["# segredos", "GROQ_API_KEY=nova", "OUTRA=1", "GEMINI_API_KEY=g"]


def test_gravar_env_cria_o_arquivo_se_nao_existe(tmp_path):
    config.gravar_env(tmp_path, "X_API_KEY", "v")
    assert config.ler_env(tmp_path / ".env") == {"X_API_KEY": "v"}


@pytest.mark.parametrize("nome,valor", [("GROQ_API_KEY", "a\nB=injetado"), ("GROQ_API_KEY", "a\rb"), ("GROQ_API_KEY", ""),
                                        ("GROQ_API_KEY", "   "), ("groq", "v"), ("A B", "v"), ("A=B", "v"),
                                        ("GROQ_API_KEY", "x" * 501), ("GROQ_API_KEY", "a\x00b")])
def test_gravar_env_recusa_quebra_de_linha_valor_vazio_e_nome_ruim(tmp_path, nome, valor):
    (tmp_path / ".env").write_text("A=1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        config.gravar_env(tmp_path, nome, valor)
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "A=1\n"


def test_gravar_env_tira_espacos_das_pontas(tmp_path):
    config.gravar_env(tmp_path, "K_API_KEY", "  abc  ")
    assert config.ler_env(tmp_path / ".env")["K_API_KEY"] == "abc"


def test_garantir_chave_da_porta_gera_uma_vez_e_reaproveita(tmp_path):
    a = config.garantir_chave_porta(tmp_path)
    assert len(a) >= 24 and config.ler_env(tmp_path / ".env")["MBTAKE_API_KEY"] == a
    assert config.garantir_chave_porta(tmp_path) == a
