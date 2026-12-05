import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes import config  # noqa: E402
from cortes.db import DB  # noqa: E402
from cortes.servicos.cota_db import CotaDB  # noqa: E402
from cortes.servicos.llm import LLM  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]


def _cfg(tmp_path, env):
    (tmp_path / "config.yaml").write_text((RAIZ / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / ".env").write_text(env, encoding="utf-8")
    return config.carregar(tmp_path)


def test_config_real_carrega_e_tem_fortes(tmp_path):
    cfg = _cfg(tmp_path, "GROQ_API_KEY=a\nGROQ2_API_KEY=b\nCEREBRAS_API_KEY=c\n")
    vagas = {f"{v['prov']}:{v['modelo']}": v["forte"]
             for v in LLM(cfg, CotaDB(DB(":memory:")), get=None).vagas()}
    assert vagas["groq:openai/gpt-oss-120b"] is True
    assert vagas["groq:openai/gpt-oss-20b"] is False
    assert vagas["cerebras:gpt-oss-120b"] is True
    assert not any(v.startswith("freellmapi") for v in vagas)


def test_cerebras_e_a_primeira_forte(tmp_path):
    cfg = _cfg(tmp_path, "GROQ_API_KEY=a\nCEREBRAS_API_KEY=c\n")
    fortes = [v["prov"] for v in LLM(cfg, CotaDB(DB(":memory:")), get=None).vagas() if v["forte"]]
    assert fortes[0] == "cerebras"


def test_parametros_do_servico(tmp_path):
    ia = _cfg(tmp_path, "GROQ_API_KEY=a\n")["ia"]
    assert ia["espera_max_s"] == 120 and ia["reserva_tokens"] == 3000 and "gpt-oss-120b" in ia["modelos_fortes"]
