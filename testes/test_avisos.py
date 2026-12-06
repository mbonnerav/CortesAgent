"""Avisos no celular: não repete, não vaza, não quebra o agente quando a rede cai."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.db import DB  # noqa: E402
from cortes.servicos.avisos import Avisador, avisar_alertas, enviar, enviar_todos, enviar_whatsapp  # noqa: E402


class R:
    def __init__(self, s=200):
        self.status_code = s


class Post:
    def __init__(self, status=200, erro=None):
        self.chamadas, self.status, self.erro = [], status, erro

    def __call__(self, url, json=None, timeout=None):
        if self.erro:
            raise self.erro
        self.chamadas.append(json)
        return R(self.status)


def test_envia_json_com_acentos_e_topico():
    p = Post()
    assert enviar("t-secreto", "Falhou", "Postagem não confirmada", post=p)
    assert p.chamadas[0]["topic"] == "t-secreto" and p.chamadas[0]["message"] == "Postagem não confirmada"


def test_sem_topico_nao_envia_nada():
    p = Post()
    assert enviar("", "a", "b", post=p) is False and p.chamadas == []


def test_rede_fora_nao_levanta():
    assert enviar("t", "a", "b", post=Post(erro=ConnectionError("x"))) is False
    assert enviar("t", "a", "b", post=Post(status=500)) is False


def test_mesmo_aviso_so_depois_do_cooldown(tmp_path):
    db, p, t = DB(tmp_path / "a.db"), Post(), [1000.0]
    av = Avisador(db, "t", post=p, agora=lambda: t[0], cooldown_h=6)
    assert av.avisar("k", "A", "b") and not av.avisar("k", "A", "b")
    t[0] += 7 * 3600
    assert av.avisar("k", "A", "b") and len(p.chamadas) == 2


def test_falha_de_envio_nao_marca_como_enviado(tmp_path):
    db = DB(tmp_path / "a.db")
    assert not Avisador(db, "t", post=Post(status=500)).avisar("k", "A", "b")
    p = Post()
    assert Avisador(db, "t", post=p).avisar("k", "A", "b") and len(p.chamadas) == 1


def test_so_erros_e_nunca_agente_parado(tmp_path):
    db, p = DB(tmp_path / "a.db"), Post()
    al = [{"nivel": "erro", "titulo": "Agente", "texto": "Parado"},
          {"nivel": "erro", "titulo": "Postagem falhou", "texto": "1 corte"},
          {"nivel": "aviso", "titulo": "Estoque", "texto": "baixo"}]
    assert avisar_alertas(Avisador(db, "t", post=p), al) == 1
    assert "Postagem falhou" in p.chamadas[0]["title"]


def test_sem_topico_avisador_desligado(tmp_path):
    av = Avisador(DB(tmp_path / "a.db"), "")
    assert not av.ligado and av.avisar("k", "a", "b") is False


class Get:
    def __init__(self, status=200, erro=None):
        self.chamadas, self.status, self.erro = [], status, erro

    def __call__(self, url, params=None, timeout=None):
        if self.erro:
            raise self.erro
        self.chamadas.append(params)
        return R(self.status)


def test_whatsapp_envia_numero_chave_e_texto():
    g = Get()
    assert enviar_whatsapp("+5511999998888", "123456", "Falhou", "Postagem não confirmada", get=g)
    assert g.chamadas[0]["phone"] == "+5511999998888" and g.chamadas[0]["apikey"] == "123456"
    assert "Postagem não confirmada" in g.chamadas[0]["text"]


def test_whatsapp_sem_dados_ou_rede_fora_nao_levanta():
    g = Get()
    assert enviar_whatsapp("", "k", "a", "b", get=g) is False and enviar_whatsapp("+55", "", "a", "b", get=g) is False
    assert g.chamadas == []
    assert enviar_whatsapp("+55", "k", "a", "b", get=Get(erro=ConnectionError("chave=k"))) is False
    assert enviar_whatsapp("+55", "k", "a", "b", get=Get(status=500)) is False


def test_avisador_so_com_whatsapp_fica_ligado_e_respeita_cooldown(tmp_path):
    g, t = Get(), [1000.0]
    av = Avisador(DB(tmp_path / "a.db"), "", whatsapp=("+55", "k"), get=g, agora=lambda: t[0])
    assert av.ligado and av.avisar("k", "A", "b") and not av.avisar("k", "A", "b") and len(g.chamadas) == 1


def test_um_canal_falhar_nao_perde_o_aviso(tmp_path):
    g = Get()
    av = Avisador(DB(tmp_path / "a.db"), "t", post=Post(status=500), whatsapp=("+55", "k"), get=g)
    assert av.avisar("k", "A", "b") and len(g.chamadas) == 1


def test_enviar_todos_usa_os_canais_do_env():
    p, g = Post(), Get()
    assert enviar_todos({"NTFY_TOPIC": "t", "WHATSAPP_NUMERO": "+55", "WHATSAPP_APIKEY": "k"}, "A", "b", post=p, get=g)
    assert len(p.chamadas) == 1 and len(g.chamadas) == 1
    assert enviar_todos({}, "A", "b", post=p, get=g) is False


def test_vigia(tmp_path, monkeypatch):
    import os, vigia
    (tmp_path / "logs").mkdir(); (tmp_path / "tmp").mkdir()
    log = tmp_path / "logs" / "agente.log"; log.write_text("x")
    (tmp_path / ".env").write_text("NTFY_TOPIC=abc\n", encoding="utf-8")
    monkeypatch.setattr(vigia, "base", tmp_path)
    enviados = []
    f = lambda env, ti, tx, p=4, **k: enviados.append(ti) or True
    agora = os.path.getmtime(log)
    assert vigia.main(lambda: agora + 60, f) == "ok"
    assert vigia.main(lambda: agora + 3600, f) == "avisou"
    assert vigia.main(lambda: agora + 3700, f) == "parado" and len(enviados) == 1   # não repete
    log.write_text("y"); novo = os.path.getmtime(log)
    assert vigia.main(lambda: novo + 10, f) == "voltou" and enviados[-1] == "Agente de cortes voltou"
