"""Saúde das chaves: descobre cedo uma chave recusada, sem nunca vazar a chave."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.servicos.catalogo import Provedor  # noqa: E402
from cortes.servicos import saude  # noqa: E402
from cortes.servicos.saude import verificar_todas  # noqa: E402

_testar = saude.testar_chave

P = Provedor(nome="p", url="https://p.test/v1", env="P_API_KEY", link_chave="https://p", verificado_em="2026-12-06")


class Resp:
    def __init__(self, status=200):
        self.status_code, self.headers, self.text = status, {}, ""

    def json(self):
        return {"data": []}


def get_de(status=200, erro=None):
    def get(url, headers=None, timeout=None):
        if erro:
            raise erro
        if headers and "invalida" in headers.get("Authorization", ""):
            return Resp(401)          # provedor normal: chave inválida é recusada
        return Resp(status)
    return get


def test_200_e_valida():
    r = _testar(P, "k", get=get_de(200))
    assert r["ok"] is True and r["estado"] == "valida"


@pytest.mark.parametrize("status", [401, 403])
def test_401_vira_recusada(status):
    r = _testar(P, "k", get=get_de(status))
    assert r["ok"] is False and r["estado"] == "recusada"


def test_rede_fora_vira_sem_rede_e_nao_marca_recusada():
    r = _testar(P, "k", get=get_de(erro=ConnectionError("sem rede")))
    assert r["estado"] == "sem_rede" and r["ok"] is None


def test_429_vira_limite_e_nao_recusada():
    r = _testar(P, "k", get=get_de(429))
    assert r["estado"] == "limite" and r["ok"] is None


def test_chave_nunca_aparece_no_detalhe():
    r = _testar(P, "SEGREDO123", get=get_de(erro=ConnectionError("falhou com SEGREDO123 no cabecalho")))
    assert "SEGREDO123" not in str(r)


def test_sem_listagem_e_sem_modelo_fixo_fica_desconhecida():
    r = _testar(P, "k", get=get_de(404))
    assert r["estado"] == "desconhecida" and r["ok"] is None


class LLMFalso:
    def __init__(self):
        self.pausados = []
        self.t = 1000.0

    def vagas(self):
        return [{"prov": "a", "url": "https://a.test/v1", "chave": "ka", "modelo": "m"},
                {"prov": "a", "url": "https://a.test/v1", "chave": "ka", "modelo": "m2"},
                {"prov": "b", "url": "https://b.test/v1", "chave": "kb", "modelo": "m"}]

    def _pausar_provedor(self, prov, ate, motivo):
        self.pausados.append((prov, motivo))


def test_verificar_todas_grava_estado_uma_vez_por_provedor_e_pausa_a_recusada(tmp_path):
    db = DB(tmp_path / "a.db")
    chamadas = []

    def get(url, headers=None, timeout=None):
        chamadas.append(url)
        if "b.test" in url or "invalida" in (headers or {}).get("Authorization", ""):
            return Resp(401)
        return Resp(200)
    llm = LLMFalso()
    verificar_todas(llm, db, agora=lambda: 5000.0, get=get)
    est = db.get("saude_chaves")
    assert est["a"]["estado"] == "valida" and est["b"]["estado"] == "recusada" and est["a"]["quando"] == 5000.0
    assert {u.split('/')[2] for u in chamadas} == {"a.test", "b.test"}
    assert llm.pausados == [("b", "chave recusada")]


def test_painel_avisa_chave_recusada(tmp_path):
    from cortes.painel.dados import Dados
    DB(tmp_path / "dados" / "agente.db").set("saude_chaves", {
        "groq2": {"estado": "recusada", "detalhe": "x", "quando": 1.0},
        "groq": {"estado": "valida", "detalhe": "", "quando": 1.0}})
    item = next(i for i in Dados(tmp_path).saude() if i["id"] == "chaves_ia")
    assert item["nivel"] == "erro" and "groq2" in item["texto"] and "groq" not in item["texto"].replace("groq2", "")


def test_painel_chaves_ok_quando_todas_validas(tmp_path):
    from cortes.painel.dados import Dados
    DB(tmp_path / "dados" / "agente.db").set("saude_chaves", {"groq": {"estado": "valida", "detalhe": "", "quando": 1.0}})
    item = next(i for i in Dados(tmp_path).saude() if i["id"] == "chaves_ia")
    assert item["nivel"] == "ok"


class RespLista(Resp):
    def json(self):
        return {"data": [{"id": "modelo-a"}, {"id": "outro:free"}]}


def get_publico(url, headers=None, timeout=None):
    return RespLista(200)                     # /models público: responde 200 até para chave inválida


def post_de(status, vistos=None):
    def post(url, headers=None, timeout=None, json=None):
        if vistos is not None:
            vistos.append(json["model"])
        return Resp(status)
    return post


def test_lista_publica_com_chave_falsa_nao_e_valida():
    r = _testar(P, "falsa", get=get_publico, post=post_de(401))
    assert r["estado"] == "recusada" and r["ok"] is False


def test_lista_publica_com_chave_boa_confirma_no_chat_e_prefere_modelo_free():
    vistos = []
    r = _testar(P, "boa", get=get_publico, post=post_de(200, vistos))
    assert r["estado"] == "valida" and vistos == ["outro:free"]


def test_lista_publica_429_e_limite_e_erro_estranho_e_desconhecida():
    assert _testar(P, "k", get=get_publico, post=post_de(429))["estado"] == "limite"
    assert _testar(P, "k", get=get_publico, post=post_de(400))["estado"] == "desconhecida"


def test_lista_publica_pula_modelo_que_nao_e_de_chat():
    vistos = []

    def post(url, headers=None, timeout=None, json=None):
        vistos.append(json["model"])
        return Resp(404 if len(vistos) == 1 else 403)
    r = _testar(P, "falsa", get=get_publico, post=post)
    assert r["estado"] == "recusada" and len(vistos) == 2
