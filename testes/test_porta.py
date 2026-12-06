"""Porta HTTP /v1 (formato OpenAI) com chave única: só o PC local, só com a chave, nunca vaza segredo."""
import http.client
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.servicos import porta  # noqa: E402
from cortes.servicos.llm import IAEsgotada, ModeloDesconhecido, PedidoGrande, Resposta  # noqa: E402

CHAVE = "chave-unica-de-teste"
SEGREDO_PROVEDOR = "gsk_SEGREDO_DO_PROVEDOR"


class LLMFalso:
    def __init__(self):
        self.chamadas, self.erro = [], None

    def vagas(self):
        return [{"prov": "groq", "modelo": "gpt-oss-120b", "chave": SEGREDO_PROVEDOR, "forte": True}]

    def chat_json(self, sistema, usuario, temp=0.4, nivel="forte", modelo=None, json_mode=True):
        self.chamadas.append(dict(sistema=sistema, usuario=usuario, temp=temp, nivel=nivel, modelo=modelo, json_mode=json_mode))
        if self.erro:
            raise self.erro
        return Resposta({"texto": "olá"} if not json_mode else {"a": 1}, "groq:gpt-oss-120b")


@pytest.fixture
def srv():
    llm = LLMFalso()
    s = porta.servir(llm, CHAVE, porta=0)
    threading.Thread(target=lambda: s.serve_forever(poll_interval=0.02), daemon=True).start()
    yield llm, s.server_address[1]
    s.shutdown()
    s.server_close()


def pedir(porta_, metodo="POST", caminho="/v1/chat/completions", corpo=None, chave=CHAVE, host=None, bruto=None):
    c = http.client.HTTPConnection("127.0.0.1", porta_, timeout=5)
    h = {"Host": host or f"localhost:{porta_}", "Content-Type": "application/json"}
    if chave:
        h["Authorization"] = f"Bearer {chave}"
    dados = bruto if bruto is not None else (json.dumps(corpo) if corpo is not None else None)
    c.request(metodo, caminho, body=dados, headers=h)
    r = c.getresponse()
    txt = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, r, txt


MSG = {"model": "auto", "messages": [{"role": "user", "content": "oi"}]}


def test_responde_no_formato_openai(srv):
    llm, p = srv
    st, r, txt = pedir(p, corpo=MSG)
    d = json.loads(txt)
    assert st == 200 and d["choices"][0]["message"] == {"role": "assistant", "content": "olá"}
    assert d["object"] == "chat.completion" and d["model"] == "groq:gpt-oss-120b"
    assert r.getheader("X-Modelo-Usado") == "groq:gpt-oss-120b"
    assert llm.chamadas[0]["nivel"] == "qualquer" and llm.chamadas[0]["json_mode"] is False


def test_auto_forte_pede_nivel_forte_e_modelo_real_fixa_o_modelo(srv):
    llm, p = srv
    pedir(p, corpo=dict(MSG, model="auto:forte"))
    pedir(p, corpo=dict(MSG, model="groq:gpt-oss-120b"))
    assert llm.chamadas[0]["nivel"] == "forte" and llm.chamadas[0]["modelo"] is None
    assert llm.chamadas[1]["modelo"] == "groq:gpt-oss-120b"


def test_mensagens_system_viram_sistema_e_o_resto_vira_o_pedido(srv):
    llm, p = srv
    pedir(p, corpo={"model": "auto", "temperature": 0.2, "messages": [
        {"role": "system", "content": "seja breve"}, {"role": "user", "content": "a"},
        {"role": "assistant", "content": "b"}, {"role": "user", "content": "c"}]})
    c = llm.chamadas[0]
    assert c["sistema"] == "seja breve" and c["temp"] == 0.2
    assert "a" in c["usuario"] and "b" in c["usuario"] and c["usuario"].rstrip().endswith("c")


def test_response_format_json_liga_o_modo_json(srv):
    llm, p = srv
    st, _, txt = pedir(p, corpo=dict(MSG, response_format={"type": "json_object"}))
    assert llm.chamadas[0]["json_mode"] is True and json.loads(json.loads(txt)["choices"][0]["message"]["content"]) == {"a": 1}


@pytest.mark.parametrize("chave", [None, "errada", ""])
def test_sem_chave_ou_chave_errada_401(srv, chave):
    assert pedir(srv[1], corpo=MSG, chave=chave)[0] == 401
    assert srv[0].chamadas == []


def test_host_estranho_403(srv):
    assert pedir(srv[1], corpo=MSG, host="site-qualquer.example")[0] == 403
    assert pedir(srv[1], metodo="GET", caminho="/v1/models", host="site-qualquer.example")[0] == 403


@pytest.mark.parametrize("bruto", ["{nao e json", "[]", "null", '{"messages": "texto"}', '{"messages": []}',
                                   '{"messages": [{"role": "user"}]}', '{"messages": [1]}'])
def test_pedido_invalido_400(srv, bruto):
    assert pedir(srv[1], bruto=bruto)[0] == 400


def test_stream_recusado(srv):
    st, _, txt = pedir(srv[1], corpo=dict(MSG, stream=True))
    assert st == 400 and "stream" in txt.lower()


def test_corpo_enorme_413(srv):
    assert pedir(srv[1], bruto="x" * (porta.MAX_CORPO + 10))[0] == 413


def test_ia_esgotada_503_com_retry_after(srv):
    llm, p = srv
    import time
    llm.erro = IAEsgotada(time.time() + 600)
    st, r, _ = pedir(p, corpo=MSG)
    assert st == 503 and 1 <= int(r.getheader("Retry-After")) <= 700


def test_pedido_grande_413_e_modelo_desconhecido_404(srv):
    llm, p = srv
    llm.erro = PedidoGrande("grande")
    assert pedir(p, corpo=MSG)[0] == 413
    llm.erro = ModeloDesconhecido("x")
    assert pedir(p, corpo=MSG)[0] == 404


def test_erro_interno_nunca_vaza_chave_nem_traceback(srv):
    llm, p = srv
    llm.erro = RuntimeError(f"falhou com {SEGREDO_PROVEDOR} e {CHAVE}")
    st, _, txt = pedir(p, corpo=MSG)
    assert st == 502 and SEGREDO_PROVEDOR not in txt and CHAVE not in txt and "Traceback" not in txt


def test_models_lista_auto_e_vagas_sem_chaves(srv):
    st, _, txt = pedir(srv[1], metodo="GET", caminho="/v1/models")
    ids = [m["id"] for m in json.loads(txt)["data"]]
    assert st == 200 and ids[:2] == ["auto", "auto:forte"] and "groq:gpt-oss-120b" in ids
    assert SEGREDO_PROVEDOR not in txt


def test_caminho_desconhecido_404(srv):
    assert pedir(srv[1], metodo="GET", caminho="/v1/nada")[0] == 404
