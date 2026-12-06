"""LLM com catálogo: chave nova no ambiente vira vagas sozinha; o que não cabe ou não tem folga é pulado."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.servicos.catalogo import Provedor  # noqa: E402
from cortes.servicos.cota_db import CotaDB  # noqa: E402
from cortes.servicos.llm import LLM, IAEsgotada, PedidoGrande  # noqa: E402

T0 = 1_000_000.0


def prov(nome, **kw):
    base = dict(nome=nome, url=f"https://{nome}.test/v1", env=f"{nome.upper()}_API_KEY",
                link_chave="https://x", verificado_em="2026-12-06")
    base.update(kw)
    return Provedor(**base)


class Resp:
    def __init__(self, status=200, corpo=None, headers=None):
        self.status_code, self.headers, self._c = status, headers or {}, corpo or {}
        self.text = json.dumps(self._c)

    def json(self):
        return self._c


class Mundo:
    def __init__(self, tmp_path, catalogo, env, cfg=None, modelos=None):
        self.t = T0
        self.catalogo, self.env_dict = catalogo, env
        self.modelos = modelos or {}        # host -> lista de ids (ou dicts) devolvida por /models
        self.status = {}                    # host -> status do POST
        self.chamadas = []
        self.db = DB(tmp_path / "a.db")
        self.cota = CotaDB(self.db, hoje=lambda: "2026-12-06")
        self.cfg = cfg or {"ia": {}}

    def get(self, url, headers=None, timeout=None):
        host = url.split("/")[2].split(".")[0]
        itens = [m if isinstance(m, dict) else {"id": m} for m in self.modelos.get(host, [])]
        return Resp(200, {"data": itens})

    def post(self, url, json=None, timeout=None, headers=None):
        host = url.split("/")[2].split(".")[0]
        self.chamadas.append((host, json["model"], headers["Authorization"]))
        st = self.status.get(host, 200)
        if st != 200:
            return Resp(st)
        return Resp(200, {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"total_tokens": 50}})

    def dormir(self, s):
        self.t += s

    def llm(self):
        return LLM(self.cfg, self.cota, post=self.post, get=self.get, agora=lambda: self.t, dormir=self.dormir,
                   catalogo=self.catalogo, env=lambda: self.env_dict)

    def hosts(self):
        return [h for h, _, _ in self.chamadas]


def test_chave_no_ambiente_cria_vagas_sozinho(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": "k1"}, modelos={"n": ["gpt-oss-120b", "tiny-x"]})
    vs = m.llm().vagas()
    assert {(v["prov"], v["modelo"], v["forte"]) for v in vs} == {("n", "gpt-oss-120b", True), ("n", "tiny-x", False)}


def test_sem_chave_nao_ha_vagas_e_forte_esgota(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {}, modelos={"n": ["gpt-oss-120b"]})
    with pytest.raises(IAEsgotada):
        m.llm().chat_json("s", "u")


def test_segunda_chave_do_mesmo_provedor_vira_vaga_propria(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": "k1", "N_API_KEY_2": "k2"}, modelos={"n": ["gpt-oss-120b"]})
    assert sorted(v["prov"] for v in m.llm().vagas()) == ["n", "n#2"]


def test_mesma_chave_repetida_nao_duplica(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": "k1", "N_API_KEY_2": "k1"}, modelos={"n": ["gpt-oss-120b"]})
    assert [v["prov"] for v in m.llm().vagas()] == ["n"]


def test_chave_com_espaco_e_aspas_e_limpa(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": ' "k1" \r'}, modelos={"n": ["gpt-oss-120b"]})
    m.llm().chat_json("s", "u")
    assert m.chamadas[0][2] == "Bearer k1"


def test_vaga_que_nao_cabe_no_contexto_e_pulada(tmp_path):
    cat = {"pequeno": prov("pequeno", contexto_padrao=1000), "grande": prov("grande", contexto_padrao=100_000)}
    m = Mundo(tmp_path, cat, {"PEQUENO_API_KEY": "a", "GRANDE_API_KEY": "b"},
              modelos={"pequeno": ["gpt-oss-120b"], "grande": ["gpt-oss-120b"]})
    m.llm().chat_json("s", "x" * 30_000)
    assert m.hosts() == ["grande"]


def test_pedido_grande_demais_levanta_PedidoGrande(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n", contexto_padrao=1000)}, {"N_API_KEY": "k"}, modelos={"n": ["gpt-oss-120b"]})
    with pytest.raises(PedidoGrande):
        m.llm().chat_json("s", "x" * 30_000)
    assert m.chamadas == []


def test_chave_sem_folga_no_minuto_vai_para_outra_sem_chamar_o_provedor(tmp_path):
    cat = {"a": prov("a", limites={"tpm": 3000}), "b": prov("b")}
    m = Mundo(tmp_path, cat, {"A_API_KEY": "a", "B_API_KEY": "b"}, modelos={"a": ["gpt-oss-120b"], "b": ["gpt-oss-120b"]})
    llm = m.llm()
    llm.limites.registrar("a:gpt-oss-120b", 2900)          # quase no limite por minuto
    llm.chat_json("s", "u")
    assert m.hosts() == ["b"]


def test_ordem_do_catalogo_e_a_prioridade_e_acerto_desempata(tmp_path):
    cat = {"a": prov("a"), "b": prov("b")}
    m = Mundo(tmp_path, cat, {"A_API_KEY": "a", "B_API_KEY": "b"}, modelos={"a": ["gpt-oss-120b"], "b": ["gpt-oss-120b"]})
    llm = m.llm()
    llm.chat_json("s", "u")
    assert m.hosts() == ["a"]


def test_config_com_gemeo_no_catalogo_e_sem_modelos_usa_a_descoberta(tmp_path):
    cfg = {"ia": {"provedores": [{"nome": "n", "url": "https://n.test/v1", "chave": "k"}]}}
    m = Mundo(tmp_path, {"n": prov("n")}, {}, cfg=cfg, modelos={"n": ["gpt-oss-120b"]})
    assert [v["modelo"] for v in m.llm().vagas()] == ["gpt-oss-120b"]


def test_401_tira_o_provedor_do_rodizio(tmp_path):
    cat = {"a": prov("a"), "b": prov("b")}
    m = Mundo(tmp_path, cat, {"A_API_KEY": "a", "B_API_KEY": "b"}, modelos={"a": ["gpt-oss-120b"], "b": ["gpt-oss-120b"]})
    m.status["a"] = 401
    llm = m.llm()
    llm.chat_json("s", "u")
    llm.chat_json("s", "u")
    assert m.hosts() == ["a", "b", "b"]                     # a só foi tentada uma vez


def test_chave_nova_aparece_sem_reiniciar_depois_de_10_minutos(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {}, modelos={"n": ["gpt-oss-120b"]})
    llm = m.llm()
    assert llm.vagas() == []
    m.env_dict["N_API_KEY"] = "k"
    assert llm.vagas() == []                                 # ainda no cache
    m.t += 601
    assert len(llm.vagas()) == 1


def test_max_modelos_corta_o_que_foi_descoberto_deixando_os_fortes(tmp_path):
    cat = {"n": prov("n", max_modelos=2)}
    m = Mundo(tmp_path, cat, {"N_API_KEY": "k"}, modelos={"n": ["a-fraco", "b-fraco", "gpt-oss-120b"]})
    assert "gpt-oss-120b" in [v["modelo"] for v in m.llm().vagas()]
    assert len(m.llm().vagas()) == 2


# ---- modo texto e modelo escolhido (usados pela porta HTTP) ----
class RespTexto(Resp):
    pass


def test_modo_texto_nao_forca_json_e_devolve_o_texto(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": "k"}, modelos={"n": ["gpt-oss-120b"]})
    corpos = []

    def post(url, json=None, timeout=None, headers=None):
        corpos.append(json)
        return Resp(200, {"choices": [{"message": {"content": "olá, mundo"}}], "usage": {"total_tokens": 7}})
    m.post = post
    r = m.llm().chat_json("seja breve", "oi", json_mode=False)
    assert r.dados == {"texto": "olá, mundo"}
    assert "response_format" not in corpos[0] and "JSON" not in corpos[0]["messages"][0]["content"]


def test_modo_json_continua_igual(tmp_path):
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": "k"}, modelos={"n": ["gpt-oss-120b"]})
    corpos = []
    post0 = m.post
    m.post = lambda url, json=None, timeout=None, headers=None: (corpos.append(json), post0(url, json=json, headers=headers))[1]
    assert m.llm().chat_json("s", "u").dados == {"ok": True}
    assert corpos[0]["response_format"] == {"type": "json_object"}


def test_modelo_pedido_restringe_as_vagas(tmp_path):
    cat = {"a": prov("a"), "b": prov("b")}
    m = Mundo(tmp_path, cat, {"A_API_KEY": "a", "B_API_KEY": "b"}, modelos={"a": ["gpt-oss-120b"], "b": ["gpt-oss-120b", "fraquinho"]})
    m.llm().chat_json("s", "u", modelo="b:fraquinho")
    assert m.chamadas[-1][:2] == ("b", "fraquinho")
    m.llm().chat_json("s", "u", modelo="gpt-oss-120b")
    assert m.hosts()[-1] == "a"


def test_modelo_que_nao_existe_levanta_ModeloDesconhecido(tmp_path):
    from cortes.servicos.llm import ModeloDesconhecido
    m = Mundo(tmp_path, {"n": prov("n")}, {"N_API_KEY": "k"}, modelos={"n": ["gpt-oss-120b"]})
    with pytest.raises(ModeloDesconhecido):
        m.llm().chat_json("s", "u", modelo="nao-existe")
