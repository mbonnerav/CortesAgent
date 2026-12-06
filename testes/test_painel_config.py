import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.painel.config_editor import CAMPOS, ErroConfig, aplicar, definir, valores  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
REAL = (RAIZ / "config.yaml").read_text(encoding="utf-8")


def test_definir_preserva_comentario_e_resto():
    t = "tiktok:\n  max_posts_por_dia: 3           # mais que isso arrisca\n  usuario: \"x\"\n"
    novo = definir(t, "tiktok.max_posts_por_dia", 5)
    assert "max_posts_por_dia: 5           # mais que isso arrisca" in novo
    assert 'usuario: "x"' in novo


def test_definir_secao_certa():
    t = "a:\n  x: 1\nb:\n  x: 2\n"
    assert yaml.safe_load(definir(t, "b.x", 9)) == {"a": {"x": 1}, "b": {"x": 9}}


def test_definir_bool_e_texto():
    t = 'tiktok:\n  aprovacao_manual: false       # c\n  hashtags_fixas: "#a"\n'
    novo = definir(definir(t, "tiktok.aprovacao_manual", True), "tiktok.hashtags_fixas", '#GTA6 "x"')
    d = yaml.safe_load(novo)["tiktok"]
    assert d["aprovacao_manual"] is True and d["hashtags_fixas"] == '#GTA6 "x"'


def test_definir_chave_inexistente():
    with pytest.raises(ErroConfig):
        definir("a:\n  x: 1\n", "a.y", 2)


def test_campos_existem_no_config_real():
    d = yaml.safe_load(REAL)
    for c in CAMPOS:
        sec, k = c["chave"].split(".")
        assert k in d[sec], c["chave"]


def test_valores_do_config_real():
    v = valores(yaml.safe_load(REAL))
    assert v["tiktok.max_posts_por_dia"] == 3 and v["duracao.MIN_SEC"] == 61


def test_aplicar_valida_e_converte():
    novo = aplicar(REAL, {"tiktok.max_posts_por_dia": "4", "agente.nota_minima": "7.5", "video.teaser": False})
    d = yaml.safe_load(novo)
    assert d["tiktok"]["max_posts_por_dia"] == 4 and d["agente"]["nota_minima"] == 7.5
    assert d["video"]["teaser"] is False
    assert "# 5b) Duração do vídeo FINAL" in novo  # comentários intactos


def test_aplicar_fora_do_limite():
    with pytest.raises(ErroConfig) as e:
        aplicar(REAL, {"tiktok.max_posts_por_dia": 50})
    assert "Posts por dia" in str(e.value)


def test_aplicar_regra_cruzada():
    with pytest.raises(ErroConfig):
        aplicar(REAL, {"tiktok.horario_inicio": 23, "tiktok.horario_fim": 10})
    with pytest.raises(ErroConfig):
        aplicar(REAL, {"duracao.ALVO_MIN": 100})  # maior que ALVO_MAX (90)


def test_aplicar_campo_desconhecido():
    with pytest.raises(ErroConfig):
        aplicar(REAL, {"groq_api_key": "x"})


def test_aplicar_opcao_invalida():
    with pytest.raises(ErroConfig):
        aplicar(REAL, {"agente.recencia": "decada"})
