import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.painel.resultados import por_ia, series  # noqa: E402


def _c(views, escolha, revisao="x"):
    return {"views": views, "ia_modelos": json.dumps({"escolha": escolha, "revisao": revisao})}


def test_por_ia_media_e_ordem():
    r = por_ia([_c(300, "cerebras:gpt-oss-120b"), _c(100, "cerebras:gpt-oss-120b"), _c(50, "groq:openai/gpt-oss-120b"),
                {"views": 999, "ia_modelos": None}, _c(None, "groq:openai/gpt-oss-120b")])
    assert r == [{"modelo": "cerebras:gpt-oss-120b", "posts": 2, "media": 200.0},
                 {"modelo": "groq:openai/gpt-oss-120b", "posts": 1, "media": 50.0},
                 {"modelo": "sem registro", "posts": 1, "media": 999.0}]


def test_por_ia_json_quebrado():
    assert por_ia([{"views": 10, "ia_modelos": "{quebrado"}]) == [{"modelo": "sem registro", "posts": 1, "media": 10.0}]


def test_series_agrupa_e_ordena_partes():
    linhas = [
        {"id_serie": "s1", "parte": 2, "titulo": "A (PARTE 2)", "views": 132, "link_tiktok": "l2", "data_post": 20},
        {"id_serie": "s1", "parte": 1, "titulo": "A (PARTE 1)", "views": 461, "link_tiktok": "l1", "data_post": 10},
        {"id_serie": None, "parte": 1, "titulo": "solto", "views": 5, "link_tiktok": None, "data_post": 5},
    ]
    s = series(linhas)
    assert len(s) == 1 and s[0]["titulo"] == "A"
    assert [p["parte"] for p in s[0]["partes"]] == [1, 2]
