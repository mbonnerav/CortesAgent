# Painel — `cortes/painel/` (abra http://localhost:8765)

**Camada:** entradas (quem comanda o agente). **Decisão:** [ADR-004](../decisoes/ADR-004-painel-reescrito.md).

## Como está organizado
| Arquivo | Papel |
|---|---|
| `painel.py` (raiz) | só liga o servidor |
| `cortes/painel/servidor.py` | HTTP; tabela `ROTAS`: `GET /api/<nome>` → método de `Dados` |
| `cortes/painel/dados.py` | tudo que o painel **lê** (nunca muda nada) |
| `cortes/painel/acoes.py` | tudo que o painel **muda**: `POST /api/acao {"acao": "...", ...}` → método `a_<acao>` |
| `cortes/painel/etapa.py` | descobre a etapa atual da linha de produção lendo o log |
| `cortes/painel/config_editor.py` | campos editáveis do `config.yaml`, limites e validação |
| `cortes/painel/resultados.py` | views por IA e séries |
| `cortes/painel/static/painel.html` | a tela (HTML + CSS + JS num arquivo, sem build) |

Quer uma tela nova? Leitura → método em `Dados` + linha em `ROTAS`. Comando → método `a_nome` em `Acoes`. Campo de configuração → uma linha em `CAMPOS`.

## Abas
| Aba | Para quê |
|---|---|
| Topo (sempre visível) | agente rodando ou parado · **Produzir** · **Postar** · **Aprovar antes** · Postar agora · Reiniciar |
| Agora | a esteira com a etapa acesa, números do dia, próximo post, linha do dia, saúde, pedir corte |
| Fila | assistir, aprovar, editar título e legenda, primeiro da fila, postar agora, descartar (pede confirmação) |
| Resultados | totais, média por tema, por horário, por IA, séries Parte 1/2/3, últimos posts com link |
| Assuntos | ligar/desligar tema, adicionar, desligar todos fora do foco |
| IAs | cota de cada vaga hoje e quais provedores têm chave |
| Configurações | 26 campos do `config.yaml` com limites; só salva o que mudou; guarda a versão anterior em `tmp\config.anterior.yaml` |
| Registro | log filtrado por etapa e "só o importante" |

## Ações (`POST /api/acao`)
`producao`, `postagem` (`ligado`), `postar_agora` (`id` opcional), `reiniciar`, `aprovar`, `aprovar_todos`, `priorizar`,
`descartar` (move o vídeo para `descartados\`), `foi_postado`, `voltar_fila` (ver ADR-006), `editar` (`titulo`, `legenda`), `cortar_link`, `tema_ativo`, `tema_add`,
`temas_fora_do_foco`, `config` (`mudancas: {"tiktok.max_posts_por_dia": 4, ...}`).

## Como o agente recebe os comandos
Produzir/Postar/Postar agora/pedidos: tabela `estado` do banco, lida a cada ciclo. Configurações: `config.yaml`, relido
a cada ciclo (os campos marcados "precisa reiniciar" só valem depois de Reiniciar). Reiniciar: arquivo `REINICIAR.flag`.
O agente reinicia o painel sozinho quando algum arquivo de `cortes/painel/` ou o `painel.py` muda.

## Testes
`testes/test_painel_etapa.py` (linhas reais do log), `test_painel_config.py`, `test_painel_resultados.py`,
`test_painel_dados.py` (contra uma cópia dos bancos reais em `testes/dados_amostra/`, que fica fora do Git).

## Alertas, agenda, evolução, busca e backup
- **Alertas** (faixa no topo de toda aba): tudo que não está "ok" na Saúde, mais cortes em `verificar`, `falhou` e `revisao`. Erros vêm antes de avisos; cada um tem botão **Ver** para a aba certa. `/api/alertas`.
- **Agenda dos próximos dias** (aba Agora): horários previstos pela mesma regra do agente (janela, máximo por dia, intervalo) com o corte que sairia em cada um. `/api/agenda`.
- **Views por dia** (aba Resultados, 30 dias) e **busca** nos últimos posts, com **Baixar CSV**.
- **Backup** (aba Configurações): copia `agente.db`, `cortes.db` e `config.yaml` para `backups/` (14 mais novos). O `.env` fica de fora. `backups/` está no `.gitignore`.
