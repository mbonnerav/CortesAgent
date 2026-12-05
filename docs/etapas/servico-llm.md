# Serviço de IA de texto (rodízio) — `cortes/servicos/llm.py`

**Camada:** serviços (fala com o mundo de fora). **Decisão:** [ADR-003](../decisoes/ADR-003-servico-de-ia-com-niveis.md).

## O que faz
É a única porta do agente para os modelos de texto (Groq, Cerebras, Gemini, OpenRouter). Quem precisa de IA
diz **o que perguntar** e **o nível** que precisa; o serviço escolhe o modelo, troca quando um esgota, e devolve
a resposta já em JSON junto com **qual modelo respondeu**.

```
IA.escolher_cortes ─┐
IA.revisar ─────────┼─► LLM.chat_json(sistema, usuario, nivel) ─► Resposta(dados, modelo)
IA.subtemas ────────┘          │                                       ou IAEsgotada(livre_em)
                               ├─ vagas(): provedor×modelo, na ordem do config.yaml
                               ├─ CotaDB: pausas e uso do dia (tabela ia_cota)
                               └─ cota.py: lê os cabeçalhos x-ratelimit-* do provedor
```

## Níveis
| Nível | Quem usa | Quais modelos |
|---|---|---|
| `forte` | escolher cortes, revisar, checar direitos autorais | só os que casam com `ia.modelos_fortes` |
| `qualquer` | subtemas, tendências, títulos de vídeo visual | fortes primeiro, depois os outros |

**Tarefa forte nunca cai para modelo fraco.** Sem forte livre → `IAEsgotada` → o agente não produz corte agora
(a fila continua postando) e tenta de novo no próximo ciclo.

## O que acontece em cada resposta do provedor
| Resposta | O serviço faz |
|---|---|
| 200 com JSON | registra uso (chamadas e tokens do dia); se o provedor avisa que a cota está quase no fim (menos de `reserva_tokens`), já pausa a vaga até a hora de renovação |
| 429 (limite) ou 5xx | pausa a vaga até o tempo que o provedor mandou (`retry-after` / `x-ratelimit-reset-*`), de 10 s a 24 h |
| 401/403 (chave recusada) | pausa o **provedor inteiro** por 24 h |
| 404 (modelo não existe) | pausa só a vaga por 24 h |
| 400 por `response_format` | repete sem `response_format` |
| 400 outro | conta; no 3º seguido pausa a vaga por 1 h |
| erro de conexão | pausa o provedor: 10 min se é local, 30 s se é na internet |
| 200 sem JSON | pausa a vaga 20 s |

Numa mesma chamada, uma vaga que falhou não é tentada de novo. Se a próxima vaga livre volta em até
`espera_max_s`, o serviço espera; senão levanta `IAEsgotada`.

## Configuração (`config.yaml`, bloco `ia`)
| Chave | Padrão | Para quê |
|---|---|---|
| `provedores` | — | ordem = prioridade; `chave: "${NOME}"` vem do `.env`; chave vazia = pulado; `modelos` vazio = descobre sozinho |
| `modelos_fortes` | gpt-oss-120b, gemini flash, llama 3.3 70b, qwen3 235b, deepseek | regex; o que casa é "forte" |
| `espera_max_s` | 120 | quanto o serviço aceita esperar uma vaga voltar |
| `reserva_tokens` | 3000 | troca antes de zerar a cota |

## Onde ver
- **Painel → IAs hoje:** cada vaga, ★ se é forte, livre ou "no limite até HH:MM", chamadas e tokens de hoje.
- **Painel → Saúde → IAs fortes:** aviso quando todas as fortes estão no limite.
- **Banco:** `dados/agente.db`, tabela `ia_cota`; cada corte grava em `cortes.ia_modelos` quem escolheu e quem revisou.
- **Log:** linha `Rodízio de IAs:` (`*` = forte) e `⏳ IAs fortes esgotadas até HH:MM`.

## Testes
`testes/test_cota.py`, `test_cota_db.py`, `test_llm.py`, `test_ia_niveis.py`, `test_config_ia.py`.
