"""Transcrição (Whisper local na CPU; Groq de reserva) e escolha dos melhores trechos (LLM via rodízio)."""
import json, logging, subprocess, time
from pathlib import Path
from groq import Groq, RateLimitError

log = logging.getLogger("ia")
JANELA_S = 12 * 60          # analisa o vídeo em blocos de 12 min
BLOCO_AUDIO_S = 20 * 60     # envia o áudio em pedaços de 20 min (limite 25MB)
_WHISPER = None             # modelo local carregado uma vez por processo


def _whisper_local(cfg):
    """faster-whisper (CTranslate2). GPU só NVIDIA; se a GPU pedida falhar, cai para CPU int8."""
    global _WHISPER
    if _WHISPER is None:
        from faster_whisper import WhisperModel
        w = cfg.get("whisper") or {}
        disp = w.get("dispositivo", "cpu")
        kw = dict(download_root=str(Path(cfg["_base"]) / "cache" / "whisper"), cpu_threads=int(w.get("threads", 4)))
        t = time.time()
        try:
            _WHISPER = WhisperModel(w.get("modelo", "small"), device=disp,
                                    compute_type="int8" if disp == "cpu" else "float16", **kw)
        except Exception as e:
            if disp == "cpu":
                raise
            log.info("Whisper na GPU falhou (%s) — usando a CPU", str(e)[:120])
            _WHISPER = WhisperModel(w.get("modelo", "small"), device="cpu", compute_type="int8", **kw)
        log.info("Whisper local '%s' carregado em %.0fs", w.get("modelo", "small"), time.time() - t)
    return _WHISPER


class IA:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cli = Groq(api_key=cfg["groq_api_key"])
        self.m_txt = cfg["ia"]["modelo_texto"]
        self.m_aud = cfg["ia"]["modelo_audio"]

    def _retry(self, fn, tent=8):
        audios = ["whisper-large-v3-turbo", "whisper-large-v3"]
        for i in range(tent):
            try:
                return fn()
            except RateLimitError:
                # alterna entre os 2 modelos de transcrição (cada um tem seu limite)
                if self.m_aud in audios:
                    self.m_aud = audios[(audios.index(self.m_aud) + 1) % 2]
                espera = 5 if i % 2 == 0 else 30 * (i // 2 + 1)
                log.info("Transcrição no limite, trocando para %s (aguarda %ss)", self.m_aud, espera)
                time.sleep(espera)
        return fn()

    def transcrever(self, ffmpeg, video, pasta, duracao, janelas=None):
        """janelas=[(ini,fim),...] transcreve só esses trechos (economiza a cota da Groq)."""
        pasta = Path(pasta)
        palavras = []
        if not janelas:
            janelas, t = [], 0.0
            while t < duracao:
                janelas.append((t, min(duracao, t + BLOCO_AUDIO_S)))
                t += BLOCO_AUDIO_S
        local = (self.cfg.get("whisper") or {}).get("local", False)
        for n, (ini, fim_j) in enumerate(janelas):
            if local:
                try:
                    palavras += self._transcrever_local(ffmpeg, video, pasta, n, ini, fim_j)
                    continue
                except Exception as e:
                    log.warning("Whisper local falhou (%s) — usando a Groq neste trecho", str(e)[:200])
            aud = pasta / f"audio_{n}.ogg"
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", str(ini), "-t", str(fim_j - ini),
                            "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus",
                            "-b:a", "24k", str(aud)], check=True)

            def chamar():
                with open(aud, "rb") as f:
                    return self.cli.audio.transcriptions.create(
                        file=(aud.name, f.read()), model=self.m_aud,
                        response_format="verbose_json", language=self.cfg["agente"]["idioma"],
                        timestamp_granularities=["word", "segment"])
            r = self._retry(chamar)
            d = r if isinstance(r, dict) else r.model_dump() if hasattr(r, "model_dump") else r.__dict__
            for w in d.get("words") or []:
                palavras.append({"w": w["word"].strip(), "s": w["start"] + ini, "e": w["end"] + ini})
            aud.unlink(missing_ok=True)
        (pasta / "transcricao.json").write_text(json.dumps(palavras, ensure_ascii=False), encoding="utf-8")
        return palavras

    def _transcrever_local(self, ffmpeg, video, pasta, n, ini, fim_j):
        import numpy as np
        # áudio cru 16 kHz direto do ffmpeg (o decodificador PyAV do faster-whisper quebra em versões novas do av)
        pcm = subprocess.run([ffmpeg, "-loglevel", "error", "-ss", str(ini), "-t", str(fim_j - ini),
                              "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
        t = time.time()
        segs, _ = _whisper_local(self.cfg).transcribe(
            np.frombuffer(pcm, np.float32), language=self.cfg["agente"]["idioma"], word_timestamps=True,
            vad_filter=True, beam_size=1, condition_on_previous_text=False)
        out = [{"w": w.word.strip(), "s": w.start + ini, "e": w.end + ini}
               for s in segs for w in (s.words or []) if w.word.strip()]
        log.info("Whisper local: %.0fs de áudio em %.0fs (%d palavras)", fim_j - ini, time.time() - t, len(out))
        return out

    # ---------------- escolha dos cortes ----------------
    # ------------------------------------------------------------ rodízio de IAs grátis
    def _pool(self):
        if getattr(self, "_pool_cache", None) is not None:
            return self._pool_cache
        provs = (self.cfg.get("ia") or {}).get("provedores") or []
        if not provs:
            provs = [{"nome": "groq", "url": "https://api.groq.com/openai/v1",
                      "modelos": [self.m_txt]}]
        pool = []
        for p in provs:
            chave = (p.get("chave") or "").strip() or (self.cfg["groq_api_key"] if p["nome"] == "groq" else "")
            if not chave or "COLE" in chave:
                continue
            modelos = p.get("modelos") or self._descobrir_modelos(p["url"], chave)
            for m in modelos:
                pool.append({"prov": p["nome"], "url": p["url"].rstrip("/"), "chave": chave, "modelo": m,
                             "pausa_ate": 0.0, "morto": False})
        log.info("Rodízio de IAs: %s", ", ".join(f"{x['prov']}:{x['modelo']}" for x in pool))
        self._pool_cache = pool
        return pool

    def _descobrir_modelos(self, url, chave):
        import requests, re as _re
        try:
            r = requests.get(url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {chave}"}, timeout=20)
            ids = [m.get("id", "") for m in r.json().get("data", [])]
        except Exception:
            return []
        bons = _re.compile(r"gpt-oss-120b|gemini-[\d.]+-flash$|llama-3\.3-70b|qwen.*(235|32|27)b|deepseek.*(v3|chat)|:free$", _re.I)
        ruins = _re.compile(r"vision|embed|guard|tts|whisper|audio|image|lite|preview-tts", _re.I)
        out = [i for i in ids if bons.search(i) and not ruins.search(i)]
        return out[:4]

    def _chat_json(self, sistema, usuario, temp=0.4):
        import requests, re as _re
        pool = self._pool()
        if not pool:
            raise RuntimeError("nenhuma IA configurada")
        fim = time.time() + 900
        while time.time() < fim:
            vivos = [x for x in pool if not x["morto"]]
            if not vivos:
                raise RuntimeError("todos os modelos falharam")
            prontos = [x for x in vivos if x["pausa_ate"] <= time.time()]
            if not prontos:
                espera = min(x["pausa_ate"] for x in vivos) - time.time()
                log.info("Todas as IAs no limite, aguardando %.0fs...", espera)
                time.sleep(max(2, min(espera, 120)))
                continue
            x = prontos[0]
            body = {"model": x["modelo"], "temperature": temp,
                    "messages": [{"role": "system", "content": sistema + " Responda SOMENTE com JSON válido."},
                                 {"role": "user", "content": usuario}],
                    "response_format": {"type": "json_object"}}
            if "gpt-oss" in x["modelo"] and x["prov"] == "groq":
                body["reasoning_effort"] = "low"
            try:
                r = requests.post(x["url"] + "/chat/completions", json=body, timeout=180,
                                  headers={"Authorization": f"Bearer {x['chave']}"})
                if r.status_code == 400 and "response_format" in r.text:
                    body.pop("response_format")
                    r = requests.post(x["url"] + "/chat/completions", json=body, timeout=180,
                                      headers={"Authorization": f"Bearer {x['chave']}"})
            except Exception as e:
                local = "127.0.0.1" in x["url"] or "localhost" in x["url"]
                espera = 600 if local else 30  # roteador local desligado: não fica tentando a cada bloco
                for y in pool:
                    if y["url"] == x["url"]:
                        y["pausa_ate"] = time.time() + espera
                log.info("IA %s fora do ar (%s) — pulando por %d min", x["prov"], str(e)[:60], espera // 60 or 1)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                ra = r.headers.get("retry-after")
                try:
                    ra = float(ra)
                except (TypeError, ValueError):
                    ra = 60
                x["pausa_ate"] = time.time() + min(max(ra, 10), 900)
                log.info("IA %s:%s no limite — trocando de modelo", x["prov"], x["modelo"])
                continue
            if r.status_code in (400, 401, 403, 404):
                x["morto"] = True
                log.info("IA %s:%s indisponível (%s) — removida do rodízio", x["prov"], x["modelo"], r.status_code)
                continue
            try:
                txt = r.json()["choices"][0]["message"]["content"] or ""
                m = _re.search(r"\{.*\}", txt, _re.S)
                res = json.loads(m.group(0) if m else txt)
                self.ultimo_modelo = f"{x['prov']}:{x['modelo']}"
                return res
            except Exception:
                x["pausa_ate"] = time.time() + 20
                continue
        raise RuntimeError("IAs ocupadas por tempo demais")

    # pesos da nota final (0-10) a partir das 4 notas que a IA devolve
    NOTAS = {"gancho": 0.3, "curiosidade": 0.3, "virada": 0.25, "final_suspense": 0.15}

    def escolher_cortes(self, palavras, titulo_video, tema, qtd, picos=None, inicio_fixo=None, parte=None):
        """Melhores trechos com nota 0-10 em gancho (3s), curiosidade/mistério, virada e final em suspense.
        inicio_fixo: continuação (Parte N) — o corte começa ali e a IA só escolhe onde terminar."""
        d = self.cfg.get("duracao") or {}
        amin, amax, mx = d.get("ALVO_MIN", 61), d.get("ALVO_MAX", 90), d.get("MAX_SEC", 180)
        if not palavras:
            return []
        # agrupa palavras em frases com timestamp
        frases, atual = [], []
        for w in palavras:
            atual.append(w)
            if w["w"].endswith((".", "?", "!")) or w["e"] - atual[0]["s"] > 12:
                frases.append((atual[0]["s"], atual[-1]["e"], " ".join(x["w"] for x in atual)))
                atual = []
        if atual:
            frases.append((atual[0]["s"], atual[-1]["e"], " ".join(x["w"] for x in atual)))

        sistema = (
            "Você é o editor-chefe de um canal BRASILEIRO de cortes no TikTok com milhões de views. "
            "Seu único objetivo é RETENÇÃO: a pessoa tem que parar de rolar o feed e ficar até o FIM. "
            "Você recebe a transcrição (com tempos em segundos) de um trecho de vídeo.\n"
            "O que funciona: revelação/segredo, mistério sem resposta, bug ou glitch absurdo, história com virada, "
            "reação exagerada, frase de impacto, fato chocante, humor que explode.\n"
            "O que NÃO funciona: explicação morna, introdução, propaganda/patrocínio, conversa sem clímax, política "
            "partidária, ataque a grupos, momento que depende de contexto que o espectador não tem.\n"
            "REGRAS DO CORTE:\n"
            "- Começa DIRETO na ação ou na frase mais forte. Nada de introdução, 'então', 'fala galera', 'tipo assim'.\n"
            f"- Duração ideal {amin} a {amax}s; até {mx}s só se o trecho segurar a atenção do começo ao fim. "
            "Se o momento forte for curto, devolva só ele: o sistema junta as frases vizinhas.\n"
            "- Se o gancho mais forte estiver no MEIO do corte, informe em \"teaser\" os 2-3 segundos mais fortes "
            "(inicio/fim): eles vão para o começo do vídeo. Se o corte já começa no gancho, teaser = null.\n"
            "- Se o assunto CONTINUA depois do corte (\"continua\": true), termine num momento de SUSPENSE (antes da "
            "revelação, pergunta no ar), nunca na conclusão: vai virar Parte 1 e a continuação vem na Parte 2.\n"
            "NOTAS 0-10 honestas (5 = mediano, 9-10 só se for viral; seja duro):\n"
            "- gancho: os primeiros 3 segundos fazem parar o dedo?\n"
            "- curiosidade: desperta curiosidade/mistério, vontade de saber o que vem?\n"
            "- virada: tem momento de virada, revelação ou reação forte?\n"
            "- final_suspense: o final deixa suspense / vontade de ver a continuação?\n"
            "TEXTO_TOPO (fica no topo nos 3 primeiros segundos): curto, até 8 palavras, em forma de PERGUNTA ou "
            "MISTÉRIO, ex.: 'Esse bug do GTA 6 ninguém explicou...', 'O que tem dentro dessa caverna?'.\n"
            "TÍTULO (fica no topo depois): 3 a 7 palavras, CAIXA ALTA, cria curiosidade sem entregar o final, "
            "estilo: 'ELE NÃO SABIA QUE ESTAVA SENDO GRAVADO', 'NINGUÉM ESPERAVA ESSA RESPOSTA'. "
            "Proibido título descritivo/genérico tipo 'MOMENTO ENGRAÇADO'.\n"
            'Responda SÓ JSON: {"cortes":[{"inicio":seg,"fim":seg,'
            '"notas":{"gancho":n,"curiosidade":n,"virada":n,"final_suspense":n},'
            '"teaser":{"inicio":seg,"fim":seg} ou null,"texto_topo":"...","titulo":"...",'
            '"legenda":"legenda do post, 1 frase + 1 pergunta pra gerar comentário","hashtags":"#a #b #c #d",'
            '"continua":true}]}')
        candidatos = []
        if inicio_fixo is not None:
            blocos = [([f for f in frases if f[1] > inicio_fixo - 3], None)]
            pedido = (f"Este é o trecho da PARTE {parte}: continuação de um corte já postado. O corte COMEÇA em "
                      f"{inicio_fixo:.1f}s (obrigatório, não mude o início); escolha só onde ele termina. "
                      "Devolva exatamente 1 corte.")
        elif picos:
            blocos = [([f for f in frases if a - 1 <= f[0] < b], v) for a, b, v in picos]
            pedido = ("Este trecho é um dos MAIS REASSISTIDOS do vídeo pelo público (intensidade {v:.0%}). "
                      "Ache dentro dele o melhor corte. Se nada aqui prestar, devolva notas baixas.")
        else:
            blocos, jan = [], frases[0][0]
            while jan < frases[-1][1]:
                blocos.append(([f for f in frases if jan <= f[0] < jan + JANELA_S], None))
                jan += JANELA_S
            pedido = "Escolha até 2 cortes deste bloco."
        for bloco, v in blocos:
            if not bloco:
                continue
            texto = "\n".join(f"[{s:.1f}-{e:.1f}] {t}" for s, e, t in bloco)
            u = (f"Vídeo: {titulo_video}\nAssunto do canal: {tema}\n"
                 f"{pedido.format(v=v) if v is not None else pedido}\n\n{texto}")
            try:
                res = self._chat_json(sistema, u)
                candidatos += res.get("cortes", [])
            except Exception as e:
                log.warning("Falha na análise de um bloco: %s", e)
        # valida e alinha às palavras (a duração final é ajustada depois, em duracao.ajustar)
        ok = []
        for c in candidatos:
            try:
                s, e = float(c["inicio"]), float(c["fim"])
            except Exception:
                continue
            if inicio_fixo is not None:
                s = inicio_fixo
            e = min(e, s + mx)
            ws = [w for w in palavras if w["s"] >= s - 0.5 and w["e"] <= e + 0.5]
            if e - s < 3 or len(ws) < 5:
                continue
            c["inicio"] = inicio_fixo if inicio_fixo is not None else max(0, ws[0]["s"] - 0.15)
            c["fim"] = ws[-1]["e"] + 0.35
            n = c.get("notas") if isinstance(c.get("notas"), dict) else c
            notas = {}
            for k in self.NOTAS:
                try:
                    notas[k] = max(0.0, min(10.0, float(n.get(k, 0))))
                except (TypeError, ValueError):
                    notas[k] = 0.0
            c["notas"] = notas
            c["nota"] = round(sum(notas[k] * p for k, p in self.NOTAS.items()), 1)
            c["teaser"] = self.teaser_valido(c.get("teaser"), palavras, c["inicio"], c["fim"])
            c["texto_topo"] = str(c.get("texto_topo") or "").strip()[:70]
            c["continua"] = bool(c.get("continua"))
            ok.append(c)
        minimo = 0 if inicio_fixo is not None else self.cfg["agente"].get("nota_minima", 7)
        ok = [c for c in ok if c["nota"] >= minimo]
        ok.sort(key=lambda c: c["nota"], reverse=True)
        final = []
        for c in ok:  # evita cortes sobrepostos
            if all(c["fim"] <= f["inicio"] or c["inicio"] >= f["fim"] for f in final):
                final.append(c)
            if len(final) >= qtd:
                break
        return final

    @staticmethod
    def teaser_valido(t, palavras, ini, fim):
        """(a, b) com os 2-3s do gancho, alinhados a palavras, se o gancho está no MEIO do corte; senão None."""
        try:
            a, b = float(t["inicio"]), float(t["fim"])
        except (TypeError, KeyError, ValueError):
            return None
        b = min(max(b, a + 2.0), a + 3.5)
        if a < ini + 4 or b > fim:
            return None  # já está no começo (ou fora do corte): não precisa de teaser
        ws = [w for w in palavras if w["s"] >= a - 0.3 and w["e"] <= b + 0.3]
        if not ws or ws[-1]["e"] - ws[0]["s"] < 1.2:
            return None
        return (max(ini, ws[0]["s"] - 0.1), min(fim, ws[-1]["e"] + 0.2))

    def subtemas(self, tema):
        r = self._chat_json(
            "Você planeja conteúdo de canal de cortes no TikTok Brasil. Responda só JSON.",
            f'O tema "{tema}" está dando muitas visualizações. Sugira 3 buscas do YouTube (em português) '
            'de assuntos parecidos/derivados para achar mais vídeos que vão viralizar. '
            'Formato: {"buscas":["...","...","..."]}', temp=0.7)
        return [b for b in r.get("buscas", []) if isinstance(b, str)][:3]


    def curar_tendencias(self, termos):
        """Filtra o Google Trends: só o que vira corte viral, e transforma em busca de YouTube."""
        r = self._chat_json(
            "Você planeja um canal de cortes no TikTok Brasil. Responda só JSON.",
            "Assuntos em alta no Google hoje: " + "; ".join(termos) + "\n\n"
            "Escolha no máximo 3 que renderiam CORTES virais (entrevista, podcast, polêmica de famoso, "
            "reação, game, música/celebridade, caso curioso). Descarte: jogos/partidas esportivas (direito de "
            "transmissão), mortes/tragédias, política partidária, termos sem vídeo falado. "
            "Para cada um crie uma busca de YouTube que traga vídeos FALADOS sobre o assunto "
            '(ex: "Anitta entrevista", "Virginia podcast polêmica"). Formato: {"buscas":["...",...]}', temp=0.3)
        return [b for b in r.get("buscas", []) if isinstance(b, str)][:3]


    # ------------------------------------------------------------ revisor v2
    REVISOR_SISTEMA = (
        "Você é o editor-chefe que dá a palavra final num canal BRASILEIRO de cortes no TikTok. "
        "{canal}\n"
        "Você recebe a FALA de um corte (transcrição automática, numerada por frase, com tempos). "
        "IMPORTANTE: o vídeo tem IMAGEM. Em corte de jogo/stream, quem segura o espectador é o que acontece na tela; "
        "a fala é narração ou reação do streamer. Transcrição automática de gente reagindo parece bagunçada: "
        "gritos, risadas (kkkk), 'mano', 'olha isso', frases curtas — isso é BOM sinal de momento forte, não 'confusão'.\n"
        "Gameplay de videogame (GTA etc.) e reação de streamer são PERMITIDOS: não reprove por 'direitos autorais' de jogo.\n"
        "\nDê uma nota para cada critério:\n"
        "- gancho (0-3): os primeiros 3 segundos fazem parar o dedo? (pergunta, 'olha isso', algo absurdo, promessa clara)\n"
        "- entendimento (0-2): alguém que nunca viu o vídeo entende o que está rolando sem contexto anterior?\n"
        "- climax (0-3): tem virada, revelação, reação forte ou desfecho? (0 = morno do começo ao fim)\n"
        "- conversa (0-2): dá vontade de comentar, discordar, marcar um amigo ou compartilhar?\n"
        "\nBLOQUEIO (bloqueio=true, independe das notas — na dúvida, bloqueie): propaganda/patrocínio/divulgação de casa "
        "de apostas, bet ou cassino (aposta de brincadeira entre amigos NÃO conta); "
        "política partidária ou eleitoral; QUALQUER preconceito, xingamento ou piada contra grupos: origem ou região "
        "(ex.: nordestino, baiano, gringo), cor/etnia, religião, orientação sexual, gênero, deficiência ou aparência — "
        "mesmo em tom de brincadeira e mesmo dirigido a personagem do jogo; incentivo a violência contra pessoas reais; "
        "acusação de crime contra pessoa real; "
        "tragédia ou morte real explorada; cena de novela, filme, série, clipe musical ou transmissão esportiva; "
        "tutorial/passo a passo de menu (salvar, carregar, configurar) sem momento marcante; abertura de vídeo "
        "('fala galera', 'deixa o like') ou encerramento.\n"
        "\nAJUSTE: se o momento é bom mas o corte começa ou termina no lugar errado (frase solta antes do gancho, "
        "termina antes do desfecho ou se arrasta depois dele), diga em qual frase começar e terminar "
        "(use os números das frases) — e dê as notas como se o ajuste fosse feito. Duração final entre {dmin} e {dmax}s.\n"
        "Seja exigente mas justo: nota 6-7 = vale postar; 8+ = forte; abaixo de 5 = não posta.\n"
        "\nRÉGUA (exemplos de calibragem, não são o corte avaliado):\n"
        "• 'chat chat olha o helicóptero / ele tá de ponta cabeça / kkkkk / bateu no outdoor / explodiu tudo mano' → "
        "gancho 3, entendimento 2, climax 3, conversa 1 (bug visual + reação explosiva = ótimo, mesmo sem frases completas)\n"
        "• 'se você entrar nessa caverna à meia-noite aparece uma porta / olha ela aqui / ninguém sabe o que tem atrás' → "
        "gancho 3, entendimento 2, climax 2, conversa 2 (mistério com pergunta aberta)\n"
        "• 'agora vai no menu / escolhe salvar / depois carrega o save' → gancho 0, entendimento 1, climax 0, conversa 0\n"
        "• 'aqui é a praia / ali tem um posto / vou andando pra lá' → gancho 0, entendimento 2, climax 0, conversa 0\n"
        "Reação genuína ('não acredito', 'olha isso', 'clipa isso', gritos, kkkk) a algo absurdo na tela VALE gancho 2-3."
    )
    CANAL_PADRAO = ("Canal focado em GTA 6: bugs, glitches, easter eggs, mistérios, teorias e reações de streamers "
                    "brasileiros jogando.")

    @staticmethod
    def frases(palavras, ini=None, fim=None):
        """Agrupa palavras em frases [(ini, fim, texto)] dentro de [ini, fim]."""
        ws = [w for w in palavras if (ini is None or w["s"] >= ini - 0.01) and (fim is None or w["s"] <= fim)]
        out, atual = [], []
        for w in ws:
            atual.append(w)
            if w["w"].endswith((".", "?", "!")) or w["e"] - atual[0]["s"] > 9:
                out.append((atual[0]["s"], atual[-1]["e"], " ".join(x["w"] for x in atual)))
                atual = []
        if atual:
            out.append((atual[0]["s"], atual[-1]["e"], " ".join(x["w"] for x in atual)))
        return out

    BLOQUEIO_SISTEMA = (
        "Você é o filtro de segurança de um canal brasileiro de cortes de GTA 6 no TikTok. Responda só se o corte "
        "deve ser BLOQUEADO. Gameplay de videogame e reação de streamer são permitidos. BLOQUEIE se houver: "
        "1) propaganda, patrocínio, cupom, link na bio, ou divulgação de casa de apostas/bet/cassino/jogo do tigrinho "
        "(aposta de brincadeira entre amigos ou desafio com o chat NÃO é motivo); 2) política partidária ou eleitoral; "
        "3) preconceito, xingamento ou piada contra grupo (origem/região, cor, religião, orientação sexual, gênero, "
        "deficiência, aparência), mesmo de brincadeira e mesmo contra personagem; 4) incentivo a violência contra "
        "pessoas reais; 5) acusação de crime contra pessoa real; 6) tragédia ou morte real; 7) conteúdo que NÃO é de "
        "videogame e tem dono: cena de novela, filme, série, desenho, clipe musical, transmissão esportiva "
        "(pistas: nomes de personagens de novela/filme, título do vídeo de origem citando novela, filme, série, "
        "capítulo, cena, trailer de filme, jogo de futebol). Na dúvida, bloqueie.")

    def checar_bloqueio(self, texto, titulo_video, tema):
        r = self._chat_json(self.BLOQUEIO_SISTEMA,
                            f"Vídeo de origem: {titulo_video}\nAssunto: {tema}\n\nFALA DO CORTE:\n{texto}\n\n"
                            'Responda JSON: {"bloquear": true/false, "regra": número da regra ou 0, "motivo": "curto"}',
                            temp=0.0)
        return bool(r.get("bloquear")), str(r.get("motivo") or "")

    def revisar(self, palavras, inicio, fim, titulo, legenda, tema, titulo_video="", serie=False, abertura=""):
        """Revisor v2: notas por critério (nota final calculada aqui), bloqueios duros e ajuste de início/fim.
        Retorna dict: aprovar, nota, motivo, titulo_melhor, inicio, fim, criterios."""
        ag = self.cfg["agente"]
        d = self.cfg.get("duracao") or {}
        dmin, dmax = d.get("MIN_SEC", 40), d.get("MAX_SEC", 180)
        # mostra 12s antes e 15s depois para o revisor poder mover o corte
        frs = self.frases(palavras, inicio - 12, fim + 15)
        if not frs:
            return {"aprovar": False, "nota": 0, "motivo": "corte sem fala transcrita", "inicio": inicio, "fim": fim}
        linhas = []
        for i, (a, b, t) in enumerate(frs):
            marca = "  " if (a < inicio - 0.5 or a > fim) else "▶ "
            linhas.append(f"{marca}{i}. [{a - inicio:+.0f}s] {t}")
        canal = ag.get("descricao_canal") or self.CANAL_PADRAO
        u = (f"Vídeo de origem: {titulo_video}\nAssunto: {tema}\nTítulo na tela: {titulo}\nLegenda do post: {legenda}\n"
             f"Corte atual: {fim - inicio:.0f}s{' (vai virar série Parte 1/2/3)' if serie else ''}. "
             f"Frases marcadas com ▶ estão DENTRO do corte; as outras são o que vem antes/depois (pode usar no ajuste).\n"
             + (f"ABERTURA: o vídeo começa com um TEASER de 2-3s do momento mais forte (repetido depois no lugar "
                f"certo): \"{abertura}\". Avalie o gancho considerando essa abertura.\n" if abertura else "")
             + "\n"
             + "\n".join(linhas) +
             '\n\nResponda JSON: {"gancho":0-3,"entendimento":0-2,"climax":0-3,"conversa":0-2,"bloqueio":false,'
             '"motivo_bloqueio":"","comecar_na_frase":n,"terminar_na_frase":n,'
             '"motivo":"1 frase objetiva sobre o principal ponto forte ou fraco",'
             '"titulo_melhor":"título mais forte em CAIXA ALTA, 3-7 palavras, sem entregar o final (ou vazio)"}')
        sistema = self.REVISOR_SISTEMA.format(canal=canal, dmin=dmin, dmax=dmax)
        r = self._chat_json(sistema, u, temp=0.1)
        LIM = {"gancho": 3, "entendimento": 2, "climax": 3, "conversa": 2}

        def crit_de(x):
            out = {}
            for k, mx in LIM.items():
                try:
                    out[k] = max(0.0, min(float(x.get(k, 0)), mx))
                except (TypeError, ValueError):
                    out[k] = 0.0
            return out
        crit = crit_de(r)
        nota = round(sum(crit.values()), 1)  # 0-10 (3+2+3+2)
        minimo = ag.get("nota_minima_revisor", 6)
        if not r.get("bloqueio") and minimo - 2 <= nota <= minimo + 1:
            # caso de fronteira: segunda opinião e média (a nota de IA oscila de uma chamada para outra)
            try:
                r2 = self._chat_json(sistema, u, temp=0.4)
                c2 = crit_de(r2)
                crit = {k: round((crit[k] + c2[k]) / 2, 1) for k in crit}
                nota = round(sum(crit.values()), 1)
                if r2.get("bloqueio"):
                    r["bloqueio"], r["motivo_bloqueio"] = True, r2.get("motivo_bloqueio") or r2.get("motivo")
            except Exception:
                pass
        # ajuste de início/fim pelas frases indicadas
        ni, nf = inicio, fim
        try:
            ci = int(r.get("comecar_na_frase"))
            cf = int(r.get("terminar_na_frase"))
            if 0 <= ci <= cf < len(frs):
                a, b = frs[ci][0] - 0.15, frs[cf][1] + 0.35
                if dmin * 0.8 <= b - a <= dmax + 5:
                    ni, nf = max(0.0, a), b
        except (TypeError, ValueError):
            pass
        bloq = bool(r.get("bloqueio"))
        motivo_bloq = r.get("motivo_bloqueio") or ""
        if not bloq:  # segunda checagem, só de segurança (mais estável que dentro da nota)
            texto = " ".join(t for a, b, t in frs if ni - 0.5 <= a <= nf)
            try:
                bloq, motivo_bloq = self.checar_bloqueio(texto, titulo_video, tema)
            except Exception as e:
                log.info("Checagem de bloqueio indisponível: %s", e)
        aprovar = (not bloq) and nota >= minimo and crit["gancho"] >= 1 and crit["climax"] >= 1
        motivo = (motivo_bloq or r.get("motivo") or "") if bloq else (r.get("motivo") or "")
        return {"aprovar": aprovar, "nota": nota, "motivo": str(motivo)[:240], "bloqueio": bloq,
                "titulo_melhor": r.get("titulo_melhor") or "", "inicio": ni, "fim": nf, "criterios": crit,
                "ajustado": (abs(ni - inicio) > 0.5 or abs(nf - fim) > 0.5)}

    def revisar_v1(self, texto, titulo, legenda, tema, dur, serie=False):
        """Revisor antigo — mantido só para comparação na avaliação."""

        r = self._chat_json(
            "Você é o REVISOR final de um canal de cortes no TikTok Brasil. Seu trabalho é BARRAR conteúdo fraco. "
            "Só aprove se uma pessoa comum, rolando o feed, pararia para assistir até o fim e comentaria/compartilharia. "
            "Reprove se: começa sem gancho; precisa de contexto que o espectador não tem; é morno, técnico ou explicativo; "
            "é propaganda/patrocínio; é trecho de jogo/partida esportiva, clipe musical ou cena de filme/novela (direitos autorais); "
            "termina sem desfecho; fala ofensiva/discurso de ódio; política partidária ou eleitoral; generalização ou ataque a grupos (religião, etnia, orientação, ideologia); tragédia/morte explorada; acusação de crime contra pessoa real. Responda só JSON.",
            f"Assunto: {tema}\nTítulo na tela: {titulo}\nLegenda do post: {legenda}\nDuração: {dur:.0f}s"
            f"{' (vai virar série Parte 1/2/3)' if serie else ''}\n\nFALA DO CORTE:\n{texto}\n\n"
            'Formato: {"aprovar": true/false, "nota": 0-10, "motivo": "1 frase", '
            '"titulo_melhor": "título mais forte em CAIXA ALTA, 3-7 palavras (ou vazio se o atual já é ótimo)"}',
            temp=0.2)
        r["aprovar"] = bool(r.get("aprovar")) and float(r.get("nota", 0)) >= self.cfg["agente"].get("nota_minima", 7)
        return r

    def titulo_visual(self, titulo_video, tema):
        r = self._chat_json(
            "Você cria títulos de TikTok em português para vídeos de construção/timelapse que prendem a atenção. Responda só JSON.",
            f'Vídeo original: "{titulo_video}" (assunto: {tema}). Crie: título curto na tela (3-7 palavras, CAIXA ALTA, '
            'curiosidade, ex.: "CONSTRUÍRAM UMA PISCINA SÓ COM AS MÃOS", "ELES FIZERAM ISSO DO ZERO"), '
            'legenda do post com 1 pergunta e hashtags. Formato: {"titulo":"...","legenda":"...","hashtags":"#a #b #c"}',
            temp=0.6)
        return r
