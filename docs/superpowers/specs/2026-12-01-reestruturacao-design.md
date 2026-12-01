# Reestruturação do Agente de Cortes (Mb Take) — Design

**Data:** 01/12/2026 · **Status:** aguardando aprovação · **Abordagem escolhida:** B (refatorar por etapas, com o agente rodando)

---

## 1. Por que isso existe

O agente funciona. Ele busca vídeos de GTA 6, corta, legenda, posta no @mbtake99, mede as views e faz Parte 2/3. O problema é que ele cresceu sem estrutura e ninguém consegue entender o sistema olhando para ele: nem o Matheus, nem uma IA que entre depois.

O objetivo tem duas metades, e as duas têm o mesmo peso:

1. **Organizar:** transformar o agente num projeto com cara de projeto grande, com cada parte num lugar, cada decisão escrita e tudo documentado.
2. **Aprender a estruturar:** o Matheus quer saber construir sistemas de um jeito que "só prompt" não ensina: arquitetura, separação de responsabilidades, contratos entre partes e registro de decisões. Cada passo da reestruturação tem que deixar essa aula escrita dentro do próprio projeto.

## 2. Como está hoje (diagnóstico)

| Problema | Onde |
|---|---|
| Um arquivo faz quase tudo: loop, busca de fonte, download, corte, postagem, limpeza, manutenção e até abrir outro projeto (LiveRing) | `agente.py` (720 linhas) |
| Dois bancos guardando coisas parecidas (cortes em um, séries e posts em outro) | `dados/agente.db` + `dados/cortes.db` |
| "Versionamento" copiando a pasta inteira | `backup_20261121/`, `_22/`, `_24/` |
| Código, dados, vídeos, cookies, perfil do Chrome e venv misturados na mesma pasta | raiz do projeto |
| Chaves de API em texto puro no `config.yaml` | `config.yaml` (Groq, Groq2, freellmapi) |
| Caminhos absolutos gravados no banco (quebraram quando a pasta mudou) | coluna `cortes.arquivo` |
| O "estado" do agente se espalha em vários lugares: tabela `estado`, `fontes_falhas.json`, arquivos `.flag` | `dados/`, raiz |
| Integrações externas (yt-dlp, TikTok, LLMs, ffmpeg) chamadas de dentro da lógica | `fontes.py`, `ia.py`, `postar.py` |
| Nenhum teste automático; nenhum documento de arquitetura | — |
| A pasta mora em `D:\CortesAgent-20261130T204840Z-1-001\CortesAgent` (nome de download do Drive) | — |

O que já existe e **funciona bem** (não pode se perder): escolha de momentos com picos de replay, revisor, ajuste de duração, render com rosto/zoom/teaser/legenda palavra a palavra, séries Parte 1/2/3, rodízio de provedores de IA, painel web com acesso pelo celular, pausa automática de fontes que falham.

## 3. O conceito central: linha de produção

O agente é uma linha de produção. Cada vídeo passa pelas mesmas etapas, nesta ordem:

```
 DESCOBRIR ──► ACHAR FONTE ──► BAIXAR ──► TRANSCREVER ──► ESCOLHER MOMENTO
                                                               │
 APRENDER ◄── MEDIR ◄── PUBLICAR ◄── REVISAR ◄── RENDERIZAR ◄──┘
     │
     └──► (volta para DESCOBRIR: insiste no tema que deu view, larga o que não deu)

 SÉRIE: um ramo de MEDIR → se passou de 250 views, volta para ESCOLHER MOMENTO a partir do fim da parte anterior
```

**Regra de ouro da nova arquitetura:**
- Cada etapa faz **uma coisa**, recebe uma entrada definida e devolve uma saída definida (o "contrato").
- **Etapas não chamam umas às outras.** Quem liga uma na outra é só o **orquestrador**.
- **Nada de fora (YouTube, TikTok, IA, ffmpeg) é chamado direto por uma etapa.** Tudo passa por um "serviço". Quando o TikTok mudar o site, só um arquivo quebra.

## 4. Arquitetura alvo

### 4.1 Camadas

```
┌──────────────────────────────────────────────────────────┐
│  ENTRADAS: orquestrador (loop) · painel web · ferramentas │  ← quem dispara
├──────────────────────────────────────────────────────────┤
│  ETAPAS: descobrir, fonte, baixar, transcrever, escolher, │  ← regras do negócio
│          duracao, render, revisar, publicar, medir,       │
│          aprender, serie                                  │
├──────────────────────────────────────────────────────────┤
│  SERVIÇOS: youtube, tiktok, llm, whisper, ffmpeg, trends  │  ← mundo de fora
├──────────────────────────────────────────────────────────┤
│  NÚCLEO: config, banco, modelos, log, caminhos            │  ← base de tudo
└──────────────────────────────────────────────────────────┘
  Cada camada só usa as de baixo. Nunca as de cima.
```

### 4.2 Estrutura de pastas

```
D:\CortesAgent\
├── mbtake\                    ← o código (um pacote Python)
│   ├── nucleo\
│   │   ├── config.py          ← lê config.yaml + .env, valida, devolve um objeto
│   │   ├── banco.py           ← UM banco, com migrações numeradas
│   │   ├── modelos.py         ← Tema, Fonte, Corte, Serie (dataclasses)
│   │   ├── caminhos.py        ← todas as pastas num lugar só; caminhos relativos
│   │   └── log.py
│   ├── servicos\
│   │   ├── youtube.py         ← yt-dlp: busca, info, heatmap, download de trecho
│   │   ├── tiktok.py          ← upload, views, comentários, cookies
│   │   ├── llm.py             ← rodízio de provedores (freellmapi, groq, …)
│   │   ├── whisper.py         ← transcrição local + fallback Groq
│   │   ├── ffmpeg.py          ← achar ffmpeg, encoder, duração de arquivo
│   │   └── trends.py          ← Google Trends
│   ├── etapas\
│   │   ├── descobrir.py       ← tendências → temas candidatos (com foco GTA 6)
│   │   ├── fonte.py           ← escolher o melhor vídeo-fonte para um tema
│   │   ├── baixar.py
│   │   ├── transcrever.py
│   │   ├── escolher.py        ← IA escolhe os momentos (picos, notas)
│   │   ├── duracao.py         ← ajusta início/fim para 61–90s
│   │   ├── render.py          ← gera o .mp4 9:16
│   │   ├── revisar.py         ← revisor aprova/reprova/ajusta
│   │   ├── publicar.py        ← regras de quando postar + posta
│   │   ├── medir.py           ← lê views/likes/comentários
│   │   ├── aprender.py        ← insiste/abandona/expande temas
│   │   └── serie.py           ← decide e gera Parte 2/3
│   ├── orquestrador.py        ← o loop; SÓ chama etapas, sem regra de negócio
│   └── painel\
│       ├── servidor.py
│       ├── remoto.py          ← túnel Cloudflare p/ celular
│       └── static\painel.html
├── ferramentas\               ← cortar_video, testar_cortes, avaliar_revisor, login_tiktok
├── scripts\                   ← instalar.bat, iniciar.bat, atualizar.bat, testar.bat, painel.bat, migrar.bat
├── config\
│   ├── config.yaml            ← comportamento (sem segredo nenhum)
│   ├── config.exemplo.yaml
│   └── .env                   ← chaves e sessionid (FORA do Git)
├── testes\                    ← um arquivo de teste por etapa + vídeo curto de amostra
├── docs\
│   ├── README.md              ← o que é, como ligar, onde mexer
│   ├── ARQUITETURA.md         ← camadas, linha de produção, diagrama, regras
│   ├── etapas\*.md            ← uma página por etapa: entrada, saída, regras, configs, erros
│   ├── decisoes\ADR-*.md      ← "decidi X porque Y, alternativa era Z"
│   ├── OPERACAO.md            ← runbook: ligar, desligar, atualizar, o que fazer quando X quebra
│   ├── DADOS.md               ← tabelas do banco e ciclo de vida de um Corte
│   └── GLOSSARIO.md           ← fonte, corte, série, tema, pico, gancho…
├── dados\                     ← TUDO que muda em tempo de execução (fora do Git)
│   ├── mbtake.db
│   ├── fila\  postados\  trabalho\  logs\
│   ├── cookies\  perfil_tiktok\
│   └── cache\
├── venv\  ffmpeg\  bin\       ← ferramentas instaladas (fora do Git)
└── .gitignore
```

Regra fácil de lembrar: **código em `mbtake\`, configuração em `config\`, tudo que o agente produz em `dados\`.** Apagar `dados\` zera o agente, mas não estraga o programa.

### 4.3 Ciclo de vida de um Corte (máquina de estados)

Hoje o status é uma string solta (`fila`, `curto`, `pausado`, `perdido`, `revisao`, `postado`, `descartado`). No projeto novo ele vira uma lista fechada, com as transições permitidas escritas no código e documentadas em `DADOS.md`:

```
criado ─► renderizado ─► revisado ─┬─► fila ─► postado ─► medido ─► (série: gera próxima parte)
                                   ├─► reprovado
                                   └─► curto
fila ─► pausado (fora do foco) · fila ─► perdido (arquivo sumiu) · qualquer ─► descartado (manual)
```

### 4.4 Um banco só

`agente.db` e `cortes.db` viram um `dados\mbtake.db`, com:
- tabela `schema_versao` e migrações numeradas (`001_inicial.sql`, `002_junta_cortes_db.sql`, …). O banco sabe em que versão está e se atualiza sozinho;
- a tabela de série de `cortes.db` incorporada (cada corte postado já tem `tiktok_id`, `views` e `parte`);
- `fontes_falhas.json` e os `.flag` virando tabelas (`fontes_pausadas`, `comandos`);
- caminhos de arquivo guardados **relativos** a `dados\`.

## 5. Como chegar lá (migração em fases)

O canal não pode parar. Cada fase termina com o agente rodando e com `testar_cortes` passando (ele faz um corte completo sem postar). Fase que quebra é desfeita pelo Git.

| Fase | O que muda | Aula que fica registrada |
|---|---|---|
| **0. Casa nova** | Move para `D:\CortesAgent`, instala Git portátil no D:, `.gitignore`, primeiro commit, segredos para `.env`, apaga as pastas `backup_*` (o Git substitui) | ADR-001 Git em vez de cópias · ADR-002 segredos fora do código |
| **1. Mapa do que existe** | `ARQUITETURA.md` descrevendo o sistema **atual** + glossário. Nenhum código muda | Documentar antes de mexer |
| **2. Núcleo** | `config`, `caminhos`, `log`, `banco` com migrações; junta os dois bancos; caminhos relativos | ADR-003 um banco só · ADR-004 migrações |
| **3. Serviços** | Tira yt-dlp, TikTok, LLM, Whisper, ffmpeg e Trends de dentro da lógica | ADR-005 isolar o mundo de fora |
| **4. Etapas** | Quebra `agente.py` e `cortes\*.py` nas 12 etapas, uma por vez, cada uma com contrato e página em `docs\etapas\` | ADR-006 linha de produção e contratos |
| **5. Orquestrador** | `agente.py` vira `orquestrador.py`: só o loop, chamando etapas | ADR-007 orquestração separada de regra |
| **6. Testes** | Um teste por etapa, com vídeo curto de amostra, rodando por `testar.bat` | Por que teste antes de mexer |
| **7. Painel e operação** | Painel lê do banco novo; `OPERACAO.md` com o que fazer quando algo quebra | Runbook |

## 6. Metas

**Metas**
- Qualquer pessoa (ou IA) entende o sistema lendo `docs\README.md` → `ARQUITETURA.md` em 15 minutos.
- Achar onde mexer é imediato: "o upload quebrou" → `servicos\tiktok.py`; "corte curto demais" → `etapas\duracao.py`.
- Toda decisão de estrutura tem um ADR explicando o porquê e a alternativa descartada.
- O comportamento do canal fica **igual** ao de hoje.

**Fora do escopo (próximo projeto)**
- Melhorar as views, os ganchos, a escolha de fontes ou a originalidade. Isso vem depois e fica mais fácil em cima da estrutura nova.
- Trocar de linguagem, framework ou banco (continua Python + SQLite + ffmpeg).
- Funcionalidade nova.

**Seria fracasso mesmo funcionando**
- O canal ficar parado mais que ~1 hora durante a migração.
- Perder a fila, o histórico de views ou as séries em andamento.
- Chave de API ou sessionid parar no Git.
- Uma estrutura "bonita" que ninguém consegue ler: pastas demais, abstrações sem motivo.

## 7. Restrições

- Tudo no **disco D:** (programa, venv, caches, temporários).
- Windows recém-formatado: Python em `D:\Python312`, ffmpeg na pasta do projeto, sem nada no PATH do sistema.
- Sem shell remoto no PC: as mudanças são aplicadas como arquivos e executadas por `.bat` (duplo clique).
- O agente reinicia sozinho quando existe `REINICIAR.flag` (o `iniciar.bat` religa em 30s). Esse é o mecanismo para aplicar cada fase.
- A integração com o LiveRing (`abrir_leitor_live`) é outro projeto e **sai** do agente de cortes.

## 8. Abordagens consideradas

| | O que é | Por que não / por que sim |
|---|---|---|
| A. Arrumar a casa | Pastas, Git e docs, sem mexer no código | Rápido, mas o `agente.py` continua monólito e o objetivo de aprender estrutura não é atingido |
| **B. Refatorar por etapas (escolhida)** | Estrutura em camadas, migrada fase a fase com o agente no ar | Entrega a organização **e** a aula; o risco é controlado por fases pequenas e pelo Git |
| C. Reescrever do zero | Projeto novo, depois migra | Canal parado por dias; joga fora render, séries e revisor, que funcionam |

## 9. Decisões tomadas por mim (Claude), para você conferir

1. Nome do pacote: `mbtake` (o nome do canal).
2. Pasta final: `D:\CortesAgent` (o que o LEIA-ME já previa).
3. Git portátil instalado em `D:\CortesAgent\bin\git`, sem instalação no C:.
4. Documentação em Markdown dentro de `docs\`, em português.
5. As pastas `backup_*` são apagadas depois do primeiro commit, que guarda tudo.
6. A integração com o LiveRing sai do agente.
7. Segredos em `config\.env`. As chaves atuais ficaram em texto puro numa pasta que passou pelo Google Drive. Recomendo gerar chaves novas na Groq (as duas contas).

## 10. O que fica para quem constrói decidir

- Os nomes exatos de funções e campos dentro de cada módulo.
- A divisão fina entre `escolher.py` e `revisar.py` (hoje as duas usam o `ia.py`).
- A biblioteca de testes (`pytest` é o padrão).
- Os vídeos de amostra usados nos testes.
