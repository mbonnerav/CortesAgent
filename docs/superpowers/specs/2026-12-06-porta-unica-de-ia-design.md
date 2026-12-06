# Porta única de IA (rodízio de modelos gratuitos) — Design

**Data:** 06/12/2026 · **Status:** aprovado (06/12/2026: "termine tudo"), com as melhorias da seção 5b · **Abordagem escolhida:** A (catálogo próprio em Python, dentro do projeto)

---

## 1. Intenção

Você quer que o projeto tenha, por dentro, algo parecido com o [freellmapi](https://github.com/tashfeenahmed/freellmapi):
**uma chave só na frente**, e por trás dela um rodízio que usa os modelos gratuitos de vários provedores,
troca sozinho quando um bate o limite e descobre modelos novos sem você mexer no código.

Por que: hoje só a Groq funciona de verdade (a `groq2` foi recusada com 401; Cerebras, Gemini e OpenRouter estão sem
chave). Na prática um único modelo forte (`gpt-oss-120b`) segura a produção, e o log mostra 29 vezes "no limite" e
7 avisos de "IAs fortes esgotadas". Além disso, você quer que o projeto seja **completo e interessante para quem o
encontrar no GitHub**: um rodízio de IAs grátis que funciona sem programa extra é uma peça que as pessoas procuram.

## 2. Metas, não-metas, anti-metas

**Metas**
- Um catálogo de provedores gratuitos dentro do projeto, com a data em que cada um foi conferido.
- O agente descobre sozinho os modelos gratuitos de cada chave cadastrada.
- Limites contados **por chave** (por minuto e por dia), aprendendo também com os cabeçalhos do provedor.
- Uma **porta única** com a interface da OpenAI (`/v1/chat/completions`, `/v1/models`) e uma chave só, para o
  agente e para outros programas do PC.
- Cadastrar e testar chaves pelo painel, sem editar arquivo.
- Tudo que existe hoje continua funcionando: com a configuração atual, o comportamento não muda.

**Não-metas (nesta versão)**
- Streaming (`stream: true`): o agente não usa. Entra depois se alguém precisar.
- Imagem, vídeo, voz e transcrição. A transcrição continua como está (Whisper local, Groq de reserva).
- Acesso pela internet ou para outras pessoas. A porta só atende o próprio PC.
- Mais de 8 provedores no início. O catálogo é simples de ampliar.
- Substituir o freellmapi para quem já gosta dele. Ele continua podendo entrar como mais um provedor.

**Anti-metas (seria fracasso mesmo funcionando)**
- Tarefa forte (escolher e revisar cortes) cair para modelo fraco sem aviso. É o problema que o ADR-003 resolveu.
- Chave de provedor aparecer em log, no painel (inteira), no Git ou numa resposta da porta.
- Virar um programa à parte que precisa estar ligado para o agente funcionar.
- Depender de um site externo para saber quais modelos existem.

## 3. Restrições

- Python, SQLite e a biblioteca padrão onde der. Sem Node e sem processo extra para o agente funcionar.
- Segredos continuam no `.env` (ADR-002). Chave nova do painel é gravada lá.
- Tudo no disco D:. O projeto continua instalável por `instalar.bat`.
- O rodízio atual (`cortes/servicos/llm.py`, `cota.py`, `cota_db.py`) tem testes e **não pode quebrar**: o novo
  entra como camada acima dele ou como evolução com os mesmos testes passando.
- Planos gratuitos mudam. Nenhum limite ou preço pode ser copiado de memória: cada valor do catálogo é conferido
  na página oficial do provedor durante a construção e leva a data da conferência.

## 4. Abordagens consideradas

| | O que é | Prós | Contras |
|---|---|---|---|
| **A. Catálogo próprio em Python (escolhida)** | catálogo de provedores + descoberta de modelos + contadores por chave + porta HTTP, tudo no projeto | sem dependência nova; mantém a regra de forte/fraco; é uma peça que o projeto exibe | trabalho de montar e manter o catálogo; poucos provedores no começo |
| B. Embutir o freellmapi | rodar o programa dele junto | muito mais provedores, pronto | exige Node e outro processo; já ficou fora do ar aqui; catálogo vem de site externo (cópia grátis chega com cerca de 30 dias de atraso); perde o controle de forte/fraco |
| C. Híbrido | A como base e o freellmapi como provedor opcional | o melhor dos dois | mais coisa para explicar; só vale se alguém pedir |

Você escolheu o A (com o C possível depois, porque a porta fala o mesmo formato).

## 5. Desenho

```
 agente (ia.py) ──┐
 outros programas ─┼─► [porta HTTP /v1 + chave única]
                   │              │
                   └──────────────┴─► ROTEADOR ──► vagas (provedor × modelo × chave)
                                         │              ▲
                                         │              └─ DESCOBERTA: pergunta a cada provedor "quais modelos?"
                                         │                 e filtra pelo CATÁLOGO (só gratuitos)
                                         └─ LIMITES por chave: por minuto / dia, e cabeçalhos do provedor
```

**Peças**

1. **Catálogo** (`cortes/servicos/catalogo_ia.yaml`). Um bloco por provedor: nome, endereço, nome da variável da
   chave no `.env`, onde criar a chave grátis, como listar modelos, como reconhecer os gratuitos, limites conhecidos
   (por minuto/dia, em requisições e tokens), observações de termos de uso (ex.: "uso comercial proibido no plano
   grátis"), e `verificado_em`. Provedores a avaliar para a primeira versão: Groq, Cerebras, Google Gemini,
   OpenRouter (só os `:free`), Mistral, NVIDIA, GitHub Models, Cloudflare. A lista final sai da conferência.
2. **Descoberta de modelos.** Para cada provedor com chave válida, consulta a lista de modelos, filtra pelo catálogo
   e guarda o resultado no banco por um dia. Um modelo que some do provedor sai do rodízio sozinho.
3. **Forte ou fraco.** Mesma regra de hoje (`ia.modelos_fortes`, por padrão de nome), com uma lista inicial ampliada.
   O que não casa é "fraco". Pode ser ajustado no `config.yaml`.
4. **Limites por chave.** Contadores de requisições e tokens por minuto e por dia, por chave e modelo, gravados no
   banco (a tabela `ia_cota` evolui). Os cabeçalhos `x-ratelimit-*` continuam mandando quando o provedor informa.
5. **Roteador.** Escolhe a próxima vaga entre as livres do nível pedido: primeiro a prioridade que você definiu,
   e dentro da mesma prioridade a que mais acertou e respondeu mais rápido nas últimas chamadas. Sem aprendizado
   complicado: uma pontuação simples e explicável no painel.
6. **Porta HTTP.** Servidor local em `127.0.0.1` (porta própria, ex.: 8767).
   - `POST /v1/chat/completions` e `GET /v1/models`, sem streaming.
   - Autenticação por `Authorization: Bearer <chave única>`, gerada na primeira vez e guardada no `.env`
     (`MBTAKE_API_KEY`).
   - Nomes de modelo especiais: `auto` (qualquer), `auto:forte` (só fortes). Nome de modelo real também funciona.
   - Devolve, num cabeçalho, qual provedor e modelo responderam.
   - Mesmas proteções do painel: só aceita `Host` local e recusa pedidos de outro site.
7. **O agente não passa pela rede.** `ia.py` chama o mesmo roteador direto, dentro do processo. A porta HTTP é só
   mais uma entrada para o mesmo roteador. Assim o agente nunca depende de um processo extra estar ligado
   (a lição do freellmapi).
8. **Painel, aba IAs.** Provedores com status da chave (sem chave / válida / recusada), modelos descobertos, uso e
   limite de cada chave, pontuação do roteador, botão **Adicionar chave** e **Testar**, e um bloco com o endereço e a
   chave única para copiar. Chave de provedor nunca aparece inteira.

**Compatibilidade.** O bloco `ia.provedores` do `config.yaml` continua valendo e **sobrepõe** o catálogo (para
provedores personalizados ou endereços locais). Sem nenhuma chave nova, o agente se comporta como hoje.

## 5b. Melhorias aprovadas

1. **Tamanho do contexto.** O catálogo e a descoberta guardam o tamanho máximo (tokens) de cada modelo quando o
   provedor informa. O roteador estima os tokens do pedido e pula quem não cabe.
2. **Evitar o limite.** Antes de enviar, o roteador estima os tokens e escolhe a chave com folga no minuto e no dia.
   O erro 429 vira exceção, não rotina.
3. **Forte ou fraco medido.** Cada resposta guarda o resultado (aprovada pelo revisor, nota, views do corte). Um
   relatório no painel compara modelos. A lista `modelos_fortes` continua mandando; o relatório só sugere.
4. **Saúde.** Teste curto e periódico de cada chave (1 chamada barata por dia), alerta no painel quando uma chave é
   recusada ou quando todas as fortes estão no limite. Notificação fora do painel fica de fora desta versão.
5. **Assistente de chaves** no painel: link para criar cada chave grátis, status e botão testar.

## 6. Etapas de entrega

Cada etapa termina com o agente rodando e os testes passando.

| Etapa | Entrega |
|---|---|
| 1 | Catálogo (com tamanho de contexto) + descoberta de modelos + roteador que estima tokens e escolhe a chave com folga. O agente já ganha as chaves novas que você cadastrar. |
| 2 | Limites por chave (minuto/dia), pontuação por sucesso e velocidade, teste de saúde das chaves e alertas no painel. |
| 3 | Aba IAs: assistente de chaves (cadastro e teste) e relatório de qualidade por modelo. |
| 4 | Porta HTTP com chave única. |
| 5 | Documentação: página da etapa, ADR-007, seção no README e `.env.exemplo` atualizado. |

## 7. Riscos e pontos de atenção

- **Termos de uso.** Alguns planos gratuitos limitam uso comercial; o catálogo registra isso e o painel mostra o
  aviso. A decisão de usar é sua, o projeto só deixa visível.
- **Várias contas no mesmo provedor** para somar limite costumam ser proibidas. O projeto aceita várias chaves,
  mas o README avisa para você conferir as regras de cada provedor.
- **Catálogo envelhece.** Por isso cada item tem `verificado_em` e o painel avisa quando passou de 60 dias.
- **Mais provedores = mais formatos diferentes.** Só entram os que falam o formato OpenAI; os demais ficam para
  depois.

## 8. O que decidi por você (confira)

1. Ordem: primeiro o agente ganhar mais capacidade (etapa 1), depois a porta HTTP.
2. Chaves ficam no `.env`, sem criptografia própria. Quem lê o `.env` já tem acesso ao PC do mesmo jeito.
3. A porta só atende `127.0.0.1`.
4. Sem streaming na primeira versão.
5. Pontuação do roteador simples (prioridade + sucesso + velocidade), sem aprendizado estatístico.
6. O agente chama o roteador direto, sem passar pela porta HTTP.

## 9. Fica para quem constrói decidir

- A lista final de provedores da etapa 1, depois de conferir cada um.
- Nome exato das chaves no `.env` e da tabela nova de limites.
- Porta padrão e nomes dos arquivos.
- Como testar o roteador (a base é a mesma de hoje: HTTP, relógio e banco injetados).
