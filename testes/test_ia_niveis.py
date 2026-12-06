import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.ia import IA  # noqa: E402
from cortes.servicos.llm import IAEsgotada, Resposta  # noqa: E402

CFG = {"groq_api_key": "gk", "_base": ".", "agente": {"nota_minima": 7, "idioma": "pt"},
       "duracao": {"MIN_SEC": 40, "ALVO_MIN": 61, "ALVO_MAX": 90, "MAX_SEC": 180},
       "ia": {"modelo_texto": "x", "modelo_audio": "y", "provedores": []}}


class LLMFalso:
    def __init__(self, dados=None, erro=None):
        self.niveis = []
        self.dados = dados or {}
        self.erro = erro

    def chat_json(self, sistema, usuario, temp=0.4, nivel="forte"):
        self.niveis.append(nivel)
        if self.erro:
            raise self.erro
        return Resposta(dict(self.dados), "prov:modelo-" + nivel)


def palavras(n=40):
    return [{"w": f"palavra{i}" + ("." if i % 8 == 7 else ""), "s": i * 1.0, "e": i * 1.0 + 0.8} for i in range(n)]


def test_escolher_usa_nivel_forte_e_marca_modelo():
    corte = {"inicio": 0, "fim": 30, "gancho": 9, "curiosidade": 9, "virada": 9, "final_suspense": 9, "titulo": "T"}
    llm = LLMFalso({"cortes": [corte]})
    ia = IA(CFG, llm=llm)
    cs = ia.escolher_cortes(palavras(), "video", "tema", 1)
    assert set(llm.niveis) == {"forte"}
    assert cs and cs[0]["ia"] == "prov:modelo-forte"


def test_subtemas_usa_qualquer():
    llm = LLMFalso({"buscas": ["a"]})
    IA(CFG, llm=llm).subtemas("GTA 6")
    assert llm.niveis == ["qualquer"]


def test_escolher_propaga_esgotada():
    ia = IA(CFG, llm=LLMFalso(erro=IAEsgotada(0)))
    with pytest.raises(IAEsgotada):
        ia.escolher_cortes(palavras(), "video", "tema", 1)


def test_revisar_retorna_modelo_e_usa_forte():
    r = {"gancho": 3, "entendimento": 2, "climax": 3, "conversa": 2, "bloqueio": False,
         "comecar_na_frase": 1, "terminar_na_frase": 3, "motivo": "bom", "bloquear": False}
    llm = LLMFalso(r)
    out = IA(CFG, llm=llm).revisar(palavras(), 0, 30, "T", "L", "tema", "video")
    assert set(llm.niveis) == {"forte"}
    assert out["ia"] == "prov:modelo-forte"


def test_revisor_esgotado_propaga():
    ia = IA(CFG, llm=LLMFalso(erro=IAEsgotada(0)))
    with pytest.raises(IAEsgotada):
        ia.revisar(palavras(), 0, 30, "T", "L", "tema", "video")


def test_ia_sem_db_cria_llm(tmp_path, monkeypatch):
    for k in [k for k in __import__("os").environ if k.endswith("_API_KEY") or "_API_KEY_" in k]:
        monkeypatch.delenv(k)                      # nunca usa chave real nem chama a rede num teste
    ia = IA(dict(CFG, _base=str(tmp_path)))        # pasta vazia: sem .env
    assert ia.llm.vagas() == []
