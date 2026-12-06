# Porta única de IA e rodízio de modelos gratuitos

**Camada:** serviços (`cortes/servicos/`). **Decisão:** [ADR-007](../decisoes/ADR-007-porta-unica-de-ia.md).
**Desenho:** [design](../superpowers/specs/2026-12-06-porta-unica-de-ia-design.md) · **Plano:** [plano](../superpowers/plans/2026-12-06-porta-unica-de-ia.md)

## O que faz
Você cadastra as chaves gratuitas dos provedores. O projeto descobre sozinho os modelos de cada uma, conta o
limite de cada chave, escolhe a vaga certa para cada pedido e troca quando uma chega no limite. O agente usa isso
direto, e outros programas do seu PC usam pela **porta única** (`http://127.0.0.1:8767/v1`) com uma chave só.

```
agente (ia.py) ───────────┐
programas do seu PC ──► porta HTTP /v1 (chave única) ──┐
                                                       ▼
                 LLM.chat_json ─► roteador ─► vagas (provedor × modelo × chave)
                                    │   ▲
                                    │   └─ catálogo + descoberta de modelos (a cada dia)
                                    └─ limites por chave (minuto/dia) · pausas · desempenho
```

## Como uma vaga é escolhida
1. **Nível:** `forte` só usa modelos de `ia.modelos_fortes` (ADR-003); `qualquer` usa fortes primeiro.
2. **Cabe?** o pedido é estimado em tokens (~3 caracteres cada, mais 1.500 para a resposta). Modelo cuja janela de
   contexto é menor que isso é pulado. Se nenhum comporta, o erro é `PedidoGrande`, claro, sem espera.
3. **Tem folga?** os contadores por chave (requisições e tokens por minuto e por dia) dizem se a vaga aguenta
   o pedido agora. Sem folga, vai para outra, sem gastar uma chamada que daria erro 429.
4. **Ordem:** fortes primeiro; depois a prioridade do provedor (ordem do `config.yaml`, depois a do catálogo);
   empate vai para quem acertou mais e respondeu mais rápido nas últimas 20 chamadas.
5. Erros do provedor (429, 401, 404...) seguem as regras do [serviço de IA](servico-llm.md).

## Provedores (conferidos em 06/12/2026)
| Provedor | Entrou? | Observação |
|---|---|---|
| Groq | sim | gpt-oss-120b/20b: 30 req/min, 1.000 req/dia, **8.000 tokens/min**, 200.000 tokens/dia. Pedido maior que 8 mil tokens pode ser recusado. |
| Cerebras | sim, com aviso | **Não há plano gratuito permanente**: US$ 5 de crédito de teste que expira em 30 dias. |
| Google Gemini | sim | Limites só no painel do AI Studio. No nível grátis o Google pode usar suas entradas para melhorar produtos. |
| OpenRouter | sim | Só modelos `:free` (nunca gera cobrança). 20 req/min e 50/dia (1.000/dia com 10+ créditos comprados). |
| NVIDIA | sim, com aviso | Site diz "inferência grátis"; limites, termos e lista de modelos não confirmados. |
| GitHub Models | **não** | Descontinuado em 30/07/2026. |
| Mistral | **não** | Plano grátis não inclui API (erro 402). |
| Cloudflare Workers AI | **não** | A URL depende do ID da conta e os modelos de chat não foram confirmados. |

Os dados estão em `cortes/servicos/catalogo_ia.yaml`. Cada provedor tem `verificado_em`; passados 60 dias o painel
avisa. **Planos gratuitos mudam**: ao conferir um provedor de novo, atualize os limites e a data.

## Cadastrar chaves
- **Pelo painel:** aba **IAs → Chaves de IA grátis**. Cada provedor tem o link para criar a chave, um campo para
  colar e o botão **Testar**. A chave vai para o `.env` e nunca é mostrada de volta. O agente passa a usá-la em até
  10 minutos, sem reiniciar.
- **Pelo `.env`:** `GROQ_API_KEY=...`. Para uma segunda chave do mesmo provedor use `GROQ_API_KEY_2`, `_3`...
- Chave recusada (401/403) é detectada no teste diário e o provedor sai do rodízio; o painel avisa em **Saúde**.

## Usar a porta única
O endereço e a chave aparecem na aba **IAs → Porta única de IA** (a chave `MBTAKE_API_KEY` é criada na primeira vez
que o agente liga). Só atende este computador.

```
curl http://127.0.0.1:8767/v1/chat/completions ^
  -H "Authorization: Bearer SUA_CHAVE" -H "Content-Type: application/json" ^
  -d "{\"model\":\"auto\",\"messages\":[{\"role\":\"user\",\"content\":\"Diga oi\"}]}"
```
```python
from openai import OpenAI
c = OpenAI(base_url="http://127.0.0.1:8767/v1", api_key="SUA_CHAVE")
print(c.chat.completions.create(model="auto:forte", messages=[{"role": "user", "content": "Diga oi"}]).choices[0].message.content)
```
- `model`: `auto` (qualquer), `auto:forte` (só fortes) ou o nome de uma vaga (`groq:openai/gpt-oss-120b`, ver `/v1/models`).
- `response_format: {"type": "json_object"}` liga o modo JSON. Sem streaming. A porta não guarda conversa: o histórico
  enviado vira o texto do pedido.
- Erros: 401 chave errada · 403 `Host` que não é local · 413 pedido grande · 503 todas no limite (com `Retry-After`).

## Termos de uso e várias contas
Planos gratuitos podem limitar uso comercial e usar seus dados para treino (veja o aviso de cada provedor no painel).
Somar limite com várias contas no mesmo provedor costuma ser proibido: confira as regras antes de cadastrar uma 2ª chave.

## Testes
`test_catalogo.py`, `test_descoberta.py`, `test_limites.py`, `test_roteador.py`, `test_llm_catalogo.py`,
`test_saude.py`, `test_painel_ias.py`, `test_porta.py`.
