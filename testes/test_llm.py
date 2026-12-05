import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.servicos.cota_db import CotaDB  # noqa: E402
from cortes.servicos.llm import LLM, IAEsgotada  # noqa: E402

T0 = 1_000_000.0
G120, G20, C120, LOC = "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-20b", "cerebras:gpt-oss-120b", "local:auto"


def cfg():
    return {"groq_api_key": "gk_teste",
            "ia": {"provedores": [
                {"nome": "groq", "url": "https://g.test/v1", "modelos": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]},
                {"nome": "cerebras", "url": "https://c.test/v1", "chave": "ck", "modelos": ["gpt-oss-120b"]},
                {"nome": "local", "url": "http://127.0.0.1:9/v1", "chave": "lk", "modelos": ["auto"]},
                {"nome": "vazio", "url": "https://v.test/v1", "chave": "", "modelos": ["gpt-oss-120b"]}]}}


class Resp:
    def __init__(self, status=200, corpo=None, headers=None, texto=None):
        self.status_code = status
        self.headers = headers or {}
        self._corpo = corpo
        self.text = texto if texto is not None else json.dumps(corpo or {})

    def json(self):
        return self._corpo


def ok(dados, tokens=100, headers=None):
    return Resp(200, {"choices": [{"message": {"content": json.dumps(dados)}}], "usage": {"total_tokens": tokens}},
                headers)


class Mundo:
    """Provedores falsos: respostas[vaga] = lista de Resp (ou exceções) consumidas em ordem."""

    def __init__(self, tmp_path):
        self.t = T0
        self.respostas = {}
        self.chamadas = []
        self.dormido = 0.0
        self.cota = CotaDB(DB(tmp_path / "a.db"), hoje=lambda: "2026-12-01")

    def post(self, url, json=None, timeout=None, headers=None):
        prov = {"g.test": "groq", "c.test": "cerebras", "127.0.0.1": "local"}[url.split("/")[2].split(":")[0]]
        vaga = f"{prov}:{json['model']}"
        self.chamadas.append((vaga, json))
        fila = self.respostas.get(vaga) or [ok({"de": vaga})]
        r = fila.pop(0) if len(fila) > 1 else fila[0]
        if isinstance(r, Exception):
            raise r
        return r

    def dormir(self, s):
        self.dormido += s
        self.t += s

    def llm(self, c=None):
        return LLM(c or cfg(), self.cota, post=self.post, get=None, agora=lambda: self.t, dormir=self.dormir)

    def vagas_chamadas(self):
        return [v for v, _ in self.chamadas]


@pytest.fixture
def m(tmp_path):
    return Mundo(tmp_path)


def test_forte_nao_usa_modelo_fraco(m):
    m.respostas[G120] = [Resp(429, headers={"retry-after": "7200"})]
    m.respostas[C120] = [Resp(429, headers={"retry-after": "7200"})]
    with pytest.raises(IAEsgotada):
        m.llm().chat_json("s", "u", nivel="forte")
    assert G20 not in m.vagas_chamadas() and LOC not in m.vagas_chamadas()


def test_qualquer_cai_para_fraco(m):
    m.respostas[G120] = [Resp(429, headers={"retry-after": "7200"})]
    m.respostas[C120] = [Resp(429, headers={"retry-after": "7200"})]
    r = m.llm().chat_json("s", "u", nivel="qualquer")
    assert r.modelo == G20


def test_429_pausa_e_troca(m):
    m.respostas[G120] = [Resp(429, headers={"retry-after": "60"})]
    r = m.llm().chat_json("s", "u")
    assert r.modelo == C120
    assert m.cota.pausa_ate(G120) == T0 + 60


def test_pausa_persistida_pula_vaga_no_reinicio(m):
    m.cota.pausar(G120, T0 + 1000, "limite")
    r = m.llm().chat_json("s", "u")
    assert r.modelo == C120 and G120 not in m.vagas_chamadas()


def test_preventiva_troca_antes_do_limite(m):
    m.respostas[G120] = [ok({"a": 1}, headers={"x-ratelimit-remaining-tokens": "100",
                                               "x-ratelimit-reset-tokens": "30s"})]
    r = m.llm().chat_json("s", "u")
    assert r.modelo == G120
    assert m.cota.pausa_ate(G120) == T0 + 30


def test_uso_registrado(m):
    m.llm().chat_json("s", "u")
    r = [x for x in m.cota.resumo() if x["vaga"] == G120][0]
    assert (r["usos_dia"], r["tokens_dia"]) == (1, 100)


def test_conexao_local_pausa_provedor_10min(m):
    for v in (G120, C120, G20):
        m.cota.pausar(v, T0 + 7200, "limite")
    m.respostas[LOC] = [ConnectionError("recusado")]
    with pytest.raises(IAEsgotada):
        m.llm().chat_json("s", "u", nivel="qualquer")
    assert m.cota.pausa_ate(LOC) == T0 + 600


def test_401_pausa_provedor_24h(m):
    m.cota.pausar(G120, T0 + 7200, "limite")
    m.respostas[C120] = [Resp(401, texto="invalid api key")]
    with pytest.raises(IAEsgotada):
        m.llm().chat_json("s", "u")
    assert m.cota.pausa_ate(C120) == T0 + 86400
    assert [x["motivo"] for x in m.cota.resumo() if x["vaga"] == C120] == ["chave recusada"]


def test_404_pausa_so_a_vaga(m):
    m.respostas[G120] = [Resp(404, texto="model not found")]
    r = m.llm().chat_json("s", "u")
    assert r.modelo == C120
    assert m.cota.pausa_ate(G120) == T0 + 86400
    assert m.cota.pausa_ate(G20) == 0


def test_400_tres_vezes_pausa_1h(m):
    m.respostas[G120] = [Resp(400, texto="bad request")]
    llm = m.llm()
    for i in range(3):
        assert llm.chat_json("s", "u").modelo == C120
        if i < 2:
            assert m.cota.pausa_ate(G120) == 0
    assert m.cota.pausa_ate(G120) == T0 + 3600


def test_400_response_format_repete_sem(m):
    m.respostas[G120] = [Resp(400, texto="response_format not supported"), ok({"a": 1})]
    r = m.llm().chat_json("s", "u")
    assert r.modelo == G120 and r.dados == {"a": 1}
    assert "response_format" in m.chamadas[0][1] and "response_format" not in m.chamadas[1][1]


def test_sem_chave_ignorado(m):
    vagas = [v["prov"] for v in m.llm().vagas()]
    assert "vazio" not in vagas and "groq" in vagas


def test_forte_marcado_pelo_padrao(m):
    fortes = {f"{v['prov']}:{v['modelo']}": v["forte"] for v in m.llm().vagas()}
    assert fortes == {G120: True, G20: False, C120: True, LOC: False}


def test_esgotada_quando_espera_longa(m):
    m.cota.pausar(G120, T0 + 7200, "limite")
    m.cota.pausar(C120, T0 + 9000, "limite")
    with pytest.raises(IAEsgotada) as e:
        m.llm().chat_json("s", "u")
    assert e.value.livre_em == T0 + 7200
    assert m.dormido == 0 and m.chamadas == []


def test_espera_curta_dorme_e_tenta(m):
    m.cota.pausar(G120, T0 + 30, "limite")
    m.cota.pausar(C120, T0 + 30, "limite")
    r = m.llm().chat_json("s", "u")
    assert m.dormido == 30 and r.modelo == G120


def test_json_dentro_de_texto(m):
    m.respostas[G120] = [Resp(200, {"choices": [{"message": {"content": 'ok {"a":1} fim'}}]})]
    assert m.llm().chat_json("s", "u").dados == {"a": 1}


def test_json_invalido_pausa_20s(m):
    m.respostas[G120] = [Resp(200, {"choices": [{"message": {"content": "sem json"}}]})]
    assert m.llm().chat_json("s", "u").modelo == C120
    assert m.cota.pausa_ate(G120) == T0 + 20


def test_groq_gpt_oss_reasoning_low(m):
    m.llm().chat_json("s", "u")
    assert m.chamadas[0][1].get("reasoning_effort") == "low"


def test_livre_em_agora_quando_ha_vaga(m):
    assert m.llm().livre_em("forte") <= T0


def test_livre_em_primeira_que_volta(m):
    m.cota.pausar(G120, T0 + 7200, "limite")
    m.cota.pausar(C120, T0 + 9000, "limite")
    assert m.llm().livre_em("forte") == T0 + 7200
    assert m.llm().livre_em("qualquer") <= T0


def test_estado_vagas_para_painel():
    from cortes.servicos.llm import estado_vagas
    linhas = [{"vaga": G120, "prov": "groq", "modelo": "openai/gpt-oss-120b", "pausa_ate": T0 + 3600,
               "motivo": "limite", "usos_dia": 5, "tokens_dia": 9000},
              {"vaga": G20, "prov": "groq", "modelo": "openai/gpt-oss-20b", "pausa_ate": 0,
               "motivo": None, "usos_dia": 1, "tokens_dia": 100}]
    out = estado_vagas(cfg(), linhas, T0)
    assert out[0]["forte"] is True and out[0]["livre"] is False and out[0]["volta_em"] == T0 + 3600
    assert out[1]["forte"] is False and out[1]["livre"] is True
    assert [o["vaga"] for o in out] == [G120, G20]  # fortes primeiro


def test_estado_vagas_zera_uso_de_outro_dia():
    from cortes.servicos.llm import estado_vagas
    linhas = [{"vaga": G120, "modelo": "openai/gpt-oss-120b", "pausa_ate": 0, "usos_dia": 5, "tokens_dia": 9,
               "dia": "2026-11-30"}]
    out = estado_vagas(cfg(), linhas, T0, hoje="2026-12-01")
    assert (out[0]["usos_dia"], out[0]["tokens_dia"]) == (0, 0)


class _Lista:
    def __init__(self, ids):
        self.ids = ids

    def json(self):
        return {"data": [{"id": i} for i in self.ids]}


def test_openrouter_so_modelos_gratis(m):
    c = {"ia": {"provedores": [{"nome": "openrouter", "url": "https://openrouter.ai/api/v1", "chave": "k"}]}}
    ids = ["openai/gpt-oss-120b", "openai/gpt-oss-120b:free", "openai/gpt-4o", "deepseek/deepseek-chat-v3:free"]
    llm = LLM(c, m.cota, post=m.post, get=lambda *a, **k: _Lista(ids), agora=lambda: m.t, dormir=m.dormir)
    modelos = [v["modelo"] for v in llm.vagas()]
    assert modelos and all(x.endswith(":free") for x in modelos)


def test_402_sem_credito_pausa_provedor_24h(m):
    m.respostas[G120] = [Resp(402, texto="insufficient credits")]
    assert m.llm().chat_json("s", "u").modelo == C120
    assert m.cota.pausa_ate(G120) == T0 + 86400 and m.cota.pausa_ate(G20) == T0 + 86400


def test_openrouter_ignora_pago_mesmo_listado_no_config(m):
    c = {"ia": {"provedores": [{"nome": "openrouter", "url": "https://openrouter.ai/api/v1", "chave": "k",
                                "modelos": ["openai/gpt-4o", "openai/gpt-oss-120b:free"]}]}}
    assert [v["modelo"] for v in LLM(c, m.cota, get=None).vagas()] == ["openai/gpt-oss-120b:free"]
