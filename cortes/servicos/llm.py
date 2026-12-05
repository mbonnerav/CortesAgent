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
import re
import time
from dataclasses import dataclass

import requests

from cortes.servicos.cota import pausa_apos_limite, pausa_preventiva

log = logging.getLogger("ia")

FORTES_PADRAO = ["gpt-oss-120b", r"gemini-[\d.]+-flash$", r"llama-3\.3-70b", r"qwen3.*235b", "deepseek"]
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


@dataclass
class Resposta:
    dados: dict
    modelo: str


class LLM:
    def __init__(self, cfg, cota, post=requests.post, get=requests.get, agora=time.time, dormir=time.sleep):
        self.cfg = cfg
        self.ia_cfg = cfg.get("ia") or {}
        self.cota = cota
        self.post, self.get, self.agora, self.dormir = post, get, agora, dormir
        self.fortes = [re.compile(p, re.I) for p in (self.ia_cfg.get("modelos_fortes") or FORTES_PADRAO)]
        self.espera_max = float(self.ia_cfg.get("espera_max_s", 120))
        self.reserva = int(self.ia_cfg.get("reserva_tokens", 3000))
        self._vagas = None

    # ------------------------------------------------------------------ vagas
    def vagas(self):
        if self._vagas is not None:
            return self._vagas
        out = []
        for p in self.ia_cfg.get("provedores") or []:
            chave = (p.get("chave") or "").strip()
            if not chave and p["nome"] == "groq":
                chave = (self.cfg.get("groq_api_key") or "").strip()
            if not chave or "COLE" in chave:
                continue
            modelos = p.get("modelos") or self._descobrir_modelos(p["url"], chave)
            if "openrouter" in p["url"]:
                modelos = [x for x in modelos if x.endswith(":free")]  # nunca gera cobrança
            for mdl in modelos:
                out.append({"prov": p["nome"], "url": p["url"].rstrip("/"), "chave": chave, "modelo": mdl,
                            "forte": any(r.search(mdl) for r in self.fortes)})
        log.info("Rodízio de IAs: %s", ", ".join(f"{v['prov']}:{v['modelo']}{'*' if v['forte'] else ''}"
                                                 for v in out))
        self._vagas = out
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
    def chat_json(self, sistema, usuario, temp=0.4, nivel="forte") -> Resposta:
        elegiveis = self._elegiveis(nivel)
        if not elegiveis:
            raise IAEsgotada(self.agora() + PAUSA_CHAVE, nivel)
        tentadas = set()  # nesta chamada, vaga que falhou não é repetida
        while True:
            agora = self.agora()
            pendentes = [v for v in elegiveis if self._id(v) not in tentadas]
            if not pendentes:
                raise IAEsgotada(agora + PAUSA_CONEXAO, nivel)
            livres = [v for v in pendentes if self.cota.pausa_ate(self._id(v)) <= agora]
            if not livres:
                livre_em = min(self.cota.pausa_ate(self._id(v)) for v in pendentes)
                espera = livre_em - agora
                if espera > self.espera_max:
                    raise IAEsgotada(livre_em, nivel)
                log.info("IAs de nível '%s' no limite, aguardando %.0fs...", nivel, espera)
                self.dormir(espera)
                continue
            res = self._tentar(livres[0], sistema, usuario, temp)
            if res is not None:
                return res
            tentadas.add(self._id(livres[0]))

    def _tentar(self, v, sistema, usuario, temp):
        vid = self._id(v)
        body = {"model": v["modelo"], "temperature": temp,
                "messages": [{"role": "system", "content": sistema + " Responda SOMENTE com JSON válido."},
                             {"role": "user", "content": usuario}],
                "response_format": {"type": "json_object"}}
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
            m = re.search(r"\{.*\}", txt, re.S)
            dados = json.loads(m.group(0) if m else txt)
        except Exception:
            self.cota.pausar(vid, agora + PAUSA_JSON, "resposta sem JSON")
            return None
        self.cota.registrar_uso(vid, v["prov"], v["modelo"], (corpo.get("usage") or {}).get("total_tokens", 0))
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
