# Porta única de IA — Plano de implementação

> **Para quem executa:** use superpowers:executing-plans (ou subagent-driven-development). Os passos usam caixas `- [ ]`.

**Meta:** o agente descobre e reveza sozinho os modelos gratuitos de todos os provedores que tiverem chave, e uma porta local com a interface da OpenAI e uma chave única expõe o mesmo rodízio.

**Arquitetura:** camadas novas em `cortes/servicos/` por cima do `llm.py` atual: catálogo (dados) → descoberta de modelos → limites por chave → roteador. O `LLM` passa a montar suas vagas com elas, mantendo a API `chat_json(sistema, usuario, temp, nivel)`. A porta HTTP é só outra entrada para o mesmo `LLM`.

**Tecnologia:** Python 3.12, SQLite, `requests`, `http.server` da biblioteca padrão, pytest. Nenhuma dependência nova.

**Spec:** `docs/superpowers/specs/2026-12-06-porta-unica-de-ia-design.md`

## Restrições globais

- `venv\Scripts\python.exe -m pytest testes -q` verde ao fim de **cada** tarefa (hoje: 153 passam, 13 pulados).
- Segredos só no `.env` (ADR-002). Chave nunca em log, em resposta HTTP, no painel (inteira) ou em teste commitado.
- Tarefa de nível `forte` nunca usa modelo fraco (ADR-003). Sem vaga forte livre → `IAEsgotada`.
- Sem chave nova cadastrada, o comportamento atual não muda.
- Nada de Node, de processo extra ou de dependência nova. Tudo no disco D:.
- Valores do catálogo (limites, contexto, termos) são **conferidos na página oficial do provedor** no momento da construção e levam `verificado_em`. Nada de memória.
- O agente roda em produção: depois de cada tarefa que mude o agente, `REINICIAR.flag` e conferir no log que voltou sem `Traceback`.
- Commits pequenos, mensagem em português, terminando com `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Foco da revisão

1. Pedido maior que o contexto de todos os modelos do nível → erro claro (`PedidoGrande`), nunca espera infinita nem 400 repetido.
2. Provedor devolve `/models` vazio, quebrado ou fora do formato → usa os modelos do catálogo/config, não derruba o agente.
3. Valor de chave com espaço, aspas ou CRLF no `.env` → lido limpo; valor com quebra de linha enviado pelo painel → recusado (injeção de linha no `.env`).
4. Porta HTTP com JSON inválido, sem `Authorization`, com chave errada ou `Host` estranho → 400/401/403, nunca 500 e nunca mostra chave.
5. Todas as vagas de um provedor pausadas por 401 → o provedor some do rodízio e aparece como "chave recusada" no painel, sem tentar de novo a cada chamada.

## Mapa de arquivos

| Arquivo | Papel |
|---|---|
| `cortes/servicos/catalogo_ia.yaml` | dados: um bloco por provedor gratuito |
| `cortes/servicos/catalogo.py` | lê o catálogo (`Provedor`, `carregar_catalogo`, `catalogo_velho`) |
| `cortes/servicos/descoberta.py` | pergunta os modelos ao provedor e guarda por um dia (`ModelosDB`) |
| `cortes/servicos/limites.py` | estimativa de tokens e contadores por vaga (`Limites`) |
| `cortes/servicos/roteador.py` | vaga, pontuação, ordenação (`Desempenho`, `ordenar`, `cabe`) |
| `cortes/servicos/llm.py` | passa a montar vagas com as peças acima |
| `cortes/servicos/saude.py` | teste diário de cada chave |
| `cortes/servicos/porta.py` | servidor HTTP `/v1` |
| `cortes/db.py` | tabelas novas: `ia_modelos`, `ia_uso`, `ia_resultado` |
| `cortes/painel/*` | aba IAs: assistente de chaves, saúde, qualidade |

---

### Tarefa 1: Catálogo de provedores

**Arquivos:** criar `cortes/servicos/catalogo.py`, `cortes/servicos/catalogo_ia.yaml`, `testes/test_catalogo.py`.

**Interfaces — produz:**
```python
@dataclass(frozen=True)
class Provedor:
    nome: str; url: str; env: str            # env = base do nome da variável no .env, ex. "GROQ_API_KEY"
    link_chave: str; aviso: str; verificado_em: str   # "AAAA-MM-DD"
    gratis_regex: str | None                 # só ids que casam são gratuitos (ex. r":free$" no OpenRouter)
    modelos_fixos: tuple[str, ...]           # usados quando o provedor não lista modelos
    contexto_padrao: int | None
    limites: dict                            # chaves opcionais: rpm, rpd, tpm, tpd
def carregar_catalogo(caminho: Path | None = None) -> dict[str, Provedor]   # padrão: o yaml ao lado
def catalogo_velho(cat: dict[str, Provedor], hoje: str, dias: int = 60) -> list[str]  # nomes vencidos
```

- [ ] **Passo 1: pesquisar e registrar.** Para cada candidato (Groq, Cerebras, Google Gemini, OpenRouter, Mistral, NVIDIA, GitHub Models, Cloudflare Workers AI) abrir a página oficial de planos/limites e anotar: endereço da API no formato OpenAI, nome da variável, link para criar a chave, se lista `/models`, como reconhecer os gratuitos, limites do plano grátis, contexto máximo e restrições de uso (comercial, treino com seus dados). Provedor que **não** fala o formato OpenAI fica de fora. Colocar o que ficou e o que saiu, com o motivo, em `docs/etapas/porta-unica-ia.md` (seção "Provedores").
- [ ] **Passo 2: escrever os testes.** `test_catalogo_real_carrega` (o yaml do projeto carrega, todo provedor tem `url` começando com `https://`, `env` terminando em `_API_KEY` e `verificado_em` no formato data); `test_catalogo_velho_lista_so_os_vencidos` (hoje `2026-12-06`, um com `2026-12-01` e outro com `2026-08-01` → só o segundo); `test_provedor_sem_campo_obrigatorio_da_erro_claro` (yaml sem `url` → `ValueError` com o nome do provedor).
- [ ] **Passo 3: rodar e ver falhar** (`pytest testes/test_catalogo.py -q` → erro de import).
- [ ] **Passo 4: implementar** `catalogo.py` e preencher `catalogo_ia.yaml` com os provedores do passo 1.
- [ ] **Passo 5: rodar a suíte inteira** — verde.
- [ ] **Passo 6: commit** `catalogo de provedores gratuitos`.

---

### Tarefa 2: Descoberta de modelos

**Arquivos:** criar `cortes/servicos/descoberta.py`, `testes/test_descoberta.py`; modificar `cortes/db.py` (tabela `ia_modelos(prov TEXT, modelo TEXT, contexto INTEGER, visto REAL, PRIMARY KEY(prov, modelo))`).

**Interfaces — consome:** `Provedor` (Tarefa 1). **Produz:**
```python
@dataclass(frozen=True)
class ModeloInfo: id: str; contexto: int | None
def descobrir(prov: Provedor, chave: str, get=requests.get) -> list[ModeloInfo]
class ModelosDB:
    def __init__(self, db, agora=time.time)
    def salvar(self, prov: str, modelos: list[ModeloInfo]) -> None
    def ler(self, prov: str, max_idade_s: int = 86400) -> list[ModeloInfo] | None   # None = vazio ou velho
```

- [ ] **Passo 1: testes** (com `get` falso): `test_filtra_gratuitos_pelo_regex` (OpenRouter com `a:free` e `b` → só `a:free`); `test_le_contexto_do_provedor` (campos `context_length` ou `context_window`, o que vier); `test_resposta_quebrada_cai_nos_modelos_fixos` (JSON inválido, lista vazia e erro de rede → `modelos_fixos` do catálogo); `test_cache_de_um_dia` (`ler` devolve o salvo e devolve `None` depois de 86401 s); `test_sem_modelos_fixos_e_sem_resposta_devolve_lista_vazia`.
- [ ] **Passo 2: rodar e ver falhar.**
- [ ] **Passo 3: implementar** `descobrir` (nunca levanta exceção) e `ModelosDB`; criar a tabela no `SCHEMA` de `db.py`.
- [ ] **Passo 4: suíte inteira verde.**
- [ ] **Passo 5: commit** `descoberta de modelos por provedor`.

---

### Tarefa 3: Limites por chave e estimativa de tokens

**Arquivos:** criar `cortes/servicos/limites.py`, `testes/test_limites.py`; modificar `cortes/db.py` (tabela `ia_uso(vaga TEXT, ts REAL, tokens INTEGER)` com índice em `(vaga, ts)`).

**Interfaces — produz:**
```python
def estimar_tokens(sistema: str, usuario: str, saida_max: int = 1500) -> int   # (len(sistema)+len(usuario))/3, arredondado para cima, + saida_max
class Limites:
    def __init__(self, db, agora=time.time)
    def registrar(self, vaga: str, tokens: int) -> None        # apaga linhas com mais de 24 h
    def uso(self, vaga: str) -> dict                           # {"rpm","tpm","rpd","tpd"} nas janelas de 60 s e 24 h
    def tem_folga(self, vaga: str, limites: dict, tokens: int) -> bool
```
`tem_folga` é `True` quando **cada** limite informado (`rpm`, `tpm`, `rpd`, `tpd`) comporta mais uma chamada com `tokens`; limite ausente = sem limite.

- [ ] **Passo 1: testes:** `test_estimativa_cresce_com_o_texto`; `test_folga_por_minuto_e_volta_depois_de_60s`; `test_folga_por_dia`; `test_limite_ausente_nao_bloqueia`; `test_registrar_apaga_o_que_passou_de_24h`; `test_vagas_diferentes_nao_se_misturam`.
- [ ] **Passo 2: rodar e ver falhar.**
- [ ] **Passo 3: implementar.** Janela deslizante contando linhas de `ia_uso`.
- [ ] **Passo 4: suíte verde.**
- [ ] **Passo 5: commit** `contadores de limite por chave`.

---

### Tarefa 4: Roteador integrado ao LLM

**Arquivos:** criar `cortes/servicos/roteador.py`, `testes/test_roteador.py`, `testes/test_llm_catalogo.py`; modificar `cortes/servicos/llm.py`, `cortes/db.py` (tabela `ia_resultado(vaga TEXT, ts REAL, ok INTEGER, ms INTEGER)`), `config.yaml` (bloco `ia`: `prioridade: [cerebras, groq, gemini, openrouter]`, ordem de preferência; o que não está na lista vai para o fim).

**Interfaces — consome:** `Provedor`, `ModelosDB`, `descobrir`, `Limites`, `estimar_tokens`. **Produz:**
```python
@dataclass
class Vaga: prov: str; url: str; chave: str; modelo: str; forte: bool
            contexto: int | None; prioridade: int; limites: dict
class PedidoGrande(RuntimeError): ...        # em llm.py; nenhum modelo do nível comporta o pedido
class Desempenho:
    def __init__(self, db)
    def registrar(self, vaga: str, ok: bool, ms: int) -> None
    def pontuacao(self, vaga: str) -> float   # 0..1: taxa de acerto das últimas 20 chamadas, menos 0,1 se a mediana passar de 20 s; sem histórico = 0,5
def cabe(vaga: Vaga, tokens: int) -> bool    # contexto desconhecido = cabe
def ordenar(vagas: list[Vaga], desempenho: Desempenho) -> list[Vaga]   # prioridade crescente; empate: maior pontuação
```
`LLM.__init__` ganha parâmetros opcionais `limites=None, desempenho=None, modelos_db=None, catalogo=None` (padrões criados a partir do `cota.db`).

Montagem de vagas (`LLM.vagas()`): (1) para cada provedor do catálogo, ler chaves do `.env`/ambiente — `ENV`, `ENV_2`, `ENV_3`… (vaga de `_2` usa o nome `prov#2`); (2) modelos = `ModelosDB.ler` ou `descobrir` + `salvar`; (3) provedores de `ia.provedores` do `config.yaml` **sobrepõem** o catálogo de mesmo nome (comportamento de hoje, com os mesmos testes); (4) `forte` pelo mesmo `ia.modelos_fortes`; (5) `prioridade` pela lista do config.

`chat_json`: calcula `tokens = estimar_tokens(...)`; elegíveis = do nível, que `cabem` e têm `tem_folga`; se há vagas do nível mas **nenhuma** comporta o pedido → `PedidoGrande`; vagas sem folga contam como "ocupadas até o minuto seguinte" (espera curta, não 429). Depois de cada chamada: `Limites.registrar` com `usage.total_tokens` (ou a estimativa) e `Desempenho.registrar`.

- [ ] **Passo 1: testes do roteador:** `test_ordena_por_prioridade`; `test_empate_vai_para_quem_acertou_mais`; `test_pontuacao_sem_historico_e_neutra`; `test_cabe_respeita_contexto_e_aceita_desconhecido`.
- [ ] **Passo 2: testes do LLM com catálogo** (HTTP, relógio e banco falsos, como em `test_llm.py`): `test_cadastrar_chave_nova_cria_vagas_sozinho`; `test_vaga_que_nao_cabe_e_pulada`; `test_pedido_grande_demais_levanta_PedidoGrande`; `test_chave_sem_folga_no_minuto_vai_para_outra_sem_chamar_o_provedor`; `test_config_antigo_continua_igual` (o bloco `ia.provedores` atual produz as mesmas vagas); `test_chave_recusada_401_tira_o_provedor_do_rodizio`; `test_segunda_chave_do_mesmo_provedor_vira_vaga_propria`.
- [ ] **Passo 3: rodar e ver falhar.**
- [ ] **Passo 4: implementar** `roteador.py` e as mudanças em `llm.py`, sem mexer no tratamento de erros HTTP que já existe.
- [ ] **Passo 5: suíte inteira verde** (os testes antigos de `test_llm.py` e `test_ia_niveis.py` não podem mudar).
- [ ] **Passo 6: `ia.py` captura `PedidoGrande`** e a trata como falha da etapa (log claro), não como espera.
- [ ] **Passo 7: commit; `REINICIAR.flag`; conferir no log a linha `Rodízio de IAs:` e nenhum `Traceback`.**

---

### Tarefa 5: Saúde das chaves e alertas

**Arquivos:** criar `cortes/servicos/saude.py`, `testes/test_saude.py`; modificar `agente.py` (uma chamada a cada 24 h no loop, junto das outras `a_cada`), `cortes/painel/dados.py` (`saude()`).

**Interfaces — produz:**
```python
def testar_chave(prov: Provedor | dict, chave: str, post=requests.post, get=requests.get) -> dict
    # {"ok": bool, "estado": "valida"|"recusada"|"sem_rede"|"limite", "detalhe": str}; 1 chamada barata (lista de modelos; se o provedor não lista, 1 chat de 1 token)
def verificar_todas(llm, db, agora=time.time) -> None   # grava em estado "saude_chaves": {vaga_prov: {estado, quando}}
```

- [ ] **Passo 1: testes:** `test_401_vira_recusada`; `test_rede_fora_vira_sem_rede_e_nao_marca_recusada`; `test_429_vira_limite_e_nao_recusada`; `test_chave_nunca_aparece_no_detalhe`; `test_verificar_todas_grava_estado`.
- [ ] **Passo 2: rodar e ver falhar → implementar → suíte verde.**
- [ ] **Passo 3: `dados.saude()`** acrescenta: "Chaves de IA" (aviso se alguma recusada, com o nome do provedor) e "IAs fortes" (já existe; mantém). Teste em `test_painel_dados.py` com estado de saúde falso.
- [ ] **Passo 4: commit; `REINICIAR.flag`; conferir o log.**

---

### Tarefa 6: Aba IAs — assistente de chaves e qualidade por modelo

**Arquivos:** modificar `cortes/config.py` (`gravar_env(base, nome, valor)`), `cortes/painel/acoes.py`, `cortes/painel/dados.py`, `cortes/painel/servidor.py` (rota), `cortes/painel/static/painel.html`; testes em `testes/test_painel_ias.py` e `testes/test_config.py`.

**Interfaces — produz:**
```python
# cortes/config.py
def gravar_env(base, nome: str, valor: str) -> None   # ValueError se valor tiver \r, \n ou estiver vazio, ou se nome não casar [A-Z][A-Z0-9_]*
# Acoes
def a_chave_salvar(self, d)   # {"provedor": "groq", "valor": "...", "indice": 1} -> grava ENV ou ENV_N no .env; {"ok":True,"msg":...}
def a_chave_testar(self, d)   # {"provedor": "groq"} -> usa saude.testar_chave; nunca devolve a chave
# Dados
def ias(self) -> dict   # ganha "catalogo": [{nome, link_chave, aviso, verificado_em, velho, estado_chave, chaves, modelos, usos_dia}] e "qualidade": por_ia(...)
```

- [ ] **Passo 1: testes:** `test_gravar_env_preserva_as_outras_linhas_e_comentarios`; `test_gravar_env_recusa_quebra_de_linha_aspas_estranhas_e_nome_ruim`; `test_chave_salvar_nao_devolve_o_valor`; `test_ias_mostra_provedor_sem_chave_com_link`; `test_ias_marca_catalogo_velho`; `test_ias_nunca_contem_a_chave` (varre o JSON inteiro atrás do valor).
- [ ] **Passo 2: rodar e ver falhar → implementar → suíte verde.**
- [ ] **Passo 3: tela:** cartão por provedor (estado da chave: sem chave / válida / recusada, link "criar chave grátis", campo para colar a chave, botão **Testar**, modelos descobertos, uso e limite do dia); tabela "Qualidade por modelo" (o que `por_ia` já calcula: cortes, média de views). Conferir a sintaxe do JavaScript com `D:\nodejs\node.exe --check`.
- [ ] **Passo 4: commit; o agente reinicia o painel sozinho.**

---

### Tarefa 7: Porta HTTP com chave única

**Arquivos:** criar `cortes/servicos/porta.py`, `testes/test_porta.py`; modificar `agente.py` (sobe a porta em uma thread, como o painel remoto pretendia), `cortes/config.py` (`garantir_chave_porta(base) -> str`, gera `MBTAKE_API_KEY` com `secrets.token_urlsafe(24)` se faltar).

**Interfaces — produz:**
```python
PORTA = 8767
def servir(llm, chave: str, porta: int = PORTA, host: str = "127.0.0.1") -> ThreadingHTTPServer
# POST /v1/chat/completions  {"model": "auto"|"auto:forte"|"<id real>", "messages": [...], "temperature"?: float}
#   200 -> formato OpenAI {"choices":[{"message":{"role":"assistant","content":"..."}}],"model":"prov:modelo"} + cabeçalho X-Modelo-Usado
# GET  /v1/models  -> {"data":[{"id":"auto"},{"id":"auto:forte"}, ...vagas...]}
```
Regras: só aceita `Host` local; exige `Authorization: Bearer <chave>`; corpo grande demais (> 1 MB) → 413; JSON inválido → 400; sem chave ou chave errada → 401; `IAEsgotada` → 503 com `Retry-After`; `PedidoGrande` → 413; qualquer outro erro → 502 com mensagem genérica. `stream: true` → 400 "streaming não suportado". O texto das mensagens vai para `chat_json` (`sistema` = mensagens `system`, `usuario` = o resto concatenado); `auto:forte` = nível `forte`, `auto` = `qualquer`.

- [ ] **Passo 1: testes** (servidor em porta 0 com `LLM` falso): `test_responde_no_formato_openai`; `test_sem_chave_ou_chave_errada_401`; `test_host_estranho_403`; `test_json_invalido_400`; `test_stream_recusado`; `test_ia_esgotada_503_com_retry_after`; `test_erro_interno_nunca_vaza_chave_nem_traceback`; `test_models_lista_auto_e_vagas`; `test_corpo_enorme_413`.
- [ ] **Passo 2: rodar e ver falhar → implementar → suíte verde.**
- [ ] **Passo 3: ligar no `agente.py`** (thread daemon; falha ao abrir a porta vira aviso no log, não derruba o agente). O painel mostra endereço e chave com botão **Copiar** (`dados.ias()` ganha `porta: {url, chave}`; chave só para quem chega pelo painel local).
- [ ] **Passo 4: teste manual:** com o agente rodando, `curl` na porta com a chave e uma pergunta curta; conferir resposta e a linha no log.
- [ ] **Passo 5: commit; `REINICIAR.flag`; conferir o log.**

---

### Tarefa 8: Documentação

**Arquivos:** criar `docs/etapas/porta-unica-ia.md` (completar a seção "Provedores" da Tarefa 1), `docs/decisoes/ADR-007-porta-unica-de-ia.md`; modificar `README.md`, `docs/README.md`, `.env.exemplo`, `.gitignore` se preciso.

- [ ] **Passo 1: página da etapa:** como o rodízio escolhe uma vaga, como cadastrar chave (painel e `.env`), como usar a porta (`base_url`, chave, exemplo com `curl` e com o SDK `openai`), o que fazer quando um provedor muda, e o aviso sobre termos de uso e múltiplas contas.
- [ ] **Passo 2: ADR-007** (contexto, decisão, alternativas A/B/C do design, consequências).
- [ ] **Passo 3: README:** seção "Rodízio de IAs gratuitas e porta única"; `.env.exemplo` com as variáveis novas (`MBTAKE_API_KEY=` e as dos provedores do catálogo).
- [ ] **Passo 4: suíte verde, varredura de segredos no que vai para o Git** (`git grep` pelos padrões usados antes) e commit final.
