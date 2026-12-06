# Agente de Cortes — operação (Mb Take, @mbtake99)

Agente que roda sozinho no PC: acha vídeos de **GTA 6** e de **mistérios reais** no YouTube, escolhe os melhores
momentos com IA, gera o vídeo vertical com legenda, posta no TikTok, mede as views e aprende quais temas
funcionam. Vídeo que bate 10 curtidas (ou 250 views) ganha Parte 2 (e Parte 3).

> **Status:** em reestruturação. Fase 0 (casa nova), fase 3a (serviço de IA) e painel novo concluídos.
> Plano completo: [`superpowers/specs/2026-12-01-reestruturacao-design.md`](superpowers/specs/2026-12-01-reestruturacao-design.md)

## Dia a dia

| Quero… | Faça |
|---|---|
| Ligar o agente | duplo clique em `iniciar.bat` (ele também liga sozinho com o Windows) |
| Desligar | feche a janela "Agente de Cortes" |
| Ver e controlar tudo | painel: http://localhost:8765 (etapa atual, fila, resultados, temas, IAs, configurações) |
| Testar um ciclo sem deixar rodando | `testar.bat` |
| Cortar um vídeo específico | `cortar_video.bat` |
| Testar cortes sem postar | `testar_cortes.bat` (resultado em `teste\`) |
| Atualizar yt-dlp e bibliotecas | `atualizar.bat` |
| Logar de novo no TikTok | `login_tiktok.bat` |
| Pôr uma chave de IA nova | abra `.env` no Bloco de Notas, cole depois do `=`, reinicie |
| Ver o histórico de mudanças | `scripts\git.bat log --oneline` |
| Salvar um ponto de mudança | `scripts\commit.bat "o que mudou"` |

## Onde fica cada coisa (hoje — muda nas próximas fases)

```
D:\CortesAgent\
├── agente.py            ← o loop principal (vai ser quebrado em etapas na fase 4)
├── cortes\              ← módulos: fontes (YouTube/TikTok), ia, render, postar, serie, temas, duracao, config
│   ├── servicos\        ← conversa com o mundo de fora: llm (rodízio de IA), cota, cota_db
│   └── painel\          ← dados (lê) · acoes (muda) · servidor · etapa · config_editor · static\painel.html
├── painel.py            ← liga o painel (porta 8765); o painel mora em cortes\painel\
├── ferramentas\         ← scripts avulsos (corrigir_caminhos)
├── scripts\             ← git_instalar, git, commit, salvar, migrar
├── testes\              ← testes automáticos (pytest)
├── config.yaml          ← comportamento: horários, durações, temas, provedores de IA
├── .env                 ← SEGREDOS (chaves, sessionid) — fora do Git
├── .env.exemplo         ← modelo do .env, sem valores
├── docs\                ← esta documentação
│   └── decisoes\        ← ADRs: por que o projeto é como é
└── (fora do Git) dados\ prontos\ postados\ logs\ venv\ ffmpeg\ bin\ perfil_tiktok\ cache\ tmp\
```

## Segredos (`.env`)

| Variável | Para quê | Onde pegar |
|---|---|---|
| `GROQ_API_KEY` | IA principal + transcrição reserva | console.groq.com → API Keys |
| `GROQ2_API_KEY` | segunda conta Groq (outra cota) | idem, outra conta |
| `CEREBRAS_API_KEY` | IA forte do rodízio (só crédito de teste de US$ 5 por 30 dias; veja a etapa da porta única) | cloud.cerebras.ai |
| `GEMINI_API_KEY` | IA extra no rodízio | aistudio.google.com/apikey |
| `OPENROUTER_API_KEY` | IA extra, último recurso | openrouter.ai/keys |
| `TIKTOK_SESSIONID` | ler views/comentários e postar | ver [README](../README.md#chaves-e-login) |

Chave vazia = provedor pulado no rodízio. Só a `GROQ_API_KEY` é obrigatória.

## Decisões (ADRs)

- [ADR-000](decisoes/ADR-000-modelo.md) — o que é um ADR e o modelo
- [ADR-001](decisoes/ADR-001-git-em-vez-de-copias.md) — Git em vez de cópias da pasta
- [ADR-002](decisoes/ADR-002-segredos-fora-do-codigo.md) — segredos fora do código
- [ADR-003](decisoes/ADR-003-servico-de-ia-com-niveis.md) — serviço de IA com níveis e cota guardada
- [ADR-004](decisoes/ADR-004-painel-reescrito.md) — painel reescrito: separar o que lê do que muda
- [ADR-005](decisoes/ADR-005-nichos.md) — nichos (GTA 6 + Mistérios reais) e meta por curtidas
- [ADR-006](decisoes/ADR-006-postagem-e-painel-seguros.md) — postagem sem confirmação e painel protegido
- [ADR-007](decisoes/ADR-007-porta-unica-de-ia.md) — porta única de IA com catálogo de provedores gratuitos

## Etapas e serviços

- [Serviço de IA (rodízio)](etapas/servico-llm.md) — níveis, o que acontece em cada erro, onde ver a cota
- [Porta única de IA e rodízio gratuito](etapas/porta-unica-ia.md) — provedores, chaves, como usar a porta
- [Operação contínua: avisos, vigia, backup](etapas/operacao-continua.md)
- [Painel](etapas/painel.md) — abas, ações, como acrescentar uma tela ou um campo

## Testes

Rodam com `venv\Scripts\python.exe -m pytest testes` (pytest já está instalado no venv).
