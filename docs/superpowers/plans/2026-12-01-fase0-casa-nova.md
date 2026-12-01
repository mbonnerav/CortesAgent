# Fase 0 — Casa Nova: Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Levar o agente para `D:\CortesAgent`, sob Git, sem nenhum segredo dentro do código, com as duas primeiras ADRs escritas. O comportamento do canal não muda.

**Architecture:** Ainda sem tocar na arquitetura. Esta fase só cria a "casa": pasta definitiva, controle de versão, segredos em `.env` lidos por um único carregador de configuração (`cortes/config.py`) usado pelos três pontos que hoje leem `config.yaml` direto. As pastas de destino (`mbtake\`, `config\`, `dados\`) só vêm a partir da fase 2.

**Tech Stack:** Python 3.12 (`D:\Python312` + venv do projeto), PyYAML, MinGit portátil (Git for Windows, zip), `.bat` no Windows, pytest (rodado no ambiente do Claude sobre cópias dos arquivos).

**Spec:** `docs/superpowers/specs/2026-12-01-reestruturacao-design.md` (seções 4.2, 5 fase 0, 7 e 9)

## Global Constraints

- Tudo no disco D:. Nada é instalado no C:, nem o Git.
- Sem shell no PC: tudo que roda no PC é um `.bat` disparado por duplo clique.
- Canal parado no máximo ~1 hora. A pasta antiga `D:\CortesAgent-20261130T204840Z-1-001\CortesAgent` **não é apagada** nesta fase; ela é o plano de volta.
- Nenhum segredo no Git: `groq_api_key`, chaves de provedores, `tiktok.sessionid`, `cookies_*.txt`, `perfil_tiktok\`, `dados\chave_celular.txt`.
- Fila, histórico de views e séries em andamento (`dados\agente.db`, `dados\cortes.db`) chegam intactos à pasta nova.

## Review Focus

1. **`.env` ausente ou chave vazia:** o agente deve parar com uma mensagem clara dizendo qual variável falta, e não com um `KeyError`. Teste na Task 1.
2. **Placeholder sem variável correspondente** (`${CEREBRAS_KEY}` sem linha no `.env`): vira string vazia, e o provedor é pulado pelo rodízio como já acontece hoje com `chave: ""`. Teste na Task 1.
3. **`.env` salvo com BOM ou CRLF pelo Bloco de Notas:** as chaves precisam ser lidas mesmo assim. Teste na Task 1.
4. **Caminhos absolutos antigos no banco:** depois da cópia, os cortes da fila devem apontar para `D:\CortesAgent\prontos\…`, e não para a pasta antiga. Verificação na Task 3.
5. **Agente antigo ainda rodando durante a cópia:** copiaria o `.db` no meio de uma escrita. A Task 4 fecha a janela antes de copiar e confere que o log parou.

---

### Task 1: Carregador único de configuração com segredos em `.env`

**Files:**
- Create: `cortes/config.py`
- Modify: `agente.py:32-45` (`carregar_cfg` passa a usar `cortes.config.carregar`)
- Modify: `painel.py:14-20` (`cfg()` idem)
- Modify: `avaliar_revisor.py:175` (idem)
- Modify: `config.yaml` (valores secretos viram placeholders)
- Create: `.env.exemplo` (nomes das variáveis, sem valores)
- Create: `.env` (valores reais, gerado a partir do `config.yaml` atual; nunca commitado)
- Test: `testes/test_config.py`

**Interfaces:**
- Produces: `carregar(base: Path) -> dict` em `cortes/config.py`. Lê `base/"config.yaml"`, lê `base/".env"` se existir e substitui recursivamente toda string `${NOME}` pelo valor da variável (prioridade: `os.environ` > `.env` > `""`). Também `class ConfigInvalida(SystemExit)`.
- Produces: `validar(cfg: dict) -> None`, que levanta `ConfigInvalida("Falta GROQ_API_KEY no .env")` quando `cfg["groq_api_key"]` está vazia ou contém `COLE`.

Variáveis (nomes exatos): `GROQ_API_KEY`, `GROQ2_API_KEY`, `FREELLMAPI_KEY`, `CEREBRAS_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `TIKTOK_SESSIONID`.

- [ ] **Step 1: Escrever os testes que falham** em `testes/test_config.py`:
  - `test_substitui_placeholder_do_env`: `config.yaml` com `groq_api_key: "${GROQ_API_KEY}"` e `.env` com `GROQ_API_KEY=abc` → `carregar(tmp)["groq_api_key"] == "abc"`
  - `test_substitui_dentro_de_listas`: `ia.provedores[1].chave: "${GROQ2_API_KEY}"` → valor do `.env`
  - `test_variavel_ausente_vira_vazio`: `${CEREBRAS_API_KEY}` sem linha no `.env` → `""`
  - `test_env_com_bom_e_crlf`: `.env` gravado como `"\ufeffGROQ_API_KEY=abc\r\n"` → `"abc"`
  - `test_ambiente_tem_prioridade`: `monkeypatch.setenv("GROQ_API_KEY","x")` → `"x"`
  - `test_validar_sem_chave`: `validar({"groq_api_key": ""})` levanta `ConfigInvalida` com `"GROQ_API_KEY"` na mensagem
  - `test_sem_env_nao_quebra`: sem arquivo `.env`, valores sem placeholder passam intactos
- [ ] **Step 2: Rodar** `python -m pytest testes/test_config.py -v` → FAIL (`ModuleNotFoundError: cortes.config`)
- [ ] **Step 3: Implementar `cortes/config.py`.** Parser de `.env` próprio (linhas `NOME=valor`, ignora `#` e linhas vazias, tira aspas, lê com `encoding="utf-8-sig"`), sem dependência nova.
- [ ] **Step 4: Rodar os testes** → PASS
- [ ] **Step 5: Trocar as três leituras diretas** de `config.yaml` (`agente.py`, `painel.py`, `avaliar_revisor.py`) por `config.carregar(BASE)`. Em `agente.py`, a checagem de `"COLE"` vira `config.validar(cfg)`.
- [ ] **Step 6: Gerar `.env` e `.env.exemplo` e trocar os segredos do `config.yaml` por placeholders** (`groq_api_key`, `tiktok.sessionid`, `chave` de freellmapi/groq2/cerebras/gemini/openrouter). Conferir com `grep -nE "gsk_|freellmapi-[0-9a-f]{8}" config.yaml` → nenhuma linha.
- [ ] **Step 7: Rodar `python -c "import ast,sys;[ast.parse(open(f,encoding='utf-8').read()) for f in sys.argv[1:]]" agente.py painel.py avaliar_revisor.py cortes/config.py`** → sem erro

### Task 2: Git portátil, `.gitignore` e primeiro commit

**Files:**
- Create: `scripts/git_instalar.bat` (baixa MinGit 64-bit para `bin\git\`, se ainda não existir)
- Create: `scripts/git.bat` (atalho: `"%~dp0..\bin\git\cmd\git.exe" %*`)
- Create: `.gitignore`
- Create: `.gitattributes` (`* text=auto`, `*.bat text eol=crlf`)

**Interfaces:**
- Produces: `bin\git\cmd\git.exe` e o repositório em `D:\CortesAgent\.git`, usado por todas as fases seguintes.

`.gitignore` (conteúdo exato):
```
venv/
ffmpeg/
bin/
cache/
tmp/
trabalho/
prontos/
postados/
descartados/
teste/
logs/
dados/
perfil_tiktok/
backup_*/
__pycache__/
*.db
*.log
.env
cookies*.txt
*.mp4
```

- [ ] **Step 1:** `git_instalar.bat` consulta `https://api.github.com/repos/git-for-windows/git/releases/latest` via PowerShell, pega o asset que casa com `^MinGit-[\d.]+-64-bit\.zip$` (nunca o `busybox`), baixa para `tmp\`, extrai com `Expand-Archive` para `bin\git\` e configura localmente `user.name "Matheus Bonner"` e `user.email "mbtake99@local"` (só neste repo, `--local`)
- [ ] **Step 2:** o `.bat` termina rodando `git init -b main`, `git add -A`, `git status --short > tmp\git_status.txt` e `git commit -m "fase 0: projeto sob Git"`
- [ ] **Step 3: Verificar** pelo `tmp\git_status.txt` (staged para o Claude): nenhuma linha com `.env`, `.db`, `cookies`, `perfil_tiktok`, `venv`, `.mp4`; presentes `agente.py`, `cortes/`, `config.yaml`, `.env.exemplo`, `docs/`

### Task 3: Script de migração para `D:\CortesAgent`

**Files:**
- Create: `scripts/migrar.bat` (roda da pasta antiga; destino fixo `D:\CortesAgent`)
- Create: `ferramentas/corrigir_caminhos.py`
- Test: `testes/test_corrigir_caminhos.py`

**Interfaces:**
- Produces: `corrigir(db_path: Path, antigo: str, novo: str) -> int` (linhas atualizadas na coluna `cortes.arquivo`; só troca o prefixo, comparação sem diferenciar maiúsculas)

- [ ] **Step 1: Testes que falham:** `test_troca_prefixo` (`D:\Velho\CortesAgent\prontos\a.mp4` → `D:\CortesAgent\prontos\a.mp4`, retorna 1); `test_ignora_null_e_outros` (arquivo `NULL` e caminho de outra pasta ficam iguais)
- [ ] **Step 2: Rodar** → FAIL
- [ ] **Step 3: Implementar** `corrigir` com um `UPDATE … SET arquivo = ? || substr(arquivo, ?) WHERE lower(arquivo) LIKE lower(?) || '%'`
- [ ] **Step 4: Rodar** → PASS
- [ ] **Step 5: `migrar.bat`:** recusa rodar se `D:\CortesAgent` já existir com `agente.py` dentro; `robocopy "%~dp0.." D:\CortesAgent /E /XD backup_20261121 backup_20261122 backup_20261124 tmp __pycache__`; roda `D:\CortesAgent\venv\Scripts\python.exe ferramentas\corrigir_caminhos.py` (de `%~dp0..` para `D:\CortesAgent\`); reescreve `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\AgenteCortes.bat` apontando para `D:\CortesAgent\iniciar.bat`; grava `D:\CortesAgent\tmp\migracao.txt` com o total de linhas corrigidas e o código de saída do robocopy

### Task 4: Documentação da fase 0 (README + ADR-001 + ADR-002)

**Files:**
- Create: `docs/README.md` (o que é, como ligar, onde fica cada coisa hoje, onde estão as chaves)
- Create: `docs/decisoes/ADR-000-modelo.md` (modelo: Contexto · Decisão · Alternativas · Consequências)
- Create: `docs/decisoes/ADR-001-git-em-vez-de-copias.md`
- Create: `docs/decisoes/ADR-002-segredos-fora-do-codigo.md`
- Move: `LEIA-ME.txt` → `docs/LEIA-ME-antigo.txt` (histórico, sem edição)
- Move: este plano → `docs/superpowers/plans/2026-12-01-fase0-casa-nova.md`

- [ ] **Step 1:** escrever os quatro arquivos. Cada ADR com no máximo 1 página, em português, explicando o conceito para quem nunca usou (é a "aula" da fase)
- [ ] **Step 2:** o README lista os comandos do dia a dia: `iniciar.bat`, `testar.bat`, `scripts\git.bat log --oneline`, e como pôr uma chave nova no `.env`
- [ ] **Step 3:** commit `docs: README e ADRs 001-002` (via um `scripts\commit.bat "mensagem"` que roda `git add -A` + `git commit -m`)

### Task 5: Virada e verificação

- [ ] **Step 1:** gravar na pasta **antiga** os arquivos das Tasks 1–4 (enviados pelo Claude), com `testes/` passando no ambiente do Claude. Os commits das Tasks 2 e 4 só acontecem depois da migração (Steps 4 e 7), porque o repositório nasce em `D:\CortesAgent`
- [ ] **Step 2:** fechar a janela "Agente de Cortes" e a do painel (clique no X); fazer stage de `logs\agente.log` duas vezes com 40s de intervalo e confirmar que o tamanho não mudou
- [ ] **Step 3:** duplo clique em `scripts\migrar.bat` (pasta antiga); fazer stage de `D:\CortesAgent\tmp\migracao.txt` → robocopy com código < 8 e ≥ 6 linhas corrigidas
- [ ] **Step 4:** duplo clique em `D:\CortesAgent\scripts\git_instalar.bat`; stage de `tmp\git_status.txt` e conferir a lista da Task 2
- [ ] **Step 5:** duplo clique em `D:\CortesAgent\iniciar.bat`; depois de ~90s, stage do log novo: precisa conter `Agente de cortes v2 iniciado` com data de hoje e nenhum `Traceback`, `No Python` ou `Falta GROQ_API_KEY`
- [ ] **Step 6:** no banco novo, os cortes com status `fila` apontam para arquivos existentes em `D:\CortesAgent\prontos\`
- [ ] **Step 7:** commit final `fase 0 concluída` e atualizar o status do design para "fase 0 concluída"
