"""Descoberta de modelos: pergunta ao provedor, filtra os gratuitos e nunca derruba o agente."""
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes.db import DB  # noqa: E402
from cortes.servicos.catalogo import Provedor  # noqa: E402
from cortes.servicos.descoberta import ModeloInfo, ModelosDB, descobrir  # noqa: E402


class Resp:
    def __init__(self, dados, status=200):
        self._d, self.status_code = dados, status

    def json(self):
        if isinstance(self._d, Exception):
            raise self._d
        return self._d


def prov(**kw):
    base = dict(nome="p", url="https://p.example/v1", env="P_API_KEY", link_chave="https://p", verificado_em="2026-12-06")
    base.update(kw)
    return Provedor(**base)


def get_de(dados, status=200):
    chamadas = []

    def get(url, headers=None, timeout=None):
        chamadas.append((url, headers))
        if isinstance(dados, Exception) and not hasattr(dados, "args_resp"):
            raise dados
        return Resp(dados, status)
    get.chamadas = chamadas
    return get


def test_filtra_gratuitos_pelo_regex():
    g = get_de({"data": [{"id": "a:free"}, {"id": "b"}]})
    assert [m.id for m in descobrir(prov(gratis_regex=r":free$"), "k", g)] == ["a:free"]


def test_le_contexto_do_provedor_e_usa_o_padrao_quando_falta():
    g = get_de({"data": [{"id": "x", "context_length": 32000}, {"id": "y", "context_window": 8000},
                         {"id": "z", "top_provider": {"context_length": 4000}}, {"id": "w"}]})
    r = {m.id: m.contexto for m in descobrir(prov(contexto_padrao=1000), "k", g)}
    assert r == {"x": 32000, "y": 8000, "z": 4000, "w": 1000}


def test_tira_prefixo_models_e_ignora_o_que_nao_e_de_chat():
    g = get_de({"data": [{"id": "models/gemini-3-flash"}, {"id": "whisper-large-v3"}, {"id": "llama-guard-4"},
                         {"id": "text-embedding-3"}]})
    assert [m.id for m in descobrir(prov(), "k", g)] == ["gemini-3-flash"]


@pytest.mark.parametrize("resposta", [Resp({"data": []}), Resp({"erro": "x"}), Resp(ValueError("json ruim")),
                                      Resp({"data": "texto"}), Resp({}, status=500)])
def test_resposta_quebrada_cai_nos_modelos_fixos(resposta):
    p = prov(modelos_fixos=("fixo-1",), contexto_padrao=5000)
    assert descobrir(p, "k", lambda *a, **k: resposta) == [ModeloInfo("fixo-1", 5000)]


def test_erro_de_rede_cai_nos_modelos_fixos_e_sem_fixos_devolve_vazio():
    def get(*a, **k):
        raise ConnectionError("sem rede")
    assert descobrir(prov(modelos_fixos=("f",)), "k", get) == [ModeloInfo("f", None)]
    assert descobrir(prov(), "k", get) == []


def test_envia_a_chave_no_cabecalho_e_nao_na_url():
    g = get_de({"data": [{"id": "a"}]})
    descobrir(prov(), "SEGREDO", g)
    url, headers = g.chamadas[0]
    assert url == "https://p.example/v1/models" and "SEGREDO" not in url
    assert headers["Authorization"] == "Bearer SEGREDO"


def test_cache_de_um_dia(tmp_path):
    t = [1000.0]
    mdb = ModelosDB(DB(tmp_path / "a.db"), agora=lambda: t[0])
    assert mdb.ler("p") is None
    mdb.salvar("p", [ModeloInfo("a", 100), ModeloInfo("b", None)])
    assert mdb.ler("p") == [ModeloInfo("a", 100), ModeloInfo("b", None)]
    t[0] += 86401
    assert mdb.ler("p") is None
    assert mdb.ler("p", max_idade_s=10**9) is not None


def test_salvar_substitui_o_que_havia(tmp_path):
    mdb = ModelosDB(DB(tmp_path / "a.db"), agora=lambda: 1.0)
    mdb.salvar("p", [ModeloInfo("a", 1)])
    mdb.salvar("p", [ModeloInfo("b", 2)])
    assert [m.id for m in mdb.ler("p")] == ["b"]


def test_nvidia_so_modelos_de_conversa():
    ids = ["moonshotai/kimi-k3.1-pro", "mistralai/mistral-large-4-1t-a52b", "nvidia/nemotron-3-ultra-550b-a55b",
           "fastino/gliner2-pii", "nvidia/ai-synthetic-video-detector", "nvidia/nemotron-3.5-content-safety",
           "nvidia/nvclip", "nvidia/riva-translate-4b-instruct-v2", "perplexity-ai/pplx-decider-v1.3",
           "bigcode/starcoder2-15b", "nvidia/nemotron-3.5-embed-8b", "nvidia/ising-calibration-1.5-31b",
           "nvidia/llama-3.2-nv-embedqa-1b-v1", "z-ai/glm-5.3-flash"]
    from cortes.servicos.descoberta import NAO_E_CHAT
    assert [i for i in ids if not NAO_E_CHAT.search(i)] == [
        "moonshotai/kimi-k3.1-pro", "mistralai/mistral-large-4-1t-a52b", "nvidia/nemotron-3-ultra-550b-a55b", "z-ai/glm-5.3-flash"]
