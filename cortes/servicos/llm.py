"""Serviço de IA de texto: a ÚNICA porta do agente para os modelos (Groq, Cerebras, Gemini, OpenRouter...).

Cada (provedor, modelo) é uma "vaga" do rodízio. A tarefa diz o NÍVEL que precisa:
  - "forte":    só modelos da lista ia.modelos_fortes (escolher e revisar cortes)
  - "qualquer": fortes primeiro, depois os outros (subtemas, curadoria de tendências)
Se não há vaga do nível pedido livre em até ia.espera_max_s, levanta IAEsgotada — quem chamou decide
esperar. Nunca cai para um modelo fraco numa tarefa forte.

Pausas e uso diário ficam no banco (CotaDB) e sobrevivem a reinícios.
Regras completas: docs/etapas/servico-llm.md · Decisão: docs/decisoes/ADR-003.
"""
import json
import logging
import os
import re
import time
from dataclasses import dataclass

import requests

from cortes.servicos.cota import pausa_apos_limite, pausa_preventiva
from cortes.servicos.descoberta import ModelosDB, descobrir
from cortes.servicos.limites import Limites, estimar_tokens, nunca_cabe
from cortes.servicos.roteador import Desempenho, cabe, ordenar

log = logging.getLogger("ia")

FORTES_PADRAO = ["gpt-oss-120b", r"gemini-[\d.]+-flash$", r"llama-3\.3-70b", r"qwen3.*235b", "deepseek",
                 r"kimi-k3", r"mistral-large", r"nemotron-3-ultra", r"nemotron-3\.5-super"]
PAUSA_CONEXAO_LOCAL = 600
PAUSA_CONEXAO = 30
PAUSA_CHAVE = 86400
PAUSA_MODELO = 86400
PAUSA_400 = 3600
PAUSA_JSON = 20
MAX_400 = 3


class IAEsgotada(RuntimeError):
    def __init__(self, livre_em, nivel="forte"):
        self.livre_em = livre_em
        hora = time.strftime("%H:%M", time.localtime(livre_em))
        super().__init__(f"IAs de nível '{nivel}' esgotadas até {hora}")


class ModeloDesconhecido(ValueError):
    """O modelo pedido não está em nenhuma vaga do rodízio."""


class PedidoGrande(RuntimeError):
    """Nenhum modelo do nível pedido tem janela de contexto para este pedido."""


TTL_VAGAS = 600          # de quanto em quanto tempo as vagas são remontadas (chave nova entra sem reiniciar)
MAX_CHAVES_EXTRAS = 9


@dataclass
class Resposta:
    dados: dict
    modelo: str


class LLM:
    def __init__(self, cfg, cota, post=requests.post, get=requests.get, agora=time.time, dormir=time.sleep,
                 catalogo=None, env=None, limites=None, desempenho=None, modelos_db=None):
        self.cfg = cfg
        self.ia_cfg = cfg.get("ia") or {}
        self.cota = cota
        self.post, self.get, self.agora, self.dormir = post, get, agora, dormir
        self.fortes = [re.compile(p, re.I) for p in (self.ia_cfg.get("modelos_fortes") or FORTES_PADRAO)]
        self.espera_max = float(self.ia_cfg.get("espera_max_s", 120))
        self.reserva = int(self.ia_cfg.get("reserva_tokens", 3000))
        self._vagas = None
        self._vagas_em = 0.0
        self.catalogo = catalogo or {}
        self._env = env
        self.limites = limites or Limites(cota.db, agora=agora)
        self.desempenho = desempenho or Desempenho(cota.db, agora=agora)
        self.modelos_db = modelos_db or ModelosDB(cota.db, agora=agora)

    # ------------------------------------------------------------------ vagas
    def _ambiente(self) -> dict:
        e = self._env() if callable(self._env) else (self._env if self._env is not None else dict(os.environ))
        return {k: str(v).strip().strip('"').strip("'").strip() for k, v in (e or {}).items()}

    def _modelos_do_catalogo(self, cat, chave, nome):
        """Modelos de uma chave: cache do dia, senão pergunta ao provedor."""
        modelos = self.modelos_db.ler(nome)
        if modelos is None:
            modelos = descobrir(cat, chave, get=self.get or requests.get)
            if modelos:
                self.modelos_db.salvar(nome, modelos)
        return modelos

    def _forte(self, modelo):
        return any(r.search(modelo) for r in self.fortes)

    def vagas(self):
        if self._vagas is not None and self.agora() - self._vagas_em < TTL_VAGAS:
            return self._vagas
        env = self._ambiente()
        out, chaves_usadas = [], set()

        def juntar(nome, url, chave, modelos, cat, limites, explicito):
            """modelos: lista de (id, contexto). Descobertos (não explícitos) são cortados em max_modelos."""
            if "openrouter" in url:
                modelos = [(m, c) for m, c in modelos if m.endswith(":free")]  # nunca gera cobrança
            if not explicito:
                modelos = sorted(modelos, key=lambda mc: not self._forte(mc[0]))[:(cat.max_modelos if cat else 4)]
            for mdl, ctx in modelos:
                out.append({"prov": nome, "url": url.rstrip("/"), "chave": chave, "modelo": mdl,
                            "forte": self._forte(mdl), "contexto": ctx, "limites": dict(limites or {}),
                            "prioridade": len({v["prov"] for v in out})})
            chaves_usadas.add((url.rstrip("/"), chave))

        def gemeo(nome):
            return self.catalogo.get(nome) or self.catalogo.get(re.sub(r"\d+$", "", nome))

        nomes_config = set()
        for p in self.ia_cfg.get("provedores") or []:                    # 1) config.yaml (manda; comportamento de sempre)
            nomes_config.add(p["nome"])
            cat = gemeo(p["nome"])
            chave = (p.get("chave") or "").strip()
            if not chave and p["nome"] == "groq":
                chave = (self.cfg.get("groq_api_key") or "").strip()
            if not chave or "COLE" in chave:
                continue
            ctx = p.get("contexto") or (cat.contexto_padrao if cat else None)
            if p.get("modelos"):
                modelos, explicito = [(m, ctx) for m in p["modelos"]], True
            elif cat:
                modelos, explicito = [(m.id, m.contexto) for m in self._modelos_do_catalogo(cat, chave, p["nome"])], False
            else:
                modelos, explicito = [(m, ctx) for m in self._descobrir_modelos(p["url"], chave)], False
            juntar(p["nome"], p["url"], chave, modelos, cat, p.get("limites") or (cat.limites if cat else {}), explicito)

        for cat in self.catalogo.values():                               # 2) catálogo: chaves do ambiente
            chaves = [(cat.nome, env.get(cat.env, ""))] if cat.nome not in nomes_config else []
            chaves += [(f"{cat.nome}#{n}", env.get(f"{cat.env}_{n}", "")) for n in range(2, MAX_CHAVES_EXTRAS + 1)]
            for nome, chave in chaves:
                if not chave or (cat.url, chave) in chaves_usadas:
                    continue
                modelos = [(m.id, m.contexto) for m in self._modelos_do_catalogo(cat, chave, nome)]
                juntar(nome, cat.url, chave, modelos, cat, cat.limites, False)

        ordem = {n: i for i, n in enumerate(self.ia_cfg.get("prioridade") or [])}
        if ordem:
            out.sort(key=lambda v: ordem.get(v["prov"].split("#")[0], len(ordem)))
            ranks = {}
            for v in out:
                v["prioridade"] = ranks.setdefault(v["prov"], len(ranks))
        log.info("Rodízio de IAs: %s", ", ".join(f"{v['prov']}:{v['modelo']}{'*' if v['forte'] else ''}"
                                                 for v in out))
        self._vagas, self._vagas_em = out, self.agora()
        return out

    def _descobrir_modelos(self, url, chave):
        if self.get is None:
            return []
        try:
            r = self.get(url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {chave}"}, timeout=20)
            ids = [m.get("id", "") for m in r.json().get("data", [])]
        except Exception:
            return []
        bons = re.compile(r"gpt-oss-120b|gemini-[\d.]+-flash$|llama-3\.3-70b|qwen.*(235|32|27)b|"
                          r"deepseek.*(v3|chat)|:free$", re.I)
        ruins = re.compile(r"vision|embed|guard|tts|whisper|audio|image|lite|preview-tts", re.I)
        if "openrouter" in url:  # no OpenRouter, nunca modelo pago (só os ":free")
            ids = [i for i in ids if i.endswith(":free")]
        return [i for i in ids if bons.search(i) and not ruins.search(i)][:4]

    @staticmethod
    def _id(v):
        return f"{v['prov']}:{v['modelo']}"

    def _elegiveis(self, nivel):
        vs = self.vagas()
        if nivel == "forte":
            return [v for v in vs if v["forte"]]
        return [v for v in vs if v["forte"]] + [v for v in vs if not v["forte"]]

    def _pausar_provedor(self, prov, ate, motivo):
        for v in self.vagas():
            if v["prov"] == prov:
                self.cota.pausar(self._id(v), ate, motivo)

    def livre_em(self, nivel="forte") -> float:
        """Instante em que a primeira vaga do nível fica livre (<= agora: já está livre)."""
        vs = self._elegiveis(nivel)
        if not vs:
            return self.agora() + PAUSA_CHAVE
        return min(self.cota.pausa_ate(self._id(v)) for v in vs)

    # ------------------------------------------------------------------ chamada
    def chat_json(self, sistema, usuario, temp=0.4, nivel="forte", modelo=None, json_mode=True) -> Resposta:
        """json_mode=False devolve Resposta({"texto": ...}) em vez de um JSON; `modelo` ("prov:modelo" ou só o id)
        fixa a escolha entre as vagas do rodízio."""
        elegiveis = self._elegiveis(nivel)
        if modelo:
            elegiveis = [v for v in self._elegiveis("qualquer") if modelo in (v["modelo"], self._id(v))]
            if not elegiveis:
                raise ModeloDesconhecido(f"modelo '{modelo}' não está no rodízio")
        if not elegiveis:
            raise IAEsgotada(self.agora() + PAUSA_CHAVE, nivel)
        tokens = estimar_tokens(sistema, usuario)
        elegiveis = [v for v in elegiveis if cabe(v, tokens)]
        if not elegiveis:
            raise PedidoGrande(f"pedido de ~{tokens} tokens não cabe na janela de nenhum modelo de nível '{nivel}'")
        elegiveis = ordenar(elegiveis, self.desempenho)
        tentadas = set()  # nesta chamada, vaga que falhou não é repetida
        while True:
            agora = self.agora()
            pendentes = [v for v in elegiveis if self._id(v) not in tentadas]
            if not pendentes:
                raise IAEsgotada(agora + PAUSA_CONEXAO, nivel)
            livres = [v for v in pendentes if self.cota.pausa_ate(self._id(v)) <= agora
                      and self.limites.tem_folga(self._id(v), v["limites"], tokens)]
            if not livres:
                livre_em = min(max(self.cota.pausa_ate(self._id(v)),
                                   self.limites.espera_ate(self._id(v), v["limites"], tokens)) for v in pendentes)
                espera = livre_em - agora
                if espera > self.espera_max:
                    raise IAEsgotada(livre_em, nivel)
                log.info("IAs de nível '%s' no limite, aguardando %.0fs...", nivel, max(espera, 1))
                self.dormir(max(espera, 1))
                continue
            if nunca_cabe(livres[0]["limites"], tokens):
                log.info("Pedido de ~%d tokens passa do limite publicado de %s; o provedor pode recusar",
                         tokens, livres[0]["prov"])
            res = self._tentar(livres[0], sistema, usuario, temp, json_mode)
            if res is not None:
                return res
            tentadas.add(self._id(livres[0]))

    def _tentar(self, v, sistema, usuario, temp, json_mode=True):
        t0 = self.agora()
        r = self._tentar_http(v, sistema, usuario, temp, json_mode)
        self.desempenho.registrar(self._id(v), r is not None, int((self.agora() - t0) * 1000))
        return r

    def _tentar_http(self, v, sistema, usuario, temp, json_mode=True):
        vid = self._id(v)
        msgs = [{"role": "user", "content": usuario}]
        if json_mode:
            body = {"model": v["modelo"], "temperature": temp,
                    "messages": [{"role": "system", "content": sistema + " Responda SOMENTE com JSON válido."}] + msgs,
                    "response_format": {"type": "json_object"}}
        else:
            body = {"model": v["modelo"], "temperature": temp,
                    "messages": ([{"role": "system", "content": sistema}] if sistema else []) + msgs}
        if "gpt-oss" in v["modelo"] and v["prov"].startswith("groq"):
            body["reasoning_effort"] = "low"
        hdr = {"Authorization": f"Bearer {v['chave']}"}
        url = v["url"] + "/chat/completions"
        agora = self.agora()
        try:
            r = self.post(url, json=body, timeout=180, headers=hdr)
            if r.status_code == 400 and "response_format" in (r.text or ""):
                body = {k: x for k, x in body.items() if k != "response_format"}
                r = self.post(url, json=body, timeout=180, headers=hdr)
        except Exception as e:
            local = "127.0.0.1" in v["url"] or "localhost" in v["url"]
            espera = PAUSA_CONEXAO_LOCAL if local else PAUSA_CONEXAO
            self._pausar_provedor(v["prov"], agora + espera, "fora do ar")
            log.info("IA %s fora do ar (%s) — pulando por %d min", v["prov"], str(e)[:60], max(1, espera // 60))
            return None
        st = r.status_code
        if st == 429 or st >= 500:
            self.cota.pausar(vid, pausa_apos_limite(r.headers, agora), "limite")
            log.info("IA %s no limite — trocando de modelo", vid)
            return None
        if st == 402:  # pagamento exigido / sem crédito: nunca insiste nesse provedor
            self._pausar_provedor(v["prov"], agora + PAUSA_CHAVE, "exige pagamento")
            log.info("IA %s pediu pagamento (402) — provedor pausado por 24h", v["prov"])
            return None
        if st in (401, 403):
            self._pausar_provedor(v["prov"], agora + PAUSA_CHAVE, "chave recusada")
            log.info("IA %s recusou a chave (%s) — provedor pausado por 24h", v["prov"], st)
            return None
        if st == 404:
            self.cota.pausar(vid, agora + PAUSA_MODELO, "modelo não existe")
            log.info("IA %s não existe (404) — pausada por 24h", vid)
            return None
        if st == 400:
            n = self.cota.registrar_400(vid)
            if n >= MAX_400:
                self.cota.pausar(vid, agora + PAUSA_400, "400 repetido")
                log.info("IA %s recusou %d pedidos seguidos — pausada por 1h", vid, n)
            return None
        if st != 200:
            self.cota.pausar(vid, agora + PAUSA_CONEXAO, f"http {st}")
            return None
        try:
            corpo = r.json()
            txt = corpo["choices"][0]["message"]["content"] or ""
            if json_mode:
                m = re.search(r"\{.*\}", txt, re.S)
                dados = json.loads(m.group(0) if m else txt)
            elif txt.strip():
                dados = {"texto": txt}
            else:
                raise ValueError("resposta vazia")
        except Exception:
            self.cota.pausar(vid, agora + PAUSA_JSON, "resposta sem JSON")
            return None
        usados = (corpo.get("usage") or {}).get("total_tokens") or estimar_tokens(sistema, usuario)
        self.cota.registrar_uso(vid, v["prov"], v["modelo"], (corpo.get("usage") or {}).get("total_tokens", 0))
        self.limites.registrar(vid, usados)
        prev = pausa_preventiva(r.headers, agora, self.reserva)
        if prev:
            self.cota.pausar(vid, prev, "cota quase no fim")
            log.info("IA %s com cota quase no fim — próxima chamada vai para outra", vid)
        return Resposta(dados, vid)


def estado_vagas(cfg, linhas, agora, hoje=None):
    """Resumo da tabela ia_cota para o painel: fortes primeiro, com 'livre' e 'volta_em'."""
    fortes = [re.compile(p, re.I) for p in ((cfg.get("ia") or {}).get("modelos_fortes") or FORTES_PADRAO)]
    out = []
    for r in linhas:
        pausa = float(r.get("pausa_ate") or 0)
        de_hoje = not hoje or not r.get("dia") or r["dia"] == hoje
        out.append({"vaga": r["vaga"], "forte": any(f.search(r.get("modelo") or "") for f in fortes),
                    "livre": pausa <= agora, "volta_em": pausa if pausa > agora else None,
                    "motivo": r.get("motivo") if pausa > agora else None,
                    "usos_dia": (r.get("usos_dia") or 0) if de_hoje else 0,
                    "tokens_dia": (r.get("tokens_dia") or 0) if de_hoje else 0})
    return sorted(out, key=lambda o: not o["forte"])
