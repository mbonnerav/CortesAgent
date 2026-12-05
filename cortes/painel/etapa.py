"""Descobre em que etapa da linha de produção o agente está, lendo o fim do log.

A linha de produção (docs/superpowers/specs/2026-12-01-reestruturacao-design.md §3):
descobrir → fonte → baixar → transcrever → escolher → revisar → renderizar → fila → publicar → medir → aprender
Quando a fase 4 separar as etapas em módulos, cada uma vai registrar o próprio início/fim e este
arquivo deixa de depender de texto de log.
"""
import datetime as dt
import re

ETAPAS = [
    {"id": "descobrir", "nome": "Descobrir tema"},
    {"id": "fonte", "nome": "Achar vídeo"},
    {"id": "baixar", "nome": "Baixar"},
    {"id": "transcrever", "nome": "Transcrever"},
    {"id": "escolher", "nome": "IA escolhe"},
    {"id": "revisar", "nome": "Revisar"},
    {"id": "renderizar", "nome": "Renderizar"},
    {"id": "fila", "nome": "Fila"},
    {"id": "publicar", "nome": "Postar"},
    {"id": "medir", "nome": "Medir views"},
    {"id": "aprender", "nome": "Aprender"},
]
EXTRAS = {"serie": "Fazendo próxima parte", "esperando_ia": "Esperando IA forte", "aguardando": "Aguardando ciclo",
          "desconhecida": "Sem informação"}

# (regex, etapa) — a primeira que casa vale. Ordem importa.
REGRAS = [
    (r"IAs fortes esgotadas", "esperando_ia"),
    (r"\[serie\]", "serie"),
    (r"📤 Postado|Postando no TikTok|\[postar\]", "publicar"),
    (r"✅ Aprovado e pronto|PARTE \d+ pronta", "fila"),
    (r"\[render\]", "renderizar"),
    (r"✂️ Revisor ajustou", "renderizar"),
    (r"Revisor reprovou|⏱️ Duração|Revisor", "revisar"),
    (r"🧠 IA:|IA escolhendo", "escolher"),
    (r"Transcrevendo|Whisper local|\[faster_whisper\]", "transcrever"),
    (r"Download|[Bb]aixando|baixar", "baixar"),
    (r"Fonte:|Nenhuma fonte boa|Sem vídeos novos|Pulando http|pausado por", "fonte"),
    (r"Tema forte|Abandonando tema|subtemas", "aprender"),
    (r"views|Métricas|métricas", "medir"),
    (r"Explorando tema|Insistindo no tema|Tendências", "descobrir"),
]
RUIDO = re.compile(r"\[(httpx|upload|tiktok_uploader[\w.]*)\]|HTTP Request|no limite — trocando|fora do ar|Rodízio de IAs")
LINHA = re.compile(r"^(\d+)/(\d+) (\d+):(\d+) \[([\w.]+)\] (.*)$")
OCIOSO_APOS = {"publicar", "fila", "aprender", "medir"}  # etapas que terminam um ciclo
OCIOSO_MIN = 5


def _ts(d, mo, h, mi):
    agora = dt.datetime.now()
    t = dt.datetime(agora.year, mo, d, h, mi)
    if t > agora + dt.timedelta(days=1):
        t = t.replace(year=agora.year - 1)
    return t.timestamp()


def etapa_atual(linhas, agora_ts):
    for l in reversed(linhas):
        m = LINHA.match(re.sub(r"\x1b\[[0-9;]*m", "", l))
        if not m or RUIDO.search(l):
            continue
        d, mo, h, mi, _mod, msg = m.groups()
        for rx, etapa in REGRAS:
            if re.search(rx, l):
                desde = _ts(int(d), int(mo), int(h), int(mi))
                if agora_ts and etapa in OCIOSO_APOS and agora_ts - desde > OCIOSO_MIN * 60:
                    etapa = "aguardando"
                return {"etapa": etapa, "nome": nome(etapa), "detalhe": msg.strip(), "desde": desde}
    return {"etapa": "desconhecida", "nome": nome("desconhecida"), "detalhe": "", "desde": None}


def nome(etapa):
    return next((e["nome"] for e in ETAPAS if e["id"] == etapa), EXTRAS.get(etapa, etapa))
