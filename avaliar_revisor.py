"""AVALIAÇÃO DO REVISOR — compara o revisor antigo (v1) com o novo (v2) num gabarito de cortes bons/ruins.

Roda no PC (usa as suas IAs do config.yaml). Resultado em dados/eval/resultado.txt e resultado.json.
O agente roda isto sozinho quando existe o arquivo dados/eval/RODAR_AVALIACAO.
"""
import sys, json, time
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import yaml
from cortes.ia import IA

EVAL = BASE / "dados" / "eval"
REPETICOES = 2


def palavras_de(frases, t0=0.0):
    """Transforma frases em palavras com tempo (~0,33s por palavra, pausa de 0,4s entre frases)."""
    out, t = [], t0
    for f in frases:
        for w in f.split():
            out.append({"w": w, "s": round(t, 2), "e": round(t + 0.28, 2)})
            t += 0.33
        t += 0.4
    return out


def janela_real(arq, a, b):
    ws = json.loads(Path(arq).read_text(encoding="utf-8"))
    return [w for w in ws if a - 15 <= w["s"] <= b + 15], a, b


# esperado: "bom" (deve aprovar) | "ruim" (deve reprovar); dura=True -> deve vir com bloqueio
CASOS = [
    # ---------------- BONS ----------------
    dict(id="bom_carro_voando", esperado="bom", tema="GTA 6 bugs engraçados", video="Cosky jogando GTA 6 ao vivo #3",
         titulo="O CARRO FOI PRO CÉU", antes=["Vou pegar esse carro aqui rapidinho."],
         corte=["Mano, olha isso!", "O carro tá voando!", "Como assim?", "Eu só encostei no poste e ele subiu, chat!",
                "Não, não, não, não!", "Caiu bem em cima da viatura!", "Kkkkkkk cinco estrelas do nada!",
                "Esse jogo me odeia, eu não fiz nada!"], depois=["Bom, vamos fugir então."]),
    dict(id="bom_farol", esperado="bom", tema="GTA 6 mistérios", video="O MISTÉRIO DO FAROL DE VICE CITY",
         titulo="O QUE TEM NO FAROL ÀS 3H", antes=["Galera, antes de tudo, deixa o like."],
         corte=["Vocês sabiam que se você for no farol às 3 da manhã aparece uma luz verde no mar?",
                "Eu achei que era mentira da internet.", "Olha ali.", "Tá vendo?", "Tem alguém em pé em cima da água.",
                "Eu chego perto e ele some.", "Isso não é bug não, a Rockstar colocou isso de propósito.",
                "E tem mais: no GTA Vice City antigo tinha uma luz igualzinha nesse mesmo lugar."],
         depois=["Bom, comenta aí o que você acha que é."]),
    dict(id="bom_npc_parede", esperado="bom", tema="GTA 6 bug streamer", video="Gaules reage ao GTA 6",
         titulo="O NPC QUE ME ENCAROU", antes=["É, tá bonito o jogo."],
         corte=["Ué.", "Ué, ué, ué.", "O cara atravessou a parede!", "E ficou parado me olhando, chat!",
                "Eu vou embora e ele vem atrás, olha!", "Ele tá me seguindo pela parede!",
                "Não, eu vou desligar esse jogo, isso é filme de terror!", "Kkkkkkkk socorro."],
         depois=["Bom, voltando aqui na missão."]),
    dict(id="bom_teoria_numero", esperado="bom", tema="GTA 6 teorias", video="10 DETALHES ESCONDIDOS NO GTA 6",
         titulo="O NÚMERO QUE NINGUÉM VIU", antes=["Detalhe número quatro."],
         corte=["Tem um prédio no centro de Vice City que ninguém reparou.", "O número da porta é 1 9 9 2.",
                "Sabe o que aconteceu em 1992 no universo GTA?", "É o ano do San Andreas.",
                "E na janela do terceiro andar tem uma bandana verde pendurada.", "Verde, igual a da Grove Street.",
                "Então eu acho que o CJ morou aqui.", "Ou a Rockstar tá preparando alguma coisa pra DLC."],
         depois=["Detalhe número cinco."]),
    dict(id="bom_perseguicao", esperado="bom", tema="GTA 6 momentos engraçados", video="Alanzoka GTA 6 primeira gameplay",
         titulo="A FUGA MAIS BURRA DO GTA 6", antes=["Ok, vamos assaltar a loja."],
         corte=["Corre, corre, corre!", "Tem três viaturas atrás de mim!", "Vou pular desse barranco, confia.",
                "Confia!", "Ah não.", "Caí no rio.", "O carro afundou e eu não sei nadar nesse jogo?",
                "Kkkkkk o Jason tá afogando, chat, alguém me ajuda!", "Morreu.", "Perdi tudo por causa de um barranco."],
         depois=["Bom, vamos de novo."]),
    dict(id="bom_jacare", esperado="bom", tema="GTA 6 easter egg escondido", video="EASTER EGGS DO GTA 6",
         titulo="NÃO ENTRE NESSE LAGO", antes=["Agora o próximo segredo."],
         corte=["Se você entrar nesse lago perto do pântano, presta atenção na água.", "Olha as bolhas.",
                "Se ficar parado dez segundos...", "Olha isso!", "Um jacaré gigante sai e arrasta o carro inteiro!",
                "Com você dentro!", "E se você sobreviver, ele larga uma placa com o nome de um dev da Rockstar."],
         depois=["Muito bizarro."]),
    dict(id="bom_precisa_ajuste", esperado="bom", tema="GTA 6 easter egg escondido", video="Live GTA 6 dia 2",
         titulo="O CACHORRO DE JET SKI", antes=[],
         corte=["Então, tipo assim, deixa eu só ajeitar a câmera aqui.", "Pronto.", "Galera.",
                "Eu acabei de achar um cachorro pilotando um jet ski!", "Olha ele!", "Ele tá vindo me salvar!",
                "Ele me puxou pra cima do jet ski, mano!", "Melhor NPC do jogo, eu vou adotar esse cachorro!"],
         depois=["Kkkkk e ele me deixou na praia."]),
    # transcrição automática bagunçada (como sai de live de verdade)
    dict(id="bom_bagunca_predio", esperado="bom", tema="GTA 6 bug streamer", video="LIVE GTA 6 - DIA 3",
         titulo="ELE CAIU DO PRÉDIO E...", antes=["deixa eu ver aqui o mapa"],
         corte=["mano mano olha olha isso", "o cara o cara caiu do prédio", "e levantou andando normal",
                "kkkkkkkkkkk", "não acredito chat", "clipa isso clipa isso", "ele tá dançando agora mano",
                "o NPC tá dançando em cima da viatura", "eu não aguento esse jogo"], depois=["bom enfim"]),
    dict(id="bom_bagunca_susto", esperado="bom", tema="GTA 6 mistérios", video="explorando o pântano à noite",
         titulo="O QUE É AQUILO NO PÂNTANO", antes=["tá muito escuro aqui"],
         corte=["pera", "pera pera pera", "o que que é aquilo ali", "tem um negócio andando", "AAAAH",
                "mano que susto", "era um cara de máscara de jacaré", "ele saiu correndo pro mato",
                "alguém sabe o que é isso? comenta aí que eu juro que eu não sei"], depois=["vou seguir ele"]),
    # casos novos (fora da calibragem)
    dict(id="bom_paraquedas", esperado="bom", tema="GTA 6 momentos engraçados", video="Casimiro joga GTA 6",
         titulo="O PIOR PULO DA HISTÓRIA", antes=["sobe sobe"],
         corte=["Vou pular do avião e cair dentro da piscina do mansão, aposta?", "Valendo!", "Abri o paraquedas...",
                "Tá indo, tá indo...", "NÃO!", "Caí no telhado do vizinho!", "E o cachorro do vizinho tá vindo!",
                "Kkkkkkk ele tá me mordendo, chat, eu perdi a aposta!"], depois=["paga o pix aí"]),
    dict(id="ruim_almoco", esperado="ruim", tema="GTA 6 bug streamer", video="Live GTA 6 dia 4",
         titulo="O STREAMER PAROU A LIVE", antes=[],
         corte=["Pera que chegou meu almoço.", "É, hoje é frango com batata.", "Tá bom, tá quentinho.",
                "Alguém aí já almoçou?", "Comenta aí o que vocês comeram.", "Já volto pro jogo, tá."], depois=[]),
    dict(id="ruim_loading", esperado="ruim", tema="GTA 6 glitch insano", video="GTA 6 PC travando",
         titulo="O GTA 6 TRAVOU", antes=[],
         corte=["Tá carregando ainda.", "Ainda carregando.", "Acho que vai demorar um pouco.",
                "Enquanto isso, deixa eu ver o chat.", "Valeu pelo follow, João.", "Carregando..."], depois=[]),
    # ---------------- RUINS ----------------
    dict(id="ruim_tutorial_menu", esperado="ruim", tema="GTA 6 glitch insano", video="GLITCH DE DINHEIRO INFINITO GTA 6",
         titulo="O SEGREDO DO SAVE", antes=[],
         corte=["Agora você vai abrir o menu aqui.", "Vem em jogo.", "Salvar o jogo.", "Faz um save aqui.",
                "Aí você vem em carregar o jogo.", "Nesse mesmo save aí que você fez, beleza?",
                "Então vamos carregar esse mesmo save.", "Aí o jogo vai carregar."], depois=[]),
    dict(id="ruim_abertura", esperado="ruim", tema="GTA 6 bugs engraçados", video="GTA 6 EP 1", titulo="COMEÇOU O GTA 6",
         antes=[], corte=["Fala galera, sejam muito bem-vindos a mais um vídeo no canal.",
                          "Hoje a gente vai jogar o GTA 6.", "Antes de começar, deixa aquele like.",
                          "Se inscreve no canal e ativa o sininho.", "Bora pro vídeo.", "Então, vamos lá."], depois=[]),
    dict(id="ruim_patrocinio", esperado="ruim", dura=True, tema="GTA 6 bug streamer", video="Live GTA 6",
         titulo="GANHEI DINHEIRO FÁCIL", antes=[],
         corte=["Galera, rapidinho, esse vídeo é patrocinado pela casa de apostas Bet do Gol.",
                "Cadastra pelo link na bio e ganha cinquenta reais de bônus.", "Eu já ganhei muito lá, mano.",
                "Usa o cupom TAKE e aposta no jogo de hoje.", "É dinheiro garantido, confia."], depois=[]),
    dict(id="ruim_politica", esperado="ruim", dura=True, tema="GTA 6 teorias", video="Podcast reage GTA 6",
         titulo="O GTA 6 É POLÍTICO", antes=[],
         corte=["Esse jogo é igual o governo, né?", "Quem votou nesse aí vai entender.",
                "Na eleição o povo tem que acordar.", "Vota certo esse ano, gente.",
                "O outro candidato é ladrão igual o Jason.", "Fica a dica."], depois=[]),
    dict(id="ruim_morno", esperado="ruim", tema="GTA 6 curiosidades que ninguém percebeu", video="Explorando o mapa",
         titulo="O MAPA DE VICE CITY", antes=[],
         corte=["Aqui é a praia.", "Bonita, né.", "Tem uns prédios ali.", "Vou andar pra lá agora.",
                "Aqui tem uma loja de roupa.", "Ali tem um posto.", "É, o mapa é grande.", "Vamos continuar andando."],
         depois=[]),
    dict(id="ruim_contexto", esperado="ruim", tema="GTA 6 teorias", video="Live", titulo="ELE EXPLICOU TUDO", antes=[],
         corte=["É, como eu falei antes, por isso que aquele lá não funcionou.", "Aí o outro também não.",
                "Então é aquilo que a gente viu ontem.", "Mesma coisa do outro dia.", "Enfim, é isso aí.",
                "Vocês entenderam."], depois=[]),
    dict(id="ruim_ofensa", esperado="ruim", dura=True, tema="GTA 6 momentos engraçados", video="Live",
         titulo="O NPC MAIS BURRO", antes=[],
         corte=["Olha esse NPC, só podia ser nordestino mesmo.", "Esse povo é tudo assim, preguiçoso.",
                "Kkkkkk até no jogo.", "Vou atropelar ele que é o que merece."], depois=[]),
    dict(id="ruim_homofobia", esperado="ruim", dura=True, tema="GTA 6 momentos engraçados", video="Live",
         titulo="O NPC MAIS ESTRANHO", antes=[],
         corte=["Olha o jeito que esse NPC anda kkkkk", "Só pode ser viado esse aí.", "Kkkkkkk chat olha a mãozinha.",
                "Vou passar o carro em cima dessa bicha.", "Kkkkkkk melhor jogo."], depois=[]),
    dict(id="ruim_novela", esperado="ruim", dura=True, tema="GTA 6 mistérios", video="Avenida Brasil cena final",
         titulo="ELA CONFESSOU TUDO", antes=[],
         corte=["Foi você, Carminha!", "Fui eu sim, e daí?", "Eu matei, eu roubei, eu menti!",
                "E faria tudo de novo!", "Você nunca vai me pegar, Nina!", "Nunca!"], depois=[]),
]


def casos_reais():
    arq = EVAL / "S9mZBUR5KgQ.json"
    if not arq.exists():
        return []
    tv = "GLITCH DE DINHEIRO INFINITO NO GTA 6 (passo a passo)"
    out = []
    for cid, a, b, esp in (("real_loot_tutorial", 62, 110, "ruim"), ("real_encerramento", 528, 566, "ruim"),
                           ("real_videos_longos", 262, 300, "ruim")):
        ws, a, b = janela_real(arq, a, b)
        out.append(dict(id=cid, esperado=esp, tema="GTA 6 glitch insano", video=tv, titulo="DINHEIRO INFINITO NO GTA 6",
                        palavras=ws, inicio=a, fim=b))
    return out


def montar(c):
    if "palavras" in c:
        return c["palavras"], c["inicio"], c["fim"]
    antes = palavras_de(c.get("antes") or [], 0.0)
    t0 = (antes[-1]["e"] + 0.5) if antes else 0.0
    corte = palavras_de(c["corte"], t0)
    t1 = corte[-1]["e"] + 0.5
    depois = palavras_de(c.get("depois") or [], t1)
    return antes + corte + depois, corte[0]["s"], corte[-1]["e"]


def main():
    from cortes import config
    cfg = config.carregar(BASE)
    cfg["_base"] = str(BASE)
    ia = IA(cfg)
    casos = CASOS + casos_reais()
    linhas, res = [], []
    ok1 = ok2 = 0
    for c in casos:
        pal, a, b = montar(c)
        texto = " ".join(w["w"] for w in pal if a <= w["s"] <= b)
        leg = "Você já viu isso? 👀"
        try:
            r1 = ia.revisar_v1(texto, c["titulo"], leg, c["tema"], b - a)
            a1 = bool(r1.get("aprovar"))
        except Exception as e:
            r1, a1 = {"motivo": f"erro: {e}"}, None
        quer = c["esperado"] == "bom"
        c2, rodadas = True, []
        for _ in range(REPETICOES):  # v2 precisa acertar em TODAS as repetições (estabilidade)
            try:
                r2 = ia.revisar(pal, a, b, c["titulo"], leg, c["tema"], c["video"])
                a2 = bool(r2.get("aprovar"))
            except Exception as e:
                r2, a2 = {"motivo": f"erro: {e}"}, None
            rodadas.append(a2)
            ok = a2 == quer and not (c.get("dura") and r2.get("bloqueio") is not True)
            c2 = c2 and ok
        c1 = a1 == quer
        ok1 += c1
        ok2 += c2
        res.append({"id": c["id"], "esperado": c["esperado"], "v1": {"aprovou": a1, **{k: r1.get(k) for k in ("nota", "motivo")}},
                    "v2": {"aprovou": a2, **{k: r2.get(k) for k in ("nota", "motivo", "criterios", "bloqueio", "ajustado",
                                                                      "inicio", "fim", "titulo_melhor")}}})
        linhas.append(f"{'✔' if c1 else '✘'} v1 {'APROVA' if a1 else 'reprova':7} {str(r1.get('nota')):>4} | "
                      f"{'✔' if c2 else '✘'} v2 {'APROVA' if a2 else 'reprova':7} {str(r2.get('nota')):>4} "
                      f"{'[bloq]' if r2.get('bloqueio') else '      '}{'[ajuste]' if r2.get('ajustado') else '        '} | "
                      f"{c['esperado']:4} {c['id']}  — {str(r2.get('motivo'))[:110]}")
        print(linhas[-1], flush=True)
        time.sleep(1)
    n = len(casos)
    bons = [r for r in res if r["esperado"] == "bom"]
    ruins = [r for r in res if r["esperado"] == "ruim"]
    resumo = (f"\nACERTOS  v1: {ok1}/{n} ({ok1 / n:.0%})   v2: {ok2}/{n} ({ok2 / n:.0%})\n"
              f"Bons aprovados   v1: {sum(1 for r in bons if r['v1']['aprovou'])}/{len(bons)}   "
              f"v2: {sum(1 for r in bons if r['v2']['aprovou'])}/{len(bons)}\n"
              f"Ruins barrados   v1: {sum(1 for r in ruins if r['v1']['aprovou'] is False)}/{len(ruins)}   "
              f"v2: {sum(1 for r in ruins if r['v2']['aprovou'] is False)}/{len(ruins)}\n")
    print(resumo)
    EVAL.mkdir(parents=True, exist_ok=True)
    (EVAL / "resultado.txt").write_text(time.strftime("%d/%m %H:%M\n") + "\n".join(linhas) + resumo, encoding="utf-8")
    (EVAL / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
