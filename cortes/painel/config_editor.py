"""Edita o config.yaml pelo painel sem perder os comentários.

Só os campos listados em CAMPOS podem ser mudados por aqui (segredos nunca: ficam no .env).
Cada campo tem tipo, limites e uma explicação curta que o painel mostra.
"""
import json
import re

import yaml


class ErroConfig(ValueError):
    pass


def _c(chave, rotulo, tipo, grupo, ajuda, mn=None, mx=None, opcoes=None, reinicio=False):
    return {"chave": chave, "rotulo": rotulo, "tipo": tipo, "grupo": grupo, "ajuda": ajuda,
            "min": mn, "max": mx, "opcoes": opcoes, "reinicio": reinicio}


CAMPOS = [
    _c("tiktok.postar_automatico", "Postar sozinho", "bool", "Postagem", "Desligado: só gera os cortes, não posta."),
    _c("tiktok.aprovacao_manual", "Aprovar antes de postar", "bool", "Postagem",
       "Ligado: nenhum corte vai ao ar sem você aprovar na Fila."),
    _c("tiktok.max_posts_por_dia", "Posts por dia", "int", "Postagem", "Mais que 3–4 aumenta o risco de bloqueio.", 1, 10),
    _c("tiktok.intervalo_min_entre_posts_h", "Intervalo mínimo entre posts (h)", "float", "Postagem",
       "Espaçamento mínimo entre dois posts.", 0.5, 24),
    _c("tiktok.horario_inicio", "Postar a partir das (h)", "int", "Postagem", "Hora do primeiro post do dia.", 0, 23),
    _c("tiktok.horario_fim", "Postar até as (h)", "int", "Postagem", "Depois disso, só no dia seguinte.", 1, 24),
    _c("tiktok.hashtags_fixas", "Hashtags fixas", "str", "Postagem", "Vão em todo post, depois das da IA."),
    _c("agente.fila_minima", "Fila mínima", "int", "Produção", "Abaixo disso o agente produz cortes novos.", 1, 30),
    _c("agente.intervalo_ciclo_min", "Intervalo do ciclo (min)", "int", "Produção",
       "Com a fila cheia, de quanto em quanto tempo ele acorda.", 5, 240),
    _c("agente.cortes_por_video", "Cortes por vídeo-fonte", "int", "Produção", "Quantos momentos tirar de cada vídeo.", 1, 5),
    _c("agente.nota_minima", "Nota mínima da IA", "float", "Produção", "Corte com nota abaixo disso é descartado.", 0, 10),
    _c("agente.min_views_dia", "Views/dia mínimas da fonte", "int", "Produção",
       "Só corta vídeo do YouTube que está bombando.", 0, 10_000_000),
    _c("agente.recencia", "Idade máxima da fonte", "opcao", "Produção", "Vídeos mais antigos são ignorados.",
       opcoes=["semana", "mes", "ano"]),
    _c("agente.chance_explorar", "Chance de testar tema novo", "float", "Aprendizado",
       "0,25 = 1 em cada 4 ciclos experimenta um tema ainda não medido.", 0, 1),
    _c("agente.posts_para_julgar_tema", "Posts para julgar um tema", "int", "Aprendizado",
       "Quantos posts medidos antes de insistir ou abandonar.", 1, 20),
    _c("duracao.MIN_SEC", "Duração mínima (s)", "int", "Vídeo", "Abaixo disso o corte nunca é postado.", 10, 180),
    _c("duracao.ALVO_MIN", "Duração ideal — de (s)", "int", "Vídeo", "Corte curto junta frases vizinhas até aqui.", 10, 300),
    _c("duracao.ALVO_MAX", "Duração ideal — até (s)", "int", "Vídeo", "Passa disso só com nota alta.", 10, 300),
    _c("duracao.MAX_SEC", "Duração máxima (s)", "int", "Vídeo", "Teto absoluto.", 30, 600),
    _c("duracao.NOTA_PARA_LONGO", "Nota para passar do ideal", "float", "Vídeo", "Nota da IA para ir além do ideal.", 0, 10),
    _c("video.cortar_silencios", "Cortar silêncios", "bool", "Vídeo", "Remove pausas (ritmo de TikTok)."),
    _c("video.teaser", "Teaser no começo", "bool", "Vídeo", "Gancho no meio? Os 2–3 s mais fortes vão para o início."),
    _c("serie.CURTIDAS_PARTE2", "Curtidas para a próxima parte", "int", "Séries",
       "Meta escrita na legenda (\"Bateu 10 curtidas, sai a PARTE 2\"). Bateu, o agente faz a próxima.", 1, 100_000),
    _c("serie.VIEWS_PARTE2", "Views para a próxima parte", "int", "Séries",
       "Também libera a próxima parte, mesmo sem bater as curtidas.", 10, 1_000_000),
    _c("serie.MAX_PARTES", "Máximo de partes", "int", "Séries", "Até quantas partes uma série vai.", 1, 5),
    _c("ia.espera_max_s", "Espera máxima por IA forte (s)", "int", "IA",
       "Se a IA forte só libera depois disso, a produção pausa até o próximo ciclo.", 0, 3600, reinicio=True),
    _c("ia.reserva_tokens", "Reserva de tokens", "int", "IA", "Troca de IA antes de zerar a cota.", 0, 100_000,
       reinicio=True),
]
POR_CHAVE = {c["chave"]: c for c in CAMPOS}


def valores(cfg):
    out = {}
    for c in CAMPOS:
        sec, k = c["chave"].split(".")
        out[c["chave"]] = (cfg.get(sec) or {}).get(k)
    return out


def _yaml_valor(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return json.dumps(str(v), ensure_ascii=False)


def definir(texto, chave, valor):
    """Troca o valor de 'secao.chave' (2 níveis) no texto YAML, mantendo comentário e alinhamento."""
    sec, k = chave.split(".")
    linhas = texto.split("\n")
    dentro = False
    for i, l in enumerate(linhas):
        if re.match(rf"^{re.escape(sec)}:\s*(#.*)?$", l):
            dentro = True
            continue
        if dentro and re.match(r"^\S", l):
            break
        m = re.match(rf"^(\s+{re.escape(k)}:)(\s*)(.*?)(\s+#.*)?$", l) if dentro else None
        if m:
            novo = f"{m.group(1)} {_yaml_valor(valor)}"
            if m.group(4):  # comentário volta para a mesma coluna
                col = l.index(m.group(4).lstrip(), len(m.group(1)))
                novo = novo.ljust(col - 1) + " " + m.group(4).lstrip()
            linhas[i] = novo
            return "\n".join(linhas)
    raise ErroConfig(f"'{chave}' não encontrado no config.yaml")


def _converter(c, v):
    r = c["rotulo"]
    try:
        if c["tipo"] == "bool":
            if isinstance(v, str):
                v = v.strip().lower() in ("1", "true", "sim", "on")
            return bool(v)
        if c["tipo"] == "int":
            v = int(float(str(v).replace(",", ".")))
        elif c["tipo"] == "float":
            v = float(str(v).replace(",", "."))
        elif c["tipo"] == "opcao":
            if v not in c["opcoes"]:
                raise ErroConfig(f"{r}: escolha entre {', '.join(c['opcoes'])}")
            return v
        else:
            return str(v)
    except (TypeError, ValueError):
        raise ErroConfig(f"{r}: valor inválido ({v!r})")
    if c["min"] is not None and v < c["min"] or c["max"] is not None and v > c["max"]:
        raise ErroConfig(f"{r}: precisa estar entre {c['min']} e {c['max']}")
    return v


def aplicar(texto, mudancas: dict) -> str:
    """Valida as mudanças (tipos, limites e regras entre campos) e devolve o novo texto do config."""
    novos = {}
    for chave, v in mudancas.items():
        if chave not in POR_CHAVE:
            raise ErroConfig(f"'{chave}' não pode ser mudado pelo painel")
        novos[chave] = _converter(POR_CHAVE[chave], v)
    final = valores(yaml.safe_load(texto)) | novos
    if final["tiktok.horario_inicio"] >= final["tiktok.horario_fim"]:
        raise ErroConfig("O horário de início precisa ser antes do horário de fim")
    d = [final[f"duracao.{k}"] for k in ("MIN_SEC", "ALVO_MIN", "ALVO_MAX", "MAX_SEC")]
    if d != sorted(d):
        raise ErroConfig("Durações precisam seguir: mínima ≤ ideal de ≤ ideal até ≤ máxima")
    for chave, v in novos.items():
        texto = definir(texto, chave, v)
    if valores(yaml.safe_load(texto)) != final:
        raise ErroConfig("Falha ao gravar o config.yaml (nada foi alterado)")
    return texto
