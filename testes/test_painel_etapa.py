import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.painel.etapa import ETAPAS, etapa_atual  # noqa: E402

AGORA_STR = "01/12 17:45"


def L(hora, mod, msg):
    return f"01/12 {hora} [{mod}] {msg}"


@pytest.mark.parametrize("linha,esperada", [
    (L("17:39", "temas", "Explorando tema: GTA 6 segredos de mapa revelados"), "descobrir"),
    (L("17:40", "agente", "Fonte: I tested TIME TRAVEL in GTA 6 (ALEXVERSO, 90214 views)"), "fonte"),
    (L("17:36", "agente", "Nenhuma fonte boa para 'GTA 6 segredos easter eggs' (6 não é em português)"), "fonte"),
    (L("17:40", "agente", "Transcrevendo (23 min)..."), "transcrever"),
    (L("17:43", "ia", "Whisper local: 1200s de áudio em 214s (3413 palavras)"), "transcrever"),
    (L("17:44", "agente", "IA escolhendo os melhores momentos..."), "escolher"),
    (L("17:44", "agente", "🧠 IA: 1164.4–1225.2s nota 9.4 — ENTREI EM OUTRO MUNDO NO GTA 6"), "escolher"),
    (L("17:44", "agente", "⏱️ Duração: 1164.4–1225.2s (IA) → 1139.0–1244.5s (87s no vídeo final)"), "revisar"),
    (L("17:44", "agente", "✂️ Revisor ajustou o corte: 1139.0–1244.5s → 1139.0–1261.8s"), "renderizar"),
    (L("17:56", "render", "Layout usado: ZOOM + teaser (100s)"), "renderizar"),
    (L("17:56", "agente", "✅ Aprovado e pronto: x.mp4 — ACHO PORTAL SECRETO NO GTA 6 (PARTE 1)"), "fila"),
    (L("17:27", "agente", "Postando no TikTok: SAVE IMPOSSÍVEL NO GTA 6 (PARTE 1) (81s)"), "publicar"),
    (L("17:29", "agente", "📤 Postado!"), "publicar"),
    (L("17:25", "serie", "🔥 'A ESCOLHA' (parte 2) — 461 views (>= 250): gerando a PARTE 3"), "serie"),
    (L("21:50", "temas", "Tema forte 'GTA 6 lendas urbanas' -> novos subtemas: [...]"), "aprender"),
    (L("18:20", "agente", "⏳ IAs fortes esgotadas até 19:12 — produção espera (a fila continua postando)"), "esperando_ia"),
])
def test_classifica_linhas_reais(linha, esperada):
    assert etapa_atual([linha], agora_ts=None)["etapa"] == esperada


def test_ignora_ruido_e_usa_ultima_relevante():
    ls = [L("17:44", "agente", "IA escolhendo os melhores momentos..."),
          L("17:44", "httpx", "HTTP Request: POST https://api.groq.com 200 OK"),
          L("17:44", "ia", "IA groq:openai/gpt-oss-120b no limite — trocando de modelo")]
    e = etapa_atual(ls, agora_ts=None)
    assert e["etapa"] == "escolher" and "IA escolhendo" in e["detalhe"]


def test_sem_linhas():
    assert etapa_atual([], agora_ts=None)["etapa"] == "desconhecida"


def test_ocioso_depois_de_postar():
    ls = [L("17:29", "agente", "📤 Postado!")]
    import datetime as dt
    agora = dt.datetime(dt.date.today().year, 12, 1, 17, 50).timestamp()
    assert etapa_atual(ls, agora_ts=agora)["etapa"] == "aguardando"


def test_etapas_tem_nome_e_ordem():
    chaves = [e["id"] for e in ETAPAS]
    assert chaves[:4] == ["descobrir", "fonte", "baixar", "transcrever"]
    assert all(e["nome"] for e in ETAPAS)
