import sys
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes import config  # noqa: E402
from ferramentas.extrair_segredos import NOMES, separar  # noqa: E402

YAML = """# comentario que deve sobreviver
groq_api_key: "gsk_principal"
tiktok:
  usuario: "mbtake99"
  sessionid: "sid123"
ia:
  provedores:
    - nome: freellmapi      # roteador
      url: "http://127.0.0.1:31415/v1"
      chave: freellmapi-abc
      modelos: ["auto:default"]
    - nome: groq
      url: "https://api.groq.com/openai/v1"
    - nome: groq2
      url: "https://api.groq.com/openai/v1"
      chave: "gsk_segunda"
    - nome: cerebras
      url: "https://api.cerebras.ai/v1"
      chave: ""
"""


def _proj(tmp_path, yaml_txt=YAML):
    (tmp_path / "config.yaml").write_text(yaml_txt, encoding="utf-8")
    return tmp_path


def test_move_valores_para_env(tmp_path):
    p = _proj(tmp_path)
    separar(p)
    env = config.ler_env(p / ".env")
    assert env["GROQ_API_KEY"] == "gsk_principal"
    assert env["GROQ2_API_KEY"] == "gsk_segunda"
    assert env["FREELLMAPI_KEY"] == "freellmapi-abc"
    assert env["TIKTOK_SESSIONID"] == "sid123"
    assert env["CEREBRAS_API_KEY"] == ""


def test_config_fica_sem_segredo_e_com_comentarios(tmp_path):
    p = _proj(tmp_path)
    separar(p)
    txt = (p / "config.yaml").read_text(encoding="utf-8")
    for segredo in ("gsk_principal", "gsk_segunda", "freellmapi-abc", "sid123"):
        assert segredo not in txt
    assert "# comentario que deve sobreviver" in txt
    assert "# roteador" in txt


def test_resultado_identico_ao_original(tmp_path):
    p = _proj(tmp_path)
    separar(p)
    assert config.carregar(p) == yaml.safe_load(YAML)


def test_rodar_duas_vezes_nao_estraga(tmp_path):
    p = _proj(tmp_path)
    separar(p)
    separar(p)
    assert config.carregar(p) == yaml.safe_load(YAML)


def test_nao_sobrescreve_chave_ja_preenchida_no_env(tmp_path):
    p = _proj(tmp_path)
    (p / ".env").write_text("GROQ_API_KEY=gsk_NOVA\n", encoding="utf-8")
    separar(p)
    assert config.ler_env(p / ".env")["GROQ_API_KEY"] == "gsk_NOVA"


def test_cria_env_exemplo_sem_valores(tmp_path):
    p = _proj(tmp_path)
    separar(p)
    ex = (p / ".env.exemplo").read_text(encoding="utf-8")
    assert "GROQ_API_KEY=\n" in ex
    assert "gsk_" not in ex


def test_config_real_do_projeto(tmp_path):
    # o config.yaml de hoje, com valores falsos no lugar das referências (como era antes do ADR-002)
    original = (RAIZ / "config.yaml").read_text(encoding="utf-8")
    for nome in NOMES:
        original = original.replace("${%s}" % nome, "gsk_falsa_" + nome)
    for opcional in ("TIKTOK_SEC_UID", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"):  # opcionais: fora do extrator
        original = original.replace("${%s}" % opcional, "")
    p = _proj(tmp_path, original)
    separar(p)
    assert config.carregar(p) == yaml.safe_load(original)
    assert "gsk_" not in (p / "config.yaml").read_text(encoding="utf-8")
