# ADR-003 — Serviço de IA próprio, com níveis e cota guardada

**Data:** 01/12/2026 · **Status:** Aceito

## Contexto
O rodízio de IAs morava dentro do `ia.py`, misturado com os prompts. Ele funcionava, mas:
1. Tentava sempre o `freellmapi` primeiro, mesmo vivendo desligado.
2. Quando a cota **do dia** acabava, pausava 15 min, voltava, batia de novo — o dia inteiro.
3. Esquecia tudo ao reiniciar.
4. Quando os modelos bons esgotavam, descia para os fracos **sem avisar** e continuava aprovando cortes
   (foi assim que "REALISTIC HAIR WIND IN GTA 6" foi ao ar). Pior: se o revisor falhava, aprovava tudo com nota ≥ 8.
5. Não dava para saber qual IA decidiu cada corte.

## Decisão
1. **Isolar** a conversa com os provedores num serviço (`cortes/servicos/llm.py`). É a primeira peça da camada
   "serviços" do design: o resto do agente não sabe que existe Groq ou Cerebras — só pede "uma resposta forte".
2. **Níveis por tarefa.** Escolher e revisar corte = `forte`. Tarefa forte sem modelo forte livre **espera**:
   a fila tem folga, e um corte ruim no ar custa mais que um corte atrasado.
3. **Ler a cota do provedor** (`x-ratelimit-*`, `retry-after`) e pausar exatamente até a renovação — e trocar
   **antes** de zerar.
4. **Guardar** pausas e uso no banco (`ia_cota`), para sobreviver a reinícios.
5. **Registrar** em cada corte quem escolheu e quem revisou (`ia_modelos`) — base para comparar modelos × views.
6. Revisor com erro **reprova** (antes aprovava).

O conceito por trás: **injeção de dependência**. O serviço recebe de fora o HTTP, o relógio e o banco
(`LLM(cfg, cota, post=…, agora=…)`). No agente vão os de verdade; nos testes vão falsos — por isso dá para testar
"cota diária esgotada às 9h" em milissegundos, sem internet e sem gastar cota.

## Alternativas consideradas
- **Melhorar dentro do `ia.py`** — mais rápido, mas continua impossível testar o rodízio sem chamar a internet,
  e prompt e infraestrutura seguem misturados.
- **Biblioteca pronta (LiteLLM, OpenRouter como único roteador)** — resolve o rodízio, mas esconde a cota de cada
  chave grátis e adiciona dependência grande; o rodízio aqui é pequeno e é parte do aprendizado.
- **Cair para modelo fraco com aviso** — mantém produção, mas o problema número 1 do canal é qualidade, não volume.

## Consequências
- Com só Groq configurada, a produção vai **pausar** quando os gpt-oss-120b das duas contas esgotarem.
  Chave da Cerebras (1 mi tokens/dia) e do Gemini reduzem isso muito — por isso a Cerebras está primeiro na lista.
- 73 testes automáticos (boa parte sobre o serviço); mexer no rodízio deixou de ser arriscado.
- O painel mostra a cota em tempo real.
- Custo: mais arquivos (`cota.py`, `cota_db.py`, `llm.py`) e uma tabela nova no banco.
