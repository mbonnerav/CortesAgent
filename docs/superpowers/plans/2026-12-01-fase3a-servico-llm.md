# Fase 3a — Serviço de IA (rodízio): Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tirar o rodízio de IAs de dentro do `ia.py` e transformá-lo num serviço próprio (`cortes/servicos/llm.py`), que escolhe o modelo pelo nível que a tarefa exige, lê a cota restante que o provedor informa, lembra das pausas depois de reiniciar e registra qual IA decidiu cada corte.

**Architecture:** Primeiro serviço da camada "serviços" do design (§4.1). `LLM.chat_json()` é a única porta para os modelos de texto; `IA` (regras de prompt) passa a chamá-la. O estado das cotas mora numa tabela nova `ia_cota` do banco atual (`dados/agente.db`), por trás de uma classe `CotaDB`, para a fase 2 poder trocar o banco sem mexer no serviço. A transcrição (Whisper/Groq áudio) fica fora desta fase.

**Tech Stack:** Python 3.12, `requests`, SQLite (via `cortes/db.py`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-reestruturacao-design.md` (§3 regra de ouro, §4.1 camadas, §5 fase 3) + as melhorias aprovadas na conversa de 01/12: prioridade por tarefa, esperar em vez de usar modelo fraco, cota persistida, modelo registrado por corte, cota no painel, sem freellmapi.

## Global Constraints

- Comportamento do canal igual, com uma única exceção intencional: **corte não é escolhido nem aprovado por modelo fraco.** Se não há modelo forte livre, a produção espera.
- Nenhuma chave em log, painel ou banco (a tabela `ia_cota` guarda o nome do provedor, nunca a chave).
- Tudo que o serviço precisa do mundo de fora (HTTP, relógio, banco) entra por parâmetro, para os testes rodarem sem internet.
- Os nomes `IA.escolher_cortes`, `IA.revisar`, `IA.subtemas`, `IA.curar_tendencias`, `IA.checar_bloqueio` e `IA.titulo_visual` continuam com as mesmas assinaturas (o `agente.py` e as ferramentas chamam por esses nomes).

## Review Focus

1. **Cota diária esgotada de manhã:** a vaga deve dormir até o horário de renovação informado pelo provedor (horas), e não voltar a cada 15 min. Teste na Task 1 (`test_pausa_respeita_retry_after_longo`).
2. **Reinício do agente com uma vaga pausada:** a pausa continua valendo. Teste na Task 2 (`test_pausa_sobrevive_a_nova_instancia`).
3. **Todos os modelos fortes pausados durante um corte:** o corte não é aprovado por um modelo fraco, e a fonte não é marcada como "erro", para ser tentada de novo depois. Teste na Task 4.
4. **Erro 400 por causa do pedido:** não remove o modelo de vez; três 400 seguidos pausam por 1h. Teste na Task 3.
5. **Provedor sem chave no `.env`:** é ignorado em silêncio, como hoje com `chave: ""`. Teste na Task 3.

---

### Task 1: Ler os cabeçalhos de cota dos provedores

**Files:**
- Create: `cortes/servicos/__init__.py`, `cortes/servicos/cota.py`
- Test: `testes/test_cota.py`

**Interfaces:**
- Produces: `segundos(txt: str | None) -> float | None`. Aceita `"7.66s"`, `"2m59.56s"`, `"1h2m3s"`, `"450ms"`, `"30"` (número puro = segundos), `None`/lixo → `None`.
- Produces: `pausa_apos_limite(headers: dict, agora: float) -> float`. Retorna o instante até quando pausar depois de um 429: o maior entre `retry-after`, `x-ratelimit-reset-requests` e `x-ratelimit-reset-tokens`; sem nenhum, 60 s; mínimo 10 s; máximo 24 h.
- Produces: `pausa_preventiva(headers: dict, agora: float, reserva_tokens: int) -> float | None`. Depois de um sucesso: se `x-ratelimit-remaining-requests == 0`, pausa até o reset de requests; se `x-ratelimit-remaining-tokens < reserva_tokens`, pausa até o reset de tokens; senão `None`. Cabeçalhos com nomes em qualquer caixa.

- [ ] **Step 1: Testes que falham:** `test_segundos_formatos` (os 5 formatos acima: 7.66, 179.56, 3723, 0.45, 30.0) · `test_segundos_invalido` (None, "", "abc" → None) · `test_pausa_respeita_retry_after_longo` (`{"retry-after": "7200"}` → agora+7200) · `test_pausa_usa_o_maior` (`retry-after: 5`, `x-ratelimit-reset-tokens: 2m` → agora+120) · `test_pausa_padrao_e_limites` (`{}` → agora+60; `retry-after: 1` → agora+10; `retry-after: 999999` → agora+86400) · `test_preventiva_tokens` (`remaining-tokens: 500`, `reset-tokens: 30s`, reserva 3000 → agora+30) · `test_preventiva_requests` (`remaining-requests: 0`, `reset-requests: 1m` → agora+60) · `test_preventiva_folga` (`remaining-tokens: 90000` → None) · `test_headers_maiusculos`
- [ ] **Step 2: Rodar** `python3 -m pytest testes/test_cota.py -q` → FAIL (módulo não existe)
- [ ] **Step 3: Implementar** com uma regex `(\d+(?:\.\d+)?)(ms|h|m|s)` somando as partes
- [ ] **Step 4: Rodar** → PASS
- [ ] **Step 5: Commit** `fase 3a / task 1: leitura de cabeçalhos de cota`

### Task 2: Estado das cotas persistido no banco

**Files:**
- Create: `cortes/servicos/cota_db.py`
- Modify: `cortes/db.py` (SCHEMA ganha a tabela `ia_cota`)
- Test: `testes/test_cota_db.py`

**Interfaces:**
- Consumes: `DB(path)` de `cortes/db.py` (`q`, `x`)
- Produces: tabela `ia_cota(vaga TEXT PRIMARY KEY, prov TEXT, modelo TEXT, pausa_ate REAL DEFAULT 0, motivo TEXT, erros_400 INTEGER DEFAULT 0, usos_dia INTEGER DEFAULT 0, tokens_dia INTEGER DEFAULT 0, dia TEXT)`. `vaga` = `"prov:modelo"`.
- Produces: `class CotaDB(db: DB, hoje: Callable[[], str])` com:
  - `pausa_ate(vaga) -> float` (0 se não existe)
  - `pausar(vaga, ate: float, motivo: str) -> None`
  - `registrar_uso(vaga, prov, modelo, tokens: int) -> None` (zera `usos_dia`/`tokens_dia` quando `dia` != `hoje()`; zera `erros_400`)
  - `registrar_400(vaga) -> int` (devolve o total seguido)
  - `resumo() -> list[dict]` (`vaga, prov, modelo, pausa_ate, motivo, usos_dia, tokens_dia`), para o painel

- [ ] **Step 1: Testes que falham:** `test_pausa_sobrevive_a_nova_instancia` (pausa com um `CotaDB`, lê com outro sobre o mesmo arquivo) · `test_uso_acumula_no_dia` · `test_uso_zera_no_dia_seguinte` (`hoje` trocando de "2026-12-01" para "2026-12-02") · `test_400_conta_e_zera_com_sucesso` · `test_resumo_sem_chave` (nenhum campo contém a string da chave usada no teste)
- [ ] **Step 2: Rodar** → FAIL
- [ ] **Step 3: Implementar** (UPSERT com `INSERT … ON CONFLICT(vaga) DO UPDATE`)
- [ ] **Step 4: Rodar** → PASS, com a suíte inteira
- [ ] **Step 5: Commit** `fase 3a / task 2: cotas persistidas (ia_cota)`

### Task 3: O serviço `LLM` (rodízio com níveis)

**Files:**
- Create: `cortes/servicos/llm.py`
- Test: `testes/test_llm.py`

**Interfaces:**
- Consumes: `cota.pausa_apos_limite`, `cota.pausa_preventiva` (Task 1); `CotaDB` (Task 2)
- Produces:
  - `class IAEsgotada(RuntimeError)` com atributo `livre_em: float` (quando a primeira vaga elegível volta)
  - `@dataclass Resposta: dados: dict; modelo: str` (`"prov:modelo"`)
  - `class LLM(cfg: dict, cota: CotaDB, post=requests.post, get=requests.get, agora=time.time, dormir=time.sleep)`
  - `LLM.vagas() -> list[dict]` (`prov, url, chave, modelo, forte: bool`), na ordem do `config.yaml`, sem provedores com chave vazia; `groq` usa `groq_api_key` quando não tem `chave`; `modelos` vazio → descobre por `GET /models` como hoje (`_descobrir_modelos`, movido do `ia.py`)
  - `LLM.chat_json(sistema: str, usuario: str, temp: float = 0.4, nivel: str = "forte") -> Resposta`. `nivel="forte"` só usa vagas com `forte=True`; `nivel="qualquer"` usa todas, fortes primeiro.
- Regras (valores exatos):
  - `forte` = o modelo casa com algum regex de `cfg["ia"]["modelos_fortes"]` (padrão `["gpt-oss-120b", "gemini-[\\d.]+-flash$", "llama-3\\.3-70b", "qwen3.*235b", "deepseek"]`)
  - 429 ou ≥500 → `cota.pausar(vaga, pausa_apos_limite(...), "limite")`, tenta a próxima
  - sucesso → `registrar_uso` com `usage.total_tokens`; se `pausa_preventiva(...)` → `pausar(…, "cota quase no fim")`
  - erro de conexão → pausa o **provedor inteiro**: 600 s se a URL é local (`127.0.0.1`/`localhost`), 30 s se não
  - 401/403 → pausa o provedor inteiro por 24 h, motivo `"chave recusada"`
  - 404 → pausa a vaga por 24 h, motivo `"modelo não existe"`
  - 400 com `response_format` no texto → repete sem `response_format` (como hoje); outro 400 → `registrar_400`; no 3º seguido, pausa 1 h
  - JSON inválido na resposta → pausa a vaga 20 s
  - nenhuma vaga livre → dorme até a primeira livre **só se** isso for ≤ `cfg["ia"]["espera_max_s"]` (padrão 120); senão `raise IAEsgotada(livre_em)`
  - `gpt-oss` na Groq recebe `reasoning_effort: "low"` (como hoje)
  - log de troca no formato atual: `"IA %s no limite — trocando de modelo"` / `"… fora do ar …"`, sem a chave

- [ ] **Step 1: Testes que falham** (`post`/`get` falsos, relógio falso, `dormir` que avança o relógio, `CotaDB` em arquivo temporário):
  `test_forte_nao_usa_modelo_fraco` · `test_qualquer_cai_para_fraco` · `test_429_pausa_e_troca` · `test_pausa_persistida_pula_vaga_no_reinicio` · `test_preventiva_troca_antes_do_limite` · `test_conexao_local_pausa_provedor_10min` · `test_401_pausa_provedor_24h` · `test_404_pausa_so_a_vaga` · `test_400_tres_vezes_pausa_1h` · `test_400_response_format_repete_sem` · `test_sem_chave_ignorado` · `test_esgotada_quando_espera_longa` (todas as fortes pausadas por 2 h → `IAEsgotada` com `livre_em` certo, sem dormir) · `test_espera_curta_dorme_e_tenta` (pausa de 30 s → dorme 30 s e responde) · `test_resposta_traz_modelo` · `test_json_dentro_de_texto` (`"ok {\"a\":1} fim"` → `{"a":1}`)
- [ ] **Step 2: Rodar** → FAIL
- [ ] **Step 3: Implementar**
- [ ] **Step 4: Rodar** → PASS, com a suíte inteira
- [ ] **Step 5: Commit** `fase 3a / task 3: serviço LLM com níveis e cota`

### Task 4: Ligar o serviço no agente

**Files:**
- Modify: `cortes/ia.py` (`IA.__init__` cria `self.llm`; `_chat_json`, `_pool` e `_descobrir_modelos` saem; cada chamada passa `nivel`)
- Modify: `cortes/db.py` (coluna nova `ia_modelos TEXT` na lista de `ALTER TABLE`)
- Modify: `agente.py` (`IA(cfg, db)`; `IAEsgotada` tratada em `produzir`/`processar_fonte`; grava `ia_modelos`; o revisor indisponível **não aprova mais** por nota ≥ 8)
- Modify: `cortes/serie.py` (`gerar_proxima` repassa `IAEsgotada` em vez de descartar a parte)
- Modify: `cortar_video.py`, `testar_cortes.py`, `avaliar_revisor.py` (`IA(cfg, db)`; sem `db` → `CotaDB` em memória)
- Test: `testes/test_ia_niveis.py`

**Interfaces:**
- Consumes: `LLM`, `Resposta`, `IAEsgotada` (Task 3)
- Produces: `IA(cfg: dict, db: DB | None = None)`; `IA.ultimas: dict[str, str]` (tarefa → `"prov:modelo"`); `escolher_cortes` põe `c["ia"]` em cada corte; `revisar` devolve `"ia"` no dict.
- Níveis: `escolher_cortes`, `revisar` (as duas chamadas) e `checar_bloqueio` → `"forte"`; `subtemas`, `curar_tendencias`, `titulo_visual`, `revisar_v1` → `"qualquer"`.
- `ia_modelos` = JSON `{"escolha": "...", "revisao": "..."}`.
- Em `processar_fonte`, `IAEsgotada` → apaga a linha da fonte em `fontes` (para tentar de novo), loga `"⏳ IAs fortes esgotadas até HH:MM — produção espera"` e relança; `produzir` captura e retorna; o loop segue postando a fila.

- [ ] **Step 1: Testes que falham** (LLM falso injetado): `test_escolher_usa_nivel_forte` · `test_subtemas_usa_qualquer` · `test_revisar_retorna_modelo` · `test_revisor_esgotado_propaga` (`IA.revisar` deixa `IAEsgotada` subir) · `test_ia_sem_db_funciona`
- [ ] **Step 2: Rodar** → FAIL
- [ ] **Step 3: Implementar** as mudanças nos arquivos listados
- [ ] **Step 4: Rodar** → PASS + suíte inteira + `ast.parse` de todos os `.py`
- [ ] **Step 5: Commit** `fase 3a / task 4: agente usa o serviço LLM`

### Task 5: Configuração, painel e documentação

**Files:**
- Modify: `config.yaml` (sai o bloco `freellmapi`; entram `ia.modelos_fortes`, `ia.espera_max_s: 120`, `ia.reserva_tokens: 3000`; Cerebras com `modelos: ["gpt-oss-120b"]`)
- Modify: `painel.py` (rota `GET /api/ia` → `CotaDB.resumo()` com `pausa_ate` formatada) e `painel.html` (bloco "IAs hoje": vaga, usos, tokens, status/até quando)
- Create: `docs/etapas/servico-llm.md` (o que faz, entrada/saída, regras da tabela da Task 3, configurações, como ler o bloco do painel)
- Create: `docs/decisoes/ADR-003-servico-de-ia-com-niveis.md`
- Modify: `docs/README.md` (ADR-003, status da fase, `FREELLMAPI_KEY` removida)
- Modify: `.env.exemplo` via `ferramentas/extrair_segredos.py` (sai `FREELLMAPI_KEY` de `NOMES`)

- [ ] **Step 1:** teste `test_config_real_carrega_e_tem_fortes` (o `config.yaml` do repo carrega e `LLM(cfg, …).vagas()` com um `.env` de teste marca `groq:openai/gpt-oss-120b` como forte e `groq:openai/gpt-oss-20b` como fraco)
- [ ] **Step 2:** editar o config → PASS
- [ ] **Step 3:** painel + docs + ADR
- [ ] **Step 4: Commit** `fase 3a / task 5: config, painel e docs do serviço de IA`

### Task 6: Implantar e verificar no PC

- [ ] **Step 1:** esperar o agente ficar entre renderizações (log sem `[render]` aberto)
- [ ] **Step 2:** enviar os arquivos para `D:\CortesAgent` e criar `REINICIAR.flag`
- [ ] **Step 3:** stage do log depois de ~2 min. Esperado: `Agente de cortes v2 iniciado`, nenhum `Traceback`, e na primeira chamada de IA uma linha `Rodízio de IAs:` sem `freellmapi`
- [ ] **Step 4:** stage de `dados\agente.db`: a tabela `ia_cota` existe e tem linhas depois da primeira escolha de corte
- [ ] **Step 5:** commit no PC (fica pendente até existir um commit automático; ver ledger da fase 0)
